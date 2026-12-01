use crate::phase1::sync_phase1_record;
use chrono::{DateTime, NaiveDate, Utc};
use docgen_domain::canonicalize_document_payload;
use rust_decimal::Decimal;
use serde::{Deserialize, Deserializer, Serialize};
use serde_json::{json, Map, Value};
use sqlx::{FromRow, PgPool, Postgres, Transaction};
use thiserror::Error;
use uuid::Uuid;

use crate::{get_document, DocumentDetail, DocumentReadError};

const EDITABLE_STATUSES: &[&str] = &["draft", "pending_approval", "approved", "rejected"];
const PHASE2_CODES: &[&str] = &["vat_invoice", "credit_note", "debit_note"];
const PHASE1_GENERATE_ONLY_CODES: &[&str] = &["vat_invoice", "credit_note", "debit_note"];

#[derive(Debug, Error)]
pub enum DocumentMutationError {
    #[error("invalid document request: {0}")]
    Invalid(String),
    #[error("document was not found")]
    NotFound,
    #[error("document is immutable: {0}")]
    Immutable(String),
    #[error("document conflict: {0}")]
    Conflict(String),
    #[error("document database operation failed: {0}")]
    Database(#[from] sqlx::Error),
    #[error("document readback failed: {0}")]
    Read(#[from] DocumentReadError),
}

impl DocumentMutationError {
    pub fn code(&self) -> &'static str {
        match self {
            Self::Invalid(_) => "document_invalid",
            Self::NotFound => "document_not_found",
            Self::Immutable(_) => "document_immutable",
            Self::Conflict(_) => "document_conflict",
            Self::Database(_) => "document_database_error",
            Self::Read(_) => "document_readback_error",
        }
    }
}

#[derive(Debug, Clone, Deserialize, Serialize)]
pub struct DocumentOutputPreferenceInput {
    #[serde(default = "default_paper_layout")]
    pub paper_layout: String,
    #[serde(default = "default_letterhead_selection")]
    pub letterhead_selection: String,
    #[serde(default)]
    pub letterhead_profile_id: Option<Uuid>,
    #[serde(default)]
    pub letterhead_version_id: Option<Uuid>,
    #[serde(default = "default_verification_footer")]
    pub verification_footer: String,
    #[serde(default = "default_paper_size")]
    pub paper_size: String,
    #[serde(default = "default_paper_orientation")]
    pub orientation: String,
}

#[derive(Debug, Clone, Deserialize)]
pub struct CreateDocumentRequest {
    pub definition: Uuid,
    #[serde(default)]
    pub template_version: Option<Uuid>,
    #[serde(default)]
    pub seller_party: Option<Uuid>,
    #[serde(default)]
    pub buyer_party: Option<Uuid>,
    #[serde(default)]
    pub title: String,
    #[serde(default)]
    pub document_number: String,
    #[serde(default)]
    pub issue_date: Option<NaiveDate>,
    #[serde(default)]
    pub due_date: Option<NaiveDate>,
    #[serde(default = "default_currency")]
    pub currency: String,
    #[serde(default = "empty_object")]
    pub input_payload: Value,
    #[serde(default = "empty_object")]
    pub ui_state: Value,
    #[serde(default = "empty_object")]
    pub metadata: Value,
    #[serde(default)]
    pub output_preference: Option<DocumentOutputPreferenceInput>,
    #[serde(default)]
    pub workspace_area: Option<String>,
    #[serde(default)]
    pub phase2_lane: Option<String>,
    #[serde(default)]
    pub zatca_environment: Option<String>,
    #[serde(default)]
    pub document_mode: Option<String>,
    #[serde(default)]
    pub invoice_profile: Option<String>,
    #[serde(skip)]
    pub allow_phase2_correction: bool,
}

#[derive(Debug, Clone, Default)]
pub enum Patch<T> {
    #[default]
    Missing,
    Null,
    Value(T),
}

impl<'de, T> Deserialize<'de> for Patch<T>
where
    T: Deserialize<'de>,
{
    fn deserialize<D>(deserializer: D) -> Result<Self, D::Error>
    where
        D: Deserializer<'de>,
    {
        Ok(match Option::<T>::deserialize(deserializer)? {
            Some(value) => Self::Value(value),
            None => Self::Null,
        })
    }
}

impl<T> Patch<T> {
    fn apply(self, current: Option<T>) -> Option<T> {
        match self {
            Self::Missing => current,
            Self::Null => None,
            Self::Value(value) => Some(value),
        }
    }
}

#[derive(Debug, Clone, Default, Deserialize)]
pub struct UpdateDocumentRequest {
    pub title: Option<String>,
    pub document_number: Option<String>,
    #[serde(default)]
    pub issue_date: Patch<NaiveDate>,
    #[serde(default)]
    pub due_date: Patch<NaiveDate>,
    pub currency: Option<String>,
    #[serde(default)]
    pub seller_party: Patch<Uuid>,
    #[serde(default)]
    pub buyer_party: Patch<Uuid>,
    #[serde(default)]
    pub template_version: Patch<Uuid>,
    pub input_payload: Option<Value>,
    pub ui_state: Option<Value>,
    pub metadata: Option<Value>,
    #[serde(default)]
    pub output_preference: Option<DocumentOutputPreferenceInput>,
    pub workspace_area: Option<String>,
    pub phase2_lane: Option<String>,
    pub zatca_environment: Option<String>,
    pub document_mode: Option<String>,
    pub invoice_profile: Option<String>,
}

#[derive(Debug, Clone, Default, Deserialize)]
pub struct IssueDocumentRequest {
    #[serde(default)]
    pub requested_format: Option<String>,
    #[serde(default)]
    pub payload: Option<Value>,
}

#[derive(Debug, Clone, Default, Deserialize)]
pub struct GenerateDocumentRequest {
    #[serde(default)]
    pub requested_format: Option<String>,
    #[serde(default)]
    pub payload: Option<Value>,
}

#[derive(Debug, Clone, Default, Deserialize)]
pub struct GeneralWorkflowTransitionRequest {
    pub target_status: String,
    #[serde(default)]
    pub reason: Option<String>,
}

#[derive(Debug, Clone, Serialize)]
pub struct GeneralWorkflowTransitionOption {
    pub action_key: &'static str,
    pub label: &'static str,
    pub target_status: &'static str,
    pub description: &'static str,
    pub tone: &'static str,
}

pub fn allowed_general_workflow_transitions(
    definition_code: &str,
    status: &str,
) -> Vec<GeneralWorkflowTransitionOption> {
    let transitions: &[(&str, &str, &str, &str, &str)] = match (definition_code, status) {
        ("quotation", "issued") => &[
            ("mark_sent", "Mark sent", "sent", "Record that the quotation was sent to the customer.", "secondary"),
            ("mark_accepted", "Mark accepted", "accepted", "Record customer acceptance of the quotation.", "primary"),
            ("mark_rejected", "Mark rejected", "rejected", "Record that the quotation was rejected.", "secondary"),
            ("mark_expired", "Mark expired", "expired", "Close the quotation because its validity period ended.", "quiet"),
            ("cancel", "Cancel", "cancelled", "Cancel the quotation while retaining its audit history.", "danger"),
        ],
        ("quotation", "sent") => &[
            ("mark_accepted", "Mark accepted", "accepted", "Record customer acceptance of the quotation.", "primary"),
            ("mark_rejected", "Mark rejected", "rejected", "Record that the quotation was rejected.", "secondary"),
            ("mark_expired", "Mark expired", "expired", "Close the quotation because its validity period ended.", "quiet"),
            ("cancel", "Cancel", "cancelled", "Cancel the quotation while retaining its audit history.", "danger"),
        ],
        ("quotation", "accepted") => &[
            ("mark_fulfilled", "Mark fulfilled", "fulfilled", "Record completion of the accepted quotation workflow.", "primary"),
            ("cancel", "Cancel", "cancelled", "Cancel the accepted quotation while retaining its lineage.", "danger"),
        ],
        ("proforma_invoice", "issued") => &[
            ("mark_sent", "Mark sent", "sent", "Record that the proforma invoice was sent.", "secondary"),
            ("mark_accepted", "Mark accepted", "accepted", "Record acceptance of the proforma invoice.", "primary"),
            ("mark_expired", "Mark expired", "expired", "Close the proforma invoice after its validity period.", "quiet"),
            ("cancel", "Cancel", "cancelled", "Cancel the proforma invoice while retaining its audit history.", "danger"),
        ],
        ("proforma_invoice", "sent") => &[
            ("mark_accepted", "Mark accepted", "accepted", "Record acceptance of the proforma invoice.", "primary"),
            ("mark_expired", "Mark expired", "expired", "Close the proforma invoice after its validity period.", "quiet"),
            ("cancel", "Cancel", "cancelled", "Cancel the proforma invoice while retaining its audit history.", "danger"),
        ],
        ("proforma_invoice", "accepted") => &[
            ("mark_fulfilled", "Mark fulfilled", "fulfilled", "Record completion of the accepted proforma workflow.", "primary"),
            ("cancel", "Cancel", "cancelled", "Cancel the accepted proforma invoice while retaining its lineage.", "danger"),
        ],
        ("purchase_order", "issued") => &[
            ("mark_sent", "Mark sent", "sent", "Record that the purchase order was sent to the supplier.", "secondary"),
            ("mark_accepted", "Mark accepted", "accepted", "Record supplier acceptance of the purchase order.", "primary"),
            ("cancel", "Cancel", "cancelled", "Cancel the purchase order while retaining its audit history.", "danger"),
        ],
        ("purchase_order", "sent") => &[
            ("mark_accepted", "Mark accepted", "accepted", "Record supplier acceptance of the purchase order.", "primary"),
            ("cancel", "Cancel", "cancelled", "Cancel the purchase order while retaining its audit history.", "danger"),
        ],
        ("purchase_order", "accepted") => &[
            ("mark_partially_fulfilled", "Partially fulfilled", "partially_fulfilled", "Record partial delivery or service fulfillment.", "secondary"),
            ("mark_fulfilled", "Mark fulfilled", "fulfilled", "Record full fulfillment of the purchase order.", "primary"),
            ("cancel", "Cancel", "cancelled", "Cancel the remaining purchase order obligation.", "danger"),
        ],
        ("purchase_order", "partially_fulfilled") => &[
            ("mark_fulfilled", "Mark fulfilled", "fulfilled", "Record full fulfillment of the purchase order.", "primary"),
            ("cancel", "Cancel remainder", "cancelled", "Cancel the unfulfilled remainder while retaining history.", "danger"),
        ],
        ("delivery_note", "issued") => &[
            ("mark_sent", "Mark sent", "sent", "Record that the delivery note was sent.", "secondary"),
            ("mark_accepted", "Mark accepted", "accepted", "Record recipient acceptance of the delivery.", "primary"),
            ("mark_fulfilled", "Mark fulfilled", "fulfilled", "Record completion of the delivery obligation.", "primary"),
            ("cancel", "Cancel", "cancelled", "Cancel the delivery note while retaining its history.", "danger"),
        ],
        ("delivery_note", "sent") => &[
            ("mark_accepted", "Mark accepted", "accepted", "Record recipient acceptance of the delivery.", "primary"),
            ("mark_fulfilled", "Mark fulfilled", "fulfilled", "Record completion of the delivery obligation.", "primary"),
            ("cancel", "Cancel", "cancelled", "Cancel the delivery note while retaining its history.", "danger"),
        ],
        ("delivery_note", "accepted") => &[
            ("mark_fulfilled", "Mark fulfilled", "fulfilled", "Record completion of the delivery obligation.", "primary"),
            ("cancel", "Cancel", "cancelled", "Cancel the remaining delivery obligation.", "danger"),
        ],
        ("service_agreement", "issued") => &[
            ("mark_sent", "Mark sent", "sent", "Record that the service agreement was sent.", "secondary"),
            ("mark_accepted", "Mark accepted", "accepted", "Record acceptance of the service agreement.", "primary"),
            ("mark_expired", "Mark expired", "expired", "Close the agreement because its term ended.", "quiet"),
            ("cancel", "Cancel", "cancelled", "Cancel the agreement while retaining its history.", "danger"),
        ],
        ("service_agreement", "sent") => &[
            ("mark_accepted", "Mark accepted", "accepted", "Record acceptance of the service agreement.", "primary"),
            ("mark_expired", "Mark expired", "expired", "Close the agreement because its term ended.", "quiet"),
            ("cancel", "Cancel", "cancelled", "Cancel the agreement while retaining its history.", "danger"),
        ],
        ("service_agreement", "accepted") => &[
            ("mark_partially_fulfilled", "Partially fulfilled", "partially_fulfilled", "Record partial service fulfillment.", "secondary"),
            ("mark_fulfilled", "Mark fulfilled", "fulfilled", "Record full service fulfillment.", "primary"),
            ("mark_expired", "Mark expired", "expired", "Close the agreement because its term ended.", "quiet"),
            ("cancel", "Cancel", "cancelled", "Cancel the remaining agreement obligation.", "danger"),
        ],
        ("service_agreement", "partially_fulfilled") => &[
            ("mark_fulfilled", "Mark fulfilled", "fulfilled", "Record full service fulfillment.", "primary"),
            ("cancel", "Cancel remainder", "cancelled", "Cancel the remaining service obligation.", "danger"),
        ],
        ("receipt_voucher", "issued") | ("payment_voucher", "issued") => &[
            ("mark_applied", "Mark applied", "applied", "Record that the voucher has been applied to its related business document.", "primary"),
            ("cancel", "Cancel", "cancelled", "Cancel the voucher while retaining its audit and relation history.", "danger"),
        ],
        _ => &[],
    };

    transitions
        .iter()
        .map(|(action_key, label, target_status, description, tone)| GeneralWorkflowTransitionOption {
            action_key,
            label,
            target_status,
            description,
            tone,
        })
        .collect()
}

#[derive(Debug, Clone, Serialize)]
pub struct IssueMutationResult {
    pub document: Value,
    pub should_render: bool,
    pub source_revision: DateTime<Utc>,
}

#[derive(Debug, FromRow)]
struct DefinitionRow {
    id: Uuid,
    code: String,
    name: String,
    is_enabled: bool,
}

#[derive(Debug, FromRow)]
struct LockedDocumentRow {
    id: Uuid,
    business_id: Uuid,
    definition_id: Uuid,
    definition_code: String,
    status: String,
    document_mode: String,
    is_locked: bool,
    document_number: String,
    issue_date: Option<NaiveDate>,
    due_date: Option<NaiveDate>,
    currency: String,
    seller_party_id: Option<Uuid>,
    buyer_party_id: Option<Uuid>,
    template_version_id: Option<Uuid>,
    title: String,
    input_payload: Value,
    ui_state: Value,
    metadata: Value,
    paid_amount: Decimal,
    credited_amount: Decimal,
    debited_amount: Decimal,
    current_artifact_id: Option<Uuid>,
    updated_at: DateTime<Utc>,
}

#[derive(Debug, FromRow)]
struct SequenceRow {
    id: Uuid,
    prefix: String,
    suffix: String,
    separator: String,
    padding: i16,
    reset_yearly: bool,
    current_year: Option<i32>,
    last_number: i64,
}

#[derive(Debug, FromRow)]
struct LetterheadSelectionRow {
    profile_id: Uuid,
    version_id: Uuid,
    status: String,
    paper_size: String,
    orientation: String,
}

#[derive(Debug, FromRow)]
struct OutputPreferenceFreezeRow {
    paper_layout: String,
    letterhead_selection: String,
    letterhead_profile_id: Option<Uuid>,
    letterhead_version_id: Option<Uuid>,
    verification_footer: String,
    paper_size: String,
    orientation: String,
    locked_at: Option<DateTime<Utc>>,
    metadata: Value,
}

pub async fn create_document_authoritative(
    pool: &PgPool,
    business_id: Uuid,
    actor_id: i64,
    request: CreateDocumentRequest,
    idempotency_key: &str,
    phase2_enabled: bool,
) -> Result<Value, DocumentMutationError> {
    validate_idempotency_key(idempotency_key)?;
    validate_dates(request.issue_date, request.due_date)?;
    let currency = normalize_currency(&request.currency)?;
    ensure_json_object(&request.input_payload, "input_payload")?;
    ensure_json_object(&request.ui_state, "ui_state")?;
    ensure_json_object(&request.metadata, "metadata")?;
    let output_preference = request.output_preference.clone();

    let mut tx = pool.begin().await?;
    // Serialize same business/idempotency key without adding another migration-era ledger table.
    sqlx::query("SELECT pg_advisory_xact_lock(hashtextextended($1, 0))")
        .bind(format!("document:create:{business_id}:{idempotency_key}"))
        .execute(&mut *tx)
        .await?;

    if let Some(existing_id) = sqlx::query_scalar::<_, Uuid>(
        "SELECT id FROM documents_document WHERE business_id=$1 AND metadata->>'_runtime_create_idempotency_key'=$2 ORDER BY created_at DESC LIMIT 1",
    )
    .bind(business_id)
    .bind(idempotency_key)
    .fetch_optional(&mut *tx)
    .await?
    {
        tx.commit().await?;
        return read_document_api(pool, business_id, existing_id, phase2_enabled)
            .await?
            .ok_or(DocumentMutationError::NotFound);
    }

    let definition = load_definition(&mut tx, request.definition).await?;
    if !definition.is_enabled {
        return Err(DocumentMutationError::Invalid("selected document definition is disabled".into()));
    }
    validate_template(&mut tx, request.template_version, definition.id).await?;
    validate_party(&mut tx, request.seller_party, business_id, "seller_party").await?;
    validate_party(&mut tx, request.buyer_party, business_id, "buyer_party").await?;

    let phase2 = requested_phase2(&request.workspace_area, &request.phase2_lane, &request.document_mode)
        && PHASE2_CODES.contains(&definition.code.as_str());
    if phase2 && !phase2_enabled {
        return Err(DocumentMutationError::Invalid("ZATCA Phase 2 is disabled".into()));
    }
    if phase2 && matches!(definition.code.as_str(), "credit_note" | "debit_note") && !request.allow_phase2_correction {
        return Err(DocumentMutationError::Invalid(
            "ZATCA credit/debit notes must be created from the authoritative correction workflow".into(),
        ));
    }
    if phase2 && request.seller_party.is_none() {
        return Err(DocumentMutationError::Invalid("seller_party is required for Phase 2".into()));
    }
    if phase2 && request.phase2_lane.as_deref() != Some("b2c") && request.buyer_party.is_none() {
        return Err(DocumentMutationError::Invalid("buyer_party is required for Phase 2 B2B".into()));
    }

    let canonical = canonicalize_document_payload(&definition.code, &request.input_payload)
        .map_err(DocumentMutationError::Invalid)?;
    let document_mode = normalized_document_mode(
        phase2,
        request.document_mode.as_deref(),
        request.zatca_environment.as_deref(),
    );
    let metadata = build_metadata(
        request.metadata,
        idempotency_key,
        phase2,
        &document_mode,
        request.workspace_area.as_deref(),
        request.phase2_lane.as_deref(),
        request.zatca_environment.as_deref(),
        request.invoice_profile.as_deref(),
    )?;
    let manual_number = request.document_number.trim().to_owned();
    if !manual_number.is_empty() {
        validate_document_number_available(
            &mut tx,
            business_id,
            definition.id,
            &definition.code,
            &manual_number,
            None,
            phase2,
        )
        .await?;
    }

    let id = Uuid::new_v4();
    let verification_code = verification_code(id);
    let title = if request.title.trim().is_empty() { definition.name.clone() } else { request.title.trim().to_owned() };
    let outstanding = canonical.total;

    sqlx::query(
        r#"
        INSERT INTO documents_document (
            id, created_at, updated_at, business_id, created_by_id, definition_id,
            template_version_id, seller_party_id, buyer_party_id, title, document_number,
            verification_code, issue_date, due_date, currency, status, document_mode, is_locked,
            input_payload, normalized_payload, computed_snapshot, ui_state,
            subtotal_amount, discount_amount, tax_amount, total_amount,
            paid_amount, credited_amount, debited_amount, outstanding_amount,
            current_artifact_id, metadata
        ) VALUES (
            $1, NOW(), NOW(), $2, $3, $4,
            $5, $6, $7, $8, $9,
            $10, $11, $12, $13, 'draft', $14, FALSE,
            $15, $16, '{}'::jsonb, $17,
            $18, $19, $20, $21,
            0, 0, 0, $22,
            NULL, $23
        )
        "#,
    )
    .bind(id)
    .bind(business_id)
    .bind(actor_id)
    .bind(definition.id)
    .bind(request.template_version)
    .bind(request.seller_party)
    .bind(request.buyer_party)
    .bind(title)
    .bind(manual_number)
    .bind(verification_code)
    .bind(request.issue_date)
    .bind(request.due_date)
    .bind(currency)
    .bind(document_mode)
    .bind(&canonical.payload)
    .bind(&canonical.payload)
    .bind(request.ui_state)
    .bind(canonical.subtotal)
    .bind(canonical.discount)
    .bind(canonical.tax)
    .bind(canonical.total)
    .bind(outstanding)
    .bind(metadata)
    .execute(&mut *tx)
    .await?;

    if let Some(preference) = output_preference {
        upsert_output_preference(&mut tx, business_id, definition.id, id, actor_id, preference).await?;
    }

    insert_audit(&mut tx, actor_id, "document.created", id, json!({"business_id": business_id, "runtime_owner": "rust", "output_preference_authority": "upgrade113"})).await?;
    tx.commit().await?;
    read_document_api(pool, business_id, id, phase2_enabled)
        .await?
        .ok_or(DocumentMutationError::NotFound)
}

pub async fn update_document_authoritative(
    pool: &PgPool,
    business_id: Uuid,
    actor_id: i64,
    document_id: Uuid,
    request: UpdateDocumentRequest,
    expected_revision: Option<&str>,
    phase2_enabled: bool,
) -> Result<Value, DocumentMutationError> {
    let output_preference = request.output_preference.clone();
    let mut tx = pool.begin().await?;
    let locked = lock_document(&mut tx, business_id, document_id).await?;
    validate_expected_revision(&locked, expected_revision)?;
    validate_mutable(&mut tx, &locked).await?;

    let issue_date = request.issue_date.apply(locked.issue_date);
    let due_date = request.due_date.apply(locked.due_date);
    validate_dates(issue_date, due_date)?;
    let currency = match request.currency.as_deref() {
        Some(value) => normalize_currency(value)?,
        None => locked.currency.clone(),
    };
    let seller_party = request.seller_party.apply(locked.seller_party_id);
    let buyer_party = request.buyer_party.apply(locked.buyer_party_id);
    let template_version = request.template_version.apply(locked.template_version_id);
    validate_party(&mut tx, seller_party, business_id, "seller_party").await?;
    validate_party(&mut tx, buyer_party, business_id, "buyer_party").await?;
    validate_template(&mut tx, template_version, locked.definition_id).await?;

    let input_payload = request.input_payload.unwrap_or(locked.input_payload.clone());
    ensure_json_object(&input_payload, "input_payload")?;
    let canonical = canonicalize_document_payload(&locked.definition_code, &input_payload)
        .map_err(DocumentMutationError::Invalid)?;
    let ui_state = request.ui_state.unwrap_or(locked.ui_state.clone());
    ensure_json_object(&ui_state, "ui_state")?;
    let raw_metadata = request.metadata.unwrap_or(locked.metadata.clone());
    ensure_json_object(&raw_metadata, "metadata")?;

    let existing_phase2 = is_phase2_mode(&locked.document_mode, &locked.metadata);
    let phase2 = existing_phase2 || requested_phase2(&request.workspace_area, &request.phase2_lane, &request.document_mode);
    if phase2 && !phase2_enabled {
        return Err(DocumentMutationError::Invalid("ZATCA Phase 2 is disabled".into()));
    }
    if phase2 && !existing_phase2 {
        return Err(DocumentMutationError::Conflict(
            "A general document cannot be converted to Phase 2 through PATCH; use the controlled Rust Phase 2 creation/copy workflow".into(),
        ));
    }
    if phase2 && seller_party.is_none() {
        return Err(DocumentMutationError::Invalid("seller_party is required for Phase 2".into()));
    }
    let phase2_lane = request.phase2_lane.as_deref()
        .or_else(|| locked.metadata.get("phase2_lane").and_then(Value::as_str));
    if phase2 && phase2_lane != Some("b2c") && buyer_party.is_none() {
        return Err(DocumentMutationError::Invalid("buyer_party is required for Phase 2 B2B".into()));
    }
    let document_mode = normalized_document_mode(
        phase2,
        request.document_mode.as_deref().or(Some(&locked.document_mode)),
        request.zatca_environment.as_deref(),
    );
    let metadata = build_metadata(
        raw_metadata,
        "",
        phase2,
        &document_mode,
        request.workspace_area.as_deref(),
        request.phase2_lane.as_deref(),
        request.zatca_environment.as_deref(),
        request.invoice_profile.as_deref(),
    )?;

    let document_number = request.document_number.unwrap_or(locked.document_number.clone()).trim().to_owned();
    if !document_number.is_empty() {
        validate_document_number_available(
            &mut tx,
            business_id,
            locked.definition_id,
            &locked.definition_code,
            &document_number,
            Some(document_id),
            phase2,
        )
        .await?;
    }
    let title = request.title.unwrap_or(locked.title).trim().to_owned();
    let outstanding = domain_money(canonical.total - locked.paid_amount - locked.credited_amount + locked.debited_amount);

    let update = sqlx::query(
        r#"
        UPDATE documents_document SET
            title=$3, document_number=$4, issue_date=$5, due_date=$6, currency=$7,
            seller_party_id=$8, buyer_party_id=$9, template_version_id=$10,
            input_payload=$11, normalized_payload=$12, ui_state=$13, metadata=$14,
            document_mode=$15,
            subtotal_amount=$16, discount_amount=$17, tax_amount=$18, total_amount=$19,
            outstanding_amount=$20, current_artifact_id=NULL, updated_at=NOW()
        WHERE id=$1 AND business_id=$2 AND (
            title IS DISTINCT FROM $3 OR document_number IS DISTINCT FROM $4 OR
            issue_date IS DISTINCT FROM $5 OR due_date IS DISTINCT FROM $6 OR
            currency IS DISTINCT FROM $7 OR seller_party_id IS DISTINCT FROM $8 OR
            buyer_party_id IS DISTINCT FROM $9 OR template_version_id IS DISTINCT FROM $10 OR
            input_payload IS DISTINCT FROM $11 OR normalized_payload IS DISTINCT FROM $12 OR
            ui_state IS DISTINCT FROM $13 OR metadata IS DISTINCT FROM $14 OR
            document_mode IS DISTINCT FROM $15 OR subtotal_amount IS DISTINCT FROM $16 OR
            discount_amount IS DISTINCT FROM $17 OR tax_amount IS DISTINCT FROM $18 OR
            total_amount IS DISTINCT FROM $19 OR outstanding_amount IS DISTINCT FROM $20
        )
        "#,
    )
    .bind(document_id)
    .bind(business_id)
    .bind(title)
    .bind(document_number)
    .bind(issue_date)
    .bind(due_date)
    .bind(currency)
    .bind(seller_party)
    .bind(buyer_party)
    .bind(template_version)
    .bind(&canonical.payload)
    .bind(&canonical.payload)
    .bind(ui_state)
    .bind(metadata)
    .bind(document_mode)
    .bind(canonical.subtotal)
    .bind(canonical.discount)
    .bind(canonical.tax)
    .bind(canonical.total)
    .bind(outstanding)
    .execute(&mut *tx)
    .await?;

    let output_changed = if let Some(preference) = output_preference {
        upsert_output_preference(&mut tx, business_id, locked.definition_id, document_id, actor_id, preference).await?
    } else {
        false
    };
    if output_changed && update.rows_affected() == 0 {
        // Output-only changes must invalidate the previous artifact and advance the
        // document revision so Preview/Download can never reuse stale stationery.
        sqlx::query("UPDATE documents_document SET current_artifact_id=NULL, updated_at=NOW() WHERE id=$1 AND business_id=$2")
            .bind(document_id)
            .bind(business_id)
            .execute(&mut *tx)
            .await?;
    }

    if update.rows_affected() > 0 || output_changed {
        insert_audit(&mut tx, actor_id, "document.updated", document_id, json!({"runtime_owner": "rust", "output_preference_changed": output_changed})).await?;
    }
    tx.commit().await?;
    read_document_api(pool, business_id, document_id, phase2_enabled)
        .await?
        .ok_or(DocumentMutationError::NotFound)
}

pub async fn issue_document_authoritative(
    pool: &PgPool,
    business_id: Uuid,
    actor_id: i64,
    document_id: Uuid,
    request: IssueDocumentRequest,
    expected_revision: Option<&str>,
    phase2_enabled: bool,
) -> Result<IssueMutationResult, DocumentMutationError> {
    let mut tx = pool.begin().await?;
    let mut locked = lock_document(&mut tx, business_id, document_id).await?;
    let phase2 = is_phase2_mode(&locked.document_mode, &locked.metadata);
    if phase2 {
        return Err(DocumentMutationError::Conflict(
            "Phase 2 documents must be issued through the authoritative Rust ZATCA orchestration endpoint".into(),
        ));
    }
    // A renderer enqueue can fail after the issuance transaction commits. Treat
    // an already-issued Rust document as an idempotent resume point so the API
    // can safely enqueue/recover the artifact without mutating financial state twice.
    if locked.status == "issued" && locked.is_locked {
        freeze_output_preference_for_issue(
            &mut tx, business_id, locked.definition_id, document_id, actor_id, &locked.ui_state,
        ).await?;
        tx.commit().await?;
        let document = read_document_api(pool, business_id, document_id, phase2_enabled)
            .await?
            .ok_or(DocumentMutationError::NotFound)?;
        let source_revision = document.get("updated_at")
            .and_then(Value::as_str)
            .and_then(|s| DateTime::parse_from_rfc3339(s).ok())
            .map(|dt| dt.with_timezone(&Utc))
            .unwrap_or_else(Utc::now);
        return Ok(IssueMutationResult { document, should_render: true, source_revision });
    }
    validate_expected_revision(&locked, expected_revision)?;
    validate_mutable(&mut tx, &locked).await?;

    if let Some(payload) = request.payload {
        ensure_json_object(&payload, "payload")?;
        let canonical = canonicalize_document_payload(&locked.definition_code, &payload)
            .map_err(DocumentMutationError::Invalid)?;
        let outstanding = domain_money(canonical.total - locked.paid_amount - locked.credited_amount + locked.debited_amount);
        sqlx::query(
            "UPDATE documents_document SET input_payload=$3, normalized_payload=$3, subtotal_amount=$4, discount_amount=$5, tax_amount=$6, total_amount=$7, outstanding_amount=$8, current_artifact_id=NULL, updated_at=NOW() WHERE id=$1 AND business_id=$2",
        )
        .bind(document_id)
        .bind(business_id)
        .bind(&canonical.payload)
        .bind(canonical.subtotal)
        .bind(canonical.discount)
        .bind(canonical.tax)
        .bind(canonical.total)
        .bind(outstanding)
        .execute(&mut *tx)
        .await?;
        locked.input_payload = canonical.payload;
    }

    freeze_output_preference_for_issue(
        &mut tx,
        business_id,
        locked.definition_id,
        document_id,
        actor_id,
        &locked.ui_state,
    )
    .await?;

    // Phase 1 VAT/notes are intentionally generation-only in the existing product model.
    // Rust is authoritative for that rule now; Django no longer decides it.
    let generation_only = PHASE1_GENERATE_ONLY_CODES.contains(&locked.definition_code.as_str());
    if !generation_only {
        let document_number = if locked.document_number.trim().is_empty() {
            allocate_document_number(&mut tx, business_id, locked.definition_id).await?
        } else {
            locked.document_number.clone()
        };
        let from_status = locked.status.clone();
        let now = Utc::now();
        sqlx::query(
            "UPDATE documents_document SET document_number=$3, status='issued', is_locked=TRUE, issued_at=COALESCE(issued_at,$4), updated_at=NOW() WHERE id=$1 AND business_id=$2",
        )
        .bind(document_id)
        .bind(business_id)
        .bind(document_number)
        .bind(now)
        .execute(&mut *tx)
        .await?;
        insert_status_history(&mut tx, document_id, actor_id, &from_status, "issued", "Issued by authoritative Rust runtime").await?;
        apply_primary_money_effect(&mut tx, business_id, actor_id, document_id, &locked.definition_code).await?;
    }

    sync_phase1_record(&mut tx, business_id, document_id).await?;
    insert_audit(&mut tx, actor_id, "document.issued", document_id, json!({"generation_only": generation_only, "runtime_owner": "rust", "output_freeze_authority": "upgrade114"})).await?;
    tx.commit().await?;
    let document = read_document_api(pool, business_id, document_id, phase2_enabled)
        .await?
        .ok_or(DocumentMutationError::NotFound)?;
    let source_revision = document.get("updated_at")
        .and_then(Value::as_str)
        .and_then(|s| DateTime::parse_from_rfc3339(s).ok())
        .map(|dt| dt.with_timezone(&Utc))
        .unwrap_or_else(Utc::now);
    Ok(IssueMutationResult { document, should_render: true, source_revision })
}

pub async fn prepare_generation_authoritative(
    pool: &PgPool,
    business_id: Uuid,
    actor_id: i64,
    document_id: Uuid,
    request: GenerateDocumentRequest,
    phase2_enabled: bool,
) -> Result<Value, DocumentMutationError> {
    let mut tx = pool.begin().await?;
    let locked = lock_document(&mut tx, business_id, document_id).await?;
    if is_phase2_mode(&locked.document_mode, &locked.metadata) {
        return Err(DocumentMutationError::Conflict(
            "Phase 2 documents render only after the Rust ZATCA lifecycle permits a customer artifact".into(),
        ));
    }
    if let Some(payload) = request.payload {
        validate_mutable(&mut tx, &locked).await?;
        ensure_json_object(&payload, "payload")?;
        let canonical = canonicalize_document_payload(&locked.definition_code, &payload)
            .map_err(DocumentMutationError::Invalid)?;
        let outstanding = domain_money(canonical.total - locked.paid_amount - locked.credited_amount + locked.debited_amount);
        sqlx::query(
            "UPDATE documents_document SET input_payload=$3, normalized_payload=$3, subtotal_amount=$4, discount_amount=$5, tax_amount=$6, total_amount=$7, outstanding_amount=$8, current_artifact_id=NULL, updated_at=NOW() WHERE id=$1 AND business_id=$2",
        )
        .bind(document_id)
        .bind(business_id)
        .bind(&canonical.payload)
        .bind(canonical.subtotal)
        .bind(canonical.discount)
        .bind(canonical.tax)
        .bind(canonical.total)
        .bind(outstanding)
        .execute(&mut *tx)
        .await?;
    }
    sync_phase1_record(&mut tx, business_id, document_id).await?;
    insert_audit(&mut tx, actor_id, "document.generation_requested", document_id, json!({"runtime_owner": "rust"})).await?;
    tx.commit().await?;
    read_document_api(pool, business_id, document_id, phase2_enabled)
        .await?
        .ok_or(DocumentMutationError::NotFound)
}


pub async fn transition_general_document_authoritative(
    pool: &PgPool,
    business_id: Uuid,
    actor_id: i64,
    document_id: Uuid,
    request: GeneralWorkflowTransitionRequest,
    expected_revision: Option<&str>,
    idempotency_key: &str,
    phase2_enabled: bool,
) -> Result<Value, DocumentMutationError> {
    validate_idempotency_key(idempotency_key)?;
    let target_status = request.target_status.trim().to_ascii_lowercase();
    if target_status.is_empty() {
        return Err(DocumentMutationError::Invalid("target_status is required".into()));
    }

    let mut tx = pool.begin().await?;
    sqlx::query("SELECT pg_advisory_xact_lock(hashtextextended($1, 0))")
        .bind(format!("document:workflow:{business_id}:{document_id}:{idempotency_key}"))
        .execute(&mut *tx)
        .await?;
    let locked = lock_document(&mut tx, business_id, document_id).await?;
    let replay_target = sqlx::query_scalar::<_, String>(
        r#"SELECT payload->>'to_status'
           FROM audits_auditevent
           WHERE target_type='document' AND target_id=$1 AND action='document.workflow_transitioned'
             AND payload->>'idempotency_key'=$2
           ORDER BY created_at ASC LIMIT 1"#,
    )
    .bind(document_id.to_string())
    .bind(idempotency_key)
    .fetch_optional(&mut *tx)
    .await?;
    if let Some(replay_target) = replay_target {
        if replay_target != target_status {
            return Err(DocumentMutationError::Conflict(
                "Idempotency-Key was already used for a different workflow transition".into(),
            ));
        }
        tx.commit().await?;
        return read_document_api(pool, business_id, document_id, phase2_enabled)
            .await?
            .ok_or(DocumentMutationError::NotFound);
    }
    if is_phase2_mode(&locked.document_mode, &locked.metadata) {
        return Err(DocumentMutationError::Conflict(
            "Phase 2 lifecycle transitions are owned by the Rust ZATCA orchestration runtime".into(),
        ));
    }
    if PHASE1_GENERATE_ONLY_CODES.contains(&locked.definition_code.as_str()) {
        return Err(DocumentMutationError::Conflict(
            "General VAT invoices and adjustment notes remain in the generation-only Phase 1 lane".into(),
        ));
    }
    if locked.status == target_status {
        tx.commit().await?;
        return read_document_api(pool, business_id, document_id, phase2_enabled)
            .await?
            .ok_or(DocumentMutationError::NotFound);
    }
    validate_expected_revision(&locked, expected_revision)?;
    let allowed = allowed_general_workflow_transitions(&locked.definition_code, &locked.status);
    if !allowed.iter().any(|option| option.target_status == target_status) {
        return Err(DocumentMutationError::Conflict(format!(
            "transition from '{}' to '{}' is not allowed for {}",
            locked.status, target_status, locked.definition_code
        )));
    }

    let reason = request.reason
        .as_deref()
        .map(str::trim)
        .filter(|value| !value.is_empty())
        .unwrap_or("Changed by authoritative Rust General Documents workflow");
    let from_status = locked.status.clone();
    let mut metadata = locked.metadata.as_object().cloned().unwrap_or_default();
    metadata.insert("runtime_owner".into(), Value::String("rust".into()));
    metadata.insert("general_workflow_authority".into(), Value::String("upgrade102".into()));
    metadata.insert("last_workflow_idempotency_key".into(), Value::String(idempotency_key.into()));

    sqlx::query(
        r#"UPDATE documents_document
           SET status=$3, is_locked=TRUE, metadata=$4,
               cancelled_at=CASE WHEN $3='cancelled' THEN COALESCE(cancelled_at,NOW()) ELSE cancelled_at END,
               voided_at=CASE WHEN $3='void' THEN COALESCE(voided_at,NOW()) ELSE voided_at END,
               finalized_at=CASE WHEN $3 IN ('fulfilled','paid','applied','expired','cancelled','void') THEN COALESCE(finalized_at,NOW()) ELSE finalized_at END,
               updated_at=NOW()
           WHERE id=$1 AND business_id=$2"#,
    )
    .bind(document_id)
    .bind(business_id)
    .bind(&target_status)
    .bind(Value::Object(metadata))
    .execute(&mut *tx)
    .await?;

    insert_status_history(&mut tx, document_id, actor_id, &from_status, &target_status, reason).await?;
    insert_audit(
        &mut tx,
        actor_id,
        "document.workflow_transitioned",
        document_id,
        json!({
            "from_status": from_status,
            "to_status": target_status,
            "reason": reason,
            "idempotency_key": idempotency_key,
            "authority": "upgrade102-general-documents-workflow",
            "runtime_owner": "rust"
        }),
    )
    .await?;
    tx.commit().await?;

    read_document_api(pool, business_id, document_id, phase2_enabled)
        .await?
        .ok_or(DocumentMutationError::NotFound)
}


pub async fn archive_document_authoritative(
    pool: &PgPool,
    business_id: Uuid,
    actor_id: i64,
    document_id: Uuid,
    expected_revision: Option<&str>,
    phase2_enabled: bool,
) -> Result<Value, DocumentMutationError> {
    let mut tx = pool.begin().await?;
    let locked = lock_document(&mut tx, business_id, document_id).await?;
    let phase2 = is_phase2_mode(&locked.document_mode, &locked.metadata);
    if locked.status == "archived" {
        tx.commit().await?;
        return read_document_api(pool, business_id, document_id, phase2_enabled)
            .await?
            .ok_or(DocumentMutationError::NotFound);
    }
    validate_expected_revision(&locked, expected_revision)?;

    if phase2 {
        let active_orchestration = sqlx::query_scalar::<_, bool>(
            r#"SELECT EXISTS(
                SELECT 1 FROM zatca_zatcaorchestrationrun
                WHERE document_id=$1 AND state IN ('queued','reserving','processing','payload_ready','finalizing','transport_queued')
            )"#,
        )
        .bind(document_id)
        .fetch_one(&mut *tx)
        .await?;
        if active_orchestration {
            return Err(DocumentMutationError::Conflict(
                "A ZATCA operation is still active; finish or reconcile it before archiving".into(),
            ));
        }
    } else if EDITABLE_STATUSES.contains(&locked.status.as_str()) {
        return Err(DocumentMutationError::Invalid(
            "Editable General documents should be deleted rather than archived".into(),
        ));
    }

    let from_status = locked.status.clone();
    let mut metadata = locked.metadata.as_object().cloned().unwrap_or_default();
    metadata.insert("runtime_owner".into(), Value::String("rust".into()));
    if phase2 {
        metadata.insert("phase2_archived".into(), Value::Bool(true));
        metadata.insert("phase2_delete_policy".into(), Value::String("retained_not_deleted".into()));
    } else {
        metadata.insert("general_archived".into(), Value::Bool(true));
        metadata.insert("general_delete_policy".into(), Value::String("retained_after_finalization".into()));
    }
    sqlx::query(
        r#"UPDATE documents_document
           SET status='archived', archived_at=COALESCE(archived_at,NOW()), is_locked=TRUE,
               metadata=$3, updated_at=NOW()
           WHERE id=$1 AND business_id=$2"#,
    )
    .bind(document_id)
    .bind(business_id)
    .bind(Value::Object(metadata))
    .execute(&mut *tx)
    .await?;
    insert_status_history(
        &mut tx,
        document_id,
        actor_id,
        &from_status,
        "archived",
        if phase2 { "Archived by authoritative Rust Phase 2 retention policy" } else { "Archived by authoritative Rust General document lifecycle" },
    )
    .await?;
    insert_audit(&mut tx, actor_id, "document.archived", document_id, json!({"phase2": phase2, "runtime_owner": "rust"})).await?;
    tx.commit().await?;
    read_document_api(pool, business_id, document_id, phase2_enabled)
        .await?
        .ok_or(DocumentMutationError::NotFound)
}

pub async fn delete_document_authoritative(
    pool: &PgPool,
    business_id: Uuid,
    actor_id: i64,
    document_id: Uuid,
    expected_revision: Option<&str>,
) -> Result<(), DocumentMutationError> {
    let mut tx = pool.begin().await?;
    let locked = lock_document(&mut tx, business_id, document_id).await?;
    validate_expected_revision(&locked, expected_revision)?;
    if is_phase2_mode(&locked.document_mode, &locked.metadata) {
        return Err(DocumentMutationError::Immutable(
            "Phase 2 records cannot be hard-deleted from the normal document API".into(),
        ));
    }
    validate_mutable(&mut tx, &locked).await?;
    let has_relations = sqlx::query_scalar::<_, bool>(
        "SELECT EXISTS(SELECT 1 FROM documents_documentrelation WHERE from_document_id=$1 OR to_document_id=$1)",
    )
    .bind(document_id)
    .fetch_one(&mut *tx)
    .await?;
    if has_relations {
        return Err(DocumentMutationError::Conflict("document has business relations and cannot be hard-deleted".into()));
    }
    let has_money_entries = sqlx::query_scalar::<_, bool>(
        "SELECT EXISTS(SELECT 1 FROM documents_documentmoneyentry WHERE document_id=$1 OR related_document_id=$1)",
    )
    .bind(document_id)
    .fetch_one(&mut *tx)
    .await?;
    if has_money_entries {
        return Err(DocumentMutationError::Conflict(
            "This document has financial entries and cannot be deleted.".into(),
        ));
    }
    let generation_active = sqlx::query_scalar::<_, bool>(
        "SELECT EXISTS(SELECT 1 FROM documents_documentgenerationrun WHERE document_id=$1 AND status IN ('pending','validating','processing'))",
    )
    .bind(document_id)
    .fetch_one(&mut *tx)
    .await?;
    if generation_active {
        return Err(DocumentMutationError::Conflict(
            "Document output is still being generated. Wait for generation to finish before deleting this document.".into(),
        ));
    }

    // Django's on_delete actions run in its ORM collector, not in PostgreSQL.
    // The Rust writer must remove document-owned rows explicitly. Keep all
    // cleanup in this transaction so any retained evidence rolls it back.
    sqlx::query("UPDATE documents_document SET current_artifact_id=NULL WHERE id=$1 AND business_id=$2")
        .bind(document_id)
        .bind(business_id)
        .execute(&mut *tx)
        .await
        .map_err(delete_dependency_error)?;
    for statement in [
        // Phase 1 display QR state belongs to the draft. Submission/XML
        // evidence is retained even if a document was misclassified General.
        r#"DELETE FROM zatca_zatcadocumentrecord
           WHERE document_id=$1 AND phase_level='phase1' AND is_immutable=FALSE
             AND locked_at IS NULL AND phase2_synced_at IS NULL
             AND COALESCE(invoice_counter_value,0)=0
             AND COALESCE(BTRIM(xml_hash),'')=''
             AND COALESCE(BTRIM(official_xml_hash),'')=''
             AND COALESCE(BTRIM(previous_invoice_hash),'')=''
             AND COALESCE(BTRIM(xml_content),'')=''
             AND COALESCE(BTRIM(xml_artifact_path),'')=''
             AND COALESCE(BTRIM(signed_xml_artifact_path),'')=''
             AND COALESCE(BTRIM(submitted_xml_artifact_path),'')=''
             AND COALESCE(BTRIM(cleared_xml_content),'')=''
             AND COALESCE(BTRIM(cleared_xml_artifact_path),'')=''
             AND COALESCE(BTRIM(last_submission_reference),'')=''"#,
        "DELETE FROM documents_documentoutputpreference WHERE document_id=$1",
        "DELETE FROM documents_documentgenerationrun WHERE document_id=$1",
        "DELETE FROM documents_documentattachment WHERE document_id=$1",
        "DELETE FROM documents_documentstatushistory WHERE document_id=$1",
        "DELETE FROM documents_documentartifact WHERE document_id=$1",
    ] {
        sqlx::query(statement)
            .bind(document_id)
            .execute(&mut *tx)
            .await
            .map_err(delete_dependency_error)?;
    }
    insert_audit(&mut tx, actor_id, "document.deleted", document_id, json!({"business_id": business_id, "runtime_owner": "rust"})).await?;
    sqlx::query("DELETE FROM documents_document WHERE id=$1 AND business_id=$2")
        .bind(document_id)
        .bind(business_id)
        .execute(&mut *tx)
        .await
        .map_err(delete_dependency_error)?;
    tx.commit().await.map_err(delete_dependency_error)?;
    Ok(())
}

fn delete_dependency_error(error: sqlx::Error) -> DocumentMutationError {
    if error.as_database_error().is_some_and(|database| database.code().as_deref() == Some("23503")) {
        DocumentMutationError::Conflict(
            "This document is referenced by retained business records and cannot be deleted.".into(),
        )
    } else {
        DocumentMutationError::Database(error)
    }
}

pub async fn read_document_api(
    pool: &PgPool,
    business_id: Uuid,
    document_id: Uuid,
    phase2_enabled: bool,
) -> Result<Option<Value>, DocumentReadError> {
    let Some(document) = get_document(pool, business_id, document_id, phase2_enabled).await? else {
        return Ok(None);
    };
    let mut value = document_detail_to_api(document);
    let attachments = sqlx::query_as::<_, AttachmentApiRow>(
        r#"SELECT a.id, a.original_filename, a.label, a.mime_type, a.size_bytes::bigint AS size_bytes,
                  a.checksum, a.is_public_verification_visible, a.recipient_download_enabled, a.created_at, a.updated_at
           FROM documents_documentattachment a
           WHERE a.document_id=$1 ORDER BY a.created_at ASC, a.original_filename ASC"#,
    )
    .bind(document_id)
    .fetch_all(pool)
    .await?;
    let delivery_summary = phase2_delivery_summary(pool, business_id, document_id, phase2_enabled).await?;
    if let Some(object) = value.as_object_mut() {
        object.insert(
            "attachments".into(),
            Value::Array(attachments.into_iter().map(|a| a.as_api(document_id)).collect()),
        );
        object.insert("zatca_delivery_summary".into(), delivery_summary);
    }
    Ok(Some(value))
}

#[derive(Debug, FromRow)]
struct DeliverySummaryContextRow {
    document_mode: String,
    document_status: String,
    buyer_email: Option<String>,
    input_payload: Value,
    invoice_profile: Option<String>,
    compliance_status: Option<String>,
    current_artifact_kind: Option<String>,
}

#[derive(Debug, FromRow)]
struct DeliverySummaryEventRow {
    id: Uuid,
    action: String,
    payload: Value,
    actor_id: Option<i64>,
    created_at: DateTime<Utc>,
}

async fn phase2_delivery_summary(
    pool: &PgPool,
    business_id: Uuid,
    document_id: Uuid,
    phase2_enabled: bool,
) -> Result<Value, DocumentReadError> {
    if !phase2_enabled {
        return Ok(Value::Null);
    }
    let context = sqlx::query_as::<_, DeliverySummaryContextRow>(
        r#"SELECT d.document_mode, d.status AS document_status, buyer.email AS buyer_email, d.input_payload,
                  zr.invoice_profile, zr.compliance_status, a.kind AS current_artifact_kind
           FROM documents_document d
           LEFT JOIN parties_businessparty buyer ON buyer.id=d.buyer_party_id
           LEFT JOIN zatca_zatcadocumentrecord zr ON zr.document_id=d.id
           LEFT JOIN documents_documentartifact a ON a.id=d.current_artifact_id
           WHERE d.id=$1 AND d.business_id=$2"#,
    )
    .bind(document_id)
    .bind(business_id)
    .fetch_optional(pool)
    .await?;
    let Some(context) = context else {
        return Ok(Value::Null);
    };
    if !context.document_mode.starts_with("zatca_phase2_") {
        return Ok(Value::Null);
    }

    let events = sqlx::query_as::<_, DeliverySummaryEventRow>(
        r#"SELECT id, action, payload, actor_id, created_at
           FROM audits_auditevent
           WHERE target_type='document' AND target_id=$1
             AND action LIKE 'zatca.phase2.customer_delivery.%'
           ORDER BY created_at DESC
           LIMIT 20"#,
    )
    .bind(document_id.to_string())
    .fetch_all(pool)
    .await?;

    let delivery_count = events.iter().filter(|event| event.action.ends_with(".sent")).count();
    let failed_count = events.iter().filter(|event| event.action.ends_with(".failed")).count();
    let latest_delivery = events.first().map(|event| {
        let status = event.action.rsplit('.').next().unwrap_or("");
        json!({
            "id": event.id,
            "action": event.action.clone(),
            "status": status,
            "actor": event.actor_id.map(|id| id.to_string()).unwrap_or_else(|| "System".into()),
            "delivery_id": event.payload.get("delivery_id").cloned().unwrap_or(Value::String(String::new())),
            "recipient_email": event.payload.get("recipient_email").cloned().unwrap_or(Value::String(String::new())),
            "recipient_name": event.payload.get("recipient_name").cloned().unwrap_or(Value::String(String::new())),
            "xml_link_included": event.payload.get("xml_link_included").and_then(Value::as_bool).unwrap_or(false),
            "created_at": event.created_at,
            "resend_allowed": status == "sent",
            "status_label": delivery_status_label(status),
            "payload": event.payload.clone(),
        })
    });

    let customer_email = context.buyer_email
        .as_deref()
        .filter(|value| !value.trim().is_empty())
        .map(str::to_owned)
        .or_else(|| delivery_payload_text(&context.input_payload, &["customer_email", "buyer_email", "email"]).map(str::to_owned))
        .unwrap_or_default();
    let send_allowed = context.current_artifact_kind.as_deref() == Some("pdf")
        && match context.invoice_profile.as_deref() {
            Some("standard") => context.compliance_status.as_deref() == Some("phase2_accepted"),
            Some("simplified") => {
                matches!(
                    context.document_status.as_str(),
                    "issued" | "sent" | "accepted" | "partially_paid" | "paid" | "archived"
                ) && matches!(
                    context.compliance_status.as_deref(),
                    Some("phase2_pending" | "phase2_submitted" | "phase2_accepted")
                )
            }
            _ => false,
        };
    let link_expiry_seconds = std::env::var("RUST_DELIVERY_LINK_MAX_AGE_SECONDS")
        .ok()
        .and_then(|value| value.trim().parse::<u64>().ok())
        .unwrap_or(86_400);
    let latest_delivery_label = latest_delivery
        .as_ref()
        .and_then(|item| item.get("status_label"))
        .cloned()
        .unwrap_or(Value::String("Not sent yet".into()));

    Ok(json!({
        "send_allowed": send_allowed,
        "customer_email_available": !customer_email.trim().is_empty(),
        "default_customer_email": mask_delivery_email(&customer_email),
        "delivery_count": delivery_count,
        "failed_count": failed_count,
        "latest_delivery": latest_delivery,
        "latest_delivery_label": latest_delivery_label,
        "delivery_page_enabled": true,
        "can_preview_delivery": send_allowed,
        "link_expiry_seconds": link_expiry_seconds,
        "link_expiry_label": human_delivery_duration(link_expiry_seconds),
        "runtime_owner": "rust",
    }))
}

fn delivery_status_label(status: &str) -> &'static str {
    match status {
        "requested" => "Delivery requested",
        "preview_created" => "Preview created",
        "queued" => "Queued for delivery",
        "sent" => "Sent to customer",
        "failed" => "Delivery failed",
        "page_viewed" => "Customer opened download page",
        "pdf_downloaded" => "Customer downloaded PDF",
        "xml_downloaded" => "Customer downloaded XML",
        _ => "Customer delivery activity",
    }
}

fn delivery_payload_text<'a>(payload: &'a Value, keys: &[&str]) -> Option<&'a str> {
    let object = payload.as_object()?;
    keys.iter().find_map(|key| object.get(*key).and_then(Value::as_str).filter(|value| !value.trim().is_empty()))
}

fn mask_delivery_email(email: &str) -> String {
    let Some((local, domain)) = email.trim().split_once('@') else { return String::new(); };
    let first = local.chars().next().unwrap_or('*');
    format!("{first}***@{domain}")
}

fn human_delivery_duration(seconds: u64) -> String {
    if seconds % 86_400 == 0 {
        format!("{} days", seconds / 86_400)
    } else if seconds % 3_600 == 0 {
        format!("{} hours", seconds / 3_600)
    } else {
        format!("{} minutes", seconds / 60)
    }
}

#[derive(Debug, FromRow)]
struct AttachmentApiRow {
    id: Uuid,
    original_filename: String,
    label: String,
    mime_type: String,
    size_bytes: Option<i64>,
    checksum: String,
    is_public_verification_visible: bool,
    recipient_download_enabled: bool,
    created_at: DateTime<Utc>,
    updated_at: DateTime<Utc>,
}

impl AttachmentApiRow {
    fn as_api(self, document_id: Uuid) -> Value {
        json!({
            "id": self.id,
            "document": document_id,
            "original_filename": self.original_filename,
            "label": self.label,
            "mime_type": self.mime_type,
            "size_bytes": self.size_bytes,
            "checksum": self.checksum,
            "is_public_verification_visible": self.is_public_verification_visible,
            "recipient_download_enabled": self.recipient_download_enabled,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
            "download_url": format!("/api/v1/documents/{document_id}/attachments/{}/download/", self.id),
        })
    }
}

pub fn document_detail_to_api(document: DocumentDetail) -> Value {
    let artifact_kind = document
        .current_artifact
        .as_ref()
        .map(|artifact| artifact.kind.trim().to_ascii_lowercase());
    let artifact_download_url = artifact_kind.as_ref().map(|kind| {
        format!(
            "/api/v1/documents/{}/download/?format={}",
            document.id, kind
        )
    });
    let authenticated_view_pdf_url = artifact_kind
        .as_deref()
        .filter(|kind| *kind == "pdf")
        .map(|_| format!("/api/v1/documents/{}/preview/?format=pdf", document.id));
    let authenticated_download_pdf_url = artifact_kind
        .as_deref()
        .filter(|kind| *kind == "pdf")
        .map(|_| format!("/api/v1/documents/{}/download/?format=pdf", document.id));
    let artifact = document.current_artifact.as_ref().map(|artifact| json!({
        "id": artifact.id,
        "kind": artifact.kind,
        "file": artifact.file,
        "version": artifact.version,
        "checksum": artifact.checksum,
        "mime_type": artifact.mime_type,
        "size_bytes": artifact.size_bytes,
        // Never expose an internal media filesystem path. Until artifact streaming
        // moves to Rust, this points at the authenticated document download API.
        "download_url": artifact_download_url.clone(),
    }));
    let phase2 = document.workspace_area == "phase2";
    let mode_display = match document.document_mode.as_str() {
        "zatca_phase2_sandbox" => "ZATCA Phase 2 Sandbox",
        "zatca_phase2_production" => "ZATCA Phase 2 Production",
        _ => "General Document",
    };
    let has_artifact = artifact.is_some();
    json!({
        "id": document.id,
        "business": document.business_id,
        "definition": document.definition_id,
        "definition_code": document.definition_code,
        "definition_name": document.definition_name,
        "created_by": document.created_by_id,
        "template_version": document.template_version_id,
        "seller_party": document.seller_party_id,
        "seller_party_name": document.seller_party_name,
        "buyer_party": document.buyer_party_id,
        "buyer_party_name": document.buyer_party_name,
        "title": document.title,
        "document_number": document.document_number,
        "issue_date": document.issue_date,
        "due_date": document.due_date,
        "currency": document.currency,
        "status": document.status,
        "status_display": status_display(&document.status),
        "document_mode": document.document_mode,
        "document_mode_display": mode_display,
        "document_mode_is_zatca": phase2,
        "document_mode_is_production": document.document_mode == "zatca_phase2_production",
        "is_locked": document.is_locked,
        "input_payload": document.input_payload,
        "normalized_payload": document.normalized_payload,
        "computed_snapshot": document.computed_snapshot,
        "ui_state": document.ui_state,
        "metadata": document.metadata,
        "output_preference": document.output_preference,
        "subtotal_amount": document.money.subtotal,
        "discount_amount": document.money.discount,
        "tax_amount": document.money.tax,
        "total_amount": document.money.total,
        "paid_amount": document.money.paid,
        "credited_amount": document.money.credited,
        "debited_amount": document.money.debited,
        "outstanding_amount": document.money.outstanding,
        "issued_at": document.issued_at,
        "finalized_at": document.finalized_at,
        "cancelled_at": document.cancelled_at,
        "voided_at": document.voided_at,
        "archived_at": document.archived_at,
        "current_artifact": artifact,
        "has_artifact": has_artifact,
        // Signed public links remain null here. Authenticated preview/download routes
        // preserve the existing frontend contract without exposing /media directly.
        "view_pdf_url": Value::Null,
        "download_pdf_url": Value::Null,
        "authenticated_view_pdf_url": authenticated_view_pdf_url,
        "authenticated_download_pdf_url": authenticated_download_pdf_url,
        "download_file_url": Value::Null,
        "authenticated_download_file_url": artifact_download_url,
        "workspace_area": document.workspace_area,
        "phase2_isolated": phase2,
        "phase2_lane": document.metadata.get("phase2_lane").cloned().unwrap_or(Value::Null),
        "invoice_profile": document.metadata.get("invoice_profile").cloned().unwrap_or(Value::Null),
        "zatca_environment": document.metadata.get("zatca_environment").cloned().unwrap_or(Value::Null),
        "created_at": document.created_at,
        "updated_at": document.updated_at,
        "runtime_owner": "rust",
    })
}

fn normalize_output_choice(value: &str, field: &str, allowed: &[&str]) -> Result<String, DocumentMutationError> {
    let normalized = value.trim().to_ascii_lowercase();
    if allowed.contains(&normalized.as_str()) {
        Ok(normalized)
    } else {
        Err(DocumentMutationError::Invalid(format!("{field} is not supported")))
    }
}

async fn resolve_letterhead_selection(
    tx: &mut Transaction<'_, Postgres>,
    business_id: Uuid,
    definition_id: Uuid,
    preference: &DocumentOutputPreferenceInput,
) -> Result<Option<LetterheadSelectionRow>, DocumentMutationError> {
    if preference.paper_layout != "letterhead" || preference.letterhead_selection == "blank" {
        return Ok(None);
    }

    if preference.letterhead_selection == "explicit" {
        let profile_id = preference.letterhead_profile_id.ok_or_else(|| {
            DocumentMutationError::Invalid("explicit letterhead selection requires a letterhead profile".into())
        })?;
        let row = if let Some(version_id) = preference.letterhead_version_id {
            sqlx::query_as::<_, LetterheadSelectionRow>(
                r#"
                SELECT p.id AS profile_id,v.id AS version_id,v.status,v.paper_size,v.orientation
                FROM documents_letterheadprofile p
                JOIN documents_letterheadversion v ON v.profile_id=p.id
                WHERE p.id=$1 AND p.business_id=$2 AND p.is_active=TRUE AND p.archived_at IS NULL
                  AND v.id=$3
                LIMIT 1
                "#,
            )
            .bind(profile_id)
            .bind(business_id)
            .bind(version_id)
            .fetch_optional(&mut **tx)
            .await?
        } else {
            sqlx::query_as::<_, LetterheadSelectionRow>(
                r#"
                SELECT p.id AS profile_id,v.id AS version_id,v.status,v.paper_size,v.orientation
                FROM documents_letterheadprofile p
                JOIN documents_letterheadversion v ON v.id=p.current_version_id
                WHERE p.id=$1 AND p.business_id=$2 AND p.is_active=TRUE AND p.archived_at IS NULL
                LIMIT 1
                "#,
            )
            .bind(profile_id)
            .bind(business_id)
            .fetch_optional(&mut **tx)
            .await?
        };
        return row.map(Some).ok_or_else(|| {
            DocumentMutationError::Invalid("selected letterhead profile is unavailable or has no usable version".into())
        });
    }

    if preference.letterhead_profile_id.is_some() || preference.letterhead_version_id.is_some() {
        return Err(DocumentMutationError::Invalid(
            "automatic letterhead selection cannot pin a profile or version".into(),
        ));
    }

    let row = sqlx::query_as::<_, LetterheadSelectionRow>(
        r#"
        SELECT p.id AS profile_id,v.id AS version_id,v.status,v.paper_size,v.orientation
        FROM documents_letterheaddefault d
        JOIN documents_letterheadprofile p ON p.id=d.profile_id
        JOIN documents_letterheadversion v ON v.id=p.current_version_id
        WHERE d.business_id=$1
          AND (d.definition_id=$2 OR d.definition_id IS NULL)
          AND p.business_id=$1 AND p.is_active=TRUE AND p.archived_at IS NULL
        ORDER BY CASE WHEN d.definition_id=$2 THEN 0 ELSE 1 END, d.updated_at DESC
        LIMIT 1
        "#,
    )
    .bind(business_id)
    .bind(definition_id)
    .fetch_optional(&mut **tx)
    .await?;

    Ok(row)
}

async fn canonical_output_preference(
    tx: &mut Transaction<'_, Postgres>,
    business_id: Uuid,
    definition_id: Uuid,
    mut preference: DocumentOutputPreferenceInput,
) -> Result<DocumentOutputPreferenceInput, DocumentMutationError> {
    preference.paper_layout = normalize_output_choice(&preference.paper_layout, "paper_layout", &["standard", "letterhead"])?;
    preference.letterhead_selection = normalize_output_choice(&preference.letterhead_selection, "letterhead_selection", &["auto", "explicit", "blank"])?;
    preference.verification_footer = normalize_output_choice(&preference.verification_footer, "verification_footer", &["full", "minimal"])?;
    preference.paper_size = normalize_output_choice(&preference.paper_size, "paper_size", &["a4", "letter", "legal"])?;
    preference.orientation = normalize_output_choice(&preference.orientation, "orientation", &["portrait", "landscape"])?;

    if preference.paper_layout == "standard" {
        preference.letterhead_selection = "auto".into();
        preference.letterhead_profile_id = None;
        preference.letterhead_version_id = None;
        return Ok(preference);
    }

    if preference.letterhead_selection == "blank" {
        preference.letterhead_profile_id = None;
        preference.letterhead_version_id = None;
        return Ok(preference);
    }

    let selection = resolve_letterhead_selection(tx, business_id, definition_id, &preference)
        .await?
        .ok_or_else(|| DocumentMutationError::Invalid(
            "letterhead output requires an active default or an explicitly selected letterhead".into(),
        ))?;

    if selection.status != "ready" {
        return Err(DocumentMutationError::Invalid("selected letterhead version is not render-ready".into()));
    }

    // The selected stationery owns paper geometry. Keeping these fields in sync
    // prevents a draft from saving successfully and then failing only at render time.
    preference.paper_size = selection.paper_size.trim().to_ascii_lowercase();
    preference.orientation = selection.orientation.trim().to_ascii_lowercase();
    if preference.letterhead_selection == "explicit" {
        preference.letterhead_profile_id = Some(selection.profile_id);
        // Drafts intentionally follow the profile's current version. Upgrade 114
        // will pin the exact version when a document becomes final/issued.
        preference.letterhead_version_id = None;
    }
    Ok(preference)
}

async fn upsert_output_preference(
    tx: &mut Transaction<'_, Postgres>,
    business_id: Uuid,
    definition_id: Uuid,
    document_id: Uuid,
    actor_id: i64,
    preference: DocumentOutputPreferenceInput,
) -> Result<bool, DocumentMutationError> {
    let locked_at = sqlx::query_scalar::<_, Option<DateTime<Utc>>>(
        "SELECT locked_at FROM documents_documentoutputpreference WHERE document_id=$1",
    )
    .bind(document_id)
    .fetch_optional(&mut **tx)
    .await?;
    if matches!(locked_at, Some(Some(_))) {
        return Err(DocumentMutationError::Immutable(
            "output preferences are frozen for this document".into(),
        ));
    }

    let preference = canonical_output_preference(tx, business_id, definition_id, preference).await?;
    let metadata = json!({"builder_output_authority":"upgrade113"});
    let result = sqlx::query(
        r#"
        INSERT INTO documents_documentoutputpreference (
            id,created_at,updated_at,document_id,paper_layout,letterhead_selection,
            letterhead_profile_id,letterhead_version_id,verification_footer,paper_size,
            orientation,locked_at,created_by_id,updated_by_id,metadata
        ) VALUES (
            $1,NOW(),NOW(),$2,$3,$4,$5,$6,$7,$8,$9,NULL,$10,$10,$11
        )
        ON CONFLICT (document_id) DO UPDATE SET
            paper_layout=EXCLUDED.paper_layout,
            letterhead_selection=EXCLUDED.letterhead_selection,
            letterhead_profile_id=EXCLUDED.letterhead_profile_id,
            letterhead_version_id=EXCLUDED.letterhead_version_id,
            verification_footer=EXCLUDED.verification_footer,
            paper_size=EXCLUDED.paper_size,
            orientation=EXCLUDED.orientation,
            updated_by_id=EXCLUDED.updated_by_id,
            metadata=documents_documentoutputpreference.metadata || EXCLUDED.metadata,
            updated_at=NOW()
        WHERE documents_documentoutputpreference.locked_at IS NULL AND (
            documents_documentoutputpreference.paper_layout IS DISTINCT FROM EXCLUDED.paper_layout OR
            documents_documentoutputpreference.letterhead_selection IS DISTINCT FROM EXCLUDED.letterhead_selection OR
            documents_documentoutputpreference.letterhead_profile_id IS DISTINCT FROM EXCLUDED.letterhead_profile_id OR
            documents_documentoutputpreference.letterhead_version_id IS DISTINCT FROM EXCLUDED.letterhead_version_id OR
            documents_documentoutputpreference.verification_footer IS DISTINCT FROM EXCLUDED.verification_footer OR
            documents_documentoutputpreference.paper_size IS DISTINCT FROM EXCLUDED.paper_size OR
            documents_documentoutputpreference.orientation IS DISTINCT FROM EXCLUDED.orientation
        )
        "#,
    )
    .bind(Uuid::new_v4())
    .bind(document_id)
    .bind(&preference.paper_layout)
    .bind(&preference.letterhead_selection)
    .bind(preference.letterhead_profile_id)
    .bind(preference.letterhead_version_id)
    .bind(&preference.verification_footer)
    .bind(&preference.paper_size)
    .bind(&preference.orientation)
    .bind(actor_id)
    .bind(metadata)
    .execute(&mut **tx)
    .await?;

    Ok(result.rows_affected() > 0)
}

async fn freeze_output_preference_for_issue(
    tx: &mut Transaction<'_, Postgres>,
    business_id: Uuid,
    definition_id: Uuid,
    document_id: Uuid,
    actor_id: i64,
    ui_state: &Value,
) -> Result<(), DocumentMutationError> {
    let existing = sqlx::query_as::<_, OutputPreferenceFreezeRow>(
        r#"SELECT paper_layout,letterhead_selection,letterhead_profile_id,letterhead_version_id,
                  verification_footer,paper_size,orientation,locked_at,metadata
           FROM documents_documentoutputpreference WHERE document_id=$1 FOR UPDATE"#,
    )
    .bind(document_id)
    .fetch_optional(&mut **tx)
    .await?;

    if existing.as_ref().is_some_and(|row| row.locked_at.is_some()) {
        return Ok(());
    }

    let legacy_layout = ui_state.get("layout").and_then(Value::as_str).unwrap_or("standard");
    let legacy_footer = ui_state.get("footer").and_then(Value::as_str).unwrap_or("full");
    let mut preference = if let Some(row) = &existing {
        DocumentOutputPreferenceInput {
            paper_layout: row.paper_layout.clone(),
            letterhead_selection: row.letterhead_selection.clone(),
            letterhead_profile_id: row.letterhead_profile_id,
            letterhead_version_id: row.letterhead_version_id,
            verification_footer: row.verification_footer.clone(),
            paper_size: row.paper_size.clone(),
            orientation: row.orientation.clone(),
        }
    } else {
        DocumentOutputPreferenceInput {
            paper_layout: if legacy_layout.trim().eq_ignore_ascii_case("letterhead") { "letterhead".into() } else { "standard".into() },
            letterhead_selection: if ui_state.get("letterhead_selection").and_then(Value::as_str) == Some("blank") { "blank".into() } else { "auto".into() },
            letterhead_profile_id: None,
            letterhead_version_id: None,
            verification_footer: if legacy_footer.trim().eq_ignore_ascii_case("minimal") { "minimal".into() } else { "full".into() },
            paper_size: "a4".into(),
            orientation: "portrait".into(),
        }
    };

    preference.paper_layout = normalize_output_choice(&preference.paper_layout, "paper_layout", &["standard", "letterhead"])?;
    preference.verification_footer = normalize_output_choice(&preference.verification_footer, "verification_footer", &["full", "minimal"])?;

    preference.letterhead_selection = normalize_output_choice(&preference.letterhead_selection, "letterhead_selection", &["auto", "explicit", "blank"])?;
    preference.paper_size = normalize_output_choice(&preference.paper_size, "paper_size", &["a4", "letter", "legal"])?;
    preference.orientation = normalize_output_choice(&preference.orientation, "orientation", &["portrait", "landscape"])?;

    if preference.paper_layout == "standard" {
        preference.letterhead_selection = "auto".into();
        preference.letterhead_profile_id = None;
        preference.letterhead_version_id = None;
    } else if preference.letterhead_selection == "blank" {
        preference.letterhead_profile_id = None;
        preference.letterhead_version_id = None;
    } else {
        let selection = resolve_letterhead_selection(tx, business_id, definition_id, &preference)
            .await?
            .ok_or_else(|| DocumentMutationError::Invalid(
                "letterhead output cannot be issued until a render-ready letterhead is selected".into(),
            ))?;
        if selection.status != "ready" {
            return Err(DocumentMutationError::Invalid(
                "letterhead output cannot be issued until its selected version is render-ready".into(),
            ));
        }
        preference.letterhead_profile_id = Some(selection.profile_id);
        preference.letterhead_version_id = Some(selection.version_id);
        preference.paper_size = selection.paper_size.trim().to_ascii_lowercase();
        preference.orientation = selection.orientation.trim().to_ascii_lowercase();
    }

    let mut metadata = existing
        .as_ref()
        .and_then(|row| row.metadata.as_object().cloned())
        .unwrap_or_default();
    metadata.insert("output_freeze_authority".into(), Value::String("upgrade114".into()));
    metadata.insert("frozen_for_issue".into(), Value::Bool(true));
    metadata.insert("frozen_by_user_id".into(), Value::Number(actor_id.into()));
    metadata.insert("frozen_paper_layout".into(), Value::String(preference.paper_layout.clone()));
    metadata.insert("frozen_letterhead_selection".into(), Value::String(preference.letterhead_selection.clone()));
    metadata.insert("frozen_verification_footer".into(), Value::String(preference.verification_footer.clone()));
    if let Some(profile_id) = preference.letterhead_profile_id {
        metadata.insert("frozen_letterhead_profile_id".into(), Value::String(profile_id.to_string()));
    }
    if let Some(version_id) = preference.letterhead_version_id {
        metadata.insert("frozen_letterhead_version_id".into(), Value::String(version_id.to_string()));
    }

    sqlx::query(
        r#"
        INSERT INTO documents_documentoutputpreference (
            id,created_at,updated_at,document_id,paper_layout,letterhead_selection,
            letterhead_profile_id,letterhead_version_id,verification_footer,paper_size,
            orientation,locked_at,created_by_id,updated_by_id,metadata
        ) VALUES ($1,NOW(),NOW(),$2,$3,$4,$5,$6,$7,$8,$9,NOW(),$10,$10,$11)
        ON CONFLICT (document_id) DO UPDATE SET
            paper_layout=EXCLUDED.paper_layout,
            letterhead_selection=EXCLUDED.letterhead_selection,
            letterhead_profile_id=EXCLUDED.letterhead_profile_id,
            letterhead_version_id=EXCLUDED.letterhead_version_id,
            verification_footer=EXCLUDED.verification_footer,
            paper_size=EXCLUDED.paper_size,
            orientation=EXCLUDED.orientation,
            locked_at=COALESCE(documents_documentoutputpreference.locked_at, EXCLUDED.locked_at),
            updated_by_id=EXCLUDED.updated_by_id,
            metadata=documents_documentoutputpreference.metadata || EXCLUDED.metadata,
            updated_at=NOW()
        WHERE documents_documentoutputpreference.locked_at IS NULL
        "#,
    )
    .bind(Uuid::new_v4())
    .bind(document_id)
    .bind(&preference.paper_layout)
    .bind(&preference.letterhead_selection)
    .bind(preference.letterhead_profile_id)
    .bind(preference.letterhead_version_id)
    .bind(&preference.verification_footer)
    .bind(&preference.paper_size)
    .bind(&preference.orientation)
    .bind(actor_id)
    .bind(Value::Object(metadata))
    .execute(&mut **tx)
    .await?;

    Ok(())
}

async fn load_definition(
    tx: &mut Transaction<'_, Postgres>,
    definition_id: Uuid,
) -> Result<DefinitionRow, DocumentMutationError> {
    sqlx::query_as::<_, DefinitionRow>(
        "SELECT id, code, name, is_enabled FROM documents_documentdefinition WHERE id=$1 AND code IN ('vat_invoice', 'credit_note', 'debit_note')",
    )
    .bind(definition_id)
    .fetch_optional(&mut **tx)
    .await?
    .ok_or_else(|| DocumentMutationError::Invalid("selected document definition does not exist".into()))
}

async fn validate_party(
    tx: &mut Transaction<'_, Postgres>,
    party_id: Option<Uuid>,
    business_id: Uuid,
    field: &str,
) -> Result<(), DocumentMutationError> {
    let Some(party_id) = party_id else { return Ok(()); };
    let exists = sqlx::query_scalar::<_, bool>(
        "SELECT EXISTS(SELECT 1 FROM parties_businessparty WHERE id=$1 AND business_id=$2 AND is_active=TRUE)",
    )
    .bind(party_id)
    .bind(business_id)
    .fetch_one(&mut **tx)
    .await?;
    if exists { Ok(()) } else { Err(DocumentMutationError::Invalid(format!("selected {field} does not belong to this business"))) }
}

async fn validate_template(
    tx: &mut Transaction<'_, Postgres>,
    template_version: Option<Uuid>,
    definition_id: Uuid,
) -> Result<(), DocumentMutationError> {
    let Some(template_version) = template_version else { return Ok(()); };
    let exists = sqlx::query_scalar::<_, bool>(
        r#"SELECT EXISTS(
            SELECT 1 FROM templates_templateversion tv
            JOIN templates_template t ON t.id=tv.template_id
            WHERE tv.id=$1 AND t.definition_id=$2
        )"#,
    )
    .bind(template_version)
    .bind(definition_id)
    .fetch_one(&mut **tx)
    .await?;
    if exists { Ok(()) } else { Err(DocumentMutationError::Invalid("selected template version does not belong to the document definition".into())) }
}

async fn lock_document(
    tx: &mut Transaction<'_, Postgres>,
    business_id: Uuid,
    document_id: Uuid,
) -> Result<LockedDocumentRow, DocumentMutationError> {
    sqlx::query_as::<_, LockedDocumentRow>(
        r#"
        SELECT d.id, d.business_id, d.definition_id, def.code AS definition_code,
               d.status, d.document_mode, d.is_locked, d.document_number,
               d.issue_date, d.due_date, d.currency, d.seller_party_id, d.buyer_party_id,
               d.template_version_id, d.title, d.input_payload, d.ui_state, d.metadata,
               d.paid_amount, d.credited_amount, d.debited_amount, d.current_artifact_id,
               d.updated_at
        FROM documents_document d
        JOIN documents_documentdefinition def ON def.id=d.definition_id
        WHERE d.id=$1 AND d.business_id=$2
          AND def.code IN ('vat_invoice', 'credit_note', 'debit_note')
        FOR UPDATE OF d
        "#,
    )
    .bind(document_id)
    .bind(business_id)
    .fetch_optional(&mut **tx)
    .await?
    .ok_or(DocumentMutationError::NotFound)
}

fn validate_expected_revision(
    document: &LockedDocumentRow,
    expected_revision: Option<&str>,
) -> Result<(), DocumentMutationError> {
    let Some(raw) = expected_revision.map(str::trim).filter(|value| !value.is_empty()) else {
        return Ok(());
    };
    let normalized = raw.trim_matches('"');
    let expected = DateTime::parse_from_rfc3339(normalized)
        .map_err(|_| DocumentMutationError::Invalid("If-Match must contain the document updated_at revision".into()))?
        .with_timezone(&Utc);
    if expected != document.updated_at {
        return Err(DocumentMutationError::Conflict(
            "This document changed after it was loaded. Refresh the latest revision before retrying".into(),
        ));
    }
    Ok(())
}

async fn validate_mutable(
    tx: &mut Transaction<'_, Postgres>,
    document: &LockedDocumentRow,
) -> Result<(), DocumentMutationError> {
    if document.is_locked || !EDITABLE_STATUSES.contains(&document.status.as_str()) {
        return Err(DocumentMutationError::Immutable(format!("status `{}` does not allow content changes", document.status)));
    }
    if is_phase2_mode(&document.document_mode, &document.metadata) {
        let has_evidence = sqlx::query_scalar::<_, bool>(
            r#"SELECT EXISTS(
                SELECT 1 FROM zatca_zatcadocumentsnapshot s WHERE s.document_id=$1 AND s.is_locked=TRUE
                UNION ALL
                SELECT 1 FROM zatca_zatcadocumentrecord r WHERE r.document_id=$1 AND COALESCE(r.invoice_hash,'')<>''
            )"#,
        )
        .bind(document.id)
        .fetch_one(&mut **tx)
        .await?;
        if has_evidence {
            return Err(DocumentMutationError::Immutable("ZATCA evidence already exists for this document".into()));
        }
    }
    Ok(())
}

async fn validate_document_number_available(
    tx: &mut Transaction<'_, Postgres>,
    business_id: Uuid,
    definition_id: Uuid,
    definition_code: &str,
    number: &str,
    exclude_id: Option<Uuid>,
    phase2: bool,
) -> Result<(), DocumentMutationError> {
    if !phase2 && PHASE1_GENERATE_ONLY_CODES.contains(&definition_code) {
        return Ok(());
    }
    let exists = sqlx::query_scalar::<_, bool>(
        "SELECT EXISTS(SELECT 1 FROM documents_document WHERE business_id=$1 AND definition_id=$2 AND document_number=$3 AND ($4::uuid IS NULL OR id<>$4))",
    )
    .bind(business_id)
    .bind(definition_id)
    .bind(number)
    .bind(exclude_id)
    .fetch_one(&mut **tx)
    .await?;
    if exists { Err(DocumentMutationError::Conflict("document number already exists in this business/document type".into())) } else { Ok(()) }
}

fn default_sequence_prefix(code: &str) -> String {
    match code {
        "vat_invoice" => "INV".into(),
        "credit_note" => "CN".into(),
        "debit_note" => "DN".into(),
        "quotation" => "QUO".into(),
        "proforma_invoice" => "PI".into(),
        "purchase_order" => "PO".into(),
        "delivery_note" => "DLV".into(),
        "receipt_voucher" => "RV".into(),
        "payment_voucher" => "PV".into(),
        "service_agreement" => "SA".into(),
        "universal_document" => "DOC".into(),
        _ => code
            .split(|ch: char| ch == '_' || ch == '-')
            .filter(|part| !part.is_empty())
            .take(4)
            .filter_map(|part| part.chars().next())
            .collect::<String>()
            .to_ascii_uppercase(),
    }
}

async fn allocate_document_number(
    tx: &mut Transaction<'_, Postgres>,
    business_id: Uuid,
    definition_id: Uuid,
) -> Result<String, DocumentMutationError> {
    let mut sequence = sqlx::query_as::<_, SequenceRow>(
        r#"
        SELECT id, prefix, suffix, separator, padding, reset_yearly, current_year, last_number
        FROM documents_documentsequence
        WHERE business_id=$1 AND definition_id=$2 AND is_active=TRUE
        FOR UPDATE
        "#,
    )
    .bind(business_id)
    .bind(definition_id)
    .fetch_optional(&mut **tx)
    .await?;

    // Numbering state is bootstrapped lazily by the authoritative Rust runtime.
    // created lazily and transactionally by the authoritative Rust runtime so a
    // newly signed-up workspace can issue its first document without a Python
    // side effect or a separate bootstrap command.
    if sequence.is_none() {
        let definition_code = sqlx::query_scalar::<_, String>(
            "SELECT code FROM documents_documentdefinition WHERE id=$1 AND is_enabled=TRUE",
        )
        .bind(definition_id)
        .fetch_optional(&mut **tx)
        .await?
        .ok_or_else(|| DocumentMutationError::Invalid("document definition is not enabled".into()))?;
        let prefix = default_sequence_prefix(&definition_code);
        sqlx::query(
            r#"
            INSERT INTO documents_documentsequence
                (id, created_at, updated_at, business_id, definition_id, prefix, suffix,
                 separator, padding, reset_yearly, current_year, last_number, is_active, metadata)
            VALUES ($1, NOW(), NOW(), $2, $3, $4, '', '-', 4, TRUE, NULL, 0, TRUE,
                    '{"runtime_owner":"rust","bootstrap":"lazy"}'::jsonb)
            ON CONFLICT (business_id, definition_id) DO NOTHING
            "#,
        )
        .bind(Uuid::new_v4())
        .bind(business_id)
        .bind(definition_id)
        .bind(prefix)
        .execute(&mut **tx)
        .await?;
        sequence = sqlx::query_as::<_, SequenceRow>(
            r#"
            SELECT id, prefix, suffix, separator, padding, reset_yearly, current_year, last_number
            FROM documents_documentsequence
            WHERE business_id=$1 AND definition_id=$2 AND is_active=TRUE
            FOR UPDATE
            "#,
        )
        .bind(business_id)
        .bind(definition_id)
        .fetch_optional(&mut **tx)
        .await?;
    }
    let mut sequence = sequence.ok_or_else(|| DocumentMutationError::Invalid("unable to create an active document sequence".into()))?;

    let year = sqlx::query_scalar::<_, i32>(
        "SELECT EXTRACT(YEAR FROM (NOW() AT TIME ZONE COALESCE(NULLIF(timezone,''),'Asia/Riyadh')))::int FROM documents_businessaccount WHERE id=$1",
    )
    .bind(business_id)
    .fetch_one(&mut **tx)
    .await?;
    if sequence.reset_yearly && sequence.current_year != Some(year) {
        sequence.current_year = Some(year);
        sequence.last_number = 0;
    }
    sequence.last_number += 1;
    sqlx::query("UPDATE documents_documentsequence SET current_year=$2, last_number=$3, updated_at=NOW() WHERE id=$1")
        .bind(sequence.id)
        .bind(sequence.current_year)
        .bind(sequence.last_number)
        .execute(&mut **tx)
        .await?;

    let width = usize::try_from(sequence.padding.max(1)).unwrap_or(4);
    let number = format!("{:0width$}", sequence.last_number, width=width);
    let mut parts = Vec::new();
    if !sequence.prefix.trim().is_empty() { parts.push(sequence.prefix.trim().to_owned()); }
    if sequence.reset_yearly { parts.push(year.to_string()); }
    parts.push(number);
    if !sequence.suffix.trim().is_empty() { parts.push(sequence.suffix.trim().to_owned()); }
    Ok(parts.join(&sequence.separator))
}

async fn insert_audit(
    tx: &mut Transaction<'_, Postgres>,
    actor_id: i64,
    action: &str,
    document_id: Uuid,
    payload: Value,
) -> Result<(), sqlx::Error> {
    sqlx::query(
        r#"INSERT INTO audits_auditevent
           (id, created_at, updated_at, actor_id, action, target_type, target_id, payload, request_id, ip_address, user_agent)
           VALUES ($1, NOW(), NOW(), $2, $3, 'document', $4, $5, '', NULL, '')"#,
    )
    .bind(Uuid::new_v4())
    .bind(actor_id)
    .bind(action)
    .bind(document_id.to_string())
    .bind(payload)
    .execute(&mut **tx)
    .await?;
    Ok(())
}

async fn insert_status_history(
    tx: &mut Transaction<'_, Postgres>,
    document_id: Uuid,
    actor_id: i64,
    from_status: &str,
    to_status: &str,
    reason: &str,
) -> Result<(), DocumentMutationError> {
    sqlx::query(
        r#"INSERT INTO documents_documentstatushistory
           (id, created_at, updated_at, document_id, from_status, to_status, changed_by_id, reason, metadata)
           VALUES ($1,NOW(),NOW(),$2,$3,$4,$5,$6,$7)"#,
    )
    .bind(Uuid::new_v4())
    .bind(document_id)
    .bind(from_status)
    .bind(to_status)
    .bind(actor_id)
    .bind(reason)
    .bind(json!({"runtime_owner":"rust"}))
    .execute(&mut **tx)
    .await?;
    Ok(())
}

async fn apply_primary_money_effect(
    tx: &mut Transaction<'_, Postgres>,
    business_id: Uuid,
    actor_id: i64,
    document_id: Uuid,
    definition_code: &str,
) -> Result<(), DocumentMutationError> {
    let (entry_type, direction) = match definition_code {
        "receipt_voucher" => ("payment_received", "in"),
        "payment_voucher" => ("payment_sent", "out"),
        _ => return Ok(()),
    };
    let related_document_id = resolve_related_money_document(tx, document_id, definition_code).await?;
    let amount = sqlx::query_scalar::<_, Decimal>("SELECT total_amount FROM documents_document WHERE id=$1 FOR UPDATE")
        .bind(document_id)
        .fetch_one(&mut **tx)
        .await?;
    if amount <= Decimal::ZERO { return Ok(()); }
    let existing = sqlx::query_scalar::<_, Uuid>(
        "SELECT id FROM documents_documentmoneyentry WHERE document_id=$1 AND entry_type=$2 AND metadata->>'source'='rust_document_runtime' AND metadata->'primary_effect'='true'::jsonb ORDER BY created_at DESC LIMIT 1 FOR UPDATE",
    )
    .bind(document_id)
    .bind(entry_type)
    .fetch_optional(&mut **tx)
    .await?;
    if let Some(id) = existing {
        sqlx::query("UPDATE documents_documentmoneyentry SET amount=$2, direction=$3, related_document_id=$4, status='posted', effective_at=NOW(), entry_date=CURRENT_DATE, posted_at=COALESCE(posted_at,NOW()), updated_at=NOW() WHERE id=$1")
            .bind(id).bind(amount).bind(direction).bind(related_document_id).execute(&mut **tx).await?;
    } else {
        let currency = sqlx::query_scalar::<_, String>("SELECT currency FROM documents_document WHERE id=$1")
            .bind(document_id).fetch_one(&mut **tx).await?;
        sqlx::query(
            r#"INSERT INTO documents_documentmoneyentry
               (id, created_at, updated_at, business_id, document_id, related_document_id,
                entry_type, direction, status, amount, currency, entry_date, effective_at,
                reference, payment_method, notes, metadata, posted_at, voided_at, created_by_id)
               VALUES ($1,NOW(),NOW(),$2,$3,$4,$5,$6,'posted',$7,$8,CURRENT_DATE,NOW(),'', '', '', $9,NOW(),NULL,$10)"#,
        )
        .bind(Uuid::new_v4()).bind(business_id).bind(document_id).bind(related_document_id).bind(entry_type).bind(direction)
        .bind(amount).bind(currency).bind(json!({"auto_created":true,"primary_effect":true,"source":"rust_document_runtime"})).bind(actor_id)
        .execute(&mut **tx).await?;
    }
    sync_money_snapshot(tx, business_id, document_id).await?;
    if let Some(related_id) = related_document_id {
        if related_id != document_id {
            sync_money_snapshot(tx, business_id, related_id).await?;
        }
    }
    Ok(())
}

async fn resolve_related_money_document(
    tx: &mut Transaction<'_, Postgres>,
    document_id: Uuid,
    definition_code: &str,
) -> Result<Option<Uuid>, DocumentMutationError> {
    let allowed = match definition_code {
        "receipt_voucher" => &["vat_invoice"][..],
        "payment_voucher" => &["purchase_order", "service_agreement", "proforma_invoice"][..],
        _ => return Ok(None),
    };
    let rows = sqlx::query_as::<_, (Uuid, String)>(
        r#"SELECT CASE WHEN r.from_document_id=$1 THEN r.to_document_id ELSE r.from_document_id END AS related_id,
                  def.code
           FROM documents_documentrelation r
           JOIN documents_document other ON other.id=CASE WHEN r.from_document_id=$1 THEN r.to_document_id ELSE r.from_document_id END
           JOIN documents_documentdefinition def ON def.id=other.definition_id
           WHERE r.from_document_id=$1 OR r.to_document_id=$1
           ORDER BY r.created_at ASC"#,
    )
    .bind(document_id)
    .fetch_all(&mut **tx)
    .await?;
    Ok(rows.into_iter().find_map(|(id, code)| allowed.contains(&code.as_str()).then_some(id)))
}

async fn sync_money_snapshot(
    tx: &mut Transaction<'_, Postgres>,
    business_id: Uuid,
    document_id: Uuid,
) -> Result<(), DocumentMutationError> {
    #[derive(FromRow)]
    struct Totals { paid: Decimal, credited: Decimal, debited: Decimal }
    let totals = sqlx::query_as::<_, Totals>(
        r#"
        SELECT
          COALESCE(SUM(amount) FILTER (WHERE entry_type='payment_received'),0) AS paid,
          COALESCE(SUM(amount) FILTER (WHERE entry_type='credit_applied'),0) AS credited,
          COALESCE(SUM(amount) FILTER (WHERE entry_type='debit_applied'),0) AS debited
        FROM documents_documentmoneyentry
        WHERE business_id=$1 AND status='posted' AND (document_id=$2 OR related_document_id=$2)
        "#,
    )
    .bind(business_id).bind(document_id).fetch_one(&mut **tx).await?;
    sqlx::query(
        "UPDATE documents_document SET paid_amount=$3, credited_amount=$4, debited_amount=$5, outstanding_amount=ROUND((total_amount-$3-$4+$5)::numeric,2), updated_at=NOW() WHERE id=$1 AND business_id=$2",
    )
    .bind(document_id).bind(business_id).bind(totals.paid).bind(totals.credited).bind(totals.debited)
    .execute(&mut **tx).await?;
    Ok(())
}

fn build_metadata(
    raw: Value,
    idempotency_key: &str,
    phase2: bool,
    document_mode: &str,
    workspace_area: Option<&str>,
    phase2_lane: Option<&str>,
    environment: Option<&str>,
    invoice_profile: Option<&str>,
) -> Result<Value, DocumentMutationError> {
    let mut metadata = raw.as_object().cloned().ok_or_else(|| DocumentMutationError::Invalid("metadata must be a JSON object".into()))?;
    metadata.insert("runtime_owner".into(), Value::String("rust".into()));
    if !idempotency_key.is_empty() {
        metadata.insert("_runtime_create_idempotency_key".into(), Value::String(idempotency_key.into()));
    }
    if phase2 {
        metadata.insert("workspace_area".into(), Value::String("phase2".into()));
        metadata.insert("phase2_isolated".into(), Value::Bool(true));
        metadata.insert("document_mode".into(), Value::String(document_mode.into()));
        if let Some(value) = phase2_lane.filter(|v| !v.trim().is_empty()) { metadata.insert("phase2_lane".into(), Value::String(value.trim().to_ascii_lowercase())); }
        if let Some(value) = environment.filter(|v| !v.trim().is_empty()) { metadata.insert("zatca_environment".into(), Value::String(value.trim().to_ascii_lowercase())); }
        if let Some(value) = invoice_profile.filter(|v| !v.trim().is_empty()) { metadata.insert("invoice_profile".into(), Value::String(value.trim().to_ascii_lowercase())); }
    } else if workspace_area.is_some_and(|v| v.trim().eq_ignore_ascii_case("phase1")) {
        metadata.insert("workspace_area".into(), Value::String("phase1".into()));
        metadata.remove("phase2_isolated");
        metadata.remove("phase2_lane");
    }
    Ok(Value::Object(metadata))
}

fn requested_phase2(workspace: &Option<String>, lane: &Option<String>, mode: &Option<String>) -> bool {
    workspace.as_deref().is_some_and(|v| v.trim().eq_ignore_ascii_case("phase2"))
        || lane.as_deref().is_some_and(|v| matches!(v.trim().to_ascii_lowercase().as_str(), "b2b" | "b2c"))
        || mode.as_deref().is_some_and(|v| v.to_ascii_lowercase().starts_with("zatca_phase2_"))
}

fn normalized_document_mode(phase2: bool, requested: Option<&str>, environment: Option<&str>) -> String {
    if !phase2 { return "general".into(); }
    if requested.is_some_and(|value| value.trim() == "zatca_phase2_production")
        || environment.is_some_and(|value| value.trim().eq_ignore_ascii_case("production"))
    {
        "zatca_phase2_production".into()
    } else {
        "zatca_phase2_sandbox".into()
    }
}

fn is_phase2_mode(mode: &str, metadata: &Value) -> bool {
    mode == "zatca_phase2_sandbox" || mode == "zatca_phase2_production"
        || metadata.get("workspace_area").and_then(Value::as_str) == Some("phase2")
        || metadata.get("phase2_isolated").and_then(Value::as_bool) == Some(true)
}

fn validate_dates(issue: Option<NaiveDate>, due: Option<NaiveDate>) -> Result<(), DocumentMutationError> {
    if let (Some(issue), Some(due)) = (issue, due) {
        if due < issue { return Err(DocumentMutationError::Invalid("due_date cannot be earlier than issue_date".into())); }
    }
    Ok(())
}

fn normalize_currency(value: &str) -> Result<String, DocumentMutationError> {
    let value = value.trim().to_ascii_uppercase();
    if value.len() != 3 || !value.chars().all(|c| c.is_ascii_alphabetic()) {
        return Err(DocumentMutationError::Invalid("currency must be a 3-letter code".into()));
    }
    Ok(value)
}

fn ensure_json_object(value: &Value, field: &str) -> Result<(), DocumentMutationError> {
    if value.is_object() { Ok(()) } else { Err(DocumentMutationError::Invalid(format!("{field} must be a JSON object"))) }
}

fn validate_idempotency_key(value: &str) -> Result<(), DocumentMutationError> {
    let value = value.trim();
    if value.is_empty() || value.len() > 160 {
        Err(DocumentMutationError::Invalid("Idempotency-Key is required and must be <=160 characters".into()))
    } else { Ok(()) }
}

fn verification_code(id: Uuid) -> String {
    let raw = id.simple().to_string().to_ascii_uppercase();
    format!("DG-{}-{}-{}-{}", &raw[0..4], &raw[4..8], &raw[8..12], &raw[12..16])
}

fn status_display(status: &str) -> String {
    status.split('_').map(|word| {
        let mut chars = word.chars();
        match chars.next() { Some(first) => first.to_ascii_uppercase().to_string() + chars.as_str(), None => String::new() }
    }).collect::<Vec<_>>().join(" ")
}

fn empty_object() -> Value { Value::Object(Map::new()) }

fn default_currency() -> String { "SAR".into() }
fn default_paper_layout() -> String { "standard".into() }
fn default_letterhead_selection() -> String { "auto".into() }
fn default_verification_footer() -> String { "full".into() }
fn default_paper_size() -> String { "a4".into() }
fn default_paper_orientation() -> String { "portrait".into() }
fn domain_money(value: Decimal) -> Decimal { value.round_dp_with_strategy(2, rust_decimal::RoundingStrategy::MidpointNearestEven) }

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn verification_code_is_stable_shape() {
        let value = verification_code(Uuid::parse_str("00112233-4455-6677-8899-aabbccddeeff").unwrap());
        assert_eq!(value, "DG-0011-2233-4455-6677");
    }

    #[test]
    fn phase2_mode_is_explicit() {
        assert_eq!(normalized_document_mode(true, None, Some("production")), "zatca_phase2_production");
        assert_eq!(normalized_document_mode(false, Some("zatca_phase2_production"), Some("production")), "general");
    }
}
