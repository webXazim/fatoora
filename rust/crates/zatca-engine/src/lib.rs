use std::{
    collections::BTreeMap,
    future::Future,
    path::{Path, PathBuf},
    process::Stdio,
    time::Duration,
};

use base64::{engine::general_purpose::STANDARD, Engine as _};
use chrono::Utc;
use quick_xml::{events::Event, Reader};
use rust_decimal::{Decimal, RoundingStrategy};
use serde::{Deserialize, Serialize};
use serde_json::{json, Value};
use sha2::{Digest, Sha256};
use thiserror::Error;
use tokio::{io::AsyncWriteExt, process::Command};
use uuid::Uuid;

use docgen_zatca_secrets::{SecretError, ZatcaSecretStore};

pub mod gateway_response;
pub mod trust;
mod work;
mod pkcs11;
#[cfg(test)]
mod sdk_tests;
#[cfg(test)]
mod pkcs11_tests;

pub const ENGINE_VERSION: &str = "zatca-rust-engine.v1";
const DEFAULT_PIH: &str = "NWZlY2ViNjZmZmM4NmYzOGQ5NTI3ODZjNmQ2OTZjNzljMmRiYzIzOWRkNGU5MWI0NjcyOWQ3M2EyN2ZiNTdlOQ==";
const NS_CAC: &str = "urn:oasis:names:specification:ubl:schema:xsd:CommonAggregateComponents-2";
const NS_CBC: &str = "urn:oasis:names:specification:ubl:schema:xsd:CommonBasicComponents-2";
const NS_EXT: &str = "urn:oasis:names:specification:ubl:schema:xsd:CommonExtensionComponents-2";
const NS_DS: &str = "http://www.w3.org/2000/09/xmldsig#";
const UBL_NS: &str = "urn:oasis:names:specification:ubl:schema:xsd:Invoice-2";

#[derive(Debug, Clone)]
pub struct EngineConfig {
    pub artifact_root: PathBuf,
    pub private_work_root: PathBuf,
    pub signer_backend: String,
    pub sdk_root: PathBuf,
    pub java_bin: PathBuf,
    pub sdk_timeout: Duration,
    pub validate_unsigned: bool,
    pub max_artifact_bytes: u64,
}

impl EngineConfig {
    pub fn from_env() -> Result<Self, EngineError> {
        let artifact_root = PathBuf::from(std::env::var("ZATCA_PHASE2_ARTIFACT_ROOT").unwrap_or_else(|_| "/app/media/zatca/xml".into()));
        let private_work_root=std::env::var_os("RUST_ZATCA_PRIVATE_WORK_ROOT").map(PathBuf::from).unwrap_or_else(work::default_root);
        let signer_backend=std::env::var("RUST_ZATCA_SIGNER_BACKEND").unwrap_or_else(|_|"pkcs11".into());
        if !matches!(signer_backend.as_str(),"pkcs11"|"local-pem") {return Err(EngineError::Configuration("unsupported signing backend".into()));}
        let sdk_root = PathBuf::from(std::env::var("ZATCA_PHASE2_SDK_ROOT").unwrap_or_else(|_| "/app/vendor/zatca_sdk/zatca-einvoicing-sdk-Java-238-R3.4.8".into()));
        let java_bin = PathBuf::from(std::env::var("ZATCA_PHASE2_SDK_JAVA_BIN").unwrap_or_else(|_| "/opt/java/openjdk/bin/java".into()));
        let sdk_timeout = parse_u64("ZATCA_PHASE2_SDK_TIMEOUT_SECONDS", 120, 20, 600)?;
        let validate_unsigned = env_bool("RUST_ZATCA_SDK_VALIDATE_UNSIGNED", false)?;
        let max_artifact_bytes = parse_u64("RUST_ZATCA_COMPLIANCE_MAX_BYTES", 10_485_760, 1024, 104_857_600)?;
        Ok(Self { artifact_root, private_work_root, signer_backend, sdk_root, java_bin, sdk_timeout: Duration::from_secs(sdk_timeout), validate_unsigned, max_artifact_bytes })
    }
}

#[derive(Clone)]
pub struct ZatcaComplianceEngine {
    config: EngineConfig,
    secrets: ZatcaSecretStore,
}


#[derive(Debug, Clone, Serialize)]
pub struct CsrInput {
    pub business_id: String,
    pub profile_id: String,
    pub environment: String,
    pub common_name: String,
    pub serial_number: String,
    pub organization_identifier: String,
    pub organization_unit_name: String,
    pub organization_name: String,
    pub country_name: String,
    pub invoice_type: String,
    pub location_address: String,
    pub industry_business_category: String,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct CsrResult {
    /// In PKCS#11 mode this legacy field contains an opaque unit-bound URI,
    /// never PEM bytes. The existing encrypted store retains only that handle.
    pub private_key_pem: String,
    pub csr_pem: String,
    pub sdk_output: String,
    #[serde(default)]
    pub key_protection: Option<Value>,
}

#[derive(Debug, Clone)]
pub struct ProcessInput {
    pub environment: String,
    pub orchestration_run_id: String,
    pub business_id: String,
    pub record_id: String,
    pub profile_id: String,
    pub snapshot_hash: String,
    pub invoice_profile: String,
    pub invoice_counter_value: i64,
    pub previous_invoice_hash: String,
    pub canonical_payload: Value,
    pub certificate_reference: String,
    pub private_key_reference: String,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct ComplianceResult {
    #[serde(default)]
    pub signing_trust: Option<trust::SigningTrustEvidence>,
    pub engine_version: String,
    pub orchestration_run_id: String,
    pub record_id: String,
    pub profile_id: String,
    pub snapshot_hash: String,
    pub invoice_counter_value: i64,
    pub previous_invoice_hash: String,
    pub invoice_profile: String,
    pub invoice_hash_sha256_hex: String,
    pub invoice_hash_sha256_base64: String,
    pub document_uuid: String,
    pub phase2_qr_base64: String,
    pub signed_xml_artifact_path: String,
    pub submitted_xml_artifact_path: String,
    pub artifact_sha256: String,
    pub artifact_size_bytes: i64,
    pub sdk_validation_status: String,
    pub sdk_validation_message: String,
    pub sdk_validated_at: String,
}

#[derive(Debug, Error)]
pub enum EngineError {
    #[error("ZATCA engine configuration error: {0}")]
    Configuration(String),
    #[error("ZATCA canonical payload error: {0}")]
    Payload(String),
    #[error("ZATCA credential error: {0}")]
    Secret(#[from] SecretError),
    #[error("ZATCA SDK failed: {0}")]
    Sdk(String),
    #[error("ZATCA signed XML validation failed: {0}")]
    SignedXml(String),
    #[error("ZATCA artifact error: {0}")]
    Artifact(String),
    #[error("I/O error: {0}")]
    Io(#[from] std::io::Error),
    #[error("JSON error: {0}")]
    Json(#[from] serde_json::Error),
}

impl EngineError {
    pub fn code(&self) -> &'static str {
        match self {
            Self::Configuration(_) => "zatca_engine_configuration_invalid",
            Self::Payload(_) => "zatca_engine_payload_invalid",
            Self::Secret(_) => "zatca_engine_credential_invalid",
            Self::Sdk(_) => "zatca_engine_sdk_failed",
            Self::SignedXml(_) => "zatca_engine_signed_xml_invalid",
            Self::Artifact(_) => "zatca_engine_artifact_invalid",
            Self::Io(_) => "zatca_engine_io_failed",
            Self::Json(_) => "zatca_engine_json_failed",
        }
    }
    pub fn retryable(&self) -> bool { matches!(self, Self::Io(_)) }
}

impl ZatcaComplianceEngine {
    pub fn new(config: EngineConfig) -> Result<Self, EngineError> {
        Ok(Self { config, secrets: ZatcaSecretStore::from_env()? })
    }

    pub async fn ready(&self) -> Result<(), EngineError> {
        self.secrets.ready().await?;
        work::verify(&self.config.private_work_root,&self.config.artifact_root).await?;
        for path in [&self.config.artifact_root, &self.config.sdk_root, &self.config.java_bin] {
            if tokio::fs::metadata(path).await.is_err() {
                return Err(EngineError::Configuration(format!("required path {} is unavailable", path.display())));
            }
        }
        if find_sdk_jar(&self.config.sdk_root).await?.is_none() {
            return Err(EngineError::Configuration("official ZATCA SDK jar was not found".into()));
        }
        if sdk_global_version(&self.config.sdk_root).await?.as_deref() != Some("238-R3.4.8") {
            return Err(EngineError::Configuration("official ZATCA SDK version does not match the pinned runtime".into()));
        }
        for relative in ["Apps/global.json", "Configuration/config.json",
            "Data/Schemas/xsds/UBL2.1/xsd/maindoc/UBL-Invoice-2.1.xsd",
            "Data/Rules/Schematrons/CEN-EN16931-UBL.xsl",
            "Data/Rules/Schematrons/20210819_ZATCA_E-invoice_Validation_Rules.xsl"] {
            let path = self.config.sdk_root.join(relative);
            if !tokio::fs::metadata(&path).await.is_ok_and(|m| m.is_file() && m.len() > 0) {
                return Err(EngineError::Configuration(format!("required SDK runtime file {relative} is unavailable")));
            }
        }
        let version = tokio::time::timeout(self.config.sdk_timeout,
            Command::new(&self.config.java_bin).arg("-version").kill_on_drop(true).output()).await
            .map_err(|_| EngineError::Configuration("Java runtime readiness probe timed out".into()))??;
        if !version.status.success() {
            return Err(EngineError::Configuration("Java runtime readiness probe failed".into()));
        }
        let java_version = format!("{}{}", String::from_utf8_lossy(&version.stdout), String::from_utf8_lossy(&version.stderr));
        if !java_version.contains("\"11.") {
            return Err(EngineError::Configuration("the pinned official ZATCA SDK runtime requires Java 11".into()));
        }
        if self.config.signer_backend=="pkcs11" {
            let work=work::create(&self.config.private_work_root,&self.config.artifact_root).await?;
            let probe=self.token_operation("health",json!({}),&work).await.and_then(|v| {
                if v["token_available"]==true {Ok(())} else {Err(EngineError::Configuration("PKCS#11 token is unavailable".into()))}
            });
            work::finish(&work,probe).await?;
        }
        Ok(())
    }

    pub async fn generate_csr(&self, input: CsrInput) -> Result<CsrResult, EngineError> {
        self.generate_csr_internal(input,false).await
    }
    #[cfg(test)]
    async fn generate_csr_sdk_fixture(&self,input:CsrInput)->Result<CsrResult,EngineError>{self.generate_csr_internal(input,true).await}

    async fn generate_csr_internal(&self,input:CsrInput,offline_fixture:bool)->Result<CsrResult,EngineError> {
        #[cfg(not(test))]
        if offline_fixture {return Err(EngineError::Configuration("offline CSR generation is unavailable".into()));}
        for (label, value) in [
            ("csr.common.name", &input.common_name),
            ("csr.serial.number", &input.serial_number),
            ("csr.organization.identifier", &input.organization_identifier),
            ("csr.organization.unit.name", &input.organization_unit_name),
            ("csr.organization.name", &input.organization_name),
            ("csr.country.name", &input.country_name),
            ("csr.invoice.type", &input.invoice_type),
            ("csr.location.address", &input.location_address),
            ("csr.industry.business.category", &input.industry_business_category),
        ] {
            if value.trim().is_empty() {
                return Err(EngineError::Payload(format!("{label} is required for CSR generation")));
            }
            if value.chars().any(char::is_control) || value.len()>4096 {
                return Err(EngineError::Payload(format!("{label} contains unsupported control characters or exceeds the CSR limit")));
            }
        }
        let environment = input.environment.trim().to_ascii_lowercase();
        let vat = input.organization_identifier.trim();
        if vat.len() != 15 || !vat.bytes().all(|b| b.is_ascii_digit()) || !vat.starts_with('3') || !vat.ends_with('3') {
            return Err(EngineError::Payload("CSR organization identifier must be a 15-digit Saudi VAT number beginning and ending with 3".into()));
        }
        if vat.as_bytes()[10] == b'1' && !(input.organization_unit_name.len() == 10 && input.organization_unit_name.bytes().all(|b| b.is_ascii_digit())) {
            return Err(EngineError::Payload("VAT-group CSR organization unit must contain the actual member's 10-digit TIN".into()));
        }
        if !matches!(environment.as_str(), "sandbox" | "simulation" | "production") {
            return Err(EngineError::Payload(format!("unsupported CSR environment {environment:?}")));
        }
        let serial:Vec<_>=input.serial_number.split('|').collect();
        if serial.len()!=3 || !serial.iter().enumerate().all(|(i,part)|part.starts_with(&format!("{}-",i+1)) && part.len()>2) {
            return Err(EngineError::Payload("CSR serial number must contain 1-provider|2-model|3-unique-unit".into()));
        }
        if input.country_name!="SA" || !matches!(input.invoice_type.as_str(),"1000"|"0100"|"1100") {
            return Err(EngineError::Payload("CSR requires country SA and a supported standard/simplified invoice capability".into()));
        }
        if environment=="production" && self.config.signer_backend!="pkcs11" && !offline_fixture {
            return Err(EngineError::Configuration("production onboarding requires a non-exportable PKCS#11 key".into()));
        }
        let work = work::create(&self.config.private_work_root,&self.config.artifact_root).await?;
        if self.config.signer_backend=="pkcs11" {
            let result=async {
                Uuid::parse_str(&input.business_id).map_err(|_|EngineError::Payload("invalid CSR business identity".into()))?;
                Uuid::parse_str(&input.profile_id).map_err(|_|EngineError::Payload("invalid CSR unit identity".into()))?;
                let generated=self.token_operation("generate",serde_json::to_value(&input)?,&work).await?;
                let result:CsrResult=serde_json::from_value(generated)?;
                pkcs11::check_binding(&result.private_key_pem,&environment,&input.business_id,&input.profile_id)?;
                Ok(result)
            }.await;
            return work::finish(&work,result).await;
        }
        let result = async {
        let properties = work.join("csr.properties");
        let private_key = work.join("private-key.pem");
        let csr = work.join("request.csr");
        let body = format!(
            "csr.common.name={}\ncsr.serial.number={}\ncsr.organization.identifier={}\ncsr.organization.unit.name={}\ncsr.organization.name={}\ncsr.country.name={}\ncsr.invoice.type={}\ncsr.location.address={}\ncsr.industry.business.category={}\n",
            input.common_name.trim(),
            input.serial_number.trim(),
            input.organization_identifier.trim(),
            input.organization_unit_name.trim(),
            input.organization_name.trim(),
            input.country_name.trim(),
            input.invoice_type.trim(),
            input.location_address.trim(),
            input.industry_business_category.trim(),
        );
        tokio::fs::write(&properties, body).await?;
        set_private_file(&properties).await?;
        let config_path = self.config.sdk_root.join("Configuration/config.json");
        let properties_s = path_str(&properties)?.to_owned();
        let key_s = path_str(&private_key)?.to_owned();
        let csr_s = path_str(&csr)?.to_owned();
        let mut args = vec![
            "-csr",
            "-csrConfig", properties_s.as_str(),
            "-privateKey", key_s.as_str(),
            "-generatedCsr", csr_s.as_str(),
            "-pem",
        ];
        if environment == "sandbox" { args.push("-nonprod"); }
        if environment == "simulation" { args.push("-sim"); }
        let output = self.run_sdk(&config_path, &args).await?;
        let private_key_pem = tokio::fs::read_to_string(&private_key).await
            .map_err(|error| EngineError::Sdk(format!("SDK did not generate private key: {error}")))?;
        let csr_pem = tokio::fs::read_to_string(&csr).await
            .map_err(|error| EngineError::Sdk(format!("SDK did not generate CSR: {error}")))?;
        if !private_key_pem.contains("BEGIN") || !csr_pem.contains("BEGIN") {
            return Err(EngineError::Sdk("SDK CSR generation did not return PEM output".into()));
        }
        Ok(CsrResult { private_key_pem, csr_pem, sdk_output: truncate(&output, 8000), key_protection:None })
        }.await;
        work::finish(&work,result).await
    }

    pub async fn process(&self, input: ProcessInput) -> Result<ComplianceResult, EngineError> {
        self.process_internal(input, false, || async { Ok(()) }).await
    }

    /// Legal EGS issuance persists its signing intent immediately before the
    /// SDK can stamp. A crash after this guard must never make the ICV reusable.
    /// Preflight rejects before the guard; a guard failure never invokes signing.
    pub async fn process_with_signing_guard<F, Fut>(&self, input: ProcessInput, before_sign: F) -> Result<ComplianceResult, EngineError>
    where F: FnOnce() -> Fut + Send, Fut: Future<Output=Result<(),EngineError>> + Send {
        self.process_internal(input, false, before_sign).await
    }

    // Offline official-SDK qualification uses disposable sample credentials.
    // This entry point does not exist in any deployed executable.
    #[cfg(test)]
    async fn process_sdk_fixture(&self, input: ProcessInput) -> Result<ComplianceResult, EngineError> {
        self.process_internal(input, true, || async { Ok(()) }).await
    }

    async fn process_internal<F, Fut>(&self, input: ProcessInput, offline_fixture: bool, before_sign: F) -> Result<ComplianceResult, EngineError>
    where F: FnOnce() -> Fut + Send, Fut: Future<Output=Result<(),EngineError>> + Send {
        #[cfg(not(test))]
        if offline_fixture { return Err(EngineError::Configuration("offline signing is unavailable".into())); }
        for (label, value) in [("run", &input.orchestration_run_id), ("business", &input.business_id),
            ("record", &input.record_id), ("profile", &input.profile_id)] {
            Uuid::parse_str(value).map_err(|_| EngineError::Payload(format!("invalid {label} UUID")))?;
        }
        if value_str(&input.canonical_payload, "invoice_profile").as_deref() != Some(input.invoice_profile.as_str()) {
            return Err(EngineError::Payload("canonical invoice profile differs from signing context".into()));
        }
        let unsigned_xml = build_phase2_xml(&input.canonical_payload, &input.previous_invoice_hash, input.invoice_counter_value)?;
        let certificate = self.secrets.read(&input.certificate_reference).await?;
        let private_key = self.secrets.read(&input.private_key_reference).await?;
        let token=self.config.signer_backend=="pkcs11";
        if input.environment=="production" && !token && !offline_fixture {
            return Err(EngineError::Configuration("production stamping requires a non-exportable PKCS#11 key".into()));
        }
        if token {pkcs11::check_binding(&private_key,&input.environment,&input.business_id,&input.profile_id)?;}

        let artifact_rel = PathBuf::from("runtime").join(&input.business_id).join(&input.record_id).join(&input.orchestration_run_id);
        let artifact_dir = self.config.artifact_root.join(&artifact_rel);
        tokio::fs::create_dir_all(&artifact_dir).await?;
        set_private_dir(&artifact_dir).await?;
        let work=work::create(&self.config.private_work_root,&self.config.artifact_root).await?;
        let result = async {
        let signing_trust = if offline_fixture { None } else {
            let vat=input.canonical_payload.pointer("/seller/vat_number").and_then(Value::as_str).unwrap_or("");
            if token {
                let (public,protection)=self.token_public_key(&private_key,&work).await?;
                let mut verified=trust::verify_public_key(&input.environment,vat,&certificate,&public,&self.config.artifact_root,&work).await?;
                verified.key_protection=Some(protection);Some(verified)
            } else {Some(trust::verify(&input.environment,vat,&certificate,&private_key,&self.config.artifact_root,&work).await?)}
        };
        let unsigned_path = work.join("unsigned.xml");
        // Preserve a possibly stamped invoice on durable storage while key
        // material stays in private RAM work. This candidate is never served
        // or issued until SDK validation and database finalization succeed.
        let signed_path = artifact_dir.join("stamp-candidate.xml");
        tokio::fs::write(&unsigned_path, unsigned_xml.as_bytes()).await?;
        let config_path = self.write_sdk_config(&work, &certificate, if token {""} else {&private_key}, &unsigned_xml).await?;

        if self.config.validate_unsigned {
            self.run_sdk(&config_path, &["-invoice", path_str(&unsigned_path)?, "-validate"]).await?;
        }
        // The bundled official SDK signs the invoice and inserts the Phase 2 QR
        // into the signed output. Keep the invocation on the documented -sign
        // contract rather than maintaining a second local XAdES/QR implementation.
        before_sign().await?;
        if token {
            self.token_operation("sign",json!({"key_reference":private_key,"certificate":certificate,"invoice_path":unsigned_path,"signed_path":signed_path}),&work).await?;
        } else {self.run_sdk(&config_path, &[
            "-invoice", path_str(&unsigned_path)?,
            "-signedInvoice", path_str(&signed_path)?,
            "-sign",
        ]).await?;}
        if !offline_fixture {
            let completed=trust::embed_verified_chain(&tokio::fs::read(&signed_path).await?, &work).await?;
            atomic_write(&signed_path,&completed).await?;
        }
        let validation_output = self.run_sdk(&config_path, &["-invoice", path_str(&signed_path)?, "-validate"]).await?;
        let signed = tokio::fs::read(&signed_path).await?;
        if signed.len() as u64 > self.config.max_artifact_bytes {
            return Err(EngineError::Artifact("signed XML exceeds configured maximum size".into()));
        }
        let extracted = extract_signed_values(&signed)?;

        let document_uuid = value_str(&input.canonical_payload, "document_id").unwrap_or_default();
        if !document_uuid.is_empty() && extracted.uuid != document_uuid {
            return Err(EngineError::SignedXml("signed XML UUID differs from the frozen canonical payload".into()));
        }
        let digest_raw = STANDARD.decode(extracted.invoice_digest.as_bytes())
            .map_err(|_| EngineError::SignedXml("invoice digest is not valid base64".into()))?;
        if digest_raw.len() != 32 { return Err(EngineError::SignedXml("invoice digest is not SHA-256 length".into())); }
        if extracted.qr.is_empty() || STANDARD.decode(extracted.qr.as_bytes()).is_err() {
            return Err(EngineError::SignedXml("signed XML QR value is missing or invalid base64".into()));
        }

        let final_signed = artifact_dir.join("signed.xml");
        let final_submitted = artifact_dir.join("submitted.xml");
        atomic_write(&final_signed, &signed).await?;
        atomic_write(&final_submitted, &signed).await?;
        set_artifact_mode(&final_signed).await?;
        set_artifact_mode(&final_submitted).await?;
        let artifact_sha = hex::encode(Sha256::digest(&signed));
        let hash_hex = hex::encode(&digest_raw);
        let rel_signed = artifact_rel.join("signed.xml").to_string_lossy().replace('\\', "/");
        let rel_submitted = artifact_rel.join("submitted.xml").to_string_lossy().replace('\\', "/");

        Ok(ComplianceResult {
            signing_trust,
            engine_version: ENGINE_VERSION.into(),
            orchestration_run_id: input.orchestration_run_id,
            record_id: input.record_id,
            profile_id: input.profile_id,
            snapshot_hash: input.snapshot_hash,
            invoice_counter_value: input.invoice_counter_value,
            previous_invoice_hash: input.previous_invoice_hash,
            invoice_profile: input.invoice_profile,
            invoice_hash_sha256_hex: hash_hex,
            invoice_hash_sha256_base64: extracted.invoice_digest,
            document_uuid: extracted.uuid,
            phase2_qr_base64: extracted.qr,
            signed_xml_artifact_path: rel_signed,
            submitted_xml_artifact_path: rel_submitted,
            artifact_sha256: artifact_sha,
            artifact_size_bytes: signed.len() as i64,
            sdk_validation_status: "passed".into(),
            sdk_validation_message: truncate(&validation_output, 4000),
            sdk_validated_at: Utc::now().to_rfc3339(),
        })
        }.await;
        // Validation/signing failures also contain plaintext signing material.
        // Always remove it, including when the official SDK exits or times out.
        work::finish(&work,result).await
    }

    async fn write_sdk_config(&self, work: &Path, cert: &str, key: &str, unsigned_xml: &str) -> Result<PathBuf, EngineError> {
        let cert_path = work.join("cert.txt");
        let key_path = work.join("private-key.txt");
        let pih_path = work.join("pih.txt");
        tokio::fs::write(&cert_path, pem_body(cert)).await?;
        tokio::fs::write(&key_path, pem_body(key)).await?;
        tokio::fs::write(&pih_path, extract_pih(unsigned_xml).unwrap_or_default()).await?;
        set_private_file(&cert_path).await?;
        set_private_file(&key_path).await?;
        set_private_file(&pih_path).await?;
        let base_path = self.config.sdk_root.join("Configuration/config.json");
        let mut cfg: Value = if tokio::fs::metadata(&base_path).await.is_ok() {
            serde_json::from_slice(&tokio::fs::read(base_path).await?)?
        } else { json!({}) };
        let obj = cfg.as_object_mut().ok_or_else(|| EngineError::Configuration("SDK config.json must be an object".into()))?;
        obj.insert("xsdPath".into(), json!(self.config.sdk_root.join("Data/Schemas/xsds/UBL2.1/xsd/maindoc/UBL-Invoice-2.1.xsd")));
        obj.insert("enSchematron".into(), json!(self.config.sdk_root.join("Data/Rules/Schematrons/CEN-EN16931-UBL.xsl")));
        obj.insert("zatcaSchematron".into(), json!(self.config.sdk_root.join("Data/Rules/Schematrons/20210819_ZATCA_E-invoice_Validation_Rules.xsl")));
        obj.insert("certPath".into(), json!(cert_path));
        obj.insert("privateKeyPath".into(), json!(key_path));
        obj.insert("pihPath".into(), json!(pih_path));
        obj.insert("inputPath".into(), json!(work));
        let usage = work.join("usage.txt");
        tokio::fs::write(&usage, b"0").await?;
        set_private_file(&usage).await?;
        obj.insert("usagePathFile".into(), json!(usage));
        let config_path = work.join("config.json");
        tokio::fs::write(&config_path, serde_json::to_vec(&cfg)?).await?;
        set_private_file(&config_path).await?;
        Ok(config_path)
    }

    async fn run_sdk(&self, config_path: &Path, args: &[&str]) -> Result<String, EngineError> {
        let jar = find_sdk_jar(&self.config.sdk_root).await?
            .ok_or_else(|| EngineError::Configuration("official ZATCA SDK jar not found".into()))?;
        let mut command = Command::new(&self.config.java_bin);
        command.arg("-Djdk.module.illegalAccess=deny")
            .arg("-Djdk.sunec.disableNative=false")
            .arg("-Dfile.encoding=UTF-8")
            .arg("-jar").arg(&jar);
        if let Some(version) = sdk_global_version(&self.config.sdk_root).await? {
            command.arg("--globalVersion").arg(version);
        }
        command.args(args)
            .kill_on_drop(true)
            .env("FATOORA_HOME", self.config.sdk_root.join("Apps"))
            .env("SDK_CONFIG", config_path)
            .stdout(Stdio::piped()).stderr(Stdio::piped());
        let output = tokio::time::timeout(self.config.sdk_timeout, command.output()).await
            .map_err(|_| EngineError::Sdk("official ZATCA SDK timed out".into()))??;
        let rendered = format!("{}\n{}", String::from_utf8_lossy(&output.stdout), String::from_utf8_lossy(&output.stderr));
        let explicit_failed = sdk_output_failed(&rendered, args.contains(&"-validate"));
        if !output.status.success() || explicit_failed {
            return Err(EngineError::Sdk(truncate(&rendered, 8000)));
        }
        Ok(rendered)
    }
}

fn sdk_output_failed(output: &str, validating: bool) -> bool {
    let upper = output.to_ascii_uppercase();
    // The SDK logs a warning heading at ERROR level even when its global
    // validation result is PASSED (for example the sample's 24-hour warning).
    // Trust the final validation result, but still fail closed if it is absent.
    if validating {
        !upper.contains("GLOBAL VALIDATION RESULT = PASSED")
            || upper.contains("GLOBAL VALIDATION RESULT = FAILED")
            || upper.contains("EXCEPTION")
    } else {
        upper.contains("[ERROR]") || upper.contains("EXCEPTION")
    }
}

#[derive(Default)]
struct SignedValues { uuid: String, invoice_digest: String, qr: String }

fn extract_signed_values(xml: &[u8]) -> Result<SignedValues, EngineError> {
    let mut reader = Reader::from_reader(xml);
    reader.config_mut().trim_text(true);
    let mut result = SignedValues::default();
    let mut stack: Vec<String> = Vec::new();
    let mut in_qr_ref = false;
    let mut in_invoice_signed_reference = false;
    loop {
        match reader.read_event() {
            Ok(Event::Start(e)) => {
                let name = local_name(e.name().as_ref());
                if name == "Reference" {
                    in_invoice_signed_reference = e.attributes().flatten().any(|a| local_name(a.key.as_ref()) == "Id" && a.value.as_ref() == b"invoiceSignedData");
                }
                stack.push(name);
            }
            Ok(Event::End(e)) => {
                let name = local_name(e.name().as_ref());
                if name == "AdditionalDocumentReference" { in_qr_ref = false; }
                if name == "Reference" { in_invoice_signed_reference = false; }
                stack.pop();
            }
            Ok(Event::Text(e)) => {
                let text = e.decode().map_err(|e| EngineError::SignedXml(format!("XML decode error: {e}")))?.into_owned();
                let current = stack.last().map(String::as_str).unwrap_or("");
                if current == "UUID" && result.uuid.is_empty() { result.uuid = text.clone(); }
                if current == "ID" && text.trim() == "QR" { in_qr_ref = true; }
                if current == "EmbeddedDocumentBinaryObject" && in_qr_ref { result.qr = text.trim().to_owned(); }
                if current == "DigestValue" && in_invoice_signed_reference { result.invoice_digest = text.trim().to_owned(); }
            }
            Ok(Event::Eof) => break,
            Err(e) => return Err(EngineError::SignedXml(format!("XML parse failed: {e}"))),
            _ => {}
        }
    }
    if result.uuid.is_empty() || result.invoice_digest.is_empty() || result.qr.is_empty() {
        return Err(EngineError::SignedXml("signed XML is missing UUID, invoiceSignedData digest, or QR".into()));
    }
    Ok(result)
}

pub fn signed_xml_qr(xml: &[u8]) -> Result<String, EngineError> { Ok(extract_signed_values(xml)?.qr) }

pub fn verify_signed_xml_identity(xml: &[u8], document_uuid: &str, invoice_digest: &str) -> Result<(), EngineError> {
    let values = extract_signed_values(xml)?;
    if values.uuid != document_uuid || values.invoice_digest != invoice_digest {
        return Err(EngineError::SignedXml("XML UUID or invoice digest does not match the submitted invoice".into()));
    }
    Ok(())
}

fn invoice_transaction_code(payload: &Value) -> Result<String, EngineError> {
    let simplified = value_str(payload,"invoice_profile").as_deref() == Some("simplified");
    let flags = payload.get("transaction_flags");
    if flags.is_some_and(|v|!v.is_object()) { return Err(EngineError::Payload("transaction_flags must be an object".into())); }
    let mut enabled = Vec::new();
    for key in ["thirdParty", "nominal", "export", "summary", "selfBilled"] {
        let flag = flags.and_then(|v|v.get(key));
        if flag.is_some_and(|v|!v.is_boolean()) { return Err(EngineError::Payload(format!("transaction_flags.{key} must be a boolean"))); }
        enabled.push(flag.and_then(Value::as_bool).unwrap_or(false));
    }
    if flags.and_then(Value::as_object).is_some_and(|m|m.keys().any(|k|!["thirdParty","nominal","export","summary","selfBilled"].contains(&k.as_str()))) {
        return Err(EngineError::Payload("unknown invoice transaction flag".into()));
    }
    if enabled[1] { return Err(EngineError::Payload("Nominal supplies are not yet supported by this runtime; their special allowance/payable treatment must be implemented before submission".into())); }
    if enabled[2] && enabled[4] || simplified && (enabled[2] || enabled[4]) { return Err(EngineError::Payload("Export and self-billing conflict, and neither is permitted for simplified invoices".into())); }
    if enabled[2] {
        if payload.pointer("/buyer/vat_number").and_then(Value::as_str).is_some_and(|v|!v.trim().is_empty()) { return Err(EngineError::Payload("Export invoices must not contain buyer VAT registration".into())); }
        if payload.pointer("/buyer/country_code").and_then(Value::as_str).is_none_or(|v|v.eq_ignore_ascii_case("SA") || v.len()!=2) { return Err(EngineError::Payload("Select the actual foreign buyer country for an export invoice".into())); }
    }
    Ok(format!("{}{}",if simplified {"02"} else {"01"},enabled.iter().map(|v|if *v {'1'} else {'0'}).collect::<String>()))
}

pub fn build_phase2_xml(payload: &Value, previous_hash: &str, icv: i64) -> Result<String, EngineError> {
    if icv < 1 {
        return Err(EngineError::Payload("invoice counter must be positive".into()));
    }
    if !previous_hash.trim().is_empty()
        && !(previous_hash.len() == 64 && previous_hash.bytes().all(|b| b.is_ascii_hexdigit()))
        && !STANDARD.decode(previous_hash).is_ok_and(|digest| digest.len() == 32) {
        return Err(EngineError::Payload("previous invoice hash must be a SHA-256 digest".into()));
    }
    validate_canonical_payload(payload)?;
    validate_phase2_details(payload)?;
    let obj = payload.as_object().ok_or_else(|| EngineError::Payload("canonical payload must be an object".into()))?;
    let doc_number = required_value(obj, "document_number")?;
    let doc_id = required_value(obj, "document_id")?;
    let issue_date = required_value(obj, "issue_date")?;
    let invoice_kind = value_str(payload, "invoice_kind").unwrap_or_else(|| "invoice".into());
    let profile = value_str(payload, "invoice_profile").unwrap_or_else(|| "standard".into());
    let currency = value_str(payload, "currency_code").unwrap_or_else(|| "SAR".into()).to_uppercase();
    let tax_currency = value_str(payload, "tax_currency_code").unwrap_or_else(|| "SAR".into()).to_uppercase();
    let lines = obj.get("lines").and_then(Value::as_array).ok_or_else(|| EngineError::Payload("canonical payload lines must be an array".into()))?;
    if lines.is_empty() { return Err(EngineError::Payload("canonical payload must contain at least one line".into())); }
    let prepayment_refs = obj.get("prepayment_references").and_then(Value::as_array).cloned().unwrap_or_default();
    let adjustments = obj.get("document_adjustments").and_then(Value::as_array).cloned().unwrap_or_default();
    let type_code = value_str(payload,"document_type_code").unwrap_or_else(|| match invoice_kind.as_str() { "credit_note" | "credit" => "381".into(), "debit_note" | "debit" => "383".into(), _ => "388".into() });
    let type_name = invoice_transaction_code(payload)?;
    let mut x = String::with_capacity(20000);
    x.push_str("<?xml version=\"1.0\" encoding=\"UTF-8\"?>\n");
    x.push_str(&format!("<Invoice xmlns=\"{UBL_NS}\" xmlns:cac=\"{NS_CAC}\" xmlns:cbc=\"{NS_CBC}\" xmlns:ext=\"{NS_EXT}\" xmlns:ds=\"{NS_DS}\">"));
    cbc(&mut x, "UBLVersionID", "2.1", &[]); cbc(&mut x, "CustomizationID", "urn:cen.eu:en16931:2017#compliant#urn:zatca:taxinvoice:1.0", &[]); cbc(&mut x, "ProfileID", "reporting:1.0", &[]);
    cbc(&mut x, "ID", &doc_number, &[]); cbc(&mut x, "UUID", &doc_id, &[]); cbc(&mut x, "IssueDate", &issue_date, &[]);
    if let Some(t) = value_str(payload, "issue_datetime").and_then(|v| issue_time(&v)) { cbc(&mut x, "IssueTime", &t, &[]); }
    cbc(&mut x, "InvoiceTypeCode", &type_code, &[("name", &type_name)]);
    if matches!(type_code.as_str(), "381"|"383") { if let Some(note)=value_str(payload,"note_reason").filter(|v|!v.is_empty()) { cbc(&mut x,"Note",&note,&[]); } }
    cbc(&mut x, "DocumentCurrencyCode", &currency, &[]); cbc(&mut x, "TaxCurrencyCode", &tax_currency, &[]); cbc(&mut x, "LineCountNumeric", &(lines.len()+prepayment_refs.len()).to_string(), &[]);
    if let Some(buyer_reference) = metadata_value(payload, "buyer_reference").filter(|v| !v.is_empty()) { cbc(&mut x, "BuyerReference", &buyer_reference, &[]); }
    if let Some(order_reference) = metadata_value(payload, "order_reference").filter(|v| !v.is_empty()) { x.push_str("<cac:OrderReference>"); cbc(&mut x, "ID", &order_reference, &[]); x.push_str("</cac:OrderReference>"); }
    if let Some(previous_number) = value_str(payload, "previous_invoice_number").filter(|v| !v.is_empty()) { add_billing_reference(&mut x, &previous_number); }
    add_reference(&mut x, "ICV", Some(&icv.to_string()), None); add_reference(&mut x, "PIH", None, Some(&pih_value(previous_hash)));
    add_party(&mut x, "AccountingSupplierParty", obj.get("seller"), true)?;
    if obj.get("buyer").is_some_and(|v| !v.is_null()) { add_party(&mut x,"AccountingCustomerParty",obj.get("buyer"),!profile.contains("simplified"))?; }
    else if profile.contains("simplified") { add_simplified_customer(&mut x); }
    if let Some(supply)=value_str(payload,"supply_date").filter(|v|!v.is_empty()) { x.push_str("<cac:Delivery>"); cbc(&mut x,"ActualDeliveryDate",&supply,&[]); if let Some(end)=value_str(payload,"supply_end_date").filter(|v|!v.is_empty()){cbc(&mut x,"LatestDeliveryDate",&end,&[]);} x.push_str("</cac:Delivery>"); }
    x.push_str("<cac:PaymentMeans>"); cbc(&mut x,"PaymentMeansCode",&metadata_value(payload,"payment_means_code").unwrap_or_else(||"1".into()),&[]); if matches!(type_code.as_str(),"381"|"383") { if let Some(note)=value_str(payload,"note_reason").filter(|v|!v.is_empty()) { cbc(&mut x,"InstructionNote",&note,&[]); } } x.push_str("</cac:PaymentMeans>");
    for adjustment in &adjustments { add_document_adjustment(&mut x,adjustment,&currency); }
    if !tax_currency.is_empty() { x.push_str("<cac:TaxTotal>"); cbc(&mut x,"TaxAmount",&money(dec(payload,"tax_amount")),&[("currencyID",&tax_currency)]); x.push_str("</cac:TaxTotal>"); }
    x.push_str("<cac:TaxTotal>"); cbc(&mut x,"TaxAmount",&money(dec(payload,"tax_amount")),&[("currencyID",&currency)]);
    let mut grouped:BTreeMap<(String,String,String,String),(Decimal,Decimal)>=BTreeMap::new();
    for line in lines { let cat=vat_category(line); let rate=money(money_decimal_default(line,"vat_rate",Decimal::new(1500,2))); let ent=grouped.entry((cat,rate,tax_reason(line).0,tax_reason(line).1)).or_insert((Decimal::ZERO,Decimal::ZERO)); ent.0+=dec(line,"net_amount"); ent.1+=dec(line,"tax_amount"); }
    for adjustment in &adjustments { let cat=vat_category(adjustment); let rate=money(money_decimal_default(adjustment,"vat_rate",Decimal::new(1500,2))); let sign=if adjustment.get("is_charge").and_then(Value::as_bool).unwrap_or(true){Decimal::ONE}else{-Decimal::ONE};let ent=grouped.entry((cat,rate,tax_reason(adjustment).0,tax_reason(adjustment).1)).or_insert((Decimal::ZERO,Decimal::ZERO)); ent.0+=sign*dec(adjustment,"amount"); ent.1+=sign*dec(adjustment,"tax_amount"); }
    for ((cat,rate,reason_code,reason),(taxable,tax)) in grouped { x.push_str("<cac:TaxSubtotal>"); cbc(&mut x,"TaxableAmount",&money(taxable),&[("currencyID",&currency)]); cbc(&mut x,"TaxAmount",&money(tax),&[("currencyID",&currency)]); add_tax_category(&mut x,&cat,&rate,&reason_code,&reason); x.push_str("</cac:TaxSubtotal>"); } x.push_str("</cac:TaxTotal>");
    let allowance=dec(payload,"discount_amount");let charge=dec(payload,"charge_total_amount");let prepaid=dec(payload,"prepaid_amount");
    x.push_str("<cac:LegalMonetaryTotal>"); cbc(&mut x,"LineExtensionAmount",&money(dec(payload,"subtotal_amount")),&[("currencyID",&currency)]); cbc(&mut x,"TaxExclusiveAmount",&money(dec(payload,"subtotal_amount")+charge-allowance),&[("currencyID",&currency)]); cbc(&mut x,"TaxInclusiveAmount",&money(dec(payload,"total_amount")),&[("currencyID",&currency)]); cbc(&mut x,"AllowanceTotalAmount",&money(allowance),&[("currencyID",&currency)]); if charge>Decimal::ZERO{cbc(&mut x,"ChargeTotalAmount",&money(charge),&[("currencyID",&currency)]);} cbc(&mut x,"PrepaidAmount",&money(prepaid),&[("currencyID",&currency)]); cbc(&mut x,"PayableAmount",&money(dec(payload,"payable_amount")),&[("currencyID",&currency)]); x.push_str("</cac:LegalMonetaryTotal>");
    for (idx,line) in lines.iter().enumerate() { add_line(&mut x,line,idx+1,&currency)?; }
    for (idx,reference) in prepayment_refs.iter().enumerate(){add_prepayment_adjustment_line(&mut x,reference,lines.len()+idx+1,&currency);}
    x.push_str("</Invoice>"); Ok(x)
}

fn add_document_adjustment(x:&mut String,adjustment:&Value,currency:&str){let charge=adjustment.get("is_charge").and_then(Value::as_bool).unwrap_or(true);x.push_str("<cac:AllowanceCharge>");cbc(x,"ChargeIndicator",if charge{"true"}else{"false"},&[]);if let Some(code)=value_str(adjustment,"reason_code").or_else(||value_str(adjustment,"allowance_charge_reason_code")).filter(|v|!v.is_empty()){cbc(x,"AllowanceChargeReasonCode",&code,&[]);}cbc(x,"AllowanceChargeReason",&value_str(adjustment,"label").or_else(||value_str(adjustment,"reason")).unwrap_or_else(||if charge{"Document level charge".into()}else{"Document level allowance".into()}),&[]);if value_str(adjustment,"amount_type").as_deref()==Some("%") { if let Some(percent)=value_any(adjustment,"value").or_else(||value_any(adjustment,"percentage")){cbc(x,"MultiplierFactorNumeric",&percent,&[]);}if let Some(base)=value_any(adjustment,"base_amount"){cbc(x,"BaseAmount",&base,&[("currencyID",currency)]);} }cbc(x,"Amount",&money(dec(adjustment,"amount")),&[("currencyID",currency)]);x.push_str("<cac:TaxCategory>");let cat=vat_category(adjustment);cbc(x,"ID",&cat,&[]);cbc(x,"Percent",&money(money_decimal_default(adjustment,"vat_rate",Decimal::new(1500,2))),&[]);tax_scheme(x);x.push_str("</cac:TaxCategory></cac:AllowanceCharge>");}

fn add_prepayment_adjustment_line(x:&mut String,reference:&Value,index:usize,currency:&str){x.push_str("<cac:InvoiceLine>");cbc(x,"ID",&index.to_string(),&[]);cbc(x,"InvoicedQuantity","0.00",&[("unitCode","PCE")]);cbc(x,"LineExtensionAmount","0.00",&[("currencyID",currency)]);x.push_str("<cac:DocumentReference>");cbc(x,"ID",&value_str(reference,"document_number").unwrap_or_default(),&[]);if let Some(date)=value_str(reference,"issue_date").filter(|v|!v.is_empty()){cbc(x,"IssueDate",&date,&[]);}if let Some(time)=value_str(reference,"issue_time").and_then(|v|issue_time(&v)){cbc(x,"IssueTime",&time,&[]);}cbc(x,"DocumentTypeCode","386",&[]);x.push_str("</cac:DocumentReference><cac:TaxTotal>");cbc(x,"TaxAmount","0.00",&[("currencyID",currency)]);cbc(x,"RoundingAmount","0.00",&[("currencyID",currency)]);x.push_str("<cac:TaxSubtotal>");cbc(x,"TaxableAmount",&money(dec(reference,"taxable_applied")),&[("currencyID",currency)]);cbc(x,"TaxAmount",&money(dec(reference,"vat_applied")),&[("currencyID",currency)]);let cat=vat_category(reference);add_tax_category(x,&cat,&money(money_decimal_default(reference,"vat_rate",Decimal::new(1500,2))),&tax_reason(reference).0,&tax_reason(reference).1);x.push_str("</cac:TaxSubtotal></cac:TaxTotal><cac:Item>");cbc(x,"Name","Prepayment adjustment",&[]);x.push_str("<cac:ClassifiedTaxCategory>");cbc(x,"ID",&cat,&[]);cbc(x,"Percent",&money(money_decimal_default(reference,"vat_rate",Decimal::new(1500,2))),&[]);tax_scheme(x);x.push_str("</cac:ClassifiedTaxCategory></cac:Item><cac:Price>");cbc(x,"PriceAmount","0.00",&[("currencyID",currency)]);x.push_str("</cac:Price></cac:InvoiceLine>");}


fn validate_canonical_payload(payload: &Value) -> Result<(), EngineError> {
    let obj=payload.as_object().ok_or_else(||EngineError::Payload("canonical payload must be an object".into()))?;let mut errors=Vec::<String>::new();let required_text=|obj:&serde_json::Map<String,Value>,key:&str|map_str(obj,key).unwrap_or_default().trim().to_owned();
    for key in ["document_id","document_number","issue_date","issue_datetime"]{if required_text(obj,key).is_empty(){errors.push(format!("{key}: required for ZATCA Phase 2"));}}
    let invoice_kind=required_text(obj,"invoice_kind");if !matches!(invoice_kind.as_str(),"invoice"|"credit_note"|"debit_note"){errors.push("invoice_kind: use invoice, credit_note, or debit_note".into());}
    let type_code=required_text(obj,"document_type_code");if !matches!(type_code.as_str(),"388"|"386"|"381"|"383"){errors.push("document_type_code: use 388, 386, 381, or 383".into());}if type_code=="386"&&invoice_kind!="invoice"{errors.push("document_type_code: 386 is a prepayment invoice, not a credit/debit note".into());}
    let profile=required_text(obj,"invoice_profile");if !matches!(profile.as_str(),"standard"|"simplified"){errors.push("invoice_profile: use standard or simplified".into());}
    let supply=required_text(obj,"supply_date");let supply_end=required_text(obj,"supply_end_date");
    let summary=payload.pointer("/transaction_flags/summary").and_then(Value::as_bool)==Some(true);
    if profile=="simplified" && summary {
        if payload.get("buyer").is_none_or(|b|["name","legal_name"].iter().all(|k|value_str(b,k).unwrap_or_default().trim().is_empty())){errors.push("buyer: simplified summary requires the actual buyer name".into());}
        if supply.is_empty() || supply_end.is_empty(){errors.push("supply period: simplified summary requires start and end dates".into());}
    }
    for (label,value) in [("supply_date",&supply),("supply_end_date",&supply_end)] {
        if !value.is_empty() && chrono::NaiveDate::parse_from_str(value,"%Y-%m-%d").is_err(){errors.push(format!("{label}: invalid date"));}
    }
    if !supply_end.is_empty() && (supply.is_empty() || supply_end<supply){errors.push("supply_end_date must be on/after supply_date".into());}
    if required_text(obj,"currency_code").to_ascii_uppercase()!="SAR"{errors.push("currency_code: this Phase 2 runtime currently supports SAR document currency only".into());}if required_text(obj,"tax_currency_code").to_ascii_uppercase()!="SAR"{errors.push("tax_currency_code: TaxCurrencyCode must be SAR".into());}
    validate_party(&mut errors,"seller",obj.get("seller").and_then(Value::as_object),true,true);let buyer=obj.get("buyer").and_then(Value::as_object);if profile=="standard"{validate_party(&mut errors,"buyer",buyer,true,false);}
    if profile=="standard"&&invoice_kind=="invoice"&&required_text(obj,"supply_date").is_empty(){errors.push("supply_date: required for standard tax invoices".into());}
    if matches!(invoice_kind.as_str(),"credit_note"|"debit_note"){if required_text(obj,"previous_invoice_number").is_empty(){errors.push("previous_invoice_number: credit/debit notes must reference the original invoice".into());}if required_text(obj,"note_reason").is_empty(){errors.push("note_reason: credit/debit notes require an adjustment reason".into());}}
    let Some(lines)=obj.get("lines").and_then(Value::as_array) else {return Err(EngineError::Payload("lines: at least one invoice line is required".into()));};if lines.is_empty(){errors.push("lines: at least one invoice line is required".into());}
    let subtotal=money_decimal(payload,"subtotal_amount");let discount=money_decimal(payload,"discount_amount");let charge=money_decimal(payload,"charge_total_amount");let tax=money_decimal(payload,"tax_amount");let total=money_decimal(payload,"total_amount");let prepaid=money_decimal(payload,"prepaid_amount");let payable=money_decimal(payload,"payable_amount");let mut line_net_sum=Decimal::ZERO;let mut line_tax_sum=Decimal::ZERO;let mut line_gross_sum=Decimal::ZERO;
    const VAT_CATEGORIES:&[&str]=&["standard","standard_rated","standard-rated","zero_rated","zero-rated","zero","exempt","out_of_scope","out-of-scope","outside_scope"];
    for (index,line) in lines.iter().enumerate(){let prefix=format!("lines[{}]",index+1);let Some(line_obj)=line.as_object() else {errors.push(format!("{prefix}: line must be an object"));continue;};if map_str(line_obj,"description").unwrap_or_default().trim().is_empty(){errors.push(format!("{prefix}.description: item description is required"));}let quantity=money_decimal(line,"quantity");let unit_price=money_decimal(line,"unit_price");let net=money_decimal(line,"net_amount");let line_tax=money_decimal(line,"tax_amount");let gross=money_decimal(line,"gross_amount");let rate=money_decimal_default(line,"vat_rate",Decimal::new(1500,2));if quantity<=Decimal::ZERO{errors.push(format!("{prefix}.quantity: quantity must be greater than zero"));}if unit_price<Decimal::ZERO||net<Decimal::ZERO{errors.push(format!("{prefix}.amounts: unit price and net amount cannot be negative"));}if line_tax<Decimal::ZERO{errors.push(format!("{prefix}.tax_amount: tax amount cannot be negative"));}if gross!=round_money(net+line_tax){errors.push(format!("{prefix}.gross_amount: gross amount must equal net amount + tax amount"));}let category=map_str(line_obj,"vat_category").unwrap_or_else(||"standard".into()).trim().to_ascii_lowercase();if !VAT_CATEGORIES.contains(&category.as_str()){errors.push(format!("{prefix}.vat_category: unsupported VAT category {category:?}"));}if matches!(category.as_str(),"standard"|"standard_rated"|"standard-rated")&&rate!=Decimal::new(1500,2){errors.push(format!("{prefix}.vat_rate: standard Saudi VAT category must use 15.00%"));}line_net_sum+=net;line_tax_sum+=line_tax;line_gross_sum+=gross;}
    let mut adjustment_net=Decimal::ZERO;let mut adjustment_tax=Decimal::ZERO;let mut allowance_sum=Decimal::ZERO;let mut charge_sum=Decimal::ZERO;
    for adjustment in obj.get("document_adjustments").and_then(Value::as_array).into_iter().flatten(){let amount=money_decimal(adjustment,"amount");let adj_tax=money_decimal(adjustment,"tax_amount");let is_charge=adjustment.get("is_charge").and_then(Value::as_bool).unwrap_or(true);if amount<Decimal::ZERO||adj_tax<Decimal::ZERO{errors.push("document_adjustments: amount/tax must be positive; direction belongs in ChargeIndicator".into());}if is_charge{adjustment_net+=amount;adjustment_tax+=adj_tax;charge_sum+=amount;}else{adjustment_net-=amount;adjustment_tax-=adj_tax;allowance_sum+=amount;}}
    line_net_sum=round_money(line_net_sum);line_tax_sum=round_money(line_tax_sum);line_gross_sum=round_money(line_gross_sum);adjustment_net=round_money(adjustment_net);adjustment_tax=round_money(adjustment_tax);allowance_sum=round_money(allowance_sum);charge_sum=round_money(charge_sum);
    if subtotal!=line_net_sum{errors.push(format!("subtotal_amount: {subtotal} does not match line net sum {line_net_sum}"));}if discount!=allowance_sum{errors.push(format!("discount_amount: {discount} does not match document allowance total {allowance_sum}"));}if charge!=charge_sum{errors.push(format!("charge_total_amount: {charge} does not match document charge total {charge_sum}"));}let expected_tax=round_money(line_tax_sum+adjustment_tax);if tax!=expected_tax{errors.push(format!("tax_amount: {tax} does not match line + document-adjustment VAT {expected_tax}"));}let expected_total=round_money(subtotal+tax+adjustment_net);if total!=expected_total{errors.push(format!("total_amount: {total} does not match subtotal + tax + signed adjustments ({expected_total})"));}
    let mut reference_prepaid=Decimal::ZERO;let refs=obj.get("prepayment_references").and_then(Value::as_array).cloned().unwrap_or_default();if type_code=="386"&&!refs.is_empty(){errors.push("prepayment_references: a type-code 386 prepayment invoice cannot apply another prepayment".into());}for (idx,r) in refs.iter().enumerate(){let amount=money_decimal(r,"amount_applied");let taxable=money_decimal(r,"taxable_applied");let vat=money_decimal(r,"vat_applied");let rate=money_decimal(r,"vat_rate");let category=value_str(r,"vat_category").unwrap_or_else(||"standard".into()).trim().to_ascii_lowercase();if value_str(r,"document_type_code").as_deref()!=Some("386"){errors.push(format!("prepayment_references[{}].document_type_code must be 386",idx+1));}if value_str(r,"document_number").unwrap_or_default().trim().is_empty(){errors.push(format!("prepayment_references[{}].document_number is required",idx+1));}if amount<=Decimal::ZERO||round_money(taxable+vat)!=amount{errors.push(format!("prepayment_references[{}]: taxable_applied + vat_applied must equal positive amount_applied",idx+1));}if !VAT_CATEGORIES.contains(&category.as_str()){errors.push(format!("prepayment_references[{}].vat_category is unsupported",idx+1));}let standard=matches!(category.as_str(),"standard"|"standard_rated"|"standard-rated");if !standard&&!rate.is_zero(){errors.push(format!("prepayment_references[{}].vat_rate must be 0 for zero-rated, exempt or out-of-scope VAT",idx+1));}if standard&&rate<=Decimal::ZERO{errors.push(format!("prepayment_references[{}].vat_rate must be positive for standard-rated prepayment VAT",idx+1));}let expected_vat=round_money(taxable*rate/Decimal::new(100,0));if vat!=expected_vat{errors.push(format!("prepayment_references[{}].vat_applied must equal taxable_applied × vat_rate / 100",idx+1));}reference_prepaid+=amount;}reference_prepaid=round_money(reference_prepaid);if prepaid!=reference_prepaid{errors.push(format!("prepaid_amount: {prepaid} does not match applied prepayment total {reference_prepaid}"));}if prepaid>total{errors.push("prepaid_amount cannot exceed total_amount".into());}let expected_payable=round_money(total-prepaid);if payable!=expected_payable{errors.push(format!("payable_amount: {payable} does not match total_amount - prepaid_amount ({expected_payable})"));}let expected_gross=round_money(subtotal+line_tax_sum);if line_gross_sum!=expected_gross{errors.push(format!("lines.gross_amount: {line_gross_sum} does not match subtotal + line VAT ({expected_gross})"));}
    if errors.is_empty(){Ok(())}else{Err(EngineError::Payload(errors.join("; ")))}
}

fn tax_reason(value: &Value) -> (String, String) {
    let code = value_str(value, "tax_exemption_reason_code").or_else(|| value_str(value, "taxExemptionReasonCode")).unwrap_or_default();
    let reason = value_str(value, "tax_exemption_reason").or_else(|| value_str(value, "taxExemptionReason")).unwrap_or_default();
    (code.trim().to_owned(), reason.trim().to_owned())
}

fn validate_phase2_details(payload: &Value) -> Result<(), EngineError> {
    invoice_transaction_code(payload)?;
    let mut errors = Vec::new();
    for field in ["subtotal_amount", "tax_amount", "total_amount", "payable_amount"] {
        if !value_any(payload, field).and_then(|v| v.parse::<Decimal>().ok()).is_some_and(|v| v >= Decimal::ZERO) {
            errors.push(format!("{field}: a nonnegative decimal is required"));
        }
    }
    for field in ["discount_amount", "charge_total_amount", "prepaid_amount"] {
        if payload.get(field).is_some() && !value_any(payload, field).and_then(|v| v.parse::<Decimal>().ok()).is_some_and(|v| v >= Decimal::ZERO) {
            errors.push(format!("{field}: a nonnegative decimal is required"));
        }
    }
    if Uuid::parse_str(&value_str(payload, "document_id").unwrap_or_default()).is_err() {
        errors.push("document_id: a valid invoice UUID is required".to_owned());
    }
    if chrono::NaiveDate::parse_from_str(&value_str(payload, "issue_date").unwrap_or_default(), "%Y-%m-%d").is_err() {
        errors.push("issue_date: a valid ISO calendar date is required".to_owned());
    }
    if let Some(supply)=value_str(payload,"supply_date").filter(|v|!v.is_empty()) {
        if chrono::NaiveDate::parse_from_str(&supply,"%Y-%m-%d").is_err() { errors.push("supply_date: a valid ISO calendar date is required".into()); }
    }
    if metadata_value(payload,"payment_means_code").is_some_and(|v|!["1","10","30","42","48"].contains(&v.as_str())) {
        errors.push("payment_means_code: select a supported payment method".into());
    }
    if chrono::DateTime::parse_from_rfc3339(&value_str(payload, "issue_datetime").unwrap_or_default()).is_err() {
        errors.push("issue_datetime: a timezone-aware ISO timestamp is required".to_owned());
    }
    let kind = value_str(payload, "invoice_kind").unwrap_or_default();
    let code = value_str(payload, "document_type_code").unwrap_or_default();
    if !matches!((kind.as_str(), code.as_str()), ("invoice", "388" | "386") | ("credit_note", "381") | ("debit_note", "383")) {
        errors.push("document_type_code: invoice/note type does not match invoice_kind".to_owned());
    }
    let seller_vat = payload.pointer("/seller/vat_number").and_then(Value::as_str).unwrap_or("");
    let buyer_vat = payload.pointer("/buyer/vat_number").and_then(Value::as_str).unwrap_or("");
    let buyer_id=payload.pointer("/buyer/buyer_id").and_then(Value::as_str).unwrap_or("");
    let buyer_id_type=payload.pointer("/buyer/buyer_id_type").and_then(Value::as_str).unwrap_or("");
    if !buyer_id.is_empty() && !["TIN","CRN","MOM","MLS","SAG","NAT","GCC","IQA","PAS","OTH"].contains(&buyer_id_type) {
        errors.push("buyer.buyer_id_type: select an allowed identifier scheme".into());
    }
    if !seller_vat.is_empty() && seller_vat == buyer_vat {
        errors.push("buyer.vat_number: seller and buyer VAT registration numbers must differ".to_owned());
    }
    for party in ["seller", "buyer"] {
        if let Some(vat) = payload.get(party).and_then(|v| value_str(v, "vat_number")).filter(|v| !v.is_empty()) {
            if !vat.bytes().all(|b| b.is_ascii_digit()) { errors.push(format!("{party}.vat_number: only digits are permitted")); }
        }
    }
    let mut category_reasons: BTreeMap<(String, String), (String, String)> = BTreeMap::new();
    for section in ["lines", "document_adjustments", "prepayment_references"] {
        for (index, row) in payload.get(section).and_then(Value::as_array).into_iter().flatten().enumerate() {
            let prefix = format!("{section}[{}]", index + 1);
            let fields: &[&str] = match section {
                "lines" => &["quantity", "unit_price", "net_amount", "tax_amount", "gross_amount", "vat_rate"],
                "document_adjustments" => &["amount", "tax_amount", "vat_rate"],
                _ => &["amount_applied", "taxable_applied", "vat_applied", "vat_rate"],
            };
            for field in fields {
                if value_any(row, field).and_then(|v| v.parse::<Decimal>().ok()).is_none() {
                    errors.push(format!("{prefix}.{field}: a valid decimal is required"));
                }
            }
            let category = vat_category(row);
            let rate = dec(row, "vat_rate");
            let (reason_code, reason) = tax_reason(row);
            if ["VATEX-SA-EDU","VATEX-SA-HEA"].contains(&reason_code.as_str()) && (buyer_id_type!="NAT" || buyer_id.is_empty()) {
                errors.push("buyer.buyer_id: this VAT treatment requires the actual buyer National ID (NAT)".into());
            }
            if category == "S" {
                if !reason_code.is_empty() || !reason.is_empty() { errors.push(format!("{prefix}: standard-rated VAT cannot carry an exemption reason")); }
            } else {
                if !rate.is_zero() { errors.push(format!("{prefix}.vat_rate: non-standard VAT category must use 0%")); }
                let valid_code = match category.as_str() {
                    "Z" => matches!(reason_code.as_str(), "VATEX-SA-32" | "VATEX-SA-33" | "VATEX-SA-34-1" | "VATEX-SA-34-2" | "VATEX-SA-34-3" | "VATEX-SA-34-4" | "VATEX-SA-34-5" | "VATEX-SA-35" | "VATEX-SA-36" | "VATEX-SA-EDU" | "VATEX-SA-HEA" | "VATEX-SA-MLTRY" | "VATEX-SA-DIPLOMAT" | "VATEX-SA-DUTYFREE" | "VATEX-SA-ROYALDECREE"),
                    "E" => matches!(reason_code.as_str(), "VATEX-SA-29" | "VATEX-SA-29-7" | "VATEX-SA-30"),
                    "O" => reason_code == "VATEX-SA-OOS",
                    _ => false,
                };
                if !valid_code || reason.is_empty() { errors.push(format!("{prefix}: select the actual VAT exemption reason code and description for this category")); }
            }
            if section != "prepayment_references" {
                let key = (category, money(rate));
                let reasons = (reason_code, reason);
                if category_reasons.get(&key).is_some_and(|old| old != &reasons) {
                    errors.push(format!("{prefix}: conflicting VAT reasons in the same category/rate are not supported"));
                }
                category_reasons.insert(key, reasons);
            }
            if section == "lines" {
                if value_str(row,"unit_code").is_some_and(|v|v.is_empty() || v.len()>3 || !v.bytes().all(|b|b.is_ascii_uppercase() || b.is_ascii_digit())) {
                    errors.push(format!("{prefix}.unit_code: select an official UN/ECE unit code; this custom unit label is not supported for Phase 2"));
                }
                let quantity = dec(row, "quantity");
                let price = dec(row, "unit_price");
                let discount = dec(row, "discount_amount");
                if row.get("discount_amount").is_some() && value_any(row, "discount_amount").and_then(|v| v.parse::<Decimal>().ok()).is_none() {
                    errors.push(format!("{prefix}.discount_amount: a valid decimal is required"));
                }
                let net = dec(row, "net_amount");
                if discount < Decimal::ZERO || net != round_money(round_money(quantity * price) - discount) {
                    errors.push(format!("{prefix}.net_amount: quantity × unit price minus line discount must reconcile"));
                }
                if dec(row, "tax_amount") != round_money(net * rate / Decimal::new(100, 0)) {
                    errors.push(format!("{prefix}.tax_amount: VAT must reconcile with the taxable amount and rate"));
                }
            }
            if section == "document_adjustments" && dec(row, "tax_amount") != round_money(dec(row, "amount") * rate / Decimal::new(100, 0)) {
                errors.push(format!("{prefix}.tax_amount: adjustment VAT does not reconcile"));
            }
        }
    }
    if errors.is_empty() { Ok(()) } else { Err(EngineError::Payload(errors.join("; "))) }
}

fn validate_party(
    errors: &mut Vec<String>,
    prefix: &str,
    party: Option<&serde_json::Map<String, Value>>,
    required: bool,
    require_seller_vat: bool,
) {
    let Some(party) = party else {
        if required { errors.push(format!("{prefix}: party is required")); }
        return;
    };
    let text = |key: &str| map_str(party, key).unwrap_or_default().trim().to_owned();
    let legal_name = text("legal_name");
    let name = text("name");
    if required && legal_name.is_empty() && name.is_empty() {
        errors.push(format!("{prefix}.name: legal/registration name is required"));
    }
    let country = {
        let value = text("country_code");
        if value.is_empty() { "SA".to_owned() } else { value.to_ascii_uppercase() }
    };
    if country == "SA" {
        let building = text("building_number");
        let postal = text("postal_code");
        if required && building.is_empty() {
            errors.push(format!("{prefix}.building_number: Saudi building number is required"));
        } else if !building.is_empty() && !(building.len() == 4 && building.bytes().all(|b| b.is_ascii_digit())) {
            errors.push(format!("{prefix}.building_number: Saudi building number must be exactly 4 digits"));
        }
        if required && postal.is_empty() {
            errors.push(format!("{prefix}.postal_code: Saudi postal code is required"));
        } else if !postal.is_empty() && !(postal.len() == 5 && postal.bytes().all(|b| b.is_ascii_digit())) {
            errors.push(format!("{prefix}.postal_code: Saudi postal code must be exactly 5 digits"));
        }
        for (field, label) in [("district", "district"), ("city", "city"), ("address", "street/address")] {
            if required && text(field).is_empty() {
                errors.push(format!("{prefix}.{field}: {label} is required for Saudi address"));
            }
        }
    }
    let vat = text("vat_number").chars().filter(|c| c.is_ascii_digit()).collect::<String>();
    if require_seller_vat && vat.is_empty() {
        errors.push(format!("{prefix}.vat_number: seller VAT number is required"));
    } else if !vat.is_empty() && !valid_saudi_vat(&vat) {
        errors.push(format!("{prefix}.vat_number: Saudi VAT number format is invalid"));
    }
}

fn valid_saudi_vat(vat: &str) -> bool {
    let bytes = vat.as_bytes();
    bytes.len() == 15
        && bytes[0] == b'3'
        && bytes[14] == b'3'
        && bytes.iter().all(|b| b.is_ascii_digit())
}

fn round_money(value: Decimal) -> Decimal {
    value.round_dp_with_strategy(2, RoundingStrategy::MidpointAwayFromZero)
}

fn money_decimal(value: &Value, key: &str) -> Decimal {
    round_money(dec(value, key))
}

fn money_decimal_default(value: &Value, key: &str, default: Decimal) -> Decimal {
    let parsed = value_any(value, key).and_then(|v| v.parse::<Decimal>().ok()).unwrap_or(default);
    round_money(parsed)
}

fn add_line(x:&mut String,line:&Value,fallback:usize,currency:&str)->Result<(),EngineError>{ x.push_str("<cac:InvoiceLine>"); cbc(x,"ID",&value_any(line,"index").unwrap_or_else(||fallback.to_string()),&[]); let unit=value_str(line,"unit_code").filter(|v|!v.is_empty()).unwrap_or_else(||"EA".into()); cbc(x,"InvoicedQuantity",&value_any(line,"quantity").unwrap_or_else(||"1".into()),&[("unitCode",&unit)]); cbc(x,"LineExtensionAmount",&money(dec(line,"net_amount")),&[("currencyID",currency)]); let ld=dec(line,"discount_amount"); if ld>Decimal::ZERO { x.push_str("<cac:AllowanceCharge>"); cbc(x,"ChargeIndicator","false",&[]); cbc(x,"AllowanceChargeReason","Line discount",&[]); cbc(x,"Amount",&money(ld),&[("currencyID",currency)]); x.push_str("</cac:AllowanceCharge>"); } x.push_str("<cac:TaxTotal>"); cbc(x,"TaxAmount",&money(dec(line,"tax_amount")),&[("currencyID",currency)]); cbc(x,"RoundingAmount",&money(dec(line,"gross_amount")),&[("currencyID",currency)]); x.push_str("</cac:TaxTotal><cac:Item>"); cbc(x,"Name",&value_str(line,"description").unwrap_or_default(),&[]); if let Some(code)=value_str(line,"item_code").filter(|v|!v.is_empty()){x.push_str("<cac:SellersItemIdentification>");cbc(x,"ID",&code,&[]);x.push_str("</cac:SellersItemIdentification>");} x.push_str("<cac:ClassifiedTaxCategory>"); let cat=vat_category(line); cbc(x,"ID",&cat,&[]); cbc(x,"Percent",&money(money_decimal_default(line,"vat_rate",Decimal::new(1500,2))),&[]); tax_scheme(x); x.push_str("</cac:ClassifiedTaxCategory></cac:Item><cac:Price>"); cbc(x,"PriceAmount",&dec(line,"unit_price").normalize().to_string(),&[("currencyID",currency)]); cbc(x,"BaseQuantity","1.00",&[("unitCode",&unit)]); x.push_str("</cac:Price></cac:InvoiceLine>"); Ok(()) }
fn add_party(x:&mut String,tag:&str,v:Option<&Value>,require_tax:bool)->Result<(),EngineError>{let p=v.and_then(Value::as_object).ok_or_else(||EngineError::Payload(format!("{tag} party is missing")))?;x.push_str(&format!("<cac:{tag}><cac:Party>"));let buyer_id=map_str(p,"buyer_id").filter(|v|!v.is_empty());let scheme=map_str(p,"buyer_id_type").unwrap_or_default();let identity=buyer_id.map(|id|(scheme,id)).or_else(||map_str(p,"commercial_registration_number").filter(|v|!v.is_empty()).map(|id|("CRN".into(),id)));if let Some((scheme,id))=identity {x.push_str("<cac:PartyIdentification>");cbc(x,"ID",&id,&[("schemeID",&scheme)]);x.push_str("</cac:PartyIdentification>");}add_address(x,p);let vat=map_str(p,"vat_number").unwrap_or_default();if require_tax||!vat.is_empty(){x.push_str("<cac:PartyTaxScheme>");if !vat.is_empty(){cbc(x,"CompanyID",&vat,&[]);}tax_scheme(x);x.push_str("</cac:PartyTaxScheme>");}x.push_str("<cac:PartyLegalEntity>");let name=map_str(p,"legal_name").filter(|v|!v.is_empty()).or_else(||map_str(p,"name")).unwrap_or_default();cbc(x,"RegistrationName",&name,&[]);x.push_str(&format!("</cac:PartyLegalEntity></cac:Party></cac:{tag}>"));Ok(())}
fn add_simplified_customer(x:&mut String){x.push_str("<cac:AccountingCustomerParty><cac:Party>");let empty=serde_json::Map::new();add_address(x,&empty);x.push_str("<cac:PartyLegalEntity>");cbc(x,"RegistrationName","B2C Customer",&[]);x.push_str("</cac:PartyLegalEntity></cac:Party></cac:AccountingCustomerParty>");}
fn add_address(x:&mut String,p:&serde_json::Map<String,Value>){x.push_str("<cac:PostalAddress>");cbc(x,"StreetName",&map_str(p,"address").unwrap_or_default(),&[]);if let Some(v)=map_str(p,"building_number").filter(|v|!v.is_empty()){cbc(x,"BuildingNumber",&v,&[]);}if let Some(v)=map_str(p,"district").filter(|v|!v.is_empty()){cbc(x,"CitySubdivisionName",&v,&[]);}cbc(x,"CityName",&map_str(p,"city").unwrap_or_default(),&[]);cbc(x,"PostalZone",&map_str(p,"postal_code").unwrap_or_default(),&[]);x.push_str("<cac:Country>");cbc(x,"IdentificationCode",&map_str(p,"country_code").filter(|v|!v.is_empty()).unwrap_or_else(||"SA".into()),&[]);x.push_str("</cac:Country></cac:PostalAddress>");}
fn add_billing_reference(x:&mut String,id:&str){x.push_str("<cac:BillingReference><cac:InvoiceDocumentReference>");cbc(x,"ID",id,&[]);x.push_str("</cac:InvoiceDocumentReference></cac:BillingReference>");}
fn add_reference(x:&mut String,id:&str,uuid:Option<&str>,attachment:Option<&str>){x.push_str("<cac:AdditionalDocumentReference>");cbc(x,"ID",id,&[]);if let Some(v)=uuid{cbc(x,"UUID",v,&[]);}if let Some(v)=attachment{x.push_str("<cac:Attachment>");cbc(x,"EmbeddedDocumentBinaryObject",v,&[("mimeCode","text/plain")]);x.push_str("</cac:Attachment>");}x.push_str("</cac:AdditionalDocumentReference>");}
fn add_tax_category(x:&mut String,cat:&str,rate:&str,reason_code:&str,reason:&str){
    x.push_str("<cac:TaxCategory>"); cbc(x,"ID",cat,&[]); cbc(x,"Percent",rate,&[]);
    if cat != "S" { cbc(x,"TaxExemptionReasonCode",reason_code,&[]); cbc(x,"TaxExemptionReason",reason,&[]); }
    tax_scheme(x); x.push_str("</cac:TaxCategory>");
}
fn tax_scheme(x:&mut String){x.push_str("<cac:TaxScheme>");cbc(x,"ID","VAT",&[]);x.push_str("</cac:TaxScheme>");}
fn cbc(x:&mut String,tag:&str,text:&str,attrs:&[(&str,&str)]){x.push_str("<cbc:");x.push_str(tag);for(k,v)in attrs{x.push(' ');x.push_str(k);x.push_str("=\"");x.push_str(&escape_attr(v));x.push('"');}x.push('>');x.push_str(&escape_text(text));x.push_str("</cbc:");x.push_str(tag);x.push('>');}
fn escape_text(v:&str)->String{v.replace('&',"&amp;").replace('<',"&lt;").replace('>',"&gt;")}
fn escape_attr(v:&str)->String{escape_text(v).replace('"',"&quot;").replace('\'',"&apos;")}
fn required_value(obj:&serde_json::Map<String,Value>,key:&str)->Result<String,EngineError>{map_str(obj,key).filter(|v|!v.is_empty()).ok_or_else(||EngineError::Payload(format!("canonical payload is missing {key}")))}
fn map_str(obj:&serde_json::Map<String,Value>,key:&str)->Option<String>{obj.get(key).and_then(value_to_string)}
fn value_str(v:&Value,key:&str)->Option<String>{v.as_object().and_then(|o|map_str(o,key))}
fn value_any(v:&Value,key:&str)->Option<String>{v.get(key).and_then(value_to_string)}
fn value_to_string(v:&Value)->Option<String>{match v{Value::String(s)=>Some(s.clone()),Value::Number(n)=>Some(n.to_string()),Value::Bool(b)=>Some(b.to_string()),_=>None}}
fn dec(v:&Value,key:&str)->Decimal{value_any(v,key).and_then(|s|s.parse::<Decimal>().ok()).unwrap_or(Decimal::ZERO)}
fn money(v: Decimal) -> String {
    let raw = v.round_dp_with_strategy(2, RoundingStrategy::MidpointAwayFromZero).to_string();
    if let Some((whole, fraction)) = raw.split_once('.') {
        let mut fraction = fraction.to_owned();
        while fraction.len() < 2 { fraction.push('0'); }
        if fraction.len() > 2 { fraction.truncate(2); }
        format!("{whole}.{fraction}")
    } else {
        format!("{raw}.00")
    }
}
fn vat_category(v:&Value)->String{match value_str(v,"vat_category").unwrap_or_else(||"standard".into()).to_ascii_lowercase().as_str(){"zero_rated"|"zero-rated"|"zero"|"z"=>"Z","exempt"|"exemption"|"e"=>"E","out_of_scope"|"out-of-scope"|"outside_scope"|"o"=>"O",_=>"S"}.into()}
fn metadata_value(payload:&Value,key:&str)->Option<String>{if let Some(v)=payload.get("metadata").and_then(|v|v.get(key)).and_then(value_to_string){return Some(v);}payload.get("references").and_then(Value::as_array).and_then(|a|a.iter().find(|r|value_str(r,"reference_type").is_some_and(|t|t.eq_ignore_ascii_case(key))).and_then(|r|value_any(r,"value")))}
fn pih_value(v:&str)->String{let t=v.trim();if t.is_empty(){return DEFAULT_PIH.into();}if t.len()==64&&t.chars().all(|c|c.is_ascii_hexdigit()){if let Ok(raw)=hex::decode(t){return STANDARD.encode(raw);}}if STANDARD.decode(t.as_bytes()).is_ok(){t.into()}else{STANDARD.encode(t.as_bytes())}}
fn issue_time(v:&str)->Option<String>{
    if let Ok(timestamp) = chrono::DateTime::parse_from_rfc3339(v.trim()) {
        return Some(if timestamp.offset().local_minus_utc() == 10800 { timestamp.format("%H:%M:%S").to_string() } else { timestamp.with_timezone(&Utc).format("%H:%M:%SZ").to_string() });
    }
    chrono::NaiveTime::parse_from_str(v.trim().trim_end_matches('Z'), "%H:%M:%S").ok().map(|t| t.format("%H:%M:%SZ").to_string())
}
fn extract_pih(xml:&str)->Option<String>{let start=xml.find("<cbc:ID>PIH</cbc:ID>")?;let rest=&xml[start..];let a=rest.find("<cbc:EmbeddedDocumentBinaryObject")?;let rest=&rest[a..];let gt=rest.find('>')?;let rest=&rest[gt+1..];let end=rest.find("</cbc:EmbeddedDocumentBinaryObject>")?;Some(rest[..end].to_string())}
fn pem_body(v:&str)->String{v.lines().map(str::trim).filter(|l|!l.is_empty()&&!l.starts_with("-----BEGIN")&&!l.starts_with("-----END")).collect::<String>()}
fn local_name(v:&[u8])->String{let raw=String::from_utf8_lossy(v);raw.rsplit(':').next().unwrap_or(&raw).to_string()}
async fn find_sdk_jar(root:&Path)->Result<Option<PathBuf>,EngineError>{let jar=root.join("Apps/zatca-einvoicing-sdk-238-R3.4.8.jar");Ok(tokio::fs::metadata(&jar).await.ok().filter(|m|m.is_file()).map(|_|jar))}
async fn sdk_global_version(root:&Path)->Result<Option<String>,EngineError>{let p=root.join("Apps/global.json");if tokio::fs::metadata(&p).await.is_err(){return Ok(None);}let v:Value=serde_json::from_slice(&tokio::fs::read(p).await?)?;Ok(v.get("version").and_then(Value::as_str).map(str::to_owned).filter(|s|!s.is_empty()))}
fn path_str(p:&Path)->Result<&str,EngineError>{p.to_str().ok_or_else(||EngineError::Configuration(format!("non-UTF8 path {}",p.display())))}
async fn atomic_write(path:&Path,data:&[u8])->Result<(),EngineError>{let parent=path.parent().ok_or_else(||EngineError::Artifact("artifact has no parent directory".into()))?;let tmp=parent.join(format!(".tmp-{}",Uuid::new_v4()));let mut f=tokio::fs::File::create(&tmp).await?;f.write_all(data).await?;f.sync_all().await?;drop(f);tokio::fs::rename(tmp,path).await?;Ok(())}
#[cfg(unix)] async fn set_private_dir(p:&Path)->Result<(),EngineError>{use std::os::unix::fs::PermissionsExt;tokio::fs::set_permissions(p,std::fs::Permissions::from_mode(0o700)).await?;Ok(())}
#[cfg(not(unix))] async fn set_private_dir(_:&Path)->Result<(),EngineError>{Ok(())}
#[cfg(unix)] async fn set_private_file(p:&Path)->Result<(),EngineError>{use std::os::unix::fs::PermissionsExt;tokio::fs::set_permissions(p,std::fs::Permissions::from_mode(0o600)).await?;Ok(())}
#[cfg(not(unix))] async fn set_private_file(_:&Path)->Result<(),EngineError>{Ok(())}
#[cfg(unix)] async fn set_artifact_mode(p:&Path)->Result<(),EngineError>{use std::os::unix::fs::PermissionsExt;tokio::fs::set_permissions(p,std::fs::Permissions::from_mode(0o440)).await?;Ok(())}
#[cfg(not(unix))] async fn set_artifact_mode(_:&Path)->Result<(),EngineError>{Ok(())}
fn truncate(v:&str,max:usize)->String{v.chars().take(max).collect()}
fn env_bool(key:&'static str,default:bool)->Result<bool,EngineError>{match std::env::var(key){Err(_)=>Ok(default),Ok(v)=>match v.trim().to_ascii_lowercase().as_str(){"1"|"true"|"yes"|"on"=>Ok(true),"0"|"false"|"no"|"off"=>Ok(false),_=>Err(EngineError::Configuration(format!("{key} must be a boolean")))}}}
fn parse_u64(key:&'static str,default:u64,min:u64,max:u64)->Result<u64,EngineError>{let v=std::env::var(key).ok().and_then(|s|s.parse().ok()).unwrap_or(default);if !(min..=max).contains(&v){return Err(EngineError::Configuration(format!("{key} must be between {min} and {max}")));}Ok(v)}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;

    pub(super) fn valid_payload() -> Value {
        json!({
            "document_id": "3f9f1b40-f9f3-4fd0-b138-4c498fcf3201",
            "document_number": "INV-1001",
            "document_code": "vat_invoice",
            "document_type_code": "388",
            "invoice_kind": "invoice",
            "invoice_profile": "standard",
            "issue_date": "2026-08-09",
            "issue_datetime": "2026-08-09T16:00:00Z",
            "currency_code": "SAR",
            "tax_currency_code": "SAR",
            "seller": {
                "name": "Seller LLC",
                "legal_name": "Seller LLC",
                "vat_number": "310000000110003",
                "commercial_registration_number": "1010000000",
                "address": "King Road",
                "building_number": "1234",
                "district": "Olaya",
                "city": "Riyadh",
                "country_code": "SA",
                "postal_code": "12345"
            },
            "buyer": {
                "name": "Buyer LLC",
                "legal_name": "Buyer LLC",
                "vat_number": "320000000110003",
                "commercial_registration_number": "1010000001",
                "address": "Buyer Road",
                "building_number": "4321",
                "district": "Malaz",
                "city": "Riyadh",
                "country_code": "SA",
                "postal_code": "54321"
            },
            "supply_date": "2026-08-09",
            "lines": [{
                "index": 1,
                "description": "Service",
                "quantity": "1.00",
                "unit_price": "100.00",
                "net_amount": "100.00",
                "tax_amount": "15.00",
                "gross_amount": "115.00",
                "vat_rate": "15.00",
                "vat_category": "standard",
                "item_code": "SVC-1"
            }],
            "references": [],
            "subtotal_amount": "100.00",
            "discount_amount": "0.00",
            "adjustment_amount": "0.00",
            "tax_amount": "15.00",
            "total_amount": "115.00",
            "payable_amount": "115.00",
            "previous_invoice_number": "",
            "note_reason": ""
        })
    }

    #[test]
    fn native_builder_emits_expected_phase2_core_fields() {
        let xml = build_phase2_xml(&valid_payload(), "", 7).expect("valid payload must build");
        assert!(xml.contains("<cbc:InvoiceTypeCode name=\"0100000\">388</cbc:InvoiceTypeCode>"));
        assert!(xml.contains("<cbc:ID>ICV</cbc:ID><cbc:UUID>7</cbc:UUID>"));
        assert!(xml.contains("<cbc:ID>PIH</cbc:ID>"));
        assert!(xml.contains("<cbc:Percent>15.00</cbc:Percent>"));
        assert!(!xml.contains("<cbc:ID>QR</cbc:ID>"));
    }

    #[test]
    fn selected_business_values_survive_xml_and_unsupported_scenarios_fail() {
        let mut payload=valid_payload();
        payload["seller"]["vat_number"]=json!("300526831400003");
        payload["metadata"]=json!({"payment_means_code":"42","buyer_reference":"PO-1002"});
        payload["supply_date"]=json!("2026-08-08");
        payload["transaction_flags"]=json!({"thirdParty":true,"summary":true});
        payload["lines"][0]["unit_code"]=json!("MTK");
        let xml=build_phase2_xml(&payload,"",1).unwrap();
        for value in ["name=\"0110010\"","<cbc:PaymentMeansCode>42</cbc:PaymentMeansCode>","<cbc:ActualDeliveryDate>2026-08-08</cbc:ActualDeliveryDate>","<cbc:BuyerReference>PO-1002</cbc:BuyerReference>","unitCode=\"MTK\""] { assert!(xml.contains(value),"{value}"); }
        assert!(valid_saudi_vat("300526831400003"));
        assert!(valid_saudi_vat("310000000110003"));
        for flags in [json!({"nominal":true}), json!({"export":true,"selfBilled":true}), json!({"thirdParty":"false"}),json!({"unknown":true})] {
            payload["transaction_flags"]=flags;
            assert!(build_phase2_xml(&payload,"",1).is_err());
        }
        payload["transaction_flags"]=json!({});
        payload["supply_date"]=json!("2026-02-30");
        assert!(build_phase2_xml(&payload,"",1).is_err());
    }

    #[test]
    fn sdk_validation_uses_final_result_even_when_warning_has_error_log_level() {
        let output = "[ERROR] ValidationProcessorImpl - ksa validation warnings :\n\
            [WARN] CODE : BR-KSA-98\n\
            [INFO] InvoiceValidationService - *** GLOBAL VALIDATION RESULT = PASSED";
        assert!(!sdk_output_failed(output, true));
        assert!(sdk_output_failed("[INFO] GLOBAL VALIDATION RESULT = FAILED", true));
        assert!(sdk_output_failed("[INFO] XSD validation result : PASSED", true));
        assert!(sdk_output_failed("[ERROR] signing failed", false));
    }

    #[test]
    fn canonical_validator_rejects_invalid_totals_and_seller_vat() {
        let mut payload = valid_payload();
        payload["seller"]["vat_number"] = json!("123");
        payload["total_amount"] = json!("999.00");
        let error = build_phase2_xml(&payload, "", 1).unwrap_err().to_string();
        assert!(error.contains("seller.vat_number"));
        assert!(error.contains("total_amount"));
    }

    #[test]
    fn canonical_validator_requires_note_reference_and_reason() {
        let mut payload = valid_payload();
        payload["invoice_kind"] = json!("credit_note");
        payload["previous_invoice_number"] = json!("");
        payload["note_reason"] = json!("");
        let error = build_phase2_xml(&payload, "", 1).unwrap_err().to_string();
        assert!(error.contains("previous_invoice_number"));
        assert!(error.contains("note_reason"));
    }

    #[test]
    fn native_checks_reject_tax_identity_arithmetic_and_chain_corruption() {
        for (pointer, value, message) in [
            ("/buyer/vat_number", "310000000110003", "must differ"),
            ("/issue_datetime", "2026-08-09T16:00:00", "timezone-aware"),
            ("/issue_date", "2026-02-30", "calendar date"),
            ("/document_id", "not-a-uuid", "valid invoice UUID"),
            ("/document_type_code", "381", "does not match"),
            ("/lines/0/quantity", "invalid", "quantity"),
        ] {
            let mut payload = valid_payload();
            *payload.pointer_mut(pointer).unwrap() = json!(value);
            let error = build_phase2_xml(&payload, "", 1).unwrap_err().to_string();
            assert!(error.contains(message), "{pointer}: {error}");
        }
        let mut payload = valid_payload();
        payload["lines"][0]["unit_price"] = json!("101");
        assert!(build_phase2_xml(&payload, "", 1).unwrap_err().to_string().contains("unit price"));
        let mut payload = valid_payload();
        payload["lines"][0]["vat_category"] = json!("zero_rated");
        payload["lines"][0]["vat_rate"] = json!("0");
        assert!(build_phase2_xml(&payload, "", 1).unwrap_err().to_string().contains("exemption reason"));
        assert!(build_phase2_xml(&valid_payload(), "corrupt-hash", 1).is_err());
        assert!(build_phase2_xml(&valid_payload(), "", 0).is_err());
        assert_eq!(issue_time("2026-08-09T16:00:00+03:00").as_deref(), Some("16:00:00"));
        assert_eq!(issue_time("2026-08-09T13:00:00Z").as_deref(), Some("13:00:00Z"));
    }
}
