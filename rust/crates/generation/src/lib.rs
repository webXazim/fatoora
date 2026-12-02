use std::{path::{Component, Path, PathBuf}, time::{Duration, Instant}};

use docgen_renderer::{NativeRenderer, RenderError, RenderRequest, RenderedBytes, NATIVE_RENDERER_CONTRACT};
use serde::{Deserialize, Serialize};
use serde_json::{json, Value};
use sha2::{Digest, Sha256};
use sqlx::{FromRow, PgPool};
use thiserror::Error;
use tokio::{fs::{self, File, OpenOptions}, io::{AsyncReadExt, AsyncWriteExt}};
use uuid::Uuid;

pub const RENDER_JOB_TYPE: &str = "document.render.v1";
pub const RENDERER_CONTRACT_VERSION: &str = NATIVE_RENDERER_CONTRACT;

#[derive(Debug, Clone, Deserialize)]
pub struct RenderJobPayload {
    pub schema_version: u16,
    pub generation_run_id: Uuid,
    pub document_id: Uuid,
    pub business_id: Uuid,
    pub actor_id: i64,
    pub source_updated_at: chrono::DateTime<chrono::Utc>,
    pub requested_format: String,
    #[serde(default)]
    pub promote_artifact: bool,
    #[serde(default)]
    pub preview_only: bool,
    #[serde(default)]
    pub pdf_variant: Option<String>,
    pub renderer_contract: String,
}

#[derive(Debug, Clone, Serialize, FromRow)]
pub struct GenerationJobReceipt {
    pub job_id: Uuid,
    pub generation_run_id: Uuid,
    pub state: String,
    pub created: bool,
    pub requested_format: String,
    pub promote_artifact: bool,
}

#[derive(Debug, Clone, Serialize, FromRow)]
pub struct GenerationJobStatus {
    pub job_id: Uuid,
    pub generation_run_id: Uuid,
    pub document_id: Uuid,
    pub job_state: String,
    pub run_status: String,
    pub requested_format: String,
    pub attempt_count: i32,
    pub max_attempts: i16,
    pub checksum: String,
    pub artifact_id: Option<Uuid>,
    pub artifact_file: Option<String>,
    pub error_code: String,
    pub error_message: String,
    pub created_at: chrono::DateTime<chrono::Utc>,
    pub started_at: Option<chrono::DateTime<chrono::Utc>>,
    pub finished_at: Option<chrono::DateTime<chrono::Utc>>,
}

#[derive(Debug, Clone, Deserialize, Serialize)]
pub struct RendererResponse {
    pub contract_version: String,
    pub document_id: Uuid,
    pub generation_run_id: Uuid,
    pub storage_key: String,
    #[serde(default)]
    pub phase2_evidence: Value,
    pub filename: String,
    pub kind: String,
    pub mime_type: String,
    pub checksum_sha256: String,
    pub size_bytes: u64,
}

#[derive(Debug, Clone, Serialize)]
pub struct RenderExecutionResult {
    pub generation_run_id: Uuid,
    pub document_id: Uuid,
    pub artifact_id: Uuid,
    pub storage_key: String,
    pub checksum_sha256: String,
    pub size_bytes: u64,
    pub requested_format: String,
    pub promoted: bool,
    pub renderer_contract: String,
}

#[derive(Debug, Error)]
pub enum GenerationError {
    #[error("invalid generation request: {0}")]
    InvalidRequest(String),
    #[error("document was not found")]
    DocumentNotFound,
    #[error("Phase 2 rendering is blocked until the document reaches the required lifecycle state")]
    Phase2NotSupported,
    #[error("generation job was not found")]
    JobNotFound,
    #[error("generation run was not found")]
    RunNotFound,
    #[error("document changed while the generation job was executing")]
    SourceChanged,
    #[error("generation job lease was lost")]
    LeaseLost,
    #[error("native Rust renderer failed: {0}")]
    NativeRenderer(#[from] RenderError),
    #[error("renderer response contract is invalid: {0}")]
    InvalidRendererResponse(String),
    #[error("renderer storage output is invalid: {0}")]
    InvalidStoredOutput(String),
    #[error("database error: {0}")]
    Database(#[from] sqlx::Error),
    #[error("I/O error: {0}")]
    Io(#[from] std::io::Error),
    #[error("JSON error: {0}")]
    Json(#[from] serde_json::Error),
}

impl GenerationError {
    pub fn code(&self) -> &'static str {
        match self {
            Self::InvalidRequest(_) => "invalid_generation_request",
            Self::DocumentNotFound => "document_not_found",
            Self::Phase2NotSupported => "phase2_generation_not_supported",
            Self::JobNotFound => "generation_job_not_found",
            Self::RunNotFound => "generation_run_not_found",
            Self::SourceChanged => "generation_source_changed",
            Self::LeaseLost => "generation_job_lease_lost",
            Self::NativeRenderer(error) => error.code(),
            Self::InvalidRendererResponse(_) => "invalid_renderer_response",
            Self::InvalidStoredOutput(_) => "invalid_renderer_storage",
            Self::Database(_) => "generation_database_error",
            Self::Io(_) => "generation_storage_io_error",
            Self::Json(_) => "generation_json_error",
        }
    }

    pub fn retryable(&self) -> bool {
        match self {
            Self::NativeRenderer(error) => error.retryable(),
            Self::Io(_) => true,
            Self::Database(_) => true,
            Self::LeaseLost => true,
            _ => false,
        }
    }
}

#[derive(Debug, FromRow)]
struct DocumentGateRow {
    document_mode: String,
    is_locked: bool,
    phase1_frozen: bool,
    document_status: String,
    compliance_status: Option<String>,
    invoice_profile: Option<String>,
    updated_at: chrono::DateTime<chrono::Utc>,
}

#[derive(Debug, FromRow)]
struct ExistingReceiptRow {
    job_id: Uuid,
    generation_run_id: Uuid,
    state: String,
    requested_format: String,
    promote_artifact: bool,
    preview_only: bool,
    pdf_variant: String,
}

pub async fn enqueue_render_job(
    pool: &PgPool,
    business_id: Uuid,
    actor_id: i64,
    document_id: Uuid,
    requested_format: &str,
    raw_idempotency_key: &str,
    promote_artifact: bool,
    promotion_enabled: bool,
    subject_prefix: &str,
) -> Result<GenerationJobReceipt, GenerationError> {
    enqueue_render_job_with_options(
        pool, business_id, actor_id, document_id, requested_format, raw_idempotency_key,
        promote_artifact, promotion_enabled, subject_prefix, false, None,
    ).await
}

pub async fn enqueue_preview_render_job(
    pool: &PgPool,
    business_id: Uuid,
    actor_id: i64,
    document_id: Uuid,
    requested_format: &str,
    raw_idempotency_key: &str,
    pdf_variant: Option<&str>,
    subject_prefix: &str,
) -> Result<GenerationJobReceipt, GenerationError> {
    enqueue_render_job_with_options(
        pool, business_id, actor_id, document_id, requested_format, raw_idempotency_key,
        false, true, subject_prefix, true, pdf_variant,
    ).await
}

async fn enqueue_render_job_with_options(
    pool: &PgPool,
    business_id: Uuid,
    actor_id: i64,
    document_id: Uuid,
    requested_format: &str,
    raw_idempotency_key: &str,
    promote_artifact: bool,
    promotion_enabled: bool,
    subject_prefix: &str,
    preview_only: bool,
    pdf_variant: Option<&str>,
) -> Result<GenerationJobReceipt, GenerationError> {
    let requested_format = normalize_format(requested_format)?;
    let pdf_variant = normalize_pdf_variant(&requested_format, pdf_variant)?;
    if preview_only && promote_artifact {
        return Err(GenerationError::InvalidRequest("preview renders cannot promote artifacts".into()));
    }
    if promote_artifact && !promotion_enabled {
        return Err(GenerationError::InvalidRequest(
            "artifact promotion is disabled for the authoritative Rust generation runtime".into(),
        ));
    }
    let raw_key = raw_idempotency_key.trim();
    if raw_key.is_empty() || raw_key.len() > 120 {
        return Err(GenerationError::InvalidRequest(
            "Idempotency-Key is required and must be at most 120 characters".into(),
        ));
    }
    let scoped_key = format!("{business_id}:{raw_key}");
    if scoped_key.len() > 200 {
        return Err(GenerationError::InvalidRequest("scoped idempotency key is too long".into()));
    }
    let subject_prefix = subject_prefix.trim().trim_end_matches('.');
    if subject_prefix.is_empty() || subject_prefix.contains('*') || subject_prefix.contains('>') {
        return Err(GenerationError::InvalidRequest("invalid NATS job subject prefix".into()));
    }
    let subject = format!("{subject_prefix}.document.render.v1");

    let mut tx = pool.begin().await?;
    // Serialize concurrent submissions for the same scoped idempotency key so
    // they deterministically converge on one job/run instead of surfacing a
    // unique-constraint race to the client.
    let idempotency_lock_key = format!("{RENDER_JOB_TYPE}:{scoped_key}");
    sqlx::query("SELECT pg_advisory_xact_lock(hashtextextended($1, 0))")
        .bind(&idempotency_lock_key)
        .execute(&mut *tx)
        .await?;

    let document = sqlx::query_as::<_, DocumentGateRow>(
        r#"
        SELECT d.document_mode, d.is_locked, d.status AS document_status, zr.compliance_status, zr.invoice_profile, d.updated_at,
               COALESCE(zr.phase_level='phase1' AND zr.is_immutable AND zr.canonical_payload ? 'issued_at', FALSE) AS phase1_frozen
        FROM documents_document d
        LEFT JOIN zatca_zatcadocumentrecord zr ON zr.document_id=d.id
        WHERE d.id = $1 AND d.business_id = $2
        FOR SHARE OF d
        "#,
    )
    .bind(document_id)
    .bind(business_id)
    .fetch_optional(&mut *tx)
    .await?
    .ok_or(GenerationError::DocumentNotFound)?;

    if document.document_mode.starts_with("zatca_phase2") {
        if requested_format != "pdf" {
            tx.rollback().await?;
            return Err(GenerationError::InvalidRequest("ZATCA Phase 2 customer output is PDF only".into()));
        }
        let profile = document.invoice_profile.as_deref().unwrap_or("");
        let compliance = document.compliance_status.as_deref().unwrap_or("");
        let lifecycle_ready = if profile == "standard" {
            compliance == "phase2_accepted"
        } else if profile == "simplified" {
            matches!(document.document_status.as_str(), "issued" | "sent" | "accepted" | "partially_paid" | "paid" | "archived")
                && matches!(compliance, "phase2_pending" | "phase2_submitted" | "phase2_accepted")
        } else {
            false
        };
        if !preview_only {
            docgen_zatca_evidence::load_on_connection(&mut *tx,business_id,document_id).await
                .map_err(|e|GenerationError::InvalidRequest(e.to_string()))?;
        }
        if !preview_only && !lifecycle_ready {
            tx.rollback().await?;
            return Err(GenerationError::Phase2NotSupported);
        }
    } else if !preview_only && (!document.is_locked || !document.phase1_frozen || requested_format != "pdf") {
        return Err(GenerationError::InvalidRequest(
            "Issue the Phase 1 invoice or note before requesting its final PDF.".into(),
        ));
    }

    if let Some(existing) = sqlx::query_as::<_, ExistingReceiptRow>(
        r#"
        SELECT
            job.id AS job_id,
            run.id AS generation_run_id,
            job.state,
            run.requested_format,
            COALESCE((job.payload->>'promote_artifact')::boolean, FALSE) AS promote_artifact,
            COALESCE((job.payload->>'preview_only')::boolean, FALSE) AS preview_only,
            COALESCE(job.payload->>'pdf_variant', '') AS pdf_variant
        FROM engine_enginejob job
        JOIN documents_documentgenerationrun run ON run.engine_job_id = job.id
        WHERE job.job_type = $1 AND job.idempotency_key = $2
        "#,
    )
    .bind(RENDER_JOB_TYPE)
    .bind(&scoped_key)
    .fetch_optional(&mut *tx)
    .await?
    {
        tx.commit().await?;
        if existing.requested_format != requested_format
            || existing.promote_artifact != promote_artifact
            || existing.preview_only != preview_only
            || existing.pdf_variant != pdf_variant.as_deref().unwrap_or("")
        {
            return Err(GenerationError::InvalidRequest(
                "Idempotency-Key was already used with different generation parameters".into(),
            ));
        }
        return Ok(GenerationJobReceipt {
            job_id: existing.job_id,
            generation_run_id: existing.generation_run_id,
            state: existing.state,
            created: false,
            requested_format: existing.requested_format,
            promote_artifact: existing.promote_artifact,
        });
    }

    let job_id = Uuid::new_v4();
    let run_id = Uuid::new_v4();
    let event_id = Uuid::new_v4();
    let payload = json!({
        "schema_version": 1,
        "generation_run_id": run_id,
        "document_id": document_id,
        "business_id": business_id,
        "actor_id": actor_id,
        "source_updated_at": document.updated_at,
        "requested_format": requested_format,
        "promote_artifact": promote_artifact,
        "preview_only": preview_only,
        "pdf_variant": pdf_variant.clone(),
        "renderer_contract": RENDERER_CONTRACT_VERSION,
    });
    let metadata = json!({
        "source": "rust_generation_runtime",
        "renderer_contract": RENDERER_CONTRACT_VERSION,
        "preview_only": preview_only,
        "pdf_variant": pdf_variant.clone(),
    });

    sqlx::query(
        r#"
        INSERT INTO engine_enginejob (
            id, created_at, updated_at, job_type, subject, schema_version,
            idempotency_key, priority, business_id, actor_id, aggregate_type,
            aggregate_id, payload, result, state, available_at, attempt_count,
            max_attempts, lease_owner, lease_expires_at, heartbeat_at,
            dispatch_count, last_dispatched_at, started_at, finished_at,
            last_error_code, last_error_message, metadata
        ) VALUES (
            $1, NOW(), NOW(), $2, $3, 1, $4, 40, $5, $6,
            'document', $7, $8, '{}'::jsonb, 'pending', NOW(), 0, 4,
            '', NULL, NULL, 0, NULL, NULL, NULL, '', '', $9
        )
        "#,
    )
    .bind(job_id)
    .bind(RENDER_JOB_TYPE)
    .bind(&subject)
    .bind(&scoped_key)
    .bind(business_id)
    .bind(actor_id)
    .bind(document_id.to_string())
    .bind(&payload)
    .bind(&metadata)
    .execute(&mut *tx)
    .await?;

    sqlx::query(
        r#"
        INSERT INTO documents_documentgenerationrun (
            id, created_at, updated_at, document_id, status, requested_format,
            generator_version, orchestrator, renderer_contract_version,
            generation_context, checksum, error_code, error_message, duration_ms,
            started_at, generated_at, finished_at, artifact_id, created_by_id,
            metadata, engine_job_id
        ) VALUES (
            $1, NOW(), NOW(), $2, 'pending', $3, '', 'rust', $4,
            '{}'::jsonb, '', '', '', 0, NULL, NULL, NULL, NULL, $5, $6, $7
        )
        "#,
    )
    .bind(run_id)
    .bind(document_id)
    .bind(&requested_format)
    .bind(RENDERER_CONTRACT_VERSION)
    .bind(actor_id)
    .bind(&metadata)
    .bind(job_id)
    .execute(&mut *tx)
    .await?;

    let event_payload = json!({
        "schema_version": 1,
        "event_id": event_id.to_string(),
        "job_id": job_id.to_string(),
        "job_type": RENDER_JOB_TYPE,
    });
    sqlx::query(
        r#"
        INSERT INTO engine_outboxevent (
            id, created_at, updated_at, job_id, event_type, subject,
            schema_version, aggregate_type, aggregate_id, payload, headers,
            priority, state, available_at, publish_attempts,
            max_publish_attempts, locked_by, locked_until, published_at, last_error
        ) VALUES (
            $1, NOW(), NOW(), $2, 'engine.job.requested.v1', $3, 1,
            'document', $4, $5, '{}'::jsonb, 40, 'pending', NOW(), 0, 50,
            '', NULL, NULL, ''
        )
        "#,
    )
    .bind(event_id)
    .bind(job_id)
    .bind(&subject)
    .bind(document_id.to_string())
    .bind(&event_payload)
    .execute(&mut *tx)
    .await?;

    tx.commit().await?;
    Ok(GenerationJobReceipt {
        job_id,
        generation_run_id: run_id,
        state: "pending".into(),
        created: true,
        requested_format,
        promote_artifact,
    })
}

pub async fn get_generation_job_status(
    pool: &PgPool,
    business_id: Uuid,
    job_id: Uuid,
) -> Result<Option<GenerationJobStatus>, GenerationError> {
    let row = sqlx::query_as::<_, GenerationJobStatus>(
        r#"
        SELECT
            job.id AS job_id,
            run.id AS generation_run_id,
            run.document_id,
            job.state AS job_state,
            run.status AS run_status,
            run.requested_format,
            job.attempt_count::int AS attempt_count,
            job.max_attempts::smallint AS max_attempts,
            run.checksum,
            run.artifact_id,
            artifact.file AS artifact_file,
            COALESCE(NULLIF(run.error_code, ''), job.last_error_code, '') AS error_code,
            COALESCE(NULLIF(run.error_message, ''), job.last_error_message, '') AS error_message,
            job.created_at,
            job.started_at,
            job.finished_at
        FROM engine_enginejob job
        JOIN documents_documentgenerationrun run ON run.engine_job_id = job.id
        LEFT JOIN documents_documentartifact artifact ON artifact.id = run.artifact_id
        WHERE job.id = $1 AND job.business_id = $2 AND job.job_type = $3
        "#,
    )
    .bind(job_id)
    .bind(business_id)
    .bind(RENDER_JOB_TYPE)
    .fetch_optional(pool)
    .await?;
    Ok(row)
}

fn validate_native_rendered_bytes(
    payload: &RenderJobPayload,
    result: &RenderedBytes,
    max_bytes: u64,
) -> Result<(), GenerationError> {
    if result.contract_version != RENDERER_CONTRACT_VERSION
        || result.contract_version != payload.renderer_contract
    {
        return Err(GenerationError::InvalidRendererResponse("renderer contract version mismatch".into()));
    }
    if result.document_id != payload.document_id || result.generation_run_id != payload.generation_run_id {
        return Err(GenerationError::InvalidRendererResponse("renderer identity mismatch".into()));
    }
    if result.kind != payload.requested_format {
        return Err(GenerationError::InvalidRendererResponse("renderer output kind mismatch".into()));
    }
    if result.size_bytes == 0 || result.size_bytes > max_bytes || result.size_bytes != result.bytes.len() as u64 {
        return Err(GenerationError::InvalidRendererResponse("renderer output size is outside configured bounds".into()));
    }
    if result.checksum_sha256.len() != 64 || !result.checksum_sha256.bytes().all(|byte| byte.is_ascii_hexdigit()) {
        return Err(GenerationError::InvalidRendererResponse("renderer checksum is not SHA-256 hex".into()));
    }
    let calculated = format!("{:x}", Sha256::digest(&result.bytes));
    if !calculated.eq_ignore_ascii_case(&result.checksum_sha256) {
        return Err(GenerationError::InvalidRendererResponse("renderer in-memory checksum mismatch".into()));
    }
    Ok(())
}

async fn persist_native_rendered_bytes(
    media_root: &Path,
    payload: &RenderJobPayload,
    rendered: &RenderedBytes,
    max_bytes: u64,
) -> Result<RendererResponse, GenerationError> {
    validate_native_rendered_bytes(payload, rendered, max_bytes)?;
    let filename = Path::new(&rendered.filename)
        .file_name()
        .and_then(|value| value.to_str())
        .filter(|value| !value.is_empty() && *value == rendered.filename)
        .ok_or_else(|| GenerationError::InvalidRendererResponse("renderer filename is not path-safe".into()))?;
    let storage_key = format!(
        "documents/artifacts/runtime/{}/{}/{}/{}",
        payload.business_id, payload.document_id, payload.generation_run_id, filename
    );
    if !safe_relative_storage_key(&storage_key) {
        return Err(GenerationError::InvalidStoredOutput("native renderer storage key is unsafe".into()));
    }
    let path = media_root.join(&storage_key);
    let parent = path.parent().ok_or_else(|| GenerationError::InvalidStoredOutput("native renderer storage path has no parent".into()))?;
    fs::create_dir_all(parent).await?;

    if let Ok(existing) = fs::read(&path).await {
        let checksum = format!("{:x}", Sha256::digest(&existing));
        if existing.len() as u64 == rendered.size_bytes && checksum.eq_ignore_ascii_case(&rendered.checksum_sha256) {
            return Ok(RendererResponse {
                contract_version: rendered.contract_version.clone(), document_id: rendered.document_id, generation_run_id: rendered.generation_run_id,
                storage_key, phase2_evidence:rendered.metadata["phase2_evidence"].clone(), filename: rendered.filename.clone(), kind: rendered.kind.clone(), mime_type: rendered.mime_type.clone(),
                checksum_sha256: rendered.checksum_sha256.clone(), size_bytes: rendered.size_bytes,
            });
        }
        return Err(GenerationError::InvalidStoredOutput("deterministic renderer output already exists with different bytes".into()));
    }

    let temp = parent.join(format!(".tmp-{}", Uuid::new_v4()));
    let mut file = OpenOptions::new().create_new(true).write(true).open(&temp).await?;
    file.write_all(&rendered.bytes).await?;
    file.flush().await?;
    file.sync_all().await?;
    drop(file);
    set_artifact_permissions(&temp).await?;
    if let Err(error) = fs::rename(&temp, &path).await {
        let _ = fs::remove_file(&temp).await;
        return Err(GenerationError::Io(error));
    }
    set_artifact_permissions(&path).await?;

    let response = RendererResponse {
        contract_version: rendered.contract_version.clone(), document_id: rendered.document_id, generation_run_id: rendered.generation_run_id,
        storage_key, phase2_evidence:rendered.metadata["phase2_evidence"].clone(), filename: rendered.filename.clone(), kind: rendered.kind.clone(), mime_type: rendered.mime_type.clone(),
        checksum_sha256: rendered.checksum_sha256.clone(), size_bytes: rendered.size_bytes,
    };
    verify_local_stored_output(media_root, &response, max_bytes).await?;
    Ok(response)
}

#[cfg(unix)]
async fn set_artifact_permissions(path: &Path) -> Result<(), GenerationError> {
    use std::os::unix::fs::PermissionsExt;
    fs::set_permissions(path, std::fs::Permissions::from_mode(0o440)).await?;
    Ok(())
}

#[cfg(not(unix))]
async fn set_artifact_permissions(_path: &Path) -> Result<(), GenerationError> { Ok(()) }

fn safe_relative_storage_key(value: &str) -> bool {
    let path = Path::new(value);
    !path.is_absolute()
        && path.components().all(|part| matches!(part, Component::Normal(_)))
}

pub async fn verify_local_stored_output(
    media_root: &Path,
    result: &RendererResponse,
    max_bytes: u64,
) -> Result<(), GenerationError> {
    if !safe_relative_storage_key(&result.storage_key) {
        return Err(GenerationError::InvalidStoredOutput("unsafe renderer storage key".into()));
    }
    let path = media_root.join(&result.storage_key);
    let mut file = File::open(&path).await?;
    let metadata = file.metadata().await?;
    if metadata.len() != result.size_bytes || metadata.len() == 0 || metadata.len() > max_bytes {
        return Err(GenerationError::InvalidStoredOutput("stored file size does not match renderer response".into()));
    }
    let mut hasher = Sha256::new();
    let mut buffer = vec![0u8; 64 * 1024];
    loop {
        let read = file.read(&mut buffer).await?;
        if read == 0 { break; }
        hasher.update(&buffer[..read]);
    }
    let checksum = format!("{:x}", hasher.finalize());
    if !checksum.eq_ignore_ascii_case(&result.checksum_sha256) {
        return Err(GenerationError::InvalidStoredOutput("stored file checksum does not match renderer response".into()));
    }
    Ok(())
}

#[derive(Debug, FromRow)]
struct CompletedArtifactRow {
    generation_run_id: Uuid,
    document_id: Uuid,
    artifact_id: Uuid,
    storage_key: String,
    checksum_sha256: String,
    size_bytes: Option<i64>,
    requested_format: String,
    promoted: bool,
}

async fn completed_result_for_job(
    pool: &PgPool,
    job_id: &str,
) -> Result<Option<RenderExecutionResult>, GenerationError> {
    let row = sqlx::query_as::<_, CompletedArtifactRow>(
        r#"
        SELECT
            run.id AS generation_run_id,
            run.document_id,
            artifact.id AS artifact_id,
            artifact.file AS storage_key,
            artifact.checksum AS checksum_sha256,
            artifact.size_bytes::bigint AS size_bytes,
            run.requested_format,
            COALESCE(document.current_artifact_id = artifact.id, FALSE) AS promoted
        FROM documents_documentgenerationrun run
        JOIN documents_documentartifact artifact ON artifact.id = run.artifact_id
        JOIN documents_document document ON document.id = run.document_id
        WHERE run.engine_job_id = $1::uuid AND run.status = 'succeeded'
        "#,
    )
    .bind(job_id)
    .fetch_optional(pool)
    .await?;

    Ok(row.map(|row| RenderExecutionResult {
        generation_run_id: row.generation_run_id,
        document_id: row.document_id,
        artifact_id: row.artifact_id,
        storage_key: row.storage_key,
        checksum_sha256: row.checksum_sha256,
        size_bytes: row.size_bytes.unwrap_or(0).max(0) as u64,
        requested_format: row.requested_format,
        promoted: row.promoted,
        renderer_contract: RENDERER_CONTRACT_VERSION.into(),
    }))
}

pub async fn mark_run_processing(
    pool: &PgPool,
    job_id: &str,
    worker_id: &str,
) -> Result<(), GenerationError> {
    let result = sqlx::query(
        r#"
        UPDATE documents_documentgenerationrun run
        SET status = 'processing',
            started_at = COALESCE(run.started_at, NOW()),
            finished_at = NULL,
            error_code = '',
            error_message = '',
            updated_at = NOW()
        FROM engine_enginejob job
        WHERE run.engine_job_id = job.id
          AND job.id = $1::uuid
          AND job.state = 'running'
          AND job.lease_owner = $2
          AND run.status <> 'succeeded'
        "#,
    )
    .bind(job_id)
    .bind(worker_id)
    .execute(pool)
    .await?;
    if result.rows_affected() == 0 {
        let succeeded: bool = sqlx::query_scalar(
            "SELECT EXISTS(SELECT 1 FROM documents_documentgenerationrun WHERE engine_job_id = $1::uuid AND status = 'succeeded')"
        ).bind(job_id).fetch_one(pool).await?;
        if !succeeded { return Err(GenerationError::LeaseLost); }
    }
    Ok(())
}

pub async fn persist_rendered_artifact(
    pool: &PgPool,
    job_id: &str,
    worker_id: &str,
    payload: &RenderJobPayload,
    rendered: &RendererResponse,
    elapsed: Duration,
) -> Result<RenderExecutionResult, GenerationError> {
    let mut tx = pool.begin().await?;

    let lease_owned: bool = sqlx::query_scalar(
        r#"
        SELECT EXISTS(
            SELECT 1 FROM engine_enginejob
            WHERE id = $1::uuid AND state = 'running' AND lease_owner = $2
        )
        "#,
    )
    .bind(job_id)
    .bind(worker_id)
    .fetch_one(&mut *tx)
    .await?;
    if !lease_owned {
        tx.rollback().await?;
        return Err(GenerationError::LeaseLost);
    }

    #[derive(FromRow)]
    struct RunRow { status: String, artifact_id: Option<Uuid>, document_id: Uuid, created_by_id: Option<i64> }
    let run = sqlx::query_as::<_, RunRow>(
        r#"
        SELECT status, artifact_id, document_id, created_by_id
        FROM documents_documentgenerationrun
        WHERE id = $1 AND engine_job_id = $2::uuid
        FOR UPDATE
        "#,
    )
    .bind(payload.generation_run_id)
    .bind(job_id)
    .fetch_optional(&mut *tx)
    .await?
    .ok_or(GenerationError::RunNotFound)?;

    if run.document_id != payload.document_id {
        tx.rollback().await?;
        return Err(GenerationError::InvalidRequest("generation run document mismatch".into()));
    }

    if run.status == "succeeded" {
        if let Some(artifact_id) = run.artifact_id {
            #[derive(FromRow)]
            struct ArtifactRow { file: String, checksum: String, size_bytes: Option<i64> }
            let artifact = sqlx::query_as::<_, ArtifactRow>(
                "SELECT file, checksum, size_bytes::bigint AS size_bytes FROM documents_documentartifact WHERE id = $1"
            ).bind(artifact_id).fetch_one(&mut *tx).await?;
            let promoted: bool = sqlx::query_scalar(
                "SELECT COALESCE(current_artifact_id = $2, FALSE) FROM documents_document WHERE id = $1"
            ).bind(payload.document_id).bind(artifact_id).fetch_one(&mut *tx).await?;
            tx.commit().await?;
            return Ok(RenderExecutionResult {
                generation_run_id: payload.generation_run_id,
                document_id: payload.document_id,
                artifact_id,
                storage_key: artifact.file,
                checksum_sha256: artifact.checksum,
                size_bytes: artifact.size_bytes.unwrap_or(0).max(0) as u64,
                requested_format: payload.requested_format.clone(),
                promoted,
                renderer_contract: RENDERER_CONTRACT_VERSION.into(),
            });
        }
    }

    // Serializes artifact version allocation and closes the race where the
    // document is edited after the native Rust renderer loaded its source but
    // before Rust commits the resulting artifact.
    let source_unchanged: bool = sqlx::query_scalar(
        "SELECT (updated_at = $3) FROM documents_document WHERE id = $1 AND business_id = $2 FOR UPDATE"
    )
        .bind(payload.document_id)
        .bind(payload.business_id)
        .bind(&payload.source_updated_at)
        .fetch_optional(&mut *tx)
        .await?
        .ok_or(GenerationError::DocumentNotFound)?;
    if !source_unchanged {
        tx.rollback().await?;
        return Err(GenerationError::SourceChanged);
    }

    let version: i64 = sqlx::query_scalar(
        r#"
        SELECT COALESCE(MAX(version), 0)::bigint + 1
        FROM documents_documentartifact
        WHERE document_id = $1 AND kind = $2
        "#,
    )
    .bind(payload.document_id)
    .bind(&payload.requested_format)
    .fetch_one(&mut *tx)
    .await?;

    let artifact_id = Uuid::new_v4();
    let output_snapshot: Option<Value> = sqlx::query_scalar(
        r#"
        SELECT jsonb_build_object(
            'paper_layout', paper_layout,
            'letterhead_selection', letterhead_selection,
            'letterhead_profile_id', letterhead_profile_id,
            'letterhead_version_id', letterhead_version_id,
            'verification_footer', verification_footer,
            'paper_size', paper_size,
            'orientation', orientation,
            'locked_at', locked_at,
            'metadata', metadata
        )
        FROM documents_documentoutputpreference
        WHERE document_id=$1
        "#,
    )
    .bind(payload.document_id)
    .fetch_optional(&mut *tx)
    .await?
    .flatten();
    let output_is_frozen = output_snapshot
        .as_ref()
        .and_then(|value| value.get("locked_at"))
        .is_some_and(|value| !value.is_null());
    let phase2_mode:bool=sqlx::query_scalar("SELECT document_mode LIKE 'zatca_phase2_%' FROM documents_document WHERE id=$1 AND business_id=$2")
        .bind(payload.document_id).bind(payload.business_id).fetch_one(&mut *tx).await?;
    let phase2_proof=if phase2_mode && !payload.preview_only {
        Some(docgen_zatca_evidence::load_on_connection(&mut *tx,payload.business_id,payload.document_id).await
            .map_err(|e|GenerationError::InvalidRequest(e.to_string()))?.1)
    }else{None};
    if let Some(proof)=&phase2_proof {
        docgen_zatca_evidence::verify_artifact(&json!({"phase2_evidence":rendered.phase2_evidence}),proof)
            .map_err(|e|GenerationError::InvalidRendererResponse(e.to_string()))?;
    }
    let metadata = json!({
        "phase2_evidence":phase2_proof,
        "source": "rust_native_renderer",
        "engine_job_id": job_id,
        "generation_run_id": payload.generation_run_id,
        "renderer_contract": RENDERER_CONTRACT_VERSION,
        "source_updated_at": payload.source_updated_at.to_rfc3339(),
        "renderer_filename": rendered.filename,
        "promoted": payload.promote_artifact,
        "preview_only": payload.preview_only,
        "pdf_variant": payload.pdf_variant.clone(),
        "output_snapshot": output_snapshot.clone(),
        "output_frozen": output_is_frozen,
        "historical_artifact": payload.promote_artifact && output_is_frozen,
        "output_freeze_authority": if output_is_frozen { "upgrade114" } else { "" },
    });
    let created_by = run.created_by_id.unwrap_or(payload.actor_id);
    sqlx::query(
        r#"
        INSERT INTO documents_documentartifact (
            id, created_at, updated_at, document_id, kind, file, version,
            checksum, mime_type, size_bytes, created_by_id, metadata
        ) VALUES ($1, NOW(), NOW(), $2, $3, $4, $5, $6, $7, $8, $9, $10)
        "#,
    )
    .bind(artifact_id)
    .bind(payload.document_id)
    .bind(&payload.requested_format)
    .bind(&rendered.storage_key)
    .bind(version as i32)
    .bind(&rendered.checksum_sha256)
    .bind(&rendered.mime_type)
    .bind(rendered.size_bytes as i64)
    .bind(created_by)
    .bind(&metadata)
    .execute(&mut *tx)
    .await?;

    let elapsed_ms = elapsed.as_millis().min(i32::MAX as u128) as i32;
    let run_metadata = json!({
        "storage_mode": "persisted",
        "source": "rust_native_renderer",
        "engine_job_id": job_id,
        "artifact_id": artifact_id,
        "storage_key": rendered.storage_key,
        "filename": rendered.filename,
        "kind": rendered.kind,
        "mime_type": rendered.mime_type,
        "size_bytes": rendered.size_bytes,
        "renderer_contract": RENDERER_CONTRACT_VERSION,
        "source_updated_at": payload.source_updated_at.to_rfc3339(),
        "promoted": payload.promote_artifact,
        "preview_only": payload.preview_only,
        "pdf_variant": payload.pdf_variant.clone(),
        "output_snapshot": output_snapshot,
        "output_frozen": output_is_frozen,
        "historical_artifact": payload.promote_artifact && output_is_frozen,
    });
    sqlx::query(
        r#"
        UPDATE documents_documentgenerationrun
        SET status = 'succeeded', artifact_id = $2, checksum = $3,
            generator_version = 'rust-native-renderer-v2',
            renderer_contract_version = $4,
            duration_ms = $5,
            generated_at = NOW(), finished_at = NOW(), error_code = '',
            error_message = '', metadata = $6, updated_at = NOW()
        WHERE id = $1
        "#,
    )
    .bind(payload.generation_run_id)
    .bind(artifact_id)
    .bind(&rendered.checksum_sha256)
    .bind(RENDERER_CONTRACT_VERSION)
    .bind(elapsed_ms)
    .bind(&run_metadata)
    .execute(&mut *tx)
    .await?;

    if payload.promote_artifact {
        // Promotion changes only which already-rendered artifact is current. It is
        // not a source-document edit, so it must not advance `updated_at`; render
        // jobs use that timestamp as the optimistic source revision and a bump
        // here can incorrectly invalidate another in-flight preview/download.
        sqlx::query(
            "UPDATE documents_document SET current_artifact_id = $2 WHERE id = $1 AND business_id = $3"
        )
        .bind(payload.document_id)
        .bind(artifact_id)
        .bind(payload.business_id)
        .execute(&mut *tx)
        .await?;
    }

    tx.commit().await?;
    Ok(RenderExecutionResult {
        generation_run_id: payload.generation_run_id,
        document_id: payload.document_id,
        artifact_id,
        storage_key: rendered.storage_key.clone(),
        checksum_sha256: rendered.checksum_sha256.clone(),
        size_bytes: rendered.size_bytes,
        requested_format: payload.requested_format.clone(),
        promoted: payload.promote_artifact,
        renderer_contract: RENDERER_CONTRACT_VERSION.into(),
    })
}

pub async fn mark_run_failure(
    pool: &PgPool,
    job_id: &str,
    worker_id: &str,
    error_code: &str,
    error_message: &str,
    terminal: bool,
) -> Result<(), GenerationError> {
    sqlx::query(
        r#"
        UPDATE documents_documentgenerationrun run
        SET status = CASE WHEN $4 THEN 'failed' ELSE 'pending' END,
            error_code = LEFT($2, 128),
            error_message = LEFT($3, 4000),
            finished_at = CASE WHEN $4 THEN NOW() ELSE NULL END,
            updated_at = NOW()
        FROM engine_enginejob job
        WHERE run.engine_job_id = job.id
          AND job.id = $1::uuid
          AND (job.lease_owner = $5 OR job.lease_owner = '')
          AND run.status <> 'succeeded'
        "#,
    )
    .bind(job_id)
    .bind(error_code)
    .bind(error_message)
    .bind(terminal)
    .bind(worker_id)
    .execute(pool)
    .await?;
    Ok(())
}

pub async fn execute_render_job(
    pool: &PgPool,
    renderer: &NativeRenderer,
    media_root: &Path,
    max_bytes: u64,
    job_id: &str,
    worker_id: &str,
    payload_json: &str,
) -> Result<RenderExecutionResult, GenerationError> {
    let payload: RenderJobPayload = serde_json::from_str(payload_json)?;
    if payload.schema_version != 1 || payload.renderer_contract != RENDERER_CONTRACT_VERSION {
        return Err(GenerationError::InvalidRequest("unsupported render job payload version".into()));
    }
    normalize_format(&payload.requested_format)?;
    if let Some(existing) = completed_result_for_job(pool, job_id).await? {
        return Ok(existing);
    }
    mark_run_processing(pool, job_id, worker_id).await?;
    let started = Instant::now();
    let bytes = renderer.render(pool, RenderRequest {
        generation_run_id: payload.generation_run_id,
        document_id: payload.document_id,
        business_id: payload.business_id,
        source_updated_at: payload.source_updated_at,
        requested_format: payload.requested_format.clone(),
        preview_only: payload.preview_only,
        pdf_variant: payload.pdf_variant.clone(),
    }).await?;
    let rendered = persist_native_rendered_bytes(media_root, &payload, &bytes, max_bytes).await?;
    persist_rendered_artifact(pool, job_id, worker_id, &payload, &rendered, started.elapsed()).await
}

fn normalize_format(value: &str) -> Result<String, GenerationError> {
    let value = value.trim().to_ascii_lowercase();
    match value.as_str() {
        "pdf" | "docx" => Ok(value),
        _ => Err(GenerationError::InvalidRequest("requested_format must be pdf or docx".into())),
    }
}

fn normalize_pdf_variant(requested_format: &str, value: Option<&str>) -> Result<Option<String>, GenerationError> {
    let value = value.unwrap_or("").trim().to_ascii_lowercase();
    if value.is_empty() { return Ok(None); }
    if requested_format != "pdf" {
        return Err(GenerationError::InvalidRequest("pdf_variant is supported only for PDF rendering".into()));
    }
    match value.as_str() {
        "standard" | "letterhead" => Ok(Some(value)),
        _ => Err(GenerationError::InvalidRequest("pdf_variant must be standard or letterhead".into())),
    }
}

pub fn media_root_from_string(value: &str) -> Result<PathBuf, GenerationError> {
    let path = PathBuf::from(value.trim());
    if !path.is_absolute() {
        return Err(GenerationError::InvalidRequest("RUNTIME_MEDIA_ROOT must be an absolute path".into()));
    }
    Ok(path)
}
