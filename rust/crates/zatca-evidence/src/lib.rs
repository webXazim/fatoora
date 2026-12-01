//! Read-only, tenant-scoped evidence required by every Phase 2 customer output.
pub mod restore;
use base64::{engine::general_purpose::STANDARD, Engine as _};
use chrono::{DateTime, FixedOffset, NaiveDate, Utc};
use serde::Serialize;
use serde_json::Value;
use sha2::{Digest, Sha256};
use sqlx::{FromRow, PgConnection, PgPool};
use thiserror::Error;
use uuid::Uuid;

#[derive(Debug, Error)]
pub enum EvidenceError {
    #[error("Phase 2 output blocked: {0}")]
    Invalid(String),
    #[error("Phase 2 evidence lookup failed: {0}")]
    Database(#[from] sqlx::Error),
}

pub fn sha256(bytes: &[u8]) -> String {
    format!("{:x}", Sha256::digest(bytes))
}

/// Dates are KSA calendar dates; the generation instant always comes from the server.
pub fn generation_instant(
    date: NaiveDate,
    now: DateTime<Utc>,
) -> Result<DateTime<FixedOffset>, EvidenceError> {
    let local = now.with_timezone(&FixedOffset::east_opt(3 * 3600).expect("KSA offset"));
    if date != local.date_naive() {
        return Err(EvidenceError::Invalid("issue date must be today's Saudi date; use supply date for an earlier transaction, or the audited outage/correction workflow".into()));
    }
    Ok(local)
}

pub fn generated_at(canonical: &Value) -> Result<DateTime<Utc>, EvidenceError> {
    DateTime::parse_from_rfc3339(
        canonical
            .get("issue_datetime")
            .and_then(Value::as_str)
            .unwrap_or(""),
    )
    .map(|time| time.with_timezone(&Utc))
    .map_err(|_| {
        EvidenceError::Invalid("frozen invoice generation timestamp is missing or invalid".into())
    })
}

/// A correction/recovery never restarts the reporting SLA.
pub fn reporting_origin(canonical: &Value) -> Result<DateTime<Utc>, EvidenceError> {
    let generated = generated_at(canonical)?;
    match canonical.get("reporting_origin").and_then(Value::as_str) {
        Some(value) => DateTime::parse_from_rfc3339(value)
            .map(|v| v.with_timezone(&Utc).min(generated))
            .map_err(|_| EvidenceError::Invalid("frozen reporting origin is invalid".into())),
        None => Ok(generated),
    }
}

/// Section 14 of the XML Implementation Standard. All inputs are frozen invoice data.
pub fn xml_filename(canonical: &Value) -> Result<String, EvidenceError> {
    let vat = canonical
        .pointer("/seller/vat_number")
        .and_then(Value::as_str)
        .unwrap_or("");
    if vat.len() != 15 || !vat.bytes().all(|c| c.is_ascii_digit()) {
        return Err(EvidenceError::Invalid(
            "frozen seller VAT is invalid".into(),
        ));
    }
    let date = NaiveDate::parse_from_str(
        canonical
            .get("issue_date")
            .and_then(Value::as_str)
            .unwrap_or(""),
        "%Y-%m-%d",
    )
    .map_err(|_| EvidenceError::Invalid("frozen invoice date is invalid".into()))?;
    let instant = DateTime::parse_from_rfc3339(
        canonical
            .get("issue_datetime")
            .and_then(Value::as_str)
            .unwrap_or(""),
    )
    .map_err(|_| EvidenceError::Invalid("frozen invoice time is invalid".into()))?;
    let number = canonical
        .get("document_number")
        .and_then(Value::as_str)
        .unwrap_or("");
    if number.trim().is_empty() || number.chars().count() > 100 {
        return Err(EvidenceError::Invalid(
            "frozen invoice number is missing or too long".into(),
        ));
    }
    let safe: String = number
        .chars()
        .map(|c| if c.is_ascii_alphanumeric() { c } else { '-' })
        .collect();
    // New invoices use AST without a suffix; legacy UTC invoices use their UTC time.
    let time = if instant.offset().local_minus_utc() == 3 * 3600 {
        instant.format("%H%M%S").to_string()
    } else {
        instant.with_timezone(&Utc).format("%H%M%S").to_string()
    };
    Ok(format!(
        "{}_{}T{}_{}.xml",
        vat,
        date.format("%Y%m%d"),
        time,
        safe
    ))
}

#[derive(Debug, Clone, FromRow)]
pub struct FrozenOutput {
    pub document_id: Uuid,
    pub record_id: Uuid,
    pub environment: String,
    pub document_status: String,
    pub invoice_profile: String,
    pub compliance_status: String,
    pub canonical: Value,
    pub canonical_payload_hash: String,
    pub snapshot_hash: String,
    pub presentation_payload: Value,
    pub frozen_metadata: Value,
    pub title: String,
    pub signed_xml: String,
    pub signed_xml_artifact_path: String,
    pub cleared_xml: String,
    pub cleared_xml_artifact_path: String,
    pub invoice_hash: String,
    pub qr_base64: String,
    pub sdk_validation_status: String,
    pub sdk_validated_at: Option<DateTime<Utc>>,
    pub is_immutable: bool,
    pub compliance_only: bool,
}

#[derive(Debug, Clone, Serialize)]
pub struct OutputProof {
    pub snapshot_hash: String,
    pub canonical_payload_hash: String,
    pub signed_xml_sha256: String,
    pub official_xml_sha256: String,
    pub source: &'static str,
    pub environment: String,
    pub attempt_id: Uuid,
}

pub fn verify_artifact(metadata: &Value, proof: &OutputProof) -> Result<(), EvidenceError> {
    let retained = &metadata["phase2_evidence"];
    if retained["snapshot_hash"] != proof.snapshot_hash
        || retained["canonical_payload_hash"] != proof.canonical_payload_hash
        || retained["signed_xml_sha256"] != proof.signed_xml_sha256
        || retained["official_xml_sha256"] != proof.official_xml_sha256
        || retained["environment"] != proof.environment
    {
        return Err(EvidenceError::Invalid("customer PDF is not bound to this frozen invoice; regenerate it from verified evidence".into()));
    }
    Ok(())
}

#[derive(Debug, FromRow)]
struct Attempt {
    id: Uuid,
    action: String,
    status: String,
    queue_name: String,
    request_payload: Value,
    response_payload: Value,
    request_hash: String,
    http_status_code: Option<i32>,
    completed_at: Option<DateTime<Utc>>,
    exchange_matches: bool,
    clearance_disabled_proof: bool,
}

pub async fn load(
    pool: &PgPool,
    business: Uuid,
    document: Uuid,
) -> Result<(FrozenOutput, OutputProof), EvidenceError> {
    load_on_connection(&mut *pool.acquire().await?, business, document).await
}

pub async fn load_on_connection(
    connection: &mut PgConnection,
    business: Uuid,
    document: Uuid,
) -> Result<(FrozenOutput, OutputProof), EvidenceError> {
    let mut frozen = sqlx::query_as::<_, FrozenOutput>(r#"
        SELECT d.id AS document_id,r.id AS record_id,p.environment,d.status AS document_status,
          r.invoice_profile,r.compliance_status,s.frozen_canonical_payload AS canonical,
          s.canonical_payload_hash,s.snapshot_hash,s.frozen_normalized_payload AS presentation_payload,
          s.frozen_metadata,s.frozen_title AS title,r.xml_content AS signed_xml,r.signed_xml_artifact_path,
          r.cleared_xml_content AS cleared_xml,r.cleared_xml_artifact_path,r.xml_hash AS invoice_hash,
          r.qr_code_base64 AS qr_base64,r.sdk_validation_status,r.sdk_validated_at,r.is_immutable,
          COALESCE(s.frozen_metadata->'zatca_compliance_only'='true'::jsonb,FALSE) AS compliance_only
        FROM documents_document d
        JOIN zatca_zatcadocumentrecord r ON r.document_id=d.id AND r.business_id=d.business_id
        JOIN zatca_zatcaintegrationprofile p ON p.id=r.integration_profile_id AND p.business_id=d.business_id
        JOIN zatca_zatcadocumentsnapshot s ON s.document_id=d.id AND s.business_id=d.business_id
          AND s.integration_profile_id=p.id AND s.environment=p.environment AND s.is_locked=TRUE
        WHERE d.id=$1 AND d.business_id=$2 AND s.invoice_profile=r.invoice_profile
          AND d.document_mode=s.document_mode
    "#).bind(document).bind(business).fetch_optional(&mut *connection).await?
        .ok_or_else(|| EvidenceError::Invalid("matching locked invoice snapshot is required".into()))?;
    if !frozen.is_immutable
        || frozen.sdk_validation_status != "passed"
        || frozen.sdk_validated_at.is_none()
        || frozen.signed_xml.is_empty()
        || frozen.qr_base64.is_empty()
        || frozen.compliance_only
        || frozen.canonical.get("document_id").and_then(Value::as_str)
            != Some(document.to_string().as_str())
        || sha256(&serde_json::to_vec(&frozen.canonical).unwrap_or_default())
            != frozen.canonical_payload_hash
    {
        return Err(EvidenceError::Invalid(
            "immutable SDK-validated invoice and matching canonical snapshot are required".into(),
        ));
    }
    // Legacy clearance used to overwrite xml_content; recover only the retained
    // original signing artifact, within the configured artifact root.
    if !frozen.cleared_xml.is_empty() && frozen.signed_xml == frozen.cleared_xml {
        let root = std::path::PathBuf::from(
            std::env::var("ZATCA_PHASE2_ARTIFACT_ROOT")
                .unwrap_or_else(|_| "/app/media/zatca/xml".into()),
        );
        let relative = std::path::Path::new(&frozen.signed_xml_artifact_path);
        if relative.is_absolute()
            || relative
                .components()
                .any(|c| !matches!(c, std::path::Component::Normal(_)))
        {
            return Err(EvidenceError::Invalid(
                "unsafe retained signing artifact path".into(),
            ));
        }
        let root = tokio::fs::canonicalize(root)
            .await
            .map_err(|_| EvidenceError::Invalid("signing artifact root is unavailable".into()))?;
        let path = tokio::fs::canonicalize(root.join(relative))
            .await
            .map_err(|_| {
                EvidenceError::Invalid("retained original signing artifact is missing".into())
            })?;
        if !path.starts_with(&root) {
            return Err(EvidenceError::Invalid(
                "signing artifact escaped its storage root".into(),
            ));
        }
        frozen.signed_xml = tokio::fs::read_to_string(path).await.map_err(|_| {
            EvidenceError::Invalid("retained signing artifact is unreadable".into())
        })?;
    }
    let signed_hash = sha256(frozen.signed_xml.as_bytes());
    let attempts = sqlx::query_as::<_, Attempt>(r#"
        SELECT a.id,a.action,a.status,a.queue_name,a.request_payload,a.response_payload,a.request_hash,
          a.http_status_code,a.completed_at,
          EXISTS(SELECT 1 FROM zatca_zatcatransportexchange x
            WHERE x.submission_attempt_id=a.id AND x.engine_job_id=a.engine_job_id
              AND x.environment=$3 AND x.action=a.action AND x.request_hash=a.request_hash
              AND x.state='succeeded' AND x.completed_at IS NOT NULL
              AND x.http_status_code=a.http_status_code AND x.response_payload=a.response_payload
              AND x.response_hash=a.response_hash AND x.response_hash<>'') AS exchange_matches,
          EXISTS(SELECT 1 FROM zatca_zatcasubmissionattempt source
            JOIN zatca_zatcatransportexchange x ON x.submission_attempt_id=source.id
            WHERE source.id::text=a.request_payload->'clearance_disabled_source'->>'attempt_id'
              AND x.id::text=a.request_payload->'clearance_disabled_source'->>'exchange_id'
              AND source.record_id=a.record_id AND source.business_id=a.business_id
              AND source.action='clearance' AND source.transport_executor='rust'
              AND source.http_status_code=303 AND source.queue_name=$3
              AND source.request_hash=a.request_hash AND x.request_hash=source.request_hash
              AND source.metadata->>'clearance_disabled_reporting_attempt_id'=a.id::text
              AND x.engine_job_id=source.engine_job_id AND x.environment=$3
              AND x.action='clearance' AND x.http_status_code=303 AND x.state='failed'
              AND x.completed_at IS NOT NULL) AS clearance_disabled_proof
        FROM zatca_zatcasubmissionattempt a
        WHERE a.record_id=$1 AND a.business_id=$2 AND a.transport_executor='rust'
          AND a.queue_name=$3 AND a.request_hash=$4 AND a.action IN ('clearance','reporting')
        ORDER BY a.completed_at DESC NULLS LAST,a.created_at DESC
    "#).bind(frozen.record_id).bind(business).bind(&frozen.environment).bind(&signed_hash)
        .fetch_all(&mut *connection).await?;
    for attempt in attempts {
        if let Ok(proof) = qualify(&frozen, &attempt) {
            let xml = if proof.source == "cleared_xml" {
                &frozen.cleared_xml
            } else {
                &frozen.signed_xml
            };
            frozen.qr_base64 = docgen_zatca_engine::signed_xml_qr(xml.as_bytes())
                .map_err(|e| EvidenceError::Invalid(e.to_string()))?;
            return Ok((frozen, proof));
        }
    }
    Err(EvidenceError::Invalid("matching signed transport evidence and an authorized customer-output lifecycle are required".into()))
}

fn qualify(frozen: &FrozenOutput, attempt: &Attempt) -> Result<OutputProof, EvidenceError> {
    let denied =
        || EvidenceError::Invalid("incomplete or mismatched customer-output evidence".into());
    let security = &attempt.request_payload["security_metadata"];
    let uuid = security["document_uuid"].as_str().unwrap_or("");
    let digest = security["invoice_hash_sha256_base64"]
        .as_str()
        .unwrap_or("");
    if uuid != frozen.document_id.to_string()
        || attempt.queue_name != frozen.environment
        || attempt.request_hash != sha256(frozen.signed_xml.as_bytes())
    {
        return Err(denied());
    }
    let digest_bytes = STANDARD.decode(digest).map_err(|_| denied())?;
    let invoice_hex = digest_bytes
        .iter()
        .map(|byte| format!("{byte:02x}"))
        .collect::<String>();
    if digest_bytes.len() != 32 || invoice_hex != frozen.invoice_hash {
        return Err(denied());
    }
    docgen_zatca_engine::verify_signed_xml_identity(frozen.signed_xml.as_bytes(), uuid, digest)
        .map_err(|_| denied())?;
    let accepted = attempt.status == "succeeded"
        && attempt.completed_at.is_some()
        && attempt
            .http_status_code
            .is_some_and(|s| (200..300).contains(&s))
        && attempt.exchange_matches
        && validation_passed(&attempt.response_payload);
    let (xml, source) = match frozen.invoice_profile.as_str() {
        "standard" if frozen.compliance_status == "phase2_accepted" && accepted => {
            if attempt.action == "clearance"
                && attempt.response_payload["clearanceStatus"] == "CLEARED"
                && !frozen.cleared_xml.is_empty()
                && !frozen.cleared_xml_artifact_path.is_empty()
            {
                let matches_response = [
                    "clearedInvoice",
                    "cleared_invoice",
                    "clearedInvoiceXml",
                    "cleared_invoice_xml",
                    "invoice",
                ]
                .iter()
                .any(|key| {
                    let raw = attempt.response_payload[key].as_str().unwrap_or("").trim();
                    raw == frozen.cleared_xml
                        || STANDARD
                            .decode(raw)
                            .is_ok_and(|bytes| bytes == frozen.cleared_xml.as_bytes())
                });
                if !matches_response {
                    return Err(denied());
                }
                docgen_zatca_engine::verify_signed_xml_identity(
                    frozen.cleared_xml.as_bytes(),
                    uuid,
                    digest,
                )
                .map_err(|_| denied())?;
                (&frozen.cleared_xml, "cleared_xml")
            } else if attempt.action == "reporting"
                && attempt.response_payload["reportingStatus"] == "REPORTED"
                && attempt.clearance_disabled_proof
            {
                (&frozen.signed_xml, "reported_signed_xml")
            } else {
                return Err(denied());
            }
        }
        "simplified"
            if matches!(
                frozen.document_status.as_str(),
                "issued" | "sent" | "accepted" | "partially_paid" | "paid" | "archived"
            ) && matches!(
                frozen.compliance_status.as_str(),
                "phase2_pending" | "phase2_submitted" | "phase2_accepted"
            ) && attempt.action == "reporting" =>
        {
            (&frozen.signed_xml, "signed_xml")
        }
        _ => return Err(denied()),
    };
    Ok(OutputProof {
        snapshot_hash: frozen.snapshot_hash.clone(),
        canonical_payload_hash: frozen.canonical_payload_hash.clone(),
        signed_xml_sha256: attempt.request_hash.clone(),
        official_xml_sha256: sha256(xml.as_bytes()),
        source,
        environment: frozen.environment.clone(),
        attempt_id: attempt.id,
    })
}

fn validation_passed(payload: &Value) -> bool {
    matches!(
        payload
            .pointer("/validationResults/status")
            .and_then(Value::as_str),
        Some("PASS" | "PASSED" | "WARNING")
    ) && ["errorMessages", "errors"].iter().all(|key| {
        payload["validationResults"]
            .get(key)
            .is_none_or(|v| v.is_null() || v.as_array().is_some_and(Vec::is_empty))
    })
}

/// Human-readable tax invoices require Arabic content; translations come from the taxpayer.
pub fn validate_customer_content(canonical: &Value, profile: &str) -> Result<(), EvidenceError> {
    let ar = |s: &str| {
        s.chars().any(|c|matches!(c as u32,0x0600..=0x06ff|0x0750..=0x077f|0x08a0..=0x08ff|0xfb50..=0xfdff|0xfe70..=0xfeff))
    };
    for key in ["seller", "buyer"] {
        let party = &canonical[key];
        if key == "buyer"
            && profile == "simplified"
            && party["name"].as_str().unwrap_or("").trim().is_empty()
        {
            continue;
        }
        if !["name", "legal_name", "name_ar", "legal_name_ar"]
            .iter()
            .any(|k| ar(party[k].as_str().unwrap_or("")))
        {
            return Err(EvidenceError::Invalid(format!(
                "Add the {key}'s Arabic or bilingual legal name before freezing the invoice."
            )));
        }
        if party["country_code"] == "SA"
            && !["address", "address_ar"]
                .iter()
                .any(|k| ar(party[k].as_str().unwrap_or("")))
        {
            return Err(EvidenceError::Invalid(format!(
                "Add the {key}'s Arabic or bilingual address before freezing the invoice."
            )));
        }
    }
    for (i, line) in canonical["lines"]
        .as_array()
        .into_iter()
        .flatten()
        .enumerate()
    {
        if !["description", "description_ar"]
            .iter()
            .any(|k| ar(line[k].as_str().unwrap_or("")))
        {
            return Err(EvidenceError::Invalid(format!(
                "Line {} needs an Arabic or bilingual description before freezing the invoice.",
                i + 1
            )));
        }
    }
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;
    #[test]
    fn midnight_and_old_future_dates_use_real_ksa_instant() {
        let now = DateTime::parse_from_rfc3339("2026-11-02T21:01:02Z")
            .unwrap()
            .with_timezone(&Utc);
        assert!(generation_instant(NaiveDate::from_ymd_opt(2026, 11, 2).unwrap(), now).is_err());
        assert!(generation_instant(NaiveDate::from_ymd_opt(2026, 11, 4).unwrap(), now).is_err());
        let instant =
            generation_instant(NaiveDate::from_ymd_opt(2026, 11, 3).unwrap(), now).unwrap();
        assert_eq!(instant.to_rfc3339(), "2026-11-03T00:01:02+03:00");
        assert_eq!(instant.with_timezone(&Utc), now);
    }
    #[test]
    fn delayed_or_corrected_reporting_never_restarts_the_deadline() {
        let p = json!({"issue_datetime":"2026-11-03T13:00:00+03:00","reporting_origin":"2026-11-01T12:00:00+03:00"});
        assert_eq!(
            reporting_origin(&p).unwrap().to_rfc3339(),
            "2026-11-01T09:00:00+00:00"
        );
        let later = json!({"issue_datetime":"2026-11-03T13:00:00+03:00","reporting_origin":"2027-01-01T00:00:00Z"});
        assert_eq!(
            reporting_origin(&later).unwrap(),
            generated_at(&later).unwrap()
        );
    }
    #[test]
    fn filenames_use_frozen_ast_or_utc_time_and_cannot_escape_directory() {
        let mut p = json!({"seller":{"vat_number":"300000000000003"},"issue_date":"2026-11-03","issue_datetime":"2026-11-03T00:01:02+03:00","document_number":"INV/ع 12.3"});
        assert_eq!(
            xml_filename(&p).unwrap(),
            "300000000000003_20261103T000102_INV---12-3.xml"
        );
        p["issue_datetime"] = json!("2026-11-02T21:01:02Z");
        p["issue_date"] = json!("2026-11-02");
        assert!(xml_filename(&p).unwrap().contains("20261102T210102"));
        p["seller"]["vat_number"] = json!("../../bad");
        assert!(xml_filename(&p).is_err());
    }
    #[test]
    fn warnings_are_accepted_only_without_errors() {
        assert!(validation_passed(
            &json!({"validationResults":{"status":"WARNING","errorMessages":[]}})
        ));
        assert!(!validation_passed(
            &json!({"validationResults":{"status":"PASS","errors":["bad"]}})
        ));
        assert!(!validation_passed(
            &json!({"validationResults":{"status":"PASS","errors":"bad"}})
        ));
    }
}
