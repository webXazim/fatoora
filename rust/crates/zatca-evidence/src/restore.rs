//! Offline restored-data qualification. No job dispatch, HTTP, signing, or credential export.
use super::{sha256, EvidenceError};
use base64::{engine::general_purpose::STANDARD, Engine as _};
use docgen_zatca_secrets::{CheckpointSecretBox, JobSecretBox, ZatcaSecretStore};
use serde_json::{json, Value};
use sqlx::{PgPool, Row};
use std::path::{Component, Path};

async fn read(root: &Path, reference: &str) -> Result<Vec<u8>, ()> {
    let p = Path::new(reference);
    if p.is_absolute() || p.components().any(|v| !matches!(v, Component::Normal(_))) {
        return Err(());
    }
    let root = tokio::fs::canonicalize(root).await.map_err(|_| ())?;
    let path = tokio::fs::canonicalize(root.join(p))
        .await
        .map_err(|_| ())?;
    if !path.starts_with(root) {
        return Err(());
    }
    tokio::fs::read(path).await.map_err(|_| ())
}

fn normalized_hash(raw: &str) -> String {
    if raw.len() == 64 && raw.bytes().all(|v| v.is_ascii_hexdigit()) {
        return raw.to_ascii_lowercase();
    }
    if let Ok(bytes) = STANDARD.decode(raw) {
        if bytes.len() == 32 {
            return bytes.iter().map(|v| format!("{v:02x}")).collect();
        }
        if let Ok(text) = String::from_utf8(bytes) {
            if text.len() == 64 {
                return text.to_ascii_lowercase();
            }
        }
    }
    raw.into()
}

fn envelopes(value: &Value, tokens: &mut Vec<String>) {
    match value {
        Value::String(v) if v.starts_with("job:v1:") || v.starts_with("checkpoint:v1:") => {
            tokens.push(v.clone())
        }
        Value::Array(values) => {
            for v in values {
                envelopes(v, tokens);
            }
        }
        Value::Object(values) => {
            for v in values.values() {
                envelopes(v, tokens);
            }
        }
        _ => {}
    }
}

pub async fn audit(pool: &PgPool, media_root: &Path) -> Result<Value, EvidenceError> {
    let database: String = sqlx::query_scalar("SELECT current_database()")
        .fetch_one(pool)
        .await?;
    if !database.starts_with("docgen_restore_rehearsal_") && !database.starts_with("test_") {
        return Err(EvidenceError::Invalid(
            "restore qualification requires an isolated restored/test database".into(),
        ));
    }
    let readonly: String = sqlx::query_scalar("SHOW default_transaction_read_only")
        .fetch_one(pool)
        .await?;
    if readonly != "on" {
        return Err(EvidenceError::Invalid(
            "restore auditor requires read-only database sessions".into(),
        ));
    }
    let root =
        std::path::PathBuf::from(std::env::var("ZATCA_PHASE2_ARTIFACT_ROOT").map_err(|_| {
            EvidenceError::Invalid("restored artifact root must be explicit".into())
        })?);
    let mut findings = Vec::<Value>::new();
    let mut secrets_checked = 0usize;
    let mut artifacts_checked = 0usize;
    let mut envelopes_checked = 0usize;
    let mut token_keys_checked=0usize;
    let mut token_probe_failed=false;
    let profiles=sqlx::query("SELECT id,business_id,environment,private_key_reference,certificate_reference,jsonb_build_array(csid_reference,secret_reference,certificate_reference,private_key_reference,private_key_password_reference,csr_reference,production_csid_reference,production_secret_reference,production_certificate_reference) AS refs FROM zatca_zatcaintegrationprofile")
        .fetch_all(pool).await?;
    for row in profiles {
        let id = row.get::<uuid::Uuid, _>("id");
        let refs: Value = row.get("refs");
        let mut decrypted=std::collections::HashMap::<String,String>::new();
        for reference in refs
            .as_array()
            .into_iter()
            .flatten()
            .filter_map(Value::as_str)
            .filter(|v| !v.is_empty())
        {
            let value = match ZatcaSecretStore::from_env() {
                Ok(store) => store.read(reference).await.ok().filter(|v|!v.trim().is_empty()),
                Err(_) => None,
            };
            if let Some(value)=value {
                decrypted.insert(reference.to_owned(),value);
                secrets_checked += 1;
            } else {
                findings.push(json!({"kind":"credential_decryption_failed","profile_id":id}));
            }
        }
        let key_ref:String=row.get("private_key_reference");
        if let Some(key)=decrypted.get(&key_ref).filter(|value|value.starts_with("pkcs11:")) {
            let certificate_ref:String=row.get("certificate_reference");
            let certificate=decrypted.get(&certificate_ref).map(String::as_str);
            let environment:String=row.get("environment");let business:uuid::Uuid=row.get("business_id");
            let verified=if token_probe_failed {false} else {
                match docgen_zatca_engine::EngineConfig::from_env().and_then(docgen_zatca_engine::ZatcaComplianceEngine::new) {
                    Ok(engine)=>engine.verify_restored_token_key(key,&environment,&business.to_string(),&id.to_string(),certificate).await.is_ok(),
                    Err(_)=>false,
                }
            };
            if verified {token_keys_checked+=1;} else {
                token_probe_failed=true;
                findings.push(json!({"kind":"restored_token_key_unavailable","profile_id":id}));
            }
        }
    }
    let records=sqlx::query(r#"SELECT r.id,r.xml_content,r.cleared_xml_content,r.signed_xml_artifact_path,r.submitted_xml_artifact_path,r.cleared_xml_artifact_path,
        (SELECT a.request_hash FROM zatca_zatcasubmissionattempt a WHERE a.record_id=r.id AND a.action IN ('clearance','reporting') AND a.transport_executor='rust' AND a.request_hash<>'' ORDER BY a.created_at DESC LIMIT 1) AS signed_hash
        FROM zatca_zatcadocumentrecord r WHERE r.phase_level='phase2' AND (r.xml_content<>'' OR r.signed_xml_artifact_path<>'')"#).fetch_all(pool).await?;
    for row in &records {
        let id = row.get::<uuid::Uuid, _>("id");
        let signed: Option<String> = row.get("signed_hash");
        for field in [
            "signed_xml_artifact_path",
            "submitted_xml_artifact_path",
            "cleared_xml_artifact_path",
        ] {
            let reference: String = row.get(field);
            if reference.is_empty() {
                if field == "signed_xml_artifact_path" {
                    findings
                        .push(json!({"kind":"signed_artifact_reference_missing","record_id":id}));
                }
                continue;
            }
            let expected = if field == "cleared_xml_artifact_path" {
                let xml: String = row.get("cleared_xml_content");
                if xml.is_empty() {
                    None
                } else {
                    Some(sha256(xml.as_bytes()))
                }
            } else {
                signed.clone()
            };
            match (read(&root, &reference).await, expected) {
                (Ok(bytes), Some(hash)) if sha256(&bytes) == hash => artifacts_checked += 1,
                _ => findings.push(
                    json!({"kind":"xml_artifact_integrity_failed","record_id":id,"field":field}),
                ),
            }
        }
    }
    let pdfs=sqlx::query("SELECT a.id,a.file,a.checksum FROM documents_documentartifact a JOIN documents_document d ON d.id=a.document_id WHERE d.document_mode LIKE 'zatca_phase2_%'").fetch_all(pool).await?;
    for row in pdfs {
        let file: String = row.get("file");
        let expected: String = row.get("checksum");
        if read(media_root, &file)
            .await
            .is_ok_and(|bytes| sha256(&bytes) == expected)
        {
            artifacts_checked += 1;
        } else {
            findings.push(json!({"kind":"customer_artifact_integrity_failed","artifact_id":row.get::<uuid::Uuid,_>("id")}));
        }
    }
    let sequences=sqlx::query("SELECT s.id,s.business_id,s.profile_id,s.latest_invoice_counter_value::bigint AS icv,s.latest_invoice_hash,s.latest_record_id,s.reservation_id FROM zatca_zatcaegssequence s").fetch_all(pool).await?;
    let missing_sequences:i64=sqlx::query_scalar("SELECT COUNT(*) FROM zatca_zatcadocumentrecord r WHERE r.phase_level='phase2' AND r.invoice_counter_value>0 AND NOT EXISTS(SELECT 1 FROM zatca_zatcaegssequence s WHERE s.business_id=r.business_id AND s.profile_id=r.integration_profile_id)").fetch_one(pool).await?;
    if missing_sequences > 0 {
        findings.push(json!({"kind":"egs_sequence_missing","count":missing_sequences}));
    }
    for sequence in &sequences {
        let profile: uuid::Uuid = sequence.get("profile_id");
        let business: uuid::Uuid = sequence.get("business_id");
        let rows=sqlx::query("SELECT id,invoice_counter_value::bigint AS icv,xml_hash,previous_invoice_hash FROM zatca_zatcadocumentrecord WHERE business_id=$1 AND integration_profile_id=$2 AND invoice_counter_value>0 ORDER BY invoice_counter_value,id")
            .bind(business).bind(profile).fetch_all(pool).await?;
        let mut prior: Option<(i64, String, uuid::Uuid)> = None;
        for row in rows {
            let icv: i64 = row.get("icv");
            let hash: String = row.get("xml_hash");
            let pih: String = row.get("previous_invoice_hash");
            let id: uuid::Uuid = row.get("id");
            let valid = if let Some((last, previous, _)) = &prior {
                icv == last + 1 && normalized_hash(&pih) == normalized_hash(previous)
            } else {
                icv == 1 && normalized_hash(&pih) == sha256(b"0")
            };
            if !valid {
                findings.push(
                    json!({"kind":"egs_chain_discontinuity","profile_id":profile,"record_id":id}),
                );
            }
            prior = Some((icv, hash, id));
        }
        let expected = sequence.get::<i64, _>("icv");
        if let Some((icv, hash, id)) = prior {
            if icv != expected
                || hash != sequence.get::<String, _>("latest_invoice_hash")
                || Some(id) != sequence.get::<Option<uuid::Uuid>, _>("latest_record_id")
            {
                findings.push(json!({"kind":"egs_head_mismatch","profile_id":profile}));
            }
        } else if expected != 0 {
            findings.push(json!({"kind":"egs_head_missing_records","profile_id":profile}));
        }
        if sequence
            .get::<Option<uuid::Uuid>, _>("reservation_id")
            .is_some()
        {
            findings.push(json!({"kind":"egs_reservation_requires_review","profile_id":profile}));
        }
    }
    let jobs =
        sqlx::query("SELECT id,payload,result FROM engine_enginejob WHERE job_type LIKE 'zatca.%'")
            .fetch_all(pool)
            .await?;
    for row in &jobs {
        let mut tokens = Vec::new();
        envelopes(&row.get::<Value, _>("payload"), &mut tokens);
        envelopes(&row.get::<Value, _>("result"), &mut tokens);
        for token in tokens {
            let valid = if token.starts_with("job:v1:") {
                JobSecretBox::from_env()
                    .and_then(|b| b.open(&token))
                    .is_ok()
            } else {
                CheckpointSecretBox::from_env()
                    .and_then(|b| b.open(&token))
                    .is_ok()
            };
            if valid {
                envelopes_checked += 1;
            } else {
                findings.push(json!({"kind":"durable_job_secret_decryption_failed","job_id":row.get::<uuid::Uuid,_>("id")}));
            }
        }
    }
    let pending:i64=sqlx::query_scalar("SELECT COUNT(*) FROM engine_enginejob WHERE job_type LIKE 'zatca.%' AND state IN ('pending','running')").fetch_one(pool).await?;
    let ambiguous: i64 = sqlx::query_scalar(
        "SELECT COUNT(*) FROM zatca_zatcatransportexchange WHERE state IN ('sending','ambiguous')",
    )
    .fetch_one(pool)
    .await?;
    if ambiguous > 0 {
        findings
            .push(json!({"kind":"ambiguous_transport_requires_reconciliation","count":ambiguous}));
    }
    let signing_intents:i64=sqlx::query_scalar("SELECT COUNT(*) FROM zatca_zatcaorchestrationrun WHERE COALESCE(metadata ? 'signing_intent',FALSE) AND state NOT IN ('transport_queued','succeeded')")
        .fetch_one(pool).await?;
    if signing_intents>0 {
        findings.push(json!({"kind":"signing_outcome_requires_reconciliation","count":signing_intents}));
    }
    Ok(
        json!({"schema_version":1,"passed":findings.is_empty(),"checked_at_utc":chrono::Utc::now().to_rfc3339(),"database":database,
        "credential_values_never_exported":true,"secrets_checked":secrets_checked,"artifacts_checked":artifacts_checked,"records_checked":records.len(),
        "sequences_checked":sequences.len(),"durable_envelopes_checked":envelopes_checked,"pending_jobs":pending,"ambiguous_exchanges":ambiguous,"unresolved_signing_intents":signing_intents,"token_keys_checked":token_keys_checked,
        "replay_authorized":false,"findings":findings}),
    )
}
