use docgen_jobs::{enqueue_transactional_job, TransactionalJobSpec};
use std::{path::PathBuf, time::Duration};

use base64::{engine::general_purpose::STANDARD, Engine as _};
use chrono::Utc;
use reqwest::{header, Client, StatusCode};
use serde::{Deserialize, Serialize};
use serde_json::{json, Map, Value};
use sha2::{Digest, Sha256};
use sqlx::{FromRow, PgPool, Postgres, Transaction};
use thiserror::Error;
use tracing::info;
use uuid::Uuid;
use docgen_zatca_secrets::ZatcaSecretStore;
use docgen_zatca_engine::gateway_response::{gateway_outcome, GatewayOutcome};

mod clearance_disabled;

pub const CLEARANCE_JOB_TYPE: &str = "zatca.transport.clearance.v1";
pub const REPORTING_JOB_TYPE: &str = "zatca.transport.reporting.v1";
const CONTRACT_VERSION: i64 = 1;
const REPORTING_MAX_AUTO_ATTEMPTS: i32 = 8;

#[derive(Debug, Clone)]
pub struct TransportConfig {
    pub allow_production: bool,
    pub sandbox_base_url: String,
    pub simulation_base_url: String,
    pub production_base_url: String,
    pub artifact_root: PathBuf,
    pub connect_timeout: Duration,
    pub request_timeout: Duration,
    pub verify_ssl: bool,
    pub user_agent: String,
    pub accept_version: String,
}

#[derive(Debug, Error)]
pub enum ConfigError {
    #[error("missing required environment variable {0}")]
    Missing(&'static str),
    #[error("invalid environment variable {key}: {message}")]
    Invalid { key: &'static str, message: String },
}

impl TransportConfig {
    pub fn from_env() -> Result<Self, ConfigError> {
        let allow_production = env_bool("ZATCA_PHASE2_ALLOW_LIVE_TRANSPORT", false)?;
        let verify_ssl = env_bool("ZATCA_PHASE2_VERIFY_SSL", true)?;
        if allow_production && !verify_ssl {
            return Err(ConfigError::Invalid {
                key: "ZATCA_PHASE2_VERIFY_SSL",
                message: "must be true when Rust production transport is allowed".into(),
            });
        }
        let connect_timeout = parse_u64("ZATCA_PHASE2_HTTP_CONNECT_TIMEOUT_SECONDS", 10, 1, 120)?;
        let request_timeout = parse_u64("ZATCA_PHASE2_HTTP_READ_TIMEOUT_SECONDS", 40, 1, 300)?;
        Ok(Self {
            allow_production,
            sandbox_base_url: std::env::var("ZATCA_PHASE2_SANDBOX_BASE_URL")
                .unwrap_or_else(|_| "https://gw-fatoora.zatca.gov.sa".into()),
            simulation_base_url: std::env::var("ZATCA_PHASE2_SIMULATION_BASE_URL")
                .unwrap_or_else(|_| "https://gw-fatoora.zatca.gov.sa".into()),
            production_base_url: std::env::var("ZATCA_PHASE2_PRODUCTION_BASE_URL").unwrap_or_default(),
            artifact_root: PathBuf::from(
                std::env::var("ZATCA_PHASE2_ARTIFACT_ROOT")
                    .unwrap_or_else(|_| "/app/media/zatca/xml".into()),
            ),
            connect_timeout: Duration::from_secs(connect_timeout),
            request_timeout: Duration::from_secs(request_timeout),
            verify_ssl,
            user_agent: std::env::var("ZATCA_PHASE2_USER_AGENT")
                .unwrap_or_else(|_| "docgen-zatca-rust/1.0".into()),
            accept_version: std::env::var("ZATCA_PHASE2_ACCEPT_VERSION")
                .unwrap_or_else(|_| "V2".into()),
        })
    }
}

#[derive(Clone)]
pub struct ZatcaTransportEngine {
    config: TransportConfig,
    client: Client,
    secrets: ZatcaSecretStore,
}

impl ZatcaTransportEngine {
    pub fn new(config: TransportConfig) -> Result<Self, TransportError> {
        let client = Client::builder()
            .redirect(reqwest::redirect::Policy::none())
            .connect_timeout(config.connect_timeout)
            .timeout(config.request_timeout)
            .pool_idle_timeout(Duration::from_secs(90))
            .pool_max_idle_per_host(8)
            .danger_accept_invalid_certs(!config.verify_ssl)
            .user_agent(config.user_agent.clone())
            .build()
            .map_err(TransportError::HttpClient)?;
        let secrets = ZatcaSecretStore::from_env().map_err(|e| TransportError::Credential(e.to_string()))?;
        Ok(Self { config, client, secrets })
    }

    pub async fn ready(&self) -> Result<(), TransportError> {
        self.secrets.ready().await.map_err(|e| TransportError::Credential(e.to_string()))
    }

    pub async fn execute(
        &self,
        pool: &PgPool,
        engine_job_id: &str,
        engine_attempt_number: i32,
        raw_job_payload: &str,
    ) -> Result<ExecutionResult, TransportError> {
        let payload: TransportJobPayload = serde_json::from_str(raw_job_payload)
            .map_err(TransportError::InvalidJobPayload)?;
        if payload.contract_version != CONTRACT_VERSION {
            return Err(TransportError::Contract(format!(
                "unsupported ZATCA transport contract version {}",
                payload.contract_version
            )));
        }
        if payload.action != "clearance" && payload.action != "reporting" {
            return Err(TransportError::Contract(format!(
                "unsupported ZATCA transport action {:?}", payload.action
            )));
        }
        let context = load_context(pool, engine_job_id, &payload).await?;
        validate_context(&self.config, pool, &context, &payload).await?;

        if context.attempt_status == "succeeded" {
            return Ok(ExecutionResult::Success(json!({
                "recovered": true,
                "submission_attempt_id": context.attempt_id,
                "status": "succeeded",
                "external_reference": context.external_reference,
            })));
        }
        if context.attempt_status == "rejected" {
            return Ok(ExecutionResult::Failure {
                code: "zatca_already_rejected",
                message: "The authoritative ZATCA submission attempt is already rejected; no duplicate transport was sent.".into(),
                result: json!({"submission_attempt_id": context.attempt_id, "status": "rejected"}),
            });
        }

        // A retained 303 is a durable instruction, not an unknown transmission.
        // Recover the transition without submitting the clearance request again.
        if let Some(exchange_id) = clearance_disabled::retained_instruction(pool, &context).await? {
            return clearance_disabled::queue_reporting(pool, &context, &exchange_id).await;
        }

        // If a previous worker persisted a successful remote response but crashed before
        // finalizing the aggregate state, recover from that exchange instead of sending
        // the invoice to ZATCA again. This closes the most important post-response crash window.
        if let Some(recovered) = load_prior_success_exchange(pool, engine_job_id, engine_attempt_number).await? {
            let http_status = StatusCode::from_u16(recovered.http_status_code as u16)
                .map_err(|_| TransportError::Contract("stored ZATCA exchange has an invalid HTTP status".into()))?;
            let classification = classification_from_exchange(&recovered, http_status, &payload.action);
            if !classification.ok {
                mark_attempt_ambiguous(pool, &context, "Stored exchange lacks verified ZATCA acceptance; reconcile the remote result before retrying.").await?;
                return Ok(ExecutionResult::Failure {
                    code: "zatca_recovered_response_unconfirmed",
                    message: "Stored exchange cannot establish ZATCA acceptance; manual reconciliation is required.".into(),
                    result: json!({"submission_attempt_id": context.attempt_id, "exchange_id": recovered.id, "status": "ambiguous"}),
                });
            }
            let artifact = if payload.action == "clearance" {
                let cleared_xml = extract_cleared_xml(&recovered.response_payload).ok_or_else(|| {
                    TransportError::Artifact(
                        "stored successful clearance exchange is missing the official cleared XML; manual reconciliation is required".into(),
                    )
                })?;
                Some(persist_cleared_xml(&self.config, &context, &cleared_xml).await?)
            } else {
                None
            };
            finalize_success(
                pool,
                &context,
                &recovered.response_payload,
                http_status,
                &recovered.external_reference,
                &classification,
                recovered.engine_attempt_number,
                artifact.as_ref(),
            )
            .await?;
            return Ok(ExecutionResult::Success(json!({
                "recovered": true,
                "submission_attempt_id": context.attempt_id,
                "exchange_id": recovered.id,
                "external_reference": recovered.external_reference,
                "remote_status": classification.remote_status,
            })));
        }

        // A worker that died before transmission is safe to retry. Close those prepared
        // exchange records explicitly so the audit trail shows no request was sent.
        abandon_prior_prepared_exchanges(pool, engine_job_id, engine_attempt_number).await?;

        // A prior exchange that reached `sending` but has no recorded response is not safe
        // to retransmit automatically. Mark it ambiguous and require reconciliation.
        if let Some(exchange_id) = find_ambiguous_prior_exchange(pool, engine_job_id, engine_attempt_number).await? {
            mark_exchange_ambiguous_recovery(
                pool,
                &exchange_id,
                "Worker terminated after ZATCA transmission started but before the response was durably recorded.",
            )
            .await?;
            mark_attempt_ambiguous(
                pool,
                &context,
                "A previous Rust worker exchange entered the sending state but never recorded a response. Automatic retransmission is blocked to avoid a duplicate ZATCA submission.",
            )
            .await?;
            return Ok(ExecutionResult::Failure {
                code: "zatca_previous_exchange_ambiguous",
                message: "Previous ZATCA transmission outcome is ambiguous; manual reconciliation is required before retry.".into(),
                result: json!({"submission_attempt_id": context.attempt_id, "exchange_id": exchange_id, "status": "ambiguous"}),
            });
        }

        let request_hash = sha256_hex(context.xml_content.as_bytes());
        if request_hash != context.request_hash || request_hash != payload.request_hash {
            return Err(TransportError::Contract(
                "signed XML hash no longer matches the queued transport contract".into(),
            ));
        }

        // All local/configuration validation happens before an exchange is created. A
        // credential/config error therefore cannot leave an audit row looking transmitted.
        let credentials = self.load_credentials(&context).await?;
        let security = extract_security_metadata(&context.attempt_request_payload)?;
        docgen_zatca_engine::verify_signed_xml_identity(context.xml_content.as_bytes(), &security.document_uuid, &security.invoice_hash)
            .map_err(|e| TransportError::Contract(e.to_string()))?;
        let url = self.submission_url(&context.environment, &payload.action)?;

        let exchange_id = create_exchange(
            pool,
            &context,
            engine_job_id,
            engine_attempt_number,
        )
        .await?;
        set_attempt_processing(pool, &context.attempt_id, engine_attempt_number).await?;
        let request_body = json!({
            "invoiceHash": security.invoice_hash,
            "uuid": security.document_uuid,
            "invoice": STANDARD.encode(context.xml_content.as_bytes()),
        });
        let authorization = STANDARD.encode(format!("{}:{}", credentials.csid, credentials.secret));

        mark_exchange_sending(pool, &exchange_id).await?;
        info!(
            submission_attempt_id = %context.attempt_id,
            engine_attempt_number,
            action = %payload.action,
            environment = %context.environment,
            "sending ZATCA transport exchange"
        );

        let response = self
            .client
            .post(url)
            .header(header::ACCEPT, "application/json")
            .header(header::ACCEPT_LANGUAGE, "en")
            .header(header::CONTENT_TYPE, "application/json")
            .header("Accept-Version", &self.config.accept_version)
            .header("Clearance-Status", if payload.action == "clearance" { "1" } else { "0" })
            .header("InvoiceHash", &security.invoice_hash)
            .header(header::AUTHORIZATION, format!("Basic {authorization}"))
            .json(&request_body)
            .send()
            .await;

        let response = match response {
            Ok(response) => response,
            Err(error) => {
                let kind = if error.is_timeout() {
                    "timeout_ambiguous"
                } else if error.is_connect() {
                    "connect_error"
                } else {
                    "request_error"
                };
                // A pure connection failure happened before a remote HTTP exchange was
                // established and is safe to retry. Any other send error may have happened
                // after bytes left the process, so require reconciliation rather than reposting.
                let retryable = error.is_connect() && !error.is_timeout();
                let ambiguous = !retryable;
                complete_exchange_error(pool, &exchange_id, kind, &error.to_string(), retryable, ambiguous).await?;
                if ambiguous {
                    mark_attempt_ambiguous(
                        pool,
                        &context,
                        "ZATCA request timed out after transmission started. The remote outcome is unknown, so automatic retransmission is blocked.",
                    )
                    .await?;
                    return Ok(ExecutionResult::Failure {
                        code: "zatca_transport_timeout_ambiguous",
                        message: "ZATCA request timed out with an ambiguous remote outcome; manual reconciliation is required.".into(),
                        result: json!({"submission_attempt_id": context.attempt_id, "exchange_id": exchange_id}),
                    });
                }
                let delay = compute_retry_delay(engine_attempt_number, None);
                finalize_transport_failure(
                    pool,
                    &context,
                    &exchange_id,
                    "transport_error",
                    &error.to_string(),
                    "",
                    "error",
                    retryable,
                    None,
                    None,
                    json!({}),
                    delay,
                )
                .await?;
                return Ok(if retryable {
                    ExecutionResult::Retry {
                        code: "zatca_connect_error",
                        message: error.to_string(),
                        retry_after_seconds: delay,
                        result: json!({"submission_attempt_id": context.attempt_id, "exchange_id": exchange_id}),
                    }
                } else {
                    ExecutionResult::Failure {
                        code: "zatca_request_error",
                        message: error.to_string(),
                        result: json!({"submission_attempt_id": context.attempt_id, "exchange_id": exchange_id}),
                    }
                });
            }
        };

        let http_status = response.status();
        let retry_after = response
            .headers()
            .get(header::RETRY_AFTER)
            .and_then(|value| value.to_str().ok())
            .and_then(parse_retry_after);
        let response_headers_request_id = response
            .headers()
            .get("x-request-id")
            .and_then(|value| value.to_str().ok())
            .unwrap_or("")
            .to_owned();
        let text = match response.text().await {
            Ok(text) => text,
            Err(error) => {
                let message = format!(
                    "ZATCA responded but the response body could not be read completely: {error}. "
                ) + "Automatic retransmission is blocked because the remote outcome cannot be reconstructed safely.";
                complete_exchange_error(pool, &exchange_id, "response_body_ambiguous", &message, false, true).await?;
                mark_attempt_ambiguous(pool, &context, &message).await?;
                return Ok(ExecutionResult::Failure {
                    code: "zatca_response_body_ambiguous",
                    message,
                    result: json!({"submission_attempt_id": context.attempt_id, "exchange_id": exchange_id}),
                });
            }
        };
        let response_payload = serde_json::from_str::<Value>(&text).unwrap_or_else(|_| {
            json!({"raw_text": truncate(&text, 65536)})
        });
        let classification = classify_response(&response_payload, http_status, retry_after, engine_attempt_number, &payload.action);
        let external_reference = external_reference(&response_payload, &response_headers_request_id);

        if clearance_disabled::is_instruction(http_status, &payload.action, &context.invoice_profile) {
            complete_exchange_response(pool, &exchange_id, http_status, &response_payload, &external_reference,
                "clearance_disabled", "ZATCA disabled clearance; reporting is required.", "CLEARANCE_DISABLED", "info", false, None, "failed").await?;
            return clearance_disabled::queue_reporting(pool, &context, &exchange_id).await;
        }

        if http_status == StatusCode::CONFLICT || (http_status.is_success() && gateway_outcome(&response_payload, &payload.action) == GatewayOutcome::Unconfirmed) {
            let message = "ZATCA returned an incomplete or unexpected response. Acceptance is unconfirmed; manual reconciliation is required before retrying.";
            complete_exchange_response(pool, &exchange_id, http_status, &response_payload, &external_reference,
                "unconfirmed", message, "ZATCA_RESPONSE_UNCONFIRMED", "error", false, retry_after, "ambiguous").await?;
            mark_attempt_ambiguous(pool, &context, message).await?;
            return Ok(ExecutionResult::Failure {
                code: "zatca_response_unconfirmed", message: message.into(),
                result: json!({"submission_attempt_id": context.attempt_id, "exchange_id": exchange_id, "status": "ambiguous"}),
            });
        }

        if classification.ok && payload.action == "clearance" {
            let cleared_xml = extract_cleared_xml(&response_payload);
            let identity = cleared_xml.as_ref().map(|xml| docgen_zatca_engine::verify_signed_xml_identity(xml.as_bytes(),
                &security.document_uuid, &security.invoice_hash));
            if !matches!(identity, Some(Ok(()))) {
                let message = "ZATCA reported clearance but the official cleared XML is missing or does not match the submitted invoice. Reconcile this response before retrying.";
                complete_exchange_response(pool, &exchange_id, http_status, &response_payload, &external_reference,
                    "clearance_unconfirmed", message, "CLEARED_XML_UNCONFIRMED", "error", false, retry_after, "ambiguous").await?;
                mark_attempt_ambiguous(pool, &context, message).await?;
                return Ok(ExecutionResult::Failure {
                    code: "zatca_cleared_xml_unconfirmed", message: message.into(),
                    result: json!({"submission_attempt_id": context.attempt_id, "exchange_id": exchange_id, "status":"ambiguous"}),
                });
            }
            let cleared_xml = cleared_xml.expect("checked above");

            // Persist the successful remote response before touching local artifact storage.
            // If artifact persistence or aggregate finalization crashes afterward, a later
            // worker can recover from this exchange without posting the invoice again.
            complete_exchange_response(
                pool,
                &exchange_id,
                http_status,
                &response_payload,
                &external_reference,
                &classification.remote_status,
                &classification.remote_message,
                &classification.error_code,
                &classification.severity,
                false,
                retry_after,
                "succeeded",
            )
            .await?;
            let artifact = persist_cleared_xml(&self.config, &context, &cleared_xml).await?;
            finalize_success(
                pool,
                &context,
                &response_payload,
                http_status,
                &external_reference,
                &classification,
                engine_attempt_number,
                Some(&artifact),
            )
            .await?;
            return Ok(ExecutionResult::Success(json!({
                "submission_attempt_id": context.attempt_id,
                "exchange_id": exchange_id,
                "external_reference": external_reference,
                "remote_status": classification.remote_status,
                "cleared_xml_artifact_path": artifact.relative_path,
            })));
        }

        complete_exchange_response(
            pool,
            &exchange_id,
            http_status,
            &response_payload,
            &external_reference,
            &classification.remote_status,
            &classification.remote_message,
            &classification.error_code,
            &classification.severity,
            classification.retryable,
            retry_after,
            if classification.ok { "succeeded" } else if classification.retryable { "failed" } else { "rejected" },
        )
        .await?;

        if classification.ok {
            finalize_success(
                pool,
                &context,
                &response_payload,
                http_status,
                &external_reference,
                &classification,
                engine_attempt_number,
                None,
            )
            .await?;
            return Ok(ExecutionResult::Success(json!({
                "submission_attempt_id": context.attempt_id,
                "exchange_id": exchange_id,
                "external_reference": external_reference,
                "remote_status": classification.remote_status,
            })));
        }

        let delay = compute_retry_delay(engine_attempt_number, retry_after);
        finalize_transport_failure(
            pool,
            &context,
            &exchange_id,
            &classification.remote_status,
            &classification.remote_message,
            &classification.error_code,
            &classification.severity,
            classification.retryable,
            Some(http_status.as_u16() as i32),
            Some(external_reference),
            response_payload,
            delay,
        )
        .await?;
        Ok(if classification.retryable {
            ExecutionResult::Retry {
                code: "zatca_remote_retryable",
                message: classification.remote_message,
                retry_after_seconds: delay,
                result: json!({"submission_attempt_id": context.attempt_id, "exchange_id": exchange_id}),
            }
        } else {
            ExecutionResult::Failure {
                code: "zatca_remote_rejected",
                message: classification.remote_message,
                result: json!({"submission_attempt_id": context.attempt_id, "exchange_id": exchange_id}),
            }
        })
    }

    fn submission_url(&self, environment: &str, action: &str) -> Result<String, TransportError> {
        let base = match environment {
            "sandbox" => &self.config.sandbox_base_url,
            "simulation" => &self.config.simulation_base_url,
            "production" => &self.config.production_base_url,
            other => return Err(TransportError::Contract(format!("unsupported ZATCA environment {other:?}"))),
        };
        if base.trim().is_empty() {
            return Err(TransportError::Configuration(format!(
                "no ZATCA base URL configured for environment {environment}"
            )));
        }
        if !self.config.verify_ssl || base.trim_end_matches('/') != "https://gw-fatoora.zatca.gov.sa" {
            return Err(TransportError::Configuration("live ZATCA requests require the official HTTPS FATOORA gateway with verified TLS".into()));
        }
        let path = match (environment, action) {
            ("simulation", "clearance") => "/e-invoicing/simulation/invoices/clearance/single",
            ("simulation", "reporting") => "/e-invoicing/simulation/invoices/reporting/single",
            ("production", "clearance") => "/e-invoicing/core/invoices/clearance/single",
            ("production", "reporting") => "/e-invoicing/core/invoices/reporting/single",
            ("sandbox", "clearance") => "/e-invoicing/developer-portal/invoices/clearance/single",
            ("sandbox", "reporting") => "/e-invoicing/developer-portal/invoices/reporting/single",
            _ => return Err(TransportError::Contract("unsupported ZATCA submission lane".into())),
        };
        Ok(format!("{}{}", base.trim_end_matches('/'), path))
    }

    async fn load_credentials(&self, context: &TransportContextRow) -> Result<Credentials, TransportError> {
        // Every environment has its own invoice credential. A Compliance CSID is
        // only for compliance checks, never clearance/reporting authentication.
        let (csid_ref, secret_ref) = (&context.production_csid_reference, &context.production_secret_reference);
        if csid_ref.trim().is_empty() || secret_ref.trim().is_empty() {
            return Err(TransportError::Credential("complete onboarding and obtain this environment's invoice credential first".into()));
        }
        Ok(Credentials {
            csid: self.read_local_secret(csid_ref).await?,
            secret: self.read_local_secret(secret_ref).await?,
        })
    }

    async fn read_local_secret(&self, reference: &str) -> Result<String, TransportError> {
        self.secrets.read(reference).await.map_err(|e| TransportError::Credential(e.to_string()))
    }
}

#[derive(Debug, Clone, Serialize)]
pub enum ExecutionResult {
    Success(Value),
    Retry {
        code: &'static str,
        message: String,
        retry_after_seconds: i64,
        result: Value,
    },
    Failure {
        code: &'static str,
        message: String,
        result: Value,
    },
}

#[derive(Debug, Error)]
pub enum TransportError {
    #[error("invalid ZATCA transport job payload: {0}")]
    InvalidJobPayload(#[from] serde_json::Error),
    #[error("ZATCA transport contract error: {0}")]
    Contract(String),
    #[error("ZATCA transport configuration error: {0}")]
    Configuration(String),
    #[error("ZATCA credential error: {0}")]
    Credential(String),
    #[error("database error: {0}")]
    Database(#[from] sqlx::Error),
    #[error("HTTP client initialization error: {0}")]
    HttpClient(reqwest::Error),
    #[error("artifact error: {0}")]
    Artifact(String),
}

impl TransportError {
    pub fn code(&self) -> &'static str {
        match self {
            Self::InvalidJobPayload(_) => "zatca_invalid_job_payload",
            Self::Contract(_) => "zatca_transport_contract_error",
            Self::Configuration(_) => "zatca_transport_configuration_error",
            Self::Credential(_) => "zatca_transport_credential_error",
            Self::Database(_) => "zatca_transport_database_error",
            Self::HttpClient(_) => "zatca_transport_http_client_error",
            Self::Artifact(_) => "zatca_transport_artifact_error",
        }
    }

    pub fn retryable(&self) -> bool {
        matches!(self, Self::Database(_) | Self::Artifact(_))
    }
}

pub async fn record_worker_error(
    pool: &PgPool,
    engine_job_id: &str,
    error_code: &str,
    error_message: &str,
) -> Result<(), TransportError> {
    let mut tx = pool.begin().await?;
    let row = sqlx::query_as::<_, (String, String)>(
        r#"
        SELECT attempt.record_id::text, attempt.action
        FROM zatca_zatcasubmissionattempt AS attempt
        WHERE attempt.engine_job_id=$1::uuid
          AND attempt.transport_executor='rust'
          AND attempt.record_id IS NOT NULL
        FOR UPDATE
        "#,
    )
    .bind(engine_job_id)
    .fetch_optional(&mut *tx)
    .await?;
    let Some((record_id, action)) = row else {
        tx.rollback().await?;
        return Ok(());
    };
    sqlx::query(
        r#"
        UPDATE zatca_zatcasubmissionattempt
        SET status='failed', completed_at=NOW(),
            error_message=LEFT($2,4000), remote_status='transport_preflight_failed',
            remote_message=LEFT($2,4000), remote_error_code=LEFT($3,120),
            remote_severity='error', is_retryable=FALSE, next_retry_at=NULL,
            updated_at=NOW(),
            metadata=COALESCE(metadata,'{}'::jsonb) || jsonb_build_object('rust_transport_preflight_failure',TRUE)
        WHERE engine_job_id=$1::uuid
          AND transport_executor='rust'
          AND status NOT IN ('succeeded','rejected')
        "#,
    )
    .bind(engine_job_id)
    .bind(error_message)
    .bind(error_code)
    .execute(&mut *tx)
    .await?;
    sqlx::query(
        r#"
        UPDATE zatca_zatcadocumentrecord
        SET compliance_status='phase2_failed', is_immutable=TRUE,
            locked_at=COALESCE(locked_at,NOW()),
            last_compliance_message=LEFT($2,4000), phase2_synced_at=NOW(), updated_at=NOW()
        WHERE id=$1::uuid
        "#,
    )
    .bind(&record_id)
    .bind(format!("Rust ZATCA transport could not start safely: {error_message}"))
    .execute(&mut *tx)
    .await?;
    if action == "reporting" {
        sqlx::query(
            r#"
            UPDATE zatca_zatcareportingjob
            SET status='failed', last_error=LEFT($2,4000), next_attempt_at=NULL, updated_at=NOW()
            WHERE record_id=$1::uuid
            "#,
        )
        .bind(&record_id)
        .bind(error_message)
        .execute(&mut *tx)
        .await?;
    }
    update_orchestration_run_for_attempt(
        &mut tx, engine_job_id, "transport_failed", error_code, error_message,
    )
    .await?;
    tx.commit().await?;
    Ok(())
}

#[derive(Debug, Deserialize)]
struct TransportJobPayload {
    contract_version: i64,
    submission_attempt_id: String,
    record_id: String,
    profile_id: String,
    action: String,
    request_hash: String,
    expected_environment: String,
}

#[derive(Debug, FromRow)]
struct TransportContextRow {
    attempt_id: String,
    attempt_status: String,
    attempt_action: String,
    request_hash: String,
    attempt_request_payload: Value,
    transport_executor: String,
    transport_contract_version: i16,
    engine_job_id: String,
    pre_submit_review_hash: String,
    pre_submit_confirmed_at: Option<chrono::DateTime<Utc>>,
    external_reference: String,
    record_id: String,
    business_id: String,
    document_id: String,
    record_profile_id: String,
    xml_content: String,
    sdk_validation_status: String,
    sdk_validated_at: Option<chrono::DateTime<Utc>>,
    record_immutable: bool,
    invoice_profile: String,
    environment: String,
    transport_mode: String,
    profile_phase2_enabled: bool,
    profile_is_active: bool,
    csid_reference: String,
    secret_reference: String,
    production_csid_reference: String,
    production_secret_reference: String,
    production_credential_status: String,
    certificate_expires_at: Option<chrono::DateTime<Utc>>,
}

#[derive(Debug, FromRow)]
struct RecoveredExchangeRow {
    id: String,
    engine_attempt_number: i32,
    http_status_code: i32,
    response_payload: Value,
    external_reference: String,
    remote_status: String,
    remote_message: String,
    remote_error_code: String,
    remote_severity: String,
}

#[derive(Debug)]
struct Credentials {
    csid: String,
    secret: String,
}

#[derive(Debug)]
struct SecurityMetadata {
    invoice_hash: String,
    document_uuid: String,
}

#[derive(Debug)]
struct Classification {
    ok: bool,
    remote_status: String,
    remote_message: String,
    error_code: String,
    severity: String,
    retryable: bool,
}

#[derive(Debug)]
struct ClearedArtifact {
    relative_path: String,
    xml: String,
    sha256_hex: String,
}

fn classification_from_exchange(exchange: &RecoveredExchangeRow, status: StatusCode, action: &str) -> Classification {
    let fallback = classify_response(
        &exchange.response_payload,
        status,
        None,
        exchange.engine_attempt_number,
        action,
    );
    Classification {
        ok: fallback.ok && exchange.remote_severity != "error",
        remote_status: if exchange.remote_status.trim().is_empty() {
            fallback.remote_status
        } else {
            exchange.remote_status.clone()
        },
        remote_message: if exchange.remote_message.trim().is_empty() {
            fallback.remote_message
        } else {
            exchange.remote_message.clone()
        },
        error_code: if exchange.remote_error_code.trim().is_empty() {
            fallback.error_code
        } else {
            exchange.remote_error_code.clone()
        },
        severity: if exchange.remote_severity.trim().is_empty() {
            fallback.severity
        } else {
            exchange.remote_severity.clone()
        },
        retryable: false,
    }
}

async fn load_context(
    pool: &PgPool,
    engine_job_id: &str,
    payload: &TransportJobPayload,
) -> Result<TransportContextRow, TransportError> {
    let row = sqlx::query_as::<_, TransportContextRow>(
        r#"
        SELECT
            attempt.id::text AS attempt_id,
            attempt.status AS attempt_status,
            attempt.action AS attempt_action,
            attempt.request_hash,
            attempt.request_payload AS attempt_request_payload,
            attempt.transport_executor,
            attempt.transport_contract_version::smallint AS transport_contract_version,
            attempt.engine_job_id::text AS engine_job_id,
            attempt.pre_submit_review_hash,
            attempt.pre_submit_confirmed_at,
            attempt.external_reference,
            record.id::text AS record_id,
            record.business_id::text AS business_id,
            record.document_id::text AS document_id,
            record.integration_profile_id::text AS record_profile_id,
            record.xml_content,
            record.sdk_validation_status,
            record.sdk_validated_at,
            record.is_immutable AS record_immutable,
            record.invoice_profile,
            profile.environment,
            profile.transport_mode,
            profile.phase2_enabled AS profile_phase2_enabled,
            profile.is_active AS profile_is_active,
            profile.csid_reference,
            profile.secret_reference,
            profile.production_csid_reference,
            profile.production_secret_reference,
            profile.production_credential_status,
            profile.certificate_expires_at
        FROM zatca_zatcasubmissionattempt AS attempt
        JOIN zatca_zatcadocumentrecord AS record ON record.id = attempt.record_id
        JOIN zatca_zatcaintegrationprofile AS profile ON profile.id = record.integration_profile_id
        WHERE attempt.id = $1::uuid
          AND attempt.engine_job_id = $2::uuid
          AND record.id = $3::uuid
          AND profile.id = $4::uuid
        "#,
    )
    .bind(&payload.submission_attempt_id)
    .bind(engine_job_id)
    .bind(&payload.record_id)
    .bind(&payload.profile_id)
    .fetch_optional(pool)
    .await?
    .ok_or_else(|| TransportError::Contract("queued ZATCA transport objects no longer match authoritative database state".into()))?;
    Ok(row)
}

async fn validate_context(
    config: &TransportConfig,
    pool: &PgPool,
    context: &TransportContextRow,
    payload: &TransportJobPayload,
) -> Result<(), TransportError> {
    if context.transport_executor != "rust" || i64::from(context.transport_contract_version) != CONTRACT_VERSION {
        return Err(TransportError::Contract("submission attempt is not owned by the Rust transport contract".into()));
    }
    if context.attempt_action != payload.action {
        return Err(TransportError::Contract("submission attempt action differs from the queued action".into()));
    }
    if context.environment != payload.expected_environment {
        return Err(TransportError::Contract("profile environment changed after transport enqueue".into()));
    }
    if context.transport_mode != "live" || !context.profile_phase2_enabled || !context.profile_is_active {
        return Err(TransportError::Contract("ZATCA profile is no longer active for live Phase 2 transport".into()));
    }
    if context.xml_content.trim().is_empty() {
        return Err(TransportError::Contract("signed XML evidence is missing from the ZATCA record".into()));
    }
    if context.sdk_validation_status != "passed" || context.sdk_validated_at.is_none() || !context.record_immutable {
        return Err(TransportError::Contract("immutable signed XML with successful official SDK validation is required before transport".into()));
    }
    let sdk_required = sqlx::query_scalar::<_, bool>(r#"
        SELECT EXISTS (SELECT 1 FROM zatca_zatcaphase2runtimecontrol
        WHERE is_active=TRUE AND phase2_enabled=TRUE AND require_sdk_validation=TRUE)
    "#).fetch_one(pool).await?;
    if !sdk_required {
        return Err(TransportError::Contract("active runtime control must require official SDK validation in every live lane".into()));
    }
    if context.record_profile_id != payload.profile_id {
        return Err(TransportError::Contract("ZATCA record profile changed after transport enqueue".into()));
    }
    if context.invoice_profile == "standard" && payload.action == "reporting"
        && !clearance_disabled::reporting_has_instruction(pool, context).await? {
        return Err(TransportError::Contract("standard reporting requires a retained ZATCA clearance-disabled instruction".into()));
    }
    // Invoice credentials and validity are required in the selected environment,
    // including simulation. Compliance credentials cannot satisfy this gate.
    if !matches!(context.production_credential_status.as_str(), "active" | "renewal_due") {
        return Err(TransportError::Contract(format!("invoice credential state {} blocks live ZATCA transport", context.production_credential_status)));
    }
        let expires_at = context.certificate_expires_at.ok_or_else(|| TransportError::Contract(
            "Production CSID certificate expiry metadata is missing; live transport is blocked until the credential lifecycle is refreshed".into(),
        ))?;
        if expires_at <= Utc::now() {
            return Err(TransportError::Contract("Production CSID certificate is expired; renewal is required before live transport".into()));
        }
    if context.environment == "production" {
        if !config.allow_production {
            return Err(TransportError::Configuration(
                "Production ZATCA transport is disabled by ZATCA_PHASE2_ALLOW_LIVE_TRANSPORT".into(),
            ));
        }
        if context.pre_submit_review_hash.trim().is_empty() || context.pre_submit_confirmed_at.is_none() {
            return Err(TransportError::Contract("production transport is missing its pre-submit confirmation evidence".into()));
        }
        let runtime_ok = sqlx::query_scalar::<_, bool>(
            r#"
            SELECT EXISTS (
                SELECT 1
                FROM zatca_zatcaphase2runtimecontrol
                WHERE is_active = TRUE
                  AND phase2_enabled = TRUE
                  AND runtime_mode = 'production'
                  AND allow_live_transport = TRUE
            )
            "#,
        )
        .fetch_one(pool)
        .await?;
        if !runtime_ok {
            return Err(TransportError::Contract("active Django Phase 2 runtime control no longer permits production live transport".into()));
        }
        let approval_ok = sqlx::query_scalar::<_, bool>(
            r#"
            SELECT EXISTS (
                SELECT 1
                FROM zatca_zatcaproductioncutoverapproval
                WHERE profile_id = $1::uuid
                  AND status = 'approved'
                  AND revoked_at IS NULL
            )
            "#,
        )
        .bind(&payload.profile_id)
        .fetch_one(pool)
        .await?;
        if !approval_ok {
            return Err(TransportError::Contract("production cutover approval is no longer active".into()));
        }
    }
    Ok(())
}

async fn load_prior_success_exchange(
    pool: &PgPool,
    engine_job_id: &str,
    current_attempt: i32,
) -> Result<Option<RecoveredExchangeRow>, TransportError> {
    let row = sqlx::query_as::<_, RecoveredExchangeRow>(
        r#"
        SELECT
            id::text AS id,
            engine_attempt_number::int AS engine_attempt_number,
            http_status_code::int AS http_status_code,
            response_payload,
            external_reference,
            remote_status,
            remote_message,
            remote_error_code,
            remote_severity
        FROM zatca_zatcatransportexchange
        WHERE engine_job_id = $1::uuid
          AND engine_attempt_number < $2
          AND state = 'succeeded'
          AND completed_at IS NOT NULL
          AND http_status_code BETWEEN 200 AND 299
        ORDER BY engine_attempt_number DESC
        LIMIT 1
        "#,
    )
    .bind(engine_job_id)
    .bind(current_attempt)
    .fetch_optional(pool)
    .await?;
    Ok(row)
}

async fn abandon_prior_prepared_exchanges(
    pool: &PgPool,
    engine_job_id: &str,
    current_attempt: i32,
) -> Result<(), TransportError> {
    sqlx::query(
        r#"
        UPDATE zatca_zatcatransportexchange
        SET state='abandoned',
            completed_at=NOW(),
            retryable=TRUE,
            error_kind='worker_crash_before_send',
            error_message='Worker terminated before the ZATCA exchange entered the sending state; no remote POST was initiated.',
            remote_status='not_sent',
            remote_message='Previous worker attempt ended before transmission.',
            remote_severity='warning',
            updated_at=NOW()
        WHERE engine_job_id=$1::uuid
          AND engine_attempt_number < $2
          AND state='prepared'
          AND completed_at IS NULL
        "#,
    )
    .bind(engine_job_id)
    .bind(current_attempt)
    .execute(pool)
    .await?;
    Ok(())
}

async fn find_ambiguous_prior_exchange(
    pool: &PgPool,
    engine_job_id: &str,
    current_attempt: i32,
) -> Result<Option<String>, TransportError> {
    let row = sqlx::query_scalar::<_, String>(
        r#"
        SELECT id::text
        FROM zatca_zatcatransportexchange
        WHERE engine_job_id = $1::uuid
          AND engine_attempt_number < $2
          AND state = 'sending'
          AND completed_at IS NULL
        ORDER BY engine_attempt_number DESC
        LIMIT 1
        "#,
    )
    .bind(engine_job_id)
    .bind(current_attempt)
    .fetch_optional(pool)
    .await?;
    Ok(row)
}

async fn mark_exchange_ambiguous_recovery(
    pool: &PgPool,
    exchange_id: &str,
    message: &str,
) -> Result<(), TransportError> {
    sqlx::query(
        r#"
        UPDATE zatca_zatcatransportexchange
        SET state='ambiguous',
            completed_at=NOW(),
            retryable=FALSE,
            error_kind='worker_crash_after_send',
            error_message=LEFT($2,4000),
            remote_status='transport_ambiguous',
            remote_message=LEFT($2,4000),
            remote_error_code='TRANSPORT_AMBIGUOUS',
            remote_severity='error',
            updated_at=NOW()
        WHERE id=$1::uuid
          AND state='sending'
          AND completed_at IS NULL
        "#,
    )
    .bind(exchange_id)
    .bind(message)
    .execute(pool)
    .await?;
    Ok(())
}

async fn create_exchange(
    pool: &PgPool,
    context: &TransportContextRow,
    engine_job_id: &str,
    engine_attempt_number: i32,
) -> Result<String, TransportError> {
    let id = Uuid::new_v4().to_string();
    sqlx::query(
        r#"
        INSERT INTO zatca_zatcatransportexchange (
            id, created_at, updated_at, submission_attempt_id, engine_job_id,
            engine_attempt_number, state, action, environment, request_hash,
            started_at, completed_at, http_status_code, response_payload,
            response_hash, external_reference, remote_status, remote_message,
            remote_error_code, remote_severity, retryable, retry_after_seconds,
            error_kind, error_message, metadata
        ) VALUES (
            $1::uuid, NOW(), NOW(), $2::uuid, $3::uuid,
            $4, 'prepared', $5, $6, $7,
            NOW(), NULL, NULL, '{}'::jsonb,
            '', '', '', '', '', '', FALSE, NULL,
            '', '', jsonb_build_object('executor', 'rust', 'contract_version', 1)
        )
        "#,
    )
    .bind(&id)
    .bind(&context.attempt_id)
    .bind(engine_job_id)
    .bind(engine_attempt_number)
    .bind(&context.attempt_action)
    .bind(&context.environment)
    .bind(&context.request_hash)
    .execute(pool)
    .await?;
    Ok(id)
}

async fn mark_exchange_sending(pool: &PgPool, exchange_id: &str) -> Result<(), TransportError> {
    sqlx::query("UPDATE zatca_zatcatransportexchange SET state='sending', updated_at=NOW() WHERE id=$1::uuid AND state='prepared'")
        .bind(exchange_id)
        .execute(pool)
        .await?;
    Ok(())
}

async fn set_attempt_processing(pool: &PgPool, attempt_id: &str, engine_attempt_number: i32) -> Result<(), TransportError> {
    sqlx::query(
        r#"
        UPDATE zatca_zatcasubmissionattempt
        SET status='processing',
            completed_at=NULL,
            retry_count=GREATEST(retry_count, $2 - 1),
            error_message='',
            updated_at=NOW()
        WHERE id=$1::uuid
          AND transport_executor='rust'
          AND status IN ('pending','failed','processing')
        "#,
    )
    .bind(attempt_id)
    .bind(engine_attempt_number)
    .execute(pool)
    .await?;
    Ok(())
}

async fn complete_exchange_error(
    pool: &PgPool,
    exchange_id: &str,
    kind: &str,
    message: &str,
    retryable: bool,
    ambiguous: bool,
) -> Result<(), TransportError> {
    sqlx::query(
        r#"
        UPDATE zatca_zatcatransportexchange
        SET state=$2,
            completed_at=NOW(),
            retryable=$3,
            error_kind=$4,
            error_message=LEFT($5, 4000),
            remote_status=CASE WHEN $2='ambiguous' THEN 'transport_ambiguous' ELSE 'transport_error' END,
            remote_message=LEFT($5, 4000),
            remote_severity='error',
            updated_at=NOW()
        WHERE id=$1::uuid
        "#,
    )
    .bind(exchange_id)
    .bind(if ambiguous { "ambiguous" } else { "failed" })
    .bind(retryable)
    .bind(kind)
    .bind(message)
    .execute(pool)
    .await?;
    Ok(())
}

#[allow(clippy::too_many_arguments)]
async fn complete_exchange_response(
    pool: &PgPool,
    exchange_id: &str,
    http_status: StatusCode,
    payload: &Value,
    external_reference: &str,
    remote_status: &str,
    remote_message: &str,
    error_code: &str,
    severity: &str,
    retryable: bool,
    retry_after_seconds: Option<i64>,
    state: &str,
) -> Result<(), TransportError> {
    let serialized = serde_json::to_string(payload).unwrap_or_else(|_| "{}".into());
    let response_hash = sha256_hex(serialized.as_bytes());
    sqlx::query(
        r#"
        UPDATE zatca_zatcatransportexchange
        SET state=$2,
            completed_at=NOW(),
            http_status_code=$3,
            response_payload=$4::jsonb,
            response_hash=$5,
            external_reference=LEFT($6,255),
            remote_status=LEFT($7,64),
            remote_message=LEFT($8,4000),
            remote_error_code=LEFT($9,120),
            remote_severity=LEFT($10,16),
            retryable=$11,
            retry_after_seconds=$12,
            updated_at=NOW()
        WHERE id=$1::uuid
        "#,
    )
    .bind(exchange_id)
    .bind(state)
    .bind(i32::from(http_status.as_u16()))
    .bind(serialized)
    .bind(response_hash)
    .bind(external_reference)
    .bind(remote_status)
    .bind(remote_message)
    .bind(error_code)
    .bind(severity)
    .bind(retryable)
    .bind(retry_after_seconds)
    .execute(pool)
    .await?;
    Ok(())
}

async fn mark_attempt_ambiguous(pool: &PgPool, context: &TransportContextRow, message: &str) -> Result<(), TransportError> {
    let mut tx = pool.begin().await?;
    sqlx::query(
        r#"
        UPDATE zatca_zatcasubmissionattempt
        SET status='failed', completed_at=NOW(), error_message=LEFT($2,4000),
            remote_status='transport_ambiguous', remote_message=LEFT($2,4000),
            remote_error_code='TRANSPORT_AMBIGUOUS', remote_severity='error',
            is_retryable=FALSE, next_retry_at=NULL, updated_at=NOW(),
            metadata=COALESCE(metadata,'{}'::jsonb) || jsonb_build_object('rust_transport_ambiguous', TRUE)
        WHERE id=$1::uuid
        "#,
    )
    .bind(&context.attempt_id)
    .bind(message)
    .execute(&mut *tx)
    .await?;
    update_record_failure(&mut tx, context, "phase2_failed", message, "").await?;
    if context.attempt_action == "reporting" {
        update_reporting_job(&mut tx, context, "failed", message, false, None).await?;
    }
    update_orchestration_run_for_attempt(
        &mut tx, &context.engine_job_id, "manual_review", "TRANSPORT_AMBIGUOUS", message,
    )
    .await?;
    tx.commit().await?;
    Ok(())
}

#[allow(clippy::too_many_arguments)]
async fn finalize_transport_failure(
    pool: &PgPool,
    context: &TransportContextRow,
    _exchange_id: &str,
    remote_status: &str,
    remote_message: &str,
    error_code: &str,
    severity: &str,
    retryable: bool,
    http_status_code: Option<i32>,
    external_reference: Option<String>,
    response_payload: Value,
    retry_delay_seconds: i64,
) -> Result<(), TransportError> {
    let mut tx = pool.begin().await?;
    let serialized = serde_json::to_string(&response_payload).unwrap_or_else(|_| "{}".into());
    let response_hash = sha256_hex(serialized.as_bytes());
    let status = if retryable { "failed" } else { "rejected" };
    sqlx::query(
        r#"
        UPDATE zatca_zatcasubmissionattempt
        SET status=$2,
            http_status_code=$3,
            response_payload=$4::jsonb,
            response_hash=$5,
            external_reference=LEFT($6,255),
            error_message=LEFT($7,4000),
            remote_status=LEFT($8,64),
            remote_message=LEFT($7,4000),
            remote_error_code=LEFT($9,120),
            remote_severity=LEFT($10,16),
            is_retryable=$11,
            next_retry_at=CASE WHEN $11 THEN NOW() + ($12::bigint * INTERVAL '1 second') ELSE NULL END,
            completed_at=NOW(),
            updated_at=NOW(),
            metadata=COALESCE(metadata,'{}'::jsonb) || jsonb_build_object(
                'rust_transport', TRUE,
                'transport_classification', jsonb_build_object(
                    'remote_status',$8,'remote_message',$7,'error_code',$9,'severity',$10,
                    'retryable',$11,'retry_after_seconds',$12
                )
            )
        WHERE id=$1::uuid
        "#,
    )
    .bind(&context.attempt_id)
    .bind(status)
    .bind(http_status_code)
    .bind(serialized)
    .bind(response_hash)
    .bind(external_reference.as_deref().unwrap_or(""))
    .bind(remote_message)
    .bind(remote_status)
    .bind(error_code)
    .bind(severity)
    .bind(retryable)
    .bind(retry_delay_seconds)
    .execute(&mut *tx)
    .await?;
    let message = if retryable {
        format!("Live ZATCA {} failed at transport level: {}. Retry is scheduled automatically.", context.attempt_action, remote_message)
    } else {
        format!("Live ZATCA {} rejected or requires manual review: {}", context.attempt_action, remote_message)
    };
    update_record_failure(
        &mut tx,
        context,
        if retryable { "phase2_failed" } else { "phase2_rejected" },
        &message,
        external_reference.as_deref().unwrap_or(""),
    )
    .await?;
    if context.attempt_action == "reporting" {
        update_reporting_job(
            &mut tx,
            context,
            status,
            remote_message,
            retryable,
            if retryable { Some(retry_delay_seconds) } else { None },
        )
        .await?;
    }
    if !retryable {
        update_orchestration_run_for_attempt(
            &mut tx, &context.engine_job_id, "transport_failed", error_code, remote_message,
        )
        .await?;
    }
    tx.commit().await?;
    Ok(())
}

async fn finalize_success(
    pool: &PgPool,
    context: &TransportContextRow,
    response_payload: &Value,
    http_status: StatusCode,
    external_reference: &str,
    classification: &Classification,
    engine_attempt_number: i32,
    cleared: Option<&ClearedArtifact>,
) -> Result<(), TransportError> {
    let mut tx = pool.begin().await?;
    let serialized = serde_json::to_string(response_payload).unwrap_or_else(|_| "{}".into());
    let response_hash = sha256_hex(serialized.as_bytes());
    sqlx::query(
        r#"
        UPDATE zatca_zatcasubmissionattempt
        SET status='succeeded',
            http_status_code=$2,
            response_payload=$3::jsonb,
            response_hash=$4,
            external_reference=LEFT($5,255),
            error_message='',
            remote_status=LEFT($6,64),
            remote_message=LEFT($7,4000),
            remote_error_code=LEFT($8,120),
            remote_severity=LEFT($9,16),
            is_retryable=FALSE,
            next_retry_at=NULL,
            retry_count=GREATEST(retry_count, $10 - 1),
            completed_at=NOW(),
            updated_at=NOW(),
            metadata=COALESCE(metadata,'{}'::jsonb) || jsonb_build_object('rust_transport', TRUE)
        WHERE id=$1::uuid
        "#,
    )
    .bind(&context.attempt_id)
    .bind(i32::from(http_status.as_u16()))
    .bind(serialized)
    .bind(response_hash)
    .bind(external_reference)
    .bind(&classification.remote_status)
    .bind(&classification.remote_message)
    .bind(&classification.error_code)
    .bind(&classification.severity)
    .bind(engine_attempt_number)
    .execute(&mut *tx)
    .await?;

    if let Some(cleared) = cleared {
        sqlx::query(
            r#"
            UPDATE zatca_zatcadocumentrecord
            SET compliance_status='phase2_accepted', is_immutable=TRUE,
                locked_at=COALESCE(locked_at,NOW()),
                last_submission_reference=LEFT($2,255),
                last_compliance_message='Live Phase 2 clearance accepted by remote API and official cleared XML archived.',
                phase2_synced_at=NOW(),
                cleared_xml_content=$3,
                cleared_xml_artifact_path=$4,
                qr_code_base64=$6,
                official_xml_hash=$5,
                updated_at=NOW()
            WHERE id=$1::uuid
            "#,
        )
        .bind(&context.record_id)
        .bind(external_reference)
        .bind(&cleared.xml)
        .bind(&cleared.relative_path)
        .bind(&cleared.sha256_hex)
        .bind(docgen_zatca_engine::signed_xml_qr(cleared.xml.as_bytes()).map_err(|e|TransportError::Artifact(e.to_string()))?)
        .execute(&mut *tx)
        .await?;
        sqlx::query(
            r#"
            UPDATE documents_document
            SET is_locked=TRUE,
                status=CASE WHEN status='draft' THEN 'issued' ELSE status END,
                issued_at=CASE WHEN issued_at IS NULL THEN NOW() ELSE issued_at END,
                updated_at=NOW()
            WHERE id=$1::uuid
            "#,
        )
        .bind(&context.document_id)
        .execute(&mut *tx)
        .await?;
    } else {
        sqlx::query(
            r#"
            UPDATE zatca_zatcadocumentrecord
            SET compliance_status='phase2_accepted', is_immutable=TRUE,
                locked_at=COALESCE(locked_at,NOW()),
                last_submission_reference=LEFT($2,255),
                last_compliance_message='Live Phase 2 reporting accepted by remote API.',
                phase2_synced_at=NOW(), updated_at=NOW()
            WHERE id=$1::uuid
            "#,
        )
        .bind(&context.record_id)
        .bind(external_reference)
        .execute(&mut *tx)
        .await?;
    }
    if context.attempt_action == "reporting" {
        update_reporting_job(&mut tx, context, "succeeded", "", false, None).await?;
        reconcile_technical_replacement(&mut tx, context).await?;
        if context.invoice_profile == "standard" {
            sqlx::query(r#"
                UPDATE documents_document SET is_locked=TRUE,
                  status=CASE WHEN status='draft' THEN 'issued' ELSE status END,
                  issued_at=COALESCE(issued_at,NOW()),updated_at=NOW(),
                  metadata=COALESCE(metadata,'{}'::jsonb)||'{"zatca_clearance_disabled_reported":true}'::jsonb
                WHERE id=$1::uuid
            "#).bind(&context.document_id).execute(&mut *tx).await?;
        }
    }
    update_orchestration_run_for_attempt(
        &mut tx, &context.engine_job_id, "succeeded", "", "",
    )
    .await?;

    tx.commit().await?;
    Ok(())
}

async fn update_orchestration_run_for_attempt(
    tx: &mut Transaction<'_, Postgres>,
    transport_engine_job_id: &str,
    state: &str,
    error_code: &str,
    error_message: &str,
) -> Result<(), TransportError> {
    sqlx::query(
        r#"
        UPDATE zatca_zatcaorchestrationrun AS run
        SET state=$2,
            last_error_code=LEFT($3,128),
            last_error_message=LEFT($4,4000),
            completed_at=NOW(),
            updated_at=NOW()
        FROM zatca_zatcasubmissionattempt AS attempt
        WHERE attempt.engine_job_id=$1::uuid
          AND run.transport_attempt_id=attempt.id
        "#,
    )
    .bind(transport_engine_job_id)
    .bind(state)
    .bind(error_code)
    .bind(error_message)
    .execute(&mut **tx)
    .await?;
    Ok(())
}

async fn update_record_failure(
    tx: &mut Transaction<'_, Postgres>,
    context: &TransportContextRow,
    compliance_status: &str,
    message: &str,
    external_reference: &str,
) -> Result<(), TransportError> {
    sqlx::query(
        r#"
        UPDATE zatca_zatcadocumentrecord
        SET compliance_status=$2, is_immutable=TRUE,
            locked_at=COALESCE(locked_at,NOW()),
            last_submission_reference=CASE WHEN $4='' THEN last_submission_reference ELSE LEFT($4,255) END,
            last_compliance_message=LEFT($3,4000),
            phase2_synced_at=NOW(), updated_at=NOW()
        WHERE id=$1::uuid
        "#,
    )
    .bind(&context.record_id)
    .bind(compliance_status)
    .bind(message)
    .bind(external_reference)
    .execute(&mut **tx)
    .await?;
    Ok(())
}

async fn update_reporting_job(
    tx: &mut Transaction<'_, Postgres>,
    context: &TransportContextRow,
    status: &str,
    last_error: &str,
    retryable: bool,
    retry_delay_seconds: Option<i64>,
) -> Result<(), TransportError> {
    let next_delay = retry_delay_seconds.unwrap_or(0);
    sqlx::query(
        r#"
        UPDATE zatca_zatcareportingjob
        SET last_attempt_id=$2::uuid,
            attempt_count=attempt_count + 1,
            status=$3,
            last_error=LEFT($4,4000),
            next_attempt_at=CASE
                WHEN $5 AND attempt_count + 1 < $7 THEN NOW() + ($6::bigint * INTERVAL '1 second')
                ELSE NULL
            END,
            metadata=COALESCE(metadata,'{}'::jsonb) || jsonb_build_object(
                'last_transport', jsonb_build_object(
                    'attempt_id',$2,
                    'executor','rust',
                    'is_retryable',$5,
                    'retry_after_seconds',$6
                )
            ),
            updated_at=NOW()
        WHERE record_id=$1::uuid
        "#,
    )
    .bind(&context.record_id)
    .bind(&context.attempt_id)
    .bind(status)
    .bind(last_error)
    .bind(retryable)
    .bind(next_delay)
    .bind(REPORTING_MAX_AUTO_ATTEMPTS)
    .execute(&mut **tx)
    .await?;
    Ok(())
}

// A rejected B2C invoice remains retained. Its reporting obligation is fulfilled
// only by an accepted, explicitly linked technical replacement from the same EGS.
async fn reconcile_technical_replacement(
    tx: &mut Transaction<'_, Postgres>, context: &TransportContextRow,
) -> Result<(), TransportError> {
    if context.invoice_profile != "simplified" { return Ok(()); }
    let changed: Vec<Uuid> = sqlx::query_scalar(r#"
        UPDATE zatca_zatcareportingjob job
        SET status='skipped',next_attempt_at=NULL,last_error='',updated_at=NOW(),
          metadata=COALESCE(job.metadata,'{}'::jsonb)||jsonb_build_object(
            'accepted_technical_replacement',jsonb_build_object('record_id',$1::text,'attempt_id',$2::text))
        FROM zatca_zatcadocumentrecord original,zatca_zatcadocumentrecord replacement,
             documents_documentrelation link
        WHERE replacement.id=$1::uuid AND replacement.business_id=$3::uuid
          AND replacement.compliance_status='phase2_accepted' AND replacement.invoice_profile='simplified'
          AND original.id=job.record_id AND original.business_id=replacement.business_id
          AND job.business_id=replacement.business_id
          AND original.integration_profile_id=replacement.integration_profile_id
          AND original.invoice_profile='simplified' AND original.compliance_status='phase2_rejected'
          AND replacement.canonical_payload->'technical_resubmission_source'->>'record_id'=original.id::text
          AND replacement.canonical_payload->'technical_resubmission_source'->>'document_id'=original.document_id::text
          AND link.from_document_id=replacement.document_id AND link.to_document_id=original.document_id
          AND link.relation_type='replaces' AND job.status NOT IN ('succeeded','skipped')
        RETURNING original.id
    "#).bind(&context.record_id).bind(&context.attempt_id).bind(&context.business_id)
        .fetch_all(&mut **tx).await?;
    for original in changed {
        sqlx::query(r#"INSERT INTO audits_auditevent
            (id,created_at,updated_at,actor_id,action,target_type,target_id,payload,request_id,ip_address,user_agent)
            SELECT $1,NOW(),NOW(),owner_id,'zatca.technical_replacement.accepted','zatca_document_record',$2,
                jsonb_build_object('business_id',$3::text,'replacement_record_id',$4::text,'accepted_attempt_id',$5::text),'',NULL,''
            FROM documents_businessaccount WHERE id=$3::uuid"#)
            .bind(Uuid::new_v4()).bind(original.to_string()).bind(&context.business_id)
            .bind(&context.record_id).bind(&context.attempt_id).execute(&mut **tx).await?;
    }
    Ok(())
}

async fn persist_cleared_xml(
    config: &TransportConfig,
    context: &TransportContextRow,
    xml: &str,
) -> Result<ClearedArtifact, TransportError> {
    let security = extract_security_metadata(&context.attempt_request_payload)?;
    docgen_zatca_engine::verify_signed_xml_identity(xml.as_bytes(), &security.document_uuid, &security.invoice_hash)
        .map_err(|e| TransportError::Artifact(e.to_string()))?;
    let business_id = Uuid::parse_str(&context.business_id)
        .map_err(|_| TransportError::Artifact("invalid business UUID in ZATCA record".into()))?;
    let record_id = Uuid::parse_str(&context.record_id)
        .map_err(|_| TransportError::Artifact("invalid record UUID in ZATCA record".into()))?;
    let timestamp = Utc::now().format("%Y%m%dT%H%M%S%6f");
    let relative = PathBuf::from(business_id.to_string())
        .join(record_id.to_string())
        .join(format!("{timestamp}_cleared.xml"));
    let full = config.artifact_root.join(&relative);
    if let Some(parent) = full.parent() {
        tokio::fs::create_dir_all(parent)
            .await
            .map_err(|error| TransportError::Artifact(format!("cannot create clearance artifact directory: {error}")))?;
    }
    tokio::fs::write(&full, xml.as_bytes())
        .await
        .map_err(|error| TransportError::Artifact(format!("cannot write cleared XML artifact: {error}")))?;
    #[cfg(unix)]
    {
        use std::os::unix::fs::PermissionsExt;
        let permissions = std::fs::Permissions::from_mode(0o440);
        let _ = tokio::fs::set_permissions(&full, permissions).await;
    }
    Ok(ClearedArtifact {
        relative_path: relative.to_string_lossy().replace('\\', "/"),
        xml: xml.to_owned(),
        sha256_hex: sha256_hex(xml.as_bytes()),
    })
}

fn extract_security_metadata(payload: &Value) -> Result<SecurityMetadata, TransportError> {
    let security = payload
        .get("security_metadata")
        .and_then(Value::as_object)
        .ok_or_else(|| TransportError::Contract("submission attempt is missing security_metadata".into()))?;
    let invoice_hash = text_value(security.get("invoice_hash_sha256_base64"));
    let document_uuid = text_value(security.get("document_uuid"));
    if invoice_hash.is_empty() || document_uuid.is_empty() {
        return Err(TransportError::Contract(
            "submission attempt is missing the invoice hash or document UUID required by ZATCA transport".into(),
        ));
    }
    Ok(SecurityMetadata { invoice_hash, document_uuid })
}

fn classify_response(payload: &Value, status: StatusCode, retry_after: Option<i64>, attempt_number: i32, action: &str) -> Classification {
    let object = payload.as_object();
    let remote_status = object
        .and_then(|obj| first_text(obj, &["reportingStatus", "clearanceStatus", "processingStatus", "status", "validationStatus"]))
        .map(|value| value.to_ascii_lowercase().replace(' ', "_"))
        .unwrap_or_else(|| if status.is_success() { "unconfirmed".into() } else { "failed".into() });
    let issues = collect_issues(payload);
    let has_errors = issues.iter().any(|(severity, _, _)| severity.starts_with("error"));
    let has_warnings = issues.iter().any(|(severity, _, _)| severity.starts_with("warn"));
    let direct_message = object.and_then(|obj| first_text(obj, &["message", "msg", "errorMessage", "error", "warning", "status"]));
    let remote_message = direct_message.unwrap_or_else(|| {
        issues.iter().take(5).map(|(_, _, message)| message.clone()).collect::<Vec<_>>().join(" | ")
    });
    let retryable_http = is_retryable_http_status(status);
    let outcome = gateway_outcome(payload, action);
    let (severity, retryable) = if !status.is_success() {
        ("error", retryable_http && !has_errors && outcome != GatewayOutcome::Rejected)
    } else if has_errors || outcome != GatewayOutcome::Accepted {
        ("error", false)
    } else if has_warnings || payload.pointer("/validationResults/status").and_then(Value::as_str).is_some_and(|s| s.eq_ignore_ascii_case("WARNING")) {
        ("warning", false)
    } else {
        ("info", false)
    };
    let error_code = object
        .and_then(|obj| first_text(obj, &["errorCode", "code", "statusCode", "validationCode"]))
        .or_else(|| issues.iter().find_map(|(_, code, _)| if code.is_empty() { None } else { Some(code.clone()) }))
        .unwrap_or_else(|| if status.is_success() { String::new() } else { format!("HTTP_{}", status.as_u16()) });
    let _delay = compute_retry_delay(attempt_number, retry_after);
    Classification {
        ok: status.is_success() && severity != "error" && !has_errors
            && gateway_outcome(payload, action) == GatewayOutcome::Accepted,
        remote_status,
        remote_message,
        error_code,
        severity: severity.into(),
        retryable,
    }
}

fn collect_issues(payload: &Value) -> Vec<(String, String, String)> {
    let mut issues = Vec::new();
    let mut containers = Vec::new();
    if let Some(validation) = payload.get("validationResults").or_else(|| payload.get("validation_results")) {
        containers.push(validation);
    }
    containers.push(payload);
    for container in containers {
        let Some(obj) = container.as_object() else { continue };
        for (key, severity) in [
            ("errorMessages", "error"), ("errors", "error"),
            ("warningMessages", "warning"), ("warnings", "warning"),
            ("infoMessages", "info"), ("infos", "info"),
        ] {
            let Some(value) = obj.get(key) else { continue };
            match value {
                Value::Array(values) => {
                    for item in values {
                        if let Some(issue) = issue_tuple(item, severity) { issues.push(issue); }
                    }
                }
                other => if let Some(issue) = issue_tuple(other, severity) { issues.push(issue); },
            }
        }
    }
    issues
}

fn issue_tuple(value: &Value, fallback_severity: &str) -> Option<(String, String, String)> {
    if let Some(obj) = value.as_object() {
        let message = first_text(obj, &["message", "messageText", "description", "detail", "errorMessage"])
            .or_else(|| first_text(obj, &["code", "errorCode", "statusCode"]))?;
        let code = first_text(obj, &["code", "errorCode", "statusCode"]).unwrap_or_default();
        let severity = first_text(obj, &["severity", "level"]).unwrap_or_else(|| fallback_severity.into()).to_ascii_lowercase();
        return Some((severity, code, message));
    }
    let text = text_value(Some(value));
    if text.is_empty() { None } else { Some((fallback_severity.into(), String::new(), text)) }
}

fn extract_cleared_xml(payload: &Value) -> Option<String> {
    let obj = payload.as_object()?;
    for key in ["clearedInvoice", "cleared_invoice", "clearedInvoiceXml", "cleared_invoice_xml", "invoice"] {
        let text = text_value(obj.get(key));
        if text.is_empty() { continue; }
        if text.starts_with("<?xml") || text.contains("<Invoice") {
            return Some(text);
        }
        if let Ok(decoded) = STANDARD.decode(text.as_bytes()) {
            if let Ok(xml) = String::from_utf8(decoded) {
                if xml.starts_with("<?xml") || xml.contains("<Invoice") {
                    return Some(xml);
                }
            }
        }
    }
    None
}

fn external_reference(payload: &Value, header_request_id: &str) -> String {
    payload.as_object()
        .and_then(|obj| first_text(obj, &["requestID", "requestId", "clearanceStatus", "reportingStatus", "uuid"]))
        .filter(|value| !value.is_empty())
        .unwrap_or_else(|| header_request_id.to_owned())
}

fn first_text(obj: &Map<String, Value>, keys: &[&str]) -> Option<String> {
    for key in keys {
        let value = text_value(obj.get(*key));
        if !value.is_empty() { return Some(value); }
    }
    None
}

fn text_value(value: Option<&Value>) -> String {
    match value {
        None | Some(Value::Null) => String::new(),
        Some(Value::String(value)) => value.trim().to_owned(),
        Some(value) => value.to_string().trim_matches('"').trim().to_owned(),
    }
}

fn is_retryable_http_status(status: StatusCode) -> bool {
    matches!(status.as_u16(), 408 | 425 | 429 | 500 | 502 | 503 | 504) || status.is_server_error()
}

fn compute_retry_delay(attempt_number: i32, retry_after: Option<i64>) -> i64 {
    if let Some(seconds) = retry_after.filter(|value| *value > 0) {
        return seconds.min(6 * 60 * 60);
    }
    let exponent = (attempt_number - 1).clamp(0, 8) as u32;
    (300_i64.saturating_mul(2_i64.pow(exponent))).min(4 * 60 * 60)
}

fn parse_retry_after(value: &str) -> Option<i64> {
    value.trim().parse::<f64>().ok().map(|value| value.max(0.0) as i64)
}

fn sha256_hex(value: &[u8]) -> String {
    hex::encode(Sha256::digest(value))
}

fn truncate(value: &str, max: usize) -> String {
    value.chars().take(max).collect()
}


fn env_bool(key: &'static str, default: bool) -> Result<bool, ConfigError> {
    let value = match std::env::var(key) { Ok(value) => value, Err(_) => return Ok(default) };
    match value.trim().to_ascii_lowercase().as_str() {
        "1" | "true" | "yes" | "on" => Ok(true),
        "0" | "false" | "no" | "off" => Ok(false),
        other => Err(ConfigError::Invalid { key, message: format!("unsupported boolean value {other:?}") }),
    }
}

fn parse_u64(key: &'static str, default: u64, min: u64, max: u64) -> Result<u64, ConfigError> {
    let value = std::env::var(key).ok().and_then(|value| value.parse::<u64>().ok()).unwrap_or(default);
    if value < min || value > max {
        return Err(ConfigError::Invalid { key, message: format!("must be between {min} and {max}") });
    }
    Ok(value)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[tokio::test]
    #[ignore = "requires disposable PostgreSQL technical replacement fixture"]
    async fn postgres_accepted_replacement_reconciles_original_once() {
        let url=std::env::var("ZATCA_QUALIFICATION_DATABASE_URL").unwrap();
        assert!(url.rsplit('/').next().unwrap_or("").starts_with("test_"));
        let pool=sqlx::postgres::PgPoolOptions::new().max_connections(2).connect(&url).await.unwrap();
        let input:Value=serde_json::from_str(&std::env::var("ZATCA_REPLACEMENT_FIXTURE").unwrap()).unwrap();
        let payload:TransportJobPayload=serde_json::from_value(input["job_payload"].clone()).unwrap();
        let context=load_context(&pool,input["job_id"].as_str().unwrap(),&payload).await.unwrap();
        let original=Uuid::parse_str(input["original_record_id"].as_str().unwrap()).unwrap();
        let mut tx=pool.begin().await.unwrap();
        reconcile_technical_replacement(&mut tx,&context).await.unwrap();tx.commit().await.unwrap();
        let status:String=sqlx::query_scalar("SELECT status FROM zatca_zatcareportingjob WHERE record_id=$1").bind(original).fetch_one(&pool).await.unwrap();
        assert_eq!(status,if input["allowed"]==true{"skipped"}else{"failed"});
        let mut tx=pool.begin().await.unwrap();reconcile_technical_replacement(&mut tx,&context).await.unwrap();tx.commit().await.unwrap();
        let count:i64=sqlx::query_scalar("SELECT COUNT(*) FROM audits_auditevent WHERE action='zatca.technical_replacement.accepted' AND target_id=$1").bind(original.to_string()).fetch_one(&pool).await.unwrap();
        assert_eq!(count,if input["allowed"]==true{1}else{0});
        let retained:String=sqlx::query_scalar("SELECT compliance_status FROM zatca_zatcadocumentrecord WHERE id=$1").bind(original).fetch_one(&pool).await.unwrap();
        assert_eq!(retained,"phase2_rejected","original rejection remains immutable evidence");
        pool.close().await;
    }

    #[test]
    fn transport_never_infers_acceptance_from_http_success() {
        for response in [json!({}), json!({"raw_text":"OK"}),
            json!({"validationResults":{"status":"PASS"},"reportingStatus":"PENDING"}),
            json!({"validationResults":{"status":"ERROR"},"reportingStatus":"REPORTED"}),
            json!({"validationResults":{"status":"PASS"},"clearanceStatus":"CLEARED"})] {
            let result = classify_response(&response, StatusCode::OK, None, 1, "reporting");
            assert!(!result.ok);
            assert!(!result.retryable);
        }
        let accepted = json!({"validationResults":{"status":"WARNING", "errorMessages":[], "warningMessages":[{"code":"BR-KSA-98", "message":"Invoice reporting time warning"}]}, "reportingStatus":"REPORTED"});
        let result = classify_response(&accepted, StatusCode::ACCEPTED, None, 1, "reporting");
        assert!(result.ok);
        assert_eq!(result.severity, "warning");
        let throttled = classify_response(&accepted, StatusCode::TOO_MANY_REQUESTS, Some(60), 1, "reporting");
        assert!(!throttled.ok);
        assert!(throttled.retryable);
        assert!(!is_retryable_http_status(StatusCode::CONFLICT));
        let rejected = json!({"validationResults":{"status":"ERROR", "errorMessages":[{"severity":"INFO", "code":"BR-1"}]}, "reportingStatus":"NOT_REPORTED"});
        assert!(!classify_response(&rejected, StatusCode::OK, None, 1, "reporting").ok);
    }

    #[test]
    fn recovery_rechecks_the_retained_body_instead_of_trusting_old_success_labels() {
        let mut exchange = RecoveredExchangeRow {
            id:"test".into(), engine_attempt_number:1, http_status_code:200,
            response_payload:json!({"raw_text":"OK"}), external_reference:"test".into(),
            remote_status:"accepted".into(), remote_message:"old success".into(), remote_error_code:String::new(), remote_severity:"info".into(),
        };
        assert!(!classification_from_exchange(&exchange, StatusCode::OK, "reporting").ok);
        exchange.response_payload = json!({"validationResults":{"status":"PASS", "errorMessages":[]}, "reportingStatus":"REPORTED"});
        assert!(classification_from_exchange(&exchange, StatusCode::OK, "reporting").ok);
        assert!(!classification_from_exchange(&exchange, StatusCode::OK, "clearance").ok);
    }
}
