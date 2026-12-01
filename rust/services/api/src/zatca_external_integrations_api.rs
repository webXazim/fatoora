use docgen_auth::resolve_module_read_access;
use axum::{
    body::Bytes,
    extract::{Extension, Path, Query, State},
    http::{header::AUTHORIZATION, HeaderMap, StatusCode},
    response::{IntoResponse, Response},
    Json,
};
use chrono::{NaiveDate, Utc};
use docgen_auth::{business_module_commercially_entitled, resolve_module_access, ModuleAccessContext, Principal};
use docgen_documents::{create_document_authoritative, ensure_phase2_snapshot_authoritative, CreateDocumentRequest};
use docgen_zatca_secrets::ZatcaSecretStore;
use hmac::{Hmac, Mac};
use reqwest::Url;
use serde::Deserialize;
use serde_json::{json, Value};
use sha2::{Digest, Sha256};
use sqlx::{PgPool, Postgres, Row, Transaction};
use uuid::Uuid;

use super::{api_error, business_error_response, selected_business, AppState};

type HmacSha256 = Hmac<Sha256>;
const ENGINE: &str = "rust-zatca-external-integrations-upgrade107";
const TOKEN_TTL_SECONDS: i64 = 900;
const SIGNED_REQUEST_SKEW_SECONDS: i64 = 300;

#[derive(Debug, Deserialize)]
pub struct IntegrationQuery { pub business_id: Option<String> }

#[derive(Debug, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct IntegrationWriteRequest {
    pub business_id: Option<String>,
    pub name: String,
    pub kind: String,
    pub source_system: String,
    pub auth_mode: String,
    pub allowed_branch_id: Uuid,
    pub allowed_egs_id: Option<Uuid>,
    #[serde(default)] pub webhook_enabled: bool,
    pub webhook_destination: Option<String>,
    #[serde(default)] pub auto_submit: bool,
    pub revision: Option<i64>,
}

#[derive(Debug, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct LifecycleRequest { pub business_id: Option<String>, pub action: String, pub revision: i64 }

#[derive(Debug, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct RotateRequest { pub business_id: Option<String>, pub revision: i64 }

#[derive(Debug, Deserialize)]
#[serde(deny_unknown_fields, rename_all = "camelCase")]
pub struct TokenRequest { pub client_id: String, pub client_secret: String, #[serde(default)] pub grant_type: String }

#[derive(Debug, Deserialize)]
#[serde(deny_unknown_fields, rename_all = "camelCase")]
pub struct ExternalInvoiceRequest {
    pub invoice_profile: String,
    pub seller_party_id: Uuid,
    pub buyer_party_id: Option<Uuid>,
    #[serde(default)] pub title: String,
    #[serde(default)] pub document_number: String,
    pub issue_date: Option<NaiveDate>,
    pub due_date: Option<NaiveDate>,
    #[serde(default = "default_currency")] pub currency: String,
    pub input_payload: Value,
}
fn default_currency() -> String { "SAR".into() }

#[derive(Clone)]
struct ExternalPrincipal {
    integration_id: Uuid,
    business_id: Uuid,
    actor_id: i64,
    branch_id: Uuid,
    egs_id: Option<Uuid>,
    client_id: String,
    source_system: String,
    auth_mode: String,
    auto_submit: bool,
}

fn sha256_hex(value: impl AsRef<[u8]>) -> String { format!("{:x}", Sha256::digest(value.as_ref())) }
fn clean(value: &str, max: usize) -> String { value.split_whitespace().collect::<Vec<_>>().join(" ").chars().take(max).collect() }
fn normalize_kind(value: &str) -> Option<&'static str> { match value.trim().to_ascii_lowercase().replace(' ', "_").replace('-', "_").as_str() { "pos"=>Some("pos"), "erp"=>Some("erp"), "ecommerce"|"e_commerce"=>Some("ecommerce"), "custom_api"=>Some("custom_api"), _=>None } }
fn normalize_auth(value: &str) -> Option<&'static str> { match value.trim().to_ascii_lowercase().replace(' ', "_").replace('-', "_").as_str() { "signed_api_key"|"signed_api"=>Some("signed_api_key"), "client_credentials"|"oauth_2.0_client_credentials"|"oauth2_client_credentials"=>Some("client_credentials"), _=>None } }
fn display_kind(value:&str)->&'static str { match value {"pos"=>"POS","erp"=>"ERP","ecommerce"=>"E-commerce",_=>"Custom API"} }
fn display_auth(value:&str)->&'static str { if value=="client_credentials" {"OAuth 2.0 client credentials"} else {"Signed API key"} }
fn display_status(value:&str)->&'static str { match value {"active"=>"Active","degraded"=>"Degraded","paused"=>"Paused","revoked"=>"Revoked",_=>"Draft"} }

async fn management_access(state:&AppState, principal:&Principal, headers:&HeaderMap, business:Option<&str>) -> Result<ModuleAccessContext,Response> {
    let access=resolve_module_access(&state.db,principal,selected_business(headers,business),"zatca").await.map_err(business_error_response)?;
    if !access.has_permission("zatca.integrations.view") { return Err(api_error(StatusCode::FORBIDDEN,"zatca_integrations_view_denied","ZATCA integrations view permission is required.")); }
    Ok(access)
}
fn require_manage(access:&ModuleAccessContext)->Result<(),Response>{if access.has_permission("zatca.integrations.manage"){Ok(())}else{Err(api_error(StatusCode::FORBIDDEN,"zatca_integrations_manage_denied","ZATCA integrations manage permission is required."))}}
fn scope_allowed(access:&ModuleAccessContext, branch:Uuid, egs:Option<Uuid>)->bool{
    if access.broad_scope{return true;}
    let b=branch.to_string(); let branch_ok=access.scopes.iter().any(|s|s.scope_kind=="branch"&&s.scope_target_id==b);
    let egs_ok=match egs{Some(id)=>{let v=id.to_string();access.scopes.iter().any(|s|s.scope_kind=="egs-unit"&&s.scope_target_id==v)},None=>true};
    branch_ok&&egs_ok
}

fn random_client_id(id:Uuid)->String{format!("a2i_{}",id.simple())}
fn random_secret(prefix:&str)->String{format!("{}_{}{}",prefix,Uuid::new_v4().simple(),Uuid::new_v4().simple())}
fn masked_url(raw:&str)->Result<String,String>{
    let url=Url::parse(raw.trim()).map_err(|_|"Webhook destination must be a valid HTTPS URL.".to_string())?;
    if url.scheme()!="https"||url.username()!=""||url.password().is_some(){return Err("Webhook destination must use HTTPS and must not contain embedded credentials.".into());}
    let host=url.host_str().ok_or_else(||"Webhook destination requires a host.".to_string())?;
    let lower=host.to_ascii_lowercase();
    if lower=="localhost"||lower.ends_with(".localhost")||lower.ends_with(".local"){return Err("Webhook destination cannot target local/private hosts.".into());}
    if let Ok(ip)=host.parse::<std::net::IpAddr>() { if ip.is_loopback()||ip.is_unspecified()||ip.is_multicast() || match ip {std::net::IpAddr::V4(v)=>v.is_private()||v.is_link_local(),std::net::IpAddr::V6(v)=>v.is_unique_local()||v.is_unicast_link_local()} {return Err("Webhook destination cannot target private/loopback addresses.".into());} }
    Ok(format!("https://{}{}",host, if url.path()=="/"{"/***"}else{"/***"}))
}

async fn validate_scope(pool:&PgPool,business:&str,branch:Uuid,egs:Option<Uuid>)->Result<(),String>{
    let branch_ok:bool=sqlx::query_scalar("SELECT EXISTS(SELECT 1 FROM zatca_zatcaissuingbranch WHERE id=$1 AND business_id=$2::uuid AND status='active')").bind(branch).bind(business).fetch_one(pool).await.map_err(|e|e.to_string())?;
    if !branch_ok{return Err("Selected issuing branch is not active for this business.".into());}
    if let Some(id)=egs { let ok:bool=sqlx::query_scalar("SELECT EXISTS(SELECT 1 FROM zatca_zatcaintegrationprofile WHERE id=$1 AND business_id=$2::uuid AND issuing_branch_id=$3 AND is_active=TRUE AND environment='production')").bind(id).bind(business).bind(branch).fetch_one(pool).await.map_err(|e|e.to_string())?; if !ok{return Err("Selected EGS is not an active production profile on the selected branch.".into());} }
    Ok(())
}

async fn audit(tx:&mut Transaction<'_,Postgres>, business:&str, integration:Uuid, actor:Option<i64>, action:&str, detail:&str, metadata:Value)->Result<(),sqlx::Error>{
    sqlx::query("INSERT INTO zatca_zatcaintegrationauditevent(id,created_at,updated_at,business_id,integration_id,actor_id,action,detail,request_id,metadata) VALUES($1,NOW(),NOW(),$2::uuid,$3,$4,$5,$6,'',$7)")
        .bind(Uuid::new_v4()).bind(business).bind(integration).bind(actor).bind(action).bind(detail).bind(metadata).execute(&mut **tx).await?; Ok(())
}

async fn state_payload(pool:&PgPool,business:&str,can_manage:bool)->Result<Value,sqlx::Error>{
    let rows=sqlx::query(r#"SELECT i.id,i.name,i.kind,i.source_system,i.status,i.auth_mode,i.client_id,i.credential_fingerprint,i.allowed_branch_id,i.allowed_egs_id,i.idempotency_required,i.webhook_enabled,i.webhook_destination_masked,i.revision,i.metadata,i.last_inbound_at::text AS last_inbound_at,i.last_success_at::text AS last_success_at,i.last_failure_at::text AS last_failure_at,i.credential_rotated_at::text AS credential_rotated_at,i.created_at::text AS created_at,u.username AS created_by FROM zatca_zatcaexternalintegration i LEFT JOIN accounts_user u ON u.id=i.created_by_id WHERE i.business_id=$1::uuid ORDER BY i.created_at DESC"#).bind(business).fetch_all(pool).await?;
    let integrations=rows.iter().map(|r|{let status:String=r.get("status");let kind:String=r.get("kind");let auth:String=r.get("auth_mode");let meta:Value=r.get("metadata");json!({
        "id":r.get::<Uuid,_>("id").to_string(),"name":r.get::<String,_>("name"),"kind":display_kind(&kind),"status":display_status(&status),"sourceSystem":r.get::<String,_>("source_system"),"clientIdMasked":mask_client(&r.get::<String,_>("client_id")),"credentialFingerprint":r.get::<String,_>("credential_fingerprint"),"authMode":display_auth(&auth),"allowedBranchIds":[r.get::<Uuid,_>("allowed_branch_id").to_string()],"allowedEgsIds":r.get::<Option<Uuid>,_>("allowed_egs_id").map(|v|vec![v.to_string()]).unwrap_or_default(),"idempotencyRequired":r.get::<bool,_>("idempotency_required"),"webhookEnabled":r.get::<bool,_>("webhook_enabled"),"webhookDestinationMasked":r.get::<String,_>("webhook_destination_masked"),"lastInboundAt":r.get::<Option<String>,_>("last_inbound_at"),"lastSuccessAt":r.get::<Option<String>,_>("last_success_at"),"lastFailureAt":r.get::<Option<String>,_>("last_failure_at"),"rotationRequestedAt":r.get::<Option<String>,_>("credential_rotated_at"),"createdAt":r.get::<String,_>("created_at"),"createdBy":r.get::<Option<String>,_>("created_by").unwrap_or_else(||"System".into()),"revision":r.get::<i64,_>("revision"),"autoSubmit":meta.get("auto_submit").and_then(Value::as_bool).unwrap_or(false)})}).collect::<Vec<_>>();
    let deliveries=sqlx::query(r#"SELECT d.id,d.integration_id,d.direction,d.event_type,d.reference,d.status,d.idempotency_key_hash,d.http_status,d.attempt_count,d.last_error,d.created_at::text AS created_at,d.completed_at::text AS completed_at FROM zatca_zatcaintegrationdelivery d WHERE d.business_id=$1::uuid ORDER BY d.created_at DESC LIMIT 200"#).bind(business).fetch_all(pool).await?.iter().map(|r|{let direction:String=r.get("direction");let status:String=r.get("status");let key:String=r.get("idempotency_key_hash");json!({"id":r.get::<Uuid,_>("id").to_string(),"integrationId":r.get::<Uuid,_>("integration_id").to_string(),"direction":if direction=="inbound"{"Inbound invoice"}else{"Outbound webhook"},"reference":r.get::<String,_>("reference"),"status":match status.as_str(){"delivered"|"accepted"=>"Delivered","retrying"=>"Retrying",_=>"Failed"},"occurredAt":r.get::<Option<String>,_>("completed_at").unwrap_or_else(||r.get::<String,_>("created_at")),"httpStatus":r.get::<Option<i16>,_>("http_status").map(i32::from),"attempts":r.get::<i32,_>("attempt_count"),"idempotencyKeyMasked":if key.len()>8{format!("{}••••{}",&key[..4],&key[key.len()-4..])}else{"••••".into()},"detail":if r.get::<String,_>("last_error").is_empty(){r.get::<String,_>("event_type")}else{r.get::<String,_>("last_error")}})}).collect::<Vec<_>>();
    let audit_events=sqlx::query(r#"SELECT a.id,a.integration_id,a.action,a.detail,a.created_at::text AS created_at,u.username AS actor FROM zatca_zatcaintegrationauditevent a LEFT JOIN accounts_user u ON u.id=a.actor_id WHERE a.business_id=$1::uuid ORDER BY a.created_at DESC LIMIT 200"#).bind(business).fetch_all(pool).await?.iter().map(|r|{let raw:String=r.get("action");let action=match raw.as_str(){"integration.created"=>"Created","integration.updated"=>"Updated","integration.pause"=>"Paused","integration.resume"=>"Resumed","integration.credential_rotated"=>"Credential rotation requested","integration.revoke"=>"Revoked",_=>"Updated"};json!({"id":r.get::<Uuid,_>("id").to_string(),"integrationId":r.get::<Uuid,_>("integration_id").to_string(),"action":action,"detail":r.get::<String,_>("detail"),"occurredAt":r.get::<String,_>("created_at"),"actor":r.get::<Option<String>,_>("actor").unwrap_or_else(||"System".into())})}).collect::<Vec<_>>();
    Ok(json!({"integrations":integrations,"deliveries":deliveries,"auditEvents":audit_events,"canManage":can_manage,"engine":ENGINE}))
}
fn mask_client(raw:&str)->String{if raw.len()<=12{"••••••••".into()}else{format!("{}••••{}",&raw[..8],&raw[raw.len()-4..])}}

pub async fn list_handler(State(state):State<AppState>,Extension(principal):Extension<Principal>,headers:HeaderMap,Query(q):Query<IntegrationQuery>)->Response{
    let access=match management_access_retained_read(&state,&principal,&headers,q.business_id.as_deref()).await{Ok(v)=>v,Err(r)=>return r};
    match state_payload(&state.db,&access.business.business_id,access.has_permission("zatca.integrations.manage")).await{
        Ok(v)=>Json(v).into_response(),
        Err(e)=>{
            tracing::error!(error=%e, business_id=%access.business.business_id, "ZATCA external integrations query failed");
            api_error(StatusCode::SERVICE_UNAVAILABLE,"zatca_integrations_query_failed","External integrations are unavailable. Retry after the service and database migration checks complete.")
        }
    }
}

pub async fn create_handler(State(state):State<AppState>,Extension(principal):Extension<Principal>,headers:HeaderMap,Json(input):Json<IntegrationWriteRequest>)->Response{
    let access=match management_access(&state,&principal,&headers,input.business_id.as_deref()).await{Ok(v)=>v,Err(r)=>return r}; if let Err(r)=require_manage(&access){return r;}
    if input.auto_submit{return api_error(StatusCode::CONFLICT,"zatca_auto_submit_requires_sdk_workflow","Automatic submission is unavailable until this integration has a durable SDK-validation-to-submission workflow. Disable automatic submission and validate each frozen invoice before sending it.");}
    if !scope_allowed(&access,input.allowed_branch_id,input.allowed_egs_id){return api_error(StatusCode::FORBIDDEN,"zatca_integration_scope_denied","Integration scope must remain inside the operator's assigned branch/EGS scope.");}
    if let Err(e)=validate_scope(&state.db,&access.business.business_id,input.allowed_branch_id,input.allowed_egs_id).await{return api_error(StatusCode::BAD_REQUEST,"zatca_integration_scope_invalid",e);}
    let Some(kind)=normalize_kind(&input.kind) else{return api_error(StatusCode::BAD_REQUEST,"zatca_integration_kind_invalid","Unsupported integration kind.")}; let Some(auth)=normalize_auth(&input.auth_mode) else{return api_error(StatusCode::BAD_REQUEST,"zatca_integration_auth_invalid","Unsupported authentication mode.")};
    let name=clean(&input.name,120);let source=clean(&input.source_system,160);if name.is_empty()||source.is_empty(){return api_error(StatusCode::BAD_REQUEST,"zatca_integration_identity_required","Name and source system are required.");}
    let id=Uuid::new_v4();let client_id=random_client_id(id);let client_secret=random_secret("a2s");let fingerprint=sha256_hex(&client_secret);
    let secrets=match ZatcaSecretStore::from_env(){Ok(v)=>v,Err(e)=>return api_error(StatusCode::SERVICE_UNAVAILABLE,"zatca_integration_secret_store_unavailable",e)};
    let secret_ref=match secrets.write(&access.business.business_id,&id.to_string(),"external_client_secret","txt",&client_secret).await{Ok(v)=>v,Err(e)=>return api_error(StatusCode::SERVICE_UNAVAILABLE,"zatca_integration_secret_write_failed",e)};
    let mut webhook_masked=String::new();let mut webhook_url_ref=String::new();let mut webhook_secret_ref=String::new();let mut webhook_secret=String::new();let mut webhook_fp=String::new();
    if input.webhook_enabled{let Some(raw)=input.webhook_destination.as_deref().filter(|v|!v.trim().is_empty()) else{return api_error(StatusCode::BAD_REQUEST,"zatca_webhook_destination_required","Webhook destination is required when webhooks are enabled.")};webhook_masked=match masked_url(raw){Ok(v)=>v,Err(e)=>return api_error(StatusCode::BAD_REQUEST,"zatca_webhook_destination_invalid",e)};webhook_url_ref=match secrets.write(&access.business.business_id,&id.to_string(),"external_webhook_url","txt",raw.trim()).await{Ok(v)=>v,Err(e)=>return api_error(StatusCode::SERVICE_UNAVAILABLE,"zatca_webhook_secret_write_failed",e)};webhook_secret=random_secret("a2wh");webhook_fp=sha256_hex(&webhook_secret);webhook_secret_ref=match secrets.write(&access.business.business_id,&id.to_string(),"external_webhook_secret","txt",&webhook_secret).await{Ok(v)=>v,Err(e)=>return api_error(StatusCode::SERVICE_UNAVAILABLE,"zatca_webhook_secret_write_failed",e)};}
    let mut tx=match state.db.begin().await{Ok(v)=>v,Err(e)=>return api_error(StatusCode::SERVICE_UNAVAILABLE,"zatca_integration_transaction_failed",e)};
    let metadata=json!({"auto_submit":input.auto_submit,"authority":"upgrade107"});
    let result=sqlx::query(r#"INSERT INTO zatca_zatcaexternalintegration(id,created_at,updated_at,business_id,allowed_branch_id,allowed_egs_id,created_by_id,name,normalized_name,kind,source_system,status,auth_mode,client_id,credential_secret_reference,credential_fingerprint,credential_generation,idempotency_required,webhook_enabled,webhook_url_reference,webhook_destination_masked,webhook_secret_reference,webhook_secret_fingerprint,revision,metadata) VALUES($1,NOW(),NOW(),$2::uuid,$3,$4,$5,$6,$7,$8,$9,'active',$10,$11,$12,$13,1,TRUE,$14,$15,$16,$17,$18,1,$19)"#).bind(id).bind(&access.business.business_id).bind(input.allowed_branch_id).bind(input.allowed_egs_id).bind(principal.user_id).bind(&name).bind(name.to_lowercase()).bind(kind).bind(&source).bind(auth).bind(&client_id).bind(&secret_ref).bind(&fingerprint).bind(input.webhook_enabled).bind(&webhook_url_ref).bind(&webhook_masked).bind(&webhook_secret_ref).bind(&webhook_fp).bind(metadata).execute(&mut *tx).await;
    if let Err(e)=result{return api_error(StatusCode::CONFLICT,"zatca_integration_create_failed",e);}
    if let Err(e)=audit(&mut tx,&access.business.business_id,id,Some(principal.user_id),"integration.created","External integration created with server-owned credentials.",json!({"branchId":input.allowed_branch_id,"egsId":input.allowed_egs_id,"authMode":auth,"webhookEnabled":input.webhook_enabled,"autoSubmit":input.auto_submit})).await{return api_error(StatusCode::SERVICE_UNAVAILABLE,"zatca_integration_audit_failed",e);}
    if let Err(e)=tx.commit().await{return api_error(StatusCode::SERVICE_UNAVAILABLE,"zatca_integration_commit_failed",e);}
    (StatusCode::CREATED,Json(json!({"state":state_payload(&state.db,&access.business.business_id,true).await.ok(),"issuedCredential":{"clientId":client_id,"clientSecret":client_secret,"webhookSecret":if webhook_secret.is_empty(){Value::Null}else{Value::String(webhook_secret)}},"oneTimeSecret":true,"engine":ENGINE}))).into_response()
}

pub async fn update_handler(State(state):State<AppState>,Extension(principal):Extension<Principal>,headers:HeaderMap,Path(id):Path<Uuid>,Json(input):Json<IntegrationWriteRequest>)->Response{
    let access=match management_access(&state,&principal,&headers,input.business_id.as_deref()).await{Ok(v)=>v,Err(r)=>return r};if let Err(r)=require_manage(&access){return r;}if input.revision.unwrap_or(0)<=0{return api_error(StatusCode::BAD_REQUEST,"zatca_integration_revision_required","Current integration revision is required.");}
    if input.auto_submit{return api_error(StatusCode::CONFLICT,"zatca_auto_submit_requires_sdk_workflow","Automatic submission is unavailable until this integration has a durable SDK-validation-to-submission workflow. Disable automatic submission and validate each frozen invoice before sending it.");}
    if !scope_allowed(&access,input.allowed_branch_id,input.allowed_egs_id){return api_error(StatusCode::FORBIDDEN,"zatca_integration_scope_denied","Integration scope must remain inside the operator scope.");}if let Err(e)=validate_scope(&state.db,&access.business.business_id,input.allowed_branch_id,input.allowed_egs_id).await{return api_error(StatusCode::BAD_REQUEST,"zatca_integration_scope_invalid",e);}
    let Some(kind)=normalize_kind(&input.kind) else{return api_error(StatusCode::BAD_REQUEST,"zatca_integration_kind_invalid","Unsupported integration kind.")};let Some(auth)=normalize_auth(&input.auth_mode) else{return api_error(StatusCode::BAD_REQUEST,"zatca_integration_auth_invalid","Unsupported authentication mode.")};let name=clean(&input.name,120);let source=clean(&input.source_system,160);
    let prior=match sqlx::query("SELECT status,auth_mode,webhook_enabled,webhook_url_reference,webhook_destination_masked,webhook_secret_reference,webhook_secret_fingerprint,metadata FROM zatca_zatcaexternalintegration WHERE id=$1 AND business_id=$2::uuid").bind(id).bind(&access.business.business_id).fetch_optional(&state.db).await{Ok(Some(v))=>v,Ok(None)=>return api_error(StatusCode::NOT_FOUND,"zatca_integration_not_found","External integration not found."),Err(e)=>return api_error(StatusCode::SERVICE_UNAVAILABLE,"zatca_integration_query_failed",e)};
    let status:String=prior.get("status");if status=="revoked"{return api_error(StatusCode::CONFLICT,"zatca_integration_revoked","Revoked integrations are terminal; create a replacement client.");}
    let prior_auth:String=prior.get("auth_mode");let prior_enabled:bool=prior.get("webhook_enabled");let mut url_ref:String=prior.get("webhook_url_reference");let mut masked:String=prior.get("webhook_destination_masked");let mut wh_secret_ref:String=prior.get("webhook_secret_reference");let mut wh_fp:String=prior.get("webhook_secret_fingerprint");let mut issued_wh:Option<String>=None;
    let secrets=match ZatcaSecretStore::from_env(){Ok(v)=>v,Err(e)=>return api_error(StatusCode::SERVICE_UNAVAILABLE,"zatca_integration_secret_store_unavailable",e)};
    if input.webhook_enabled{if let Some(raw)=input.webhook_destination.as_deref().filter(|v|!v.trim().is_empty()&&!v.contains('•')){masked=match masked_url(raw){Ok(v)=>v,Err(e)=>return api_error(StatusCode::BAD_REQUEST,"zatca_webhook_destination_invalid",e)};url_ref=match secrets.write(&access.business.business_id,&id.to_string(),"external_webhook_url","txt",raw.trim()).await{Ok(v)=>v,Err(e)=>return api_error(StatusCode::SERVICE_UNAVAILABLE,"zatca_webhook_secret_write_failed",e)};}else if !prior_enabled&&url_ref.is_empty(){return api_error(StatusCode::BAD_REQUEST,"zatca_webhook_destination_required","A new HTTPS webhook destination is required when enabling webhooks.");}if wh_secret_ref.is_empty(){let raw=random_secret("a2wh");wh_fp=sha256_hex(&raw);wh_secret_ref=match secrets.write(&access.business.business_id,&id.to_string(),"external_webhook_secret","txt",&raw).await{Ok(v)=>v,Err(e)=>return api_error(StatusCode::SERVICE_UNAVAILABLE,"zatca_webhook_secret_write_failed",e)};issued_wh=Some(raw);}}
    let old_meta:Value=prior.get("metadata");let mut meta=old_meta.as_object().cloned().unwrap_or_default();meta.insert("auto_submit".into(),Value::Bool(input.auto_submit));meta.insert("authority".into(),Value::String("upgrade107".into()));
    let mut tx=match state.db.begin().await{Ok(v)=>v,Err(e)=>return api_error(StatusCode::SERVICE_UNAVAILABLE,"zatca_integration_transaction_failed",e)};
    let done=match sqlx::query(r#"UPDATE zatca_zatcaexternalintegration SET name=$3,normalized_name=$4,kind=$5,source_system=$6,auth_mode=$7,allowed_branch_id=$8,allowed_egs_id=$9,webhook_enabled=$10,webhook_url_reference=$11,webhook_destination_masked=$12,webhook_secret_reference=$13,webhook_secret_fingerprint=$14,metadata=$15,revision=revision+1,updated_at=NOW() WHERE id=$1 AND business_id=$2::uuid AND revision=$16 AND status<>'revoked'"#).bind(id).bind(&access.business.business_id).bind(&name).bind(name.to_lowercase()).bind(kind).bind(&source).bind(auth).bind(input.allowed_branch_id).bind(input.allowed_egs_id).bind(input.webhook_enabled).bind(&url_ref).bind(&masked).bind(&wh_secret_ref).bind(&wh_fp).bind(Value::Object(meta)).bind(input.revision.unwrap()).execute(&mut *tx).await{Ok(v)=>v,Err(e)=>return api_error(StatusCode::CONFLICT,"zatca_integration_update_failed",e)};
    if done.rows_affected()!=1{return api_error(StatusCode::CONFLICT,"zatca_integration_revision_conflict","Integration changed or was revoked. Refresh before saving.");}
    if prior_auth!=auth{if let Err(e)=sqlx::query("UPDATE zatca_zatcaintegrationaccesstoken SET revoked_at=COALESCE(revoked_at,NOW()),updated_at=NOW() WHERE integration_id=$1 AND revoked_at IS NULL").bind(id).execute(&mut *tx).await{return api_error(StatusCode::SERVICE_UNAVAILABLE,"zatca_integration_token_revoke_failed",e);}}
    if let Err(e)=audit(&mut tx,&access.business.business_id,id,Some(principal.user_id),"integration.updated","External integration configuration updated.",json!({"fromAuthMode":prior_auth,"toAuthMode":auth,"webhookEnabled":input.webhook_enabled,"autoSubmit":input.auto_submit})).await{return api_error(StatusCode::SERVICE_UNAVAILABLE,"zatca_integration_audit_failed",e);}if let Err(e)=tx.commit().await{return api_error(StatusCode::SERVICE_UNAVAILABLE,"zatca_integration_commit_failed",e);}
    Json(json!({"state":state_payload(&state.db,&access.business.business_id,true).await.ok(),"issuedWebhookSecret":issued_wh,"engine":ENGINE})).into_response()
}

pub async fn lifecycle_handler(State(state):State<AppState>,Extension(principal):Extension<Principal>,headers:HeaderMap,Path(id):Path<Uuid>,Json(input):Json<LifecycleRequest>)->Response{
    let access=match management_access(&state,&principal,&headers,input.business_id.as_deref()).await{Ok(v)=>v,Err(r)=>return r};if let Err(r)=require_manage(&access){return r;}let action=input.action.trim().to_ascii_lowercase();let target=match action.as_str(){"pause"=>"paused","resume"=>"active","revoke"=>"revoked",_=>return api_error(StatusCode::BAD_REQUEST,"zatca_integration_lifecycle_invalid","Use pause, resume, or revoke.")};
    let mut tx=match state.db.begin().await{Ok(v)=>v,Err(e)=>return api_error(StatusCode::SERVICE_UNAVAILABLE,"zatca_integration_transaction_failed",e)};let result=sqlx::query("UPDATE zatca_zatcaexternalintegration SET status=$3,revoked_at=CASE WHEN $3='revoked' THEN NOW() ELSE revoked_at END,revision=revision+1,updated_at=NOW() WHERE id=$1 AND business_id=$2::uuid AND revision=$4 AND status<>'revoked'").bind(id).bind(&access.business.business_id).bind(target).bind(input.revision).execute(&mut *tx).await;let done=match result{Ok(v)=>v,Err(e)=>return api_error(StatusCode::CONFLICT,"zatca_integration_lifecycle_failed",e)};if done.rows_affected()!=1{return api_error(StatusCode::CONFLICT,"zatca_integration_revision_conflict","Integration changed or is already revoked.");}if target=="revoked"{if let Err(e)=sqlx::query("UPDATE zatca_zatcaintegrationaccesstoken SET revoked_at=COALESCE(revoked_at,NOW()),updated_at=NOW() WHERE integration_id=$1 AND revoked_at IS NULL").bind(id).execute(&mut *tx).await{return api_error(StatusCode::SERVICE_UNAVAILABLE,"zatca_integration_token_revoke_failed",e);}}
    if let Err(e)=audit(&mut tx,&access.business.business_id,id,Some(principal.user_id),&format!("integration.{action}"),"External integration lifecycle changed.",json!({"targetStatus":target})).await{return api_error(StatusCode::SERVICE_UNAVAILABLE,"zatca_integration_audit_failed",e);}if let Err(e)=tx.commit().await{return api_error(StatusCode::SERVICE_UNAVAILABLE,"zatca_integration_commit_failed",e);}match state_payload(&state.db,&access.business.business_id,true).await{Ok(v)=>Json(v).into_response(),Err(e)=>api_error(StatusCode::SERVICE_UNAVAILABLE,"zatca_integrations_query_failed",e)}
}

pub async fn rotate_handler(State(state):State<AppState>,Extension(principal):Extension<Principal>,headers:HeaderMap,Path(id):Path<Uuid>,Json(input):Json<RotateRequest>)->Response{
    let access=match management_access(&state,&principal,&headers,input.business_id.as_deref()).await{Ok(v)=>v,Err(r)=>return r};if let Err(r)=require_manage(&access){return r;}let secret=random_secret("a2s");let fp=sha256_hex(&secret);let store=match ZatcaSecretStore::from_env(){Ok(v)=>v,Err(e)=>return api_error(StatusCode::SERVICE_UNAVAILABLE,"zatca_integration_secret_store_unavailable",e)};let secret_ref=match store.write(&access.business.business_id,&id.to_string(),"external_client_secret","txt",&secret).await{Ok(v)=>v,Err(e)=>return api_error(StatusCode::SERVICE_UNAVAILABLE,"zatca_integration_secret_write_failed",e)};
    let mut tx=match state.db.begin().await{Ok(v)=>v,Err(e)=>return api_error(StatusCode::SERVICE_UNAVAILABLE,"zatca_integration_transaction_failed",e)};let done=match sqlx::query("UPDATE zatca_zatcaexternalintegration SET credential_secret_reference=$3,credential_fingerprint=$4,credential_generation=credential_generation+1,credential_rotated_at=NOW(),revision=revision+1,updated_at=NOW() WHERE id=$1 AND business_id=$2::uuid AND revision=$5 AND status<>'revoked'").bind(id).bind(&access.business.business_id).bind(&secret_ref).bind(&fp).bind(input.revision).execute(&mut *tx).await{Ok(v)=>v,Err(e)=>return api_error(StatusCode::CONFLICT,"zatca_integration_rotation_failed",e)};if done.rows_affected()!=1{return api_error(StatusCode::CONFLICT,"zatca_integration_revision_conflict","Integration changed or is revoked.");}if let Err(e)=sqlx::query("UPDATE zatca_zatcaintegrationaccesstoken SET revoked_at=COALESCE(revoked_at,NOW()),updated_at=NOW() WHERE integration_id=$1 AND revoked_at IS NULL").bind(id).execute(&mut *tx).await{return api_error(StatusCode::SERVICE_UNAVAILABLE,"zatca_integration_token_revoke_failed",e);}if let Err(e)=audit(&mut tx,&access.business.business_id,id,Some(principal.user_id),"integration.credential_rotated","External client credential rotated; prior access tokens revoked.",json!({"fingerprint":fp})).await{return api_error(StatusCode::SERVICE_UNAVAILABLE,"zatca_integration_audit_failed",e);}if let Err(e)=tx.commit().await{return api_error(StatusCode::SERVICE_UNAVAILABLE,"zatca_integration_commit_failed",e);}Json(json!({"clientSecret":secret,"credentialFingerprint":fp,"oneTimeSecret":true,"engine":ENGINE})).into_response()
}

async fn load_external_by_client(pool:&PgPool,client:&str)->Result<Option<(ExternalPrincipal,String,String)>,sqlx::Error>{
    let row=sqlx::query(r#"SELECT id,business_id,created_by_id,allowed_branch_id,allowed_egs_id,client_id,source_system,auth_mode,credential_secret_reference,credential_fingerprint,metadata FROM zatca_zatcaexternalintegration WHERE client_id=$1 AND status='active'"#).bind(client).fetch_optional(pool).await?;Ok(row.map(|r|{let m:Value=r.get("metadata");(ExternalPrincipal{integration_id:r.get("id"),business_id:r.get("business_id"),actor_id:r.get("created_by_id"),branch_id:r.get("allowed_branch_id"),egs_id:r.get("allowed_egs_id"),client_id:r.get("client_id"),source_system:r.get("source_system"),auth_mode:r.get("auth_mode"),auto_submit:m.get("auto_submit").and_then(Value::as_bool).unwrap_or(false)},r.get("credential_secret_reference"),r.get("credential_fingerprint"))}))
}

pub async fn token_handler(State(state):State<AppState>,Json(input):Json<TokenRequest>)->Response{
    if !input.grant_type.is_empty()&&input.grant_type!="client_credentials"{return api_error(StatusCode::BAD_REQUEST,"invalid_grant","Only client_credentials is supported.");}let Some((ext,secret_ref,fingerprint))=(match load_external_by_client(&state.db,input.client_id.trim()).await{Ok(v)=>v,Err(e)=>return api_error(StatusCode::SERVICE_UNAVAILABLE,"integration_auth_unavailable",e)}) else{return api_error(StatusCode::UNAUTHORIZED,"invalid_client","Client credentials are invalid.")};if ext.auth_mode!="client_credentials"{return api_error(StatusCode::UNAUTHORIZED,"invalid_client","This integration is not configured for client-credentials authentication.");}
    let store=match ZatcaSecretStore::from_env(){Ok(v)=>v,Err(_)=>return api_error(StatusCode::SERVICE_UNAVAILABLE,"integration_auth_unavailable","Credential store unavailable.")};let stored=match store.read(&secret_ref).await{Ok(v)=>v,Err(_)=>return api_error(StatusCode::UNAUTHORIZED,"invalid_client","Client credentials are invalid.")};if sha256_hex(input.client_secret.as_bytes())!=fingerprint||stored!=input.client_secret{return api_error(StatusCode::UNAUTHORIZED,"invalid_client","Client credentials are invalid.");}
    let token=random_secret("a2t");let hash=sha256_hex(&token);let id=Uuid::new_v4();let result=sqlx::query("INSERT INTO zatca_zatcaintegrationaccesstoken(id,created_at,updated_at,integration_id,token_hash,credential_generation,expires_at,metadata) SELECT $1,NOW(),NOW(),id,$2,credential_generation,NOW()+INTERVAL '15 minutes','{}'::jsonb FROM zatca_zatcaexternalintegration WHERE id=$3 AND status='active'").bind(id).bind(hash).bind(ext.integration_id).execute(&state.db).await;if let Err(e)=result{return api_error(StatusCode::SERVICE_UNAVAILABLE,"integration_token_issue_failed",e);}Json(json!({"access_token":token,"token_type":"Bearer","expires_in":TOKEN_TTL_SECONDS,"scope":"zatca.invoice.create","engine":ENGINE})).into_response()
}

async fn authenticate_external(pool:&PgPool,headers:&HeaderMap,body:&[u8],idempotency:&str)->Result<ExternalPrincipal,Response>{
    if let Some(raw)=headers.get(AUTHORIZATION).and_then(|v|v.to_str().ok()).and_then(|v|v.strip_prefix("Bearer ")){let hash=sha256_hex(raw.trim());let row=sqlx::query(r#"SELECT i.id,i.business_id,i.created_by_id,i.allowed_branch_id,i.allowed_egs_id,i.client_id,i.source_system,i.auth_mode,i.metadata,t.id AS token_id FROM zatca_zatcaintegrationaccesstoken t JOIN zatca_zatcaexternalintegration i ON i.id=t.integration_id WHERE t.token_hash=$1 AND t.revoked_at IS NULL AND t.expires_at>NOW() AND t.credential_generation=i.credential_generation AND i.status='active' AND i.auth_mode='client_credentials'"#).bind(hash).fetch_optional(pool).await.map_err(|e|api_error(StatusCode::SERVICE_UNAVAILABLE,"integration_auth_unavailable",e))?;let Some(r)=row else{return Err(api_error(StatusCode::UNAUTHORIZED,"invalid_token","Access token is invalid or expired."))};let token_id:Uuid=r.get("token_id");let _=sqlx::query("UPDATE zatca_zatcaintegrationaccesstoken SET last_used_at=NOW(),updated_at=NOW() WHERE id=$1").bind(token_id).execute(pool).await;let m:Value=r.get("metadata");return Ok(ExternalPrincipal{integration_id:r.get("id"),business_id:r.get("business_id"),actor_id:r.get("created_by_id"),branch_id:r.get("allowed_branch_id"),egs_id:r.get("allowed_egs_id"),client_id:r.get("client_id"),source_system:r.get("source_system"),auth_mode:r.get("auth_mode"),auto_submit:m.get("auto_submit").and_then(Value::as_bool).unwrap_or(false)});}
    let client=headers.get("x-a2-client-id").and_then(|v|v.to_str().ok()).unwrap_or("").trim();let ts=headers.get("x-a2-timestamp").and_then(|v|v.to_str().ok()).unwrap_or("").trim();let sig=headers.get("x-a2-signature").and_then(|v|v.to_str().ok()).unwrap_or("").trim();if client.is_empty()||ts.is_empty()||sig.is_empty(){return Err(api_error(StatusCode::UNAUTHORIZED,"integration_signature_required","Use a Bearer token or signed-client headers."));}
    let stamp:i64=ts.parse().map_err(|_|api_error(StatusCode::UNAUTHORIZED,"integration_signature_invalid","Signed request timestamp is invalid."))?;if (Utc::now().timestamp()-stamp).abs()>SIGNED_REQUEST_SKEW_SECONDS{return Err(api_error(StatusCode::UNAUTHORIZED,"integration_signature_expired","Signed request timestamp is outside the five-minute acceptance window."));}
    let Some((ext,secret_ref,_))=load_external_by_client(pool,client).await.map_err(|e|api_error(StatusCode::SERVICE_UNAVAILABLE,"integration_auth_unavailable",e))? else{return Err(api_error(StatusCode::UNAUTHORIZED,"integration_signature_invalid","Signed client is invalid."))};if ext.auth_mode!="signed_api_key"{return Err(api_error(StatusCode::UNAUTHORIZED,"integration_signature_invalid","Integration is not configured for signed API-key authentication."));}
    let store=ZatcaSecretStore::from_env().map_err(|_|api_error(StatusCode::SERVICE_UNAVAILABLE,"integration_auth_unavailable","Credential store unavailable."))?;let secret=store.read(&secret_ref).await.map_err(|_|api_error(StatusCode::UNAUTHORIZED,"integration_signature_invalid","Signed client is invalid."))?;let canonical=format!("{}.{}.{}",ts,idempotency,sha256_hex(body));let provided=hex::decode(sig).map_err(|_|api_error(StatusCode::UNAUTHORIZED,"integration_signature_invalid","Signature must be lowercase/uppercase hex HMAC-SHA256."))?;let mut mac=HmacSha256::new_from_slice(secret.as_bytes()).map_err(|_|api_error(StatusCode::SERVICE_UNAVAILABLE,"integration_auth_unavailable","Could not initialize signature verifier."))?;mac.update(canonical.as_bytes());mac.verify_slice(&provided).map_err(|_|api_error(StatusCode::UNAUTHORIZED,"integration_signature_invalid","Signed request authentication failed."))?;Ok(ext)
}

async fn resolve_egs(pool:&PgPool,ext:&ExternalPrincipal)->Result<Uuid,String>{
    if let Some(id)=ext.egs_id{let ok:bool=sqlx::query_scalar("SELECT EXISTS(SELECT 1 FROM zatca_zatcaintegrationprofile WHERE id=$1 AND business_id=$2 AND issuing_branch_id=$3 AND environment='production' AND is_active=TRUE AND phase2_enabled=TRUE AND onboarding_status='enabled' AND transport_mode='live')").bind(id).bind(ext.business_id).bind(ext.branch_id).fetch_one(pool).await.map_err(|e|e.to_string())?;return if ok{Ok(id)}else{Err("The integration-bound EGS is no longer eligible for production submission.".into())};}
    let ids=sqlx::query_scalar::<_,Uuid>("SELECT id FROM zatca_zatcaintegrationprofile WHERE business_id=$1 AND issuing_branch_id=$2 AND environment='production' AND is_active=TRUE AND phase2_enabled=TRUE AND onboarding_status='enabled' AND transport_mode='live' ORDER BY created_at LIMIT 2").bind(ext.business_id).bind(ext.branch_id).fetch_all(pool).await.map_err(|e|e.to_string())?;match ids.as_slice(){[id]=>Ok(*id),[]=>Err("No eligible production EGS exists for the integration branch.".into()),_=>Err("More than one eligible EGS exists for this branch; bind the integration to a specific EGS before accepting invoices.".into())}
}

pub async fn invoice_ingress_handler(State(state):State<AppState>,headers:HeaderMap,body:Bytes)->Response{
    let idempotency=headers.get("idempotency-key").or_else(||headers.get("x-idempotency-key")).and_then(|v|v.to_str().ok()).unwrap_or("").trim().to_owned();if idempotency.len()<8||idempotency.len()>200{return api_error(StatusCode::BAD_REQUEST,"integration_idempotency_required","Idempotency-Key of 8–200 characters is required.");}
    let ext=match authenticate_external(&state.db,&headers,&body,&idempotency).await{Ok(v)=>v,Err(r)=>return r};if ext.auto_submit{return api_error(StatusCode::CONFLICT,"zatca_auto_submit_requires_sdk_workflow","This integration still has automatic submission enabled. Disable it before sending another invoice; the operator must validate its frozen snapshot with the official SDK before ZATCA submission.");}let entitled=match business_module_commercially_entitled(&state.db,&ext.business_id.to_string(),"zatca").await{Ok(v)=>v,Err(e)=>return api_error(StatusCode::SERVICE_UNAVAILABLE,"integration_entitlement_unavailable",e)};if !entitled{return api_error(StatusCode::PAYMENT_REQUIRED,"zatca_plan_required","The integration business does not currently have active ZATCA entitlement.");}
    let request:ExternalInvoiceRequest=match serde_json::from_slice(&body){Ok(v)=>v,Err(e)=>return api_error(StatusCode::BAD_REQUEST,"integration_invoice_invalid",format!("Invalid/unsupported invoice payload: {e}"))};if !request.input_payload.is_object(){return api_error(StatusCode::BAD_REQUEST,"integration_invoice_payload_invalid","inputPayload must be a JSON object.");}let profile=request.invoice_profile.trim().to_ascii_lowercase();if !matches!(profile.as_str(),"standard"|"simplified"){return api_error(StatusCode::BAD_REQUEST,"integration_invoice_profile_invalid","invoiceProfile must be standard or simplified.");}if profile=="standard"&&request.buyer_party_id.is_none(){return api_error(StatusCode::BAD_REQUEST,"integration_buyer_required","Standard/B2B Phase 2 invoices require buyerPartyId.");}
    let key_hash=sha256_hex(idempotency.as_bytes());if let Ok(Some(row))=sqlx::query("SELECT id,document_id,status,response_payload FROM zatca_zatcaintegrationdelivery WHERE integration_id=$1 AND direction='inbound' AND idempotency_key_hash=$2").bind(ext.integration_id).bind(&key_hash).fetch_optional(&state.db).await{let document:Option<Uuid>=row.get("document_id");return (StatusCode::OK,Json(json!({"replayed":true,"deliveryId":row.get::<Uuid,_>("id"),"documentId":document,"status":row.get::<String,_>("status"),"response":row.get::<Value,_>("response_payload"),"engine":ENGINE}))).into_response();}
    let egs=match resolve_egs(&state.db,&ext).await{Ok(v)=>v,Err(e)=>return api_error(StatusCode::CONFLICT,"integration_egs_unavailable",e)};let definition=match sqlx::query_scalar::<_,Uuid>("SELECT id FROM documents_documentdefinition WHERE code='vat_invoice' AND is_enabled=TRUE LIMIT 1").fetch_optional(&state.db).await{Ok(Some(v))=>v,Ok(None)=>return api_error(StatusCode::SERVICE_UNAVAILABLE,"vat_invoice_definition_missing","VAT invoice definition is unavailable."),Err(e)=>return api_error(StatusCode::SERVICE_UNAVAILABLE,"vat_invoice_definition_query_failed",e)};
    let stable_key=format!("external:{}:{}",ext.integration_id,key_hash);let metadata=json!({"external_integration_id":ext.integration_id,"external_source_system":ext.source_system,"external_source_reference":idempotency,"branch_id":ext.branch_id,"zatca_profile_id":egs,"runtime_owner":"rust","external_ingress_authority":"upgrade107"});let create=CreateDocumentRequest{definition,template_version:None,seller_party:Some(request.seller_party_id),buyer_party:request.buyer_party_id,title:request.title,document_number:request.document_number,issue_date:request.issue_date,due_date:request.due_date,currency:request.currency,input_payload:request.input_payload,ui_state:json!({"externalIntegrationId":ext.integration_id}),metadata,output_preference:None,workspace_area:Some("phase2".into()),phase2_lane:Some(if profile=="simplified"{"b2c"}else{"b2b"}.into()),zatca_environment:Some("production".into()),document_mode:Some("zatca_phase2_production".into()),invoice_profile:Some(profile.clone()),allow_phase2_correction:false};
    let document=match create_document_authoritative(&state.db,ext.business_id,ext.actor_id,create,&stable_key,true).await{Ok(v)=>v,Err(e)=>return api_error(StatusCode::UNPROCESSABLE_ENTITY,"integration_document_create_failed",e)};let document_id=match document.get("id").and_then(Value::as_str).and_then(|s|Uuid::parse_str(s).ok()){Some(v)=>v,None=>return api_error(StatusCode::INTERNAL_SERVER_ERROR,"integration_document_id_missing","Created document did not return a valid id.")};if let Err(e)=ensure_phase2_snapshot_authoritative(&state.db,ext.business_id,ext.actor_id,document_id,Some(egs),None).await{return api_error(StatusCode::UNPROCESSABLE_ENTITY,"integration_snapshot_failed",e)};let delivery_id=Uuid::new_v4();let payload_hash=sha256_hex(&body);
    let response=json!({"documentId":document_id,"profileId":egs,"branchId":ext.branch_id,"autoSubmit":ext.auto_submit});let inserted=match sqlx::query(r#"INSERT INTO zatca_zatcaintegrationdelivery(id,created_at,updated_at,business_id,integration_id,document_id,direction,event_type,reference,status,idempotency_key_hash,payload_sha256,request_payload,response_payload,attempt_count,metadata,completed_at) VALUES($1,NOW(),NOW(),$2,$3,$4,'inbound','invoice.accepted',$5,'accepted',$6,$7,$8,$9,1,$10,NOW()) ON CONFLICT(integration_id,direction,idempotency_key_hash) DO NOTHING"#).bind(delivery_id).bind(ext.business_id).bind(ext.integration_id).bind(document_id).bind(clean(&idempotency,180)).bind(&key_hash).bind(payload_hash).bind(serde_json::from_slice::<Value>(&body).unwrap_or_else(|_|json!({}))).bind(&response).bind(json!({"clientId":ext.client_id,"authMode":ext.auth_mode,"authority":"upgrade107"})).execute(&state.db).await{Ok(v)=>v,Err(e)=>return api_error(StatusCode::SERVICE_UNAVAILABLE,"integration_delivery_evidence_failed",e)};let _=sqlx::query("UPDATE zatca_zatcaexternalintegration SET last_inbound_at=NOW(),updated_at=NOW() WHERE id=$1").bind(ext.integration_id).execute(&state.db).await;
    let submit_receipt=Value::Null;
    (StatusCode::ACCEPTED,Json(json!({"replayed":inserted.rows_affected()==0,"deliveryId":delivery_id,"documentId":document_id,"submission":submit_receipt,"engine":ENGINE}))).into_response()
}


// Historical GET paths keep strict command resolvers separate.
async fn management_access_retained_read(state:&AppState, principal:&Principal, headers:&HeaderMap, business:Option<&str>) -> Result<ModuleAccessContext,Response> {
    let access=resolve_module_read_access(&state.db,principal,selected_business(headers,business),"zatca").await.map_err(business_error_response)?;
    if !access.has_permission("zatca.integrations.view") { return Err(api_error(StatusCode::FORBIDDEN,"zatca_integrations_view_denied","ZATCA integrations view permission is required.")); }
    Ok(access)
}
