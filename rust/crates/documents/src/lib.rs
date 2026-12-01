#![recursion_limit = "512"]

mod write;
mod support;
mod phase2_support;
mod phase1;
pub use write::*;
pub use support::*;
use std::str::FromStr;

use base64::{engine::general_purpose::URL_SAFE_NO_PAD, Engine as _};
use chrono::{DateTime, NaiveDate, Utc};
use docgen_domain::{
    compare_payload_to_persisted, is_money_impacting_document, money_string, DecimalStrings,
    MoneySnapshot, PayloadMoneySnapshot,
};
use rust_decimal::Decimal;
use serde::{Deserialize, Serialize};
use serde_json::Value;
use sqlx::{FromRow, PgPool, Postgres, QueryBuilder};
use thiserror::Error;
use uuid::Uuid;

const PHASE2_SUPPORTED_CODES: &[&str] = &["vat_invoice", "credit_note", "debit_note"];
const DEFAULT_PAGE_SIZE: usize = 40;

#[derive(Debug, Clone, Default)]
pub struct DocumentListFilter {
    pub status: Option<String>,
    pub definition_code: Option<String>,
    pub search: Option<String>,
    pub workspace: Option<String>,
    pub phase2_lane: Option<String>,
    pub issue_date_from: Option<String>,
    pub issue_date_to: Option<String>,
    pub created_from: Option<String>,
    pub created_to: Option<String>,
    pub min_total: Option<String>,
    pub max_total: Option<String>,
    pub cursor: Option<String>,
    pub limit: Option<usize>,
}

#[derive(Debug, Clone)]
pub struct ReadOptions {
    pub max_page_size: usize,
    pub phase2_enabled: bool,
}

impl Default for ReadOptions {
    fn default() -> Self {
        Self {
            max_page_size: 100,
            phase2_enabled: true,
        }
    }
}

#[derive(Debug, Error)]
pub enum DocumentReadError {
    #[error("invalid {field}: {message}")]
    InvalidFilter { field: &'static str, message: String },
    #[error("document cursor is invalid")]
    InvalidCursor,
    #[error("document database query failed: {0}")]
    Database(#[from] sqlx::Error),
}

#[derive(Debug, Clone, Serialize)]
pub struct DocumentListPage {
    pub results: Vec<DocumentListItem>,
    pub next_cursor: Option<String>,
    pub has_more: bool,
    pub page_size: usize,
    pub engine: &'static str,
}

#[derive(Debug, Clone, Serialize)]
pub struct DocumentListItem {
    pub id: Uuid,
    pub definition: Uuid,
    pub document_number: String,
    pub title: String,
    pub definition_code: String,
    pub definition_name: String,
    pub status: String,
    pub document_mode: String,
    pub workspace_area: String,
    pub issue_date: Option<NaiveDate>,
    pub due_date: Option<NaiveDate>,
    pub currency: String,
    pub seller_party_name: Option<String>,
    pub buyer_party_name: Option<String>,
    pub subtotal_amount: String,
    pub discount_amount: String,
    pub tax_amount: String,
    pub total_amount: String,
    pub outstanding_amount: String,
    pub input_payload: Value,
    pub metadata: Value,
    pub current_artifact: Option<ArtifactSummary>,
    pub has_current_artifact: bool,
    pub created_at: DateTime<Utc>,
    pub updated_at: DateTime<Utc>,
}

#[derive(Debug, Clone, Serialize)]
pub struct DocumentOutputPreferenceSummary {
    pub paper_layout: String,
    pub letterhead_selection: String,
    pub letterhead_profile_id: Option<Uuid>,
    pub letterhead_profile_name: Option<String>,
    pub letterhead_version_id: Option<Uuid>,
    pub letterhead_version_number: Option<i32>,
    pub verification_footer: String,
    pub paper_size: String,
    pub orientation: String,
    pub locked_at: Option<DateTime<Utc>>,
}

#[derive(Debug, Clone, Serialize)]
pub struct DocumentDetail {
    pub id: Uuid,
    pub business_id: Uuid,
    pub created_by_id: i64,
    pub definition_id: Uuid,
    pub definition_code: String,
    pub definition_name: String,
    pub document_number: String,
    pub title: String,
    pub status: String,
    pub document_mode: String,
    pub workspace_area: String,
    pub is_locked: bool,
    pub issue_date: Option<NaiveDate>,
    pub due_date: Option<NaiveDate>,
    pub currency: String,
    pub seller_party_id: Option<Uuid>,
    pub seller_party_name: Option<String>,
    pub buyer_party_id: Option<Uuid>,
    pub buyer_party_name: Option<String>,
    pub template_version_id: Option<Uuid>,
    pub money: DecimalStrings,
    pub input_payload: Value,
    pub normalized_payload: Value,
    pub computed_snapshot: Value,
    pub ui_state: Value,
    pub metadata: Value,
    pub output_preference: Option<DocumentOutputPreferenceSummary>,
    pub current_artifact: Option<ArtifactSummary>,
    pub issued_at: Option<DateTime<Utc>>,
    pub finalized_at: Option<DateTime<Utc>>,
    pub cancelled_at: Option<DateTime<Utc>>,
    pub voided_at: Option<DateTime<Utc>>,
    pub archived_at: Option<DateTime<Utc>>,
    pub created_at: DateTime<Utc>,
    pub updated_at: DateTime<Utc>,
}

#[derive(Debug, Clone, Serialize)]
pub struct ArtifactSummary {
    pub id: Uuid,
    pub kind: String,
    pub file: String,
    pub version: i32,
    pub checksum: String,
    pub mime_type: String,
    pub size_bytes: Option<i64>,
}

#[derive(Debug, Clone, Serialize)]
pub struct FinancialParityReport {
    pub document_id: Uuid,
    pub definition_code: String,
    pub rust_engine: &'static str,
    pub consistent: bool,
    pub persisted: DecimalStrings,
    pub payload_extraction: PayloadExtractionReport,
    pub component_invariants: ComponentInvariantReport,
}

#[derive(Debug, Clone, Serialize)]
pub struct PayloadExtractionReport {
    pub source: &'static str,
    pub extracted_subtotal: String,
    pub extracted_discount: String,
    pub extracted_tax: String,
    pub extracted_total: String,
    pub subtotal_matches: bool,
    pub discount_matches: bool,
    pub tax_matches: bool,
    pub total_matches: bool,
    pub consistent: bool,
}

#[derive(Debug, Clone, Serialize)]
pub struct ComponentInvariantReport {
    pub money_impacting: bool,
    pub expected_total: String,
    pub total_matches_components: Option<bool>,
    pub expected_outstanding: String,
    pub outstanding_matches: Option<bool>,
    pub consistent: bool,
}

#[derive(Debug, FromRow)]
struct DocumentListRow {
    id: Uuid,
    definition_id: Uuid,
    document_number: String,
    title: String,
    definition_code: String,
    definition_name: String,
    status: String,
    document_mode: String,
    workspace_area: String,
    issue_date: Option<NaiveDate>,
    due_date: Option<NaiveDate>,
    currency: String,
    seller_party_name: Option<String>,
    buyer_party_name: Option<String>,
    subtotal_amount: Decimal,
    discount_amount: Decimal,
    tax_amount: Decimal,
    total_amount: Decimal,
    outstanding_amount: Decimal,
    input_payload: Value,
    metadata: Value,
    current_artifact_id: Option<Uuid>,
    artifact_kind: Option<String>,
    artifact_file: Option<String>,
    artifact_version: Option<i32>,
    artifact_checksum: Option<String>,
    artifact_mime_type: Option<String>,
    artifact_size_bytes: Option<i64>,
    created_at: DateTime<Utc>,
    updated_at: DateTime<Utc>,
}

#[derive(Debug, FromRow)]
struct DocumentDetailRow {
    id: Uuid,
    business_id: Uuid,
    created_by_id: i64,
    definition_id: Uuid,
    definition_code: String,
    definition_name: String,
    document_number: String,
    title: String,
    status: String,
    document_mode: String,
    is_locked: bool,
    issue_date: Option<NaiveDate>,
    due_date: Option<NaiveDate>,
    currency: String,
    seller_party_id: Option<Uuid>,
    seller_party_name: Option<String>,
    buyer_party_id: Option<Uuid>,
    buyer_party_name: Option<String>,
    template_version_id: Option<Uuid>,
    subtotal_amount: Decimal,
    discount_amount: Decimal,
    tax_amount: Decimal,
    total_amount: Decimal,
    paid_amount: Decimal,
    credited_amount: Decimal,
    debited_amount: Decimal,
    outstanding_amount: Decimal,
    input_payload: Value,
    normalized_payload: Value,
    computed_snapshot: Value,
    ui_state: Value,
    metadata: Value,
    output_paper_layout: Option<String>,
    output_letterhead_selection: Option<String>,
    output_letterhead_profile_id: Option<Uuid>,
    output_letterhead_profile_name: Option<String>,
    output_letterhead_version_id: Option<Uuid>,
    output_letterhead_version_number: Option<i32>,
    output_verification_footer: Option<String>,
    output_paper_size: Option<String>,
    output_orientation: Option<String>,
    output_locked_at: Option<DateTime<Utc>>,
    current_artifact_id: Option<Uuid>,
    artifact_kind: Option<String>,
    artifact_file: Option<String>,
    artifact_version: Option<i32>,
    artifact_checksum: Option<String>,
    artifact_mime_type: Option<String>,
    artifact_size_bytes: Option<i64>,
    issued_at: Option<DateTime<Utc>>,
    finalized_at: Option<DateTime<Utc>>,
    cancelled_at: Option<DateTime<Utc>>,
    voided_at: Option<DateTime<Utc>>,
    archived_at: Option<DateTime<Utc>>,
    created_at: DateTime<Utc>,
    updated_at: DateTime<Utc>,
}

#[derive(Debug, Serialize, Deserialize)]
struct DocumentCursor {
    created_at: DateTime<Utc>,
    id: Uuid,
}

pub async fn list_documents(
    pool: &PgPool,
    business_id: Uuid,
    filter: DocumentListFilter,
    options: &ReadOptions,
) -> Result<DocumentListPage, DocumentReadError> {
    let page_size = filter
        .limit
        .unwrap_or(DEFAULT_PAGE_SIZE)
        .clamp(1, options.max_page_size.max(1));
    let workspace = normalize_workspace(filter.workspace.as_deref());
    let lane_requested = filter
        .phase2_lane
        .as_deref()
        .is_some_and(|value| !value.trim().is_empty());
    let lane = normalize_lane(filter.phase2_lane.as_deref());
    let phase2_requested = workspace.as_deref() == Some("phase2") || lane_requested;

    if phase2_requested && !options.phase2_enabled {
        return Ok(DocumentListPage {
            results: vec![],
            next_cursor: None,
            has_more: false,
            page_size,
            engine: "rust-authoritative-v1",
        });
    }

    let issue_date_from = parse_date_filter("issue_date_from", filter.issue_date_from.as_deref())?;
    let issue_date_to = parse_date_filter("issue_date_to", filter.issue_date_to.as_deref())?;
    if let (Some(start), Some(end)) = (&issue_date_from, &issue_date_to) {
        if start > end {
            return Err(invalid("issue_date_from", "must not be later than issue_date_to"));
        }
    }
    let created_from = parse_datetime_filter("created_from", filter.created_from.as_deref())?;
    let created_to = parse_datetime_filter("created_to", filter.created_to.as_deref())?;
    if let (Some(start), Some(end)) = (&created_from, &created_to) {
        if start > end {
            return Err(invalid("created_from", "must not be later than created_to"));
        }
    }
    let min_total = parse_decimal_filter("min_total", filter.min_total.as_deref())?;
    let max_total = parse_decimal_filter("max_total", filter.max_total.as_deref())?;
    if let (Some(min), Some(max)) = (&min_total, &max_total) {
        if min > max {
            return Err(invalid("min_total", "must not exceed max_total"));
        }
    }
    let cursor = filter.cursor.as_deref().map(decode_cursor).transpose()?;

    let mut query = QueryBuilder::<Postgres>::new(
        r#"
        SELECT
            d.id,
            d.definition_id,
            d.document_number,
            d.title,
            def.code AS definition_code,
            def.name AS definition_name,
            d.status,
            d.document_mode,
            CASE
                WHEN def.code IN ('vat_invoice', 'credit_note', 'debit_note')
                 AND (
                    d.document_mode IN ('zatca_phase2_sandbox', 'zatca_phase2_production')
                    OR d.metadata->>'workspace_area' = 'phase2'
                    OR d.metadata->'phase2_isolated' = 'true'::jsonb
                    OR d.metadata->>'document_mode' IN ('zatca_phase2_sandbox', 'zatca_phase2_production')
                 ) THEN 'phase2'
                ELSE 'phase1'
            END AS workspace_area,
            d.issue_date,
            d.due_date,
            d.currency,
            seller.name AS seller_party_name,
            buyer.name AS buyer_party_name,
            d.subtotal_amount,
            d.discount_amount,
            d.tax_amount,
            d.total_amount,
            d.outstanding_amount,
            d.input_payload,
            d.metadata,
            d.current_artifact_id,
            art.kind AS artifact_kind,
            art.file AS artifact_file,
            art.version AS artifact_version,
            art.checksum AS artifact_checksum,
            art.mime_type AS artifact_mime_type,
            art.size_bytes AS artifact_size_bytes,
            d.created_at,
            d.updated_at
        FROM documents_document d
        JOIN documents_documentdefinition def ON def.id = d.definition_id
        LEFT JOIN parties_businessparty seller ON seller.id = d.seller_party_id
        LEFT JOIN parties_businessparty buyer ON buyer.id = d.buyer_party_id
        LEFT JOIN documents_documentartifact art ON art.id = d.current_artifact_id
        LEFT JOIN zatca_zatcadocumentrecord zr ON zr.document_id = d.id
        WHERE d.business_id = "#,
    );
    query.push_bind(business_id);
    query.push(" AND def.code = ANY(").push_bind(PHASE2_SUPPORTED_CODES).push(")");

    if phase2_requested {
            query.push(
                " AND (d.document_mode IN ('zatca_phase2_sandbox', 'zatca_phase2_production')\n\
                  OR d.metadata->>'workspace_area' = 'phase2'\n\
                  OR d.metadata->'phase2_isolated' = 'true'::jsonb)",
            );
    } else {
        query.push(
            " AND d.document_mode = 'general'\n\
              AND COALESCE(d.metadata->>'workspace_area', '') <> 'phase2'\n\
              AND COALESCE(d.metadata->'phase2_isolated', 'false'::jsonb) <> 'true'::jsonb",
        );
    }

    if let Some(lane) = lane.as_deref() {
        match lane {
            "b2b" => query.push(
                " AND (d.metadata->>'phase2_lane' = 'b2b' OR (zr.phase_level = 'phase2' AND zr.invoice_profile = 'standard'))",
            ),
            "b2c" => query.push(
                " AND (d.metadata->>'phase2_lane' = 'b2c' OR (zr.phase_level = 'phase2' AND zr.invoice_profile = 'simplified'))",
            ),
            _ => unreachable!("lane normalized"),
        };
    }

    if let Some(status) = clean_filter_value("status", filter.status, 32)? {
        match status.trim().to_ascii_lowercase().as_str() {
            "attention" => {
                query.push(
                    " AND (LOWER(d.status) IN ('rejected','needs_attention','needs_review','failed','error')\n\
                      OR LOWER(COALESCE(d.metadata->>'needs_attention','')) IN ('true','1','yes','on'))",
                );
            }
            "editable" => {
                query.push(" AND LOWER(d.status) IN ('draft','pending_approval','approved')");
            }
            "issued" => {
                query.push(" AND LOWER(d.status) IN ('issued','sent','accepted','partially_fulfilled','fulfilled','partially_paid','paid','applied')");
            }
            "archived" => {
                query.push(" AND LOWER(d.status)='archived'");
            }
            _ => {
                query.push(" AND LOWER(d.status) = ").push_bind(status.to_ascii_lowercase());
            }
        }
    }
    if let Some(definition) = clean_filter_value("definition_code", filter.definition_code, 100)? {
        query.push(" AND def.code = ").push_bind(definition);
    }
    if let Some(search) = clean_search(filter.search)? {
        let pattern = escaped_contains_pattern(&search);
        query.push(" AND (");
        query.push("d.document_number ILIKE ").push_bind(pattern.clone()).push(" ESCAPE E'\\\\'");
        query.push(" OR d.title ILIKE ").push_bind(pattern.clone()).push(" ESCAPE E'\\\\'");
        query.push(" OR def.name ILIKE ").push_bind(pattern.clone()).push(" ESCAPE E'\\\\'");
        query.push(" OR def.code ILIKE ").push_bind(pattern.clone()).push(" ESCAPE E'\\\\'");
        query.push(" OR seller.name ILIKE ").push_bind(pattern.clone()).push(" ESCAPE E'\\\\'");
        query.push(" OR seller.name_ar ILIKE ").push_bind(pattern.clone()).push(" ESCAPE E'\\\\'");
        query.push(" OR seller.code ILIKE ").push_bind(pattern.clone()).push(" ESCAPE E'\\\\'");
        query.push(" OR buyer.name ILIKE ").push_bind(pattern.clone()).push(" ESCAPE E'\\\\'");
        query.push(" OR buyer.name_ar ILIKE ").push_bind(pattern.clone()).push(" ESCAPE E'\\\\'");
        query.push(" OR buyer.code ILIKE ").push_bind(pattern.clone()).push(" ESCAPE E'\\\\'");
        query.push(" OR d.total_amount::text ILIKE ").push_bind(pattern).push(" ESCAPE E'\\\\'");
        query.push(")");
    }
    if let Some(value) = issue_date_from {
        query.push(" AND d.issue_date >= ").push_bind(value);
    }
    if let Some(value) = issue_date_to {
        query.push(" AND d.issue_date <= ").push_bind(value);
    }
    if let Some(value) = created_from {
        query.push(" AND d.created_at >= ").push_bind(value);
    }
    if let Some(value) = created_to {
        query.push(" AND d.created_at <= ").push_bind(value);
    }
    if let Some(value) = min_total {
        query.push(" AND d.total_amount >= ").push_bind(value);
    }
    if let Some(value) = max_total {
        query.push(" AND d.total_amount <= ").push_bind(value);
    }
    if let Some(cursor) = cursor {
        query.push(" AND (d.created_at < ").push_bind(cursor.created_at.clone());
        query.push(" OR (d.created_at = ").push_bind(cursor.created_at.clone());
        query.push(" AND d.id < ").push_bind(cursor.id).push("))");
    }

    query.push(" ORDER BY d.created_at DESC, d.id DESC LIMIT ");
    query.push_bind((page_size + 1) as i64);

    let mut rows = query
        .build_query_as::<DocumentListRow>()
        .fetch_all(pool)
        .await?;
    let has_more = rows.len() > page_size;
    if has_more {
        rows.truncate(page_size);
    }
    let next_cursor = if has_more {
        rows.last().map(|row| encode_cursor(&DocumentCursor {
            created_at: row.created_at.clone(),
            id: row.id,
        })).transpose()?
    } else {
        None
    };

    let results = rows.into_iter().map(DocumentListItem::from).collect();
    Ok(DocumentListPage {
        results,
        next_cursor,
        has_more,
        page_size,
        engine: "rust-authoritative-v1",
    })
}

pub async fn get_document(
    pool: &PgPool,
    business_id: Uuid,
    document_id: Uuid,
    phase2_enabled: bool,
) -> Result<Option<DocumentDetail>, DocumentReadError> {
    let row = sqlx::query_as::<_, DocumentDetailRow>(
        r#"
        SELECT
            d.id,
            d.business_id,
            d.created_by_id,
            d.definition_id,
            def.code AS definition_code,
            def.name AS definition_name,
            d.document_number,
            d.title,
            d.status,
            d.document_mode,
            d.is_locked,
            d.issue_date,
            d.due_date,
            d.currency,
            d.seller_party_id,
            seller.name AS seller_party_name,
            d.buyer_party_id,
            buyer.name AS buyer_party_name,
            d.template_version_id,
            d.subtotal_amount,
            d.discount_amount,
            d.tax_amount,
            d.total_amount,
            d.paid_amount,
            d.credited_amount,
            d.debited_amount,
            d.outstanding_amount,
            d.input_payload,
            d.normalized_payload,
            d.computed_snapshot,
            d.ui_state,
            d.metadata,
            output_pref.paper_layout AS output_paper_layout,
            output_pref.letterhead_selection AS output_letterhead_selection,
            output_pref.letterhead_profile_id AS output_letterhead_profile_id,
            output_profile.name AS output_letterhead_profile_name,
            output_pref.letterhead_version_id AS output_letterhead_version_id,
            output_version.version AS output_letterhead_version_number,
            output_pref.verification_footer AS output_verification_footer,
            output_pref.paper_size AS output_paper_size,
            output_pref.orientation AS output_orientation,
            output_pref.locked_at AS output_locked_at,
            d.current_artifact_id,
            artifact.kind AS artifact_kind,
            artifact.file AS artifact_file,
            artifact.version AS artifact_version,
            artifact.checksum AS artifact_checksum,
            artifact.mime_type AS artifact_mime_type,
            artifact.size_bytes AS artifact_size_bytes,
            d.issued_at,
            d.finalized_at,
            d.cancelled_at,
            d.voided_at,
            d.archived_at,
            d.created_at,
            d.updated_at
        FROM documents_document d
        JOIN documents_documentdefinition def ON def.id = d.definition_id
        LEFT JOIN parties_businessparty seller ON seller.id = d.seller_party_id
        LEFT JOIN parties_businessparty buyer ON buyer.id = d.buyer_party_id
        LEFT JOIN documents_documentoutputpreference output_pref ON output_pref.document_id = d.id
        LEFT JOIN documents_letterheadprofile output_profile ON output_profile.id = output_pref.letterhead_profile_id
        LEFT JOIN documents_letterheadversion output_version ON output_version.id = output_pref.letterhead_version_id
        LEFT JOIN documents_documentartifact artifact ON artifact.id = d.current_artifact_id
        WHERE d.id = $1 AND d.business_id = $2
          AND def.code IN ('vat_invoice', 'credit_note', 'debit_note')
        "#,
    )
    .bind(document_id)
    .bind(business_id)
    .fetch_optional(pool)
    .await?;

    Ok(row.map(|row| row.into_detail(phase2_enabled)))
}

pub async fn financial_parity(
    pool: &PgPool,
    business_id: Uuid,
    document_id: Uuid,
) -> Result<Option<FinancialParityReport>, DocumentReadError> {
    #[derive(Debug, FromRow)]
    struct Row {
        id: Uuid,
        definition_code: String,
        subtotal_amount: Decimal,
        discount_amount: Decimal,
        tax_amount: Decimal,
        total_amount: Decimal,
        paid_amount: Decimal,
        credited_amount: Decimal,
        debited_amount: Decimal,
        outstanding_amount: Decimal,
        normalized_payload: Value,
        input_payload: Value,
    }

    let row = sqlx::query_as::<_, Row>(
        r#"
        SELECT
            d.id,
            def.code AS definition_code,
            d.subtotal_amount,
            d.discount_amount,
            d.tax_amount,
            d.total_amount,
            d.paid_amount,
            d.credited_amount,
            d.debited_amount,
            d.outstanding_amount,
            d.normalized_payload,
            d.input_payload
        FROM documents_document d
        JOIN documents_documentdefinition def ON def.id = d.definition_id
        WHERE d.id = $1 AND d.business_id = $2
          AND def.code IN ('vat_invoice', 'credit_note', 'debit_note')
        "#,
    )
    .bind(document_id)
    .bind(business_id)
    .fetch_optional(pool)
    .await?;

    Ok(row.map(|row| {
        let persisted = MoneySnapshot {
            subtotal: row.subtotal_amount,
            discount: row.discount_amount,
            tax: row.tax_amount,
            total: row.total_amount,
            paid: row.paid_amount,
            credited: row.credited_amount,
            debited: row.debited_amount,
            outstanding: row.outstanding_amount,
        };
        let source_payload = if row.normalized_payload.as_object().is_some_and(|value| !value.is_empty()) {
            (&row.normalized_payload, "normalized_payload")
        } else {
            (&row.input_payload, "input_payload")
        };
        let extracted = PayloadMoneySnapshot::from_payload(source_payload.0);
        let payload_parity = compare_payload_to_persisted(&extracted, &persisted);
        let invariant = persisted.parity(&row.definition_code);
        let component_consistent = invariant.consistent;
        let consistent = payload_parity.consistent() && component_consistent;
        let money_impacting = is_money_impacting_document(&row.definition_code);

        FinancialParityReport {
            document_id: row.id,
            definition_code: row.definition_code,
            rust_engine: "financial-parity-v1",
            consistent,
            persisted: DecimalStrings::from(&persisted),
            payload_extraction: PayloadExtractionReport {
                source: source_payload.1,
                extracted_subtotal: money_string(extracted.subtotal),
                extracted_discount: money_string(extracted.discount),
                extracted_tax: money_string(extracted.tax),
                extracted_total: money_string(extracted.total),
                subtotal_matches: payload_parity.subtotal_matches,
                discount_matches: payload_parity.discount_matches,
                tax_matches: payload_parity.tax_matches,
                total_matches: payload_parity.total_matches,
                consistent: payload_parity.consistent(),
            },
            component_invariants: ComponentInvariantReport {
                money_impacting,
                expected_total: money_string(invariant.expected_total),
                total_matches_components: invariant.total_matches_components,
                expected_outstanding: money_string(invariant.expected_outstanding),
                outstanding_matches: invariant.outstanding_matches,
                consistent: component_consistent,
            },
        }
    }))
}

impl From<DocumentListRow> for DocumentListItem {
    fn from(row: DocumentListRow) -> Self {
        let current_artifact = row.current_artifact_id.map(|id| ArtifactSummary {
            id,
            kind: row.artifact_kind.unwrap_or_default(),
            file: row.artifact_file.unwrap_or_default(),
            version: row.artifact_version.unwrap_or_default(),
            checksum: row.artifact_checksum.unwrap_or_default(),
            mime_type: row.artifact_mime_type.unwrap_or_default(),
            size_bytes: row.artifact_size_bytes,
        });
        let has_current_artifact = current_artifact.is_some();
        Self {
            id: row.id,
            definition: row.definition_id,
            document_number: row.document_number,
            title: row.title,
            definition_code: row.definition_code,
            definition_name: row.definition_name,
            status: row.status,
            document_mode: row.document_mode,
            workspace_area: row.workspace_area,
            issue_date: row.issue_date,
            due_date: row.due_date,
            currency: row.currency,
            seller_party_name: row.seller_party_name,
            buyer_party_name: row.buyer_party_name,
            subtotal_amount: money_string(row.subtotal_amount),
            discount_amount: money_string(row.discount_amount),
            tax_amount: money_string(row.tax_amount),
            total_amount: money_string(row.total_amount),
            outstanding_amount: money_string(row.outstanding_amount),
            input_payload: row.input_payload,
            metadata: row.metadata,
            current_artifact,
            has_current_artifact,
            created_at: row.created_at,
            updated_at: row.updated_at,
        }
    }
}

impl DocumentDetailRow {
    fn into_detail(self, phase2_enabled: bool) -> DocumentDetail {
        let workspace_area = if is_controlled_phase2(
            phase2_enabled,
            &self.definition_code,
            &self.document_mode,
            &self.metadata,
        ) {
            "phase2"
        } else {
            "phase1"
        }
        .to_owned();

        let money = MoneySnapshot {
            subtotal: self.subtotal_amount,
            discount: self.discount_amount,
            tax: self.tax_amount,
            total: self.total_amount,
            paid: self.paid_amount,
            credited: self.credited_amount,
            debited: self.debited_amount,
            outstanding: self.outstanding_amount,
        };

        let output_preference = self.output_paper_layout.map(|paper_layout| DocumentOutputPreferenceSummary {
            paper_layout,
            letterhead_selection: self.output_letterhead_selection.unwrap_or_else(|| "auto".to_owned()),
            letterhead_profile_id: self.output_letterhead_profile_id,
            letterhead_profile_name: self.output_letterhead_profile_name,
            letterhead_version_id: self.output_letterhead_version_id,
            letterhead_version_number: self.output_letterhead_version_number,
            verification_footer: self.output_verification_footer.unwrap_or_else(|| "full".to_owned()),
            paper_size: self.output_paper_size.unwrap_or_else(|| "a4".to_owned()),
            orientation: self.output_orientation.unwrap_or_else(|| "portrait".to_owned()),
            locked_at: self.output_locked_at,
        });

        let current_artifact = self.current_artifact_id.map(|id| ArtifactSummary {
            id,
            kind: self.artifact_kind.unwrap_or_default(),
            file: self.artifact_file.unwrap_or_default(),
            version: self.artifact_version.unwrap_or(1),
            checksum: self.artifact_checksum.unwrap_or_default(),
            mime_type: self.artifact_mime_type.unwrap_or_default(),
            size_bytes: self.artifact_size_bytes,
        });

        DocumentDetail {
            id: self.id,
            business_id: self.business_id,
            created_by_id: self.created_by_id,
            definition_id: self.definition_id,
            definition_code: self.definition_code,
            definition_name: self.definition_name,
            document_number: self.document_number,
            title: self.title,
            status: self.status,
            document_mode: self.document_mode,
            workspace_area,
            is_locked: self.is_locked,
            issue_date: self.issue_date,
            due_date: self.due_date,
            currency: self.currency,
            seller_party_id: self.seller_party_id,
            seller_party_name: self.seller_party_name,
            buyer_party_id: self.buyer_party_id,
            buyer_party_name: self.buyer_party_name,
            template_version_id: self.template_version_id,
            money: DecimalStrings::from(&money),
            input_payload: self.input_payload,
            normalized_payload: self.normalized_payload,
            computed_snapshot: self.computed_snapshot,
            ui_state: self.ui_state,
            metadata: self.metadata,
            output_preference,
            current_artifact,
            issued_at: self.issued_at,
            finalized_at: self.finalized_at,
            cancelled_at: self.cancelled_at,
            voided_at: self.voided_at,
            archived_at: self.archived_at,
            created_at: self.created_at,
            updated_at: self.updated_at,
        }
    }
}

pub fn is_controlled_phase2(phase2_enabled: bool, definition_code: &str, document_mode: &str, metadata: &Value) -> bool {
    if !phase2_enabled || !PHASE2_SUPPORTED_CODES.contains(&definition_code) {
        return false;
    }
    if matches!(document_mode, "zatca_phase2_sandbox" | "zatca_phase2_production") {
        return true;
    }
    let Some(metadata) = metadata.as_object() else {
        return false;
    };
    metadata
        .get("workspace_area")
        .and_then(Value::as_str)
        .is_some_and(|value| matches!(value.trim().to_ascii_lowercase().as_str(), "phase2" | "zatca_phase2" | "zatca-phase2" | "zatca"))
        || metadata.get("phase2_isolated").and_then(Value::as_bool) == Some(true)
        || metadata
            .get("document_mode")
            .and_then(Value::as_str)
            .is_some_and(|value| {
                matches!(
                    value.trim().to_ascii_lowercase().as_str(),
                    "zatca_phase2_sandbox" | "sandbox" | "simulation" | "test" | "zatca_sandbox"
                        | "zatca_phase2_production" | "production" | "prod" | "live" | "zatca_production"
                )
            })
}

fn normalize_workspace(value: Option<&str>) -> Option<String> {
    // The stable public contract uses the literal `phase2` workspace; all other
    // values resolve to the general/Phase 1 document workspace.
    match value.unwrap_or_default().trim().to_ascii_lowercase().as_str() {
        "phase2" => Some("phase2".into()),
        _ => Some("phase1".into()),
    }
}

fn normalize_lane(value: Option<&str>) -> Option<String> {
    match value.unwrap_or_default().trim().to_ascii_lowercase().as_str() {
        "b2b" | "standard" | "clearance" => Some("b2b".into()),
        "b2c" | "simplified" | "reporting" => Some("b2c".into()),
        "" => None,
        _ => None,
    }
}

fn clean_filter_value(
    field: &'static str,
    value: Option<String>,
    max: usize,
) -> Result<Option<String>, DocumentReadError> {
    let Some(value) = value.map(|value| value.trim().to_owned()).filter(|value| !value.is_empty()) else {
        return Ok(None);
    };
    if value.chars().count() > max {
        return Err(invalid(field, format!("must be at most {max} characters")));
    }
    Ok(Some(value))
}

fn clean_search(value: Option<String>) -> Result<Option<String>, DocumentReadError> {
    let Some(value) = value.map(|value| value.trim().to_owned()).filter(|value| !value.is_empty()) else {
        return Ok(None);
    };
    if value.chars().count() > 120 {
        return Err(invalid("search", "must be at most 120 characters"));
    }
    Ok(Some(value))
}

fn escaped_contains_pattern(value: &str) -> String {
    let escaped = value.replace('\\', "\\\\").replace('%', "\\%").replace('_', "\\_");
    format!("%{escaped}%")
}

fn parse_date_filter(field: &'static str, value: Option<&str>) -> Result<Option<NaiveDate>, DocumentReadError> {
    let Some(value) = value.map(str::trim).filter(|value| !value.is_empty()) else {
        return Ok(None);
    };
    NaiveDate::parse_from_str(value, "%Y-%m-%d")
        .map(Some)
        .map_err(|_| invalid(field, "expected YYYY-MM-DD"))
}

fn parse_datetime_filter(field: &'static str, value: Option<&str>) -> Result<Option<DateTime<Utc>>, DocumentReadError> {
    let Some(value) = value.map(str::trim).filter(|value| !value.is_empty()) else {
        return Ok(None);
    };
    DateTime::parse_from_rfc3339(value)
        .map(|value| Some(value.with_timezone(&Utc)))
        .map_err(|_| invalid(field, "expected an RFC3339 timestamp"))
}

fn parse_decimal_filter(field: &'static str, value: Option<&str>) -> Result<Option<Decimal>, DocumentReadError> {
    let Some(value) = value.map(str::trim).filter(|value| !value.is_empty()) else {
        return Ok(None);
    };
    Decimal::from_str(value)
        .map(Some)
        .map_err(|_| invalid(field, "expected a decimal value"))
}

fn invalid(field: &'static str, message: impl Into<String>) -> DocumentReadError {
    DocumentReadError::InvalidFilter {
        field,
        message: message.into(),
    }
}

fn encode_cursor(cursor: &DocumentCursor) -> Result<String, DocumentReadError> {
    serde_json::to_vec(cursor)
        .map(|bytes| URL_SAFE_NO_PAD.encode(bytes))
        .map_err(|_| DocumentReadError::InvalidCursor)
}

fn decode_cursor(cursor: &str) -> Result<DocumentCursor, DocumentReadError> {
    let bytes = URL_SAFE_NO_PAD.decode(cursor.trim()).map_err(|_| DocumentReadError::InvalidCursor)?;
    serde_json::from_slice(&bytes).map_err(|_| DocumentReadError::InvalidCursor)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn cursor_round_trip_is_stable() {
        let cursor = DocumentCursor {
            created_at: DateTime::parse_from_rfc3339("2026-08-09T10:15:30Z").unwrap().with_timezone(&Utc),
            id: Uuid::parse_str("67e55044-10b1-426f-9247-bb680e5fe0c8").unwrap(),
        };
        let encoded = encode_cursor(&cursor).unwrap();
        let decoded = decode_cursor(&encoded).unwrap();
        assert_eq!(cursor.created_at, decoded.created_at);
        assert_eq!(cursor.id, decoded.id);
    }

    #[test]
    fn phase2_classification_matches_document_metadata_contract() {
        let metadata = serde_json::json!({"workspace_area": "phase2", "phase2_isolated": true});
        assert!(is_controlled_phase2(true, "vat_invoice", "general", &metadata));
        assert!(!is_controlled_phase2(false, "vat_invoice", "general", &metadata));
        assert!(!is_controlled_phase2(true, "quotation", "general", &metadata));
    }

    #[test]
    fn search_pattern_escapes_user_wildcards() {
        assert_eq!(escaped_contains_pattern("100%_ready"), "%100\\%\\_ready%");
    }
}

pub use phase2_support::*;

#[cfg(test)]
mod phase2_qualification;
