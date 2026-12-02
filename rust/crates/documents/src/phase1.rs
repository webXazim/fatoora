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
    issued_at: DateTime<Utc>,
    currency: String,
    normalized_payload: Value,
    total_amount: Decimal,
    tax_amount: Decimal,
    seller: Value,
    buyer: Value,
}

pub(crate) async fn sync_phase1_record(
    tx: &mut Transaction<'_, Postgres>,
    business_id: Uuid,
    document_id: Uuid,
) -> Result<(), DocumentMutationError> {
    let source = sqlx::query_as::<_, Phase1Source>(
        r#"
        SELECT d.id AS document_id, def.code AS definition_code, d.document_number,
               d.issue_date, d.issued_at, d.currency, d.normalized_payload, d.total_amount, d.tax_amount,
               CASE WHEN d.seller_party_id IS NULL THEN jsonb_build_object(
                   'name', COALESCE(NULLIF(b.legal_name,''),b.name),
                   'name_ar', COALESCE(NULLIF(b.metadata->>'legal_name_ar',''),b.metadata->>'name_ar'),
                   'vat_number', b.vat_number, 'registration_number', b.commercial_registration_number,
                   'address', COALESCE(NULLIF(b.metadata->>'registered_address',''),NULLIF(b.metadata->>'address',''),b.metadata->>'street'),
                   'city', b.metadata->>'city', 'postal_code', b.metadata->>'postal_code',
                   'country', COALESCE(NULLIF(b.metadata->>'country',''),'Saudi Arabia'),
                   'email', COALESCE(NULLIF(b.metadata#>>'{business_profile,business_email}',''),b.metadata->>'email'),
                   'phone', COALESCE(b.metadata#>>'{business_profile,phone}',b.metadata->>'phone')
               ) ELSE jsonb_build_object(
                   'name', COALESCE(NULLIF(seller.legal_name,''),seller.name),
                   'name_ar', COALESCE(NULLIF(seller.legal_name_ar,''),seller.name_ar),
                   'vat_number', seller.vat_number, 'registration_number', seller.commercial_registration_number,
                   'address', seller.address, 'city', seller.city, 'postal_code', seller.postal_code,
                   'country', seller.country, 'email', seller.email, 'phone', seller.phone
               ) END AS seller,
               jsonb_build_object(
                   'name', COALESCE(NULLIF(buyer.legal_name,''),buyer.name),
                   'name_ar', COALESCE(NULLIF(buyer.legal_name_ar,''),buyer.name_ar),
                   'vat_number', buyer.vat_number, 'registration_number', buyer.commercial_registration_number,
                   'address', buyer.address, 'city', buyer.city, 'postal_code', buyer.postal_code,
                   'country', buyer.country, 'email', buyer.email, 'phone', buyer.phone
               ) AS buyer
        FROM documents_document d
        JOIN documents_documentdefinition def ON def.id=d.definition_id
        JOIN documents_businessaccount b ON b.id=d.business_id
        LEFT JOIN parties_businessparty seller ON seller.id=d.seller_party_id AND seller.business_id=d.business_id
        LEFT JOIN parties_businessparty buyer ON buyer.id=d.buyer_party_id AND buyer.business_id=d.business_id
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
    let payload = &source.normalized_payload;
    let buyer_vat = field(&source.buyer, "vat_number");
    let profile = field(payload, "invoice_profile").to_ascii_lowercase();
    let invoice_profile = match profile.as_str() {
        "simplified" | "b2c" => "simplified",
        "standard" | "b2b" => "standard",
        _ if !buyer_vat.is_empty() => "standard",
        _ => "simplified",
    };

    let seller_name = field(&source.seller, "name");
    let seller_vat = field(&source.seller, "vat_number");
    let mut errors = Vec::new();
    if seller_name.is_empty() || field(&source.seller, "address").is_empty() {
        errors.push("Enter the seller's legal name and registered address.");
    }
    if !is_saudi_vat(seller_vat) {
        errors.push("Enter a valid 15-digit Saudi seller VAT number.");
    }
    if !buyer_vat.is_empty() && !is_saudi_vat(buyer_vat) {
        errors.push("Enter a valid 15-digit Saudi buyer VAT number.");
    }
    if invoice_profile == "standard"
        && (field(&source.buyer, "name").is_empty() || field(&source.buyer, "address").is_empty())
    {
        errors.push("Enter the buyer's legal name and address for a standard tax document.");
    }
    let riyadh = chrono::FixedOffset::east_opt(3 * 3600).expect("Riyadh UTC offset");
    let issued_at = source.issued_at.with_timezone(&riyadh);
    if source.issue_date != Some(issued_at.date_naive()) {
        errors.push("Set the issue date to today in Saudi Arabia. Use the supply date for an earlier transaction.");
    }
    if source.currency != "SAR" {
        errors.push("Phase 1 issuance currently supports SAR. VAT conversion for other currencies is unavailable.");
    }
    if source.document_number.trim().is_empty() || source.total_amount <= Decimal::ZERO {
        errors.push("An invoice number and a positive document total are required.");
    }
    if !["lines", "items", "line_items"].iter().any(|key| {
        payload.get(key).and_then(Value::as_array).is_some_and(|rows| !rows.is_empty())
    }) {
        errors.push("Add at least one invoice item.");
    }
    if invoice_kind != "invoice"
        && (first_field(payload, &["reference_invoice_number", "previous_invoice_number", "reference_document_number", "original_invoice"]).is_empty()
            || first_field(payload, &["reason", "note_reason", "correction_reason", "reason_code"]).is_empty())
    {
        errors.push("An adjustment note needs the original invoice number and an adjustment reason.");
    }
    if !errors.is_empty() {
        return Err(DocumentMutationError::Invalid(errors.join(" ")));
    }

    let previous = sqlx::query_as::<_, (i32, String)>(
        "SELECT invoice_counter_value, payload_hash FROM zatca_zatcadocumentrecord
         WHERE business_id=$1 AND phase_level='phase1' AND is_immutable AND invoice_counter_value>0
         ORDER BY invoice_counter_value DESC LIMIT 1",
    )
    .bind(business_id)
    .fetch_optional(&mut **tx)
    .await?;
    let (last_counter, previous_hash) = previous.unwrap_or_default();
    let counter = last_counter.checked_add(1)
        .ok_or_else(|| DocumentMutationError::Conflict("The Phase 1 invoice counter is exhausted.".into()))?;

    let issue_datetime = issued_at.to_rfc3339_opts(chrono::SecondsFormat::Secs, true);
    let total = format!("{:.2}", source.total_amount.round_dp(2));
    let tax = format!("{:.2}", source.tax_amount.round_dp(2));
    let qr = phase1_qr(seller_name, seller_vat, &issue_datetime, &total, &tax)?;
    let canonical = json!({
        "document_id": source.document_id,
        "document_number": source.document_number,
        "document_code": source.definition_code,
        "invoice_kind": invoice_kind,
        "invoice_profile": invoice_profile,
        "issue_date": source.issue_date,
        "issue_datetime": issue_datetime,
        "issued_at": issue_datetime,
        "invoice_counter_value": counter,
        "previous_invoice_hash": previous_hash,
        "currency_code": source.currency,
        "seller": source.seller,
        "buyer": source.buyer,
        "total_amount": total,
        "tax_amount": tax,
        "source_payload": payload,
    });
    let payload_bytes = serde_json::to_vec(&canonical).map_err(|error| DocumentMutationError::Invalid(error.to_string()))?;
    let payload_hash = hex_sha256(&payload_bytes);
    let status = "phase1_ready";
    let message = "Phase 1 issuance evidence frozen with the issued document.";
    let errors = json!({});

    // Preserve existing evidence. Issuance and evidence freeze share one transaction.
    let existing = sqlx::query_as::<_, (Uuid, String, bool, String, String)>(
        "SELECT id,phase_level,is_immutable,xml_hash,official_xml_hash FROM zatca_zatcadocumentrecord WHERE document_id=$1 FOR UPDATE",
    )
    .bind(document_id)
    .fetch_optional(&mut **tx)
    .await?;
    if let Some((record_id, phase_level, immutable, xml_hash, official_hash)) = existing {
        if phase_level == "phase2" || immutable || !xml_hash.trim().is_empty() || !official_hash.trim().is_empty() {
            return Err(DocumentMutationError::Conflict("ZATCA evidence already exists for this document.".into()));
        }
        sqlx::query(
            r#"UPDATE zatca_zatcadocumentrecord SET business_id=$2,integration_profile_id=NULL,
               invoice_kind=$3,invoice_profile=$4,phase_level='phase1',compliance_status=$5,
               canonical_payload=$6,validation_errors=$7,qr_code_base64=$8,payload_hash=$9,
               last_compliance_message=$10,validated_at=NOW(),phase1_synced_at=NOW(),updated_at=NOW(),is_immutable=TRUE,locked_at=NOW(),
               invoice_counter_value=$11,previous_invoice_hash=$12
               WHERE id=$1"#,
        )
        .bind(record_id).bind(business_id).bind(invoice_kind).bind(invoice_profile).bind(status)
        .bind(&canonical).bind(&errors).bind(&qr).bind(&payload_hash).bind(message)
        .bind(counter).bind(&previous_hash)
        .execute(&mut **tx).await?;
    } else {
        sqlx::query(
            r#"INSERT INTO zatca_zatcadocumentrecord(
               id,created_at,updated_at,business_id,document_id,integration_profile_id,invoice_kind,invoice_profile,
               phase_level,compliance_status,canonical_payload,validation_errors,qr_code_base64,payload_hash,xml_hash,xml_content,
               xml_artifact_path,signed_xml_artifact_path,submitted_xml_artifact_path,cleared_xml_content,cleared_xml_artifact_path,
               official_xml_hash,previous_invoice_hash,invoice_counter_value,sdk_validation_status,sdk_validation_message,
               sdk_validated_at,last_compliance_message,validated_at,phase1_synced_at,phase2_synced_at,last_submission_reference,is_immutable,locked_at)
               VALUES($1,NOW(),NOW(),$2,$3,NULL,$4,$5,'phase1',$6,$7,$8,$9,$10,'','','','','','','','',$12,$13,'','',NULL,$11,NOW(),NOW(),NULL,'',TRUE,NOW())"#,
        )
        .bind(Uuid::new_v4()).bind(business_id).bind(document_id).bind(invoice_kind).bind(invoice_profile)
        .bind(status).bind(&canonical).bind(&errors).bind(&qr).bind(&payload_hash).bind(message)
        .bind(&previous_hash).bind(counter)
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

fn field<'a>(value: &'a Value, key: &str) -> &'a str {
    value.get(key).and_then(Value::as_str).unwrap_or("").trim()
}

fn first_field<'a>(value: &'a Value, keys: &[&str]) -> &'a str {
    keys.iter().map(|key| field(value, key)).find(|value| !value.is_empty()).unwrap_or("")
}

fn is_saudi_vat(value: &str) -> bool {
    value.len() == 15 && value.starts_with('3') && value.ends_with('3')
        && value.bytes().all(|byte| byte.is_ascii_digit())
}

fn hex_sha256(bytes: &[u8]) -> String {
    Sha256::digest(bytes).iter().map(|byte| format!("{byte:02x}")).collect()
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn phase1_qr_encodes_utf8_byte_lengths_and_five_ordered_fields() {
        let values = ["متجر", "310122393500003", "2026-12-01T10:00:00+03:00", "115.00", "15.00"];
        let encoded = phase1_qr(values[0], values[1], values[2], values[3], values[4]).unwrap();
        let bytes = STANDARD.decode(encoded).unwrap();
        let mut remaining = bytes.as_slice();
        for (index, value) in values.iter().enumerate() {
            let len = value.len();
            assert_eq!(remaining[0], (index + 1) as u8);
            assert_eq!(usize::from(remaining[1]), len);
            assert_eq!(&remaining[2..2 + len], value.as_bytes());
            remaining = &remaining[2 + len..];
        }
        assert!(remaining.is_empty());
        assert!(phase1_qr(&"أ".repeat(128), values[1], values[2], values[3], values[4]).is_err());
    }
}
