use std::{collections::BTreeMap, ffi::OsStr, io::Cursor, path::{Component, Path}};

use image::{DynamicImage, ImageBuffer, ImageFormat, Rgba, imageops::FilterType};
use lopdf::{Document as LoDocument, LoadOptions, Object, ObjectId, Stream, content::{Content, Operation}, dictionary};
use printpdf::{Base64OrRaw, GeneratePdfOptions, PdfDocument, PdfSaveOptions};
use rust_decimal::Decimal;
use serde_json::Value;
use sha2::{Digest, Sha256};
use sqlx::{FromRow, PgPool};
use tokio::fs;
use uuid::Uuid;

use crate::RenderError;

const MAX_LETTERHEAD_ASSET_BYTES: u64 = 20 * 1024 * 1024;
const MAX_PDF_DECOMPRESSED_STREAM_BYTES: usize = 32 * 1024 * 1024;
const MAX_CONTENT_PDF_PAGE_BYTES: usize = 64 * 1024 * 1024;
const MIN_CONTENT_WIDTH_MM: f32 = 80.0;
const MIN_CONTENT_HEIGHT_MM: f32 = 90.0;

#[derive(Debug, Clone, Copy)]
pub(crate) struct PageMargins {
    pub top: f32,
    pub right: f32,
    pub bottom: f32,
    pub left: f32,
}

impl PageMargins {
    fn standard() -> Self {
        Self { top: 13.0, right: 10.5, bottom: 12.0, left: 10.5 }
    }

    fn fallback_first() -> Self {
        Self { top: 35.0, right: 12.0, bottom: 20.0, left: 12.0 }
    }

    fn fallback_continuation() -> Self {
        Self { top: 20.0, right: 12.0, bottom: 20.0, left: 12.0 }
    }
}

#[derive(Debug, Clone)]
pub(crate) struct LetterheadAssetSpec {
    pub profile_id: Uuid,
    pub version_id: Uuid,
    pub render_file: String,
    pub source_mime_type: String,
    pub checksum: String,
    pub page_mode: String,
    pub page_count: u16,
    pub first_page_index: u16,
    pub continuation_page_index: Option<u16>,
    pub calibration_revision: i64,
}

#[derive(Debug, Clone)]
pub(crate) struct OutputSpec {
    pub paper_layout: String,
    pub verification_footer: String,
    pub paper_size: String,
    pub orientation: String,
    pub letterhead_selection: String,
    pub first_margins: PageMargins,
    pub continuation_margins: PageMargins,
    pub letterhead: Option<LetterheadAssetSpec>,
    pub source: String,
    pub legacy_letterhead_fallback: bool,
}

impl OutputSpec {
    pub(crate) fn standard() -> Self {
        Self {
            paper_layout: "standard".into(),
            verification_footer: "full".into(),
            paper_size: "a4".into(),
            orientation: "portrait".into(),
            letterhead_selection: "auto".into(),
            first_margins: PageMargins::standard(),
            continuation_margins: PageMargins::standard(),
            letterhead: None,
            source: "default".into(),
            legacy_letterhead_fallback: false,
        }
    }

    pub(crate) fn is_letterhead(&self) -> bool {
        self.paper_layout == "letterhead"
    }

    /// Preprinted stationery needs empty header space, without resolving or
    /// compositing any uploaded business letterhead.
    pub(crate) fn use_blank_letterhead(&mut self) {
        self.paper_layout = "letterhead".into();
        self.letterhead_selection = "blank".into();
        self.first_margins = PageMargins { top: 45.0, ..PageMargins::fallback_first() };
        self.continuation_margins = PageMargins::fallback_continuation();
        self.letterhead = None;
        self.legacy_letterhead_fallback = false;
    }

    pub(crate) fn page_dimensions_mm(&self) -> (f32, f32) {
        let (width, height) = match self.paper_size.as_str() {
            "letter" => (215.9, 279.4),
            "legal" => (215.9, 355.6),
            _ => (210.0, 297.0),
        };
        if self.orientation == "landscape" { (height, width) } else { (width, height) }
    }

    /// HTML-to-PDF currently accepts one page-margin envelope for the flowing
    /// document. Keep continuation top-space efficient while taking the largest
    /// side/bottom safe areas from both calibrated page classes. The first-page
    /// top difference is inserted explicitly at the first content block.
    pub(crate) fn layout_margins(&self) -> PageMargins {
        if !self.is_letterhead() {
            return PageMargins::standard();
        }
        PageMargins {
            top: self.continuation_margins.top,
            right: self.first_margins.right.max(self.continuation_margins.right),
            // Product credit and attachment links belong above the stationery
            // safe area. Reserve their band from flowing content as well.
            bottom: self.first_margins.bottom.max(self.continuation_margins.bottom) + 9.0,
            left: self.first_margins.left.max(self.continuation_margins.left),
        }
    }

    pub(crate) fn first_page_extra_top_mm(&self) -> f32 {
        if !self.is_letterhead() { return 0.0; }
        (self.first_margins.top - self.layout_margins().top).max(0.0)
    }

    pub(crate) fn footer_baseline_mm(&self) -> f32 {
        if self.is_letterhead() {
            self.first_margins.bottom.max(self.continuation_margins.bottom) + 3.0
        } else {
            6.0
        }
    }

    pub(crate) fn css_page_rule(&self) -> String {
        let (width, height) = self.page_dimensions_mm();
        let margins = self.layout_margins();
        format!(
            "@page {{ size:{width:.2}mm {height:.2}mm; margin:{top:.2}mm {right:.2}mm {bottom:.2}mm {left:.2}mm; }}",
            top = margins.top,
            right = margins.right,
            bottom = margins.bottom,
            left = margins.left,
        )
    }

    pub(crate) fn first_usable_height_mm(&self) -> f32 {
        // Match the actual HTML page envelope. Side/bottom margins use the
        // safest value across both page classes and the first-page-only top
        // reservation is inserted before the first content block.
        let (_, height) = self.page_dimensions_mm();
        let layout = self.layout_margins();
        height - layout.top - layout.bottom - self.first_page_extra_top_mm()
    }

    pub(crate) fn continuation_usable_height_mm(&self) -> f32 {
        let (_, height) = self.page_dimensions_mm();
        let layout = self.layout_margins();
        height - layout.top - layout.bottom
    }

    pub(crate) fn validate_for_document(&self, definition_code: &str) -> Result<(), RenderError> {
        validate_geometry(self)?;
        if matches!(definition_code, "vat_invoice" | "credit_note" | "debit_note") {
            let (width, _) = self.page_dimensions_mm();
            let first_width = width - self.first_margins.left - self.first_margins.right;
            let continuation_width = width - self.continuation_margins.left - self.continuation_margins.right;
            if first_width < 150.0 || continuation_width < 150.0 {
                return Err(RenderError::Invalid("tax document letterhead must leave at least 150 mm of usable page width".into()));
            }
            if self.first_usable_height_mm() < 120.0 || self.continuation_usable_height_mm() < 100.0 {
                return Err(RenderError::Invalid("tax document letterhead safe areas leave too little vertical space for invoice content".into()));
            }
        }
        Ok(())
    }

    pub(crate) fn metadata(&self, composited: bool) -> Value {
        serde_json::json!({
            "paper_layout": self.paper_layout,
            "verification_footer": self.verification_footer,
            "paper_size": self.paper_size,
            "orientation": self.orientation,
            "letterhead_selection": self.letterhead_selection,
            "output_preference_source": self.source,
            "letterhead_composited": composited,
            "legacy_letterhead_fallback": self.legacy_letterhead_fallback,
            "letterhead_profile_id": self.letterhead.as_ref().map(|value| value.profile_id),
            "letterhead_version_id": self.letterhead.as_ref().map(|value| value.version_id),
            "letterhead_calibration_revision": self.letterhead.as_ref().map(|value| value.calibration_revision).unwrap_or(0),
            "first_margins_mm": {
                "top": self.first_margins.top,
                "right": self.first_margins.right,
                "bottom": self.first_margins.bottom,
                "left": self.first_margins.left,
            },
            "continuation_margins_mm": {
                "top": self.continuation_margins.top,
                "right": self.continuation_margins.right,
                "bottom": self.continuation_margins.bottom,
                "left": self.continuation_margins.left,
            },
        })
    }
}

#[derive(Debug, Clone)]
pub(crate) struct LoadedLetterhead {
    pub spec: LetterheadAssetSpec,
    pub bytes: Vec<u8>,
}

#[derive(Debug, FromRow)]
struct OutputPreferenceRow {
    paper_layout: String,
    letterhead_selection: String,
    letterhead_profile_id: Option<Uuid>,
    letterhead_version_id: Option<Uuid>,
    verification_footer: String,
    paper_size: String,
    orientation: String,
    locked_at: Option<chrono::DateTime<chrono::Utc>>,
}

#[derive(Debug, FromRow)]
struct ProfileRow {
    id: Uuid,
    current_version_id: Option<Uuid>,
    is_active: bool,
    archived_at: Option<chrono::DateTime<chrono::Utc>>,
}

#[derive(Debug, FromRow)]
struct VersionRow {
    id: Uuid,
    profile_id: Uuid,
    status: String,
    source_file: String,
    render_file: String,
    source_mime_type: String,
    checksum: String,
    paper_size: String,
    orientation: String,
    page_mode: String,
    page_count: i16,
    first_page_index: i16,
    continuation_page_index: Option<i16>,
    first_top_mm: Decimal,
    first_right_mm: Decimal,
    first_bottom_mm: Decimal,
    first_left_mm: Decimal,
    continuation_top_mm: Decimal,
    continuation_right_mm: Decimal,
    continuation_bottom_mm: Decimal,
    continuation_left_mm: Decimal,
    metadata: Value,
}

pub(crate) async fn resolve_output_spec(
    pool: &PgPool,
    business_id: Uuid,
    definition_id: Uuid,
    document_id: Uuid,
    ui_state: &Value,
    pdf_variant: Option<&str>,
) -> Result<OutputSpec, RenderError> {
    let preference = sqlx::query_as::<_, OutputPreferenceRow>(
        r#"
        SELECT paper_layout,letterhead_selection,letterhead_profile_id,letterhead_version_id,
               verification_footer,paper_size,orientation,locked_at
        FROM documents_documentoutputpreference
        WHERE document_id=$1
        "#,
    )
    .bind(document_id)
    .fetch_optional(pool)
    .await?;

    let ui = ui_state.as_object();
    let legacy_layout = ui
        .and_then(|value| value.get("layout"))
        .and_then(Value::as_str)
        .unwrap_or("standard")
        .trim()
        .to_ascii_lowercase();
    let legacy_footer = ui
        .and_then(|value| value.get("footer"))
        .and_then(Value::as_str)
        .unwrap_or("full")
        .trim()
        .to_ascii_lowercase();

    let mut spec = if let Some(row) = &preference {
        OutputSpec {
            paper_layout: normalize_layout(&row.paper_layout),
            verification_footer: normalize_footer(&row.verification_footer),
            paper_size: normalize_paper_size(&row.paper_size),
            orientation: normalize_orientation(&row.orientation),
            letterhead_selection: normalize_selection(&row.letterhead_selection),
            first_margins: PageMargins::standard(),
            continuation_margins: PageMargins::standard(),
            letterhead: None,
            source: "typed".into(),
            legacy_letterhead_fallback: false,
        }
    } else {
        let has_legacy = ui.is_some_and(|value| value.contains_key("layout") || value.contains_key("footer"));
        OutputSpec {
            paper_layout: normalize_layout(&legacy_layout),
            verification_footer: normalize_footer(&legacy_footer),
            paper_size: "a4".into(),
            orientation: "portrait".into(),
            letterhead_selection: normalize_selection(ui.and_then(|value| value.get("letterhead_selection")).and_then(Value::as_str).unwrap_or("auto")),
            first_margins: PageMargins::standard(),
            continuation_margins: PageMargins::standard(),
            letterhead: None,
            source: if has_legacy { "legacy-ui-state".into() } else { "default".into() },
            legacy_letterhead_fallback: false,
        }
    };

    if let Some(variant) = pdf_variant.map(str::trim).filter(|value| !value.is_empty()) {
        let requested = match variant.to_ascii_lowercase().as_str() {
            "standard" => "standard",
            "letterhead" => "letterhead",
            _ => return Err(RenderError::Invalid("pdf_variant must be standard or letterhead".into())),
        };
        if preference.as_ref().is_some_and(|row| row.locked_at.is_some()) && requested != spec.paper_layout {
            return Err(RenderError::Invalid(
                "issued documents use their frozen output layout and cannot be rendered with an alternate PDF variant".into(),
            ));
        }
        spec.paper_layout = requested.into();
    }

    if !spec.is_letterhead() {
        spec.first_margins = PageMargins::standard();
        spec.continuation_margins = PageMargins::standard();
        return Ok(spec);
    }

    if spec.letterhead_selection == "blank" {
        spec.use_blank_letterhead();
        validate_geometry(&spec)?;
        return Ok(spec);
    }

    let (mut profile_id, pinned_version_id) = preference
        .as_ref()
        .map(|row| (row.letterhead_profile_id, row.letterhead_version_id))
        .unwrap_or((None, None));

    if profile_id.is_none() && spec.letterhead_selection == "auto" {
        profile_id = resolve_default_profile(pool, business_id, definition_id).await?;
    }

    // A legacy `ui_state.layout=letterhead` did not have an explicit profile.
    // Prefer a newly configured business/document-type default when available.
    if preference.is_none() && profile_id.is_none() {
        profile_id = resolve_default_profile(pool, business_id, definition_id).await?;
    }

    let version = if let Some(version_id) = pinned_version_id {
        Some(load_version(pool, business_id, version_id).await?)
    } else if let Some(profile_id) = profile_id {
        let profile = load_profile(pool, business_id, profile_id).await?;
        if !profile.is_active || profile.archived_at.is_some() {
            if preference.as_ref().is_some_and(|row| row.letterhead_selection == "explicit") {
                return Err(RenderError::Invalid("selected letterhead profile is archived or inactive".into()));
            }
            None
        } else if let Some(version_id) = profile.current_version_id {
            Some(load_version(pool, business_id, version_id).await?)
        } else {
            None
        }
    } else {
        None
    };

    let Some(version) = version else {
        // Typed output preferences are an explicit production contract: a
        // Letterhead render must resolve to a real, render-ready profile. Only
        // pre-migration legacy ui_state documents retain the historical
        // reserved-space fallback until Upgrade 113 persists their selection.
        if preference.is_some() {
            return Err(RenderError::Invalid("letterhead layout requires an active render-ready letterhead profile or default".into()));
        }
        spec.first_margins = PageMargins::fallback_first();
        spec.continuation_margins = PageMargins::fallback_continuation();
        spec.legacy_letterhead_fallback = true;
        validate_geometry(&spec)?;
        return Ok(spec);
    };

    if version.status != "ready" {
        return Err(RenderError::Invalid("selected letterhead version is not render-ready".into()));
    }
    if let Some(expected_profile) = profile_id {
        if version.profile_id != expected_profile {
            return Err(RenderError::Invalid("selected letterhead version does not belong to its profile".into()));
        }
    }
    if version.page_count < 1 || version.first_page_index < 1 || version.first_page_index > version.page_count {
        return Err(RenderError::Invalid("letterhead page configuration is invalid".into()));
    }
    match version.page_mode.as_str() {
        "single" => {
            if version.continuation_page_index.is_some() {
                return Err(RenderError::Invalid("single-page letterhead must not define a continuation page index".into()));
            }
        }
        "first_continuation" => {
            let continuation = version.continuation_page_index.ok_or_else(|| RenderError::Invalid("two-page letterhead is missing its continuation page".into()))?;
            if version.page_count < 2 || continuation < 1 || continuation > version.page_count {
                return Err(RenderError::Invalid("letterhead continuation page configuration is invalid".into()));
            }
        }
        _ => return Err(RenderError::Invalid("letterhead page mode is unsupported".into())),
    }

    // Typed preferences explicitly own paper geometry. Legacy drafts predate
    // those fields, so the selected letterhead's geometry becomes authoritative.
    if preference.is_some() {
        if normalize_paper_size(&version.paper_size) != spec.paper_size || normalize_orientation(&version.orientation) != spec.orientation {
            return Err(RenderError::Invalid(format!(
                "document paper {} {} does not match selected letterhead {} {}",
                spec.paper_size, spec.orientation, version.paper_size, version.orientation,
            )));
        }
    } else {
        spec.paper_size = normalize_paper_size(&version.paper_size);
        spec.orientation = normalize_orientation(&version.orientation);
    }

    spec.first_margins = PageMargins {
        top: decimal_mm(version.first_top_mm)?, right: decimal_mm(version.first_right_mm)?,
        bottom: decimal_mm(version.first_bottom_mm)?, left: decimal_mm(version.first_left_mm)?,
    };
    spec.continuation_margins = PageMargins {
        top: decimal_mm(version.continuation_top_mm)?, right: decimal_mm(version.continuation_right_mm)?,
        bottom: decimal_mm(version.continuation_bottom_mm)?, left: decimal_mm(version.continuation_left_mm)?,
    };
    validate_geometry(&spec)?;

    let render_file = if version.render_file.trim().is_empty() { version.source_file.clone() } else { version.render_file.clone() };
    if render_file.trim().is_empty() {
        return Err(RenderError::Invalid("selected letterhead version has no render asset".into()));
    }
    let calibration_revision = version.metadata.get("calibration_revision").and_then(Value::as_i64).unwrap_or(0).max(0);
    spec.letterhead = Some(LetterheadAssetSpec {
        profile_id: version.profile_id,
        version_id: version.id,
        render_file,
        source_mime_type: version.source_mime_type.trim().to_ascii_lowercase(),
        checksum: version.checksum.trim().to_ascii_lowercase(),
        page_mode: version.page_mode.trim().to_ascii_lowercase(),
        page_count: u16::try_from(version.page_count).map_err(|_| RenderError::Invalid("letterhead page count is invalid".into()))?,
        first_page_index: u16::try_from(version.first_page_index).map_err(|_| RenderError::Invalid("letterhead first-page index is invalid".into()))?,
        continuation_page_index: version.continuation_page_index.and_then(|value| u16::try_from(value).ok()),
        calibration_revision,
    });
    Ok(spec)
}

async fn resolve_default_profile(pool: &PgPool, business_id: Uuid, definition_id: Uuid) -> Result<Option<Uuid>, RenderError> {
    sqlx::query_scalar::<_, Uuid>(
        r#"
        SELECT ld.profile_id
        FROM documents_letterheaddefault ld
        JOIN documents_letterheadprofile p ON p.id=ld.profile_id
        JOIN documents_letterheadversion v ON v.id=p.current_version_id
        WHERE ld.business_id=$1
          AND (ld.definition_id=$2 OR ld.definition_id IS NULL)
          AND p.business_id=$1
          AND p.is_active=TRUE
          AND p.archived_at IS NULL
          AND v.status='ready'
        ORDER BY CASE WHEN ld.definition_id=$2 THEN 0 ELSE 1 END, ld.updated_at DESC
        LIMIT 1
        "#,
    )
    .bind(business_id)
    .bind(definition_id)
    .fetch_optional(pool)
    .await
    .map_err(RenderError::from)
}

async fn load_profile(pool: &PgPool, business_id: Uuid, profile_id: Uuid) -> Result<ProfileRow, RenderError> {
    sqlx::query_as::<_, ProfileRow>(
        "SELECT id,current_version_id,is_active,archived_at FROM documents_letterheadprofile WHERE id=$1 AND business_id=$2",
    )
    .bind(profile_id)
    .bind(business_id)
    .fetch_optional(pool)
    .await?
    .ok_or_else(|| RenderError::Invalid("selected letterhead profile was not found for this business".into()))
}

async fn load_version(pool: &PgPool, business_id: Uuid, version_id: Uuid) -> Result<VersionRow, RenderError> {
    sqlx::query_as::<_, VersionRow>(
        r#"
        SELECT v.id,v.profile_id,v.status,v.source_file,v.render_file,v.source_mime_type,v.checksum,
               v.paper_size,v.orientation,v.page_mode,v.page_count::smallint AS page_count,
               v.first_page_index::smallint AS first_page_index,v.continuation_page_index::smallint AS continuation_page_index,
               v.first_top_mm,v.first_right_mm,v.first_bottom_mm,v.first_left_mm,
               v.continuation_top_mm,v.continuation_right_mm,v.continuation_bottom_mm,v.continuation_left_mm,v.metadata
        FROM documents_letterheadversion v
        JOIN documents_letterheadprofile p ON p.id=v.profile_id
        WHERE v.id=$1 AND p.business_id=$2
        "#,
    )
    .bind(version_id)
    .bind(business_id)
    .fetch_optional(pool)
    .await?
    .ok_or_else(|| RenderError::Invalid("selected letterhead version was not found for this business".into()))
}

fn normalize_layout(value: &str) -> String {
    if value.trim().eq_ignore_ascii_case("letterhead") { "letterhead".into() } else { "standard".into() }
}

fn normalize_footer(value: &str) -> String {
    if value.trim().eq_ignore_ascii_case("minimal") { "minimal".into() } else { "full".into() }
}

fn normalize_selection(value: &str) -> String {
    match value.trim().to_ascii_lowercase().as_str() {
        "blank" => "blank".into(),
        "explicit" => "explicit".into(),
        _ => "auto".into(),
    }
}

fn normalize_paper_size(value: &str) -> String {
    match value.trim().to_ascii_lowercase().as_str() {
        "letter" => "letter".into(),
        "legal" => "legal".into(),
        _ => "a4".into(),
    }
}

fn normalize_orientation(value: &str) -> String {
    if value.trim().eq_ignore_ascii_case("landscape") { "landscape".into() } else { "portrait".into() }
}

fn decimal_mm(value: Decimal) -> Result<f32, RenderError> {
    value.to_string().parse::<f32>().map_err(|_| RenderError::Invalid("letterhead calibration contains an invalid millimetre value".into()))
}

fn validate_geometry(spec: &OutputSpec) -> Result<(), RenderError> {
    let (width, height) = spec.page_dimensions_mm();
    for (label, margins) in [("first", spec.first_margins), ("continuation", spec.continuation_margins)] {
        if [margins.top, margins.right, margins.bottom, margins.left].into_iter().any(|value| !value.is_finite() || value < 0.0) {
            return Err(RenderError::Invalid(format!("{label}-page letterhead margins are invalid")));
        }
        if width - margins.left - margins.right < MIN_CONTENT_WIDTH_MM {
            return Err(RenderError::Invalid(format!("{label}-page letterhead leaves less than {MIN_CONTENT_WIDTH_MM:.0} mm of usable width")));
        }
        if height - margins.top - margins.bottom < MIN_CONTENT_HEIGHT_MM {
            return Err(RenderError::Invalid(format!("{label}-page letterhead leaves less than {MIN_CONTENT_HEIGHT_MM:.0} mm of usable height")));
        }
    }
    Ok(())
}

pub(crate) async fn load_letterhead_asset(media_root: &Path, spec: &OutputSpec) -> Result<Option<LoadedLetterhead>, RenderError> {
    let Some(asset) = &spec.letterhead else { return Ok(None); };
    let relative = Path::new(asset.render_file.trim());
    if relative.as_os_str().is_empty() || relative.is_absolute() {
        return Err(RenderError::Invalid("letterhead render path is invalid".into()));
    }
    let mut components = relative.components();
    match (components.next(), components.next()) {
        (Some(Component::Normal(first)), Some(Component::Normal(second)))
            if first == OsStr::new("documents") && second == OsStr::new("letterheads") => {}
        _ => return Err(RenderError::Invalid("letterhead render path is outside the managed letterhead area".into())),
    }
    if relative.components().any(|component| !matches!(component, Component::Normal(_))) {
        return Err(RenderError::Invalid("letterhead render path contains unsafe components".into()));
    }

    let root = fs::canonicalize(media_root).await.map_err(|error| RenderError::Io(error))?;
    let candidate = media_root.join(relative);
    let canonical = fs::canonicalize(&candidate).await.map_err(|error| {
        if error.kind() == std::io::ErrorKind::NotFound {
            RenderError::Invalid("letterhead render asset is missing from private storage".into())
        } else {
            RenderError::Io(error)
        }
    })?;
    if !canonical.starts_with(&root) {
        return Err(RenderError::Invalid("letterhead render asset escaped the configured media root".into()));
    }
    let metadata = fs::metadata(&canonical).await?;
    if !metadata.is_file() || metadata.len() == 0 || metadata.len() > MAX_LETTERHEAD_ASSET_BYTES {
        return Err(RenderError::Invalid("letterhead render asset size is outside supported bounds".into()));
    }
    let bytes = fs::read(&canonical).await?;
    if !asset.checksum.is_empty() {
        let actual = Sha256::digest(&bytes).iter().map(|byte| format!("{byte:02x}")).collect::<String>();
        if actual != asset.checksum {
            return Err(RenderError::Invalid("letterhead render asset failed its SHA-256 integrity check".into()));
        }
    }
    Ok(Some(LoadedLetterhead { spec: asset.clone(), bytes }))
}

pub(crate) fn apply_letterhead_background(
    content_pdf: &[u8],
    asset: &LoadedLetterhead,
    output: &OutputSpec,
) -> Result<Vec<u8>, RenderError> {
    let source_is_pdf = asset.bytes.starts_with(b"%PDF-") || asset.spec.render_file.to_ascii_lowercase().ends_with(".pdf") || asset.spec.source_mime_type == "application/pdf";
    let background_pdf = if source_is_pdf {
        asset.bytes.clone()
    } else {
        raster_letterhead_pdf(&asset.bytes, output)?
    };
    composite_pdf_background(content_pdf, &background_pdf, &asset.spec)
}

fn raster_letterhead_pdf(bytes: &[u8], output: &OutputSpec) -> Result<Vec<u8>, RenderError> {
    let decoded = image::load_from_memory(bytes)
        .map_err(|error| RenderError::Render(format!("letterhead image decode failed: {error}")))?;
    if decoded.width() == 0 || decoded.height() == 0 {
        return Err(RenderError::Render("letterhead image has no drawable dimensions".into()));
    }
    let (page_width_mm, page_height_mm) = output.page_dimensions_mm();
    let (canvas_width, canvas_height) = raster_canvas_dimensions(page_width_mm, page_height_mm);
    let fitted = decoded.resize(canvas_width, canvas_height, FilterType::Lanczos3);
    let mut canvas = DynamicImage::ImageRgba8(ImageBuffer::from_pixel(canvas_width, canvas_height, Rgba([255, 255, 255, 255])));
    let x = i64::from((canvas_width.saturating_sub(fitted.width())) / 2);
    let y = i64::from((canvas_height.saturating_sub(fitted.height())) / 2);
    image::imageops::overlay(&mut canvas, &fitted, x, y);
    let mut png = Cursor::new(Vec::new());
    canvas.write_to(&mut png, ImageFormat::Png)
        .map_err(|error| RenderError::Render(format!("letterhead image normalization failed: {error}")))?;

    let mut images = BTreeMap::new();
    images.insert("letterhead.png".into(), Base64OrRaw::Raw(png.into_inner()));
    let fonts: BTreeMap<String, Base64OrRaw> = BTreeMap::new();
    let html = format!(
        r#"<!DOCTYPE html><html><head><style>@page {{ size:{width:.2}mm {height:.2}mm; margin:0; }} * {{ box-sizing:border-box; }} html,body {{ margin:0; padding:0; width:{width:.2}mm; height:{height:.2}mm; overflow:hidden; }} img {{ display:block; margin:0; padding:0; width:{width:.2}mm; height:{height:.2}mm; }}</style></head><body><img src="letterhead.png"/></body></html>"#,
        width = page_width_mm,
        height = page_height_mm,
    );
    let options = GeneratePdfOptions {
        page_width: Some(page_width_mm), page_height: Some(page_height_mm),
        margin_top: Some(0.0), margin_right: Some(0.0), margin_bottom: Some(0.0), margin_left: Some(0.0),
        ..Default::default()
    };
    let mut warnings = Vec::new();
    let doc = PdfDocument::from_html(&html, &images, &fonts, &options, &mut warnings)
        .map_err(|error| RenderError::Render(format!("letterhead image PDF normalization failed: {error}")))?;
    let pdf = doc.save(&PdfSaveOptions::default(), &mut warnings);
    if pdf.len() < 100 { return Err(RenderError::Render("letterhead image normalization returned an empty PDF".into())); }
    Ok(pdf)
}

fn raster_canvas_dimensions(width_mm: f32, height_mm: f32) -> (u32, u32) {
    const LONG_EDGE: f32 = 3508.0;
    if height_mm >= width_mm {
        let height = LONG_EDGE as u32;
        let width = (LONG_EDGE * width_mm / height_mm).round().clamp(1.0, LONG_EDGE) as u32;
        (width, height)
    } else {
        let width = LONG_EDGE as u32;
        let height = (LONG_EDGE * height_mm / width_mm).round().clamp(1.0, LONG_EDGE) as u32;
        (width, height)
    }
}

#[derive(Clone)]
struct PageForm {
    stream: Stream,
    bbox: [f32; 4],
}

fn composite_pdf_background(content_pdf: &[u8], background_pdf: &[u8], spec: &LetterheadAssetSpec) -> Result<Vec<u8>, RenderError> {
    let options = LoadOptions::with_max_decompressed_size(MAX_PDF_DECOMPRESSED_STREAM_BYTES);
    let mut target = LoDocument::load_mem_with_options(content_pdf, options.clone())
        .map_err(|error| RenderError::Render(format!("generated PDF could not be reopened for letterhead composition: {error}")))?;
    let mut source = LoDocument::load_mem_with_options(background_pdf, options)
        .map_err(|error| RenderError::Render(format!("letterhead PDF could not be parsed safely: {error}")))?;
    if source.is_encrypted() {
        return Err(RenderError::Invalid("encrypted PDF letterheads are not supported".into()));
    }

    source.renumber_objects_with(target.max_id.saturating_add(1));
    let source_pages = source.get_pages();
    if source_pages.len() < usize::from(spec.page_count) {
        return Err(RenderError::Render("letterhead PDF has fewer pages than its stored version metadata".into()));
    }
    let first_page_id = *source_pages.get(&u32::from(spec.first_page_index))
        .ok_or_else(|| RenderError::Render("letterhead first page could not be resolved".into()))?;
    let continuation_index = if spec.page_mode == "first_continuation" {
        spec.continuation_page_index
            .ok_or_else(|| RenderError::Render("letterhead continuation page metadata is missing".into()))?
    } else {
        spec.first_page_index
    };
    let continuation_page_id = *source_pages.get(&u32::from(continuation_index))
        .ok_or_else(|| RenderError::Render("letterhead continuation page could not be resolved".into()))?;
    let first_form = page_as_form(&source, first_page_id)?;
    let continuation_form = if continuation_page_id == first_page_id { first_form.clone() } else { page_as_form(&source, continuation_page_id)? };

    let first_bbox = first_form.bbox;
    let continuation_bbox = continuation_form.bbox;
    let source_max_id = source.max_id;
    for (id, object) in source.objects {
        target.objects.insert(id, object);
    }
    target.max_id = target.max_id.max(source_max_id);
    let first_form_id = target.add_object(first_form.stream);
    let continuation_form_id = if continuation_page_id == first_page_id {
        first_form_id
    } else {
        target.add_object(continuation_form.stream)
    };

    let target_pages = target.get_pages();
    if target_pages.is_empty() {
        return Err(RenderError::Render("generated PDF contains no pages".into()));
    }
    for (page_number, target_page_id) in target_pages {
        let (form_id, source_bbox) = if page_number == 1 {
            (first_form_id, first_bbox)
        } else {
            (continuation_form_id, continuation_bbox)
        };
        let target_bbox = page_box(&target, target_page_id)?;
        let transform = fit_transform(source_bbox, target_bbox)?;
        let name = format!("CSNotesLetterhead{page_number}");
        target.add_xobject(target_page_id, name.as_bytes(), form_id)
            .map_err(|error| RenderError::Render(format!("letterhead XObject registration failed: {error}")))?;
        let background_ops = Content {
            operations: vec![
                Operation::new("q", vec![]),
                Operation::new("cm", vec![
                    Object::Real(transform[0]), Object::Real(0.0), Object::Real(0.0), Object::Real(transform[1]),
                    Object::Real(transform[2]), Object::Real(transform[3]),
                ]),
                Operation::new("Do", vec![Object::Name(name.into_bytes())]),
                Operation::new("Q", vec![]),
            ],
        };
        let mut combined = background_ops.encode()
            .map_err(|error| RenderError::Render(format!("letterhead PDF operation encoding failed: {error}")))?;
        combined.push(b'\n');
        let existing = target.get_page_content_with_limit(target_page_id, MAX_CONTENT_PDF_PAGE_BYTES)
            .map_err(|error| RenderError::Render(format!("generated PDF page content exceeded safe composition limits: {error}")))?;
        combined.extend_from_slice(&existing);
        target.change_page_content(target_page_id, combined)
            .map_err(|error| RenderError::Render(format!("letterhead PDF page composition failed: {error}")))?;
    }
    let _ = target.prune_objects();
    target.compress();
    let mut output = Vec::new();
    target.save_to(&mut output)
        .map_err(|error| RenderError::Render(format!("letterhead PDF serialization failed: {error}")))?;
    if output.len() < 100 { return Err(RenderError::Render("letterhead composition returned an empty PDF".into())); }
    Ok(output)
}

fn page_as_form(document: &LoDocument, page_id: ObjectId) -> Result<PageForm, RenderError> {
    let rotation = inherited_page_value(document, page_id, b"Rotate")
        .and_then(|value| object_integer(&value))
        .unwrap_or(0)
        .rem_euclid(360);
    if rotation != 0 {
        return Err(RenderError::Invalid("rotated PDF letterhead pages must be exported with rotation flattened before upload".into()));
    }
    let bbox = page_box(document, page_id)?;
    let resources = inherited_page_value(document, page_id, b"Resources")
        .unwrap_or_else(|| Object::Dictionary(lopdf::Dictionary::new()));
    let content = document.get_page_content_with_limit(page_id, MAX_PDF_DECOMPRESSED_STREAM_BYTES)
        .map_err(|error| RenderError::Render(format!("letterhead page content exceeded safe decompression limits: {error}")))?;
    let stream = Stream::new(
        dictionary! {
            "Type" => "XObject",
            "Subtype" => "Form",
            "FormType" => 1,
            "BBox" => vec![Object::Real(bbox[0]), Object::Real(bbox[1]), Object::Real(bbox[2]), Object::Real(bbox[3])],
            "Resources" => resources,
        },
        content,
    );
    Ok(PageForm { stream, bbox })
}

fn page_box(document: &LoDocument, page_id: ObjectId) -> Result<[f32; 4], RenderError> {
    let value = inherited_page_value(document, page_id, b"CropBox")
        .or_else(|| inherited_page_value(document, page_id, b"MediaBox"))
        .ok_or_else(|| RenderError::Render("PDF page is missing MediaBox/CropBox geometry".into()))?;
    let array = resolve_object(document, &value).and_then(|value| value.as_array().ok())
        .ok_or_else(|| RenderError::Render("PDF page box is malformed".into()))?;
    if array.len() != 4 { return Err(RenderError::Render("PDF page box must contain four coordinates".into())); }
    let mut values = [0.0_f32; 4];
    for (index, object) in array.iter().enumerate() {
        values[index] = object_number(resolve_object(document, object).unwrap_or(object))
            .ok_or_else(|| RenderError::Render("PDF page box contains a non-numeric coordinate".into()))?;
    }
    if values[2] <= values[0] || values[3] <= values[1] {
        return Err(RenderError::Render("PDF page box has invalid dimensions".into()));
    }
    Ok(values)
}

fn inherited_page_value(document: &LoDocument, page_id: ObjectId, key: &[u8]) -> Option<Object> {
    let mut current = page_id;
    for _ in 0..32 {
        let dictionary = document.get_dictionary(current).ok()?;
        if let Ok(value) = dictionary.get(key) { return Some(value.clone()); }
        current = dictionary.get(b"Parent").ok()?.as_reference().ok()?;
    }
    None
}

fn resolve_object<'a>(document: &'a LoDocument, object: &'a Object) -> Option<&'a Object> {
    match object {
        Object::Reference(id) => document.get_object(*id).ok(),
        _ => Some(object),
    }
}

fn object_number(object: &Object) -> Option<f32> {
    match object {
        Object::Integer(value) => Some(*value as f32),
        Object::Real(value) => Some(*value),
        _ => None,
    }
}

fn object_integer(object: &Object) -> Option<i64> {
    match object {
        Object::Integer(value) => Some(*value),
        Object::Real(value) => Some(*value as i64),
        _ => None,
    }
}

fn fit_transform(source: [f32; 4], target: [f32; 4]) -> Result<[f32; 4], RenderError> {
    let source_width = source[2] - source[0];
    let source_height = source[3] - source[1];
    let target_width = target[2] - target[0];
    let target_height = target[3] - target[1];
    if source_width <= 0.0 || source_height <= 0.0 || target_width <= 0.0 || target_height <= 0.0 {
        return Err(RenderError::Render("letterhead or output page has invalid geometry".into()));
    }
    let source_ratio = source_width / source_height;
    let target_ratio = target_width / target_height;
    let mismatch = ((source_ratio - target_ratio) / target_ratio).abs();
    if mismatch > 0.035 {
        return Err(RenderError::Invalid(format!(
            "letterhead page aspect ratio does not match the selected paper (difference {:.1}%)",
            mismatch * 100.0,
        )));
    }
    let sx = target_width / source_width;
    let sy = target_height / source_height;
    let tx = target[0] - source[0] * sx;
    let ty = target[1] - source[1] * sy;
    Ok([sx, sy, tx, ty])
}

#[cfg(test)]
mod tests {
    use super::*;

    fn sample_pdf(page_colors: &[[f32; 3]]) -> Vec<u8> {
        let mut document = LoDocument::with_version("1.5");
        let pages_id = document.new_object_id();
        let mut pages = Vec::new();
        for color in page_colors {
            let content = Content { operations: vec![
                Operation::new("rg", color.iter().copied().map(Object::Real).collect()),
                Operation::new("re", vec![0.into(), 790.into(), 595.into(), 52.into()]),
                Operation::new("f", vec![]),
            ] }.encode().unwrap();
            let stream = document.add_object(Stream::new(lopdf::Dictionary::new(), content));
            let page = document.add_object(lopdf::dictionary! {
                "Type" => "Page", "Parent" => pages_id,
                "MediaBox" => vec![0.into(), 0.into(), 595.into(), 842.into()],
                "Resources" => lopdf::Dictionary::new(), "Contents" => stream,
            });
            pages.push(Object::Reference(page));
        }
        document.objects.insert(pages_id, lopdf::dictionary! { "Type" => "Pages", "Count" => pages.len() as i64, "Kids" => pages }.into());
        let catalog = document.add_object(lopdf::dictionary! { "Type" => "Catalog", "Pages" => pages_id });
        document.trailer.set("Root", catalog);
        let mut bytes = Vec::new();
        document.save_to(&mut bytes).unwrap();
        bytes
    }

    #[test]
    fn uploaded_pdf_background_uses_first_and_continuation_pages_behind_content() {
        let content = sample_pdf(&[[0.0, 0.0, 0.0]; 3]);
        let spec = LetterheadAssetSpec {
            profile_id: Uuid::nil(), version_id: Uuid::nil(), render_file: "stationery.pdf".into(),
            source_mime_type: "application/pdf".into(), checksum: String::new(),
            page_mode: "first_continuation".into(), page_count: 2,
            first_page_index: 1, continuation_page_index: Some(2), calibration_revision: 1,
        };
        let asset = LoadedLetterhead { spec, bytes: sample_pdf(&[[1.0, 0.0, 0.0], [0.0, 0.0, 1.0]]) };
        let pdf = apply_letterhead_background(&content, &asset, &OutputSpec::standard()).unwrap();
        let result = LoDocument::load_mem(&pdf).unwrap();
        assert_eq!(result.get_pages().len(), 3);
        for (number, page) in result.get_pages() {
            let operations = Content::decode(&result.get_page_content(page)).unwrap().operations;
            assert_eq!(operations[2].operator, "Do", "stationery must precede document content");
            assert_eq!(operations[4].operator, "rg", "the original document operations must remain intact");
            let (resources, _) = result.get_page_resources(page).unwrap();
            let xobjects = resources.unwrap().get(b"XObject").unwrap().as_dict().unwrap();
            let form_id = xobjects.get(format!("CSNotesLetterhead{number}").as_bytes()).unwrap().as_reference().unwrap();
            let form = result.get_object(form_id).unwrap().as_stream().unwrap();
            let form_ops = Content::decode(&form.get_plain_content().unwrap()).unwrap().operations;
            let expected = if number == 1 { vec![Object::Real(1.0), Object::Real(0.0), Object::Real(0.0)] } else { vec![Object::Real(0.0), Object::Real(0.0), Object::Real(1.0)] };
            // PDF serialization can represent whole values as integers.
            let actual: Vec<f32> = form_ops[0].operands.iter().map(|value| value.as_float().unwrap()).collect();
            let expected: Vec<f32> = expected.iter().map(|value| value.as_float().unwrap()).collect();
            assert_eq!(actual, expected);
        }
    }

    #[test]
    fn standard_geometry_is_a4_portrait() {
        let spec = OutputSpec::standard();
        assert_eq!(spec.page_dimensions_mm(), (210.0, 297.0));
        assert_eq!(spec.layout_margins().top, 13.0);
    }

    #[test]
    fn blank_letterhead_reserves_header_space_without_an_asset() {
        let mut spec = OutputSpec::standard();
        spec.use_blank_letterhead();
        assert_eq!(spec.first_margins.top, 45.0);
        assert_eq!(spec.layout_margins().top, 20.0);
        assert_eq!(spec.first_page_extra_top_mm(), 25.0);
        assert!(spec.letterhead.is_none());
        assert!(!spec.legacy_letterhead_fallback);
        let metadata = spec.metadata(false);
        assert_eq!(metadata["letterhead_selection"], "blank");
        assert!(metadata["letterhead_version_id"].is_null());
        validate_geometry(&spec).unwrap();
    }

    #[test]
    fn first_page_top_margin_is_preserved_without_penalizing_continuations() {
        let mut spec = OutputSpec::standard();
        spec.paper_layout = "letterhead".into();
        spec.first_margins = PageMargins::fallback_first();
        spec.continuation_margins = PageMargins::fallback_continuation();
        assert_eq!(spec.layout_margins().top, 20.0);
        assert_eq!(spec.first_page_extra_top_mm(), 15.0);
        assert_eq!(spec.layout_margins().bottom, 29.0);
    }

    #[test]
    fn letterhead_body_and_product_footer_preserve_the_stationery_safe_area() {
        let mut spec=OutputSpec::standard();
        assert_eq!(spec.footer_baseline_mm(),6.0);
        spec.use_blank_letterhead();
        spec.first_margins.bottom=30.0;
        spec.continuation_margins.bottom=22.0;
        assert!(spec.footer_baseline_mm()>spec.first_margins.bottom);
        assert!(spec.layout_margins().bottom>spec.footer_baseline_mm()+3.0);
        assert_eq!(spec.first_usable_height_mm(),213.0);
        assert_eq!(spec.continuation_usable_height_mm(),238.0);
    }

    #[test]
    fn page_transform_rejects_incompatible_aspect_ratios() {
        let error = fit_transform([0.0,0.0,595.0,842.0],[0.0,0.0,792.0,612.0]).unwrap_err();
        assert!(error.to_string().contains("aspect ratio"));
    }
}
