use docgen_auth::resolve_module_read_access;
use axum::{
    extract::{Extension, Path, Query, State},
    http::{header, HeaderMap, HeaderValue, StatusCode},
    response::{IntoResponse, Response},
    Json,
};
use docgen_auth::{resolve_module_access, ModuleAccessContext, Principal};
use serde::{Deserialize, Serialize};
use serde_json::{json, Value};
use sqlx::{PgPool, Row};
use uuid::Uuid;

use super::{api_error, business_error_response, selected_business, AppState};

const REGISTER_ENGINE: &str = "rust-zatca-scale-upgrade104";
const SAVED_VIEW_LIMIT: i64 = 20;
const SAVED_RESOURCES: &[&str] = &[
    "e-invoicing",
    "compliance-reports",
    "submission-queue",
    "submission-incidents",
    "submission-alerts",
    "action-center",
    "audit-trail",
];

#[derive(Debug, Deserialize, Clone)]
pub struct RegisterQuery {
    pub business_id: Option<String>,
    pub tab: Option<String>,
    pub search: Option<String>,
    pub profile: Option<String>,
    pub document_type: Option<String>,
    pub compliance: Option<String>,
    pub sort: Option<String>,
    pub direction: Option<String>,
    pub page: Option<i64>,
    pub page_size: Option<i64>,
}

#[derive(Debug, Clone)]
struct NormalizedQuery {
    tab: String,
    search: String,
    profile: String,
    document_type: String,
    compliance: String,
    sort: String,
    direction: String,
    page: i64,
    page_size: i64,
}

impl RegisterQuery {
    fn normalize(&self) -> Result<NormalizedQuery, Response> {
        let tab = clean_choice(self.tab.as_deref().unwrap_or("All"), &["All", "Drafts", "Needs attention", "Clearance", "Reporting", "Activity"])?;
        let profile = clean_choice(self.profile.as_deref().unwrap_or("All profiles"), &["All profiles", "Standard", "Simplified"])?;
        let document_type = clean_choice(self.document_type.as_deref().unwrap_or("All document types"), &["All document types", "Tax Invoice", "VAT Invoice", "Prepayment Tax Invoice", "Credit Note", "Debit Note"])?;
        let compliance = clean_choice(self.compliance.as_deref().unwrap_or("All ZATCA states"), &["All ZATCA states", "Draft", "Ready for clearance", "Cleared", "Cleared with warning", "Reported", "Reported with warning", "Rejected", "Retry available", "Reporting overdue", "Reporting pending", "Needs review", "Pending"])?;
        let sort = clean_choice(self.sort.as_deref().unwrap_or("newest"), &["newest", "oldest", "document", "party", "largest", "occurredAt"])?;
        let direction = clean_choice(self.direction.as_deref().unwrap_or("desc"), &["asc", "desc"])?;
        let search = self.search.as_deref().unwrap_or("").trim().chars().take(160).collect::<String>();
        let page = self.page.unwrap_or(1).clamp(1, 1_000_000);
        let page_size = self.page_size.unwrap_or(25).clamp(1, 100);
        Ok(NormalizedQuery { tab, search, profile, document_type, compliance, sort, direction, page, page_size })
    }
}

fn clean_choice(value: &str, allowed: &[&str]) -> Result<String, Response> {
    let value = value.trim();
    allowed.iter().find(|item| **item == value).map(|_| value.to_owned()).ok_or_else(|| {
        api_error(StatusCode::BAD_REQUEST, "invalid_zatca_query", format!("Unsupported query value: {value}"))
    })
}

#[derive(Debug, Serialize)]
#[serde(rename_all = "camelCase")]
struct RegisterCounts {
    all: i64,
    drafts: i64,
    needs_attention: i64,
    clearance: i64,
    reporting: i64,
    activity: i64,
    cleared: i64,
    reported: i64,
    ready_for_clearance: i64,
    reporting_pending: i64,
    reporting_overdue: i64,
}

#[derive(Debug, Serialize)]
#[serde(rename_all = "camelCase")]
struct RegisterSummary {
    issued_value: f64,
    vat: f64,
    outstanding: f64,
    collected: f64,
    overdue: f64,
}

#[derive(Debug, Serialize)]
#[serde(rename_all = "camelCase")]
struct ScopeSummary {
    mode: &'static str,
    summary: String,
}

#[derive(Debug, Serialize)]
#[serde(rename_all = "camelCase")]
struct Capabilities {
    can_export: bool,
    can_save_views: bool,
}

#[derive(Debug, Serialize)]
#[serde(rename_all = "camelCase")]
struct RegisterPage {
    results: Vec<Value>,
    total: i64,
    page: i64,
    page_size: i64,
    pages: i64,
    counts: RegisterCounts,
    summary: RegisterSummary,
    engine: &'static str,
    scope: ScopeSummary,
    capabilities: Capabilities,
}

#[derive(Debug, Deserialize)]
pub struct SavedViewsQuery {
    pub business_id: Option<String>,
    pub resource: Option<String>,
}

#[derive(Debug, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct CreateSavedViewRequest {
    pub business_id: Option<String>,
    pub resource: String,
    pub name: String,
    #[serde(default)]
    pub state: Value,
}

async fn access_for_zatca(state: &AppState, principal: &Principal, headers: &HeaderMap, query_business: Option<&str>) -> Result<ModuleAccessContext, Response> {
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

fn scope_summary(access: &ModuleAccessContext) -> ScopeSummary {
    if access.broad_scope {
        ScopeSummary { mode: "company", summary: "Entire business".into() }
    } else {
        let labels = access.scopes.iter().map(|s| s.scope_label.trim()).filter(|s| !s.is_empty()).collect::<Vec<_>>();
        ScopeSummary { mode: "restricted", summary: if labels.is_empty() { "Restricted ZATCA scope".into() } else { labels.join(", ") } }
    }
}

const BASE_CTE: &str = r#"
WITH base AS (
 SELECT
   d.id,
   COALESCE(NULLIF(d.document_number,''), d.id::text) AS display_id,
   CASE
     WHEN COALESCE(d.input_payload->>'document_type_code','')='386' THEN 'Prepayment Tax Invoice'
     WHEN def.code='credit_note' THEN 'Credit Note'
     WHEN def.code='debit_note' THEN 'Debit Note'
     ELSE 'VAT Invoice'
   END AS document_type,
   CASE WHEN lower(COALESCE(r.invoice_profile,''))='simplified' THEN 'Simplified' ELSE 'Standard' END AS profile,
   CASE WHEN def.code='credit_note' THEN -1 ELSE 1 END AS accounting_sign,
   COALESCE(NULLIF(bp.name,''), NULLIF(d.input_payload->>'buyer_name',''), NULLIF(d.input_payload#>>'{buyer,name}',''), '—') AS party,
   COALESCE(d.issue_date::text,'') AS issue_date,
   COALESCE(d.due_date::text,'') AS due_date,
   d.total_amount::text AS total_amount,
   d.tax_amount::text AS tax_amount,
   d.outstanding_amount::text AS outstanding_amount,
   d.paid_amount::text AS paid_amount,
   d.status AS raw_document_status,
   COALESCE(p.issuing_branch_id::text, d.metadata->>'branch_id', d.input_payload->>'branch_id', '') AS branch_id,
   COALESCE(p.id::text, d.metadata->>'device_id', d.input_payload->>'device_id', '') AS device_id,
   COALESCE(r.compliance_status,'') AS compliance_status,
   COALESCE(r.sdk_validation_status,'') AS sdk_validation_status,
   COALESCE(r.validation_errors,'{}'::jsonb) AS validation_errors,
   la.id::text AS latest_attempt_id,
   COALESCE(la.action,'') AS latest_action,
   COALESCE(la.status,'') AS latest_status,
   COALESCE(la.remote_status,'') AS remote_status,
   COALESCE(la.remote_severity,'') AS remote_severity,
   COALESCE(la.remote_message,la.error_message,'') AS latest_detail,
   COALESCE(la.is_retryable,FALSE) AS is_retryable,
   COALESCE(la.completed_at,la.submitted_at,la.created_at,d.updated_at) AS latest_occurred_at,
   COALESCE(rj.status,'') AS reporting_job_status,
   rj.first_due_at,
   d.created_at,
   d.updated_at,
   CASE
     WHEN d.status='draft' THEN 'Draft'
     WHEN COALESCE(la.status,'')='rejected' OR r.compliance_status='phase2_rejected' THEN 'Rejected'
     WHEN COALESCE(la.status,'')='failed' AND COALESCE(la.is_retryable,FALSE) THEN 'Retry available'
     WHEN COALESCE(la.status,'')='succeeded' AND lower(COALESCE(la.remote_severity,''))='warning' AND la.action='clearance' THEN 'Cleared with warning'
     WHEN COALESCE(la.status,'')='succeeded' AND lower(COALESCE(la.remote_severity,''))='warning' AND la.action='reporting' THEN 'Reported with warning'
     WHEN r.compliance_status='phase2_accepted' AND d.metadata->>'zatca_clearance_disabled_reported'='true' THEN 'Reported'
     WHEN r.compliance_status='phase2_accepted' AND lower(COALESCE(r.invoice_profile,''))='standard' THEN 'Cleared'
     WHEN r.compliance_status='phase2_accepted' AND lower(COALESCE(r.invoice_profile,''))='simplified' THEN 'Reported'
     WHEN lower(COALESCE(r.sdk_validation_status,'')) IN ('failed','invalid') OR r.compliance_status='phase2_failed' OR COALESCE(r.validation_errors,'{}'::jsonb) <> '{}'::jsonb THEN 'Needs review'
     WHEN lower(COALESCE(r.invoice_profile,''))='standard' AND d.status <> 'draft' THEN 'Ready for clearance'
     WHEN lower(COALESCE(r.invoice_profile,''))='simplified' AND COALESCE(rj.status,'') NOT IN ('succeeded','skipped') AND rj.first_due_at IS NOT NULL AND rj.first_due_at <= NOW() THEN 'Reporting overdue'
     WHEN lower(COALESCE(r.invoice_profile,''))='simplified' AND d.status <> 'draft' THEN 'Reporting pending'
     ELSE 'Pending'
   END AS operational_status
 FROM documents_document d
 JOIN documents_documentdefinition def ON def.id=d.definition_id
 JOIN zatca_zatcadocumentrecord r ON r.document_id=d.id AND r.business_id=d.business_id AND r.phase_level='phase2'
 LEFT JOIN parties_businessparty bp ON bp.id=d.buyer_party_id
 LEFT JOIN zatca_zatcaintegrationprofile p ON p.id=r.integration_profile_id
 LEFT JOIN LATERAL (
   SELECT a.* FROM zatca_zatcasubmissionattempt a
   WHERE a.record_id=r.id
   ORDER BY COALESCE(a.completed_at,a.submitted_at,a.created_at) DESC, a.id DESC
   LIMIT 1
 ) la ON TRUE
 LEFT JOIN zatca_zatcareportingjob rj ON rj.record_id=r.id
 WHERE d.business_id=$1::uuid
   AND d.document_mode = 'zatca_phase2_production'
   AND p.environment = 'production'
   AND COALESCE(d.metadata->>'zatca_compliance_sample','false') <> 'true'
   AND COALESCE(d.metadata->>'zatca_compliance_only','false') <> 'true'
   AND ($2::boolean OR (
        COALESCE(p.issuing_branch_id::text, d.metadata->>'branch_id', d.input_payload->>'branch_id', '') = ANY($3::text[])
        OR p.id::text = ANY($4::text[]) OR p.device_id = ANY($4::text[])
        OR COALESCE(d.metadata->>'device_id', d.input_payload->>'device_id', '') = ANY($4::text[])
   ))
)
"#;

fn invoice_filter_sql() -> &'static str { r#"
 WHERE ($5='All' OR ($5='Drafts' AND raw_document_status='draft') OR ($5='Needs attention' AND operational_status IN ('Rejected','Retry available','Reporting overdue','Needs review','Cleared with warning','Reported with warning')) OR ($5='Clearance' AND profile='Standard') OR ($5='Reporting' AND profile='Simplified'))
   AND ($6='' OR lower(display_id || ' ' || document_type || ' ' || party || ' ' || total_amount) LIKE '%' || lower($6) || '%')
   AND ($7='All profiles' OR profile=$7)
   AND ($8='All document types' OR ($8='Tax Invoice' AND document_type='VAT Invoice') OR document_type=$8)
   AND ($9='All ZATCA states' OR operational_status=$9)
"# }

fn invoice_order_sql(query: &NormalizedQuery) -> &'static str {
    match (query.sort.as_str(), query.direction.as_str()) {
        ("oldest", _) => " ORDER BY issue_date ASC, id ASC",
        ("document", "desc") => " ORDER BY display_id DESC, id DESC",
        ("document", _) => " ORDER BY display_id ASC, id ASC",
        ("party", "desc") => " ORDER BY lower(party) DESC, id DESC",
        ("party", _) => " ORDER BY lower(party) ASC, id ASC",
        ("largest", "asc") => " ORDER BY total_amount::numeric ASC, id ASC",
        ("largest", _) => " ORDER BY total_amount::numeric DESC, id DESC",
        (_, "asc") => " ORDER BY issue_date ASC, id ASC",
        _ => " ORDER BY issue_date DESC, id DESC",
    }
}

async fn fetch_invoice_rows(pool: &PgPool, business_id: &str, access: &ModuleAccessContext, q: &NormalizedQuery, paginate: bool) -> Result<(Vec<Value>, i64), sqlx::Error> {
    let (branches, devices) = scope_values(access);
    let mut count_sql = String::from(BASE_CTE);
    count_sql.push_str("SELECT COUNT(*) FROM base");
    count_sql.push_str(invoice_filter_sql());
    let total: i64 = sqlx::query_scalar(&count_sql)
        .bind(business_id).bind(access.broad_scope).bind(&branches).bind(&devices)
        .bind(&q.tab).bind(&q.search).bind(&q.profile).bind(&q.document_type).bind(&q.compliance)
        .fetch_one(pool).await?;

    let mut sql = String::from(BASE_CTE);
    sql.push_str("SELECT * FROM base");
    sql.push_str(invoice_filter_sql());
    sql.push_str(invoice_order_sql(q));
    let safe_page = q.page.min(std::cmp::max(1, (total + q.page_size - 1) / q.page_size));
    if paginate { sql.push_str(" LIMIT $10 OFFSET $11"); }
    let mut query = sqlx::query(&sql)
        .bind(business_id).bind(access.broad_scope).bind(&branches).bind(&devices)
        .bind(&q.tab).bind(&q.search).bind(&q.profile).bind(&q.document_type).bind(&q.compliance);
    if paginate { query = query.bind(q.page_size).bind((safe_page - 1) * q.page_size); }
    let rows = query.fetch_all(pool).await?;
    let values = rows.into_iter().map(|row| {
        let total = parse_num(row.get::<String,_>("total_amount"));
        let vat = parse_num(row.get::<String,_>("tax_amount"));
        let balance = parse_num(row.get::<String,_>("outstanding_amount"));
        let paid = parse_num(row.get::<String,_>("paid_amount"));
        let due_date = row.get::<String,_>("due_date");
        let operational = row.get::<String,_>("operational_status");
        let payment = if total > 0.0 && balance <= 0.0 { "Paid" } else if balance > 0.0 && balance < total { "Partial" } else if balance > 0.0 && !due_date.is_empty() && due_date.as_str() < chrono::Utc::now().date_naive().to_string().as_str() { "Overdue" } else { "Unpaid" };
        let raw = row.get::<String,_>("raw_document_status");
        let document_status = if raw == "draft" { "Draft" } else if operational == "Needs review" { "Needs attention" } else { "Issued" };
        let profile = row.get::<String,_>("profile");
        let submission_action = if profile == "Simplified" { "Reporting" } else { "Clearance" };
        json!({
            "id": row.get::<Uuid,_>("id").to_string(),
            "displayId": row.get::<String,_>("display_id"),
            "type": row.get::<String,_>("document_type"),
            "profile": profile,
            "party": row.get::<String,_>("party"),
            "issueDate": row.get::<String,_>("issue_date"),
            "dueDate": due_date,
            "taxable": total - vat,
            "total": total,
            "vat": vat,
            "paid": paid,
            "balance": balance,
            "documentStatus": document_status,
            "submissionAction": submission_action,
            "complianceStatus": compliance_label(&operational),
            "paymentStatus": payment,
            "accountingStatus": "Pending",
            "operationalStatus": operational,
            "branchId": row.get::<String,_>("branch_id"),
            "deviceId": row.get::<String,_>("device_id")
        })
    }).collect();
    Ok((values, total))
}

async fn fetch_activity_rows(pool: &PgPool, business_id: &str, access: &ModuleAccessContext, q: &NormalizedQuery, paginate: bool) -> Result<(Vec<Value>, i64), sqlx::Error> {
    let (branches, devices) = scope_values(access);
    let filter = r#"
 FROM zatca_zatcasubmissionattempt a
 JOIN zatca_zatcadocumentrecord r ON r.id=a.record_id
 JOIN documents_document d ON d.id=r.document_id
 LEFT JOIN zatca_zatcaintegrationprofile p ON p.id=r.integration_profile_id
 WHERE a.business_id=$1::uuid AND r.phase_level='phase2' AND d.document_mode='zatca_phase2_production' AND p.environment='production' AND COALESCE(d.metadata->>'zatca_compliance_sample','false')<>'true' AND COALESCE(d.metadata->>'zatca_compliance_only','false')<>'true'
   AND ($2::boolean OR (COALESCE(p.issuing_branch_id::text,d.metadata->>'branch_id',d.input_payload->>'branch_id','')=ANY($3::text[]) OR p.id::text=ANY($4::text[]) OR p.device_id=ANY($4::text[]) OR COALESCE(d.metadata->>'device_id',d.input_payload->>'device_id','')=ANY($4::text[])))
   AND ($5='' OR lower(COALESCE(NULLIF(d.document_number,''),d.id::text) || ' ' || a.action || ' ' || a.status || ' ' || COALESCE(a.remote_message,a.error_message,'')) LIKE '%' || lower($5) || '%')
"#;
    let count_sql = format!("SELECT COUNT(*) {filter}");
    let total: i64 = sqlx::query_scalar(&count_sql).bind(business_id).bind(access.broad_scope).bind(&branches).bind(&devices).bind(&q.search).fetch_one(pool).await?;
    let mut sql = format!(r#"SELECT a.id, COALESCE(NULLIF(d.document_number,''),d.id::text) AS invoice_id, a.action, a.status, COALESCE(a.completed_at,a.submitted_at,a.created_at)::text AS occurred_at, COALESCE(NULLIF(a.remote_message,''),NULLIF(a.error_message,''),NULLIF(a.remote_status,''),'') AS detail, a.remote_severity, a.is_retryable {filter} ORDER BY COALESCE(a.completed_at,a.submitted_at,a.created_at) DESC, a.id DESC"#);
    let safe_page = q.page.min(std::cmp::max(1, (total + q.page_size - 1) / q.page_size));
    if paginate { sql.push_str(" LIMIT $6 OFFSET $7"); }
    let mut query = sqlx::query(&sql).bind(business_id).bind(access.broad_scope).bind(&branches).bind(&devices).bind(&q.search);
    if paginate { query = query.bind(q.page_size).bind((safe_page - 1) * q.page_size); }
    let rows = query.fetch_all(pool).await?;
    let values = rows.into_iter().map(|row| {
        let status=row.get::<String,_>("status");
        let severity=row.get::<String,_>("remote_severity");
        let retryable=row.get::<bool,_>("is_retryable");
        let tone = if status=="rejected" || (status=="failed" && !retryable) {"danger"} else if severity.eq_ignore_ascii_case("warning") || status=="failed" {"warning"} else if status=="succeeded" {"success"} else {"neutral"};
        json!({"id":row.get::<Uuid,_>("id").to_string(),"invoiceId":row.get::<String,_>("invoice_id"),"action":title_action(&row.get::<String,_>("action")),"status":status,"occurredAt":row.get::<String,_>("occurred_at"),"detail":row.get::<String,_>("detail"),"tone":tone})
    }).collect();
    Ok((values,total))
}

fn parse_num(value: String) -> f64 { value.parse::<f64>().unwrap_or(0.0) }
fn compliance_label(status: &str) -> &'static str { match status { "Cleared"|"Cleared with warning"=>"Cleared", "Reported"|"Reported with warning"=>"Reported", "Rejected"|"Retry available"|"Reporting overdue"|"Needs review"=>"Needs review", _=>"Pending" } }
fn title_action(action: &str) -> String { action.split('_').map(|p| { let mut c=p.chars(); c.next().map(|f| f.to_uppercase().collect::<String>()+c.as_str()).unwrap_or_default() }).collect::<Vec<_>>().join(" ") }

async fn counts_and_summary(pool: &PgPool, business_id: &str, access: &ModuleAccessContext) -> Result<(RegisterCounts, RegisterSummary), sqlx::Error> {
    let (branches, devices)=scope_values(access);
    let mut sql=String::from(BASE_CTE);
    sql.push_str(r#"SELECT
      COUNT(*) AS all_count,
      COUNT(*) FILTER (WHERE raw_document_status='draft') AS drafts,
      COUNT(*) FILTER (WHERE operational_status IN ('Rejected','Retry available','Reporting overdue','Needs review','Cleared with warning','Reported with warning')) AS needs_attention,
      COUNT(*) FILTER (WHERE profile='Standard') AS clearance,
      COUNT(*) FILTER (WHERE profile='Simplified') AS reporting,
      COUNT(*) FILTER (WHERE operational_status IN ('Cleared','Cleared with warning')) AS cleared,
      COUNT(*) FILTER (WHERE operational_status IN ('Reported','Reported with warning')) AS reported,
      COUNT(*) FILTER (WHERE operational_status='Ready for clearance') AS ready_for_clearance,
      COUNT(*) FILTER (WHERE operational_status='Reporting pending') AS reporting_pending,
      COUNT(*) FILTER (WHERE operational_status='Reporting overdue') AS reporting_overdue,
      COALESCE(SUM(total_amount::numeric * accounting_sign) FILTER (WHERE raw_document_status<>'draft'),0)::text AS issued_value,
      COALESCE(SUM(tax_amount::numeric * accounting_sign) FILTER (WHERE raw_document_status<>'draft'),0)::text AS vat,
      COALESCE(SUM(GREATEST(outstanding_amount::numeric,0)) FILTER (WHERE raw_document_status<>'draft' AND accounting_sign>0),0)::text AS outstanding,
      COALESCE(SUM(GREATEST(total_amount::numeric-outstanding_amount::numeric,0)) FILTER (WHERE raw_document_status<>'draft' AND accounting_sign>0),0)::text AS collected,
      COALESCE(SUM(GREATEST(outstanding_amount::numeric,0)) FILTER (WHERE raw_document_status<>'draft' AND accounting_sign>0 AND outstanding_amount::numeric>0 AND due_date<>'' AND NULLIF(due_date,'')::date<CURRENT_DATE),0)::text AS overdue
      FROM base"#);
    let row=sqlx::query(&sql).bind(business_id).bind(access.broad_scope).bind(&branches).bind(&devices).fetch_one(pool).await?;
    let activity:i64=sqlx::query_scalar(r#"SELECT COUNT(*) FROM zatca_zatcasubmissionattempt a JOIN zatca_zatcadocumentrecord r ON r.id=a.record_id JOIN documents_document d ON d.id=r.document_id LEFT JOIN zatca_zatcaintegrationprofile p ON p.id=r.integration_profile_id WHERE a.business_id=$1::uuid AND r.phase_level='phase2' AND d.document_mode='zatca_phase2_production' AND p.environment='production' AND COALESCE(d.metadata->>'zatca_compliance_sample','false')<>'true' AND COALESCE(d.metadata->>'zatca_compliance_only','false')<>'true' AND ($2::boolean OR (COALESCE(p.issuing_branch_id::text,d.metadata->>'branch_id',d.input_payload->>'branch_id','')=ANY($3::text[]) OR p.id::text=ANY($4::text[]) OR p.device_id=ANY($4::text[]) OR COALESCE(d.metadata->>'device_id',d.input_payload->>'device_id','')=ANY($4::text[])))"#).bind(business_id).bind(access.broad_scope).bind(&branches).bind(&devices).fetch_one(pool).await?;
    Ok((RegisterCounts{all:row.get("all_count"),drafts:row.get("drafts"),needs_attention:row.get("needs_attention"),clearance:row.get("clearance"),reporting:row.get("reporting"),activity,cleared:row.get("cleared"),reported:row.get("reported"),ready_for_clearance:row.get("ready_for_clearance"),reporting_pending:row.get("reporting_pending"),reporting_overdue:row.get("reporting_overdue")}, RegisterSummary{issued_value:parse_num(row.get("issued_value")),vat:parse_num(row.get("vat")),outstanding:parse_num(row.get("outstanding")),collected:parse_num(row.get("collected")),overdue:parse_num(row.get("overdue"))}))
}

pub async fn register_handler(State(state): State<AppState>, Extension(principal): Extension<Principal>, headers: HeaderMap, Query(query): Query<RegisterQuery>) -> Response {
    let access=match access_for_zatca_retained_read(&state,&principal,&headers,query.business_id.as_deref()).await{Ok(v)=>v,Err(r)=>return r};
    let q=match query.normalize(){Ok(v)=>v,Err(r)=>return r};
    let business_id=&access.business.business_id;
    let result=if q.tab=="Activity" { fetch_activity_rows(&state.db,business_id,&access,&q,true).await } else { fetch_invoice_rows(&state.db,business_id,&access,&q,true).await };
    let (results,total)=match result{Ok(v)=>v,Err(e)=>return api_error(StatusCode::SERVICE_UNAVAILABLE,"zatca_register_unavailable",e)};
    let (counts,summary)=match counts_and_summary(&state.db,business_id,&access).await{Ok(v)=>v,Err(e)=>return api_error(StatusCode::SERVICE_UNAVAILABLE,"zatca_register_summary_unavailable",e)};
    let pages=std::cmp::max(1,(total+q.page_size-1)/q.page_size);
    Json(RegisterPage{results,total,page:q.page.min(pages),page_size:q.page_size,pages,counts,summary,engine:REGISTER_ENGINE,scope:scope_summary(&access),capabilities:Capabilities{can_export:access.has_permission("zatca.reports.export"),can_save_views:true}}).into_response()
}

fn csv_cell(value: &str) -> String { format!("\"{}\"",value.replace('"',"\"\"")) }

pub async fn register_export_handler(State(state): State<AppState>, Extension(principal): Extension<Principal>, headers: HeaderMap, Query(query): Query<RegisterQuery>) -> Response {
    let access=match access_for_zatca_retained_read(&state,&principal,&headers,query.business_id.as_deref()).await{Ok(v)=>v,Err(r)=>return r};
    if !access.has_permission("zatca.reports.export") { return api_error(StatusCode::FORBIDDEN,"zatca_register_export_denied","ZATCA reports export permission is required for full-query exports."); }
    let q=match query.normalize(){Ok(v)=>v,Err(r)=>return r};
    let result=if q.tab=="Activity" { fetch_activity_rows(&state.db,&access.business.business_id,&access,&q,false).await } else { fetch_invoice_rows(&state.db,&access.business.business_id,&access,&q,false).await };
    let (rows,total)=match result{Ok(v)=>v,Err(e)=>return api_error(StatusCode::SERVICE_UNAVAILABLE,"zatca_register_export_unavailable",e)};
    let mut out=String::new();
    if q.tab=="Activity" {
        out.push_str("Document,Action,Status,When,Detail\n");
        for row in rows { out.push_str(&["invoiceId","action","status","occurredAt","detail"].iter().map(|k| csv_cell(row.get(*k).and_then(Value::as_str).unwrap_or(""))).collect::<Vec<_>>().join(",")); out.push('\n'); }
    } else {
        out.push_str("Document,Type,Profile,Party,Issue date,Due date,Total,VAT,Balance,ZATCA,Accounting,Payment\n");
        for row in rows {
            let values=[value_text(&row,"displayId"),value_text(&row,"type"),value_text(&row,"profile"),value_text(&row,"party"),value_text(&row,"issueDate"),value_text(&row,"dueDate"),value_text(&row,"total"),value_text(&row,"vat"),value_text(&row,"balance"),value_text(&row,"operationalStatus"),value_text(&row,"accountingStatus"),value_text(&row,"paymentStatus")];
            out.push_str(&values.iter().map(|v|csv_cell(v)).collect::<Vec<_>>().join(",")); out.push('\n');
        }
    }
    let mut response=(StatusCode::OK,out).into_response();
    let headers=response.headers_mut();
    headers.insert(header::CONTENT_TYPE,HeaderValue::from_static("text/csv; charset=utf-8"));
    headers.insert(header::CONTENT_DISPOSITION,HeaderValue::from_static("attachment; filename=zatca-phase2-register.csv"));
    headers.insert(header::CACHE_CONTROL,HeaderValue::from_static("private, no-store"));
    headers.insert("x-zatca-query-authority",HeaderValue::from_static(REGISTER_ENGINE));
    if let Ok(value)=HeaderValue::from_str(&total.to_string()){headers.insert("x-zatca-query-row-count",value);}
    response
}

fn value_text(row:&Value,key:&str)->String { row.get(key).map(|v| if let Some(s)=v.as_str(){s.to_owned()}else{v.to_string()}).unwrap_or_default() }

fn validate_resource(resource:&str)->Result<String,Response>{ let resource=resource.trim(); if SAVED_RESOURCES.contains(&resource){Ok(resource.to_owned())}else{Err(api_error(StatusCode::BAD_REQUEST,"invalid_saved_view_resource","Unsupported Phase 2 saved-view resource."))} }
fn normalize_saved_name(name:&str)->Result<(String,String),Response>{ let clean=name.split_whitespace().collect::<Vec<_>>().join(" "); let clean=clean.chars().take(100).collect::<String>(); if clean.is_empty(){return Err(api_error(StatusCode::BAD_REQUEST,"saved_view_name_required","Saved view name is required."));} Ok((clean.clone(),clean.to_lowercase())) }
fn saved_view_json(row:&sqlx::postgres::PgRow)->Value{json!({"id":row.get::<Uuid,_>("id").to_string(),"resource":row.get::<String,_>("resource"),"name":row.get::<String,_>("name"),"state":row.get::<Value,_>("state"),"createdAt":row.get::<String,_>("created_at"),"updatedAt":row.get::<String,_>("updated_at")})}

pub async fn saved_views_list_handler(State(state):State<AppState>,Extension(principal):Extension<Principal>,headers:HeaderMap,Query(query):Query<SavedViewsQuery>)->Response{
    let access=match access_for_zatca_retained_read(&state,&principal,&headers,query.business_id.as_deref()).await{Ok(v)=>v,Err(r)=>return r};
    let resource=match query.resource.as_deref(){Some(v)=>match validate_resource(v){Ok(v)=>Some(v),Err(r)=>return r},None=>None};
    let result=sqlx::query(r#"SELECT id,resource,name,state,created_at::text AS created_at,updated_at::text AS updated_at FROM zatca_zatcasavedview WHERE business_id=$1::uuid AND user_id=$2 AND ($3::text IS NULL OR resource=$3) ORDER BY resource,lower(name),id"#).bind(&access.business.business_id).bind(principal.user_id).bind(resource).fetch_all(&state.db).await;
    match result{Ok(rows)=>Json(json!({"results":rows.iter().map(saved_view_json).collect::<Vec<_>>(),"authority":"postgres-zatca-saved-views-upgrade104"})).into_response(),Err(e)=>api_error(StatusCode::SERVICE_UNAVAILABLE,"saved_views_unavailable",e)}
}

pub async fn saved_view_create_handler(State(state):State<AppState>,Extension(principal):Extension<Principal>,headers:HeaderMap,Json(body):Json<CreateSavedViewRequest>)->Response{
    let access=match access_for_zatca(&state,&principal,&headers,body.business_id.as_deref()).await{Ok(v)=>v,Err(r)=>return r};
    let resource=match validate_resource(&body.resource){Ok(v)=>v,Err(r)=>return r};
    let (name,normalized)=match normalize_saved_name(&body.name){Ok(v)=>v,Err(r)=>return r};
    if !body.state.is_object(){return api_error(StatusCode::BAD_REQUEST,"invalid_saved_view_state","Saved view state must be an object.");}
    if body.state.to_string().len() > 16_384 { return api_error(StatusCode::PAYLOAD_TOO_LARGE,"saved_view_state_too_large","Saved view state exceeds the 16 KB limit."); }
    let count:Result<i64,_>=sqlx::query_scalar("SELECT COUNT(*) FROM zatca_zatcasavedview WHERE business_id=$1::uuid AND user_id=$2 AND resource=$3").bind(&access.business.business_id).bind(principal.user_id).bind(&resource).fetch_one(&state.db).await;
    match count{Ok(v) if v>=SAVED_VIEW_LIMIT=>return api_error(StatusCode::CONFLICT,"saved_view_limit_reached",format!("A maximum of {SAVED_VIEW_LIMIT} saved views is allowed per resource.")),Err(e)=>return api_error(StatusCode::SERVICE_UNAVAILABLE,"saved_views_unavailable",e),_=>{}}
    let result=sqlx::query(r#"INSERT INTO zatca_zatcasavedview (id,created_at,updated_at,business_id,user_id,resource,name,normalized_name,state) VALUES ($1,NOW(),NOW(),$2::uuid,$3,$4,$5,$6,$7) ON CONFLICT (business_id,user_id,resource,normalized_name) DO NOTHING RETURNING id,resource,name,state,created_at::text AS created_at,updated_at::text AS updated_at"#).bind(Uuid::new_v4()).bind(&access.business.business_id).bind(principal.user_id).bind(&resource).bind(&name).bind(&normalized).bind(body.state).fetch_optional(&state.db).await;
    match result{Ok(Some(row))=>(StatusCode::CREATED,Json(saved_view_json(&row))).into_response(),Ok(None)=>api_error(StatusCode::CONFLICT,"saved_view_name_exists","A saved view with that name already exists for this resource."),Err(e)=>api_error(StatusCode::SERVICE_UNAVAILABLE,"saved_view_create_failed",e)}
}

pub async fn saved_view_delete_handler(State(state):State<AppState>,Extension(principal):Extension<Principal>,headers:HeaderMap,Path(view_id):Path<Uuid>,Query(query):Query<SavedViewsQuery>)->Response{
    let access=match access_for_zatca(&state,&principal,&headers,query.business_id.as_deref()).await{Ok(v)=>v,Err(r)=>return r};
    let result=sqlx::query("DELETE FROM zatca_zatcasavedview WHERE id=$1 AND business_id=$2::uuid AND user_id=$3 RETURNING id").bind(view_id).bind(&access.business.business_id).bind(principal.user_id).fetch_optional(&state.db).await;
    match result{Ok(Some(_))=>StatusCode::NO_CONTENT.into_response(),Ok(None)=>api_error(StatusCode::NOT_FOUND,"saved_view_not_found","Saved view not found."),Err(e)=>api_error(StatusCode::SERVICE_UNAVAILABLE,"saved_view_delete_failed",e)}
}


// Historical GET paths keep strict command resolvers separate.
async fn access_for_zatca_retained_read(state: &AppState, principal: &Principal, headers: &HeaderMap, query_business: Option<&str>) -> Result<ModuleAccessContext, Response> {
    let access = resolve_module_read_access(&state.db, principal, selected_business(headers, query_business), "zatca")
        .await
        .map_err(business_error_response)?;
    if !access.has_permission("zatca.view") {
        return Err(api_error(StatusCode::FORBIDDEN, "zatca_view_denied", "ZATCA view permission is required."));
    }
    Ok(access)
}
