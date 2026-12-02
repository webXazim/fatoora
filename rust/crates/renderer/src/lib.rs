use std::{collections::BTreeMap, io::Cursor, path::PathBuf, sync::Arc};

use base64::{Engine as _, engine::general_purpose::STANDARD};
use chrono::{NaiveDate, Utc};
use docx_rs::{AlignmentType, Docx, Paragraph, Run, RunFonts, Table, TableCell, TableRow};
use image::{DynamicImage, ImageFormat, Luma};
use printpdf::{Base64OrRaw, GeneratePdfOptions, PdfDocument, PdfSaveOptions};
use qrcode::QrCode;
use serde::Serialize;
use serde_json::{json, Map, Value};
use sha2::{Digest, Sha256};
use sqlx::{FromRow, PgPool};
use thiserror::Error;
use tokio::{fs, sync::OnceCell};
use uuid::Uuid;

mod structured;
mod readiness;
mod phase2;
mod letterhead;
use letterhead::{LoadedLetterhead, OutputSpec, apply_letterhead_background, load_letterhead_asset, resolve_output_spec};

pub const NATIVE_RENDERER_CONTRACT: &str = "renderer.rust.v2";

#[derive(Debug, Clone)]
pub struct RendererConfig {
    pub public_base_url: String,
    pub media_root: PathBuf,
    pub max_output_bytes: u64,
    pub font_regular_candidates: Vec<PathBuf>,
    pub font_bold_candidates: Vec<PathBuf>,
    pub font_arabic_candidates: Vec<PathBuf>,
    pub font_arabic_bold_candidates: Vec<PathBuf>,
}

impl RendererConfig {
    pub fn from_env() -> Result<Self, RenderError> {
        let public_base_url = std::env::var("DOCGEN_PUBLIC_BASE_URL")
            .unwrap_or_else(|_| "http://127.0.0.1:8081".into())
            .trim()
            .trim_end_matches('/')
            .to_owned();
        if public_base_url.is_empty() {
            return Err(RenderError::Config("DOCGEN_PUBLIC_BASE_URL is required".into()));
        }
        let media_root = PathBuf::from(
            std::env::var("RUNTIME_MEDIA_ROOT").unwrap_or_else(|_| "/app/media".into()),
        );
        if !media_root.is_absolute() {
            return Err(RenderError::Config("RUNTIME_MEDIA_ROOT must be absolute".into()));
        }
        let max_output_bytes = std::env::var("RUST_RENDERER_MAX_BYTES")
            .unwrap_or_else(|_| "52428800".into())
            .parse::<u64>()
            .map_err(|_| RenderError::Config("RUST_RENDERER_MAX_BYTES must be an integer".into()))?;
        if !(1_048_576..=209_715_200).contains(&max_output_bytes) {
            return Err(RenderError::Config("RUST_RENDERER_MAX_BYTES must be between 1 MiB and 200 MiB".into()));
        }
        Ok(Self {
            public_base_url,
            media_root,
            max_output_bytes,
            font_regular_candidates: env_paths(
                "RUST_RENDERER_FONT_REGULAR",
                &[
                    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
                    "/usr/share/fonts/truetype/noto/NotoSans-Regular.ttf",
                ],
            ),
            font_bold_candidates: env_paths(
                "RUST_RENDERER_FONT_BOLD",
                &[
                    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
                    "/usr/share/fonts/truetype/noto/NotoSans-Bold.ttf",
                ],
            ),
            font_arabic_candidates: env_paths(
                "RUST_RENDERER_FONT_ARABIC",
                &[
                    "/usr/share/fonts/truetype/noto/NotoNaskhArabic-Regular.ttf",
                    "/usr/share/fonts/truetype/noto/NotoSansArabic-Regular.ttf",
                    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
                ],
            ),
            font_arabic_bold_candidates: env_paths(
                "RUST_RENDERER_FONT_ARABIC_BOLD",
                &[
                    "/usr/share/fonts/truetype/noto/NotoNaskhArabic-Bold.ttf",
                    "/usr/share/fonts/truetype/noto/NotoSansArabic-Bold.ttf",
                    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
                ],
            ),
        })
    }
}

#[derive(Debug, Clone)]
pub struct NativeRenderer {
    config: RendererConfig,
    fonts: Arc<OnceCell<LoadedFonts>>,
}

#[derive(Debug, Clone)]
struct LoadedFonts {
    regular: Vec<u8>,
    bold: Vec<u8>,
    arabic: Vec<u8>,
    arabic_bold: Vec<u8>,
}

impl NativeRenderer {
    pub fn new(config: RendererConfig) -> Self {
        Self { config, fonts: Arc::new(OnceCell::new()) }
    }

    pub async fn ready(&self) -> Result<(), RenderError> {
        fs::create_dir_all(self.config.media_root.join("documents/artifacts/runtime")).await?;
        self.loaded_fonts().await?;
        Ok(())
    }

    async fn loaded_fonts(&self) -> Result<&LoadedFonts, RenderError> {
        self.fonts
            .get_or_try_init(|| async {
                Ok(LoadedFonts {
                    regular: read_first(&self.config.font_regular_candidates).await?,
                    bold: read_first(&self.config.font_bold_candidates).await?,
                    arabic: read_first(&self.config.font_arabic_candidates).await?,
                    arabic_bold: read_first(&self.config.font_arabic_bold_candidates).await?,
                })
            })
            .await
    }

    pub async fn render(
        &self,
        pool: &PgPool,
        request: RenderRequest,
    ) -> Result<RenderedBytes, RenderError> {
        let mut source = load_source(pool, request.business_id, request.document_id).await?;
        let phase2_proof=if source.document_mode.starts_with("zatca_phase2_") && !request.preview_only {
            let (frozen,proof)=docgen_zatca_evidence::load(pool,request.business_id,request.document_id).await.map_err(|e|RenderError::Invalid(e.to_string()))?;
            phase2::apply(&mut source,&frozen)?;
            if !is_zatca_tlv_base64(&frozen.qr_base64){return Err(RenderError::Invalid("Verified Phase 2 XML contains an invalid QR payload".into()));}
            Some(proof)
        }else{None};
        let phase1_tax = source.document_mode == "general"
            && matches!(source.definition_code.as_str(), "vat_invoice" | "credit_note" | "debit_note");
        if phase1_tax && !request.preview_only && (source.phase1_canonical.is_none()
            || !source.zatca_qr.as_deref().is_some_and(is_zatca_tlv_base64)
            || !request.requested_format.trim().eq_ignore_ascii_case("pdf"))
        {
            return Err(RenderError::Invalid("Final Phase 1 output requires frozen issuance evidence and a valid QR code.".into()));
        }
        if source.updated_at != request.source_updated_at {
            return Err(RenderError::SourceChanged);
        }
        readiness::validate(&source, request.preview_only)?;
        let requested_format = request.requested_format.trim().to_ascii_lowercase();
        if !matches!(requested_format.as_str(), "pdf" | "docx") {
            return Err(RenderError::Invalid("requested_format must be pdf or docx".into()));
        }
        // Letterhead is a PDF presentation layer. DOCX remains an editable
        // content export and must not fail because a PDF stationery profile is
        // unavailable, archived, or calibrated for a different paper geometry.
        let output = if requested_format == "pdf" {
            let output = resolve_output_spec(
                pool,
                request.business_id,
                source.definition_id,
                request.document_id,
                &source.ui_state,
                request.pdf_variant.as_deref(),
            ).await?;
            output.validate_for_document(&source.definition_code)?;
            output
        } else {
            OutputSpec::standard()
        };
        let letterhead_asset = if requested_format == "pdf" && output.is_letterhead() {
            load_letterhead_asset(&self.config.media_root, &output).await?
        } else {
            None
        };
        let mut model = build_model(&source, &self.config.public_base_url, &output);
        if request.preview_only && (phase1_tax || source.document_mode.starts_with("zatca_phase2_")) {
            model.title = format!("DRAFT · {}", model.title);
            model.title_ar = format!("مسودة · {}", model.title_ar);
            model.status = "draft_preview".into();
        }
        let fonts = self.loaded_fonts().await?;
        let regular_font = fonts.regular.clone();
        let bold_font = fonts.bold.clone();
        let arabic_font = fonts.arabic.clone();
        let arabic_bold_font = fonts.arabic_bold.clone();
        let model_for_render = model.clone();
        let output_for_render = output.clone();
        let asset_for_render = letterhead_asset.clone();
        let bytes = match requested_format.as_str() {
            "pdf" => tokio::task::spawn_blocking(move || render_pdf(
                &model_for_render,
                regular_font,
                bold_font,
                arabic_font,
                arabic_bold_font,
                &output_for_render,
                asset_for_render.as_ref(),
            ))
                .await
                .map_err(|error| RenderError::Render(format!("PDF renderer task failed: {error}")))??,
            "docx" => tokio::task::spawn_blocking(move || render_docx(&model_for_render))
                .await
                .map_err(|error| RenderError::Render(format!("DOCX renderer task failed: {error}")))??,
            _ => unreachable!("validated requested_format"),
        };
        if bytes.is_empty() || bytes.len() as u64 > self.config.max_output_bytes {
            return Err(RenderError::Render("renderer output size is outside configured bounds".into()));
        }
        let stationery = if output.is_letterhead() {
            if output.letterhead_selection == "blank" { "blank" } else { "letterhead" }
        } else { "" };
        let filename = docgen_domain::document_filename(
            &source.definition_code, &source.definition_name, &source.document_number,
            &source.id.to_string(), &requested_format, stationery,
        );
        let checksum_sha256 = sha256_hex(&bytes);
        Ok(RenderedBytes {
            contract_version: NATIVE_RENDERER_CONTRACT.into(),
            document_id: request.document_id,
            generation_run_id: request.generation_run_id,
            filename,
            kind: requested_format.clone(),
            mime_type: if requested_format == "pdf" {
                "application/pdf".into()
            } else {
                "application/vnd.openxmlformats-officedocument.wordprocessingml.document".into()
            },
            checksum_sha256,
            size_bytes: bytes.len() as u64,
            bytes,
            metadata: json!({
                "phase2_evidence":phase2_proof,
                "renderer": "rust-native",
                "renderer_contract": NATIVE_RENDERER_CONTRACT,
                "presentation_model": "document-presentation-v1",
                "document_code": source.definition_code,
                "preview_only": request.preview_only,
                "pdf_variant": request.pdf_variant,
                "output": output.metadata(letterhead_asset.is_some()),
            }),
        })
    }
}

#[derive(Debug, Clone)]
pub struct RenderRequest {
    pub generation_run_id: Uuid,
    pub document_id: Uuid,
    pub business_id: Uuid,
    pub source_updated_at: chrono::DateTime<Utc>,
    pub requested_format: String,
    pub preview_only: bool,
    pub pdf_variant: Option<String>,
}

#[derive(Debug, Clone, Serialize)]
pub struct RenderedBytes {
    pub contract_version: String,
    pub document_id: Uuid,
    pub generation_run_id: Uuid,
    pub filename: String,
    pub kind: String,
    pub mime_type: String,
    pub checksum_sha256: String,
    pub size_bytes: u64,
    #[serde(skip)]
    pub bytes: Vec<u8>,
    pub metadata: Value,
}

#[derive(Debug, Error)]
pub enum RenderError {
    #[error("renderer configuration error: {0}")]
    Config(String),
    #[error("invalid render request: {0}")]
    Invalid(String),
    #[error("document was not found")]
    NotFound,
    #[error("document changed after the render job was queued")]
    SourceChanged,
    #[error("rendering failed: {0}")]
    Render(String),
    #[error("database error: {0}")]
    Database(#[from] sqlx::Error),
    #[error("I/O error: {0}")]
    Io(#[from] std::io::Error),
}

impl RenderError {
    pub fn code(&self) -> &'static str {
        match self {
            Self::Config(_) => "native_renderer_configuration_error",
            Self::Invalid(_) => "native_renderer_invalid_request",
            Self::NotFound => "document_not_found",
            Self::SourceChanged => "generation_source_changed",
            Self::Render(_) => "native_renderer_failed",
            Self::Database(_) => "native_renderer_database_error",
            Self::Io(_) => "native_renderer_io_error",
        }
    }
    pub fn retryable(&self) -> bool { matches!(self, Self::Database(_) | Self::Io(_)) }
}

#[derive(Debug, Clone, FromRow)]
#[cfg_attr(test, derive(Default))]
struct RenderSource {
    id: Uuid,
    business_id: Uuid,
    definition_id: Uuid,
    definition_code: String,
    definition_name: String,
    title: String,
    document_number: String,
    status: String,
    document_mode: String,
    issue_date: Option<NaiveDate>,
    due_date: Option<NaiveDate>,
    currency: String,
    subtotal_amount: rust_decimal::Decimal,
    discount_amount: rust_decimal::Decimal,
    tax_amount: rust_decimal::Decimal,
    total_amount: rust_decimal::Decimal,
    outstanding_amount: rust_decimal::Decimal,
    input_payload: Value,
    normalized_payload: Value,
    computed_snapshot: Value,
    ui_state: Value,
    metadata: Value,
    verification_code: String,
    public_attachment_count: i64,
    created_at: chrono::DateTime<Utc>,
    updated_at: chrono::DateTime<Utc>,
    business_name: String,
    business_legal_name: String,
    business_vat_number: String,
    business_cr_number: String,
    business_metadata: Value,
    seller_name: Option<String>,
    seller_legal_name: Option<String>,
    seller_name_ar: Option<String>,
    seller_legal_name_ar: Option<String>,
    seller_vat: Option<String>,
    seller_cr: Option<String>,
    seller_address: Option<String>,
    seller_city: Option<String>,
    seller_postal_code: Option<String>,
    seller_country: Option<String>,
    seller_email: Option<String>,
    seller_phone: Option<String>,
    buyer_name: Option<String>,
    buyer_name_ar: Option<String>,
    buyer_vat: Option<String>,
    buyer_cr: Option<String>,
    buyer_address: Option<String>,
    buyer_city: Option<String>,
    buyer_postal_code: Option<String>,
    buyer_country: Option<String>,
    buyer_email: Option<String>,
    buyer_phone: Option<String>,
    phase1_canonical: Option<Value>,
    zatca_qr: Option<String>,
    zatca_status: Option<String>,
    invoice_profile: Option<String>,
    official_xml_hash: Option<String>,
    template_name: Option<String>,
    template_version_number: Option<i32>,
    template_manifest: Option<Value>,
}

async fn load_source(pool: &PgPool, business_id: Uuid, document_id: Uuid) -> Result<RenderSource, RenderError> {
    sqlx::query_as::<_, RenderSource>(
        r#"
        SELECT d.id,d.business_id,d.definition_id,def.code AS definition_code,def.name AS definition_name,
               d.title,d.document_number,d.status,d.document_mode,d.issue_date,d.due_date,d.currency,
               d.subtotal_amount,d.discount_amount,d.tax_amount,d.total_amount,d.outstanding_amount,
               d.input_payload,d.normalized_payload,d.computed_snapshot,d.ui_state,d.metadata,d.verification_code,
               (SELECT COUNT(*)::bigint FROM documents_documentattachment da
                WHERE da.document_id=d.id
                  AND da.is_public_verification_visible=TRUE
                  AND da.recipient_download_enabled=TRUE) AS public_attachment_count,
               d.created_at,d.updated_at,
               b.name AS business_name,b.legal_name AS business_legal_name,b.vat_number AS business_vat_number,
               b.commercial_registration_number AS business_cr_number,
               (jsonb_build_object('party_address',business_party.address,'party_city',business_party.city,
                  'party_postal_code',business_party.postal_code,'party_country',business_party.country,
                  'party_email',business_party.email,'party_phone',business_party.phone) || COALESCE(b.metadata,'{}'::jsonb)) AS business_metadata,
               seller.name AS seller_name,seller.legal_name AS seller_legal_name,
               seller.name_ar AS seller_name_ar,seller.legal_name_ar AS seller_legal_name_ar,seller.vat_number AS seller_vat,
               seller.commercial_registration_number AS seller_cr,
               COALESCE(NULLIF(seller.address,''),CASE WHEN d.seller_party_id IS NULL THEN business_party.address END) AS seller_address,
               COALESCE(NULLIF(seller.city,''),CASE WHEN d.seller_party_id IS NULL THEN business_party.city END) AS seller_city,
               COALESCE(NULLIF(seller.postal_code,''),CASE WHEN d.seller_party_id IS NULL THEN business_party.postal_code END) AS seller_postal_code,
               COALESCE(NULLIF(seller.country,''),CASE WHEN d.seller_party_id IS NULL THEN business_party.country END) AS seller_country,
               COALESCE(NULLIF(seller.email,''),CASE WHEN d.seller_party_id IS NULL THEN business_party.email END) AS seller_email,
               COALESCE(NULLIF(seller.phone,''),CASE WHEN d.seller_party_id IS NULL THEN business_party.phone END) AS seller_phone,
               buyer.name AS buyer_name,buyer.name_ar AS buyer_name_ar,buyer.vat_number AS buyer_vat,
               buyer.commercial_registration_number AS buyer_cr,buyer.address AS buyer_address,buyer.city AS buyer_city,
               buyer.postal_code AS buyer_postal_code,buyer.country AS buyer_country,buyer.email AS buyer_email,buyer.phone AS buyer_phone,
               CASE WHEN zr.phase_level='phase1' AND zr.is_immutable AND zr.canonical_payload ? 'issued_at'
                    THEN zr.canonical_payload END AS phase1_canonical,
               zr.qr_code_base64 AS zatca_qr,zr.compliance_status AS zatca_status,
               COALESCE(zr.invoice_profile, CASE WHEN d.document_mode='general' THEN d.normalized_payload->>'invoice_profile' END) AS invoice_profile,
               zr.official_xml_hash,
               t.name AS template_name,tv.version::int AS template_version_number,tv.variables_manifest AS template_manifest
        FROM documents_document d
        JOIN documents_documentdefinition def ON def.id=d.definition_id
        JOIN documents_businessaccount b ON b.id=d.business_id
        LEFT JOIN parties_businessparty seller ON seller.id=d.seller_party_id AND seller.business_id=d.business_id
        -- Enrich the active-business presentation from its own Party master;
        -- never choose an unrelated supplier or override an explicitly selected seller.
        LEFT JOIN LATERAL (
            SELECT p.address,p.city,p.postal_code,p.country,p.email,p.phone
            FROM parties_businessparty p
            WHERE p.business_id=d.business_id AND p.is_active=TRUE
              AND NULLIF(REGEXP_REPLACE(b.vat_number,'\s+','','g'),'') IS NOT NULL
              AND REGEXP_REPLACE(p.vat_number,'\s+','','g')=REGEXP_REPLACE(b.vat_number,'\s+','','g')
            ORDER BY p.is_default DESC,p.id LIMIT 1
        ) business_party ON TRUE
        LEFT JOIN parties_businessparty buyer ON buyer.id=d.buyer_party_id AND buyer.business_id=d.business_id
        LEFT JOIN zatca_zatcadocumentrecord zr ON zr.document_id=d.id
        LEFT JOIN templates_templateversion tv ON tv.id=d.template_version_id
        LEFT JOIN templates_template t ON t.id=tv.template_id
        WHERE d.id=$1 AND d.business_id=$2
        "#,
    )
    .bind(document_id)
    .bind(business_id)
    .fetch_optional(pool)
    .await?
    .ok_or(RenderError::NotFound)
}

#[derive(Debug, Clone)]
struct PresentationModel {
    definition_code: String,
    title: String,
    title_ar: String,
    subtitle: String,
    subtitle_ar: String,
    seller_label: String,
    seller_label_ar: String,
    buyer_label: String,
    buyer_label_ar: String,
    lines_label: String,
    lines_label_ar: String,
    notice: String,
    signature_left: String,
    signature_left_ar: String,
    signature_right: String,
    signature_right_ar: String,
    number: String,
    status: String,
    mode: String,
    issue_date: String,
    issue_datetime: String,
    due_date: String,
    currency: String,
    quantity_label: String,
    price_label: String,
    seller: PartyView,
    buyer: PartyView,
    lines: Vec<LineView>,
    adjustments: Vec<AdjustmentView>,
    totals: Vec<(String, String)>,
    terms: Vec<String>,
    notes: Vec<String>,
    amount_in_words: String,
    extra_fields: Vec<(String, String)>,
    verification_code: String,
    verification_url: String,
    verification_footer: String,
    public_attachment_count: i64,
    zatca_qr_payload: String,
    zatca_status: String,
    invoice_profile: String,
    official_xml_hash: String,
    letterhead: bool,
    template_label: String,
    payload: Value,
    builder_fields: Value,
    include_acceptance: bool,
}

#[derive(Debug, Clone)]
struct DocumentProfile {
    title: &'static str,
    title_ar: &'static str,
    subtitle: &'static str,
    subtitle_ar: &'static str,
    seller_label: &'static str,
    seller_label_ar: &'static str,
    buyer_label: &'static str,
    buyer_label_ar: &'static str,
    lines_label: &'static str,
    lines_label_ar: &'static str,
    notice: &'static str,
    signature_left: &'static str,
    signature_left_ar: &'static str,
    signature_right: &'static str,
    signature_right_ar: &'static str,
}

#[derive(Debug, Clone, Default)]
struct PartyView {
    name: String,
    name_ar: String,
    vat: String,
    cr: String,
    address: String,
    city: String,
    postal_code: String,
    country: String,
    email: String,
    phone: String,
}

#[derive(Debug, Clone)]
struct LineView {
    description: String,
    details: String,
    quantity: String,
    unit_price: String,
    discount: String,
    tax_rate: String,
    tax_amount: String,
    taxable_amount: String,
    total: String,
}

#[derive(Debug, Clone)]
struct AdjustmentView {
    label: String,
    amount: String,
    is_charge: bool,
}

fn build_model(source: &RenderSource, public_base_url: &str, output: &OutputSpec) -> PresentationModel {
    let payload = preferred_payload(source);
    let map = payload.as_object().cloned().unwrap_or_default();
    let business_metadata = source.business_metadata.as_object().cloned().unwrap_or_default();
    let seller_embedded = object_any(&map, &["seller", "issuer", "provider", "paid_by"]);
    let buyer_embedded = object_any(&map, &["buyer", "customer", "recipient", "client", "paid_to"]);
    let seller_uses_business_profile = source.seller_name.as_deref().map_or(true, |v| v.trim().is_empty())
        && source.seller_legal_name.as_deref().map_or(true, |v| v.trim().is_empty());
    let seller_name_ar = source.seller_legal_name_ar.as_deref().filter(|v| !v.trim().is_empty())
        .or_else(|| source.seller_name_ar.as_deref().filter(|v| !v.trim().is_empty()))
        .map(str::to_owned)
        .unwrap_or_else(|| if seller_uses_business_profile { first_nonempty(&[text(&business_metadata, "legal_name_ar"), text(&business_metadata, "display_name_ar"), text(&business_metadata, "name_ar")]) } else { String::new() });
    let contact = |value: Option<&str>, keys: &[&str]| seller_contact_value(value, &business_metadata, keys, seller_uses_business_profile);
    let seller_address = contact(source.seller_address.as_deref(), &["registered_address", "address", "street"]);
    let seller_city = contact(source.seller_city.as_deref(), &["city"]);
    let seller_postal_code = contact(source.seller_postal_code.as_deref(), &["postal_code"]);
    let seller_country = first_nonempty(&[contact(source.seller_country.as_deref(), &["country"]), if seller_uses_business_profile && is_tax_document_family(&source.definition_code) { "Saudi Arabia".into() } else { String::new() }]);
    let seller_email = contact(source.seller_email.as_deref(), &["business_email", "email"]);
    let seller_phone = contact(source.seller_phone.as_deref(), &["phone"]);
    let business_output_name = if source.business_legal_name.trim().is_empty() && is_tax_document_family(&source.definition_code) { &source.business_name } else { &source.business_legal_name };
    let seller = party_view(
        source.seller_legal_name.as_deref().filter(|v| !v.trim().is_empty()).or_else(|| source.seller_name.as_deref().filter(|v| !v.trim().is_empty())).unwrap_or(business_output_name),
        &seller_name_ar,
        source.seller_vat.as_deref().unwrap_or(if seller_uses_business_profile || is_tax_document_family(&source.definition_code) { &source.business_vat_number } else { "" }),
        source.seller_cr.as_deref().unwrap_or(if seller_uses_business_profile || is_tax_document_family(&source.definition_code) { &source.business_cr_number } else { "" }),
        &seller_address, &seller_city, &seller_postal_code, &seller_country, &seller_email, &seller_phone,
        seller_embedded,
    );
    let buyer = party_view(
        source.buyer_name.as_deref().unwrap_or(""), source.buyer_name_ar.as_deref().unwrap_or(""),
        source.buyer_vat.as_deref().unwrap_or(""), source.buyer_cr.as_deref().unwrap_or(""),
        source.buyer_address.as_deref().unwrap_or(""), source.buyer_city.as_deref().unwrap_or(""),
        source.buyer_postal_code.as_deref().unwrap_or(""), source.buyer_country.as_deref().unwrap_or(""),
        source.buyer_email.as_deref().unwrap_or(""), source.buyer_phone.as_deref().unwrap_or(""), buyer_embedded,
    );
    let (seller, buyer) = if matches!(source.definition_code.as_str(), "purchase_order" | "payment_voucher") {
        let business = party_view(
            business_output_name,
            &text_any(&business_metadata, &["legal_name_ar", "name_ar"]), &source.business_vat_number, &source.business_cr_number,
            &text_any(&business_metadata, &["registered_address", "address", "street", "party_address"]), &text_any(&business_metadata,&["city","party_city"]),
            &text_any(&business_metadata,&["postal_code","party_postal_code"]), &text_any(&business_metadata,&["country","party_country"]),
            &text_any(&business_metadata,&["business_email","email","party_email"]), &text_any(&business_metadata,&["phone","party_phone"]), None);
        let selected_buyer=!buyer.name.trim().is_empty();
        let supplier=if source.seller_name.is_some() || source.seller_legal_name.is_some() { seller } else { buyer.clone() };
        (if selected_buyer { buyer } else { business }, supplier)
    } else { (seller, buyer) };
    let (seller, buyer) = if let Some(canonical) = &source.phase1_canonical {
        (phase1_party(&canonical["seller"]), phase1_party(&canonical["buyer"]))
    } else {
        (seller, buyer)
    };
    let lines = extract_lines(&map);
    let adjustments = extract_adjustments(&map, &source.currency);
    let mut totals = vec![];
    if source.subtotal_amount != rust_decimal::Decimal::ZERO || !lines.is_empty() {
        totals.push(("Subtotal".into(), money(source.subtotal_amount, &source.currency)));
    }
    if source.discount_amount != rust_decimal::Decimal::ZERO {
        totals.push(("Discount".into(), money(source.discount_amount, &source.currency)));
    }
    if source.tax_amount != rust_decimal::Decimal::ZERO || matches!(source.definition_code.as_str(), "vat_invoice"|"credit_note"|"debit_note") {
        totals.push(("VAT / Tax".into(), money(source.tax_amount, &source.currency)));
    }
    if matches!(source.definition_code.as_str(), "vat_invoice"|"credit_note"|"debit_note"|"quotation"|"proforma_invoice"|"purchase_order") {
        totals.push(("Gross Total".into(), money(source.subtotal_amount + source.tax_amount, &source.currency)));
    }
    totals.push(("Total".into(), money(source.total_amount, &source.currency)));
    if source.outstanding_amount != source.total_amount && source.outstanding_amount != rust_decimal::Decimal::ZERO {
        totals.push(("Outstanding".into(), money(source.outstanding_amount, &source.currency)));
    }
    let terms = extract_terms(&map);
    let mut notes = extract_notes(&map);
    if matches!(source.definition_code.as_str(),"credit_note"|"debit_note") {
        let reason=text_any(&map,&["reason_reference","reason"]);
        if !reason.is_empty() {notes.push(format!("Adjustment reason: {reason}"));}
    }
    let amount_in_words = first_nonempty(&[
        text_any(&map, &["amount_in_words", "total_in_words", "amount_words"]),
        money_in_words(source.total_amount, &source.currency),
    ]);
    let extra_fields = extract_extra_fields(&map, &source.definition_code);
    let profile = document_profile(&source.definition_code, &source.definition_name);
    let verification_url = if source.verification_code.trim().is_empty() {
        String::new()
    } else {
        format!("{}/verify/{}", public_base_url.trim_end_matches('/'), source.verification_code.trim())
    };
    let verification_footer = output.verification_footer.clone();
    let letterhead = output.is_letterhead();
    let simplified_phase1_invoice = source.definition_code == "vat_invoice"
        && source.document_mode == "general"
        && source.invoice_profile.as_deref() == Some("simplified");
    let mut model=PresentationModel {
        payload: payload.clone(),
        builder_fields: {
            let mut fields=source.ui_state.get("builder_fields").cloned().unwrap_or(Value::Null);
            if let (Some(keys),Some(fields))=(source.ui_state.get("builder_output_fields").and_then(Value::as_array),fields.as_object_mut()) {
                fields.retain(|key,_|keys.iter().any(|value|value.as_str()==Some(key.as_str())));
            }
            if let (Some(labels), Some(fields))=(source.ui_state.get("builder_output_labels").and_then(Value::as_object),fields.as_object_mut()) {
                for (key,value) in fields { if let Some(label)=labels.get(key).filter(|v|v.as_str().is_some_and(|s|!s.is_empty())) {*value=label.clone();} }
            }
            fields
        },
        include_acceptance: source.ui_state.get("includeAcceptance").and_then(Value::as_bool).unwrap_or(true),
        definition_code: source.definition_code.clone(),
        title: if simplified_phase1_invoice { "Simplified Tax Invoice".into() } else { profile.title.to_owned() },
        title_ar: if simplified_phase1_invoice { "فاتورة ضريبية مبسطة".into() } else { profile.title_ar.to_owned() },
        subtitle: profile.subtitle.to_owned(),
        subtitle_ar: profile.subtitle_ar.to_owned(),
        seller_label: profile.seller_label.to_owned(),
        seller_label_ar: profile.seller_label_ar.to_owned(),
        buyer_label: profile.buyer_label.to_owned(),
        buyer_label_ar: profile.buyer_label_ar.to_owned(),
        lines_label: profile.lines_label.to_owned(),
        lines_label_ar: profile.lines_label_ar.to_owned(),
        notice: if source.document_mode=="general" {String::new()} else {profile.notice.to_owned()},
        signature_left: profile.signature_left.to_owned(),
        signature_left_ar: profile.signature_left_ar.to_owned(),
        signature_right: profile.signature_right.to_owned(),
        signature_right_ar: profile.signature_right_ar.to_owned(),
        number: source.document_number.clone(),
        status: source.status.clone(),
        mode: source.document_mode.clone(),
        issue_date: if source.document_mode.starts_with("zatca_phase2_"){source.issue_date.map(|d|d.to_string()).unwrap_or_default()}else{format_date(source.issue_date)},
        issue_datetime: source.phase1_canonical.as_ref().and_then(|evidence| evidence.get("issued_at")).or_else(|| source.metadata.get("phase2_frozen_issue_datetime")).and_then(Value::as_str).map(str::to_owned).unwrap_or_else(||source.created_at.to_rfc3339()),
        due_date: format_date(source.due_date),
        currency: source.currency.clone(),
        quantity_label: tax_quantity_label(&map),
        price_label: tax_price_label(&map),
        seller,
        buyer,
        lines,
        adjustments,
        totals,
        terms,
        notes,
        amount_in_words,
        extra_fields,
        verification_code: source.verification_code.clone(),
        verification_url,
        verification_footer,
        public_attachment_count: source.public_attachment_count.max(0),
        zatca_qr_payload: source.zatca_qr.clone().unwrap_or_default(),
        zatca_status: source.zatca_status.clone().unwrap_or_default(),
        invoice_profile: source.invoice_profile.clone().unwrap_or_default(),
        official_xml_hash: source.official_xml_hash.clone().unwrap_or_default(),
        letterhead,
        template_label: match (&source.template_name, source.template_version_number) {
            (Some(name), Some(version)) => format!("{} v{}", name, version),
            (Some(name), None) => name.clone(),
            _ => String::new(),
        },
    };
    if model.mode.starts_with("zatca_phase2_"){phase2::decorate(&mut model);}
    model
}

fn seller_contact_value(party_value: Option<&str>, business_metadata: &Map<String, Value>, keys: &[&str], uses_business: bool) -> String {
    let profile_value = if uses_business { text_any(business_metadata, keys) } else { String::new() };
    first_nonempty(&[profile_value, party_value.unwrap_or_default().into()])
}

fn preferred_payload(source: &RenderSource) -> Value {
    // Vouchers record entered funds and allocations, not a cached priced table.
    if matches!(source.definition_code.as_str(), "receipt_voucher" | "payment_voucher") {
        return docgen_domain::canonicalize_document_payload(&source.definition_code, &source.input_payload)
            .map(|value| value.payload).unwrap_or_else(|_| source.input_payload.clone());
    }
    if source.normalized_payload.as_object().is_some_and(|value| !value.is_empty()) {
        source.normalized_payload.clone()
    } else {
        source.input_payload.clone()
    }
}

fn render_pdf(
    model: &PresentationModel,
    regular_font: Vec<u8>,
    bold_font: Vec<u8>,
    arabic_font: Vec<u8>,
    arabic_bold_font: Vec<u8>,
    output: &OutputSpec,
    letterhead_asset: Option<&LoadedLetterhead>,
) -> Result<Vec<u8>, RenderError> {
    let metrics = TaxTextMetrics::new(&regular_font, &bold_font, &arabic_font, &arabic_bold_font);
    let html = render_html(model, output, &metrics);
    let images = BTreeMap::new();
    let mut fonts = BTreeMap::new();
    fonts.insert("DocgenSans".into(), Base64OrRaw::Raw(regular_font));
    fonts.insert("DocgenSansBold".into(), Base64OrRaw::Raw(bold_font));
    fonts.insert("DocgenArabic".into(), Base64OrRaw::Raw(arabic_font));
    fonts.insert("DocgenArabicBold".into(), Base64OrRaw::Raw(arabic_bold_font));
    let (page_width, page_height) = output.page_dimensions_mm();
    let margins = output.layout_margins();
    let options = GeneratePdfOptions {
        page_width: Some(page_width), page_height: Some(page_height),
        margin_top: Some(margins.top), margin_right: Some(margins.right),
        margin_bottom: Some(margins.bottom), margin_left: Some(margins.left),
        ..Default::default()
    };
    let mut warnings = Vec::new();
    let mut doc = PdfDocument::from_html(&html, &images, &fonts, &options, &mut warnings)
        .map_err(|error| RenderError::Render(format!("printpdf HTML layout failed: {error}")))?;
    doc.metadata.info.document_title = format!("{} {}", model.title, model.number).trim().to_owned();
    add_tax_page_decorations(&mut doc, model, output, &fonts, &metrics)?;
    let content_pdf = doc.save(&PdfSaveOptions { subset_fonts: true, ..Default::default() }, &mut warnings);
    if content_pdf.len() < 100 { return Err(RenderError::Render("printpdf returned an empty PDF".into())); }
    if let Some(asset) = letterhead_asset {
        apply_letterhead_background(&content_pdf, asset, output)
    } else {
        Ok(content_pdf)
    }
}

fn tax_metadata_html(model: &PresentationModel) -> String {
    let (number_label, number_label_ar) = match model.definition_code.as_str() {
        "credit_note" => ("Credit Note #", "رقم الإشعار الدائن"),
        "debit_note" => ("Debit Note #", "رقم الإشعار المدين"),
        _ => ("Invoice #", "رقم الفاتورة"),
    };
    let (date_label, date_label_ar) = tax_date_label(&model.definition_code);
    let mut fields = vec![(number_label, number_label_ar, model.number.as_str()), (date_label, date_label_ar, model.issue_date.as_str())];
    let reference = model.extra_fields.iter().find(|(key,_)| key=="Reference Invoice Number" || key=="Reference Document Number").map(|(_,value)|value.as_str()).unwrap_or_default();
    if matches!(model.definition_code.as_str(),"credit_note"|"debit_note") && !reference.trim().is_empty() {
        fields.push(("Reference Invoice", "الفاتورة المرجعية", reference));
    } else if !model.due_date.trim().is_empty() {
        fields.push(("Due Date", "تاريخ الاستحقاق", model.due_date.as_str()));
    }
    let time=model.issue_datetime.split('T').nth(1).unwrap_or("");
    if model.mode.starts_with("zatca_phase2_") {
        fields.push(("Issue Time", "وقت الإصدار", time));
        if let Some(supply)=model.payload.get("supply_date").and_then(Value::as_str).filter(|v|!v.is_empty()){fields.push(("Supply Date","تاريخ التوريد",supply));}
        if let Some(end)=model.payload.get("supply_end_date").and_then(Value::as_str).filter(|v|!v.is_empty()){fields.push(("Supply End Date","نهاية التوريد",end));}
    }
    let rows = fields.into_iter().map(|(label,label_ar,value)|format!(
        "<tr><td><div class=\"label\">{}</div><div class=\"ar\" dir=\"rtl\">{}</div></td><td class=\"colon\">:</td><td class=\"value\">{}</td></tr>",esc(label),ar_html(label_ar),esc(value)
    )).collect::<String>();
    format!(r#"<html><head><style>
body {{ margin:0; color:#111; font-family:'DocgenSans'; font-size:8pt; line-height:3.5mm; }}
table {{ width:100%; border-collapse:collapse; table-layout:fixed; }} td {{ padding:0 0 1.5mm; vertical-align:top; border:0; }}
.label {{ font-family:'DocgenSans'; font-size:8pt; line-height:3.5mm; white-space:nowrap; }} .ar {{ font-family:'DocgenArabic'; font-size:7.4pt; line-height:3.5mm; }}
.colon {{ text-align:center; }} .value {{ text-align:right; white-space:nowrap; }} .ar-space {{ font-family:'DocgenSans'; }}
</style></head><body><table><colgroup><col style="width:45%"/><col style="width:5%"/><col style="width:50%"/></colgroup>{rows}</table></body></html>"#)
}

fn add_tax_metadata(doc: &mut PdfDocument, model: &PresentationModel, output: &OutputSpec, fonts: &BTreeMap<String, Base64OrRaw>, metrics: &TaxTextMetrics) -> Result<(), RenderError> {
    use printpdf::{CurTransMat, Mm, Op};
    let (width,height)=output.page_dimensions_mm();
    let margins=output.layout_margins();
    let content_width=width-margins.left-margins.right;
    let fragment_height=if model.mode.starts_with("zatca_phase2_"){phase2::metadata_height(model)}else{40.0};
    let options=GeneratePdfOptions { page_width:Some(content_width*0.3228),page_height:Some(fragment_height),margin_top:Some(0.0),margin_right:Some(0.0),margin_bottom:Some(0.0),margin_left:Some(0.0),..Default::default() };
    // A top-level fragment avoids the native engine's nested table/rowspan width errors.
    let html=if is_tax_document_family(&model.definition_code) {tax_metadata_html(model)} else {structured::metadata_html(model,output,metrics)};
    let mut fragment=PdfDocument::from_html(&html,&BTreeMap::new(),fonts,&options,&mut Vec::new())
        .map_err(|error|RenderError::Render(format!("Invoice metadata layout failed: {error}")))?;
    if fragment.pages.len()!=1 { return Err(RenderError::Render("Invoice metadata exceeds its reserved area".into())); }
    doc.resources.fonts.map.extend(fragment.resources.fonts.map);
    doc.resources.extgstates.map.extend(fragment.resources.extgstates.map);
    doc.resources.layers.map.extend(fragment.resources.layers.map);
    if let Some(page)=doc.pages.first_mut() {
        let x=margins.left+content_width*0.6772;
        let y=height-margins.top-output.first_page_extra_top_mm()-document_header_height(model,output,metrics)-fragment_height;
        page.ops.push(Op::SaveGraphicsState);
        page.ops.push(Op::SetTransformationMatrix { matrix:CurTransMat::Translate(Mm(x).into(),Mm(y).into()) });
        page.ops.append(&mut fragment.pages[0].ops);
        page.ops.push(Op::RestoreGraphicsState);
    }
    Ok(())
}

// Place page decorations after layout so they cannot affect pagination.
fn add_tax_page_decorations(doc: &mut PdfDocument, model: &PresentationModel, output: &OutputSpec, fonts: &BTreeMap<String, Base64OrRaw>, metrics: &TaxTextMetrics) -> Result<(), RenderError> {
    use printpdf::{Actions, BorderArray, BuiltinFont, Color, Greyscale, LinkAnnotation, Mm, Op, PdfFontHandle, Point, Pt, RawImage, Rect, TextItem, XObjectTransform};
    let (width, height) = output.page_dimensions_mm();
    let margins = output.layout_margins();
    add_tax_metadata(doc, model, output, fonts, metrics)?;
    if let Some(payload) = tax_qr_payload(model) {
        let image = RawImage::decode_from_bytes(&qr_png(&payload)?, &mut Vec::new())
            .map_err(|error| RenderError::Render(format!("QR image decoding failed: {error}")))?;
        let size = Pt::from(Mm(24.0)).0;
        let scale_x = size / image.width as f32;
        let scale_y = size / image.height as f32;
        let id = doc.add_image(&image);
        if let Some(page) = doc.pages.first_mut() {
            page.ops.push(Op::UseXobject { id, transform: XObjectTransform {
                translate_x: Some(Mm((width - 24.0) / 2.0).into()),
                translate_y: Some(Mm(height - margins.top - output.first_page_extra_top_mm() - document_header_height(model,output,metrics) - 24.0 - 1.25).into()),
                scale_x: Some(scale_x), scale_y: Some(scale_y), dpi: Some(72.0), ..Default::default()
            }});
        }
    }
    let text = rich_text_plain(&tax_footer_evidence_html(model));
    let footer_font = BuiltinFont::Helvetica.get_parsed_font();
    let text_width = |value: &str| -> f32 {
        value.chars().map(|ch| {
            footer_font.as_ref().and_then(|font| {
                font.lookup_glyph_index(ch as u32).and_then(|glyph| font.get_glyph_width_internal(glyph))
                    .map(|advance| advance as f32 / font.font_metrics.units_per_em as f32 * 7.0)
            }).unwrap_or(7.0)
        }).sum()
    };
    // Keep the product credit separate from the conditional attachment link.
    let credit = if model.mode=="zatca_phase2_sandbox" { "TEST COPY | Powered by CS Fatoora" } else { "Powered by CS Fatoora" };
    let credit_width = text_width(credit);
    let credit_x = Pt(Pt::from(Mm(width - margins.right)).0 - credit_width);
    for page in &mut doc.pages {
        page.ops.extend([
            Op::SaveGraphicsState, Op::StartTextSection,
            Op::SetFont { font: PdfFontHandle::Builtin(BuiltinFont::Helvetica), size: Pt(7.0) },
            Op::SetFillColor { col: Color::Greyscale(Greyscale { percent: 0.35, icc_profile: None }) },
            Op::SetTextCursor { pos: Point { x: credit_x, y: Mm(output.footer_baseline_mm()).into() } },
            Op::ShowText { items: vec![TextItem::Text(credit.into())] },
            Op::EndTextSection, Op::RestoreGraphicsState,
        ]);
    }
    if text.is_empty() { return Ok(()); }
    let available_width = Pt::from(Mm(width - margins.left - margins.right - 8.0)).0 - credit_width;
    let mut lines = vec![String::new()];
    for word in text.split_whitespace() {
        let line = lines.last_mut().unwrap();
        if !line.is_empty() && text_width(&format!("{line} {word}")) > available_width {
            lines.push(word.to_owned());
        } else {
            if !line.is_empty() { line.push(' '); }
            line.push_str(word);
        }
    }
    if let Some(page) = doc.pages.last_mut() {
        let x = Pt::from(Mm(margins.left));
        let bottom = if output.is_letterhead() || lines.len() <= 2 { output.footer_baseline_mm() } else { 3.0 };
        for (index, line) in lines.iter().enumerate() {
            let y = Pt::from(Mm(bottom + (lines.len() - index - 1) as f32 * 3.0));
            page.ops.extend([
                Op::SaveGraphicsState, Op::StartTextSection,
                Op::SetFont { font: PdfFontHandle::Builtin(BuiltinFont::Helvetica), size: Pt(7.0) },
                Op::SetFillColor { col: Color::Greyscale(Greyscale { percent: 0.35, icc_profile: None }) },
                Op::SetTextCursor { pos: Point { x, y } },
                Op::ShowText { items: vec![TextItem::Text(line.clone())] },
                Op::EndTextSection, Op::RestoreGraphicsState,
            ]);
            if model.public_attachment_count > 0 && !model.verification_url.is_empty() {
                page.ops.push(Op::LinkAnnotation { link: LinkAnnotation::new(
                    Rect { x, y: Pt(y.0 - 2.0), width: Pt(text_width(line)), height: Pt(9.0), mode: None, winding_order: None },
                    Actions::Uri(model.verification_url.clone()), Some(BorderArray::Solid([0.0, 0.0, 0.0])), None, None,
                ) });
            }
        }
    }
    Ok(())
}

fn render_docx(model: &PresentationModel) -> Result<Vec<u8>, RenderError> {
    let fonts = docx_fonts();
    let arabic_fonts = docx_arabic_fonts();
    let mut doc = Docx::new().default_fonts(fonts.clone()).default_size(20);
    doc = doc.add_paragraph(
        Paragraph::new().align(AlignmentType::Center)
            .add_run(Run::new().add_text(&model.title).bold().size(34))
            .add_run(Run::new().add_text(format!("\n{}", model.title_ar)).bold().size(28).fonts(arabic_fonts.clone())),
    );
    if !model.subtitle.is_empty() || !model.subtitle_ar.is_empty() {
        doc = doc.add_paragraph(
            Paragraph::new().align(AlignmentType::Center)
                .add_run(Run::new().add_text(&model.subtitle).size(18))
                .add_run(Run::new().add_text(format!("\n{}", model.subtitle_ar)).size(17).fonts(arabic_fonts.clone())),
        );
    }
    if !model.number.is_empty() {
        doc = doc.add_paragraph(Paragraph::new().align(AlignmentType::Center).add_run(Run::new().add_text(format!("No. {}", model.number)).bold()));
    }
    doc = doc.add_table(Table::without_borders(vec![
        TableRow::new(vec![
            docx_cell(&format!("{} / {}", model.seller_label, model.seller_label_ar), true),
            docx_cell(&format!("{} / {}", model.buyer_label, model.buyer_label_ar), true),
        ]),
        TableRow::new(vec![docx_cell(&party_multiline(&model.seller), false), docx_cell(&party_multiline(&model.buyer), false)]),
    ]));
    let mut meta = vec![("Status", model.status.clone()), ("Issue date", model.issue_date.clone()), ("Due date", model.due_date.clone()), ("Currency", model.currency.clone())];
    if !model.zatca_status.is_empty() { meta.push(("ZATCA status", model.zatca_status.clone())); }
    doc = doc.add_paragraph(Paragraph::new().add_run(Run::new().add_text("Document details").bold().size(24)));
    let meta_rows = meta.into_iter().filter(|(_,v)|!v.is_empty()).map(|(k,v)|TableRow::new(vec![docx_cell(k,true),docx_cell(&v,false)])).collect::<Vec<_>>();
    if !meta_rows.is_empty() { doc = doc.add_table(Table::new(meta_rows)); }
    if !model.lines.is_empty() {
        doc = doc.add_paragraph(Paragraph::new().add_run(Run::new().add_text(format!("{} / {}", model.lines_label, model.lines_label_ar)).bold().size(24)));
        let mut rows = vec![TableRow::new(vec![docx_cell("Description",true),docx_cell("Qty",true),docx_cell("Rate",true),docx_cell("Discount",true),docx_cell("VAT %",true),docx_cell("VAT",true),docx_cell("Total",true)])];
        for line in &model.lines {
            rows.push(TableRow::new(vec![docx_cell(&format_line_description(line),false),docx_cell(&line.quantity,false),docx_cell(&line.unit_price,false),docx_cell(&line.discount,false),docx_cell(&line.tax_rate,false),docx_cell(&line.tax_amount,false),docx_cell(&line.total,false)]));
        }
        doc = doc.add_table(Table::new(rows));
    }
    if !model.extra_fields.is_empty() {
        doc = doc.add_paragraph(Paragraph::new().add_run(Run::new().add_text("Details").bold().size(24)));
        doc = doc.add_table(Table::new(model.extra_fields.iter().map(|(k,v)|TableRow::new(vec![docx_cell(k,true),docx_cell(v,false)])).collect()));
    }
    doc = doc.add_paragraph(Paragraph::new().add_run(Run::new().add_text("Summary").bold().size(24)));
    doc = doc.add_table(Table::new(model.totals.iter().map(|(k,v)|TableRow::new(vec![docx_cell(k,true),docx_cell(v,false)])).collect()));
    if !model.terms.is_empty() {
        doc = doc.add_paragraph(Paragraph::new().add_run(Run::new().add_text("Terms & Conditions / الشروط والأحكام").bold().size(24)));
        for term in &model.terms { doc = doc.add_paragraph(Paragraph::new().add_run(Run::new().add_text(term))); }
    }
    if !model.notes.is_empty() {
        doc = doc.add_paragraph(Paragraph::new().add_run(Run::new().add_text("Additional Notes / ملاحظات إضافية").bold().size(24)));
        for note in &model.notes { doc = doc.add_paragraph(Paragraph::new().add_run(Run::new().add_text(note))); }
    }
    if !model.notice.is_empty() {
        doc = doc.add_paragraph(Paragraph::new().add_run(Run::new().add_text(&model.notice).italic().size(16)));
    }
    if !model.signature_left.is_empty() || !model.signature_right.is_empty() {
        doc = doc.add_paragraph(Paragraph::new().add_run(Run::new().add_text("Signatures / الاعتماد").bold().size(22)));
        doc = doc.add_table(Table::without_borders(vec![TableRow::new(vec![
            docx_cell(&format!("{} / {}\n\nName: ____________________\nSignature: ________________", model.signature_left, model.signature_left_ar), false),
            docx_cell(&format!("{} / {}\n\nName: ____________________\nSignature: ________________", model.signature_right, model.signature_right_ar), false),
        ])]));
    }
    if !model.verification_code.is_empty() {
        doc = doc.add_paragraph(Paragraph::new().add_run(Run::new().add_text(format!("Verification: {}\n{}", model.verification_code, model.verification_url)).size(16)));
    }
    let mut buffer = Cursor::new(Vec::new());
    doc.build().pack(&mut buffer).map_err(|error| RenderError::Render(format!("DOCX packaging failed: {error}")))?;
    let bytes = buffer.into_inner();
    if bytes.len() < 200 { return Err(RenderError::Render("DOCX renderer returned an empty package".into())); }
    Ok(bytes)
}

fn render_html(model: &PresentationModel, output: &OutputSpec, metrics: &TaxTextMetrics) -> String {
    if is_tax_document_family(&model.definition_code) {
        render_tax_document_html(model, output, metrics)
    } else {
        render_generic_html(model, output, metrics)
    }
}

fn render_generic_html(model: &PresentationModel, output: &OutputSpec, metrics: &TaxTextMetrics) -> String {
    structured::render(model, output, metrics)
}

fn is_tax_document_family(code: &str) -> bool {
    matches!(code, "vat_invoice" | "credit_note" | "debit_note")
}

fn render_tax_document_html(model: &PresentationModel, output: &OutputSpec, metrics: &TaxTextMetrics) -> String {
    let phase2=model.mode.starts_with("zatca_phase2_");
    let issuer = tax_seller_html(&model.seller,output,metrics)+&if phase2{phase2::seller_extra_html(&model.seller)}else{String::new()};
    let customer = if phase2 {phase2::buyer_html(&model.buyer)}else{tax_buyer_html(&model.buyer)};
    let subtotal = total_value(model, "Subtotal");
    let tax = total_value(model, "VAT / Tax");
    let gross_total = total_value(model, "Gross Total");
    let total = total_value(model, "Total");
    let discount = total_value(model, "Discount");
    let net = &total;
    let terms = if model.terms.is_empty() { String::new() } else {
        format!("<section class=\"notes terms\"><h3>Terms &amp; Conditions: <span class=\"ar-label\" dir=\"rtl\">{}</span></h3>{}</section>", ar_html("الشروط والأحكام"), model.terms.iter().map(|term| format!("<p>{}</p>", note_html(term))).collect::<String>())
    };
    let notes = if model.notes.is_empty() { String::new() } else {
        format!("<section class=\"notes additional-notes\"><h3>Additional Notes:</h3>{}</section>", model.notes.iter().map(|note| format!("<p>{}</p>", note_html(note))).collect::<String>())
    };
    let amount_words = if model.amount_in_words.is_empty() { String::new() } else {
        format!("<section class=\"amount-words\"><strong>Amount In Words:</strong> <span>{}</span></section>", esc(&model.amount_in_words))
    };
    let item_tables=tax_item_tables(model,output,metrics,&subtotal,&tax,&gross_total,&discount,net);
    let prepayments=if phase2{phase2::prepayment_html(model)}else{String::new()};
    let letterhead = if model.letterhead { "letterhead" } else { "" };
    let page_rule = output.css_page_rule();
    let first_extra_top = output.first_page_extra_top_mm();
    let header_height = document_header_height(model,output,metrics);
    let identity_height=structured::identity_height(model,output,metrics);
    let phase2_title_style=if phase2{".doc-title h1, .doc-title .ar-title {left:0;white-space:normal;}"}else{""};
    let title_html = if phase2 {esc(&model.title)} else {esc(&model.title).replace(' ', "&nbsp;")};
    let title_ar_html=if phase2 {wrap_table_text(&model.title_ar,tax_content_width_pt(output)*0.42-8.0,metrics,12.2,true).iter().map(|line|ar_html(line)).collect::<Vec<_>>().join("<br/>")}else{ar_html(&model.title_ar)};
    let test_notice = if model.mode=="zatca_phase2_sandbox" { "<div class=\"test-copy\">TEST COPY / <span dir=\"rtl\">نسخة تجريبية</span></div>" } else { "" };
    let (page_width, _) = output.page_dimensions_mm();
    let margins = output.layout_margins();
    // Explicit physical width avoids the HTML engine resolving a nested 100%
    // seller line against an already reduced table-cell width.
    let seller_details_width = (page_width - margins.left - margins.right) * 0.66;
    format!(r#"<!DOCTYPE html><html><head><style>
{page_rule}
* {{ box-sizing:border-box; }}
body {{ font-family:'DocgenSans','DocgenArabic',sans-serif; color:#111; font-size:8.4pt; line-height:1.18; margin:0; }}
table {{ width:100%; border-collapse:collapse; }} td {{ vertical-align:top; }}
.letterhead .top {{ margin-top:{first_extra_top:.2}mm; }}
.top {{ table-layout:fixed; height:{header_height:.2}mm; margin:0; }} .top td {{ padding:0; }}
.issuer {{ width:58%; padding-right:6mm !important; }} .doc-title {{ width:42%; text-align:right; white-space:nowrap; }}
.issuer .seller-name {{ display:block; width:{seller_details_width:.2}mm; font-family:'DocgenSansBold'; font-size:13.4pt; letter-spacing:-1pt; line-height:1.05; margin:0 0 .8mm; white-space:nowrap; }} .issuer .seller-ar {{ width:{seller_details_width:.2}mm; font-family:'DocgenArabicBold'; font-size:11.4pt; line-height:1.05; margin-bottom:.5mm; text-align:left; white-space:nowrap; }} .issuer .seller-line {{ width:{seller_details_width:.2}mm; line-height:4mm; white-space:normal; overflow-wrap:anywhere; }}
.doc-title h1 {{ position:relative; left:45mm; text-align:right; font-family:'DocgenSansBold'; font-size:13.2pt; margin:0; line-height:1; white-space:nowrap; }} .doc-title .ar-title {{ position:relative; left:45mm; text-align:right; font-family:'DocgenArabicBold'; font-size:12.2pt; line-height:1; margin-top:.7mm; white-space:nowrap; }}
.doc-title .test-copy {{ position:relative; left:45mm; text-align:right; font-size:9pt; line-height:1.2; font-weight:bold; margin-top:2mm; }}
.muted {{ color:#333; }} .small {{ font-size:5.45pt; line-height:2.75mm; }}
.identity {{ table-layout:fixed; height:{identity_height:.2}mm; margin:0; }} .identity>tbody>tr>td {{ border:0; vertical-align:top; }}
.bill {{ padding-right:6mm !important; }} .bill h3 {{ font-family:'DocgenSansBold'; font-size:9.6pt; line-height:1; margin:0 0 .45mm; }} .bill .bill-ar {{ font-family:'DocgenArabic'; font-size:8.1pt; line-height:1; margin-bottom:1.55mm; text-align:left; }} .bill .buyer-line {{ width:100%; font-size:9pt; line-height:4.2mm; white-space:normal; }} .bill .buyer-muted {{ color:#333; }}
.qr {{ vertical-align:top !important; padding:0 !important; }} .meta {{ padding:0 !important; vertical-align:top !important; }}
.ar-label {{ display:inline; font-family:'DocgenArabicBold'; font-size:6.4pt; line-height:1.05; }} .ar-space {{ font-family:'DocgenSans'; font-weight:normal; }}
.tax-table {{ table-layout:fixed; page-break-inside:auto; margin-top:1.5mm; border-collapse:collapse; }} .tax-table.continuation {{ margin-top:0; }}
.tax-table th {{ height:8.7mm; background:#e5e7eb; color:#000; border:.2px solid #2b2b2b; padding:1mm; font-family:'DocgenSansBold'; font-size:6.95pt; text-align:center; vertical-align:middle; line-height:3.35mm; }} .tax-table th:nth-child(2) {{ padding-left:1.5mm; text-align:left; font-size:7.05pt; }} .tax-table th:nth-child(5) {{ font-size:6.55pt; }} .tax-table th .ar-label {{ font-size:6.4pt; line-height:1; }}
.tax-table td {{ border:.2px solid #2b2b2b; padding:1mm 1.5mm; vertical-align:middle; font-size:7pt; }} .tax-table .line-row td {{ height:8.5mm; padding-top:1mm; padding-bottom:1mm; vertical-align:middle; }} .tax-table .line-row td:nth-child(2) {{ height:8.5mm; padding-top:1mm; padding-bottom:1mm; vertical-align:middle; font-size:7.15pt; text-align:left; }} .line-cell {{ line-height:2.85mm; }} .line-cell .small,.tax-detail {{ color:#404040; font-family:'DocgenSans'; font-size:5.75pt; font-style:italic; line-height:2.85mm; }} .line-desc {{ white-space:normal; overflow-wrap:anywhere; }} .tax-table tr {{ page-break-inside:avoid; break-inside:avoid-page; }} .tax-table .line-row.row-odd td {{ background:#fff; }} .tax-table .line-row.row-even td {{ background:#f4f6f8; }}
.tax-table th:nth-child(2) {{ text-align:left; }}
.right {{ text-align:right; }} .center {{ text-align:center; }} .empty {{ text-align:center; color:#777; padding:5mm !important; }}
.summary-row td {{ height:6mm; padding:.65mm 1.5mm; vertical-align:middle; background:#f7f7f7; font-weight:normal; line-height:2.35mm; }} .summary-label {{ text-align:right; line-height:2.25mm; white-space:nowrap; }} .summary-ar {{ font-family:'DocgenArabicBold'; font-size:5.8pt; line-height:1; }} .adjustment-row td {{ height:6mm; padding:.65mm 1.5mm; vertical-align:middle; background:#fff; line-height:2.35mm; }} .adjustment-row .summary-label {{ padding-right:3mm; }} .net td {{ height:6mm; padding:.65mm 1.5mm; vertical-align:middle; background:#fff; color:#111; font-size:6.9pt; line-height:2.35mm; }} .net td:last-child {{ font-family:'DocgenSansBold'; font-size:7.1pt; }}
.amount-words,.notes {{ page-break-inside:avoid; }} .amount-words {{ margin-top:2.8mm; font-size:8pt; }} .amount-words strong {{ font-family:'DocgenSansBold'; margin-right:1mm; }} .notes {{ margin-top:1.9mm; }} .notes h3 {{ font-family:'DocgenSansBold'; font-size:7.4pt; margin:0 0 1mm; }} .notes p {{ margin:0; font-size:7.2pt; line-height:3.05mm; white-space:normal; }}
{phase2_title_style}</style></head><body class="{letterhead}">
<table class="top"><tr><td class="issuer">{issuer}</td><td class="doc-title"><h1>{title}</h1><div class="ar-title" dir="rtl">{title_ar}</div>{test_notice}</td></tr></table>
<table class="identity"><colgroup><col style="width:42.33%"/><col style="width:25.39%"/><col style="width:32.28%"/></colgroup><tr><td class="bill"><h3>Bill To:</h3><div class="bill-ar" dir="rtl">{bill_to_ar}</div>{customer}</td><td class="qr"></td><td class="meta"></td></tr></table>
{item_tables}{prepayments}{amount_words}{terms}{notes}
</body></html>"#,
        page_rule=page_rule,first_extra_top=first_extra_top,seller_details_width=seller_details_width,letterhead=letterhead, issuer=issuer, title=title_html, title_ar=title_ar_html, bill_to_ar=ar_html("فاتورة إلى"), customer=customer,
        item_tables=item_tables, amount_words=amount_words, terms=terms, notes=notes,
    )
}

fn tax_item_tables(model:&PresentationModel,output:&OutputSpec,metrics:&TaxTextMetrics,subtotal:&str,tax:&str,gross_total:&str,discount:&str,net:&str)->String{
    let widths=tax_column_widths(model,output,metrics,subtotal,tax,gross_total,net);
    let content_width=tax_content_width_pt(output);
    let cell_widths=widths.map(|width|content_width*width/100.0-printpdf::Pt::from(printpdf::Mm(3.0)).0);
    let amount=|column:usize,value:&str,bold:bool,size:f32|tax_cell_html(value,cell_widths[column],metrics,size,bold);
    let discount_row=if discount.is_empty(){String::new()}else{format!("<tr class=\"summary-row\"><td colspan=\"4\" class=\"summary-label\">Discount (-) <span dir=\"rtl\">الخصم</span></td><td></td><td></td><td class=\"right\">{}</td></tr>",amount(6,discount,false,7.0))};
    let adjustment_rows=model.adjustments.iter().map(|adjustment|format!("<tr class=\"adjustment-row\"><td colspan=\"6\" class=\"summary-label\">{}({})<br/><span class=\"summary-ar\" dir=\"rtl\">{}</span></td><td class=\"right\">{}</td></tr>",esc(&adjustment.label),if adjustment.is_charge{"+"}else{"-"},ar_html(adjustment_label_ar(&adjustment.label)),amount(6,&format!("{}{}",if adjustment.is_charge{""}else{"-"},money_number(&adjustment.amount)),false,7.0))).collect::<String>();
    let summary=format!("<tr class=\"summary-row grand\"><td colspan=\"4\" class=\"summary-label\">Total<br/><span class=\"summary-ar\" dir=\"rtl\">{}</span></td><td class=\"right\">{}</td><td class=\"right\">{}</td><td class=\"right\">{}</td></tr>{discount_row}{adjustment_rows}<tr class=\"summary-row net\"><td colspan=\"6\" class=\"summary-label\">Net Amount<br/><span class=\"summary-ar\" dir=\"rtl\">{}</span></td><td class=\"right\">{}</td></tr>",ar_html("الإجمالي"),amount(4,&money_number(subtotal),false,7.0),amount(5,&money_number(tax),false,7.0),amount(6,&money_number(gross_total),false,7.0),ar_html("المبلغ الصافي"),amount(6,&format!("{} {}",model.currency,money_number(net)),true,7.1));
    let summary=phase2::totals_html(model).unwrap_or(summary);
    let columns=format!("<colgroup>{}</colgroup>",widths.iter().map(|width|format!("<col style=\"width:{width:.2}%\"/>" )).collect::<String>());
    let mut header=tax_table_header(&model.currency,&model.quantity_label,&model.price_label,&widths,&cell_widths,metrics);
    if model.mode.starts_with("zatca_phase2_") && model.invoice_profile=="simplified" {header=header.replace("Net&nbsp;Amount","Amount<br/>inclusive of VAT").replace(&ar_html("المبلغ الصافي"),&format!("{}<br/>{}",ar_html("المبلغ"),ar_html("شامل الضريبة")));}
    let (first_rows, _continuation_rows)=tax_page_capacities(output);
    let first_budget=(first_rows as f32*8.5-(document_header_height(model,output,metrics)-35.75)-(structured::identity_height(model,output,metrics)-36.0)).max(8.5);
    // Continuation pages have no party header. Keep a closing-content reserve,
    // and let measured rows use the remaining physical space.
    let continuation_budget=(output.continuation_usable_height_mm()-115.0).max(40.0);
    let mut rendered_rows=Vec::new();let mut heights=Vec::new();
    for (index,line) in model.lines.iter().enumerate() {
        let description_lines=wrap_table_text(&inline_text(&line.description),cell_widths[1],metrics,7.15,false);
        let max_lines=((continuation_budget-8.0)/3.3).floor().max(1.0) as usize;
        let mut offset=0;let mut part_index=0;
        while offset<description_lines.len() {
            let limit=if rendered_rows.is_empty(){((first_budget-8.0)/3.3).floor().max(1.0) as usize}else{max_lines};
            let end=(offset+limit).min(description_lines.len());
            let mut part=line.clone();part.description=description_lines[offset..end].join(" ");
            if part_index>0 {
                // Carry long descriptions into a bordered continuation row,
                // preserving the original line number and financial value once.
                part.quantity.clear();part.unit_price.clear();part.taxable_amount.clear();part.tax_amount.clear();part.tax_rate.clear();part.total.clear();
            }
            heights.push(tax_line_height(&part,&cell_widths,metrics));
            rendered_rows.push(tax_line_rows(&[part],index,&cell_widths,metrics));
            offset=end;part_index+=1;
        }
    }
    let mut chunks=if heights.is_empty(){vec![(0,0)]}else{structured::schedule_chunks(&heights,first_budget,continuation_budget)};
    if heights.first().is_some_and(|height|*height>first_budget) {
        chunks=vec![(0,0)];chunks.extend(structured::schedule_chunks(&heights,continuation_budget,continuation_budget));
    }
    chunks.iter().enumerate().map(|(page_index,(offset,count))|{
        if *count==0 && !model.lines.is_empty(){return String::new();}
        let rows=if model.lines.is_empty(){"<tr><td colspan=\"7\" class=\"empty\">No line items</td></tr>".into()}else{rendered_rows[*offset..*offset+*count].join("")};
        let page_summary=if page_index+1==chunks.len(){summary.as_str()}else{""};
        let continuation=if page_index==0{""}else{" continuation"};
        let page_break=if page_index==0{""}else{"<pagebreak/>"};
        format!("{page_break}<table class=\"tax-table{continuation}\">{columns}<tbody>{header}{rows}{page_summary}</tbody></table>")
    }).collect()
}

fn tax_page_capacities(output:&OutputSpec)->(usize,usize){
    const BASELINE_USABLE_MM:f32=272.0;
    const ROW_HEIGHT_MM:f32=8.5;
    fn capacity(base:usize,usable:f32)->usize{
        let delta=(usable-BASELINE_USABLE_MM)/ROW_HEIGHT_MM;
        let adjusted=if delta>=0.0{base as isize+delta.floor() as isize}else{base as isize-(-delta).ceil() as isize};
        adjusted.clamp(1,24) as usize
    }
    (capacity(11,output.first_usable_height_mm()),capacity(14,output.continuation_usable_height_mm()))
}

fn tax_page_chunks(line_count:usize)->Vec<(usize,usize)>{tax_page_chunks_with_capacities(line_count,11,14)}

fn tax_page_chunks_with_capacities(line_count:usize,first_page_rows:usize,continuation_page_rows:usize)->Vec<(usize,usize)>{
    let first_page_rows=first_page_rows.max(1);
    let continuation_page_rows=continuation_page_rows.max(1);
    if line_count<=first_page_rows{return vec![(0,line_count)]}
    let remaining=line_count-first_page_rows;
    let continuation_pages=remaining.div_ceil(continuation_page_rows);
    let rows_per_page=remaining/continuation_pages;
    let larger_pages=remaining%continuation_pages;
    let mut chunks=vec![(0,first_page_rows)];
    let mut offset=first_page_rows;
    for page in 0..continuation_pages{
        let count=rows_per_page+usize::from(page<larger_pages);
        chunks.push((offset,count));
        offset+=count;
    }
    chunks
}

const TAX_PREFERRED_WIDTHS:[f32;7]=[4.2,42.4,6.9,9.5,12.2,11.6,13.2];
const TAX_MINIMUM_WIDTHS:[f32;7]=[3.0,28.0,5.2,7.0,10.0,10.0,11.0];

#[derive(Default)]
struct TaxTextMetrics {
    regular:Option<printpdf::ParsedFont>,
    bold:Option<printpdf::ParsedFont>,
    arabic:Option<printpdf::ParsedFont>,
    arabic_bold:Option<printpdf::ParsedFont>,
}

impl TaxTextMetrics {
    fn new(regular:&[u8],bold:&[u8],arabic:&[u8],arabic_bold:&[u8])->Self{
        Self { regular:printpdf::ParsedFont::from_bytes(regular,0,&mut Vec::new()),
            bold:printpdf::ParsedFont::from_bytes(bold,0,&mut Vec::new()),
            arabic:printpdf::ParsedFont::from_bytes(arabic,0,&mut Vec::new()),
            arabic_bold:printpdf::ParsedFont::from_bytes(arabic_bold,0,&mut Vec::new()) }
    }
    #[cfg(test)]
    fn fallback()->Self{Self {regular:printpdf::BuiltinFont::Helvetica.get_parsed_font(),bold:printpdf::BuiltinFont::HelveticaBold.get_parsed_font(),arabic:None,arabic_bold:None}}
    fn width(&self,value:&str,bold:bool,size:f32)->f32{
        value.chars().map(|ch|{
            let font=if matches!(ch as u32,0x0600..=0x06ff|0x0750..=0x077f|0x08a0..=0x08ff){if bold{&self.arabic_bold}else{&self.arabic}}else if bold{&self.bold}else{&self.regular};
            font.as_ref().and_then(|font|font.lookup_glyph_index(ch as u32)
                .and_then(|glyph|font.get_glyph_width_internal(glyph))
                .map(|advance|advance as f32/font.font_metrics.units_per_em as f32*size))
                .unwrap_or(size*if ch.is_whitespace(){0.3}else{0.6})
        }).sum()
    }
}

fn tax_content_width_pt(output:&OutputSpec)->f32{
    let (width,_)=output.page_dimensions_mm();let margins=output.layout_margins();
    printpdf::Pt::from(printpdf::Mm(width-margins.left-margins.right)).0
}

fn tax_column_widths(model:&PresentationModel,output:&OutputSpec,metrics:&TaxTextMetrics,subtotal:&str,tax:&str,gross_total:&str,net:&str)->[f32;7]{
    let content_width=tax_content_width_pt(output);
    let padding=printpdf::Pt::from(printpdf::Mm(3.0)).0+1.0;
    let quantity_label=tax_quantity_pdf_label(&model.quantity_label);
    let quantity_ar=tax_quantity_label_ar(&model.quantity_label);
    let net_label=format!("VAT ({})",model.currency);
    let headings=["#","Description",quantity_label.as_str(),model.price_label.as_str(),"Taxable Amount",net_label.as_str(),"Net Amount"];
    let arabic=["","الوصف",quantity_ar.as_str(),tax_price_label_ar(&model.price_label),"المبلغ الخاضع للضريبة","ضريبة القيمة المضافة","المبلغ الصافي"];
    let mut needed=[0.0f32;7];
    for column in 0..7{
        // The fixed amount translations are intentionally bilingual two-line
        // headings; quantity/price translations retain their full meanings.
        let ar_width=if column>=4{
            arabic[column].split_whitespace().map(|word|metrics.width(word,true,6.4)).fold(0.0,f32::max)
                .max(metrics.width(arabic[column],true,6.4)/2.0)
        }else{metrics.width(arabic[column],true,6.4)};
        needed[column]=metrics.width(headings[column],true,6.95).max(ar_width)+padding;
    }
    let mut include=|column:usize,value:&str,bold:bool,size:f32|{
        needed[column]=needed[column].max(metrics.width(&inline_text(value),bold,size)+padding);
    };
    include(0,&model.lines.len().max(1).to_string(),false,7.0);
    for line in &model.lines{
        include(1,&line.description,false,7.15);
        include(2,&compact_quantity(&line.quantity),false,7.0);
        include(3,&line.unit_price,false,7.0);
        include(4,&line.taxable_amount,false,7.0);
        include(5,&line.tax_amount,false,7.0);
        include(5,&format!("(VAT {}%)",compact_rate(&line.tax_rate)),false,5.75);
        include(6,&line.total,false,7.0);
    }
    include(4,&money_number(subtotal),false,7.0);
    include(5,&money_number(tax),false,7.0);
    include(6,&money_number(gross_total),false,7.0);
    include(6,&total_value(model,"Discount"),false,7.0);
    include(6,&format!("{} {}",model.currency,money_number(net)),true,7.1);
    for adjustment in &model.adjustments{
        include(6,&format!("{}{}",if adjustment.is_charge{""}else{"-"},money_number(&adjustment.amount)),false,7.0);
    }
    let desired=needed.map(|width|width/content_width*100.0);
    tax_allocate_column_widths(desired)
}

fn tax_allocate_column_widths(desired:[f32;7])->[f32;7]{
    let mut widths=TAX_PREFERRED_WIDTHS;
    // Fit headings and numeric values first. Donors include every column with
    // spare space, including a short description; none crosses its safe floor.
    for column in [0usize,2,3,4,5,6]{widths[column]=widths[column].max(desired[column]);}
    let spare=std::array::from_fn::<_,7,_>(|column|{
        let required=if column==1{TAX_MINIMUM_WIDTHS[column]}else{desired[column]};
        (widths[column]-required.max(TAX_MINIMUM_WIDTHS[column])).max(0.0)
    });
    let excess=(widths.iter().sum::<f32>()-100.0).max(0.0);
    let available=spare.iter().sum::<f32>();
    if excess>available+0.001{
        // The page cannot fit every value on one line. Preserve readable floors
        // and share the remaining space; wrapping handles the residual demand.
        widths=TAX_MINIMUM_WIDTHS;
        let requests=std::array::from_fn::<_,7,_>(|column|if column==1{0.0}else{(desired[column]-widths[column]).max(0.0)});
        let total=requests.iter().sum::<f32>();
        let remaining=100.0-widths.iter().sum::<f32>();
        for column in 0..7{widths[column]+=remaining*requests[column]/total;}
        return widths;
    }
    if excess>0.0{
        for column in 0..7{widths[column]-=spare[column]*excess/available;}
    }
    // Long descriptions can reclaim idle space in narrow-data columns too.
    let request=(desired[1]-widths[1]).max(0.0);
    if request>0.0{
        let donors=std::array::from_fn::<_,7,_>(|column|if column==1{0.0}else{(widths[column]-desired[column].max(TAX_MINIMUM_WIDTHS[column])).max(0.0)});
        let available=donors.iter().sum::<f32>();
        let extra=request.min(available);
        if available>0.0{for column in 0..7{widths[column]-=donors[column]*extra/available;}widths[1]+=extra;}
    }
    widths
}

fn tax_table_header(currency:&str,quantity_label:&str,price_label:&str,widths:&[f32;7],cell_widths:&[f32;7],metrics:&TaxTextMetrics)->String{
    let quantity_pdf_label=tax_quantity_pdf_label(quantity_label);
    let quantity_ar=tax_quantity_label_ar(quantity_label);
    let price_ar=tax_price_label_ar(price_label);
    format!("<tr><th style=\"width:{:.2}%\">#</th><th style=\"width:{:.2}%\">Description<br/><span class=\"ar-label\" dir=\"rtl\">{}</span></th><th style=\"width:{:.2}%\">{}<br/><span class=\"ar-label\" dir=\"rtl\">{}</span></th><th style=\"width:{:.2}%\">{}<br/><span class=\"ar-label\" dir=\"rtl\">{}</span></th><th style=\"width:{:.2}%\">Taxable&nbsp;Amount<br/><span class=\"ar-label\" dir=\"rtl\">{}</span></th><th style=\"width:{:.2}%\">VAT&nbsp;({})<br/><span class=\"ar-label\" dir=\"rtl\">{}</span></th><th style=\"width:{:.2}%\">Net&nbsp;Amount<br/><span class=\"ar-label\" dir=\"rtl\">{}</span></th></tr>",widths[0],widths[1],ar_html("الوصف"),widths[2],tax_cell_html(&quantity_pdf_label,cell_widths[2],metrics,6.95,true),ar_html(&quantity_ar).replace("&nbsp;", " "),widths[3],tax_cell_html(price_label,cell_widths[3],metrics,6.95,true),ar_html(price_ar),widths[4],ar_html("المبلغ الخاضع للضريبة").replace("&nbsp;", " "),widths[5],esc(currency),ar_html("ضريبة القيمة المضافة").replace("&nbsp;", " "),widths[6],ar_html("المبلغ الصافي"))
}

fn tax_row_class(row_number:usize)->&'static str { if row_number % 2 == 0 { "row-even" } else { "row-odd" } }

fn tax_line_rows(lines:&[LineView],offset:usize,widths:&[f32;7],metrics:&TaxTextMetrics)->String{lines.iter().enumerate().map(|(idx,line)|format!(
    "<tr class=\"line-row {}\"><td class=\"center index-cell\">{}</td><td><div class=\"line-cell\">{}{}</div></td><td class=\"right amount-cell\">{}</td><td class=\"right amount-cell\">{}</td><td class=\"right amount-cell\">{}</td><td class=\"right amount-cell\">{}<br/><span class=\"tax-detail\">{}</span></td><td class=\"right amount-cell\">{}</td></tr>",
    tax_row_class(offset+idx+1),offset+idx+1,tax_description_html(&line.description,widths[1],metrics),line_detail_html(line),tax_cell_html(&compact_quantity(&line.quantity),widths[2],metrics,7.0,false),tax_cell_html(&line.unit_price,widths[3],metrics,7.0,false),tax_cell_html(&line.taxable_amount,widths[4],metrics,7.0,false),tax_cell_html(&line.tax_amount,widths[5],metrics,7.0,false),tax_cell_html(&tax_rate_detail_plain(line),widths[5],metrics,5.75,false),tax_cell_html(&line.total,widths[6],metrics,7.0,false)
)).collect()}

fn tax_line_height(line:&LineView,widths:&[f32;7],metrics:&TaxTextMetrics)->f32 {
    let mut lines=wrap_table_text(&inline_text(&line.description),widths[1],metrics,7.15,false).len();
    if !line_detail_html(line).is_empty(){lines+=1;}
    for (column,value) in [(2,compact_quantity(&line.quantity)),(3,line.unit_price.clone()),(4,line.taxable_amount.clone()),(6,line.total.clone())] {
        lines=lines.max(wrap_table_text(&value,widths[column],metrics,7.0,false).len());
    }
    lines=lines.max(wrap_table_text(&line.tax_amount,widths[5],metrics,7.0,false).len()+usize::from(!tax_rate_detail_plain(line).is_empty()));
    // Native table cells add vertical padding and minimum-height space.
    // Reserve the observed physical row height to prevent implicit splits.
    (lines as f32*3.3+3.0).max(15.0)
}

/// Keep the seller header, metadata and QR on the same measured baseline.
fn document_header_height(model:&PresentationModel,output:&OutputSpec,metrics:&TaxTextMetrics)->f32 {
    let width=tax_content_width_pt(output)*0.66;
    let seller=&model.seller;
    let mut height=0.0;
    if !seller.name.is_empty(){height+=wrap_table_text(&seller.name,width,metrics,13.4,true).len() as f32*5.0+1.0;}
    if !seller.name_ar.is_empty(){height+=wrap_table_text(&seller.name_ar,width,metrics,11.4,true).len() as f32*4.5+1.0;}
    let address=[seller.address.as_str(),seller.city.as_str(),seller.postal_code.as_str(),seller.country.as_str()].into_iter().filter(|s|!s.trim().is_empty()).collect::<Vec<_>>().join(", ");
    for value in [if seller.vat.is_empty(){String::new()}else{format!("VAT No. {}",seller.vat)},address,seller.phone.clone(),seller.email.clone()] {
        if !value.is_empty(){height+=wrap_table_text(&value,width,metrics,8.4,false).len() as f32*4.0;}
    }
    (height+7.0+if model.mode.starts_with("zatca_phase2_") && !seller.cr.is_empty(){4.0}else{0.0}).max(35.75)
}

fn tax_description_html(value:&str,width:f32,metrics:&TaxTextMetrics)->String{
    let value=inline_text(value);
    let lines=wrap_table_text(&value,width,metrics,7.15,false);
    if lines.len()<=1{return format!("<span class=\"line-desc\">{}&nbsp;</span>",esc(&value))}
    lines.into_iter().map(|line|esc(&line)).collect::<Vec<_>>().join("<br/>")
}

fn tax_cell_html(value:&str,width:f32,metrics:&TaxTextMetrics,size:f32,bold:bool)->String{
    wrap_table_text(value,width,metrics,size,bold).into_iter().map(|line|esc(&line)).collect::<Vec<_>>().join("<br/>")
}

fn tax_rate_detail_plain(line:&LineView)->String{
    let rate=compact_rate(&line.tax_rate);
    if rate.is_empty(){String::new()}else{format!("(VAT {}%)",rate)}
}

fn wrap_table_text(value:&str,width:f32,metrics:&TaxTextMetrics,size:f32,bold:bool)->Vec<String>{
    let mut lines=Vec::new();
    let mut current=String::new();
    let mut current_width=0.0;
    let space_width=metrics.width(" ",bold,size);
    for word in value.split_whitespace(){
        let word_width=metrics.width(word,bold,size);
        if !current.is_empty()&&current_width+space_width+word_width>width{lines.push(std::mem::take(&mut current));current_width=0.0;}
        if !current.is_empty(){current.push(' ');current_width+=space_width;}
        for ch in word.chars(){
            let ch_width=metrics.width(&ch.to_string(),bold,size);
            if !current.is_empty()&&current_width+ch_width>width{lines.push(std::mem::take(&mut current));current_width=0.0;}
            current.push(ch);
            current_width+=ch_width;
        }
    }
    if !current.is_empty(){lines.push(current)}
    lines
}

fn total_value(model: &PresentationModel, label: &str) -> String {
    model.totals.iter().find(|(key, _)| key == label).map(|(_, value)| value.clone()).unwrap_or_default()
}

fn verification_attachment_notice_html(model: &PresentationModel) -> String {
    if model.public_attachment_count <= 0 || model.verification_url.is_empty() {
        return String::new();
    }
    let label = if model.public_attachment_count == 1 { "1 attachment".to_owned() } else { format!("{} attachments", model.public_attachment_count) };
    format!("Supporting attachments: <a href=\"{}\">View {}</a>", esc(&model.verification_url), esc(&label))
}


fn tax_footer_evidence_html(model: &PresentationModel) -> String {
    verification_attachment_notice_html(model)
}

fn money_in_words(value: rust_decimal::Decimal, currency: &str) -> String {
    let raw = value.round_dp(2).to_string();
    let negative = raw.starts_with('-');
    let unsigned = raw.trim_start_matches('-');
    let mut parts = unsigned.split('.');
    let whole = parts.next().and_then(|part| part.parse::<u64>().ok()).unwrap_or(0);
    let fraction_text = format!("{:0<2}", parts.next().unwrap_or("0"));
    let fraction = fraction_text.chars().take(2).collect::<String>().parse::<u64>().unwrap_or(0);
    let (single,plural,minor_single,minor_plural)=match currency.to_ascii_uppercase().as_str() {
        "SAR"=>("Saudi Riyal","Saudi Riyals","Halala","Halalas"),
        "USD"=>("US Dollar","US Dollars","Cent","Cents"),
        "AED"=>("UAE Dirham","UAE Dirhams","Fil","Fils"),
        _=>(currency.trim(),currency.trim(),"minor unit","minor units"),
    };
    let (major,minor)=(if whole==1{single}else{plural},if fraction==1{minor_single}else{minor_plural});
    format!("{}{} {} and {} {} only", if negative { "Minus " } else { "" }, number_in_words(whole), major, number_in_words(fraction), minor)
}

fn format_date(value:Option<NaiveDate>)->String{value.map(|date|date.format("%d-%b-%Y").to_string()).unwrap_or_default()}

fn line_detail_html(line:&LineView)->String{
    let rate=compact_rate(&line.tax_rate);
    if rate.is_empty(){String::new()}else{format!("<div class=\"muted small\">VAT {}% ({})</div>",esc(&rate),esc(&line.tax_amount))}
}

fn compact_rate(value:&str)->String{
    let raw=value.trim().trim_end_matches('%').trim();
    raw.parse::<rust_decimal::Decimal>().map(|number|number.normalize().to_string()).unwrap_or_else(|_|raw.to_owned())
}

fn compact_quantity(value:&str)->String{
    let raw=value.trim();
    raw.parse::<rust_decimal::Decimal>().map(|number|number.normalize().to_string()).unwrap_or_else(|_|raw.to_owned())
}

fn number_in_words(value: u64) -> String {
    const SMALL: [&str; 20] = ["Zero","One","Two","Three","Four","Five","Six","Seven","Eight","Nine","Ten","Eleven","Twelve","Thirteen","Fourteen","Fifteen","Sixteen","Seventeen","Eighteen","Nineteen"];
    const TENS: [&str; 10] = ["","","Twenty","Thirty","Forty","Fifty","Sixty","Seventy","Eighty","Ninety"];
    if value < 20 { return SMALL[value as usize].into(); }
    if value < 100 {
        let remainder = value % 10;
        return if remainder == 0 { TENS[(value / 10) as usize].into() } else { format!("{}-{}", TENS[(value / 10) as usize], SMALL[remainder as usize]) };
    }
    for (scale, label) in [(1_000_000_000_u64, "Billion"), (1_000_000, "Million"), (1_000, "Thousand"), (100, "Hundred")] {
        if value >= scale {
            let remainder = value % scale;
            let prefix = format!("{} {}", number_in_words(value / scale), label);
            return if remainder == 0 { prefix } else { format!("{} {}", prefix, number_in_words(remainder)) };
        }
    }
    String::new()
}

fn docx_cell(value: &str, bold: bool) -> TableCell {
    let mut run = Run::new().add_text(value).fonts(docx_fonts());
    if bold { run = run.bold(); }
    TableCell::new().add_paragraph(Paragraph::new().add_run(run.size(18)))
}

fn docx_fonts() -> RunFonts {
    RunFonts::new()
        .ascii("Noto Sans")
        .hi_ansi("Noto Sans")
        .east_asia("Noto Sans")
        .cs("Noto Naskh Arabic")
}

fn docx_arabic_fonts() -> RunFonts {
    RunFonts::new()
        .ascii("Noto Naskh Arabic")
        .hi_ansi("Noto Naskh Arabic")
        .east_asia("Noto Naskh Arabic")
        .cs("Noto Naskh Arabic")
}

fn party_multiline(party: &PartyView) -> String {
    let mut lines = vec![party.name.clone()];
    if !party.name_ar.is_empty() { lines.push(party.name_ar.clone()); }
    if !party.vat.is_empty() { lines.push(format!("VAT: {}", party.vat)); }
    if !party.cr.is_empty() { lines.push(format!("CR: {}", party.cr)); }
    let address = [party.address.as_str(),party.city.as_str(),party.postal_code.as_str(),party.country.as_str()].into_iter().filter(|v|!v.trim().is_empty()).collect::<Vec<_>>().join(", ");
    if !address.is_empty(){lines.push(address)}
    if !party.email.is_empty(){lines.push(party.email.clone())}
    if !party.phone.is_empty(){lines.push(party.phone.clone())}
    lines.into_iter().filter(|v|!v.trim().is_empty()).collect::<Vec<_>>().join("\n")
}

fn tax_seller_html(party:&PartyView,output:&OutputSpec,metrics:&TaxTextMetrics)->String{
    let width=tax_content_width_pt(output)*0.66;
    let mut lines=Vec::new();
    if !party.name.is_empty(){lines.push(format!("<strong class=\"seller-name\">{}</strong>",tax_cell_html(&party.name,width,metrics,13.4,true)))}
    if !party.name_ar.is_empty(){lines.push(format!("<div class=\"seller-ar\" dir=\"rtl\">{}</div>",wrap_table_text(&party.name_ar,width,metrics,11.4,true).iter().map(|line|ar_html(line)).collect::<Vec<_>>().join("<br/>")))}
    if !party.vat.is_empty(){lines.push(format!("<div class=\"seller-line\">VAT No. {}</div>",esc(&party.vat)))}
    let address=[party.address.as_str(),party.city.as_str(),party.postal_code.as_str(),party.country.as_str()].into_iter().filter(|v|!v.trim().is_empty()).collect::<Vec<_>>().join(", ");
    if !address.is_empty(){lines.push(format!("<div class=\"seller-line\">{}</div>",esc(&address)))}
    if !party.phone.is_empty(){lines.push(format!("<div class=\"seller-line\">{}</div>",esc(&party.phone)))}
    if !party.email.is_empty(){lines.push(format!("<div class=\"seller-line\">{}</div>",esc(&party.email)))}
    lines.join("")
}

fn tax_buyer_html(party:&PartyView)->String{
    let mut lines=Vec::new();
    if !party.name.is_empty(){lines.push(format!("<div class=\"buyer-line\">{}<span>&nbsp;</span></div>",esc(&inline_text(&party.name))))}
    if !party.name_ar.is_empty(){lines.push(format!("<div class=\"buyer-line\" dir=\"rtl\">{}</div>",ar_html(&party.name_ar)))}
    if !party.vat.is_empty(){lines.push(format!("<div class=\"buyer-line\">VAT No. {}<span>&nbsp;</span></div>",esc(&inline_text(&party.vat))))}
    lines.join("")
}

fn inline_text(value:&str)->String{value.split_whitespace().collect::<Vec<_>>().join(" ")}

fn tax_qr_payload(model:&PresentationModel)->Option<String>{
    if model.status == "draft_preview" { return None; }
    if !is_tax_document_family(&model.definition_code) { return None; }
    if is_zatca_tlv_base64(&model.zatca_qr_payload){return Some(model.zatca_qr_payload.trim().to_owned())}
    if model.mode.starts_with("zatca_phase2_"){return None;}
    let total=money_number(&total_value(model,"Total"));
    let tax=money_number(&total_value(model,"VAT / Tax"));
    phase1_qr_payload(&model.seller.name,&model.seller.vat,&model.issue_datetime,&total,&tax)
}

fn phase1_qr_payload(seller_name:&str,seller_vat:&str,issue_datetime:&str,total:&str,tax:&str)->Option<String>{
    let seller_name=seller_name.trim();
    let seller_vat=seller_vat.trim();
    let issue_datetime=issue_datetime.trim();
    if seller_name.is_empty()||seller_vat.is_empty()||issue_datetime.is_empty()||total.is_empty()||tax.is_empty(){return None}
    let mut tlv=Vec::new();
    for(tag,value)in[(1u8,seller_name),(2,seller_vat),(3,issue_datetime),(4,total),(5,tax)]{
        let bytes=value.as_bytes();
        if bytes.len()>u8::MAX as usize{return None}
        tlv.push(tag);
        tlv.push(bytes.len() as u8);
        tlv.extend_from_slice(bytes);
    }
    Some(STANDARD.encode(tlv))
}

fn is_zatca_tlv_base64(value:&str)->bool{
    let Ok(bytes)=STANDARD.decode(value.trim()) else{return false};
    let mut index=0usize;
    let mut required=[false;5];
    while index+2<=bytes.len(){
        let tag=bytes[index];
        let length=bytes[index+1] as usize;
        index+=2;
        if tag==0||tag>9||index+length>bytes.len(){return false}
        if (1..=5).contains(&tag){required[(tag-1) as usize]=true}
        index+=length;
    }
    index==bytes.len()&&required.into_iter().all(|present|present)
}

fn money_number(value:&str)->String{
    let trimmed=value.trim();
    let candidate=trimmed.split_whitespace().find(|part|part.chars().any(|c|c.is_ascii_digit())).unwrap_or(trimmed);
    candidate.trim_start_matches('+').trim_start_matches('-').replace(',',"")
}

fn ar_html(value:&str)->String{
    value.split(' ').map(esc).collect::<Vec<_>>().join("<span class=\"ar-space\">&nbsp;</span>")
}

fn tax_date_label(code:&str)->(&'static str,&'static str){match code{"credit_note"=>("Credit Note Date","تاريخ الإشعار الدائن"),"debit_note"=>("Debit Note Date","تاريخ الإشعار المدين"),_=>("Invoice Date","تاريخ الفاتورة")}}

fn adjustment_label_ar(label:&str)->&'static str{
    match label.trim().to_ascii_lowercase().as_str(){
        "shipping charge"|"shipping charges"|"shipping_charges"=>"رسوم الشحن",
        "retention"=>"الاستقطاع",
        "discount"=>"الخصم",
        "rounding"|"rounding adjustment"=>"تعديل التقريب",
        "advance payment"=>"دفعة مقدمة",
        "other charge"|"other charges"=>"رسوم أخرى",
        _=>"تعديل",
    }
}

fn tax_quantity_label(map:&Map<String,Value>)->String{
    let settings=map.get("table_settings").and_then(Value::as_object);
    let first_item_unit=map.get("items").and_then(Value::as_array).and_then(|items|items.first()).and_then(Value::as_object)
        .map(|item|text_any(item,&["unit_type","unitType","unit"])).unwrap_or_default();
    normalized_table_heading(&first_nonempty(&[
        settings.map(|value|text_any(value,&["quantity_label","quantityLabel"])).unwrap_or_default(),
        text_any(map,&["quantity_label","quantityLabel"]),
        settings.map(|value|text_any(value,&["unit_label","unit_type"])).unwrap_or_default(),
        text_any(map,&["unit_label","unit_type"]),
        first_item_unit,
        "Qty".into(),
    ]),"Qty")
}

fn tax_price_label(map:&Map<String,Value>)->String{
    let settings=map.get("table_settings").and_then(Value::as_object);
    let value=normalized_table_heading(&first_nonempty(&[
        settings.map(|value|text_any(value,&["price_label","priceLabel"])).unwrap_or_default(),
        text_any(map,&["price_label","priceLabel"]),
        "Rate".into(),
    ]),"Rate");
    match normalized_lookup_label(&value).as_str(){
        "price"=>"Price".into(),
        "unit price"|"unit_price"=>"Unit Price".into(),
        "rate"=>"Rate".into(),
        _=>value,
    }
}

fn normalized_table_heading(value:&str,default:&str)->String{
    let normalized=value.split_whitespace().collect::<Vec<_>>().join(" ");
    let normalized=normalized.chars().take(30).collect::<String>();
    if normalized.is_empty(){default.into()}else{normalized}
}

fn tax_quantity_pdf_label(label:&str)->String{
    match normalized_lookup_label(label).as_str(){
        "qty"|"quantity"=>"Qty".into(),"unit"|"units"=>"Unit".into(),"ea"|"each"=>"Each".into(),
        "piece"=>"Piece".into(),"set"=>"Set".into(),"pair"=>"Pair".into(),"pack"=>"Pack".into(),"box"=>"Box".into(),
        "carton"=>"Carton".into(),"bundle"=>"Bundle".into(),"roll"=>"Roll".into(),"lot"=>"Lot".into(),"job"=>"Job".into(),"service"=>"Service".into(),
        "hour"|"hours"=>"Hour".into(),"day"|"days"=>"Day".into(),"week"=>"Week".into(),"month"=>"Month".into(),"year"=>"Year".into(),"shift"=>"Shift".into(),"visit"=>"Visit".into(),"trip"=>"Trip".into(),
        "meter"|"metre"|"m"=>"m".into(),"centimeter"=>"cm".into(),"millimeter"=>"mm".into(),"kilometer"=>"km".into(),
        "square meter"|"m2"|"sqm"=>"m²".into(),"square foot"|"sq ft"|"sqft"=>"ft²".into(),"cubic meter"|"m3"|"cbm"=>"m³".into(),
        "foot"=>"Foot".into(),"inch"=>"Inch".into(),"yard"=>"Yard".into(),
        "kg"|"kilogram"=>"Kg".into(),"gram"=>"Gram".into(),"ton"=>"Ton".into(),"pound"=>"Pound".into(),
        "liter"|"litre"=>"Liter".into(),"milliliter"|"millilitre"=>"mL".into(),"gallon"=>"Gallon".into(),"barrel"=>"Barrel".into(),
        "bag"=>"Bag".into(),"sheet"=>"Sheet".into(),"panel"=>"Panel".into(),"tile"=>"Tile".into(),"block"=>"Block".into(),"brick"=>"Brick".into(),
        "drum"=>"Drum".into(),"can"=>"Can".into(),"bucket"=>"Bucket".into(),"cylinder"=>"Cylinder".into(),"pallet"=>"Pallet".into(),
        "load"=>"Load".into(),"delivery"=>"Delivery".into(),"shipment"=>"Shipment".into(),"container"=>"Container".into(),"vehicle"=>"Vehicle".into(),"kilometer trip"=>"km/trip".into(),
        _=>label.trim().into(),
    }
}

fn normalized_lookup_label(label:&str)->String{label.split_whitespace().collect::<Vec<_>>().join(" ").to_lowercase()}

fn tax_quantity_label_ar(label:&str)->String{
    match normalized_lookup_label(label).as_str(){
        "qty"|"quantity"=>"الكمية","unit"|"units"|"ea"|"each"=>"الوحدة",
        "piece"=>"قطعة","set"=>"طقم","pair"=>"زوج","pack"=>"عبوة","box"=>"صندوق",
        "carton"=>"كرتون","bundle"=>"حزمة","roll"=>"لفة","lot"=>"دفعة","job"=>"عمل","service"=>"خدمة",
        "hour"|"hours"=>"ساعة","day"|"days"=>"يوم","week"=>"أسبوع","month"=>"شهر",
        "year"=>"سنة","shift"=>"وردية","visit"=>"زيارة","trip"=>"رحلة",
        "meter"|"metre"|"m"=>"متر","centimeter"=>"سنتيمتر","millimeter"=>"مليمتر","kilometer"=>"كيلومتر",
        "square meter"|"m2"|"sqm"=>"متر مربع","square foot"|"sq ft"|"sqft"=>"قدم مربع",
        "cubic meter"|"m3"|"cbm"=>"متر مكعب","foot"=>"قدم","inch"=>"بوصة","yard"=>"ياردة",
        "kg"|"kilogram"=>"كجم","gram"=>"غرام","ton"=>"طن","pound"=>"رطل",
        "liter"|"litre"=>"لتر","milliliter"|"millilitre"=>"مليلتر","gallon"=>"جالون","barrel"=>"برميل",
        "bag"=>"كيس","sheet"=>"لوح","panel"=>"لوحة","tile"=>"بلاطة","block"=>"بلوك","brick"=>"طوبة",
        "drum"=>"برميل معدني","can"=>"علبة","bucket"=>"دلو","cylinder"=>"أسطوانة","pallet"=>"منصة نقالة",
        "load"=>"حمولة","delivery"=>"توصيل","shipment"=>"شحنة","container"=>"حاوية","vehicle"=>"مركبة",
        "kilometer trip"=>"رحلة بالكيلومتر","worker"=>"عامل","workers"=>"عمال","room"=>"غرفة","rooms"=>"غرف",
        "project"=>"مشروع","projects"=>"مشاريع","batch"=>"دفعة","batches"=>"دفعات","site"=>"موقع","sites"=>"مواقع",
        _=>"وحدة قياس مخصصة",
    }.into()
}

fn tax_price_label_ar(label:&str)->&'static str{
    match normalized_lookup_label(label).as_str(){
        "unit price"|"unit_price"=>"سعر الوحدة",
        "price"=>"السعر",
        "rate"=>"سعر الوحدة",
        "fee"=>"الأتعاب",
        _=>"السعر",
    }
}

fn phase1_party(party: &Value) -> PartyView {
    let text = |key: &str| party[key].as_str().unwrap_or("");
    party_view(
        text("name"), text("name_ar"), text("vat_number"), text("registration_number"),
        text("address"), text("city"), text("postal_code"), text("country"), text("email"),
        text("phone"), None,
    )
}

fn party_view(name:&str,name_ar:&str,vat:&str,cr:&str,address:&str,city:&str,postal_code:&str,country:&str,email:&str,phone:&str,embedded:Option<&Map<String,Value>>)->PartyView{
    let embedded=embedded.cloned().unwrap_or_default();
    PartyView{
        name: first_nonempty(&[text(&embedded,"name"),text(&embedded,"legal_name"),name.into()]),
        name_ar:first_nonempty(&[text(&embedded,"legal_name_ar"),text(&embedded,"name_ar"),text(&embedded,"arabic_name"),name_ar.into()]),
        vat:first_nonempty(&[text(&embedded,"vat_number"),text(&embedded,"vat"),vat.into()]),
        cr:first_nonempty(&[text(&embedded,"commercial_registration_number"),text(&embedded,"cr_number"),cr.into()]),
        address:first_nonempty(&[text(&embedded,"address"),text(&embedded,"street"),address.into()]),
        city:first_nonempty(&[text(&embedded,"city"),city.into()]),
        postal_code:first_nonempty(&[text(&embedded,"postal_code"),text(&embedded,"zip"),postal_code.into()]),
        country:first_nonempty(&[text(&embedded,"country"),text(&embedded,"country_code"),country.into()]),
        email:first_nonempty(&[text(&embedded,"email"),email.into()]),phone:first_nonempty(&[text(&embedded,"phone"),text(&embedded,"mobile"),phone.into()]),
    }
}

fn extract_lines(map:&Map<String,Value>)->Vec<LineView>{
    let items=["items","lines","line_items","products","services"].into_iter().find_map(|key|map.get(key).and_then(Value::as_array)).cloned().unwrap_or_default();
    items.into_iter().filter_map(|value|{
        let obj=value.as_object()?.clone();
        let description=first_nonempty(&[text_any(&obj,&["description","name","item_name","service","title"]),"Item".into()]);
        let details=first_nonempty(&[text_any(&obj,&["details","note","notes","sku","item_code"])]);
        let quantity=value_string_any(&obj,&["quantity","qty"],"1");
        let unit_price=value_string_any(&obj,&["unit_price","rate","price"],"0.00");
        let discount=value_string_any(&obj,&["discount_amount","discount","line_discount"],"0.00");
        let tax_rate=value_string_any(&obj,&["vat_rate","tax_rate"],"");
        let tax_amount=value_string_any(&obj,&["tax_amount","vat_amount"],"0.00");
        let taxable_amount=value_string_any(&obj,&["taxable_amount","line_total","net_amount","amount"],"0.00");
        let total=value_string_any(&obj,&["net_amount","total_amount","gross_amount","amount","line_total"],"0.00");
        Some(LineView{description,details,quantity,unit_price,discount,tax_rate,tax_amount,taxable_amount,total})
    }).collect()
}

fn extract_adjustments(map:&Map<String,Value>,currency:&str)->Vec<AdjustmentView>{
    let mut out=map.get("adjustments").and_then(Value::as_array).into_iter().flatten().filter_map(|value|{
        let obj=value.as_object()?;
        let signed=decimal_value_any(obj,&["signed_amount"]);
        let raw=decimal_value_any(obj,&["amount","value"]).or_else(||signed.map(|value|if value<rust_decimal::Decimal::ZERO{-value}else{value}))?;
        if raw==rust_decimal::Decimal::ZERO{return None}
        let is_charge=obj.get("is_charge").and_then(Value::as_bool).unwrap_or_else(||signed.is_none_or(|value|value>=rust_decimal::Decimal::ZERO));
        let kind=text_any(obj,&["type","kind"]);
        let label=first_nonempty(&[text_any(obj,&["label","name","description"]),if kind.is_empty(){"Adjustment".into()}else{labelize(&kind)}]);
        Some(AdjustmentView{label,amount:money(if raw<rust_decimal::Decimal::ZERO{-raw}else{raw},currency),is_charge})
    }).collect::<Vec<_>>();
    if out.is_empty(){
        if let Some(value)=decimal_value_any(map,&["adjustment_total"]).filter(|value|*value!=rust_decimal::Decimal::ZERO){
            out.push(AdjustmentView{label:"Adjustment".into(),amount:money(if value<rust_decimal::Decimal::ZERO{-value}else{value},currency),is_charge:value>rust_decimal::Decimal::ZERO});
        }
    }
    out
}

fn decimal_value_any(map:&Map<String,Value>,keys:&[&str])->Option<rust_decimal::Decimal>{
    keys.iter().find_map(|key|map.get(*key).and_then(value_scalar_text).and_then(|value|value.parse::<rust_decimal::Decimal>().ok()))
}

fn extract_terms(map:&Map<String,Value>)->Vec<String>{
    extract_rich_text_values(map,&["terms","terms_and_conditions","payment_terms","delivery_terms"])
}

fn extract_notes(map:&Map<String,Value>)->Vec<String>{
    extract_rich_text_values(map,&["notes","note","remarks","description"])
}

fn extract_rich_text_values(map:&Map<String,Value>,keys:&[&str])->Vec<String>{
    let mut values=Vec::new();
    for key in keys{
        match map.get(*key){
            Some(Value::String(value)) if !value.trim().is_empty()=>push_unique_text(&mut values,rich_text_plain(value)),
            Some(Value::Array(items))=>for item in items{if let Some(value)=item.as_str().filter(|value|!value.trim().is_empty()){push_unique_text(&mut values,rich_text_plain(value))}},
            _=>{}
        }
    }
    values
}

fn push_unique_text(values:&mut Vec<String>,value:String){
    if !value.trim().is_empty()&&!values.iter().any(|existing|existing==&value){values.push(value)}
}

fn rich_text_plain(value:&str)->String{
    let mut out=String::new();
    let mut chars=value.chars().peekable();
    while let Some(ch)=chars.next(){
        if ch!='<'{out.push(ch);continue}
        let mut tag=String::new();
        let mut closed=false;
        for next in chars.by_ref(){if next=='>'{closed=true;break}tag.push(next)}
        if !closed{out.push('<');out.push_str(&tag);break}
        let trimmed=tag.trim();
        let closing=trimmed.starts_with('/');
        let name=trimmed.trim_start_matches('/').split_whitespace().next().unwrap_or("").trim_end_matches('/').to_ascii_lowercase();
        let known=matches!(name.as_str(),"a"|"b"|"blockquote"|"br"|"code"|"div"|"em"|"h1"|"h2"|"h3"|"i"|"li"|"ol"|"p"|"pre"|"span"|"strong"|"u"|"ul");
        if !known{out.push('<');out.push_str(&tag);out.push('>');continue}
        let block=matches!(name.as_str(),"p"|"div"|"h1"|"h2"|"h3"|"blockquote"|"pre");
        // contenteditable commonly serializes an Enter as `first line<div>second line</div>`
        // (and similarly for P). A break only on the closing tag would concatenate the
        // first two visual lines. Establish the block boundary on entry as well.
        if !closing&&block&&!out.is_empty()&&!out.ends_with('\n')&&!out.ends_with("• "){out.push('\n')}
        if name=="br"||(closing&&(block||name=="li")){
            if !out.ends_with('\n'){out.push('\n')}
        }else if !closing&&name=="li"{
            if !out.is_empty()&&!out.ends_with('\n'){out.push('\n')}
            out.push_str("• ")
        }
    }
    let decoded=decode_basic_html_entities(&out).replace("\r\n","\n").replace('\r',"\n");
    let mut lines=decoded.split('\n').map(|line|line.split_whitespace().collect::<Vec<_>>().join(" ")).collect::<Vec<_>>();
    while lines.first().is_some_and(|line|line.is_empty()){lines.remove(0);}
    while lines.last().is_some_and(|line|line.is_empty()){lines.pop();}
    let mut normalized=Vec::new();
    for line in lines{
        if line.is_empty()&&normalized.last().is_some_and(|previous:&String|previous.is_empty()){continue}
        normalized.push(line)
    }
    normalized.join("\n")
}

fn decode_basic_html_entities(value:&str)->String{
    value.replace("&nbsp;"," ").replace("&#160;"," ").replace("&quot;","\"").replace("&#039;","'").replace("&#39;","'").replace("&#x27;","'").replace("&lt;","<").replace("&gt;",">").replace("&amp;","&")
}

fn note_html(value:&str)->String{
    let has_explicit_breaks=value.contains('\n');
    let mut html=value.split('\n').map(escape_with_arabic_gaps).collect::<Vec<_>>().join("<br/>");
    if !has_explicit_breaks{for marker in ["BANK NAME","ACCOUNT NUMBER","IBAN NUMBER","A/C NO","IBAN NO"]{html=html.replace(marker,&format!("<br/>{marker}"));}}
    while html.starts_with("<br/>"){html=html.trim_start_matches("<br/>").to_owned();}
    html
}

fn escape_with_arabic_gaps(value:&str)->String{
    let chars=value.chars().collect::<Vec<_>>();
    let mut html=String::new();
    for (index,ch) in chars.iter().enumerate(){
        if *ch==' '&&index>0&&index+1<chars.len()&&is_arabic_char(chars[index-1])&&is_arabic_char(chars[index+1]){
            html.push_str("<span class=\"ar-space\">&nbsp;</span>");
        }else{
            html.push_str(&esc(&ch.to_string()));
        }
    }
    html
}

fn is_arabic_char(value:char)->bool{matches!(value as u32,0x0600..=0x06ff|0x0750..=0x077f|0x08a0..=0x08ff|0xfb50..=0xfdff|0xfe70..=0xfeff)}

fn extract_extra_fields(map:&Map<String,Value>,definition_code:&str)->Vec<(String,String)>{
    let excluded=["items","lines","line_items","products","services","seller","buyer","issuer","customer","recipient","client","provider","notes","note","terms","terms_and_conditions","payment_terms","delivery_terms","remarks","metadata","ui_state","table_settings"];
    let preferred=["quotation_number","purchase_order_number","proforma_number","agreement_number","delivery_note_number","receipt_number","payment_voucher_number","reference_invoice_number","reference_document_number","payment_method","payment_reference","reference","valid_until","requested_delivery","deposit_percent","delivery_date","service_period_start","service_period_end","project","subject"];
    let mut out=Vec::new();
    for key in preferred{
        if let Some(value)=map.get(key).and_then(value_scalar_text).filter(|v|!v.trim().is_empty()){out.push((labelize(key),value));}
    }
    if matches!(definition_code,"service_agreement"|"universal_document"){
        for (key,value) in map{
            if excluded.contains(&key.as_str())||preferred.contains(&key.as_str())||out.len()>=18{continue}
            if let Some(value)=value_scalar_text(value).filter(|v|!v.trim().is_empty()&&v.len()<=500){out.push((labelize(key),strip_markup(&value)));}
        }
    }
    if matches!(definition_code,"credit_note"|"debit_note") {
        if let Some(value)=map.get("original_invoice").and_then(value_scalar_text).filter(|v|!v.trim().is_empty()) {out.push(("Reference Invoice Number".into(),value));}
    }
    out
}

fn document_profile(code:&str,_fallback:&str)->DocumentProfile{
    match code{
        "vat_invoice"=>DocumentProfile{title:"VAT Invoice",title_ar:"فاتورة ضريبية",subtitle:"Tax invoice for the supplied goods or services.",subtitle_ar:"فاتورة ضريبية عن السلع أو الخدمات الموردة",seller_label:"Seller",seller_label_ar:"البائع",buyer_label:"Customer",buyer_label_ar:"العميل",lines_label:"Invoice Items",lines_label_ar:"بنود الفاتورة",notice:"This document reflects the authoritative persisted invoice totals and tax evidence.",signature_left:"Prepared By",signature_left_ar:"أعد بواسطة",signature_right:"Customer Acceptance",signature_right_ar:"قبول العميل"},
        "credit_note"=>DocumentProfile{title:"Credit Note",title_ar:"إشعار دائن",subtitle:"Credit adjustment linked to the referenced invoice.",subtitle_ar:"إشعار دائن مرتبط بالفاتورة المرجعية",seller_label:"Seller",seller_label_ar:"البائع",buyer_label:"Customer",buyer_label_ar:"العميل",lines_label:"Credit Items",lines_label_ar:"بنود الإشعار الدائن",notice:"This credit note adjusts the referenced invoice and does not create a separate sale.",signature_left:"Prepared By",signature_left_ar:"أعد بواسطة",signature_right:"Acknowledged By",signature_right_ar:"تم الاستلام بواسطة"},
        "debit_note"=>DocumentProfile{title:"Debit Note",title_ar:"إشعار مدين",subtitle:"Debit adjustment linked to the referenced invoice.",subtitle_ar:"إشعار مدين مرتبط بالفاتورة المرجعية",seller_label:"Seller",seller_label_ar:"البائع",buyer_label:"Customer",buyer_label_ar:"العميل",lines_label:"Debit Items",lines_label_ar:"بنود الإشعار المدين",notice:"This debit note adjusts the referenced invoice and must be read with its billing reference.",signature_left:"Prepared By",signature_left_ar:"أعد بواسطة",signature_right:"Acknowledged By",signature_right_ar:"تم الاستلام بواسطة"},
        "quotation"=>DocumentProfile{title:"QUOTATION",title_ar:"عرض سعر",subtitle:"Commercial quotation prepared for customer review and acceptance.",subtitle_ar:"عرض تجاري مقدم للمراجعة والقبول",seller_label:"Supplier",seller_label_ar:"المورد",buyer_label:"Customer",buyer_label_ar:"العميل",lines_label:"Quoted Items",lines_label_ar:"بنود عرض السعر",notice:"This quotation is not a tax invoice and becomes binding only according to the stated acceptance terms.",signature_left:"Prepared By",signature_left_ar:"أعد بواسطة",signature_right:"Customer Acceptance",signature_right_ar:"قبول العميل"},
        "purchase_order"=>DocumentProfile{title:"PURCHASE ORDER",title_ar:"أمر شراء",subtitle:"Official purchase order issued by the buyer to the supplier.",subtitle_ar:"أمر شراء رسمي صادر من المشتري إلى المورد",seller_label:"Buyer",seller_label_ar:"المشتري",buyer_label:"Supplier",buyer_label_ar:"المورد",lines_label:"Purchase Items",lines_label_ar:"بنود أمر الشراء",notice:"This purchase order becomes binding only after supplier acceptance and the buyer's approval workflow.",signature_left:"Authorized By",signature_left_ar:"اعتمد بواسطة",signature_right:"Supplier Acceptance",signature_right_ar:"قبول المورد"},
        "proforma_invoice"=>DocumentProfile{title:"PROFORMA INVOICE",title_ar:"فاتورة مبدئية",subtitle:"Commercial proforma issued before the final tax invoice.",subtitle_ar:"فاتورة مبدئية تجارية تصدر قبل الفاتورة الضريبية النهائية",seller_label:"Seller",seller_label_ar:"البائع",buyer_label:"Customer",buyer_label_ar:"العميل",lines_label:"Proforma Items",lines_label_ar:"بنود الفاتورة المبدئية",notice:"This is a proforma invoice and is not a tax invoice.",signature_left:"Prepared By",signature_left_ar:"أعد بواسطة",signature_right:"Customer Confirmation",signature_right_ar:"تأكيد العميل"},
        "service_agreement"=>DocumentProfile{title:"SERVICE AGREEMENT",title_ar:"اتفاقية خدمات",subtitle:"Service agreement defining the commercial scope and acceptance terms.",subtitle_ar:"اتفاقية خدمات تحدد نطاق العمل والشروط التجارية",seller_label:"Service Provider",seller_label_ar:"مقدم الخدمة",buyer_label:"Client",buyer_label_ar:"العميل",lines_label:"Services / Scope",lines_label_ar:"الخدمات / نطاق العمل",notice:"The agreement terms and referenced scope form part of this document.",signature_left:"Service Provider",signature_left_ar:"مقدم الخدمة",signature_right:"Client Acceptance",signature_right_ar:"قبول العميل"},
        "delivery_note"=>DocumentProfile{title:"DELIVERY NOTE",title_ar:"إشعار تسليم",subtitle:"Proof of delivered goods or services. This document is not an invoice.",subtitle_ar:"إثبات تسليم البضائع أو الخدمات وليس فاتورة",seller_label:"Supplier",seller_label_ar:"المورد",buyer_label:"Recipient",buyer_label_ar:"المستلم",lines_label:"Delivered Items",lines_label_ar:"البنود المسلمة",notice:"This delivery note records delivery only and does not replace an invoice.",signature_left:"Dispatched By",signature_left_ar:"سلم بواسطة",signature_right:"Received By",signature_right_ar:"استلم بواسطة"},
        "receipt_voucher"=>DocumentProfile{title:"RECEIPT VOUCHER",title_ar:"سند قبض",subtitle:"Formal record of funds received and allocated to the listed references.",subtitle_ar:"مستند رسمي لإثبات المبالغ المستلمة وتخصيصها",seller_label:"Received By",seller_label_ar:"استلم بواسطة",buyer_label:"Received From",buyer_label_ar:"استلم من",lines_label:"Receipt Allocations",lines_label_ar:"تخصيصات القبض",notice:"This receipt voucher confirms receipt of funds and does not replace an invoice.",signature_left:"Received By",signature_left_ar:"استلم بواسطة",signature_right:"Approved By",signature_right_ar:"اعتمد بواسطة"},
        "payment_voucher"=>DocumentProfile{title:"PAYMENT VOUCHER",title_ar:"سند صرف",subtitle:"Formal record of funds paid and applied to the listed references.",subtitle_ar:"مستند رسمي لإثبات المبالغ المدفوعة وتخصيصها",seller_label:"Paid By",seller_label_ar:"دفع بواسطة",buyer_label:"Paid To",buyer_label_ar:"دفع إلى",lines_label:"Payment Allocations",lines_label_ar:"تخصيصات الصرف",notice:"This payment voucher records disbursement and does not replace an invoice or contractual acceptance.",signature_left:"Prepared By",signature_left_ar:"أعد بواسطة",signature_right:"Approved By",signature_right_ar:"اعتمد بواسطة"},
        "universal_document"=>DocumentProfile{title:"DOCUMENT",title_ar:"مستند",subtitle:"Business document generated from the authoritative stored record.",subtitle_ar:"مستند أعمال مولد من السجل المعتمد",seller_label:"Issuer",seller_label_ar:"المصدر",buyer_label:"Recipient",buyer_label_ar:"المستلم",lines_label:"Details",lines_label_ar:"التفاصيل",notice:"",signature_left:"Prepared By",signature_left_ar:"أعد بواسطة",signature_right:"Acknowledged By",signature_right_ar:"تم الاستلام بواسطة"},
        _=>DocumentProfile{title:"DOCUMENT",title_ar:"",subtitle:"Business document generated from the authoritative stored record.",subtitle_ar:"",seller_label:"Issuer",seller_label_ar:"المصدر",buyer_label:"Recipient",buyer_label_ar:"المستلم",lines_label:"Items",lines_label_ar:"البنود",notice:"",signature_left:"Prepared By",signature_left_ar:"أعد بواسطة",signature_right:"Acknowledged By",signature_right_ar:"تم الاستلام بواسطة"},
    }
}

fn qr_png(value:&str)->Result<Vec<u8>,RenderError>{let code=QrCode::new(value.as_bytes()).map_err(|error|RenderError::Render(format!("QR generation failed: {error}")))?;let image=code.render::<Luma<u8>>().min_dimensions(240,240).dark_color(Luma([0])).light_color(Luma([255])).build();let mut cursor=Cursor::new(Vec::new());DynamicImage::ImageLuma8(image).write_to(&mut cursor,ImageFormat::Png).map_err(|error|RenderError::Render(format!("QR PNG encoding failed: {error}")))?;Ok(cursor.into_inner())}
fn format_line_description(line:&LineView)->String{if line.details.is_empty(){line.description.clone()}else{format!("{}\n{}",line.description,line.details)}}
fn object_any<'a>(map:&'a Map<String,Value>,keys:&[&str])->Option<&'a Map<String,Value>>{keys.iter().find_map(|key|map.get(*key).and_then(Value::as_object))}
fn text(map:&Map<String,Value>,key:&str)->String{map.get(key).and_then(value_scalar_text).unwrap_or_default()}
fn text_any(map:&Map<String,Value>,keys:&[&str])->String{keys.iter().find_map(|key|map.get(*key).and_then(value_scalar_text).filter(|v|!v.trim().is_empty())).unwrap_or_default()}
fn value_string_any(map:&Map<String,Value>,keys:&[&str],default:&str)->String{keys.iter().find_map(|key|map.get(*key).and_then(value_scalar_text).filter(|v|!v.trim().is_empty())).unwrap_or_else(||default.into())}
fn value_scalar_text(value:&Value)->Option<String>{match value{Value::String(v)=>Some(v.trim().to_owned()),Value::Number(v)=>Some(v.to_string()),Value::Bool(v)=>Some(if *v{"Yes"}else{"No"}.into()),_=>None}}
fn first_nonempty(values:&[String])->String{values.iter().find(|v|!v.trim().is_empty()).map(|v|v.trim().to_owned()).unwrap_or_default()}
fn labelize(key:&str)->String{key.split('_').filter(|v|!v.is_empty()).map(|part|{let mut c=part.chars();match c.next(){Some(first)=>format!("{}{}",first.to_ascii_uppercase(),c.as_str()),None=>String::new()}}).collect::<Vec<_>>().join(" ")}
fn strip_markup(value:&str)->String{rich_text_plain(value).split_whitespace().collect::<Vec<_>>().join(" ")}
fn money(value:rust_decimal::Decimal,currency:&str)->String{format!("{} {:.2}",currency.trim().to_ascii_uppercase(),value.round_dp(2))}
fn esc(value:&str)->String{value.replace('&',"&amp;").replace('<',"&lt;").replace('>',"&gt;").replace('"',"&quot;").replace('\'',"&#39;")}
fn sha256_hex(bytes:&[u8])->String{format!("{:x}",Sha256::digest(bytes))}
fn env_paths(key:&str,defaults:&[&str])->Vec<PathBuf>{let mut out=Vec::new();if let Ok(value)=std::env::var(key){for item in value.split(':').map(str::trim).filter(|v|!v.is_empty()){out.push(PathBuf::from(item))}}out.extend(defaults.iter().map(PathBuf::from));out}
async fn first_existing(candidates:&[PathBuf])->Option<PathBuf>{for path in candidates{if fs::metadata(path).await.is_ok(){return Some(path.clone())}}None}
async fn read_first(candidates:&[PathBuf])->Result<Vec<u8>,RenderError>{let path=first_existing(candidates).await.ok_or_else(||RenderError::Config("required Unicode font was not found".into()))?;Ok(fs::read(path).await?)}

#[cfg(test)]
fn fixture_footer_model() -> PresentationModel {
    PresentationModel {
        definition_code: "vat_invoice".into(), title: "VAT Invoice".into(), title_ar: String::new(), subtitle: String::new(), subtitle_ar: String::new(),
        seller_label: "Seller".into(), seller_label_ar: String::new(), buyer_label: "Buyer".into(), buyer_label_ar: String::new(), lines_label: "Items".into(), lines_label_ar: String::new(),
        notice: String::new(), signature_left: String::new(), signature_left_ar: String::new(), signature_right: String::new(), signature_right_ar: String::new(),
        number: "INV-1".into(), status: "draft".into(), mode: "general".into(), issue_date: String::new(), issue_datetime: String::new(), due_date: String::new(), currency: "SAR".into(), quantity_label: "Qty".into(), price_label: "Rate".into(),
        seller: PartyView::default(), buyer: PartyView::default(), lines: Vec::new(), adjustments: Vec::new(), totals: Vec::new(), terms: Vec::new(), notes: Vec::new(), amount_in_words: String::new(), extra_fields: Vec::new(),
        verification_code: "DG-TEST".into(), verification_url: "https://notes.example/verify/DG-TEST".into(), verification_footer: "full".into(), public_attachment_count: 0,
        zatca_qr_payload: String::new(), zatca_status: String::new(), invoice_profile: String::new(), official_xml_hash: String::new(), letterhead: false, template_label: String::new(), payload: Value::Null, builder_fields: Value::Null, include_acceptance: true,
    }
}

#[cfg(test)]
fn fixture_invoice_113_source() -> RenderSource {
    RenderSource {
        definition_code: "vat_invoice".into(), definition_name: "VAT Invoice".into(),
        document_number: "113".into(), status: "draft".into(), document_mode: "general".into(), currency: "SAR".into(),
        issue_date: NaiveDate::from_ymd_opt(2026,10,11), due_date: NaiveDate::from_ymd_opt(2026,10,29),
        created_at: "2026-10-11T15:35:00Z".parse().unwrap(),
        business_name: "BEAUTY GENERAL CONTRACTING EST".into(), business_legal_name: "BEAUTY GENERAL CONTRACTING EST".into(),
        business_vat_number: "300526831400003".into(),
        business_metadata: json!({"legal_name_ar":"مؤسسة بيوتي للمقاولات العامة","country":"Saudi Arabia"}),
        // Contact columns supplied by the matching active-business Party query.
        seller_address: Some("Tabuk street between street 15 and 16".into()), seller_city: Some("Al Khobar".into()),
        seller_postal_code: Some("34624".into()), seller_country: Some("Saudi Arabia".into()),
        seller_email: Some("user70x@gmail.com".into()), seller_phone: Some("05777878777".into()),
        buyer_name: Some("ADVANCED PIPING SOLUTION (DAMMAM)".into()), buyer_vat: Some("300114295600003".into()),
        subtotal_amount: "11200".parse().unwrap(), tax_amount: "1680".parse().unwrap(), total_amount: "11760".parse().unwrap(),
        input_payload: json!({"items":[{"description":"Wooden Plunks(400*28=11200)","quantity":400,"unit_price":"28.00","vat_rate":15,"taxable_amount":"11200.00","tax_amount":"1680.00","net_amount":"12880.00"}],
            "adjustments":[{"type":"retention","label":"Retention","amount":"1120.00","signed_amount":"-1120.00","is_charge":false}],
            "notes":"NCB BANK\nA/C NO - 04649510000105\nIBAN NO - SA4910000004649510000105"}),
        verification_code: "DG-A282-E4A0-843D-4188".into(), zatca_status: Some("phase1_ready".into()), invoice_profile: Some("standard".into()),
        ..Default::default()
    }
}

#[cfg(test)]
mod tests{
    use super::*;
    #[test] fn profiles_cover_core_documents(){for code in ["vat_invoice","credit_note","debit_note","quotation","purchase_order","receipt_voucher","payment_voucher","service_agreement","delivery_note","universal_document"]{assert!(!document_profile(code,"Document").title.is_empty())}}
    #[test] fn family_party_roles_are_not_generic(){
        let purchase=document_profile("purchase_order","Document");
        assert_eq!(purchase.seller_label,"Buyer");
        assert_eq!(purchase.buyer_label,"Supplier");
        let receipt=document_profile("receipt_voucher","Document");
        assert_eq!(receipt.seller_label,"Received By");
        assert_eq!(receipt.buyer_label,"Received From");
        let delivery=document_profile("delivery_note","Document");
        assert_eq!(delivery.signature_right,"Received By");
    }
    #[test] fn html_escapes_untrusted_values(){assert_eq!(esc("<x & y>"),"&lt;x &amp; y&gt;")}
    #[test] fn tax_footer_contains_only_recipient_attachments(){let mut model=fixture_footer_model();model.public_attachment_count=2;model.zatca_status="phase1_ready".into();model.official_xml_hash="internal-hash".into();for mode in ["full","minimal"]{model.verification_footer=mode.into();let html=tax_footer_evidence_html(&model);assert!(html.contains("https://notes.example/verify/DG-TEST"));assert!(html.contains("View 2 attachments"));for hidden in ["Verification:","Verify document","ZATCA:","Profile:","SHA-256","Powered by"]{assert!(!html.contains(hidden));}}}
    #[test] fn tax_footer_without_accessible_attachments_is_completely_empty(){let mut model=fixture_footer_model();for mode in ["full","minimal"]{model.verification_footer=mode.into();assert!(tax_footer_evidence_html(&model).is_empty());}model.public_attachment_count=1;model.verification_url.clear();assert!(tax_footer_evidence_html(&model).is_empty());}
    #[test] fn active_business_seller_keeps_matching_party_contacts(){let source=fixture_invoice_113_source();let model=build_model(&source,"https://docs.example",&OutputSpec::standard());assert_eq!(model.seller.name,source.business_legal_name);assert_eq!(model.seller.address,"Tabuk street between street 15 and 16");assert_eq!(model.seller.city,"Al Khobar");assert_eq!(model.seller.postal_code,"34624");assert_eq!(model.seller.phone,"05777878777");assert_eq!(model.seller.email,"user70x@gmail.com");}
    #[test] fn explicit_seller_does_not_inherit_other_business_contacts(){let mut source=fixture_invoice_113_source();source.seller_name=Some("Explicit seller".into());source.seller_address=Some("Selected seller address".into());source.seller_email=None;source.business_metadata=json!({"registered_address":"Unrelated business address","email":"other@example.com"});let model=build_model(&source,"https://docs.example",&OutputSpec::standard());assert_eq!(model.seller.address,"Selected seller address");assert!(model.seller.email.is_empty());}
    #[test] fn active_business_profile_contacts_take_precedence_over_party_fallback(){let mut source=fixture_invoice_113_source();source.business_metadata=json!({"registered_address":"Business profile address","business_email":"business@example.com"});let model=build_model(&source,"https://docs.example",&OutputSpec::standard());assert_eq!(model.seller.address,"Business profile address");assert_eq!(model.seller.email,"business@example.com");}
    #[test] fn empty_due_date_is_not_printed(){let mut model=fixture_footer_model();model.issue_date="11-Oct-2026".into();let html=tax_metadata_html(&model);assert!(!html.contains(">Due Date<"));assert!(html.contains("class=\"colon\""));assert!(html.contains("11-Oct-2026"));}
    #[test] fn qr_png_is_real_png(){let value=qr_png("https://example.com/verify/DG-TEST").unwrap();assert_eq!(&value[..8],b"\x89PNG\r\n\x1a\n")}
    #[test] fn tax_documents_share_the_specialized_layout(){for code in ["vat_invoice","credit_note","debit_note"]{assert!(is_tax_document_family(code))}assert!(!is_tax_document_family("quotation"))}
    #[test] fn multi_currency_amount_words_are_business_labels(){
        assert_eq!(money_in_words(rust_decimal::Decimal::new(101,2),"AED"),"One UAE Dirham and One Fil only");
        assert_eq!(money_in_words(rust_decimal::Decimal::new(1999,3),"USD"),"Two US Dollars and Zero Cents only");
    }
    #[test] fn long_financial_descriptions_repeat_headers_without_duplicating_money(){
        let mut model=build_model(&fixture_invoice_113_source(),"https://docs.example",&OutputSpec::standard());
        model.lines[0].description=(0..1800).map(|index|format!("WORD{index:04}")).collect::<Vec<_>>().join(" ");
        let html=tax_item_tables(&model,&OutputSpec::standard(),&TaxTextMetrics::fallback(),"11200","1680","12880","","12880");
        assert!(html.contains("<pagebreak/>"));
        for index in 0..1800{assert_eq!(html.matches(&format!("WORD{index:04}")).count(),1);}
        assert_eq!(html.matches("28.00").count(),1);
    }
    #[test] fn seller_height_expands_for_long_contact_information(){
        let output=OutputSpec::standard();let metrics=TaxTextMetrics::fallback();let mut model=build_model(&fixture_invoice_113_source(),"https://docs.example",&output);
        let baseline=document_header_height(&model,&output,&metrics);model.seller.address="Office and warehouse entrance industrial area and service road ".repeat(8);
        assert!(document_header_height(&model,&output,&metrics)>baseline);
    }
    #[test] fn sar_totals_have_reference_style_words(){assert_eq!(money_in_words(rust_decimal::Decimal::new(5750,2),"SAR"),"Fifty-Seven Saudi Riyals and Fifty Halalas only")}
    #[test]
    #[ignore = "manual visual PDF fixture"]
    fn render_tax_invoice_fixture(){
        let output=std::env::var("DOCGEN_RENDER_FIXTURE_OUT").expect("DOCGEN_RENDER_FIXTURE_OUT");
        let regular=std::fs::read(std::env::var("RUST_RENDERER_FONT_REGULAR").expect("RUST_RENDERER_FONT_REGULAR")).unwrap();
        let bold=std::fs::read(std::env::var("RUST_RENDERER_FONT_BOLD").expect("RUST_RENDERER_FONT_BOLD")).unwrap();
        let arabic=std::fs::read(std::env::var("RUST_RENDERER_FONT_ARABIC").expect("RUST_RENDERER_FONT_ARABIC")).unwrap();
        let arabic_bold=std::fs::read(std::env::var("RUST_RENDERER_FONT_ARABIC_BOLD").expect("RUST_RENDERER_FONT_ARABIC_BOLD")).unwrap();
        let model=PresentationModel{
            definition_code:"vat_invoice".into(),title:"VAT Invoice".into(),title_ar:"فاتورة ضريبية".into(),subtitle:"Tax invoice for the supplied goods or services.".into(),subtitle_ar:String::new(),
            seller_label:"Seller".into(),seller_label_ar:"البائع".into(),buyer_label:"Customer".into(),buyer_label_ar:"العميل".into(),lines_label:"Invoice Items".into(),lines_label_ar:"بنود الفاتورة".into(),
            notice:String::new(),signature_left:String::new(),signature_left_ar:String::new(),signature_right:String::new(),signature_right_ar:String::new(),number:"11".into(),status:"draft".into(),mode:"general".into(),issue_date:"15-Sep-2026".into(),issue_datetime:"2026-09-15T10:00:00Z".into(),due_date:"17-Sep-2026".into(),currency:"SAR".into(),quantity_label:"Qty".into(),price_label:"Rate".into(),
            seller:PartyView{name:"Future Giant Gen. Cont. Est".into(),name_ar:"مؤسسة عملاق المستقبل للمقاولات العامة".into(),vat:"300526831400003".into(),cr:"2051234567".into(),address:"Ath Thuqbah".into(),city:"Al Khobar".into(),postal_code:"3195".into(),country:"Saudi Arabia".into(),email:"faridbinsami@gmail.com".into(),phone:"0560392364".into()},
            buyer:PartyView{name:"SENNAT CONTRACTING CO.".into(),name_ar:String::new(),vat:"311055729500003".into(),cr:String::new(),address:String::new(),city:String::new(),postal_code:String::new(),country:"Saudi Arabia".into(),email:String::new(),phone:String::new()},
            lines:vec![
                LineView{description:"Interlock paving in the parking area".into(),details:String::new(),quantity:"1.00".into(),unit_price:"4400.00".into(),discount:"0.00".into(),tax_rate:"15.00".into(),tax_amount:"660.00".into(),taxable_amount:"4400.00".into(),total:"5060.00".into()},
            ],
            adjustments:vec![AdjustmentView{label:"Retention".into(),amount:"SAR 440.00".into(),is_charge:false}],totals:vec![("Subtotal".into(),"SAR 4400.00".into()),("VAT / Tax".into(),"SAR 660.00".into()),("Gross Total".into(),"SAR 5060.00".into()),("Total".into(),"SAR 4620.00".into())],terms:vec!["Payment is due within 30 days.".into()],notes:vec!["BENEFICIARY: Future Giant Gen. Cont. Est BANK NAME: SNB ACCOUNT NUMBER: 01400023312606 IBAN NUMBER: SA9610000001400023312606".into()],amount_in_words:"Four Thousand Six Hundred Twenty Saudi Riyals and Zero Halalas only".into(),extra_fields:Vec::new(),verification_code:"DG-FIXTURE".into(),verification_url:"https://notes.example/verify/DG-FIXTURE".into(),verification_footer:"full".into(),public_attachment_count:1,zatca_qr_payload:"ARtGdXR1cmUgR2lhbnQgR2VuLiBDb250LiBFc3QCDzMwMDUyNjgzMTQwMDAwMwMUMjAyNi0wOS0xNVQxMDowMDowMFoEBzQ2MjAuMDAFBjY2MC4wMA==".into(),zatca_status:"ready".into(),invoice_profile:"standard".into(),official_xml_hash:String::new(),letterhead:false,template_label:String::new(),payload:Value::Null,builder_fields:Value::Null,include_acceptance:true,
        };
        let mut model = if std::env::var("DOCGEN_RENDER_FIXTURE_113").as_deref()==Ok("1") {
            let mut source=fixture_invoice_113_source();source.public_attachment_count=1;
            build_model(&source,"https://docs.example",&OutputSpec::standard())
        } else { model };
        if let Ok(label)=std::env::var("DOCGEN_RENDER_FIXTURE_QUANTITY_LABEL") { model.quantity_label=label; }
        if let Ok(label)=std::env::var("DOCGEN_RENDER_FIXTURE_PRICE_LABEL") { model.price_label=label; }
        if let Ok(value)=std::env::var("DOCGEN_RENDER_FIXTURE_QUANTITY") { model.lines[0].quantity=value; }
        if let Ok(value)=std::env::var("DOCGEN_RENDER_FIXTURE_DESCRIPTION") { model.lines[0].description=value; }
        if let Ok(address)=std::env::var("DOCGEN_RENDER_FIXTURE_SELLER_ADDRESS") { model.seller.address=address; }
        if std::env::var("DOCGEN_RENDER_FIXTURE_LONG").as_deref()==Ok("1"){let seed=model.lines.clone();model.lines=(0..36).map(|index|{let mut line=seed[index%seed.len()].clone();line.description=format!("{} - line {}",line.description,index+1);line}).collect();}
        if std::env::var("DOCGEN_RENDER_FIXTURE_HUGE").as_deref()==Ok("1"){model.lines[0].unit_price="200000.00".into();model.lines[0].taxable_amount="50000000.00".into();model.lines[0].tax_amount="7500000.00".into();model.lines[0].total="57500000.00".into();model.totals=vec![("Subtotal".into(),"SAR 50001375.00".into()),("VAT / Tax".into(),"SAR 7500206.25".into()),("Gross Total".into(),"SAR 57501581.25".into()),("Total".into(),"SAR 57501481.25".into())];}
        if std::env::var("DOCGEN_RENDER_FIXTURE_ALL_NUMBERS_WIDE").as_deref()==Ok("1"){
            let value="123456789012345678901234567.89".to_owned();
            let line=&mut model.lines[0];line.quantity=value.clone();line.unit_price=value.clone();line.taxable_amount=value.clone();line.tax_amount=value.clone();line.total=value;
        }
        model.buyer.name = "ADVANCED PIPING SOLUTION (DAMMAM)".into();
        if std::env::var("DOCGEN_RENDER_FIXTURE_NO_ATTACHMENTS").as_deref()==Ok("1") { model.public_attachment_count=0; }
        if std::env::var("DOCGEN_RENDER_FIXTURE_NO_DUE").as_deref()==Ok("1") { model.due_date.clear(); }
        if let Ok(kind)=std::env::var("DOCGEN_RENDER_FIXTURE_KIND") {
            let profile=document_profile(&kind,&kind);model.definition_code=kind;model.title=profile.title.into();model.title_ar=profile.title_ar.into();
            model.number="CN-113".into();model.extra_fields.push(("Reference Invoice Number".into(),"113".into()));
        }
        let mut output_spec=OutputSpec::standard();
        if std::env::var("DOCGEN_RENDER_FIXTURE_LETTERHEAD").as_deref()==Ok("1") {
            output_spec.paper_layout="letterhead".into();output_spec.first_margins.top=35.0;output_spec.continuation_margins.top=20.0;model.letterhead=true;
        }
        if std::env::var("DOCGEN_RENDER_FIXTURE_BLANK_LETTERHEAD").as_deref()==Ok("1") {
            output_spec.use_blank_letterhead();model.letterhead=true;
        }
        let stationery=std::env::var("DOCGEN_RENDER_FIXTURE_STATIONERY").ok().map(|path| {
            output_spec.paper_layout="letterhead".into();output_spec.letterhead_selection="explicit".into();
            output_spec.first_margins.top=45.0;output_spec.continuation_margins.top=20.0;model.letterhead=true;
            let spec=letterhead::LetterheadAssetSpec{profile_id:Uuid::nil(),version_id:Uuid::nil(),render_file:path.clone(),source_mime_type:if path.ends_with(".pdf"){"application/pdf"}else{"image/png"}.into(),checksum:String::new(),page_mode:"single".into(),page_count:1,first_page_index:1,continuation_page_index:None,calibration_revision:1};
            output_spec.letterhead=Some(spec.clone());
            LoadedLetterhead{spec,bytes:std::fs::read(path).unwrap()}
        });
        let pdf=render_pdf(&model,regular,bold,arabic,arabic_bold,&output_spec,stationery.as_ref()).unwrap();
        let document=lopdf::Document::load_mem(&pdf).unwrap();
        if model.lines.len()==1 {
            assert_eq!(document.get_pages().len(),1,"A short invoice must not create a footer-only continuation page");
        } else {
            assert!(document.get_pages().len()>1,"Long invoices must retain continuation pages");
        }
        std::fs::write(output,pdf).unwrap();
    }
    #[test] fn tax_adjustments_preserve_retention_semantics(){let payload=json!({"adjustments":[{"type":"retention","label":"Retention","amount":"412.50","signed_amount":"-412.50","is_charge":false}]});let values=extract_adjustments(payload.as_object().unwrap(),"SAR");assert_eq!(values.len(),1);assert_eq!(values[0].label,"Retention");assert_eq!(values[0].amount,"SAR 412.50");assert!(!values[0].is_charge)}
    #[test] fn tax_adjustment_labels_always_have_arabic_meanings(){assert_eq!(adjustment_label_ar("Shipping Charges"),"رسوم الشحن");assert_eq!(adjustment_label_ar("Retention"),"الاستقطاع");assert_eq!(adjustment_label_ar("Custom adjustment"),"تعديل")}
    #[test] fn bank_note_fields_render_on_separate_lines(){let html=note_html("BENEFICIARY: A BANK NAME: B ACCOUNT NUMBER: C IBAN NUMBER: D");assert_eq!(html.matches("<br/>").count(),3)}
    #[test] fn explicit_bank_note_breaks_are_not_duplicated(){let html=note_html("NCB BANK\nA/C NO - 04649510000105\nIBAN NO - SA4910000004649510000105");assert_eq!(html.matches("<br/>").count(),2)}
    #[test] fn rich_text_paragraphs_and_breaks_survive_pdf_normalization(){let text=rich_text_plain("<p>First line<br>Second line</p><p>Third &amp; final</p>");assert_eq!(text,"First line\nSecond line\nThird & final");assert_eq!(note_html(&text),"First line<br/>Second line<br/>Third &amp; final")}
    #[test] fn contenteditable_div_lines_survive_pdf_normalization(){let text=rich_text_plain("First line<div>Second line</div><div>Third line</div>");assert_eq!(text,"First line\nSecond line\nThird line");assert_eq!(note_html(&text),"First line<br/>Second line<br/>Third line")}
    #[test] fn contenteditable_bank_lines_survive_pdf_normalization(){let text=rich_text_plain("NCB BANK<div>A/C NO - 04649510000105</div><div>IBAN NO - SA4910000004649510000105</div>");assert_eq!(text,"NCB BANK\nA/C NO - 04649510000105\nIBAN NO - SA4910000004649510000105");assert_eq!(note_html(&text).matches("<br/>").count(),2)}
    #[test] fn rich_text_plain_does_not_drop_literal_angle_brackets(){assert_eq!(rich_text_plain("Value < 100"),"Value < 100");assert_eq!(note_html(&rich_text_plain("<script>alert(1)</script>")),"&lt;script&gt;alert(1)&lt;/script&gt;")}
    #[test] fn tax_terms_and_notes_remain_separate(){let payload=json!({"terms":"<p>Term one</p><p>Term two</p>","notes":"<p>Note one<br>Note two</p>"});let map=payload.as_object().unwrap();assert_eq!(extract_terms(map),vec!["Term one\nTerm two".to_owned()]);assert_eq!(extract_notes(map),vec!["Note one\nNote two".to_owned()])}
    #[test] fn arabic_word_spaces_use_the_non_arabic_font(){let html=ar_html("فاتورة ضريبية");assert_eq!(html,"فاتورة<span class=\"ar-space\">&nbsp;</span>ضريبية");assert!(!html.contains('!'))}
    #[test] fn mixed_notes_protect_only_arabic_word_spaces(){let html=escape_with_arabic_gaps("BANK مؤسسة عملاق & CO");assert_eq!(html,"BANK مؤسسة<span class=\"ar-space\">&nbsp;</span>عملاق &amp; CO")}
    #[test] fn invoice_dates_match_reference_format(){assert_eq!(format_date(NaiveDate::from_ymd_opt(2026,6,2)),"02-Jun-2026")}
    #[test] fn line_details_match_python_vat_annotation(){let line=LineView{description:"Item".into(),details:String::new(),quantity:"1".into(),unit_price:"1".into(),discount:"0".into(),tax_rate:"15.00".into(),tax_amount:"0.15".into(),taxable_amount:"1".into(),total:"1.15".into()};assert!(line_detail_html(&line).contains("VAT 15% (0.15)"));assert_eq!(tax_rate_detail_plain(&line),"(VAT 15%)")}
    #[test] fn selected_quantity_heading_takes_precedence_over_unit_type(){let payload=json!({"table_settings":{"quantity_label":"Square Meter","unit_type":"EA"}});assert_eq!(tax_quantity_label(payload.as_object().unwrap()),"Square Meter")}
    #[test] fn quantity_headings_use_compact_units_and_preserve_arabic_meanings(){assert_eq!(tax_quantity_pdf_label("Square Meter"),"m²");assert_eq!(tax_quantity_pdf_label("Cubic Meter"),"m³");assert_eq!(tax_quantity_pdf_label("Square Foot"),"ft²");assert_eq!(tax_quantity_pdf_label("Kilometer Trip"),"km/trip");assert_eq!(tax_quantity_label_ar("Square Meter"),"متر مربع");assert_eq!(tax_quantity_label_ar("Kilometer Trip"),"رحلة بالكيلومتر")}
    #[test] fn compact_quantity_table_keeps_arabic_meaning_and_numeric_widths(){
        let model=build_model(&fixture_invoice_113_source(),"https://docs.example",&OutputSpec::standard());
        let metrics=TaxTextMetrics::fallback();let output=OutputSpec::standard();
        let square_header=tax_table_header("SAR","Square Meter","Rate",&TAX_PREFERRED_WIDTHS,&[100.0;7],&metrics);
        assert!(square_header.contains("m²<br/>"));
        assert!(square_header.contains(&ar_html("متر مربع").replace("&nbsp;", " ")));
        let normal=tax_column_widths(&model,&output,&metrics,"11200.00","1680.00","12880.00","11760.00");
        let mut transport=model;transport.quantity_label="Kilometer Trip".into();
        let wide=tax_column_widths(&transport,&output,&metrics,"11200.00","1680.00","12880.00","11760.00");
        assert!(wide[2]>normal[2]);
        for column in 0..7{assert!(wide[column]>=TAX_MINIMUM_WIDTHS[column]);}
        assert!((wide.iter().sum::<f32>()-100.0).abs()<0.01);
        let trip_header=tax_table_header("SAR","Kilometer Trip","Rate",&wide,&[100.0;7],&metrics);
        assert!(trip_header.contains("km/trip<br/>"));
        assert!(trip_header.contains(&ar_html("رحلة بالكيلومتر").replace("&nbsp;", " ")));
    }
    #[test] fn custom_quantity_heading_is_preserved_with_safe_arabic_fallback(){let payload=json!({"table_settings":{"quantity_label":"Concrete Pour Cycle"}});let label=tax_quantity_label(payload.as_object().unwrap());assert_eq!(label,"Concrete Pour Cycle");assert_eq!(tax_quantity_pdf_label(&label),"Concrete Pour Cycle");assert_eq!(tax_quantity_label_ar(&label),"وحدة قياس مخصصة")}
    #[test] fn invoice_item_row_shading_starts_white_and_alternates(){assert_eq!(tax_row_class(1),"row-odd");assert_eq!(tax_row_class(2),"row-even");assert_eq!(tax_row_class(3),"row-odd")}
    #[test] fn invoice_item_amount_cells_keep_native_right_alignment(){let line=LineView{description:"Item".into(),details:String::new(),quantity:"1".into(),unit_price:"1".into(),discount:"0".into(),tax_rate:"15".into(),tax_amount:"0.15".into(),taxable_amount:"1".into(),total:"1.15".into()};let html=tax_line_rows(&[line],0,&[100.0;7],&TaxTextMetrics::fallback());assert_eq!(html.matches("class=\"right amount-cell\"").count(),5);assert!(!html.contains("number-cell"));assert!(!html.contains("cell-spacer"))}
    #[test] fn invoice_table_pages_are_balanced_without_splitting_rows(){assert_eq!(tax_page_chunks(0),vec![(0,0)]);assert_eq!(tax_page_chunks(11),vec![(0,11)]);assert_eq!(tax_page_chunks(12),vec![(0,11),(11,1)]);assert_eq!(tax_page_chunks(36),vec![(0,11),(11,13),(24,12)]);assert!(tax_page_chunks(100).iter().skip(1).all(|(_,count)|*count<=14))}
    #[test] fn whole_number_quantities_do_not_show_redundant_decimal_points(){assert_eq!(compact_quantity("2500000.00"),"2500000");assert_eq!(compact_quantity("125.00"),"125");assert_eq!(compact_quantity("12.50"),"12.5")}
    #[test] fn wide_data_reclaims_idle_space_from_multiple_columns(){
        let widths=tax_allocate_column_widths([3.0,20.0,18.0,7.0,10.0,10.0,11.0]);
        assert!(widths[2]>=18.0);assert!(widths[1]<TAX_PREFERRED_WIDTHS[1]);assert!(widths[3]<TAX_PREFERRED_WIDTHS[3]);
        for column in 0..7{assert!(widths[column]>=TAX_MINIMUM_WIDTHS[column]);}
        assert!((widths.iter().sum::<f32>()-100.0).abs()<0.01);
    }
    #[test] fn long_descriptions_can_borrow_spare_numeric_column_width(){
        let widths=tax_allocate_column_widths([3.0,70.0,5.2,7.0,10.0,10.0,11.0]);
        assert!(widths[1]>TAX_PREFERRED_WIDTHS[1]);
        for column in [0usize,2,3,4,5,6]{assert!(widths[column]>=TAX_MINIMUM_WIDTHS[column]);}
        assert!((widths.iter().sum::<f32>()-100.0).abs()<0.01);
    }
    #[test] fn competing_width_demands_preserve_page_bounds_and_readable_floors(){
        let widths=tax_allocate_column_widths([6.0,80.0,30.0,25.0,28.0,24.0,35.0]);
        assert!(widths.iter().all(|width|width.is_finite()));
        for column in 0..7{assert!(widths[column]>=TAX_MINIMUM_WIDTHS[column]);}
        assert!((widths.iter().sum::<f32>()-100.0).abs()<0.01);
    }
    #[test] fn actual_data_and_summary_values_participate_in_width_allocation(){
        let metrics=TaxTextMetrics::fallback();let output=OutputSpec::standard();
        let mut model=build_model(&fixture_invoice_113_source(),"https://docs.example",&output);
        let normal=tax_column_widths(&model,&output,&metrics,"11200.00","1680.00","12880.00","11760.00");
        model.lines[0].quantity="1234567890123.5".into();
        model.adjustments[0].amount="SAR 12345678901234567890.00".into();
        let wide=tax_column_widths(&model,&output,&metrics,"11200.00","1680.00","12880.00","11760.00");
        let padding=printpdf::Pt::from(printpdf::Mm(3.0)).0+1.0;
        assert!(wide[2]>normal[2]);assert!(wide[6]>normal[6]);
        assert!(wide[2]*tax_content_width_pt(&output)/100.0>=metrics.width("1234567890123.5",false,7.0)+padding-0.01);
        assert!(wide[6]*tax_content_width_pt(&output)/100.0>=metrics.width("-12345678901234567890.00",false,7.0)+padding-0.01);
    }
    #[test] fn output_geometry_changes_the_relative_space_needed_by_data(){
        let metrics=TaxTextMetrics::fallback();let portrait=OutputSpec::standard();
        let mut landscape=portrait.clone();landscape.orientation="landscape".into();
        let mut model=build_model(&fixture_invoice_113_source(),"https://docs.example",&portrait);
        model.quantity_label="Concrete Pour Cycle".into();
        let narrow=tax_column_widths(&model,&portrait,&metrics,"11200.00","1680.00","12880.00","11760.00");
        let wide=tax_column_widths(&model,&landscape,&metrics,"11200.00","1680.00","12880.00","11760.00");
        assert!(wide[2]<narrow[2]);
    }
    #[test] fn price_dropdown_is_reflected_in_pdf_header(){let payload=json!({"table_settings":{"price_label":"Price"}});assert_eq!(tax_price_label(payload.as_object().unwrap()),"Price");let unit_price=json!({"table_settings":{"price_label":"Unit price"}});assert_eq!(tax_price_label(unit_price.as_object().unwrap()),"Unit Price");assert_eq!(tax_price_label_ar("Unit Price"),"سعر الوحدة")}
    #[test] fn buyer_display_collapses_embedded_whitespace(){let party=PartyView{name:"SENNAT\nCONTRACTING CO.".into(),name_ar:String::new(),vat:"3110 5572 9500 003".into(),cr:String::new(),address:String::new(),city:String::new(),postal_code:String::new(),country:String::new(),email:String::new(),phone:String::new()};let html=tax_buyer_html(&party);assert!(html.contains("SENNAT CONTRACTING CO."));assert!(html.contains("3110 5572 9500 003"))}
    #[test] fn zatca_qr_requires_the_five_phase1_tlv_fields(){let mut tlv=Vec::new();for(tag,value)in[(1u8,"Seller"),(2,"300000000000003"),(3,"2026-08-12T10:00:00Z"),(4,"115.00"),(5,"15.00")]{tlv.push(tag);tlv.push(value.len() as u8);tlv.extend_from_slice(value.as_bytes())}let encoded=STANDARD.encode(tlv);assert!(is_zatca_tlv_base64(&encoded));assert!(!is_zatca_tlv_base64("https://example.com/verify/INV-1"))}
    #[test] fn short_item_descriptions_stay_on_one_line(){assert_eq!(tax_description_html("Porcelain in\nBasement",100.0,&TaxTextMetrics::fallback()),"<span class=\"line-desc\">Porcelain in Basement&nbsp;</span>")}
    #[test] fn descriptions_wrap_by_measured_column_width_not_character_count(){
        let metrics=TaxTextMetrics::fallback();let description="A longer item description with additional information for the customer";
        let narrow=tax_description_html(description,80.0,&metrics);
        let wide=tax_description_html(description,220.0,&metrics);
        assert!(narrow.matches("<br/>").count()>wide.matches("<br/>").count());
        assert!(metrics.width("WWWWWWWW",false,7.15)>metrics.width("iiiiiiii",false,7.15));
    }
    #[test] fn unbroken_identifiers_and_extreme_numbers_wrap_inside_the_cell(){
        let metrics=TaxTextMetrics::fallback();
        for text in ["ABCDEFGHIJKLMN012345678901234567890123456789","123456789012345678901234567890.00"]{
            let lines=wrap_table_text(text,35.0,&metrics,7.0,false);
            assert_eq!(lines.concat(),text);assert!(lines.len()>1);
            assert!(lines.iter().all(|line|metrics.width(line,false,7.0)<=35.01));
        }
    }
    #[test] fn missing_stored_zatca_qr_gets_phase1_tlv_fallback(){let payload=phase1_qr_payload("Seller","300000000000003","2026-08-12T10:00:00Z","115.00","15.00").expect("fallback QR");assert!(is_zatca_tlv_base64(&payload))}
}
