use axum::{
    extract::{Extension, Query, State},
    http::StatusCode,
    response::{IntoResponse, Response},
    Json,
};
use chrono::{DateTime, Utc};
use docgen_auth::{principal_has_platform_tenant_access, Principal};
use serde::Deserialize;
use serde_json::{json, Value};
use sqlx::Row;
use uuid::Uuid;

use super::{api_error, AppState};

const ENGINE: &str = "rust-platform-operations-upgrade108";
const PAGE_SIZE_MAX: i64 = 100;

#[derive(Debug, Deserialize)]
pub struct PlatformQuery {
    pub q: Option<String>,
    pub state: Option<String>,
    pub page: Option<i64>,
    pub page_size: Option<i64>,
    pub tenant_id: Option<String>,
    pub correlation_id: Option<String>,
}

#[derive(Debug, Deserialize)]
#[serde(rename_all = "camelCase", deny_unknown_fields)]
pub struct PlatformSupportActionRequest {
    pub business_id: Uuid,
    pub action: String,
    pub target: String,
    pub reason: String,
    #[serde(default)]
    pub ticket_reference: String,
}

async fn require_platform_operator(state: &AppState, principal: &Principal) -> Result<(), Response> {
    let allowed = principal_has_platform_tenant_access(&state.db, principal)
        .await
        .map_err(|error| api_error(StatusCode::INTERNAL_SERVER_ERROR, "platform_access_error", &error.to_string()))?;
    if !allowed {
        return Err(api_error(
            StatusCode::FORBIDDEN,
            "platform_operator_required",
            "Authorized platform tenant access is required.",
        ));
    }
    Ok(())
}

fn clean(value: &str, max: usize) -> String {
    value.split_whitespace().collect::<Vec<_>>().join(" ").chars().take(max).collect()
}

fn normalized_state(value: Option<&str>) -> Option<&'static str> {
    match value.unwrap_or("").trim().to_ascii_lowercase().as_str() {
        "healthy" => Some("Healthy"),
        "attention" => Some("Attention"),
        "critical" => Some("Critical"),
        "onboarding" => Some("Onboarding"),
        _ => None,
    }
}

fn ts(value: Option<DateTime<Utc>>) -> String {
    value.map(|v| v.to_rfc3339()).unwrap_or_default()
}

pub async fn access_handler(
    State(state): State<AppState>,
    Extension(principal): Extension<Principal>,
) -> Response {
    match principal_has_platform_tenant_access(&state.db, &principal).await {
        Ok(allowed) => Json(json!({
            "allowed": allowed,
            "permission": "business_access.platform_tenant_access",
            "engine": ENGINE,
        })).into_response(),
        Err(error) => api_error(StatusCode::INTERNAL_SERVER_ERROR, "platform_access_error", &error.to_string()),
    }
}

pub async fn overview_handler(
    State(state): State<AppState>,
    Extension(principal): Extension<Principal>,
    Query(query): Query<PlatformQuery>,
) -> Response {
    if let Err(response) = require_platform_operator(&state, &principal).await { return response; }

    let page = query.page.unwrap_or(1).max(1);
    let page_size = query.page_size.unwrap_or(25).clamp(1, PAGE_SIZE_MAX);
    let offset = (page - 1) * page_size;
    let q = clean(query.q.as_deref().unwrap_or(""), 160);
    let q_like = if q.is_empty() { None } else { Some(format!("%{}%", q.to_lowercase())) };

    // Cross-tenant operator reads are intentionally a dedicated surface.  They do
    // not call resolve_module_access because that helper intentionally resolves a
    // single selected tenant and emits one audit event per tenant context switch.
    // This query shows only active businesses that either have current ZATCA
    // commercial assignment or retained Phase 2 history.
    let rows = match sqlx::query(
        r#"
        WITH candidate AS (
          SELECT b.id, b.name,
            EXISTS (
              SELECT 1
              FROM billing_billingaccount account
              JOIN billing_billingaccountsubscription subscription ON subscription.billing_account_id=account.id
              JOIN billing_billingsubscriptionproduct sp ON sp.subscription_id=subscription.id
              JOIN billing_billingproduct product ON product.id=sp.product_id AND product.code='zatca' AND product.is_active=TRUE
              JOIN billing_billingbusinessproductassignment assignment ON assignment.subscription_product_id=sp.id AND assignment.business_id=b.id
              WHERE account.owner_id=b.owner_id AND account.status='active'
                AND subscription.status IN ('active','trialing','cancel-scheduled','payment-pending','past-due','grace')
                AND (sp.status='active' OR (sp.status='scheduled-removal' AND sp.removal_effective_at>NOW()))
                AND (assignment.status='active' OR (assignment.status='scheduled-removal' AND assignment.removal_effective_at>NOW()))
            ) AS entitled,
            EXISTS(SELECT 1 FROM zatca_zatcaintegrationprofile p WHERE p.business_id=b.id) AS has_history
          FROM documents_businessaccount b
          WHERE b.is_active=TRUE
            AND ($1::text IS NULL OR LOWER(b.name) LIKE $1)
        ), scoped AS (
          SELECT * FROM candidate WHERE entitled OR has_history
        ), metrics AS (
          SELECT s.id, s.name,
            COALESCE((SELECT COUNT(*) FROM zatca_zatcaintegrationprofile p WHERE p.business_id=s.id AND p.is_active=TRUE),0)::bigint AS active_egs,
            COALESCE((SELECT COUNT(*) FROM zatca_zatcaintegrationprofile p WHERE p.business_id=s.id AND p.is_active=TRUE AND p.environment='production' AND p.phase2_enabled=TRUE),0)::bigint AS production_egs,
            COALESCE((SELECT COUNT(*) FROM zatca_zatcaintegrationprofile p WHERE p.business_id=s.id AND p.is_active=TRUE AND p.environment='production' AND p.production_credential_status='renewal_due'),0)::bigint AS credentials_due,
            COALESCE((SELECT COUNT(*) FROM zatca_zatcareportingjob j WHERE j.business_id=s.id AND j.status NOT IN ('succeeded','skipped')),0)::bigint AS queue_depth,
            COALESCE((SELECT COUNT(*) FROM zatca_zatcareportingjob j WHERE j.business_id=s.id AND j.status NOT IN ('succeeded','skipped') AND j.first_due_at IS NOT NULL AND j.first_due_at<=NOW()),0)::bigint AS reporting_overdue,
            COALESCE((SELECT COUNT(*) FROM zatca_zatcadocumentrecord r WHERE r.business_id=s.id AND r.compliance_status='phase2_rejected'),0)::bigint AS rejected_documents,
            COALESCE((SELECT COUNT(*) FROM zatca_zatcasubmissionattempt a WHERE a.business_id=s.id AND (a.status IN ('failed','pending') OR a.remote_severity IN ('warning','error')) AND COALESCE(a.completed_at,a.created_at)>NOW()-INTERVAL '24 hours'),0)::bigint AS open_incidents,
            COALESCE((SELECT COUNT(*) FROM zatca_zatcaexternalintegration i WHERE i.business_id=s.id AND i.status IN ('active','degraded')),0)::bigint AS integrations_enabled,
            COALESCE((SELECT COUNT(*) FROM zatca_zatcaexternalintegration i WHERE i.business_id=s.id AND i.status='degraded'),0)::bigint AS integrations_degraded,
            (SELECT MAX(COALESCE(a.completed_at,a.submitted_at,a.created_at)) FROM zatca_zatcasubmissionattempt a WHERE a.business_id=s.id AND a.status='succeeded') AS last_zatca_success,
            (SELECT MAX(COALESCE(a.completed_at,a.created_at)) FROM zatca_zatcasubmissionattempt a WHERE a.business_id=s.id) AS last_health_check_at
          FROM scoped s
        ), rated AS (
          SELECT metrics.*, CASE
            WHEN reporting_overdue > 0 OR rejected_documents > 0 THEN 'Critical'
            WHEN queue_depth > 0 OR credentials_due > 0 OR open_incidents > 0 OR integrations_degraded > 0 THEN 'Attention'
            WHEN production_egs = 0 THEN 'Onboarding'
            ELSE 'Healthy' END AS state_label
          FROM metrics
        )
        SELECT rated.*, COUNT(*) OVER()::bigint AS total_count
        FROM rated
        WHERE ($2::text IS NULL OR state_label=$2)
        ORDER BY name, id
        LIMIT $3 OFFSET $4
        "#,
    )
    .bind(q_like.as_deref())
    .bind(normalized_state(query.state.as_deref()))
    .bind(page_size)
    .bind(offset)
    .fetch_all(&state.db).await {
        Ok(value) => value,
        Err(error) => return api_error(StatusCode::INTERNAL_SERVER_ERROR, "platform_query_failed", &error.to_string()),
    };

    let mut tenants: Vec<Value> = Vec::new();
    let total_count = rows.first().map(|r| r.get::<i64,_>("total_count")).unwrap_or(0);
    for row in rows {
        let active_egs = row.get::<i64,_>("active_egs");
        let production_egs = row.get::<i64,_>("production_egs");
        let credentials_due = row.get::<i64,_>("credentials_due");
        let queue_depth = row.get::<i64,_>("queue_depth");
        let reporting_overdue = row.get::<i64,_>("reporting_overdue");
        let rejected_documents = row.get::<i64,_>("rejected_documents");
        let open_incidents = row.get::<i64,_>("open_incidents");
        let integrations_enabled = row.get::<i64,_>("integrations_enabled");
        let integrations_degraded = row.get::<i64,_>("integrations_degraded");
        let state_label = if reporting_overdue > 0 || rejected_documents > 0 {
            "Critical"
        } else if queue_depth > 0 || credentials_due > 0 || open_incidents > 0 || integrations_degraded > 0 {
            "Attention"
        } else if production_egs == 0 {
            "Onboarding"
        } else {
            "Healthy"
        };
        let readiness = if active_egs > 0 { ((production_egs * 100) / active_egs).clamp(0,100) } else { 0 };
        tenants.push(json!({
            "businessId": row.get::<Uuid,_>("id").to_string(),
            "businessName": row.get::<String,_>("name"),
            "vatIdentity": "VAT · protected",
            "state": state_label,
            "tone": match state_label { "Critical"=>"danger", "Attention"=>"warning", "Healthy"=>"success", _=>"neutral" },
            "readinessPercent": readiness,
            "activeEgs": active_egs,
            "productionEgs": production_egs,
            "credentialsDue": credentials_due,
            "queueDepth": queue_depth,
            "reportingOverdue": reporting_overdue,
            "rejectedDocuments": rejected_documents,
            "openIncidents": open_incidents,
            "integrationHealth": if integrations_enabled==0 {"Not configured"} else if integrations_degraded>0 {"Attention"} else {"Healthy"},
            "lastZatcaSuccess": ts(row.try_get::<Option<DateTime<Utc>>,_>("last_zatca_success").unwrap_or(None)),
            "lastHealthCheckAt": ts(row.try_get::<Option<DateTime<Utc>>,_>("last_health_check_at").unwrap_or(None)),
        }));
    }

    let tenant_filter = match query.tenant_id.as_deref().map(str::trim).filter(|value| !value.is_empty()) {
        Some(value) => match Uuid::parse_str(value) {
            Ok(value) => Some(value),
            Err(_) => return api_error(StatusCode::BAD_REQUEST, "invalid_tenant_id", "tenant_id must be a UUID"),
        },
        None => None,
    };

    let traces = match sqlx::query(
        r#"
        SELECT a.id, a.business_id, b.name AS business_name, a.record_id,
               COALESCE(d.document_number,d.id::text,'') AS document_number,
               a.action, a.status, COALESCE(a.remote_status, '') AS remote_status, COALESCE(a.remote_error_code, '') AS remote_error_code,
               a.http_status_code, a.retry_count,
               COALESCE(a.completed_at,a.submitted_at,a.created_at) AS occurred_at,
               COALESCE(p.device_id,'') AS device_id,
               COALESCE(a.metadata->>'correlation_id', a.external_reference, 'corr_'||LEFT(a.id::text,12)) AS correlation_id
        FROM zatca_zatcasubmissionattempt a
        JOIN documents_businessaccount b ON b.id=a.business_id
        LEFT JOIN zatca_zatcadocumentrecord r ON r.id=a.record_id
        LEFT JOIN documents_document d ON d.id=r.document_id
        LEFT JOIN zatca_zatcaintegrationprofile p ON p.id=r.integration_profile_id
        WHERE ($1::uuid IS NULL OR a.business_id=$1)
          AND ($2::text IS NULL OR COALESCE(a.metadata->>'correlation_id',a.external_reference,'corr_'||LEFT(a.id::text,12))=$2)
        ORDER BY COALESCE(a.completed_at,a.submitted_at,a.created_at) DESC, a.id DESC
        LIMIT 100
        "#,
    )
    .bind(tenant_filter)
    .bind(query.correlation_id.as_deref().map(|v| clean(v,160)).filter(|v| !v.is_empty()))
    .fetch_all(&state.db).await {
        Ok(rows) => rows.into_iter().map(|row| {
            let status = row.get::<String,_>("status");
            let result = if status == "succeeded" { "Accepted" } else if status == "failed" { "Transport failure" } else if row.get::<String,_>("remote_status").to_lowercase().contains("warning") { "Warning" } else { "Rejected" };
            let remote_error_code = row.get::<String,_>("remote_error_code");
            let code = if remote_error_code.is_empty() {
                row.get::<String,_>("remote_status")
            } else {
                remote_error_code
            };
            json!({
                "id": row.get::<Uuid,_>("id").to_string(),
                "businessId": row.get::<Uuid,_>("business_id").to_string(),
                "businessName": row.get::<String,_>("business_name"),
                "correlationId": row.get::<String,_>("correlation_id"),
                "documentId": row.get::<String,_>("document_number"),
                "operation": row.get::<String,_>("action"),
                "endpoint": if row.get::<String,_>("action")=="clearance" {"Clearance API"} else {"Reporting API"},
                "result": result,
                "occurredAt": row.get::<DateTime<Utc>,_>("occurred_at").to_rfc3339(),
                "deviceId": row.get::<String,_>("device_id"),
                "code": code,
                "httpStatus": row.try_get::<Option<i32>,_>("http_status_code").unwrap_or(None),
                "attempt": row.get::<i32,_>("retry_count") + 1,
            })
        }).collect::<Vec<_>>(),
        Err(error) => return api_error(StatusCode::INTERNAL_SERVER_ERROR, "platform_trace_query_failed", &error.to_string()),
    };

    let support_actions = match sqlx::query(
        r#"
        SELECT e.id,e.target_id AS business_id,b.name AS business_name,e.action,e.payload,e.actor_id,
               COALESCE(u.username,'Platform Support') AS actor_name,e.created_at
        FROM audits_auditevent e
        LEFT JOIN documents_businessaccount b ON b.id::text=e.target_id
        LEFT JOIN accounts_user u ON u.id=e.actor_id
        WHERE e.action LIKE 'platform.support.%'
        ORDER BY e.created_at DESC,e.id DESC LIMIT 100
        "#,
    ).fetch_all(&state.db).await {
        Ok(rows) => rows.into_iter().map(|row| {
            let payload=row.get::<Value,_>("payload");
            json!({
                "id": row.get::<Uuid,_>("id").to_string(),
                "businessId": row.get::<String,_>("business_id"),
                "businessName": row.try_get::<Option<String>,_>("business_name").unwrap_or(None).unwrap_or_else(||"Unknown tenant".into()),
                "action": payload.get("display_action").and_then(Value::as_str).unwrap_or("Recorded support note"),
                "target": payload.get("target").and_then(Value::as_str).unwrap_or(""),
                "reason": payload.get("reason").and_then(Value::as_str).unwrap_or(""),
                "actor": row.get::<String,_>("actor_name"),
                "occurredAt": row.get::<DateTime<Utc>,_>("created_at").to_rfc3339(),
                "ticketReference": payload.get("ticket_reference").and_then(Value::as_str),
                "status": payload.get("status").and_then(Value::as_str).unwrap_or("Recorded"),
            })
        }).collect::<Vec<_>>(),
        Err(error) => return api_error(StatusCode::INTERNAL_SERVER_ERROR, "platform_support_audit_failed", &error.to_string()),
    };

    let critical = tenants.iter().filter(|v| v.get("state")==Some(&Value::String("Critical".into()))).count();
    let attention = tenants.iter().filter(|v| v.get("state")==Some(&Value::String("Attention".into()))).count();
    let queue_depth: i64 = tenants.iter().filter_map(|v|v.get("queueDepth").and_then(Value::as_i64)).sum();
    let reporting_overdue: i64 = tenants.iter().filter_map(|v|v.get("reportingOverdue").and_then(Value::as_i64)).sum();
    Json(json!({
        "engine": ENGINE,
        "authority": "cross-tenant-platform-operator-read-model",
        "tenants": tenants,
        "traces": traces,
        "supportActions": support_actions,
        "totals": {"tenantCount": total_count, "criticalTenants": critical, "attentionTenants": attention, "queueDepth": queue_depth, "reportingOverdue": reporting_overdue},
        "pagination": {"page":page,"pageSize":page_size,"totalCount":total_count},
        "releaseReadiness": {"baselineUpgrade":108,"finalParity":true,"liveCutoverStillRequired":true},
    })).into_response()
}

pub async fn support_action_handler(
    State(state): State<AppState>,
    Extension(principal): Extension<Principal>,
    Json(input): Json<PlatformSupportActionRequest>,
) -> Response {
    if let Err(response) = require_platform_operator(&state, &principal).await { return response; }
    let action = clean(&input.action, 64);
    let target = clean(&input.target, 180);
    let reason = clean(&input.reason, 2000);
    let ticket = clean(&input.ticket_reference, 160);
    let allowed = ["Viewed tenant context","Opened correlation trace","Requested safe retry","Escalated incident","Recorded support note"];
    if !allowed.contains(&action.as_str()) {
        return api_error(StatusCode::BAD_REQUEST,"platform_support_action_invalid","Unsupported platform support action.");
    }
    if reason.chars().count() < 8 {
        return api_error(StatusCode::BAD_REQUEST,"platform_support_reason_required","A meaningful support reason is required.");
    }
    let tenant = match sqlx::query("SELECT name FROM documents_businessaccount WHERE id=$1 AND is_active=TRUE")
        .bind(input.business_id).fetch_optional(&state.db).await {
        Ok(Some(row)) => row.get::<String,_>("name"),
        Ok(None) => return api_error(StatusCode::NOT_FOUND,"platform_tenant_not_found","Tenant was not found."),
        Err(error) => return api_error(StatusCode::INTERNAL_SERVER_ERROR,"platform_support_write_failed",&error.to_string()),
    };
    let id=Uuid::new_v4();
    let status = if action=="Escalated incident" {"Escalated"} else if action=="Requested safe retry" {"Requested"} else {"Recorded"};
    let payload=json!({"display_action":action,"target":target,"reason":reason,"ticket_reference":ticket,"status":status,"authority":"upgrade108-platform-support-audit"});
    if let Err(error)=sqlx::query(
        r#"INSERT INTO audits_auditevent(id,created_at,updated_at,actor_id,action,target_type,target_id,payload,request_id,ip_address,user_agent)
           VALUES($1,NOW(),NOW(),$2,$3,'BusinessAccount',$4,$5,'',NULL,'')"#)
        .bind(id).bind(principal.user_id).bind(format!("platform.support.{}",action.to_lowercase().replace(' ',"_")))
        .bind(input.business_id.to_string()).bind(&payload).execute(&state.db).await {
        return api_error(StatusCode::INTERNAL_SERVER_ERROR,"platform_support_write_failed",&error.to_string());
    }
    Json(json!({
        "id":id.to_string(),"businessId":input.business_id.to_string(),"businessName":tenant,"action":action,"target":target,
        "reason":reason,"actor":principal.username,"occurredAt":Utc::now().to_rfc3339(),"ticketReference":if ticket.is_empty(){Value::Null}else{Value::String(ticket)},"status":status,
    })).into_response()
}
