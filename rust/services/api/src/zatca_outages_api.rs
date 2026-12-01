//! Operator evidence for manual ZATCA failure notifications; never sends a portal notification.
use super::{api_error, business_error_response, selected_business, AppState};
use axum::{
    extract::{Extension, Query, State},
    http::{HeaderMap, StatusCode},
    response::{IntoResponse, Response},
    Json,
};
use docgen_auth::{resolve_module_access, resolve_module_read_access, Principal};
use serde::Deserialize;
use serde_json::{json, Value};
use sqlx::Row;
use uuid::Uuid;

#[derive(Deserialize)]
pub struct OutageQuery {
    pub profile_id: Uuid,
}
#[derive(Deserialize)]
pub struct OutageRequest {
    pub profile_id: Uuid,
    pub incident_id: Uuid,
    pub stage: String,
    pub expected_event_id: Option<Uuid>,
    pub occurred_at: Option<chrono::DateTime<chrono::Utc>>,
    #[serde(default)]
    pub reference: String,
    #[serde(default)]
    pub reason: String,
}

async fn scope(
    state: &AppState,
    principal: &Principal,
    headers: &HeaderMap,
    profile: Uuid,
    write: bool,
) -> Result<(String, String, bool), Response> {
    let access = if write {
        resolve_module_access(
            &state.db,
            principal,
            selected_business(headers, None),
            "zatca",
        )
        .await
    } else {
        resolve_module_read_access(
            &state.db,
            principal,
            selected_business(headers, None),
            "zatca",
        )
        .await
    }
    .map_err(business_error_response)?;
    if !access.has_permission("zatca.view")
        || write && !access.has_permission("zatca.evidence.manage")
    {
        return Err(api_error(
            StatusCode::FORBIDDEN,
            "zatca_outage_permission_denied",
            "ZATCA view and, for writes, evidence-management permission are required.",
        ));
    }
    let row=sqlx::query("SELECT environment,issuing_branch_id::text AS branch,device_id FROM zatca_zatcaintegrationprofile WHERE id=$1 AND business_id=$2::uuid")
        .bind(profile).bind(&access.business.business_id).fetch_optional(&state.db).await
        .map_err(|e|api_error(StatusCode::SERVICE_UNAVAILABLE,"zatca_outage_profile_unavailable",e))?
        .ok_or_else(||api_error(StatusCode::NOT_FOUND,"zatca_outage_profile_not_found","Issuing unit not found."))?;
    let branch: Option<String> = row.get("branch");
    let device: String = row.get("device_id");
    if !access.broad_scope
        && !access.scopes.iter().any(|s| {
            s.scope_kind == "branch" && branch.as_deref() == Some(s.scope_target_id.as_str())
                || s.scope_kind == "egs-unit"
                    && (s.scope_target_id == profile.to_string() || s.scope_target_id == device)
        })
    {
        return Err(api_error(
            StatusCode::FORBIDDEN,
            "zatca_outage_scope_denied",
            "Issuing unit is outside your scope.",
        ));
    }
    let can_manage = access.has_permission("zatca.evidence.manage");
    Ok((
        access.business.business_id,
        row.get("environment"),
        can_manage,
    ))
}

pub async fn list_handler(
    State(state): State<AppState>,
    Extension(principal): Extension<Principal>,
    headers: HeaderMap,
    Query(query): Query<OutageQuery>,
) -> Response {
    let (business, environment, can_manage) =
        match scope(&state, &principal, &headers, query.profile_id, false).await {
            Ok(v) => v,
            Err(r) => return r,
        };
    let rows=match sqlx::query("SELECT id,created_at,payload,target_id FROM audits_auditevent WHERE action='zatca.outage.event' AND payload->>'business_id'=$1 AND payload->>'profile_id'=$2 AND payload->>'environment'=$3 ORDER BY created_at DESC,id DESC LIMIT 200")
        .bind(&business).bind(query.profile_id.to_string()).bind(&environment).fetch_all(&state.db).await{Ok(v)=>v,Err(e)=>return api_error(StatusCode::SERVICE_UNAVAILABLE,"zatca_outage_history_unavailable",e)};
    let events:Vec<Value>=rows.into_iter().map(|r|json!({"id":r.get::<Uuid,_>("id"),"incident_id":r.get::<String,_>("target_id"),"created_at":r.get::<chrono::DateTime<chrono::Utc>,_>("created_at"),"evidence":r.get::<Value,_>("payload")})).collect();
    Json(json!({"can_manage":can_manage,"environment":environment,"events":events,"notification_url":"https://zatca.gov.sa/en/E-Invoicing/FailureNotifications/Pages/VerifyTaxpayer.aspx","notification_is_manual":true})).into_response()
}

fn validate_transition(
    previous: Option<&str>,
    input: &OutageRequest,
    environment: &str,
    now: chrono::DateTime<chrono::Utc>,
) -> Result<(), String> {
    let next = match previous {
        None => "started",
        Some("started") => "notified",
        Some("notified") => "restored",
        Some("restored") => "resolution_notified",
        Some("resolution_notified") => "reconciled",
        _ => "",
    };
    if input.stage != next {
        return Err("Refresh the incident and follow notification, restoration, resolution-notification and reconciliation in order.".into());
    }
    if input.reason.trim().chars().count() < 10 || input.reason.chars().count() > 2000 {
        return Err(
            "Enter a reason of 10–2000 characters; do not enter credentials or OTPs.".into(),
        );
    }
    if matches!(
        input.stage.as_str(),
        "notified" | "resolution_notified" | "reconciled"
    ) && !(3..=200).contains(&input.reference.trim().len())
    {
        return Err("The portal notification or reconciliation reference is required.".into());
    }
    if input.stage == "started" {
        let occurred = input.occurred_at.ok_or("Record when the failure began.")?;
        if occurred > now || occurred < now - chrono::Duration::days(90) {
            return Err("Failure start must be in the past 90 days; older incidents require the documented support procedure.".into());
        }
    }
    if environment != "production"
        && matches!(input.stage.as_str(), "notified" | "resolution_notified")
        && !input.reference.starts_with("TEST-")
    {
        return Err("Simulation/sandbox rehearsal references must start TEST-. Do not notify ZATCA about fixture outages.".into());
    }
    Ok(())
}

pub async fn record_handler(
    State(state): State<AppState>,
    Extension(principal): Extension<Principal>,
    headers: HeaderMap,
    Json(input): Json<OutageRequest>,
) -> Response {
    let (business, environment, _) =
        match scope(&state, &principal, &headers, input.profile_id, true).await {
            Ok(v) => v,
            Err(r) => return r,
        };
    let key = match super::required_idempotency_key(&headers) {
        Ok(v) => v,
        Err(r) => return r,
    };
    let mut tx = match state.db.begin().await {
        Ok(v) => v,
        Err(e) => {
            return api_error(
                StatusCode::SERVICE_UNAVAILABLE,
                "zatca_outage_transaction_unavailable",
                e,
            )
        }
    };
    if let Err(e) = sqlx::query("SELECT pg_advisory_xact_lock(hashtextextended($1,0))")
        .bind(format!("zatca:outage:{}:{}", business, input.incident_id))
        .execute(&mut *tx)
        .await
    {
        return api_error(
            StatusCode::SERVICE_UNAVAILABLE,
            "zatca_outage_lock_unavailable",
            e,
        );
    }
    let payload_hash=docgen_zatca_evidence::sha256(serde_json::to_string(&json!({"profile_id":input.profile_id,"incident_id":input.incident_id,"stage":input.stage,"occurred_at":input.occurred_at,"reference":input.reference.trim(),"reason":input.reason.trim(),"expected_event_id":input.expected_event_id})).unwrap().as_bytes());
    let replay=match sqlx::query("SELECT id,payload FROM audits_auditevent WHERE action='zatca.outage.event' AND target_id=$1 AND payload->>'business_id'=$2 AND payload->>'profile_id'=$3 AND payload->>'environment'=$4 AND payload->>'idempotency_key'=$5 LIMIT 1")
        .bind(input.incident_id.to_string()).bind(&business).bind(input.profile_id.to_string()).bind(&environment).bind(&key).fetch_optional(&mut *tx).await{Ok(v)=>v,Err(e)=>return api_error(StatusCode::SERVICE_UNAVAILABLE,"zatca_outage_replay_unavailable",e)};
    if let Some(row) = replay {
        let p: Value = row.get("payload");
        return if p["request_hash"] == payload_hash {
            Json(json!({"id":row.get::<Uuid,_>("id"),"idempotent":true})).into_response()
        } else {
            api_error(
                StatusCode::CONFLICT,
                "zatca_outage_idempotency_conflict",
                "Idempotency key was already used with different evidence.",
            )
        };
    }
    let previous=match sqlx::query("SELECT id,payload FROM audits_auditevent WHERE action='zatca.outage.event' AND target_id=$1 AND payload->>'business_id'=$2 AND payload->>'profile_id'=$3 AND payload->>'environment'=$4 ORDER BY created_at DESC,id DESC LIMIT 1")
        .bind(input.incident_id.to_string()).bind(&business).bind(input.profile_id.to_string()).bind(&environment).fetch_optional(&mut *tx).await{Ok(v)=>v,Err(e)=>return api_error(StatusCode::SERVICE_UNAVAILABLE,"zatca_outage_history_unavailable",e)};
    if let Some(row) = &previous {
        let p: Value = row.get("payload");
        if p["idempotency_key"] == key {
            return if p["request_hash"] == payload_hash {
                Json(json!({"id":row.get::<Uuid,_>("id"),"idempotent":true})).into_response()
            } else {
                api_error(
                    StatusCode::CONFLICT,
                    "zatca_outage_idempotency_conflict",
                    "Idempotency key was already used with different evidence.",
                )
            };
        }
    }
    let prior = previous.as_ref().map(|r| r.get::<Value, _>("payload"));
    if previous.as_ref().map(|r| r.get::<Uuid, _>("id")) != input.expected_event_id {
        return api_error(
            StatusCode::CONFLICT,
            "zatca_outage_revision_conflict",
            "Incident changed; refresh before recording the next event.",
        );
    }
    if let Err(e) = validate_transition(
        prior.as_ref().and_then(|p| p["stage"].as_str()),
        &input,
        &environment,
        chrono::Utc::now(),
    ) {
        return api_error(StatusCode::BAD_REQUEST, "zatca_outage_invalid", e);
    }
    if input.stage == "reconciled" {
        let pending:i64=match sqlx::query_scalar("SELECT COUNT(*) FROM zatca_zatcadocumentrecord r WHERE r.business_id=$1::uuid AND r.integration_profile_id=$2 AND NOT EXISTS(SELECT 1 FROM zatca_zatcadocumentsnapshot sample WHERE sample.document_id=r.document_id AND sample.business_id=r.business_id AND sample.is_locked AND sample.frozen_metadata->'zatca_compliance_only'='true'::jsonb) AND ((r.compliance_status IN ('phase2_submitted','phase2_pending','phase2_rejected','phase2_failed') AND NOT EXISTS(SELECT 1 FROM documents_documentrelation link JOIN zatca_zatcadocumentrecord successor ON successor.document_id=link.from_document_id WHERE link.to_document_id=r.document_id AND link.relation_type='replaces' AND successor.business_id=r.business_id AND successor.integration_profile_id=r.integration_profile_id AND successor.compliance_status='phase2_accepted')) OR EXISTS(SELECT 1 FROM zatca_zatcareportingjob j WHERE j.record_id=r.id AND j.status NOT IN ('succeeded','skipped')))")
            .bind(&business).bind(input.profile_id).fetch_one(&mut *tx).await{Ok(v)=>v,Err(e)=>return api_error(StatusCode::SERVICE_UNAVAILABLE,"zatca_outage_reconciliation_unavailable",e)};
        if pending > 0 {
            return api_error(StatusCode::CONFLICT,"zatca_outage_backlog_open",format!("{pending} issuing-unit records still need reconciliation. Resolve them before recording completion."));
        }
    }
    let id = Uuid::new_v4();
    let payload = json!({"business_id":business,"profile_id":input.profile_id,"environment":environment,"incident_id":input.incident_id,"stage":input.stage,"previous_event_id":input.expected_event_id,"occurred_at":input.occurred_at,"reference":input.reference.trim(),"reason":input.reason.trim(),"recorded_by":principal.user_id,"notification_is_manual":true,"rehearsal":environment!="production","idempotency_key":key,"request_hash":payload_hash});
    if let Err(e)=sqlx::query("INSERT INTO audits_auditevent(id,created_at,updated_at,actor_id,action,target_type,target_id,payload,request_id,ip_address,user_agent) VALUES($1,NOW(),NOW(),$2,'zatca.outage.event','zatca_outage',$3,$4,$5,NULL,'')")
        .bind(id).bind(principal.user_id).bind(input.incident_id.to_string()).bind(payload).bind(docgen_zatca_evidence::sha256(key.as_bytes())).execute(&mut *tx).await{return api_error(StatusCode::SERVICE_UNAVAILABLE,"zatca_outage_audit_failed",e);}
    if let Err(e) = tx.commit().await {
        return api_error(
            StatusCode::SERVICE_UNAVAILABLE,
            "zatca_outage_commit_failed",
            e,
        );
    }
    Json(json!({"id":id,"idempotent":false,"notification_is_manual":true})).into_response()
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn notification_and_resolution_cannot_be_skipped() {
        let now = chrono::Utc::now();
        let mut i = OutageRequest {
            profile_id: Uuid::new_v4(),
            incident_id: Uuid::new_v4(),
            stage: "started".into(),
            expected_event_id: None,
            occurred_at: Some(now - chrono::Duration::minutes(1)),
            reference: String::new(),
            reason: "EGS could not generate invoices".into(),
        };
        assert!(validate_transition(None, &i, "production", now).is_ok());
        i.stage = "reconciled".into();
        i.reference = "REC-001".into();
        assert!(validate_transition(Some("started"), &i, "production", now).is_err());
        i.stage = "notified".into();
        assert!(validate_transition(Some("started"), &i, "simulation", now).is_err());
        i.reference = "TEST-001".into();
        assert!(validate_transition(Some("started"), &i, "simulation", now).is_ok());
    }
}
