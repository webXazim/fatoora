use std::path::{Component, Path, PathBuf};

use chrono::{DateTime, Utc};
use serde::{Deserialize, Serialize};
use serde_json::{json, Map, Value};
use sha2::{Digest, Sha256};
use sqlx::{PgPool, Postgres, Row, Transaction};
use thiserror::Error;
use tokio::io::AsyncReadExt;
use tracing::info;
use uuid::Uuid;
use docgen_zatca_engine::{ComplianceResult, EngineConfig, ProcessInput, ZatcaComplianceEngine};

#[cfg(test)]
mod recovery_qualification;

pub const ORCHESTRATION_JOB_TYPE: &str = "zatca.orchestration.v1";
pub const CLEARANCE_JOB_TYPE: &str = "zatca.transport.clearance.v1";
pub const REPORTING_JOB_TYPE: &str = "zatca.transport.reporting.v1";
const LOCAL_VALIDATION_JOB_TYPE: &str = "zatca.orchestration.local-validation.v1";
const CONTRACT_VERSION: i64 = 1;

#[derive(Debug, Clone)]
pub struct OrchestrationConfig {
    pub allow_production: bool,
    pub artifact_root: PathBuf,
    pub max_artifact_bytes: u64,
    pub chain_lease_seconds: i64,
    pub subject_prefix: String,
}

#[derive(Debug, Error)]
pub enum ConfigError {
    #[error("invalid environment variable {key}: {message}")]
    Invalid { key: &'static str, message: String },
}

impl OrchestrationConfig {
    pub fn from_env() -> Result<Self, ConfigError> {
        let allow_production = env_bool("ZATCA_PHASE2_ALLOW_LIVE_TRANSPORT", false)?;
        let max_artifact_bytes = parse_u64("RUST_ZATCA_COMPLIANCE_MAX_BYTES", 10_485_760, 1024, 104_857_600)?;
        let chain_lease_seconds = parse_u64("RUST_ZATCA_ORCHESTRATION_CHAIN_LEASE_SECONDS", 900, 300, 3600)? as i64;
        Ok(Self {
            allow_production,
            artifact_root: PathBuf::from(std::env::var("ZATCA_PHASE2_ARTIFACT_ROOT").unwrap_or_else(|_| "/app/media/zatca/xml".into())),
            max_artifact_bytes,
            chain_lease_seconds,
            subject_prefix: std::env::var("NATS_JOB_SUBJECT_PREFIX").unwrap_or_else(|_| "docgen.jobs".into()),
        })
    }
}

#[derive(Clone)]
pub struct ZatcaOrchestrationEngine {
    config: OrchestrationConfig,
    compliance: ZatcaComplianceEngine,
}

impl ZatcaOrchestrationEngine {
    pub fn new(config: OrchestrationConfig) -> Result<Self, OrchestrationError> {
        let compliance = ZatcaComplianceEngine::new(EngineConfig::from_env().map_err(|e| OrchestrationError::Configuration(e.to_string()))?)
            .map_err(|e| OrchestrationError::Compliance(e.to_string()))?;
        Ok(Self { config, compliance })
    }

    pub async fn ready(&self) -> Result<(), OrchestrationError> {
        let metadata = tokio::fs::metadata(&self.config.artifact_root)
            .await
            .map_err(|error| OrchestrationError::Configuration(format!(
                "ZATCA artifact root {} is unavailable: {error}",
                self.config.artifact_root.display()
            )))?;
        if !metadata.is_dir() {
            return Err(OrchestrationError::Configuration(format!(
                "ZATCA artifact root {} is not a directory",
                self.config.artifact_root.display()
            )));
        }
        self.compliance.ready().await.map_err(|e| OrchestrationError::Compliance(e.to_string()))

    }

    pub async fn execute(
        &self,
        pool: &PgPool,
        engine_job_id: &str,
        worker_id: &str,
        raw_job_payload: &str,
    ) -> Result<Value, OrchestrationError> {
        let payload: OrchestrationJobPayload = serde_json::from_str(raw_job_payload)
            .map_err(OrchestrationError::InvalidJobPayload)?;
        if payload.contract_version != CONTRACT_VERSION {
            return Err(OrchestrationError::Contract(format!(
                "unsupported ZATCA orchestration contract version {}",
                payload.contract_version
            )));
        }
        let context = load_context(pool, engine_job_id, &payload).await?;
        if context.signing_started && !matches!(context.run_state.as_str(), "transport_queued" | "succeeded") {
            sqlx::query("UPDATE zatca_zatcaorchestrationrun SET state='manual_review',last_error_code='signing_outcome_requires_reconciliation',last_error_message='A prior signing intent exists; automatic re-signing is blocked.',completed_at=NOW(),updated_at=NOW() WHERE id=$1::uuid")
                .bind(&context.run_id).execute(pool).await?;
            return Err(OrchestrationError::ChainManualReview("A prior signing attempt requires reconciliation before this invoice can continue.".into()));
        }
        validate_context(&self.config, &context, &payload).await?;

        if context.run_state == "transport_queued" || context.run_state == "succeeded" {
            return Ok(json!({
                "recovered": true,
                "orchestration_run_id": context.run_id,
                "transport_attempt_id": context.transport_attempt_id,
                "state": context.run_state,
            }));
        }

        let reservation = reserve_chain(
            pool,
            &context,
            worker_id,
            self.config.chain_lease_seconds,
        )
        .await?;

        let compliance_input = ProcessInput {
            environment: context.environment.clone(),
            orchestration_run_id: context.run_id.clone(),
            business_id: context.business_id.clone(),
            record_id: context.record_id.clone(),
            profile_id: context.profile_id.clone(),
            snapshot_hash: context.snapshot_hash.clone(),
            invoice_profile: context.invoice_profile.clone(),
            invoice_counter_value: reservation.invoice_counter_value,
            previous_invoice_hash: reservation.previous_invoice_hash.clone(),
            canonical_payload: context.canonical_payload.clone(),
            certificate_reference: context.certificate_reference.clone(),
            private_key_reference: context.private_key_reference.clone(),
        };
        let processed = match self.compliance.process_with_signing_guard(compliance_input, || async {
            mark_signing_started(pool, &context, &reservation).await
                .map_err(|error| docgen_zatca_engine::EngineError::Io(std::io::Error::other(error.to_string())))
        }).await {
            Ok(value) => value,
            Err(error) => {
                let retryable = error.retryable();
                let message = error.to_string();
                let wrapped = if retryable {
                    OrchestrationError::ComplianceRetryable(message.clone())
                } else {
                    OrchestrationError::Compliance(message.clone())
                };
                release_reservation_after_failure(
                    pool,
                    &context,
                    &reservation,
                    error.code(),
                    &message,
                    retryable,
                )
                .await?;
                return Err(wrapped);
            }
        };
        // Persist signed output before any later check can fail. A changed
        // credential or lost lease must never cause an already-stamped ICV to
        // be rolled back and reused.
        sqlx::query("UPDATE zatca_zatcaorchestrationrun SET state='payload_ready',compliance_artifact_path=$2,compliance_artifact_hash=$3,compliance_result=$4,updated_at=NOW() WHERE id=$1::uuid")
            .bind(&context.run_id).bind(&processed.signed_xml_artifact_path).bind(&processed.artifact_sha256)
            .bind(serde_json::to_value(&processed).map_err(|e|OrchestrationError::Contract(e.to_string()))?)
            .execute(pool).await?;
        if let Err(error) = validate_compliance_result(&context, &reservation, &processed) {
            release_reservation_after_failure(pool, &context, &reservation, error.code(), &error.to_string(), error.retryable()).await?;
            return Err(error);
        }
        if let Err(error) = self.verify_compliance_artifacts(&processed).await {
            release_reservation_after_failure(pool, &context, &reservation, error.code(), &error.to_string(), error.retryable()).await?;
            return Err(error);
        }

        heartbeat_chain(pool, &context, &reservation, worker_id, self.config.chain_lease_seconds).await?;
        let result = finalize_and_enqueue_transport(
            pool,
            &self.config,
            &context,
            &payload,
            &reservation,
            &processed,
        )
        .await?;
        info!(
            orchestration_run_id = %context.run_id,
            record_id = %context.record_id,
            icv = reservation.invoice_counter_value,
            transport_attempt_id = %result.transport_attempt_id,
            "Rust ZATCA orchestration finalized and transport queued"
        );
        Ok(serde_json::to_value(result).map_err(OrchestrationError::Serialization)?)
    }

    async fn verify_compliance_artifacts(&self, response: &ComplianceResult) -> Result<(), OrchestrationError> {
        for path in [&response.signed_xml_artifact_path, &response.submitted_xml_artifact_path] {
            let full = safe_artifact_path(&self.config.artifact_root, path)?;
            let metadata = tokio::fs::metadata(&full)
                .await
                .map_err(|error| OrchestrationError::Artifact(format!("compliance artifact {} is unavailable: {error}", full.display())))?;
            if !metadata.is_file() || metadata.len() == 0 || metadata.len() > self.config.max_artifact_bytes {
                return Err(OrchestrationError::Artifact(format!(
                    "compliance artifact {} has an invalid size",
                    full.display()
                )));
            }
            let hash = sha256_file(&full, self.config.max_artifact_bytes).await?;
            if hash != response.artifact_sha256 {
                return Err(OrchestrationError::Artifact(format!(
                    "compliance artifact {} checksum does not match the Rust compliance result",
                    full.display()
                )));
            }
        }
        Ok(())
    }
}

#[derive(Debug, Error)]
pub enum OrchestrationError {
    #[error("database error: {0}")]
    Database(#[from] sqlx::Error),
    #[error("invalid orchestration job payload: {0}")]
    InvalidJobPayload(serde_json::Error),
    #[error("orchestration contract error: {0}")]
    Contract(String),
    #[error("orchestration configuration error: {0}")]
    Configuration(String),
    #[error("EGS chain is busy: {0}")]
    ChainBusy(String),
    #[error("EGS chain requires manual review: {0}")]
    ChainManualReview(String),
    #[error("Rust ZATCA compliance engine failed: {0}")]
    Compliance(String),
    #[error("Rust ZATCA compliance engine temporarily failed: {0}")]
    ComplianceRetryable(String),
    #[error("ZATCA compliance artifact error: {0}")]
    Artifact(String),
    #[error("result serialization failed: {0}")]
    Serialization(serde_json::Error),
    #[error("I/O error: {0}")]
    Io(#[from] std::io::Error),
}

impl OrchestrationError {
    pub fn code(&self) -> &'static str {
        match self {
            Self::Database(_) => "zatca_orchestration_database_failed",
            Self::InvalidJobPayload(_) => "zatca_orchestration_payload_invalid",
            Self::Contract(_) => "zatca_orchestration_contract_invalid",
            Self::Configuration(_) => "zatca_orchestration_configuration_invalid",
            Self::ChainBusy(_) => "zatca_egs_chain_busy",
            Self::ChainManualReview(_) => "zatca_egs_chain_manual_review",
            Self::Compliance(_) | Self::ComplianceRetryable(_) => "zatca_rust_compliance_engine_failed",
            Self::Artifact(_) => "zatca_compliance_artifact_invalid",
            Self::Serialization(_) => "zatca_orchestration_result_invalid",
            Self::Io(_) => "zatca_orchestration_io_failed",
        }
    }

    pub fn retryable(&self) -> bool {
        match self {
            Self::Database(_) | Self::ChainBusy(_) | Self::ComplianceRetryable(_) | Self::Io(_) => true,
            _ => false,
        }
    }

    pub fn retry_after_seconds(&self) -> Option<i64> {
        match self {
            Self::ChainBusy(_) => Some(5),
            Self::Database(_) | Self::ComplianceRetryable(_) | Self::Io(_) => Some(10),
            _ => None,
        }
    }
}

#[derive(Debug, Deserialize)]
struct OrchestrationJobPayload {
    contract_version: i64,
    record_id: String,
    profile_id: String,
    snapshot_id: String,
    document_id: String,
    expected_snapshot_hash: String,
    expected_record_updated_at: String,
    #[serde(default)]
    reservation_owner: String,
    #[serde(default)]
    actor_id: Option<String>,
    #[serde(default)]
    production_confirmation: String,
    #[serde(default)]
    pre_submit_review: Value,
}

#[derive(Debug, Default)]
struct ContextRow {
    signing_started: bool,
    credential_generation: i32,
    credential_status: String,
    certificate_issued_at: Option<DateTime<Utc>>,
    certificate_expires_at: Option<DateTime<Utc>>,
    run_id: String,
    run_state: String,
    transport_attempt_id: Option<String>,
    record_id: String,
    record_status: String,
    record_xml_hash: String,
    record_official_xml_hash: String,
    record_updated_at: DateTime<Utc>,
    reserved_record_updated_at: Option<DateTime<Utc>>,
    invoice_profile: String,
    business_id: String,
    document_id: String,
    profile_id: String,
    environment: String,
    transport_mode: String,
    profile_phase2_enabled: bool,
    profile_is_active: bool,
    snapshot_id: String,
    snapshot_hash: String,
    document_status: String,
    document_issued_at: Option<DateTime<Utc>>,
    canonical_payload: Value,
    certificate_reference: String,
    private_key_reference: String,
}

#[derive(Debug,Clone,PartialEq)]
struct SigningCredentialState {
    environment:String, transport_mode:String, active:bool, enabled:bool, status:String,
    generation:i32, certificate:String, private_key:String,
    issued_at:Option<DateTime<Utc>>, expires_at:Option<DateTime<Utc>>,
}
impl SigningCredentialState {
    fn usable(&self,now:DateTime<Utc>)->bool {
        self.active && self.enabled && self.transport_mode=="live" && matches!(self.status.as_str(),"active"|"renewal_due") && self.generation>0
            && !self.certificate.is_empty() && !self.private_key.is_empty()
            && self.issued_at.is_some_and(|d|d<=now) && self.expires_at.is_some_and(|d|d>now)
    }
    fn unchanged(&self,current:&Self,now:DateTime<Utc>)->bool{
        let mut expected=self.clone();expected.status=current.status.clone();
        expected==*current && self.usable(now) && current.usable(now)
    }
}
impl ContextRow {
    fn signing_credential(&self)->SigningCredentialState{SigningCredentialState {
        environment:self.environment.clone(),transport_mode:self.transport_mode.clone(),active:self.profile_is_active,enabled:self.profile_phase2_enabled,
        status:self.credential_status.clone(),generation:self.credential_generation,certificate:self.certificate_reference.clone(),private_key:self.private_key_reference.clone(),
        issued_at:self.certificate_issued_at,expires_at:self.certificate_expires_at,
    }}
}

#[derive(Debug, Clone)]
struct Reservation {
    reservation_id: String,
    invoice_counter_value: i64,
    previous_invoice_hash: String,
}


#[derive(Debug, Serialize)]
struct FinalizationResult {
    orchestration_run_id: String,
    record_id: String,
    transport_attempt_id: String,
    transport_job_id: String,
    state: &'static str,
    invoice_counter_value: i64,
    invoice_hash_sha256_hex: String,
}

#[derive(Debug, Deserialize)]
pub struct SubmitRequest {
    #[serde(default)]
    pub profile_id: Option<String>,
    #[serde(default, alias = "confirmation")]
    pub production_confirmation: String,
}

#[derive(Debug, Serialize)]
pub struct SubmitReceipt {
    pub orchestration_run_id: Uuid,
    pub engine_job_id: Uuid,
    pub record_id: Uuid,
    pub state: String,
    pub contract_version: i64,
    pub created: bool,
}

#[derive(Debug, Serialize)]
pub struct OrchestrationStatus {
    pub orchestration_run_id: Uuid,
    pub record_id: Uuid,
    pub engine_job_id: Uuid,
    pub state: String,
    pub contract_version: i16,
    pub invoice_counter_value: Option<i32>,
    pub last_error_code: String,
    pub last_error_message: String,
    pub transport_attempt_id: Option<Uuid>,
    pub transport_status: Option<String>,
    pub updated_at: DateTime<Utc>,
}

#[derive(Debug, Error)]
pub enum SubmitError {
    #[error("database error: {0}")]
    Database(#[from] sqlx::Error),
    #[error("document not found")]
    NotFound,
    #[error("ZATCA submission is forbidden: {0}")]
    Forbidden(String),
    #[error("ZATCA submission is invalid: {0}")]
    Invalid(String),
    #[error("ZATCA Phase 2 runtime is disabled: {0}")]
    Disabled(String),
}

pub async fn enqueue_phase2_submission(
    pool: &PgPool,
    business_id: Uuid,
    actor_id: i64,
    actor_is_staff: bool,
    actor_is_superuser: bool,
    document_id: Uuid,
    request: SubmitRequest,
    subject_prefix: &str,
) -> Result<SubmitReceipt, SubmitError> {
    let mut tx = pool.begin().await?;

    let doc = sqlx::query(
        r#"
        SELECT d.id::text AS document_id, d.document_mode, d.status, d.metadata AS document_metadata,
               snapshot.id::text AS snapshot_id, snapshot.snapshot_hash,
               snapshot.is_locked, snapshot.environment AS snapshot_environment,
               snapshot.invoice_kind, snapshot.invoice_profile,
               snapshot.integration_profile_id::text AS snapshot_profile_id,
               snapshot.frozen_canonical_payload,
               profile.id::text AS profile_id, profile.environment, profile.transport_mode,
            profile.credential_generation, profile.production_credential_status AS credential_status,
            profile.certificate_issued_at, profile.certificate_expires_at,
               profile.phase2_enabled, profile.is_active,
               profile.certificate_reference, profile.private_key_reference,
               profile.onboarding_status
        FROM documents_document d
        JOIN zatca_zatcadocumentsnapshot snapshot
          ON snapshot.document_id=d.id
        JOIN zatca_zatcaintegrationprofile profile
          ON profile.id=snapshot.integration_profile_id
        WHERE d.id=$1 AND d.business_id=$2
        FOR UPDATE OF d, snapshot, profile
        "#,
    )
    .bind(document_id)
    .bind(business_id)
    .fetch_optional(&mut *tx)
    .await?
    .ok_or(SubmitError::NotFound)?;

    let snapshot_id: Uuid = doc.try_get::<String,_>("snapshot_id")?.parse().map_err(|_| SubmitError::Invalid("invalid frozen snapshot id".into()))?;
    let profile_id: Uuid = doc.try_get::<String,_>("profile_id")?.parse().map_err(|_| SubmitError::Invalid("invalid integration profile id".into()))?;
    let snapshot_hash: String = doc.try_get("snapshot_hash")?;
    let environment: String = doc.try_get("environment")?;
    let document_mode: String = doc.try_get("document_mode")?;
    let phase2_enabled: bool = doc.try_get("phase2_enabled")?;
    let profile_active: bool = doc.try_get("is_active")?;
    let transport_mode: String = doc.try_get("transport_mode")?;
    let onboarding_status: String = doc.try_get("onboarding_status")?;
    let invoice_kind: String = doc.try_get("invoice_kind")?;
    let invoice_profile: String = doc.try_get("invoice_profile")?;
    let canonical_payload: Value = doc.try_get("frozen_canonical_payload")?;
    let snapshot_locked: bool = doc.try_get("is_locked")?;
    let document_metadata: Value = doc.try_get("document_metadata")?;
    if document_metadata.get("zatca_compliance_sample").and_then(Value::as_bool) == Some(true)
        || document_metadata.get("zatca_compliance_only").and_then(Value::as_bool) == Some(true) {
        return Err(SubmitError::Forbidden("ZATCA onboarding compliance samples cannot enter the live clearance/reporting lifecycle".into()));
    }

    if let Some(requested) = request.profile_id.as_deref().filter(|v| !v.trim().is_empty()) {
        if requested != profile_id.to_string() {
            return Err(SubmitError::Invalid("profile_id must match the profile bound to the frozen ZATCA snapshot".into()));
        }
    }
    if !snapshot_locked || snapshot_hash.trim().is_empty() || !canonical_payload.is_object() {
        return Err(SubmitError::Invalid("a locked immutable ZATCA snapshot with canonical payload is required".into()));
    }
    if !phase2_enabled || !profile_active || transport_mode != "live" {
        return Err(SubmitError::Disabled("the snapshot-bound profile is not active for live Phase 2".into()));
    }
    if onboarding_status != "enabled" {
        return Err(SubmitError::Invalid(format!("ZATCA profile onboarding is not enabled ({onboarding_status})")));
    }
    let expected_mode = if environment == "production" { "zatca_phase2_production" } else { "zatca_phase2_sandbox" };
    if document_mode != expected_mode {
        return Err(SubmitError::Invalid("document mode does not match the snapshot/profile environment".into()));
    }

    let runtime = sqlx::query(
        r#"
        SELECT phase2_enabled, runtime_mode, allow_live_transport, require_sdk_validation
        FROM zatca_zatcaphase2runtimecontrol
        WHERE is_active=TRUE
        ORDER BY updated_at DESC, created_at DESC
        LIMIT 1
        "#,
    ).fetch_optional(&mut *tx).await?;
    let Some(runtime) = runtime else {
        return Err(SubmitError::Disabled("no active Phase 2 runtime control exists".into()));
    };
    let runtime_enabled: bool = runtime.try_get("phase2_enabled")?;
    let runtime_mode: String = runtime.try_get("runtime_mode")?;
    let allow_live: bool = runtime.try_get("allow_live_transport")?;
    let require_sdk_validation: bool = runtime.try_get("require_sdk_validation")?;
    if !runtime_enabled {
        return Err(SubmitError::Disabled("Phase 2 is disabled by the active runtime control".into()));
    }
    if !require_sdk_validation {
        return Err(SubmitError::Disabled("official SDK validation must be enabled before any Phase 2 submission".into()));
    }

    let mut pre_submit_review = json!({});
    if environment == "production" {
        if runtime_mode != "production" || !allow_live {
            return Err(SubmitError::Disabled("production live transport is not enabled by the active runtime control".into()));
        }
        if !actor_is_staff && !actor_is_superuser && !user_has_production_submit_permission(&mut tx, actor_id).await? {
            return Err(SubmitError::Forbidden("production submission requires zatca.submit_zatca_production_document".into()));
        }
        let approval_exists: bool = sqlx::query_scalar(
            r#"
            SELECT EXISTS(
              SELECT 1 FROM zatca_zatcaproductioncutoverapproval
              WHERE business_id=$1 AND profile_id=$2
                AND status='approved' AND revoked_at IS NULL
            )
            "#,
        ).bind(business_id).bind(profile_id).fetch_one(&mut *tx).await?;
        if !approval_exists {
            return Err(SubmitError::Forbidden("production cutover approval is not active for this profile".into()));
        }
        let confirmation_required = env_bool_loose("ZATCA_PHASE2_REQUIRE_PER_INVOICE_PRODUCTION_CONFIRMATION", false);
        if confirmation_required && request.production_confirmation.trim() != "SUBMIT TO ZATCA PRODUCTION" {
            return Err(SubmitError::Forbidden("type SUBMIT TO ZATCA PRODUCTION to confirm this production submission".into()));
        }
        pre_submit_review = json!({
            "ready": true,
            "review_hash": sha256_hex(format!("{}:{}:{}:{}", business_id, profile_id, document_id, snapshot_hash).as_bytes()),
            "source": "rust_authoritative_runtime",
            "cutover_approved": true,
            "runtime_live_transport": true,
            "confirmation_required": confirmation_required,
        });
    }

    // Phase 1 runtime state is derived directly from the immutable snapshot.  No
    // Python canonicalization/validation path participates in submission.
    let record = sqlx::query(
        "SELECT id::text, compliance_status, integration_profile_id::text AS profile_id, is_immutable, xml_hash, official_xml_hash, updated_at FROM zatca_zatcadocumentrecord WHERE document_id=$1 FOR UPDATE",
    ).bind(document_id).fetch_optional(&mut *tx).await?;

    let record_id: Uuid;
    let record_updated_at: DateTime<Utc>;
    if let Some(record) = record {
        record_id = record.try_get::<String,_>("id")?.parse().map_err(|_| SubmitError::Invalid("invalid record id".into()))?;
        let status: String = record.try_get("compliance_status")?;
        let immutable: bool = record.try_get("is_immutable")?;
        let xml_hash: String = record.try_get("xml_hash")?;
        let official_xml_hash: String = record.try_get("official_xml_hash")?;
        let bound_profile: Option<String> = record.try_get("profile_id")?;
        if immutable || !xml_hash.is_empty() || !official_xml_hash.is_empty() {
            return Err(SubmitError::Invalid("this document already contains immutable Phase 2 evidence; create a new correction/note instead".into()));
        }
        if status != "phase1_ready" && status != "draft" && status != "phase1_invalid" {
            return Err(SubmitError::Invalid(format!("document cannot be submitted from compliance status {status}")));
        }
        if let Some(bound) = bound_profile.filter(|v| !v.is_empty()) {
            if bound != profile_id.to_string() {
                return Err(SubmitError::Invalid("existing ZATCA record is bound to another integration profile".into()));
            }
        }
        let payload_bytes = serde_json::to_vec(&canonical_payload)
            .map_err(|error| SubmitError::Invalid(format!("canonical payload serialization failed: {error}")))?;
        record_updated_at = sqlx::query_scalar::<_, DateTime<Utc>>(
            r#"UPDATE zatca_zatcadocumentrecord
               SET business_id=$2, integration_profile_id=$3, invoice_kind=$4,
                   invoice_profile=$5, phase_level='phase1', compliance_status='phase1_ready',
                   canonical_payload=$6, validation_errors='{}'::jsonb,
                   payload_hash=$7, validated_at=NOW(), phase1_synced_at=NOW(),
                   last_compliance_message='ZATCA Phase 1 canonical state validated by the Rust authoritative runtime.',
                   updated_at=NOW()
               WHERE id=$1
               RETURNING updated_at"#,
        ).bind(record_id).bind(business_id).bind(profile_id).bind(&invoice_kind).bind(&invoice_profile)
         .bind(&canonical_payload).bind(sha256_hex(&payload_bytes))
         .fetch_one(&mut *tx).await?;
    } else {
        record_id = Uuid::new_v4();
        let payload_bytes = serde_json::to_vec(&canonical_payload)
            .map_err(|error| SubmitError::Invalid(format!("canonical payload serialization failed: {error}")))?;
        let payload_hash = sha256_hex(&payload_bytes);
        record_updated_at = sqlx::query_scalar::<_, DateTime<Utc>>(
            r#"INSERT INTO zatca_zatcadocumentrecord (
                id, created_at, updated_at, business_id, document_id, integration_profile_id,
                invoice_kind, invoice_profile, phase_level, compliance_status, canonical_payload,
                validation_errors, qr_code_base64, payload_hash, xml_hash, xml_content,
                xml_artifact_path, signed_xml_artifact_path, submitted_xml_artifact_path,
                cleared_xml_content, cleared_xml_artifact_path, official_xml_hash,
                previous_invoice_hash, invoice_counter_value, sdk_validation_status,
                sdk_validation_message, sdk_validated_at, last_compliance_message,
                validated_at, phase1_synced_at, phase2_synced_at, last_submission_reference,
                is_immutable, locked_at
            ) VALUES (
                $1,NOW(),NOW(),$2,$3,$4,$5,$6,'phase1','phase1_ready',$7,'{}'::jsonb,'',$8,'','',
                '','','','','','', '',0,'','',NULL,
                'ZATCA Phase 1 canonical state validated by the Rust authoritative runtime.',NOW(),NOW(),NULL,'',FALSE,NULL
            )
            RETURNING updated_at"#,
        ).bind(record_id).bind(business_id).bind(document_id).bind(profile_id).bind(&invoice_kind).bind(&invoice_profile).bind(&canonical_payload).bind(payload_hash)
         .fetch_one(&mut *tx).await?;
    }

    {
        let sdk_status: String = sqlx::query_scalar(
            "SELECT COALESCE(sdk_validation_status,'') FROM zatca_zatcadocumentrecord WHERE id=$1",
        ).bind(record_id).fetch_one(&mut *tx).await?;
        if sdk_status.trim().to_ascii_lowercase() != "passed" {
            return Err(SubmitError::Invalid("the current frozen Phase 2 snapshot must pass local XML/signing SDK validation before live submission".into()));
        }
        let validated_same_snapshot: bool = sqlx::query_scalar(
            r#"SELECT EXISTS(
                 SELECT 1 FROM engine_enginejob
                 WHERE business_id=$1 AND aggregate_type='zatca_record' AND aggregate_id=$2
                   AND job_type=$3 AND state='succeeded'
                   AND payload->>'expected_snapshot_hash'=$4
               )"#,
        ).bind(business_id).bind(record_id.to_string()).bind(LOCAL_VALIDATION_JOB_TYPE).bind(&snapshot_hash)
         .fetch_one(&mut *tx).await?;
        if !validated_same_snapshot {
            return Err(SubmitError::Invalid("local SDK validation evidence does not match the current frozen Phase 2 snapshot".into()));
        }
    }

    if let Some(existing) = sqlx::query(
        r#"SELECT id::text AS run_id, engine_job_id::text AS job_id, state, expected_snapshot_hash
           FROM zatca_zatcaorchestrationrun
           WHERE record_id=$1 AND state IN ('queued','reserving','processing','payload_ready','finalizing','transport_queued')
           ORDER BY created_at DESC LIMIT 1"#,
    ).bind(record_id).fetch_optional(&mut *tx).await? {
        let expected: String = existing.try_get("expected_snapshot_hash")?;
        if expected != snapshot_hash { return Err(SubmitError::Invalid("another active orchestration is bound to a different snapshot".into())); }
        let receipt = SubmitReceipt {
            orchestration_run_id: existing.try_get::<String,_>("run_id")?.parse().map_err(|_| SubmitError::Invalid("invalid orchestration id".into()))?,
            engine_job_id: existing.try_get::<String,_>("job_id")?.parse().map_err(|_| SubmitError::Invalid("invalid engine job id".into()))?,
            record_id, state: existing.try_get("state")?, contract_version: CONTRACT_VERSION, created: false,
        };
        tx.commit().await?;
        return Ok(receipt);
    }

    let idempotency_key = format!("zatca-orchestration:{record_id}:{snapshot_hash}");
    if let Some(existing) = sqlx::query("SELECT id::text, state FROM engine_enginejob WHERE job_type=$1 AND idempotency_key=$2")
        .bind(ORCHESTRATION_JOB_TYPE).bind(&idempotency_key).fetch_optional(&mut *tx).await? {
        if let Some(run) = sqlx::query("SELECT id::text AS run_id FROM zatca_zatcaorchestrationrun WHERE engine_job_id=$1::uuid")
            .bind(existing.try_get::<String,_>("id")?).fetch_optional(&mut *tx).await? {
            let receipt=SubmitReceipt{orchestration_run_id:run.try_get::<String,_>("run_id")?.parse().map_err(|_|SubmitError::Invalid("invalid orchestration id".into()))?,engine_job_id:existing.try_get::<String,_>("id")?.parse().map_err(|_|SubmitError::Invalid("invalid job id".into()))?,record_id,state:existing.try_get("state")?,contract_version:CONTRACT_VERSION,created:false};
            tx.commit().await?; return Ok(receipt);
        }
    }

    let job_id=Uuid::new_v4(); let run_id=Uuid::new_v4(); let event_id=Uuid::new_v4();
    let subject=format!("{}.{}",subject_prefix.trim_end_matches('.'),ORCHESTRATION_JOB_TYPE);
    let job_payload=json!({
        "contract_version": CONTRACT_VERSION,
        "record_id": record_id,
        "profile_id": profile_id,
        "snapshot_id": snapshot_id,
        "document_id": document_id,
        "expected_snapshot_hash": snapshot_hash,
        "expected_record_updated_at": record_updated_at.to_rfc3339(),
        "reservation_owner": format!("rust-api:user:{actor_id}"),
        "actor_id": actor_id.to_string(),
        "production_confirmation": request.production_confirmation,
        "pre_submit_review": pre_submit_review,
    });
    sqlx::query(r#"INSERT INTO engine_enginejob (
      id,created_at,updated_at,job_type,subject,schema_version,idempotency_key,priority,business_id,actor_id,
      aggregate_type,aggregate_id,payload,result,state,available_at,attempt_count,max_attempts,lease_owner,
      lease_expires_at,heartbeat_at,dispatch_count,last_dispatched_at,started_at,finished_at,last_error_code,last_error_message,metadata
    ) VALUES ($1,NOW(),NOW(),$2,$3,1,$4,110,$5,$6,'zatca_record',$7,$8,'{}'::jsonb,'pending',NOW(),0,3,'',NULL,NULL,0,NULL,NULL,NULL,'','',$9)"#)
      .bind(job_id).bind(ORCHESTRATION_JOB_TYPE).bind(&subject).bind(&idempotency_key).bind(business_id).bind(actor_id).bind(record_id.to_string()).bind(&job_payload)
      .bind(json!({"zatca":true,"orchestration":true,"runtime":"rust","environment":environment,"invoice_profile":invoice_profile})).execute(&mut *tx).await?;
    sqlx::query(r#"INSERT INTO zatca_zatcaorchestrationrun (
      id,created_at,updated_at,business_id,record_id,profile_id,snapshot_id,engine_job_id,transport_attempt_id,state,contract_version,
      expected_snapshot_hash,expected_record_updated_at,reservation_id,reserved_invoice_counter_value,reserved_previous_invoice_hash,
      compliance_artifact_path,compliance_artifact_hash,compliance_result,last_error_code,last_error_message,started_at,completed_at,metadata
    ) VALUES ($1,NOW(),NOW(),$2,$3,$4,$5,$6,NULL,'queued',1,$7,$8,NULL,NULL,'','','','{}'::jsonb,'','',NULL,NULL,$9)"#)
      .bind(run_id).bind(business_id).bind(record_id).bind(profile_id).bind(snapshot_id).bind(job_id).bind(&snapshot_hash).bind(&record_updated_at)
      .bind(json!({"queued_at":Utc::now().to_rfc3339(),"reservation_owner":format!("rust-api:user:{actor_id}"),"source":"rust_authoritative_runtime"})).execute(&mut *tx).await?;
    let event_payload=json!({"schema_version":1,"event_id":event_id,"job_id":job_id,"job_type":ORCHESTRATION_JOB_TYPE});
    sqlx::query(r#"INSERT INTO engine_outboxevent (
      id,created_at,updated_at,job_id,event_type,subject,schema_version,aggregate_type,aggregate_id,payload,headers,priority,state,available_at,
      publish_attempts,max_publish_attempts,locked_by,locked_until,published_at,last_error
    ) VALUES ($1,NOW(),NOW(),$2,'engine.job.requested.v1',$3,1,'zatca_record',$4,$5,'{}'::jsonb,110,'pending',NOW(),0,50,'',NULL,NULL,'')"#)
      .bind(event_id).bind(job_id).bind(&subject).bind(record_id.to_string()).bind(event_payload).execute(&mut *tx).await?;
    tx.commit().await?;
    Ok(SubmitReceipt{orchestration_run_id:run_id,engine_job_id:job_id,record_id,state:"queued".into(),contract_version:CONTRACT_VERSION,created:true})
}

pub async fn get_orchestration_status(pool:&PgPool,business_id:Uuid,run_id:Uuid)->Result<Option<OrchestrationStatus>,SubmitError>{
    let row=sqlx::query(r#"SELECT run.id::text AS run_id,run.record_id::text AS record_id,run.engine_job_id::text AS job_id,run.state,run.contract_version::smallint,
      run.reserved_invoice_counter_value::int AS icv,run.last_error_code,run.last_error_message,run.transport_attempt_id::text AS transport_attempt_id,
      attempt.status AS transport_status,run.updated_at
      FROM zatca_zatcaorchestrationrun run LEFT JOIN zatca_zatcasubmissionattempt attempt ON attempt.id=run.transport_attempt_id
      WHERE run.id=$1 AND run.business_id=$2"#).bind(run_id).bind(business_id).fetch_optional(pool).await?;
    let Some(row)=row else{return Ok(None)};
    Ok(Some(OrchestrationStatus{
      orchestration_run_id:row.try_get::<String,_>("run_id")?.parse().map_err(|_|SubmitError::Invalid("invalid run id".into()))?,
      record_id:row.try_get::<String,_>("record_id")?.parse().map_err(|_|SubmitError::Invalid("invalid record id".into()))?,
      engine_job_id:row.try_get::<String,_>("job_id")?.parse().map_err(|_|SubmitError::Invalid("invalid job id".into()))?,
      state:row.try_get("state")?,contract_version:row.try_get("contract_version")?,invoice_counter_value:row.try_get("icv")?,last_error_code:row.try_get("last_error_code")?,last_error_message:row.try_get("last_error_message")?,
      transport_attempt_id:row.try_get::<Option<String>,_>("transport_attempt_id")?.and_then(|v|v.parse().ok()),transport_status:row.try_get("transport_status")?,updated_at:row.try_get("updated_at")?,
    }))
}

async fn user_has_production_submit_permission(tx:&mut Transaction<'_,Postgres>,actor_id:i64)->Result<bool,sqlx::Error>{
    sqlx::query_scalar(r#"SELECT EXISTS(
      SELECT 1 FROM accounts_user_user_permissions up JOIN auth_permission p ON p.id=up.permission_id
      JOIN django_content_type ct ON ct.id=p.content_type_id WHERE up.user_id=$1 AND p.codename='submit_zatca_production_document' AND ct.app_label='zatca'
      UNION ALL
      SELECT 1 FROM accounts_user_groups ug JOIN auth_group_permissions gp ON gp.group_id=ug.group_id JOIN auth_permission p ON p.id=gp.permission_id
      JOIN django_content_type ct ON ct.id=p.content_type_id WHERE ug.user_id=$1 AND p.codename='submit_zatca_production_document' AND ct.app_label='zatca'
    )"#).bind(actor_id).fetch_one(&mut **tx).await
}

fn env_bool_loose(key:&str,default:bool)->bool{std::env::var(key).ok().map(|v|matches!(v.trim().to_ascii_lowercase().as_str(),"1"|"true"|"yes"|"on")).unwrap_or(default)}


async fn load_context(
    pool: &PgPool,
    engine_job_id: &str,
    payload: &OrchestrationJobPayload,
) -> Result<ContextRow, OrchestrationError> {
    let row = sqlx::query(
        r#"
        SELECT
            run.id::text AS run_id,
            run.state AS run_state,
            COALESCE(run.metadata ? 'signing_intent', FALSE) AS signing_started,
            NULLIF(run.metadata->>'reserved_record_updated_at','')::timestamptz AS reserved_record_updated_at,
            run.transport_attempt_id::text AS transport_attempt_id,
            record.id::text AS record_id,
            record.compliance_status AS record_status,
            record.xml_hash AS record_xml_hash,
            record.official_xml_hash AS record_official_xml_hash,
            record.updated_at AS record_updated_at,
            record.invoice_profile,
            record.business_id::text AS business_id,
            record.document_id::text AS document_id,
            profile.id::text AS profile_id,
            profile.environment,
            profile.transport_mode,
            profile.credential_generation,
            profile.production_credential_status AS credential_status,
            profile.certificate_issued_at,
            profile.certificate_expires_at,
            profile.phase2_enabled AS profile_phase2_enabled,
            profile.is_active AS profile_is_active,
            snapshot.id::text AS snapshot_id,
            snapshot.snapshot_hash,
            snapshot.frozen_canonical_payload AS canonical_payload,
            profile.certificate_reference,
            profile.private_key_reference,
            document.status AS document_status,
            document.issued_at AS document_issued_at
        FROM zatca_zatcaorchestrationrun AS run
        JOIN zatca_zatcadocumentrecord AS record ON record.id = run.record_id
        JOIN zatca_zatcaintegrationprofile AS profile ON profile.id = run.profile_id
        JOIN zatca_zatcadocumentsnapshot AS snapshot ON snapshot.id = run.snapshot_id
        JOIN documents_document AS document ON document.id = record.document_id
        WHERE run.engine_job_id = $1::uuid
          AND run.record_id = $2::uuid
          AND run.profile_id = $3::uuid
          AND run.snapshot_id = $4::uuid
          AND run.expected_record_updated_at = $5::timestamptz
        "#,
    )
    .bind(engine_job_id)
    .bind(&payload.record_id)
    .bind(&payload.profile_id)
    .bind(&payload.snapshot_id)
    .bind(&payload.expected_record_updated_at)
    .fetch_optional(pool)
    .await?
    .ok_or_else(|| OrchestrationError::Contract("queued orchestration objects no longer match authoritative database state".into()))?;

    Ok(ContextRow {
        signing_started: row.try_get("signing_started")?,
        reserved_record_updated_at: row.try_get("reserved_record_updated_at")?,
        credential_generation: row.try_get("credential_generation")?,
        credential_status: row.try_get("credential_status")?,
        certificate_issued_at: row.try_get("certificate_issued_at")?,
        certificate_expires_at: row.try_get("certificate_expires_at")?,
        run_id: row.try_get("run_id")?,
        run_state: row.try_get("run_state")?,
        transport_attempt_id: row.try_get("transport_attempt_id")?,
        record_id: row.try_get("record_id")?,
        record_status: row.try_get("record_status")?,
        record_xml_hash: row.try_get("record_xml_hash")?,
        record_official_xml_hash: row.try_get("record_official_xml_hash")?,
        record_updated_at: row.try_get("record_updated_at")?,
        invoice_profile: row.try_get("invoice_profile")?,
        business_id: row.try_get("business_id")?,
        document_id: row.try_get("document_id")?,
        profile_id: row.try_get("profile_id")?,
        environment: row.try_get("environment")?,
        transport_mode: row.try_get("transport_mode")?,
        profile_phase2_enabled: row.try_get("profile_phase2_enabled")?,
        profile_is_active: row.try_get("profile_is_active")?,
        snapshot_id: row.try_get("snapshot_id")?,
        snapshot_hash: row.try_get("snapshot_hash")?,
        document_status: row.try_get("document_status")?,
        document_issued_at: row.try_get("document_issued_at")?,
        canonical_payload: row.try_get("canonical_payload")?,
        certificate_reference: row.try_get("certificate_reference")?,
        private_key_reference: row.try_get("private_key_reference")?,
    })
}

async fn validate_context(
    config: &OrchestrationConfig,
    context: &ContextRow,
    payload: &OrchestrationJobPayload,
) -> Result<(), OrchestrationError> {
    if context.snapshot_hash != payload.expected_snapshot_hash {
        return Err(OrchestrationError::Contract("frozen snapshot hash changed after orchestration enqueue".into()));
    }
    if context.record_id != payload.record_id
        || context.profile_id != payload.profile_id
        || context.snapshot_id != payload.snapshot_id
        || context.document_id != payload.document_id
    {
        return Err(OrchestrationError::Contract("orchestration identity changed after enqueue".into()));
    }
    // Redelivery acknowledges the committed transport handoff. It must not
    // depend on the pre-reservation revision or credentials that may since
    // have expired or rotated; no new invoice is signed in this path.
    if matches!(context.run_state.as_str(), "transport_queued" | "succeeded") {
        if context.transport_attempt_id.as_deref().is_none_or(str::is_empty) {
            return Err(OrchestrationError::ChainManualReview("committed orchestration has no transport handoff evidence".into()));
        }
        return Ok(());
    }
    if context.transport_mode != "live" || !context.profile_phase2_enabled || !context.profile_is_active {
        return Err(OrchestrationError::Contract("ZATCA profile is no longer active for live Phase 2 orchestration".into()));
    }
    if !context.signing_credential().usable(Utc::now()) {
        return Err(OrchestrationError::Contract("EGS signing certificate is inactive, not yet valid, expired or missing validity evidence".into()));
    }
    if context.environment == "production" && !config.allow_production {
        return Err(OrchestrationError::Configuration(
            "production ZATCA transport is disabled by ZATCA_PHASE2_ALLOW_LIVE_TRANSPORT".into(),
        ));
    }
    if context.run_state == "failed" || context.run_state == "manual_review" {
        return Err(OrchestrationError::Contract(format!(
            "orchestration run is already terminal in state {}",
            context.run_state
        )));
    }
    if context.run_state != "transport_queued" && context.run_state != "succeeded" {
        if context.record_status != "phase1_ready" {
            return Err(OrchestrationError::Contract(format!(
                "ZATCA record is no longer Phase 1 ready (state={})",
                context.record_status
            )));
        }
        if !context.record_xml_hash.trim().is_empty() || !context.record_official_xml_hash.trim().is_empty() {
            return Err(OrchestrationError::ChainManualReview(
                "record contains hash evidence before the Rust orchestration finalization transaction".into(),
            ));
        }
    }
    if matches!(context.document_status.as_str(), "cancelled" | "void" | "expired" | "archived" | "rejected") {
        return Err(OrchestrationError::Contract(format!(
            "document entered terminal business state {} after orchestration enqueue",
            context.document_status
        )));
    }
    if context.environment == "production" {
        let review_hash = payload
            .pre_submit_review
            .get("review_hash")
            .and_then(Value::as_str)
            .unwrap_or("")
            .trim();
        if !payload.pre_submit_review.get("ready").and_then(Value::as_bool).unwrap_or(false) || review_hash.is_empty() {
            return Err(OrchestrationError::Contract("production orchestration is missing approved pre-submit review evidence".into()));
        }
    }
    if payload.reservation_owner.len() > 160 {
        return Err(OrchestrationError::Contract("reservation owner exceeds the database contract".into()));
    }
    let expected_record_updated_at = DateTime::parse_from_rfc3339(&payload.expected_record_updated_at)
        .map_err(|_| OrchestrationError::Contract("queued record revision timestamp is invalid".into()))?
        .with_timezone(&Utc);
    if context.record_updated_at != expected_record_updated_at
        && context.reserved_record_updated_at != Some(context.record_updated_at) {
        return Err(OrchestrationError::Contract(
            "ZATCA record changed after orchestration enqueue; a fresh submission request is required".into(),
        ));
    }
    Ok(())
}

async fn lock_phase1_ready_record(
    tx: &mut Transaction<'_, Postgres>,
    record_id: &str,
) -> Result<(), OrchestrationError> {
    let record = sqlx::query(
        r#"
        SELECT compliance_status, xml_hash, official_xml_hash
        FROM zatca_zatcadocumentrecord
        WHERE id=$1::uuid
        FOR UPDATE
        "#,
    )
    .bind(record_id)
    .fetch_one(&mut **tx)
    .await?;
    let status: String = record.try_get("compliance_status")?;
    let xml_hash: String = record.try_get("xml_hash")?;
    let official_hash: String = record.try_get("official_xml_hash")?;
    if status != "phase1_ready" || !xml_hash.trim().is_empty() || !official_hash.trim().is_empty() {
        return Err(OrchestrationError::ChainManualReview(
            "ZATCA record changed before EGS reservation could be committed".into(),
        ));
    }
    Ok(())
}

async fn reserve_chain(
    pool: &PgPool,
    context: &ContextRow,
    worker_id: &str,
    lease_seconds: i64,
) -> Result<Reservation, OrchestrationError> {
    let mut tx = pool.begin().await?;
    let sequence_id = Uuid::new_v4();
    sqlx::query(
        r#"
        INSERT INTO zatca_zatcaegssequence (
            id, created_at, updated_at, business_id, profile_id,
            latest_invoice_counter_value, latest_invoice_hash, latest_record_id,
            latest_generated_at, reservation_id, reservation_record_id,
            reservation_invoice_counter_value, reservation_previous_invoice_hash,
            reservation_previous_counter_value, reservation_previous_record_id,
            reservation_started_at, reservation_expires_at, reservation_heartbeat_at,
            reservation_owner, is_active, metadata
        )
        VALUES (
            $1, NOW(), NOW(), $2::uuid, $3::uuid,
            0, '', NULL, NULL, NULL, NULL, NULL, '', NULL, NULL,
            NULL, NULL, NULL, '', TRUE, '{}'::jsonb
        )
        ON CONFLICT (profile_id) DO NOTHING
        "#,
    )
    .bind(sequence_id)
    .bind(&context.business_id)
    .bind(&context.profile_id)
    .execute(&mut *tx)
    .await?;

    let row = sqlx::query(
        r#"
        SELECT
            id::text AS id,
            latest_invoice_counter_value::bigint AS latest_counter,
            latest_invoice_hash,
            latest_record_id::text AS latest_record_id,
            reservation_id::text AS reservation_id,
            reservation_record_id::text AS reservation_record_id,
            reservation_invoice_counter_value::bigint AS reservation_icv,
            reservation_previous_invoice_hash,
            reservation_previous_counter_value::bigint AS reservation_previous_counter,
            reservation_previous_record_id::text AS reservation_previous_record_id,
            reservation_expires_at,
            metadata
        FROM zatca_zatcaegssequence
        WHERE business_id = $1::uuid AND profile_id = $2::uuid
        FOR UPDATE
        "#,
    )
    .bind(&context.business_id)
    .bind(&context.profile_id)
    .fetch_one(&mut *tx)
    .await?;

    let mut latest_counter: i64 = row.try_get("latest_counter")?;
    let mut latest_hash: String = row.try_get("latest_invoice_hash")?;
    let mut latest_record_id: Option<String> = row.try_get("latest_record_id")?;
    let existing_reservation_id: Option<String> = row.try_get("reservation_id")?;
    let existing_record_id: Option<String> = row.try_get("reservation_record_id")?;
    let existing_icv: Option<i64> = row.try_get("reservation_icv")?;
    let previous_hash: String = row.try_get("reservation_previous_invoice_hash")?;
    let previous_counter: Option<i64> = row.try_get("reservation_previous_counter")?;
    let previous_record_id: Option<String> = row.try_get("reservation_previous_record_id")?;
    let expires_at: Option<DateTime<Utc>> = row.try_get("reservation_expires_at")?;
    let mut metadata: Value = row.try_get("metadata")?;

    if let (Some(reservation_id), Some(record_id)) = (existing_reservation_id.as_ref(), existing_record_id.as_ref()) {
        if record_id == &context.record_id {
            let stamped:bool=sqlx::query_scalar("SELECT EXISTS(SELECT 1 FROM zatca_zatcaorchestrationrun WHERE record_id=$1::uuid AND (compliance_artifact_hash<>'' OR COALESCE(metadata ? 'signing_intent',FALSE)))")
                .bind(&context.record_id).fetch_one(&mut *tx).await?;
            if stamped { return Err(OrchestrationError::ChainManualReview("a prior signing intent or signed checkpoint requires reconciliation before retry; automatic re-signing blocked".into())); }
            lock_phase1_ready_record(&mut tx, &context.record_id).await?;
            let icv = existing_icv.unwrap_or(0);
            if icv <= 0 {
                tx.rollback().await?;
                return Err(OrchestrationError::ChainManualReview("existing same-record reservation has no valid ICV".into()));
            }
            update_reservation_heartbeat(
                &mut tx,
                &context.business_id,
                &context.profile_id,
                worker_id,
                lease_seconds,
                &mut metadata,
            )
            .await?;
            sqlx::query(
                r#"
                UPDATE zatca_zatcaorchestrationrun
                SET state='processing', reservation_id=$2::uuid,
                    reserved_invoice_counter_value=$3,
                    reserved_previous_invoice_hash=$4,
                    started_at=COALESCE(started_at, NOW()), updated_at=NOW()
                WHERE id=$1::uuid
                "#,
            )
            .bind(&context.run_id)
            .bind(reservation_id)
            .bind(icv)
            .bind(&previous_hash)
            .execute(&mut *tx)
            .await?;
            tx.commit().await?;
            return Ok(Reservation {
                reservation_id: reservation_id.clone(),
                invoice_counter_value: icv,
                previous_invoice_hash: previous_hash,
            });
        }

        let expired = expires_at.map(|value| value <= Utc::now()).unwrap_or(false);
        if !expired {
            tx.rollback().await?;
            return Err(OrchestrationError::ChainBusy(format!(
                "profile EGS chain is reserved by record {record_id}"
            )));
        }
        let evidence = sqlx::query(
            "SELECT record.xml_hash,record.official_xml_hash,EXISTS(SELECT 1 FROM zatca_zatcaorchestrationrun r WHERE r.record_id=record.id AND (r.compliance_artifact_hash<>'' OR COALESCE(r.metadata ? 'signing_intent',FALSE))) AS signed_checkpoint FROM zatca_zatcadocumentrecord record WHERE record.id=$1::uuid",
        )
        .bind(record_id)
        .fetch_optional(&mut *tx)
        .await?;
        if let Some(evidence) = evidence {
            let xml_hash: String = evidence.try_get("xml_hash")?;
            let official_hash: String = evidence.try_get("official_xml_hash")?;
            if !xml_hash.trim().is_empty() || !official_hash.trim().is_empty() || evidence.try_get::<bool,_>("signed_checkpoint")? {
                sqlx::query(
                    "UPDATE zatca_zatcaorchestrationrun SET state='manual_review', last_error_code='signing_outcome_requires_reconciliation', last_error_message='Expired EGS reservation has signing intent or invoice hash evidence; automatic rollback blocked.', completed_at=NOW(), updated_at=NOW() WHERE id=$1::uuid",
                )
                .bind(&context.run_id)
                .execute(&mut *tx)
                .await?;
                tx.commit().await?;
                return Err(OrchestrationError::ChainManualReview(
                    "expired reservation has signing intent or invoice hash evidence; automatic rollback is blocked".into(),
                ));
            }
        }

        latest_counter = previous_counter.unwrap_or(0);
        latest_hash = previous_hash;
        latest_record_id = previous_record_id;
        clear_pending_metadata(&mut metadata);
        sqlx::query(
            r#"
            UPDATE zatca_zatcaegssequence
            SET latest_invoice_counter_value=$3,
                latest_invoice_hash=$4,
                latest_record_id=$5::uuid,
                latest_generated_at=CASE WHEN $3=0 THEN NULL ELSE latest_generated_at END,
                reservation_id=NULL, reservation_record_id=NULL,
                reservation_invoice_counter_value=NULL,
                reservation_previous_invoice_hash='', reservation_previous_counter_value=NULL,
                reservation_previous_record_id=NULL, reservation_started_at=NULL,
                reservation_expires_at=NULL, reservation_heartbeat_at=NULL,
                reservation_owner='', metadata=$6, updated_at=NOW()
            WHERE business_id=$1::uuid AND profile_id=$2::uuid
            "#,
        )
        .bind(&context.business_id)
        .bind(&context.profile_id)
        .bind(latest_counter)
        .bind(&latest_hash)
        .bind(latest_record_id.as_deref())
        .bind(&metadata)
        .execute(&mut *tx)
        .await?;
    }

    lock_phase1_ready_record(&mut tx, &context.record_id).await?;
    let reservation_id = Uuid::new_v4();
    let next_icv = latest_counter + 1;
    let now = Utc::now();
    let expires = now + chrono::Duration::seconds(lease_seconds);
    set_pending_metadata(
        &mut metadata,
        &context.record_id,
        next_icv,
        &latest_hash,
        latest_counter,
        latest_record_id.as_deref(),
        &reservation_id.to_string(),
        worker_id,
        now,
        expires,
    );

    let record_revision = sqlx::query_scalar::<_, DateTime<Utc>>(
        r#"
        UPDATE zatca_zatcadocumentrecord
        SET business_id=$2::uuid, integration_profile_id=$3::uuid,
            previous_invoice_hash=$4, invoice_counter_value=$5, updated_at=NOW()
        WHERE id=$1::uuid AND compliance_status='phase1_ready'
          AND xml_hash='' AND official_xml_hash=''
        RETURNING updated_at
        "#,
    )
    .bind(&context.record_id)
    .bind(&context.business_id)
    .bind(&context.profile_id)
    .bind(&latest_hash)
    .bind(next_icv)
    .fetch_optional(&mut *tx)
    .await?;
    let record_revision = record_revision.ok_or_else(|| OrchestrationError::ChainManualReview(
            "ZATCA record changed while reserving the EGS chain".into(),
        ))?;

    sqlx::query(
        r#"
        UPDATE zatca_zatcaegssequence
        SET latest_invoice_counter_value=$3,
            latest_record_id=$4::uuid,
            latest_generated_at=NOW(),
            reservation_id=$5,
            reservation_record_id=$4::uuid,
            reservation_invoice_counter_value=$3,
            reservation_previous_invoice_hash=$6,
            reservation_previous_counter_value=$7,
            reservation_previous_record_id=$8::uuid,
            reservation_started_at=NOW(),
            reservation_expires_at=NOW() + ($9::bigint * INTERVAL '1 second'),
            reservation_heartbeat_at=NOW(),
            reservation_owner=$10,
            metadata=$11,
            updated_at=NOW()
        WHERE business_id=$1::uuid AND profile_id=$2::uuid
        "#,
    )
    .bind(&context.business_id)
    .bind(&context.profile_id)
    .bind(next_icv)
    .bind(&context.record_id)
    .bind(reservation_id)
    .bind(&latest_hash)
    .bind(latest_counter)
    .bind(latest_record_id.as_deref())
    .bind(lease_seconds)
    .bind(worker_id)
    .bind(&metadata)
    .execute(&mut *tx)
    .await?;

    sqlx::query(
        r#"
        UPDATE zatca_zatcaorchestrationrun
        SET state='processing', reservation_id=$2,
            reserved_invoice_counter_value=$3,
            reserved_previous_invoice_hash=$4,
            metadata=COALESCE(metadata,'{}'::jsonb)||jsonb_build_object('reserved_record_updated_at',$5::text),
            started_at=COALESCE(started_at, NOW()), updated_at=NOW()
        WHERE id=$1::uuid
        "#,
    )
    .bind(&context.run_id)
    .bind(reservation_id)
    .bind(next_icv)
    .bind(&latest_hash)
    .bind(record_revision.to_rfc3339())
    .execute(&mut *tx)
    .await?;
    tx.commit().await?;

    Ok(Reservation {
        reservation_id: reservation_id.to_string(),
        invoice_counter_value: next_icv,
        previous_invoice_hash: latest_hash,
    })
}

async fn update_reservation_heartbeat(
    tx: &mut Transaction<'_, Postgres>,
    business_id: &str,
    profile_id: &str,
    worker_id: &str,
    lease_seconds: i64,
    metadata: &mut Value,
) -> Result<(), OrchestrationError> {
    let now = Utc::now();
    let expires = now + chrono::Duration::seconds(lease_seconds);
    if let Some(map) = metadata.as_object_mut() {
        map.insert("pending_heartbeat_at".into(), json!(now.to_rfc3339()));
        map.insert("pending_expires_at".into(), json!(expires.to_rfc3339()));
        map.insert("pending_owner".into(), json!(worker_id));
    }
    sqlx::query(
        r#"
        UPDATE zatca_zatcaegssequence
        SET reservation_heartbeat_at=NOW(),
            reservation_expires_at=NOW() + ($3::bigint * INTERVAL '1 second'),
            reservation_owner=$4, metadata=$5, updated_at=NOW()
        WHERE business_id=$1::uuid AND profile_id=$2::uuid
        "#,
    )
    .bind(business_id)
    .bind(profile_id)
    .bind(lease_seconds)
    .bind(worker_id)
    .bind(&*metadata)
    .execute(&mut **tx)
    .await?;
    Ok(())
}

async fn heartbeat_chain(
    pool: &PgPool,
    context: &ContextRow,
    reservation: &Reservation,
    worker_id: &str,
    lease_seconds: i64,
) -> Result<(), OrchestrationError> {
    let rows = sqlx::query(
        r#"
        UPDATE zatca_zatcaegssequence
        SET reservation_heartbeat_at=NOW(),
            reservation_expires_at=NOW() + ($5::bigint * INTERVAL '1 second'),
            reservation_owner=$4, updated_at=NOW()
        WHERE business_id=$1::uuid AND profile_id=$2::uuid
          AND reservation_id=$3::uuid AND reservation_record_id=$6::uuid
        "#,
    )
    .bind(&context.business_id)
    .bind(&context.profile_id)
    .bind(&reservation.reservation_id)
    .bind(worker_id)
    .bind(lease_seconds)
    .bind(&context.record_id)
    .execute(pool)
    .await?;
    if rows.rows_affected() != 1 {
        return Err(OrchestrationError::ChainManualReview(
            "EGS reservation was lost before Phase 2 finalization".into(),
        ));
    }
    Ok(())
}

async fn mark_signing_started(pool: &PgPool, context: &ContextRow, reservation: &Reservation) -> Result<(), OrchestrationError> {
    let mut tx=pool.begin().await?;
    let current=sqlx::query("SELECT reservation_id::text AS reservation_id,reservation_record_id::text AS record_id,reservation_invoice_counter_value::bigint AS icv FROM zatca_zatcaegssequence WHERE business_id=$1::uuid AND profile_id=$2::uuid FOR UPDATE")
        .bind(&context.business_id).bind(&context.profile_id).fetch_one(&mut *tx).await?;
    if current.try_get::<Option<String>,_>("reservation_id")?.as_deref()!=Some(reservation.reservation_id.as_str())
        || current.try_get::<Option<String>,_>("record_id")?.as_deref()!=Some(context.record_id.as_str())
        || current.try_get::<Option<i64>,_>("icv")?!=Some(reservation.invoice_counter_value) {
        return Err(OrchestrationError::ChainManualReview("The EGS reservation changed before signing started.".into()));
    }
    let intent=json!({"reservation_id":reservation.reservation_id,"invoice_counter_value":reservation.invoice_counter_value,"profile_id":context.profile_id,"snapshot_hash":context.snapshot_hash,"started_at":Utc::now().to_rfc3339()});
    let changed=sqlx::query("UPDATE zatca_zatcaorchestrationrun SET metadata=COALESCE(metadata,'{}'::jsonb)||jsonb_build_object('signing_intent',$4::jsonb),updated_at=NOW() WHERE id=$1::uuid AND record_id=$2::uuid AND reservation_id=$3::uuid AND state='processing' AND NOT COALESCE(metadata ? 'signing_intent',FALSE)")
        .bind(&context.run_id).bind(&context.record_id).bind(&reservation.reservation_id).bind(intent).execute(&mut *tx).await?;
    if changed.rows_affected()!=1 {return Err(OrchestrationError::ChainManualReview("Signing was already started or its run changed; automatic signing is blocked.".into()));}
    tx.commit().await?;Ok(())
}

async fn release_reservation_after_failure(
    pool: &PgPool,
    context: &ContextRow,
    reservation: &Reservation,
    error_code: &str,
    error_message: &str,
    retryable: bool,
) -> Result<(), OrchestrationError> {
    let mut tx = pool.begin().await?;
    let row = sqlx::query(
        r#"
        SELECT reservation_previous_counter_value::bigint AS previous_counter,
               reservation_previous_invoice_hash AS previous_hash,
               reservation_previous_record_id::text AS previous_record_id,
               metadata
        FROM zatca_zatcaegssequence
        WHERE business_id=$1::uuid AND profile_id=$2::uuid
          AND reservation_id=$3::uuid AND reservation_record_id=$4::uuid
        FOR UPDATE
        "#,
    )
    .bind(&context.business_id)
    .bind(&context.profile_id)
    .bind(&reservation.reservation_id)
    .bind(&context.record_id)
    .fetch_optional(&mut *tx)
    .await?;

    if let Some(row) = row {
        let evidence = sqlx::query("SELECT record.xml_hash,record.official_xml_hash,EXISTS(SELECT 1 FROM zatca_zatcaorchestrationrun r WHERE r.record_id=record.id AND (r.compliance_artifact_hash<>'' OR COALESCE(r.metadata ? 'signing_intent',FALSE))) AS signed_checkpoint FROM zatca_zatcadocumentrecord record WHERE record.id=$1::uuid FOR UPDATE")
            .bind(&context.record_id)
            .fetch_one(&mut *tx)
            .await?;
        let xml_hash: String = evidence.try_get("xml_hash")?;
        let official_hash: String = evidence.try_get("official_xml_hash")?;
        if xml_hash.trim().is_empty() && official_hash.trim().is_empty() && !evidence.try_get::<bool,_>("signed_checkpoint")? {
            let previous_counter: Option<i64> = row.try_get("previous_counter")?;
            let previous_hash: String = row.try_get("previous_hash")?;
            let previous_record_id: Option<String> = row.try_get("previous_record_id")?;
            let mut metadata: Value = row.try_get("metadata")?;
            clear_pending_metadata(&mut metadata);
            sqlx::query(
                r#"
                UPDATE zatca_zatcaegssequence
                SET latest_invoice_counter_value=$3,
                    latest_invoice_hash=$4,
                    latest_record_id=$5::uuid,
                    latest_generated_at=CASE WHEN $3=0 THEN NULL ELSE latest_generated_at END,
                    reservation_id=NULL, reservation_record_id=NULL,
                    reservation_invoice_counter_value=NULL,
                    reservation_previous_invoice_hash='', reservation_previous_counter_value=NULL,
                    reservation_previous_record_id=NULL, reservation_started_at=NULL,
                    reservation_expires_at=NULL, reservation_heartbeat_at=NULL,
                    reservation_owner='', metadata=$6, updated_at=NOW()
                WHERE business_id=$1::uuid AND profile_id=$2::uuid
                "#,
            )
            .bind(&context.business_id)
            .bind(&context.profile_id)
            .bind(previous_counter.unwrap_or(0))
            .bind(&previous_hash)
            .bind(previous_record_id.as_deref())
            .bind(&metadata)
            .execute(&mut *tx)
            .await?;
        } else {
            sqlx::query(
                "UPDATE zatca_zatcaorchestrationrun SET state='manual_review', last_error_code='signing_outcome_requires_reconciliation', last_error_message=$2, completed_at=NOW(), updated_at=NOW() WHERE id=$1::uuid",
            )
            .bind(&context.run_id)
            .bind(error_message)
            .execute(&mut *tx)
            .await?;
            tx.commit().await?;
            return Ok(());
        }
    }

    sqlx::query(
        r#"
        UPDATE zatca_zatcaorchestrationrun
        SET state=CASE WHEN $3 THEN 'queued' ELSE 'failed' END,
            reservation_id=NULL,
            reserved_invoice_counter_value=NULL,
            reserved_previous_invoice_hash='',
            last_error_code=$2,
            last_error_message=LEFT($4, 4000),
            completed_at=CASE WHEN $3 THEN NULL ELSE NOW() END,
            updated_at=NOW()
        WHERE id=$1::uuid
        "#,
    )
    .bind(&context.run_id)
    .bind(error_code)
    .bind(retryable)
    .bind(error_message)
    .execute(&mut *tx)
    .await?;
    tx.commit().await?;
    Ok(())
}

fn validate_compliance_result(
    context: &ContextRow,
    reservation: &Reservation,
    response: &ComplianceResult,
) -> Result<(), OrchestrationError> {
    if response.orchestration_run_id != context.run_id
        || response.record_id != context.record_id
        || response.profile_id != context.profile_id
        || response.snapshot_hash != context.snapshot_hash
        || response.invoice_counter_value != reservation.invoice_counter_value
        || response.previous_invoice_hash != reservation.previous_invoice_hash
        || response.invoice_profile != context.invoice_profile
    {
        return Err(OrchestrationError::Contract(
            "Rust compliance result does not match the authoritative orchestration context".into(),
        ));
    }
    if response.signing_trust.as_ref().is_none_or(|e|e.environment!=context.environment || e.valid_until<=Utc::now()) {
        return Err(OrchestrationError::Contract("signed invoice has no current environment-bound trust evidence".into()));
    }
    if context.environment=="production" && response.signing_trust.as_ref().is_none_or(|e|!e.non_exportable_key()) {
        return Err(OrchestrationError::Contract("production stamp has no verified non-exportable signing-key evidence".into()));
    }
    if response.engine_version != docgen_zatca_engine::ENGINE_VERSION
        || response.sdk_validation_status != "passed"
        || response.sdk_validated_at.trim().is_empty()
        || response.invoice_hash_sha256_hex.len() != 64
        || response.artifact_sha256.len() != 64
        || response.invoice_hash_sha256_base64.trim().is_empty()
        || response.document_uuid.trim().is_empty()
        || response.phase2_qr_base64.trim().is_empty()
        || response.artifact_size_bytes <= 0
    {
        return Err(OrchestrationError::Contract(
            "Rust compliance result is missing required signed-invoice evidence".into(),
        ));
    }
    Ok(())
}

async fn finalize_and_enqueue_transport(
    pool: &PgPool,
    config: &OrchestrationConfig,
    context: &ContextRow,
    payload: &OrchestrationJobPayload,
    reservation: &Reservation,
    processed: &ComplianceResult,
) -> Result<FinalizationResult, OrchestrationError> {
    let signed_path = safe_artifact_path(&config.artifact_root, &processed.signed_xml_artifact_path)?;
    let xml_content = tokio::fs::read_to_string(&signed_path).await?;
    let signed_xml_hash = sha256_hex(xml_content.as_bytes());
    if signed_xml_hash != processed.artifact_sha256 {
        return Err(OrchestrationError::Artifact("signed XML changed between verification and finalization".into()));
    }
    let sdk_validated_at = DateTime::parse_from_rfc3339(&processed.sdk_validated_at)
        .map_err(|error| OrchestrationError::Contract(format!("invalid sdk_validated_at: {error}")))?
        .with_timezone(&Utc);

    let mut tx = pool.begin().await?;
    let run = sqlx::query(
        "SELECT state, transport_attempt_id::text AS transport_attempt_id FROM zatca_zatcaorchestrationrun WHERE id=$1::uuid FOR UPDATE",
    )
    .bind(&context.run_id)
    .fetch_one(&mut *tx)
    .await?;
    let run_state: String = run.try_get("state")?;
    let existing_attempt: Option<String> = run.try_get("transport_attempt_id")?;
    if let Some(existing_attempt) = existing_attempt {
        let transport_job_id = sqlx::query_scalar::<_, String>(
            "SELECT engine_job_id::text FROM zatca_zatcasubmissionattempt WHERE id=$1::uuid",
        )
        .bind(&existing_attempt)
        .fetch_one(&mut *tx)
        .await?;
        tx.commit().await?;
        return Ok(FinalizationResult {
            orchestration_run_id: context.run_id.clone(),
            record_id: context.record_id.clone(),
            transport_attempt_id: existing_attempt,
            transport_job_id,
            state: "transport_queued",
            invoice_counter_value: reservation.invoice_counter_value,
            invoice_hash_sha256_hex: processed.invoice_hash_sha256_hex.clone(),
        });
    }
    if !matches!(run_state.as_str(), "processing" | "payload_ready" | "finalizing" | "queued") {
        return Err(OrchestrationError::Contract(format!("cannot finalize orchestration from state {run_state}")));
    }

    let profile=sqlx::query("SELECT environment,transport_mode,is_active,phase2_enabled,production_credential_status,credential_generation,certificate_reference,private_key_reference,certificate_issued_at,certificate_expires_at FROM zatca_zatcaintegrationprofile WHERE id=$1::uuid FOR UPDATE")
        .bind(&context.profile_id).fetch_one(&mut *tx).await?;
    let now=Utc::now();
    let current_profile=SigningCredentialState {
        environment:profile.try_get("environment")?,transport_mode:profile.try_get("transport_mode")?,active:profile.try_get("is_active")?,enabled:profile.try_get("phase2_enabled")?,
        status:profile.try_get("production_credential_status")?,generation:profile.try_get("credential_generation")?,certificate:profile.try_get("certificate_reference")?,private_key:profile.try_get("private_key_reference")?,
        issued_at:profile.try_get("certificate_issued_at")?,expires_at:profile.try_get("certificate_expires_at")?,
    };
    let current=context.signing_credential().unchanged(&current_profile,now)
        && processed.signing_trust.as_ref().is_some_and(|e|e.environment==context.environment && e.valid_until>now);
    if !current {
        sqlx::query("UPDATE zatca_zatcaorchestrationrun SET state='manual_review',last_error_code='signing_credential_changed',last_error_message='Credential changed or trust evidence expired during signing; signed artifacts and EGS reservation retained.',completed_at=NOW(),updated_at=NOW() WHERE id=$1::uuid")
            .bind(&context.run_id).execute(&mut *tx).await?;
        tx.commit().await?;
        return Err(OrchestrationError::ChainManualReview("signing credential changed or trust expired; stamped ICV retained for operator reconciliation".into()));
    }

    let sequence = sqlx::query(
        r#"
        SELECT reservation_id::text AS reservation_id,
               reservation_record_id::text AS reservation_record_id,
               reservation_invoice_counter_value::bigint AS reservation_icv,
               latest_invoice_counter_value::bigint AS latest_icv,
               metadata
        FROM zatca_zatcaegssequence
        WHERE business_id=$1::uuid AND profile_id=$2::uuid
        FOR UPDATE
        "#,
    )
    .bind(&context.business_id)
    .bind(&context.profile_id)
    .fetch_one(&mut *tx)
    .await?;
    let sequence_reservation: Option<String> = sequence.try_get("reservation_id")?;
    let sequence_record: Option<String> = sequence.try_get("reservation_record_id")?;
    let sequence_icv: Option<i64> = sequence.try_get("reservation_icv")?;
    let latest_icv: i64 = sequence.try_get("latest_icv")?;
    if sequence_reservation.as_deref() != Some(reservation.reservation_id.as_str())
        || sequence_record.as_deref() != Some(context.record_id.as_str())
        || sequence_icv != Some(reservation.invoice_counter_value)
        || latest_icv != reservation.invoice_counter_value
    {
        return Err(OrchestrationError::ChainManualReview(
            "EGS reservation changed before the finalization transaction".into(),
        ));
    }

    let record = sqlx::query(
        "SELECT compliance_status, xml_hash, official_xml_hash FROM zatca_zatcadocumentrecord WHERE id=$1::uuid FOR UPDATE",
    )
    .bind(&context.record_id)
    .fetch_one(&mut *tx)
    .await?;
    let record_status: String = record.try_get("compliance_status")?;
    let existing_xml_hash: String = record.try_get("xml_hash")?;
    let existing_official_hash: String = record.try_get("official_xml_hash")?;
    if record_status != "phase1_ready" || !existing_xml_hash.trim().is_empty() || !existing_official_hash.trim().is_empty() {
        return Err(OrchestrationError::ChainManualReview(
            "record changed before Rust could atomically commit signed Phase 2 evidence".into(),
        ));
    }

    sqlx::query(
        r#"
        UPDATE zatca_zatcadocumentrecord
        SET phase_level='phase2', integration_profile_id=$2::uuid,
            qr_code_base64=$3, xml_content=$4, xml_hash=$5, official_xml_hash=$5,
            previous_invoice_hash=$6, invoice_counter_value=$7,
            signed_xml_artifact_path=$8, submitted_xml_artifact_path=$9,
            xml_artifact_path=$9, compliance_status='phase2_submitted',
            validation_errors='{}'::jsonb, is_immutable=TRUE,
            locked_at=COALESCE(locked_at, NOW()),
            sdk_validation_status=$10, sdk_validation_message=$11,
            sdk_validated_at=$12, last_compliance_message=$13,
            phase2_synced_at=NOW(), updated_at=NOW()
        WHERE id=$1::uuid
        "#,
    )
    .bind(&context.record_id)
    .bind(&context.profile_id)
    .bind(&processed.phase2_qr_base64)
    .bind(&xml_content)
    .bind(&processed.invoice_hash_sha256_hex)
    .bind(&reservation.previous_invoice_hash)
    .bind(reservation.invoice_counter_value)
    .bind(&processed.signed_xml_artifact_path)
    .bind(&processed.submitted_xml_artifact_path)
    .bind(&processed.sdk_validation_status)
    .bind(&processed.sdk_validation_message)
    .bind(sdk_validated_at)
    .bind("Phase 2 signed XML was generated by the authoritative Rust ZATCA engine, cryptographically stamped/validated by the official ZATCA SDK, and atomically committed by Rust.")
    .execute(&mut *tx)
    .await?;

    let mut metadata: Value = sequence.try_get("metadata")?;
    clear_pending_metadata(&mut metadata);
    sqlx::query(
        r#"
        UPDATE zatca_zatcaegssequence
        SET latest_invoice_hash=$3,
            latest_record_id=$4::uuid,
            latest_generated_at=NOW(),
            reservation_id=NULL, reservation_record_id=NULL,
            reservation_invoice_counter_value=NULL,
            reservation_previous_invoice_hash='', reservation_previous_counter_value=NULL,
            reservation_previous_record_id=NULL, reservation_started_at=NULL,
            reservation_expires_at=NULL, reservation_heartbeat_at=NULL,
            reservation_owner='', metadata=$5, updated_at=NOW()
        WHERE business_id=$1::uuid AND profile_id=$2::uuid
        "#,
    )
    .bind(&context.business_id)
    .bind(&context.profile_id)
    .bind(&processed.invoice_hash_sha256_hex)
    .bind(&context.record_id)
    .bind(&metadata)
    .execute(&mut *tx)
    .await?;

    let generated_at = docgen_zatca_evidence::generated_at(&context.canonical_payload).map_err(|e| OrchestrationError::Contract(e.to_string()))?;
    let issued_at = Some(context.document_issued_at.map_or(generated_at, |old| old.min(generated_at)));
    if context.invoice_profile == "simplified" {
        sqlx::query(
            r#"
            UPDATE documents_document
            SET is_locked=TRUE,
                status=CASE WHEN status='draft' THEN 'issued' ELSE status END,
                issued_at=COALESCE(issued_at, $2),
                updated_at=NOW()
            WHERE id=$1::uuid
            "#,
        )
        .bind(&context.document_id)
        .bind(generated_at)
        .execute(&mut *tx)
        .await?;
    } else {
        sqlx::query("UPDATE documents_document SET is_locked=TRUE, updated_at=NOW() WHERE id=$1::uuid")
            .bind(&context.document_id)
            .execute(&mut *tx)
            .await?;
    }

    let action = if context.invoice_profile == "standard" { "clearance" } else { "reporting" };
    let transport_job_type = if action == "clearance" { CLEARANCE_JOB_TYPE } else { REPORTING_JOB_TYPE };
    // Evidence must retain the exact environment, including live simulation.
    let queue_name = context.environment.as_str();
    let attempt_id = Uuid::new_v4();
    let transport_job_id = Uuid::new_v4();
    let outbox_id = Uuid::new_v4();
    let actor_id = payload.actor_id.as_deref().and_then(|value| value.parse::<i64>().ok());
    let review_hash = payload
        .pre_submit_review
        .get("review_hash")
        .and_then(Value::as_str)
        .unwrap_or("")
        .to_owned();
    let reporting_due_at = if action == "reporting" {
        Some(docgen_zatca_evidence::reporting_origin(&context.canonical_payload).map_err(|e|OrchestrationError::Contract(e.to_string()))?.min(issued_at.unwrap_or(generated_at)) + chrono::Duration::hours(24))
    } else {
        None
    };
    let request_payload = json!({
        "record_id": context.record_id,
        "profile_id": context.profile_id,
        "security_metadata": {
            "document_uuid": processed.document_uuid,
            "invoice_hash_sha256_base64": processed.invoice_hash_sha256_base64,
            "invoice_counter_value": reservation.invoice_counter_value,
            "previous_invoice_hash_sha256_hex": reservation.previous_invoice_hash,
        },
        "environment": context.environment,
        "transport_mode": context.transport_mode,
        "reporting_due_at": reporting_due_at.map(|value| value.to_rfc3339()),
        "submission_contract": {
            "version": 1,
            "action": action,
            "executor": "rust",
            "requires_official_cleared_xml_archive": action == "clearance",
            "zatca_sla_hours": if action == "reporting" { Some(24) } else { None },
        }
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
            $1, NOW(), NOW(), $2, $3, 1, $4, $5, $6::uuid, $7,
            'zatca_submission_attempt', $8, $9, '{}'::jsonb, 'pending', NOW(), 0,
            $10, '', NULL, NULL, 0, NULL, NULL, NULL, '', '', $11
        )
        "#,
    )
    .bind(transport_job_id)
    .bind(transport_job_type)
    .bind(format!("{}.{}", config.subject_prefix, transport_job_type))
    .bind(format!("zatca:{action}:{}:{}", context.record_id, processed.artifact_sha256))
    .bind(if action == "clearance" { 100_i16 } else { 90_i16 })
    .bind(&context.business_id)
    .bind(actor_id)
    .bind(attempt_id.to_string())
    .bind(json!({
        "contract_version": 1,
        "submission_attempt_id": attempt_id.to_string(),
        "record_id": context.record_id,
        "profile_id": context.profile_id,
        "action": action,
        "request_hash": processed.artifact_sha256,
        "expected_environment": context.environment,
    }))
    .bind(if action == "reporting" { 8_i16 } else { 5_i16 })
    .bind(json!({"zatca": true, "action": action, "environment": context.environment, "orchestration_run_id": context.run_id}))
    .execute(&mut *tx)
    .await?;

    sqlx::query(
        r#"
        INSERT INTO zatca_zatcasubmissionattempt (
            id, created_at, updated_at, business_id, record_id, action, status,
            queue_name, request_payload, response_payload, request_hash,
            response_hash, external_reference, error_message, remote_status,
            remote_message, remote_error_code, remote_severity, is_retryable,
            next_retry_at, http_status_code, retry_count, pre_submit_review,
            pre_submit_review_hash, pre_submit_confirmed_at, pre_submit_confirmed_by_id,
            production_confirmation_text, submitted_at, completed_at, created_by_id,
            metadata, transport_executor, transport_contract_version, engine_job_id
        ) VALUES (
            $1, NOW(), NOW(), $2::uuid, $3::uuid, $4, 'pending', $5,
            $6, '{}'::jsonb, $7, '', '', '', '', '', '', '', FALSE,
            NULL, NULL, 0, $8, $9, CASE WHEN $9 <> '' THEN NOW() ELSE NULL END,
            CASE WHEN $9 <> '' THEN $10 ELSE NULL END, $11, NOW(), NULL, $10,
            $12, 'rust', 1, $13
        )
        "#,
    )
    .bind(attempt_id)
    .bind(&context.business_id)
    .bind(&context.record_id)
    .bind(action)
    .bind(queue_name)
    .bind(&request_payload)
    .bind(&processed.artifact_sha256)
    .bind(&payload.pre_submit_review)
    .bind(&review_hash)
    .bind(actor_id)
    .bind(&payload.production_confirmation)
    .bind(json!({
        "invoice_counter_value": reservation.invoice_counter_value,
        "previous_invoice_hash": reservation.previous_invoice_hash,
        "reporting_due_at": reporting_due_at.map(|value| value.to_rfc3339()),
        "zatca_sla_hours": if action == "reporting" { Some(24) } else { None },
        "queue_name": queue_name,
        "rust_transport": true,
        "rust_orchestration": true,
        "orchestration_run_id": context.run_id,
    }))
    .bind(transport_job_id)
    .execute(&mut *tx)
    .await?;

    if action == "reporting" {
        let reporting_job_id = Uuid::new_v4();
        sqlx::query(
            r#"
            INSERT INTO zatca_zatcareportingjob (
                id, created_at, updated_at, business_id, record_id, status,
                first_due_at, next_attempt_at, last_attempt_id, attempt_count,
                last_error, metadata
            ) VALUES (
                $1, NOW(), NOW(), $2::uuid, $3::uuid, 'pending', $4, NOW(),
                NULL, 0, '', $5
            )
            ON CONFLICT (record_id) DO NOTHING
            "#,
        )
        .bind(reporting_job_id)
        .bind(&context.business_id)
        .bind(&context.record_id)
        .bind(reporting_due_at)
        .bind(json!({"sla_hours": 24, "rust_orchestration": true}))
        .execute(&mut *tx)
        .await?;
    }

    sqlx::query(
        r#"
        INSERT INTO engine_outboxevent (
            id, created_at, updated_at, job_id, event_type, subject, schema_version,
            aggregate_type, aggregate_id, payload, headers, priority, state,
            available_at, publish_attempts, max_publish_attempts, locked_by,
            locked_until, published_at, last_error
        ) VALUES (
            $1, NOW(), NOW(), $2, 'engine.job.requested.v1', $3, 1,
            'zatca_submission_attempt', $4, $5, '{}'::jsonb, $6, 'pending',
            NOW(), 0, 50, '', NULL, NULL, ''
        )
        "#,
    )
    .bind(outbox_id)
    .bind(transport_job_id)
    .bind(format!("{}.{}", config.subject_prefix, transport_job_type))
    .bind(attempt_id.to_string())
    .bind(json!({
        "schema_version": 1,
        "event_id": outbox_id.to_string(),
        "job_id": transport_job_id.to_string(),
        "job_type": transport_job_type,
    }))
    .bind(if action == "clearance" { 100_i16 } else { 90_i16 })
    .execute(&mut *tx)
    .await?;

    sqlx::query(
        r#"
        UPDATE zatca_zatcaorchestrationrun
        SET state='transport_queued', transport_attempt_id=$2,
            compliance_artifact_path=$3, compliance_artifact_hash=$4,
            compliance_result=$5, reservation_id=NULL,
            last_error_code='', last_error_message='', completed_at=NOW(), updated_at=NOW()
        WHERE id=$1::uuid
        "#,
    )
    .bind(&context.run_id)
    .bind(attempt_id)
    .bind(&processed.signed_xml_artifact_path)
    .bind(&processed.artifact_sha256)
    .bind(json!({
        "engine_version": processed.engine_version,
        "signing_trust": processed.signing_trust,
        "document_uuid": processed.document_uuid,
        "invoice_hash_sha256_hex": processed.invoice_hash_sha256_hex,
        "artifact_sha256": processed.artifact_sha256,
        "artifact_size_bytes": processed.artifact_size_bytes,
        "sdk_validation_status": processed.sdk_validation_status,
    }))
    .execute(&mut *tx)
    .await?;

    tx.commit().await?;
    Ok(FinalizationResult {
        orchestration_run_id: context.run_id.clone(),
        record_id: context.record_id.clone(),
        transport_attempt_id: attempt_id.to_string(),
        transport_job_id: transport_job_id.to_string(),
        state: "transport_queued",
        invoice_counter_value: reservation.invoice_counter_value,
        invoice_hash_sha256_hex: processed.invoice_hash_sha256_hex.clone(),
    })
}


pub async fn record_worker_error(
    pool: &PgPool,
    engine_job_id: &str,
    error_code: &str,
    error_message: &str,
) -> Result<(), sqlx::Error> {
    sqlx::query(
        r#"
        UPDATE zatca_zatcaorchestrationrun
        SET state = CASE WHEN state = 'manual_review' THEN state ELSE 'failed' END,
            last_error_code = $2,
            last_error_message = $3,
            completed_at = COALESCE(completed_at, NOW()),
            updated_at = NOW()
        WHERE engine_job_id = $1::uuid
          AND state NOT IN ('transport_queued', 'succeeded')
        "#,
    )
    .bind(engine_job_id)
    .bind(error_code)
    .bind(error_message)
    .execute(pool)
    .await?;
    Ok(())
}

fn set_pending_metadata(
    metadata: &mut Value,
    record_id: &str,
    icv: i64,
    previous_hash: &str,
    previous_counter: i64,
    previous_record_id: Option<&str>,
    reservation_id: &str,
    owner: &str,
    started_at: DateTime<Utc>,
    expires_at: DateTime<Utc>,
) {
    if !metadata.is_object() {
        *metadata = Value::Object(Map::new());
    }
    let map = metadata.as_object_mut().expect("metadata converted to object");
    map.insert("pending_record_id".into(), json!(record_id));
    map.insert("pending_invoice_counter_value".into(), json!(icv));
    map.insert("pending_previous_hash".into(), json!(previous_hash));
    map.insert("pending_previous_counter_value".into(), json!(previous_counter));
    map.insert("pending_previous_record_id".into(), json!(previous_record_id.unwrap_or("")));
    map.insert("pending_started_at".into(), json!(started_at.to_rfc3339()));
    map.insert("pending_expires_at".into(), json!(expires_at.to_rfc3339()));
    map.insert("pending_heartbeat_at".into(), json!(started_at.to_rfc3339()));
    map.insert("pending_reservation_id".into(), json!(reservation_id));
    map.insert("pending_owner".into(), json!(owner));
}

fn clear_pending_metadata(metadata: &mut Value) {
    if let Some(map) = metadata.as_object_mut() {
        for key in [
            "pending_record_id",
            "pending_invoice_counter_value",
            "pending_previous_hash",
            "pending_previous_counter_value",
            "pending_previous_record_id",
            "pending_started_at",
            "pending_expires_at",
            "pending_heartbeat_at",
            "pending_reservation_id",
            "pending_owner",
        ] {
            map.remove(key);
        }
    }
}

fn safe_artifact_path(root: &Path, relative: &str) -> Result<PathBuf, OrchestrationError> {
    let path = Path::new(relative);
    if path.is_absolute() || path.components().any(|part| matches!(part, Component::ParentDir | Component::RootDir | Component::Prefix(_))) {
        return Err(OrchestrationError::Artifact("compliance artifact path is unsafe".into()));
    }
    if !relative.replace('\\', "/").starts_with("runtime/") {
        return Err(OrchestrationError::Artifact("compliance artifact is outside the runtime ZATCA namespace".into()));
    }
    Ok(root.join(path))
}

async fn sha256_file(path: &Path, max_bytes: u64) -> Result<String, OrchestrationError> {
    let mut file = tokio::fs::File::open(path).await?;
    let mut hasher = Sha256::new();
    let mut total = 0_u64;
    let mut buffer = vec![0_u8; 64 * 1024];
    loop {
        let read = file.read(&mut buffer).await?;
        if read == 0 {
            break;
        }
        total += read as u64;
        if total > max_bytes {
            return Err(OrchestrationError::Artifact("compliance artifact exceeds configured maximum".into()));
        }
        hasher.update(&buffer[..read]);
    }
    Ok(format!("{:x}", hasher.finalize()))
}

fn sha256_hex(value: &[u8]) -> String {
    let mut hasher = Sha256::new();
    hasher.update(value);
    format!("{:x}", hasher.finalize())
}

fn env_bool(key: &'static str, default: bool) -> Result<bool, ConfigError> {
    match std::env::var(key) {
        Ok(value) => match value.trim().to_ascii_lowercase().as_str() {
            "1" | "true" | "yes" | "on" => Ok(true),
            "0" | "false" | "no" | "off" => Ok(false),
            _ => Err(ConfigError::Invalid { key, message: format!("unsupported boolean value {value:?}") }),
        },
        Err(_) => Ok(default),
    }
}

fn parse_u64(key: &'static str, default: u64, min: u64, max: u64) -> Result<u64, ConfigError> {
    let value = std::env::var(key).unwrap_or_else(|_| default.to_string());
    let parsed = value.parse::<u64>().map_err(|error| ConfigError::Invalid { key, message: error.to_string() })?;
    if parsed < min || parsed > max {
        return Err(ConfigError::Invalid { key, message: format!("must be between {min} and {max}") });
    }
    Ok(parsed)
}

#[cfg(test)]
mod signing_lifecycle_tests {
    use super::*;
    #[test]
    fn issuance_rejects_expiry_revocation_renewal_key_and_environment_races(){
        let now=Utc::now();
        let expected=SigningCredentialState{environment:"simulation".into(),transport_mode:"live".into(),active:true,enabled:true,status:"active".into(),generation:1,certificate:"certificate-1".into(),private_key:"key-1".into(),issued_at:Some(now-chrono::Duration::days(1)),expires_at:Some(now+chrono::Duration::days(1))};
        assert!(expected.unchanged(&expected,now));
        let mut due=expected.clone();due.status="renewal_due".into();
        assert!(due.usable(now));assert!(expected.unchanged(&due,now));
        assert!(!expected.unchanged(&expected,now+chrono::Duration::days(1)));
        for mutation in 0..8 {
            let mut current=expected.clone();
            match mutation{0=>current.status="revoked".into(),1=>current.generation+=1,2=>current.certificate="rotated".into(),3=>current.private_key="rotated".into(),4=>current.environment="production".into(),5=>current.active=false,6=>current.expires_at=None,_=>current.issued_at=Some(now+chrono::Duration::hours(1))}
            assert!(!expected.unchanged(&current,now),"mutation {mutation}");
        }
    }
}
