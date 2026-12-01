use chrono::{DateTime, NaiveDate, Utc};
use rust_decimal::Decimal;
use serde::{Deserialize, Serialize};
use serde_json::{json, Value};
use sqlx::{FromRow, PgPool, Postgres, Transaction};
use thiserror::Error;
use uuid::Uuid;


use crate::{
    allowed_general_workflow_transitions, create_document_authoritative, read_document_api,
    CreateDocumentRequest, DocumentMutationError, DocumentReadError,
};

const EDITABLE_STATUSES: &[&str] = &["draft", "pending_approval", "approved", "rejected"];


#[derive(Debug, Error)]
pub enum DocumentSupportError {
    #[error("invalid document support request: {0}")]
    Invalid(String),
    #[error("document was not found")]
    NotFound,
    #[error("document support operation is blocked: {0}")]
    Immutable(String),
    #[error("document support database operation failed: {0}")]
    Database(#[from] sqlx::Error),
    #[error("document mutation failed: {0}")]
    Mutation(#[from] DocumentMutationError),
    #[error("document readback failed: {0}")]
    Read(#[from] DocumentReadError),
}

impl DocumentSupportError {
    pub fn code(&self) -> &'static str {
        match self {
            Self::Invalid(_) => "document_support_invalid",
            Self::NotFound => "document_not_found",
            Self::Immutable(_) => "document_support_immutable",
            Self::Database(_) => "document_support_database_error",
            Self::Mutation(error) => error.code(),
            Self::Read(_) => "document_support_readback_error",
        }
    }
}

#[derive(Debug, Clone, Serialize, FromRow)]
pub struct AttachmentPolicy {
    pub max_files_per_upload: i16,
    pub max_file_size_mb: i16,
    pub allowed_extensions: String,
    pub compress_images: bool,
    pub image_max_dimension_px: i32,
    pub image_jpeg_quality: i16,
    pub max_archive_members: i32,
    pub max_archive_uncompressed_mb: i16,
}

impl Default for AttachmentPolicy {
    fn default() -> Self {
        Self {
            max_files_per_upload: 3,
            max_file_size_mb: 10,
            allowed_extensions: "pdf,png,jpg,jpeg,docx,xlsx,csv,txt".into(),
            compress_images: false,
            image_max_dimension_px: 1600,
            image_jpeg_quality: 82,
            max_archive_members: 200,
            max_archive_uncompressed_mb: 25,
        }
    }
}

impl AttachmentPolicy {
    pub fn allowed_extension(&self, extension: &str) -> bool {
        let needle = extension.trim().trim_start_matches('.').to_ascii_lowercase();
        self.allowed_extensions
            .split(',')
            .map(|value| value.trim().trim_start_matches('.').to_ascii_lowercase())
            .any(|value| value == needle)
    }

    pub fn as_api(&self) -> Value {
        let allowed_extensions: Vec<String> = self
            .allowed_extensions
            .split(',')
            .map(|value| value.trim().trim_start_matches('.').to_ascii_lowercase())
            .filter(|value| !value.is_empty())
            .collect();
        let accept = allowed_extensions
            .iter()
            .map(|extension| format!(".{extension}"))
            .collect::<Vec<_>>()
            .join(",");
        json!({
            "max_files_per_upload": self.max_files_per_upload,
            "max_file_size_mb": self.max_file_size_mb,
            "max_file_size_bytes": i64::from(self.max_file_size_mb) * 1024 * 1024,
            "allowed_extensions": allowed_extensions,
            "accept": accept,
            "compress_images": self.compress_images,
            "image_max_dimension_px": self.image_max_dimension_px,
            "image_jpeg_quality": self.image_jpeg_quality,
            "max_archive_members": self.max_archive_members,
            "max_archive_uncompressed_mb": self.max_archive_uncompressed_mb,
            "runtime_owner": "rust",
        })
    }
}

#[derive(Debug, Clone, Serialize, FromRow)]
pub struct AttachmentRecord {
    pub id: Uuid,
    pub document_id: Uuid,
    pub file: String,
    pub original_filename: String,
    pub label: String,
    pub mime_type: String,
    pub size_bytes: Option<i64>,
    pub checksum: String,
    pub is_public_verification_visible: bool,
    pub recipient_download_enabled: bool,
    pub created_by_id: i64,
    pub metadata: Value,
    pub created_at: DateTime<Utc>,
    pub updated_at: DateTime<Utc>,
}

impl AttachmentRecord {
    pub fn as_api(&self) -> Value {
        json!({
            "id": self.id,
            "document": self.document_id,
            "file_url": format!("/api/v1/documents/{}/attachments/{}/download/", self.document_id, self.id),
            "original_filename": self.original_filename,
            "label": self.label,
            "mime_type": self.mime_type,
            "size_bytes": self.size_bytes,
            "checksum": self.checksum,
            "is_public_verification_visible": self.is_public_verification_visible,
            "recipient_download_enabled": self.recipient_download_enabled,
            "created_by": self.created_by_id,
            "metadata": self.metadata,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
            "download_url": format!("/api/v1/documents/{}/attachments/{}/download/", self.document_id, self.id),
        })
    }
}

#[derive(Debug, Clone, FromRow)]
pub struct ArtifactStreamRecord {
    pub document_id: Uuid,
    pub document_number: String,
    pub definition_code: String,
    pub definition_name: String,
    pub document_status: String,
    pub document_mode: String,
    pub metadata: Value,
    pub artifact_id: Uuid,
    pub kind: String,
    pub file: String,
    pub checksum: String,
    pub mime_type: String,
    pub size_bytes: Option<i64>,
    pub artifact_metadata: Value,
    pub invoice_profile: Option<String>,
    pub compliance_status: Option<String>,
}

impl ArtifactStreamRecord {
    pub fn safe_filename(&self) -> String {
        // Historical downloads use the artifact's stationery, not today's editable preference.
        let output = self.artifact_metadata.get("output_snapshot")
            .filter(|value| value.is_object())
            .or_else(|| self.artifact_metadata.get("output"));
        let stationery = if output.and_then(|v| v.get("paper_layout")).and_then(Value::as_str) == Some("letterhead") {
            if output.and_then(|v| v.get("letterhead_selection")).and_then(Value::as_str) == Some("blank") { "blank" } else { "letterhead" }
        } else { "" };
        docgen_domain::document_filename(
            &self.definition_code, &self.definition_name, &self.document_number,
            &self.document_id.to_string(), &self.kind.trim().to_ascii_lowercase(), stationery,
        )
    }

    pub fn phase2(&self) -> bool {
        self.document_mode.starts_with("zatca_phase2_")
            || self.metadata.get("workspace_area").and_then(Value::as_str) == Some("phase2")
            || self.metadata.get("phase2_isolated").and_then(Value::as_bool) == Some(true)
    }

    pub fn preview_artifact(&self) -> bool {
        self.artifact_metadata.get("preview_only").and_then(Value::as_bool) == Some(true)
    }

    pub fn preview_allowed(&self) -> bool {
        if self.preview_artifact() { return true; }
        if !self.phase2() { return true; }
        match self.invoice_profile.as_deref() {
            Some("standard") => self.compliance_status.as_deref() == Some("phase2_accepted"),
            Some("simplified") => matches!(self.document_status.as_str(), "issued" | "sent" | "accepted" | "partially_paid" | "paid" | "archived"),
            _ => self.compliance_status.as_deref() == Some("phase2_accepted"),
        }
    }

    pub fn download_allowed(&self) -> bool {
        if self.phase2() { return self.preview_allowed(); }
        // General Documents intentionally support export while still editable (for example
        // Phase 1 VAT invoices and proformas). The artifact is immutable and versioned even
        // when the source document remains editable, so authenticated download is safe.
        true
    }
}

#[derive(Debug, Clone, Serialize, FromRow)]
pub struct RelationRecord {
    pub id: Uuid,
    pub from_document_id: Uuid,
    pub from_document_number: String,
    pub to_document_id: Uuid,
    pub to_document_number: String,
    pub relation_type: String,
    pub notes: String,
    pub metadata: Value,
    pub created_by_id: Option<i64>,
    pub created_at: DateTime<Utc>,
    pub updated_at: DateTime<Utc>,
}

impl RelationRecord {
    pub fn as_api(&self) -> Value {
        json!({
            "id": self.id,
            "from_document": self.from_document_id,
            "from_document_number": self.from_document_number,
            "to_document": self.to_document_id,
            "to_document_number": self.to_document_number,
            "relation_type": self.relation_type,
            "notes": self.notes,
            "metadata": self.metadata,
            "created_by": self.created_by_id,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
        })
    }
}

#[derive(Debug, Clone, Serialize, FromRow)]
pub struct MoneyEntryRecord {
    pub id: Uuid,
    pub business_id: Uuid,
    pub document_id: Uuid,
    pub document_number: String,
    pub related_document_id: Option<Uuid>,
    pub related_document_number: Option<String>,
    pub entry_type: String,
    pub direction: String,
    pub status: String,
    pub amount: Decimal,
    pub currency: String,
    pub entry_date: Option<NaiveDate>,
    pub effective_at: Option<DateTime<Utc>>,
    pub reference: String,
    pub payment_method: String,
    pub notes: String,
    pub metadata: Value,
    pub posted_at: Option<DateTime<Utc>>,
    pub voided_at: Option<DateTime<Utc>>,
    pub created_by_id: Option<i64>,
    pub created_at: DateTime<Utc>,
    pub updated_at: DateTime<Utc>,
}

impl MoneyEntryRecord {
    pub fn as_api(&self) -> Value {
        json!({
            "id": self.id,
            "business": self.business_id,
            "document": self.document_id,
            "document_number": self.document_number,
            "related_document": self.related_document_id,
            "related_document_number": self.related_document_number,
            "entry_type": self.entry_type,
            "entry_type_label": money_entry_label(&self.entry_type),
            "direction": self.direction,
            "direction_label": if self.direction == "in" { "Money In" } else { "Money Out" },
            "status": self.status,
            "status_label": match self.status.as_str() { "posted" => "Posted", "void" => "Void", _ => "Draft" },
            "amount": format_money(self.amount),
            "currency": self.currency,
            "entry_date": self.entry_date,
            "effective_at": self.effective_at,
            "reference": self.reference,
            "payment_method": self.payment_method,
            "notes": self.notes,
            "metadata": self.metadata,
            "posted_at": self.posted_at,
            "voided_at": self.voided_at,
            "created_by": self.created_by_id,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
        })
    }
}

#[derive(Debug, Clone, Default, Deserialize)]
pub struct MoneyEntryFilter {
    pub entry_type: Option<String>,
    pub direction: Option<String>,
    pub status: Option<String>,
    pub document_id: Option<Uuid>,
    pub related_document_id: Option<Uuid>,
    pub date_from: Option<NaiveDate>,
    pub date_to: Option<NaiveDate>,
    pub workspace: Option<String>,
    pub phase2_lane: Option<String>,
    pub limit: Option<i64>,
}

#[derive(Debug, Clone, Deserialize)]
pub struct NewAttachmentRecord {
    pub file: String,
    pub original_filename: String,
    pub label: String,
    pub mime_type: String,
    pub size_bytes: i64,
    pub checksum: String,
    pub is_public_verification_visible: bool,
    pub recipient_download_enabled: bool,
    pub extension: String,
    #[serde(default)]
    pub metadata: Value,
}

#[derive(Debug, Clone, Deserialize)]
pub struct RelatedDraftRequest {
    pub target_document_code: String,
    #[serde(default)]
    pub title: Option<String>,
    #[serde(default)]
    pub issue_date: Option<NaiveDate>,
    #[serde(default)]
    pub due_date: Option<NaiveDate>,
    #[serde(default)]
    pub voucher_date: Option<NaiveDate>,
    #[serde(default)]
    pub note_date: Option<NaiveDate>,
    #[serde(default)]
    pub amount: Option<Decimal>,
    #[serde(default)]
    pub payment_method: Option<String>,
    #[serde(default)]
    pub reason: Option<String>,
    #[serde(default)]
    pub notes: Option<String>,
    #[serde(default)]
    pub input_payload_overrides: Option<Value>,
    #[serde(default)]
    pub metadata_overrides: Option<Value>,
}

#[derive(Debug, Clone, FromRow)]
struct SupportDocumentRow {
    id: Uuid,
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
    buyer_party_id: Option<Uuid>,
    template_version_id: Option<Uuid>,
    input_payload: Value,
    normalized_payload: Value,
    metadata: Value,
    total_amount: Decimal,
    outstanding_amount: Decimal,
    current_artifact_id: Option<Uuid>,
}

pub async fn attachment_policy(pool: &PgPool) -> Result<AttachmentPolicy, DocumentSupportError> {
    let policy = sqlx::query_as::<_, AttachmentPolicy>(
        r#"SELECT max_files_per_upload, max_file_size_mb, allowed_extensions, compress_images,
                  image_max_dimension_px, image_jpeg_quality, max_archive_members, max_archive_uncompressed_mb
           FROM documents_documentuploadpolicy WHERE is_active=TRUE ORDER BY updated_at DESC LIMIT 1"#,
    )
    .fetch_optional(pool)
    .await?;
    Ok(policy.unwrap_or_default())
}

pub async fn list_attachments(
    pool: &PgPool,
    business_id: Uuid,
    document_id: Uuid,
) -> Result<Vec<AttachmentRecord>, DocumentSupportError> {
    ensure_document_exists(pool, business_id, document_id).await?;
    Ok(sqlx::query_as::<_, AttachmentRecord>(
        r#"SELECT a.id, a.document_id, a.file, a.original_filename, a.label, a.mime_type,
                  a.size_bytes::bigint AS size_bytes, a.checksum, a.is_public_verification_visible, a.recipient_download_enabled,
                  a.created_by_id, a.metadata, a.created_at, a.updated_at
           FROM documents_documentattachment a
           JOIN documents_document d ON d.id=a.document_id
           WHERE a.document_id=$1 AND d.business_id=$2
           ORDER BY a.created_at ASC, a.original_filename ASC"#,
    )
    .bind(document_id)
    .bind(business_id)
    .fetch_all(pool)
    .await?)
}

async fn invalidate_attachment_sensitive_artifacts_tx(
    tx: &mut sqlx::Transaction<'_, sqlx::Postgres>,
    business_id: Uuid,
    document_id: Uuid,
) -> Result<(), DocumentSupportError> {
    // Attachment visibility changes alter the recipient-facing verification footer.
    // Clear the selected artifact and mark every mutable persisted PDF stale so
    // delivery/download code cannot accidentally reuse a pre-change PDF.
    sqlx::query(
        "UPDATE documents_document SET current_artifact_id=NULL, updated_at=NOW() WHERE id=$1 AND business_id=$2",
    )
    .bind(document_id)
    .bind(business_id)
    .execute(&mut **tx)
    .await?;

    sqlx::query(
        r#"UPDATE documents_documentartifact
           SET metadata=COALESCE(metadata,'{}'::jsonb) || jsonb_build_object(
                   'recipient_attachment_state_stale', TRUE,
                   'stale_reason', 'recipient_attachment_changed',
                   'stale_authority', 'upgrade115'
               ),
               updated_at=NOW()
           WHERE document_id=$1
             AND kind='pdf'
             AND COALESCE((metadata->>'preview_only')::boolean, FALSE)=FALSE
             AND COALESCE((metadata->>'historical_artifact')::boolean, FALSE)=FALSE"#,
    )
    .bind(document_id)
    .execute(&mut **tx)
    .await?;
    Ok(())
}

pub async fn create_attachment_records(
    pool: &PgPool,
    business_id: Uuid,
    actor_id: i64,
    document_id: Uuid,
    files: &[NewAttachmentRecord],
    idempotency_key: &str,
    request_hash: &str,
) -> Result<bool, DocumentSupportError> {
    if files.is_empty() { return Err(DocumentSupportError::Invalid("at least one attachment is required".into())); }
    let key=idempotency_key.trim();
    if key.len()<8||key.len()>200{return Err(DocumentSupportError::Invalid("Idempotency-Key must be between 8 and 200 characters".into()));}
    let scoped_key=format!("attachment-upload:{business_id}:{document_id}:{key}");
    let mut tx = pool.begin().await?;
    sqlx::query("SELECT pg_advisory_xact_lock(hashtextextended($1,0))").bind(&scoped_key).execute(&mut *tx).await?;
    if let Some(existing_hash)=sqlx::query_scalar::<_,String>("SELECT metadata->>'upload_request_hash' FROM documents_documentattachment WHERE document_id=$1 AND metadata->>'upload_idempotency_key'=$2 ORDER BY created_at LIMIT 1 FOR UPDATE")
        .bind(document_id).bind(&scoped_key).fetch_optional(&mut *tx).await?{
        if existing_hash!=request_hash{return Err(DocumentSupportError::Invalid("Idempotency-Key was already used for different attachment content".into()));}
        tx.commit().await?;return Ok(false);
    }
    ensure_document_mutable_tx(&mut tx, business_id, document_id).await?;
    ensure_phase2_content_mutable_tx(&mut tx, document_id).await?;
    let current_count = sqlx::query_scalar::<_, i64>("SELECT COUNT(*) FROM documents_documentattachment WHERE document_id=$1")
        .bind(document_id).fetch_one(&mut *tx).await?;
    let policy = sqlx::query_as::<_, AttachmentPolicy>(
        r#"SELECT max_files_per_upload, max_file_size_mb, allowed_extensions, compress_images,
                  image_max_dimension_px, image_jpeg_quality, max_archive_members, max_archive_uncompressed_mb
           FROM documents_documentuploadpolicy WHERE is_active=TRUE ORDER BY updated_at DESC LIMIT 1"#,
    ).fetch_optional(&mut *tx).await?.unwrap_or_default();
    if current_count + files.len() as i64 > i64::from(policy.max_files_per_upload) {
        return Err(DocumentSupportError::Invalid(format!("attach up to {} files per document", policy.max_files_per_upload)));
    }
    let mut ids = Vec::with_capacity(files.len());
    for file in files {
        if !policy.allowed_extension(&file.extension) {
            return Err(DocumentSupportError::Invalid(format!("attachment extension .{} is not allowed", file.extension)));
        }
        if file.size_bytes <= 0 || file.size_bytes > i64::from(policy.max_file_size_mb) * 1024 * 1024 {
            return Err(DocumentSupportError::Invalid(format!("attachment exceeds {} MB limit", policy.max_file_size_mb)));
        }
        let id = Uuid::new_v4();
        sqlx::query(
            r#"INSERT INTO documents_documentattachment
               (id, created_at, updated_at, document_id, file, original_filename, label, mime_type,
                size_bytes, checksum, is_public_verification_visible, recipient_download_enabled, created_by_id, metadata)
               VALUES ($1,NOW(),NOW(),$2,$3,$4,$5,$6,$7,$8,$9,$10,$11,$12)"#,
        )
        .bind(id).bind(document_id).bind(&file.file).bind(&file.original_filename).bind(&file.label)
        .bind(&file.mime_type).bind(file.size_bytes).bind(&file.checksum).bind(file.is_public_verification_visible)
        .bind(file.recipient_download_enabled).bind(actor_id).bind(merge_runtime_metadata(&file.metadata, json!({"source":"rust_attachment_upload","security_checked":true,"extension":file.extension,"upload_idempotency_key":scoped_key.clone(),"upload_request_hash":request_hash})))
        .execute(&mut *tx).await?;
        ids.push(id);
    }
    invalidate_attachment_sensitive_artifacts_tx(&mut tx, business_id, document_id).await?;
    insert_support_audit(&mut tx, actor_id, "document.attachments_uploaded", document_id, json!({"attachment_ids": ids, "output_invalidated":true, "runtime_owner":"rust"})).await?;
    tx.commit().await?;
    Ok(true)
}

pub async fn delete_attachment_record(
    pool: &PgPool,
    business_id: Uuid,
    actor_id: i64,
    document_id: Uuid,
    attachment_id: Uuid,
) -> Result<String, DocumentSupportError> {
    let mut tx = pool.begin().await?;
    ensure_document_mutable_tx(&mut tx, business_id, document_id).await?;
    ensure_phase2_content_mutable_tx(&mut tx, document_id).await?;
    let (path, recipient_download_enabled) = sqlx::query_as::<_, (String, bool)>(
        r#"SELECT a.file,a.recipient_download_enabled FROM documents_documentattachment a
           JOIN documents_document d ON d.id=a.document_id
           WHERE a.id=$1 AND a.document_id=$2 AND d.business_id=$3 FOR UPDATE"#,
    )
    .bind(attachment_id).bind(document_id).bind(business_id)
    .fetch_optional(&mut *tx).await?.ok_or(DocumentSupportError::NotFound)?;
    sqlx::query("DELETE FROM documents_documentattachment WHERE id=$1 AND document_id=$2")
        .bind(attachment_id).bind(document_id).execute(&mut *tx).await?;
    invalidate_attachment_sensitive_artifacts_tx(&mut tx, business_id, document_id).await?;
    insert_support_audit(&mut tx, actor_id, "document.attachment_removed", document_id, json!({"attachment_id":attachment_id,"recipient_download_enabled":recipient_download_enabled,"output_invalidated":true,"runtime_owner":"rust"})).await?;
    tx.commit().await?;
    Ok(path)
}

pub async fn set_attachment_recipient_access(
    pool: &PgPool,
    business_id: Uuid,
    actor_id: i64,
    document_id: Uuid,
    attachment_id: Uuid,
    is_public_verification_visible: bool,
    recipient_download_enabled: bool,
) -> Result<(), DocumentSupportError> {
    if recipient_download_enabled && !is_public_verification_visible {
        return Err(DocumentSupportError::Invalid("recipient download requires public verification visibility".into()));
    }
    let mut tx = pool.begin().await?;
    ensure_document_mutable_tx(&mut tx, business_id, document_id).await?;
    ensure_phase2_content_mutable_tx(&mut tx, document_id).await?;
    let current = sqlx::query_as::<_, (bool, bool)>(
        r#"SELECT a.is_public_verification_visible,a.recipient_download_enabled
           FROM documents_documentattachment a
           JOIN documents_document d ON d.id=a.document_id
           WHERE a.id=$1 AND a.document_id=$2 AND d.business_id=$3 FOR UPDATE"#,
    ).bind(attachment_id).bind(document_id).bind(business_id)
     .fetch_optional(&mut *tx).await?.ok_or(DocumentSupportError::NotFound)?;
    if current != (is_public_verification_visible, recipient_download_enabled) {
        sqlx::query(r#"UPDATE documents_documentattachment
                      SET is_public_verification_visible=$3, recipient_download_enabled=$4,
                          metadata=COALESCE(metadata,'{}'::jsonb)||jsonb_build_object('recipient_download_enabled',$4,'recipient_access_authority','upgrade115'),
                          updated_at=NOW()
                      WHERE id=$1 AND document_id=$2"#)
            .bind(attachment_id).bind(document_id).bind(is_public_verification_visible).bind(recipient_download_enabled)
            .execute(&mut *tx).await?;
        invalidate_attachment_sensitive_artifacts_tx(&mut tx, business_id, document_id).await?;
        insert_support_audit(&mut tx, actor_id, "document.attachment_recipient_access_changed", document_id, json!({
            "attachment_id":attachment_id,
            "previous":{"is_public_verification_visible":current.0,"recipient_download_enabled":current.1},
            "current":{"is_public_verification_visible":is_public_verification_visible,"recipient_download_enabled":recipient_download_enabled},
            "output_invalidated":true,"runtime_owner":"rust","authority":"upgrade115"
        })).await?;
    }
    tx.commit().await?;
    Ok(())
}

pub async fn get_attachment_for_stream(
    pool: &PgPool,
    business_id: Uuid,
    document_id: Uuid,
    attachment_id: Uuid,
) -> Result<AttachmentRecord, DocumentSupportError> {
    sqlx::query_as::<_, AttachmentRecord>(
        r#"SELECT a.id, a.document_id, a.file, a.original_filename, a.label, a.mime_type,
                  a.size_bytes::bigint AS size_bytes, a.checksum, a.is_public_verification_visible, a.recipient_download_enabled,
                  a.created_by_id, a.metadata, a.created_at, a.updated_at
           FROM documents_documentattachment a JOIN documents_document d ON d.id=a.document_id
           WHERE a.id=$1 AND a.document_id=$2 AND d.business_id=$3"#,
    )
    .bind(attachment_id).bind(document_id).bind(business_id)
    .fetch_optional(pool).await?.ok_or(DocumentSupportError::NotFound)
}

pub async fn get_public_attachment_for_stream(
    pool: &PgPool,
    verification_code: &str,
    attachment_id: Uuid,
) -> Result<AttachmentRecord, DocumentSupportError> {
    sqlx::query_as::<_, AttachmentRecord>(
        r#"SELECT a.id, a.document_id, a.file, a.original_filename, a.label, a.mime_type,
                  a.size_bytes::bigint AS size_bytes, a.checksum, a.is_public_verification_visible, a.recipient_download_enabled,
                  a.created_by_id, a.metadata, a.created_at, a.updated_at
           FROM documents_documentattachment a
           JOIN documents_document d ON d.id=a.document_id
           WHERE a.id=$1
             AND d.verification_code=$2
             AND a.is_public_verification_visible=TRUE
             AND a.recipient_download_enabled=TRUE"#,
    )
    .bind(attachment_id)
    .bind(verification_code)
    .fetch_optional(pool).await?.ok_or(DocumentSupportError::NotFound)
}

#[derive(Debug, Clone, Serialize, FromRow)]
pub struct DocumentArtifactRecord {
    pub id: Uuid,
    pub document_id: Uuid,
    pub kind: String,
    pub version: i32,
    pub checksum: String,
    pub mime_type: String,
    pub size_bytes: Option<i64>,
    pub metadata: Value,
    pub created_at: DateTime<Utc>,
    pub updated_at: DateTime<Utc>,
}

impl DocumentArtifactRecord {
    pub fn as_api(&self) -> Value {
        json!({
            "id": self.id,
            "document": self.document_id,
            "kind": self.kind,
            "version": self.version,
            "checksum": self.checksum,
            "mime_type": self.mime_type,
            "size_bytes": self.size_bytes,
            "metadata": self.metadata,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
            "preview_url": format!("/api/v1/documents/{}/preview/?artifact_id={}", self.document_id, self.id),
            "download_url": format!("/api/v1/documents/{}/download/?artifact_id={}", self.document_id, self.id),
        })
    }
}

pub async fn list_document_artifacts(
    pool: &PgPool, business_id: Uuid, document_id: Uuid,
) -> Result<Vec<DocumentArtifactRecord>, DocumentSupportError> {
    let exists = sqlx::query_scalar::<_, bool>(
        "SELECT EXISTS(SELECT 1 FROM documents_document WHERE id=$1 AND business_id=$2)"
    ).bind(document_id).bind(business_id).fetch_one(pool).await?;
    if !exists { return Err(DocumentSupportError::NotFound); }
    Ok(sqlx::query_as::<_, DocumentArtifactRecord>(
        r#"SELECT a.id,a.document_id,a.kind,a.version,a.checksum,a.mime_type,a.size_bytes::bigint AS size_bytes,a.metadata,a.created_at,a.updated_at
           FROM documents_documentartifact a
           WHERE a.document_id=$1 AND COALESCE((a.metadata->>'preview_only')::boolean,FALSE)=FALSE
           ORDER BY CASE a.kind WHEN 'pdf' THEN 0 WHEN 'docx' THEN 1 ELSE 2 END, a.version DESC, a.created_at DESC"#
    ).bind(document_id).fetch_all(pool).await?)
}

pub async fn get_artifact_for_stream(
    pool: &PgPool,
    business_id: Uuid,
    document_id: Uuid,
    requested_format: Option<&str>,
) -> Result<ArtifactStreamRecord, DocumentSupportError> {
    let format = requested_format.unwrap_or("pdf").trim().to_ascii_lowercase();
    if !matches!(format.as_str(), "pdf" | "docx") {
        return Err(DocumentSupportError::Invalid("requested format must be pdf or docx".into()));
    }
    let row = sqlx::query_as::<_, ArtifactStreamRecord>(
        r#"SELECT d.id AS document_id, d.document_number, d.status AS document_status, d.document_mode, d.metadata,
                  def.code AS definition_code, def.name AS definition_name,
                  a.id AS artifact_id, a.kind, a.file, a.checksum, a.mime_type, a.size_bytes::bigint AS size_bytes,
                  a.metadata AS artifact_metadata, zr.invoice_profile, zr.compliance_status
           FROM documents_document d
           JOIN documents_documentdefinition def ON def.id=d.definition_id
           JOIN LATERAL (
               SELECT artifact.* FROM documents_documentartifact artifact
               WHERE artifact.document_id=d.id AND artifact.kind=$3
                 AND COALESCE((artifact.metadata->>'preview_only')::boolean, FALSE)=FALSE
                 AND ($3 <> 'pdf' OR COALESCE((artifact.metadata->>'recipient_attachment_state_stale')::boolean, FALSE)=FALSE)
               ORDER BY artifact.version DESC, artifact.created_at DESC
               LIMIT 1
           ) a ON TRUE
           LEFT JOIN zatca_zatcadocumentrecord zr ON zr.document_id=d.id
           WHERE d.id=$1 AND d.business_id=$2"#,
    )
    .bind(document_id).bind(business_id).bind(format)
    .fetch_optional(pool).await?.ok_or(DocumentSupportError::NotFound)?;
    if row.phase2() && !row.preview_artifact() {
        let (_,proof)=docgen_zatca_evidence::load(pool,business_id,document_id).await.map_err(|e|DocumentSupportError::Immutable(e.to_string()))?;
        docgen_zatca_evidence::verify_artifact(&row.artifact_metadata,&proof).map_err(|e|DocumentSupportError::Immutable(e.to_string()))?;
    }
    Ok(row)
}

pub async fn get_artifact_by_id_for_stream(
    pool: &PgPool,
    business_id: Uuid,
    document_id: Uuid,
    artifact_id: Uuid,
) -> Result<ArtifactStreamRecord, DocumentSupportError> {
    let row = sqlx::query_as::<_, ArtifactStreamRecord>(
        r#"SELECT d.id AS document_id, d.document_number, d.status AS document_status, d.document_mode, d.metadata,
                  def.code AS definition_code, def.name AS definition_name,
                  a.id AS artifact_id, a.kind, a.file, a.checksum, a.mime_type, a.size_bytes::bigint AS size_bytes,
                  a.metadata AS artifact_metadata, zr.invoice_profile, zr.compliance_status
           FROM documents_document d
           JOIN documents_documentdefinition def ON def.id=d.definition_id
           JOIN documents_documentartifact a ON a.document_id=d.id
           LEFT JOIN zatca_zatcadocumentrecord zr ON zr.document_id=d.id
           WHERE d.id=$1 AND d.business_id=$2 AND a.id=$3"#,
    )
    .bind(document_id).bind(business_id).bind(artifact_id)
    .fetch_optional(pool).await?.ok_or(DocumentSupportError::NotFound)?;
    if row.phase2() && !row.preview_artifact() {
        let (_,proof)=docgen_zatca_evidence::load(pool,business_id,document_id).await.map_err(|e|DocumentSupportError::Immutable(e.to_string()))?;
        docgen_zatca_evidence::verify_artifact(&row.artifact_metadata,&proof).map_err(|e|DocumentSupportError::Immutable(e.to_string()))?;
    }
    Ok(row)
}

pub async fn list_relations(
    pool: &PgPool,
    business_id: Uuid,
    document_id: Uuid,
    relation_type: Option<&str>,
) -> Result<Vec<RelationRecord>, DocumentSupportError> {
    ensure_document_exists(pool, business_id, document_id).await?;
    let relation_type = relation_type.map(str::trim).filter(|value| !value.is_empty());
    Ok(sqlx::query_as::<_, RelationRecord>(
        r#"SELECT r.id, r.from_document_id, f.document_number AS from_document_number,
                  r.to_document_id, t.document_number AS to_document_number,
                  r.relation_type, r.notes, r.metadata, r.created_by_id, r.created_at, r.updated_at
           FROM documents_documentrelation r
           JOIN documents_document f ON f.id=r.from_document_id
           JOIN documents_document t ON t.id=r.to_document_id
           WHERE (r.from_document_id=$1 OR r.to_document_id=$1)
             AND f.business_id=$2 AND t.business_id=$2
             AND ($3::text IS NULL OR r.relation_type=$3)
           ORDER BY r.created_at DESC"#,
    )
    .bind(document_id).bind(business_id).bind(relation_type)
    .fetch_all(pool).await?)
}

pub async fn list_money_entries(
    pool: &PgPool,
    business_id: Uuid,
    filter: &MoneyEntryFilter,
) -> Result<Vec<MoneyEntryRecord>, DocumentSupportError> {
    let workspace = filter.workspace.as_deref().unwrap_or("phase1").trim().to_ascii_lowercase();
    let phase2 = workspace == "phase2" || filter.phase2_lane.as_deref().is_some_and(|value| !value.trim().is_empty());
    let limit = filter.limit.unwrap_or(500).clamp(1, 2000);
    Ok(sqlx::query_as::<_, MoneyEntryRecord>(
        r#"SELECT e.id, e.business_id, e.document_id, d.document_number,
                  e.related_document_id, rd.document_number AS related_document_number,
                  e.entry_type, e.direction, e.status, e.amount, e.currency, e.entry_date, e.effective_at,
                  e.reference, e.payment_method, e.notes, e.metadata, e.posted_at, e.voided_at,
                  e.created_by_id, e.created_at, e.updated_at
           FROM documents_documentmoneyentry e
           JOIN documents_document d ON d.id=e.document_id
           LEFT JOIN documents_document rd ON rd.id=e.related_document_id
           WHERE e.business_id=$1
             AND (($2::bool = TRUE AND (d.document_mode LIKE 'zatca_phase2_%' OR d.metadata->>'workspace_area'='phase2' OR LOWER(COALESCE(d.metadata->>'phase2_isolated','')) IN ('true','1','yes','on')))
               OR ($2::bool = FALSE AND NOT (d.document_mode LIKE 'zatca_phase2_%' OR d.metadata->>'workspace_area'='phase2' OR LOWER(COALESCE(d.metadata->>'phase2_isolated','')) IN ('true','1','yes','on'))))
             AND ($3::text IS NULL OR e.entry_type=$3)
             AND ($4::text IS NULL OR e.direction=$4)
             AND ($5::text IS NULL OR e.status=$5)
             AND ($6::uuid IS NULL OR e.document_id=$6)
             AND ($7::uuid IS NULL OR e.related_document_id=$7)
             AND ($8::date IS NULL OR e.entry_date >= $8)
             AND ($9::date IS NULL OR e.entry_date <= $9)
           ORDER BY e.effective_at DESC NULLS LAST, e.created_at DESC
           LIMIT $10"#,
    )
    .bind(business_id).bind(phase2)
    .bind(filter.entry_type.as_deref().map(str::trim).filter(|v| !v.is_empty()))
    .bind(filter.direction.as_deref().map(str::trim).filter(|v| !v.is_empty()))
    .bind(filter.status.as_deref().map(str::trim).filter(|v| !v.is_empty()))
    .bind(filter.document_id).bind(filter.related_document_id).bind(filter.date_from).bind(filter.date_to).bind(limit)
    .fetch_all(pool).await?)
}

pub async fn document_money_summary(
    pool: &PgPool,
    business_id: Uuid,
    document_id: Uuid,
) -> Result<Value, DocumentSupportError> {
    #[derive(FromRow)]
    struct Row {
        total_amount: Decimal,
        paid_amount: Decimal,
        credited_amount: Decimal,
        debited_amount: Decimal,
        outstanding_amount: Decimal,
        currency: String,
        money_entry_count: i64,
        posted_money_entry_count: i64,
    }
    let row = sqlx::query_as::<_, Row>(
        r#"SELECT d.total_amount, d.paid_amount, d.credited_amount, d.debited_amount, d.outstanding_amount, d.currency,
                  COUNT(e.id) AS money_entry_count,
                  COUNT(e.id) FILTER (WHERE e.status='posted') AS posted_money_entry_count
           FROM documents_document d
           LEFT JOIN documents_documentmoneyentry e ON e.business_id=d.business_id AND (e.document_id=d.id OR e.related_document_id=d.id)
           WHERE d.id=$1 AND d.business_id=$2
           GROUP BY d.id"#,
    ).bind(document_id).bind(business_id).fetch_optional(pool).await?.ok_or(DocumentSupportError::NotFound)?;
    Ok(json!({
        "document_id": document_id,
        "currency": row.currency,
        "total_amount": format_money(row.total_amount),
        "paid_amount": format_money(row.paid_amount),
        "credited_amount": format_money(row.credited_amount),
        "debited_amount": format_money(row.debited_amount),
        "outstanding_amount": format_money(row.outstanding_amount),
        "money_entry_count": row.money_entry_count,
        "posted_money_entry_count": row.posted_money_entry_count,
        "runtime_owner": "rust",
    }))
}

pub async fn business_document_overview(
    pool: &PgPool,
    business_id: Uuid,
    workspace: Option<&str>,
    phase2_lane: Option<&str>,
) -> Result<Value, DocumentSupportError> {
    let phase2 = workspace.is_some_and(|value| value.trim().eq_ignore_ascii_case("phase2"))
        || phase2_lane.is_some_and(|value| !value.trim().is_empty());

    #[derive(FromRow)]
    struct Overview {
        document_count: i64,
        edited_today: i64,
        pdfs_generated_this_month: i64,
        needs_attention: i64,
        editable_count: i64,
        issued_count: i64,
        archived_count: i64,
    }

    let row = sqlx::query_as::<_, Overview>(
        r#"WITH scoped_docs AS (
               SELECT d.id, d.status, d.metadata, d.updated_at
               FROM documents_document d
               WHERE d.business_id=$1 AND
               (($2::bool=TRUE AND (
                    d.document_mode LIKE 'zatca_phase2_%'
                    OR d.metadata->>'workspace_area'='phase2'
                    OR LOWER(COALESCE(d.metadata->>'phase2_isolated','')) IN ('true','1','yes','on')
                )) OR ($2::bool=FALSE AND NOT (
                    d.document_mode LIKE 'zatca_phase2_%'
                    OR d.metadata->>'workspace_area'='phase2'
                    OR LOWER(COALESCE(d.metadata->>'phase2_isolated','')) IN ('true','1','yes','on')
                )))
           )
           SELECT
             (SELECT COUNT(*) FROM scoped_docs) AS document_count,
             (SELECT COUNT(*) FROM scoped_docs
                WHERE timezone('Asia/Riyadh', updated_at)::date = timezone('Asia/Riyadh', NOW())::date
             ) AS edited_today,
             (SELECT COUNT(*) FROM scoped_docs
                WHERE LOWER(status) IN ('rejected','needs_attention','needs_review','failed','error')
                   OR LOWER(COALESCE(metadata->>'needs_attention','')) IN ('true','1','yes','on')
             ) AS needs_attention,
             (SELECT COUNT(*) FROM scoped_docs
                WHERE LOWER(status) IN ('draft','pending_approval','approved')
             ) AS editable_count,
             (SELECT COUNT(*) FROM scoped_docs
                WHERE LOWER(status) IN ('issued','sent','accepted','partially_fulfilled','fulfilled','partially_paid','paid','applied')
             ) AS issued_count,
             (SELECT COUNT(*) FROM scoped_docs WHERE LOWER(status)='archived') AS archived_count,
             (SELECT COUNT(*)
                FROM documents_documentartifact artifact
                JOIN scoped_docs d ON d.id=artifact.document_id
               WHERE LOWER(artifact.kind)='pdf'
                 AND date_trunc('month', timezone('Asia/Riyadh', artifact.created_at)) =
                     date_trunc('month', timezone('Asia/Riyadh', NOW()))
             ) AS pdfs_generated_this_month"#,
    )
    .bind(business_id)
    .bind(phase2)
    .fetch_one(pool)
    .await?;

    Ok(json!({
        "business_id": business_id,
        "workspace": if phase2 { "phase2" } else { "general" },
        "document_count": row.document_count,
        "edited_today": row.edited_today,
        "pdfs_generated_this_month": row.pdfs_generated_this_month,
        "needs_attention": row.needs_attention,
        "editable_count": row.editable_count,
        "issued_count": row.issued_count,
        "archived_count": row.archived_count,
        "runtime_owner": "rust",
    }))
}


#[derive(Debug, Clone, Serialize, FromRow)]
struct GeneralReportRow {
    id: Uuid,
    document_number: String,
    definition_code: String,
    definition_name: String,
    party_name: Option<String>,
    report_date: NaiveDate,
    currency: String,
    taxable_amount: Decimal,
    tax_amount: Decimal,
    total_amount: Decimal,
    status: String,
    created_at: DateTime<Utc>,
}

#[derive(Debug, Clone, FromRow)]
struct GeneralReportSummary {
    document_count: i64,
    vat_document_count: i64,
    currency_count: i64,
    single_currency: Option<String>,
    document_value: Option<Decimal>,
    vat_shown: Option<Decimal>,
}

pub async fn general_document_report(
    pool: &PgPool,
    business_id: Uuid,
    date_from: Option<NaiveDate>,
    date_to: Option<NaiveDate>,
    definition_code: Option<&str>,
    search: Option<&str>,
    limit: i64,
    offset: i64,
) -> Result<Value, DocumentSupportError> {
    if date_from.as_ref().zip(date_to.as_ref()).is_some_and(|(start, end)| start > end) {
        return Err(DocumentSupportError::Invalid("date_from must not be later than date_to".into()));
    }
    let definition_code = definition_code.map(str::trim).filter(|value| !value.is_empty());
    let search = search.map(str::trim).filter(|value| !value.is_empty());
    let page_size = limit.clamp(1, 200);
    let page_offset = offset.max(0);

    let summary = sqlx::query_as::<_, GeneralReportSummary>(
        r#"WITH scoped AS (
             SELECT d.currency, d.total_amount, d.tax_amount
             FROM documents_document d
             JOIN documents_documentdefinition def ON def.id=d.definition_id
             LEFT JOIN parties_businessparty seller ON seller.id=d.seller_party_id
             LEFT JOIN parties_businessparty buyer ON buyer.id=d.buyer_party_id
             WHERE d.business_id=$1
               AND d.document_mode='general'
               AND NOT (d.document_mode LIKE 'zatca_phase2_%' OR d.metadata->>'workspace_area'='phase2' OR LOWER(COALESCE(d.metadata->>'phase2_isolated','')) IN ('true','1','yes','on'))
               AND ($2::date IS NULL OR COALESCE(d.issue_date, timezone('Asia/Riyadh', d.created_at)::date) >= $2)
               AND ($3::date IS NULL OR COALESCE(d.issue_date, timezone('Asia/Riyadh', d.created_at)::date) <= $3)
               AND ($4::text IS NULL OR def.code=$4)
               AND ($5::text IS NULL OR d.document_number ILIKE '%'||$5||'%' OR d.title ILIKE '%'||$5||'%' OR def.name ILIKE '%'||$5||'%' OR COALESCE(buyer.name,'') ILIKE '%'||$5||'%' OR COALESCE(seller.name,'') ILIKE '%'||$5||'%')
           )
           SELECT COUNT(*)::bigint AS document_count,
                  COUNT(*) FILTER (WHERE tax_amount<>0)::bigint AS vat_document_count,
                  COUNT(DISTINCT currency)::bigint AS currency_count,
                  CASE WHEN COUNT(DISTINCT currency)=1 THEN MAX(currency) ELSE NULL END AS single_currency,
                  CASE WHEN COUNT(DISTINCT currency)=1 THEN COALESCE(SUM(total_amount),0) ELSE NULL END AS document_value,
                  CASE WHEN COUNT(DISTINCT currency)=1 THEN COALESCE(SUM(tax_amount),0) ELSE NULL END AS vat_shown
           FROM scoped"#,
    )
    .bind(business_id)
    .bind(date_from)
    .bind(date_to)
    .bind(definition_code)
    .bind(search)
    .fetch_one(pool)
    .await?;

    let mut rows = sqlx::query_as::<_, GeneralReportRow>(
        r#"SELECT d.id,d.document_number,def.code AS definition_code,def.name AS definition_name,
                  COALESCE(buyer.name,seller.name) AS party_name,
                  COALESCE(d.issue_date, timezone('Asia/Riyadh', d.created_at)::date) AS report_date,
                  d.currency,(d.subtotal_amount-d.discount_amount) AS taxable_amount,d.tax_amount,d.total_amount,d.status,d.created_at
           FROM documents_document d
           JOIN documents_documentdefinition def ON def.id=d.definition_id
           LEFT JOIN parties_businessparty seller ON seller.id=d.seller_party_id
           LEFT JOIN parties_businessparty buyer ON buyer.id=d.buyer_party_id
           WHERE d.business_id=$1
             AND d.document_mode='general'
             AND NOT (d.document_mode LIKE 'zatca_phase2_%' OR d.metadata->>'workspace_area'='phase2' OR LOWER(COALESCE(d.metadata->>'phase2_isolated','')) IN ('true','1','yes','on'))
             AND ($2::date IS NULL OR COALESCE(d.issue_date, timezone('Asia/Riyadh', d.created_at)::date) >= $2)
             AND ($3::date IS NULL OR COALESCE(d.issue_date, timezone('Asia/Riyadh', d.created_at)::date) <= $3)
             AND ($4::text IS NULL OR def.code=$4)
             AND ($5::text IS NULL OR d.document_number ILIKE '%'||$5||'%' OR d.title ILIKE '%'||$5||'%' OR def.name ILIKE '%'||$5||'%' OR COALESCE(buyer.name,'') ILIKE '%'||$5||'%' OR COALESCE(seller.name,'') ILIKE '%'||$5||'%')
           ORDER BY report_date DESC,d.created_at DESC,d.id DESC
           LIMIT $6 OFFSET $7"#,
    )
    .bind(business_id)
    .bind(date_from)
    .bind(date_to)
    .bind(definition_code)
    .bind(search)
    .bind(page_size + 1)
    .bind(page_offset)
    .fetch_all(pool)
    .await?;
    let has_more = rows.len() as i64 > page_size;
    if has_more { rows.truncate(page_size as usize); }
    let results = rows.into_iter().map(|row| json!({
        "id": row.id,
        "document_number": row.document_number,
        "definition_code": row.definition_code,
        "definition_name": row.definition_name,
        "party_name": row.party_name,
        "date": row.report_date,
        "currency": row.currency,
        "taxable_amount": format_money(row.taxable_amount),
        "tax_amount": format_money(row.tax_amount),
        "total_amount": format_money(row.total_amount),
        "status": row.status,
    })).collect::<Vec<_>>();
    Ok(json!({
        "summary": {
            "documents": summary.document_count,
            "vat_documents": summary.vat_document_count,
            "currency_count": summary.currency_count,
            "currency": summary.single_currency,
            "document_value": summary.document_value.map(format_money),
            "vat_shown": summary.vat_shown.map(format_money),
        },
        "results": results,
        "offset": page_offset,
        "page_size": page_size,
        "has_more": has_more,
        "runtime_owner": "rust",
        "accounting_effect": "none",
    }))
}

#[derive(Debug, Clone, Serialize, FromRow)]
struct GeneralAuditRow {
    id: Uuid,
    action: String,
    target_type: String,
    target_id: String,
    target: String,
    payload: Value,
    request_id: String,
    actor: String,
    created_at: DateTime<Utc>,
    source: String,
}

pub async fn general_document_audit(
    pool: &PgPool,
    business_id: Uuid,
    search: Option<&str>,
    source: Option<&str>,
    limit: i64,
    offset: i64,
) -> Result<Value, DocumentSupportError> {
    let search = search.map(str::trim).filter(|value| !value.is_empty());
    let source = source.map(str::trim).filter(|value| !value.is_empty());
    let page_size = limit.clamp(1, 200);
    let page_offset = offset.max(0);
    let mut rows = sqlx::query_as::<_, GeneralAuditRow>(
        r#"WITH scoped AS (
             SELECT a.id,a.action,a.target_type,a.target_id,a.payload,a.request_id,a.created_at,
                    COALESCE(NULLIF(u.username,''),NULLIF(u.email,''),'System') AS actor,
                    COALESCE(NULLIF(d.document_number,''),NULLIF(a.payload->>'document_number',''),a.target_id) AS target,
                    CASE
                      WHEN a.action LIKE 'documents.customer_delivery.%' OR a.action LIKE 'document.customer_delivery.%' THEN 'Delivery'
                      WHEN a.action LIKE 'document.attachment%' THEN 'Attachments'
                      WHEN a.action LIKE 'document.generation%' OR a.action LIKE 'document.artifact%' THEN 'Generation'
                      ELSE 'Documents'
                    END AS source
             FROM audits_auditevent a
             LEFT JOIN accounts_user u ON u.id=a.actor_id
             LEFT JOIN documents_document d ON d.business_id=$1
                  AND NOT (d.document_mode LIKE 'zatca_phase2_%' OR d.metadata->>'workspace_area'='phase2' OR LOWER(COALESCE(d.metadata->>'phase2_isolated','')) IN ('true','1','yes','on'))
                  AND (d.id::text=a.target_id
                       OR d.id::text=COALESCE(a.payload->>'document_id','')
                       OR d.id::text=COALESCE(a.payload->>'source_document_id',''))
             WHERE (d.id IS NOT NULL OR (a.target_type='document' AND a.payload->>'business_id'=$1::text))
               AND (a.action LIKE 'document.%' OR a.action LIKE 'documents.%')
               AND a.action NOT LIKE 'zatca.%'
           )
           SELECT id,action,target_type,target_id,target,payload,request_id,actor,created_at,source
           FROM scoped
           WHERE ($2::text IS NULL OR actor ILIKE '%'||$2||'%' OR action ILIKE '%'||$2||'%' OR target ILIKE '%'||$2||'%' OR target_type ILIKE '%'||$2||'%')
             AND ($3::text IS NULL OR source=$3)
           ORDER BY created_at DESC,id DESC
           LIMIT $4 OFFSET $5"#,
    )
    .bind(business_id)
    .bind(search)
    .bind(source)
    .bind(page_size + 1)
    .bind(page_offset)
    .fetch_all(pool)
    .await?;
    let has_more = rows.len() as i64 > page_size;
    if has_more { rows.truncate(page_size as usize); }
    Ok(json!({
        "events": rows,
        "offset": page_offset,
        "page_size": page_size,
        "has_more": has_more,
        "runtime_owner": "rust",
        "read_only": true,
    }))
}

pub async fn business_money_summary(
    pool: &PgPool,
    business_id: Uuid,
    workspace: Option<&str>,
    phase2_lane: Option<&str>,
) -> Result<Value, DocumentSupportError> {
    let phase2 = workspace.is_some_and(|value| value.trim().eq_ignore_ascii_case("phase2"))
        || phase2_lane.is_some_and(|value| !value.trim().is_empty());
    #[derive(FromRow)]
    struct Summary {
        document_count: i64,
        money_entry_count: i64,
        receivable_total: Decimal,
        payable_total: Decimal,
        received_total: Decimal,
        sent_total: Decimal,
        refund_paid_total: Decimal,
        credit_total: Decimal,
        debit_total: Decimal,
        adjustment_total: Decimal,
        write_off_total: Decimal,
        total_outstanding: Decimal,
        overdue_outstanding: Decimal,
        currency: String,
    }
    let row = sqlx::query_as::<_, Summary>(
        r#"WITH scoped_docs AS (
               SELECT * FROM documents_document d WHERE d.business_id=$1 AND
               (($2::bool=TRUE AND (d.document_mode LIKE 'zatca_phase2_%' OR d.metadata->>'workspace_area'='phase2' OR LOWER(COALESCE(d.metadata->>'phase2_isolated','')) IN ('true','1','yes','on')))
                OR ($2::bool=FALSE AND NOT (d.document_mode LIKE 'zatca_phase2_%' OR d.metadata->>'workspace_area'='phase2' OR LOWER(COALESCE(d.metadata->>'phase2_isolated','')) IN ('true','1','yes','on'))))
           ), entries AS (
               SELECT e.* FROM documents_documentmoneyentry e JOIN scoped_docs d ON d.id=e.document_id WHERE e.status='posted'
           )
           SELECT
             (SELECT COUNT(*) FROM scoped_docs) AS document_count,
             (SELECT COUNT(*) FROM entries) AS money_entry_count,
             COALESCE((SELECT SUM(amount) FROM entries WHERE entry_type='receivable_created'),0) AS receivable_total,
             COALESCE((SELECT SUM(amount) FROM entries WHERE entry_type='payable_created'),0) AS payable_total,
             COALESCE((SELECT SUM(amount) FROM entries WHERE entry_type='payment_received'),0) AS received_total,
             COALESCE((SELECT SUM(amount) FROM entries WHERE entry_type='payment_sent'),0) AS sent_total,
             COALESCE((SELECT SUM(amount) FROM entries WHERE entry_type='refund_paid'),0) AS refund_paid_total,
             COALESCE((SELECT SUM(amount) FROM entries WHERE entry_type='credit_applied'),0) AS credit_total,
             COALESCE((SELECT SUM(amount) FROM entries WHERE entry_type='debit_applied'),0) AS debit_total,
             COALESCE((SELECT SUM(amount) FROM entries WHERE entry_type='adjustment'),0) AS adjustment_total,
             COALESCE((SELECT SUM(amount) FROM entries WHERE entry_type='write_off'),0) AS write_off_total,
             COALESCE((SELECT SUM(outstanding_amount) FROM scoped_docs WHERE outstanding_amount > 0),0) AS total_outstanding,
             COALESCE((SELECT SUM(outstanding_amount) FROM scoped_docs WHERE outstanding_amount > 0 AND due_date < CURRENT_DATE),0) AS overdue_outstanding,
             COALESCE((SELECT currency FROM scoped_docs ORDER BY created_at DESC LIMIT 1), 'SAR') AS currency"#,
    ).bind(business_id).bind(phase2).fetch_one(pool).await?;
    let net_receivable = row.receivable_total - row.received_total - row.credit_total + row.debit_total - row.write_off_total;
    let net_payable = row.payable_total - row.sent_total - row.refund_paid_total;
    Ok(json!({
        "business_id": business_id,
        "currency": row.currency,
        "document_count": row.document_count,
        "documents_count": row.document_count,
        "money_entry_count": row.money_entry_count,
        "entry_count": row.money_entry_count,
        "receivable_total": format_money(row.receivable_total),
        "receivables_created": format_money(row.receivable_total),
        "receivables_created_total": format_money(row.receivable_total),
        "payable_total": format_money(row.payable_total),
        "payables_created": format_money(row.payable_total),
        "payables_created_total": format_money(row.payable_total),
        "received_total": format_money(row.received_total),
        "payments_received": format_money(row.received_total),
        "payments_received_total": format_money(row.received_total),
        "cash_in_total": format_money(row.received_total),
        "sent_total": format_money(row.sent_total),
        "payments_sent": format_money(row.sent_total),
        "payments_sent_total": format_money(row.sent_total),
        "cash_out_total": format_money(row.sent_total),
        "refund_paid_total": format_money(row.refund_paid_total),
        "refunds_paid": format_money(row.refund_paid_total),
        "refunds_paid_total": format_money(row.refund_paid_total),
        "credit_total": format_money(row.credit_total),
        "credited_total": format_money(row.credit_total),
        "credits_applied": format_money(row.credit_total),
        "credits_applied_total": format_money(row.credit_total),
        "debit_total": format_money(row.debit_total),
        "debited_total": format_money(row.debit_total),
        "debits_applied": format_money(row.debit_total),
        "debits_applied_total": format_money(row.debit_total),
        "adjustment_total": format_money(row.adjustment_total),
        "adjustments_total": format_money(row.adjustment_total),
        "write_off_total": format_money(row.write_off_total),
        "writeoffs_total": format_money(row.write_off_total),
        "net_receivable": format_money(net_receivable),
        "net_receivables": format_money(net_receivable),
        "net_payable": format_money(net_payable),
        "net_payables": format_money(net_payable),
        "total_outstanding": format_money(row.total_outstanding),
        "outstanding_receivables": format_money(row.total_outstanding),
        "overdue_outstanding": format_money(row.overdue_outstanding),
        "overdue_receivables": format_money(row.overdue_outstanding),
        "runtime_owner": "rust",
    }))
}

pub async fn related_actions(
    pool: &PgPool,
    business_id: Uuid,
    document_id: Uuid,
) -> Result<Value, DocumentSupportError> {
    let source = load_support_document(pool, business_id, document_id).await?;
    let targets = target_actions(&source.definition_code);
    let mut actions = Vec::new();
    for (target_code, action_key, label, relation_type) in targets.into_iter().filter(|row| super::PHASE2_SUPPORTED_CODES.contains(&row.0)) {
        let target = sqlx::query_as::<_, (Uuid, String)>(
            "SELECT id, name FROM documents_documentdefinition WHERE code=$1 AND is_enabled=TRUE LIMIT 1",
        ).bind(target_code).fetch_optional(pool).await?;
        let status_ready = source_status_allows(&source, target_code);
        actions.push(json!({
            "action_key": action_key,
            "label": label,
            "source_document_code": source.definition_code,
            "target_document_code": target_code,
            "target_document_name": target.as_ref().map(|row| row.1.clone()).unwrap_or_else(|| title_case(target_code)),
            "target_definition_id": target.as_ref().map(|row| row.0.to_string()).unwrap_or_default(),
            "create_mode": "create_draft",
            "available": target.is_some() && status_ready,
            "blocked_reason": if target.is_none() {
                format!("Document definition '{target_code}' is not enabled.")
            } else if !status_ready {
                conversion_blocked_reason(&source, target_code)
            } else {
                String::new()
            },
            "primary_relation_type": relation_type,
            "headline": label,
            "description": related_description(target_code),
            "lifecycle_group": related_group(target_code),
            "button_tone": if matches!(target_code,"credit_note"|"debit_note") { "warning" } else { "secondary" },
            "opens_builder": !matches!(target_code,"receipt_voucher"|"payment_voucher"|"credit_note"|"debit_note"),
            "creates_directly": matches!(target_code,"receipt_voucher"|"payment_voucher"|"credit_note"|"debit_note"),
            "required_source_statuses": required_source_statuses(&source.definition_code, target_code),
            "source_requirement": conversion_requirement(&source.definition_code, target_code),
            "current_source_status": source.status,
            "status_ready": status_ready,
            "prefill_supported": true,
            "create_supported": true,
        }));
    }
    Ok(json!({
        "document": {"id":source.id,"document_number":source.document_number,"definition_code":source.definition_code,"definition_name":source.definition_name,"status":source.status},
        "actions": actions,
        "runtime_owner":"rust",
    }))
}

pub async fn related_prefill(
    pool: &PgPool,
    business_id: Uuid,
    document_id: Uuid,
    target_document_code: &str,
) -> Result<Value, DocumentSupportError> {
    let source = load_support_document(pool, business_id, document_id).await?;
    let target_code = target_document_code.trim().to_ascii_lowercase();
    if !target_actions(&source.definition_code).iter().any(|row| row.0 == target_code.as_str()) {
        return Err(DocumentSupportError::Invalid(format!("no related-document action is configured from '{}' to '{}'", source.definition_code, target_code)));
    }
    if !source_status_allows(&source, &target_code) {
        return Err(DocumentSupportError::Invalid(conversion_blocked_reason(&source, &target_code)));
    }
    let target = sqlx::query_as::<_, (Uuid, String)>("SELECT id, name FROM documents_documentdefinition WHERE code=$1 AND is_enabled=TRUE LIMIT 1")
        .bind(&target_code).fetch_optional(pool).await?.ok_or_else(|| DocumentSupportError::Invalid(format!("document definition '{target_code}' is not enabled")))?;
    let relation_type = target_actions(&source.definition_code).iter().find(|row| row.0 == target_code.as_str()).map(|row| row.3).unwrap_or("derived_from");
    let draft = build_related_draft_payload(&source, &target_code, None)?;
    Ok(json!({
        "source_document": {"id":source.id,"document_number":source.document_number,"document_code":source.definition_code,"document_name":source.definition_name,"status":source.status},
        "target_document": {"definition_id":target.0,"definition_code":target_code,"definition_name":target.1},
        "action": {"action_key": target_actions(&source.definition_code).iter().find(|row|row.0==target_code).map(|row|row.1).unwrap_or("create_related"), "label": title_case(&target_code), "primary_relation_type":relation_type, "headline":title_case(&target_code), "description":related_description(&target_code), "lifecycle_group":related_group(&target_code), "current_source_status":source.status, "status_ready":true, "opens_builder":true, "creates_directly":false},
        "draft": {"definition":target.0,"definition_code":target_code,"title":draft.title,"issue_date":draft.issue_date,"due_date":draft.due_date,"currency":draft.currency,"seller_party":draft.seller_party,"buyer_party":draft.buyer_party,"input_payload":draft.input_payload,"metadata":draft.metadata,"ui_state":{}},
        "runtime_owner":"rust",
    }))
}

pub async fn create_related_document_authoritative(
    pool: &PgPool,
    business_id: Uuid,
    actor_id: i64,
    source_document_id: Uuid,
    request: RelatedDraftRequest,
    idempotency_key: &str,
    phase2_enabled: bool,
) -> Result<Value, DocumentSupportError> {
    if idempotency_key.trim().len() < 8 {
        return Err(DocumentSupportError::Invalid("Idempotency-Key must contain at least 8 characters".into()));
    }
    let source = load_support_document(pool, business_id, source_document_id).await?;
    let target_code = request.target_document_code.trim().to_ascii_lowercase();
    let action = target_actions(&source.definition_code).into_iter().find(|row| row.0 == target_code.as_str())
        .ok_or_else(|| DocumentSupportError::Invalid(format!("no related-document action is configured from '{}' to '{}'", source.definition_code, target_code)))?;
    if !source_status_allows(&source, &target_code) {
        return Err(DocumentSupportError::Invalid(conversion_blocked_reason(&source, &target_code)));
    }
    if source.document_mode.starts_with("zatca_phase2_") && matches!(target_code.as_str(), "credit_note" | "debit_note") {
        return Err(DocumentSupportError::Invalid("Phase 2 credit/debit note creation is owned by the Rust ZATCA correction workflow and cannot use the general related-document endpoint".into()));
    }
    let target = sqlx::query_as::<_, (Uuid, String)>("SELECT id, name FROM documents_documentdefinition WHERE code=$1 AND is_enabled=TRUE LIMIT 1")
        .bind(&target_code).fetch_optional(pool).await?.ok_or_else(|| DocumentSupportError::Invalid(format!("document definition '{target_code}' is not enabled")))?;
    let spec = build_related_draft_payload(&source, &target_code, Some(&request))?;
    let create_key = format!("related:{}:{}:{}", source_document_id, target_code, idempotency_key.trim());
    let created = create_document_authoritative(pool, business_id, actor_id, CreateDocumentRequest {
        definition: target.0,
        template_version: None,
        seller_party: spec.seller_party,
        buyer_party: spec.buyer_party,
        title: spec.title,
        document_number: String::new(),
        issue_date: spec.issue_date,
        due_date: spec.due_date,
        currency: spec.currency,
        input_payload: spec.input_payload,
        ui_state: json!({}),
        metadata: spec.metadata,
        output_preference: None,
        workspace_area: Some("phase1".into()),
        phase2_lane: None,
        zatca_environment: None,
        document_mode: Some("general".into()),
        invoice_profile: None,
        allow_phase2_correction: false,
    }, &create_key, phase2_enabled).await?;
    let new_id = created.get("id").and_then(Value::as_str).and_then(|value| Uuid::parse_str(value).ok())
        .ok_or_else(|| DocumentSupportError::Invalid("new related document id was not returned".into()))?;
    let mut tx = pool.begin().await?;
    sqlx::query(
        r#"INSERT INTO documents_documentrelation
           (id, created_at, updated_at, from_document_id, to_document_id, relation_type, notes, metadata, created_by_id)
           VALUES ($1,NOW(),NOW(),$2,$3,$4,$5,$6,$7)
           ON CONFLICT (from_document_id,to_document_id,relation_type) DO NOTHING"#,
    ).bind(Uuid::new_v4()).bind(new_id).bind(source_document_id).bind(action.3)
      .bind(request.notes.clone().unwrap_or_default()).bind(json!({
          "runtime_owner":"rust",
          "source":"related_action",
          "conversion_authority":"upgrade102",
          "source_status":source.status,
          "source_definition_code":source.definition_code,
          "target_definition_code":target_code,
          "idempotency_key":idempotency_key.trim(),
      })).bind(actor_id)
      .execute(&mut *tx).await?;
    insert_support_audit(&mut tx, actor_id, "document.related_draft_created", new_id, json!({
        "source_document_id":source_document_id,
        "relation_type":action.3,
        "conversion_authority":"upgrade102",
        "runtime_owner":"rust"
    })).await?;
    insert_support_audit(&mut tx, actor_id, "document.related_conversion_created", source_document_id, json!({
        "target_document_id":new_id,
        "target_document_code":target_code,
        "relation_type":action.3,
        "idempotency_key":idempotency_key.trim(),
        "conversion_authority":"upgrade102",
        "runtime_owner":"rust"
    })).await?;
    tx.commit().await?;
    Ok(read_document_api(pool, business_id, new_id, phase2_enabled).await?.ok_or(DocumentSupportError::NotFound)?)
}

pub async fn create_correction_authoritative(
    pool: &PgPool,
    business_id: Uuid,
    actor_id: i64,
    source_document_id: Uuid,
    target_code: &str,
    reason: Option<String>,
    notes: Option<String>,
    note_date: Option<NaiveDate>,
    idempotency_key: &str,
    phase2_enabled: bool,
) -> Result<Value, DocumentSupportError> {
    let source = load_support_document(pool, business_id, source_document_id).await?;
    if source.definition_code != "vat_invoice" {
        return Err(DocumentSupportError::Invalid("correction notes can only be created from VAT invoices".into()));
    }
    if source.document_mode.starts_with("zatca_phase2_") {
        return Err(DocumentSupportError::Invalid("Phase 2 corrections must use the dedicated Rust ZATCA correction endpoint".into()));
    }
    let request = RelatedDraftRequest {
        target_document_code: target_code.into(), title: None, issue_date: note_date, due_date: None,
        voucher_date: None, note_date, amount: None, payment_method: None, reason, notes,
        input_payload_overrides: None, metadata_overrides: None,
    };
    create_related_document_authoritative(pool, business_id, actor_id, source_document_id, request, idempotency_key, phase2_enabled).await
}

pub async fn general_workflow_state(
    pool: &PgPool,
    business_id: Uuid,
    document_id: Uuid,
) -> Result<Value, DocumentSupportError> {
    let source = load_support_document(pool, business_id, document_id).await?;
    if source.document_mode.starts_with("zatca_phase2_") {
        return Err(DocumentSupportError::Invalid(
            "Phase 2 workflow state is owned by the dedicated ZATCA runtime".into(),
        ));
    }
    let transitions = allowed_general_workflow_transitions(&source.definition_code, &source.status);
    Ok(json!({
        "document": {
            "id": source.id,
            "document_number": source.document_number,
            "definition_code": source.definition_code,
            "definition_name": source.definition_name,
            "status": source.status,
        },
        "current_status": source.status,
        "allowed_transitions": transitions,
        "transition_count": transitions.len(),
        "workflow_authority": "upgrade102-general-documents-workflow",
        "runtime_owner": "rust",
    }))
}

pub async fn workflow_registry(
    pool: &PgPool,
    business_id: Uuid,
) -> Result<Value, DocumentSupportError> {
    let definitions = sqlx::query_as::<_, (Uuid, String, String)>(
        "SELECT id, code, name FROM documents_documentdefinition WHERE is_enabled=TRUE ORDER BY name, code",
    )
    .fetch_all(pool)
    .await?;

    let definition_rows: Vec<Value> = definitions
        .iter()
        .map(|(id, code, name)| {
            let guide = workflow_guide(code);
            json!({
                "id": id,
                "code": code,
                "name": name,
                "lifecycle_stage": guide.get("lifecycle_stage").cloned().unwrap_or(Value::Null),
                "purpose": guide.get("purpose").cloned().unwrap_or(Value::Null),
                "money_effect": guide.get("money_effect").cloned().unwrap_or(Value::Null),
                "typical_next_documents": guide.get("typical_next_documents").cloned().unwrap_or_else(|| json!([])),
            })
        })
        .collect();

    let mut relationships = Vec::new();
    for (source_id, source_code, source_name) in &definitions {
        for (target_code, action_key, label, relation_type) in target_actions(source_code) {
            let Some((target_id, _, target_name)) = definitions.iter().find(|(_, code, _)| code.as_str() == target_code) else {
                continue;
            };
            relationships.push(json!({
                "source_definition_id": source_id,
                "source_document_code": source_code,
                "source_document_name": source_name,
                "target_definition_id": target_id,
                "target_document_code": target_code,
                "target_document_name": target_name,
                "action_key": action_key,
                "label": label,
                "relation_type": relation_type,
                "lifecycle_group": related_group(target_code),
                "description": related_description(target_code),
                "required_source_statuses": required_source_statuses(source_code, target_code),
                "source_requirement": conversion_requirement(source_code, target_code),
                "builder_behavior": if matches!(target_code, "receipt_voucher" | "payment_voucher" | "credit_note" | "debit_note") { "create_related_draft" } else { "open_related_builder" },
                "active": true,
            }));
        }
    }

    let relationship_count = relationships.len();
    Ok(json!({
        "business_id": business_id,
        "definitions": definition_rows,
        "relationships": relationships,
        "relationship_count": relationship_count,
        "runtime_owner": "rust",
    }))
}

pub async fn relationship_guide(
    pool: &PgPool,
    business_id: Uuid,
    document_id: Uuid,
) -> Result<Value, DocumentSupportError> {
    let source = load_support_document(pool, business_id, document_id).await?;
    let actions = related_actions(pool, business_id, document_id).await?;
    Ok(json!({
        "document": {"id":source.id,"code":source.definition_code,"name":source.definition_name,"status":source.status},
        "workflow": workflow_guide(&source.definition_code),
        "available_actions": actions.get("actions").cloned().unwrap_or_else(||json!([])),
        "runtime_owner":"rust",
    }))
}

pub async fn phase2_audit_trail(
    pool: &PgPool,
    business_id: Uuid,
    document_id: Uuid,
    limit: i64,
) -> Result<Value, DocumentSupportError> {
    let doc = load_support_document(pool, business_id, document_id).await?;
    if !doc.document_mode.starts_with("zatca_phase2_") && doc.metadata.get("workspace_area").and_then(Value::as_str) != Some("phase2") {
        return Err(DocumentSupportError::Invalid("audit trail is available only for Phase 2 documents".into()));
    }
    #[derive(FromRow, Serialize)]
    struct AuditRow { id: Uuid, action: String, target_type: String, target_id: String, payload: Value, actor_id: Option<i64>, created_at: DateTime<Utc> }
    let rows = sqlx::query_as::<_, AuditRow>(
        r#"SELECT id, action, target_type, target_id, payload, actor_id, created_at FROM audits_auditevent
           WHERE (target_id=$1 OR payload->>'document_id'=$1) AND action LIKE 'zatca.phase2.%'
           ORDER BY created_at DESC LIMIT $2"#,
    ).bind(document_id.to_string()).bind(limit.clamp(1,500)).fetch_all(pool).await?;
    let record = sqlx::query_as::<_, (Uuid, String, String, String, String)>(
        r#"SELECT id, official_xml_hash, signed_xml_artifact_path, cleared_xml_artifact_path, compliance_status
           FROM zatca_zatcadocumentrecord WHERE document_id=$1 AND business_id=$2 LIMIT 1"#,
    ).bind(document_id).bind(business_id).fetch_optional(pool).await?;
    Ok(json!({
        "document_id":document_id,
        "record_id":record.as_ref().map(|r|r.0.to_string()).unwrap_or_default(),
        "evidence_security": record.as_ref().map(|r|json!({"official_xml_hash":r.1,"signed_xml_available":!r.2.is_empty(),"cleared_xml_available":!r.3.is_empty(),"compliance_status":r.4,"runtime_owner":"rust"})).unwrap_or_else(||json!({})),
        "events":rows,
        "runtime_owner":"rust",
    }))
}

pub async fn official_xml(
    pool: &PgPool,
    business_id: Uuid,
    document_id: Uuid,
) -> Result<(String, String, String, String), DocumentSupportError> {
    let doc = load_support_document(pool, business_id, document_id).await?;
    if !doc.document_mode.starts_with("zatca_phase2_") && doc.metadata.get("workspace_area").and_then(Value::as_str) != Some("phase2") {
        return Err(DocumentSupportError::Invalid("ZATCA XML is only available for Phase 2 documents".into()));
    }
    let (frozen, proof) = docgen_zatca_evidence::load(pool,business_id,document_id).await
        .map_err(|e|DocumentSupportError::Immutable(e.to_string()))?;
    let filename=docgen_zatca_evidence::xml_filename(&frozen.canonical)
        .map_err(|e|DocumentSupportError::Invalid(e.to_string()))?;
    let xml=if proof.source=="cleared_xml"{frozen.cleared_xml}else{frozen.signed_xml};
    Ok((xml,proof.source.into(),proof.official_xml_sha256,filename))
}

pub async fn record_evidence_access(
    pool: &PgPool,
    actor_id: Option<i64>,
    document_id: Uuid,
    action: &str,
    payload: Value,
) -> Result<(), DocumentSupportError> {
    let mut tx = pool.begin().await?;
    let actor = actor_id.unwrap_or(0);
    if actor > 0 { insert_support_audit(&mut tx, actor, action, document_id, payload).await?; }
    else {
        sqlx::query(r#"INSERT INTO audits_auditevent (id,created_at,updated_at,actor_id,action,target_type,target_id,payload,request_id,ip_address,user_agent)
                     VALUES ($1,NOW(),NOW(),NULL,$2,'document',$3,$4,'',NULL,'')"#)
            .bind(Uuid::new_v4()).bind(action).bind(document_id.to_string()).bind(payload).execute(&mut *tx).await?;
    }
    tx.commit().await?;
    Ok(())
}

async fn ensure_document_exists(pool: &PgPool, business_id: Uuid, document_id: Uuid) -> Result<(), DocumentSupportError> {
    let exists = sqlx::query_scalar::<_, bool>("SELECT EXISTS(SELECT 1 FROM documents_document WHERE id=$1 AND business_id=$2)")
        .bind(document_id).bind(business_id).fetch_one(pool).await?;
    if exists { Ok(()) } else { Err(DocumentSupportError::NotFound) }
}

async fn ensure_document_mutable_tx(tx: &mut Transaction<'_, Postgres>, business_id: Uuid, document_id: Uuid) -> Result<(), DocumentSupportError> {
    let row = sqlx::query_as::<_, (String, bool)>("SELECT status,is_locked FROM documents_document WHERE id=$1 AND business_id=$2 FOR UPDATE")
        .bind(document_id).bind(business_id).fetch_optional(&mut **tx).await?.ok_or(DocumentSupportError::NotFound)?;
    if row.1 || !EDITABLE_STATUSES.contains(&row.0.as_str()) {
        return Err(DocumentSupportError::Immutable("document content is locked by its lifecycle".into()));
    }
    Ok(())
}

async fn ensure_phase2_content_mutable_tx(tx: &mut Transaction<'_, Postgres>, document_id: Uuid) -> Result<(), DocumentSupportError> {
    let phase2 = sqlx::query_scalar::<_, bool>(
        "SELECT EXISTS(SELECT 1 FROM documents_document WHERE id=$1 AND (document_mode LIKE 'zatca_phase2_%' OR metadata->>'workspace_area'='phase2' OR LOWER(COALESCE(metadata->>'phase2_isolated','')) IN ('true','1','yes','on')))",
    ).bind(document_id).fetch_one(&mut **tx).await?;
    if !phase2 { return Ok(()); }
    let evidence = sqlx::query_scalar::<_, bool>(
        r#"SELECT
             EXISTS(SELECT 1 FROM zatca_zatcadocumentsnapshot WHERE document_id=$1)
             OR EXISTS(SELECT 1 FROM zatca_zatcadocumentrecord r WHERE r.document_id=$1 AND (
                 r.is_immutable=TRUE OR r.invoice_counter_value>0 OR r.xml_content<>'' OR r.cleared_xml_content<>'' OR
                 r.xml_artifact_path<>'' OR r.signed_xml_artifact_path<>'' OR r.submitted_xml_artifact_path<>'' OR
                 r.cleared_xml_artifact_path<>'' OR r.official_xml_hash<>'' OR r.payload_hash<>'' OR r.xml_hash<>'' OR r.previous_invoice_hash<>''))
             OR EXISTS(SELECT 1 FROM zatca_zatcasubmissionattempt a JOIN zatca_zatcadocumentrecord r ON r.id=a.record_id WHERE r.document_id=$1)
             OR EXISTS(SELECT 1 FROM zatca_zatcareportingjob j JOIN zatca_zatcadocumentrecord r ON r.id=j.record_id WHERE r.document_id=$1)"#,
    ).bind(document_id).fetch_one(&mut **tx).await?;
    if evidence { return Err(DocumentSupportError::Immutable("ZATCA evidence exists; attachments and business content are immutable".into())); }
    Ok(())
}

async fn load_support_document(pool: &PgPool, business_id: Uuid, document_id: Uuid) -> Result<SupportDocumentRow, DocumentSupportError> {
    sqlx::query_as::<_, SupportDocumentRow>(
        r#"SELECT d.id,d.definition_id,def.code AS definition_code,def.name AS definition_name,d.document_number,d.title,d.status,d.document_mode,d.is_locked,
                  d.issue_date,d.due_date,d.currency,d.seller_party_id,d.buyer_party_id,d.template_version_id,d.input_payload,d.normalized_payload,d.metadata,d.total_amount,d.outstanding_amount,d.current_artifact_id
           FROM documents_document d JOIN documents_documentdefinition def ON def.id=d.definition_id WHERE d.id=$1 AND d.business_id=$2 AND def.code IN ('vat_invoice', 'credit_note', 'debit_note')"#,
    ).bind(document_id).bind(business_id).fetch_optional(pool).await?.ok_or(DocumentSupportError::NotFound)
}

struct RelatedSpec {
    title: String,
    issue_date: Option<NaiveDate>,
    due_date: Option<NaiveDate>,
    currency: String,
    seller_party: Option<Uuid>,
    buyer_party: Option<Uuid>,
    input_payload: Value,
    metadata: Value,
}

fn build_related_draft_payload(source: &SupportDocumentRow, target_code: &str, overrides: Option<&RelatedDraftRequest>) -> Result<RelatedSpec, DocumentSupportError> {
    let mut payload = source.input_payload.as_object().cloned().unwrap_or_default();
    let mut metadata = serde_json::Map::new();
    metadata.insert("source_document_id".into(), Value::String(source.id.to_string()));
    metadata.insert("source_document_number".into(), Value::String(source.document_number.clone()));
    metadata.insert("source_document_code".into(), Value::String(source.definition_code.clone()));
    metadata.insert("runtime_owner".into(), Value::String("rust".into()));
    let mut title = format!("{} — {}", title_case(target_code), if source.document_number.is_empty(){source.title.clone()}else{source.document_number.clone()});
    let mut issue_date = overrides.and_then(|value| value.issue_date.or(value.note_date).or(value.voucher_date)).or(Some(Utc::now().date_naive()));
    let due_date = overrides.and_then(|value| value.due_date);
    let mut seller = source.seller_party_id;
    let mut buyer = source.buyer_party_id;
    match target_code {
        "receipt_voucher" => {
            let amount = overrides.and_then(|value| value.amount).unwrap_or(if source.outstanding_amount > Decimal::ZERO { source.outstanding_amount } else { source.total_amount });
            if amount <= Decimal::ZERO { return Err(DocumentSupportError::Invalid("receipt voucher amount must be greater than zero".into())); }
            payload = serde_json::Map::new();
            payload.insert("voucher_date".into(), Value::String(issue_date.unwrap_or_else(||Utc::now().date_naive()).to_string()));
            payload.insert("amount".into(), Value::String(format_money(amount)));
            payload.insert("currency".into(), Value::String(source.currency.clone()));
            payload.insert("payment_method".into(), Value::String(overrides.and_then(|v|v.payment_method.clone()).unwrap_or_else(||"bank_transfer".into())));
            payload.insert("vat_invoice_id".into(), Value::String(source.id.to_string()));
            payload.insert("related_document_id".into(), Value::String(source.id.to_string()));
            payload.insert("reference_document_number".into(), Value::String(source.document_number.clone()));
            if let Some(notes)=overrides.and_then(|v|v.notes.clone()).filter(|v|!v.trim().is_empty()) { payload.insert("notes".into(),Value::String(notes)); }
            title = format!("Receipt Voucher — {}", source.document_number);
        }
        "payment_voucher" => {
            let amount = overrides.and_then(|value| value.amount).unwrap_or(if source.outstanding_amount > Decimal::ZERO { source.outstanding_amount } else { source.total_amount });
            if amount <= Decimal::ZERO { return Err(DocumentSupportError::Invalid("payment voucher amount must be greater than zero".into())); }
            payload = serde_json::Map::new();
            payload.insert("voucher_date".into(), Value::String(issue_date.unwrap_or_else(||Utc::now().date_naive()).to_string()));
            payload.insert("amount".into(), Value::String(format_money(amount)));
            payload.insert("currency".into(), Value::String(source.currency.clone()));
            payload.insert("payment_method".into(), Value::String(overrides.and_then(|v|v.payment_method.clone()).unwrap_or_else(||"bank_transfer".into())));
            payload.insert("source_document_id".into(), Value::String(source.id.to_string()));
            payload.insert("related_document_id".into(), Value::String(source.id.to_string()));
            payload.insert("reference_document_number".into(), Value::String(source.document_number.clone()));
            if let Some(notes)=overrides.and_then(|v|v.notes.clone()).filter(|v|!v.trim().is_empty()) { payload.insert("notes".into(),Value::String(notes)); }
            title = format!("Payment Voucher — {}", source.document_number);
        }
        "credit_note" | "debit_note" => {
            payload.insert("reference_invoice_id".into(), Value::String(source.id.to_string()));
            payload.insert("reference_invoice_number".into(), Value::String(source.document_number.clone()));
            if let Some(reason)=overrides.and_then(|v|v.reason.clone()).filter(|v|!v.trim().is_empty()) { payload.insert("reason".into(),Value::String(reason)); }
            if let Some(notes)=overrides.and_then(|v|v.notes.clone()).filter(|v|!v.trim().is_empty()) { payload.insert("notes".into(),Value::String(notes)); }
            metadata.insert("correction_kind".into(), Value::String(target_code.into()));
            title = format!("{} — {}", if target_code=="credit_note"{"Credit Note"}else{"Debit Note"}, source.document_number);
        }
        "vat_invoice" => {
            payload.insert("source_document_id".into(), Value::String(source.id.to_string()));
            payload.insert("source_document_number".into(), Value::String(source.document_number.clone()));
            title = format!("VAT Invoice — {}", source.document_number);
        }
        _ => {
            payload.insert("source_document_id".into(), Value::String(source.id.to_string()));
            payload.insert("source_document_number".into(), Value::String(source.document_number.clone()));
        }
    }
    if let Some(overrides) = overrides {
        if let Some(value)=overrides.title.as_ref().filter(|v|!v.trim().is_empty()) { title=value.trim().into(); }
        if let Some(extra)=overrides.input_payload_overrides.as_ref().and_then(Value::as_object) { for (k,v) in extra { payload.insert(k.clone(),v.clone()); } }
        if let Some(extra)=overrides.metadata_overrides.as_ref().and_then(Value::as_object) { for (k,v) in extra { metadata.insert(k.clone(),v.clone()); } }
    }
    if target_code == "payment_voucher" { std::mem::swap(&mut seller, &mut buyer); }
    Ok(RelatedSpec { title, issue_date: issue_date.take(), due_date, currency: source.currency.clone(), seller_party: seller, buyer_party: buyer, input_payload: Value::Object(payload), metadata: Value::Object(metadata) })
}

fn target_actions(source: &str) -> Vec<(&'static str, &'static str, &'static str, &'static str)> {
    match source {
        "quotation" => vec![("proforma_invoice","create_proforma_invoice","Create Proforma Invoice","generated_from"),("purchase_order","create_purchase_order","Create Purchase Order","generated_from"),("service_agreement","create_service_agreement","Create Service Agreement","derived_from"),("vat_invoice","create_vat_invoice","Create VAT Invoice","derived_from")],
        "proforma_invoice" => vec![("vat_invoice","create_vat_invoice","Create VAT Invoice","derived_from"),("payment_voucher","create_payment_voucher","Create Payment Voucher","settles")],
        "purchase_order" => vec![("delivery_note","create_delivery_note","Create Delivery Note","fulfills"),("vat_invoice","create_vat_invoice","Create VAT Invoice","derived_from"),("payment_voucher","create_payment_voucher","Create Payment Voucher","settles")],
        "delivery_note" => vec![("vat_invoice","create_vat_invoice","Create VAT Invoice","derived_from")],
        "service_agreement" => vec![("vat_invoice","create_vat_invoice","Create VAT Invoice","derived_from"),("payment_voucher","create_payment_voucher","Create Payment Voucher","settles")],
        "vat_invoice" => vec![("receipt_voucher","create_receipt_voucher","Create Receipt Voucher","settles"),("credit_note","create_credit_note","Create Credit Note","credits"),("debit_note","create_debit_note","Create Debit Note","debits")],
        _ => vec![],
    }
}

fn source_status_allows(source: &SupportDocumentRow, target: &str) -> bool {
    let status = source.status.as_str();
    match source.definition_code.as_str() {
        "quotation" => matches!(status, "accepted" | "fulfilled"),
        "proforma_invoice" => matches!(status, "accepted" | "fulfilled"),
        "purchase_order" => matches!(status, "accepted" | "partially_fulfilled" | "fulfilled"),
        "delivery_note" => matches!(status, "accepted" | "fulfilled"),
        "service_agreement" => matches!(status, "accepted" | "partially_fulfilled" | "fulfilled"),
        "vat_invoice" if matches!(target, "credit_note" | "debit_note" | "receipt_voucher") => {
            !source.document_mode.starts_with("zatca_phase2_")
                && source.current_artifact_id.is_some()
                && matches!(status, "draft" | "approved" | "issued" | "sent" | "accepted" | "partially_paid" | "paid")
        }
        _ => false,
    }
}

fn required_source_statuses(source: &str, target: &str) -> Vec<&'static str> {
    match source {
        "quotation" | "proforma_invoice" => vec!["accepted", "fulfilled"],
        "purchase_order" => vec!["accepted", "partially_fulfilled", "fulfilled"],
        "delivery_note" => vec!["accepted", "fulfilled"],
        "service_agreement" => vec!["accepted", "partially_fulfilled", "fulfilled"],
        "vat_invoice" if matches!(target, "credit_note" | "debit_note" | "receipt_voucher") => {
            vec!["draft", "approved", "issued", "sent", "accepted", "partially_paid", "paid"]
        }
        _ => vec![],
    }
}

fn conversion_requirement(source: &str, target: &str) -> &'static str {
    match source {
        "quotation" => "accepted_quotation",
        "proforma_invoice" => "accepted_proforma",
        "purchase_order" => "accepted_or_fulfilled_purchase_order",
        "delivery_note" => "accepted_or_fulfilled_delivery",
        "service_agreement" => "accepted_or_fulfilled_service_agreement",
        "vat_invoice" if matches!(target, "credit_note" | "debit_note" | "receipt_voucher") => "generated_phase1_vat_artifact",
        _ => "unsupported",
    }
}

fn conversion_blocked_reason(source: &SupportDocumentRow, target: &str) -> String {
    if source.definition_code == "vat_invoice" && matches!(target, "credit_note" | "debit_note" | "receipt_voucher") {
        if source.document_mode.starts_with("zatca_phase2_") {
            return "Phase 2 adjustments and settlement are owned by the dedicated ZATCA lifecycle.".into();
        }
        if source.current_artifact_id.is_none() {
            return "Generate the Phase 1 VAT document before creating a settlement or adjustment document.".into();
        }
        return "The VAT document is not in an active lifecycle state for this related document.".into();
    }
    let statuses = required_source_statuses(&source.definition_code, target);
    if statuses.is_empty() {
        "This conversion is not available for the current document.".into()
    } else {
        format!("Move the source document to {} before creating this related document.", statuses.join(" or "))
    }
}

fn related_group(target: &str) -> &'static str {
    match target { "receipt_voucher"|"payment_voucher"=>"settlement", "credit_note"|"debit_note"=>"adjustment", "delivery_note"=>"fulfillment", "vat_invoice"=>"billing", _=>"commercial_conversion" }
}

fn related_description(target: &str) -> &'static str {
    match target {
        "receipt_voucher"=>"Record incoming settlement against this VAT invoice.",
        "payment_voucher"=>"Record outgoing settlement against this payable workflow document.",
        "credit_note"=>"Create a downward adjustment linked to the issued VAT invoice.",
        "debit_note"=>"Create an upward adjustment linked to the issued VAT invoice.",
        "vat_invoice"=>"Create a VAT invoice derived from this commercial document.",
        "delivery_note"=>"Create fulfillment evidence from this order.",
        _=>"Create the next related business document while preserving lineage.",
    }
}

fn workflow_guide(code: &str) -> Value {
    let (stage,purpose,money,next) = match code {
        "quotation"=>("pre_sales","Commercial offer before commitment.","none",vec!["proforma_invoice","purchase_order","service_agreement","vat_invoice"]),
        "proforma_invoice"=>("pre_billing","Pre-billing confirmation before the final tax invoice.","none",vec!["vat_invoice","payment_voucher"]),
        "service_agreement"=>("contracting","Formal service scope and commercial obligations.","none",vec!["vat_invoice","payment_voucher"]),
        "purchase_order"=>("ordering","Buyer-side authorization for supply or services.","payable_source",vec!["delivery_note","vat_invoice","payment_voucher"]),
        "delivery_note"=>("fulfillment","Evidence of delivered goods or services.","none",vec!["vat_invoice"]),
        "vat_invoice"=>("billing","Formal taxable sales invoice.","receivable_created",vec!["receipt_voucher","credit_note","debit_note"]),
        "receipt_voucher"=>("settlement_inbound","Proof of incoming money.","incoming_money",vec![]),
        "payment_voucher"=>("settlement_outbound","Proof of outgoing money.","outgoing_money",vec![]),
        "credit_note"=>("post_billing_adjustment","Downward adjustment to an issued VAT invoice.","credit_adjustment",vec![]),
        "debit_note"=>("post_billing_adjustment","Upward adjustment to an issued VAT invoice.","debit_adjustment",vec![]),
        _=>("general","Managed business document.","none",vec![]),
    };
    json!({"code":code,"name":title_case(code),"lifecycle_stage":stage,"purpose":purpose,"money_effect":money,"typical_next_documents":next})
}

fn merge_runtime_metadata(base: &Value, extra: Value) -> Value {
    let mut object = base.as_object().cloned().unwrap_or_default();
    if let Some(values)=extra.as_object() { for (key,value) in values { object.insert(key.clone(),value.clone()); } }
    Value::Object(object)
}

async fn insert_support_audit(tx: &mut Transaction<'_, Postgres>, actor_id: i64, action: &str, document_id: Uuid, mut payload: Value) -> Result<(), sqlx::Error> {
    if let Some(object)=payload.as_object_mut() { object.entry("document_id").or_insert_with(||Value::String(document_id.to_string())); }
    sqlx::query(r#"INSERT INTO audits_auditevent
                  (id,created_at,updated_at,actor_id,action,target_type,target_id,payload,request_id,ip_address,user_agent)
                  VALUES ($1,NOW(),NOW(),$2,$3,'document',$4,$5,'',NULL,'')"#)
        .bind(Uuid::new_v4()).bind(actor_id).bind(action).bind(document_id.to_string()).bind(payload).execute(&mut **tx).await?;
    Ok(())
}

fn format_money(value: Decimal) -> String { format!("{:.2}", value.round_dp(2)) }
fn money_entry_label(value: &str) -> &'static str { match value { "receivable_created"=>"Receivable Created", "payable_created"=>"Payable Created", "payment_received"=>"Payment Received", "payment_sent"=>"Payment Sent", "refund_paid"=>"Refund Paid", "credit_applied"=>"Credit Applied", "debit_applied"=>"Debit Applied", "adjustment"=>"Adjustment", "write_off"=>"Write Off", _=>"Money Entry" } }
fn title_case(value: &str) -> String { value.split('_').filter(|v|!v.is_empty()).map(|v|{let mut c=v.chars(); match c.next(){Some(first)=>format!("{}{}",first.to_ascii_uppercase(),c.as_str()),None=>String::new()}}).collect::<Vec<_>>().join(" ") }


#[cfg(test)]
mod artifact_filename_tests {
    use super::*;

    #[test]
    fn existing_artifact_downloads_use_document_type_and_frozen_output() {
        let mut record = ArtifactStreamRecord {
            document_id: Uuid::nil(), document_number: "113".into(),
            definition_code: "vat_invoice".into(), definition_name: "VAT Invoice".into(),
            document_status: "issued".into(), document_mode: "general".into(), metadata: json!({}),
            artifact_id: Uuid::nil(), kind: "pdf".into(), file: "documents/113_v1.pdf".into(),
            checksum: "checksum".into(), mime_type: "application/pdf".into(), size_bytes: Some(10),
            artifact_metadata: json!({}), invoice_profile: None, compliance_status: None,
        };
        assert_eq!(record.safe_filename(), "VAT_Invoice_113.pdf");
        record.artifact_metadata = json!({"output_snapshot": {"paper_layout": "letterhead", "letterhead_selection": "blank"}});
        assert_eq!(record.safe_filename(), "VAT_Invoice_113-blank-letterhead.pdf");
        record.kind = "docx".into();
        assert_eq!(record.safe_filename(), "VAT_Invoice_113.docx");
        record.document_number.clear();
        assert_eq!(record.safe_filename(), format!("VAT_Invoice_{}.docx", Uuid::nil()));
    }
}
