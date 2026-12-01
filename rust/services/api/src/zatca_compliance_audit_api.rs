use docgen_auth::resolve_module_read_access;
use axum::{
    extract::{Extension, Query, State},
    http::{header, HeaderMap, HeaderValue, StatusCode},
    response::{IntoResponse, Response},
    Json,
};
use chrono::NaiveDate;
use docgen_auth::{ModuleAccessContext, Principal};
use serde::{Deserialize, Serialize};
use serde_json::{json, Value};
use sqlx::{PgPool, Row};

use super::{api_error, business_error_response, selected_business, AppState};

const COMPLIANCE_ENGINE: &str = "rust-zatca-compliance-upgrade105";
const AUDIT_ENGINE: &str = "rust-zatca-audit-upgrade105";

#[derive(Debug, Serialize)]
#[serde(rename_all = "camelCase")]
struct ScopeSummary {
    mode: &'static str,
    summary: String,
}

#[derive(Debug, Serialize)]
#[serde(rename_all = "camelCase")]
struct ComplianceCapabilities {
    can_export: bool,
    can_export_evidence: bool,
    can_save_views: bool,
}

#[derive(Debug, Deserialize, Clone)]
pub struct ComplianceQuery {
    pub business_id: Option<String>,
    pub tab: Option<String>,
    pub search: Option<String>,
    pub profile: Option<String>,
    pub document_type: Option<String>,
    pub outcome: Option<String>,
    pub branch: Option<String>,
    pub device: Option<String>,
    pub evidence: Option<String>,
    pub from: Option<String>,
    pub to: Option<String>,
    pub sort: Option<String>,
    pub direction: Option<String>,
    pub page: Option<i64>,
    pub page_size: Option<i64>,
}

#[derive(Debug, Clone)]
struct NormalizedComplianceQuery {
    tab: String,
    search: String,
    profile: String,
    document_type: String,
    outcome: String,
    branch: String,
    device: String,
    evidence: String,
    from: Option<NaiveDate>,
    to: Option<NaiveDate>,
    sort: String,
    direction: String,
    page: i64,
    page_size: i64,
}

impl ComplianceQuery {
    fn normalize(&self) -> Result<NormalizedComplianceQuery, Response> {
        let tab = clean_choice(self.tab.as_deref().unwrap_or("Register"), &["Register", "Exceptions", "Evidence"])?;
        let profile = clean_choice(self.profile.as_deref().unwrap_or("All profiles"), &["All profiles", "Standard", "Simplified"])?;
        let document_type = clean_choice(self.document_type.as_deref().unwrap_or("All document types"), &["All document types", "Tax Invoice", "VAT Invoice", "Prepayment Tax Invoice", "Credit Note", "Debit Note"])?;
        let outcome = clean_choice(self.outcome.as_deref().unwrap_or("All outcomes"), &[
            "All outcomes", "Cleared", "Cleared with warning", "Reported", "Reported with warning", "Rejected", "Retry available", "Reporting overdue", "Reporting pending", "Ready for clearance", "Needs review", "Draft", "Pending",
        ])?;
        let evidence = clean_choice(self.evidence.as_deref().unwrap_or("All evidence states"), &["All evidence states", "Complete", "Recommended evidence missing", "Evidence review", "Draft"])?;
        let sort = clean_choice(self.sort.as_deref().unwrap_or("newest"), &["newest", "oldest", "document", "largest"])?;
        let direction = clean_choice(self.direction.as_deref().unwrap_or("desc"), &["asc", "desc"])?;
        let from = parse_optional_date(self.from.as_deref(), "from")?;
        let to = parse_optional_date(self.to.as_deref(), "to")?;
        if let (Some(from), Some(to)) = (from, to) {
            if from > to {
                return Err(api_error(StatusCode::BAD_REQUEST, "invalid_zatca_compliance_date_range", "Compliance report from date cannot be after to date."));
            }
        }
        Ok(NormalizedComplianceQuery {
            tab,
            search: self.search.as_deref().unwrap_or("").trim().chars().take(160).collect(),
            profile,
            document_type,
            outcome,
            branch: self.branch.as_deref().unwrap_or("All branches").trim().chars().take(180).collect(),
            device: self.device.as_deref().unwrap_or("All invoicing units").trim().chars().take(180).collect(),
            evidence,
            from,
            to,
            sort,
            direction,
            page: self.page.unwrap_or(1).clamp(1, 1_000_000),
            page_size: self.page_size.unwrap_or(25).clamp(1, 100),
        })
    }
}

#[derive(Debug, Deserialize, Clone)]
pub struct AuditQuery {
    pub business_id: Option<String>,
    pub search: Option<String>,
    pub category: Option<String>,
    pub status: Option<String>,
    pub window: Option<String>,
    pub page: Option<i64>,
    pub page_size: Option<i64>,
}

#[derive(Debug, Clone)]
struct NormalizedAuditQuery {
    search: String,
    category: String,
    status: String,
    window: String,
    page: i64,
    page_size: i64,
}

impl AuditQuery {
    fn normalize(&self) -> Result<NormalizedAuditQuery, Response> {
        Ok(NormalizedAuditQuery {
            search: self.search.as_deref().unwrap_or("").trim().chars().take(180).collect(),
            category: clean_choice(self.category.as_deref().unwrap_or("All categories"), &["All categories", "Document", "Validation", "Submission", "Delivery", "Accounting", "Relationship", "Evidence", "Device", "Credential"] )?,
            status: clean_choice(self.status.as_deref().unwrap_or("All statuses"), &["All statuses", "Success", "Attention", "Neutral"] )?,
            window: clean_choice(self.window.as_deref().unwrap_or("All time"), &["All time", "24 hours", "7 days", "30 days"] )?,
            page: self.page.unwrap_or(1).clamp(1, 1_000_000),
            page_size: self.page_size.unwrap_or(25).clamp(1, 100),
        })
    }
}

fn clean_choice(value: &str, allowed: &[&str]) -> Result<String, Response> {
    let value = value.trim();
    allowed.iter().find(|candidate| **candidate == value).map(|_| value.to_owned()).ok_or_else(|| {
        api_error(StatusCode::BAD_REQUEST, "invalid_zatca_compliance_query", format!("Unsupported query value: {value}"))
    })
}

fn parse_optional_date(value: Option<&str>, field: &str) -> Result<Option<NaiveDate>, Response> {
    let value = value.unwrap_or("").trim();
    if value.is_empty() { return Ok(None); }
    NaiveDate::parse_from_str(value, "%Y-%m-%d").map(Some).map_err(|_| api_error(StatusCode::BAD_REQUEST, "invalid_zatca_compliance_date", format!("{field} must use YYYY-MM-DD.")))
}



fn scope_values(access: &ModuleAccessContext) -> (Vec<String>, Vec<String>) {
    if access.broad_scope { return (Vec::new(), Vec::new()); }
    let branches = access.scopes.iter().filter(|scope| scope.scope_kind == "branch").map(|scope| scope.scope_target_id.clone()).collect();
    let devices = access.scopes.iter().filter(|scope| scope.scope_kind == "egs-unit").map(|scope| scope.scope_target_id.clone()).collect();
    (branches, devices)
}

fn scope_summary(access: &ModuleAccessContext) -> ScopeSummary {
    if access.broad_scope {
        ScopeSummary { mode: "company", summary: "Entire business".into() }
    } else {
        let labels = access.scopes.iter().map(|scope| scope.scope_label.trim()).filter(|label| !label.is_empty()).collect::<Vec<_>>();
        ScopeSummary { mode: "restricted", summary: if labels.is_empty() { "Restricted ZATCA scope".into() } else { labels.join(", ") } }
    }
}

const COMPLIANCE_CTE: &str = r#"
WITH base AS (
 SELECT
   d.id,
   r.id AS record_id,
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
   COALESCE(d.currency,'SAR') AS currency,
   d.subtotal_amount::text AS taxable_amount,
   d.tax_amount::text AS tax_amount,
   d.total_amount::text AS total_amount,
   d.status AS raw_document_status,
   COALESCE(p.issuing_branch_id::text, d.metadata->>'branch_id', d.input_payload->>'branch_id', '') AS branch_id,
   COALESCE(p.id::text, d.metadata->>'device_id', d.input_payload->>'device_id', '') AS device_id,
   COALESCE(NULLIF(b.name,''), NULLIF(d.metadata->>'branch_name',''), NULLIF(p.metadata->>'branch_name',''), NULLIF(p.metadata->>'branch',''), NULLIF(COALESCE(p.issuing_branch_id::text, d.metadata->>'branch_id', d.input_payload->>'branch_id', ''),''), 'Not resolved') AS branch_name,
   COALESCE(NULLIF(p.solution_name,''), NULLIF(p.device_id,''), NULLIF(COALESCE(d.metadata->>'device_id', d.input_payload->>'device_id', ''),''), 'Not resolved') AS device_name,
   COALESCE(r.compliance_status,'') AS compliance_status,
   CASE WHEN lower(COALESCE(r.invoice_profile,''))='simplified' THEN 'Reporting' ELSE 'Clearance' END AS submission_action,
   COALESCE(NULLIF(d.input_payload->>'evidence_policy',''), NULLIF(d.metadata->>'evidence_policy',''), CASE WHEN def.code IN ('credit_note','debit_note') THEN 'Recommended' ELSE '' END) AS adjustment_evidence_policy,
   COALESCE(ast.attempts,0) AS attempts,
   COALESCE(ast.warning_codes, ARRAY[]::text[]) AS warning_codes,
   COALESCE(att.business_evidence_count,0) AS business_evidence_count,
   (
      CASE WHEN snap.id IS NOT NULL THEN 1 ELSE 0 END
      + CASE WHEN COALESCE(NULLIF(r.signed_xml_artifact_path,''),NULLIF(r.xml_artifact_path,''),NULLIF(r.xml_hash,''),NULLIF(r.xml_content,'')) IS NOT NULL THEN 1 ELSE 0 END
      + CASE WHEN COALESCE(NULLIF(r.cleared_xml_artifact_path,''),NULLIF(r.cleared_xml_content,'')) IS NOT NULL THEN 1 ELSE 0 END
      + CASE WHEN r.sdk_validated_at IS NOT NULL OR NULLIF(r.sdk_validation_status,'') IS NOT NULL THEN 1 ELSE 0 END
      + CASE WHEN NULLIF(r.qr_code_base64,'') IS NOT NULL THEN 1 ELSE 0 END
      + COALESCE(ast.attempts,0)
   )::bigint AS technical_evidence_count,
   COALESCE(del.delivery_evidence_count,0) AS delivery_evidence_count,
   COALESCE(parent_rel.relation_type,'') AS parent_relation_type,
   COALESCE(parent_rel.source_display_id,'') AS parent_display_id,
   COALESCE(children.related_count,0) AS related_count,
   COALESCE(rj.first_due_at::text,'') AS reporting_due_at,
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
 LEFT JOIN zatca_zatcaissuingbranch b ON b.id=p.issuing_branch_id
 LEFT JOIN zatca_zatcadocumentsnapshot snap ON snap.document_id=d.id AND snap.business_id=d.business_id AND snap.is_locked=TRUE
 LEFT JOIN LATERAL (
   SELECT a.* FROM zatca_zatcasubmissionattempt a
   WHERE a.record_id=r.id
   ORDER BY COALESCE(a.completed_at,a.submitted_at,a.created_at) DESC, a.id DESC
   LIMIT 1
 ) la ON TRUE
 LEFT JOIN LATERAL (
   SELECT COUNT(*)::bigint AS attempts,
          COALESCE(array_agg(DISTINCT a.remote_error_code) FILTER (WHERE lower(COALESCE(a.remote_severity,''))='warning' AND NULLIF(a.remote_error_code,'') IS NOT NULL), ARRAY[]::text[]) AS warning_codes
   FROM zatca_zatcasubmissionattempt a
   WHERE a.record_id=r.id AND a.action IN ('clearance','reporting')
 ) ast ON TRUE
 LEFT JOIN LATERAL (
   SELECT COUNT(*)::bigint AS business_evidence_count FROM documents_documentattachment da WHERE da.document_id=d.id
 ) att ON TRUE
 LEFT JOIN LATERAL (
   SELECT COUNT(*)::bigint AS delivery_evidence_count FROM audits_auditevent ae
   WHERE ae.payload->>'document_id'=d.id::text
     AND (ae.action LIKE 'zatca.phase2.customer_delivery.%' OR ae.action LIKE 'documents.customer_delivery.%')
 ) del ON TRUE
 LEFT JOIN LATERAL (
   SELECT rel.relation_type, COALESCE(NULLIF(src.document_number,''),src.id::text) AS source_display_id
   FROM documents_documentrelation rel JOIN documents_document src ON src.id=rel.from_document_id
   WHERE rel.to_document_id=d.id
   ORDER BY rel.created_at DESC, rel.id DESC LIMIT 1
 ) parent_rel ON TRUE
 LEFT JOIN LATERAL (
   SELECT COUNT(*)::bigint AS related_count FROM documents_documentrelation rel WHERE rel.from_document_id=d.id
 ) children ON TRUE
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
), enriched AS (
 SELECT base.*,
   (business_evidence_count + technical_evidence_count + delivery_evidence_count)::bigint AS evidence_count,
   CASE
     WHEN raw_document_status='draft' THEN 'Draft'
     WHEN adjustment_evidence_policy='Required internally' AND business_evidence_count=0 THEN 'Evidence review'
     WHEN adjustment_evidence_policy='Recommended' AND business_evidence_count=0 THEN 'Recommended evidence missing'
     WHEN technical_evidence_count >= 2 THEN 'Complete'
     ELSE 'Evidence review'
   END AS evidence_state,
   CASE
     WHEN parent_display_id<>'' AND parent_relation_type='settles' THEN 'Applies ' || parent_display_id
     WHEN parent_display_id<>'' THEN 'Adjusts ' || parent_display_id
     WHEN related_count>0 THEN related_count::text || CASE WHEN related_count=1 THEN ' linked note' ELSE ' linked notes' END
     ELSE 'Primary document'
   END AS relationship,
   CASE
     WHEN profile='Standard' THEN 'Not applicable'
     WHEN operational_status IN ('Reported','Reported with warning') THEN 'Reported'
     WHEN operational_status='Reporting overdue' THEN 'Overdue'
     ELSE 'Pending'
   END AS reporting_state
 FROM base
)
"#;

fn compliance_filter_sql(include_tab: bool) -> String {
    let mut sql = String::from(" WHERE 1=1 ");
    if include_tab {
        sql.push_str(" AND ($5='Register' OR ($5='Exceptions' AND operational_status IN ('Rejected','Retry available','Reporting overdue','Needs review','Cleared with warning','Reported with warning')) OR ($5='Evidence' AND raw_document_status<>'draft')) ");
    }
    sql.push_str(r#"
 AND ($6='' OR lower(display_id || ' ' || document_type || ' ' || party || ' ' || branch_name || ' ' || device_name || ' ' || operational_status || ' ' || relationship) LIKE '%' || lower($6) || '%')
 AND ($7='All profiles' OR profile=$7)
 AND ($8='All document types' OR ($8='Tax Invoice' AND document_type='VAT Invoice') OR document_type=$8)
 AND ($9='All outcomes' OR operational_status=$9)
 AND ($10='All branches' OR branch_name=$10 OR branch_id=$10)
 AND ($11='All invoicing units' OR device_name=$11 OR device_id=$11)
 AND ($12='All evidence states' OR evidence_state=$12)
 AND ($13::date IS NULL OR NULLIF(issue_date,'')::date >= $13::date)
 AND ($14::date IS NULL OR NULLIF(issue_date,'')::date <= $14::date)
"#);
    sql
}

fn compliance_order_sql(query: &NormalizedComplianceQuery) -> &'static str {
    match (query.sort.as_str(), query.direction.as_str()) {
        ("oldest", _) => " ORDER BY NULLIF(issue_date,'')::date ASC NULLS LAST, id ASC",
        ("document", "desc") => " ORDER BY display_id DESC, id DESC",
        ("document", _) => " ORDER BY display_id ASC, id ASC",
        ("largest", "asc") => " ORDER BY abs(total_amount::numeric) ASC, id ASC",
        ("largest", _) => " ORDER BY abs(total_amount::numeric) DESC, id DESC",
        (_, "asc") => " ORDER BY NULLIF(issue_date,'')::date ASC NULLS LAST, id ASC",
        _ => " ORDER BY NULLIF(issue_date,'')::date DESC NULLS LAST, id DESC",
    }
}

async fn fetch_compliance_rows(pool: &PgPool, business_id: &str, access: &ModuleAccessContext, q: &NormalizedComplianceQuery, paginate: bool) -> Result<(Vec<Value>, i64), sqlx::Error> {
    let (branches, devices) = scope_values(access);
    let mut count_sql = String::from(COMPLIANCE_CTE);
    count_sql.push_str("SELECT COUNT(*) FROM enriched");
    count_sql.push_str(&compliance_filter_sql(true));
    let total: i64 = sqlx::query_scalar(&count_sql)
        .bind(business_id).bind(access.broad_scope).bind(&branches).bind(&devices)
        .bind(&q.tab).bind(&q.search).bind(&q.profile).bind(&q.document_type).bind(&q.outcome).bind(&q.branch).bind(&q.device).bind(&q.evidence).bind(q.from).bind(q.to)
        .fetch_one(pool).await?;
    let pages = std::cmp::max(1, (total + q.page_size - 1) / q.page_size);
    let safe_page = q.page.min(pages);
    let mut sql = String::from(COMPLIANCE_CTE);
    sql.push_str(r#"SELECT id,record_id,display_id,document_type,profile,party,issue_date,currency,taxable_amount,tax_amount,total_amount,raw_document_status,branch_id,branch_name,device_id,device_name,compliance_status,submission_action,adjustment_evidence_policy,attempts,warning_codes,business_evidence_count,technical_evidence_count,delivery_evidence_count,evidence_count,evidence_state,relationship,related_count,reporting_due_at,reporting_state,operational_status,accounting_sign FROM enriched"#);
    sql.push_str(&compliance_filter_sql(true));
    sql.push_str(compliance_order_sql(q));
    if paginate { sql.push_str(" LIMIT $15 OFFSET $16"); }
    let mut query = sqlx::query(&sql)
        .bind(business_id).bind(access.broad_scope).bind(&branches).bind(&devices)
        .bind(&q.tab).bind(&q.search).bind(&q.profile).bind(&q.document_type).bind(&q.outcome).bind(&q.branch).bind(&q.device).bind(&q.evidence).bind(q.from).bind(q.to);
    if paginate { query = query.bind(q.page_size).bind((safe_page - 1) * q.page_size); }
    let rows = query.fetch_all(pool).await?;
    let values = rows.into_iter().map(compliance_row_json).collect();
    Ok((values, total))
}

fn parse_num(value: String) -> f64 { value.parse::<f64>().unwrap_or(0.0) }

fn compliance_tone(status: &str) -> &'static str {
    match status {
        "Cleared" | "Reported" => "success",
        "Rejected" | "Reporting overdue" => "danger",
        "Retry available" | "Needs review" | "Cleared with warning" | "Reported with warning" | "Reporting pending" => "warning",
        _ => "neutral",
    }
}

fn compliance_label(status: &str) -> &'static str {
    match status {
        "Cleared" | "Cleared with warning" => "Cleared",
        "Reported" | "Reported with warning" => "Reported",
        "Rejected" | "Retry available" | "Reporting overdue" | "Needs review" => "Needs review",
        _ => "Pending",
    }
}

fn compliance_row_json(row: sqlx::postgres::PgRow) -> Value {
    let operational_status = row.get::<String,_>("operational_status");
    let taxable = parse_num(row.get::<String,_>("taxable_amount"));
    let vat = parse_num(row.get::<String,_>("tax_amount"));
    let total = parse_num(row.get::<String,_>("total_amount"));
    let sign = row.get::<i32,_>("accounting_sign") as f64;
    let raw_status = row.get::<String,_>("raw_document_status");
    json!({
        "recordId": row.get::<uuid::Uuid,_>("record_id").to_string(),
        "invoice": {
            "id": row.get::<uuid::Uuid,_>("id").to_string(),
            "displayId": row.get::<String,_>("display_id"),
            "type": row.get::<String,_>("document_type"),
            "profile": row.get::<String,_>("profile"),
            "party": row.get::<String,_>("party"),
            "issueDate": row.get::<String,_>("issue_date"),
            "currency": row.get::<String,_>("currency"),
            "documentStatus": if raw_status=="draft" { "Draft" } else { "Issued" },
            "submissionAction": row.get::<String,_>("submission_action"),
            "complianceStatus": compliance_label(&operational_status),
            "adjustmentEvidencePolicy": row.get::<String,_>("adjustment_evidence_policy"),
        },
        "operationalStatus": operational_status,
        "tone": compliance_tone(&operational_status),
        "branchId": row.get::<String,_>("branch_id"),
        "branchName": row.get::<String,_>("branch_name"),
        "deviceId": row.get::<String,_>("device_id"),
        "deviceName": row.get::<String,_>("device_name"),
        "attempts": row.get::<i64,_>("attempts"),
        "warningCodes": row.get::<Vec<String>,_>("warning_codes"),
        "reportingWindow": row.get::<String,_>("reporting_due_at"),
        "reportingState": row.get::<String,_>("reporting_state"),
        "signedTaxable": taxable * sign,
        "signedVat": vat * sign,
        "signedTotal": total * sign,
        "businessEvidenceCount": row.get::<i64,_>("business_evidence_count"),
        "technicalEvidenceCount": row.get::<i64,_>("technical_evidence_count"),
        "deliveryEvidenceCount": row.get::<i64,_>("delivery_evidence_count"),
        "evidenceCount": row.get::<i64,_>("evidence_count"),
        "evidenceState": row.get::<String,_>("evidence_state"),
        "relationship": row.get::<String,_>("relationship"),
        "relatedCount": row.get::<i64,_>("related_count"),
    })
}

#[derive(Debug, Serialize)]
#[serde(rename_all = "camelCase")]
struct ComplianceSummary {
    documents: i64,
    retained_documents: i64,
    issued_documents: i64,
    accepted: i64,
    exceptions: i64,
    warnings: i64,
    reporting_overdue: i64,
    evidence_complete: i64,
    taxable: f64,
    vat: f64,
    total: f64,
}

async fn compliance_summary(pool: &PgPool, business_id: &str, access: &ModuleAccessContext, q: &NormalizedComplianceQuery, filtered: bool) -> Result<ComplianceSummary, sqlx::Error> {
    let (branches, devices) = scope_values(access);
    let mut sql = String::from(COMPLIANCE_CTE);
    sql.push_str(r#"SELECT COUNT(*) AS documents,
      COUNT(*) FILTER (WHERE raw_document_status<>'draft') AS retained_documents,
      COUNT(*) FILTER (WHERE raw_document_status<>'draft') AS issued_documents,
      COUNT(*) FILTER (WHERE operational_status IN ('Cleared','Cleared with warning','Reported','Reported with warning')) AS accepted,
      COUNT(*) FILTER (WHERE operational_status IN ('Rejected','Retry available','Reporting overdue','Needs review')) AS exceptions,
      COUNT(*) FILTER (WHERE operational_status IN ('Cleared with warning','Reported with warning')) AS warnings,
      COUNT(*) FILTER (WHERE operational_status='Reporting overdue') AS reporting_overdue,
      COUNT(*) FILTER (WHERE raw_document_status<>'draft' AND evidence_state='Complete') AS evidence_complete,
      COALESCE(SUM(taxable_amount::numeric * accounting_sign) FILTER (WHERE raw_document_status<>'draft'),0)::text AS taxable,
      COALESCE(SUM(tax_amount::numeric * accounting_sign) FILTER (WHERE raw_document_status<>'draft'),0)::text AS vat,
      COALESCE(SUM(total_amount::numeric * accounting_sign) FILTER (WHERE raw_document_status<>'draft'),0)::text AS total
      FROM enriched"#);
    if filtered { sql.push_str(&compliance_filter_sql(true)); }
    let row = if filtered {
        sqlx::query(&sql)
            .bind(business_id).bind(access.broad_scope).bind(&branches).bind(&devices)
            .bind(&q.tab).bind(&q.search).bind(&q.profile).bind(&q.document_type).bind(&q.outcome).bind(&q.branch).bind(&q.device).bind(&q.evidence).bind(q.from).bind(q.to)
            .fetch_one(pool).await?
    } else {
        sqlx::query(&sql).bind(business_id).bind(access.broad_scope).bind(&branches).bind(&devices).fetch_one(pool).await?
    };
    Ok(ComplianceSummary {
        documents: row.get("documents"),
        retained_documents: row.get("retained_documents"),
        issued_documents: row.get("issued_documents"),
        accepted: row.get("accepted"),
        exceptions: row.get("exceptions"),
        warnings: row.get("warnings"),
        reporting_overdue: row.get("reporting_overdue"),
        evidence_complete: row.get("evidence_complete"),
        taxable: parse_num(row.get("taxable")),
        vat: parse_num(row.get("vat")),
        total: parse_num(row.get("total")),
    })
}

async fn compliance_filter_options(pool: &PgPool, business_id: &str, access: &ModuleAccessContext) -> Result<Value, sqlx::Error> {
    let (branches, devices) = scope_values(access);
    let sql = format!("{COMPLIANCE_CTE} SELECT COALESCE(array_agg(DISTINCT branch_name ORDER BY branch_name) FILTER (WHERE branch_name<>'Not resolved'),ARRAY[]::text[]) AS branches, COALESCE(array_agg(DISTINCT device_name ORDER BY device_name) FILTER (WHERE device_name<>'Not resolved'),ARRAY[]::text[]) AS devices FROM enriched");
    let row = sqlx::query(&sql).bind(business_id).bind(access.broad_scope).bind(&branches).bind(&devices).fetch_one(pool).await?;
    Ok(json!({"branches":row.get::<Vec<String>,_>("branches"),"devices":row.get::<Vec<String>,_>("devices")}))
}

async fn compliance_tab_counts(pool: &PgPool, business_id: &str, access: &ModuleAccessContext, q: &NormalizedComplianceQuery) -> Result<Value, sqlx::Error> {
    let (branches, devices) = scope_values(access);
    let mut sql=String::from(COMPLIANCE_CTE);
    sql.push_str("SELECT COUNT(*) AS register_count, COUNT(*) FILTER (WHERE operational_status IN ('Rejected','Retry available','Reporting overdue','Needs review','Cleared with warning','Reported with warning')) AS exception_count, COUNT(*) FILTER (WHERE raw_document_status<>'draft') AS evidence_count FROM enriched");
    sql.push_str(&compliance_filter_sql(false));
    let row=sqlx::query(&sql).bind(business_id).bind(access.broad_scope).bind(&branches).bind(&devices)
        .bind("Register").bind(&q.search).bind(&q.profile).bind(&q.document_type).bind(&q.outcome).bind(&q.branch).bind(&q.device).bind(&q.evidence).bind(q.from).bind(q.to).fetch_one(pool).await?;
    Ok(json!({"register":row.get::<i64,_>("register_count"),"exceptions":row.get::<i64,_>("exception_count"),"evidence":row.get::<i64,_>("evidence_count")}))
}

pub async fn compliance_reports_handler(State(state): State<AppState>, Extension(principal): Extension<Principal>, headers: HeaderMap, Query(query): Query<ComplianceQuery>) -> Response {
    let access=match access_for_zatca_retained_read(&state,&principal,&headers,query.business_id.as_deref()).await{Ok(value)=>value,Err(response)=>return response};
    let q=match query.normalize(){Ok(value)=>value,Err(response)=>return response};
    let business_id=&access.business.business_id;
    let (rows,total)=match fetch_compliance_rows(&state.db,business_id,&access,&q,true).await{Ok(value)=>value,Err(error)=>return api_error(StatusCode::SERVICE_UNAVAILABLE,"zatca_compliance_reports_unavailable",error)};
    let summary=match compliance_summary(&state.db,business_id,&access,&q,true).await{Ok(value)=>value,Err(error)=>return api_error(StatusCode::SERVICE_UNAVAILABLE,"zatca_compliance_summary_unavailable",error)};
    let workspace_summary=match compliance_summary(&state.db,business_id,&access,&q,false).await{Ok(value)=>value,Err(error)=>return api_error(StatusCode::SERVICE_UNAVAILABLE,"zatca_compliance_workspace_summary_unavailable",error)};
    let filter_options=match compliance_filter_options(&state.db,business_id,&access).await{Ok(value)=>value,Err(error)=>return api_error(StatusCode::SERVICE_UNAVAILABLE,"zatca_compliance_filter_options_unavailable",error)};
    let tab_counts=match compliance_tab_counts(&state.db,business_id,&access,&q).await{Ok(value)=>value,Err(error)=>return api_error(StatusCode::SERVICE_UNAVAILABLE,"zatca_compliance_tab_counts_unavailable",error)};
    let pages=std::cmp::max(1,(total+q.page_size-1)/q.page_size);
    Json(json!({"results":rows,"total":total,"page":q.page.min(pages),"pageSize":q.page_size,"pages":pages,"summary":summary,"workspaceSummary":workspace_summary,"filterOptions":filter_options,"tabCounts":tab_counts,"scope":scope_summary(&access),"engine":COMPLIANCE_ENGINE,"capabilities":ComplianceCapabilities{can_export:access.has_permission("zatca.reports.export"),can_export_evidence:access.has_permission("zatca.evidence.export"),can_save_views:true}})).into_response()
}

fn csv_cell(value: &str) -> String { format!("\"{}\"", value.replace('"', "\"\"")) }
fn value_text(row: &Value, key: &str) -> String { row.get(key).map(|value| if let Some(text)=value.as_str(){text.to_owned()}else{value.to_string()}).unwrap_or_default() }

pub async fn compliance_reports_export_handler(State(state): State<AppState>, Extension(principal): Extension<Principal>, headers: HeaderMap, Query(query): Query<ComplianceQuery>) -> Response {
    let access=match access_for_zatca_retained_read(&state,&principal,&headers,query.business_id.as_deref()).await{Ok(value)=>value,Err(response)=>return response};
    if !access.has_permission("zatca.reports.export") { return api_error(StatusCode::FORBIDDEN,"zatca_compliance_export_denied","ZATCA reports export permission is required for full compliance-query exports."); }
    let q=match query.normalize(){Ok(value)=>value,Err(response)=>return response};
    let (rows,total)=match fetch_compliance_rows(&state.db,&access.business.business_id,&access,&q,false).await{Ok(value)=>value,Err(error)=>return api_error(StatusCode::SERVICE_UNAVAILABLE,"zatca_compliance_export_unavailable",error)};
    let mut out=String::from("Document,Type,Profile,Issue date,Party,Branch,EGS,ZATCA status,Submission lane,Attempts,Warnings,Taxable,VAT,Total,Evidence state,Evidence count,Relationship\n");
    for row in rows {
        let invoice=row.get("invoice").cloned().unwrap_or_else(||json!({}));
        let warning_codes=row.get("warningCodes").and_then(Value::as_array).map(|values| values.iter().filter_map(Value::as_str).collect::<Vec<_>>().join(" | ")).unwrap_or_default();
        let values=[value_text(&invoice,"displayId"),value_text(&invoice,"type"),value_text(&invoice,"profile"),value_text(&invoice,"issueDate"),value_text(&invoice,"party"),value_text(&row,"branchName"),value_text(&row,"deviceName"),value_text(&row,"operationalStatus"),value_text(&invoice,"submissionAction"),value_text(&row,"attempts"),warning_codes,value_text(&row,"signedTaxable"),value_text(&row,"signedVat"),value_text(&row,"signedTotal"),value_text(&row,"evidenceState"),value_text(&row,"evidenceCount"),value_text(&row,"relationship")];
        out.push_str(&values.iter().map(|value|csv_cell(value)).collect::<Vec<_>>().join(","));out.push('\n');
    }
    csv_response(out,"zatca-phase2-compliance-register.csv",COMPLIANCE_ENGINE,total)
}

pub async fn compliance_evidence_manifest_handler(State(state): State<AppState>, Extension(principal): Extension<Principal>, headers: HeaderMap, Query(query): Query<ComplianceQuery>) -> Response {
    let access=match access_for_zatca_retained_read(&state,&principal,&headers,query.business_id.as_deref()).await{Ok(value)=>value,Err(response)=>return response};
    if !access.has_permission("zatca.evidence.export") { return api_error(StatusCode::FORBIDDEN,"zatca_compliance_evidence_export_denied","ZATCA evidence export permission is required for compliance evidence manifests."); }
    let q=match query.normalize(){Ok(value)=>value,Err(response)=>return response};
    let (rows,total)=match fetch_compliance_rows(&state.db,&access.business.business_id,&access,&q,false).await{Ok(value)=>value,Err(error)=>return api_error(StatusCode::SERVICE_UNAVAILABLE,"zatca_compliance_evidence_manifest_unavailable",error)};
    let summary=match compliance_summary(&state.db,&access.business.business_id,&access,&q,true).await{Ok(value)=>value,Err(error)=>return api_error(StatusCode::SERVICE_UNAVAILABLE,"zatca_compliance_summary_unavailable",error)};
    let documents=rows.into_iter().map(|row|json!({"recordId":row.get("recordId"),"document":row.get("invoice"),"branch":{"id":row.get("branchId"),"name":row.get("branchName")},"egs":{"id":row.get("deviceId"),"name":row.get("deviceName")},"operationalStatus":row.get("operationalStatus"),"attempts":row.get("attempts"),"warningCodes":row.get("warningCodes"),"relationship":row.get("relationship"),"evidenceState":row.get("evidenceState"),"evidenceCounts":{"business":row.get("businessEvidenceCount"),"technical":row.get("technicalEvidenceCount"),"delivery":row.get("deliveryEvidenceCount"),"total":row.get("evidenceCount")}})).collect::<Vec<_>>();
    let mut response=Json(json!({"packageVersion":"2.0","packageType":"ZATCA Phase 2 server-authoritative compliance evidence manifest","generatedBy":COMPLIANCE_ENGINE,"scope":scope_summary(&access),"summary":summary,"documents":documents,"documentCount":total,"note":"Manifest indexes retained authority. Individual immutable evidence packs remain downloadable from each ZATCA document record."})).into_response();
    response.headers_mut().insert(header::CACHE_CONTROL,HeaderValue::from_static("private, no-store"));
    response.headers_mut().insert(header::CONTENT_DISPOSITION,HeaderValue::from_static("attachment; filename=zatca-phase2-compliance-evidence-manifest.json"));
    response
}

fn csv_response(body:String, filename:&'static str, engine:&'static str, total:i64)->Response{
    let mut response=(StatusCode::OK,body).into_response();
    response.headers_mut().insert(header::CONTENT_TYPE,HeaderValue::from_static("text/csv; charset=utf-8"));
    response.headers_mut().insert(header::CONTENT_DISPOSITION,HeaderValue::from_str(&format!("attachment; filename={filename}")).unwrap_or_else(|_|HeaderValue::from_static("attachment")));
    response.headers_mut().insert(header::CACHE_CONTROL,HeaderValue::from_static("private, no-store"));
    response.headers_mut().insert("x-zatca-query-authority",HeaderValue::from_static(engine));
    if let Ok(value)=HeaderValue::from_str(&total.to_string()){response.headers_mut().insert("x-zatca-query-row-count",value);}
    response
}

const AUDIT_CTE: &str = r#"
WITH doc_scope AS (
 SELECT d.id, r.id AS record_id,
        COALESCE(NULLIF(d.document_number,''),d.id::text) AS display_id,
        COALESCE(p.issuing_branch_id::text,d.metadata->>'branch_id',d.input_payload->>'branch_id','') AS branch_id,
        COALESCE(p.id::text,d.metadata->>'device_id',d.input_payload->>'device_id','') AS device_id,
        (COALESCE(att.cnt,0) + COALESCE(attempts.cnt,0)
          + CASE WHEN snap.id IS NOT NULL THEN 1 ELSE 0 END
          + CASE WHEN COALESCE(NULLIF(r.signed_xml_artifact_path,''),NULLIF(r.xml_artifact_path,''),NULLIF(r.xml_hash,''),NULLIF(r.xml_content,'')) IS NOT NULL THEN 1 ELSE 0 END
          + CASE WHEN COALESCE(NULLIF(r.cleared_xml_artifact_path,''),NULLIF(r.cleared_xml_content,'')) IS NOT NULL THEN 1 ELSE 0 END
          + CASE WHEN NULLIF(r.qr_code_base64,'') IS NOT NULL THEN 1 ELSE 0 END
        )::bigint AS evidence_count
 FROM documents_document d
 JOIN zatca_zatcadocumentrecord r ON r.document_id=d.id AND r.business_id=d.business_id AND r.phase_level='phase2'
 LEFT JOIN zatca_zatcaintegrationprofile p ON p.id=r.integration_profile_id
 LEFT JOIN zatca_zatcadocumentsnapshot snap ON snap.document_id=d.id AND snap.business_id=d.business_id AND snap.is_locked=TRUE
 LEFT JOIN LATERAL (SELECT COUNT(*)::bigint AS cnt FROM documents_documentattachment da WHERE da.document_id=d.id) att ON TRUE
 LEFT JOIN LATERAL (SELECT COUNT(*)::bigint AS cnt FROM zatca_zatcasubmissionattempt sa WHERE sa.record_id=r.id) attempts ON TRUE
 WHERE d.business_id=$1::uuid
   AND d.document_mode IN ('zatca_phase2_sandbox','zatca_phase2_production')
   AND ($2::boolean OR (
       COALESCE(p.issuing_branch_id::text,d.metadata->>'branch_id',d.input_payload->>'branch_id','')=ANY($3::text[])
       OR p.id::text=ANY($4::text[]) OR p.device_id=ANY($4::text[])
       OR COALESCE(d.metadata->>'device_id',d.input_payload->>'device_id','')=ANY($4::text[])
   ))
), events AS (
 SELECT 'status:'||h.id::text AS id,h.created_at AS occurred_at,
        COALESCE(NULLIF(u.full_name,''),NULLIF(u.username,''),NULLIF(u.email,''),'System') AS actor,
        'Document'::text AS category,'Document status changed'::text AS action,
        (COALESCE(NULLIF(h.from_status,''),'Created')||' → '||h.to_status||CASE WHEN NULLIF(h.reason,'') IS NOT NULL THEN ' · '||h.reason ELSE '' END) AS detail,
        ds.display_id AS target,initcap(replace(h.to_status,'_',' ')) AS status,'neutral'::text AS tone,'invoice'::text AS target_kind,
        ds.id::text AS invoice_id,''::text AS submission_event_id,''::text AS device_id,ds.record_id::text AS record_id,ds.evidence_count
 FROM documents_documentstatushistory h JOIN doc_scope ds ON ds.id=h.document_id LEFT JOIN accounts_user u ON u.id=h.changed_by_id
 UNION ALL
 SELECT 'submission:'||a.id::text,COALESCE(a.completed_at,a.submitted_at,a.created_at),
        COALESCE(NULLIF(u.full_name,''),NULLIF(u.username,''),NULLIF(u.email,''),'System'),
        'Submission',initcap(a.action)||' · '||initcap(a.status),
        COALESCE(NULLIF(a.remote_message,''),NULLIF(a.error_message,''),NULLIF(a.remote_error_code,''),'ZATCA submission attempt recorded.'),
        ds.display_id,initcap(a.status),
        CASE WHEN a.status='succeeded' AND lower(COALESCE(a.remote_severity,''))<>'warning' THEN 'success' WHEN a.status='rejected' OR (a.status='failed' AND NOT a.is_retryable) THEN 'danger' WHEN a.status='failed' OR lower(COALESCE(a.remote_severity,''))='warning' THEN 'warning' ELSE 'neutral' END,
        'attempt',ds.id::text,a.id::text,'',ds.record_id::text,ds.evidence_count
 FROM zatca_zatcasubmissionattempt a JOIN doc_scope ds ON ds.record_id=a.record_id LEFT JOIN accounts_user u ON u.id=a.created_by_id
 UNION ALL
 SELECT 'relationship:'||rel.id::text,rel.created_at,
        COALESCE(NULLIF(u.full_name,''),NULLIF(u.username,''),NULLIF(u.email,''),'System'),
        'Relationship',initcap(replace(rel.relation_type,'_',' '))||' relationship retained',
        COALESCE(NULLIF(rel.notes,''),'Related-document lineage retained.'),
        ds.display_id,'Linked','neutral','invoice',ds.id::text,'','',ds.record_id::text,ds.evidence_count
 FROM documents_documentrelation rel JOIN doc_scope ds ON ds.id=rel.from_document_id LEFT JOIN accounts_user u ON u.id=rel.created_by_id
 UNION ALL
 SELECT 'evidence:'||da.id::text,da.created_at,
        COALESCE(NULLIF(u.full_name,''),NULLIF(u.username,''),NULLIF(u.email,''),'System'),
        'Evidence','Business evidence retained',COALESCE(NULLIF(da.label,''),da.original_filename),ds.display_id,'Retained','neutral','invoice',ds.id::text,'','',ds.record_id::text,ds.evidence_count
 FROM documents_documentattachment da JOIN doc_scope ds ON ds.id=da.document_id LEFT JOIN accounts_user u ON u.id=da.created_by_id
 UNION ALL
 SELECT 'audit:'||ae.id::text,ae.created_at,
        COALESCE(NULLIF(u.full_name,''),NULLIF(u.username,''),NULLIF(u.email,''),COALESCE(NULLIF(ae.payload->>'actor_name',''),'System')),
        CASE
          WHEN ae.action LIKE '%customer_delivery%' THEN 'Delivery'
          WHEN ae.action LIKE '%validation%' OR ae.action LIKE '%validate%' THEN 'Validation'
          WHEN ae.action LIKE '%accounting%' THEN 'Accounting'
          WHEN ae.action LIKE '%evidence%' OR ae.action LIKE '%customer_pdf%' THEN 'Evidence'
          WHEN ae.action LIKE '%related%' OR ae.action LIKE '%correction%' THEN 'Relationship'
          ELSE 'Document'
        END,
        initcap(replace(replace(ae.action,'.',' '),'_',' ')),
        COALESCE(NULLIF(ae.payload->>'detail',''),NULLIF(ae.payload->>'message',''),NULLIF(ae.payload->>'reason',''),ae.action),
        ds.display_id,COALESCE(NULLIF(ae.payload->>'status',''),'Recorded'),'neutral','invoice',ds.id::text,'','',ds.record_id::text,ds.evidence_count
 FROM audits_auditevent ae
 JOIN doc_scope ds ON ds.id::text=COALESCE(NULLIF(ae.payload->>'document_id',''),CASE WHEN ae.target_type='document' THEN ae.target_id ELSE '' END)
 LEFT JOIN accounts_user u ON u.id=ae.actor_id
 WHERE ae.action LIKE 'zatca.%' OR ae.action LIKE 'documents.customer_delivery.%' OR ae.action LIKE 'document.related%'
 UNION ALL
 SELECT 'credential:'||ce.id::text,ce.created_at,
        COALESCE(NULLIF(u.full_name,''),NULLIF(u.username,''),NULLIF(u.email,''),'System'),
        'Credential',initcap(replace(ce.action,'_',' '))||' credential',COALESCE(NULLIF(ce.reason,''),'Production CSID lifecycle evidence retained.'),
        COALESCE(NULLIF(p.solution_name,''),NULLIF(ce.device_id_snapshot,''),NULLIF(p.device_id,''),p.id::text),initcap(replace(ce.status,'_',' ')),
        CASE WHEN lower(ce.status) IN ('active','renewal_due') THEN CASE WHEN lower(ce.status)='active' THEN 'success' ELSE 'warning' END WHEN lower(ce.status) IN ('revoked','expired') THEN 'danger' ELSE 'neutral' END,
        'device','', '',COALESCE(NULLIF(ce.device_id_snapshot,''),NULLIF(p.device_id,''),p.id::text),'',1::bigint
 FROM zatca_zatcacredentiallifecycleevent ce JOIN zatca_zatcaintegrationprofile p ON p.id=ce.profile_id LEFT JOIN accounts_user u ON u.id=ce.actor_id
 WHERE ce.business_id=$1::uuid
   AND ($2::boolean OR (
       COALESCE(p.issuing_branch_id::text,p.metadata->>'branch_id',p.metadata->>'issuing_branch_id','')=ANY($3::text[])
       OR (p.id::text=ANY($4::text[]) OR p.device_id=ANY($4::text[]) OR COALESCE(NULLIF(ce.device_id_snapshot,''),NULLIF(p.device_id,''),p.id::text)=ANY($4::text[]))
   ))
), filtered_events AS (
 SELECT * FROM events
 WHERE ($5='All categories' OR category=$5)
   AND ($6='All statuses' OR ($6='Success' AND tone='success') OR ($6='Attention' AND tone IN ('warning','danger')) OR ($6='Neutral' AND tone='neutral'))
   AND ($7='All time' OR ($7='24 hours' AND occurred_at>=NOW()-INTERVAL '24 hours') OR ($7='7 days' AND occurred_at>=NOW()-INTERVAL '7 days') OR ($7='30 days' AND occurred_at>=NOW()-INTERVAL '30 days'))
   AND ($8='' OR lower(actor||' '||category||' '||action||' '||detail||' '||target||' '||status||' '||id) LIKE '%'||lower($8)||'%')
)
"#;

async fn fetch_audit_rows(pool:&PgPool,business_id:&str,access:&ModuleAccessContext,q:&NormalizedAuditQuery,paginate:bool)->Result<(Vec<Value>,i64),sqlx::Error>{
    let (branches,devices)=scope_values(access);
    let count_sql=format!("{AUDIT_CTE} SELECT COUNT(*) FROM filtered_events");
    let total:i64=sqlx::query_scalar(&count_sql).bind(business_id).bind(access.broad_scope).bind(&branches).bind(&devices).bind(&q.category).bind(&q.status).bind(&q.window).bind(&q.search).fetch_one(pool).await?;
    let pages=std::cmp::max(1,(total+q.page_size-1)/q.page_size);let safe_page=q.page.min(pages);
    let mut sql=format!("{AUDIT_CTE} SELECT id,occurred_at::text AS occurred_at,actor,category,action,detail,target,status,tone,target_kind,invoice_id,submission_event_id,device_id,record_id,evidence_count FROM filtered_events ORDER BY occurred_at DESC,id DESC");
    if paginate{sql.push_str(" LIMIT $9 OFFSET $10");}
    let mut query=sqlx::query(&sql).bind(business_id).bind(access.broad_scope).bind(&branches).bind(&devices).bind(&q.category).bind(&q.status).bind(&q.window).bind(&q.search);
    if paginate{query=query.bind(q.page_size).bind((safe_page-1)*q.page_size);}
    let rows=query.fetch_all(pool).await?;
    let values=rows.into_iter().map(|row|json!({"id":row.get::<String,_>("id"),"occurredAt":row.get::<String,_>("occurred_at"),"actor":row.get::<String,_>("actor"),"category":row.get::<String,_>("category"),"action":row.get::<String,_>("action"),"detail":row.get::<String,_>("detail"),"target":row.get::<String,_>("target"),"status":row.get::<String,_>("status"),"tone":row.get::<String,_>("tone"),"targetKind":row.get::<String,_>("target_kind"),"invoiceId":empty_none(row.get::<String,_>("invoice_id")),"submissionEventId":empty_none(row.get::<String,_>("submission_event_id")),"deviceId":empty_none(row.get::<String,_>("device_id")),"recordId":empty_none(row.get::<String,_>("record_id")),"evidenceCount":row.get::<i64,_>("evidence_count")})).collect();
    Ok((values,total))
}

fn empty_none(value:String)->Value{if value.trim().is_empty(){Value::Null}else{Value::String(value)}}

async fn audit_summary(pool:&PgPool,business_id:&str,access:&ModuleAccessContext)->Result<Value,sqlx::Error>{
    let (branches,devices)=scope_values(access);
    let q=NormalizedAuditQuery{search:String::new(),category:"All categories".into(),status:"All statuses".into(),window:"All time".into(),page:1,page_size:1};
    let sql=format!("{AUDIT_CTE} SELECT COUNT(*) AS events,COUNT(*) FILTER (WHERE category='Submission') AS submissions,COUNT(*) FILTER (WHERE tone IN ('warning','danger')) AS attention FROM filtered_events");
    let row=sqlx::query(&sql).bind(business_id).bind(access.broad_scope).bind(&branches).bind(&devices).bind(&q.category).bind(&q.status).bind(&q.window).bind(&q.search).fetch_one(pool).await?;
    let evidence_sql=r#"SELECT COALESCE(SUM(evidence_count),0)::bigint FROM (
      SELECT d.id,(COALESCE(att.cnt,0)+COALESCE(attempts.cnt,0)+CASE WHEN snap.id IS NOT NULL THEN 1 ELSE 0 END+CASE WHEN NULLIF(r.xml_hash,'') IS NOT NULL OR NULLIF(r.xml_content,'') IS NOT NULL THEN 1 ELSE 0 END+CASE WHEN NULLIF(r.cleared_xml_content,'') IS NOT NULL THEN 1 ELSE 0 END)::bigint AS evidence_count
      FROM documents_document d JOIN zatca_zatcadocumentrecord r ON r.document_id=d.id AND r.business_id=d.business_id AND r.phase_level='phase2'
      LEFT JOIN zatca_zatcaintegrationprofile p ON p.id=r.integration_profile_id
      LEFT JOIN zatca_zatcadocumentsnapshot snap ON snap.document_id=d.id AND snap.business_id=d.business_id AND snap.is_locked=TRUE
      LEFT JOIN LATERAL(SELECT COUNT(*)::bigint cnt FROM documents_documentattachment da WHERE da.document_id=d.id)att ON TRUE
      LEFT JOIN LATERAL(SELECT COUNT(*)::bigint cnt FROM zatca_zatcasubmissionattempt a WHERE a.record_id=r.id)attempts ON TRUE
      WHERE d.business_id=$1::uuid AND ($2::boolean OR (COALESCE(p.issuing_branch_id::text,d.metadata->>'branch_id',d.input_payload->>'branch_id','')=ANY($3::text[]) OR p.id::text=ANY($4::text[]) OR p.device_id=ANY($4::text[]) OR COALESCE(d.metadata->>'device_id',d.input_payload->>'device_id','')=ANY($4::text[])))
    ) evidence"#;
    let evidence:i64=sqlx::query_scalar(evidence_sql).bind(business_id).bind(access.broad_scope).bind(&branches).bind(&devices).fetch_one(pool).await?;
    Ok(json!({"auditEvents":row.get::<i64,_>("events"),"submissionCount":row.get::<i64,_>("submissions"),"attentionCount":row.get::<i64,_>("attention"),"evidenceRecordCount":evidence}))
}

pub async fn audit_trail_handler(State(state):State<AppState>,Extension(principal):Extension<Principal>,headers:HeaderMap,Query(query):Query<AuditQuery>)->Response{
    let access=match access_for_zatca_retained_read(&state,&principal,&headers,query.business_id.as_deref()).await{Ok(value)=>value,Err(response)=>return response};
    let q=match query.normalize(){Ok(value)=>value,Err(response)=>return response};
    let (rows,total)=match fetch_audit_rows(&state.db,&access.business.business_id,&access,&q,true).await{Ok(value)=>value,Err(error)=>return api_error(StatusCode::SERVICE_UNAVAILABLE,"zatca_audit_trail_unavailable",error)};
    let summary=match audit_summary(&state.db,&access.business.business_id,&access).await{Ok(value)=>value,Err(error)=>return api_error(StatusCode::SERVICE_UNAVAILABLE,"zatca_audit_summary_unavailable",error)};
    let pages=std::cmp::max(1,(total+q.page_size-1)/q.page_size);
    Json(json!({"results":rows,"total":total,"page":q.page.min(pages),"pageSize":q.page_size,"pages":pages,"summary":summary,"scope":scope_summary(&access),"engine":AUDIT_ENGINE,"capabilities":{"canExport":access.has_permission("zatca.evidence.export"),"canSaveViews":true}})).into_response()
}

pub async fn audit_trail_export_handler(State(state):State<AppState>,Extension(principal):Extension<Principal>,headers:HeaderMap,Query(query):Query<AuditQuery>)->Response{
    let access=match access_for_zatca_retained_read(&state,&principal,&headers,query.business_id.as_deref()).await{Ok(value)=>value,Err(response)=>return response};
    if !access.has_permission("zatca.evidence.export"){return api_error(StatusCode::FORBIDDEN,"zatca_audit_export_denied","ZATCA evidence export permission is required for aggregate audit exports.");}
    let q=match query.normalize(){Ok(value)=>value,Err(response)=>return response};
    let (rows,total)=match fetch_audit_rows(&state.db,&access.business.business_id,&access,&q,false).await{Ok(value)=>value,Err(error)=>return api_error(StatusCode::SERVICE_UNAVAILABLE,"zatca_audit_export_unavailable",error)};
    let mut out=String::from("Time,Actor,Category,Event,Target,Status,Detail,Event ID,Evidence count\n");
    for row in rows{let values=[value_text(&row,"occurredAt"),value_text(&row,"actor"),value_text(&row,"category"),value_text(&row,"action"),value_text(&row,"target"),value_text(&row,"status"),value_text(&row,"detail"),value_text(&row,"id"),value_text(&row,"evidenceCount")];out.push_str(&values.iter().map(|value|csv_cell(value)).collect::<Vec<_>>().join(","));out.push('\n');}
    csv_response(out,"zatca-phase2-audit.csv",AUDIT_ENGINE,total)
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
