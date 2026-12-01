use base64::{engine::general_purpose::STANDARD, Engine as _};
use chrono::{DateTime, NaiveDate, Utc};
use rust_decimal::Decimal;
use serde_json::{json, Value};
use sha2::{Digest, Sha256};
use sqlx::{FromRow, Postgres, Transaction};
use uuid::Uuid;

use crate::DocumentMutationError;

#[derive(Debug, FromRow)]
struct Phase1Source {
    document_id: Uuid,
    definition_code: String,
    document_number: String,
    issue_date: Option<NaiveDate>,
    created_at: DateTime<Utc>,
    normalized_payload: Value,
    input_payload: Value,
    total_amount: Decimal,
    tax_amount: Decimal,
    business_name: String,
    business_legal_name: String,
    business_vat_number: String,
    seller_party_id: Option<Uuid>,
    seller_name: Option<String>,
    seller_legal_name: Option<String>,
    seller_vat_number: Option<String>,
    buyer_vat_number: Option<String>,
}

pub(crate) async fn sync_phase1_record(
    tx: &mut Transaction<'_, Postgres>,
    business_id: Uuid,
    document_id: Uuid,
) -> Result<(), DocumentMutationError> {
    let source = sqlx::query_as::<_, Phase1Source>(
        r#"
        SELECT d.id AS document_id, def.code AS definition_code, d.document_number,
               d.issue_date, d.created_at, d.normalized_payload, d.input_payload,
               d.total_amount, d.tax_amount, b.name AS business_name,
               b.legal_name AS business_legal_name, b.vat_number AS business_vat_number,
               d.seller_party_id, seller.name AS seller_name, seller.legal_name AS seller_legal_name,
               seller.vat_number AS seller_vat_number,
               buyer.vat_number AS buyer_vat_number
        FROM documents_document d
        JOIN documents_documentdefinition def ON def.id=d.definition_id
        JOIN documents_businessaccount b ON b.id=d.business_id
        LEFT JOIN parties_businessparty seller ON seller.id=d.seller_party_id AND seller.business_id=d.business_id
        LEFT JOIN parties_businessparty buyer ON buyer.id=d.buyer_party_id
        WHERE d.id=$1 AND d.business_id=$2
        FOR UPDATE OF d
        "#,
    )
    .bind(document_id)
    .bind(business_id)
    .fetch_optional(&mut **tx)
    .await?
    .ok_or(DocumentMutationError::NotFound)?;

    let invoice_kind = match source.definition_code.as_str() {
        "vat_invoice" => "invoice",
        "credit_note" => "credit_note",
        "debit_note" => "debit_note",
        _ => return Ok(()),
    };
    let payload = if source.normalized_payload.is_object() {
        source.normalized_payload.clone()
    } else {
        source.input_payload.clone()
    };
    let explicit_profile = payload.get("invoice_profile").and_then(Value::as_str).unwrap_or("").to_ascii_lowercase();
    let lane = payload.get("phase2_lane").or_else(|| payload.get("lane")).and_then(Value::as_str).unwrap_or("").to_ascii_lowercase();
    let invoice_profile = if matches!(explicit_profile.as_str(), "simplified" | "b2c" | "reporting")
        || matches!(lane.as_str(), "b2c" | "reporting" | "simplified")
        || payload.get("is_simplified").and_then(Value::as_bool) == Some(true)
    {
        "simplified"
    } else if matches!(explicit_profile.as_str(), "standard" | "b2b" | "clearance")
        || matches!(lane.as_str(), "b2b" | "clearance" | "standard")
        || source.buyer_vat_number.as_deref().is_some_and(|value| !value.trim().is_empty())
    {
        "standard"
    } else {
        "simplified"
    };

    let seller_name = first_nonempty(&[
        source.seller_legal_name.as_deref(),
        source.seller_name.as_deref(),
        Some(source.business_legal_name.as_str()),
        Some(source.business_name.as_str()),
    ]);
    let seller_vat = if source.seller_party_id.is_some() {
        source.seller_vat_number.as_deref().unwrap_or_default().trim().to_owned()
    } else {
        source.business_vat_number.trim().to_owned()
    };
    let issue_datetime = source.created_at.to_rfc3339();
    let total = format!("{:.2}", source.total_amount.round_dp(2));
    let tax = format!("{:.2}", source.tax_amount.round_dp(2));

    let mut validation_errors = serde_json::Map::new();
    if seller_name.is_empty() { validation_errors.insert("seller_name".into(), json!(["Seller name is required for ZATCA Phase 1 QR."])); }
    if seller_vat.is_empty() { validation_errors.insert("seller_vat_number".into(), json!(["Seller VAT number is required for ZATCA Phase 1 QR."])); }

    let canonical = json!({
        "document_id": source.document_id,
        "document_number": source.document_number,
        "document_code": source.definition_code,
        "invoice_kind": invoice_kind,
        "invoice_profile": invoice_profile,
        "issue_date": source.issue_date.map(|d| d.to_string()).unwrap_or_else(|| source.created_at.date_naive().to_string()),
        "issue_datetime": issue_datetime,
        "currency_code": "SAR",
        "seller": {"name": seller_name, "vat_number": seller_vat},
        "buyer": {"vat_number": source.buyer_vat_number.unwrap_or_default()},
        "total_amount": total,
        "tax_amount": tax,
        "source_payload": payload,
    });
    let payload_bytes = serde_json::to_vec(&canonical).map_err(|error| DocumentMutationError::Invalid(error.to_string()))?;
    let payload_hash = hex_sha256(&payload_bytes);
    let qr = if validation_errors.is_empty() {
        phase1_qr(&seller_name, &seller_vat, &issue_datetime, &total, &tax)?
    } else {
        String::new()
    };
    let status = if validation_errors.is_empty() { "phase1_ready" } else { "phase1_invalid" };
    let message = if validation_errors.is_empty() { "ZATCA Phase 1 state prepared by the authoritative Rust document runtime." } else { "ZATCA Phase 1 validation failed in the authoritative Rust document runtime." };
    let errors = Value::Object(validation_errors);

    // Never overwrite immutable Phase 2 evidence. General Phase 1 documents may
    // safely refresh their display QR whenever authoritative document content changes.
    let existing = sqlx::query_as::<_, (Uuid, String, bool, String, String)>(
        "SELECT id,phase_level,is_immutable,xml_hash,official_xml_hash FROM zatca_zatcadocumentrecord WHERE document_id=$1 FOR UPDATE",
    )
    .bind(document_id)
    .fetch_optional(&mut **tx)
    .await?;
    if let Some((record_id, phase_level, immutable, xml_hash, official_hash)) = existing {
        if phase_level == "phase2" || immutable || !xml_hash.trim().is_empty() || !official_hash.trim().is_empty() {
            return Ok(());
        }
        sqlx::query(
            r#"UPDATE zatca_zatcadocumentrecord SET business_id=$2,integration_profile_id=NULL,
               invoice_kind=$3,invoice_profile=$4,phase_level='phase1',compliance_status=$5,
               canonical_payload=$6,validation_errors=$7,qr_code_base64=$8,payload_hash=$9,
               last_compliance_message=$10,validated_at=NOW(),phase1_synced_at=NOW(),updated_at=NOW()
               WHERE id=$1"#,
        )
        .bind(record_id).bind(business_id).bind(invoice_kind).bind(invoice_profile).bind(status)
        .bind(&canonical).bind(&errors).bind(&qr).bind(&payload_hash).bind(message)
        .execute(&mut **tx).await?;
    } else {
        sqlx::query(
            r#"INSERT INTO zatca_zatcadocumentrecord(
               id,created_at,updated_at,business_id,document_id,integration_profile_id,invoice_kind,invoice_profile,
               phase_level,compliance_status,canonical_payload,validation_errors,qr_code_base64,payload_hash,xml_hash,xml_content,
               xml_artifact_path,signed_xml_artifact_path,submitted_xml_artifact_path,cleared_xml_content,cleared_xml_artifact_path,
               official_xml_hash,previous_invoice_hash,invoice_counter_value,sdk_validation_status,sdk_validation_message,
               sdk_validated_at,last_compliance_message,validated_at,phase1_synced_at,phase2_synced_at,last_submission_reference,is_immutable,locked_at)
               VALUES($1,NOW(),NOW(),$2,$3,NULL,$4,$5,'phase1',$6,$7,$8,$9,$10,'','','','','','','','','',0,'','',NULL,$11,NOW(),NOW(),NULL,'',FALSE,NULL)"#,
        )
        .bind(Uuid::new_v4()).bind(business_id).bind(document_id).bind(invoice_kind).bind(invoice_profile)
        .bind(status).bind(&canonical).bind(&errors).bind(&qr).bind(&payload_hash).bind(message)
        .execute(&mut **tx).await?;
    }
    Ok(())
}

fn phase1_qr(seller: &str, vat: &str, timestamp: &str, total: &str, tax: &str) -> Result<String, DocumentMutationError> {
    let mut bytes = Vec::new();
    for (tag, value) in [(1u8, seller), (2, vat), (3, timestamp), (4, total), (5, tax)] {
        let raw = value.as_bytes();
        if raw.len() > u8::MAX as usize {
            return Err(DocumentMutationError::Invalid(format!("ZATCA Phase 1 QR field {tag} exceeds 255 bytes")));
        }
        bytes.push(tag); bytes.push(raw.len() as u8); bytes.extend_from_slice(raw);
    }
    Ok(STANDARD.encode(bytes))
}

fn first_nonempty(values: &[Option<&str>]) -> String {
    values.iter().flatten().map(|value| value.trim()).find(|value| !value.is_empty()).unwrap_or_default().to_owned()
}

fn hex_sha256(bytes: &[u8]) -> String {
    Sha256::digest(bytes).iter().map(|byte| format!("{byte:02x}")).collect()
}
