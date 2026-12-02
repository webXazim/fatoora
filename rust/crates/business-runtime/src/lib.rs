use std::collections::{HashMap, HashSet};

use chrono::{DateTime, Utc};
use rust_decimal::Decimal;
use serde::{Deserialize, Serialize};
use serde_json::{json, Map, Value};
use sqlx::{PgPool, Postgres, Row, Transaction};
use thiserror::Error;
use uuid::Uuid;

const PHASE2_CODES: &[&str] = &["vat_invoice", "credit_note", "debit_note"];

const RELATIONSHIP_MATRIX: &str = include_str!("../assets/relationship_matrix.json");
const WORKFLOW_GUIDES: &str = include_str!("../assets/workflow_guides.json");

const UI_VAT_INVOICE: &str = include_str!("../assets/ui-schemas/vat_invoice.json");
const UI_CREDIT_NOTE: &str = include_str!("../assets/ui-schemas/credit_note.json");
const UI_DEBIT_NOTE: &str = include_str!("../assets/ui-schemas/debit_note.json");
const UI_DELIVERY_NOTE: &str = include_str!("../assets/ui-schemas/delivery_note.json");
const UI_PAYMENT_VOUCHER: &str = include_str!("../assets/ui-schemas/payment_voucher.json");
const UI_PROFORMA_INVOICE: &str = include_str!("../assets/ui-schemas/proforma_invoice.json");
const UI_PURCHASE_ORDER: &str = include_str!("../assets/ui-schemas/purchase_order.json");
const UI_QUOTATION: &str = include_str!("../assets/ui-schemas/quotation.json");
const UI_RECEIPT_VOUCHER: &str = include_str!("../assets/ui-schemas/receipt_voucher.json");
const UI_SERVICE_AGREEMENT: &str = include_str!("../assets/ui-schemas/service_agreement.json");
const UI_UNIVERSAL_DOCUMENT: &str = include_str!("../assets/ui-schemas/universal_document.json");

#[derive(Debug, Error)]
pub enum RuntimeError {
    #[error("not found")]
    NotFound,
    #[error("forbidden: {0}")]
    Forbidden(String),
    #[error("validation failed: {0}")]
    Validation(String),
    #[error("conflict: {0}")]
    Conflict(String),
    #[error("database error: {0}")]
    Database(#[from] sqlx::Error),
    #[error("runtime asset is invalid: {0}")]
    Asset(String),
}

#[derive(Debug, Clone, Deserialize)]
pub struct BusinessWrite {
    pub name: Option<String>,
    pub slug: Option<String>,
    pub legal_name: Option<String>,
    pub vat_number: Option<String>,
    pub commercial_registration_number: Option<String>,
    pub default_currency: Option<String>,
    pub timezone: Option<String>,
    pub is_active: Option<bool>,
    pub metadata: Option<Value>,
}

#[derive(Debug, Clone, Deserialize)]
pub struct BusinessProfileWrite {
    pub expected_revision: i64,
    #[serde(default)]
    pub legal_name_ar: Option<String>,
    #[serde(default)]
    pub registered_address: Option<String>,
    pub legal_name: String,
    pub display_name: String,
    pub commercial_registration_number: String,
    pub vat_number: String,
    pub business_email: String,
    pub phone: String,
    pub website: String,
    pub country: String,
    pub default_currency: String,
    pub timezone: String,
    pub language: String,
    pub date_format: String,
    pub fiscal_year_start: String,
}

#[derive(Debug, Clone, Deserialize)]
pub struct PartyWrite {
    pub kind: Option<String>,
    pub code: Option<String>,
    pub name: Option<String>,
    pub name_ar: Option<String>,
    pub legal_name: Option<String>,
    pub legal_name_ar: Option<String>,
    pub vat_number: Option<String>,
    pub commercial_registration_number: Option<String>,
    pub email: Option<String>,
    pub phone: Option<String>,
    pub address: Option<String>,
    pub city: Option<String>,
    pub country: Option<String>,
    pub postal_code: Option<String>,
    pub bank_name: Option<String>,
    pub account_number: Option<String>,
    pub iban: Option<String>,
    // These are canonical Accounting roles. They are intentionally independent
    // from `kind`, which remains the Documents/ZATCA seller/buyer context.
    pub accounting_customer: Option<bool>,
    pub accounting_supplier: Option<bool>,
    pub is_active: Option<bool>,
    pub is_default: Option<bool>,
    pub metadata: Option<Value>,
}

#[derive(Debug, Clone, Default, Deserialize)]
pub struct PartyFilter {
    pub kind: Option<String>,
    pub is_active: Option<bool>,
    pub is_default: Option<bool>,
    pub search: Option<String>,
    pub ordering: Option<String>,
}

#[derive(Debug, Clone, Deserialize)]
pub struct SequenceWrite {
    pub definition: Option<Uuid>,
    pub business: Option<Uuid>,
    pub prefix: Option<String>,
    pub suffix: Option<String>,
    pub separator: Option<String>,
    pub padding: Option<i16>,
    pub reset_yearly: Option<bool>,
    pub current_year: Option<i32>,
    pub last_number: Option<i64>,
    pub is_active: Option<bool>,
    pub metadata: Option<Value>,
}


#[derive(Debug, Clone, Deserialize)]
pub struct UiSchemaQuery {
    pub workspace: Option<String>,
    pub phase2_lane: Option<String>,
    pub invoice_profile: Option<String>,
    pub invoice_experience: Option<String>,
}

#[derive(Debug, Clone, Serialize)]
pub struct FeatureFlags {
    pub zatca: Value,
}

fn text(value: Option<String>) -> String {
    value.unwrap_or_default().trim().to_owned()
}

fn json_object(value: Option<Value>) -> Result<Value, RuntimeError> {
    match value.unwrap_or_else(|| json!({})) {
        Value::Object(map) => Ok(Value::Object(map)),
        _ => Err(RuntimeError::Validation("metadata must be a JSON object".into())),
    }
}

fn slugify(value: &str) -> String {
    let mut out = String::with_capacity(value.len());
    let mut last_dash = false;
    for ch in value.chars() {
        if ch.is_ascii_alphanumeric() {
            out.push(ch.to_ascii_lowercase());
            last_dash = false;
        } else if ch == '-' || ch == '_' || ch.is_whitespace() {
            if !out.is_empty() && !last_dash {
                out.push('-');
                last_dash = true;
            }
        }
    }
    while out.ends_with('-') {
        out.pop();
    }
    out.truncate(100);
    out
}

fn is_ascii_slug(value: &str) -> bool {
    !value.is_empty()
        && value.len() <= 100
        && value
            .bytes()
            .all(|byte| byte.is_ascii_alphanumeric() || byte == b'-' || byte == b'_')
}

fn validate_party_code(value: &str) -> Result<(), RuntimeError> {
    if !is_ascii_slug(value) {
        return Err(RuntimeError::Validation(
            "party code may contain only letters, numbers, underscores, and hyphens".into(),
        ));
    }
    Ok(())
}

fn payload_party_name(payload: &Value, keys: &[&str]) -> Option<String> {
    keys.iter().find_map(|key| {
        payload
            .get(*key)
            .and_then(Value::as_object)
            .and_then(|party| party.get("name"))
            .and_then(Value::as_str)
            .map(str::trim)
            .filter(|name| !name.is_empty())
            .map(str::to_owned)
    })
}

fn dt(row: &sqlx::postgres::PgRow, key: &str) -> Result<String, sqlx::Error> {
    Ok(row.try_get::<DateTime<Utc>, _>(key)?.to_rfc3339())
}

fn dt_opt(row: &sqlx::postgres::PgRow, key: &str) -> Result<Option<String>, sqlx::Error> {
    Ok(row
        .try_get::<Option<DateTime<Utc>>, _>(key)?
        .map(|value| value.to_rfc3339()))
}

fn normalize_party_roles(
    kind: &str,
    accounting_customer: Option<bool>,
    accounting_supplier: Option<bool>,
    current: Option<(bool, bool)>,
) -> Result<(bool, bool), RuntimeError> {
    let inferred = current.unwrap_or_else(|| {
        if kind == "buyer" {
            (true, false)
        } else {
            // Legacy callers that predate the accounting role fields are
            // interpreted conservatively: seller/directory records are suppliers.
            (false, true)
        }
    });
    let roles = match (accounting_customer, accounting_supplier) {
        (Some(customer), Some(supplier)) => (customer, supplier),
        (Some(customer), None) => (customer, !customer),
        (None, Some(supplier)) => (!supplier, supplier),
        (None, None) => inferred,
    };
    if roles.0 == roles.1 {
        return Err(RuntimeError::Validation(
            "Select exactly one party type: Customer or Supplier.".into(),
        ));
    }
    Ok(roles)
}

fn decimal_number(value: Decimal) -> Value {
    let normalized = value.normalize();
    if normalized.fract().is_zero() {
        json!(normalized.trunc().to_string().parse::<i64>().unwrap_or(0))
    } else {
        match normalized.to_string().parse::<f64>() {
            Ok(value) => json!(value),
            Err(_) => json!(normalized.to_string()),
        }
    }
}

fn default_sequence_prefix(code: &str) -> String {
    match code {
        "vat_invoice" => "INV".into(),
        "credit_note" => "CN".into(),
        "debit_note" => "DN".into(),
        "quotation" => "QUO".into(),
        "proforma_invoice" => "PI".into(),
        "purchase_order" => "PO".into(),
        "delivery_note" => "DLV".into(),
        "payment_voucher" => "PV".into(),
        "receipt_voucher" => "RV".into(),
        "service_agreement" => "SA".into(),
        _ => {
            let parts: Vec<&str> = code.split(|c| c == '_' || c == '-').filter(|p| !p.is_empty()).collect();
            if parts.len() <= 1 {
                code.chars().take(3).collect::<String>().to_uppercase()
            } else {
                parts.iter().take(4).filter_map(|p| p.chars().next()).collect::<String>().to_uppercase()
            }
        }
    }
}

async fn business_year_tx(tx: &mut Transaction<'_, Postgres>, business_id: Uuid) -> Result<i32, RuntimeError> {
    let year = sqlx::query_scalar::<_, i32>(
        r#"
        SELECT EXTRACT(YEAR FROM timezone(COALESCE(NULLIF(timezone, ''), 'Asia/Riyadh'), NOW()))::int
        FROM documents_businessaccount
        WHERE id = $1
        "#,
    )
    .bind(business_id)
    .fetch_optional(&mut **tx)
    .await?
    .ok_or(RuntimeError::NotFound)?;
    Ok(year)
}

async fn bootstrap_sequences_tx(
    tx: &mut Transaction<'_, Postgres>,
    business_id: Uuid,
    definition_codes: Option<&[String]>,
) -> Result<Value, RuntimeError> {
    let year = business_year_tx(tx, business_id).await?;
    let definitions = sqlx::query(
        r#"
        SELECT id, code
        FROM documents_documentdefinition
        WHERE is_enabled = TRUE
          AND ($1::text[] IS NULL OR code = ANY($1::text[]))
        ORDER BY name
        "#,
    )
    .bind(definition_codes.map(|codes| codes.to_vec()))
    .fetch_all(&mut **tx)
    .await?;

    let mut created = 0_i64;
    let mut activated = 0_i64;
    let mut unchanged = 0_i64;
    let mut sequence_ids = Vec::new();

    for row in definitions {
        let definition_id: Uuid = row.try_get("id")?;
        let code: String = row.try_get("code")?;
        let existing = sqlx::query(
            r#"SELECT id, is_active FROM documents_documentsequence
               WHERE business_id = $1 AND definition_id = $2 FOR UPDATE"#,
        )
        .bind(business_id)
        .bind(definition_id)
        .fetch_optional(&mut **tx)
        .await?;

        if let Some(existing) = existing {
            let id: Uuid = existing.try_get("id")?;
            let active: bool = existing.try_get("is_active")?;
            if !active {
                sqlx::query("UPDATE documents_documentsequence SET is_active=TRUE, updated_at=NOW() WHERE id=$1")
                    .bind(id)
                    .execute(&mut **tx)
                    .await?;
                activated += 1;
            } else {
                unchanged += 1;
            }
            sequence_ids.push(id.to_string());
            continue;
        }

        let id = Uuid::new_v4();
        sqlx::query(
            r#"
            INSERT INTO documents_documentsequence
                (id, business_id, definition_id, prefix, suffix, separator, padding,
                 reset_yearly, current_year, last_number, is_active, metadata, created_at, updated_at)
            VALUES ($1,$2,$3,$4,'','-',4,TRUE,$5,0,TRUE,$6,NOW(),NOW())
            "#,
        )
        .bind(id)
        .bind(business_id)
        .bind(definition_id)
        .bind(default_sequence_prefix(&code))
        .bind(year)
        .bind(json!({"source":"auto_bootstrap"}))
        .execute(&mut **tx)
        .await?;
        created += 1;
        sequence_ids.push(id.to_string());
    }

    Ok(json!({
        "business_id": business_id,
        "created": created,
        "activated": activated,
        "unchanged": unchanged,
        "sequence_ids": sequence_ids,
    }))
}

fn business_json(row: &sqlx::postgres::PgRow) -> Result<Value, RuntimeError> {
    Ok(json!({
        "id": row.try_get::<Uuid,_>("id")?,
        "owner": row.try_get::<i64,_>("owner_id")?,
        "owner_username": row.try_get::<String,_>("owner_username")?,
        "name": row.try_get::<String,_>("name")?,
        "slug": row.try_get::<String,_>("slug")?,
        "legal_name": row.try_get::<String,_>("legal_name")?,
        "vat_number": row.try_get::<String,_>("vat_number")?,
        "commercial_registration_number": row.try_get::<String,_>("commercial_registration_number")?,
        "default_currency": row.try_get::<String,_>("default_currency")?,
        "timezone": row.try_get::<String,_>("timezone")?,
        "is_active": row.try_get::<bool,_>("is_active")?,
        "profile_revision": row.try_get::<i64,_>("profile_revision")?,
        "metadata": row.try_get::<Value,_>("metadata")?,
        "can_manage": row.try_get::<bool,_>("can_manage")?,
        "access_role": row.try_get::<String,_>("access_role")?,
        "created_at": dt(row,"created_at")?,
        "updated_at": dt(row,"updated_at")?,
    }))
}

async fn append_business_audit_tx(
    tx: &mut Transaction<'_, Postgres>,
    actor_id: i64,
    action: &str,
    business_id: Uuid,
    payload: Value,
    request_id: &str,
) -> Result<(), RuntimeError> {
    sqlx::query(
        r#"INSERT INTO audits_auditevent
           (id,created_at,updated_at,actor_id,action,target_type,target_id,payload,request_id,ip_address,user_agent)
           VALUES ($1,NOW(),NOW(),$2,$3,'BusinessAccount',$4,$5,$6,NULL,'')"#,
    )
    .bind(Uuid::new_v4())
    .bind(actor_id)
    .bind(action)
    .bind(business_id.to_string())
    .bind(payload)
    .bind(request_id.trim().chars().take(100).collect::<String>())
    .execute(&mut **tx)
    .await?;
    Ok(())
}

pub async fn list_businesses(pool: &PgPool, user_id: i64) -> Result<Vec<Value>, RuntimeError> {
    let rows = sqlx::query(
        r#"
        SELECT b.*, u.username AS owner_username,
               (b.owner_id = $1) AS can_manage,
               CASE WHEN b.owner_id = $1 THEN 'owner' ELSE 'member' END AS access_role
        FROM documents_businessaccount b
        JOIN accounts_user u ON u.id=b.owner_id
        WHERE b.owner_id=$1
           OR (
                b.is_active=TRUE
                AND EXISTS (
                    SELECT 1
                    FROM business_access_businessmembership membership
                    WHERE membership.business_id=b.id
                      AND membership.user_id=$1
                      AND membership.status='active'
                )
           )
        ORDER BY b.name, b.created_at, b.id
        "#,
    )
    .bind(user_id)
    .fetch_all(pool)
    .await?;
    rows.iter().map(business_json).collect()
}

pub async fn get_business(pool: &PgPool, user_id: i64, id: Uuid) -> Result<Value, RuntimeError> {
    let row = sqlx::query(
        r#"SELECT b.*, u.username AS owner_username,
                  (b.owner_id = $2) AS can_manage,
                  CASE WHEN b.owner_id = $2 THEN 'owner' ELSE 'member' END AS access_role
           FROM documents_businessaccount b
           JOIN accounts_user u ON u.id=b.owner_id
           WHERE b.id=$1
             AND (
                  b.owner_id=$2
                  OR (
                      b.is_active=TRUE
                      AND EXISTS (
                          SELECT 1 FROM business_access_businessmembership membership
                          WHERE membership.business_id=b.id
                            AND membership.user_id=$2
                            AND membership.status='active'
                      )
                  )
             )"#,
    )
    .bind(id)
    .bind(user_id)
    .fetch_optional(pool)
    .await?
    .ok_or(RuntimeError::NotFound)?;
    business_json(&row)
}

fn object_text(object: &Map<String, Value>, key: &str) -> Option<String> {
    object.get(key).and_then(Value::as_str).map(str::trim).filter(|v| !v.is_empty()).map(str::to_owned)
}

fn business_profile_json(row: &sqlx::postgres::PgRow) -> Result<Value, RuntimeError> {
    let metadata: Value = row.try_get("metadata")?;
    let metadata_object = metadata.as_object();
    let nested = metadata_object
        .and_then(|object| object.get("business_profile"))
        .and_then(Value::as_object);
    let nested_text = |key: &str| nested.and_then(|object| object_text(object, key));
    let country = nested_text("country")
        .or_else(|| metadata_object.and_then(|object| object_text(object, "country")))
        .unwrap_or_else(|| "Saudi Arabia".into());
    let legal_name: String = row.try_get("legal_name")?;
    let name: String = row.try_get("name")?;
    Ok(json!({
        "business_id": row.try_get::<Uuid,_>("id")?,
        "revision": row.try_get::<i64,_>("profile_revision")?,
        "can_manage": row.try_get::<bool,_>("can_manage")?,
        "profile": {
            "legalName": legal_name,
            "legalNameAr": metadata_object.and_then(|object| object_text(object, "legal_name_ar")).unwrap_or_default(),
            "registeredAddress": metadata_object.and_then(|object| object_text(object, "registered_address")).unwrap_or_default(),
            "displayName": name,
            "crNumber": row.try_get::<String,_>("commercial_registration_number")?,
            "vatNumber": row.try_get::<String,_>("vat_number")?,
            "businessEmail": nested_text("business_email").unwrap_or_default(),
            "phone": nested_text("phone").unwrap_or_default(),
            "website": nested_text("website").unwrap_or_default(),
            "country": country,
            "currency": row.try_get::<String,_>("default_currency")?,
            "timezone": row.try_get::<String,_>("timezone")?,
            "language": nested_text("language").unwrap_or_else(|| "English + Arabic".into()),
            "dateFormat": nested_text("date_format").unwrap_or_else(|| "DD MMM YYYY".into()),
            "fiscalYearStart": nested_text("fiscal_year_start").unwrap_or_else(|| "January".into()),
        },
        "updated_at": dt(row, "updated_at")?,
    }))
}

pub async fn get_business_profile(pool: &PgPool, user_id: i64, id: Uuid) -> Result<Value, RuntimeError> {
    let row = sqlx::query(
        r#"SELECT b.*, (b.owner_id=$2) AS can_manage
           FROM documents_businessaccount b
           WHERE b.id=$1
             AND (
                 b.owner_id=$2
                 OR (
                     b.is_active=TRUE AND EXISTS (
                         SELECT 1 FROM business_access_businessmembership membership
                         WHERE membership.business_id=b.id AND membership.user_id=$2 AND membership.status='active'
                     )
                 )
             )"#,
    )
    .bind(id)
    .bind(user_id)
    .fetch_optional(pool)
    .await?
    .ok_or(RuntimeError::NotFound)?;
    business_profile_json(&row)
}

fn validate_profile_email(email: &str) -> Result<(), RuntimeError> {
    if email.is_empty() {
        return Ok(());
    }
    let mut parts = email.split('@');
    let local = parts.next().unwrap_or_default();
    let domain = parts.next().unwrap_or_default();
    if local.is_empty() || domain.is_empty() || parts.next().is_some() || !domain.contains('.') {
        return Err(RuntimeError::Validation("business_email must be a valid email address".into()));
    }
    Ok(())
}

pub async fn update_business_profile(
    pool: &PgPool,
    user_id: i64,
    id: Uuid,
    payload: BusinessProfileWrite,
    request_id: &str,
) -> Result<Value, RuntimeError> {
    if payload.expected_revision < 1 {
        return Err(RuntimeError::Validation("expected_revision must be at least 1".into()));
    }
    let legal_name = payload.legal_name.trim().to_owned();
    let display_name = payload.display_name.trim().to_owned();
    if legal_name.is_empty() {
        return Err(RuntimeError::Validation("legal_name is required".into()));
    }
    if display_name.is_empty() {
        return Err(RuntimeError::Validation("display_name is required".into()));
    }
    let business_email = payload.business_email.trim().to_owned();
    validate_profile_email(&business_email)?;
    let country = payload.country.trim().to_owned();
    if country.is_empty() {
        return Err(RuntimeError::Validation("country is required".into()));
    }
    let vat_number = payload.vat_number.chars().filter(|ch| !ch.is_whitespace()).collect::<String>();
    if country.eq_ignore_ascii_case("Saudi Arabia") && !vat_number.is_empty()
        && (vat_number.len() != 15 || !vat_number.chars().all(|ch| ch.is_ascii_digit()))
    {
        return Err(RuntimeError::Validation("Saudi VAT numbers must contain exactly 15 digits".into()));
    }
    let currency = payload.default_currency.trim().to_ascii_uppercase();
    if currency.len() != 3 || !currency.chars().all(|ch| ch.is_ascii_alphabetic()) {
        return Err(RuntimeError::Validation("default_currency must be a 3-letter code".into()));
    }
    let timezone = payload.timezone.trim().to_owned();
    if timezone.is_empty() {
        return Err(RuntimeError::Validation("timezone is required".into()));
    }

    let mut tx = pool.begin().await?;
    let row = sqlx::query("SELECT metadata,profile_revision FROM documents_businessaccount WHERE id=$1 AND owner_id=$2 FOR UPDATE")
        .bind(id)
        .bind(user_id)
        .fetch_optional(&mut *tx)
        .await?
        .ok_or_else(|| RuntimeError::Forbidden("Only the business owner can update the business profile.".into()))?;
    let current_revision: i64 = row.try_get("profile_revision")?;
    if current_revision != payload.expected_revision {
        return Err(RuntimeError::Conflict(format!(
            "Business profile changed since it was loaded (expected revision {}, current revision {}). Reload and review the latest profile before saving.",
            payload.expected_revision, current_revision
        )));
    }
    let timezone_valid = sqlx::query_scalar::<_, bool>("SELECT EXISTS(SELECT 1 FROM pg_timezone_names WHERE name=$1)")
        .bind(&timezone)
        .fetch_one(&mut *tx)
        .await?;
    if !timezone_valid {
        return Err(RuntimeError::Validation("timezone must be a valid PostgreSQL timezone name".into()));
    }
    let mut metadata: Value = row.try_get("metadata")?;
    let object = metadata.as_object_mut().ok_or_else(|| RuntimeError::Validation("business metadata must be a JSON object".into()))?;
    for (key, value) in [("legal_name_ar", &payload.legal_name_ar), ("registered_address", &payload.registered_address)] {
        if let Some(value) = value {
            object.insert(key.into(), Value::String(value.trim().to_owned()));
        }
    }
    object.insert("country".into(), Value::String(country.clone()));
    let mut profile = Map::new();
    profile.insert("business_email".into(), Value::String(business_email));
    profile.insert("phone".into(), Value::String(payload.phone.trim().to_owned()));
    profile.insert("website".into(), Value::String(payload.website.trim().to_owned()));
    profile.insert("country".into(), Value::String(country));
    profile.insert("language".into(), Value::String(payload.language.trim().to_owned()));
    profile.insert("date_format".into(), Value::String(payload.date_format.trim().to_owned()));
    profile.insert("fiscal_year_start".into(), Value::String(payload.fiscal_year_start.trim().to_owned()));
    object.insert("business_profile".into(), Value::Object(profile));

    let next_revision = current_revision + 1;
    sqlx::query(
        r#"UPDATE documents_businessaccount
           SET name=$3,legal_name=$4,commercial_registration_number=$5,vat_number=$6,
               default_currency=$7,timezone=$8,metadata=$9,profile_revision=$10,updated_at=NOW()
           WHERE id=$1 AND owner_id=$2 AND profile_revision=$11"#,
    )
    .bind(id)
    .bind(user_id)
    .bind(display_name)
    .bind(legal_name)
    .bind(payload.commercial_registration_number.trim())
    .bind(vat_number)
    .bind(currency)
    .bind(timezone)
    .bind(metadata)
    .bind(next_revision)
    .bind(current_revision)
    .execute(&mut *tx)
    .await?;
    append_business_audit_tx(
        &mut tx,
        user_id,
        "business.profile.updated",
        id,
        json!({"previous_revision": current_revision, "revision": next_revision}),
        request_id,
    )
    .await?;
    tx.commit().await?;
    get_business_profile(pool, user_id, id).await
}


pub async fn create_business(pool: &PgPool, user_id: i64, payload: BusinessWrite, request_id: &str) -> Result<Value, RuntimeError> {
    let name = text(payload.name);
    if name.is_empty() {
        return Err(RuntimeError::Validation("name is required".into()));
    }
    let id = Uuid::new_v4();
    let supplied_slug = text(payload.slug);
    let slug = if supplied_slug.is_empty() {
        let generated = slugify(&name);
        if generated.is_empty() { format!("business-{}", &id.to_string()[..8]) } else { format!("{}-{}", generated, &id.to_string()[..8]) }
    } else {
        if !is_ascii_slug(&supplied_slug) {
            return Err(RuntimeError::Validation(
                "slug may contain only letters, numbers, underscores, and hyphens".into(),
            ));
        }
        supplied_slug
    };
    let currency = text(payload.default_currency).to_uppercase();
    let currency = if currency.is_empty() { "SAR".to_string() } else { currency };
    if currency.len() != 3 {
        return Err(RuntimeError::Validation("default_currency must be a 3-letter code".into()));
    }
    let timezone = {
        let v = text(payload.timezone);
        if v.is_empty() { "Asia/Riyadh".to_string() } else { v }
    };
    let is_active = payload.is_active.unwrap_or(true);
    let metadata = json_object(payload.metadata)?;

    let mut tx = pool.begin().await?;
    sqlx::query("SELECT pg_advisory_xact_lock($1)")
        .bind(user_id)
        .execute(&mut *tx)
        .await?;
    let timezone_valid = sqlx::query_scalar::<_, bool>(
        "SELECT EXISTS(SELECT 1 FROM pg_timezone_names WHERE name=$1)"
    ).bind(&timezone).fetch_one(&mut *tx).await?;
    if !timezone_valid {
        return Err(RuntimeError::Validation("timezone must be a valid PostgreSQL timezone name".into()));
    }
    let result = sqlx::query(
        r#"
        INSERT INTO documents_businessaccount
            (id, owner_id, name, slug, legal_name, vat_number, commercial_registration_number,
             default_currency, timezone, is_active, profile_revision, metadata, created_at, updated_at)
        VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,1,$11,NOW(),NOW())
        "#,
    )
    .bind(id)
    .bind(user_id)
    .bind(&name)
    .bind(slug)
    .bind(text(payload.legal_name))
    .bind(text(payload.vat_number))
    .bind(text(payload.commercial_registration_number))
    .bind(currency)
    .bind(timezone)
    .bind(is_active)
    .bind(metadata)
    .execute(&mut *tx)
    .await;
    if let Err(error) = result {
        if is_unique_violation(&error) {
            return Err(RuntimeError::Conflict("business slug already exists".into()));
        }
        return Err(error.into());
    }
    // New businesses share the account's original trial deadline and products.
    // Materialize normal assignments so Rust and Django use the same authority.
    if is_active {
        let trial = sqlx::query(
            r#"SELECT subscription.id, plan.business_limit
               FROM billing_billingaccountsubscription subscription
               JOIN billing_billingaccount account ON account.id=subscription.billing_account_id
               JOIN billing_billingoperatingplan plan ON plan.id=subscription.plan_id
               WHERE account.owner_id=$1 AND account.status='active'
                 AND subscription.status='trialing'
                 AND subscription.metadata->>'source'='signup_trial'
                 AND subscription.trial_end > NOW()
                 AND subscription.current_period_end > NOW()
               FOR UPDATE OF account, subscription"#,
        ).bind(user_id).fetch_optional(&mut *tx).await?;
        if let Some(trial) = trial {
            let subscription_id: Uuid = trial.try_get("id")?;
            let limit: Option<i32> = trial.try_get("business_limit")?;
            let used: i64 = sqlx::query_scalar(
                r#"SELECT COUNT(DISTINCT assignment.business_id)
                   FROM billing_billingbusinessproductassignment assignment
                   JOIN billing_billingsubscriptionproduct product ON product.id=assignment.subscription_product_id
                   WHERE product.subscription_id=$1 AND assignment.status IN ('active','scheduled-removal')"#,
            ).bind(subscription_id).fetch_one(&mut *tx).await?;
            if limit.map(|limit| used >= i64::from(limit)).unwrap_or(false) {
                return Err(RuntimeError::Validation("Trial business capacity reached".into()));
            }
            let products: Vec<Uuid> = sqlx::query_scalar(
                "SELECT id FROM billing_billingsubscriptionproduct WHERE subscription_id=$1 AND status='active'"
            ).bind(subscription_id).fetch_all(&mut *tx).await?;
            for product_id in products {
                sqlx::query(
                    r#"INSERT INTO billing_billingbusinessproductassignment
                       (id, subscription_product_id, business_id, status, assigned_at, revision, metadata, created_at, updated_at)
                       VALUES ($1,$2,$3,'active',NOW(),1,'{}'::jsonb,NOW(),NOW())
                       ON CONFLICT (subscription_product_id,business_id) DO NOTHING"#,
                ).bind(Uuid::new_v4()).bind(product_id).bind(id).execute(&mut *tx).await?;
            }
        }
    }
    bootstrap_sequences_tx(&mut tx, id, None).await?;
    append_business_audit_tx(&mut tx, user_id, "business.created", id, json!({"name": name, "is_active": is_active}), request_id).await?;
    tx.commit().await?;
    get_business(pool, user_id, id).await
}

pub async fn update_business(pool: &PgPool, user_id: i64, id: Uuid, payload: BusinessWrite, request_id: &str) -> Result<Value, RuntimeError> {
    let profile_changed = payload.name.is_some()
        || payload.legal_name.is_some()
        || payload.vat_number.is_some()
        || payload.commercial_registration_number.is_some()
        || payload.default_currency.is_some()
        || payload.timezone.is_some()
        || payload.metadata.is_some();
    let mut tx = pool.begin().await?;
    sqlx::query("SELECT pg_advisory_xact_lock($1)")
        .bind(user_id)
        .execute(&mut *tx)
        .await?;
    let current = sqlx::query("SELECT * FROM documents_businessaccount WHERE id=$1 AND owner_id=$2 FOR UPDATE")
        .bind(id).bind(user_id).fetch_optional(&mut *tx).await?.ok_or(RuntimeError::NotFound)?;
    let name = payload.name.map(|v| v.trim().to_owned()).unwrap_or(current.try_get("name")?);
    if name.is_empty() { return Err(RuntimeError::Validation("name is required".into())); }
    let slug = match payload.slug {
        Some(v) => {
            let value = v.trim().to_owned();
            if !is_ascii_slug(&value) {
                return Err(RuntimeError::Validation(
                    "slug may contain only letters, numbers, underscores, and hyphens".into(),
                ));
            }
            value
        },
        None => current.try_get("slug")?,
    };
    let currency = payload.default_currency.map(|v| v.trim().to_uppercase()).unwrap_or(current.try_get("default_currency")?);
    if currency.len()!=3 { return Err(RuntimeError::Validation("default_currency must be a 3-letter code".into())); }
    let timezone = payload.timezone.map(|v| { let t=v.trim().to_owned(); if t.is_empty(){"Asia/Riyadh".into()}else{t} }).unwrap_or(current.try_get("timezone")?);
    let timezone_valid = sqlx::query_scalar::<_, bool>("SELECT EXISTS(SELECT 1 FROM pg_timezone_names WHERE name=$1)")
        .bind(&timezone).fetch_one(&mut *tx).await?;
    if !timezone_valid { return Err(RuntimeError::Validation("timezone must be a valid PostgreSQL timezone name".into())); }
    let was_active: bool = current.try_get("is_active")?;
    let is_active = payload.is_active.unwrap_or(was_active);
    let metadata = match payload.metadata { Some(v)=>json_object(Some(v))?, None=>current.try_get("metadata")? };
    let result=sqlx::query(
        r#"UPDATE documents_businessaccount SET name=$3,slug=$4,legal_name=$5,vat_number=$6,
           commercial_registration_number=$7,default_currency=$8,timezone=$9,is_active=$10,metadata=$11,
           profile_revision=profile_revision + CASE WHEN $12 THEN 1 ELSE 0 END,updated_at=NOW()
           WHERE id=$1 AND owner_id=$2"#)
        .bind(id).bind(user_id).bind(&name).bind(slug)
        .bind(payload.legal_name.map(|v|v.trim().to_owned()).unwrap_or(current.try_get("legal_name")?))
        .bind(payload.vat_number.map(|v|v.trim().to_owned()).unwrap_or(current.try_get("vat_number")?))
        .bind(payload.commercial_registration_number.map(|v|v.trim().to_owned()).unwrap_or(current.try_get("commercial_registration_number")?))
        .bind(currency).bind(timezone).bind(is_active).bind(metadata).bind(profile_changed).execute(&mut *tx).await;
    if let Err(error)=result { if is_unique_violation(&error){return Err(RuntimeError::Conflict("business slug already exists".into()));} return Err(error.into()); }
    if is_active { bootstrap_sequences_tx(&mut tx,id,None).await?; }
    let action = match (was_active, is_active) {
        (false, true) => "business.activated",
        (true, false) => "business.deactivated",
        _ => "business.updated",
    };
    append_business_audit_tx(&mut tx, user_id, action, id, json!({"name": name, "is_active": is_active}), request_id).await?;
    tx.commit().await?;
    get_business(pool,user_id,id).await
}

pub async fn delete_business(pool:&PgPool,user_id:i64,id:Uuid,request_id:&str)->Result<(),RuntimeError>{
    let mut tx=pool.begin().await?;
    let business=sqlx::query("SELECT name FROM documents_businessaccount WHERE id=$1 AND owner_id=$2 FOR UPDATE")
        .bind(id).bind(user_id).fetch_optional(&mut *tx).await?.ok_or(RuntimeError::NotFound)?;
    let name:String=business.try_get("name")?;
    let result=sqlx::query("DELETE FROM documents_businessaccount WHERE id=$1 AND owner_id=$2").bind(id).bind(user_id).execute(&mut *tx).await;
    match result {
        Ok(done) if done.rows_affected()==1=>{
            append_business_audit_tx(&mut tx,user_id,"business.deleted",id,json!({"name":name}),request_id).await?;
            tx.commit().await?;
            Ok(())
        },
        Ok(_)=>Err(RuntimeError::NotFound),
        Err(error) if is_fk_violation(&error)=>Err(RuntimeError::Conflict("This business cannot be deleted because it has protected documents or audit history. Deactivate it instead, or delete its draft-only records first.".into())),
        Err(error)=>Err(error.into()),
    }
}

fn party_json(row:&sqlx::postgres::PgRow)->Result<Value,RuntimeError>{
    Ok(json!({
        "id":row.try_get::<Uuid,_>("id")?,
        "business":row.try_get::<Option<Uuid>,_>("business_id")?,
        "business_name":row.try_get::<Option<String>,_>("business_name")?,
        "created_by":row.try_get::<Option<i64>,_>("created_by_id")?,
        "created_by_username":row.try_get::<Option<String>,_>("created_by_username")?,
        "updated_by":row.try_get::<Option<i64>,_>("updated_by_id")?,
        "updated_by_username":row.try_get::<Option<String>,_>("updated_by_username")?,
        "archived_by":row.try_get::<Option<i64>,_>("archived_by_id")?,
        "archived_by_username":row.try_get::<Option<String>,_>("archived_by_username")?,
        "kind":row.try_get::<String,_>("kind")?,
        "code":row.try_get::<String,_>("code")?,
        "name":row.try_get::<String,_>("name")?,
        "name_ar":row.try_get::<String,_>("name_ar")?,
        "legal_name":row.try_get::<String,_>("legal_name")?,
        "legal_name_ar":row.try_get::<String,_>("legal_name_ar")?,
        "vat_number":row.try_get::<String,_>("vat_number")?,
        "commercial_registration_number":row.try_get::<String,_>("commercial_registration_number")?,
        "email":row.try_get::<String,_>("email")?,
        "phone":row.try_get::<String,_>("phone")?,
        "address":row.try_get::<String,_>("address")?,
        "city":row.try_get::<String,_>("city")?,
        "country":row.try_get::<String,_>("country")?,
        "postal_code":row.try_get::<String,_>("postal_code")?,
        "bank_name":row.try_get::<String,_>("bank_name")?,
        "account_number":row.try_get::<String,_>("account_number")?,
        "iban":row.try_get::<String,_>("iban")?,
        "accounting_customer":row.try_get::<bool,_>("accounting_customer")?,
        "accounting_supplier":row.try_get::<bool,_>("accounting_supplier")?,
        "is_active":row.try_get::<bool,_>("is_active")?,
        "is_default":row.try_get::<bool,_>("is_default")?,
        "revision":row.try_get::<i64,_>("revision")?,
        "archived_at":dt_opt(row,"archived_at")?,
        "metadata":row.try_get::<Value,_>("metadata")?,
        "document_count":row.try_get::<i64,_>("document_count").unwrap_or(0),
        "created_at":dt(row,"created_at")?,
        "updated_at":dt(row,"updated_at")?,
    }))
}

pub async fn list_parties(pool:&PgPool,business_id:Uuid,filter:PartyFilter)->Result<Vec<Value>,RuntimeError>{
    let kind=filter.kind.map(|v|v.trim().to_lowercase()).filter(|v|!v.is_empty());
    if let Some(ref k)=kind {
        if !matches!(k.as_str(),"seller"|"buyer"|"directory") {
            return Err(RuntimeError::Validation("kind must be seller, buyer, or directory".into()));
        }
    }
    let search=filter.search.map(|v|v.trim().to_owned()).filter(|v|!v.is_empty());
    let ordering=match filter.ordering.as_deref().unwrap_or("name") {
        "name"=>"p.name ASC",
        "-name"=>"p.name DESC",
        "created_at"=>"p.created_at ASC",
        "-created_at"=>"p.created_at DESC",
        "updated_at"=>"p.updated_at ASC",
        "-updated_at"=>"p.updated_at DESC",
        _=>"p.name ASC"
    };
    let sql=format!(r#"SELECT p.*,b.name AS business_name,
        creator.username AS created_by_username,
        updater.username AS updated_by_username,
        archiver.username AS archived_by_username,
        COALESCE((SELECT COUNT(*) FROM documents_document d WHERE d.business_id=p.business_id AND (d.seller_party_id=p.id OR d.buyer_party_id=p.id)),0)::bigint AS document_count
        FROM parties_businessparty p
        LEFT JOIN documents_businessaccount b ON b.id=p.business_id
        LEFT JOIN accounts_user creator ON creator.id=p.created_by_id
        LEFT JOIN accounts_user updater ON updater.id=p.updated_by_id
        LEFT JOIN accounts_user archiver ON archiver.id=p.archived_by_id
        WHERE p.business_id=$1 AND ($2::text IS NULL OR p.kind=$2) AND ($3::bool IS NULL OR p.is_active=$3)
          AND ($4::bool IS NULL OR p.is_default=$4)
          AND ($5::text IS NULL OR (COALESCE(p.name,'') || ' ' || COALESCE(p.name_ar,'') || ' ' || COALESCE(p.code,'') || ' ' || COALESCE(p.vat_number,'') || ' ' || COALESCE(p.email,'')) ILIKE '%%'||$5||'%%')
        ORDER BY {ordering}"#);
    let rows=sqlx::query(&sql)
        .bind(business_id)
        .bind(kind)
        .bind(filter.is_active)
        .bind(filter.is_default)
        .bind(search)
        .fetch_all(pool)
        .await?;
    rows.iter().map(party_json).collect()
}

pub async fn get_party(pool:&PgPool,business_id:Uuid,id:Uuid)->Result<Value,RuntimeError>{
    let row=sqlx::query(r#"SELECT p.*,b.name AS business_name,
        creator.username AS created_by_username,
        updater.username AS updated_by_username,
        archiver.username AS archived_by_username,
        COALESCE((SELECT COUNT(*) FROM documents_document d WHERE d.business_id=p.business_id AND (d.seller_party_id=p.id OR d.buyer_party_id=p.id)),0)::bigint AS document_count
        FROM parties_businessparty p
        LEFT JOIN documents_businessaccount b ON b.id=p.business_id
        LEFT JOIN accounts_user creator ON creator.id=p.created_by_id
        LEFT JOIN accounts_user updater ON updater.id=p.updated_by_id
        LEFT JOIN accounts_user archiver ON archiver.id=p.archived_by_id
        WHERE p.id=$1 AND p.business_id=$2"#)
        .bind(id)
        .bind(business_id)
        .fetch_optional(pool)
        .await?
        .ok_or(RuntimeError::NotFound)?;
    party_json(&row)
}

async fn ensure_party_default_available(pool:&PgPool,business_id:Uuid,id:Option<Uuid>,kind:&str,is_default:bool)->Result<(),RuntimeError>{
    if !is_default{return Ok(());}
    let exists=sqlx::query_scalar::<_,bool>(
        r#"SELECT EXISTS(SELECT 1 FROM parties_businessparty
           WHERE business_id=$1 AND kind=$2 AND is_default=TRUE
             AND ($3::uuid IS NULL OR id<>$3))"#
    )
    .bind(business_id)
    .bind(kind)
    .bind(id)
    .fetch_one(pool)
    .await?;
    if exists {
        Err(RuntimeError::Conflict(format!("A default party already exists for kind '{kind}' in this business.")))
    } else {
        Ok(())
    }
}

pub async fn create_party(pool:&PgPool,business_id:Uuid,user_id:i64,p:PartyWrite)->Result<Value,RuntimeError>{
    let kind=text(p.kind).to_lowercase();
    if !matches!(kind.as_str(),"seller"|"buyer"|"directory") {
        return Err(RuntimeError::Validation("kind must be seller, buyer, or directory".into()));
    }
    let (accounting_customer,accounting_supplier)=normalize_party_roles(
        &kind,
        p.accounting_customer,
        p.accounting_supplier,
        None,
    )?;
    let code=text(p.code);
    if code.is_empty(){return Err(RuntimeError::Validation("code is required".into()));}
    validate_party_code(&code)?;
    let duplicate = sqlx::query_scalar::<_, bool>(
        "SELECT EXISTS(SELECT 1 FROM parties_businessparty WHERE business_id=$1 AND lower(code)=lower($2))"
    ).bind(business_id).bind(&code).fetch_one(pool).await?;
    if duplicate {
        return Err(RuntimeError::Conflict("A party with this code already exists in this business.".into()));
    }
    let name=text(p.name);
    if name.is_empty(){return Err(RuntimeError::Validation("name is required".into()));}
    let is_default=p.is_default.unwrap_or(false);
    ensure_party_default_available(pool,business_id,None,&kind,is_default).await?;
    let is_active=p.is_active.unwrap_or(true);
    let id=Uuid::new_v4();
    let metadata=json_object(p.metadata)?;
    let result=sqlx::query(r#"
        INSERT INTO parties_businessparty(
            id,business_id,created_by_id,updated_by_id,kind,code,name,name_ar,
            legal_name,legal_name_ar,vat_number,commercial_registration_number,
            email,phone,address,city,country,postal_code,bank_name,account_number,iban,
            accounting_customer,accounting_supplier,is_active,is_default,revision,
            archived_at,archived_by_id,metadata,created_at,updated_at
        )
        VALUES(
            $1,$2,$3,$3,$4,$5,$6,$7,$8,$9,$10,$11,$12,$13,$14,$15,$16,$17,$18,$19,$20,
            $21,$22,$23,$24,1,CASE WHEN $23 THEN NULL ELSE NOW() END,
            CASE WHEN $23 THEN NULL ELSE $3 END,$25,NOW(),NOW()
        )
    "#)
        .bind(id)
        .bind(business_id)
        .bind(user_id)
        .bind(kind)
        .bind(code)
        .bind(name)
        .bind(text(p.name_ar))
        .bind(text(p.legal_name))
        .bind(text(p.legal_name_ar))
        .bind(text(p.vat_number))
        .bind(text(p.commercial_registration_number))
        .bind(text(p.email))
        .bind(text(p.phone))
        .bind(text(p.address))
        .bind(text(p.city))
        .bind({let x=text(p.country);if x.is_empty(){"Saudi Arabia".into()}else{x}})
        .bind(text(p.postal_code))
        .bind(text(p.bank_name))
        .bind(text(p.account_number))
        .bind(text(p.iban))
        .bind(accounting_customer)
        .bind(accounting_supplier)
        .bind(is_active)
        .bind(is_default)
        .bind(metadata)
        .execute(pool)
        .await;
    if let Err(e)=result {
        if is_unique_violation(&e) {
            return Err(RuntimeError::Conflict("party code/default/reference conflicts with an existing party".into()));
        }
        return Err(e.into());
    }
    get_party(pool,business_id,id).await
}

pub async fn update_party(pool:&PgPool,business_id:Uuid,user_id:i64,id:Uuid,p:PartyWrite)->Result<Value,RuntimeError>{
    let current=sqlx::query("SELECT * FROM parties_businessparty WHERE id=$1 AND business_id=$2")
        .bind(id)
        .bind(business_id)
        .fetch_optional(pool)
        .await?
        .ok_or(RuntimeError::NotFound)?;
    let kind=p.kind.map(|v|v.trim().to_lowercase()).unwrap_or(current.try_get("kind")?);
    if !matches!(kind.as_str(),"seller"|"buyer"|"directory") {
        return Err(RuntimeError::Validation("kind must be seller, buyer, or directory".into()));
    }
    let current_roles=(
        current.try_get::<bool,_>("accounting_customer")?,
        current.try_get::<bool,_>("accounting_supplier")?,
    );
    let (accounting_customer,accounting_supplier)=normalize_party_roles(
        &kind,
        p.accounting_customer,
        p.accounting_supplier,
        Some(current_roles),
    )?;
    let code=p.code.map(|v|v.trim().to_owned()).unwrap_or(current.try_get("code")?);
    if code.is_empty(){return Err(RuntimeError::Validation("code is required".into()));}
    validate_party_code(&code)?;
    let duplicate = sqlx::query_scalar::<_, bool>(
        "SELECT EXISTS(SELECT 1 FROM parties_businessparty WHERE business_id=$1 AND id<>$2 AND lower(code)=lower($3))"
    ).bind(business_id).bind(id).bind(&code).fetch_one(pool).await?;
    if duplicate {
        return Err(RuntimeError::Conflict("A party with this code already exists in this business.".into()));
    }
    let name=p.name.map(|v|v.trim().to_owned()).unwrap_or(current.try_get("name")?);
    if name.is_empty(){return Err(RuntimeError::Validation("name is required".into()));}
    let is_default=p.is_default.unwrap_or(current.try_get("is_default")?);
    ensure_party_default_available(pool,business_id,Some(id),&kind,is_default).await?;
    let is_active=p.is_active.unwrap_or(current.try_get("is_active")?);
    macro_rules! old_text {
        ($field:expr,$key:expr)=>{$field.map(|v|v.trim().to_owned()).unwrap_or(current.try_get($key)?)};
    }
    let metadata=match p.metadata{
        Some(v)=>json_object(Some(v))?,
        None=>current.try_get("metadata")?,
    };
    let result=sqlx::query(r#"
        UPDATE parties_businessparty
        SET kind=$3,code=$4,name=$5,name_ar=$6,legal_name=$7,legal_name_ar=$8,
            vat_number=$9,commercial_registration_number=$10,email=$11,phone=$12,
            address=$13,city=$14,country=$15,postal_code=$16,bank_name=$17,
            account_number=$18,iban=$19,accounting_customer=$20,accounting_supplier=$21,
            is_active=$22,is_default=$23,metadata=$24,updated_by_id=$25,
            archived_at=CASE WHEN $22 THEN NULL WHEN is_active THEN NOW() ELSE archived_at END,
            archived_by_id=CASE WHEN $22 THEN NULL WHEN is_active THEN $25 ELSE archived_by_id END,
            revision=revision+1,updated_at=NOW()
        WHERE id=$1 AND business_id=$2
    "#)
        .bind(id)
        .bind(business_id)
        .bind(kind)
        .bind(code)
        .bind(name)
        .bind(old_text!(p.name_ar,"name_ar"))
        .bind(old_text!(p.legal_name,"legal_name"))
        .bind(old_text!(p.legal_name_ar,"legal_name_ar"))
        .bind(old_text!(p.vat_number,"vat_number"))
        .bind(old_text!(p.commercial_registration_number,"commercial_registration_number"))
        .bind(old_text!(p.email,"email"))
        .bind(old_text!(p.phone,"phone"))
        .bind(old_text!(p.address,"address"))
        .bind(old_text!(p.city,"city"))
        .bind(old_text!(p.country,"country"))
        .bind(old_text!(p.postal_code,"postal_code"))
        .bind(old_text!(p.bank_name,"bank_name"))
        .bind(old_text!(p.account_number,"account_number"))
        .bind(old_text!(p.iban,"iban"))
        .bind(accounting_customer)
        .bind(accounting_supplier)
        .bind(is_active)
        .bind(is_default)
        .bind(metadata)
        .bind(user_id)
        .execute(pool)
        .await;
    if let Err(e)=result {
        if is_unique_violation(&e) {
            return Err(RuntimeError::Conflict("party code/default/reference conflicts with an existing party".into()));
        }
        return Err(e.into());
    }
    get_party(pool,business_id,id).await
}

pub async fn delete_party(pool:&PgPool,business_id:Uuid,id:Uuid)->Result<(),RuntimeError>{
    let result=sqlx::query("DELETE FROM parties_businessparty WHERE id=$1 AND business_id=$2").bind(id).bind(business_id).execute(pool).await;
    match result{
        Ok(r) if r.rows_affected()==1=>Ok(()),
        Ok(_)=>Err(RuntimeError::NotFound),
        Err(e) if is_fk_violation(&e)=>Err(RuntimeError::Conflict("party is referenced by protected documents and cannot be deleted".into())),
        Err(e)=>Err(e.into())
    }
}

fn strip_phase2(mut capabilities:Value)->Value{
    if let Value::Object(ref mut m)=capabilities{
        m.remove("phase2_profiles");m.remove("phase2_isolated");
        if let Some(Value::Object(exp))=m.get_mut("frontend_experiences") { exp.retain(|k,_|!k.to_lowercase().starts_with("phase2")); }
    }capabilities
}

pub async fn list_definitions(pool:&PgPool, phase2_enabled:bool, phase2_requested:bool, has_general:bool, has_zatca:bool)->Result<Vec<Value>,RuntimeError>{
    if (phase2_requested && (!phase2_enabled||!has_zatca)) || (!phase2_requested && !has_general){return Ok(vec![]);}
    let rows=sqlx::query(r#"SELECT id,code,name,description,module_path,schema_version,category,is_enabled,capabilities FROM documents_documentdefinition WHERE is_enabled=TRUE AND code = ANY($1::text[]) ORDER BY name"#)
        .bind(PHASE2_CODES.iter().map(|v| (*v).to_string()).collect::<Vec<_>>()).fetch_all(pool).await?;
    rows.iter().map(|r|definition_json(r,phase2_enabled)).collect()
}

pub async fn get_definition(pool:&PgPool,code:&str,phase2_enabled:bool,phase2_requested:bool,has_general:bool,has_zatca:bool)->Result<Value,RuntimeError>{
    if (phase2_requested && (!phase2_enabled||!has_zatca)) || (!phase2_requested&&!has_general){return Err(RuntimeError::NotFound);}
    if !PHASE2_CODES.contains(&code){return Err(RuntimeError::NotFound);}
    let row=sqlx::query("SELECT id,code,name,description,module_path,schema_version,category,is_enabled,capabilities FROM documents_documentdefinition WHERE is_enabled=TRUE AND code=$1").bind(code).fetch_optional(pool).await?.ok_or(RuntimeError::NotFound)?;
    definition_json(&row,phase2_enabled)
}

fn definition_json(row:&sqlx::postgres::PgRow,phase2_enabled:bool)->Result<Value,RuntimeError>{
    let code:String=row.try_get("code")?; let mut description:String=row.try_get("description")?;let capabilities:Value=row.try_get("capabilities")?;let capabilities=if phase2_enabled{capabilities}else{strip_phase2(capabilities)};
    if !phase2_enabled && description.to_lowercase().contains("phase 2") && code=="vat_invoice"{description="Create Saudi VAT invoices with bilingual PDF output, VAT totals, and ZATCA-ready QR data.".into();}
    let supported_formats=capabilities.get("allowed_output_formats").or_else(||capabilities.get("formats")).and_then(Value::as_array).cloned().unwrap_or_default();
    let p2=phase2_enabled&&PHASE2_CODES.contains(&code.as_str());
    Ok(json!({"id":row.try_get::<Uuid,_>("id")?,"code":code,"name":row.try_get::<String,_>("name")?,"description":description,"module_path":row.try_get::<String,_>("module_path")?,"schema_version":row.try_get::<String,_>("schema_version")?,"category":row.try_get::<String,_>("category")?,"is_enabled":row.try_get::<bool,_>("is_enabled")?,"capabilities":capabilities,"supported_formats":supported_formats,"ui_schema_url":format!("/api/v1/document-definitions/{code}/ui-schema/"),"phase2_supported":p2,"phase2_lanes":if p2{json!(["b2b","b2c"])}else{json!([])}}))
}


pub fn validate_assets() -> Result<(), RuntimeError> {
    let matrix: Value = serde_json::from_str(RELATIONSHIP_MATRIX)
        .map_err(|error| RuntimeError::Asset(format!("relationship matrix: {error}")))?;
    if !matrix.is_object() {
        return Err(RuntimeError::Asset("relationship matrix must be a JSON object".into()));
    }
    let workflows: Value = serde_json::from_str(WORKFLOW_GUIDES)
        .map_err(|error| RuntimeError::Asset(format!("workflow guides: {error}")))?;
    if !workflows.is_object() {
        return Err(RuntimeError::Asset("workflow guides must be a JSON object".into()));
    }
    for (name, raw) in [
        ("vat_invoice", UI_VAT_INVOICE),
        ("credit_note", UI_CREDIT_NOTE),
        ("debit_note", UI_DEBIT_NOTE),
        ("delivery_note", UI_DELIVERY_NOTE),
        ("payment_voucher", UI_PAYMENT_VOUCHER),
        ("proforma_invoice", UI_PROFORMA_INVOICE),
        ("purchase_order", UI_PURCHASE_ORDER),
        ("quotation", UI_QUOTATION),
        ("receipt_voucher", UI_RECEIPT_VOUCHER),
        ("service_agreement", UI_SERVICE_AGREEMENT),
        ("universal_document", UI_UNIVERSAL_DOCUMENT),
    ] {
        let parsed: Value = serde_json::from_str(raw)
            .map_err(|error| RuntimeError::Asset(format!("{name} UI schema: {error}")))?;
        if !parsed.is_object() {
            return Err(RuntimeError::Asset(format!("{name} UI schema must be a JSON object")));
        }
    }
    Ok(())
}

pub async fn readiness(pool: &PgPool) -> Result<(), RuntimeError> {
    validate_assets()?;
    let ready = sqlx::query_scalar::<_, bool>(
        r#"
        SELECT
            to_regclass('documents_businessaccount') IS NOT NULL AND
            EXISTS (SELECT 1 FROM information_schema.columns WHERE table_name='documents_businessaccount' AND column_name='profile_revision') AND
            to_regclass('parties_businessparty') IS NOT NULL AND
            to_regclass('documents_documentdefinition') IS NOT NULL AND
            to_regclass('documents_documentsequence') IS NOT NULL AND
            to_regclass('billing_billingaccount') IS NOT NULL AND
            to_regclass('billing_billingaccountsubscription') IS NOT NULL AND
            to_regclass('billing_billingsubscriptionproduct') IS NOT NULL AND
            to_regclass('billing_billingbusinessproductassignment') IS NOT NULL
        "#,
    )
    .fetch_one(pool)
    .await?;
    if !ready {
        return Err(RuntimeError::Asset(
            "business runtime database schema is incomplete; run Django migrations first".into(),
        ));
    }
    Ok(())
}

pub fn relation_matrix()->Result<Value,RuntimeError>{serde_json::from_str(RELATIONSHIP_MATRIX).map_err(|e|RuntimeError::Asset(e.to_string()))}
pub fn workflow_guide(code:&str)->Result<Value,RuntimeError>{if !PHASE2_CODES.contains(&code){return Err(RuntimeError::NotFound);} let all:Value=serde_json::from_str(WORKFLOW_GUIDES).map_err(|e|RuntimeError::Asset(e.to_string()))?;all.get(code).cloned().filter(|v|!v.is_null()).ok_or(RuntimeError::NotFound)}

pub fn ui_schema(code:&str,q:&UiSchemaQuery,phase2_enabled:bool)->Result<Value,RuntimeError>{
    if !PHASE2_CODES.contains(&code) { return Err(RuntimeError::NotFound); }
    let raw=match code{"vat_invoice"=>UI_VAT_INVOICE,"credit_note"=>UI_CREDIT_NOTE,"debit_note"=>UI_DEBIT_NOTE,"delivery_note"=>UI_DELIVERY_NOTE,"payment_voucher"=>UI_PAYMENT_VOUCHER,"proforma_invoice"=>UI_PROFORMA_INVOICE,"purchase_order"=>UI_PURCHASE_ORDER,"quotation"=>UI_QUOTATION,"receipt_voucher"=>UI_RECEIPT_VOUCHER,"service_agreement"=>UI_SERVICE_AGREEMENT,"universal_document"=>UI_UNIVERSAL_DOCUMENT,_=>return Err(RuntimeError::NotFound)};
    let variants:Value=serde_json::from_str(raw).map_err(|e|RuntimeError::Asset(e.to_string()))?;
    let key=if code=="vat_invoice"{
        let workspace=q.workspace.as_deref().unwrap_or("").to_lowercase();let lane=q.phase2_lane.as_deref().unwrap_or("").to_lowercase();let profile=q.invoice_profile.as_deref().unwrap_or("").to_lowercase();let exp=q.invoice_experience.as_deref().unwrap_or("").to_lowercase();
        let phase2_requested=workspace=="phase2"||matches!(lane.as_str(),"b2b"|"b2c")||exp.starts_with("phase2");
        if phase2_requested&&!phase2_enabled{return Err(RuntimeError::NotFound);}
        if lane=="b2c"||profile=="simplified"||exp=="phase2_b2c"{"phase2_b2c"}else if lane=="b2b"||profile=="standard"&&phase2_requested||exp=="phase2_b2b"{"phase2_b2b"}else if workspace=="phase2"{"phase2"}else{"phase1"}
    }else{"default"};
    let schema=variants.get(key).cloned().ok_or(RuntimeError::NotFound)?;
    Ok(json!({"mode":"ui_schema","document_code":code,"schema":schema}))
}

fn sequence_json(row:&sqlx::postgres::PgRow)->Result<Value,RuntimeError>{Ok(json!({"id":row.try_get::<Uuid,_>("id")?,"business":row.try_get::<Uuid,_>("business_id")?,"business_name":row.try_get::<String,_>("business_name")?,"definition":row.try_get::<Uuid,_>("definition_id")?,"definition_code":row.try_get::<String,_>("definition_code")?,"definition_name":row.try_get::<String,_>("definition_name")?,"prefix":row.try_get::<String,_>("prefix")?,"suffix":row.try_get::<String,_>("suffix")?,"separator":row.try_get::<String,_>("separator")?,"padding":row.try_get::<i16,_>("padding")?,"reset_yearly":row.try_get::<bool,_>("reset_yearly")?,"current_year":row.try_get::<Option<i32>,_>("current_year")?,"last_number":row.try_get::<i64,_>("last_number")?,"is_active":row.try_get::<bool,_>("is_active")?,"metadata":row.try_get::<Value,_>("metadata")?,"created_at":dt(row,"created_at")?,"updated_at":dt(row,"updated_at")?}))}

const SEQUENCE_SELECT:&str=r#"SELECT s.*,b.name AS business_name,d.code AS definition_code,d.name AS definition_name FROM documents_documentsequence s JOIN documents_businessaccount b ON b.id=s.business_id JOIN documents_documentdefinition d ON d.id=s.definition_id AND d.code IN ('vat_invoice', 'credit_note', 'debit_note')"#;
pub async fn list_sequences(pool:&PgPool,business_id:Uuid)->Result<Vec<Value>,RuntimeError>{let sql=format!("{SEQUENCE_SELECT} WHERE s.business_id=$1 ORDER BY d.name");let rows=sqlx::query(&sql).bind(business_id).fetch_all(pool).await?;rows.iter().map(sequence_json).collect()}
pub async fn get_sequence(pool:&PgPool,business_id:Uuid,id:Uuid)->Result<Value,RuntimeError>{let sql=format!("{SEQUENCE_SELECT} WHERE s.business_id=$1 AND s.id=$2");let row=sqlx::query(&sql).bind(business_id).bind(id).fetch_optional(pool).await?.ok_or(RuntimeError::NotFound)?;sequence_json(&row)}
pub async fn create_sequence(pool:&PgPool,business_id:Uuid,p:SequenceWrite)->Result<Value,RuntimeError>{let definition=p.definition.ok_or_else(||RuntimeError::Validation("definition is required".into()))?;if let Some(b)=p.business{if b!=business_id{return Err(RuntimeError::Validation("sequence business cannot differ from selected business".into()));}}let padding=p.padding.unwrap_or(4);if padding<1{return Err(RuntimeError::Validation("padding must be at least 1".into()));}let last=p.last_number.unwrap_or(0);if last<0{return Err(RuntimeError::Validation("last_number cannot be negative".into()));}if p.current_year.is_some_and(|year| year < 0){return Err(RuntimeError::Validation("current_year cannot be negative".into()));}let id=Uuid::new_v4();let mut tx=pool.begin().await?;let year=business_year_tx(&mut tx,business_id).await?;let result=sqlx::query(r#"INSERT INTO documents_documentsequence(id,business_id,definition_id,prefix,suffix,separator,padding,reset_yearly,current_year,last_number,is_active,metadata,created_at,updated_at) VALUES($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,$11,$12,NOW(),NOW())"#).bind(id).bind(business_id).bind(definition).bind(text(p.prefix)).bind(text(p.suffix)).bind(p.separator.unwrap_or_else(||"-".into())).bind(padding).bind(p.reset_yearly.unwrap_or(true)).bind(p.current_year.or(Some(year))).bind(last).bind(p.is_active.unwrap_or(true)).bind(json_object(p.metadata)?).execute(&mut *tx).await;if let Err(e)=result{if is_unique_violation(&e){return Err(RuntimeError::Conflict("a sequence already exists for this business and definition".into()));}return Err(e.into());}tx.commit().await?;get_sequence(pool,business_id,id).await}
pub async fn update_sequence(pool:&PgPool,business_id:Uuid,id:Uuid,p:SequenceWrite)->Result<Value,RuntimeError>{let current=sqlx::query("SELECT * FROM documents_documentsequence WHERE id=$1 AND business_id=$2").bind(id).bind(business_id).fetch_optional(pool).await?.ok_or(RuntimeError::NotFound)?;if let Some(b)=p.business{if b!=business_id{return Err(RuntimeError::Validation("sequence business cannot be changed".into()));}}if let Some(d)=p.definition{let existing:Uuid=current.try_get("definition_id")?;if d!=existing{return Err(RuntimeError::Validation("sequence definition cannot be changed after creation".into()));}}let padding=p.padding.unwrap_or(current.try_get("padding")?);if padding<1{return Err(RuntimeError::Validation("padding must be at least 1".into()));}let last=p.last_number.unwrap_or(current.try_get("last_number")?);if last<0{return Err(RuntimeError::Validation("last_number cannot be negative".into()));}if p.current_year.is_some_and(|year| year < 0){return Err(RuntimeError::Validation("current_year cannot be negative".into()));}let metadata=match p.metadata{Some(v)=>json_object(Some(v))?,None=>current.try_get("metadata")?};sqlx::query(r#"UPDATE documents_documentsequence SET prefix=$3,suffix=$4,separator=$5,padding=$6,reset_yearly=$7,current_year=$8,last_number=$9,is_active=$10,metadata=$11,updated_at=NOW() WHERE id=$1 AND business_id=$2"#).bind(id).bind(business_id).bind(p.prefix.map(|v|v.trim().to_owned()).unwrap_or(current.try_get("prefix")?)).bind(p.suffix.map(|v|v.trim().to_owned()).unwrap_or(current.try_get("suffix")?)).bind(p.separator.unwrap_or(current.try_get("separator")?)).bind(padding).bind(p.reset_yearly.unwrap_or(current.try_get("reset_yearly")?)).bind(p.current_year.or(current.try_get("current_year")?)).bind(last).bind(p.is_active.unwrap_or(current.try_get("is_active")?)).bind(metadata).execute(pool).await?;get_sequence(pool,business_id,id).await}
pub async fn delete_sequence(pool:&PgPool,business_id:Uuid,id:Uuid)->Result<(),RuntimeError>{let r=sqlx::query("DELETE FROM documents_documentsequence WHERE id=$1 AND business_id=$2").bind(id).bind(business_id).execute(pool).await?;if r.rows_affected()==1{Ok(())}else{Err(RuntimeError::NotFound)}}
pub async fn bootstrap_sequences(pool:&PgPool,business_id:Uuid,codes:Option<Vec<String>>)->Result<Value,RuntimeError>{let mut tx=pool.begin().await?;let result=bootstrap_sequences_tx(&mut tx,business_id,codes.as_deref()).await?;tx.commit().await?;Ok(result)}
pub async fn preview_next_number(pool:&PgPool,business_id:Uuid,id:Uuid)->Result<Value,RuntimeError>{let mut tx=pool.begin().await?;let row=sqlx::query(r#"SELECT s.*,d.code AS definition_code,EXTRACT(YEAR FROM timezone(COALESCE(NULLIF(b.timezone,''),'Asia/Riyadh'),NOW()))::int AS business_year FROM documents_documentsequence s JOIN documents_documentdefinition d ON d.id=s.definition_id JOIN documents_businessaccount b ON b.id=s.business_id WHERE s.id=$1 AND s.business_id=$2"#).bind(id).bind(business_id).fetch_optional(&mut *tx).await?.ok_or(RuntimeError::NotFound)?;let reset:bool=row.try_get("reset_yearly")?;let year:i32=row.try_get("business_year")?;let current:Option<i32>=row.try_get("current_year")?;let mut last:i64=row.try_get("last_number")?;let effective_year=if reset{if current!=Some(year){last=0;}Some(year)}else{current};let next=last+1;let padding:i16=row.try_get("padding")?;let mut parts=Vec::new();let prefix:String=row.try_get("prefix")?;if !prefix.is_empty(){parts.push(prefix);}if reset{if let Some(y)=effective_year{parts.push(y.to_string());}}parts.push(format!("{:0width$}",next,width=padding.max(1) as usize));let suffix:String=row.try_get("suffix")?;if !suffix.is_empty(){parts.push(suffix);}let sep:String=row.try_get("separator")?;let value=parts.join(&sep);tx.rollback().await?;Ok(json!({"sequence_id":id,"definition_code":row.try_get::<String,_>("definition_code")?,"preview_next_number":value}))}

pub async fn list_templates(pool:&PgPool,definition_code:Option<&str>)->Result<Vec<Value>,RuntimeError>{let rows=sqlx::query(r#"SELECT t.*,d.code AS definition_code,d.name AS definition_name FROM templates_template t JOIN documents_documentdefinition d ON d.id=t.definition_id WHERE ($1::text IS NULL OR d.code=$1) ORDER BY t.created_at DESC"#).bind(definition_code).fetch_all(pool).await?;rows.iter().map(|r|Ok(json!({"id":r.try_get::<Uuid,_>("id")?,"definition":r.try_get::<Uuid,_>("definition_id")?,"definition_code":r.try_get::<String,_>("definition_code")?,"definition_name":r.try_get::<String,_>("definition_name")?,"name":r.try_get::<String,_>("name")?,"locale":r.try_get::<String,_>("locale")?,"renderer":r.try_get::<String,_>("renderer")?,"description":r.try_get::<String,_>("description")?,"is_active":r.try_get::<bool,_>("is_active")?,"created_at":dt(r,"created_at")?,"updated_at":dt(r,"updated_at")?}))).collect()}
pub async fn get_template(pool:&PgPool,id:Uuid)->Result<Value,RuntimeError>{let row=sqlx::query(r#"SELECT t.*,d.code AS definition_code,d.name AS definition_name FROM templates_template t JOIN documents_documentdefinition d ON d.id=t.definition_id WHERE t.id=$1"#).bind(id).fetch_optional(pool).await?.ok_or(RuntimeError::NotFound)?;Ok(json!({"id":row.try_get::<Uuid,_>("id")?,"definition":row.try_get::<Uuid,_>("definition_id")?,"definition_code":row.try_get::<String,_>("definition_code")?,"definition_name":row.try_get::<String,_>("definition_name")?,"name":row.try_get::<String,_>("name")?,"locale":row.try_get::<String,_>("locale")?,"renderer":row.try_get::<String,_>("renderer")?,"description":row.try_get::<String,_>("description")?,"is_active":row.try_get::<bool,_>("is_active")?,"created_at":dt(&row,"created_at")?,"updated_at":dt(&row,"updated_at")?}))}
pub async fn list_template_versions(pool:&PgPool,template_id:Option<Uuid>,definition_code:Option<&str>)->Result<Vec<Value>,RuntimeError>{let rows=sqlx::query(r#"SELECT v.*,t.name AS template_name,d.code AS definition_code,u.username AS created_by_username FROM templates_templateversion v JOIN templates_template t ON t.id=v.template_id JOIN documents_documentdefinition d ON d.id=t.definition_id LEFT JOIN accounts_user u ON u.id=v.created_by_id WHERE ($1::uuid IS NULL OR v.template_id=$1) AND ($2::text IS NULL OR d.code=$2) ORDER BY v.created_at DESC"#).bind(template_id).bind(definition_code).fetch_all(pool).await?;rows.iter().map(template_version_json).collect()}
pub async fn get_template_version(pool:&PgPool,id:Uuid)->Result<Value,RuntimeError>{let row=sqlx::query(r#"SELECT v.*,t.name AS template_name,d.code AS definition_code,u.username AS created_by_username FROM templates_templateversion v JOIN templates_template t ON t.id=v.template_id JOIN documents_documentdefinition d ON d.id=t.definition_id LEFT JOIN accounts_user u ON u.id=v.created_by_id WHERE v.id=$1"#).bind(id).fetch_optional(pool).await?.ok_or(RuntimeError::NotFound)?;template_version_json(&row)}
fn template_version_json(r:&sqlx::postgres::PgRow)->Result<Value,RuntimeError>{let file:String=r.try_get("file")?;Ok(json!({"id":r.try_get::<Uuid,_>("id")?,"template":r.try_get::<Uuid,_>("template_id")?,"template_name":r.try_get::<String,_>("template_name")?,"definition_code":r.try_get::<String,_>("definition_code")?,"version":r.try_get::<i32,_>("version")?,"file":if file.is_empty(){Value::Null}else{json!(format!("/media/{file}"))},"checksum":r.try_get::<String,_>("checksum")?,"variables_manifest":r.try_get::<Value,_>("variables_manifest")?,"schema_version":r.try_get::<String,_>("schema_version")?,"changelog":r.try_get::<String,_>("changelog")?,"is_published":r.try_get::<bool,_>("is_published")?,"created_by":r.try_get::<Option<i64>,_>("created_by_id")?,"created_by_username":r.try_get::<Option<String>,_>("created_by_username")?,"created_at":dt(r,"created_at")?}))}

#[derive(Debug, Clone)]
struct PlanRow {id:Uuid,slug:String,family:String,name:String,badge:String,description:String,users:String,workspaces:String,documents:String,cta:String,highlighted:bool,general:bool,zatca:bool,unlimited:bool,max_users:Option<i32>,max_workspaces:Option<i32>}
async fn plan_rows(pool:&PgPool)->Result<Vec<PlanRow>,RuntimeError>{let rows=sqlx::query(r#"SELECT id,slug,family,name,badge,description,users_label,workspaces_label,documents_label,cta_label,highlighted,grants_general_documents,grants_zatca_compliance,unlimited_documents,max_users,max_workspaces FROM billing_billingplan WHERE is_active=TRUE AND COALESCE((metadata->>'testing_only')::boolean,FALSE)=FALSE ORDER BY family,display_order,name"#).fetch_all(pool).await?;rows.iter().map(|r|Ok(PlanRow{id:r.try_get("id")?,slug:r.try_get("slug")?,family:r.try_get("family")?,name:r.try_get("name")?,badge:r.try_get("badge")?,description:r.try_get("description")?,users:r.try_get("users_label")?,workspaces:r.try_get("workspaces_label")?,documents:r.try_get("documents_label")?,cta:r.try_get("cta_label")?,highlighted:r.try_get("highlighted")?,general:r.try_get("grants_general_documents")?,zatca:r.try_get("grants_zatca_compliance")?,unlimited:r.try_get("unlimited_documents")?,max_users:r.try_get::<Option<i32>,_>("max_users")?,max_workspaces:r.try_get::<Option<i32>,_>("max_workspaces")?})).collect()}
async fn serialize_plans(pool:&PgPool)->Result<(Vec<PlanRow>,HashMap<Uuid,Value>),RuntimeError>{let plans=plan_rows(pool).await?;let mut map=HashMap::new();for p in &plans{let prices=sqlx::query("SELECT interval,amount_sar,suffix,note FROM billing_billingplanprice WHERE plan_id=$1 AND is_active=TRUE ORDER BY display_order,interval").bind(p.id).fetch_all(pool).await?;let mut price_obj=Map::new();for r in prices{let interval:String=r.try_get("interval")?;price_obj.insert(interval.clone(),json!({"interval":interval,"amountSar":decimal_number(r.try_get::<Decimal,_>("amount_sar")?),"suffix":r.try_get::<String,_>("suffix")?,"note":r.try_get::<String,_>("note")?}));}let feature_rows=sqlx::query("SELECT text FROM billing_billingplanfeature WHERE plan_id=$1 AND is_active=TRUE ORDER BY display_order,text").bind(p.id).fetch_all(pool).await?;let features:Vec<String>=feature_rows.into_iter().map(|r|r.try_get("text")).collect::<Result<_,_>>()?;map.insert(p.id,json!({"id":p.slug.clone(),"family":p.family.clone(),"name":p.name.clone(),"badge":if p.badge.is_empty(){Value::Null}else{json!(p.badge.clone())},"description":p.description.clone(),"users":p.users.clone(),"workspaces":p.workspaces.clone(),"documentsLabel":p.documents.clone(),"price":Value::Object(price_obj),"features":features,"ctaLabel":p.cta.clone(),"highlighted":p.highlighted,"entitlements":{"generalDocuments":p.general,"zatcaCompliance":p.zatca,"unlimitedDocuments":p.unlimited,"maxUsers":p.max_users,"maxWorkspaces":p.max_workspaces}}));}Ok((plans,map))}

pub async fn billing_content(pool:&PgPool)->Result<Value,RuntimeError>{let page=sqlx::query("SELECT id,hero_badge,title,subtitle FROM billing_billingpagecontent WHERE is_active=TRUE ORDER BY site_key LIMIT 1").fetch_optional(pool).await?.ok_or(RuntimeError::NotFound)?;let page_id:Uuid=page.try_get("id")?;let (plan_rows,plans)=serialize_plans(pool).await?;let plan_values=plan_rows.iter().filter_map(|p|plans.get(&p.id).cloned()).collect::<Vec<_>>();async fn small(pool:&PgPool,sql:&str,page_id:Uuid)->Result<Vec<sqlx::postgres::PgRow>,sqlx::Error>{sqlx::query(sql).bind(page_id).fetch_all(pool).await}let intervals=small(pool,"SELECT key,label,detail FROM billing_billingintervaloption WHERE page_id=$1 AND is_active=TRUE ORDER BY display_order,key",page_id).await?.into_iter().map(|r|Ok(json!({"key":r.try_get::<String,_>("key")?,"label":r.try_get::<String,_>("label")?,"detail":r.try_get::<String,_>("detail")?}))).collect::<Result<Vec<_>,sqlx::Error>>()?;let cards=small(pool,"SELECT family,title,description FROM billing_billingmodecard WHERE page_id=$1 AND is_active=TRUE ORDER BY display_order,family",page_id).await?.into_iter().map(|r|Ok(json!({"family":r.try_get::<String,_>("family")?,"title":r.try_get::<String,_>("title")?,"description":r.try_get::<String,_>("description")?}))).collect::<Result<Vec<_>,sqlx::Error>>()?;let sections=small(pool,"SELECT family,title,subtitle FROM billing_billingsection WHERE page_id=$1 AND is_active=TRUE ORDER BY display_order,family",page_id).await?.into_iter().map(|r|Ok(json!({"family":r.try_get::<String,_>("family")?,"title":r.try_get::<String,_>("title")?,"subtitle":r.try_get::<String,_>("subtitle")?}))).collect::<Result<Vec<_>,sqlx::Error>>()?;let notes=small(pool,"SELECT family,title,description FROM billing_billingpolicynote WHERE page_id=$1 AND is_active=TRUE ORDER BY display_order,family",page_id).await?.into_iter().map(|r|Ok(json!({"family":r.try_get::<String,_>("family")?,"title":r.try_get::<String,_>("title")?,"description":r.try_get::<String,_>("description")?}))).collect::<Result<Vec<_>,sqlx::Error>>()?;Ok(json!({"heroBadge":page.try_get::<String,_>("hero_badge")?,"title":page.try_get::<String,_>("title")?,"subtitle":page.try_get::<String,_>("subtitle")?,"intervals":intervals,"modeCards":cards,"sections":sections,"plans":plan_values,"policyNotes":notes}))}

async fn assignment_billing_access(
    pool: &PgPool,
    user_id: i64,
    business_id: Option<Uuid>,
) -> Result<Option<Value>, RuntimeError> {
    let row = sqlx::query(
        r#"
        WITH target_owner AS (
            SELECT CASE
                WHEN $2::uuid IS NULL THEN $1::bigint
                ELSE (
                    SELECT owner_id
                    FROM documents_businessaccount
                    WHERE id = $2::uuid AND is_active = TRUE
                )
            END AS owner_id
        ),
        commercial AS (
            SELECT account.id AS account_id, account.owner_id
            FROM billing_billingaccount account
            JOIN target_owner ON target_owner.owner_id = account.owner_id
            WHERE account.status = 'active'
            LIMIT 1
        ),
        effective_subscription AS (
            SELECT subscription.*, plan.code AS plan_code, plan.name AS plan_name
            FROM billing_billingaccountsubscription subscription
            JOIN commercial ON commercial.account_id = subscription.billing_account_id
            JOIN billing_billingoperatingplan plan ON plan.id = subscription.plan_id
            WHERE CASE
                    WHEN subscription.status IN ('active', 'cancel-scheduled') THEN
                        (subscription.current_period_end IS NULL OR subscription.current_period_end > NOW())
                        AND (subscription.cancellation_effective_at IS NULL OR subscription.cancellation_effective_at > NOW())
                    WHEN subscription.status = 'trialing' THEN
                        (subscription.current_period_end IS NULL OR subscription.current_period_end > NOW())
                        AND (subscription.trial_end IS NULL OR subscription.trial_end > NOW())
                    WHEN subscription.status IN ('payment-pending', 'past-due', 'grace') THEN
                        COALESCE(subscription.grace_until, subscription.current_period_end) > NOW()
                    ELSE FALSE
                  END
            ORDER BY subscription.updated_at DESC, subscription.created_at DESC
            LIMIT 1
        ),
        effective_subscription_products AS (
            SELECT DISTINCT product.code
            FROM effective_subscription subscription
            JOIN billing_billingsubscriptionproduct subscription_product
              ON subscription_product.subscription_id = subscription.id
            JOIN billing_billingproduct product
              ON product.id = subscription_product.product_id
             AND product.is_active = TRUE
            WHERE subscription_product.status = 'active'
               OR (
                    subscription_product.status = 'scheduled-removal'
                    AND subscription_product.removal_effective_at > NOW()
                  )
        ),
        effective_products AS (
            SELECT DISTINCT product.code
            FROM effective_subscription subscription
            JOIN billing_billingsubscriptionproduct subscription_product
              ON subscription_product.subscription_id = subscription.id
            JOIN billing_billingproduct product
              ON product.id = subscription_product.product_id
             AND product.is_active = TRUE
            JOIN billing_billingbusinessproductassignment assignment
              ON assignment.subscription_product_id = subscription_product.id
            JOIN documents_businessaccount business
              ON business.id = assignment.business_id
             AND business.is_active = TRUE
            JOIN commercial ON commercial.owner_id = business.owner_id
            WHERE ($2::uuid IS NULL OR assignment.business_id = $2::uuid)
              AND (
                    subscription_product.status = 'active'
                    OR (
                        subscription_product.status = 'scheduled-removal'
                        AND subscription_product.removal_effective_at > NOW()
                    )
                  )
              AND (
                    assignment.status = 'active'
                    OR (
                        assignment.status = 'scheduled-removal'
                        AND assignment.removal_effective_at > NOW()
                    )
                  )
        )
        SELECT
            EXISTS(SELECT 1 FROM effective_products WHERE code = 'documents') AS has_general_access,
            EXISTS(SELECT 1 FROM effective_products WHERE code = 'zatca') AS has_zatca_access,
            subscription.billing_interval,
            subscription.current_period_end,
            subscription.cancellation_effective_at,
            subscription.plan_code,
            subscription.plan_name,
            COALESCE((SELECT jsonb_agg(code ORDER BY code) FROM effective_products), '[]'::jsonb) AS product_codes,
            COALESCE((SELECT jsonb_agg(code ORDER BY code) FROM effective_subscription_products), '[]'::jsonb) AS subscription_product_codes
        FROM commercial
        LEFT JOIN effective_subscription subscription ON TRUE
        "#,
    )
    .bind(user_id)
    .bind(business_id)
    .fetch_optional(pool)
    .await?;

    let Some(row) = row else { return Ok(None); };
    let has_general_access: bool = row.try_get("has_general_access")?;
    let has_zatca_access: bool = row.try_get("has_zatca_access")?;
    let period: Option<DateTime<Utc>> = row.try_get("current_period_end")?;
    let cancellation: Option<DateTime<Utc>> = row.try_get("cancellation_effective_at")?;
    let plan_code: Option<String> = row.try_get("plan_code")?;
    let plan_name: Option<String> = row.try_get("plan_name")?;
    let product_codes: Value = row.try_get("product_codes")?;
    let subscription_product_codes: Value = row.try_get("subscription_product_codes")?;
    let has_any_access = product_codes.as_array().is_some_and(|values| !values.is_empty());
    Ok(Some(json!({
        "hasGeneralAccess": has_general_access,
        "hasZatcaAccess": has_zatca_access,
        "hasAnyAccess": has_any_access,
        "productCodes": product_codes,
        "subscriptionProductCodes": subscription_product_codes,
        "billingInterval": row.try_get::<Option<String>, _>("billing_interval")?,
        "currentPeriodEnd": period.map(|value| value.to_rfc3339()),
        "cancelledAt": cancellation.map(|value| value.to_rfc3339()),
        "entitlementAuthority": "subscription_assignments",
        "operatingPlan": match (plan_code, plan_name) {
            (Some(code), Some(name)) => Some(json!({"id": code, "name": name})),
            _ => None,
        },
    })))
}


async fn billing_user_authorized(
    pool: &PgPool,
    user_id: i64,
    business_id: Uuid,
    module: &str,
) -> Result<bool, RuntimeError> {
    let authorized: Option<bool> = sqlx::query_scalar(
        r#"
        SELECT
            (business.owner_id = $2)
            OR EXISTS (
                SELECT 1
                FROM accounts_user platform_user
                WHERE platform_user.id = $2
                  AND (platform_user.is_staff = TRUE OR platform_user.is_superuser = TRUE)
            )
            OR EXISTS (
                SELECT 1
                FROM business_access_businessmembership membership
                JOIN business_access_businessmoduleassignment assignment
                  ON assignment.membership_id = membership.id
                 AND assignment.module = $3
                JOIN business_access_businessmodulerole role
                  ON role.id = assignment.role_id
                 AND role.is_active = TRUE
                WHERE membership.business_id = business.id
                  AND membership.user_id = $2
                  AND membership.status = 'active'
                  AND EXISTS (
                      SELECT 1
                      FROM business_access_businessscopegrant scope
                      WHERE scope.assignment_id = assignment.id
                  )
            )
        FROM documents_businessaccount business
        WHERE business.id = $1
          AND business.is_active = TRUE
        "#,
    )
    .bind(business_id)
    .bind(user_id)
    .bind(module)
    .fetch_optional(pool)
    .await?;
    Ok(authorized.unwrap_or(false))
}

async fn billing_module_readiness(
    pool: &PgPool,
    business_id: Uuid,
    product_code: &str,
) -> Result<(&'static str, &'static str, &'static str), RuntimeError> {
    match product_code {
        "documents" => Ok(("ready", "open", "ready")),
        "zatca" => {
            let row = sqlx::query(
                r#"
                WITH profile AS (
                    SELECT profile.*
                    FROM zatca_zatcaintegrationprofile profile
                    WHERE profile.business_id = $1
                      AND profile.environment = 'production'
                      AND profile.is_active = TRUE
                    ORDER BY profile.updated_at DESC, profile.created_at DESC
                    LIMIT 1
                )
                SELECT
                    EXISTS(SELECT 1 FROM profile) AS profile_exists,
                    EXISTS(
                        SELECT 1
                        FROM profile
                        WHERE phase2_enabled = TRUE
                          AND onboarding_status = 'enabled'
                          AND transport_mode = 'live'
                          AND BTRIM(COALESCE(production_csid_reference, '')) <> ''
                          AND BTRIM(COALESCE(production_secret_reference, '')) <> ''
                          AND BTRIM(COALESCE(production_certificate_reference, '')) <> ''
                          AND production_credential_status IN ('active','renewal_due')
                          AND certificate_expires_at IS NOT NULL
                          AND certificate_expires_at > NOW()
                    ) AS profile_ready,
                    EXISTS(
                        SELECT 1
                        FROM zatca_zatcaproductioncutoverapproval approval
                        JOIN profile ON profile.id = approval.profile_id
                        WHERE approval.business_id = $1
                          AND approval.status = 'approved'
                          AND approval.revoked_at IS NULL
                    ) AS approval_active,
                    EXISTS(
                        SELECT 1
                        FROM zatca_zatcaphase2runtimecontrol runtime
                        WHERE runtime.is_active = TRUE
                          AND runtime.phase2_enabled = TRUE
                          AND runtime.runtime_mode = 'production'
                          AND runtime.allow_live_transport = TRUE
                    ) AS runtime_ready
                "#,
            )
            .bind(business_id)
            .fetch_one(pool)
            .await?;
            let profile_exists: bool = row.try_get("profile_exists")?;
            let profile_ready: bool = row.try_get("profile_ready")?;
            let approval_active: bool = row.try_get("approval_active")?;
            let runtime_ready: bool = row.try_get("runtime_ready")?;
            if !profile_exists {
                Ok(("setup_required", "complete_setup", "zatca_onboarding_required"))
            } else if !profile_ready || !approval_active {
                Ok(("onboarding", "complete_setup", "zatca_onboarding_incomplete"))
            } else if !runtime_ready {
                Ok(("blocked", "review_setup", "zatca_runtime_blocked"))
            } else {
                Ok(("ready", "open", "ready"))
            }
        }
        _ => Ok(("error", "none", "unknown_product")),
    }
}

async fn billing_product_access_states(
    pool: &PgPool,
    user_id: i64,
    business_id: Option<Uuid>,
    access: &Value,
) -> Result<Vec<Value>, RuntimeError> {
    let Some(business_id) = business_id else { return Ok(Vec::new()); };
    let commercial_codes: HashSet<String> = access
        .get("subscriptionProductCodes")
        .or_else(|| access.get("productCodes"))
        .and_then(Value::as_array)
        .into_iter()
        .flatten()
        .filter_map(Value::as_str)
        .map(|value| value.trim().to_ascii_lowercase())
        .collect();
    let assigned_codes: HashSet<String> = access
        .get("productCodes")
        .and_then(Value::as_array)
        .into_iter()
        .flatten()
        .filter_map(Value::as_str)
        .map(|value| value.trim().to_ascii_lowercase())
        .collect();

    let product_rows = sqlx::query(
        r#"
        SELECT code
        FROM billing_billingproduct
        WHERE is_active = TRUE AND code IN ('documents', 'zatca')
        ORDER BY display_order, name, code
        "#,
    )
    .fetch_all(pool)
    .await?;

    let mut states = Vec::with_capacity(product_rows.len());
    for row in product_rows {
        let code: String = row.try_get("code")?;
        let commercially_active = commercial_codes.contains(&code);
        let user_authorized = billing_user_authorized(pool, user_id, business_id, &code).await?;
        if !commercially_active && user_authorized && docgen_auth::business_module_retained_read_access(pool, &business_id.to_string(), &code).await.map_err(|error| RuntimeError::Forbidden(error.to_string()))? {
            states.push(json!({"product": code, "commercialAccess": "inactive", "businessAssignment": "active", "readiness": "ready", "userAuthorized": true, "effectiveAccess": "read_only", "action": "manage_subscription", "reasonCode": "subscription_read_only"}));
            continue;
        }
        if !commercially_active {
            states.push(json!({
                "product": code,
                "commercialAccess": "inactive",
                "businessAssignment": "inactive",
                "readiness": "blocked",
                "userAuthorized": user_authorized,
                "effectiveAccess": "none",
                "action": "manage_subscription",
                "reasonCode": "product_not_subscribed",
            }));
            continue;
        }

        let (readiness, readiness_action, readiness_reason) =
            billing_module_readiness(pool, business_id, &code).await?;
        let business_assigned = assigned_codes.contains(&code);
        if !business_assigned {
            states.push(json!({
                "product": code,
                "commercialAccess": "active",
                "businessAssignment": "inactive",
                "readiness": readiness,
                "userAuthorized": user_authorized,
                "effectiveAccess": "none",
                "action": "manage_assignment",
                "reasonCode": "business_not_assigned",
            }));
            continue;
        }
        if !user_authorized {
            states.push(json!({
                "product": code,
                "commercialAccess": "active",
                "businessAssignment": "active",
                "readiness": readiness,
                "userAuthorized": false,
                "effectiveAccess": "none",
                "action": "request_access",
                "reasonCode": "user_not_authorized",
            }));
            continue;
        }

        let effective_access = match readiness {
            "ready" => "full",
            "setup_required" | "onboarding" => "setup_only",
            _ => "blocked",
        };
        states.push(json!({
            "product": code,
            "commercialAccess": "active",
            "businessAssignment": "active",
            "readiness": readiness,
            "userAuthorized": true,
            "effectiveAccess": effective_access,
            "action": readiness_action,
            "reasonCode": readiness_reason,
        }));
    }
    Ok(states)
}

async fn billing_access_with_product_states(
    pool: &PgPool,
    user_id: i64,
    business_id: Option<Uuid>,
    mut access: Value,
) -> Result<Value, RuntimeError> {
    let product_states = billing_product_access_states(pool, user_id, business_id, &access).await?;
    if let Some(object) = access.as_object_mut() {
        object.insert("productStates".into(), Value::Array(product_states));
    }
    Ok(access)
}

async fn billing_overview_products(
    pool: &PgPool,
    subscription_id: Option<Uuid>,
    subscription_effective: bool,
    business_id: Option<Uuid>,
) -> Result<Vec<Value>, RuntimeError> {
    let rows = sqlx::query(
        r#"
        SELECT
            product.id AS product_id,
            COALESCE(subscription_product.id, product.id) AS id,
            product.code,
            product.name,
            product.description,
            product.setup_strategy,
            COALESCE(subscription_product.status, 'inactive') AS status,
            subscription_product.removal_effective_at,
            COALESCE(subscription_product.storage_contribution_bytes, 0)::bigint AS storage_contribution_bytes,
            COALESCE(subscription_product.revision, 0)::bigint AS revision,
            CASE
                WHEN subscription_product.status = 'active' THEN TRUE
                WHEN subscription_product.status = 'scheduled-removal'
                     AND subscription_product.removal_effective_at > NOW() THEN TRUE
                ELSE FALSE
            END AS commercially_effective,
            COALESCE(
                jsonb_agg(assignment.business_id ORDER BY assignment.business_id)
                FILTER (
                    WHERE assignment.id IS NOT NULL
                      AND (
                          assignment.status = 'active'
                          OR (
                              assignment.status = 'scheduled-removal'
                              AND assignment.removal_effective_at > NOW()
                          )
                      )
                ),
                '[]'::jsonb
            ) AS assigned_business_ids
        FROM billing_billingproduct product
        LEFT JOIN billing_billingsubscriptionproduct subscription_product
          ON subscription_product.product_id = product.id
         AND subscription_product.subscription_id = $1::uuid
        LEFT JOIN billing_billingbusinessproductassignment assignment
          ON assignment.subscription_product_id = subscription_product.id
        WHERE product.is_active = TRUE AND product.code IN ('documents', 'zatca')
        GROUP BY product.id, subscription_product.id
        ORDER BY product.display_order, product.name, product.code
        "#,
    )
    .bind(subscription_id)
    .fetch_all(pool)
    .await?;

    let mut products = Vec::with_capacity(rows.len());
    for row in rows {
        let assigned_business_ids: Value = row.try_get("assigned_business_ids")?;
        let selected_business_assigned = business_id.is_some_and(|selected| {
            assigned_business_ids.as_array().is_some_and(|ids| {
                ids.iter().any(|value| {
                    value.as_str().and_then(|raw| Uuid::parse_str(raw).ok()) == Some(selected)
                })
            })
        });
        products.push(json!({
            "id": row.try_get::<Uuid, _>("id")?,
            "productId": row.try_get::<Uuid, _>("product_id")?,
            "code": row.try_get::<String, _>("code")?,
            "name": row.try_get::<String, _>("name")?,
            "description": row.try_get::<String, _>("description")?,
            "setupStrategy": row.try_get::<String, _>("setup_strategy")?,
            "status": row.try_get::<String, _>("status")?,
            "removalEffectiveAt": row.try_get::<Option<DateTime<Utc>>, _>("removal_effective_at")?.map(|value| value.to_rfc3339()),
            "storageContributionBytes": row.try_get::<i64, _>("storage_contribution_bytes")?,
            "revision": row.try_get::<i64, _>("revision")?,
            "effective": subscription_effective && row.try_get::<bool, _>("commercially_effective")?,
            "assignedBusinessIds": assigned_business_ids,
            "selectedBusinessAssigned": selected_business_assigned,
        }));
    }
    Ok(products)
}


pub async fn billing_account_overview(
    pool: &PgPool,
    user_id: i64,
    business_id: Option<Uuid>,
) -> Result<Value, RuntimeError> {
    if let Some(selected_business_id) = business_id {
        let selected_owner: Option<i64> = sqlx::query_scalar(
            "SELECT owner_id FROM documents_businessaccount WHERE id=$1 AND is_active=TRUE",
        )
        .bind(selected_business_id)
        .fetch_optional(pool)
        .await?;
        if selected_owner != Some(user_id) {
            return Err(RuntimeError::Forbidden(
                "billing account administration is restricted to the business owner".into(),
            ));
        }
    }

    let access = billing_access(pool, user_id, business_id).await?;
    let account = sqlx::query(
        r#"SELECT id,status,default_currency,timezone
           FROM billing_billingaccount
           WHERE owner_id=$1
           LIMIT 1"#,
    )
    .bind(user_id)
    .fetch_optional(pool)
    .await?;

    let business_rows = sqlx::query(
        r#"SELECT id,name,is_active
           FROM documents_businessaccount
           WHERE owner_id=$1
           ORDER BY is_active DESC,name,id"#,
    )
    .bind(user_id)
    .fetch_all(pool)
    .await?;

    let businesses = business_rows
        .iter()
        .map(|row| {
            Ok(json!({
                "id": row.try_get::<Uuid, _>("id")?,
                "name": row.try_get::<String, _>("name")?,
                "active": row.try_get::<bool, _>("is_active")?,
            }))
        })
        .collect::<Result<Vec<_>, sqlx::Error>>()?;

    let active_member_count: i64 = sqlx::query_scalar(
        r#"SELECT COUNT(DISTINCT membership.user_id)::bigint
           FROM business_access_businessmembership membership
           JOIN documents_businessaccount business ON business.id=membership.business_id
           WHERE business.owner_id=$1 AND business.is_active=TRUE AND membership.status='active'"#,
    )
    .bind(user_id)
    .fetch_one(pool)
    .await?;
    let active_internal_users = active_member_count + 1;

    let Some(account_row) = account else {
        let products = billing_overview_products(pool, None, false, business_id).await?;
        return Ok(json!({
            "runtimeOwner": "rust",
            "commercialMode": "subscription_assignments",
            "account": Value::Null,
            "subscription": Value::Null,
            "products": products,
            "businesses": businesses,
            "activeInternalUsers": active_internal_users,
            "selectedBusinessId": business_id,
            "access": access,
            "productionWritesEnabled": false,
        }));
    };

    let account_id: Uuid = account_row.try_get("id")?;
    let account_status: String = account_row.try_get("status")?;
    let commercial_mode = "subscription_assignments";

    let subscription = sqlx::query(
        r#"SELECT
                subscription.id,
                subscription.status,
                subscription.billing_interval,
                subscription.current_period_start,
                subscription.current_period_end,
                subscription.trial_end,
                subscription.grace_until,
                subscription.cancel_at_period_end,
                subscription.cancellation_effective_at,
                subscription.revision,
                plan.code AS plan_code,
                plan.name AS plan_name,
                plan.business_limit,
                plan.business_limit_label,
                plan.storage_contribution_bytes,
                plan.unlimited_internal_users,
                plan.support_level,
                plan.default_currency
           FROM billing_billingaccountsubscription subscription
           JOIN billing_billingoperatingplan plan ON plan.id=subscription.plan_id
           WHERE subscription.billing_account_id=$1
           ORDER BY CASE WHEN subscription.status IN ('trialing','active','payment-pending','past-due','grace','restricted','cancel-scheduled','suspended') THEN 0 ELSE 1 END,
                    subscription.updated_at DESC,subscription.created_at DESC
           LIMIT 1"#,
    )
    .bind(account_id)
    .fetch_optional(pool)
    .await?;

    let account_json = json!({
        "id": account_id,
        "status": account_status.clone(),
        "currency": account_row.try_get::<String, _>("default_currency")?,
        "timezone": account_row.try_get::<String, _>("timezone")?,
    });

    let Some(subscription_row) = subscription else {
        let products = billing_overview_products(pool, None, false, business_id).await?;
        return Ok(json!({
            "runtimeOwner": "rust",
            "commercialMode": commercial_mode,
            "account": account_json,
            "subscription": Value::Null,
            "products": products,
            "businesses": businesses,
            "activeInternalUsers": active_internal_users,
            "selectedBusinessId": business_id,
            "access": access,
            "productionWritesEnabled": false,
        }));
    };

    let subscription_id: Uuid = subscription_row.try_get("id")?;
    let subscription_status: String = subscription_row.try_get("status")?;
    let period_end: Option<DateTime<Utc>> = subscription_row.try_get("current_period_end")?;
    let trial_end: Option<DateTime<Utc>> = subscription_row.try_get("trial_end")?;
    let grace_until: Option<DateTime<Utc>> = subscription_row.try_get("grace_until")?;
    let cancellation_effective_at: Option<DateTime<Utc>> = subscription_row.try_get("cancellation_effective_at")?;
    let now = Utc::now();
    let subscription_effective = account_status == "active" && match subscription_status.as_str() {
        "active" | "cancel-scheduled" => {
            period_end.map(|deadline| deadline > now).unwrap_or(true)
                && cancellation_effective_at.map(|deadline| deadline > now).unwrap_or(true)
        }
        "trialing" => {
            period_end.map(|deadline| deadline > now).unwrap_or(true)
                && trial_end.map(|deadline| deadline > now).unwrap_or(true)
        }
        "payment-pending" | "past-due" | "grace" => grace_until.or(period_end).is_some_and(|deadline| deadline > now),
        _ => false,
    };

    let assigned_business_count: i64 = sqlx::query_scalar(
        r#"SELECT COUNT(DISTINCT assignment.business_id)::bigint
           FROM billing_billingbusinessproductassignment assignment
           JOIN billing_billingsubscriptionproduct subscription_product
             ON subscription_product.id=assignment.subscription_product_id
           WHERE subscription_product.subscription_id=$1
             AND (subscription_product.status='active' OR (subscription_product.status='scheduled-removal' AND subscription_product.removal_effective_at>NOW()))
             AND (assignment.status='active' OR (assignment.status='scheduled-removal' AND assignment.removal_effective_at>NOW()))"#,
    )
    .bind(subscription_id)
    .fetch_one(pool)
    .await?;

    let configured_storage_entitlement_bytes: i64 = sqlx::query_scalar(
        r#"SELECT COALESCE(SUM(storage_contribution_bytes),0)::bigint
           FROM billing_billingsubscriptionproduct
           WHERE subscription_id=$1
             AND (status='active' OR (status='scheduled-removal' AND removal_effective_at>NOW()))"#,
    )
    .bind(subscription_id)
    .fetch_one(pool)
    .await?;
    let storage_entitlement_bytes = if subscription_effective { configured_storage_entitlement_bytes } else { 0 };

    let products = billing_overview_products(
        pool,
        Some(subscription_id),
        subscription_effective,
        business_id,
    )
    .await?;

    let business_limit: Option<i32> = subscription_row.try_get("business_limit")?;
    let available_businesses = business_limit.map(|limit| (i64::from(limit) - assigned_business_count).max(0));
    let period_start: DateTime<Utc> = subscription_row.try_get("current_period_start")?;

    Ok(json!({
        "runtimeOwner": "rust",
        "commercialMode": commercial_mode,
        "account": account_json,
        "subscription": {
            "id": subscription_id,
            "status": subscription_status,
            "effective": subscription_effective,
            "billingInterval": subscription_row.try_get::<String, _>("billing_interval")?,
            "currentPeriodStart": period_start.to_rfc3339(),
            "currentPeriodEnd": period_end.map(|value| value.to_rfc3339()),
            "trialEnd": trial_end.map(|value| value.to_rfc3339()),
            "graceUntil": grace_until.map(|value| value.to_rfc3339()),
            "cancelAtPeriodEnd": subscription_row.try_get::<bool, _>("cancel_at_period_end")?,
            "cancellationEffectiveAt": cancellation_effective_at.map(|value| value.to_rfc3339()),
            "revision": subscription_row.try_get::<i64, _>("revision")?,
            "plan": {
                "id": subscription_row.try_get::<String, _>("plan_code")?,
                "name": subscription_row.try_get::<String, _>("plan_name")?,
                "businessLimit": business_limit,
                "businessLimitLabel": subscription_row.try_get::<String, _>("business_limit_label")?,
                "storageContributionBytes": subscription_row.try_get::<i64, _>("storage_contribution_bytes")?,
                "unlimitedInternalUsers": subscription_row.try_get::<bool, _>("unlimited_internal_users")?,
                "supportLevel": subscription_row.try_get::<String, _>("support_level")?,
                "currency": subscription_row.try_get::<String, _>("default_currency")?,
            },
            "capacity": {
                "usedBusinesses": assigned_business_count,
                "availableBusinesses": available_businesses,
                "storageEntitlementBytes": storage_entitlement_bytes,
            },
        },
        "products": products,
        "businesses": businesses,
        "activeInternalUsers": active_internal_users,
        "selectedBusinessId": business_id,
        "access": access,
        "productionWritesEnabled": false,
    }))
}

pub async fn billing_access(
    pool: &PgPool,
    user_id: i64,
    business_id: Option<Uuid>,
) -> Result<Value, RuntimeError> {
    // Final Billing freeze: the generic account subscription/product/business-assignment
    // projection is the sole commercial authority. Missing accounts fail closed.
    let assignment = assignment_billing_access(pool, user_id, business_id).await?;
    let access = assignment.unwrap_or_else(|| json!({
        "activeGeneralPlan": null,
        "activeZatcaPlan": null,
        "generalPlan": null,
        "zatcaPlan": null,
        "hasGeneralAccess": false,
        "hasZatcaAccess": false,
        "hasAnyAccess": false,
        "productCodes": [],
        "subscriptionProductCodes": [],
        "generalCanReactivate": false,
        "zatcaCanReactivate": false,
        "billingInterval": null,
        "currentPeriodEnd": null,
        "cancelledAt": null,
        "entitlementAuthority": "subscription_assignments",
        "operatingPlan": null,
    }));
    billing_access_with_product_states(pool, user_id, business_id, access).await
}


pub async fn feature_flags(
    pool: &PgPool,
    env_zatca_enabled: bool,
    env_phase1_enabled: bool,
    env_phase2_enabled: bool,
    env_mode: &str,
    env_allow_live: bool,
    _env_require_sdk: bool,
) -> Result<FeatureFlags, RuntimeError> {
    let control = sqlx::query(
        "SELECT id,is_active,phase2_enabled,runtime_mode,allow_live_transport,require_sdk_validation \
         FROM zatca_zatcaphase2runtimecontrol ORDER BY is_active DESC,updated_at DESC,created_at DESC LIMIT 1",
    )
    .fetch_optional(pool)
    .await?;

    let (phase2, mode, allow, source, id) = if let Some(c) = control {
        let active: bool = c.try_get("is_active")?;
        let phase2 = active && c.try_get::<bool, _>("phase2_enabled")?;
        let mode: String = c.try_get("runtime_mode")?;
        let allow = phase2 && mode == "production" && c.try_get::<bool, _>("allow_live_transport")?;
        (
            phase2,
            mode,
            allow,
            if active { "admin" } else { "admin_inactive" },
            c.try_get::<Uuid, _>("id")?.to_string(),
        )
    } else {
        let phase2 = env_phase2_enabled;
        let mode = if env_mode.trim().eq_ignore_ascii_case("production") {
            "production".to_string()
        } else {
            "development".to_string()
        };
        let allow = phase2 && mode == "production" && env_allow_live;
        (phase2, mode, allow, "settings", String::new())
    };

    Ok(FeatureFlags {
        zatca: json!({
            "enabled": env_zatca_enabled,
            "phase1_enabled": env_zatca_enabled && env_phase1_enabled,
            "phase2_enabled": env_zatca_enabled && phase2,
            "phase2_runtime_mode": mode,
            "phase2_live_transport_allowed": allow,
            "phase2_runtime_source": source,
            "phase2_runtime_control_id": id,
        }),
    })
}

pub async fn public_verification(pool: &PgPool, code: &str) -> Result<Value, RuntimeError> {
    use sha2::{Digest, Sha256};

    let normalized = normalize_verification_code(code);
    if normalized.is_empty() {
        return Err(RuntimeError::NotFound);
    }
    let row = sqlx::query(
        r#"
        SELECT d.id,d.definition_id,d.document_number,d.status,d.issue_date,d.total_amount,d.currency,
               d.updated_at,d.verification_code,d.normalized_payload,d.input_payload,
               def.name AS document_type,def.code AS document_code,
               b.name AS business_name,b.legal_name AS business_legal_name,
               s.name AS seller_name,bp.name AS buyer_name
        FROM documents_document d
        JOIN documents_documentdefinition def ON def.id=d.definition_id
        LEFT JOIN documents_businessaccount b ON b.id=d.business_id
        LEFT JOIN parties_businessparty s ON s.id=d.seller_party_id
        LEFT JOIN parties_businessparty bp ON bp.id=d.buyer_party_id
        WHERE d.verification_code=$1
        "#,
    )
    .bind(&normalized)
    .fetch_optional(pool)
    .await?
    .ok_or(RuntimeError::NotFound)?;

    let id: Uuid = row.try_get("id")?;
    let definition_id: Uuid = row.try_get("definition_id")?;
    let number: String = row.try_get("document_number")?;
    let issue_date: Option<chrono::NaiveDate> = row.try_get("issue_date")?;
    let updated: DateTime<Utc> = row.try_get("updated_at")?;
    let updated_python = if updated.timestamp_subsec_micros() == 0 {
        updated.format("%Y-%m-%d %H:%M:%S%:z").to_string()
    } else {
        updated.format("%Y-%m-%d %H:%M:%S%.6f%:z").to_string()
    };
    let digest_input = format!(
        "{}|{}|{}|{}|{}",
        id,
        definition_id,
        number,
        issue_date.map(|v| v.to_string()).unwrap_or_default(),
        updated_python
    );
    let digest = Sha256::digest(digest_input.as_bytes());
    let hex = hex::encode_upper(digest);
    let fingerprint = format!("{}-{}", &hex[..6], &hex[6..12]);

    let attachments = sqlx::query(
        r#"
        SELECT id,original_filename,label,mime_type,size_bytes,checksum,created_at,
               recipient_download_enabled
        FROM documents_documentattachment
        WHERE document_id=$1 AND is_public_verification_visible=TRUE
        ORDER BY created_at,original_filename
        "#,
    )
    .bind(id)
    .fetch_all(pool)
    .await?
    .into_iter()
    .map(|a| -> Result<Value, sqlx::Error> {
        let label: String = a.try_get("label")?;
        let original: String = a.try_get("original_filename")?;
        Ok(json!({
            "id": a.try_get::<Uuid,_>("id")?,
            "display_name": if label.trim().is_empty() { original.clone() } else { label },
            "original_filename": original,
            "mime_type": a.try_get::<String,_>("mime_type")?,
            "size_bytes": a.try_get::<Option<i64>,_>("size_bytes")?,
            "checksum": a.try_get::<String,_>("checksum")?,
            "uploaded_at": a.try_get::<DateTime<Utc>,_>("created_at")?.to_rfc3339(),
            "recipient_download_enabled": a.try_get::<bool,_>("recipient_download_enabled")?,
            "download_url": if a.try_get::<bool,_>("recipient_download_enabled")? {
                Some(format!("/api/v1/public/document-verifications/{}/attachments/{}/", normalized, a.try_get::<Uuid,_>("id")?))
            } else {
                None
            },
        }))
    })
    .collect::<Result<Vec<_>, _>>()?;

    let relations = public_relations(pool, id).await?;
    let total: Decimal = row.try_get("total_amount")?;
    let currency: String = row.try_get("currency")?;
    let status_raw: String = row.try_get("status")?;
    let status = status_raw
        .split('_')
        .map(|part| {
            let mut chars = part.chars();
            match chars.next() {
                Some(first) => first.to_uppercase().collect::<String>() + chars.as_str(),
                None => String::new(),
            }
        })
        .collect::<Vec<_>>()
        .join(" ");

    let attachment_count = attachments.len();
    let downloadable_attachment_count = attachments.iter().filter(|item| item.get("download_url").is_some_and(|value| !value.is_null())).count();
    let has_relations = !relations.is_empty();
    let normalized_payload: Value = row.try_get("normalized_payload")?;
    let input_payload: Value = row.try_get("input_payload")?;
    let payload = if normalized_payload.as_object().is_some_and(|value| !value.is_empty()) {
        &normalized_payload
    } else {
        &input_payload
    };
    let business_name = row.try_get::<Option<String>,_>("business_legal_name")?
        .filter(|value| !value.trim().is_empty())
        .or(row.try_get::<Option<String>,_>("business_name")?)
        .unwrap_or_default();
    let issuer_name = row.try_get::<Option<String>,_>("seller_name")?
        .filter(|value| !value.trim().is_empty())
        .or_else(|| payload_party_name(payload, &["seller", "issuer", "paid_by", "provider"]))
        .unwrap_or_else(|| business_name.clone());
    let counterparty_name = row.try_get::<Option<String>,_>("buyer_name")?
        .filter(|value| !value.trim().is_empty())
        .or_else(|| payload_party_name(payload, &["buyer", "recipient", "paid_to", "customer"]))
        .unwrap_or_default();
    Ok(json!({
        "verification_code": normalized,
        "verification_url": format!("/verify/{}", row.try_get::<String,_>("verification_code")?),
        "verification_api_url": format!("/api/v1/public/document-verifications/{}/", row.try_get::<String,_>("verification_code")?),
        "status": status,
        "document_type": row.try_get::<String,_>("document_type")?,
        "document_code": row.try_get::<String,_>("document_code")?,
        "document_number": number,
        "business_name": business_name,
        "issuer_name": issuer_name,
        "counterparty_name": counterparty_name,
        "issue_date": issue_date.map(|v|v.to_string()).unwrap_or_default(),
        "currency": currency,
        "total_amount": total.to_string(),
        "total_amount_display": format!("{} {:.2}", row.try_get::<String,_>("currency")?.to_uppercase(), total),
        "fingerprint": fingerprint,
        "verified_at": Utc::now().to_rfc3339(),
        "attachments": attachments,
        "attachment_count": attachment_count,
        "downloadable_attachment_count": downloadable_attachment_count,
        "relations": relations,
        "has_relations": has_relations,
    }))
}

async fn public_relations(pool: &PgPool, document_id: Uuid) -> Result<Vec<Value>, RuntimeError> {
    let rows = sqlx::query(
        r#"
        SELECT r.id,r.relation_type,r.notes,r.metadata,r.created_at,r.from_document_id,r.to_document_id,
               CASE WHEN r.from_document_id=$1 THEN 'outgoing' ELSE 'incoming' END AS direction,
               d.id AS related_id,d.document_number,d.status,d.issue_date,d.total_amount,d.currency,d.verification_code,
               def.name AS document_type,def.code AS document_code,
               this_def.name AS this_document_type
        FROM documents_documentrelation r
        JOIN documents_document d ON d.id = CASE WHEN r.from_document_id=$1 THEN r.to_document_id ELSE r.from_document_id END
        JOIN documents_documentdefinition def ON def.id=d.definition_id
        JOIN documents_document this_doc ON this_doc.id=$1
        JOIN documents_documentdefinition this_def ON this_def.id=this_doc.definition_id
        WHERE r.from_document_id=$1 OR r.to_document_id=$1
        ORDER BY CASE WHEN r.from_document_id=$1 THEN 0 ELSE 1 END,
                 r.relation_type, def.name, d.document_number
        "#,
    )
    .bind(document_id)
    .fetch_all(pool)
    .await?;

    rows.into_iter()
        .map(|r| -> Result<Value, RuntimeError> {
            let direction: String = r.try_get("direction")?;
            let relation_type: String = r.try_get("relation_type")?;
            let related_type: String = r.try_get("document_type")?;
            let this_type: String = r.try_get("this_document_type")?;
            let relation_label = title_words(&relation_type);
            let total: Decimal = r.try_get("total_amount")?;
            let currency: String = r.try_get("currency")?;
            let verification_code: String = r.try_get("verification_code")?;
            let direction_label = if direction == "outgoing" {
                "From this document"
            } else {
                "To this document"
            };
            let verification_url = if verification_code.is_empty() {
                Value::Null
            } else {
                json!(format!("/verify/{verification_code}"))
            };
            let status: String = r.try_get("status")?;
            let created_at: DateTime<Utc> = r.try_get("created_at")?;

            Ok(json!({
                "id": r.try_get::<Uuid,_>("id")?,
                "direction": direction,
                "direction_label": direction_label,
                "relation_type": relation_type,
                "relation_label": relation_label,
                "headline": relation_headline(&direction, &relation_type, &related_type),
                "description": relation_description(&direction, &relation_type, &this_type, &related_type),
                "tone": relation_tone(&relation_type),
                "notes": r.try_get::<String,_>("notes")?,
                "created_at": created_at.to_rfc3339(),
                "related_document": {
                    "id": r.try_get::<Uuid,_>("related_id")?,
                    "document_type": related_type,
                    "document_code": r.try_get::<String,_>("document_code")?,
                    "document_number": r.try_get::<String,_>("document_number")?,
                    "status": title_words(&status),
                    "issue_date": r.try_get::<Option<chrono::NaiveDate>,_>("issue_date")?.map(|v|v.to_string()).unwrap_or_default(),
                    "currency": currency,
                    "total_amount": total.to_string(),
                    "total_amount_display": format!("{} {:.2}", r.try_get::<String,_>("currency")?.to_uppercase(), total),
                    "verification_code": verification_code,
                    "verification_url": verification_url,
                }
            }))
        })
        .collect()
}

fn title_words(value: &str) -> String {
    value
        .replace('_', " ")
        .split_whitespace()
        .map(|part| {
            let mut chars = part.chars();
            match chars.next() {
                Some(first) => first.to_uppercase().collect::<String>() + chars.as_str(),
                None => String::new(),
            }
        })
        .collect::<Vec<_>>()
        .join(" ")
}

fn relation_tone(relation_type: &str) -> &'static str {
    match relation_type {
        "credits" | "debits" | "settles" | "partially_settles" | "adjusts" => "financial",
        "supports" | "fulfills" | "partially_fulfills" | "converted_from" | "derived_from" | "generated_from" => "workflow",
        _ => "neutral",
    }
}

fn relation_headline(direction: &str, relation_type: &str, related_type: &str) -> String {
    let prefix = match (direction, relation_type) {
        ("outgoing", "credits") => "Credits",
        ("outgoing", "debits") => "Debits",
        ("outgoing", "adjusts") => "Adjusts",
        ("outgoing", "settles") => "Settles",
        ("outgoing", "partially_settles") => "Partially settles",
        ("outgoing", "converted_from") => "Converted from",
        ("outgoing", "derived_from") => "Derived from",
        ("outgoing", "generated_from") => "Generated from",
        ("outgoing", "supports") => "Supports",
        ("outgoing", "fulfills") => "Fulfills",
        ("outgoing", "partially_fulfills") => "Partially fulfills",
        ("outgoing", "references") => "References",
        ("outgoing", "replaces") => "Replaces",
        ("outgoing", "attached_to") => "Attached to",
        ("incoming", "credits") => "Credited against this",
        ("incoming", "debits") => "Debited against this",
        ("incoming", "adjusts") => "Adjusted against this",
        ("incoming", "settles") => "Settles this",
        ("incoming", "partially_settles") => "Partially settles this",
        ("incoming", "converted_from") => "Converted into this",
        ("incoming", "derived_from") => "Used to derive this",
        ("incoming", "generated_from") => "Used to generate this",
        ("incoming", "supports") => "Supports this",
        ("incoming", "fulfills") => "Fulfills this",
        ("incoming", "partially_fulfills") => "Partially fulfills this",
        ("incoming", "references") => "Referenced by this",
        ("incoming", "replaces") => "Replaced by this",
        ("incoming", "attached_to") => "Attached to this",
        _ => "Related to",
    };
    format!("{prefix} {related_type}")
}

fn relation_description(direction: &str, relation_type: &str, this_type: &str, related_type: &str) -> String {
    let this_lower = this_type.to_ascii_lowercase();
    let related_lower = related_type.to_ascii_lowercase();
    match (direction, relation_type) {
        ("outgoing", "credits") => format!("This {this_lower} reduces or reverses amounts from the related {related_lower}."),
        ("outgoing", "debits") => format!("This {this_lower} adds value or charges against the related {related_lower}."),
        ("outgoing", "adjusts") => format!("This {this_lower} adjusts the related {related_lower}."),
        ("outgoing", "settles") => format!("This {this_lower} records settlement against the related {related_lower}."),
        ("outgoing", "partially_settles") => format!("This {this_lower} records a partial settlement against the related {related_lower}."),
        ("outgoing", "converted_from") => format!("This {this_lower} was converted from the related {related_lower}."),
        ("outgoing", "derived_from") => format!("This {this_lower} was derived from the related {related_lower}."),
        ("outgoing", "generated_from") => format!("This {this_lower} was generated from the related {related_lower}."),
        ("outgoing", "supports") => format!("This {this_lower} supports the related {related_lower} in the business workflow."),
        ("outgoing", "fulfills") => format!("This {this_lower} fulfills the related {related_lower}."),
        ("outgoing", "partially_fulfills") => format!("This {this_lower} partially fulfills the related {related_lower}."),
        ("outgoing", "references") => format!("This {this_lower} references the related {related_lower}."),
        ("outgoing", "replaces") => format!("This {this_lower} replaces the related {related_lower}."),
        ("outgoing", "attached_to") => format!("This {this_lower} is attached to the related {related_lower}."),
        ("incoming", "credits") => format!("The related {related_lower} credits this {this_lower}."),
        ("incoming", "debits") => format!("The related {related_lower} debits this {this_lower}."),
        ("incoming", "adjusts") => format!("The related {related_lower} adjusts this {this_lower}."),
        ("incoming", "settles") => format!("The related {related_lower} settles this {this_lower}."),
        ("incoming", "partially_settles") => format!("The related {related_lower} partially settles this {this_lower}."),
        ("incoming", "converted_from") => format!("This {this_lower} was created from the related {related_lower}."),
        ("incoming", "derived_from") => format!("This {this_lower} derives from the related {related_lower}."),
        ("incoming", "generated_from") => format!("This {this_lower} was generated from the related {related_lower}."),
        ("incoming", "supports") => format!("The related {related_lower} supports this {this_lower}."),
        ("incoming", "fulfills") => format!("The related {related_lower} fulfills this {this_lower}."),
        ("incoming", "partially_fulfills") => format!("The related {related_lower} partially fulfills this {this_lower}."),
        ("incoming", "references") => format!("This {this_lower} references the related {related_lower}."),
        ("incoming", "replaces") => format!("The related {related_lower} replaces this {this_lower}."),
        ("incoming", "attached_to") => format!("This {this_lower} is attached to the related {related_lower}."),
        _ => format!("This {this_lower} is related to the related {related_lower}."),
    }
}

pub fn normalize_verification_code(value: &str) -> String {
    let mut raw: String = value
        .chars()
        .filter(|c| c.is_ascii_alphanumeric())
        .map(|c| c.to_ascii_uppercase())
        .collect();
    if raw.starts_with("DG") {
        raw = raw[2..].to_string();
    }
    if raw.is_empty() {
        return String::new();
    }
    let chunks = raw
        .as_bytes()
        .chunks(4)
        .take(4)
        .map(|c| String::from_utf8_lossy(c).to_string())
        .collect::<Vec<_>>();
    format!("DG-{}", chunks.join("-"))
}

fn is_unique_violation(error:&sqlx::Error)->bool{matches!(error,sqlx::Error::Database(db) if db.code().as_deref()==Some("23505"))}
fn is_fk_violation(error:&sqlx::Error)->bool{matches!(error,sqlx::Error::Database(db) if db.code().as_deref()==Some("23503"))}


#[cfg(test)]
mod tests{
    use super::*;
    #[test] fn assets_parse(){assert!(relation_matrix().is_ok());assert!(workflow_guide("vat_invoice").is_ok());assert!(ui_schema("vat_invoice",&UiSchemaQuery{workspace:Some("phase2".into()),phase2_lane:Some("b2b".into()),invoice_profile:None,invoice_experience:None},true).is_ok());}
    #[test] fn slug_is_stable(){assert_eq!(slugify("My Test Company"),"my-test-company");}
    #[test]
    fn party_roles_are_always_single_role() {
        assert_eq!(normalize_party_roles("buyer", Some(true), Some(false), None).unwrap(), (true, false));
        assert_eq!(normalize_party_roles("directory", Some(false), Some(true), None).unwrap(), (false, true));
        assert_eq!(normalize_party_roles("buyer", None, None, None).unwrap(), (true, false));
        assert_eq!(normalize_party_roles("directory", None, None, None).unwrap(), (false, true));
        assert_eq!(normalize_party_roles("buyer", Some(false), None, Some((true, false))).unwrap(), (false, true));
        assert!(normalize_party_roles("buyer", Some(true), Some(true), None).is_err());
        assert!(normalize_party_roles("buyer", Some(false), Some(false), None).is_err());
    }
}
