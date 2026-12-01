use std::{collections::HashSet, path::{Component, Path, PathBuf}, time::Duration};

use base64::{engine::general_purpose::STANDARD, Engine as _};
use reqwest::{header, Client, StatusCode};
use serde::{Deserialize, Serialize};
use serde_json::{json, Value};
use sha2::{Digest, Sha256};
use sqlx::{PgPool, Row};
use thiserror::Error;
use tracing::info;
use uuid::Uuid;
use x509_parser::prelude::parse_x509_certificate;

use docgen_zatca_engine::{CsrInput, EngineConfig, ProcessInput, ZatcaComplianceEngine};
use docgen_zatca_secrets::{CheckpointSecretBox, JobSecretBox, ZatcaSecretStore};

pub const COMPLIANCE_CHECK_JOB_TYPE: &str = "zatca.orchestration.compliance-check.v1";
pub const LOCAL_VALIDATION_JOB_TYPE: &str = "zatca.orchestration.local-validation.v1";
pub const ONBOARDING_JOB_TYPE: &str = "zatca.orchestration.onboarding.v1";
pub const PRODUCTION_CSID_JOB_TYPE: &str = "zatca.orchestration.production-csid.v1";
pub const CREDENTIAL_RENEWAL_JOB_TYPE: &str = "zatca.orchestration.credential-renewal.v1";
const CONTRACT_VERSION: i64 = 1;

#[derive(Debug, Clone)]
pub struct ControlConfig {
    sandbox_base_url: String,
    simulation_base_url: String,
    production_base_url: String,
    connect_timeout: Duration,
    request_timeout: Duration,
    verify_ssl: bool,
    accept_version: String,
    user_agent: String,
    artifact_root: PathBuf,
}

#[derive(Debug, Error)]
pub enum ConfigError {
    #[error("invalid environment variable {key}: {message}")]
    Invalid { key: &'static str, message: String },
}

impl ControlConfig {
    pub fn from_env() -> Result<Self, ConfigError> {
        let verify_ssl = env_bool("ZATCA_PHASE2_VERIFY_SSL", true)?;
        if std::env::var("ZATCA_PHASE2_RUNTIME_MODE").unwrap_or_default().trim().eq_ignore_ascii_case("production") && !verify_ssl {
            return Err(ConfigError::Invalid {
                key: "ZATCA_PHASE2_VERIFY_SSL",
                message: "TLS certificate verification is required for production onboarding".into(),
            });
        }
        let connect_timeout = parse_u64("ZATCA_PHASE2_HTTP_CONNECT_TIMEOUT_SECONDS", 10, 1, 120)?;
        let request_timeout = parse_u64("ZATCA_PHASE2_HTTP_READ_TIMEOUT_SECONDS", 40, 1, 300)?;
        Ok(Self {
            sandbox_base_url: std::env::var("ZATCA_PHASE2_SANDBOX_BASE_URL")
                .unwrap_or_else(|_| "https://gw-fatoora.zatca.gov.sa".into()),
            simulation_base_url: std::env::var("ZATCA_PHASE2_SIMULATION_BASE_URL")
                .unwrap_or_else(|_| "https://gw-fatoora.zatca.gov.sa".into()),
            production_base_url: std::env::var("ZATCA_PHASE2_PRODUCTION_BASE_URL").unwrap_or_default(),
            connect_timeout: Duration::from_secs(connect_timeout),
            request_timeout: Duration::from_secs(request_timeout),
            verify_ssl,
            accept_version: std::env::var("ZATCA_PHASE2_ACCEPT_VERSION").unwrap_or_else(|_| "V2".into()),
            user_agent: std::env::var("ZATCA_PHASE2_USER_AGENT").unwrap_or_else(|_| "docgen-zatca-rust/1.0".into()),
            artifact_root: PathBuf::from(std::env::var("ZATCA_PHASE2_ARTIFACT_ROOT").unwrap_or_else(|_| "/app/media/zatca/xml".into())),
        })
    }
}

#[derive(Clone)]
pub struct ZatcaControlEngine {
    config: ControlConfig,
    compliance: ZatcaComplianceEngine,
    secrets: ZatcaSecretStore,
    client: Client,
}

impl ZatcaControlEngine {
    pub fn new(config: ControlConfig) -> Result<Self, ControlError> {
        let compliance = ZatcaComplianceEngine::new(
            EngineConfig::from_env().map_err(|e| ControlError::Configuration(e.to_string()))?,
        )
        .map_err(|e| ControlError::Compliance(e.to_string()))?;
        let secrets = ZatcaSecretStore::from_env().map_err(|e| ControlError::Credential(e.to_string()))?;
        let client = Client::builder()
            .redirect(reqwest::redirect::Policy::none())
            .connect_timeout(config.connect_timeout)
            .timeout(config.request_timeout)
            .pool_idle_timeout(Duration::from_secs(90))
            .pool_max_idle_per_host(4)
            .danger_accept_invalid_certs(!config.verify_ssl)
            .user_agent(config.user_agent.clone())
            .build()
            .map_err(ControlError::HttpClient)?;
        Ok(Self { config, compliance, secrets, client })
    }

    pub async fn ready(&self) -> Result<(), ControlError> {
        self.compliance.ready().await.map_err(|e| ControlError::Compliance(e.to_string()))?;
        self.secrets.ready().await.map_err(|e| ControlError::Credential(e.to_string()))?;
        let _ = JobSecretBox::from_env().map_err(|e| ControlError::Credential(e.to_string()))?;
        let _ = CheckpointSecretBox::from_env().map_err(|e| ControlError::Credential(e.to_string()))?;
        Ok(())
    }

    pub async fn execute_local_validation(
        &self,
        pool: &PgPool,
        engine_job_id: &str,
        raw_job_payload: &str,
    ) -> Result<Value, ControlError> {
        let payload: LocalValidationJobPayload = serde_json::from_str(raw_job_payload)
            .map_err(ControlError::InvalidJobPayload)?;
        if payload.contract_version != CONTRACT_VERSION {
            return Err(ControlError::Contract(format!(
                "unsupported local-validation contract version {}", payload.contract_version
            )));
        }
        let row = sqlx::query(
            r#"SELECT job.business_id::text AS business_id, document.id::text AS document_id,
                      record.id::text AS record_id, profile.id::text AS profile_id,
                      snapshot.id::text AS snapshot_id, snapshot.snapshot_hash, snapshot.is_locked,
                      snapshot.frozen_canonical_payload AS canonical_payload, snapshot.invoice_profile,
                      profile.environment, profile.transport_mode, profile.is_active AS profile_active,
                      profile.phase2_enabled AS profile_phase2_enabled,
                      profile.certificate_reference, profile.private_key_reference
               FROM engine_enginejob job
               JOIN zatca_zatcadocumentrecord record ON record.id=$3::uuid
               JOIN documents_document document ON document.id=record.document_id
               JOIN zatca_zatcaintegrationprofile profile ON profile.id=record.integration_profile_id
               JOIN zatca_zatcadocumentsnapshot snapshot ON snapshot.id=$5::uuid AND snapshot.document_id=document.id
               WHERE job.id=$1::uuid AND job.job_type=$2 AND document.id=$4::uuid AND profile.id=$6::uuid"#,
        )
        .bind(engine_job_id).bind(LOCAL_VALIDATION_JOB_TYPE).bind(&payload.record_id)
        .bind(&payload.document_id).bind(&payload.snapshot_id).bind(&payload.profile_id)
        .fetch_optional(pool).await?
        .ok_or_else(|| ControlError::Contract("queued local-validation objects no longer match authoritative database state".into()))?;
        let locked: bool = row.try_get("is_locked")?;
        let snapshot_hash: String = row.try_get("snapshot_hash")?;
        let canonical_payload: Value = row.try_get("canonical_payload")?;
        let transport_mode: String = row.try_get("transport_mode")?;
        let active: bool = row.try_get("profile_active")?;
        let phase2_enabled: bool = row.try_get("profile_phase2_enabled")?;
        let certificate_reference: String = row.try_get("certificate_reference")?;
        let private_key_reference: String = row.try_get("private_key_reference")?;
        if !locked || snapshot_hash != payload.expected_snapshot_hash || snapshot_hash.trim().is_empty() || !canonical_payload.is_object() {
            return Err(ControlError::Contract("local validation requires the unchanged locked Phase 2 snapshot".into()));
        }
        if transport_mode != "live" || !active || !phase2_enabled {
            return Err(ControlError::Contract("snapshot-bound profile is no longer active for Phase 2 validation".into()));
        }
        if certificate_reference.trim().is_empty() || private_key_reference.trim().is_empty() {
            return Err(ControlError::Contract("certificate/private-key references are required for local signing validation".into()));
        }
        let business_id: String = row.try_get("business_id")?;
        let profile_id: String = row.try_get("profile_id")?;
        let record_id: String = row.try_get("record_id")?;
        let invoice_profile: String = row.try_get("invoice_profile")?;
        let (previous_hash, icv) = read_chain_preview(pool, &business_id, &profile_id).await?;
        let processed = self.compliance.process(ProcessInput {
            environment: row.try_get("environment")?,
            orchestration_run_id: engine_job_id.to_owned(),
            business_id,
            record_id: record_id.clone(),
            profile_id,
            snapshot_hash: snapshot_hash.clone(),
            invoice_profile,
            invoice_counter_value: i64::from(icv),
            previous_invoice_hash: previous_hash,
            canonical_payload,
            certificate_reference,
            private_key_reference,
        }).await.map_err(|error| {
            if error.retryable() { ControlError::ComplianceRetryable(error.to_string()) }
            else { ControlError::Compliance(error.to_string()) }
        })?;
        sqlx::query(
            r#"UPDATE zatca_zatcadocumentrecord
               SET sdk_validation_status=$2, sdk_validation_message=$3, sdk_validated_at=NOW(),
                   validated_at=NOW(), validation_errors='{}'::jsonb,
                   last_compliance_message='Local XML/signing validation passed on the authoritative Rust runtime. No ZATCA submission was performed.',
                   updated_at=NOW()
               WHERE id=$1::uuid"#,
        ).bind(&record_id).bind(&processed.sdk_validation_status).bind(&processed.sdk_validation_message)
        .execute(pool).await?;
        Ok(json!({
            "record_id": record_id,
            "status": processed.sdk_validation_status,
            "message": processed.sdk_validation_message,
            "sdk_validated_at": processed.sdk_validated_at,
            "snapshot_hash": snapshot_hash,
            "submission_performed": false,
            "chain_finalized": false,
        }))
    }

    pub async fn execute_compliance_check(
        &self,
        pool: &PgPool,
        engine_job_id: &str,
        raw_job_payload: &str,
    ) -> Result<Value, ControlError> {
        let payload: ComplianceJobPayload = serde_json::from_str(raw_job_payload)
            .map_err(ControlError::InvalidJobPayload)?;
        if payload.contract_version != CONTRACT_VERSION {
            return Err(ControlError::Contract(format!(
                "unsupported compliance-check contract version {}",
                payload.contract_version
            )));
        }
        let context = load_compliance_context(pool, engine_job_id, &payload).await?;
        if context.attempt_status == "succeeded" {
            let retained = sqlx::query("SELECT http_status_code, response_payload, request_payload FROM zatca_zatcasubmissionattempt WHERE id=$1::uuid")
                .bind(&context.attempt_id).fetch_one(pool).await?;
            let body: Value = retained.try_get("response_payload")?;
            let request: Value = retained.try_get("request_payload")?;
            let http: Option<i32> = retained.try_get("http_status_code")?;
            if request.get("sdk_validation_status").and_then(Value::as_str) != Some("passed")
                || !http.and_then(|code| u16::try_from(code).ok()).and_then(|code| StatusCode::from_u16(code).ok())
                    .is_some_and(|status| compliance_response_ok(&body, status)) {
                return Err(ControlError::Contract("retained compliance success lacks explicit SDK and gateway validation evidence; rerun the scenario".into()));
            }
            return Ok(json!({
                "recovered": true,
                "submission_attempt_id": context.attempt_id,
                "status": "succeeded"
            }));
        }
        validate_compliance_context(&context, &payload)?;

        // Compliance samples must not advance the legal EGS chain. Use the latest
        // finalized chain head as read-only signing context, matching the previous
        // compliance behavior without reserving/finalizing an ICV.
        let (previous_hash, icv) = read_chain_preview(pool, &context.business_id, &context.profile_id).await?;
        let processed = self
            .compliance
            .process(ProcessInput {
                environment: context.environment.clone(),
                orchestration_run_id: context.attempt_id.clone(),
                business_id: context.business_id.clone(),
                record_id: context.record_id.clone(),
                profile_id: context.profile_id.clone(),
                snapshot_hash: context.snapshot_hash.clone(),
                invoice_profile: context.invoice_profile.clone(),
                invoice_counter_value: i64::from(icv),
                previous_invoice_hash: previous_hash.clone(),
                canonical_payload: context.canonical_payload.clone(),
                certificate_reference: context.certificate_reference.clone(),
                private_key_reference: context.private_key_reference.clone(),
            })
            .await
            .map_err(|error| {
                if error.retryable() {
                    ControlError::ComplianceRetryable(error.to_string())
                } else {
                    ControlError::Compliance(error.to_string())
                }
            })?;

        let csid = self.secrets.read(&context.csid_reference).await
            .map_err(|e| ControlError::Credential(e.to_string()))?;
        let secret = self.secrets.read(&context.secret_reference).await
            .map_err(|e| ControlError::Credential(e.to_string()))?;
        let base = self.base_url(&context.environment)?;
        let path = compliance_invoice_path(&context.environment)?;
        let url = format!("{}{}", base.trim_end_matches('/'), path);
        let auth = STANDARD.encode(format!("{csid}:{secret}"));
        let signed_xml_path = safe_artifact_path(&self.config.artifact_root, &processed.signed_xml_artifact_path)?;
        let signed_xml = tokio::fs::read_to_string(&signed_xml_path).await
            .map_err(|error| ControlError::Artifact(format!("signed compliance XML {} is unavailable: {error}", signed_xml_path.display())))?;
        if sha256_hex(signed_xml.as_bytes()) != processed.artifact_sha256 {
            return Err(ControlError::Artifact("signed compliance XML checksum does not match the Rust engine result".into()));
        }
        let request_body = json!({
            "invoiceHash": processed.invoice_hash_sha256_base64,
            "uuid": processed.document_uuid,
            "invoice": STANDARD.encode(signed_xml.as_bytes()),
        });
        let request_hash = sha256_hex(signed_xml.as_bytes());

        mark_attempt_processing(
            pool,
            &context.attempt_id,
            &request_hash,
            json!({
                "environment": context.environment,
                "invoice_profile": context.invoice_profile,
                "invoice_kind": context.invoice_kind,
                "invoice_counter_value": icv,
                "previous_invoice_hash": previous_hash,
                "invoice_hash": processed.invoice_hash_sha256_base64,
                "document_uuid": processed.document_uuid,
                "signed_xml_artifact_path": processed.signed_xml_artifact_path,
                "artifact_sha256": processed.artifact_sha256,
                "sdk_validation_status": processed.sdk_validation_status,
                "sdk_validated_at": processed.sdk_validated_at,
                "runtime": "rust",
            }),
        )
        .await?;

        let response = self.client
            .post(url)
            .header(header::ACCEPT, "application/json")
            .header(header::ACCEPT_LANGUAGE, "en")
            .header(header::CONTENT_TYPE, "application/json")
            .header("Accept-Version", &self.config.accept_version)
            .header("InvoiceHash", &processed.invoice_hash_sha256_base64)
            .header(header::AUTHORIZATION, format!("Basic {auth}"))
            .json(&request_body)
            .send()
            .await;

        let response = match response {
            Ok(response) => response,
            Err(error) => {
                let retryable = error.is_connect() && !error.is_timeout();
                let message = error.to_string();
                finalize_attempt_failure(pool, &context.attempt_id, &message, retryable).await?;
                return if retryable {
                    Err(ControlError::NetworkRetryable(message))
                } else {
                    Err(ControlError::Network(message))
                };
            }
        };

        let status = response.status();
        let text = response.text().await.map_err(|error| ControlError::Network(error.to_string()))?;
        let response_payload = serde_json::from_str::<Value>(&text)
            .unwrap_or_else(|_| json!({"raw_text": truncate(&text, 65536)}));
        let ok = compliance_response_ok(&response_payload, status);
        let message = response_message(&response_payload);
        finalize_attempt_response(pool, &context.attempt_id, status, &response_payload, ok, &message).await?;

        info!(
            submission_attempt_id = %context.attempt_id,
            document_id = %context.document_id,
            profile_id = %context.profile_id,
            http_status = status.as_u16(),
            ok,
            "Rust ZATCA compliance check completed"
        );

        if ok {
            Ok(json!({
                "submission_attempt_id": context.attempt_id,
                "status": "succeeded",
                "http_status_code": status.as_u16(),
                "response_payload": response_payload,
            }))
        } else {
            Err(ControlError::ComplianceRejected(message))
        }
    }

    pub async fn execute_onboarding(
        &self,
        pool: &PgPool,
        engine_job_id: &str,
        raw_job_payload: &str,
    ) -> Result<Value, ControlError> {
        let payload: OnboardingJobPayload = serde_json::from_str(raw_job_payload)
            .map_err(ControlError::InvalidJobPayload)?;
        if payload.contract_version != CONTRACT_VERSION {
            return Err(ControlError::Contract("unsupported onboarding contract version".into()));
        }
        let row = sqlx::query(
            r#"SELECT job.business_id::text AS business_id, profile.id::text AS profile_id,
                      profile.environment, profile.transport_mode, profile.is_active, profile.onboarding_status,
                      profile.solution_name, profile.device_id, profile.metadata, job.result AS job_result,
                      business.name, business.legal_name, business.vat_number,
                      attempt.id::text AS attempt_id, attempt.status AS attempt_status, attempt.remote_status
               FROM engine_enginejob job
               JOIN zatca_zatcaintegrationprofile profile ON profile.id=$3::uuid AND profile.business_id=job.business_id
               JOIN documents_businessaccount business ON business.id=profile.business_id
               JOIN zatca_zatcasubmissionattempt attempt ON attempt.engine_job_id=job.id AND attempt.action='onboarding'
               WHERE job.id=$1::uuid AND job.job_type=$2"#,
        )
        .bind(engine_job_id).bind(ONBOARDING_JOB_TYPE).bind(&payload.profile_id)
        .fetch_optional(pool).await?
        .ok_or_else(|| ControlError::Contract("queued onboarding profile no longer exists".into()))?;
        let attempt_status: String = row.try_get("attempt_status")?;
        if attempt_status == "succeeded" {
            return Ok(json!({"recovered":true,"status":"succeeded","profile_id":payload.profile_id}));
        }
        let job_result: Value = row.try_get("job_result")?;
        let remote_status: String = row.try_get("remote_status")?;
        if let Some(checkpoint) = sealed_remote_checkpoint(&job_result, "onboarding") {
            let secret_box = CheckpointSecretBox::from_env().map_err(|e| ControlError::Credential(e.to_string()))?;
            let token = secret_box.open(&checkpoint.0).map_err(|e| ControlError::Credential(e.to_string()))?;
            let secret = secret_box.open(&checkpoint.1).map_err(|e| ControlError::Credential(e.to_string()))?;
            return finalize_onboarding_local(self,pool,engine_job_id,&row,&payload.profile_id,&token,&secret,&checkpoint.2,checkpoint.3).await;
        }
        if attempt_status == "processing" && remote_status == "sending" {
            return Err(ControlError::Network("previous onboarding request has an ambiguous remote transmission state; automatic resubmission is blocked".into()));
        }
        let business_id: String = row.try_get("business_id")?;
        let profile_id: String = row.try_get("profile_id")?;
        let environment: String = row.try_get("environment")?;
        let transport_mode: String = row.try_get("transport_mode")?;
        let active: bool = row.try_get("is_active")?;
        if !active || transport_mode != "live" {
            return Err(ControlError::Contract("profile is not active for live ZATCA onboarding".into()));
        }
        let vat = digits_only(&row.try_get::<String,_>("vat_number")?);
        validate_saudi_vat(&vat)?;
        let legal_name = first_nonempty(&[row.try_get::<String,_>("legal_name")?, row.try_get::<String,_>("name")?])
            .ok_or_else(|| ControlError::Contract("business legal_name is required".into()))?;
        let solution_name: String = row.try_get("solution_name")?;
        let device_id: String = row.try_get("device_id")?;
        if solution_name.trim().is_empty() || device_id.trim().is_empty() {
            return Err(ControlError::Contract("solution_name and device_id are required before onboarding".into()));
        }
        let metadata: Value = row.try_get("metadata")?;
        let branch = json_string(&metadata, "branch_name");
        let location = first_nonempty(&[json_string(&metadata,"csr_location_address"), json_string(&metadata,"address")]).unwrap_or_else(|| "TST".into());
        let category = first_nonempty(&[json_string(&metadata,"csr_industry_business_category"), json_string(&metadata,"business_category")]).unwrap_or_else(|| "TST".into());
        if environment == "production" && (branch.trim().is_empty() || location == "TST" || category == "TST") {
            return Err(ControlError::Contract("production onboarding requires branch_name, csr_location_address and csr_industry_business_category".into()));
        }
        let egs_id = first_nonempty(&[json_string(&metadata,"csr_egs_unit_id"), profile_id.clone()]).unwrap_or(profile_id.clone());
        let vat_digits = vat.clone();
        let device_digits = digits_only(&device_id);
        let env_token: String = if environment == "sandbox" { "TST".into() } else { environment.to_ascii_uppercase().chars().take(8).collect() };
        let common_middle: String = if device_digits.len() >= 9 { device_digits.chars().take(10).collect() } else { vat_digits.chars().take(10).collect() };
        let common_name = first_nonempty(&[json_string(&metadata,"csr_common_name"), format!("{env_token}-{common_middle}-{vat_digits}")]).unwrap();
        let provider = first_nonempty(&[json_string(&metadata,"solution_provider"), solution_name.clone()]).unwrap();
        let model = first_nonempty(&[json_string(&metadata,"solution_model"), "CS Fatoora EGS".into()]).unwrap();
        let serial_value = first_nonempty(&[json_string(&metadata,"solution_serial_number"), device_id.clone(), egs_id]).unwrap();
        let serial_number = first_nonempty(&[json_string(&metadata,"csr_serial_number"), format!("1-{provider}|2-{model}|3-{serial_value}")]).unwrap();
        let org_identifier = csr_taxpayer_identifier(&metadata, &vat)?;
        let org_unit = csr_organization_unit(&metadata, &org_identifier, &branch)?;
        let invoice_type = first_nonempty(&[json_string(&metadata,"csr_invoice_type"), "1100".into()]).unwrap();

        let otp_box = JobSecretBox::from_env().map_err(|e| ControlError::Credential(e.to_string()))?;
        let otp = otp_box.open(&payload.otp_sealed).map_err(|e| ControlError::Credential(e.to_string()))?;
        if otp.trim().is_empty() { return Err(ControlError::Contract("ZATCA OTP is empty".into())); }
        mark_attempt_processing(pool, &row.try_get::<String,_>("attempt_id")?, "", json!({"environment":environment.clone(),"runtime":"rust","operation":"onboarding"})).await?;
        let csr = self.compliance.generate_csr(CsrInput {
            business_id: business_id.clone(), profile_id: profile_id.clone(),
            environment: environment.clone(), common_name, serial_number,
            organization_identifier: org_identifier.clone(), organization_unit_name: org_unit,
            organization_name: legal_name, country_name: "SA".into(), invoice_type,
            location_address: location, industry_business_category: category,
        }).await.map_err(|e| ControlError::Compliance(e.to_string()))?;
        let csr_body = pem_body(&csr.csr_pem);
        if csr_body.is_empty() { return Err(ControlError::Compliance("official SDK generated an empty CSR".into())); }
        // Persist the exact key/CSR pair before the remote request. If the worker
        // crashes after ZATCA responds, local recovery must bind the returned CSID
        // to the same private key rather than generating a new one.
        let key_ref = self.secrets.write(&business_id,&profile_id,"private_key","pem",&csr.private_key_pem).await.map_err(|e|ControlError::Credential(e.to_string()))?;
        let csr_ref = self.secrets.write(&business_id,&profile_id,"csr","pem",&csr.csr_pem).await.map_err(|e|ControlError::Credential(e.to_string()))?;
        sqlx::query("UPDATE zatca_zatcaintegrationprofile SET private_key_reference=$2,csr_reference=$3,metadata=COALESCE(metadata,'{}'::jsonb)||$4::jsonb,updated_at=NOW() WHERE id=$1::uuid")
            .bind(&profile_id).bind(&key_ref).bind(&csr_ref).bind(json!({"runtime":"rust","csr_generation":if csr.key_protection.is_some(){"pkcs11_pkcs10"}else{"official_sdk"},"key_protection":key_protection_metadata(&csr.key_protection,&key_ref),"csr_organization_identifier":org_identifier,"credential_taxpayer_vat_number":vat})).execute(pool).await?;
        let base = self.base_url(&environment)?;
        let url = format!("{}{}", base.trim_end_matches('/'), onboarding_path(&environment)?);
        let request_body = json!({"csr": csr_body});
        mark_attempt_sending(pool, &row.try_get::<String,_>("attempt_id")?).await?;
        let response = self.client.post(url)
            .header(header::ACCEPT,"application/json")
            .header(header::CONTENT_TYPE,"application/json")
            .header("Accept-Version",&self.config.accept_version)
            .header("OTP",otp.trim())
            .json(&request_body).send().await;
        let response = match response {
            Ok(value) => value,
            Err(error) => {
                let retryable=error.is_connect()&&!error.is_timeout();
                finalize_attempt_failure(pool,&row.try_get::<String,_>("attempt_id")?,&error.to_string(),retryable).await?;
                return Err(if retryable{ControlError::NetworkRetryable(error.to_string())}else{ControlError::Network(error.to_string())});
            }
        };
        let status = response.status();
        let text = response.text().await.map_err(|e| ControlError::Network(e.to_string()))?;
        let response_payload = serde_json::from_str::<Value>(&text).unwrap_or_else(|_| json!({"raw_text":truncate(&text,65536)}));
        let token = json_string(&response_payload,"binarySecurityToken");
        let secret = json_string(&response_payload,"secret");
        let ok = status.is_success() && !token.is_empty() && !secret.is_empty();
        let safe_response = sanitize_credential_response(&response_payload);
        let request_id = first_nonempty(&[json_string(&response_payload,"requestID"),json_string(&response_payload,"requestId")]).unwrap_or_default();
        if !ok {
            finalize_attempt_response(pool,&row.try_get::<String,_>("attempt_id")?,status,&safe_response,false,&response_message(&response_payload)).await?;
            sqlx::query("UPDATE zatca_zatcaintegrationprofile SET onboarding_status='failed',last_error=$2,updated_at=NOW() WHERE id=$1::uuid")
                .bind(&profile_id).bind(response_message(&response_payload)).execute(pool).await?;
            return Err(ControlError::ComplianceRejected(response_message(&response_payload)));
        }
        persist_remote_checkpoint(pool,engine_job_id,"onboarding",&token,&secret,&request_id,status.as_u16()).await?;
        finalize_onboarding_local(self,pool,engine_job_id,&row,&profile_id,&token,&secret,&request_id,status.as_u16()).await
    }

    pub async fn execute_production_csid(
        &self, pool: &PgPool, engine_job_id: &str, raw_job_payload: &str,
    ) -> Result<Value, ControlError> {
        let payload: ProductionCsidJobPayload = serde_json::from_str(raw_job_payload).map_err(ControlError::InvalidJobPayload)?;
        if payload.contract_version != CONTRACT_VERSION { return Err(ControlError::Contract("unsupported production CSID contract version".into())); }
        let row = sqlx::query(r#"SELECT job.business_id::text AS business_id, profile.id::text AS profile_id,
             profile.environment,profile.transport_mode,profile.is_active,profile.metadata,profile.csid_reference,profile.secret_reference,job.result AS job_result,
             attempt.id::text AS attempt_id,attempt.status AS attempt_status,attempt.remote_status
             FROM engine_enginejob job JOIN zatca_zatcaintegrationprofile profile ON profile.id=$3::uuid AND profile.business_id=job.business_id
             JOIN zatca_zatcasubmissionattempt attempt ON attempt.engine_job_id=job.id AND attempt.action='production_csid'
             WHERE job.id=$1::uuid AND job.job_type=$2"#)
            .bind(engine_job_id).bind(PRODUCTION_CSID_JOB_TYPE).bind(&payload.profile_id).fetch_optional(pool).await?
            .ok_or_else(||ControlError::Contract("queued production CSID profile no longer exists".into()))?;
        if row.try_get::<String,_>("attempt_status")? == "succeeded" { return Ok(json!({"recovered":true,"status":"succeeded","profile_id":payload.profile_id})); }
        let job_result:Value=row.try_get("job_result")?; let remote_status:String=row.try_get("remote_status")?;
        if let Some(checkpoint)=sealed_remote_checkpoint(&job_result,"production_csid"){
            let secret_box=CheckpointSecretBox::from_env().map_err(|e|ControlError::Credential(e.to_string()))?;
            let token=secret_box.open(&checkpoint.0).map_err(|e|ControlError::Credential(e.to_string()))?;
            let secret=secret_box.open(&checkpoint.1).map_err(|e|ControlError::Credential(e.to_string()))?;
            return finalize_production_csid_local(self,pool,&row,&payload.profile_id,&token,&secret,&checkpoint.2,checkpoint.3).await;
        }
        if row.try_get::<String,_>("attempt_status")?=="processing" && remote_status=="sending"{return Err(ControlError::Network("previous Production CSID request has an ambiguous remote transmission state; automatic resubmission is blocked".into()));}
        let environment:String=row.try_get("environment")?; let active:bool=row.try_get("is_active")?; let transport:String=row.try_get("transport_mode")?;
        if !active || transport!="live" { return Err(ControlError::Contract("profile is not active for live Production CSID issuance".into())); }
        let metadata:Value=row.try_get("metadata")?;
        let request_id=extract_compliance_request_id(&metadata).ok_or_else(||ControlError::Contract("compliance request id is missing".into()))?;
        ensure_compliance_coverage(pool,&payload.profile_id,&metadata).await?;
        let csid=self.secrets.read(&row.try_get::<String,_>("csid_reference")?).await.map_err(|e|ControlError::Credential(e.to_string()))?;
        let secret=self.secrets.read(&row.try_get::<String,_>("secret_reference")?).await.map_err(|e|ControlError::Credential(e.to_string()))?;
        let auth=STANDARD.encode(format!("{csid}:{secret}"));
        let base=self.base_url(&environment)?; let url=format!("{}{}",base.trim_end_matches('/'),production_csid_path(&environment)?);
        let attempt_id:String=row.try_get("attempt_id")?;
        mark_attempt_processing(pool,&attempt_id,"",json!({"environment":environment.clone(),"runtime":"rust","operation":"production_csid","compliance_request_id":request_id.clone()})).await?;
        mark_attempt_sending(pool,&attempt_id).await?;
        let response=self.client.post(url).header(header::ACCEPT,"application/json").header(header::CONTENT_TYPE,"application/json")
            .header("Accept-Version",&self.config.accept_version).header(header::AUTHORIZATION,format!("Basic {auth}"))
            .json(&json!({"compliance_request_id":request_id.clone()})).send().await;
        let response=match response{Ok(v)=>v,Err(error)=>{let retryable=error.is_connect()&&!error.is_timeout();finalize_attempt_failure(pool,&attempt_id,&error.to_string(),retryable).await?;return Err(if retryable{ControlError::NetworkRetryable(error.to_string())}else{ControlError::Network(error.to_string())});}};
        let status=response.status(); let text=response.text().await.map_err(|e|ControlError::Network(e.to_string()))?;
        let response_payload=serde_json::from_str::<Value>(&text).unwrap_or_else(|_|json!({"raw_text":truncate(&text,65536)}));
        let token=json_string(&response_payload,"binarySecurityToken"); let prod_secret=json_string(&response_payload,"secret");
        let ok=status.is_success()&&!token.is_empty()&&!prod_secret.is_empty(); let safe=sanitize_credential_response(&response_payload);
        if !ok { finalize_attempt_response(pool,&attempt_id,status,&safe,false,&response_message(&response_payload)).await?; return Err(ControlError::ComplianceRejected(response_message(&response_payload))); }
        persist_remote_checkpoint(pool,engine_job_id,"production_csid",&token,&prod_secret,&request_id,status.as_u16()).await?;
        finalize_production_csid_local(self,pool,&row,&payload.profile_id,&token,&prod_secret,&request_id,status.as_u16()).await
    }

    pub async fn execute_credential_renewal(
        &self, pool: &PgPool, engine_job_id: &str, raw_job_payload: &str,
    ) -> Result<Value, ControlError> {
        let payload: CredentialRenewalJobPayload = serde_json::from_str(raw_job_payload).map_err(ControlError::InvalidJobPayload)?;
        if payload.contract_version != CONTRACT_VERSION { return Err(ControlError::Contract("unsupported credential-renewal contract version".into())); }
        let row = sqlx::query(r#"SELECT job.business_id::text AS business_id, job.actor_id,
             profile.id::text AS profile_id, profile.environment, profile.transport_mode, profile.is_active,
             profile.solution_name, profile.device_id, profile.metadata, profile.production_credential_status,
             profile.credential_generation, profile.production_csid_reference, profile.production_secret_reference,
             profile.production_certificate_reference, job.result AS job_result,
             business.name, business.legal_name, business.vat_number,
             attempt.id::text AS attempt_id, attempt.status AS attempt_status, attempt.remote_status
             FROM engine_enginejob job
             JOIN zatca_zatcaintegrationprofile profile ON profile.id=$3::uuid AND profile.business_id=job.business_id
             JOIN documents_businessaccount business ON business.id=profile.business_id
             JOIN zatca_zatcasubmissionattempt attempt ON attempt.engine_job_id=job.id AND attempt.action='credential_renewal'
             WHERE job.id=$1::uuid AND job.job_type=$2"#)
            .bind(engine_job_id).bind(CREDENTIAL_RENEWAL_JOB_TYPE).bind(&payload.profile_id).fetch_optional(pool).await?
            .ok_or_else(||ControlError::Contract("queued Production CSID renewal profile no longer exists".into()))?;
        if row.try_get::<String,_>("attempt_status")? == "succeeded" { return Ok(json!({"recovered":true,"status":"succeeded","profile_id":payload.profile_id})); }
        let job_result:Value=row.try_get("job_result")?; let remote_status:String=row.try_get("remote_status")?;
        if let Some(checkpoint)=sealed_remote_checkpoint(&job_result,"credential_renewal"){
            let secret_box=CheckpointSecretBox::from_env().map_err(|e|ControlError::Credential(e.to_string()))?;
            let token=secret_box.open(&checkpoint.0).map_err(|e|ControlError::Credential(e.to_string()))?;
            let secret=secret_box.open(&checkpoint.1).map_err(|e|ControlError::Credential(e.to_string()))?;
            return finalize_credential_renewal_local(self,pool,engine_job_id,&row,&payload.profile_id,&token,&secret,&checkpoint.2,checkpoint.3).await;
        }
        if row.try_get::<String,_>("attempt_status")?=="processing" && remote_status=="sending"{
            return Err(ControlError::Network("previous Production CSID renewal has an ambiguous remote transmission state; automatic resubmission is blocked".into()));
        }
        let environment:String=row.try_get("environment")?; let active:bool=row.try_get("is_active")?; let transport:String=row.try_get("transport_mode")?;
        let credential_status:String=row.try_get("production_credential_status")?;
        if environment != "production" { return Err(ControlError::Contract("Production CSID renewal is available only for production profiles".into())); }
        if !active || transport!="live" { return Err(ControlError::Contract("profile is not active for live Production CSID renewal".into())); }
        if matches!(credential_status.as_str(), "revoked" | "revocation_pending" | "expired") { return Err(ControlError::Contract(format!("Production CSID cannot be renewed while credential state is {credential_status}"))); }
        let old_csid_ref:String=row.try_get("production_csid_reference")?; let old_secret_ref:String=row.try_get("production_secret_reference")?;
        if old_csid_ref.trim().is_empty() || old_secret_ref.trim().is_empty() { return Err(ControlError::Contract("current Production CSID and secret are required for renewal".into())); }

        let business_id:String=row.try_get("business_id")?; let profile_id:String=row.try_get("profile_id")?;
        let vat=digits_only(&row.try_get::<String,_>("vat_number")?); validate_saudi_vat(&vat)?;
        let legal_name=first_nonempty(&[row.try_get::<String,_>("legal_name")?,row.try_get::<String,_>("name")?]).ok_or_else(||ControlError::Contract("business legal_name is required".into()))?;
        let solution_name:String=row.try_get("solution_name")?; let device_id:String=row.try_get("device_id")?;
        if solution_name.trim().is_empty() || device_id.trim().is_empty(){return Err(ControlError::Contract("solution_name and device_id are required for renewal".into()));}
        let metadata:Value=row.try_get("metadata")?;
        let branch=json_string(&metadata,"branch_name");
        let location=first_nonempty(&[json_string(&metadata,"csr_location_address"),json_string(&metadata,"address")]).ok_or_else(||ControlError::Contract("production renewal requires csr_location_address retained from onboarding".into()))?;
        let category=first_nonempty(&[json_string(&metadata,"csr_industry_business_category"),json_string(&metadata,"business_category")]).ok_or_else(||ControlError::Contract("production renewal requires csr_industry_business_category retained from onboarding".into()))?;
        if branch.trim().is_empty(){return Err(ControlError::Contract("production renewal requires branch_name retained from onboarding".into()));}
        let egs_id=first_nonempty(&[json_string(&metadata,"csr_egs_unit_id"),profile_id.clone()]).unwrap_or(profile_id.clone());
        let device_digits=digits_only(&device_id); let common_middle:String=if device_digits.len()>=9{device_digits.chars().take(10).collect()}else{vat.chars().take(10).collect()};
        let common_name=first_nonempty(&[json_string(&metadata,"csr_common_name"),format!("PRODUCTION-{common_middle}-{vat}")]).unwrap();
        let provider=first_nonempty(&[json_string(&metadata,"solution_provider"),solution_name.clone()]).unwrap();
        let model=first_nonempty(&[json_string(&metadata,"solution_model"),"CS Fatoora EGS".into()]).unwrap();
        let serial_value=first_nonempty(&[json_string(&metadata,"solution_serial_number"),device_id.clone(),egs_id]).unwrap();
        let serial_number=first_nonempty(&[json_string(&metadata,"csr_serial_number"),format!("1-{provider}|2-{model}|3-{serial_value}")]).unwrap();
        let org_identifier=csr_taxpayer_identifier(&metadata,&vat)?;
        let org_unit = csr_organization_unit(&metadata, &org_identifier, &branch)?;
        let invoice_type=first_nonempty(&[json_string(&metadata,"csr_invoice_type"),"1100".into()]).unwrap();
        let otp_box=JobSecretBox::from_env().map_err(|e|ControlError::Credential(e.to_string()))?;
        let otp=otp_box.open(&payload.otp_sealed).map_err(|e|ControlError::Credential(e.to_string()))?;
        if otp.trim().is_empty(){return Err(ControlError::Contract("ZATCA OTP is empty".into()));}
        let attempt_id:String=row.try_get("attempt_id")?;
        mark_attempt_processing(pool,&attempt_id,"",json!({"environment":"production","runtime":"rust","operation":"credential_renewal"})).await?;
        let csr=self.compliance.generate_csr(CsrInput{business_id:business_id.clone(),profile_id:profile_id.clone(),environment:"production".into(),common_name,serial_number,organization_identifier:org_identifier,organization_unit_name:org_unit,organization_name:legal_name,country_name:"SA".into(),invoice_type,location_address:location,industry_business_category:category}).await.map_err(|e|ControlError::Compliance(e.to_string()))?;
        let csr_body=pem_body(&csr.csr_pem); if csr_body.is_empty(){return Err(ControlError::Compliance("official SDK generated an empty renewal CSR".into()));}
        let key_ref=self.secrets.write(&business_id,&profile_id,"private_key_renewal","pem",&csr.private_key_pem).await.map_err(|e|ControlError::Credential(e.to_string()))?;
        let csr_ref=self.secrets.write(&business_id,&profile_id,"csr_renewal","pem",&csr.csr_pem).await.map_err(|e|ControlError::Credential(e.to_string()))?;
        sqlx::query("UPDATE engine_enginejob SET result=COALESCE(result,'{}'::jsonb)||$2::jsonb,updated_at=NOW() WHERE id=$1::uuid")
            .bind(engine_job_id).bind(json!({"credential_renewal_stage":{"private_key_reference":key_ref,"csr_reference":csr_ref,"key_protection":key_protection_metadata(&csr.key_protection,&key_ref)}})).execute(pool).await?;
        let current_csid=self.secrets.read(&old_csid_ref).await.map_err(|e|ControlError::Credential(e.to_string()))?;
        let current_secret=self.secrets.read(&old_secret_ref).await.map_err(|e|ControlError::Credential(e.to_string()))?;
        let auth=STANDARD.encode(format!("{current_csid}:{current_secret}"));
        let url=format!("{}{}",self.base_url("production")?.trim_end_matches('/'),production_csid_path("production")?);
        mark_attempt_sending(pool,&attempt_id).await?;
        let response=self.client.patch(url).header(header::ACCEPT,"application/json").header(header::CONTENT_TYPE,"application/json")
            .header("Accept-Version",&self.config.accept_version).header(header::AUTHORIZATION,format!("Basic {auth}")).header("OTP",otp.trim())
            .json(&json!({"csr":csr_body})).send().await;
        let response=match response{Ok(v)=>v,Err(error)=>{let retryable=error.is_connect()&&!error.is_timeout();finalize_attempt_failure(pool,&attempt_id,&error.to_string(),retryable).await?;return Err(if retryable{ControlError::NetworkRetryable(error.to_string())}else{ControlError::Network(error.to_string())});}};
        let status=response.status(); let text=response.text().await.map_err(|e|ControlError::Network(e.to_string()))?;
        let response_payload=serde_json::from_str::<Value>(&text).unwrap_or_else(|_|json!({"raw_text":truncate(&text,65536)}));
        let token=json_string(&response_payload,"binarySecurityToken"); let secret=json_string(&response_payload,"secret"); let safe=sanitize_credential_response(&response_payload);
        let request_id=first_nonempty(&[json_string(&response_payload,"requestID"),json_string(&response_payload,"requestId")]).unwrap_or_default();
        if !status.is_success() || token.is_empty() || secret.is_empty(){finalize_attempt_response(pool,&attempt_id,status,&safe,false,&response_message(&response_payload)).await?;return Err(ControlError::ComplianceRejected(response_message(&response_payload)));}
        persist_remote_checkpoint(pool,engine_job_id,"credential_renewal",&token,&secret,&request_id,status.as_u16()).await?;
        finalize_credential_renewal_local(self,pool,engine_job_id,&row,&payload.profile_id,&token,&secret,&request_id,status.as_u16()).await
    }

    fn base_url(&self, environment: &str) -> Result<&str, ControlError> {
        if !self.config.verify_ssl {
            return Err(ControlError::Configuration("TLS certificate verification is required for live ZATCA requests".into()));
        }
        let base = match environment {
            "sandbox" => &self.config.sandbox_base_url,
            "simulation" => &self.config.simulation_base_url,
            "production" => &self.config.production_base_url,
            other => return Err(ControlError::Contract(format!("unsupported ZATCA environment {other:?}"))),
        };
        if base.trim().is_empty() {
            return Err(ControlError::Configuration(format!("no base URL configured for {environment}")));
        }
        if base.trim_end_matches('/') != "https://gw-fatoora.zatca.gov.sa" {
            return Err(ControlError::Configuration("live ZATCA requests require the official HTTPS FATOORA gateway".into()));
        }
        Ok(base)
    }
}

#[derive(Debug, Error)]
pub enum ControlError {
    #[error("database error: {0}")]
    Database(#[from] sqlx::Error),
    #[error("invalid control job payload: {0}")]
    InvalidJobPayload(serde_json::Error),
    #[error("ZATCA control contract error: {0}")]
    Contract(String),
    #[error("ZATCA control configuration error: {0}")]
    Configuration(String),
    #[error("ZATCA credential error: {0}")]
    Credential(String),
    #[error("ZATCA compliance artifact error: {0}")]
    Artifact(String),
    #[error("Rust ZATCA compliance engine failed: {0}")]
    Compliance(String),
    #[error("Rust ZATCA compliance engine temporarily failed: {0}")]
    ComplianceRetryable(String),
    #[error("ZATCA compliance check was rejected: {0}")]
    ComplianceRejected(String),
    #[error("ZATCA network request failed: {0}")]
    Network(String),
    #[error("ZATCA network request temporarily failed: {0}")]
    NetworkRetryable(String),
    #[error("HTTP client configuration failed: {0}")]
    HttpClient(reqwest::Error),
}

impl ControlError {
    pub fn code(&self) -> &'static str {
        match self {
            Self::Database(_) => "zatca_control_database_failed",
            Self::InvalidJobPayload(_) => "zatca_control_payload_invalid",
            Self::Contract(_) => "zatca_control_contract_invalid",
            Self::Configuration(_) => "zatca_control_configuration_invalid",
            Self::Credential(_) => "zatca_control_credential_invalid",
            Self::Artifact(_) => "zatca_control_artifact_invalid",
            Self::Compliance(_) => "zatca_compliance_engine_failed",
            Self::ComplianceRetryable(_) => "zatca_compliance_engine_retryable",
            Self::ComplianceRejected(_) => "zatca_compliance_rejected",
            Self::Network(_) => "zatca_compliance_network_failed",
            Self::NetworkRetryable(_) => "zatca_compliance_network_retryable",
            Self::HttpClient(_) => "zatca_control_http_client_failed",
        }
    }

    pub fn retryable(&self) -> bool {
        matches!(self, Self::Database(_) | Self::ComplianceRetryable(_) | Self::NetworkRetryable(_))
    }

    pub fn retry_after_seconds(&self) -> Option<i64> {
        self.retryable().then_some(15)
    }
}

#[derive(Debug, Deserialize)]
struct OnboardingJobPayload { contract_version:i64, profile_id:String, otp_sealed:String }
#[derive(Debug, Deserialize)]
struct ProductionCsidJobPayload { contract_version:i64, profile_id:String }
#[derive(Debug, Deserialize)]
struct CredentialRenewalJobPayload { contract_version:i64, profile_id:String, otp_sealed:String }

#[derive(Debug, Deserialize, Default)]
pub struct BeginOnboardingRequest {
    pub otp: String,
    #[serde(default)] pub metadata: Value,
}
#[derive(Debug, Deserialize, Default)]
pub struct RenewCredentialRequest { pub otp: String }
#[derive(Debug, Deserialize, Default)]
pub struct RevokeCredentialRequest { pub reason: String, pub portal_reference: String, pub confirmation: String }
#[derive(Debug, Serialize)]
pub struct CredentialLifecycleReceipt { pub profile_id:Uuid, pub status:String, pub generation:i64, pub portal_reference:String }
#[derive(Debug, Serialize)]
pub struct ControlJobReceipt { pub engine_job_id:Uuid, pub submission_attempt_id:Uuid, pub profile_id:Uuid, pub state:String, pub created:bool }

fn sanitized_onboarding_metadata(raw: Value) -> Result<Value, EnqueueError> {
    let source = match raw {
        Value::Object(value) => value,
        Value::Null => return Ok(json!({})),
        _ => return Err(EnqueueError::Invalid("onboarding metadata must be a JSON object".into())),
    };
    let allowed = [
        "branch_name",
        "csr_location_address",
        "csr_industry_business_category",
        "csr_invoice_type",
        "csr_egs_unit_id",
        "csr_common_name",
        "csr_serial_number",
        "csr_organization_identifier",
        "csr_organization_unit_name",
        "solution_provider",
        "solution_model",
        "solution_serial_number",
    ];
    let mut safe = serde_json::Map::new();
    for key in allowed {
        if let Some(value) = source.get(key) {
            let text = value.as_str().ok_or_else(|| EnqueueError::Invalid(format!("{key} must be a string")))?.trim();
            if text.len() > 512 { return Err(EnqueueError::Invalid(format!("{key} is too long"))); }
            if !text.is_empty() { safe.insert(key.to_string(), Value::String(text.to_string())); }
        }
    }
    if let Some(Value::String(invoice_type)) = safe.get("csr_invoice_type") {
        let valid = matches!(invoice_type.as_str(), "1000" | "0100" | "1100");
        if !valid {
            return Err(EnqueueError::Invalid("csr_invoice_type must be 1000, 0100, or 1100 for the supported standard/simplified lanes".into()));
        }
    }
    Ok(Value::Object(safe))
}

pub async fn enqueue_onboarding(pool:&PgPool,business_id:Uuid,actor_id:i64,profile_id:Uuid,request:BeginOnboardingRequest,subject_prefix:&str)->Result<ControlJobReceipt,EnqueueError>{
    if request.otp.trim().is_empty(){return Err(EnqueueError::Invalid("otp is required for live ZATCA onboarding".into()));}
    let metadata=sanitized_onboarding_metadata(request.metadata)?;
    let secret_box=JobSecretBox::from_env().map_err(|e|EnqueueError::Invalid(e.to_string()))?;
    let otp_sealed=secret_box.seal(request.otp.trim()).map_err(|e|EnqueueError::Invalid(e.to_string()))?;
    enqueue_profile_control_job(pool,business_id,actor_id,profile_id,ONBOARDING_JOB_TYPE,"onboarding",json!({"contract_version":CONTRACT_VERSION,"profile_id":profile_id,"otp_sealed":otp_sealed}),metadata,subject_prefix).await
}

pub async fn enqueue_production_csid(pool:&PgPool,business_id:Uuid,actor_id:i64,profile_id:Uuid,subject_prefix:&str)->Result<ControlJobReceipt,EnqueueError>{
    enqueue_profile_control_job(pool,business_id,actor_id,profile_id,PRODUCTION_CSID_JOB_TYPE,"production_csid",json!({"contract_version":CONTRACT_VERSION,"profile_id":profile_id}),json!({}),subject_prefix).await
}

pub async fn enqueue_credential_renewal(pool:&PgPool,business_id:Uuid,actor_id:i64,profile_id:Uuid,request:RenewCredentialRequest,subject_prefix:&str)->Result<ControlJobReceipt,EnqueueError>{
    if request.otp.trim().is_empty(){return Err(EnqueueError::Invalid("otp is required for Production CSID renewal".into()));}
    let secret_box=JobSecretBox::from_env().map_err(|e|EnqueueError::Invalid(e.to_string()))?;
    let otp_sealed=secret_box.seal(request.otp.trim()).map_err(|e|EnqueueError::Invalid(e.to_string()))?;
    enqueue_profile_control_job(pool,business_id,actor_id,profile_id,CREDENTIAL_RENEWAL_JOB_TYPE,"credential_renewal",json!({"contract_version":CONTRACT_VERSION,"profile_id":profile_id,"otp_sealed":otp_sealed}),json!({}),subject_prefix).await
}

pub async fn record_production_csid_revocation(pool:&PgPool,business_id:Uuid,actor_id:i64,profile_id:Uuid,request:RevokeCredentialRequest)->Result<CredentialLifecycleReceipt,EnqueueError>{
    let reason=request.reason.trim(); let portal_reference=request.portal_reference.trim();
    if reason.len()<8{return Err(EnqueueError::Invalid("a specific revocation reason is required".into()));}
    if portal_reference.len()<4{return Err(EnqueueError::Invalid("FATOORA portal revocation reference is required before recording Production CSID revocation".into()));}
    if request.confirmation.trim()!="REVOKE PRODUCTION CSID"{return Err(EnqueueError::Invalid("confirmation must be exactly REVOKE PRODUCTION CSID".into()));}
    let mut tx=pool.begin().await?;
    let row=sqlx::query("SELECT environment,device_id,production_credential_status,credential_generation,production_csid_reference,production_secret_reference,production_certificate_reference FROM zatca_zatcaintegrationprofile WHERE id=$1 AND business_id=$2 FOR UPDATE")
        .bind(profile_id).bind(business_id).fetch_optional(&mut *tx).await?.ok_or(EnqueueError::NotFound)?;
    let environment:String=row.try_get("environment")?; if environment!="production"{return Err(EnqueueError::Invalid("Production CSID revocation applies only to production profiles".into()));}
    let status:String=row.try_get("production_credential_status")?; let generation:i64=row.try_get::<i32,_>("credential_generation")?.into();
    if status=="revoked"{tx.commit().await?;return Ok(CredentialLifecycleReceipt{profile_id,status,generation,portal_reference:portal_reference.to_owned()});}
    for field in ["production_csid_reference","production_secret_reference","production_certificate_reference"]{let value:String=row.try_get(field)?;if value.trim().is_empty(){return Err(EnqueueError::Invalid("Production credential must exist before revocation can be recorded".into()));}}
    let device_id:String=row.try_get("device_id")?;
    sqlx::query("UPDATE zatca_zatcaintegrationprofile SET production_credential_status='revoked',credential_revoked_at=NOW(),phase2_enabled=FALSE,is_active=FALSE,transport_mode='disabled',last_error='Production CSID revoked in FATOORA; replacement/onboarding is required.',metadata=COALESCE(metadata,'{}'::jsonb)||$2::jsonb,updated_at=NOW() WHERE id=$1")
        .bind(profile_id).bind(json!({"credential_revocation":{"portal_reference":portal_reference,"recorded_by":actor_id}})).execute(&mut *tx).await?;
    sqlx::query(r#"INSERT INTO zatca_zatcacredentiallifecycleevent(id,created_at,updated_at,business_id,profile_id,action,generation,status,device_id_snapshot,credential_fingerprint,previous_credential_fingerprint,certificate_serial_number,certificate_issued_at,certificate_expires_at,request_reference,reason,actor_id,metadata)
       VALUES($1,NOW(),NOW(),$2,$3,'revoke',$4,'revoked',$5,'','','',NULL,NULL,$6,$7,$8,$9)"#)
       .bind(Uuid::new_v4()).bind(business_id).bind(profile_id).bind(generation).bind(device_id).bind(portal_reference).bind(reason).bind(actor_id).bind(json!({"authority":"FATOORA portal confirmation","secret_material_retained_outside_event":true})).execute(&mut *tx).await?;
    tx.commit().await?; Ok(CredentialLifecycleReceipt{profile_id,status:"revoked".into(),generation,portal_reference:portal_reference.to_owned()})
}

async fn enqueue_profile_control_job(pool:&PgPool,business_id:Uuid,actor_id:i64,profile_id:Uuid,job_type:&str,action:&str,payload:Value,metadata_updates:Value,subject_prefix:&str)->Result<ControlJobReceipt,EnqueueError>{
    let mut tx=pool.begin().await?;
    let row=sqlx::query("SELECT environment,transport_mode,is_active,onboarding_status,csid_reference,secret_reference,certificate_reference,private_key_reference,production_csid_reference,production_secret_reference,production_certificate_reference,production_credential_status,credential_generation FROM zatca_zatcaintegrationprofile WHERE id=$1 AND business_id=$2 FOR UPDATE")
        .bind(profile_id).bind(business_id).fetch_optional(&mut *tx).await?.ok_or(EnqueueError::NotFound)?;
    let active:bool=row.try_get("is_active")?; let transport:String=row.try_get("transport_mode")?;
    if job_type==ONBOARDING_JOB_TYPE {
        let compliance_credentials_present = ["csid_reference","secret_reference","certificate_reference","private_key_reference"].iter()
            .any(|field| row.try_get::<Option<String>,_>(*field).ok().flatten().map(|value| !value.trim().is_empty()).unwrap_or(false));
        if compliance_credentials_present {
            return Err(EnqueueError::Invalid("Compliance CSID already exists for this profile. First-time onboarding cannot be repeated; use the dedicated credential lifecycle workflow for future renewal or replacement.".into()));
        }
    }
    if job_type==PRODUCTION_CSID_JOB_TYPE {
        let production_credentials_present = ["production_csid_reference","production_secret_reference","production_certificate_reference"].iter()
            .any(|field| row.try_get::<Option<String>,_>(*field).ok().flatten().map(|value| !value.trim().is_empty()).unwrap_or(false));
        if production_credentials_present {
            return Err(EnqueueError::Invalid("Production CSID already exists for this profile. This endpoint is first-issuance only; use the dedicated Production CSID renewal or revocation lifecycle endpoint instead.".into()));
        }
    }
    if job_type==CREDENTIAL_RENEWAL_JOB_TYPE {
        let environment:String=row.try_get("environment")?;
        let status:String=row.try_get("production_credential_status")?;
        if environment!="production"{return Err(EnqueueError::Invalid("Production CSID renewal is available only for production profiles".into()));}
        if matches!(status.as_str(),"revoked"|"revocation_pending"|"expired"){return Err(EnqueueError::Invalid(format!("Production CSID renewal is blocked while credential state is {status}")));}
        for field in ["production_csid_reference","production_secret_reference","production_certificate_reference"]{
            let value:String=row.try_get(field)?; if value.trim().is_empty(){return Err(EnqueueError::Invalid("existing Production CSID, secret and certificate are required for renewal".into()));}
        }
    }
    if !active || transport!="live"{return Err(EnqueueError::Disabled("profile must be active with live transport".into()));}
    let environment:String=row.try_get("environment")?;
    let runtime=sqlx::query("SELECT phase2_enabled,runtime_mode FROM zatca_zatcaphase2runtimecontrol WHERE is_active=TRUE ORDER BY updated_at DESC LIMIT 1")
        .fetch_optional(&mut *tx).await?.ok_or_else(||EnqueueError::Disabled("no active Phase 2 runtime control exists".into()))?;
    if !runtime.try_get::<bool,_>("phase2_enabled")?{return Err(EnqueueError::Disabled("Phase 2 is disabled by runtime control".into()));}
    if environment=="production" && runtime.try_get::<String,_>("runtime_mode")?!="production"{return Err(EnqueueError::Disabled("production onboarding requires production runtime mode".into()));}
    if let Some(existing)=sqlx::query("SELECT attempt.id::text AS attempt_id,job.id::text AS job_id FROM engine_enginejob job JOIN zatca_zatcasubmissionattempt attempt ON attempt.engine_job_id=job.id WHERE job.business_id=$1 AND job.job_type=$2 AND job.aggregate_id=$3 AND job.state IN ('pending','running') AND attempt.status IN ('pending','processing') ORDER BY job.created_at DESC LIMIT 1")
        .bind(business_id).bind(job_type).bind(profile_id.to_string()).fetch_optional(&mut *tx).await?{
        let attempt_id=Uuid::parse_str(&existing.try_get::<String,_>("attempt_id")?).map_err(|_|EnqueueError::Invalid("invalid attempt UUID".into()))?;
        let job_id=Uuid::parse_str(&existing.try_get::<String,_>("job_id")?).map_err(|_|EnqueueError::Invalid("invalid job UUID".into()))?; tx.commit().await?;
        return Ok(ControlJobReceipt{engine_job_id:job_id,submission_attempt_id:attempt_id,profile_id,state:"pending".into(),created:false});
    }
    if metadata_updates.is_object(){
        if job_type==CREDENTIAL_RENEWAL_JOB_TYPE {
            sqlx::query("UPDATE zatca_zatcaintegrationprofile SET metadata=COALESCE(metadata,'{}'::jsonb)||$2::jsonb,last_error='',updated_at=NOW() WHERE id=$1").bind(profile_id).bind(metadata_updates).execute(&mut *tx).await?;
        } else {
            sqlx::query("UPDATE zatca_zatcaintegrationprofile SET metadata=COALESCE(metadata,'{}'::jsonb)||$2::jsonb,onboarding_status='in_progress',last_error='',updated_at=NOW() WHERE id=$1").bind(profile_id).bind(metadata_updates).execute(&mut *tx).await?;
        }
    }
    let job_id=Uuid::new_v4();let attempt_id=Uuid::new_v4();let event_id=Uuid::new_v4();let subject=format!("{}.{}",subject_prefix.trim_end_matches('.'),job_type);
    let idempotency_key=format!("{}:{}:{}",job_type,profile_id,attempt_id);
    sqlx::query(r#"INSERT INTO engine_enginejob(id,created_at,updated_at,job_type,subject,schema_version,idempotency_key,priority,business_id,actor_id,aggregate_type,aggregate_id,payload,result,state,available_at,attempt_count,max_attempts,lease_owner,lease_expires_at,heartbeat_at,dispatch_count,last_dispatched_at,started_at,finished_at,last_error_code,last_error_message,metadata)
       VALUES($1,NOW(),NOW(),$2,$3,1,$4,110,$5,$6,'zatca_profile',$7,$8,'{}'::jsonb,'pending',NOW(),0,3,'',NULL,NULL,0,NULL,NULL,NULL,'','',$9)"#)
       .bind(job_id).bind(job_type).bind(&subject).bind(idempotency_key).bind(business_id).bind(actor_id).bind(profile_id.to_string()).bind(&payload).bind(json!({"runtime":"rust","zatca_control":true,"action":action})).execute(&mut *tx).await?;
    let queue=environment.as_str();
    sqlx::query(r#"INSERT INTO zatca_zatcasubmissionattempt(id,created_at,updated_at,business_id,record_id,action,status,queue_name,request_payload,response_payload,request_hash,response_hash,external_reference,error_message,remote_status,remote_message,remote_error_code,remote_severity,is_retryable,next_retry_at,http_status_code,retry_count,pre_submit_review,pre_submit_review_hash,pre_submit_confirmed_at,pre_submit_confirmed_by_id,production_confirmation_text,submitted_at,completed_at,created_by_id,metadata,transport_executor,transport_contract_version,engine_job_id)
       VALUES($1,NOW(),NOW(),$2,NULL,$3,'pending',$4,'{}'::jsonb,'{}'::jsonb,'','','','','','','','',FALSE,NULL,NULL,0,'{}'::jsonb,'',NULL,NULL,'',NULL,NULL,$5,$6,'rust',1,$7)"#)
       .bind(attempt_id).bind(business_id).bind(action).bind(queue).bind(actor_id).bind(json!({"profile_id":profile_id,"runtime":"rust"})).bind(job_id).execute(&mut *tx).await?;
    let event_payload=json!({"schema_version":1,"event_id":event_id,"job_id":job_id,"job_type":job_type});
    sqlx::query(r#"INSERT INTO engine_outboxevent(id,created_at,updated_at,job_id,event_type,subject,schema_version,aggregate_type,aggregate_id,payload,headers,priority,state,available_at,publish_attempts,max_publish_attempts,locked_by,locked_until,published_at,last_error)
       VALUES($1,NOW(),NOW(),$2,'engine.job.requested.v1',$3,1,'zatca_profile',$4,$5,'{}'::jsonb,110,'pending',NOW(),0,50,'',NULL,NULL,'')"#)
       .bind(event_id).bind(job_id).bind(&subject).bind(profile_id.to_string()).bind(event_payload).execute(&mut *tx).await?;
    tx.commit().await?;Ok(ControlJobReceipt{engine_job_id:job_id,submission_attempt_id:attempt_id,profile_id,state:"pending".into(),created:true})
}


#[derive(Debug, Deserialize)]
struct LocalValidationJobPayload {
    contract_version: i64,
    document_id: String,
    record_id: String,
    profile_id: String,
    snapshot_id: String,
    expected_snapshot_hash: String,
}

#[derive(Debug, Deserialize, Default)]
pub struct LocalValidationRequest {
    #[serde(default)]
    pub profile_id: Option<String>,
}

#[derive(Debug, Serialize)]
pub struct LocalValidationReceipt {
    pub engine_job_id: Uuid,
    pub record_id: Uuid,
    pub state: String,
    pub created: bool,
}

#[derive(Debug, Deserialize)]
struct ComplianceJobPayload {
    contract_version: i64,
    document_id: String,
    record_id: String,
    profile_id: String,
    snapshot_id: String,
    attempt_id: String,
    expected_snapshot_hash: String,
}

#[derive(Debug)]
struct ComplianceContext {
    business_id: String,
    document_id: String,
    record_id: String,
    profile_id: String,
    snapshot_id: String,
    snapshot_hash: String,
    canonical_payload: Value,
    invoice_profile: String,
    invoice_kind: String,
    environment: String,
    transport_mode: String,
    profile_active: bool,
    profile_phase2_enabled: bool,
    certificate_reference: String,
    private_key_reference: String,
    csid_reference: String,
    secret_reference: String,
    attempt_id: String,
    attempt_status: String,
}

#[derive(Debug, Deserialize, Default)]
pub struct ComplianceCheckRequest {
    #[serde(default)]
    pub profile_id: Option<String>,
}

#[derive(Debug, Serialize)]
pub struct ComplianceCheckReceipt {
    pub engine_job_id: Uuid,
    pub submission_attempt_id: Uuid,
    pub record_id: Uuid,
    pub state: String,
    pub created: bool,
}

#[derive(Debug, Error)]
pub enum EnqueueError {
    #[error("database error: {0}")]
    Database(#[from] sqlx::Error),
    #[error("ZATCA document/snapshot/profile was not found")]
    NotFound,
    #[error("ZATCA compliance check is invalid: {0}")]
    Invalid(String),
    #[error("ZATCA compliance check is disabled: {0}")]
    Disabled(String),
}

pub async fn enqueue_local_validation(
    pool: &PgPool, business_id: Uuid, actor_id: i64, document_id: Uuid,
    request: LocalValidationRequest, subject_prefix: &str,
) -> Result<LocalValidationReceipt, EnqueueError> {
    let mut tx = pool.begin().await?;
    let row = sqlx::query(
        r#"SELECT snapshot.id::text AS snapshot_id, snapshot.snapshot_hash, snapshot.is_locked,
                  snapshot.invoice_kind, snapshot.invoice_profile, snapshot.frozen_canonical_payload,
                  profile.id::text AS profile_id, profile.transport_mode, profile.phase2_enabled, profile.is_active,
                  profile.certificate_reference, profile.private_key_reference
           FROM documents_document d
           JOIN zatca_zatcadocumentsnapshot snapshot ON snapshot.document_id=d.id
           JOIN zatca_zatcaintegrationprofile profile ON profile.id=snapshot.integration_profile_id
           WHERE d.id=$1 AND d.business_id=$2 FOR UPDATE OF d, snapshot, profile"#,
    ).bind(document_id).bind(business_id).fetch_optional(&mut *tx).await?.ok_or(EnqueueError::NotFound)?;
    let profile_id: Uuid = row.try_get::<String,_>("profile_id")?.parse().map_err(|_| EnqueueError::Invalid("invalid profile UUID".into()))?;
    if let Some(requested)=request.profile_id.as_deref().map(str::trim).filter(|v|!v.is_empty()) {
        if requested != profile_id.to_string() { return Err(EnqueueError::Invalid("profile_id must match the frozen snapshot profile".into())); }
    }
    if !row.try_get::<bool,_>("is_locked")? || row.try_get::<String,_>("snapshot_hash")?.trim().is_empty() || !row.try_get::<Value,_>("frozen_canonical_payload")?.is_object() {
        return Err(EnqueueError::Invalid("a locked immutable Phase 2 snapshot is required for local validation".into()));
    }
    if row.try_get::<String,_>("transport_mode")? != "live" || !row.try_get::<bool,_>("phase2_enabled")? || !row.try_get::<bool,_>("is_active")? {
        return Err(EnqueueError::Disabled("the snapshot-bound profile is not active for Phase 2 validation".into()));
    }
    for (value,label) in [(row.try_get::<String,_>("certificate_reference")?,"certificate"),(row.try_get::<String,_>("private_key_reference")?,"private key")] {
        if value.trim().is_empty() { return Err(EnqueueError::Invalid(format!("{label} reference is required"))); }
    }
    let runtime = sqlx::query("SELECT phase2_enabled FROM zatca_zatcaphase2runtimecontrol WHERE is_active=TRUE ORDER BY updated_at DESC LIMIT 1")
        .fetch_optional(&mut *tx).await?.ok_or_else(|| EnqueueError::Disabled("no active Phase 2 runtime control exists".into()))?;
    if !runtime.try_get::<bool,_>("phase2_enabled")? { return Err(EnqueueError::Disabled("Phase 2 is disabled by runtime control".into())); }
    let snapshot_id: Uuid = row.try_get::<String,_>("snapshot_id")?.parse().map_err(|_| EnqueueError::Invalid("invalid snapshot UUID".into()))?;
    let snapshot_hash: String = row.try_get("snapshot_hash")?;
    let invoice_kind: String = row.try_get("invoice_kind")?;
    let invoice_profile: String = row.try_get("invoice_profile")?;
    let canonical: Value = row.try_get("frozen_canonical_payload")?;
    let record = sqlx::query("SELECT id::text, integration_profile_id::text AS profile_id, is_immutable, xml_hash, official_xml_hash FROM zatca_zatcadocumentrecord WHERE document_id=$1 FOR UPDATE")
        .bind(document_id).fetch_optional(&mut *tx).await?;
    let record_id = if let Some(record)=record {
        let id: Uuid = record.try_get::<String,_>("id")?.parse().map_err(|_| EnqueueError::Invalid("invalid record UUID".into()))?;
        if record.try_get::<bool,_>("is_immutable")? || !record.try_get::<String,_>("xml_hash")?.is_empty() || !record.try_get::<String,_>("official_xml_hash")?.is_empty() {
            return Err(EnqueueError::Invalid("local validation is unavailable after immutable submission evidence exists".into()));
        }
        if let Some(bound)=record.try_get::<Option<String>,_>("profile_id")?.filter(|v|!v.is_empty()) { if bound != profile_id.to_string() { return Err(EnqueueError::Invalid("existing ZATCA record is bound to another integration profile".into())); }}
        sqlx::query("UPDATE zatca_zatcadocumentrecord SET business_id=$2,integration_profile_id=$3,invoice_kind=$4,invoice_profile=$5,phase_level='phase1',compliance_status='phase1_ready',canonical_payload=$6,sdk_validation_status='pending',sdk_validation_message='Local validation queued.',sdk_validated_at=NULL,validation_errors='{}'::jsonb,updated_at=NOW() WHERE id=$1")
            .bind(id).bind(business_id).bind(profile_id).bind(&invoice_kind).bind(&invoice_profile).bind(&canonical).execute(&mut *tx).await?; id
    } else {
        let id=Uuid::new_v4();
        sqlx::query(r#"INSERT INTO zatca_zatcadocumentrecord (id,created_at,updated_at,business_id,document_id,integration_profile_id,invoice_kind,invoice_profile,phase_level,compliance_status,canonical_payload,validation_errors,qr_code_base64,payload_hash,xml_hash,xml_content,xml_artifact_path,signed_xml_artifact_path,submitted_xml_artifact_path,cleared_xml_content,cleared_xml_artifact_path,official_xml_hash,previous_invoice_hash,invoice_counter_value,sdk_validation_status,sdk_validation_message,sdk_validated_at,last_compliance_message,validated_at,phase1_synced_at,phase2_synced_at,last_submission_reference,is_immutable,locked_at) VALUES ($1,NOW(),NOW(),$2,$3,$4,$5,$6,'phase1','phase1_ready',$7,'{}'::jsonb,'','','','','','','','','','','',0,'pending','Local validation queued.',NULL,'',NULL,NOW(),NULL,'',FALSE,NULL)"#)
            .bind(id).bind(business_id).bind(document_id).bind(profile_id).bind(&invoice_kind).bind(&invoice_profile).bind(&canonical).execute(&mut *tx).await?; id
    };
    if let Some(existing)=sqlx::query("SELECT id::text FROM engine_enginejob WHERE business_id=$1 AND job_type=$2 AND aggregate_id=$3 AND state IN ('pending','running') ORDER BY created_at DESC LIMIT 1")
        .bind(business_id).bind(LOCAL_VALIDATION_JOB_TYPE).bind(record_id.to_string()).fetch_optional(&mut *tx).await? {
        let job_id=Uuid::parse_str(&existing.try_get::<String,_>("id")?).map_err(|_|EnqueueError::Invalid("invalid existing job UUID".into()))?; tx.commit().await?;
        return Ok(LocalValidationReceipt{engine_job_id:job_id,record_id,state:"pending".into(),created:false});
    }
    let job_id=Uuid::new_v4(); let event_id=Uuid::new_v4(); let subject=format!("{}.{}",subject_prefix.trim_end_matches('.'),LOCAL_VALIDATION_JOB_TYPE);
    let payload=json!({"contract_version":CONTRACT_VERSION,"document_id":document_id,"record_id":record_id,"profile_id":profile_id,"snapshot_id":snapshot_id,"expected_snapshot_hash":snapshot_hash});
    let idempotency_key=format!("zatca-local-validation:{record_id}:{snapshot_hash}:{job_id}");
    sqlx::query(r#"INSERT INTO engine_enginejob (id,created_at,updated_at,job_type,subject,schema_version,idempotency_key,priority,business_id,actor_id,aggregate_type,aggregate_id,payload,result,state,available_at,attempt_count,max_attempts,lease_owner,lease_expires_at,heartbeat_at,dispatch_count,last_dispatched_at,started_at,finished_at,last_error_code,last_error_message,metadata) VALUES ($1,NOW(),NOW(),$2,$3,1,$4,104,$5,$6,'zatca_record',$7,$8,'{}'::jsonb,'pending',NOW(),0,2,'',NULL,NULL,0,NULL,NULL,NULL,'','',$9)"#)
        .bind(job_id).bind(LOCAL_VALIDATION_JOB_TYPE).bind(&subject).bind(&idempotency_key).bind(business_id).bind(actor_id).bind(record_id.to_string()).bind(&payload).bind(json!({"zatca":true,"local_validation":true,"runtime":"rust","remote_submission":false})).execute(&mut *tx).await?;
    let event_payload=json!({"schema_version":1,"event_id":event_id,"job_id":job_id,"job_type":LOCAL_VALIDATION_JOB_TYPE});
    sqlx::query(r#"INSERT INTO engine_outboxevent (id,created_at,updated_at,job_id,event_type,subject,schema_version,aggregate_type,aggregate_id,payload,headers,priority,state,available_at,publish_attempts,max_publish_attempts,locked_by,locked_until,published_at,last_error) VALUES ($1,NOW(),NOW(),$2,'engine.job.requested.v1',$3,1,'zatca_record',$4,$5,'{}'::jsonb,104,'pending',NOW(),0,50,'',NULL,NULL,'')"#)
        .bind(event_id).bind(job_id).bind(&subject).bind(record_id.to_string()).bind(event_payload).execute(&mut *tx).await?;
    tx.commit().await?; Ok(LocalValidationReceipt{engine_job_id:job_id,record_id,state:"pending".into(),created:true})
}

pub async fn enqueue_compliance_check(
    pool: &PgPool,
    business_id: Uuid,
    actor_id: i64,
    document_id: Uuid,
    request: ComplianceCheckRequest,
    subject_prefix: &str,
) -> Result<ComplianceCheckReceipt, EnqueueError> {
    let mut tx = pool.begin().await?;
    let row = sqlx::query(
        r#"
        SELECT d.document_mode, d.metadata AS document_metadata,
               snapshot.id::text AS snapshot_id, snapshot.snapshot_hash,
               snapshot.is_locked, snapshot.environment, snapshot.invoice_kind,
               snapshot.invoice_profile, snapshot.integration_profile_id::text AS snapshot_profile_id,
               snapshot.frozen_canonical_payload,
               profile.id::text AS profile_id, profile.transport_mode, profile.phase2_enabled,
               profile.is_active, profile.csid_reference, profile.secret_reference,
               profile.certificate_reference, profile.private_key_reference
        FROM documents_document d
        JOIN zatca_zatcadocumentsnapshot snapshot ON snapshot.document_id=d.id
        JOIN zatca_zatcaintegrationprofile profile ON profile.id=snapshot.integration_profile_id
        WHERE d.id=$1 AND d.business_id=$2
        FOR UPDATE OF d, snapshot, profile
        "#,
    )
    .bind(document_id)
    .bind(business_id)
    .fetch_optional(&mut *tx)
    .await?
    .ok_or(EnqueueError::NotFound)?;

    let profile_id: Uuid = row.try_get::<String, _>("profile_id")?.parse()
        .map_err(|_| EnqueueError::Invalid("invalid profile UUID".into()))?;
    if let Some(requested) = request.profile_id.as_deref().filter(|v| !v.trim().is_empty()) {
        if requested != profile_id.to_string() {
            return Err(EnqueueError::Invalid("profile_id must match the frozen snapshot profile".into()));
        }
    }
    let environment: String = row.try_get("environment")?;
    let transport_mode: String = row.try_get("transport_mode")?;
    let phase2_enabled: bool = row.try_get("phase2_enabled")?;
    let active: bool = row.try_get("is_active")?;
    if transport_mode != "live" || !phase2_enabled || !active {
        return Err(EnqueueError::Disabled("the snapshot-bound profile is not active for live Phase 2 compliance checks".into()));
    }
    let document_metadata: Value = row.try_get("document_metadata")?;
    if document_metadata.get("zatca_compliance_sample").and_then(Value::as_bool) != Some(true) {
        return Err(EnqueueError::Invalid("compliance checks require an explicitly designated zatca_compliance_sample test document; ordinary customer drafts cannot be repurposed for onboarding".into()));
    }
    let locked: bool = row.try_get("is_locked")?;
    let snapshot_hash: String = row.try_get("snapshot_hash")?;
    let canonical: Value = row.try_get("frozen_canonical_payload")?;
    if !locked || snapshot_hash.trim().is_empty() || !canonical.is_object() {
        return Err(EnqueueError::Invalid("a locked immutable ZATCA snapshot is required".into()));
    }
    for (field, label) in [
        (row.try_get::<String, _>("csid_reference")?, "compliance CSID"),
        (row.try_get::<String, _>("secret_reference")?, "compliance secret"),
        (row.try_get::<String, _>("certificate_reference")?, "certificate"),
        (row.try_get::<String, _>("private_key_reference")?, "private key"),
    ] {
        if field.trim().is_empty() {
            return Err(EnqueueError::Invalid(format!("{label} reference is required")));
        }
    }

    // Enforce the global Phase 2 runtime control, but compliance checks never need
    // production live-transport approval because they are sandbox/simulation only.
    let runtime = sqlx::query(
        "SELECT phase2_enabled, runtime_mode FROM zatca_zatcaphase2runtimecontrol WHERE is_active=TRUE ORDER BY updated_at DESC LIMIT 1",
    )
    .fetch_optional(&mut *tx)
    .await?
    .ok_or_else(|| EnqueueError::Disabled("no active Phase 2 runtime control exists".into()))?;
    let runtime_enabled: bool = runtime.try_get("phase2_enabled")?;
    let runtime_mode: String = runtime.try_get("runtime_mode")?;
    if !runtime_enabled {
        return Err(EnqueueError::Disabled("Phase 2 is disabled by the active runtime control".into()));
    }
    if environment == "production" && runtime_mode != "production" {
        return Err(EnqueueError::Disabled("production-profile compliance checks require the Phase 2 production runtime mode".into()));
    }

    let snapshot_id: Uuid = row.try_get::<String, _>("snapshot_id")?.parse()
        .map_err(|_| EnqueueError::Invalid("invalid snapshot UUID".into()))?;
    let invoice_kind: String = row.try_get("invoice_kind")?;
    let invoice_profile: String = row.try_get("invoice_profile")?;
    let scenario_already_passed: bool = sqlx::query_scalar(
        r#"SELECT EXISTS(
            SELECT 1 FROM zatca_zatcasubmissionattempt attempt
            JOIN zatca_zatcadocumentrecord record ON record.id=attempt.record_id
            JOIN zatca_zatcaintegrationprofile profile ON profile.id=record.integration_profile_id
            WHERE attempt.queue_name=profile.environment AND attempt.business_id=$1 AND record.integration_profile_id=$2
              AND attempt.action='compliance_check' AND attempt.status='succeeded'
              AND attempt.transport_executor='rust' AND attempt.http_status_code BETWEEN 200 AND 299
              AND attempt.request_payload->>'sdk_validation_status'='passed'
              AND attempt.response_payload->'validationResults'->>'status' IN ('PASS','PASSED','WARNING')
              AND COALESCE(attempt.response_payload->'validationResults'->'errorMessages','[]'::jsonb)='[]'::jsonb
              AND COALESCE(attempt.response_payload->'validationResults'->'errors','[]'::jsonb)='[]'::jsonb
              AND record.invoice_profile=$3 AND record.invoice_kind=$4
        )"#,
    )
    .bind(business_id).bind(profile_id).bind(&invoice_profile).bind(&invoice_kind)
    .fetch_one(&mut *tx).await?;
    if scenario_already_passed {
        return Err(EnqueueError::Invalid(format!("the {invoice_profile} {invoice_kind} compliance scenario has already passed for this profile")));
    }

    let record_row = sqlx::query(
        "SELECT id::text, integration_profile_id::text AS profile_id, is_immutable, xml_hash, official_xml_hash FROM zatca_zatcadocumentrecord WHERE document_id=$1 FOR UPDATE",
    )
    .bind(document_id)
    .fetch_optional(&mut *tx)
    .await?;
    let record_id = if let Some(record) = record_row {
        let record_id: Uuid = record.try_get::<String, _>("id")?.parse()
            .map_err(|_| EnqueueError::Invalid("invalid record UUID".into()))?;
        let bound: Option<String> = record.try_get("profile_id")?;
        if let Some(bound) = bound.filter(|v| !v.is_empty()) {
            if bound != profile_id.to_string() {
                return Err(EnqueueError::Invalid("existing ZATCA record is bound to another integration profile".into()));
            }
        }
        let immutable: bool = record.try_get("is_immutable")?;
        let xml_hash: String = record.try_get("xml_hash")?;
        let official_xml_hash: String = record.try_get("official_xml_hash")?;
        if immutable || !xml_hash.is_empty() || !official_xml_hash.is_empty() {
            return Err(EnqueueError::Invalid("use a fresh Phase 2 test document for compliance checking; this record already contains immutable submission evidence".into()));
        }
        sqlx::query(
            r#"UPDATE zatca_zatcadocumentrecord
               SET business_id=$2, integration_profile_id=$3, invoice_kind=$4, invoice_profile=$5,
                   phase_level='phase1', compliance_status='phase1_ready', canonical_payload=$6,
                   validation_errors='{}'::jsonb, validated_at=NOW(), phase1_synced_at=NOW(),
                   last_compliance_message='Phase 1 state prepared by the Rust authoritative compliance-check runtime.',
                   updated_at=NOW()
               WHERE id=$1"#,
        )
        .bind(record_id).bind(business_id).bind(profile_id).bind(&invoice_kind).bind(&invoice_profile).bind(&canonical)
        .execute(&mut *tx).await?;
        record_id
    } else {
        let record_id = Uuid::new_v4();
        sqlx::query(
            r#"INSERT INTO zatca_zatcadocumentrecord (
               id,created_at,updated_at,business_id,document_id,integration_profile_id,invoice_kind,invoice_profile,
               phase_level,compliance_status,canonical_payload,validation_errors,qr_code_base64,payload_hash,xml_hash,xml_content,
               xml_artifact_path,signed_xml_artifact_path,submitted_xml_artifact_path,cleared_xml_content,cleared_xml_artifact_path,
               official_xml_hash,previous_invoice_hash,invoice_counter_value,sdk_validation_status,sdk_validation_message,
               sdk_validated_at,last_compliance_message,validated_at,phase1_synced_at,phase2_synced_at,last_submission_reference,
               is_immutable,locked_at)
               VALUES ($1,NOW(),NOW(),$2,$3,$4,$5,$6,'phase1','phase1_ready',$7,'{}'::jsonb,'','','','','','','','','','','',0,'','',NULL,
               'Phase 1 state prepared by the Rust authoritative compliance-check runtime.',NOW(),NOW(),NULL,'',FALSE,NULL)"#,
        )
        .bind(record_id).bind(business_id).bind(document_id).bind(profile_id).bind(&invoice_kind).bind(&invoice_profile).bind(&canonical)
        .execute(&mut *tx).await?;
        record_id
    };

    // One active compliance job for the same record/profile at a time.
    if let Some(existing) = sqlx::query(
        r#"SELECT attempt.id::text AS attempt_id, attempt.engine_job_id::text AS job_id
           FROM zatca_zatcasubmissionattempt attempt
           JOIN engine_enginejob job ON job.id=attempt.engine_job_id
           WHERE attempt.record_id=$1 AND attempt.action='compliance_check' AND attempt.status IN ('pending','processing')
             AND job.state IN ('pending','running')
           ORDER BY attempt.created_at DESC LIMIT 1"#,
    )
    .bind(record_id)
    .fetch_optional(&mut *tx)
    .await? {
        let attempt_id = existing.try_get::<String, _>("attempt_id")?.parse()
            .map_err(|_| EnqueueError::Invalid("invalid existing attempt UUID".into()))?;
        let job_id = existing.try_get::<String, _>("job_id")?.parse()
            .map_err(|_| EnqueueError::Invalid("invalid existing job UUID".into()))?;
        tx.commit().await?;
        return Ok(ComplianceCheckReceipt { engine_job_id: job_id, submission_attempt_id: attempt_id, record_id, state: "pending".into(), created: false });
    }

    let attempt_id = Uuid::new_v4();
    let job_id = Uuid::new_v4();
    let event_id = Uuid::new_v4();
    let idempotency_key = format!("zatca-compliance:{}:{}:{}:{}", profile_id, document_id, snapshot_hash, attempt_id);
    let subject = format!("{}.{}", subject_prefix.trim_end_matches('.'), COMPLIANCE_CHECK_JOB_TYPE);
    let job_payload = json!({
        "contract_version": CONTRACT_VERSION,
        "document_id": document_id,
        "record_id": record_id,
        "profile_id": profile_id,
        "snapshot_id": snapshot_id,
        "attempt_id": attempt_id,
        "expected_snapshot_hash": snapshot_hash,
    });
    sqlx::query(
        r#"INSERT INTO engine_enginejob (
           id,created_at,updated_at,job_type,subject,schema_version,idempotency_key,priority,business_id,actor_id,
           aggregate_type,aggregate_id,payload,result,state,available_at,attempt_count,max_attempts,lease_owner,
           lease_expires_at,heartbeat_at,dispatch_count,last_dispatched_at,started_at,finished_at,last_error_code,last_error_message,metadata)
           VALUES ($1,NOW(),NOW(),$2,$3,1,$4,105,$5,$6,'zatca_record',$7,$8,'{}'::jsonb,'pending',NOW(),0,3,'',NULL,NULL,0,NULL,NULL,NULL,'','',$9)"#,
    )
    .bind(job_id).bind(COMPLIANCE_CHECK_JOB_TYPE).bind(&subject).bind(&idempotency_key).bind(business_id).bind(actor_id)
    .bind(record_id.to_string()).bind(&job_payload).bind(json!({"zatca":true,"compliance_check":true,"runtime":"rust"}))
    .execute(&mut *tx).await?;

    let queue_name = environment.as_str();
    sqlx::query(
        r#"INSERT INTO zatca_zatcasubmissionattempt (
           id,created_at,updated_at,business_id,record_id,action,status,queue_name,request_payload,response_payload,
           request_hash,response_hash,external_reference,error_message,remote_status,remote_message,remote_error_code,
           remote_severity,is_retryable,next_retry_at,http_status_code,retry_count,pre_submit_review,pre_submit_review_hash,
           pre_submit_confirmed_at,pre_submit_confirmed_by_id,production_confirmation_text,submitted_at,completed_at,
           created_by_id,metadata,transport_executor,transport_contract_version,engine_job_id)
           VALUES ($1,NOW(),NOW(),$2,$3,'compliance_check','pending',$4,'{}'::jsonb,'{}'::jsonb,'','','','','','','','',FALSE,NULL,NULL,0,
           '{}'::jsonb,'',NULL,NULL,'',NULL,NULL,$5,$6,'rust',1,$7)"#,
    )
    .bind(attempt_id).bind(business_id).bind(record_id).bind(queue_name).bind(actor_id)
    .bind(json!({"runtime":"rust","profile_id":profile_id,"snapshot_id":snapshot_id,"document_id":document_id}))
    .bind(job_id)
    .execute(&mut *tx).await?;

    let event_payload = json!({"schema_version":1,"event_id":event_id,"job_id":job_id,"job_type":COMPLIANCE_CHECK_JOB_TYPE});
    sqlx::query(
        r#"INSERT INTO engine_outboxevent (
           id,created_at,updated_at,job_id,event_type,subject,schema_version,aggregate_type,aggregate_id,payload,headers,priority,state,
           available_at,publish_attempts,max_publish_attempts,locked_by,locked_until,published_at,last_error)
           VALUES ($1,NOW(),NOW(),$2,'engine.job.requested.v1',$3,1,'zatca_record',$4,$5,'{}'::jsonb,105,'pending',NOW(),0,50,'',NULL,NULL,'')"#,
    )
    .bind(event_id).bind(job_id).bind(&subject).bind(record_id.to_string()).bind(event_payload)
    .execute(&mut *tx).await?;

    tx.commit().await?;
    Ok(ComplianceCheckReceipt { engine_job_id: job_id, submission_attempt_id: attempt_id, record_id, state: "pending".into(), created: true })
}

async fn load_compliance_context(pool: &PgPool, engine_job_id: &str, payload: &ComplianceJobPayload) -> Result<ComplianceContext, ControlError> {
    let row = sqlx::query(
        r#"SELECT
             job.business_id::text AS business_id,
             document.id::text AS document_id,
             record.id::text AS record_id,
             profile.id::text AS profile_id,
             snapshot.id::text AS snapshot_id,
             snapshot.snapshot_hash,
             snapshot.is_locked,
             snapshot.frozen_canonical_payload AS canonical_payload,
             snapshot.invoice_profile, snapshot.invoice_kind,
             profile.environment, profile.transport_mode, profile.is_active AS profile_active,
             profile.phase2_enabled AS profile_phase2_enabled,
             profile.certificate_reference, profile.private_key_reference,
             profile.csid_reference, profile.secret_reference,
             attempt.id::text AS attempt_id, attempt.status AS attempt_status
           FROM engine_enginejob job
           JOIN zatca_zatcasubmissionattempt attempt ON attempt.engine_job_id=job.id
           JOIN zatca_zatcadocumentrecord record ON record.id=attempt.record_id
           JOIN documents_document document ON document.id=record.document_id
           JOIN zatca_zatcaintegrationprofile profile ON profile.id=record.integration_profile_id
           JOIN zatca_zatcadocumentsnapshot snapshot ON snapshot.document_id=document.id
           WHERE job.id=$1::uuid AND job.job_type=$2
             AND record.id=$3::uuid AND profile.id=$4::uuid AND snapshot.id=$5::uuid AND attempt.id=$6::uuid"#,
    )
    .bind(engine_job_id).bind(COMPLIANCE_CHECK_JOB_TYPE).bind(&payload.record_id).bind(&payload.profile_id)
    .bind(&payload.snapshot_id).bind(&payload.attempt_id)
    .fetch_optional(pool).await?
    .ok_or_else(|| ControlError::Contract("queued compliance-check objects no longer match authoritative database state".into()))?;

    let locked: bool = row.try_get("is_locked")?;
    if !locked {
        return Err(ControlError::Contract("frozen snapshot is no longer locked".into()));
    }
    Ok(ComplianceContext {
        business_id: row.try_get("business_id")?, document_id: row.try_get("document_id")?, record_id: row.try_get("record_id")?,
        profile_id: row.try_get("profile_id")?, snapshot_id: row.try_get("snapshot_id")?, snapshot_hash: row.try_get("snapshot_hash")?,
        canonical_payload: row.try_get("canonical_payload")?, invoice_profile: row.try_get("invoice_profile")?, invoice_kind: row.try_get("invoice_kind")?,
        environment: row.try_get("environment")?, transport_mode: row.try_get("transport_mode")?, profile_active: row.try_get("profile_active")?,
        profile_phase2_enabled: row.try_get("profile_phase2_enabled")?, certificate_reference: row.try_get("certificate_reference")?,
        private_key_reference: row.try_get("private_key_reference")?, csid_reference: row.try_get("csid_reference")?, secret_reference: row.try_get("secret_reference")?,
        attempt_id: row.try_get("attempt_id")?, attempt_status: row.try_get("attempt_status")?,
    })
}

fn validate_compliance_context(context: &ComplianceContext, payload: &ComplianceJobPayload) -> Result<(), ControlError> {
    if context.document_id != payload.document_id || context.record_id != payload.record_id || context.profile_id != payload.profile_id
        || context.snapshot_id != payload.snapshot_id || context.attempt_id != payload.attempt_id {
        return Err(ControlError::Contract("compliance-check identifiers changed after enqueue".into()));
    }
    if context.snapshot_hash != payload.expected_snapshot_hash || context.snapshot_hash.trim().is_empty() {
        return Err(ControlError::Contract("frozen snapshot hash changed after enqueue".into()));
    }
    if !context.canonical_payload.is_object() {
        return Err(ControlError::Contract("frozen canonical payload is unavailable".into()));
    }
    if context.transport_mode != "live" || !context.profile_active || !context.profile_phase2_enabled {
        return Err(ControlError::Contract("profile is no longer active for live compliance checks".into()));
    }
    for (value, label) in [
        (&context.certificate_reference, "certificate"), (&context.private_key_reference, "private key"),
        (&context.csid_reference, "compliance CSID"), (&context.secret_reference, "compliance secret"),
    ] {
        if value.trim().is_empty() {
            return Err(ControlError::Contract(format!("{label} reference is missing")));
        }
    }
    Ok(())
}

async fn read_chain_preview(pool: &PgPool, business_id: &str, profile_id: &str) -> Result<(String, u32), ControlError> {
    if let Some(row) = sqlx::query(
        "SELECT latest_invoice_hash, latest_invoice_counter_value::bigint AS icv FROM zatca_zatcaegssequence WHERE business_id=$1::uuid AND profile_id=$2::uuid AND is_active=TRUE",
    )
    .bind(business_id).bind(profile_id).fetch_optional(pool).await? {
        let hash: String = row.try_get("latest_invoice_hash")?;
        let counter: i64 = row.try_get("icv")?;
        let next = u32::try_from(counter.saturating_add(1)).map_err(|_| ControlError::Contract("EGS counter exceeds supported range".into()))?;
        return Ok((hash, next.max(1)));
    }
    Ok((String::new(), 1))
}

async fn mark_attempt_processing(pool: &PgPool, attempt_id: &str, request_hash: &str, request_payload: Value) -> Result<(), ControlError> {
    sqlx::query(
        r#"UPDATE zatca_zatcasubmissionattempt
           SET status='processing', request_hash=$2, request_payload=$3, submitted_at=COALESCE(submitted_at,NOW()),
               error_message='', is_retryable=FALSE, next_retry_at=NULL, transport_executor='rust', updated_at=NOW()
           WHERE id=$1::uuid"#,
    )
    .bind(attempt_id).bind(request_hash).bind(request_payload).execute(pool).await?;
    Ok(())
}

async fn finalize_attempt_failure(pool: &PgPool, attempt_id: &str, message: &str, retryable: bool) -> Result<(), ControlError> {
    sqlx::query(
        r#"UPDATE zatca_zatcasubmissionattempt
           SET status=CASE WHEN $3 THEN 'pending' ELSE 'failed' END, error_message=$2,
               remote_status=CASE WHEN $3 THEN 'connection_failed' ELSE 'ambiguous' END,
               is_retryable=$3, next_retry_at=CASE WHEN $3 THEN NOW()+INTERVAL '15 seconds' ELSE NULL END,
               completed_at=CASE WHEN $3 THEN NULL ELSE NOW() END, updated_at=NOW()
           WHERE id=$1::uuid"#,
    ).bind(attempt_id).bind(message).bind(retryable).execute(pool).await?;
    Ok(())
}

async fn finalize_attempt_response(pool: &PgPool, attempt_id: &str, http_status: StatusCode, response_payload: &Value, ok: bool, message: &str) -> Result<(), ControlError> {
    let response_hash = sha256_hex(serde_json::to_vec(response_payload).unwrap_or_default().as_slice());
    sqlx::query(
        r#"UPDATE zatca_zatcasubmissionattempt
           SET status=CASE WHEN $4 THEN 'succeeded' ELSE 'rejected' END,
               http_status_code=$2, response_payload=$3, response_hash=$5, error_message=CASE WHEN $4 THEN '' ELSE $6 END,
               remote_status=CASE WHEN $4 THEN 'accepted' ELSE 'rejected' END, remote_message=$6,
               is_retryable=FALSE, next_retry_at=NULL, completed_at=NOW(), updated_at=NOW()
           WHERE id=$1::uuid"#,
    )
    .bind(attempt_id).bind(i32::from(http_status.as_u16())).bind(response_payload).bind(ok).bind(response_hash).bind(message)
    .execute(pool).await?;
    Ok(())
}

fn csr_organization_unit(metadata: &Value, identifier: &str, branch: &str) -> Result<String, ControlError> {
    let explicit = json_string(metadata, "csr_organization_unit_name");
    if identifier.as_bytes().get(10) == Some(&b'1') {
        if explicit.len() != 10 || !explicit.bytes().all(|b| b.is_ascii_digit()) {
            return Err(ControlError::Contract("VAT-group onboarding requires csr_organization_unit_name to contain the actual member's 10-digit TIN; it cannot be inferred from the group VAT number".into()));
        }
        return Ok(explicit);
    }
    first_nonempty(&[explicit, branch.to_owned()]).ok_or_else(|| ControlError::Contract("CSR organization unit requires the issuing branch name".into()))
}

fn csr_taxpayer_identifier(metadata: &Value, vat: &str) -> Result<String, ControlError> {
    let explicit=json_string(metadata,"csr_organization_identifier");
    if !explicit.trim().is_empty() && explicit.trim()!=vat { return Err(ControlError::Contract("CSR taxpayer VAT must match this business's registered VAT number".into())); }
    Ok(vat.to_owned())
}

fn compliance_invoice_path(environment: &str) -> Result<&'static str, ControlError> {
    match environment {
        "sandbox" => Ok("/e-invoicing/developer-portal/compliance/invoices"),
        "simulation" => Ok("/e-invoicing/simulation/compliance/invoices"),
        "production" => Ok("/e-invoicing/core/compliance/invoices"),
        other => Err(ControlError::Contract(format!("unsupported ZATCA environment {other:?}"))),
    }
}

fn compliance_response_ok(payload: &Value, status: StatusCode) -> bool {
    if !status.is_success() {
        return false;
    }
    let validation = payload.get("validationResults").or_else(|| payload.get("validation_results"));
    if let Some(validation) = validation.and_then(Value::as_object) {
        if validation.get("errorMessages").is_some_and(non_empty_json) || validation.get("errors").is_some_and(non_empty_json) {
            return false;
        }
    }
    docgen_zatca_engine::gateway_response::gateway_outcome(payload, "compliance")
        == docgen_zatca_engine::gateway_response::GatewayOutcome::Accepted
}

#[cfg(test)]
mod response_tests {
    use super::*;

    #[test]
    fn csr_uses_actual_group_member_tin_without_inventing_it() {
        assert_eq!(csr_organization_unit(&json!({}),"300526831400003","Riyadh").unwrap(),"Riyadh");
        assert!(csr_organization_unit(&json!({}),"310000000110003","Riyadh").is_err());
        assert_eq!(csr_organization_unit(&json!({"csr_organization_unit_name":"1010000000"}),"310000000110003","Riyadh").unwrap(),"1010000000");
        assert!(csr_organization_unit(&json!({"csr_organization_unit_name":"made-up"}),"310000000110003","Riyadh").is_err());
        assert_eq!(csr_taxpayer_identifier(&json!({}),"300526831400003").unwrap(),"300526831400003");
        assert!(csr_taxpayer_identifier(&json!({"csr_organization_identifier":"310000000110003"}),"300526831400003").is_err());
        assert!(validate_saudi_vat("300526831400003").is_ok());
        assert!(validate_saudi_vat("310000000110003").is_ok());
        assert!(validate_saudi_vat("3005268314000A3").is_err());
    }

    #[test]
    fn onboarding_compliance_requires_explicit_gateway_validation() {
        for body in [json!({}), json!({"raw_text":"OK"}), json!({"validationResults":{"status":"ERROR"}}),
            json!({"validationResults":{"status":"PASS", "errorMessages":[{"code":"BR-1"}]}})] {
            assert!(!compliance_response_ok(&body, StatusCode::OK));
        }
        let body = json!({"validationResults":{"status":"PASS", "errorMessages":[]}});
        assert!(compliance_response_ok(&body, StatusCode::OK));
        assert!(!compliance_response_ok(&body, StatusCode::BAD_REQUEST));
    }
}

fn non_empty_json(value: &Value) -> bool {
    match value {
        Value::Null => false,
        Value::String(value) => !value.trim().is_empty(),
        Value::Array(value) => !value.is_empty(),
        Value::Object(value) => !value.is_empty(),
        _ => true,
    }
}

fn response_message(payload: &Value) -> String {
    let mut values = Vec::new();
    for key in ["message", "error", "errorMessage", "dispositionMessage"] {
        if let Some(value) = payload.get(key).and_then(Value::as_str).filter(|v| !v.trim().is_empty()) {
            values.push(value.trim().to_owned());
        }
    }
    if let Some(validation) = payload.get("validationResults").or_else(|| payload.get("validation_results")).and_then(Value::as_object) {
        for key in ["infoMessages", "warningMessages", "errorMessages", "warnings", "errors"] {
            if let Some(value) = validation.get(key) {
                match value {
                    Value::Array(items) => values.extend(items.iter().filter_map(|item| item.as_str()).map(str::to_owned)),
                    Value::String(item) if !item.trim().is_empty() => values.push(item.clone()),
                    _ => {}
                }
            }
        }
    }
    values.join(" | ")
}

fn safe_artifact_path(root: &Path, relative: &str) -> Result<PathBuf, ControlError> {
    let relative = Path::new(relative.trim().trim_start_matches(|c| c == '/' || c == '\\'));
    if relative.as_os_str().is_empty() || relative.is_absolute() || relative.components().any(|component| matches!(component, Component::ParentDir | Component::RootDir | Component::Prefix(_))) {
        return Err(ControlError::Artifact("unsafe ZATCA artifact path".into()));
    }
    Ok(root.join(relative))
}

fn sha256_hex(value: &[u8]) -> String {
    format!("{:x}", Sha256::digest(value))
}

fn truncate(value: &str, max: usize) -> String {
    value.chars().take(max).collect()
}

fn env_bool(key: &'static str, default: bool) -> Result<bool, ConfigError> {
    match std::env::var(key) {
        Ok(value) => match value.trim().to_ascii_lowercase().as_str() {
            "1" | "true" | "yes" | "on" => Ok(true),
            "0" | "false" | "no" | "off" => Ok(false),
            _ => Err(ConfigError::Invalid { key, message: "expected true/false".into() }),
        },
        Err(_) => Ok(default),
    }
}

fn parse_u64(key: &'static str, default: u64, min: u64, max: u64) -> Result<u64, ConfigError> {
    let value = std::env::var(key).ok().map(|v| v.trim().parse::<u64>()).transpose()
        .map_err(|_| ConfigError::Invalid { key, message: "expected an integer".into() })?.unwrap_or(default);
    if !(min..=max).contains(&value) {
        return Err(ConfigError::Invalid { key, message: format!("must be between {min} and {max}") });
    }
    Ok(value)
}

async fn mark_attempt_sending(pool:&PgPool,attempt_id:&str)->Result<(),ControlError>{sqlx::query("UPDATE zatca_zatcasubmissionattempt SET remote_status='sending',updated_at=NOW() WHERE id=$1::uuid").bind(attempt_id).execute(pool).await?;Ok(())}
async fn persist_remote_checkpoint(pool:&PgPool,job_id:&str,kind:&str,token:&str,secret:&str,request_id:&str,http_status:u16)->Result<(),ControlError>{let box_=CheckpointSecretBox::from_env().map_err(|e|ControlError::Credential(e.to_string()))?;let token_sealed=box_.seal(token).map_err(|e|ControlError::Credential(e.to_string()))?;let secret_sealed=box_.seal(secret).map_err(|e|ControlError::Credential(e.to_string()))?;sqlx::query("UPDATE engine_enginejob SET result=COALESCE(result,'{}'::jsonb)||$2::jsonb,updated_at=NOW() WHERE id=$1::uuid").bind(job_id).bind(json!({"remote_checkpoint":{"kind":kind,"token_sealed":token_sealed,"secret_sealed":secret_sealed,"request_id":request_id,"http_status":http_status}})).execute(pool).await?;Ok(())}
fn sealed_remote_checkpoint(result:&Value,kind:&str)->Option<(String,String,String,u16)>{let c=result.get("remote_checkpoint")?;if c.get("kind")?.as_str()?!=kind{return None;}Some((c.get("token_sealed")?.as_str()?.to_owned(),c.get("secret_sealed")?.as_str()?.to_owned(),c.get("request_id").and_then(Value::as_str).unwrap_or_default().to_owned(),c.get("http_status").and_then(Value::as_u64).unwrap_or(200) as u16))}
async fn finalize_onboarding_local(engine:&ZatcaControlEngine,pool:&PgPool,engine_job_id:&str,row:&sqlx::postgres::PgRow,profile_id:&str,token:&str,secret:&str,request_id:&str,http_status:u16)->Result<Value,ControlError>{
    let business_id:String=row.try_get("business_id")?;
    let environment:String=row.try_get("environment")?;
    let key_row=sqlx::query("SELECT private_key_reference,csr_reference FROM zatca_zatcaintegrationprofile WHERE id=$1::uuid").bind(profile_id).fetch_one(pool).await?;
    let key_ref:String=key_row.try_get("private_key_reference")?; let csr_ref:String=key_row.try_get("csr_reference")?;
    if key_ref.trim().is_empty()||csr_ref.trim().is_empty(){return Err(ControlError::Contract("onboarding recovery cannot continue because the SDK private-key/CSR references are missing".into()));}
    let csid_ref=engine.secrets.write(&business_id,profile_id,"compliance_binary_security_token","txt",token).await.map_err(|e|ControlError::Credential(e.to_string()))?;
    let secret_ref=engine.secrets.write(&business_id,profile_id,"compliance_secret","txt",secret).await.map_err(|e|ControlError::Credential(e.to_string()))?;
    let cert_ref=engine.secrets.write(&business_id,profile_id,"compliance_certificate","txt",token).await.map_err(|e|ControlError::Credential(e.to_string()))?;
    let enabled=environment!="production";
    sqlx::query(r#"UPDATE zatca_zatcaintegrationprofile SET csid_reference=$2,secret_reference=$3,certificate_reference=$4,onboarding_status=CASE WHEN $5 THEN 'enabled' ELSE 'in_progress' END,phase2_enabled=TRUE,onboarded_at=CASE WHEN $5 THEN NOW() ELSE NULL END,last_error='',metadata=COALESCE(metadata,'{}'::jsonb)||$6::jsonb,updated_at=NOW() WHERE id=$1::uuid"#)
        .bind(profile_id).bind(csid_ref).bind(secret_ref).bind(cert_ref).bind(enabled).bind(json!({"runtime":"rust","compliance_request_id":request_id,"onboarding_last_exchange":{"http_status_code":http_status,"credentials_received":true}})).execute(pool).await?;
    let attempt_id:String=row.try_get("attempt_id")?;
    finalize_attempt_response(pool,&attempt_id,StatusCode::from_u16(http_status).unwrap_or(StatusCode::OK),&json!({"credentials_received":true}),true,"Compliance CSID issued").await?;
    redact_job_secret(pool,engine_job_id).await?;
    Ok(json!({"profile_id":profile_id,"status":if enabled{"enabled"}else{"in_progress"},"environment":environment,"request_id":request_id,"recovered_from_checkpoint":true}))
}
fn certificate_metadata(token:&str)->(String,String,Option<i64>,Option<i64>){
    let clean=pem_body(token); let der=STANDARD.decode(clean.as_bytes()).unwrap_or_else(|_|token.as_bytes().to_vec());
    let fingerprint=Sha256::digest(&der).iter().map(|b|format!("{b:02x}")).collect::<String>();
    match parse_x509_certificate(&der){Ok((_,cert))=>(fingerprint,cert.raw_serial_as_string(),Some(cert.validity().not_before.timestamp()),Some(cert.validity().not_after.timestamp())),Err(_)=>(fingerprint,String::new(),None,None)}
}

async fn finalize_production_csid_local(engine:&ZatcaControlEngine,pool:&PgPool,row:&sqlx::postgres::PgRow,profile_id:&str,token:&str,secret:&str,request_id:&str,http_status:u16)->Result<Value,ControlError>{
    let business_id:String=row.try_get("business_id")?; let environment:String=row.try_get("environment")?;
    let csid_ref=engine.secrets.write(&business_id,profile_id,"production_binary_security_token","txt",token).await.map_err(|e|ControlError::Credential(e.to_string()))?;
    let secret_ref=engine.secrets.write(&business_id,profile_id,"production_secret","txt",secret).await.map_err(|e|ControlError::Credential(e.to_string()))?;
    let cert_ref=engine.secrets.write(&business_id,profile_id,"production_certificate","txt",token).await.map_err(|e|ControlError::Credential(e.to_string()))?;
    let (fingerprint,serial,issued_at,expires_at)=certificate_metadata(token);
    let mut tx=pool.begin().await?;
    let profile=sqlx::query("SELECT business_id,device_id,credential_generation FROM zatca_zatcaintegrationprofile WHERE id=$1::uuid FOR UPDATE").bind(profile_id).fetch_one(&mut *tx).await?;
    let generation:i32=profile.try_get("credential_generation")?; let generation=std::cmp::max(generation,1);
    sqlx::query(r#"UPDATE zatca_zatcaintegrationprofile SET production_csid_reference=$2,production_secret_reference=$3,production_certificate_reference=$4,certificate_reference=$4,onboarding_status='enabled',phase2_enabled=TRUE,production_credential_status='active',credential_generation=$5,credential_rotated_at=NOW(),certificate_serial_number=$6,certificate_issued_at=CASE WHEN $7::bigint IS NULL THEN certificate_issued_at ELSE to_timestamp($7) END,certificate_expires_at=CASE WHEN $8::bigint IS NULL THEN certificate_expires_at ELSE to_timestamp($8) END,onboarded_at=NOW(),last_error='',metadata=COALESCE(metadata,'{}'::jsonb)||$9::jsonb,updated_at=NOW() WHERE id=$1::uuid"#)
      .bind(profile_id).bind(csid_ref).bind(secret_ref).bind(cert_ref).bind(generation).bind(&serial).bind(issued_at).bind(expires_at).bind(json!({"runtime":"rust","production_csid":{"request_id":request_id,"http_status_code":http_status,"credentials_received":true,"generation":generation}})).execute(&mut *tx).await?;
    let device_id:String=profile.try_get("device_id")?;
    sqlx::query(r#"INSERT INTO zatca_zatcacredentiallifecycleevent(id,created_at,updated_at,business_id,profile_id,action,generation,status,device_id_snapshot,credential_fingerprint,previous_credential_fingerprint,certificate_serial_number,certificate_issued_at,certificate_expires_at,request_reference,reason,actor_id,metadata)
       SELECT $1,NOW(),NOW(),business_id,id,'issue',$2,'active',$3,$4,'',$5,CASE WHEN $6::bigint IS NULL THEN NULL ELSE to_timestamp($6) END,CASE WHEN $7::bigint IS NULL THEN NULL ELSE to_timestamp($7) END,$8,'',job.actor_id,$9
       FROM zatca_zatcaintegrationprofile profile JOIN zatca_zatcasubmissionattempt attempt ON attempt.id=$10::uuid JOIN engine_enginejob job ON job.id=attempt.engine_job_id WHERE profile.id=$11::uuid ON CONFLICT(profile_id,generation,action) DO NOTHING"#)
       .bind(Uuid::new_v4()).bind(generation).bind(device_id).bind(fingerprint).bind(serial).bind(issued_at).bind(expires_at).bind(request_id).bind(json!({"authority":"ZATCA Production CSID issuance","secret_material_retained_outside_event":true})).bind(row.try_get::<String,_>("attempt_id")?).bind(profile_id).execute(&mut *tx).await?;
    tx.commit().await?;
    let attempt_id:String=row.try_get("attempt_id")?; finalize_attempt_response(pool,&attempt_id,StatusCode::from_u16(http_status).unwrap_or(StatusCode::OK),&json!({"credentials_received":true,"generation":generation}),true,"Production CSID issued").await?;
    Ok(json!({"profile_id":profile_id,"status":"enabled","credential_status":"active","generation":generation,"environment":environment,"recovered_from_checkpoint":true}))
}

async fn finalize_credential_renewal_local(engine:&ZatcaControlEngine,pool:&PgPool,engine_job_id:&str,row:&sqlx::postgres::PgRow,profile_id:&str,token:&str,secret:&str,request_id:&str,http_status:u16)->Result<Value,ControlError>{
    let business_id:String=row.try_get("business_id")?;
    let request_reference=if request_id.trim().is_empty(){engine_job_id.to_owned()}else{request_id.trim().to_owned()};
    if let Some(existing)=sqlx::query("SELECT generation FROM zatca_zatcacredentiallifecycleevent WHERE profile_id=$1::uuid AND action='renew' AND request_reference=$2 ORDER BY created_at DESC LIMIT 1").bind(profile_id).bind(&request_reference).fetch_optional(pool).await? {
        let generation:i32=existing.try_get("generation")?; let attempt_id:String=row.try_get("attempt_id")?;
        finalize_attempt_response(pool,&attempt_id,StatusCode::from_u16(http_status).unwrap_or(StatusCode::OK),&json!({"credentials_received":true,"generation":generation,"recovered":true}),true,"Production CSID renewed").await?;
        redact_job_secret(pool,engine_job_id).await?;
        return Ok(json!({"profile_id":profile_id,"status":"enabled","credential_status":"active","generation":generation,"request_id":request_reference,"recovered_from_checkpoint":true}));
    }
    let stage:Value=sqlx::query_scalar("SELECT result FROM engine_enginejob WHERE id=$1::uuid").bind(engine_job_id).fetch_one(pool).await?;
    let staged=stage.get("credential_renewal_stage").and_then(Value::as_object).ok_or_else(||ControlError::Contract("renewal recovery is missing the staged SDK private-key/CSR references".into()))?;
    let key_ref=staged.get("private_key_reference").and_then(Value::as_str).unwrap_or_default().trim().to_owned();
    let csr_ref=staged.get("csr_reference").and_then(Value::as_str).unwrap_or_default().trim().to_owned();
    if key_ref.is_empty()||csr_ref.is_empty(){return Err(ControlError::Contract("renewal recovery is missing the staged SDK private-key/CSR references".into()));}
    let current_ref:String=row.try_get("production_csid_reference")?;
    let previous_token=engine.secrets.read(&current_ref).await.map_err(|e|ControlError::Credential(e.to_string()))?; let (previous_fingerprint,_,_,_)=certificate_metadata(&previous_token);
    let csid_ref=engine.secrets.write(&business_id,profile_id,"production_binary_security_token_renewal","txt",token).await.map_err(|e|ControlError::Credential(e.to_string()))?;
    let secret_ref=engine.secrets.write(&business_id,profile_id,"production_secret_renewal","txt",secret).await.map_err(|e|ControlError::Credential(e.to_string()))?;
    let cert_ref=engine.secrets.write(&business_id,profile_id,"production_certificate_renewal","txt",token).await.map_err(|e|ControlError::Credential(e.to_string()))?;
    let (fingerprint,serial,issued_at,expires_at)=certificate_metadata(token);
    let actor_id:i64=row.try_get("actor_id")?; let device_id:String=row.try_get("device_id")?; let old_generation:i32=row.try_get("credential_generation")?; let generation=old_generation.saturating_add(1).max(2);
    let mut tx=pool.begin().await?;
    sqlx::query(r#"UPDATE zatca_zatcaintegrationprofile SET production_csid_reference=$2,production_secret_reference=$3,production_certificate_reference=$4,certificate_reference=$4,production_credential_status='active',credential_generation=$5,credential_rotated_at=NOW(),credential_revoked_at=NULL,certificate_serial_number=$6,certificate_issued_at=CASE WHEN $7::bigint IS NULL THEN certificate_issued_at ELSE to_timestamp($7) END,certificate_expires_at=CASE WHEN $8::bigint IS NULL THEN certificate_expires_at ELSE to_timestamp($8) END,private_key_reference=$10,csr_reference=$11,onboarding_status='enabled',phase2_enabled=TRUE,last_error='',metadata=COALESCE(metadata,'{}'::jsonb)||$9::jsonb,updated_at=NOW() WHERE id=$1::uuid"#)
      .bind(profile_id).bind(csid_ref).bind(secret_ref).bind(cert_ref).bind(generation).bind(&serial).bind(issued_at).bind(expires_at).bind(json!({"key_protection":staged.get("key_protection"),"credential_renewal":{"request_id":request_reference,"http_status_code":http_status,"generation":generation,"runtime":"rust"}})).bind(&key_ref).bind(&csr_ref).execute(&mut *tx).await?;
    sqlx::query(r#"INSERT INTO zatca_zatcacredentiallifecycleevent(id,created_at,updated_at,business_id,profile_id,action,generation,status,device_id_snapshot,credential_fingerprint,previous_credential_fingerprint,certificate_serial_number,certificate_issued_at,certificate_expires_at,request_reference,reason,actor_id,metadata)
       VALUES($1,NOW(),NOW(),$2::uuid,$3::uuid,'renew',$4,'active',$5,$6,$7,$8,CASE WHEN $9::bigint IS NULL THEN NULL ELSE to_timestamp($9) END,CASE WHEN $10::bigint IS NULL THEN NULL ELSE to_timestamp($10) END,$11,'',$12,$13) ON CONFLICT(profile_id,generation,action) DO NOTHING"#)
      .bind(Uuid::new_v4()).bind(&business_id).bind(profile_id).bind(generation).bind(device_id).bind(fingerprint).bind(previous_fingerprint).bind(serial).bind(issued_at).bind(expires_at).bind(&request_reference).bind(actor_id).bind(json!({"authority":"ZATCA Production CSID renewal PATCH","old_credential_revoked_by_renewal":true,"secret_material_retained_outside_event":true})).execute(&mut *tx).await?;
    tx.commit().await?;
    let attempt_id:String=row.try_get("attempt_id")?; finalize_attempt_response(pool,&attempt_id,StatusCode::from_u16(http_status).unwrap_or(StatusCode::OK),&json!({"credentials_received":true,"generation":generation}),true,"Production CSID renewed").await?;
    redact_job_secret(pool,engine_job_id).await?;
    Ok(json!({"profile_id":profile_id,"status":"enabled","credential_status":"active","generation":generation,"request_id":request_reference,"recovered_from_checkpoint":true}))
}

fn key_protection_metadata(proof:&Option<Value>,reference:&str)->Value {
    let Some(mut proof)=proof.clone().filter(Value::is_object) else {return Value::Null;};
    proof.as_object_mut().unwrap().insert("reference_sha256".into(),json!(sha256_hex(reference.as_bytes())));
    proof
}

fn onboarding_path(environment:&str)->Result<&'static str,ControlError>{match environment{"sandbox"=>Ok("/e-invoicing/developer-portal/compliance/"),"simulation"=>Ok("/e-invoicing/simulation/compliance/"),"production"=>Ok("/e-invoicing/core/compliance"),other=>Err(ControlError::Contract(format!("unsupported ZATCA environment {other:?}")))}}
fn production_csid_path(environment:&str)->Result<&'static str,ControlError>{match environment{"sandbox"=>Ok("/e-invoicing/developer-portal/production/csids"),"simulation"=>Ok("/e-invoicing/simulation/production/csids"),"production"=>Ok("/e-invoicing/core/production/csids"),other=>Err(ControlError::Contract(format!("unsupported ZATCA environment {other:?}")))}}
fn digits_only(value:&str)->String{value.chars().filter(char::is_ascii_digit).collect()}
fn validate_saudi_vat(value:&str)->Result<(),ControlError>{let b=value.as_bytes();if b.len()!=15||b.first()!=Some(&b'3')||b.last()!=Some(&b'3')||!b.iter().all(|v|v.is_ascii_digit()){return Err(ControlError::Contract("Saudi VAT number must contain 15 digits and start/end with 3".into()));}Ok(())}
fn first_nonempty(values:&[String])->Option<String>{values.iter().map(|v|v.trim()).find(|v|!v.is_empty()).map(str::to_owned)}
fn json_string(value:&Value,key:&str)->String{value.get(key).and_then(Value::as_str).unwrap_or_default().trim().to_owned()}
fn pem_body(value:&str)->String{value.lines().map(str::trim).filter(|line|!line.is_empty()&&!line.starts_with("-----BEGIN")&&!line.starts_with("-----END")).collect()}
fn sanitize_credential_response(value:&Value)->Value{let mut obj=value.as_object().cloned().unwrap_or_default();let credentials_received=obj.get("binarySecurityToken").is_some()&&obj.get("secret").is_some();for key in ["binarySecurityToken","secret","certificate","certificatePem","x509Certificate","complianceCertificate"]{obj.remove(key);}obj.insert("credentials_received".into(),json!(credentials_received));Value::Object(obj)}
fn extract_compliance_request_id(metadata:&Value)->Option<String>{for key in ["production_request_id","compliance_request_id","requestID","requestId"]{let v=json_string(metadata,key);if !v.is_empty(){return Some(v);}}metadata.get("automation").and_then(Value::as_object).and_then(|o|["compliance_request_id","requestID","requestId"].iter().filter_map(|k|o.get(*k).and_then(Value::as_str)).map(str::trim).find(|v|!v.is_empty()).map(str::to_owned))}
async fn ensure_compliance_coverage(pool:&PgPool,profile_id:&str,metadata:&Value)->Result<(),ControlError>{let invoice_type=first_nonempty(&[json_string(metadata,"csr_invoice_type"),"1100".into()]).unwrap();let mut required=HashSet::new();if invoice_type.chars().next()==Some('1'){for kind in ["invoice","debit_note","credit_note"]{required.insert(("standard".to_string(),kind.to_string()));}}if invoice_type.chars().nth(1)==Some('1'){for kind in ["invoice","debit_note","credit_note"]{required.insert(("simplified".to_string(),kind.to_string()));}}let rows=sqlx::query(r#"SELECT DISTINCT record.invoice_profile,record.invoice_kind FROM zatca_zatcasubmissionattempt attempt JOIN zatca_zatcadocumentrecord record ON record.id=attempt.record_id JOIN zatca_zatcaintegrationprofile profile ON profile.id=record.integration_profile_id WHERE attempt.queue_name=profile.environment AND record.integration_profile_id=$1::uuid AND attempt.action='compliance_check' AND attempt.status='succeeded' AND attempt.transport_executor='rust' AND attempt.http_status_code BETWEEN 200 AND 299 AND attempt.request_payload->>'sdk_validation_status'='passed' AND attempt.response_payload->'validationResults'->>'status' IN ('PASS','PASSED','WARNING') AND COALESCE(attempt.response_payload->'validationResults'->'errorMessages','[]'::jsonb)='[]'::jsonb AND COALESCE(attempt.response_payload->'validationResults'->'errors','[]'::jsonb)='[]'::jsonb"#).bind(profile_id).fetch_all(pool).await?;let covered:HashSet<(String,String)>=rows.into_iter().map(|r|(r.try_get("invoice_profile").unwrap_or_default(),r.try_get("invoice_kind").unwrap_or_default())).collect();let missing:Vec<String>=required.difference(&covered).map(|(p,k)|format!("{p}:{k}")).collect();if !missing.is_empty(){return Err(ControlError::Contract(format!("required compliance checks are incomplete: {}",missing.join(", "))));}Ok(())}
async fn redact_job_secret(pool:&PgPool,engine_job_id:&str)->Result<(),ControlError>{sqlx::query("UPDATE engine_enginejob SET payload=payload-'otp_sealed',updated_at=NOW() WHERE id=$1::uuid").bind(engine_job_id).execute(pool).await?;Ok(())}

pub async fn record_local_validation_worker_error(pool:&PgPool,engine_job_id:&str,message:&str)->Result<(),sqlx::Error>{
    sqlx::query(r#"UPDATE zatca_zatcadocumentrecord record SET sdk_validation_status='failed',sdk_validation_message=$2,validation_errors=jsonb_build_object('local_validation',$2),updated_at=NOW() FROM engine_enginejob job WHERE job.id=$1::uuid AND job.job_type=$3 AND record.id::text=job.aggregate_id"#)
        .bind(engine_job_id).bind(message).bind(LOCAL_VALIDATION_JOB_TYPE).execute(pool).await?; Ok(())
}

pub async fn record_control_worker_error(
    pool: &PgPool,
    engine_job_id: &str,
    code: &str,
    message: &str,
) -> Result<(), sqlx::Error> {
    sqlx::query(
        r#"UPDATE zatca_zatcasubmissionattempt
           SET status='failed', error_message=$2, remote_error_code=$3,
               is_retryable=FALSE, next_retry_at=NULL, completed_at=COALESCE(completed_at,NOW()), updated_at=NOW()
           WHERE engine_job_id=$1::uuid AND status IN ('pending','processing')"#,
    )
    .bind(engine_job_id)
    .bind(message)
    .bind(code)
    .execute(pool)
    .await?;
    sqlx::query(r#"UPDATE zatca_zatcaintegrationprofile profile SET onboarding_status=CASE WHEN job.job_type=$3 THEN onboarding_status ELSE 'failed' END,last_error=$2,updated_at=NOW() FROM engine_enginejob job WHERE job.id=$1::uuid AND job.aggregate_type='zatca_profile' AND profile.id::text=job.aggregate_id"#)
        .bind(engine_job_id).bind(message).bind(CREDENTIAL_RENEWAL_JOB_TYPE).execute(pool).await?;
    sqlx::query("UPDATE engine_enginejob SET payload=payload-'otp_sealed',updated_at=NOW() WHERE id=$1::uuid").bind(engine_job_id).execute(pool).await?;
    Ok(())
}
