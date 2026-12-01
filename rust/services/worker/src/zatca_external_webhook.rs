use std::{net::IpAddr, time::Duration};

use hmac::{Hmac, Mac};
use reqwest::{redirect::Policy, Url};
use serde_json::{json, Value};
use sha2::{Digest, Sha256};
use sqlx::{PgPool, Row};
use uuid::Uuid;

use docgen_jobs::{enqueue_transactional_job, TransactionalJobSpec};
use docgen_zatca_secrets::ZatcaSecretStore;

type HmacSha256 = Hmac<Sha256>;
pub const WEBHOOK_JOB_TYPE: &str = "zatca.external-webhook.v1";

#[derive(Debug)]
pub struct WebhookFailure {
    pub code: &'static str,
    pub message: String,
    pub retryable: bool,
    pub retry_after_seconds: Option<i64>,
}

fn hash_hex(value: impl AsRef<[u8]>) -> String { format!("{:x}", Sha256::digest(value.as_ref())) }
fn private_ip(ip:IpAddr)->bool{match ip{IpAddr::V4(v)=>v.is_loopback()||v.is_private()||v.is_link_local()||v.is_unspecified()||v.is_multicast(),IpAddr::V6(v)=>v.is_loopback()||v.is_unique_local()||v.is_unicast_link_local()||v.is_unspecified()||v.is_multicast()}}

async fn validate_destination(raw:&str)->Result<Url,WebhookFailure>{
    let url=Url::parse(raw.trim()).map_err(|_|WebhookFailure{code:"webhook_destination_invalid",message:"Webhook URL is invalid".into(),retryable:false,retry_after_seconds:None})?;
    if url.scheme()!="https"||url.username()!=""||url.password().is_some(){return Err(WebhookFailure{code:"webhook_destination_unsafe",message:"Webhook URL must use HTTPS without embedded credentials".into(),retryable:false,retry_after_seconds:None});}
    let host=url.host_str().ok_or_else(||WebhookFailure{code:"webhook_destination_invalid",message:"Webhook host is missing".into(),retryable:false,retry_after_seconds:None})?.to_ascii_lowercase();
    if host=="localhost"||host.ends_with(".localhost")||host.ends_with(".local"){return Err(WebhookFailure{code:"webhook_destination_unsafe",message:"Local webhook destinations are forbidden".into(),retryable:false,retry_after_seconds:None});}
    if let Ok(ip)=host.parse::<IpAddr>(){if private_ip(ip){return Err(WebhookFailure{code:"webhook_destination_unsafe",message:"Private/loopback webhook destinations are forbidden".into(),retryable:false,retry_after_seconds:None});}}
    let port=url.port_or_known_default().unwrap_or(443);let resolved=tokio::net::lookup_host((host.as_str(),port)).await.map_err(|e|WebhookFailure{code:"webhook_dns_failed",message:e.to_string(),retryable:true,retry_after_seconds:Some(60)})?;
    if resolved.into_iter().any(|a|private_ip(a.ip())){return Err(WebhookFailure{code:"webhook_destination_unsafe",message:"Webhook DNS resolved to a private/loopback address".into(),retryable:false,retry_after_seconds:None});}
    Ok(url)
}

pub async fn enqueue_transport_webhook(pool:&PgPool,transport_job_id:&str,subject_prefix:&str)->Result<(),sqlx::Error>{
    let job_id=match Uuid::parse_str(transport_job_id){Ok(v)=>v,Err(_)=>return Ok(())};
    let row=sqlx::query(r#"
      SELECT a.id AS attempt_id,a.action,a.status,a.remote_status,a.remote_severity,a.remote_error_code,a.http_status_code,
             a.business_id,r.document_id,d.document_number,d.updated_at,
             NULLIF(d.metadata->>'external_integration_id','')::uuid AS integration_id
      FROM zatca_zatcasubmissionattempt a
      JOIN zatca_zatcadocumentrecord r ON r.id=a.record_id
      JOIN documents_document d ON d.id=r.document_id
      WHERE a.engine_job_id=$1
    "#).bind(job_id).fetch_optional(pool).await?;
    let Some(row)=row else{return Ok(())};let integration_id:Option<Uuid>=row.get("integration_id");let Some(integration_id)=integration_id else{return Ok(())};
    let enabled:bool=sqlx::query_scalar("SELECT EXISTS(SELECT 1 FROM zatca_zatcaexternalintegration WHERE id=$1 AND status IN ('active','degraded','paused') AND webhook_enabled=TRUE AND webhook_url_reference<>'' AND webhook_secret_reference<>'')").bind(integration_id).fetch_one(pool).await?;if !enabled{return Ok(());}
    let attempt_id:Uuid=row.get("attempt_id");let business_id:Uuid=row.get("business_id");let document_id:Uuid=row.get("document_id");let status:String=row.get("status");let action:String=row.get("action");let event_type=format!("zatca.{}.{}",action,status);let idem=hash_hex(format!("{}:{}:{}:{}",integration_id,document_id,attempt_id,status));
    let payload=json!({"schemaVersion":1,"eventId":idem,"eventType":event_type,"documentId":document_id,"documentNumber":row.get::<String,_>("document_number"),"submission":{"attemptId":attempt_id,"action":action,"status":status,"remoteStatus":row.get::<String,_>("remote_status"),"remoteSeverity":row.get::<String,_>("remote_severity"),"remoteErrorCode":row.get::<String,_>("remote_error_code"),"httpStatus":row.get::<Option<i32>,_>("http_status_code")},"occurredAt":UtcCompat::now()});
    let mut tx=pool.begin().await?;let delivery_id=Uuid::new_v4();let inserted=sqlx::query_scalar::<_,Uuid>(r#"INSERT INTO zatca_zatcaintegrationdelivery(id,created_at,updated_at,business_id,integration_id,document_id,direction,event_type,reference,status,idempotency_key_hash,payload_sha256,request_payload,response_payload,attempt_count,metadata) VALUES($1,NOW(),NOW(),$2,$3,$4,'outbound',$5,$6,'accepted',$7,$8,$9,'{}'::jsonb,0,'{"authority":"upgrade107"}'::jsonb) ON CONFLICT(integration_id,direction,idempotency_key_hash) DO NOTHING RETURNING id"#).bind(delivery_id).bind(business_id).bind(integration_id).bind(document_id).bind(&event_type).bind(attempt_id.to_string()).bind(&idem).bind(hash_hex(serde_json::to_vec(&payload).unwrap_or_default())).bind(&payload).fetch_optional(&mut *tx).await?;
    let Some(delivery_id)=inserted else{tx.commit().await?;return Ok(())};let subject=format!("{}.runtime.zatca.external-webhook.v1",subject_prefix.trim_end_matches('.'));let key=format!("zatca-external-webhook:{delivery_id}");enqueue_transactional_job(&mut tx,TransactionalJobSpec{job_type:WEBHOOK_JOB_TYPE,subject:&subject,idempotency_key:&key,priority:20,business_id:Some(business_id),actor_id:None,aggregate_type:"zatca_integration_delivery",aggregate_id:&delivery_id.to_string(),payload:json!({"deliveryId":delivery_id}),metadata:json!({"authority":"upgrade107"}),max_attempts:8}).await?;tx.commit().await?;Ok(())
}

struct UtcCompat;
impl UtcCompat { fn now()->String{chrono::Utc::now().to_rfc3339()} }

pub async fn execute_webhook(pool:&PgPool,payload_json:&str)->Result<Value,WebhookFailure>{
    let payload:Value=serde_json::from_str(payload_json).map_err(|e|WebhookFailure{code:"webhook_job_payload_invalid",message:e.to_string(),retryable:false,retry_after_seconds:None})?;let delivery_id=payload.get("deliveryId").and_then(Value::as_str).and_then(|v|Uuid::parse_str(v).ok()).ok_or_else(||WebhookFailure{code:"webhook_delivery_id_missing",message:"deliveryId is required".into(),retryable:false,retry_after_seconds:None})?;
    let row=sqlx::query(r#"SELECT d.id,d.integration_id,d.status AS delivery_status,d.request_payload,d.payload_sha256,d.attempt_count,i.business_id,i.status AS integration_status,i.webhook_enabled,i.webhook_url_reference,i.webhook_destination_masked,i.webhook_secret_reference FROM zatca_zatcaintegrationdelivery d JOIN zatca_zatcaexternalintegration i ON i.id=d.integration_id WHERE d.id=$1 AND d.direction='outbound'"#).bind(delivery_id).fetch_optional(pool).await.map_err(db_fail)?.ok_or_else(||WebhookFailure{code:"webhook_delivery_missing",message:"Outbound webhook delivery was not found".into(),retryable:false,retry_after_seconds:None})?;
    let status:String=row.get("delivery_status");if status=="delivered"{return Ok(json!({"state":"already_delivered","deliveryId":delivery_id}));}let integration_status:String=row.get("integration_status");let enabled:bool=row.get("webhook_enabled");if !enabled||integration_status=="revoked"{return Err(WebhookFailure{code:"webhook_integration_disabled",message:"Integration webhook is disabled or revoked".into(),retryable:false,retry_after_seconds:None});}
    let store=ZatcaSecretStore::from_env().map_err(|e|WebhookFailure{code:"webhook_secret_store_unavailable",message:e.to_string(),retryable:true,retry_after_seconds:Some(60)})?;let url_raw=store.read(&row.get::<String,_>("webhook_url_reference")).await.map_err(|e|WebhookFailure{code:"webhook_url_unavailable",message:e.to_string(),retryable:true,retry_after_seconds:Some(60)})?;let secret=store.read(&row.get::<String,_>("webhook_secret_reference")).await.map_err(|e|WebhookFailure{code:"webhook_secret_unavailable",message:e.to_string(),retryable:true,retry_after_seconds:Some(60)})?;let url=validate_destination(&url_raw).await?;let body:Value=row.get("request_payload");let bytes=serde_json::to_vec(&body).map_err(|e|WebhookFailure{code:"webhook_payload_invalid",message:e.to_string(),retryable:false,retry_after_seconds:None})?;let timestamp=chrono::Utc::now().timestamp().to_string();let canonical=format!("{}.{}.{}",delivery_id,timestamp,hash_hex(&bytes));let mut mac=HmacSha256::new_from_slice(secret.as_bytes()).map_err(|_|WebhookFailure{code:"webhook_signature_failed",message:"Could not initialize HMAC".into(),retryable:false,retry_after_seconds:None})?;mac.update(canonical.as_bytes());let signature=hex::encode(mac.finalize().into_bytes());
    let client=reqwest::Client::builder().redirect(Policy::none()).timeout(Duration::from_secs(15)).build().map_err(|e|WebhookFailure{code:"webhook_client_failed",message:e.to_string(),retryable:true,retry_after_seconds:Some(30)})?;let attempt=(row.get::<i32,_>("attempt_count")+1).max(1);let response=client.post(url).header("content-type","application/json").header("x-a2docs-event-id",delivery_id.to_string()).header("x-a2docs-timestamp",&timestamp).header("x-a2docs-signature",format!("sha256={signature}")).body(bytes.clone()).send().await;
    match response{
      Ok(resp)=>{let http=resp.status().as_u16();let raw=resp.bytes().await.unwrap_or_default();let clipped=&raw[..raw.len().min(65536)];let response_hash=hash_hex(clipped);let successful=(200..300).contains(&http);let retryable=http==408||http==425||http==429||http>=500;record_attempt(pool,delivery_id,attempt,&row.get::<String,_>("payload_sha256"),&signature,&row.get::<String,_>("webhook_destination_masked"),Some(http),&response_hash,"",if successful{""}else{"webhook_http_failure"}).await.map_err(db_fail)?;if successful{sqlx::query("UPDATE zatca_zatcaintegrationdelivery SET status='delivered',http_status=$2,attempt_count=$3,completed_at=NOW(),next_attempt_at=NULL,last_error='',response_payload=$4,updated_at=NOW() WHERE id=$1").bind(delivery_id).bind(http as i16).bind(attempt).bind(json!({"responseSha256":response_hash})).execute(pool).await.map_err(db_fail)?;sqlx::query("UPDATE zatca_zatcaexternalintegration SET last_success_at=NOW(),status=CASE WHEN status='degraded' THEN 'active' ELSE status END,updated_at=NOW() WHERE id=$1").bind(row.get::<Uuid,_>("integration_id")).execute(pool).await.map_err(db_fail)?;Ok(json!({"state":"delivered","deliveryId":delivery_id,"httpStatus":http}))}else{sqlx::query("UPDATE zatca_zatcaintegrationdelivery SET status=CASE WHEN $2 THEN 'retrying' ELSE 'failed' END,http_status=$3,attempt_count=$4,next_attempt_at=CASE WHEN $2 THEN NOW()+INTERVAL '60 seconds' ELSE NULL END,last_error=$5,updated_at=NOW() WHERE id=$1").bind(delivery_id).bind(retryable).bind(http as i16).bind(attempt).bind(format!("webhook returned HTTP {http}")).execute(pool).await.map_err(db_fail)?;sqlx::query("UPDATE zatca_zatcaexternalintegration SET last_failure_at=NOW(),status=CASE WHEN status='active' THEN 'degraded' ELSE status END,updated_at=NOW() WHERE id=$1").bind(row.get::<Uuid,_>("integration_id")).execute(pool).await.map_err(db_fail)?;Err(WebhookFailure{code:"webhook_http_failure",message:format!("Webhook returned HTTP {http}"),retryable,retry_after_seconds:if retryable{Some(60)}else{None}})}}
      Err(e)=>{record_attempt(pool,delivery_id,attempt,&row.get::<String,_>("payload_sha256"),&signature,&row.get::<String,_>("webhook_destination_masked"),None,"","webhook_network_error",&e.to_string()).await.map_err(db_fail)?;sqlx::query("UPDATE zatca_zatcaintegrationdelivery SET status='retrying',attempt_count=$2,next_attempt_at=NOW()+INTERVAL '60 seconds',last_error=$3,updated_at=NOW() WHERE id=$1").bind(delivery_id).bind(attempt).bind(e.to_string()).execute(pool).await.map_err(db_fail)?;Err(WebhookFailure{code:"webhook_network_error",message:e.to_string(),retryable:true,retry_after_seconds:Some(60)})}
    }
}

async fn record_attempt(pool:&PgPool,delivery:Uuid,attempt:i32,payload_hash:&str,signature:&str,destination:&str,http:Option<u16>,response_hash:&str,error_code:&str,error_message:&str)->Result<(),sqlx::Error>{
    sqlx::query("INSERT INTO zatca_zatcaintegrationwebhookattempt(id,created_at,updated_at,delivery_id,attempt_number,payload_sha256,signature_sha256,destination_masked,http_status,response_sha256,error_code,error_message,attempted_at,completed_at,metadata) VALUES($1,NOW(),NOW(),$2,$3,$4,$5,$6,$7,$8,$9,$10,NOW(),NOW(),'{\"authority\":\"upgrade107\"}'::jsonb) ON CONFLICT(delivery_id,attempt_number) DO NOTHING").bind(Uuid::new_v4()).bind(delivery).bind(attempt).bind(payload_hash).bind(hash_hex(signature)).bind(destination).bind(http.map(|v|v as i16)).bind(response_hash).bind(error_code).bind(error_message.chars().take(2000).collect::<String>()).execute(pool).await?;Ok(())
}
fn db_fail(e:sqlx::Error)->WebhookFailure{WebhookFailure{code:"webhook_database_error",message:e.to_string(),retryable:true,retry_after_seconds:Some(30)}}
