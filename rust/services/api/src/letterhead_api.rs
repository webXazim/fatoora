use std::{path::{Component, Path as FsPath, PathBuf}, str::FromStr};

use axum::{
    body::Body,
    extract::{Extension, Multipart, Path, State},
    http::{header, HeaderMap, HeaderValue, StatusCode},
    response::{IntoResponse, Response},
    Json,
};
use chrono::{DateTime, Utc};
use docgen_auth::{resolve_business, Principal};
use image::{DynamicImage, ImageFormat};
use lopdf::{Document as PdfDocument, LoadOptions as PdfLoadOptions};
use serde::{Deserialize, Serialize};
use serde_json::{json, Value};
use sha2::{Digest, Sha256};
use sqlx::{FromRow, Postgres, Transaction};
use tokio::io::AsyncWriteExt;
use tracing::warn;
use uuid::Uuid;

use super::{api_error, api_error_detail, business_error_response, AppState};

const LETTERHEAD_MAX_BYTES: i64 = 15 * 1024 * 1024;
const LETTERHEAD_MAX_PDF_PAGES: usize = 2;
const LETTERHEAD_MAX_PDF_DECOMPRESSED_STREAM_BYTES: usize = 32 * 1024 * 1024;
const LETTERHEAD_MAX_IMAGE_EDGE: u32 = 12_000;
const LETTERHEAD_MAX_IMAGE_PIXELS: u64 = 80_000_000;

#[cfg(test)]
mod upload_validation_tests {
    use super::*;
    use std::io::Cursor;
    use axum::extract::FromRequest;

    fn image_bytes(format: ImageFormat) -> Vec<u8> {
        let mut output = Cursor::new(Vec::new());
        DynamicImage::new_rgb8(210, 297).write_to(&mut output, format).unwrap();
        output.into_inner()
    }

    fn stationery_pdf(count: i64) -> Vec<u8> {
        let mut document = PdfDocument::with_version("1.5");
        let pages_id = document.new_object_id();
        let mut pages = Vec::new();
        for _ in 0..count {
            let content = document.add_object(lopdf::Stream::new(lopdf::Dictionary::new(), b"0 0 1 rg 0 800 595 42 re f".to_vec()));
            let page = document.add_object(lopdf::dictionary! { "Type" => "Page", "Parent" => pages_id, "MediaBox" => vec![0.into(),0.into(),595.into(),842.into()], "Resources" => lopdf::Dictionary::new(), "Contents" => content });
            pages.push(lopdf::Object::Reference(page));
        }
        document.objects.insert(pages_id, lopdf::dictionary! { "Type" => "Pages", "Kids" => pages, "Count" => count }.into());
        let catalog = document.add_object(lopdf::dictionary! { "Type" => "Catalog", "Pages" => pages_id });
        document.trailer.set("Root", catalog);
        let mut bytes = Vec::new();
        document.save_to(&mut bytes).unwrap();
        bytes
    }

    #[tokio::test]
    async fn multipart_pdf_upload_and_replacement_preserve_private_source_versions() {
        let root = std::env::temp_dir().join(format!("letterhead-upload-test-{}", Uuid::new_v4()));
        tokio::fs::create_dir_all(root.join("documents")).await.unwrap();
        let business = Uuid::new_v4();
        let profile = Uuid::new_v4();
        let mut sources = Vec::new();
        for count in [1, 2] {
            let bytes = stationery_pdf(count);
            let mut body = b"--stationery\r\nContent-Disposition: form-data; name=\"name\"\r\n\r\nBusiness letterhead\r\n--stationery\r\nContent-Disposition: form-data; name=\"file\"; filename=\"Electronic PAD - PDF.pdf\"\r\nContent-Type: application/pdf\r\n\r\n".to_vec();
            body.extend_from_slice(&bytes);
            body.extend_from_slice(format!("\r\n--stationery\r\nContent-Disposition: form-data; name=\"page_mode\"\r\n\r\n{}\r\n--stationery--\r\n", if count == 2 { "first_continuation" } else { "single" }).as_bytes());
            let request = axum::http::Request::builder().header("content-type", "multipart/form-data; boundary=stationery").body(Body::from(body)).unwrap();
            let mut multipart = Multipart::from_request(request, &()).await.unwrap();
            let (fields, staged) = stage_upload_at(&root, LETTERHEAD_MAX_BYTES, &mut multipart, true).await.unwrap_or_else(|_| panic!("PDF upload failed"));
            validate_fields(&fields, staged.page_count).unwrap_or_else(|_| panic!("PDF page selection failed"));
            assert_eq!(staged.page_count, count as usize);
            assert!(staged.preview_temp_path.is_none(), "PDF preview uses the authenticated source");
            let promoted = match promote_staged_at(&root, business, profile, count as i32, &staged).await {
                Ok(value)=>value,
                Err(response)=>{let body=axum::body::to_bytes(response.into_body(),4096).await.unwrap();panic!("PDF promotion failed: {}",String::from_utf8_lossy(&body));}
            };
            assert!(!staged.temp_path.exists());
            assert_eq!(tokio::fs::read(&promoted.source_absolute).await.unwrap(), bytes);
            assert_eq!(PdfDocument::load_mem(&bytes).unwrap().get_pages().len(), count as usize);
            #[cfg(unix)] {
                use std::os::unix::fs::PermissionsExt;
                assert_eq!(std::fs::metadata(&promoted.source_absolute).unwrap().permissions().mode() & 0o777, 0o660);
                assert_eq!(std::fs::metadata(promoted.source_absolute.parent().unwrap()).unwrap().permissions().mode() & 0o7777, 0o2770);
            }
            sources.push((promoted.source_absolute, bytes));
        }
        for (path, bytes) in sources { assert_eq!(tokio::fs::read(path).await.unwrap(), bytes); }
        probe_storage(&root).await.unwrap();
        assert!(tokio::fs::read_dir(root.join("documents/letterheads/.staging")).await.unwrap().next_entry().await.unwrap().is_none());
        tokio::fs::remove_dir_all(root).await.unwrap();
    }

    #[test]
    fn supported_images_retain_detected_dimensions_and_type() {
        for (format, extension, mime) in [(ImageFormat::Png, "png", "image/png"), (ImageFormat::Jpeg, "jpg", "image/jpeg"), (ImageFormat::WebP, "webp", "image/webp")] {
            let source = validate_source_bytes(&image_bytes(format), extension, mime).unwrap_or_else(|_| panic!("valid {extension} rejected"));
            assert_eq!(source.mime_type, mime);
            assert_eq!(source.image_width_px, Some(210));
            assert_eq!(source.image_height_px, Some(297));
            assert_eq!(source.page_count, 1);
        }
    }

    #[test]
    fn malformed_or_disguised_uploads_are_rejected() {
        let png = image_bytes(ImageFormat::Png);
        for (bytes, extension, mime) in [(png.as_slice(), "pdf", "application/pdf"), (png.as_slice(), "png", "image/jpeg"), (b"not an image".as_slice(), "png", "image/png"), (b"%PDF-broken".as_slice(), "pdf", "application/pdf")] {
            match validate_source_bytes(bytes, extension, mime) {
                Ok(_) => panic!("invalid upload was accepted"),
                Err(response) => assert_eq!(response.status(), StatusCode::BAD_REQUEST),
            }
        }
    }

    #[test]
    fn pdf_upload_accepts_two_stationery_pages_and_rejects_extra_pages_or_scripts() {
        for count in [1, 2, 3] {
            let mut document = PdfDocument::with_version("1.5");
            let pages_id = document.new_object_id();
            let mut pages = Vec::new();
            for _ in 0..count {
                let content = document.add_object(lopdf::Stream::new(lopdf::Dictionary::new(), b"0 0 1 rg 0 800 595 42 re f".to_vec()));
                let page = document.add_object(lopdf::dictionary! { "Type" => "Page", "Parent" => pages_id, "MediaBox" => vec![0.into(),0.into(),595.into(),842.into()], "Resources" => lopdf::Dictionary::new(), "Contents" => content });
                pages.push(lopdf::Object::Reference(page));
            }
            document.objects.insert(pages_id, lopdf::dictionary! { "Type" => "Pages", "Kids" => pages, "Count" => count }.into());
            let catalog = document.add_object(lopdf::dictionary! { "Type" => "Catalog", "Pages" => pages_id });
            document.trailer.set("Root", catalog);
            let mut bytes = Vec::new();
            document.save_to(&mut bytes).unwrap();
            let result = validate_source_bytes(&bytes, "pdf", "application/pdf");
            if count <= 2 {
                let source = result.unwrap_or_else(|_| panic!("valid {count}-page stationery rejected"));
                assert_eq!(source.page_count, count as usize);
                assert_eq!(source.mime_type, "application/pdf");
                bytes.extend_from_slice(b"\n% /JavaScript\n");
                assert!(validate_source_bytes(&bytes, "pdf", "application/pdf").is_err());
            } else {
                assert!(result.is_err());
            }
        }
    }
}

#[derive(Debug, Clone, FromRow)]
struct ProfileRow {
    id: Uuid,
    business_id: Uuid,
    name: String,
    description: String,
    locale: String,
    is_active: bool,
    archived_at: Option<DateTime<Utc>>,
    current_version_id: Option<Uuid>,
    created_at: DateTime<Utc>,
    updated_at: DateTime<Utc>,
}

#[derive(Debug, Clone, FromRow)]
struct VersionRow {
    id: Uuid,
    profile_id: Uuid,
    version: i32,
    status: String,
    source_file: String,
    render_file: String,
    preview_file: String,
    original_filename: String,
    source_mime_type: String,
    source_size_bytes: Option<i64>,
    checksum: String,
    paper_size: String,
    orientation: String,
    page_mode: String,
    page_count: i16,
    first_page_index: i16,
    continuation_page_index: Option<i16>,
    first_top_mm: rust_decimal::Decimal,
    first_right_mm: rust_decimal::Decimal,
    first_bottom_mm: rust_decimal::Decimal,
    first_left_mm: rust_decimal::Decimal,
    continuation_top_mm: rust_decimal::Decimal,
    continuation_right_mm: rust_decimal::Decimal,
    continuation_bottom_mm: rust_decimal::Decimal,
    continuation_left_mm: rust_decimal::Decimal,
    metadata: Value,
    created_at: DateTime<Utc>,
    updated_at: DateTime<Utc>,
}

#[derive(Debug, Clone, FromRow)]
struct DefaultRow {
    id: Uuid,
    definition_id: Option<Uuid>,
    definition_code: Option<String>,
    profile_id: Uuid,
}

#[derive(Debug, Serialize)]
#[serde(rename_all = "camelCase")]
struct UploadPolicyView {
    allowed_extensions: Vec<&'static str>,
    max_file_size_bytes: i64,
    max_file_size_mb: i64,
    max_pdf_pages: usize,
    max_image_edge_px: u32,
    supported_page_modes: Vec<&'static str>,
}

#[derive(Debug, Clone, Serialize)]
#[serde(rename_all = "camelCase")]
struct LetterheadVersionView {
    id: Uuid,
    version: i32,
    status: String,
    calibration_revision: i64,
    calibrated_at: Option<String>,
    original_filename: String,
    mime_type: String,
    size_bytes: i64,
    checksum: String,
    paper_size: String,
    orientation: String,
    page_mode: String,
    page_count: i16,
    first_page_index: i16,
    continuation_page_index: Option<i16>,
    first_margins_mm: MarginsView,
    continuation_margins_mm: MarginsView,
    preview_available: bool,
    source_url: String,
    preview_url: String,
    image_width_px: Option<u32>,
    image_height_px: Option<u32>,
    created_at: DateTime<Utc>,
    updated_at: DateTime<Utc>,
}

#[derive(Debug, Clone, Serialize)]
#[serde(rename_all = "camelCase")]
struct MarginsView {
    top: String,
    right: String,
    bottom: String,
    left: String,
}

impl VersionRow {
    fn as_view(&self, business_id: Uuid) -> LetterheadVersionView {
        let image_width_px = self.metadata.get("image_width_px").and_then(Value::as_u64).and_then(|v| u32::try_from(v).ok());
        let image_height_px = self.metadata.get("image_height_px").and_then(Value::as_u64).and_then(|v| u32::try_from(v).ok());
        let base = format!("/api/v1/business-accounts/{business_id}/letterheads/{}/versions/{}/asset", self.profile_id, self.id);
        let calibration_revision = self.metadata.get("calibration_revision").and_then(Value::as_i64).unwrap_or(0).max(0);
        let calibrated_at = self.metadata.get("calibrated_at").and_then(Value::as_str).map(ToOwned::to_owned);
        LetterheadVersionView {
            id: self.id,
            version: self.version,
            status: self.status.clone(),
            calibration_revision,
            calibrated_at,
            original_filename: self.original_filename.clone(),
            mime_type: self.source_mime_type.clone(),
            size_bytes: self.source_size_bytes.unwrap_or(0).max(0),
            checksum: self.checksum.clone(),
            paper_size: self.paper_size.clone(),
            orientation: self.orientation.clone(),
            page_mode: self.page_mode.clone(),
            page_count: self.page_count,
            first_page_index: self.first_page_index,
            continuation_page_index: self.continuation_page_index,
            first_margins_mm: MarginsView {
                top: self.first_top_mm.to_string(), right: self.first_right_mm.to_string(),
                bottom: self.first_bottom_mm.to_string(), left: self.first_left_mm.to_string(),
            },
            continuation_margins_mm: MarginsView {
                top: self.continuation_top_mm.to_string(), right: self.continuation_right_mm.to_string(),
                bottom: self.continuation_bottom_mm.to_string(), left: self.continuation_left_mm.to_string(),
            },
            preview_available: !self.preview_file.trim().is_empty(),
            source_url: format!("{base}/source/"),
            preview_url: format!("{base}/preview/"),
            image_width_px,
            image_height_px,
            created_at: self.created_at,
            updated_at: self.updated_at,
        }
    }
}

#[derive(Debug, Serialize)]
#[serde(rename_all = "camelCase")]
struct LetterheadProfileView {
    id: Uuid,
    name: String,
    description: String,
    locale: String,
    is_active: bool,
    archived_at: Option<DateTime<Utc>>,
    current_version_id: Option<Uuid>,
    is_business_default: bool,
    default_definition_codes: Vec<String>,
    current_version: Option<LetterheadVersionView>,
    versions: Vec<LetterheadVersionView>,
    created_at: DateTime<Utc>,
    updated_at: DateTime<Utc>,
}

#[derive(Debug, Serialize)]
#[serde(rename_all = "camelCase")]
struct LetterheadLibraryView {
    business_id: Uuid,
    can_manage: bool,
    business_default_profile_id: Option<Uuid>,
    profiles: Vec<LetterheadProfileView>,
    upload_policy: UploadPolicyView,
}

#[derive(Debug, Deserialize)]
pub(super) struct ProfileWrite {
    name: String,
    #[serde(default)]
    description: String,
    #[serde(default = "default_locale")]
    locale: String,
}

#[derive(Debug, Deserialize)]
pub(super) struct DefaultWrite {
    profile_id: Uuid,
    definition_code: Option<String>,
}

#[derive(Debug, Deserialize)]
pub(super) struct DefaultQuery {
    definition_code: Option<String>,
}

#[derive(Debug, Deserialize)]
#[serde(rename_all = "camelCase")]
pub(super) struct CalibrationWrite {
    expected_calibration_revision: i64,
    first_margins_mm: MarginsWrite,
    continuation_margins_mm: MarginsWrite,
}

#[derive(Debug, Deserialize)]
struct MarginsWrite {
    top: String,
    right: String,
    bottom: String,
    left: String,
}

#[derive(Debug, Clone)]
struct MarginSet {
    top: rust_decimal::Decimal,
    right: rust_decimal::Decimal,
    bottom: rust_decimal::Decimal,
    left: rust_decimal::Decimal,
}

#[derive(Debug, FromRow)]
struct CalibrationRow {
    metadata: Value,
    paper_size: String,
    orientation: String,
    page_mode: String,
    current_version_id: Option<Uuid>,
    is_active: bool,
    archived_at: Option<DateTime<Utc>>,
}

struct BusinessScope {
    business_id: Uuid,
    can_manage: bool,
}

struct UploadFields {
    name: String,
    description: String,
    locale: String,
    paper_size: String,
    orientation: String,
    page_mode: String,
}

impl Default for UploadFields {
    fn default() -> Self {
        Self {
            name: String::new(),
            description: String::new(),
            locale: default_locale(),
            paper_size: "a4".into(),
            orientation: "portrait".into(),
            page_mode: "single".into(),
        }
    }
}

struct StagedUpload {
    temp_path: PathBuf,
    original_filename: String,
    extension: String,
    mime_type: String,
    declared_mime_type: String,
    size_bytes: i64,
    checksum: String,
    page_count: usize,
    image_width_px: Option<u32>,
    image_height_px: Option<u32>,
    preview_temp_path: Option<PathBuf>,
}

fn default_locale() -> String { "any".into() }
fn effective_upload_limit_bytes(state: &AppState) -> i64 {
    const MULTIPART_OVERHEAD_RESERVE: i64 = 256 * 1024;
    let request_limit = i64::try_from(state.attachment_request_max_bytes).unwrap_or(i64::MAX);
    LETTERHEAD_MAX_BYTES.min(request_limit.saturating_sub(MULTIPART_OVERHEAD_RESERVE).max(1))
}

pub(super) async fn library_handler(
    State(state): State<AppState>,
    Extension(principal): Extension<Principal>,
    Path(business_id): Path<Uuid>,
) -> Response {
    let scope = match business_scope(&state, &principal, business_id).await { Ok(v) => v, Err(r) => return r };
    match build_library(&state, scope.business_id, scope.can_manage).await {
        Ok(view) => Json(view).into_response(),
        Err(error) => {
            warn!(%error, business_id = %scope.business_id, "Letterhead library query failed");
            api_error(StatusCode::SERVICE_UNAVAILABLE, "letterhead_library_unavailable", "Letterhead library could not be loaded safely.")
        }
    }
}

pub(super) async fn create_handler(
    State(state): State<AppState>,
    Extension(principal): Extension<Principal>,
    Path(business_id): Path<Uuid>,
    headers: HeaderMap,
    mut multipart: Multipart,
) -> Response {
    let scope = match business_scope(&state, &principal, business_id).await { Ok(v) => v, Err(r) => return r };
    if !scope.can_manage { return manage_forbidden(); }
    let request_id = request_id(&headers);
    let (fields, staged) = match stage_upload(&state, &mut multipart, true).await { Ok(v) => v, Err(r) => return r };
    if fields.name.trim().is_empty() {
        cleanup_staged(&staged).await;
        return api_error(StatusCode::BAD_REQUEST, "letterhead_name_required", "Letterhead name is required.");
    }
    if let Err(response) = validate_fields(&fields, staged.page_count) {
        cleanup_staged(&staged).await;
        return response;
    }
    let profile_id = Uuid::new_v4();
    let version_id = Uuid::new_v4();
    let final_paths = match promote_staged(&state, scope.business_id, profile_id, 1, &staged).await {
        Ok(value) => value,
        Err(response) => { cleanup_staged(&staged).await; return response; }
    };
    cleanup_staged(&staged).await;

    let mut tx = match state.db.begin().await {
        Ok(value) => value,
        Err(error) => { cleanup_promoted(&final_paths).await; warn!(%error, "Letterhead transaction start failed"); return storage_commit_error(); }
    };
    if let Err(error) = sqlx::query_scalar::<_, Uuid>("SELECT id FROM documents_businessaccount WHERE id=$1 FOR UPDATE")
        .bind(scope.business_id).fetch_one(&mut *tx).await {
        let _ = tx.rollback().await;
        cleanup_promoted(&final_paths).await;
        warn!(%error, "Letterhead business lock failed");
        return storage_commit_error();
    }
    let normalized_name = fields.name.trim();
    let existing = sqlx::query_scalar::<_, i64>("SELECT COUNT(*)::bigint FROM documents_letterheadprofile WHERE business_id=$1 AND LOWER(name)=LOWER($2)")
        .bind(scope.business_id).bind(normalized_name).fetch_one(&mut *tx).await;
    match existing {
        Ok(count) if count > 0 => { let _ = tx.rollback().await; cleanup_promoted(&final_paths).await; return api_error(StatusCode::CONFLICT, "letterhead_name_conflict", "A letterhead with this name already exists for the business."); }
        Err(error) => { let _ = tx.rollback().await; cleanup_promoted(&final_paths).await; warn!(%error, "Letterhead duplicate check failed"); return storage_commit_error(); }
        _ => {}
    }
    let metadata = json!({"runtime_owner":"rust","library_version":1});
    if let Err(error) = sqlx::query(
        r#"INSERT INTO documents_letterheadprofile
           (id,created_at,updated_at,business_id,name,description,locale,is_active,archived_at,current_version_id,created_by_id,updated_by_id,metadata)
           VALUES($1,NOW(),NOW(),$2,$3,$4,$5,TRUE,NULL,NULL,$6,$6,$7)"#,
    ).bind(profile_id).bind(scope.business_id).bind(normalized_name).bind(fields.description.trim()).bind(normalize_locale(&fields.locale)).bind(principal.user_id).bind(metadata).execute(&mut *tx).await {
        let _ = tx.rollback().await; cleanup_promoted(&final_paths).await; warn!(%error, "Letterhead profile insert failed"); return storage_commit_error();
    }
    if let Err(error) = insert_version(&mut tx, version_id, profile_id, 1, principal.user_id, &fields, &staged, &final_paths, &request_id).await {
        let _ = tx.rollback().await; cleanup_promoted(&final_paths).await; warn!(%error, "Letterhead version insert failed"); return storage_commit_error();
    }
    if let Err(error) = sqlx::query("UPDATE documents_letterheadprofile SET current_version_id=$1, updated_at=NOW() WHERE id=$2").bind(version_id).bind(profile_id).execute(&mut *tx).await {
        let _ = tx.rollback().await; cleanup_promoted(&final_paths).await; warn!(%error, "Letterhead current version update failed"); return storage_commit_error();
    }
    if let Err(error) = audit(&mut tx, principal.user_id, "business.letterhead.created", profile_id, &request_id, json!({"business_id":scope.business_id,"version_id":version_id,"filename":staged.original_filename,"checksum":staged.checksum})).await {
        let _ = tx.rollback().await; cleanup_promoted(&final_paths).await; warn!(%error, "Letterhead audit insert failed"); return storage_commit_error();
    }
    if let Err(error) = tx.commit().await {
        cleanup_promoted(&final_paths).await; warn!(%error, "Letterhead transaction commit failed"); return storage_commit_error();
    }
    match build_library(&state, scope.business_id, true).await {
        Ok(view) => (StatusCode::CREATED, Json(view)).into_response(),
        Err(error) => { warn!(%error, "Letterhead post-create reload failed"); api_error(StatusCode::SERVICE_UNAVAILABLE, "letterhead_library_unavailable", "Letterhead was created but the refreshed library could not be loaded.") }
    }
}

pub(super) async fn update_profile_handler(
    State(state): State<AppState>, Extension(principal): Extension<Principal>, Path((business_id, profile_id)): Path<(Uuid, Uuid)>,
    headers: HeaderMap, Json(payload): Json<ProfileWrite>,
) -> Response {
    let scope = match business_scope(&state, &principal, business_id).await { Ok(v) => v, Err(r) => return r };
    if !scope.can_manage { return manage_forbidden(); }
    let name = payload.name.trim();
    if name.is_empty() { return api_error(StatusCode::BAD_REQUEST, "letterhead_name_required", "Letterhead name is required."); }
    if name.chars().count() > 255 || payload.description.chars().count() > 4000 || payload.locale.chars().count() > 20 {
        return api_error(StatusCode::BAD_REQUEST, "letterhead_profile_invalid", "Letterhead profile fields exceed their allowed length.");
    }
    let mut tx = match state.db.begin().await { Ok(v) => v, Err(error) => { warn!(%error, "Letterhead profile update transaction failed"); return storage_commit_error(); } };
    if let Err(error) = sqlx::query_scalar::<_, Uuid>("SELECT id FROM documents_businessaccount WHERE id=$1 FOR UPDATE")
        .bind(scope.business_id).fetch_one(&mut *tx).await {
        let _ = tx.rollback().await;
        warn!(%error, "Letterhead business lock failed during profile update");
        return storage_commit_error();
    }
    match sqlx::query_scalar::<_, i64>("SELECT COUNT(*)::bigint FROM documents_letterheadprofile WHERE business_id=$1 AND id<>$2 AND LOWER(name)=LOWER($3)")
        .bind(scope.business_id).bind(profile_id).bind(name).fetch_one(&mut *tx).await {
        Ok(count) if count > 0 => { let _=tx.rollback().await; return api_error(StatusCode::CONFLICT, "letterhead_name_conflict", "A letterhead with this name already exists for the business."); },
        Ok(_) => {},
        Err(error) => { let _=tx.rollback().await; warn!(%error, "Letterhead profile duplicate check failed"); return storage_commit_error(); }
    }
    let result = sqlx::query(
        r#"UPDATE documents_letterheadprofile SET name=$1,description=$2,locale=$3,updated_by_id=$4,updated_at=NOW()
           WHERE id=$5 AND business_id=$6 RETURNING id"#,
    ).bind(name).bind(payload.description.trim()).bind(normalize_locale(&payload.locale)).bind(principal.user_id).bind(profile_id).bind(scope.business_id).fetch_optional(&mut *tx).await;
    match result {
        Ok(Some(_)) => {},
        Ok(None) => { let _=tx.rollback().await; return api_error(StatusCode::NOT_FOUND, "letterhead_not_found", "Letterhead profile was not found."); },
        Err(error) => { let _=tx.rollback().await; warn!(%error, "Letterhead profile update failed"); return if is_unique_violation(&error) { api_error(StatusCode::CONFLICT, "letterhead_name_conflict", "A letterhead with this name already exists for the business.") } else { storage_commit_error() }; }
    }
    if let Err(error)=audit(&mut tx, principal.user_id, "business.letterhead.updated", profile_id, &request_id(&headers), json!({"business_id":scope.business_id,"name":name,"locale":normalize_locale(&payload.locale)})).await {
        let _=tx.rollback().await; warn!(%error,"Letterhead profile update audit failed"); return storage_commit_error();
    }
    if let Err(error)=tx.commit().await { warn!(%error,"Letterhead profile update commit failed"); return storage_commit_error(); }
    reload_library(&state, scope.business_id, true).await
}

pub(super) async fn replace_version_handler(
    State(state): State<AppState>, Extension(principal): Extension<Principal>, Path((business_id, profile_id)): Path<(Uuid, Uuid)>,
    headers: HeaderMap, mut multipart: Multipart,
) -> Response {
    let scope = match business_scope(&state, &principal, business_id).await { Ok(v) => v, Err(r) => return r };
    if !scope.can_manage { return manage_forbidden(); }
    let current = match current_profile_version(&state, scope.business_id, profile_id).await {
        Ok(Some(v)) => v,
        Ok(None) => return api_error(StatusCode::NOT_FOUND, "letterhead_not_found", "Letterhead profile was not found or has no current version."),
        Err(error) => { warn!(%error, "Letterhead current version lookup failed"); return storage_commit_error(); }
    };
    let (mut fields, staged) = match stage_upload(&state, &mut multipart, false).await { Ok(v) => v, Err(r) => return r };
    fields.paper_size = fallback_field(&fields.paper_size, &current.paper_size);
    fields.orientation = fallback_field(&fields.orientation, &current.orientation);
    fields.page_mode = fallback_field(&fields.page_mode, &current.page_mode);
    if let Err(response) = validate_fields(&fields, staged.page_count) { cleanup_staged(&staged).await; return response; }
    let mut tx = match state.db.begin().await { Ok(v) => v, Err(error) => { cleanup_staged(&staged).await; warn!(%error, "Letterhead version transaction start failed"); return storage_commit_error(); } };
    let locked_profile = sqlx::query_scalar::<_, Uuid>("SELECT id FROM documents_letterheadprofile WHERE id=$1 AND business_id=$2 AND is_active=TRUE AND archived_at IS NULL FOR UPDATE")
        .bind(profile_id).bind(scope.business_id).fetch_optional(&mut *tx).await;
    match locked_profile {
        Ok(Some(_)) => {},
        Ok(None) => { let _=tx.rollback().await; cleanup_staged(&staged).await; return api_error(StatusCode::NOT_FOUND, "letterhead_not_found", "Active letterhead profile was not found."); },
        Err(error) => { let _=tx.rollback().await; cleanup_staged(&staged).await; warn!(%error, "Letterhead profile lock failed"); return storage_commit_error(); }
    }
    let upload_request_id = request_id(&headers);
    if !upload_request_id.is_empty() {
        match sqlx::query_scalar::<_, String>("SELECT checksum FROM documents_letterheadversion WHERE profile_id=$1 AND metadata->>'upload_request_id'=$2 ORDER BY version DESC LIMIT 1")
            .bind(profile_id).bind(&upload_request_id).fetch_optional(&mut *tx).await {
            Ok(Some(existing_checksum)) if existing_checksum == staged.checksum => {
                let _=tx.rollback().await; cleanup_staged(&staged).await; return reload_library(&state, scope.business_id, true).await;
            },
            Ok(Some(_)) => { let _=tx.rollback().await; cleanup_staged(&staged).await; return api_error(StatusCode::CONFLICT, "letterhead_upload_idempotency_conflict", "This request id is already bound to different letterhead content."); },
            Ok(None) => {},
            Err(error) => { let _=tx.rollback().await; cleanup_staged(&staged).await; warn!(%error, "Letterhead upload idempotency lookup failed"); return storage_commit_error(); }
        }
    }
    let next_version = match sqlx::query_scalar::<_, i32>("SELECT COALESCE(MAX(version),0)::int FROM documents_letterheadversion WHERE profile_id=$1")
        .bind(profile_id).fetch_one(&mut *tx).await {
        Ok(v) => v + 1,
        Err(error) => { let _=tx.rollback().await; cleanup_staged(&staged).await; warn!(%error, "Letterhead version number lookup failed"); return storage_commit_error(); }
    };
    let final_paths = match promote_staged(&state, scope.business_id, profile_id, next_version, &staged).await {
        Ok(v) => v,
        Err(response) => { let _=tx.rollback().await; cleanup_staged(&staged).await; return response; }
    };
    cleanup_staged(&staged).await;
    let version_id = Uuid::new_v4();
    if let Err(error) = insert_version(&mut tx, version_id, profile_id, next_version, principal.user_id, &fields, &staged, &final_paths, &upload_request_id).await {
        let _=tx.rollback().await; cleanup_promoted(&final_paths).await; warn!(%error, "Letterhead replacement version insert failed"); return storage_commit_error();
    }
    if let Err(error) = sqlx::query("UPDATE documents_letterheadprofile SET current_version_id=$1,updated_by_id=$2,updated_at=NOW() WHERE id=$3 AND business_id=$4")
        .bind(version_id).bind(principal.user_id).bind(profile_id).bind(scope.business_id).execute(&mut *tx).await {
        let _=tx.rollback().await; cleanup_promoted(&final_paths).await; warn!(%error, "Letterhead current version promotion failed"); return storage_commit_error();
    }
    if let Err(error) = audit(&mut tx, principal.user_id, "business.letterhead.version_uploaded", profile_id, &request_id(&headers), json!({"business_id":scope.business_id,"version_id":version_id,"version":next_version,"filename":staged.original_filename,"checksum":staged.checksum})).await {
        let _=tx.rollback().await; cleanup_promoted(&final_paths).await; warn!(%error, "Letterhead version audit failed"); return storage_commit_error();
    }
    if let Err(error) = tx.commit().await { cleanup_promoted(&final_paths).await; warn!(%error, "Letterhead version commit failed"); return storage_commit_error(); }
    reload_library(&state, scope.business_id, true).await
}

pub(super) async fn calibrate_handler(
    State(state): State<AppState>,
    Extension(principal): Extension<Principal>,
    Path((business_id, profile_id, version_id)): Path<(Uuid, Uuid, Uuid)>,
    headers: HeaderMap,
    Json(payload): Json<CalibrationWrite>,
) -> Response {
    let scope = match business_scope(&state, &principal, business_id).await { Ok(v) => v, Err(r) => return r };
    if !scope.can_manage { return manage_forbidden(); }
    if payload.expected_calibration_revision < 0 {
        return api_error(StatusCode::BAD_REQUEST, "letterhead_calibration_revision_invalid", "Calibration revision must be zero or greater.");
    }

    let mut tx = match state.db.begin().await {
        Ok(value) => value,
        Err(error) => { warn!(%error, "Letterhead calibration transaction failed"); return storage_commit_error(); }
    };
    let row = match sqlx::query_as::<_, CalibrationRow>(
        r#"SELECT v.metadata,v.paper_size,v.orientation,v.page_mode,p.current_version_id,p.is_active,p.archived_at
           FROM documents_letterheadversion v
           JOIN documents_letterheadprofile p ON p.id=v.profile_id
           WHERE v.id=$1 AND v.profile_id=$2 AND p.business_id=$3
           FOR UPDATE OF v,p"#,
    ).bind(version_id).bind(profile_id).bind(scope.business_id).fetch_optional(&mut *tx).await {
        Ok(Some(value)) => value,
        Ok(None) => { let _ = tx.rollback().await; return api_error(StatusCode::NOT_FOUND, "letterhead_version_not_found", "Letterhead version was not found."); },
        Err(error) => { let _ = tx.rollback().await; warn!(%error, "Letterhead calibration lookup failed"); return storage_commit_error(); }
    };
    if !row.is_active || row.archived_at.is_some() {
        let _ = tx.rollback().await;
        return api_error(StatusCode::CONFLICT, "letterhead_calibration_archived", "Restore this letterhead before changing its calibration.");
    }
    if row.current_version_id != Some(version_id) {
        let _ = tx.rollback().await;
        return api_error(StatusCode::CONFLICT, "letterhead_calibration_stale_version", "Only the current letterhead version can be calibrated. Reload the library and edit the current version.");
    }
    let pinned_by_final_document = match sqlx::query_scalar::<_, bool>(
        r#"SELECT EXISTS(
            SELECT 1 FROM documents_documentoutputpreference
            WHERE letterhead_version_id=$1 AND locked_at IS NOT NULL
        )"#,
    )
    .bind(version_id)
    .fetch_one(&mut *tx)
    .await {
        Ok(value) => value,
        Err(error) => { let _ = tx.rollback().await; warn!(%error, "Letterhead historical pin lookup failed"); return storage_commit_error(); }
    };
    if pinned_by_final_document {
        let _ = tx.rollback().await;
        return api_error(
            StatusCode::CONFLICT,
            "letterhead_calibration_historical_version",
            "This letterhead version is frozen into an issued document. Upload a replacement version before changing calibration.",
        );
    }
    let current_revision = row.metadata.get("calibration_revision").and_then(Value::as_i64).unwrap_or(0).max(0);
    if current_revision != payload.expected_calibration_revision {
        let _ = tx.rollback().await;
        return api_error(StatusCode::CONFLICT, "letterhead_calibration_conflict", "This letterhead calibration changed in another session. Reload it before saving again.");
    }

    let first = match parse_margin_set(&payload.first_margins_mm, "First page") { Ok(value) => value, Err(response) => { let _=tx.rollback().await; return response; } };
    let continuation = match parse_margin_set(&payload.continuation_margins_mm, "Following pages") { Ok(value) => value, Err(response) => { let _=tx.rollback().await; return response; } };
    let (page_width_mm, page_height_mm) = match paper_dimensions_mm(&row.paper_size, &row.orientation) {
        Some(value) => value,
        None => { let _=tx.rollback().await; return api_error(StatusCode::SERVICE_UNAVAILABLE, "letterhead_paper_geometry_invalid", "Stored letterhead paper geometry is invalid."); }
    };
    if let Err(response) = validate_margin_geometry(&first, page_width_mm, page_height_mm, "First page") { let _=tx.rollback().await; return response; }
    if let Err(response) = validate_margin_geometry(&continuation, page_width_mm, page_height_mm, "Following pages") { let _=tx.rollback().await; return response; }

    let next_revision = current_revision.saturating_add(1);
    let calibrated_at = Utc::now().to_rfc3339();
    let mut metadata = if row.metadata.is_object() { row.metadata } else { json!({}) };
    if let Some(object) = metadata.as_object_mut() {
        object.insert("calibration_revision".into(), json!(next_revision));
        object.insert("calibrated_at".into(), json!(calibrated_at));
        object.insert("calibrated_by_id".into(), json!(principal.user_id));
        object.insert("calibration_policy".into(), json!("letterhead_safe_area_v1"));
        object.insert("calibration_page_mode".into(), json!(row.page_mode));
    }

    let result = sqlx::query(
        r#"UPDATE documents_letterheadversion SET
           first_top_mm=$1,first_right_mm=$2,first_bottom_mm=$3,first_left_mm=$4,
           continuation_top_mm=$5,continuation_right_mm=$6,continuation_bottom_mm=$7,continuation_left_mm=$8,
           metadata=$9,updated_at=NOW()
           WHERE id=$10 AND profile_id=$11"#,
    ).bind(first.top).bind(first.right).bind(first.bottom).bind(first.left)
        .bind(continuation.top).bind(continuation.right).bind(continuation.bottom).bind(continuation.left)
        .bind(metadata).bind(version_id).bind(profile_id).execute(&mut *tx).await;
    if let Err(error) = result {
        let _=tx.rollback().await;
        warn!(%error, "Letterhead calibration update failed");
        return storage_commit_error();
    }
    if let Err(error) = sqlx::query("UPDATE documents_letterheadprofile SET updated_by_id=$1,updated_at=NOW() WHERE id=$2 AND business_id=$3")
        .bind(principal.user_id).bind(profile_id).bind(scope.business_id).execute(&mut *tx).await {
        let _=tx.rollback().await;
        warn!(%error, "Letterhead calibration profile timestamp update failed");
        return storage_commit_error();
    }
    if let Err(error) = audit(
        &mut tx,
        principal.user_id,
        "business.letterhead.calibrated",
        profile_id,
        &request_id(&headers),
        json!({
            "business_id": scope.business_id,
            "version_id": version_id,
            "calibration_revision": next_revision,
            "paper_size": row.paper_size,
            "orientation": row.orientation,
            "first_margins_mm": margin_json(&first),
            "continuation_margins_mm": margin_json(&continuation),
        }),
    ).await {
        let _=tx.rollback().await;
        warn!(%error, "Letterhead calibration audit failed");
        return storage_commit_error();
    }
    if let Err(error) = tx.commit().await {
        warn!(%error, "Letterhead calibration commit failed");
        return storage_commit_error();
    }
    reload_library(&state, scope.business_id, true).await
}

pub(super) async fn archive_handler(
    State(state): State<AppState>, Extension(principal): Extension<Principal>, Path((business_id, profile_id)): Path<(Uuid, Uuid)>, headers: HeaderMap,
) -> Response {
    mutate_archive_state(&state, &principal, business_id, profile_id, true, &headers).await
}

pub(super) async fn restore_handler(
    State(state): State<AppState>, Extension(principal): Extension<Principal>, Path((business_id, profile_id)): Path<(Uuid, Uuid)>, headers: HeaderMap,
) -> Response {
    mutate_archive_state(&state, &principal, business_id, profile_id, false, &headers).await
}

async fn mutate_archive_state(state: &AppState, principal: &Principal, business_id: Uuid, profile_id: Uuid, archive: bool, headers: &HeaderMap) -> Response {
    let scope = match business_scope(state, principal, business_id).await { Ok(v) => v, Err(r) => return r };
    if !scope.can_manage { return manage_forbidden(); }
    let mut tx = match state.db.begin().await { Ok(v) => v, Err(error) => { warn!(%error, "Letterhead archive transaction failed"); return storage_commit_error(); } };
    let result = if archive {
        sqlx::query("UPDATE documents_letterheadprofile SET is_active=FALSE,archived_at=NOW(),updated_by_id=$1,updated_at=NOW() WHERE id=$2 AND business_id=$3 RETURNING id")
            .bind(principal.user_id).bind(profile_id).bind(scope.business_id).fetch_optional(&mut *tx).await
    } else {
        sqlx::query("UPDATE documents_letterheadprofile SET is_active=TRUE,archived_at=NULL,updated_by_id=$1,updated_at=NOW() WHERE id=$2 AND business_id=$3 RETURNING id")
            .bind(principal.user_id).bind(profile_id).bind(scope.business_id).fetch_optional(&mut *tx).await
    };
    match result {
        Ok(Some(_)) => {},
        Ok(None) => { let _=tx.rollback().await; return api_error(StatusCode::NOT_FOUND, "letterhead_not_found", "Letterhead profile was not found."); },
        Err(error) => { let _=tx.rollback().await; warn!(%error, "Letterhead archive state update failed"); return storage_commit_error(); }
    }
    if archive {
        if let Err(error) = sqlx::query("DELETE FROM documents_letterheaddefault WHERE business_id=$1 AND profile_id=$2").bind(scope.business_id).bind(profile_id).execute(&mut *tx).await {
            let _=tx.rollback().await; warn!(%error, "Letterhead default cleanup failed"); return storage_commit_error();
        }
    }
    let action = if archive { "business.letterhead.archived" } else { "business.letterhead.restored" };
    if let Err(error) = audit(&mut tx, principal.user_id, action, profile_id, &request_id(headers), json!({"business_id":scope.business_id})).await {
        let _=tx.rollback().await; warn!(%error, "Letterhead lifecycle audit failed"); return storage_commit_error();
    }
    if let Err(error) = tx.commit().await { warn!(%error, "Letterhead lifecycle commit failed"); return storage_commit_error(); }
    reload_library(state, scope.business_id, true).await
}

pub(super) async fn set_default_handler(
    State(state): State<AppState>, Extension(principal): Extension<Principal>, Path(business_id): Path<Uuid>, headers: HeaderMap, Json(payload): Json<DefaultWrite>,
) -> Response {
    let scope = match business_scope(&state, &principal, business_id).await { Ok(v) => v, Err(r) => return r };
    if !scope.can_manage { return manage_forbidden(); }
    let active = sqlx::query_scalar::<_, bool>("SELECT EXISTS(SELECT 1 FROM documents_letterheadprofile WHERE id=$1 AND business_id=$2 AND is_active=TRUE AND archived_at IS NULL AND current_version_id IS NOT NULL)")
        .bind(payload.profile_id).bind(scope.business_id).fetch_one(&state.db).await;
    match active { Ok(true) => {}, Ok(false) => return api_error(StatusCode::BAD_REQUEST, "letterhead_default_invalid", "Only an active letterhead with a current version can be selected as a default."), Err(error) => { warn!(%error, "Letterhead default eligibility lookup failed"); return storage_commit_error(); } }
    let definition_id = match resolve_definition_id(&state, payload.definition_code.as_deref()).await { Ok(v) => v, Err(r) => return r };
    let mut tx = match state.db.begin().await { Ok(v) => v, Err(error) => { warn!(%error, "Letterhead default transaction failed"); return storage_commit_error(); } };
    let existing_id = if let Some(definition_id) = definition_id {
        sqlx::query_scalar::<_, Uuid>("SELECT id FROM documents_letterheaddefault WHERE business_id=$1 AND definition_id=$2 FOR UPDATE")
            .bind(scope.business_id).bind(definition_id).fetch_optional(&mut *tx).await
    } else {
        sqlx::query_scalar::<_, Uuid>("SELECT id FROM documents_letterheaddefault WHERE business_id=$1 AND definition_id IS NULL FOR UPDATE")
            .bind(scope.business_id).fetch_optional(&mut *tx).await
    };
    let existing_id = match existing_id { Ok(v) => v, Err(error) => { let _=tx.rollback().await; warn!(%error, "Letterhead default lookup failed"); return storage_commit_error(); } };
    let result = if let Some(id) = existing_id {
        sqlx::query("UPDATE documents_letterheaddefault SET profile_id=$1,updated_by_id=$2,updated_at=NOW(),metadata=$3 WHERE id=$4")
            .bind(payload.profile_id).bind(principal.user_id).bind(json!({"runtime_owner":"rust"})).bind(id).execute(&mut *tx).await
    } else {
        sqlx::query("INSERT INTO documents_letterheaddefault (id,created_at,updated_at,business_id,definition_id,profile_id,created_by_id,updated_by_id,metadata) VALUES($1,NOW(),NOW(),$2,$3,$4,$5,$5,$6)")
            .bind(Uuid::new_v4()).bind(scope.business_id).bind(definition_id).bind(payload.profile_id).bind(principal.user_id).bind(json!({"runtime_owner":"rust"})).execute(&mut *tx).await
    };
    if let Err(error) = result { let _=tx.rollback().await; warn!(%error, "Letterhead default write failed"); return storage_commit_error(); }
    if let Err(error) = audit(&mut tx, principal.user_id, "business.letterhead.default_set", payload.profile_id, &request_id(&headers), json!({"business_id":scope.business_id,"definition_code":payload.definition_code})).await {
        let _=tx.rollback().await; warn!(%error, "Letterhead default audit failed"); return storage_commit_error();
    }
    if let Err(error) = tx.commit().await { warn!(%error, "Letterhead default commit failed"); return storage_commit_error(); }
    reload_library(&state, scope.business_id, true).await
}

pub(super) async fn clear_default_handler(
    State(state): State<AppState>, Extension(principal): Extension<Principal>, Path(business_id): Path<Uuid>, headers: HeaderMap, axum::extract::Query(query): axum::extract::Query<DefaultQuery>,
) -> Response {
    let scope = match business_scope(&state, &principal, business_id).await { Ok(v) => v, Err(r) => return r };
    if !scope.can_manage { return manage_forbidden(); }
    let definition_id = match resolve_definition_id(&state, query.definition_code.as_deref()).await { Ok(v) => v, Err(r) => return r };
    let mut tx=match state.db.begin().await {Ok(v)=>v,Err(error)=>{warn!(%error,"Letterhead default clear transaction failed");return storage_commit_error();}};
    let result = if let Some(definition_id) = definition_id {
        sqlx::query("DELETE FROM documents_letterheaddefault WHERE business_id=$1 AND definition_id=$2").bind(scope.business_id).bind(definition_id).execute(&mut *tx).await
    } else {
        sqlx::query("DELETE FROM documents_letterheaddefault WHERE business_id=$1 AND definition_id IS NULL").bind(scope.business_id).execute(&mut *tx).await
    };
    if let Err(error) = result { let _=tx.rollback().await; warn!(%error, "Letterhead default clear failed"); return storage_commit_error(); }
    if let Err(error)=audit(&mut tx, principal.user_id, "business.letterhead.default_cleared", scope.business_id, &request_id(&headers), json!({"definition_code":query.definition_code})).await {
        let _=tx.rollback().await; warn!(%error,"Letterhead default clear audit failed"); return storage_commit_error();
    }
    if let Err(error)=tx.commit().await {warn!(%error,"Letterhead default clear commit failed");return storage_commit_error();}
    reload_library(&state, scope.business_id, true).await
}

pub(super) async fn asset_handler(
    State(state): State<AppState>, Extension(principal): Extension<Principal>, Path((business_id, profile_id, version_id, asset)): Path<(Uuid, Uuid, Uuid, String)>,
) -> Response {
    let scope = match business_scope(&state, &principal, business_id).await { Ok(v) => v, Err(r) => return r };
    let row = match sqlx::query_as::<_, VersionRow>(&(VERSION_SELECT.to_owned() + " WHERE v.id=$1 AND v.profile_id=$2 AND p.business_id=$3"))
        .bind(version_id).bind(profile_id).bind(scope.business_id).fetch_optional(&state.db).await {
        Ok(Some(value)) => value,
        Ok(None) => return api_error(StatusCode::NOT_FOUND, "letterhead_asset_not_found", "Letterhead asset was not found."),
        Err(error) => { warn!(%error, "Letterhead asset lookup failed"); return storage_commit_error(); }
    };
    let (relative, mime) = match asset.as_str() {
        "preview" if !row.preview_file.trim().is_empty() => (row.preview_file.as_str(), "image/png"),
        "preview" | "source" => (row.source_file.as_str(), row.source_mime_type.as_str()),
        _ => return api_error(StatusCode::NOT_FOUND, "letterhead_asset_not_found", "Letterhead asset was not found."),
    };
    let path = match resolve_media_path(&state.media_root, relative).await { Ok(v) => v, Err(r) => return r };
    let bytes = match tokio::fs::read(&path).await { Ok(v) => v, Err(_) => return api_error(StatusCode::NOT_FOUND, "letterhead_asset_missing", "Stored letterhead asset is unavailable.") };
    if bytes.is_empty() { return api_error(StatusCode::SERVICE_UNAVAILABLE, "letterhead_asset_integrity_failed", "Stored letterhead asset failed integrity verification."); }
    if relative == row.source_file && hex_digest(&bytes) != row.checksum { return api_error(StatusCode::SERVICE_UNAVAILABLE, "letterhead_asset_integrity_failed", "Stored letterhead asset failed integrity verification."); }
    let mut response = Body::from(bytes).into_response();
    if let Ok(value) = HeaderValue::from_str(mime) { response.headers_mut().insert(header::CONTENT_TYPE, value); }
    let filename = header_safe_filename(if asset == "preview" && !row.preview_file.trim().is_empty() { "letterhead-preview.png" } else { &row.original_filename });
    if let Ok(value) = HeaderValue::from_str(&format!("inline; filename=\"{filename}\"")) { response.headers_mut().insert(header::CONTENT_DISPOSITION, value); }
    response.headers_mut().insert(header::CACHE_CONTROL, HeaderValue::from_static("private, no-store"));
    response.headers_mut().insert("x-content-type-options", HeaderValue::from_static("nosniff"));
    response.headers_mut().insert("content-security-policy", HeaderValue::from_static("sandbox; default-src 'none'; img-src 'self' data: blob:; style-src 'unsafe-inline'"));
    response
}

const VERSION_SELECT: &str = r#"SELECT v.id,v.profile_id,v.version::int AS version,v.status,v.source_file,v.render_file,v.preview_file,
       v.original_filename,v.source_mime_type,v.source_size_bytes::bigint AS source_size_bytes,v.checksum,v.paper_size,v.orientation,v.page_mode,
       v.page_count::smallint AS page_count,v.first_page_index::smallint AS first_page_index,v.continuation_page_index::smallint AS continuation_page_index,
       v.first_top_mm,v.first_right_mm,v.first_bottom_mm,v.first_left_mm,v.continuation_top_mm,v.continuation_right_mm,v.continuation_bottom_mm,v.continuation_left_mm,
       v.metadata,v.created_at,v.updated_at
FROM documents_letterheadversion v JOIN documents_letterheadprofile p ON p.id=v.profile_id"#;

async fn build_library(state: &AppState, business_id: Uuid, can_manage: bool) -> Result<LetterheadLibraryView, sqlx::Error> {
    let profiles = sqlx::query_as::<_, ProfileRow>(
        r#"SELECT id,business_id,name,description,locale,is_active,archived_at,current_version_id,created_at,updated_at
           FROM documents_letterheadprofile WHERE business_id=$1 ORDER BY (archived_at IS NOT NULL),LOWER(name),updated_at DESC"#,
    ).bind(business_id).fetch_all(&state.db).await?;
    let versions = sqlx::query_as::<_, VersionRow>(&(VERSION_SELECT.to_owned() + " WHERE p.business_id=$1 ORDER BY v.profile_id,v.version DESC"))
        .bind(business_id).fetch_all(&state.db).await?;
    let defaults = sqlx::query_as::<_, DefaultRow>(
        r#"SELECT d.id,d.definition_id,def.code AS definition_code,d.profile_id
           FROM documents_letterheaddefault d LEFT JOIN documents_documentdefinition def ON def.id=d.definition_id
           WHERE d.business_id=$1"#,
    ).bind(business_id).fetch_all(&state.db).await?;
    let business_default_profile_id = defaults.iter().find(|d| d.definition_id.is_none()).map(|d| d.profile_id);
    let mut output = Vec::with_capacity(profiles.len());
    for profile in profiles {
        let version_views = versions.iter().filter(|v| v.profile_id == profile.id).map(|v| v.as_view(business_id)).collect::<Vec<_>>();
        let current_version = profile.current_version_id.and_then(|id| version_views.iter().find(|v| v.id == id).cloned());
        let default_definition_codes = defaults.iter().filter(|d| d.profile_id == profile.id).filter_map(|d| d.definition_code.clone()).collect::<Vec<_>>();
        output.push(LetterheadProfileView {
            id: profile.id,
            name: profile.name,
            description: profile.description,
            locale: profile.locale,
            is_active: profile.is_active,
            archived_at: profile.archived_at,
            current_version_id: profile.current_version_id,
            is_business_default: business_default_profile_id == Some(profile.id),
            default_definition_codes,
            current_version,
            versions: version_views,
            created_at: profile.created_at,
            updated_at: profile.updated_at,
        });
    }
    Ok(LetterheadLibraryView {
        business_id,
        can_manage,
        business_default_profile_id,
        profiles: output,
        upload_policy: UploadPolicyView {
            allowed_extensions: vec!["pdf", "png", "jpg", "jpeg", "webp"],
            max_file_size_bytes: effective_upload_limit_bytes(state),
            max_file_size_mb: (effective_upload_limit_bytes(state) + (1024 * 1024 - 1)) / (1024 * 1024),
            max_pdf_pages: LETTERHEAD_MAX_PDF_PAGES,
            max_image_edge_px: LETTERHEAD_MAX_IMAGE_EDGE,
            supported_page_modes: vec!["single", "first_continuation"],
        },
    })
}

async fn business_scope(state: &AppState, principal: &Principal, business_id: Uuid) -> Result<BusinessScope, Response> {
    let selected = business_id.to_string();
    let business = resolve_business(&state.db, principal, Some(&selected)).await.map_err(business_error_response)?;
    let resolved = Uuid::parse_str(&business.business_id).map_err(|_| api_error(StatusCode::SERVICE_UNAVAILABLE, "letterhead_business_scope_invalid", "Resolved business scope is invalid."))?;
    if resolved != business_id { return Err(api_error(StatusCode::FORBIDDEN, "letterhead_business_scope_mismatch", "Letterhead business scope does not match the active business.")); }
    let owner_id = sqlx::query_scalar::<_, i64>("SELECT owner_id FROM documents_businessaccount WHERE id=$1 AND is_active=TRUE")
        .bind(business_id).fetch_optional(&state.db).await.map_err(|error| { warn!(%error, "Letterhead owner lookup failed"); storage_commit_error() })?
        .ok_or_else(|| api_error(StatusCode::NOT_FOUND, "business_not_found", "Business was not found."))?;
    Ok(BusinessScope { business_id, can_manage: owner_id == principal.user_id || principal.is_superuser })
}

fn manage_forbidden() -> Response {
    api_error(StatusCode::FORBIDDEN, "letterhead_manage_forbidden", "Only the business owner or an authorized platform administrator can manage business letterheads.")
}

async fn stage_upload(state: &AppState, multipart: &mut Multipart, require_name: bool) -> Result<(UploadFields, StagedUpload), Response> {
    stage_upload_at(&state.media_root, effective_upload_limit_bytes(state), multipart, require_name).await
}

// Create each component privately, including intermediate business/profile
// directories. The deployment-owned parent supplies shared GID 1000 via setgid.
async fn private_letterhead_directory(media_root: &FsPath, relative: &FsPath) -> std::io::Result<PathBuf> {
    let mut path = media_root.join("documents");
    let metadata = tokio::fs::symlink_metadata(&path).await?;
    if !metadata.is_dir() || metadata.file_type().is_symlink() {
        return Err(std::io::Error::other("document storage is not a real directory"));
    }
    for component in std::iter::once(Component::Normal(std::ffi::OsStr::new("letterheads"))).chain(relative.components()) {
        let Component::Normal(name) = component else { return Err(std::io::Error::other("invalid letterhead directory")); };
        path.push(name);
        match tokio::fs::create_dir(&path).await {
            Ok(()) => {
                #[cfg(unix)] {
                    use std::os::unix::fs::PermissionsExt;
                    tokio::fs::set_permissions(&path, std::fs::Permissions::from_mode(0o2770)).await?;
                }
            }
            Err(error) if error.kind() == std::io::ErrorKind::AlreadyExists => {
                let metadata = tokio::fs::symlink_metadata(&path).await?;
                if !metadata.is_dir() || metadata.file_type().is_symlink() {
                    return Err(std::io::Error::other("letterhead storage is not a real directory"));
                }
            }
            Err(error) => return Err(error),
        }
    }
    Ok(path)
}

async fn stage_upload_at(media_root: &FsPath, upload_limit: i64, multipart: &mut Multipart, require_name: bool) -> Result<(UploadFields, StagedUpload), Response> {
    let staging_root = private_letterhead_directory(media_root, FsPath::new(".staging")).await.map_err(|error| {
        warn!(%error, "Letterhead staging directory creation failed");
        api_error(StatusCode::SERVICE_UNAVAILABLE, "letterhead_storage_unavailable", "Letterhead storage is temporarily unavailable.")
    })?;
    let mut fields = UploadFields::default();
    if !require_name { fields.paper_size.clear(); fields.orientation.clear(); fields.page_mode.clear(); }
    let mut file_path: Option<PathBuf> = None;
    let mut original_filename = String::new();
    let mut declared_mime = String::new();
    let mut size_bytes = 0_i64;
    let mut hasher = Sha256::new();

    loop {
        let mut field = match multipart.next_field().await {
            Ok(Some(value)) => value,
            Ok(None) => break,
            Err(error) => { if let Some(path)=&file_path { let _=tokio::fs::remove_file(path).await; } return Err(api_error(StatusCode::BAD_REQUEST, "letterhead_upload_invalid", &error.to_string())); }
        };
        let field_name = field.name().unwrap_or("").to_owned();
        if field_name != "file" {
            let text = field.text().await.map_err(|error| api_error(StatusCode::BAD_REQUEST, "letterhead_upload_invalid", &error.to_string()))?;
            match field_name.as_str() {
                "name" => fields.name = text,
                "description" => fields.description = text,
                "locale" => fields.locale = text,
                "paper_size" => fields.paper_size = text,
                "orientation" => fields.orientation = text,
                "page_mode" => fields.page_mode = text,
                _ => {}
            }
            continue;
        }
        if file_path.is_some() { if let Some(path)=&file_path { let _=tokio::fs::remove_file(path).await; } return Err(api_error(StatusCode::BAD_REQUEST, "letterhead_single_file_required", "Upload exactly one letterhead file per request.")); }
        original_filename = field.file_name().unwrap_or("letterhead.bin").trim().to_owned();
        declared_mime = field.content_type().unwrap_or("application/octet-stream").trim().to_ascii_lowercase();
        let safe_name = safe_upload_name(&original_filename);
        let extension = FsPath::new(&safe_name).extension().and_then(|v| v.to_str()).unwrap_or("").to_ascii_lowercase();
        if !matches!(extension.as_str(), "pdf"|"png"|"jpg"|"jpeg"|"webp") { return Err(api_error(StatusCode::BAD_REQUEST, "letterhead_extension_not_allowed", "Letterhead must be PDF, PNG, JPG/JPEG, or WebP.")); }
        if !matches!(declared_mime.as_str(), "application/pdf"|"image/png"|"image/jpeg"|"image/jpg"|"image/webp"|"application/octet-stream") {
            return Err(api_error(StatusCode::BAD_REQUEST, "letterhead_mime_not_allowed", "Letterhead content type is not allowed."));
        }
        let temp = staging_root.join(format!("{}.upload", Uuid::new_v4().simple()));
        let mut output = tokio::fs::OpenOptions::new().create_new(true).write(true).open(&temp).await
            .map_err(|error| {
                warn!(%error, "Letterhead staging file creation failed");
                api_error(StatusCode::SERVICE_UNAVAILABLE, "letterhead_storage_unavailable", "Letterhead storage is temporarily unavailable.")
            })?;
        #[cfg(unix)] {
            use std::os::unix::fs::PermissionsExt;
            if let Err(error) = tokio::fs::set_permissions(&temp, std::fs::Permissions::from_mode(0o660)).await {
                let _ = tokio::fs::remove_file(&temp).await;
                warn!(%error, "Letterhead private file permissions failed");
                return Err(api_error(StatusCode::SERVICE_UNAVAILABLE, "letterhead_storage_unavailable", "Letterhead storage is temporarily unavailable."));
            }
        }
        loop {
            let chunk = match field.chunk().await {
                Ok(Some(value)) => value,
                Ok(None) => break,
                Err(error) => { let _=tokio::fs::remove_file(&temp).await; return Err(api_error(StatusCode::BAD_REQUEST, "letterhead_upload_invalid", &error.to_string())); }
            };
            size_bytes = size_bytes.checked_add(chunk.len() as i64).ok_or_else(|| api_error(StatusCode::PAYLOAD_TOO_LARGE, "letterhead_too_large", "Letterhead size is invalid."))?;
            let effective_limit = upload_limit;
            if size_bytes > effective_limit { let _=tokio::fs::remove_file(&temp).await; return Err(api_error_detail(StatusCode::PAYLOAD_TOO_LARGE, "letterhead_too_large", format!("Letterhead files are limited to {} MB.", effective_limit / (1024*1024)))); }
            hasher.update(&chunk);
            if let Err(error)=output.write_all(&chunk).await { let _=tokio::fs::remove_file(&temp).await; warn!(%error, "Letterhead staging write failed"); return Err(api_error(StatusCode::SERVICE_UNAVAILABLE, "letterhead_storage_unavailable", "Letterhead storage is temporarily unavailable.")); }
        }
        if size_bytes <= 0 { let _=tokio::fs::remove_file(&temp).await; return Err(api_error(StatusCode::BAD_REQUEST, "letterhead_empty", "Empty letterhead files are not accepted.")); }
        if let Err(error)=output.flush().await { let _=tokio::fs::remove_file(&temp).await; warn!(%error, "Letterhead staging flush failed"); return Err(api_error(StatusCode::SERVICE_UNAVAILABLE, "letterhead_storage_unavailable", "Letterhead storage is temporarily unavailable.")); }
        file_path = Some(temp);
    }
    if require_name && fields.name.trim().is_empty() { if let Some(path)=&file_path { let _=tokio::fs::remove_file(path).await; } return Err(api_error(StatusCode::BAD_REQUEST, "letterhead_name_required", "Letterhead name is required.")); }
    let temp_path = file_path.ok_or_else(|| api_error(StatusCode::BAD_REQUEST, "letterhead_file_required", "Choose a letterhead file to upload."))?;
    let safe_name = safe_upload_name(&original_filename);
    let extension = FsPath::new(&safe_name).extension().and_then(|v| v.to_str()).unwrap_or("").to_ascii_lowercase();
    let bytes = tokio::fs::read(&temp_path).await.map_err(|error| {
        warn!(%error, "Letterhead staged source read failed");
        api_error(StatusCode::SERVICE_UNAVAILABLE, "letterhead_storage_unavailable", "Letterhead storage is temporarily unavailable.")
    })?;
    let validation = match validate_source_bytes(&bytes, &extension, &declared_mime) {
        Ok(value) => value,
        Err(response) => { let _=tokio::fs::remove_file(&temp_path).await; return Err(response); }
    };
    let preview_temp_path = match make_image_preview(&staging_root, &bytes, validation.image_format) {
        Ok(value) => value,
        Err(response) => { let _=tokio::fs::remove_file(&temp_path).await; return Err(response); }
    };
    Ok((fields, StagedUpload {
        temp_path,
        original_filename: safe_name,
        extension: validation.extension,
        mime_type: validation.mime_type,
        declared_mime_type: declared_mime,
        size_bytes,
        checksum: hasher.finalize().iter().map(|byte| format!("{byte:02x}")).collect(),
        page_count: validation.page_count,
        image_width_px: validation.image_width_px,
        image_height_px: validation.image_height_px,
        preview_temp_path,
    }))
}

struct SourceValidation {
    extension: String,
    mime_type: String,
    page_count: usize,
    image_width_px: Option<u32>,
    image_height_px: Option<u32>,
    image_format: Option<ImageFormat>,
}

fn validate_source_bytes(bytes: &[u8], extension: &str, declared_mime: &str) -> Result<SourceValidation, Response> {
    if bytes.starts_with(b"%PDF-") {
        if extension != "pdf" { return Err(api_error(StatusCode::BAD_REQUEST, "letterhead_content_mismatch", "Letterhead extension does not match its PDF content.")); }
        if declared_mime != "application/octet-stream" && declared_mime != "application/pdf" { return Err(api_error(StatusCode::BAD_REQUEST, "letterhead_content_mismatch", "Letterhead MIME type does not match its PDF content.")); }
        let document = PdfDocument::load_mem_with_options(bytes, PdfLoadOptions::with_max_decompressed_size(LETTERHEAD_MAX_PDF_DECOMPRESSED_STREAM_BYTES)).map_err(|_| api_error(StatusCode::BAD_REQUEST, "letterhead_pdf_invalid", "The uploaded PDF is malformed, unsupported, or exceeds safe decompression limits."))?;
        let pages = document.get_pages().len();
        if pages == 0 || pages > LETTERHEAD_MAX_PDF_PAGES { return Err(api_error_detail(StatusCode::BAD_REQUEST, "letterhead_pdf_page_count_invalid", format!("Letterhead PDFs must contain 1 or {} pages.", LETTERHEAD_MAX_PDF_PAGES))); }
        for token in [b"/Encrypt".as_slice(), b"/JavaScript".as_slice(), b"/JS".as_slice(), b"/Launch".as_slice(), b"/OpenAction".as_slice(), b"/EmbeddedFile".as_slice(), b"/RichMedia".as_slice(), b"/SubmitForm".as_slice(), b"/ImportData".as_slice(), b"/XFA".as_slice()] {
            if find_bytes(bytes, token) { return Err(api_error(StatusCode::BAD_REQUEST, "letterhead_pdf_active_content_rejected", "PDF letterheads containing encryption, scripts, embedded files, forms, launch actions, or other active content are not accepted.")); }
        }
        return Ok(SourceValidation { extension: "pdf".into(), mime_type: "application/pdf".into(), page_count: pages, image_width_px: None, image_height_px: None, image_format: None });
    }
    let guessed = image::guess_format(bytes).map_err(|_| api_error(StatusCode::BAD_REQUEST, "letterhead_image_invalid", "Letterhead image bytes are not a supported PNG, JPEG, or WebP image."))?;
    let (mime, normalized_ext) = match guessed {
        ImageFormat::Png => ("image/png", "png"),
        ImageFormat::Jpeg => ("image/jpeg", "jpg"),
        ImageFormat::WebP => ("image/webp", "webp"),
        _ => return Err(api_error(StatusCode::BAD_REQUEST, "letterhead_image_format_not_allowed", "Only PNG, JPEG, and WebP images are accepted as image letterheads.")),
    };
    let extension_matches = match normalized_ext { "jpg" => matches!(extension, "jpg"|"jpeg"), other => extension == other };
    if !extension_matches { return Err(api_error(StatusCode::BAD_REQUEST, "letterhead_content_mismatch", "Letterhead extension does not match its image content.")); }
    if declared_mime != "application/octet-stream" && !(mime == "image/jpeg" && declared_mime == "image/jpg") && declared_mime != mime {
        return Err(api_error(StatusCode::BAD_REQUEST, "letterhead_content_mismatch", "Letterhead MIME type does not match its image content."));
    }
    let image = image::load_from_memory_with_format(bytes, guessed).map_err(|_| api_error(StatusCode::BAD_REQUEST, "letterhead_image_invalid", "Letterhead image could not be decoded safely."))?;
    let (width, height) = (image.width(), image.height());
    if width == 0 || height == 0 || width > LETTERHEAD_MAX_IMAGE_EDGE || height > LETTERHEAD_MAX_IMAGE_EDGE || u64::from(width)*u64::from(height) > LETTERHEAD_MAX_IMAGE_PIXELS {
        return Err(api_error_detail(StatusCode::BAD_REQUEST, "letterhead_image_dimensions_invalid", format!("Letterhead images must be at most {LETTERHEAD_MAX_IMAGE_EDGE}px on each edge and within the supported pixel limit.")));
    }
    Ok(SourceValidation { extension: normalized_ext.into(), mime_type: mime.into(), page_count: 1, image_width_px: Some(width), image_height_px: Some(height), image_format: Some(guessed) })
}

fn make_image_preview(staging_root: &FsPath, bytes: &[u8], format: Option<ImageFormat>) -> Result<Option<PathBuf>, Response> {
    let Some(format) = format else { return Ok(None); };
    let image = image::load_from_memory_with_format(bytes, format).map_err(|_| api_error(StatusCode::BAD_REQUEST, "letterhead_image_invalid", "Letterhead image could not be decoded safely."))?;
    let thumb: DynamicImage = image.thumbnail(900, 1200);
    let path = staging_root.join(format!("{}.preview.png", Uuid::new_v4().simple()));
    thumb.save_with_format(&path, ImageFormat::Png).map_err(|error| {
        warn!(%error, "Letterhead image preview write failed");
        api_error(StatusCode::SERVICE_UNAVAILABLE, "letterhead_preview_failed", "Letterhead preview could not be generated safely.")
    })?;
    #[cfg(unix)] {
        use std::os::unix::fs::PermissionsExt;
        std::fs::set_permissions(&path, std::fs::Permissions::from_mode(0o660)).map_err(|_| api_error(StatusCode::SERVICE_UNAVAILABLE, "letterhead_preview_failed", "Letterhead preview could not be stored privately."))?;
    }
    Ok(Some(path))
}

struct PromotedPaths { source_relative: String, source_absolute: PathBuf, preview_relative: String, preview_absolute: Option<PathBuf> }

async fn promote_staged(state: &AppState, business_id: Uuid, profile_id: Uuid, version: i32, staged: &StagedUpload) -> Result<PromotedPaths, Response> {
    promote_staged_at(&state.media_root, business_id, profile_id, version, staged).await
}

async fn promote_staged_at(media_root: &FsPath, business_id: Uuid, profile_id: Uuid, version: i32, staged: &StagedUpload) -> Result<PromotedPaths, Response> {
    let relative = PathBuf::from(business_id.to_string()).join(profile_id.to_string()).join(format!("v{version}"));
    let dir = private_letterhead_directory(media_root, &relative).await.map_err(|error| {
        warn!(%error, "Letterhead version directory creation failed");
        api_error(StatusCode::SERVICE_UNAVAILABLE, "letterhead_storage_unavailable", "Letterhead storage is temporarily unavailable.")
    })?;
    let source_name = format!("source.{}", staged.extension);
    let source_absolute = dir.join(&source_name);
    tokio::fs::rename(&staged.temp_path, &source_absolute).await.map_err(|error| {
        warn!(%error, "Letterhead source promotion failed");
        api_error(StatusCode::SERVICE_UNAVAILABLE, "letterhead_storage_unavailable", "Letterhead storage is temporarily unavailable.")
    })?;
    #[cfg(unix)] { use std::os::unix::fs::PermissionsExt; let _=tokio::fs::set_permissions(&source_absolute, std::fs::Permissions::from_mode(0o660)).await; }
    let source_relative = relative_media_path(media_root, &source_absolute)?;
    let mut preview_absolute = None;
    let mut preview_relative = String::new();
    if let Some(temp_preview) = &staged.preview_temp_path {
        let target = dir.join("preview.png");
        if let Err(error) = tokio::fs::rename(temp_preview, &target).await { let _=tokio::fs::remove_file(&source_absolute).await; warn!(%error, "Letterhead preview promotion failed"); return Err(api_error(StatusCode::SERVICE_UNAVAILABLE, "letterhead_storage_unavailable", "Letterhead storage is temporarily unavailable.")); }
        #[cfg(unix)] { use std::os::unix::fs::PermissionsExt; let _=tokio::fs::set_permissions(&target, std::fs::Permissions::from_mode(0o660)).await; }
        preview_relative = relative_media_path(media_root, &target)?;
        preview_absolute = Some(target);
    }
    Ok(PromotedPaths { source_relative, source_absolute, preview_relative, preview_absolute })
}

pub(super) async fn probe_storage(media_root: &FsPath) -> Result<(), String> {
    if !media_root.is_absolute() { return Err("RUNTIME_MEDIA_ROOT must be absolute".into()); }
    let staging = private_letterhead_directory(media_root, FsPath::new(".staging")).await.map_err(|error| error.to_string())?;
    let probe_name = format!(".storage-probe-{}", Uuid::new_v4().simple());
    let directory = private_letterhead_directory(media_root, FsPath::new(&probe_name)).await.map_err(|error| error.to_string())?;
    let source = staging.join(format!("{probe_name}.upload"));
    let target = directory.join("source.pdf");
    let result = async {
        let mut file = tokio::fs::OpenOptions::new().create_new(true).write(true).open(&source).await?;
        #[cfg(unix)] {
            use std::os::unix::fs::PermissionsExt;
            tokio::fs::set_permissions(&source, std::fs::Permissions::from_mode(0o660)).await?;
        }
        file.write_all(b"private letterhead storage probe").await?;
        file.flush().await?;
        drop(file);
        tokio::fs::rename(&source, &target).await?;
        if tokio::fs::read(&target).await? != b"private letterhead storage probe" {
            return Err(std::io::Error::other("letterhead storage readback failed"));
        }
        tokio::fs::remove_file(&target).await?;
        tokio::fs::remove_dir(&directory).await
    }.await;
    if result.is_err() {
        let _ = tokio::fs::remove_file(&source).await;
        let _ = tokio::fs::remove_file(&target).await;
        let _ = tokio::fs::remove_dir(&directory).await;
    }
    result.map_err(|error| error.to_string())
}

async fn insert_version(
    tx: &mut Transaction<'_, Postgres>, version_id: Uuid, profile_id: Uuid, version: i32, actor_id: i64,
    fields: &UploadFields, staged: &StagedUpload, paths: &PromotedPaths, request_id: &str,
) -> Result<(), sqlx::Error> {
    let continuation_index: Option<i16> = if normalize_page_mode(&fields.page_mode) == "first_continuation" { Some(2) } else { None };
    let metadata = json!({
        "runtime_owner":"rust",
        "security_checked":true,
        "normalized_render_asset":false,
        "declared_mime_type":staged.declared_mime_type,
        "image_width_px":staged.image_width_px,
        "image_height_px":staged.image_height_px,
        "upload_request_id":request_id,
        "source_policy":"letterhead_upload_v1"
    });
    sqlx::query(
        r#"INSERT INTO documents_letterheadversion
           (id,created_at,updated_at,profile_id,version,status,source_file,render_file,preview_file,original_filename,source_mime_type,source_size_bytes,checksum,
            paper_size,orientation,page_mode,page_count,first_page_index,continuation_page_index,
            first_top_mm,first_right_mm,first_bottom_mm,first_left_mm,continuation_top_mm,continuation_right_mm,continuation_bottom_mm,continuation_left_mm,created_by_id,metadata)
           VALUES($1,NOW(),NOW(),$2,$3,'ready',$4,$4,$5,$6,$7,$8,$9,$10,$11,$12,$13,1,$14,35.00,12.00,20.00,12.00,20.00,12.00,20.00,12.00,$15,$16)"#,
    ).bind(version_id).bind(profile_id).bind(version).bind(&paths.source_relative).bind(&paths.preview_relative)
        .bind(&staged.original_filename).bind(&staged.mime_type).bind(staged.size_bytes).bind(&staged.checksum)
        .bind(normalize_paper_size(&fields.paper_size)).bind(normalize_orientation(&fields.orientation)).bind(normalize_page_mode(&fields.page_mode))
        .bind(i16::try_from(staged.page_count).unwrap_or(1)).bind(continuation_index).bind(actor_id).bind(metadata).execute(&mut **tx).await?;
    Ok(())
}

async fn current_profile_version(state: &AppState, business_id: Uuid, profile_id: Uuid) -> Result<Option<VersionRow>, sqlx::Error> {
    sqlx::query_as::<_, VersionRow>(&(VERSION_SELECT.to_owned() + " WHERE p.id=$1 AND p.business_id=$2 AND p.is_active=TRUE AND p.archived_at IS NULL AND v.id=p.current_version_id"))
        .bind(profile_id).bind(business_id).fetch_optional(&state.db).await
}

async fn resolve_definition_id(state: &AppState, code: Option<&str>) -> Result<Option<Uuid>, Response> {
    let Some(code) = code.map(str::trim).filter(|v| !v.is_empty()) else { return Ok(None); };
    let id = sqlx::query_scalar::<_, Uuid>("SELECT id FROM documents_documentdefinition WHERE code=$1 AND is_enabled=TRUE")
        .bind(code).fetch_optional(&state.db).await.map_err(|error| { warn!(%error, "Letterhead document definition lookup failed"); storage_commit_error() })?;
    id.map(Some).ok_or_else(|| api_error(StatusCode::BAD_REQUEST, "letterhead_definition_invalid", "Document definition is not available for letterhead defaults."))
}

async fn audit(tx: &mut Transaction<'_, Postgres>, actor_id: i64, action: &str, target_id: Uuid, request_id: &str, payload: Value) -> Result<(), sqlx::Error> {
    sqlx::query(
        r#"INSERT INTO audits_auditevent (id,created_at,updated_at,actor_id,action,target_type,target_id,payload,request_id,ip_address,user_agent)
           VALUES($1,NOW(),NOW(),$2,$3,'letterhead_profile',$4,$5,$6,NULL,'')"#,
    ).bind(Uuid::new_v4()).bind(actor_id).bind(action).bind(target_id.to_string()).bind(payload).bind(audit_request_id(request_id)).execute(&mut **tx).await?;
    Ok(())
}

fn request_id(headers: &HeaderMap) -> String { headers.get("x-request-id").and_then(|v| v.to_str().ok()).map(str::trim).unwrap_or("").to_owned() }
fn audit_request_id(value: &str) -> String { if value.chars().count() <= 100 { value.to_owned() } else { format!("letterhead:{}", &hex_digest(value.as_bytes())[..64]) } }

fn validate_fields(fields: &UploadFields, page_count: usize) -> Result<(), Response> {
    if fields.name.chars().count() > 255 || fields.description.chars().count() > 4000 || fields.locale.chars().count() > 20 { return Err(api_error(StatusCode::BAD_REQUEST, "letterhead_profile_invalid", "Letterhead profile fields exceed their allowed length.")); }
    if parse_paper_size(&fields.paper_size).is_none() { return Err(api_error(StatusCode::BAD_REQUEST, "letterhead_paper_size_invalid", "Paper size must be A4, Letter, or Legal.")); }
    if parse_orientation(&fields.orientation).is_none() { return Err(api_error(StatusCode::BAD_REQUEST, "letterhead_orientation_invalid", "Orientation must be portrait or landscape.")); }
    let mode = parse_page_mode(&fields.page_mode).ok_or_else(|| api_error(StatusCode::BAD_REQUEST, "letterhead_page_mode_invalid", "Letterhead page mode is invalid."))?;
    if mode == "first_continuation" && page_count < 2 { return Err(api_error(StatusCode::BAD_REQUEST, "letterhead_continuation_page_required", "First/continuation mode requires a two-page PDF letterhead.")); }
    if mode == "single" && page_count > 1 { return Err(api_error(StatusCode::BAD_REQUEST, "letterhead_page_mode_required", "A two-page PDF must use first-page / continuation-page mode.")); }
    Ok(())
}

fn parse_margin_decimal(value: &str, page_label: &str, edge_label: &str) -> Result<rust_decimal::Decimal, Response> {
    let parsed = rust_decimal::Decimal::from_str(value.trim()).map_err(|_| api_error_detail(
        StatusCode::BAD_REQUEST,
        "letterhead_calibration_margin_invalid",
        format!("{page_label} {edge_label} margin must be a number in millimetres."),
    ))?;
    if parsed < rust_decimal::Decimal::ZERO || parsed > rust_decimal::Decimal::new(100000, 2) {
        return Err(api_error_detail(
            StatusCode::BAD_REQUEST,
            "letterhead_calibration_margin_invalid",
            format!("{page_label} {edge_label} margin must be between 0 and 1000 mm."),
        ));
    }
    Ok(parsed.round_dp(2))
}

fn parse_margin_set(value: &MarginsWrite, page_label: &str) -> Result<MarginSet, Response> {
    Ok(MarginSet {
        top: parse_margin_decimal(&value.top, page_label, "top")?,
        right: parse_margin_decimal(&value.right, page_label, "right")?,
        bottom: parse_margin_decimal(&value.bottom, page_label, "bottom")?,
        left: parse_margin_decimal(&value.left, page_label, "left")?,
    })
}

fn decimal_f64(value: rust_decimal::Decimal) -> f64 { value.to_string().parse::<f64>().unwrap_or(0.0) }

fn paper_dimensions_mm(paper_size: &str, orientation: &str) -> Option<(f64, f64)> {
    let (width, height) = match parse_paper_size(paper_size)? {
        "a4" => (210.0, 297.0),
        "letter" => (215.9, 279.4),
        "legal" => (215.9, 355.6),
        _ => return None,
    };
    match parse_orientation(orientation)? {
        "portrait" => Some((width, height)),
        "landscape" => Some((height, width)),
        _ => None,
    }
}

fn validate_margin_geometry(value: &MarginSet, width_mm: f64, height_mm: f64, page_label: &str) -> Result<(), Response> {
    const MIN_CONTENT_WIDTH_MM: f64 = 80.0;
    const MIN_CONTENT_HEIGHT_MM: f64 = 90.0;
    let left = decimal_f64(value.left);
    let right = decimal_f64(value.right);
    let top = decimal_f64(value.top);
    let bottom = decimal_f64(value.bottom);
    let content_width = width_mm - left - right;
    let content_height = height_mm - top - bottom;
    if left > width_mm || right > width_mm || top > height_mm || bottom > height_mm || content_width < MIN_CONTENT_WIDTH_MM || content_height < MIN_CONTENT_HEIGHT_MM {
        return Err(api_error_detail(
            StatusCode::BAD_REQUEST,
            "letterhead_calibration_safe_area_too_small",
            format!("{page_label} margins leave only {:.1} × {:.1} mm for document content. Keep at least {:.0} × {:.0} mm available.", content_width.max(0.0), content_height.max(0.0), MIN_CONTENT_WIDTH_MM, MIN_CONTENT_HEIGHT_MM),
        ));
    }
    Ok(())
}

fn margin_json(value: &MarginSet) -> Value {
    json!({
        "top": value.top.to_string(),
        "right": value.right.to_string(),
        "bottom": value.bottom.to_string(),
        "left": value.left.to_string(),
    })
}

fn normalize_locale(value: &str) -> String { let value=value.trim().to_ascii_lowercase(); if value.is_empty(){"any".into()}else{value.chars().take(20).collect()} }
fn parse_paper_size(value: &str) -> Option<&'static str> { if value.trim().eq_ignore_ascii_case("a4") {Some("a4")} else if value.trim().eq_ignore_ascii_case("letter") {Some("letter")} else if value.trim().eq_ignore_ascii_case("legal") {Some("legal")} else {None} }
fn parse_orientation(value: &str) -> Option<&'static str> { if value.trim().eq_ignore_ascii_case("portrait") {Some("portrait")} else if value.trim().eq_ignore_ascii_case("landscape") {Some("landscape")} else {None} }
fn parse_page_mode(value: &str) -> Option<&'static str> { if value.trim().eq_ignore_ascii_case("single") {Some("single")} else if value.trim().eq_ignore_ascii_case("first_continuation") {Some("first_continuation")} else {None} }
fn normalize_paper_size(value: &str) -> &'static str { parse_paper_size(value).unwrap_or("a4") }
fn normalize_orientation(value: &str) -> &'static str { parse_orientation(value).unwrap_or("portrait") }
fn normalize_page_mode(value: &str) -> &'static str { parse_page_mode(value).unwrap_or("single") }
fn fallback_field(value: &str, fallback: &str) -> String { if value.trim().is_empty() { fallback.to_owned() } else { value.to_owned() } }

fn safe_upload_name(value: &str) -> String {
    let base = FsPath::new(value).file_name().and_then(|v| v.to_str()).unwrap_or("letterhead.bin");
    let mut safe = base.chars().map(|c| if c.is_ascii_alphanumeric() || matches!(c,'.'|'_'|'-'|' ') { c } else { '_' }).collect::<String>();
    safe = safe.trim().trim_matches('.').to_owned();
    if safe.is_empty() { "letterhead.bin".into() } else { safe.chars().take(180).collect() }
}
fn header_safe_filename(value: &str) -> String { value.chars().map(|c| if c.is_ascii_alphanumeric() || matches!(c,'.'|'_'|'-'|' ') { c } else { '_' }).collect::<String>().chars().take(180).collect() }
fn hex_digest(bytes: &[u8]) -> String { let mut hasher=Sha256::new();hasher.update(bytes);hasher.finalize().iter().map(|b|format!("{b:02x}")).collect() }
fn find_bytes(haystack: &[u8], needle: &[u8]) -> bool { !needle.is_empty() && haystack.windows(needle.len()).any(|window| window==needle) }

fn relative_media_path(root: &FsPath, absolute: &FsPath) -> Result<String, Response> {
    let relative = absolute.strip_prefix(root).map_err(|_| api_error(StatusCode::SERVICE_UNAVAILABLE, "letterhead_storage_path_invalid", "Letterhead storage path is outside the configured media root."))?;
    Ok(relative.to_string_lossy().replace('\\', "/"))
}

async fn resolve_media_path(root: &FsPath, relative: &str) -> Result<PathBuf, Response> {
    let rel = FsPath::new(relative);
    if rel.is_absolute() || rel.components().any(|c| matches!(c, Component::ParentDir|Component::RootDir|Component::Prefix(_))) {
        return Err(api_error(StatusCode::SERVICE_UNAVAILABLE, "letterhead_storage_path_invalid", "Stored letterhead path is invalid."));
    }
    let root_canonical = tokio::fs::canonicalize(root).await.map_err(|_| api_error(StatusCode::SERVICE_UNAVAILABLE, "letterhead_storage_unavailable", "Configured media root is unavailable."))?;
    let joined = root.join(rel);
    let canonical = tokio::fs::canonicalize(&joined).await.map_err(|_| api_error(StatusCode::NOT_FOUND, "letterhead_asset_missing", "Stored letterhead asset is unavailable."))?;
    if !canonical.starts_with(root_canonical) { return Err(api_error(StatusCode::SERVICE_UNAVAILABLE, "letterhead_storage_path_invalid", "Stored letterhead path failed scope validation.")); }
    Ok(canonical)
}

async fn cleanup_staged(staged: &StagedUpload) { let _=tokio::fs::remove_file(&staged.temp_path).await; if let Some(path)=&staged.preview_temp_path { let _=tokio::fs::remove_file(path).await; } }
async fn cleanup_promoted(paths: &PromotedPaths) { let _=tokio::fs::remove_file(&paths.source_absolute).await; if let Some(path)=&paths.preview_absolute { let _=tokio::fs::remove_file(path).await; } }
fn storage_commit_error() -> Response { api_error(StatusCode::SERVICE_UNAVAILABLE, "letterhead_storage_unavailable", "Letterhead changes could not be committed safely.") }
fn is_unique_violation(error: &sqlx::Error) -> bool { matches!(error, sqlx::Error::Database(db) if db.code().as_deref()==Some("23505")) }

async fn reload_library(state: &AppState, business_id: Uuid, can_manage: bool) -> Response {
    match build_library(state, business_id, can_manage).await { Ok(view)=>Json(view).into_response(), Err(error)=>{ warn!(%error,"Letterhead library reload failed"); storage_commit_error() } }
}
