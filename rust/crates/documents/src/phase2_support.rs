use std::collections::BTreeMap;

use chrono::{DateTime, NaiveDate, Utc};
use docgen_domain::canonicalize_document_payload;
use rust_decimal::Decimal;
use serde::Deserialize;
use serde_json::{json, Map, Value};
use sha2::{Digest, Sha256};
use sqlx::{FromRow, PgPool, Postgres, Row, Transaction};
use uuid::Uuid;

use crate::{
    create_document_authoritative, read_document_api, CreateDocumentRequest, DocumentSupportError,
};

#[derive(Debug, Clone, Deserialize)]
pub struct Phase2CopyRequest {
    pub profile_id: Uuid,
    #[serde(default)]
    pub phase2_lane: String,
    #[serde(default)]
    pub confirm_production_copy: bool,
}

#[derive(Debug, Clone, Default, Deserialize)]
pub struct Phase2CorrectionRequest {
    #[serde(default)]
    pub reason: String,
    #[serde(default)]
    pub notes: String,
    #[serde(default)]
    pub note_date: Option<NaiveDate>,
}

#[derive(Debug, FromRow)]
struct SourceDocument {
    id: Uuid,
    definition_id: Uuid,
    definition_code: String,
    definition_name: String,
    document_number: String,
    title: String,
    status: String,
    document_mode: String,
    issue_date: Option<NaiveDate>,
    due_date: Option<NaiveDate>,
    currency: String,
    seller_party_id: Option<Uuid>,
    buyer_party_id: Option<Uuid>,
    template_version_id: Option<Uuid>,
    input_payload: Value,
    normalized_payload: Value,
    computed_snapshot: Value,
    ui_state: Value,
    metadata: Value,
    subtotal_amount: Decimal,
    discount_amount: Decimal,
    tax_amount: Decimal,
    total_amount: Decimal,
    created_at: DateTime<Utc>,
    updated_at: DateTime<Utc>,
}

#[derive(Debug, FromRow)]
struct ProfileRow {
    id: Uuid,
    environment: String,
    is_active: bool,
}

#[derive(Debug, FromRow)]
struct PartyRow {
    id: Uuid,
    name: String,
    legal_name: String,
    name_ar: String,
    legal_name_ar: String,
    vat_number: String,
    commercial_registration_number: String,
    address: String,
    city: String,
    postal_code: String,
    country: String,
    email: String,
    phone: String,
    metadata: Value,
}

#[derive(Debug, FromRow)]
struct BusinessRow {
    name: String,
    legal_name: String,
    vat_number: String,
    commercial_registration_number: String,
    metadata: Value,
}

pub async fn create_phase2_copy_authoritative(
    pool: &PgPool,
    business_id: Uuid,
    actor_id: i64,
    source_document_id: Uuid,
    request: Phase2CopyRequest,
    idempotency_key: &str,
    phase2_enabled: bool,
) -> Result<Value, DocumentSupportError> {
    let source = load_source(pool, business_id, source_document_id).await?;
    if !matches!(source.definition_code.as_str(), "vat_invoice" | "credit_note" | "debit_note") {
        return Err(DocumentSupportError::Invalid("only VAT invoices, credit notes, and debit notes can be copied to Phase 2".into()));
    }
    if source.document_mode.starts_with("zatca_phase2_") || source.metadata.get("workspace_area").and_then(Value::as_str) == Some("phase2") {
        return Err(DocumentSupportError::Invalid("source document is already in the Phase 2 lifecycle".into()));
    }
    let profile = load_profile(pool, business_id, request.profile_id).await?;
    if profile.environment == "production" && !request.confirm_production_copy {
        return Err(DocumentSupportError::Invalid("creating a production Phase 2 copy requires confirm_production_copy=true".into()));
    }
    let mut lane = normalize_lane(&request.phase2_lane, &source);
    let invoice_profile = profile_for_lane_or_payload(&lane, &source, pool, business_id).await?;
    if lane.is_empty() { lane = if invoice_profile == "standard" { "b2b".into() } else { "b2c".into() }; }
    let mode = mode_for_environment(&profile.environment);
    let mut metadata = source.metadata.as_object().cloned().unwrap_or_default();
    metadata.extend([
        ("workspace_area".into(), json!("phase2")),
        ("workspace_label".into(), json!("ZATCA Phase 2")),
        ("phase2_isolated".into(), json!(true)),
        ("zatca_environment".into(), json!(profile.environment)),
        ("document_mode".into(), json!(mode)),
        ("source_document_id".into(), json!(source.id)),
        ("source_document_number".into(), json!(source.document_number)),
        ("source_document_title".into(), json!(source.title)),
        ("source_document_definition_code".into(), json!(source.definition_code)),
        ("source_document_mode".into(), json!(source.document_mode)),
        ("phase2_lane".into(), json!(lane)),
        ("invoice_profile".into(), json!(invoice_profile)),
        ("zatca_profile_id".into(), json!(profile.id)),
        ("phase2_payload_source".into(), json!("frozen_snapshot")),
        ("runtime_owner".into(), json!("rust")),
    ]);
    let title_suffix = if profile.environment == "production" { "Production" } else { "Sandbox" };
    let create_key = format!("phase2-copy:{source_document_id}:{}:{}", profile.id, idempotency_key.trim());
    let created = create_document_authoritative(
        pool,
        business_id,
        actor_id,
        CreateDocumentRequest {
            definition: source.definition_id,
            template_version: source.template_version_id,
            seller_party: source.seller_party_id,
            buyer_party: source.buyer_party_id,
            title: format!("{} â€” ZATCA {title_suffix}", if source.title.trim().is_empty() { source.definition_name.clone() } else { source.title.clone() }),
            document_number: source.document_number.clone(),
            issue_date: source.issue_date,
            due_date: source.due_date,
            currency: source.currency.clone(),
            input_payload: preferred_payload(&source),
            ui_state: source.ui_state.clone(),
            metadata: Value::Object(metadata),
            output_preference: None,
            workspace_area: Some("phase2".into()),
            phase2_lane: Some(lane.clone()),
            zatca_environment: Some(profile.environment.clone()),
            document_mode: Some(mode.into()),
            invoice_profile: Some(invoice_profile.clone()),
            allow_phase2_correction: matches!(source.definition_code.as_str(), "credit_note" | "debit_note"),
        },
        &create_key,
        phase2_enabled,
    )
    .await?;
    let document_id = json_uuid(&created, "id")?;
    insert_relation(pool, business_id, actor_id, document_id, source_document_id, "derived_from", "", json!({"purpose":"zatca_phase2_isolated_copy","profile_id":profile.id,"profile_environment":profile.environment,"runtime_owner":"rust"})).await?;
    ensure_phase2_snapshot_authoritative(pool, business_id, actor_id, document_id, Some(profile.id), Some(source_document_id)).await?;
    read_document_api(pool, business_id, document_id, phase2_enabled).await?.ok_or(DocumentSupportError::NotFound)
}

pub async fn create_phase2_correction_authoritative(
    pool: &PgPool,
    business_id: Uuid,
    actor_id: i64,
    source_document_id: Uuid,
    target_code: &str,
    full_reversal: bool,
    request: Phase2CorrectionRequest,
    idempotency_key: &str,
    phase2_enabled: bool,
) -> Result<Value, DocumentSupportError> {
    let source = load_source(pool, business_id, source_document_id).await?;
    let context = load_phase2_source_context(pool, business_id, &source).await?;
    if source.definition_code != "vat_invoice" || context.invoice_kind != "invoice" {
        return Err(DocumentSupportError::Invalid("Phase 2 credit/debit notes can only be created from original VAT invoices".into()));
    }
    let customer_copy_allowed = if context.invoice_profile == "standard" {
        context.compliance_status == "phase2_accepted"
    } else {
        matches!(source.status.as_str(), "issued"|"sent"|"accepted"|"partially_paid"|"paid"|"archived")
            && matches!(context.compliance_status.as_str(), "phase2_pending"|"phase2_submitted"|"phase2_accepted")
    };
    if !customer_copy_allowed {
        return Err(DocumentSupportError::Invalid("create Phase 2 credit/debit notes only after the source invoice is issued or cleared".into()));
    }
    if !matches!(target_code, "credit_note" | "debit_note") {
        return Err(DocumentSupportError::Invalid("target correction must be credit_note or debit_note".into()));
    }
    let target_definition = sqlx::query_as::<_, (Uuid,String)>("SELECT id,name FROM documents_documentdefinition WHERE code=$1 AND is_enabled=TRUE LIMIT 1")
        .bind(target_code).fetch_optional(pool).await?.ok_or_else(||DocumentSupportError::Invalid(format!("document definition '{target_code}' is not enabled")))?;
    let lane = if context.invoice_profile == "standard" { "b2b" } else { "b2c" };
    let mut payload = preferred_payload(&source).as_object().cloned().unwrap_or_default();
    payload.insert("reference_invoice_id".into(), json!(source.id));
    payload.insert("reference_invoice_number".into(), json!(source.document_number));
    payload.insert("reference_document_number".into(), json!(source.document_number));
    payload.insert("source_document_id".into(), json!(source.id));
    payload.insert("source_zatca_record_id".into(), json!(context.record_id));
    payload.insert("billing_reference_id".into(), json!(source.document_number));
    payload.insert("original_invoice_counter_value".into(), json!(context.invoice_counter_value));
    payload.insert("reason".into(), json!(if request.reason.trim().is_empty(){ if full_reversal{"Full invoice reversal"}else{"Invoice adjustment"} }else{request.reason.trim()}));
    if !request.notes.trim().is_empty() { payload.insert("notes".into(), json!(request.notes.trim())); }
    if full_reversal { payload.insert("is_full_reversal".into(), json!(true)); }
    let mut metadata = Map::new();
    metadata.insert("workspace_area".into(), json!("phase2"));
    metadata.insert("workspace_label".into(), json!("ZATCA Phase 2"));
    metadata.insert("phase2_isolated".into(), json!(true));
    metadata.insert("zatca_environment".into(), json!(context.environment));
    metadata.insert("phase2_lane".into(), json!(lane));
    metadata.insert("phase2_label".into(), json!(if lane=="b2b"{"B2B Clearance"}else{"B2C Reporting"}));
    metadata.insert("invoice_profile".into(), json!(context.invoice_profile));
    metadata.insert("zatca_profile_id".into(), json!(context.profile_id));
    metadata.insert("source_document_id".into(), json!(source.id));
    metadata.insert("source_document_number".into(), json!(source.document_number));
    metadata.insert("source_zatca_record_id".into(), json!(context.record_id));
    metadata.insert("source_zatca_invoice_counter_value".into(), json!(context.invoice_counter_value));
    metadata.insert("correction_kind".into(), json!(target_code));
    metadata.insert("is_full_reversal".into(), json!(full_reversal));
    metadata.insert("requires_phase2_submission".into(), json!(true));
    metadata.insert("phase2_payload_source".into(), json!("correction_note_draft"));
    metadata.insert("runtime_owner".into(), json!("rust"));
    let create_key = format!("phase2-correction:{source_document_id}:{target_code}:{idempotency_key}");
    let created = create_document_authoritative(pool,business_id,actor_id,CreateDocumentRequest{
        definition:target_definition.0,template_version:source.template_version_id,seller_party:source.seller_party_id,buyer_party:source.buyer_party_id,
        title:format!("{} â€” {}",if target_code=="credit_note"{"Credit Note"}else{"Debit Note"},source.document_number),document_number:String::new(),
        issue_date:request.note_date.or(Some(Utc::now().with_timezone(&chrono::FixedOffset::east_opt(10800).unwrap()).date_naive())),due_date:None,currency:source.currency.clone(),input_payload:Value::Object(payload),ui_state:json!({}),metadata:Value::Object(metadata),output_preference:None,
        workspace_area:Some("phase2".into()),phase2_lane:Some(lane.into()),zatca_environment:Some(context.environment.clone()),document_mode:Some(mode_for_environment(&context.environment).into()),invoice_profile:Some(context.invoice_profile.clone()),allow_phase2_correction:true,
    },&create_key,phase2_enabled).await?;
    let document_id=json_uuid(&created,"id")?;
    let relation_type=if target_code=="credit_note"{"credits"}else{"debits"};
    insert_relation(pool,business_id,actor_id,document_id,source_document_id,relation_type,request.reason.trim(),json!({"purpose":"zatca_phase2_correction_note","profile_id":context.profile_id,"profile_environment":context.environment,"is_full_reversal":full_reversal,"runtime_owner":"rust"})).await?;
    Ok(created)
}

pub async fn create_corrected_phase2_invoice_authoritative(
    pool:&PgPool,business_id:Uuid,actor_id:i64,source_document_id:Uuid,request:Phase2CorrectionRequest,idempotency_key:&str,phase2_enabled:bool,
)->Result<Value,DocumentSupportError>{
    let source=load_source(pool,business_id,source_document_id).await?;
    let context=load_phase2_source_context(pool,business_id,&source).await?;
    if source.definition_code!="vat_invoice"||context.invoice_kind!="invoice"||!matches!(context.invoice_profile.as_str(),"standard"|"simplified"){return Err(DocumentSupportError::Invalid("corrected Phase 2 invoice creation is only available for rejected VAT invoices".into()));}
    if !matches!(context.compliance_status.as_str(),"phase2_rejected"|"phase2_failed"){return Err(DocumentSupportError::Invalid("a corrected invoice can only be created after ZATCA rejection or failed B2B clearance".into()));}
    if context.invoice_profile=="simplified" && context.compliance_status!="phase2_rejected"{return Err(DocumentSupportError::Invalid("Simplified corrections require explicit ZATCA rejection; reconcile ambiguous transmissions instead of creating another invoice.".into()));}
    let ambiguous:bool=sqlx::query_scalar("SELECT EXISTS(SELECT 1 FROM zatca_zatcasubmissionattempt WHERE record_id=$1 AND (remote_status='transport_ambiguous' OR metadata->'rust_transport_ambiguous'='true'::jsonb))")
        .bind(context.record_id).fetch_one(pool).await?;
    if ambiguous{return Err(DocumentSupportError::Invalid("Reconcile the original transmission before creating a replacement invoice.".into()));}
    let lane=if context.invoice_profile=="simplified"{"b2c"}else{"b2b"};
    let mut payload=preferred_payload(&source).as_object().cloned().unwrap_or_default();
    for key in ["invoice_number","document_number","uuid","zatca_uuid","icv","invoice_counter_value","previous_invoice_hash","pih","hash","xml_hash","official_xml_hash"]{payload.insert(key.into(),Value::String(String::new()));}
    payload.insert("corrected_from_document_id".into(),json!(source.id));payload.insert("corrected_from_document_number".into(),json!(source.document_number));
    payload.insert("correction_reason".into(),json!(if request.reason.trim().is_empty(){"Corrected after ZATCA rejection"}else{request.reason.trim()}));
    let metadata=json!({"workspace_area":"phase2","workspace_label":"ZATCA Phase 2","phase2_isolated":true,"zatca_environment":context.environment,"phase2_lane":lane,"phase2_label":if lane=="b2b"{"B2B Clearance"}else{"B2C Reporting"},"invoice_profile":context.invoice_profile,"zatca_profile_id":context.profile_id,"corrected_from_document_id":source.id,"corrected_from_document_number":source.document_number,"corrected_from_zatca_record_id":context.record_id,"corrected_from_icv":context.invoice_counter_value,"correction_reason":if request.reason.trim().is_empty(){"Corrected after ZATCA rejection"}else{request.reason.trim()},"correction_notes":request.notes.trim(),"requires_new_uuid_hash_icv_timestamp":true,"phase2_payload_source":"corrected_invoice_draft","runtime_owner":"rust"});
    let key=format!("phase2-corrected:{source_document_id}:{idempotency_key}");
    let created=create_document_authoritative(pool,business_id,actor_id,CreateDocumentRequest{definition:source.definition_id,template_version:source.template_version_id,seller_party:source.seller_party_id,buyer_party:source.buyer_party_id,title:format!("Corrected invoice â€” {}",if source.document_number.is_empty(){source.title.clone()}else{source.document_number.clone()}),document_number:String::new(),issue_date:if lane=="b2c"{source.issue_date}else{Some(Utc::now().with_timezone(&chrono::FixedOffset::east_opt(10800).unwrap()).date_naive())},due_date:source.due_date,currency:source.currency.clone(),input_payload:Value::Object(payload),ui_state:source.ui_state.clone(),metadata,output_preference:None,workspace_area:Some("phase2".into()),phase2_lane:Some(lane.into()),zatca_environment:Some(context.environment.clone()),document_mode:Some(mode_for_environment(&context.environment).into()),invoice_profile:Some(context.invoice_profile.clone()),allow_phase2_correction:false},&key,phase2_enabled).await?;
    let document_id=json_uuid(&created,"id")?;
    insert_relation(pool,business_id,actor_id,document_id,source_document_id,"replaces",request.reason.trim(),json!({"purpose":"zatca_phase2_corrected_invoice","source_zatca_record_id":context.record_id,"profile_id":context.profile_id,"profile_environment":context.environment,"requires_new_uuid_hash_icv_timestamp":true,"runtime_owner":"rust"})).await?;
    Ok(created)
}


#[derive(Debug, Clone, Deserialize)]
pub struct Phase2ComplianceSampleRequest {
    pub invoice_profile: String,
    pub invoice_kind: String,
}

pub async fn prepare_phase2_compliance_sample_authoritative(
    pool: &PgPool,
    business_id: Uuid,
    actor_id: i64,
    profile_id: Uuid,
    request: Phase2ComplianceSampleRequest,
    idempotency_key: &str,
    phase2_enabled: bool,
) -> Result<Value, DocumentSupportError> {
    if !phase2_enabled {
        return Err(DocumentSupportError::Invalid("ZATCA Phase 2 is disabled".into()));
    }
    if idempotency_key.trim().len() < 8 {
        return Err(DocumentSupportError::Invalid("Idempotency-Key must contain at least 8 characters".into()));
    }
    let invoice_profile = request.invoice_profile.trim().to_ascii_lowercase();
    let invoice_kind = request.invoice_kind.trim().to_ascii_lowercase();
    if !matches!(invoice_profile.as_str(), "standard" | "simplified") {
        return Err(DocumentSupportError::Invalid("compliance sample profile must be standard or simplified".into()));
    }
    if !matches!(invoice_kind.as_str(), "invoice" | "debit_note" | "credit_note") {
        return Err(DocumentSupportError::Invalid("compliance sample kind must be invoice, debit_note, or credit_note".into()));
    }
    let profile = sqlx::query(
        "SELECT environment,is_active,phase2_enabled,metadata FROM zatca_zatcaintegrationprofile WHERE id=$1 AND business_id=$2"
    ).bind(profile_id).bind(business_id).fetch_optional(pool).await?.ok_or_else(|| DocumentSupportError::Invalid("selected ZATCA profile was not found for this business".into()))?;
    let environment: String = profile.try_get("environment")?;
    validate_compliance_sample_profile(&environment, profile.try_get("is_active")?, profile.try_get("phase2_enabled")?)?;
    let profile_metadata: Value = profile.try_get("metadata")?;
    let invoice_type = profile_metadata.get("csr_invoice_type").and_then(Value::as_str).unwrap_or("1100");
    let profile_allowed = match invoice_profile.as_str() {
        "standard" => invoice_type.chars().next() == Some('1'),
        "simplified" => invoice_type.chars().nth(1) == Some('1'),
        _ => false,
    };
    if !profile_allowed {
        return Err(DocumentSupportError::Invalid(format!("the CSR invoice capability does not require the {invoice_profile} compliance scenarios")));
    }

    let seller_party = resolve_compliance_sample_seller(pool, business_id, &profile_metadata).await?;
    let reference_number = if invoice_kind == "invoice" {
        None
    } else {
        let invoice = prepare_compliance_sample_kind(pool,business_id,actor_id,profile_id,&environment,&invoice_profile,"invoice",seller_party,None,phase2_enabled).await?;
        let invoice_id = json_uuid(&invoice, "id")?;
        ensure_phase2_snapshot_authoritative(pool,business_id,actor_id,invoice_id,Some(profile_id),None).await?;
        Some(sqlx::query_scalar::<_,String>("SELECT frozen_document_number FROM zatca_zatcadocumentsnapshot WHERE document_id=$1 AND business_id=$2 AND is_locked=TRUE ORDER BY frozen_at DESC LIMIT 1")
            .bind(invoice_id).bind(business_id).fetch_one(pool).await?)
    };
    let document = prepare_compliance_sample_kind(pool,business_id,actor_id,profile_id,&environment,&invoice_profile,&invoice_kind,seller_party,reference_number.as_deref(),phase2_enabled).await?;
    let document_id = json_uuid(&document, "id")?;
    let snapshot_id = ensure_phase2_snapshot_authoritative(pool,business_id,actor_id,document_id,Some(profile_id),None).await?;
    let refreshed = read_document_api(pool,business_id,document_id,phase2_enabled).await?.ok_or(DocumentSupportError::NotFound)?;
    Ok(json!({
        "success": true,
        "created_or_reused": true,
        "scenario": {"invoice_profile":invoice_profile,"invoice_kind":invoice_kind},
        "snapshot_id": snapshot_id,
        "document": refreshed,
        "runtime_owner": "rust"
    }))
}

async fn resolve_compliance_sample_seller(pool:&PgPool,business_id:Uuid,profile_metadata:&Value)->Result<Uuid,DocumentSupportError>{
    if let Some(raw)=profile_metadata.get("seller_party_id").and_then(Value::as_str).and_then(|v|Uuid::parse_str(v).ok()) {
        if let Some(id)=sqlx::query_scalar::<_,Uuid>("SELECT id FROM parties_businessparty WHERE id=$1 AND business_id=$2 AND is_active=TRUE LIMIT 1").bind(raw).bind(business_id).fetch_optional(pool).await? { return Ok(id); }
    }
    sqlx::query_scalar::<_,Uuid>("SELECT id FROM parties_businessparty WHERE business_id=$1 AND is_active=TRUE AND kind IN ('seller','both') ORDER BY is_default DESC, created_at ASC LIMIT 1")
        .bind(business_id).fetch_optional(pool).await?.ok_or_else(||DocumentSupportError::Invalid("configure an active seller party before preparing ZATCA compliance samples".into()))
}

async fn prepare_compliance_sample_kind(
    pool:&PgPool,business_id:Uuid,actor_id:i64,profile_id:Uuid,environment:&str,invoice_profile:&str,invoice_kind:&str,seller_party:Uuid,reference_number:Option<&str>,phase2_enabled:bool,
)->Result<Value,DocumentSupportError>{
    let scenario=format!("{invoice_profile}:{invoice_kind}");
    if let Some(existing_id)=sqlx::query_scalar::<_,Uuid>(r#"SELECT d.id FROM documents_document d WHERE d.business_id=$1 AND d.metadata->>'zatca_compliance_sample'='true' AND d.metadata->>'zatca_profile_id'=$2 AND d.metadata->>'zatca_compliance_scenario'=$3 ORDER BY d.created_at DESC LIMIT 1"#)
        .bind(business_id).bind(profile_id.to_string()).bind(&scenario).fetch_optional(pool).await? {
        return read_document_api(pool,business_id,existing_id,phase2_enabled).await?.ok_or(DocumentSupportError::NotFound);
    }
    let definition_code=match invoice_kind{"invoice"=>"vat_invoice","credit_note"=>"credit_note","debit_note"=>"debit_note",_=>return Err(DocumentSupportError::Invalid("unsupported compliance sample kind".into()))};
    let definition=sqlx::query_scalar::<_,Uuid>("SELECT id FROM documents_documentdefinition WHERE code=$1 AND is_enabled=TRUE LIMIT 1")
        .bind(definition_code).fetch_optional(pool).await?.ok_or_else(||DocumentSupportError::Invalid(format!("document definition '{definition_code}' is not enabled")))?;
    let lane=if invoice_profile=="standard"{"b2b"}else{"b2c"};
    let mut payload=json!({
        "items":[{"description":"ZATCA onboarding compliance sample","quantity":"1","unit_price":"100.00","discount_value":"0.00","discount_type":"#","vat_rate":"15","unit_type":"EA","vat_category":"standard"}],
        "invoice_profile":invoice_profile,
        "phase2_lane":lane,
        "workspace_area":"phase2",
        "zatca_environment":environment,
        "integration_profile_id":profile_id,
        "payment_means_code":"10",
        "supply_date":Utc::now().date_naive().to_string(),
        "notes":"System-generated ZATCA onboarding compliance sample. Not a customer document."
    });
    if invoice_profile=="standard" {
        payload["buyer"]=json!({
            "name":"ZATCA Compliance Test Buyer",
            "legal_name":"ZATCA Compliance Test Buyer",
            "commercial_registration_number":"1010101010",
            "vat_number":"300000000010003",
            "address":"Compliance Test Street",
            "building_number":"1234",
            "district":"Compliance District",
            "city":"Riyadh",
            "postal_code":"12345",
            "country_code":"SA"
        });
    }
    if let Some(reference)=reference_number.filter(|v|!v.trim().is_empty()) {
        payload["reference_invoice_number"]=json!(reference);
        payload["reference_document_number"]=json!(reference);
        payload["billing_reference_id"]=json!(reference);
        payload["reason"]=json!("ZATCA onboarding compliance sample adjustment");
        payload["note_reason"]=json!("ZATCA onboarding compliance sample adjustment");
    }
    let metadata=json!({
        "workspace_area":"phase2",
        "workspace_label":"ZATCA Phase 2",
        "phase2_isolated":true,
        "zatca_environment":environment,
        "phase2_lane":lane,
        "invoice_profile":invoice_profile,
        "zatca_profile_id":profile_id,
        "integration_profile_id":profile_id,
        "zatca_compliance_sample":true,
        "zatca_compliance_only":true,
        "zatca_compliance_scenario":scenario,
        "exclude_from_business_register":true,
        "customer_delivery_disabled":true,
        "production_submission_disabled":true,
        "runtime_owner":"rust"
    });
    let title=format!("ZATCA compliance sample â€” {} {}",if invoice_profile=="standard"{"Standard"}else{"Simplified"},match invoice_kind{"invoice"=>"Invoice","credit_note"=>"Credit Note","debit_note"=>"Debit Note",_=>"Document"});
    let key=format!("zatca-compliance-sample:{profile_id}:{scenario}");
    create_document_authoritative(pool,business_id,actor_id,CreateDocumentRequest{
        definition,template_version:None,seller_party:Some(seller_party),buyer_party:if lane=="b2b"{Some(seller_party)}else{None},title,document_number:String::new(),issue_date:Some(Utc::now().with_timezone(&chrono::FixedOffset::east_opt(10800).unwrap()).date_naive()),due_date:None,currency:"SAR".into(),input_payload:payload,ui_state:json!({"zatca_compliance_sample":true,"scenario":scenario}),metadata,output_preference:None,workspace_area:Some("phase2".into()),phase2_lane:Some(lane.into()),zatca_environment:Some(environment.into()),document_mode:Some(mode_for_environment(environment).into()),invoice_profile:Some(invoice_profile.into()),allow_phase2_correction:invoice_kind!="invoice",
    },&key,phase2_enabled).await.map_err(DocumentSupportError::from)
}

pub async fn ensure_phase2_snapshot_authoritative(
    pool:&PgPool,business_id:Uuid,actor_id:i64,document_id:Uuid,requested_profile_id:Option<Uuid>,explicit_source_id:Option<Uuid>,
)->Result<Uuid,DocumentSupportError>{
    if let Some(existing)=sqlx::query_scalar::<_,Uuid>("SELECT id FROM zatca_zatcadocumentsnapshot WHERE document_id=$1 AND business_id=$2 AND is_locked=TRUE LIMIT 1").bind(document_id).bind(business_id).fetch_optional(pool).await?{return Ok(existing);}
    let mut tx=pool.begin().await?;
    sqlx::query("SELECT pg_advisory_xact_lock(hashtextextended($1,0))").bind(format!("zatca:snapshot:{document_id}")).execute(&mut *tx).await?;
    if let Some(existing)=sqlx::query_scalar::<_,Uuid>("SELECT id FROM zatca_zatcadocumentsnapshot WHERE document_id=$1 AND business_id=$2 AND is_locked=TRUE LIMIT 1 FOR UPDATE").bind(document_id).bind(business_id).fetch_optional(&mut *tx).await?{tx.commit().await?;return Ok(existing);}
    let doc=load_snapshot_doc_tx(&mut tx,business_id,document_id).await?;
    if !doc.document_mode.starts_with("zatca_phase2_"){return Err(DocumentSupportError::Invalid("only isolated Phase 2 documents can be frozen for ZATCA".into()));}
    let source_id=explicit_source_id.or_else(||json_uuid_opt(&doc.metadata,"source_document_id")).filter(|id|*id!=document_id);
    let source_profile_id=if let Some(source_id)=source_id {
        sqlx::query_scalar::<_,Uuid>("SELECT r.integration_profile_id FROM zatca_zatcadocumentrecord r JOIN documents_document d ON d.id=r.document_id WHERE r.document_id=$1 AND d.business_id=$2 LIMIT 1")
            .bind(source_id).bind(business_id).fetch_optional(&mut *tx).await?
    } else { None };
    let profile_id=requested_profile_id.or_else(||json_uuid_opt(&doc.metadata,"zatca_profile_id")).or(doc.record_profile_id).or(source_profile_id)
        .ok_or_else(||DocumentSupportError::Invalid("Phase 2 document is not bound to a ZATCA integration profile".into()))?;
    let profile=load_profile_tx(&mut tx,business_id,profile_id).await?;
    let expected_mode=mode_for_environment(&profile.environment);
    if doc.document_mode!=expected_mode{return Err(DocumentSupportError::Invalid("document mode does not match the selected ZATCA profile environment".into()));}
    let is_correction_draft=doc.metadata.get("correction_kind").is_some()||doc.metadata.get("corrected_from_document_id").is_some();
    if doc.document_number.trim().is_empty()&&is_correction_draft{return Err(DocumentSupportError::Invalid("assign a new document number before submitting this Phase 2 correction".into()));}
    let frozen_number=if doc.document_number.trim().is_empty(){format!("ZATCA-{}",document_id.simple().to_string()[..12].to_ascii_uppercase())}else{doc.document_number.trim().to_owned()};
    if let Some(original)=json_uuid_opt(&doc.metadata,"corrected_from_document_id") {
        sqlx::query("SELECT pg_advisory_xact_lock(hashtextextended($1,0))").bind(format!("zatca:technical-replacement:{original}")).execute(&mut *tx).await?;
        let taken:bool=sqlx::query_scalar("SELECT EXISTS(SELECT 1 FROM zatca_zatcadocumentsnapshot WHERE business_id=$1 AND is_locked=TRUE AND document_id<>$2 AND frozen_metadata->>'corrected_from_document_id'=$3)")
            .bind(business_id).bind(doc.id).bind(original.to_string()).fetch_one(&mut *tx).await?;
        if taken{return Err(DocumentSupportError::Invalid("A replacement for this rejected invoice is already frozen; continue with that replacement instead of issuing a duplicate.".into()));}
    }
    let (canonical,invoice_kind,invoice_profile,seller,buyer,lines)=build_zatca_canonical(&mut tx,business_id,actor_id,profile.id,&doc,&frozen_number).await?;
    if doc.metadata.get("zatca_compliance_only").and_then(Value::as_bool)!=Some(true) {
        docgen_zatca_evidence::validate_customer_content(&canonical,&invoice_profile).map_err(|e|DocumentSupportError::Invalid(e.to_string()))?;
    }
    if let Some(requested)=requested_profile_id{if requested!=profile.id{return Err(DocumentSupportError::Invalid("requested profile does not match the document profile".into()));}}
    let source_payload_hash=sha256_json(&json!({"document_id":doc.id,"document_number":doc.document_number,"input_payload":doc.input_payload,"normalized_payload":doc.normalized_payload,"metadata":doc.metadata,"subtotal":money_string(doc.subtotal_amount),"discount":money_string(doc.discount_amount),"tax":money_string(doc.tax_amount),"total":money_string(doc.total_amount)}));
    let canonical_payload_hash=sha256_json(&canonical);
    let snapshot_payload=json!({"document_id":doc.id,"source_document_id":source_id,"environment":profile.environment,"document_mode":doc.document_mode,"invoice_kind":invoice_kind,"invoice_profile":invoice_profile,"frozen_document_number":frozen_number,"frozen_source_document_number":source_id.and_then(|_|doc.metadata.get("source_document_number").and_then(Value::as_str).map(str::to_owned)).unwrap_or_default(),"canonical_payload":canonical,"source_payload_hash":source_payload_hash});
    let snapshot_hash=sha256_json(&snapshot_payload);
    let snapshot_id=Uuid::new_v4();
    let frozen_source_number=doc.metadata.get("source_document_number").and_then(Value::as_str).unwrap_or("").to_owned();
    let totals=json!({"subtotal_amount":money_string(doc.subtotal_amount),"discount_amount":money_string(doc.discount_amount),"tax_amount":money_string(doc.tax_amount),"total_amount":money_string(doc.total_amount),"currency":doc.currency});
    sqlx::query(r#"INSERT INTO zatca_zatcadocumentsnapshot(id,created_at,updated_at,business_id,document_id,source_document_id,integration_profile_id,frozen_by_id,environment,document_mode,invoice_kind,invoice_profile,snapshot_version,frozen_document_number,frozen_source_document_number,frozen_title,frozen_issue_date,frozen_currency,frozen_input_payload,frozen_normalized_payload,frozen_computed_snapshot,frozen_metadata,frozen_seller,frozen_buyer,frozen_lines,frozen_totals,frozen_canonical_payload,source_payload_hash,canonical_payload_hash,snapshot_hash,source_updated_at,frozen_at,is_locked,notes)
        VALUES($1,NOW(),NOW(),$2,$3,$4,$5,$6,$7,$8,$9,$10,1,$11,$12,$13,$14,$15,$16,$17,$18,$19,$20,$21,$22,$23,$24,$25,$26,$27,$28,NOW(),TRUE,'Frozen by authoritative Rust runtime. XML/signing/submission must use this payload.')"#)
        .bind(snapshot_id).bind(business_id).bind(document_id).bind(source_id).bind(profile.id).bind(actor_id).bind(&profile.environment).bind(&doc.document_mode).bind(&invoice_kind).bind(&invoice_profile).bind(&frozen_number).bind(&frozen_source_number).bind(&doc.title).bind(doc.issue_date).bind(&doc.currency).bind(&doc.input_payload).bind(&doc.normalized_payload).bind(&doc.computed_snapshot).bind(&doc.metadata).bind(&seller).bind(&buyer).bind(json!({"items":lines})).bind(&totals).bind(&canonical).bind(&source_payload_hash).bind(&canonical_payload_hash).bind(&snapshot_hash).bind(doc.updated_at).execute(&mut *tx).await?;
    let mut metadata=doc.metadata.as_object().cloned().unwrap_or_default();
    metadata.insert("zatca_snapshot_id".into(),json!(snapshot_id));metadata.insert("zatca_snapshot_hash".into(),json!(snapshot_hash));metadata.insert("zatca_snapshot_frozen_at".into(),json!(Utc::now().to_rfc3339()));metadata.insert("zatca_frozen_document_number".into(),json!(frozen_number));metadata.insert("zatca_source_payload_hash".into(),json!(source_payload_hash));metadata.insert("phase2_payload_source".into(),json!("frozen_snapshot"));metadata.insert("zatca_profile_id".into(),json!(profile.id));
    sqlx::query("UPDATE documents_document SET document_number=$2,metadata=$3,updated_at=NOW() WHERE id=$1 AND business_id=$4").bind(document_id).bind(&frozen_number).bind(Value::Object(metadata)).bind(business_id).execute(&mut *tx).await?;
    tx.commit().await?;Ok(snapshot_id)
}

#[derive(Debug,FromRow)]
struct SnapshotDoc{id:Uuid,definition_code:String,document_number:String,title:String,document_mode:String,issue_date:Option<NaiveDate>,due_date:Option<NaiveDate>,currency:String,seller_party_id:Option<Uuid>,buyer_party_id:Option<Uuid>,input_payload:Value,normalized_payload:Value,computed_snapshot:Value,metadata:Value,subtotal_amount:Decimal,discount_amount:Decimal,tax_amount:Decimal,total_amount:Decimal,created_at:DateTime<Utc>,updated_at:DateTime<Utc>,record_profile_id:Option<Uuid>}

#[derive(Debug,FromRow)] struct Phase2SourceContext{record_id:Uuid,profile_id:Uuid,environment:String,invoice_kind:String,invoice_profile:String,compliance_status:String,invoice_counter_value:i32}

async fn load_phase2_source_context(pool:&PgPool,business_id:Uuid,source:&SourceDocument)->Result<Phase2SourceContext,DocumentSupportError>{
    if !source.document_mode.starts_with("zatca_phase2_"){return Err(DocumentSupportError::Invalid("this action is available only for isolated Phase 2 documents".into()));}
    sqlx::query_as::<_,Phase2SourceContext>(r#"SELECT r.id AS record_id,r.integration_profile_id AS profile_id,p.environment,r.invoice_kind,r.invoice_profile,r.compliance_status,r.invoice_counter_value::int AS invoice_counter_value FROM zatca_zatcadocumentrecord r JOIN zatca_zatcaintegrationprofile p ON p.id=r.integration_profile_id WHERE r.document_id=$1 AND r.business_id=$2 AND p.is_active=TRUE"#).bind(source.id).bind(business_id).fetch_optional(pool).await?.ok_or_else(||DocumentSupportError::Invalid("source Phase 2 document has no active ZATCA evidence/profile binding".into()))
}

async fn load_snapshot_doc_tx(tx:&mut Transaction<'_,Postgres>,business_id:Uuid,document_id:Uuid)->Result<SnapshotDoc,DocumentSupportError>{
    sqlx::query_as::<_,SnapshotDoc>(r#"SELECT d.id,def.code AS definition_code,d.document_number,d.title,d.document_mode,d.issue_date,d.due_date,d.currency,d.seller_party_id,d.buyer_party_id,d.input_payload,d.normalized_payload,d.computed_snapshot,d.metadata,d.subtotal_amount,d.discount_amount,d.tax_amount,d.total_amount,d.created_at,d.updated_at,r.integration_profile_id AS record_profile_id FROM documents_document d JOIN documents_documentdefinition def ON def.id=d.definition_id LEFT JOIN zatca_zatcadocumentrecord r ON r.document_id=d.id WHERE d.id=$1 AND d.business_id=$2 FOR UPDATE OF d"#).bind(document_id).bind(business_id).fetch_optional(&mut **tx).await?.ok_or(DocumentSupportError::NotFound)
}

async fn build_zatca_canonical(tx:&mut Transaction<'_,Postgres>,business_id:Uuid,actor_id:i64,profile_id:Uuid,doc:&SnapshotDoc,document_number:&str)->Result<(Value,String,String,Value,Value,Vec<Value>),DocumentSupportError>{
    if doc.currency.trim().to_ascii_uppercase()!="SAR" {
        return Err(DocumentSupportError::Invalid("Phase 2 currently supports SAR document currency only; an exchange rate cannot relabel a foreign-currency invoice.".into()));
    }
    let base=if doc.normalized_payload.is_object(){doc.normalized_payload.clone()}else{doc.input_payload.clone()};
    let normalized=canonicalize_document_payload(&doc.definition_code,&base).map_err(DocumentSupportError::Invalid)?;
    let payload=normalized.payload.as_object().cloned().unwrap_or_default();
    let seller=party_snapshot_tx(tx,business_id,doc.seller_party_id,true,&payload).await?;
    let taxpayer: String=sqlx::query_scalar("SELECT COALESCE(NULLIF(p.metadata->>'credential_taxpayer_vat_number',''),NULLIF(p.metadata->>'csr_organization_identifier',''),b.vat_number) FROM zatca_zatcaintegrationprofile p JOIN documents_businessaccount b ON b.id=p.business_id WHERE p.id=$1 AND b.id=$2")
        .bind(profile_id).bind(business_id).fetch_one(&mut **tx).await?;
    validate_snapshot_taxpayer(&seller,&taxpayer)?;
    let buyer=party_snapshot_tx(tx,business_id,doc.buyer_party_id,false,&payload).await?;
    let invoice_kind=match doc.definition_code.as_str(){"credit_note"=>"credit_note","debit_note"=>"debit_note",_=>"invoice"}.to_owned();
    let explicit_profile=text_from(&payload,["invoice_profile","profile"]);let explicit_lane=text_from(&payload,["phase2_lane","lane"]);
    let buyer_vat=buyer.get("vat_number").and_then(Value::as_str).unwrap_or("");
    let invoice_profile=if matches!(explicit_profile.as_str(),"simplified"|"b2c"|"reporting")||matches!(explicit_lane.as_str(),"b2c"|"reporting"|"simplified")||payload.get("is_simplified").and_then(Value::as_bool)==Some(true){"simplified"}else if matches!(explicit_profile.as_str(),"standard"|"b2b"|"clearance")||matches!(explicit_lane.as_str(),"b2b"|"clearance"|"standard")||!buyer_vat.trim().is_empty(){"standard"}else{"simplified"}.to_owned();
    let items=payload.get("items").and_then(Value::as_array).cloned().unwrap_or_default();
    if items.is_empty(){return Err(DocumentSupportError::Invalid("Phase 2 snapshot requires at least one invoice line".into()));}
    let lines=items.iter().enumerate().map(|(idx,item)|{let obj=item.as_object().cloned().unwrap_or_default();let net=first_value(&obj,["taxable_amount","line_total","subtotal"],"0.00");let tax=first_value(&obj,["tax_amount","vat_amount"],"0.00");let gross=first_value(&obj,["net_amount","total_amount","gross_amount"],"0.00");json!({"index":idx+1,"description":first_text(&obj,["description","name"]).unwrap_or_default(),"description_ar":first_text(&obj,["description_ar","descriptionAr"]).unwrap_or_default(),"quantity":first_value(&obj,["quantity"],"1.00"),"unit_price":first_value(&obj,["unit_price","rate","price"],"0.00"),"net_amount":net,"tax_amount":tax,"gross_amount":gross,"vat_rate":first_value(&obj,["vat_rate","tax_rate"],"15.00"),"vat_category":first_text(&obj,["vat_category"]).unwrap_or_else(||"standard".into()),"item_code":first_text(&obj,["item_code","sku"]).unwrap_or_default(),"unit_code":canonical_unit_code(&first_text(&obj,["unit_type","unit_code"]).unwrap_or_else(||"PCE".into())),"discount_amount":first_value(&obj,["discount_amount"],"0.00"),"tax_exemption_reason_code":first_text(&obj,["tax_exemption_reason_code","taxExemptionReasonCode"]).unwrap_or_default(),"tax_exemption_reason":first_text(&obj,["tax_exemption_reason","taxExemptionReason"]).unwrap_or_default()})}).collect::<Vec<_>>();
    let document_type_code=first_text(&payload,["document_type_code","documentTypeCode"]).unwrap_or_else(||match invoice_kind.as_str(){"credit_note"=>"381".into(),"debit_note"=>"383".into(),_=>"388".into()});
    if !matches!(document_type_code.as_str(),"388"|"386"|"381"|"383"){return Err(DocumentSupportError::Invalid("unsupported ZATCA InvoiceTypeCode".into()));}
    if document_type_code=="386" && doc.definition_code!="vat_invoice"{return Err(DocumentSupportError::Invalid("ZATCA prepayment type code 386 is valid only for VAT invoice drafts".into()));}
    if document_type_code=="386" && payload.get("prepayment_references").and_then(Value::as_array).is_some_and(|rows|!rows.is_empty()){return Err(DocumentSupportError::Invalid("a prepayment invoice cannot itself apply another prepayment".into()));}
    let adjustments=payload.get("adjustments").and_then(Value::as_array).cloned().unwrap_or_default();
    let charge_total=decimal_map(&payload,"charge_total");
    let deduction_total=decimal_map(&payload,"deduction_total");
    let adjustment_total=decimal_map(&payload,"adjustment_total");
    let adjustment_tax_total=decimal_map(&payload,"adjustment_tax_total");
    let computed_subtotal=normalized.subtotal.round_dp(2);let computed_tax=normalized.tax.round_dp(2);let computed_total=normalized.total.round_dp(2);
    if (computed_subtotal-doc.subtotal_amount.round_dp(2)).abs()>Decimal::new(1,2)||(computed_tax-doc.tax_amount.round_dp(2)).abs()>Decimal::new(1,2)||(computed_total-doc.total_amount.round_dp(2)).abs()>Decimal::new(1,2){return Err(DocumentSupportError::Invalid("Phase 2 draft totals changed after authoritative server canonicalization; save the recalculated draft before validation".into()));}
    let prepayment_refs=payload.get("prepayment_references").and_then(Value::as_array).cloned().unwrap_or_default();
    let (prepayment_references,prepaid_amount)=if document_type_code=="386"{(Vec::new(),Decimal::ZERO)}else{validate_prepayment_applications_tx(tx,business_id,actor_id,profile_id,doc,&invoice_profile,&prepayment_refs).await?};
    if prepaid_amount>computed_total{return Err(DocumentSupportError::Invalid("applied prepayments cannot exceed the invoice tax-inclusive total".into()));}
    let payable_amount=(computed_total-prepaid_amount).round_dp(2);
    let previous=first_text(&payload,["previous_invoice_number","reference_invoice_number","reference_document_number","billing_reference_id"]).unwrap_or_default();
    let reason=first_text(&payload,["note_reason","reason","correction_reason"]).unwrap_or_default();
    let issue=doc.issue_date.ok_or_else(||DocumentSupportError::Invalid("Phase 2 invoice issue date is required".into()))?;
    let now=Utc::now();
    let supply_date=first_text(&payload,["supply_date"]).unwrap_or_default();
    let supply_end_date=first_text(&payload,["supply_end_date"]).unwrap_or_default();
    let summary=payload.get("transaction_flags").and_then(|v|v.get("summary")).and_then(Value::as_bool)==Some(true);
    if invoice_profile=="simplified" && summary && buyer.get("name").and_then(Value::as_str).unwrap_or("").trim().is_empty() {
        return Err(DocumentSupportError::Invalid("A simplified summary invoice requires the actual named buyer.".into()));
    }
    if invoice_profile=="simplified" && summary && (supply_date.is_empty() || supply_end_date.is_empty()) {
        return Err(DocumentSupportError::Invalid("A simplified summary invoice requires both supply start and end dates.".into()));
    }
    for (label,value) in [("Supply date",&supply_date),("Supply end date",&supply_end_date)] {
        if !value.is_empty(){let date=NaiveDate::parse_from_str(value,"%Y-%m-%d").map_err(|_|DocumentSupportError::Invalid(format!("{label} is invalid.")))?;
            if date>now.with_timezone(&chrono::FixedOffset::east_opt(10800).unwrap()).date_naive(){return Err(DocumentSupportError::Invalid(format!("{label} cannot be in the future.")));}}
    }
    if !supply_end_date.is_empty() && (supply_date.is_empty() || supply_end_date<supply_date){return Err(DocumentSupportError::Invalid("Supply end date must be on/after the supply start date.".into()));}
    let mut reporting_origin=now;
    let mut correction_source=Value::Null;
    let issued_at=if invoice_profile=="simplified" && json_uuid_opt(&doc.metadata,"corrected_from_document_id").is_some(){
        let source_id=json_uuid_opt(&doc.metadata,"corrected_from_document_id").unwrap();
        let original=sqlx::query(r#"SELECT r.id,s.frozen_canonical_payload AS canonical
            FROM zatca_zatcadocumentrecord r JOIN zatca_zatcadocumentsnapshot s ON s.document_id=r.document_id AND s.integration_profile_id=r.integration_profile_id AND s.is_locked=TRUE
            JOIN documents_documentrelation link ON link.to_document_id=r.document_id AND link.from_document_id=$4 AND link.relation_type='replaces'
            WHERE r.document_id=$1 AND r.business_id=$2 AND r.integration_profile_id=$3 AND r.invoice_profile='simplified'
              AND r.compliance_status='phase2_rejected' AND r.is_immutable FOR SHARE OF r,s"#)
            .bind(source_id).bind(business_id).bind(profile_id).bind(doc.id).fetch_optional(&mut **tx).await?
            .ok_or_else(||DocumentSupportError::Invalid("A simplified correction requires its rejected, same-unit original and retained replacement relationship.".into()))?;
        let canonical:Value=original.try_get("canonical")?;
        if canonical.get("issue_date").and_then(Value::as_str)!=Some(issue.to_string().as_str()){return Err(DocumentSupportError::Invalid("Keep the original transaction date for a rejected simplified invoice.".into()));}
        reporting_origin=docgen_zatca_evidence::reporting_origin(&canonical).map_err(|e|DocumentSupportError::Invalid(e.to_string()))?;
        correction_source=json!({"document_id":source_id,"record_id":original.try_get::<Uuid,_>("id")?});
        now.with_timezone(&chrono::FixedOffset::east_opt(10800).unwrap())
    }else{
        if let Some(value)=first_text(&payload,["transaction_completed_at"]){
            let transaction=DateTime::parse_from_rfc3339(&value).map_err(|_|DocumentSupportError::Invalid("Transaction completion time must include its timezone.".into()))?.with_timezone(&Utc);
            if transaction>now{return Err(DocumentSupportError::Invalid("Transaction completion cannot be in the future.".into()));}
            reporting_origin=transaction;
        }else if !supply_date.is_empty(){
            let date=NaiveDate::parse_from_str(&supply_date,"%Y-%m-%d").map_err(|_|DocumentSupportError::Invalid("Supply date is invalid.".into()))?;
            let start=date.and_hms_opt(0,0,0).unwrap().and_local_timezone(chrono::FixedOffset::east_opt(10800).unwrap()).single().unwrap().with_timezone(&Utc);
            reporting_origin=reporting_origin.min(start);
        }
        docgen_zatca_evidence::generation_instant(issue,now).map_err(|e|DocumentSupportError::Invalid(e.to_string()))?
    };
    let metadata=canonical_phase2_metadata(&payload);
    let canonical=json!({"document_id":doc.id,"document_number":document_number,"document_code":doc.definition_code,"document_type_code":document_type_code,"invoice_kind":invoice_kind,"invoice_profile":invoice_profile,"issue_date":issue.to_string(),"due_date":doc.due_date.map(|v|v.to_string()),"issue_datetime":issued_at.to_rfc3339(),"generation_datetime":issued_at.to_rfc3339(),"reporting_origin":reporting_origin.to_rfc3339(),"technical_resubmission_source":correction_source,"supply_date":supply_date,"supply_end_date":supply_end_date,"metadata":metadata,"transaction_flags":payload.get("transaction_flags").cloned().unwrap_or_else(||json!({})),"currency_code":"SAR","tax_currency_code":"SAR","seller":seller,"buyer":buyer,"lines":lines,"document_adjustments":adjustments,"references":if previous.is_empty(){json!([])}else{json!([{"reference_type":"reference_document_number","value":previous}])},"prepayment_references":prepayment_references,"subtotal_amount":money_string(computed_subtotal),"discount_amount":money_string(deduction_total),"charge_total_amount":money_string(charge_total),"adjustment_amount":money_string(adjustment_total),"adjustment_tax_amount":money_string(adjustment_tax_total),"tax_amount":money_string(computed_tax),"total_amount":money_string(computed_total),"prepaid_amount":money_string(prepaid_amount),"payable_amount":money_string(payable_amount),"previous_invoice_number":previous,"note_reason":reason});
    let lines_out=canonical.get("lines").and_then(Value::as_array).cloned().unwrap_or_default();Ok((canonical,invoice_kind,invoice_profile,seller,buyer,lines_out))
}

#[derive(Debug, Clone)]
struct PrepaymentVatBucket {
    vat_category: String,
    vat_rate: Decimal,
    tax_exemption_reason_code: String,
    tax_exemption_reason: String,
    taxable: Decimal,
    vat: Decimal,
}

fn canonical_phase2_metadata(payload: &serde_json::Map<String, Value>) -> Value {
    let mut metadata = serde_json::Map::new();
    // Code 1 means unspecified. Never turn a missing method into a cash claim.
    metadata.insert("payment_means_code".into(), json!(first_text(payload,["payment_means_code"]).unwrap_or_else(||"1".into())));
    for (key, aliases) in [("buyer_reference", ["buyer_reference", "reference"]), ("order_reference", ["order_reference", "purchase_order_number"])] {
        if let Some(value) = first_text(payload, aliases).filter(|v|!v.is_empty()) { metadata.insert(key.into(), json!(value)); }
    }
    Value::Object(metadata)
}

fn validate_snapshot_taxpayer(seller: &Value, taxpayer: &str) -> Result<(), DocumentSupportError> {
    let actual=seller.get("vat_number").and_then(Value::as_str).unwrap_or("").trim();
    if taxpayer.trim().is_empty() || actual!=taxpayer.trim() { return Err(DocumentSupportError::Invalid("Invoice seller VAT must match the taxpayer bound to the selected EGS; choose the correct seller or onboard its own business/EGS".into())); }
    Ok(())
}

fn canonical_unit_code(unit: &str) -> String {
    match unit.trim().to_ascii_lowercase().as_str() {
        "qty" | "unit" => "C62", "each" => "EA", "piece" => "PCE",
        "hour" => "HUR", "day" => "DAY", "week" => "WEE", "month" => "MON", "year" => "ANN",
        "meter" => "MTR", "centimeter" => "CMT", "millimeter" => "MMT", "kilometer" => "KMT",
        "square meter" => "MTK", "square foot" => "FTK", "cubic meter" => "MTQ",
        "foot" => "FOT", "inch" => "INH", "yard" => "YRD",
        "kg" => "KGM", "gram" => "GRM", "ton" => "TNE", "pound" => "LBR",
        "liter" => "LTR", "milliliter" => "MLT",
        // Unknown labels remain visible to validation; they are never silently
        // changed to 'each'. Explicit UN/ECE codes are checked by the SDK.
        _ => return unit.trim().to_ascii_uppercase(),
    }.into()
}

impl PrepaymentVatBucket {
    fn gross(&self) -> Decimal { (self.taxable + self.vat).round_dp(2) }
}

#[cfg(test)]
mod prepayment_tests {
    use super::*;

    #[test]
    fn compliance_samples_support_isolated_test_environments_and_reject_disabled_profiles() {
        for environment in ["production", "simulation", "sandbox"] {
            assert!(validate_compliance_sample_profile(environment, true, true).is_ok());
            assert!(validate_compliance_sample_profile(environment, false, true).is_err());
            assert!(validate_compliance_sample_profile(environment, true, false).is_err());
        }
        assert!(validate_compliance_sample_profile("unknown", true, true).is_err());
        assert_eq!(mode_for_environment("production"), "zatca_phase2_production");
        assert_eq!(mode_for_environment("simulation"), "zatca_phase2_sandbox");
        assert_eq!(mode_for_environment("sandbox"), "zatca_phase2_sandbox");
    }

    #[test]
    fn phase2_snapshot_preserves_selected_payment_reference_and_units() {
        let input=json!({"payment_means_code":"42","reference":"PO-2026-001"});
        let metadata=canonical_phase2_metadata(input.as_object().unwrap());
        assert_eq!(metadata["payment_means_code"], "42");
        assert_eq!(metadata["buyer_reference"], "PO-2026-001");
        assert_eq!(canonical_unit_code("Square Meter"), "MTK");
        assert_eq!(canonical_unit_code("HUR"), "HUR");
        assert_eq!(canonical_unit_code("Custom workload"), "CUSTOM WORKLOAD");
        assert_eq!(canonical_phase2_metadata(json!({}).as_object().unwrap())["payment_means_code"], "1");
        assert!(validate_snapshot_taxpayer(&json!({"vat_number":"300526831400003"}),"300526831400003").is_ok());
        assert!(validate_snapshot_taxpayer(&json!({"vat_number":"300526831400003"}),"310000000110003").is_err());
    }

    #[test]
    fn partial_prepayment_preserves_actual_exemption_and_rejects_conflicting_reasons() {
        let mut source = json!({"lines":[{"vat_category":"zero_rated", "vat_rate":"0", "net_amount":"100", "tax_amount":"0", "tax_exemption_reason_code":"VATEX-SA-33", "tax_exemption_reason":"Export of services"}]});
        let mut buckets = source_prepayment_vat_breakdown(&source).unwrap();
        let applied = allocate_prepayment_amount(&mut buckets, Decimal::new(2000, 2)).unwrap();
        assert_eq!(applied[0].tax_exemption_reason_code, "VATEX-SA-33");
        assert_eq!(applied[0].tax_exemption_reason, "Export of services");
        assert_eq!(applied[0].gross(), Decimal::new(2000, 2));
        assert_eq!(buckets[0].gross(), Decimal::new(8000, 2));
        let mut conflicting = source["lines"][0].clone();
        conflicting["tax_exemption_reason_code"] = json!("VATEX-SA-32");
        source["lines"].as_array_mut().unwrap().push(conflicting);
        assert!(source_prepayment_vat_breakdown(&source).is_err());
    }
}

fn canonical_prepayment_vat_category(value: Option<&Value>) -> String {
    match value.and_then(value_text).unwrap_or_default().trim().to_ascii_lowercase().replace('-', "_").as_str() {
        "z" | "zero" | "zero_rated" => "zero_rated",
        "e" | "exempt" | "exemption" => "exempt",
        "o" | "out_of_scope" | "outside_scope" => "outside_scope",
        _ => "standard",
    }.to_owned()
}

fn prepayment_bucket_key(category: &str, rate: Decimal) -> String {
    format!("{}|{}", category, money_string(rate))
}

fn source_prepayment_vat_breakdown(source: &Value) -> Result<Vec<PrepaymentVatBucket>, DocumentSupportError> {
    let mut grouped: BTreeMap<String, PrepaymentVatBucket> = BTreeMap::new();
    for line in source.get("lines").and_then(Value::as_array).cloned().unwrap_or_default() {
        let category = canonical_prepayment_vat_category(line.get("vat_category"));
        let rate = decimal_value(line.get("vat_rate"));
        let key = prepayment_bucket_key(&category, rate);
        let reason_code = line.get("tax_exemption_reason_code").and_then(Value::as_str).unwrap_or("").to_owned();
        let reason = line.get("tax_exemption_reason").and_then(Value::as_str).unwrap_or("").to_owned();
        let entry = grouped.entry(key).or_insert(PrepaymentVatBucket { vat_category: category, vat_rate: rate, tax_exemption_reason_code: reason_code.clone(), tax_exemption_reason: reason.clone(), taxable: Decimal::ZERO, vat: Decimal::ZERO });
        if entry.tax_exemption_reason_code != reason_code || entry.tax_exemption_reason != reason {
            return Err(DocumentSupportError::Invalid("prepayment source has inconsistent exemption reasons for the same VAT category and rate".into()));
        }
        entry.taxable += decimal_value(line.get("net_amount"));
        entry.vat += decimal_value(line.get("tax_amount"));
    }
    for adjustment in source.get("document_adjustments").and_then(Value::as_array).cloned().unwrap_or_default() {
        let category = canonical_prepayment_vat_category(adjustment.get("vat_category"));
        let rate = decimal_value(adjustment.get("vat_rate"));
        let key = prepayment_bucket_key(&category, rate);
        let reason_code = adjustment.get("tax_exemption_reason_code").and_then(Value::as_str).unwrap_or("").to_owned();
        let reason = adjustment.get("tax_exemption_reason").and_then(Value::as_str).unwrap_or("").to_owned();
        let entry = grouped.entry(key).or_insert(PrepaymentVatBucket { vat_category: category, vat_rate: rate, tax_exemption_reason_code: reason_code.clone(), tax_exemption_reason: reason.clone(), taxable: Decimal::ZERO, vat: Decimal::ZERO });
        if entry.tax_exemption_reason_code != reason_code || entry.tax_exemption_reason != reason {
            return Err(DocumentSupportError::Invalid("prepayment source has inconsistent exemption reasons for the same VAT category and rate".into()));
        }
        entry.taxable += decimal_value(adjustment.get("signed_amount"));
        entry.vat += decimal_value(adjustment.get("signed_tax_amount"));
    }
    let mut rows = grouped.into_values().map(|mut row| { row.taxable = row.taxable.round_dp(2); row.vat = row.vat.round_dp(2); row }).filter(|row| row.gross() > Decimal::ZERO).collect::<Vec<_>>();
    rows.sort_by(|a,b| prepayment_bucket_key(&a.vat_category,a.vat_rate).cmp(&prepayment_bucket_key(&b.vat_category,b.vat_rate)));
    if rows.is_empty() { return Err(DocumentSupportError::Invalid("prepayment source VAT-category breakdown cannot be reconstructed from the frozen canonical payload".into())); }
    for row in &rows {
        if row.taxable < Decimal::ZERO || row.vat < Decimal::ZERO { return Err(DocumentSupportError::Invalid("prepayment source contains a negative VAT-category balance that cannot be safely applied".into())); }
        if row.vat_category != "standard" && !row.vat_rate.is_zero() { return Err(DocumentSupportError::Invalid("zero-rated, exempt and out-of-scope prepayment categories must use a 0% rate".into())); }
        let expected = (row.taxable * row.vat_rate / Decimal::new(100,0)).round_dp(2);
        if expected != row.vat { return Err(DocumentSupportError::Invalid("prepayment source VAT-category tax does not reconcile with its frozen taxable amount and rate".into())); }
    }
    Ok(rows)
}

fn allocate_prepayment_amount(buckets: &mut [PrepaymentVatBucket], amount: Decimal) -> Result<Vec<PrepaymentVatBucket>, DocumentSupportError> {
    let amount = amount.round_dp(2);
    let available = buckets.iter().map(PrepaymentVatBucket::gross).sum::<Decimal>().round_dp(2);
    if amount <= Decimal::ZERO || amount > available { return Err(DocumentSupportError::Invalid("prepayment category allocation exceeds the remaining source balance".into())); }
    let active = buckets.iter().enumerate().filter(|(_,row)| row.gross() > Decimal::ZERO).map(|(idx,_)| idx).collect::<Vec<_>>();
    let cent = Decimal::new(1,2);
    let mut gross_allocations = active.iter().map(|idx| {
        let gross = buckets[*idx].gross();
        (amount * gross / available).round_dp(2).min(gross)
    }).collect::<Vec<_>>();
    let mut delta = (amount-gross_allocations.iter().copied().sum::<Decimal>()).round_dp(2);
    while !delta.is_zero() {
        let mut changed = false;
        if delta > Decimal::ZERO {
            for (position,idx) in active.iter().copied().enumerate() {
                if delta < cent { break; }
                let room = (buckets[idx].gross()-gross_allocations[position]).round_dp(2);
                if room >= cent { gross_allocations[position]+=cent;delta=(delta-cent).round_dp(2);changed=true; }
                if delta.is_zero() { break; }
            }
        } else {
            for gross in &mut gross_allocations {
                if -delta < cent { break; }
                if *gross >= cent { *gross-=cent;delta=(delta+cent).round_dp(2);changed=true; }
                if delta.is_zero() { break; }
            }
        }
        if !changed { return Err(DocumentSupportError::Invalid("prepayment VAT-category currency rounding could not be reconciled safely".into())); }
    }
    let mut allocations = Vec::new();
    for (position,idx) in active.into_iter().enumerate() {
        let gross = gross_allocations[position];
        if gross <= Decimal::ZERO { continue; }
        let bucket_gross = buckets[idx].gross();
        let full = gross == bucket_gross;
        let (taxable, vat) = if full {
            (buckets[idx].taxable, buckets[idx].vat)
        } else if buckets[idx].vat_rate.is_zero() {
            (gross, Decimal::ZERO)
        } else {
            let taxable = (gross * Decimal::new(100,0) / (Decimal::new(100,0) + buckets[idx].vat_rate)).round_dp(2);
            (taxable, (gross-taxable).round_dp(2))
        };
        if taxable > buckets[idx].taxable || vat > buckets[idx].vat { return Err(DocumentSupportError::Invalid("prepayment category allocation would exceed the remaining frozen VAT-category balance".into())); }
        let expected = (taxable * buckets[idx].vat_rate / Decimal::new(100,0)).round_dp(2);
        if expected != vat { return Err(DocumentSupportError::Invalid("prepayment category allocation cannot satisfy the frozen VAT rate after currency rounding".into())); }
        buckets[idx].taxable = (buckets[idx].taxable-taxable).round_dp(2);
        buckets[idx].vat = (buckets[idx].vat-vat).round_dp(2);
        allocations.push(PrepaymentVatBucket { vat_category: buckets[idx].vat_category.clone(), vat_rate: buckets[idx].vat_rate, tax_exemption_reason_code: buckets[idx].tax_exemption_reason_code.clone(), tax_exemption_reason: buckets[idx].tax_exemption_reason.clone(), taxable, vat });
    }
    let allocated = allocations.iter().map(PrepaymentVatBucket::gross).sum::<Decimal>().round_dp(2);
    if allocated != amount { return Err(DocumentSupportError::Invalid("prepayment VAT-category allocation did not reconcile to the requested amount".into())); }
    Ok(allocations)
}

async fn validate_prepayment_applications_tx(tx:&mut Transaction<'_,Postgres>,business_id:Uuid,actor_id:i64,profile_id:Uuid,target:&SnapshotDoc,invoice_profile:&str,refs:&[Value])->Result<(Vec<Value>,Decimal),DocumentSupportError>{
    let mut normalized=Vec::new();let mut total_applied=Decimal::ZERO;
    let mut ids=Vec::new();
    for raw in refs { let obj=raw.as_object().ok_or_else(||DocumentSupportError::Invalid("prepayment_references entries must be objects".into()))?;let id=first_text(obj,["invoice_id","invoiceId"]).and_then(|v|Uuid::parse_str(&v).ok()).ok_or_else(||DocumentSupportError::Invalid("each prepayment application requires a valid invoice_id".into()))?;if id==target.id{return Err(DocumentSupportError::Invalid("an invoice cannot apply itself as a prepayment".into()));}ids.push(id); }
    ids.sort();ids.dedup();
    if ids.len()!=refs.len(){return Err(DocumentSupportError::Invalid("duplicate prepayment invoice references are not allowed".into()));}
    for id in ids { sqlx::query("SELECT pg_advisory_xact_lock(hashtextextended($1,0))").bind(format!("zatca:prepayment:{id}")).execute(&mut **tx).await?; }
    for raw in refs {
        let obj=raw.as_object().unwrap();let source_id=first_text(obj,["invoice_id","invoiceId"]).and_then(|v|Uuid::parse_str(&v).ok()).unwrap();
        let row=sqlx::query(r#"SELECT d.document_number,d.buyer_party_id,d.currency,d.document_mode,s.integration_profile_id,s.invoice_profile,s.frozen_canonical_payload,r.compliance_status FROM documents_document d JOIN zatca_zatcadocumentsnapshot s ON s.document_id=d.id AND s.business_id=d.business_id AND s.is_locked=TRUE JOIN zatca_zatcadocumentrecord r ON r.document_id=d.id AND r.business_id=d.business_id WHERE d.id=$1 AND d.business_id=$2 ORDER BY s.frozen_at DESC LIMIT 1"#).bind(source_id).bind(business_id).fetch_optional(&mut **tx).await?.ok_or_else(||DocumentSupportError::Invalid("prepayment source must be a frozen, submitted Phase 2 invoice in the same business".into()))?;
        let source_number:String=row.try_get("document_number")?;let source_buyer:Option<Uuid>=row.try_get("buyer_party_id")?;let source_currency:String=row.try_get("currency")?;let source_mode:String=row.try_get("document_mode")?;let source_profile:Uuid=row.try_get("integration_profile_id")?;let source_invoice_profile:String=row.try_get("invoice_profile")?;let source_canonical:Value=row.try_get("frozen_canonical_payload")?;let compliance:String=row.try_get("compliance_status")?;
        if source_profile!=profile_id||source_invoice_profile!=invoice_profile||source_buyer!=target.buyer_party_id||source_currency.to_ascii_uppercase()!=target.currency.to_ascii_uppercase()||source_mode!=target.document_mode{return Err(DocumentSupportError::Invalid("prepayment source must use the same buyer, currency, Phase 2 lane, environment and ZATCA profile/EGS as the final invoice".into()));}
        if compliance!="phase2_accepted"{return Err(DocumentSupportError::Invalid("prepayment source must have successful ZATCA acceptance/clearance/reporting evidence before application".into()));}
        if source_canonical.get("document_type_code").and_then(Value::as_str)!=Some("386"){return Err(DocumentSupportError::Invalid("only a ZATCA type-code 386 prepayment invoice can be applied".into()));}
        let source_total=decimal_value(source_canonical.get("total_amount"));
        if source_total<=Decimal::ZERO{return Err(DocumentSupportError::Invalid("prepayment source has no positive tax-inclusive amount available".into()));}
        let requested=decimal_value(obj.get("amount_applied").or_else(||obj.get("amountApplied")));if requested<=Decimal::ZERO{return Err(DocumentSupportError::Invalid("prepayment amount_applied must be greater than zero".into()));}
        let mut buckets=source_prepayment_vat_breakdown(&source_canonical)?;
        let reconstructed_total=buckets.iter().map(PrepaymentVatBucket::gross).sum::<Decimal>().round_dp(2);
        if reconstructed_total!=source_total{return Err(DocumentSupportError::Invalid("prepayment source VAT-category breakdown does not reconcile to its frozen tax-inclusive total".into()));}
        let prior_rows=sqlx::query(r#"SELECT metadata FROM documents_documentrelation WHERE to_document_id=$1 AND from_document_id<>$2 AND relation_type='settles' AND metadata->>'prepayment_application'='true' ORDER BY created_at,id"#).bind(source_id).bind(target.id).fetch_all(&mut **tx).await?;
        let mut already=Decimal::ZERO;
        for prior in prior_rows {
            let metadata:Value=prior.try_get("metadata")?;let amount=decimal_value(metadata.get("amount_applied"));if amount<=Decimal::ZERO{continue;}already+=amount;
            let breakdown=metadata.get("vat_breakdown").and_then(Value::as_array).cloned().unwrap_or_default();
            if breakdown.is_empty(){let _=allocate_prepayment_amount(&mut buckets,amount)?;}else{
                for row in breakdown {let category=canonical_prepayment_vat_category(row.get("vat_category"));let rate=decimal_value(row.get("vat_rate"));let taxable=decimal_value(row.get("taxable_applied"));let vat=decimal_value(row.get("vat_applied"));let key=prepayment_bucket_key(&category,rate);let bucket=buckets.iter_mut().find(|entry|prepayment_bucket_key(&entry.vat_category,entry.vat_rate)==key).ok_or_else(||DocumentSupportError::Invalid("retained prepayment application references a VAT category absent from the frozen source".into()))?;if taxable>bucket.taxable||vat>bucket.vat{return Err(DocumentSupportError::Invalid("retained prepayment VAT-category applications exceed the frozen source balance".into()));}bucket.taxable=(bucket.taxable-taxable).round_dp(2);bucket.vat=(bucket.vat-vat).round_dp(2);}
            }
        }
        already=already.round_dp(2);let available=(source_total-already).round_dp(2);if requested>available{return Err(DocumentSupportError::Invalid(format!("prepayment {} has only {} remaining to apply",source_number,money_string(available))));}
        let allocations=allocate_prepayment_amount(&mut buckets,requested)?;
        let applied_taxable=allocations.iter().map(|row|row.taxable).sum::<Decimal>().round_dp(2);let applied_vat=allocations.iter().map(|row|row.vat).sum::<Decimal>().round_dp(2);
        let supplied_taxable=decimal_value(obj.get("taxable_applied").or_else(||obj.get("taxableApplied")));let supplied_vat=decimal_value(obj.get("vat_applied").or_else(||obj.get("vatApplied")));if supplied_taxable>Decimal::ZERO||supplied_vat>Decimal::ZERO{if (supplied_taxable+supplied_vat-requested).abs()>Decimal::new(1,2){return Err(DocumentSupportError::Invalid("prepayment taxable_applied + vat_applied must equal amount_applied".into()));}}
        let issue_date=source_canonical.get("issue_date").and_then(Value::as_str).unwrap_or("");let issue_time=source_canonical.get("issue_datetime").and_then(Value::as_str).unwrap_or("");
        let breakdown_json=allocations.iter().map(|row|json!({"vat_category":row.vat_category,"vat_rate":money_string(row.vat_rate),"tax_exemption_reason_code":row.tax_exemption_reason_code,"tax_exemption_reason":row.tax_exemption_reason,"taxable_applied":money_string(row.taxable),"vat_applied":money_string(row.vat),"amount_applied":money_string(row.gross())})).collect::<Vec<_>>();
        for row in &allocations { normalized.push(json!({"invoice_id":source_id,"document_number":source_number,"issue_date":issue_date,"issue_time":issue_time,"document_type_code":"386","amount_applied":money_string(row.gross()),"taxable_applied":money_string(row.taxable),"vat_applied":money_string(row.vat),"vat_category":row.vat_category,"vat_rate":money_string(row.vat_rate),"tax_exemption_reason_code":row.tax_exemption_reason_code,"tax_exemption_reason":row.tax_exemption_reason})); }
        sqlx::query(r#"INSERT INTO documents_documentrelation(id,created_at,updated_at,from_document_id,to_document_id,relation_type,notes,metadata,created_by_id) VALUES($1,NOW(),NOW(),$2,$3,'settles','ZATCA prepayment application',$4,$5) ON CONFLICT(from_document_id,to_document_id,relation_type) DO UPDATE SET updated_at=NOW(),notes=EXCLUDED.notes,metadata=EXCLUDED.metadata"#).bind(Uuid::new_v4()).bind(target.id).bind(source_id).bind(json!({"prepayment_application":true,"document_type_code":"386","amount_applied":money_string(requested),"taxable_applied":money_string(applied_taxable),"vat_applied":money_string(applied_vat),"vat_breakdown":breakdown_json,"authority":"upgrade103-zatca-prepayment-category-preserving"})).bind(actor_id).execute(&mut **tx).await?;
        total_applied+=requested;
    }
    Ok((normalized,total_applied.round_dp(2)))
}

fn decimal_map(map:&Map<String,Value>,key:&str)->Decimal{decimal_value(map.get(key))}
fn decimal_value(value:Option<&Value>)->Decimal{value.and_then(value_text).and_then(|v|v.parse::<Decimal>().ok()).unwrap_or(Decimal::ZERO).round_dp(2)}

async fn party_snapshot_tx(tx:&mut Transaction<'_,Postgres>,business_id:Uuid,party_id:Option<Uuid>,seller:bool,payload:&Map<String,Value>)->Result<Value,DocumentSupportError>{
    let embedded=payload.get(if seller{"seller"}else{"buyer"}).and_then(Value::as_object).cloned().unwrap_or_default();
    let party=if let Some(id)=party_id{sqlx::query_as::<_,PartyRow>("SELECT id,name,legal_name,name_ar,legal_name_ar,vat_number,commercial_registration_number,address,city,postal_code,country,email,phone,metadata FROM parties_businessparty WHERE id=$1 AND business_id=$2").bind(id).bind(business_id).fetch_optional(&mut **tx).await?}else{None};
    let business=if seller{Some(sqlx::query_as::<_,BusinessRow>("SELECT name,legal_name,vat_number,commercial_registration_number,metadata FROM documents_businessaccount WHERE id=$1").bind(business_id).fetch_one(&mut **tx).await?)}else{None};
    let metadata=party.as_ref().map(|p|p.metadata.as_object().cloned().unwrap_or_default()).unwrap_or_default();
    let get=|key:&str,party_value:String,business_value:String|embedded.get(key).and_then(value_text).filter(|v|!v.is_empty()).unwrap_or_else(||if !party_value.trim().is_empty(){party_value}else{business_value});
    let p=party.as_ref();let b=business.as_ref();
    let name=get("name",p.map(|v|v.name.clone()).unwrap_or_default(),b.map(|v|v.name.clone()).unwrap_or_default());
    let legal_name=get("legal_name",p.map(|v|v.legal_name.clone()).unwrap_or_default(),b.map(|v|v.legal_name.clone()).unwrap_or_else(||name.clone()));
    let vat=get("vat_number",p.map(|v|v.vat_number.clone()).unwrap_or_default(),b.map(|v|v.vat_number.clone()).unwrap_or_default());
    let crn=get("commercial_registration_number",p.map(|v|v.commercial_registration_number.clone()).unwrap_or_default(),b.map(|v|v.commercial_registration_number.clone()).unwrap_or_default());
    let country_raw=embedded.get("country_code").and_then(value_text).or_else(||metadata.get("country_code").or_else(||metadata.get("countryCode")).and_then(value_text)).filter(|v|!v.trim().is_empty()).unwrap_or_else(||p.map(|v|v.country.clone()).filter(|v|!v.trim().is_empty()).unwrap_or_else(||"SA".into()));let country=if country_raw.eq_ignore_ascii_case("Saudi Arabia")||country_raw.eq_ignore_ascii_case("sa"){"SA".to_owned()}else if country_raw.len()==2&&country_raw.bytes().all(|b|b.is_ascii_alphabetic()){country_raw.to_ascii_uppercase()}else{return Err(DocumentSupportError::Invalid("Select the actual ISO two-letter country code in the party details before Phase 2 validation".into()));};
    Ok(json!({"id":p.map(|v|v.id.to_string()).unwrap_or_default(),"name":name,"legal_name":legal_name,"name_ar":get("name_ar",p.map(|v|v.name_ar.clone()).unwrap_or_default(),b.and_then(|v|v.metadata.get("name_ar")).and_then(Value::as_str).unwrap_or("").to_owned()),"legal_name_ar":get("legal_name_ar",p.map(|v|v.legal_name_ar.clone()).unwrap_or_default(),b.and_then(|v|v.metadata.get("legal_name_ar")).and_then(Value::as_str).unwrap_or("").to_owned()),"vat_number":vat,"commercial_registration_number":crn,"buyer_id_type":embedded.get("buyer_id_type").and_then(value_text).or_else(||metadata.get("buyer_id_type").or_else(||metadata.get("buyerIdType")).and_then(value_text)).unwrap_or_default(),"buyer_id":embedded.get("buyer_id").and_then(value_text).or_else(||metadata.get("buyer_id").or_else(||metadata.get("buyerId")).and_then(value_text)).unwrap_or_default(),"address_ar":embedded.get("address_ar").and_then(value_text).or_else(||metadata.get("address_ar").and_then(value_text)).unwrap_or_default(),"city_ar":embedded.get("city_ar").and_then(value_text).or_else(||metadata.get("city_ar").and_then(value_text)).unwrap_or_default(),"district_ar":embedded.get("district_ar").and_then(value_text).or_else(||metadata.get("district_ar").and_then(value_text)).unwrap_or_default(),"address":get("address",p.map(|v|v.address.clone()).unwrap_or_default(),String::new()),"building_number":embedded.get("building_number").and_then(value_text).or_else(||metadata.get("building_number").and_then(value_text)).unwrap_or_default(),"district":embedded.get("district").and_then(value_text).or_else(||metadata.get("district").and_then(value_text)).unwrap_or_default(),"city":get("city",p.map(|v|v.city.clone()).unwrap_or_default(),String::new()),"country_code":country,"postal_code":get("postal_code",p.map(|v|v.postal_code.clone()).unwrap_or_default(),String::new()),"email":get("email",p.map(|v|v.email.clone()).unwrap_or_default(),String::new()),"phone":get("phone",p.map(|v|v.phone.clone()).unwrap_or_default(),String::new())}))
}

async fn load_source(pool:&PgPool,business_id:Uuid,document_id:Uuid)->Result<SourceDocument,DocumentSupportError>{sqlx::query_as::<_,SourceDocument>(r#"SELECT d.id,d.definition_id,def.code AS definition_code,def.name AS definition_name,d.document_number,d.title,d.status,d.document_mode,d.issue_date,d.due_date,d.currency,d.seller_party_id,d.buyer_party_id,d.template_version_id,d.input_payload,d.normalized_payload,d.computed_snapshot,d.ui_state,d.metadata,d.subtotal_amount,d.discount_amount,d.tax_amount,d.total_amount,d.created_at,d.updated_at FROM documents_document d JOIN documents_documentdefinition def ON def.id=d.definition_id WHERE d.id=$1 AND d.business_id=$2"#).bind(document_id).bind(business_id).fetch_optional(pool).await?.ok_or(DocumentSupportError::NotFound)}
async fn load_profile(pool:&PgPool,business_id:Uuid,id:Uuid)->Result<ProfileRow,DocumentSupportError>{let row=sqlx::query_as::<_,ProfileRow>("SELECT id,environment,is_active FROM zatca_zatcaintegrationprofile WHERE id=$1 AND business_id=$2").bind(id).bind(business_id).fetch_optional(pool).await?.ok_or_else(||DocumentSupportError::Invalid("selected ZATCA profile was not found for this business".into()))?;if !row.is_active{return Err(DocumentSupportError::Invalid("selected ZATCA profile is inactive".into()));}Ok(row)}
async fn load_profile_tx(tx:&mut Transaction<'_,Postgres>,business_id:Uuid,id:Uuid)->Result<ProfileRow,DocumentSupportError>{let row=sqlx::query_as::<_,ProfileRow>("SELECT id,environment,is_active FROM zatca_zatcaintegrationprofile WHERE id=$1 AND business_id=$2 FOR UPDATE").bind(id).bind(business_id).fetch_optional(&mut **tx).await?.ok_or_else(||DocumentSupportError::Invalid("selected ZATCA profile was not found for this business".into()))?;if !row.is_active{return Err(DocumentSupportError::Invalid("selected ZATCA profile is inactive".into()));}Ok(row)}
async fn insert_relation(pool:&PgPool,business_id:Uuid,actor_id:i64,from:Uuid,to:Uuid,relation:&str,notes:&str,metadata:Value)->Result<(),DocumentSupportError>{let valid=sqlx::query_scalar::<_,bool>("SELECT EXISTS(SELECT 1 FROM documents_document f JOIN documents_document t ON t.id=$2 WHERE f.id=$1 AND f.business_id=$3 AND t.business_id=$3)").bind(from).bind(to).bind(business_id).fetch_one(pool).await?;if !valid{return Err(DocumentSupportError::Invalid("related documents must belong to the same business".into()));}sqlx::query(r#"INSERT INTO documents_documentrelation(id,created_at,updated_at,from_document_id,to_document_id,relation_type,notes,metadata,created_by_id) VALUES($1,NOW(),NOW(),$2,$3,$4,$5,$6,$7) ON CONFLICT(from_document_id,to_document_id,relation_type) DO NOTHING"#).bind(Uuid::new_v4()).bind(from).bind(to).bind(relation).bind(notes).bind(metadata).bind(actor_id).execute(pool).await?;Ok(())}
fn preferred_payload(source:&SourceDocument)->Value{if source.normalized_payload.is_object(){source.normalized_payload.clone()}else{source.input_payload.clone()}}
fn normalize_lane(raw:&str,source:&SourceDocument)->String{let lane=if raw.trim().is_empty(){source.metadata.get("phase2_lane").and_then(Value::as_str).unwrap_or("")}else{raw}.trim().to_ascii_lowercase();if matches!(lane.as_str(),"b2c"|"simplified"|"reporting"){"b2c".into()}else if matches!(lane.as_str(),"b2b"|"standard"|"clearance"){"b2b".into()}else{String::new()}}
async fn profile_for_lane_or_payload(lane:&str,source:&SourceDocument,pool:&PgPool,business_id:Uuid)->Result<String,DocumentSupportError>{if lane=="b2c"{return Ok("simplified".into())}if lane=="b2b"{return Ok("standard".into())}let payload=preferred_payload(source);let explicit=payload.get("invoice_profile").and_then(Value::as_str).unwrap_or("").to_ascii_lowercase();if explicit.contains("simpl")||explicit=="b2c"{return Ok("simplified".into())}if explicit.contains("standard")||explicit=="b2b"{return Ok("standard".into())}if let Some(buyer)=source.buyer_party_id{let vat=sqlx::query_scalar::<_,String>("SELECT vat_number FROM parties_businessparty WHERE id=$1 AND business_id=$2").bind(buyer).bind(business_id).fetch_optional(pool).await?.unwrap_or_default();if !vat.trim().is_empty(){return Ok("standard".into())}}Ok("simplified".into())}
fn validate_compliance_sample_profile(environment: &str, active: bool, phase2_enabled: bool) -> Result<(), DocumentSupportError> {
    if !matches!(environment, "production" | "simulation" | "sandbox") || !active || !phase2_enabled {
        return Err(DocumentSupportError::Invalid("compliance samples require an active Phase 2 profile in production, simulation, or sandbox".into()));
    }
    Ok(())
}

fn mode_for_environment(environment:&str)->&'static str{if environment=="production"{"zatca_phase2_production"}else{"zatca_phase2_sandbox"}}
fn json_uuid(value:&Value,key:&str)->Result<Uuid,DocumentSupportError>{value.get(key).and_then(Value::as_str).and_then(|v|Uuid::parse_str(v).ok()).or_else(||value.get(key).and_then(|v|serde_json::from_value::<Uuid>(v.clone()).ok())).ok_or_else(||DocumentSupportError::Invalid(format!("{key} was not returned by the Rust document runtime")))}
fn json_uuid_opt(value:&Value,key:&str)->Option<Uuid>{value.get(key).and_then(Value::as_str).and_then(|v|Uuid::parse_str(v).ok())}
fn sha256_json(value:&Value)->String{let bytes=serde_json::to_vec(value).unwrap_or_default();let digest=Sha256::digest(bytes);digest.iter().map(|b|format!("{b:02x}")).collect()}
fn money_string(value:Decimal)->String{format!("{:.2}",value.round_dp(2))}
fn text_from<const N:usize>(map:&Map<String,Value>,keys:[&str;N])->String{keys.into_iter().find_map(|k|map.get(k).and_then(value_text)).unwrap_or_default().trim().to_ascii_lowercase()}
fn first_text<const N:usize>(map:&Map<String,Value>,keys:[&str;N])->Option<String>{keys.into_iter().find_map(|k|map.get(k).and_then(value_text).filter(|v|!v.trim().is_empty()))}
fn first_value<const N:usize>(map:&Map<String,Value>,keys:[&str;N],default:&str)->Value{keys.into_iter().find_map(|k|map.get(k).filter(|v|!v.is_null()).cloned()).unwrap_or_else(||json!(default))}
fn value_text(value:&Value)->Option<String>{match value{Value::String(v)=>Some(v.trim().to_owned()),Value::Number(v)=>Some(v.to_string()),_=>None}}
