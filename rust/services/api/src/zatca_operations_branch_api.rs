use docgen_auth::resolve_module_read_access;
use axum::{
    extract::{Extension, Path, Query, State},
    http::{HeaderMap, StatusCode},
    response::{IntoResponse, Response},
    Json,
};
use docgen_auth::{resolve_module_access, ModuleAccessContext, Principal};
use serde::Deserialize;
use serde_json::{json, Value};
use sqlx::{Executor, PgPool, Postgres, Row};
use uuid::Uuid;

use super::{api_error, business_error_response, selected_business, AppState};

const OPERATIONS_ENGINE: &str = "rust-zatca-operations-upgrade106";
const BRANCH_ENGINE: &str = "postgres-zatca-branch-upgrade106";

#[derive(Debug, Deserialize)]
pub struct OperationsQuery {
    pub business_id: Option<String>,
    pub profile_id: Option<String>,
    pub page: Option<i64>,
    pub page_size: Option<i64>,
}

#[derive(Debug, Deserialize)]
pub struct BranchQuery {
    pub business_id: Option<String>,
    pub include_retired: Option<bool>,
}

#[derive(Debug, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct BranchWriteRequest {
    pub business_id: Option<String>,
    pub code: String,
    pub name: String,
    #[serde(default)] pub address_line1: String,
    #[serde(default)] pub address_line2: String,
    #[serde(default)] pub building_number: String,
    #[serde(default)] pub district: String,
    #[serde(default)] pub city: String,
    #[serde(default)] pub postal_code: String,
    #[serde(default = "default_country")] pub country_code: String,
    #[serde(default)] pub seller_id_type: String,
    #[serde(default)] pub seller_id: String,
    #[serde(default)] pub is_default: bool,
    pub revision: Option<i64>,
}

#[derive(Debug, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct BranchLifecycleRequest {
    pub business_id: Option<String>,
    pub action: String,
    pub revision: i64,
}

#[derive(Debug, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct AlertAcknowledgeRequest {
    pub business_id: Option<String>,
    #[serde(default)] pub note: String,
}

fn default_country() -> String { "SA".into() }

async fn access_for_zatca(
    state: &AppState,
    principal: &Principal,
    headers: &HeaderMap,
    query_business: Option<&str>,
) -> Result<ModuleAccessContext, Response> {
    let access = resolve_module_access(&state.db, principal, selected_business(headers, query_business), "zatca")
        .await
        .map_err(business_error_response)?;
    if !access.has_permission("zatca.view") {
        return Err(api_error(StatusCode::FORBIDDEN, "zatca_view_denied", "ZATCA view permission is required."));
    }
    Ok(access)
}

fn scope_values(access: &ModuleAccessContext) -> (Vec<String>, Vec<String>) {
    if access.broad_scope { return (Vec::new(), Vec::new()); }
    let branches = access.scopes.iter().filter(|s| s.scope_kind == "branch").map(|s| s.scope_target_id.clone()).collect();
    let devices = access.scopes.iter().filter(|s| s.scope_kind == "egs-unit").map(|s| s.scope_target_id.clone()).collect();
    (branches, devices)
}

fn clean(value: &str, max: usize) -> String { value.split_whitespace().collect::<Vec<_>>().join(" ").chars().take(max).collect() }
fn lower(value: &str) -> String { clean(value, 64).to_lowercase() }

fn branch_row(row: &sqlx::postgres::PgRow) -> Value {
    json!({
        "id": row.get::<Uuid,_>("id").to_string(),
        "code": row.get::<String,_>("code"),
        "name": row.get::<String,_>("name"),
        "addressLine1": row.get::<String,_>("address_line1"),
        "addressLine2": row.get::<String,_>("address_line2"),
        "buildingNumber": row.get::<String,_>("building_number"),
        "district": row.get::<String,_>("district"),
        "city": row.get::<String,_>("city"),
        "postalCode": row.get::<String,_>("postal_code"),
        "countryCode": row.get::<String,_>("country_code"),
        "sellerIdType": row.get::<String,_>("seller_id_type"),
        "sellerId": row.get::<String,_>("seller_id"),
        "status": row.get::<String,_>("status"),
        "isDefault": row.get::<bool,_>("is_default"),
        "revision": row.get::<i64,_>("revision"),
        "linkedProfiles": row.get::<i64,_>("linked_profiles"),
        "activeProfiles": row.get::<i64,_>("active_profiles"),
        "identityLocked": row.get::<bool,_>("identity_locked"),
        "createdAt": row.get::<String,_>("created_at"),
        "updatedAt": row.get::<String,_>("updated_at"),
        "retiredAt": row.get::<String,_>("retired_at"),
    })
}

const BRANCH_SELECT: &str = r#"
SELECT b.id,b.code,b.name,b.address_line1,b.address_line2,b.building_number,b.district,b.city,b.postal_code,
       b.country_code,b.seller_id_type,b.seller_id,b.status,b.is_default,b.revision,
       COALESCE(COUNT(p.id),0)::bigint AS linked_profiles,
       COALESCE(COUNT(p.id) FILTER (WHERE p.is_active),0)::bigint AS active_profiles,
       BOOL_OR(CASE WHEN p.id IS NULL THEN FALSE ELSE
          COALESCE(p.onboarding_status,'') NOT IN ('','not_started') OR p.credential_generation > 0 OR seq.id IS NOT NULL OR rec.id IS NOT NULL
       END) AS identity_locked,
       to_char(b.created_at AT TIME ZONE 'UTC','YYYY-MM-DD"T"HH24:MI:SS"Z"') AS created_at,
       to_char(b.updated_at AT TIME ZONE 'UTC','YYYY-MM-DD"T"HH24:MI:SS"Z"') AS updated_at,
       COALESCE(to_char(b.retired_at AT TIME ZONE 'UTC','YYYY-MM-DD"T"HH24:MI:SS"Z"'),'') AS retired_at
FROM zatca_zatcaissuingbranch b
LEFT JOIN zatca_zatcaintegrationprofile p ON p.issuing_branch_id=b.id
LEFT JOIN zatca_zatcaegssequence seq ON seq.profile_id=p.id
LEFT JOIN LATERAL (SELECT r.id FROM zatca_zatcadocumentrecord r WHERE r.integration_profile_id=p.id LIMIT 1) rec ON TRUE
"#;

pub async fn branches_list_handler(
    State(state): State<AppState>, Extension(principal): Extension<Principal>, headers: HeaderMap, Query(query): Query<BranchQuery>
) -> Response {
    let access = match access_for_zatca_retained_read(&state,&principal,&headers,query.business_id.as_deref()).await { Ok(v)=>v, Err(r)=>return r };
    let (branches, devices) = scope_values(&access);
    let mut sql = String::from(BRANCH_SELECT);
    sql.push_str(" WHERE b.business_id=$1::uuid AND ($2::boolean OR b.id::text=ANY($3::text[]) OR EXISTS (SELECT 1 FROM zatca_zatcaintegrationprofile sp WHERE sp.issuing_branch_id=b.id AND (sp.id::text=ANY($4::text[]) OR sp.device_id=ANY($4::text[]))))");
    if query.include_retired != Some(true) { sql.push_str(" AND b.status <> 'retired'"); }
    sql.push_str(" GROUP BY b.id ORDER BY b.is_default DESC,b.name,b.code,b.id");
    let rows = match sqlx::query(&sql).bind(&access.business.business_id).bind(access.broad_scope).bind(&branches).bind(&devices).fetch_all(&state.db).await {
        Ok(v)=>v, Err(e)=>return api_error(StatusCode::SERVICE_UNAVAILABLE,"zatca_branches_unavailable",e)
    };
    Json(json!({"results": rows.iter().map(branch_row).collect::<Vec<_>>(), "engine": BRANCH_ENGINE, "capabilities": {"canManage": access.broad_scope && access.has_permission("zatca.units.manage")}})).into_response()
}

async fn load_branch(pool:&PgPool,business_id:&str,branch_id:Uuid)->Result<Option<Value>,sqlx::Error>{
    let mut sql=String::from(BRANCH_SELECT);
    sql.push_str(" WHERE b.business_id=$1::uuid AND b.id=$2 GROUP BY b.id");
    let row=sqlx::query(&sql).bind(business_id).bind(branch_id).fetch_optional(pool).await?;
    Ok(row.as_ref().map(branch_row))
}

fn require_branch_admin(access:&ModuleAccessContext)->Result<(),Response>{
    if !access.broad_scope || !access.has_permission("zatca.units.manage") {
        return Err(api_error(StatusCode::FORBIDDEN,"zatca_branch_manage_denied","Company-wide ZATCA issuing-unit permission is required to manage branches."));
    }
    Ok(())
}

async fn audit_event<'e, E>(executor:E, actor_id:i64, action:&str,target_type:&str,target_id:&str,business_id:&str,payload:Value)->Result<(),sqlx::Error>
where E: Executor<'e, Database = Postgres> {
    sqlx::query(r#"INSERT INTO audits_auditevent(id,actor_id,action,target_type,target_id,payload,request_id,user_agent,created_at,updated_at)
        VALUES($1,$2,$3,$4,$5,$6,'','',NOW(),NOW())"#)
        .bind(Uuid::new_v4()).bind(actor_id).bind(action).bind(target_type).bind(target_id)
        .bind(json!({"business_id":business_id,"evidence":payload})).execute(executor).await?;
    Ok(())
}

pub async fn branch_create_handler(
    State(state):State<AppState>,Extension(principal):Extension<Principal>,headers:HeaderMap,Json(input):Json<BranchWriteRequest>
)->Response{
    let access=match access_for_zatca(&state,&principal,&headers,input.business_id.as_deref()).await{Ok(v)=>v,Err(r)=>return r};
    if let Err(r)=require_branch_admin(&access){return r;}
    let code=clean(&input.code,64); let name=clean(&input.name,255);
    if code.is_empty()||name.is_empty(){return api_error(StatusCode::BAD_REQUEST,"zatca_branch_identity_required","Branch code and name are required.");}
    let country=clean(&input.country_code,2).to_uppercase(); if country.len()!=2{return api_error(StatusCode::BAD_REQUEST,"zatca_branch_country_invalid","Country code must use ISO alpha-2 format.");}
    let mut tx=match state.db.begin().await{Ok(v)=>v,Err(e)=>return api_error(StatusCode::SERVICE_UNAVAILABLE,"zatca_branch_transaction_unavailable",e)};
    let has_default:bool=match sqlx::query_scalar("SELECT EXISTS(SELECT 1 FROM zatca_zatcaissuingbranch WHERE business_id=$1::uuid AND status='active' AND is_default=TRUE)").bind(&access.business.business_id).fetch_one(&mut *tx).await{Ok(v)=>v,Err(e)=>return api_error(StatusCode::SERVICE_UNAVAILABLE,"zatca_branch_default_lookup_failed",e)};
    let make_default=input.is_default||!has_default;
    if make_default { if let Err(e)=sqlx::query("UPDATE zatca_zatcaissuingbranch SET is_default=FALSE,revision=revision+1,updated_at=NOW() WHERE business_id=$1::uuid AND is_default=TRUE").bind(&access.business.business_id).execute(&mut *tx).await{return api_error(StatusCode::CONFLICT,"zatca_branch_default_update_failed",e);} }
    let id=Uuid::new_v4();
    let result=sqlx::query(r#"INSERT INTO zatca_zatcaissuingbranch(id,business_id,code,normalized_code,name,address_line1,address_line2,building_number,district,city,postal_code,country_code,seller_id_type,seller_id,status,is_default,revision,metadata,created_at,updated_at)
      VALUES($1,$2::uuid,$3,$4,$5,$6,$7,$8,$9,$10,$11,$12,$13,$14,'active',$15,1,'{}'::jsonb,NOW(),NOW())"#)
      .bind(id).bind(&access.business.business_id).bind(&code).bind(lower(&code)).bind(&name).bind(clean(&input.address_line1,255)).bind(clean(&input.address_line2,255)).bind(clean(&input.building_number,64)).bind(clean(&input.district,128)).bind(clean(&input.city,128)).bind(clean(&input.postal_code,32)).bind(country).bind(clean(&input.seller_id_type,32)).bind(clean(&input.seller_id,128)).bind(make_default).execute(&mut *tx).await;
    if let Err(e)=result{return api_error(StatusCode::CONFLICT,"zatca_branch_create_failed",e);}
    if let Err(e)=audit_event(&mut *tx,principal.user_id,"zatca.branch.created","zatca_issuing_branch",&id.to_string(),&access.business.business_id,json!({"code":code,"name":name,"is_default":make_default})).await{return api_error(StatusCode::SERVICE_UNAVAILABLE,"zatca_branch_audit_failed",e);}
    if let Err(e)=tx.commit().await{return api_error(StatusCode::SERVICE_UNAVAILABLE,"zatca_branch_commit_failed",e);}
    match load_branch(&state.db,&access.business.business_id,id).await{Ok(Some(v))=>(StatusCode::CREATED,Json(v)).into_response(),Ok(None)=>api_error(StatusCode::INTERNAL_SERVER_ERROR,"zatca_branch_missing_after_create","Created branch could not be reloaded."),Err(e)=>api_error(StatusCode::SERVICE_UNAVAILABLE,"zatca_branch_reload_failed",e)}
}

pub async fn branch_update_handler(
    State(state):State<AppState>,Extension(principal):Extension<Principal>,headers:HeaderMap,Path(branch_id):Path<Uuid>,Json(input):Json<BranchWriteRequest>
)->Response{
    let access=match access_for_zatca(&state,&principal,&headers,input.business_id.as_deref()).await{Ok(v)=>v,Err(r)=>return r};
    if let Err(r)=require_branch_admin(&access){return r;}
    let revision=match input.revision{Some(v) if v>0=>v,_=>return api_error(StatusCode::BAD_REQUEST,"zatca_branch_revision_required","Current branch revision is required.")};
    let code=clean(&input.code,64); let name=clean(&input.name,255); if code.is_empty()||name.is_empty(){return api_error(StatusCode::BAD_REQUEST,"zatca_branch_identity_required","Branch code and name are required.");}
    let country=clean(&input.country_code,2).to_uppercase(); if country.len()!=2{return api_error(StatusCode::BAD_REQUEST,"zatca_branch_country_invalid","Country code must use ISO alpha-2 format.");}
    let locked:bool=match sqlx::query_scalar(r#"SELECT EXISTS(SELECT 1 FROM zatca_zatcaintegrationprofile p LEFT JOIN zatca_zatcaegssequence s ON s.profile_id=p.id WHERE p.issuing_branch_id=$1 AND (COALESCE(p.onboarding_status,'') NOT IN ('','not_started') OR p.credential_generation>0 OR s.id IS NOT NULL OR EXISTS(SELECT 1 FROM zatca_zatcadocumentrecord r WHERE r.integration_profile_id=p.id)))"#).bind(branch_id).fetch_one(&state.db).await{Ok(v)=>v,Err(e)=>return api_error(StatusCode::SERVICE_UNAVAILABLE,"zatca_branch_lock_check_failed",e)};
    let identity_changed:bool=match sqlx::query_scalar(r#"SELECT EXISTS(SELECT 1 FROM zatca_zatcaissuingbranch b WHERE b.id=$1 AND b.business_id=$2::uuid AND (b.code<>$3 OR b.name<>$4 OR b.address_line1<>$5 OR b.address_line2<>$6 OR b.building_number<>$7 OR b.district<>$8 OR b.city<>$9 OR b.postal_code<>$10 OR b.country_code<>$11 OR b.seller_id_type<>$12 OR b.seller_id<>$13))"#).bind(branch_id).bind(&access.business.business_id).bind(&code).bind(&name).bind(clean(&input.address_line1,255)).bind(clean(&input.address_line2,255)).bind(clean(&input.building_number,64)).bind(clean(&input.district,128)).bind(clean(&input.city,128)).bind(clean(&input.postal_code,32)).bind(&country).bind(clean(&input.seller_id_type,32)).bind(clean(&input.seller_id,128)).fetch_one(&state.db).await{Ok(v)=>v,Err(e)=>return api_error(StatusCode::SERVICE_UNAVAILABLE,"zatca_branch_identity_check_failed",e)};
    if locked && identity_changed{return api_error(StatusCode::CONFLICT,"zatca_branch_identity_locked","Branch legal identity is locked by onboarding, credential, sequence, or Phase 2 document history. Create a replacement branch/EGS instead.");}
    let mut tx=match state.db.begin().await{Ok(v)=>v,Err(e)=>return api_error(StatusCode::SERVICE_UNAVAILABLE,"zatca_branch_transaction_unavailable",e)};
    if input.is_default { if let Err(e)=sqlx::query("UPDATE zatca_zatcaissuingbranch SET is_default=FALSE,revision=revision+1,updated_at=NOW() WHERE business_id=$1::uuid AND id<>$2 AND is_default=TRUE").bind(&access.business.business_id).bind(branch_id).execute(&mut *tx).await{return api_error(StatusCode::CONFLICT,"zatca_branch_default_update_failed",e);} }
    let result=sqlx::query(r#"UPDATE zatca_zatcaissuingbranch SET code=$3,normalized_code=$4,name=$5,address_line1=$6,address_line2=$7,building_number=$8,district=$9,city=$10,postal_code=$11,country_code=$12,seller_id_type=$13,seller_id=$14,is_default=$15,revision=revision+1,updated_at=NOW() WHERE id=$1 AND business_id=$2::uuid AND revision=$16 AND status<>'retired'"#)
      .bind(branch_id).bind(&access.business.business_id).bind(&code).bind(lower(&code)).bind(&name).bind(clean(&input.address_line1,255)).bind(clean(&input.address_line2,255)).bind(clean(&input.building_number,64)).bind(clean(&input.district,128)).bind(clean(&input.city,128)).bind(clean(&input.postal_code,32)).bind(country).bind(clean(&input.seller_id_type,32)).bind(clean(&input.seller_id,128)).bind(input.is_default).bind(revision).execute(&mut *tx).await;
    match result{Ok(done) if done.rows_affected()==1=>{},Ok(_)=>return api_error(StatusCode::CONFLICT,"zatca_branch_revision_conflict","Branch changed or is retired. Refresh before saving."),Err(e)=>return api_error(StatusCode::CONFLICT,"zatca_branch_update_failed",e)}
    if let Err(e)=audit_event(&mut *tx,principal.user_id,"zatca.branch.updated","zatca_issuing_branch",&branch_id.to_string(),&access.business.business_id,json!({"revision":revision})).await{return api_error(StatusCode::SERVICE_UNAVAILABLE,"zatca_branch_audit_failed",e);}
    if let Err(e)=tx.commit().await{return api_error(StatusCode::SERVICE_UNAVAILABLE,"zatca_branch_commit_failed",e);}
    match load_branch(&state.db,&access.business.business_id,branch_id).await{Ok(Some(v))=>Json(v).into_response(),Ok(None)=>api_error(StatusCode::NOT_FOUND,"zatca_branch_not_found","Issuing branch not found."),Err(e)=>api_error(StatusCode::SERVICE_UNAVAILABLE,"zatca_branch_reload_failed",e)}
}

pub async fn branch_lifecycle_handler(
    State(state):State<AppState>,Extension(principal):Extension<Principal>,headers:HeaderMap,Path(branch_id):Path<Uuid>,Json(input):Json<BranchLifecycleRequest>
)->Response{
    let access=match access_for_zatca(&state,&principal,&headers,input.business_id.as_deref()).await{Ok(v)=>v,Err(r)=>return r};
    if let Err(r)=require_branch_admin(&access){return r;}
    let action=clean(&input.action,32).to_lowercase(); if !["activate","deactivate","retire","set_default"].contains(&action.as_str()){return api_error(StatusCode::BAD_REQUEST,"zatca_branch_action_invalid","Unsupported branch lifecycle action.");}
    if ["deactivate","retire"].contains(&action.as_str()) {
      let active:i64=match sqlx::query_scalar("SELECT COUNT(*) FROM zatca_zatcaintegrationprofile WHERE issuing_branch_id=$1 AND is_active=TRUE").bind(branch_id).fetch_one(&state.db).await{Ok(v)=>v,Err(e)=>return api_error(StatusCode::SERVICE_UNAVAILABLE,"zatca_branch_profile_check_failed",e)};
      if active>0{return api_error(StatusCode::CONFLICT,"zatca_branch_has_active_egs","Deactivate or replace active EGS profiles before deactivating or retiring their branch.");}
    }
    let mut tx=match state.db.begin().await{Ok(v)=>v,Err(e)=>return api_error(StatusCode::SERVICE_UNAVAILABLE,"zatca_branch_transaction_unavailable",e)};
    if action=="set_default" { if let Err(e)=sqlx::query("UPDATE zatca_zatcaissuingbranch SET is_default=FALSE,revision=revision+1,updated_at=NOW() WHERE business_id=$1::uuid AND id<>$2 AND is_default=TRUE").bind(&access.business.business_id).bind(branch_id).execute(&mut *tx).await{return api_error(StatusCode::CONFLICT,"zatca_branch_default_update_failed",e);} }
    let (status,is_default)=match action.as_str(){"activate"=>("active",false),"deactivate"=>("inactive",false),"retire"=>("retired",false),"set_default"=>("active",true),_=>("active",false)};
    let result=sqlx::query("UPDATE zatca_zatcaissuingbranch SET status=$3,is_default=$4,retired_at=CASE WHEN $3='retired' THEN COALESCE(retired_at,NOW()) ELSE NULL END,revision=revision+1,updated_at=NOW() WHERE id=$1 AND business_id=$2::uuid AND revision=$5").bind(branch_id).bind(&access.business.business_id).bind(status).bind(is_default).bind(input.revision).execute(&mut *tx).await;
    match result{Ok(done) if done.rows_affected()==1=>{},Ok(_)=>return api_error(StatusCode::CONFLICT,"zatca_branch_revision_conflict","Branch changed. Refresh before applying lifecycle action."),Err(e)=>return api_error(StatusCode::CONFLICT,"zatca_branch_lifecycle_failed",e)}
    if ["deactivate","retire"].contains(&action.as_str()) {
      let has_default:bool=sqlx::query_scalar("SELECT EXISTS(SELECT 1 FROM zatca_zatcaissuingbranch WHERE business_id=$1::uuid AND status='active' AND is_default=TRUE)").bind(&access.business.business_id).fetch_one(&mut *tx).await.unwrap_or(false);
      if !has_default { let _=sqlx::query("UPDATE zatca_zatcaissuingbranch SET is_default=TRUE,revision=revision+1,updated_at=NOW() WHERE id=(SELECT id FROM zatca_zatcaissuingbranch WHERE business_id=$1::uuid AND status='active' ORDER BY created_at,id LIMIT 1)").bind(&access.business.business_id).execute(&mut *tx).await; }
    }
    if let Err(e)=audit_event(&mut *tx,principal.user_id,&format!("zatca.branch.{action}"),"zatca_issuing_branch",&branch_id.to_string(),&access.business.business_id,json!({"revision":input.revision})).await{return api_error(StatusCode::SERVICE_UNAVAILABLE,"zatca_branch_audit_failed",e);}
    if let Err(e)=tx.commit().await{return api_error(StatusCode::SERVICE_UNAVAILABLE,"zatca_branch_commit_failed",e);}
    match load_branch(&state.db,&access.business.business_id,branch_id).await{Ok(Some(v))=>Json(v).into_response(),Ok(None)=>api_error(StatusCode::NOT_FOUND,"zatca_branch_not_found","Issuing branch not found."),Err(e)=>api_error(StatusCode::SERVICE_UNAVAILABLE,"zatca_branch_reload_failed",e)}
}

pub async fn submission_operations_handler(
    State(state):State<AppState>,Extension(principal):Extension<Principal>,headers:HeaderMap,Query(query):Query<OperationsQuery>
)->Response{
    let access=match access_for_zatca_retained_read(&state,&principal,&headers,query.business_id.as_deref()).await{Ok(v)=>v,Err(r)=>return r};
    let page=query.page.unwrap_or(1).clamp(1,1_000_000); let page_size=query.page_size.unwrap_or(50).clamp(1,100); let offset=(page-1)*page_size;
    let profile_filter=match query.profile_id.as_deref(){Some(v) if !v.trim().is_empty()=>match Uuid::parse_str(v.trim()){Ok(id)=>Some(id),Err(_)=>return api_error(StatusCode::BAD_REQUEST,"zatca_operations_profile_invalid","profile_id must be a UUID.")},_=>None};
    let (branches,devices)=scope_values(&access); let business=&access.business.business_id;
    if let Some(profile)=profile_filter {
        let visible=sqlx::query_scalar::<_,bool>("SELECT EXISTS(SELECT 1 FROM zatca_zatcaintegrationprofile p WHERE p.id=$1 AND p.business_id=$2::uuid AND p.environment='production' AND ($3::boolean OR p.issuing_branch_id::text=ANY($4::text[]) OR p.id::text=ANY($5::text[]) OR p.device_id=ANY($5::text[])))")
            .bind(profile).bind(business).bind(access.broad_scope).bind(&branches).bind(&devices).fetch_one(&state.db).await;
        match visible{Ok(true)=>{},Ok(false)=>return api_error(StatusCode::NOT_FOUND,"zatca_operations_profile_not_found","Production issuing unit not found in your scope."),Err(e)=>return api_error(StatusCode::SERVICE_UNAVAILABLE,"zatca_operations_profile_unavailable",e)}
    }
    let counts=match sqlx::query(r#"SELECT COUNT(*)::bigint AS total,COUNT(*) FILTER(WHERE r.invoice_profile='standard')::bigint AS b2b,COUNT(*) FILTER(WHERE r.invoice_profile='simplified')::bigint AS b2c
        FROM zatca_zatcadocumentrecord r JOIN documents_document d ON d.id=r.document_id JOIN zatca_zatcaintegrationprofile p ON p.id=r.integration_profile_id AND p.business_id=r.business_id
        WHERE r.business_id=$1::uuid AND p.environment='production' AND d.document_mode='zatca_phase2_production'
          AND COALESCE(d.metadata->>'zatca_compliance_only','false')<>'true' AND COALESCE(d.metadata->>'exclude_from_business_register','false')<>'true'
          AND ($2::uuid IS NULL OR p.id=$2) AND ($3::boolean OR p.issuing_branch_id::text=ANY($4::text[]) OR p.id::text=ANY($5::text[]) OR p.device_id=ANY($5::text[]))"#)
        .bind(business).bind(profile_filter).bind(access.broad_scope).bind(&branches).bind(&devices).fetch_one(&state.db).await{Ok(v)=>v,Err(e)=>return api_error(StatusCode::SERVICE_UNAVAILABLE,"zatca_operations_counts_unavailable",e)};
    let queue_sql=r#"SELECT j.id,r.id AS record_id,d.id AS document_id,COALESCE(NULLIF(d.document_number,''),d.id::text) AS document_number,j.status,j.first_due_at,j.next_attempt_at,j.attempt_count,j.last_error,p.id AS profile_id,COALESCE(p.device_id,'') AS device_id,p.issuing_branch_id
      FROM zatca_zatcareportingjob j JOIN zatca_zatcadocumentrecord r ON r.id=j.record_id JOIN documents_document d ON d.id=r.document_id LEFT JOIN zatca_zatcaintegrationprofile p ON p.id=r.integration_profile_id
      WHERE p.environment='production' AND j.business_id=$1::uuid AND j.status NOT IN ('succeeded','skipped') AND ($2::uuid IS NULL OR p.id=$2) AND ($3::boolean OR p.issuing_branch_id::text=ANY($4::text[]) OR p.id::text=ANY($5::text[]) OR p.device_id=ANY($5::text[])) ORDER BY j.first_due_at NULLS LAST,j.next_attempt_at NULLS LAST,j.id LIMIT $6 OFFSET $7"#;
    let queue_rows=match sqlx::query(queue_sql).bind(business).bind(profile_filter).bind(access.broad_scope).bind(&branches).bind(&devices).bind(page_size).bind(offset).fetch_all(&state.db).await{Ok(v)=>v,Err(e)=>return api_error(StatusCode::SERVICE_UNAVAILABLE,"zatca_operations_queue_unavailable",e)};
    let now=chrono::Utc::now();
    let mut queue=Vec::new(); let mut overdue=0i64; let mut at_risk=0i64;
    for row in &queue_rows{
      let due=row.try_get::<chrono::DateTime<chrono::Utc>,_>("first_due_at").ok(); let next=row.try_get::<chrono::DateTime<chrono::Utc>,_>("next_attempt_at").ok(); let status=row.get::<String,_>("status");
      let is_overdue=due.map(|v|v<=now).unwrap_or(false); if is_overdue{overdue+=1}else if due.map(|v|v<=now+chrono::Duration::hours(2)).unwrap_or(false){at_risk+=1};
      let key=if is_overdue{"reporting-overdue"}else if status=="failed"{"retry-review"}else{"reporting-pending"};
      let label=if is_overdue{"Reporting overdue"}else if status=="failed"{"Recovery review"}else{"Reporting pending"};
      queue.push(json!({"id":row.get::<Uuid,_>("id").to_string(),"record_id":row.get::<Uuid,_>("record_id").to_string(),"document_id":row.get::<Uuid,_>("document_id").to_string(),"document_number":row.get::<String,_>("document_number"),"status":status,"queue_state":{"key":key,"label":label,"next_action_label":if is_overdue{"Review recovery"}else{"Monitor"},"retry_locked_reason":row.get::<String,_>("last_error")},"first_due_at":due.map(|v|v.to_rfc3339()),"next_attempt_at":next.map(|v|v.to_rfc3339()),"attempt_count":row.get::<i32,_>("attempt_count"),"last_error":row.get::<String,_>("last_error")}));
    }
    let attempts_sql=r#"SELECT a.id,a.record_id,d.id AS document_id,COALESCE(NULLIF(d.document_number,''),d.id::text) AS document_number,a.action,a.status,a.remote_status,a.remote_error_code,a.remote_severity,COALESCE(NULLIF(a.remote_message,''),a.error_message,'') AS remote_message,a.http_status_code,a.is_retryable,a.next_retry_at,a.created_at,a.completed_at,p.id AS profile_id
      FROM zatca_zatcasubmissionattempt a LEFT JOIN zatca_zatcadocumentrecord r ON r.id=a.record_id LEFT JOIN documents_document d ON d.id=r.document_id LEFT JOIN zatca_zatcaintegrationprofile p ON p.id=r.integration_profile_id
      WHERE p.environment='production' AND a.business_id=$1::uuid AND a.created_at>=NOW()-INTERVAL '30 days' AND ($2::uuid IS NULL OR p.id=$2) AND ($3::boolean OR p.issuing_branch_id::text=ANY($4::text[]) OR p.id::text=ANY($5::text[]) OR p.device_id=ANY($5::text[])) ORDER BY a.created_at DESC,a.id LIMIT 100"#;
    let attempt_rows=match sqlx::query(attempts_sql).bind(business).bind(profile_filter).bind(access.broad_scope).bind(&branches).bind(&devices).fetch_all(&state.db).await{Ok(v)=>v,Err(e)=>return api_error(StatusCode::SERVICE_UNAVAILABLE,"zatca_operations_attempts_unavailable",e)};
    let latest_attempts=attempt_rows.iter().take(page_size as usize).map(|row|json!({"id":row.get::<Uuid,_>("id").to_string(),"record_id":row.try_get::<Uuid,_>("record_id").ok().map(|v|v.to_string()),"document_id":row.try_get::<Uuid,_>("document_id").ok().map(|v|v.to_string()),"document_number":row.try_get::<String,_>("document_number").unwrap_or_default(),"action":row.get::<String,_>("action"),"status":row.get::<String,_>("status"),"remote_status":row.get::<String,_>("remote_status"),"remote_error_code":row.get::<String,_>("remote_error_code"),"remote_severity":row.get::<String,_>("remote_severity"),"remote_message":row.get::<String,_>("remote_message"),"http_status_code":row.try_get::<i32,_>("http_status_code").ok(),"is_retryable":row.get::<bool,_>("is_retryable"),"next_retry_at":row.try_get::<chrono::DateTime<chrono::Utc>,_>("next_retry_at").ok().map(|v|v.to_rfc3339()),"created_at":row.get::<chrono::DateTime<chrono::Utc>,_>("created_at").to_rfc3339(),"completed_at":row.try_get::<chrono::DateTime<chrono::Utc>,_>("completed_at").ok().map(|v|v.to_rfc3339())})).collect::<Vec<_>>();
    let incidents=attempt_rows.iter().filter(|row|{let st=row.get::<String,_>("status");let sev=row.get::<String,_>("remote_severity");st=="failed"||st=="rejected"||sev.eq_ignore_ascii_case("warning")}).take(50).map(|row|json!({"id":format!("attempt:{}",row.get::<Uuid,_>("id")),"kind":"submission","severity":if row.get::<String,_>("status")=="rejected"{"danger"}else{"warning"},"documentId":row.try_get::<Uuid,_>("document_id").ok().map(|v|v.to_string()),"attemptId":row.get::<Uuid,_>("id").to_string(),"title":format!("{} {}",row.get::<String,_>("action"),row.get::<String,_>("status")),"message":row.get::<String,_>("remote_message"),"occurredAt":row.get::<chrono::DateTime<chrono::Utc>,_>("created_at").to_rfc3339(),"retryable":row.get::<bool,_>("is_retryable")})).collect::<Vec<_>>();
    let mut alerts=Vec::new();
    for row in &queue_rows{let id=row.get::<Uuid,_>("id");let due=row.try_get::<chrono::DateTime<chrono::Utc>,_>("first_due_at").ok();if due.map(|v|v<=now+chrono::Duration::hours(2)).unwrap_or(false){let alert_id=format!("reporting:{}",id);let ack:bool=sqlx::query_scalar("SELECT EXISTS(SELECT 1 FROM audits_auditevent WHERE action='zatca.alert.acknowledged' AND target_type='zatca_operational_alert' AND target_id=$1 AND payload->>'business_id'=$2)").bind(&alert_id).bind(business).fetch_one(&state.db).await.unwrap_or(false);alerts.push(json!({"id":alert_id,"kind":"reporting_sla","severity":if due.map(|v|v<=now).unwrap_or(false){"danger"}else{"warning"},"title":if due.map(|v|v<=now).unwrap_or(false){"B2C reporting overdue"}else{"B2C reporting due soon"},"message":row.get::<String,_>("document_number"),"documentId":row.get::<Uuid,_>("document_id").to_string(),"dueAt":due.map(|v|v.to_rfc3339()),"acknowledged":ack}));}}
    let cred_rows=sqlx::query(r#"SELECT p.id,COALESCE(p.device_id,p.solution_name,p.id::text) AS label,p.certificate_expires_at FROM zatca_zatcaintegrationprofile p WHERE p.business_id=$1::uuid AND p.environment='production' AND p.is_active=TRUE AND p.certificate_expires_at IS NOT NULL AND p.certificate_expires_at<=NOW()+INTERVAL '30 days' AND ($2::uuid IS NULL OR p.id=$2) AND ($3::boolean OR p.issuing_branch_id::text=ANY($4::text[]) OR p.id::text=ANY($5::text[]) OR p.device_id=ANY($5::text[])) ORDER BY p.certificate_expires_at"#).bind(business).bind(profile_filter).bind(access.broad_scope).bind(&branches).bind(&devices).fetch_all(&state.db).await.unwrap_or_default();
    for row in cred_rows{let id=row.get::<Uuid,_>("id");let alert_id=format!("credential:{}",id);let ack:bool=sqlx::query_scalar("SELECT EXISTS(SELECT 1 FROM audits_auditevent WHERE action='zatca.alert.acknowledged' AND target_type='zatca_operational_alert' AND target_id=$1 AND payload->>'business_id'=$2)").bind(&alert_id).bind(business).fetch_one(&state.db).await.unwrap_or(false);alerts.push(json!({"id":alert_id,"kind":"credential","severity":"warning","title":"Production credential renewal due","message":row.get::<String,_>("label"),"deviceId":id.to_string(),"dueAt":row.get::<chrono::DateTime<chrono::Utc>,_>("certificate_expires_at").to_rfc3339(),"acknowledged":ack}));}
    let open_alerts=alerts.iter().filter(|v|!v.get("acknowledged").and_then(Value::as_bool).unwrap_or(false)).count() as i64;
    let failed=attempt_rows.iter().filter(|r|r.get::<String,_>("status")=="failed").count() as i64; let rejected=attempt_rows.iter().filter(|r|r.get::<String,_>("status")=="rejected").count() as i64;
    let profile_json=if let Some(pid)=profile_filter { sqlx::query("SELECT id,environment,transport_mode,COALESCE(solution_name,'') AS solution_name,COALESCE(device_id,'') AS device_id FROM zatca_zatcaintegrationprofile WHERE id=$1 AND business_id=$2::uuid").bind(pid).bind(business).fetch_optional(&state.db).await.ok().flatten().map(|r|json!({"id":r.get::<Uuid,_>("id").to_string(),"environment":r.get::<String,_>("environment"),"transport_mode":r.get::<String,_>("transport_mode"),"display_name":r.get::<String,_>("solution_name"),"device_id":r.get::<String,_>("device_id")})) } else { None };
    let notifications=alerts.iter().filter(|v|!v.get("acknowledged").and_then(Value::as_bool).unwrap_or(false)).map(|v|json!({"key":v.get("id"),"title":v.get("title"),"message":v.get("message"),"severity":v.get("severity"),"category":v.get("kind"),"document_id":v.get("documentId"),"device_id":v.get("deviceId"),"due_at":v.get("dueAt"),"computed":true,"dismissible":access.has_permission("zatca.alerts.acknowledge")})).collect::<Vec<_>>();
    let sla=match sqlx::query(r#"SELECT COUNT(*) FILTER(WHERE j.first_due_at<=NOW())::bigint AS overdue,COUNT(*) FILTER(WHERE j.first_due_at>NOW() AND j.first_due_at<=NOW()+INTERVAL '2 hours')::bigint AS at_risk
        FROM zatca_zatcareportingjob j JOIN zatca_zatcadocumentrecord r ON r.id=j.record_id JOIN zatca_zatcaintegrationprofile p ON p.id=r.integration_profile_id AND p.business_id=r.business_id
        WHERE j.business_id=$1::uuid AND p.environment='production' AND j.status NOT IN ('succeeded','skipped') AND ($2::uuid IS NULL OR p.id=$2)
          AND ($3::boolean OR p.issuing_branch_id::text=ANY($4::text[]) OR p.id::text=ANY($5::text[]) OR p.device_id=ANY($5::text[]))"#)
        .bind(business).bind(profile_filter).bind(access.broad_scope).bind(&branches).bind(&devices).fetch_one(&state.db).await{Ok(v)=>v,Err(e)=>return api_error(StatusCode::SERVICE_UNAVAILABLE,"zatca_operations_sla_unavailable",e)};
    let overdue=sla.get::<i64,_>("overdue");let at_risk=sla.get::<i64,_>("at_risk");
    let status=if rejected>0||overdue>0{"blocked"}else if failed>0||at_risk>0||open_alerts>0{"attention"}else{"healthy"};
    Json(json!({"profile":profile_json.unwrap_or(json!({"id":"","display_name":"All production EGS units","environment":"production"})),"operations":{"status":status,"summary":if status=="healthy"{"Submission operations are healthy."}else{"Submission operations contain items requiring review."},"checked_at":now.to_rfc3339(),"kpis":{"records_total":counts.get::<i64,_>("total"),"b2b_records":counts.get::<i64,_>("b2b"),"b2c_records":counts.get::<i64,_>("b2c"),"reporting_overdue":overdue,"reporting_at_risk":at_risk,"rejected":rejected,"failed":failed,"attempts_total_window":attempt_rows.len(),"attempts_retryable_window":attempt_rows.iter().filter(|r|r.get::<bool,_>("is_retryable")).count()},"action_items":notifications,"reporting_queue":queue,"latest_attempts":latest_attempts,"incidents":incidents,"alerts":alerts,"engine":OPERATIONS_ENGINE,"page":page,"pageSize":page_size,"capabilities":{"canAcknowledgeAlerts":access.has_permission("zatca.alerts.acknowledge"),"canRetryReporting":access.has_permission("zatca.submission.retry")}},"notifications":{"status":status,"summary":"Server-authoritative Phase 2 operational alerts.","counts":{"total":open_alerts,"critical":alerts.iter().filter(|v|v.get("severity")==Some(&Value::String("danger".into()))&&!v.get("acknowledged").and_then(Value::as_bool).unwrap_or(false)).count(),"warning":alerts.iter().filter(|v|v.get("severity")==Some(&Value::String("warning".into()))&&!v.get("acknowledged").and_then(Value::as_bool).unwrap_or(false)).count(),"delivery_failed":0},"items":notifications,"operator_policy":{"acknowledgement":"immutable audit evidence"}}})).into_response()
}

pub async fn acknowledge_alert_handler(
    State(state):State<AppState>,Extension(principal):Extension<Principal>,headers:HeaderMap,Path(alert_id):Path<String>,Json(input):Json<AlertAcknowledgeRequest>
)->Response{
    let access=match access_for_zatca(&state,&principal,&headers,input.business_id.as_deref()).await{Ok(v)=>v,Err(r)=>return r};
    if !access.has_permission("zatca.alerts.acknowledge"){return api_error(StatusCode::FORBIDDEN,"zatca_alert_ack_denied","ZATCA alert acknowledgement permission is required.");}
    let alert_id=clean(&alert_id,100); if alert_id.is_empty(){return api_error(StatusCode::BAD_REQUEST,"zatca_alert_id_required","Alert identifier is required.");}
    let Some((kind,target))=alert_id.split_once(':') else{return api_error(StatusCode::BAD_REQUEST,"zatca_alert_id_invalid","Alert identifier is invalid.");};
    let target=match Uuid::parse_str(target){Ok(v)=>v,Err(_)=>return api_error(StatusCode::BAD_REQUEST,"zatca_alert_id_invalid","Alert identifier is invalid.")};
    let (branches,devices)=scope_values(&access);
    let allowed=match kind {
        "reporting"=>sqlx::query_scalar::<_,bool>(r#"SELECT EXISTS(
            SELECT 1 FROM zatca_zatcareportingjob j JOIN zatca_zatcadocumentrecord r ON r.id=j.record_id
            JOIN zatca_zatcaintegrationprofile p ON p.id=r.integration_profile_id AND p.business_id=r.business_id
            WHERE j.id=$1 AND j.business_id=$2::uuid AND p.environment='production'
              AND j.status NOT IN ('succeeded','skipped') AND j.first_due_at<=NOW()+INTERVAL '2 hours'
              AND ($3::boolean OR p.issuing_branch_id::text=ANY($4::text[]) OR p.id::text=ANY($5::text[]) OR p.device_id=ANY($5::text[])))"#),
        "credential"=>sqlx::query_scalar::<_,bool>(r#"SELECT EXISTS(
            SELECT 1 FROM zatca_zatcaintegrationprofile p WHERE p.id=$1 AND p.business_id=$2::uuid
              AND p.environment='production' AND p.is_active AND p.certificate_expires_at<=NOW()+INTERVAL '30 days'
              AND ($3::boolean OR p.issuing_branch_id::text=ANY($4::text[]) OR p.id::text=ANY($5::text[]) OR p.device_id=ANY($5::text[])))"#),
        _=>return api_error(StatusCode::BAD_REQUEST,"zatca_alert_id_invalid","Alert kind is invalid."),
    }.bind(target).bind(&access.business.business_id).bind(access.broad_scope).bind(&branches).bind(&devices).fetch_one(&state.db).await;
    match allowed{Ok(true)=>{},Ok(false)=>return api_error(StatusCode::NOT_FOUND,"zatca_alert_not_found","Active alert not found in your production scope."),Err(e)=>return api_error(StatusCode::SERVICE_UNAVAILABLE,"zatca_alert_scope_unavailable",e)};
    let exists:bool=match sqlx::query_scalar("SELECT EXISTS(SELECT 1 FROM audits_auditevent WHERE action='zatca.alert.acknowledged' AND target_type='zatca_operational_alert' AND target_id=$1 AND payload->>'business_id'=$2)").bind(&alert_id).bind(&access.business.business_id).fetch_one(&state.db).await{Ok(v)=>v,Err(e)=>return api_error(StatusCode::SERVICE_UNAVAILABLE,"zatca_alert_ack_lookup_failed",e)};
    if !exists { if let Err(e)=audit_event(&state.db,principal.user_id,"zatca.alert.acknowledged","zatca_operational_alert",&alert_id,&access.business.business_id,json!({"note":clean(&input.note,300),"engine":OPERATIONS_ENGINE})).await{return api_error(StatusCode::SERVICE_UNAVAILABLE,"zatca_alert_ack_failed",e);} }
    Json(json!({"alertId":alert_id,"acknowledged":true,"idempotent":exists,"engine":OPERATIONS_ENGINE})).into_response()
}


// Historical GET paths keep strict command resolvers separate.
async fn access_for_zatca_retained_read(
    state: &AppState,
    principal: &Principal,
    headers: &HeaderMap,
    query_business: Option<&str>,
) -> Result<ModuleAccessContext, Response> {
    let access = resolve_module_read_access(&state.db, principal, selected_business(headers, query_business), "zatca")
        .await
        .map_err(business_error_response)?;
    if !access.has_permission("zatca.view") {
        return Err(api_error(StatusCode::FORBIDDEN, "zatca_view_denied", "ZATCA view permission is required."));
    }
    Ok(access)
}
