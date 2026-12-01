use super::resolve_business_read_access;
use std::path::{Component, Path, PathBuf};

use axum::{
    body::Body,
    extract::{Extension, Multipart, Path as AxumPath, Query, State},
    http::{header, HeaderMap, HeaderName, HeaderValue, StatusCode},
    response::{IntoResponse, Response},
    Json,
};
use chrono::{DateTime, NaiveDate, Utc};
use docgen_auth::{BillingAccess, Principal};
use docgen_business_runtime::normalize_verification_code;
use docgen_generation::enqueue_render_job;
use docgen_documents::{
    attachment_policy, general_document_audit, general_document_report, business_document_overview, business_money_summary, create_attachment_records,
    create_correction_authoritative, create_related_document_authoritative,
    delete_attachment_record, document_money_summary, get_artifact_by_id_for_stream, get_artifact_for_stream,
    get_attachment_for_stream, get_public_attachment_for_stream, get_document, set_attachment_recipient_access, list_attachments, list_document_artifacts, list_money_entries,
    list_relations, official_xml, phase2_audit_trail, read_document_api,
    record_evidence_access, related_actions, related_prefill, relationship_guide, general_workflow_state, workflow_registry,
    create_phase2_copy_authoritative, create_phase2_correction_authoritative,
    create_corrected_phase2_invoice_authoritative, Phase2CopyRequest, Phase2CorrectionRequest,
    DocumentSupportError, MoneyEntryFilter, NewAttachmentRecord, RelatedDraftRequest,
};
use serde::Deserialize;
use sqlx::FromRow;
use serde_json::{json, Value};
use sha2::{Digest, Sha256};
use tokio::io::AsyncWriteExt;
use tokio_util::io::ReaderStream;
use tracing::warn;
use uuid::Uuid;

use super::{
    api_error, api_error_detail, billing_error, document_read_error_response,
    parse_uuid, required_idempotency_key, resolve_business_access, selected_business,
    AppState,
};

#[derive(Debug, Deserialize, Default)]
pub(super) struct SupportQuery {
    business_id: Option<String>,
    format: Option<String>,
    relation_type: Option<String>,
    status: Option<String>,
    entry_type: Option<String>,
    direction: Option<String>,
    document_id: Option<Uuid>,
    related_document_id: Option<Uuid>,
    date_from: Option<NaiveDate>,
    date_to: Option<NaiveDate>,
    workspace: Option<String>,
    workspace_area: Option<String>,
    phase2_lane: Option<String>,
    lane: Option<String>,
    limit: Option<i64>,
    offset: Option<i64>,
    search: Option<String>,
    source: Option<String>,
    definition_code: Option<String>,
    artifact_id: Option<Uuid>,
    download: Option<String>,
}

#[derive(Debug, Deserialize)]
pub(super) struct RelatedPrefillBody {
    target_document_code: String,
}

#[derive(Debug, Deserialize, Default)]
pub(super) struct CorrectionBody {
    note_date: Option<NaiveDate>,
    reason: Option<String>,
    notes: Option<String>,
}

pub(super) async fn upload_policy_handler(
    State(state): State<AppState>,
    Extension(principal): Extension<Principal>,
    headers: HeaderMap,
) -> Response {
    let (_business, access) = match resolve_business_read_access(&state, &principal, selected_business(&headers, None)).await {
        Ok(value) => value,
        Err(response) => return response,
    };
    if !access.has_general_access && !access.has_zatca_access { return billing_error(false); }
    match attachment_policy(&state.db).await {
        Ok(policy) => Json(policy.as_api()).into_response(),
        Err(error) => support_error_response(error),
    }
}

pub(super) async fn attachments_get_handler(
    State(state): State<AppState>, Extension(principal): Extension<Principal>,
    AxumPath(document_id): AxumPath<String>, headers: HeaderMap,
) -> Response {
    let (business_id, _access, document_id) = match scoped_document_retained_read(&state, &principal, &headers, None, &document_id).await {
        Ok(value) => value, Err(response) => return response,
    };
    match list_attachments(&state.db, business_id, document_id).await {
        Ok(rows) => Json(Value::Array(rows.into_iter().map(|row| row.as_api()).collect())).into_response(),
        Err(error) => support_error_response(error),
    }
}

pub(super) async fn attachments_post_handler(
    State(state): State<AppState>, Extension(principal): Extension<Principal>,
    AxumPath(document_id): AxumPath<String>, headers: HeaderMap, mut multipart: Multipart,
) -> Response {
    let (business_id, _access, document_id) = match scoped_document(&state, &principal, &headers, None, &document_id).await {
        Ok(value) => value, Err(response) => return response,
    };
    let idempotency_key=match required_idempotency_key(&headers){Ok(value)=>value,Err(response)=>return response};
    let policy = match attachment_policy(&state.db).await { Ok(value) => value, Err(error) => return support_error_response(error) };
    let mut public_visible = false;
    let mut staged: Vec<(NewAttachmentRecord, PathBuf)> = Vec::new();
    let upload_root = state.media_root.join("documents").join("attachments").join(business_id.to_string()).join(document_id.to_string());
    if let Err(error) = tokio::fs::create_dir_all(&upload_root).await {
        return api_error(StatusCode::SERVICE_UNAVAILABLE, "attachment_storage_unavailable", &error.to_string());
    }
    #[cfg(unix)]
    {
        use std::os::unix::fs::PermissionsExt;
        let _ = tokio::fs::set_permissions(&upload_root, std::fs::Permissions::from_mode(0o2770)).await;
    }

    loop {
        let mut field = match multipart.next_field().await {
            Ok(Some(field)) => field,
            Ok(None) => break,
            Err(error) => {
                cleanup_staged(&staged).await;
                return api_error(StatusCode::BAD_REQUEST, "attachment_upload_invalid", &error.to_string());
            }
        };
        let name = field.name().unwrap_or("").to_owned();
        if matches!(name.as_str(), "is_public_verification_visible" | "recipient_download_enabled" | "share_with_recipient") {
            if let Ok(text) = field.text().await {
                public_visible = matches!(text.trim().to_ascii_lowercase().as_str(), "1"|"true"|"yes"|"on");
            }
            continue;
        }
        if name != "files" { continue; }
        if staged.len() >= usize::try_from(policy.max_files_per_upload).unwrap_or(3) {
            cleanup_staged(&staged).await;
            return api_error_detail(StatusCode::BAD_REQUEST, "attachment_limit_exceeded", format!("Attach up to {} files per document.", policy.max_files_per_upload));
        }
        let original = field.file_name().unwrap_or("attachment.bin").trim().to_owned();
        let safe_name = safe_upload_name(&original);
        let extension = Path::new(&safe_name).extension().and_then(|value| value.to_str()).unwrap_or("").to_ascii_lowercase();
        if !policy.allowed_extension(&extension) {
            cleanup_staged(&staged).await;
            return api_error_detail(StatusCode::BAD_REQUEST, "attachment_extension_not_allowed", format!("Attachment extension .{extension} is not allowed."));
        }
        let mime_type = field.content_type().map(str::to_owned).unwrap_or_else(|| "application/octet-stream".into());
        let max_bytes = i64::from(policy.max_file_size_mb) * 1024 * 1024;
        let stored_name = format!("{}_{}", Uuid::new_v4().simple(), safe_name);
        let absolute = upload_root.join(&stored_name);
        let mut file = match tokio::fs::OpenOptions::new().create_new(true).write(true).open(&absolute).await {
            Ok(file) => file,
            Err(error) => {
                cleanup_staged(&staged).await;
                return api_error(StatusCode::SERVICE_UNAVAILABLE, "attachment_storage_failed", &error.to_string());
            }
        };
        let mut hasher = Sha256::new();
        let mut size_bytes: i64 = 0;
        loop {
            let chunk = match field.chunk().await {
                Ok(Some(value)) => value,
                Ok(None) => break,
                Err(error) => {
                    let _ = tokio::fs::remove_file(&absolute).await;
                    cleanup_staged(&staged).await;
                    return api_error(StatusCode::BAD_REQUEST, "attachment_upload_invalid", &error.to_string());
                }
            };
            size_bytes = match size_bytes.checked_add(chunk.len() as i64) {
                Some(value) => value,
                None => {
                    let _ = tokio::fs::remove_file(&absolute).await;
                    cleanup_staged(&staged).await;
                    return api_error(StatusCode::PAYLOAD_TOO_LARGE, "attachment_too_large", "Attachment size is invalid.");
                }
            };
            if size_bytes > max_bytes {
                let _ = tokio::fs::remove_file(&absolute).await;
                cleanup_staged(&staged).await;
                return api_error_detail(StatusCode::PAYLOAD_TOO_LARGE, "attachment_too_large", format!("Each attachment is limited to {} MB.", policy.max_file_size_mb));
            }
            hasher.update(&chunk);
            if let Err(error) = file.write_all(&chunk).await {
                let _ = tokio::fs::remove_file(&absolute).await;
                cleanup_staged(&staged).await;
                return api_error(StatusCode::SERVICE_UNAVAILABLE, "attachment_storage_failed", &error.to_string());
            }
        }
        if size_bytes <= 0 {
            let _ = tokio::fs::remove_file(&absolute).await;
            cleanup_staged(&staged).await;
            return api_error(StatusCode::BAD_REQUEST, "attachment_empty", "Empty attachments are not accepted.");
        }
        if let Err(error) = file.flush().await {
            let _ = tokio::fs::remove_file(&absolute).await;
            cleanup_staged(&staged).await;
            return api_error(StatusCode::SERVICE_UNAVAILABLE, "attachment_storage_failed", &error.to_string());
        }
        let digest = hasher.finalize().iter().map(|byte| format!("{byte:02x}")).collect::<String>();
        #[cfg(unix)]
        {
            use std::os::unix::fs::PermissionsExt;
            let _ = tokio::fs::set_permissions(&absolute, std::fs::Permissions::from_mode(0o640)).await;
        }
        let relative = format!("documents/attachments/{business_id}/{document_id}/{stored_name}");
        staged.push((NewAttachmentRecord {
            file: relative,
            original_filename: original,
            label: String::new(),
            mime_type,
            size_bytes,
            checksum: digest,
            is_public_verification_visible: public_visible,
            recipient_download_enabled: public_visible,
            extension,
            metadata: json!({"runtime_owner":"rust"}),
        }, absolute));
    }
    if staged.is_empty() {
        return api_error(StatusCode::BAD_REQUEST, "attachment_required", "At least one attachment file is required.");
    }
    for (record,_) in &mut staged {
        record.is_public_verification_visible = public_visible;
        record.recipient_download_enabled = public_visible;
        record.metadata = json!({
            "runtime_owner": "rust",
            "recipient_download_enabled": public_visible,
        });
    }
    let records: Vec<NewAttachmentRecord> = staged.iter().map(|(record, _)| record.clone()).collect();
    let request_hash={let bytes=serde_json::to_vec(&records.iter().map(|r|json!({"name":r.original_filename,"size":r.size_bytes,"checksum":r.checksum,"visible":r.is_public_verification_visible,"recipient_download_enabled":r.recipient_download_enabled})).collect::<Vec<_>>()).unwrap_or_default();let digest=Sha256::digest(bytes);digest.iter().map(|byte|format!("{byte:02x}")).collect::<String>()};
    match create_attachment_records(&state.db, business_id, principal.user_id, document_id, &records,&idempotency_key,&request_hash).await {
        Ok(true)=>{},
        Ok(false)=>cleanup_staged(&staged).await,
        Err(error)=>{cleanup_staged(&staged).await;return support_error_response(error);}
    }
    document_response(&state, business_id, document_id).await
}

#[derive(Debug, Deserialize)]
pub(super) struct AttachmentRecipientAccessBody {
    #[serde(default)]
    is_public_verification_visible: bool,
    #[serde(default)]
    recipient_download_enabled: bool,
}

pub(super) async fn attachment_access_handler(
    State(state): State<AppState>, Extension(principal): Extension<Principal>,
    AxumPath((document_id, attachment_id)): AxumPath<(String,String)>, headers: HeaderMap,
    Json(body): Json<AttachmentRecipientAccessBody>,
) -> Response {
    let (business_id, _access, document_id) = match scoped_document(&state, &principal, &headers, None, &document_id).await { Ok(v)=>v, Err(r)=>return r };
    let attachment_id = match parse_uuid(&attachment_id, "invalid_attachment_id", "The attachment id is invalid.") { Ok(v)=>v, Err(r)=>return r };
    match set_attachment_recipient_access(&state.db, business_id, principal.user_id, document_id, attachment_id, body.is_public_verification_visible, body.recipient_download_enabled).await {
        Ok(()) => document_response(&state, business_id, document_id).await,
        Err(error) => support_error_response(error),
    }
}

pub(super) async fn attachment_delete_handler(
    State(state): State<AppState>, Extension(principal): Extension<Principal>,
    AxumPath((document_id, attachment_id)): AxumPath<(String,String)>, headers: HeaderMap,
) -> Response {
    let (business_id, _access, document_id) = match scoped_document(&state, &principal, &headers, None, &document_id).await { Ok(v)=>v, Err(r)=>return r };
    let attachment_id = match parse_uuid(&attachment_id, "invalid_attachment_id", "The attachment id is invalid.") { Ok(v)=>v, Err(r)=>return r };
    match delete_attachment_record(&state.db, business_id, principal.user_id, document_id, attachment_id).await {
        Ok(stored) => {
            if let Ok(path) = resolve_media_path(&state.media_root, &stored, &["documents/attachments/"]).await {
                if let Err(error) = tokio::fs::remove_file(path).await { warn!(%error, attachment_id=%attachment_id, "attachment database row removed but file cleanup failed"); }
            }
            document_response(&state, business_id, document_id).await
        }
        Err(error) => support_error_response(error),
    }
}

pub(super) async fn artifacts_get_handler(
    State(state): State<AppState>, Extension(principal): Extension<Principal>,
    AxumPath(document_id): AxumPath<String>, headers: HeaderMap,
) -> Response {
    let (business_id, _access, document_id) = match scoped_document_retained_read(&state, &principal, &headers, None, &document_id).await {
        Ok(value) => value, Err(response) => return response,
    };
    match list_document_artifacts(&state.db, business_id, document_id).await {
        Ok(rows) => Json(Value::Array(rows.into_iter().map(|row| row.as_api()).collect())).into_response(),
        Err(error) => support_error_response(error),
    }
}

pub(super) async fn attachment_download_handler(
    State(state): State<AppState>, Extension(principal): Extension<Principal>,
    AxumPath((document_id, attachment_id)): AxumPath<(String,String)>, headers: HeaderMap,
) -> Response {
    let (business_id, _access, document_id) = match scoped_document_retained_read(&state, &principal, &headers, None, &document_id).await { Ok(v)=>v, Err(r)=>return r };
    let attachment_id = match parse_uuid(&attachment_id, "invalid_attachment_id", "The attachment id is invalid.") { Ok(v)=>v, Err(r)=>return r };
    let record = match get_attachment_for_stream(&state.db, business_id, document_id, attachment_id).await { Ok(v)=>v, Err(e)=>return support_error_response(e) };
    let path = match resolve_media_path(&state.media_root, &record.file, &["documents/attachments/"]).await { Ok(v)=>v, Err(r)=>return r };
    if let Err(error) = record_evidence_access(&state.db, Some(principal.user_id), document_id, "document.attachment_downloaded", json!({"attachment_id": attachment_id, "filename": record.original_filename, "runtime_owner":"rust"})).await {
        return support_error_response(error);
    }
    stream_file(path, &record.mime_type, &record.original_filename, true, None).await
}

pub(super) async fn public_verification_attachment_download_handler(
    State(state): State<AppState>,
    AxumPath((code, attachment_id)): AxumPath<(String, String)>,
) -> Response {
    let normalized = normalize_verification_code(&code);
    if normalized.is_empty() {
        return api_error(StatusCode::BAD_REQUEST, "invalid_verification_code", "The document verification code is invalid.");
    }
    let attachment_id = match parse_uuid(&attachment_id, "invalid_attachment_id", "The attachment id is invalid.") {
        Ok(value) => value,
        Err(response) => return response,
    };
    let record = match get_public_attachment_for_stream(&state.db, &normalized, attachment_id).await {
        Ok(value) => value,
        Err(error) => return support_error_response(error),
    };
    let path = match resolve_media_path(&state.media_root, &record.file, &["documents/attachments/"]).await {
        Ok(value) => value,
        Err(response) => return response,
    };
    if let Err(error) = record_evidence_access(&state.db, None, record.document_id, "document.public_attachment_downloaded", json!({
        "attachment_id": attachment_id, "verification_code": normalized, "filename": record.original_filename, "runtime_owner":"rust", "authority":"upgrade115"
    })).await {
        warn!(%error, attachment_id=%attachment_id, "failed to record public attachment access");
    }
    stream_file(path, &record.mime_type, &record.original_filename, true, record.size_bytes).await
}

pub(super) async fn artifact_preview_handler(
    State(state): State<AppState>, Extension(principal): Extension<Principal>,
    AxumPath(document_id): AxumPath<String>, Query(query): Query<SupportQuery>, headers: HeaderMap,
) -> Response {
    let as_attachment = query.download.as_deref().is_some_and(|value| matches!(value.trim().to_ascii_lowercase().as_str(), "1" | "true" | "yes"));
    artifact_handler_retained_read(state, principal, document_id, query, headers, as_attachment).await
}

pub(super) async fn artifact_download_handler(
    State(state): State<AppState>, Extension(principal): Extension<Principal>,
    AxumPath(document_id): AxumPath<String>, Query(query): Query<SupportQuery>, headers: HeaderMap,
) -> Response {
    artifact_handler_retained_read(state, principal, document_id, query, headers, true).await
}



pub(super) async fn document_money_summary_handler(
    State(state): State<AppState>, Extension(principal): Extension<Principal>, AxumPath(document_id): AxumPath<String>, headers: HeaderMap,
) -> Response {
    let (business_id,_,document_id)=match scoped_document_retained_read(&state,&principal,&headers,None,&document_id).await{Ok(v)=>v,Err(r)=>return r};
    match document_money_summary(&state.db,business_id,document_id).await{Ok(v)=>Json(v).into_response(),Err(e)=>support_error_response(e)}
}

pub(super) async fn document_money_entries_handler(
    State(state): State<AppState>, Extension(principal): Extension<Principal>, AxumPath(document_id): AxumPath<String>, Query(query): Query<SupportQuery>, headers: HeaderMap,
) -> Response {
    let (business_id,_,document_id)=match scoped_document_retained_read(&state,&principal,&headers,query.business_id.as_deref(),&document_id).await{Ok(v)=>v,Err(r)=>return r};
    let filter=MoneyEntryFilter{document_id:Some(document_id),status:query.status,entry_type:query.entry_type,direction:query.direction,related_document_id:query.related_document_id,date_from:query.date_from,date_to:query.date_to,workspace:query.workspace.or(query.workspace_area),phase2_lane:query.phase2_lane.or(query.lane),limit:query.limit};
    match list_money_entries(&state.db,business_id,&filter).await{Ok(v)=>Json(Value::Array(v.into_iter().map(|row|row.as_api()).collect())).into_response(),Err(e)=>support_error_response(e)}
}

pub(super) async fn relations_handler(
    State(state): State<AppState>, Extension(principal): Extension<Principal>, AxumPath(document_id): AxumPath<String>, Query(query): Query<SupportQuery>, headers: HeaderMap,
) -> Response {
    let (business_id,_,document_id)=match scoped_document_retained_read(&state,&principal,&headers,query.business_id.as_deref(),&document_id).await{Ok(v)=>v,Err(r)=>return r};
    match list_relations(&state.db,business_id,document_id,query.relation_type.as_deref()).await{Ok(v)=>Json(Value::Array(v.into_iter().map(|row|row.as_api()).collect())).into_response(),Err(e)=>support_error_response(e)}
}

pub(super) async fn related_actions_handler(State(state):State<AppState>,Extension(principal):Extension<Principal>,AxumPath(document_id):AxumPath<String>,headers:HeaderMap)->Response{
    let (business_id,_,document_id)=match scoped_document_retained_read(&state,&principal,&headers,None,&document_id).await{Ok(v)=>v,Err(r)=>return r};
    match related_actions(&state.db,business_id,document_id).await{Ok(v)=>Json(v).into_response(),Err(e)=>support_error_response(e)}
}

pub(super) async fn related_prefill_handler(State(state):State<AppState>,Extension(principal):Extension<Principal>,AxumPath(document_id):AxumPath<String>,headers:HeaderMap,Json(body):Json<RelatedPrefillBody>)->Response{
    let (business_id,_,document_id)=match scoped_document(&state,&principal,&headers,None,&document_id).await{Ok(v)=>v,Err(r)=>return r};
    match related_prefill(&state.db,business_id,document_id,&body.target_document_code).await{Ok(v)=>Json(v).into_response(),Err(e)=>support_error_response(e)}
}

pub(super) async fn related_draft_handler(State(state):State<AppState>,Extension(principal):Extension<Principal>,AxumPath(document_id):AxumPath<String>,headers:HeaderMap,Json(body):Json<RelatedDraftRequest>)->Response{
    let (business_id,_,document_id)=match scoped_document(&state,&principal,&headers,None,&document_id).await{Ok(v)=>v,Err(r)=>return r};
    let key=match required_idempotency_key(&headers){Ok(v)=>v,Err(r)=>return r};
    match create_related_document_authoritative(&state.db,business_id,principal.user_id,document_id,body,&key,state.document_read_options.phase2_enabled).await{Ok(v)=>(StatusCode::CREATED,Json(v)).into_response(),Err(e)=>support_error_response(e)}
}

pub(super) async fn workflow_state_handler(
    State(state): State<AppState>, Extension(principal): Extension<Principal>, AxumPath(document_id): AxumPath<String>, headers: HeaderMap,
) -> Response {
    let (business_id, _, document_id) = match scoped_document_retained_read(&state, &principal, &headers, None, &document_id).await {
        Ok(value) => value,
        Err(response) => return response,
    };
    match general_workflow_state(&state.db, business_id, document_id).await {
        Ok(value) => Json(value).into_response(),
        Err(error) => support_error_response(error),
    }
}

pub(super) async fn workflow_registry_handler(
    State(state): State<AppState>,
    Extension(principal): Extension<Principal>,
    headers: HeaderMap,
) -> Response {
    let (business, access) = match resolve_business_read_access(&state, &principal, selected_business(&headers, None)).await {
        Ok(value) => value,
        Err(response) => return response,
    };
    if !access.has_general_access { return billing_error(false); }
    let business_id = match Uuid::parse_str(&business.business_id) {
        Ok(value) => value,
        Err(_) => return api_error(StatusCode::SERVICE_UNAVAILABLE, "business_context_invalid", "Business context is invalid."),
    };
    match workflow_registry(&state.db, business_id).await {
        Ok(value) => Json(value).into_response(),
        Err(error) => support_error_response(error),
    }
}

pub(super) async fn relationship_guide_handler(State(state):State<AppState>,Extension(principal):Extension<Principal>,AxumPath(document_id):AxumPath<String>,headers:HeaderMap)->Response{
    let (business_id,_,document_id)=match scoped_document_retained_read(&state,&principal,&headers,None,&document_id).await{Ok(v)=>v,Err(r)=>return r};
    match relationship_guide(&state.db,business_id,document_id).await{Ok(v)=>Json(v).into_response(),Err(e)=>support_error_response(e)}
}


pub(super) async fn credit_note_handler(
    State(state):State<AppState>, Extension(principal):Extension<Principal>, AxumPath(document_id):AxumPath<String>, headers:HeaderMap, Json(body):Json<CorrectionBody>,
)->Response{ correction_for_kind(state,principal,document_id,headers,body,"credit").await }

pub(super) async fn debit_note_handler(
    State(state):State<AppState>, Extension(principal):Extension<Principal>, AxumPath(document_id):AxumPath<String>, headers:HeaderMap, Json(body):Json<CorrectionBody>,
)->Response{ correction_for_kind(state,principal,document_id,headers,body,"debit").await }

pub(super) async fn reverse_handler(
    State(state):State<AppState>, Extension(principal):Extension<Principal>, AxumPath(document_id):AxumPath<String>, headers:HeaderMap, Json(body):Json<CorrectionBody>,
)->Response{ correction_for_kind(state,principal,document_id,headers,body,"reverse").await }

async fn correction_for_kind(state:AppState,principal:Principal,document_id:String,headers:HeaderMap,body:CorrectionBody,kind:&str)->Response{
    let (business_id,_,document_id)=match scoped_document(&state,&principal,&headers,None,&document_id).await{Ok(v)=>v,Err(r)=>return r};
    let target=match kind{"credit"|"reverse"=>"credit_note","debit"=>"debit_note",_=>return api_error(StatusCode::BAD_REQUEST,"invalid_correction_kind","Unsupported correction kind.")};
    let key=match required_idempotency_key(&headers){Ok(v)=>v,Err(r)=>return r};
    let document_mode=match sqlx::query_scalar::<_,String>("SELECT document_mode FROM documents_document WHERE id=$1 AND business_id=$2").bind(document_id).bind(business_id).fetch_optional(&state.db).await{
        Ok(Some(value))=>value,Ok(None)=>return api_error(StatusCode::NOT_FOUND,"document_not_found","Document was not found."),Err(error)=>{warn!(%error,"failed to resolve document mode");return api_error(StatusCode::SERVICE_UNAVAILABLE,"document_database_unavailable","Document data is temporarily unavailable.")}
    };
    if document_mode.starts_with("zatca_phase2_"){
        let request=Phase2CorrectionRequest{reason:body.reason.unwrap_or_default(),notes:body.notes.unwrap_or_default(),note_date:body.note_date};
        match create_phase2_correction_authoritative(&state.db,business_id,principal.user_id,document_id,target,kind=="reverse",request,&key,state.document_read_options.phase2_enabled).await{Ok(v)=>(StatusCode::CREATED,Json(v)).into_response(),Err(e)=>support_error_response(e)}
    }else{
        match create_correction_authoritative(&state.db,business_id,principal.user_id,document_id,target,body.reason,body.notes,body.note_date,&key,state.document_read_options.phase2_enabled).await{Ok(v)=>(StatusCode::CREATED,Json(v)).into_response(),Err(e)=>support_error_response(e)}
    }
}

pub(super) async fn phase2_copy_handler(
    State(state):State<AppState>,Extension(principal):Extension<Principal>,AxumPath(document_id):AxumPath<String>,headers:HeaderMap,Json(body):Json<Phase2CopyRequest>,
)->Response{
    let (business_id,access,document_id)=match scoped_document(&state,&principal,&headers,None,&document_id).await{Ok(v)=>v,Err(r)=>return r};
    if !access.has_zatca_access{return billing_error(true);}
    let key=match required_idempotency_key(&headers){Ok(v)=>v,Err(r)=>return r};
    match create_phase2_copy_authoritative(&state.db,business_id,principal.user_id,document_id,body,&key,state.document_read_options.phase2_enabled).await{Ok(v)=>(StatusCode::CREATED,Json(v)).into_response(),Err(e)=>support_error_response(e)}
}

pub(super) async fn corrected_phase2_invoice_handler(
    State(state):State<AppState>,Extension(principal):Extension<Principal>,AxumPath(document_id):AxumPath<String>,headers:HeaderMap,Json(body):Json<CorrectionBody>,
)->Response{
    let (business_id,access,document_id)=match scoped_document(&state,&principal,&headers,None,&document_id).await{Ok(v)=>v,Err(r)=>return r};
    if !access.has_zatca_access{return billing_error(true);}
    let key=match required_idempotency_key(&headers){Ok(v)=>v,Err(r)=>return r};
    let request=Phase2CorrectionRequest{reason:body.reason.unwrap_or_default(),notes:body.notes.unwrap_or_default(),note_date:body.note_date};
    match create_corrected_phase2_invoice_authoritative(&state.db,business_id,principal.user_id,document_id,request,&key,state.document_read_options.phase2_enabled).await{Ok(v)=>(StatusCode::CREATED,Json(v)).into_response(),Err(e)=>support_error_response(e)}
}

pub(super) async fn phase2_generate_pdf_handler(
    State(state):State<AppState>, Extension(principal):Extension<Principal>, AxumPath(document_id):AxumPath<String>, headers:HeaderMap,
)->Response{
    let (business_id,access,document_id)=match scoped_document(&state,&principal,&headers,None,&document_id).await{Ok(v)=>v,Err(r)=>return r};
    if !access.has_zatca_access { return billing_error(true); }
    let key=match required_idempotency_key(&headers){Ok(value)=>value,Err(response)=>return response};
    match enqueue_render_job(&state.db,business_id,principal.user_id,document_id,"pdf",&key,true,true,&state.job_subject_prefix).await{
        Ok(job)=>{
            let document=match read_document_api(&state.db,business_id,document_id,state.document_read_options.phase2_enabled).await{Ok(Some(v))=>v,Ok(None)=>return api_error(StatusCode::NOT_FOUND,"document_not_found","Document was not found."),Err(e)=>return document_read_error_response(e)};
            (StatusCode::ACCEPTED,Json(json!({"success":true,"message":"Phase 2 customer PDF queued by the authoritative Rust runtime.","data":document,"runtime_generation":job}))).into_response()
        },
        Err(error)=>super::generation_error_response(error),
    }
}

pub(super) async fn phase2_audit_handler(State(state):State<AppState>,Extension(principal):Extension<Principal>,AxumPath(document_id):AxumPath<String>,Query(query):Query<SupportQuery>,headers:HeaderMap)->Response{
    let (business_id,_,document_id)=match scoped_document_retained_read(&state,&principal,&headers,query.business_id.as_deref(),&document_id).await{Ok(v)=>v,Err(r)=>return r};
    match phase2_audit_trail(&state.db,business_id,document_id,query.limit.unwrap_or(100)).await{Ok(v)=>Json(v).into_response(),Err(e)=>support_error_response(e)}
}

pub(super) async fn zatca_xml_handler(State(state):State<AppState>,Extension(principal):Extension<Principal>,AxumPath(document_id):AxumPath<String>,headers:HeaderMap)->Response{
    let (business_id,_,document_id)=match scoped_document_retained_read(&state,&principal,&headers,None,&document_id).await{Ok(v)=>v,Err(r)=>return r};
    let (xml,source,hash,filename)=match official_xml(&state.db,business_id,document_id).await{Ok(v)=>v,Err(e)=>return support_error_response(e)};
    if let Err(error)=record_evidence_access(&state.db,Some(principal.user_id),document_id,"zatca.phase2.official_xml.downloaded",json!({"xml_source":source,"xml_sha256":hash,"runtime_owner":"rust"})).await{warn!(%error,"failed to record ZATCA XML evidence access");}
    let mut response=(StatusCode::OK,xml).into_response();
    let headers=response.headers_mut();
    headers.insert(header::CONTENT_TYPE,HeaderValue::from_static("application/xml; charset=utf-8"));
    if let Ok(value)=HeaderValue::from_str(&format!("attachment; filename=\"{}\"",header_safe_filename(&filename))){headers.insert(header::CONTENT_DISPOSITION,value);}
    if let Ok(value)=HeaderValue::from_str(&source){headers.insert("x-zatca-evidence-source",value);}
    if let Ok(value)=HeaderValue::from_str(&hash){headers.insert("x-zatca-evidence-sha256",value);}
    headers.insert(header::CACHE_CONTROL,HeaderValue::from_static("no-store, no-cache, must-revalidate, private"));
    response
}

pub(super) async fn finance_entries_handler(State(state):State<AppState>,Extension(principal):Extension<Principal>,Query(query):Query<SupportQuery>,headers:HeaderMap)->Response{
    let (business,access)=match resolve_business_read_access(&state,&principal,selected_business(&headers,query.business_id.as_deref())).await{Ok(v)=>v,Err(r)=>return r};
    let phase2=query.workspace.as_deref().or(query.workspace_area.as_deref()).is_some_and(|v|v.eq_ignore_ascii_case("phase2"))||query.phase2_lane.as_deref().or(query.lane.as_deref()).is_some_and(|v|!v.trim().is_empty());
    if phase2&&!access.has_zatca_access{return billing_error(true);} if !phase2&&!access.has_general_access{return billing_error(false);}
    let business_id=match Uuid::parse_str(&business.business_id){Ok(v)=>v,Err(_)=>return api_error(StatusCode::SERVICE_UNAVAILABLE,"business_context_invalid","Business context is invalid.")};
    let filter=MoneyEntryFilter{entry_type:query.entry_type,direction:query.direction,status:query.status,document_id:query.document_id,related_document_id:query.related_document_id,date_from:query.date_from,date_to:query.date_to,workspace:query.workspace.or(query.workspace_area),phase2_lane:query.phase2_lane.or(query.lane),limit:query.limit};
    match list_money_entries(&state.db,business_id,&filter).await{Ok(v)=>Json(Value::Array(v.into_iter().map(|row|row.as_api()).collect())).into_response(),Err(e)=>support_error_response(e)}
}

pub(super) async fn documents_overview_handler(
    State(state): State<AppState>,
    Extension(principal): Extension<Principal>,
    Query(query): Query<SupportQuery>,
    headers: HeaderMap,
) -> Response {
    let (business, access) = match resolve_business_read_access(
        &state,
        &principal,
        selected_business(&headers, query.business_id.as_deref()),
    )
    .await
    {
        Ok(value) => value,
        Err(response) => return response,
    };
    let workspace = query.workspace.as_deref().or(query.workspace_area.as_deref());
    let lane = query.phase2_lane.as_deref().or(query.lane.as_deref());
    let phase2 = workspace.is_some_and(|value| value.eq_ignore_ascii_case("phase2"))
        || lane.is_some_and(|value| !value.trim().is_empty());
    if phase2 && !access.has_zatca_access {
        return billing_error(true);
    }
    if !phase2 && !access.has_general_access {
        return billing_error(false);
    }
    let business_id = match Uuid::parse_str(&business.business_id) {
        Ok(value) => value,
        Err(_) => {
            return api_error(
                StatusCode::SERVICE_UNAVAILABLE,
                "business_context_invalid",
                "Business context is invalid.",
            )
        }
    };
    match business_document_overview(&state.db, business_id, workspace, lane).await {
        Ok(value) => Json(value).into_response(),
        Err(error) => support_error_response(error),
    }
}


pub(super) async fn general_report_handler(
    State(state): State<AppState>,
    Extension(principal): Extension<Principal>,
    Query(query): Query<SupportQuery>,
    headers: HeaderMap,
) -> Response {
    let (business, access) = match resolve_business_read_access(&state, &principal, selected_business(&headers, query.business_id.as_deref())).await {
        Ok(value) => value,
        Err(response) => return response,
    };
    if !access.has_general_access { return billing_error(false); }
    let business_id = match Uuid::parse_str(&business.business_id) {
        Ok(value) => value,
        Err(_) => return api_error(StatusCode::SERVICE_UNAVAILABLE, "business_context_invalid", "Business context is invalid."),
    };
    match general_document_report(
        &state.db,
        business_id,
        query.date_from,
        query.date_to,
        query.definition_code.as_deref(),
        query.search.as_deref(),
        query.limit.unwrap_or(50),
        query.offset.unwrap_or(0),
    ).await {
        Ok(value) => Json(value).into_response(),
        Err(error) => support_error_response(error),
    }
}

pub(super) async fn general_audit_handler(
    State(state): State<AppState>,
    Extension(principal): Extension<Principal>,
    Query(query): Query<SupportQuery>,
    headers: HeaderMap,
) -> Response {
    let (business, access) = match resolve_business_read_access(&state, &principal, selected_business(&headers, query.business_id.as_deref())).await {
        Ok(value) => value,
        Err(response) => return response,
    };
    if !access.has_general_access { return billing_error(false); }
    let business_id = match Uuid::parse_str(&business.business_id) {
        Ok(value) => value,
        Err(_) => return api_error(StatusCode::SERVICE_UNAVAILABLE, "business_context_invalid", "Business context is invalid."),
    };
    match general_document_audit(
        &state.db,
        business_id,
        query.search.as_deref(),
        query.source.as_deref(),
        query.limit.unwrap_or(50),
        query.offset.unwrap_or(0),
    ).await {
        Ok(value) => Json(value).into_response(),
        Err(error) => support_error_response(error),
    }
}

pub(super) async fn finance_summary_handler(State(state):State<AppState>,Extension(principal):Extension<Principal>,Query(query):Query<SupportQuery>,headers:HeaderMap)->Response{
    let (business,access)=match resolve_business_read_access(&state,&principal,selected_business(&headers,query.business_id.as_deref())).await{Ok(v)=>v,Err(r)=>return r};
    let workspace=query.workspace.as_deref().or(query.workspace_area.as_deref()); let lane=query.phase2_lane.as_deref().or(query.lane.as_deref());
    let phase2=workspace.is_some_and(|v|v.eq_ignore_ascii_case("phase2"))||lane.is_some_and(|v|!v.trim().is_empty());
    if phase2&&!access.has_zatca_access{return billing_error(true);} if !phase2&&!access.has_general_access{return billing_error(false);}
    let business_id=match Uuid::parse_str(&business.business_id){Ok(v)=>v,Err(_)=>return api_error(StatusCode::SERVICE_UNAVAILABLE,"business_context_invalid","Business context is invalid.")};
    match business_money_summary(&state.db,business_id,workspace,lane).await{Ok(v)=>Json(v).into_response(),Err(e)=>support_error_response(e)}
}

async fn scoped_document(state:&AppState,principal:&Principal,headers:&HeaderMap,query_business:Option<&str>,document_id:&str)->Result<(Uuid,BillingAccess,Uuid),Response>{
    let document_id=parse_uuid(document_id,"invalid_document_id","The document id is invalid.")?;
    let (business,access)=resolve_business_access(state,principal,selected_business(headers,query_business)).await?;
    let business_id=Uuid::parse_str(&business.business_id).map_err(|_|api_error(StatusCode::SERVICE_UNAVAILABLE,"business_context_invalid","Business context is invalid."))?;
    match get_document(&state.db,business_id,document_id,state.document_read_options.phase2_enabled).await{
        Ok(Some(document))=>{if document.workspace_area=="phase2"&&!access.has_zatca_access{return Err(billing_error(true));} if document.workspace_area!="phase2"&&!access.has_general_access{return Err(billing_error(false));}}
        Ok(None)=>return Err(api_error(StatusCode::NOT_FOUND,"document_not_found","Document was not found.")),
        Err(error)=>return Err(document_read_error_response(error)),
    }
    Ok((business_id,access,document_id))
}

async fn document_response(state:&AppState,business_id:Uuid,document_id:Uuid)->Response{
    match read_document_api(&state.db,business_id,document_id,state.document_read_options.phase2_enabled).await{Ok(Some(v))=>Json(v).into_response(),Ok(None)=>api_error(StatusCode::NOT_FOUND,"document_not_found","Document was not found."),Err(e)=>document_read_error_response(e)}
}

pub(super) fn support_error_response(error:DocumentSupportError)->Response{
    let code=error.code();
    match error{
        DocumentSupportError::Invalid(message)=>api_error_detail(StatusCode::BAD_REQUEST,code,message),
        DocumentSupportError::NotFound=>api_error(StatusCode::NOT_FOUND,code,"Document support resource was not found."),
        DocumentSupportError::Immutable(message)=>api_error_detail(StatusCode::CONFLICT,code,message),
        DocumentSupportError::Mutation(error)=>super::document_mutation_error_response(error),
        DocumentSupportError::Read(error)=>document_read_error_response(error),
        DocumentSupportError::Database(error)=>{warn!(%error,"Rust document support database operation failed");api_error(StatusCode::SERVICE_UNAVAILABLE,code,"Document support data is temporarily unavailable.")}
    }
}

fn safe_upload_name(name:&str)->String{
    let base=Path::new(name).file_name().and_then(|v|v.to_str()).unwrap_or("attachment.bin");
    let cleaned:String=base.chars().map(|ch|if ch.is_ascii_alphanumeric()||matches!(ch,'.'|'-'|'_'|' '){ch}else{'_'}).collect();
    let cleaned=cleaned.trim_matches(|c:char|c=='.'||c==' '||c=='_');
    if cleaned.is_empty(){"attachment.bin".into()}else{cleaned.chars().take(180).collect()}
}

fn header_safe_filename(name:&str)->String{name.chars().map(|ch|if ch.is_ascii_alphanumeric()||matches!(ch,'.'|'-'|'_'){ch}else{'_'}).take(180).collect()}

async fn cleanup_staged(staged:&[(NewAttachmentRecord,PathBuf)]){for (_,path) in staged{let _=tokio::fs::remove_file(path).await;}}

async fn resolve_media_path(root:&Path,stored:&str,allowed:&[&str])->Result<PathBuf,Response>{
    let normalized=stored.trim().trim_start_matches("/media/").trim_start_matches('/').replace('\\',"/");
    if !allowed.iter().any(|prefix|normalized.starts_with(prefix)){return Err(api_error(StatusCode::FORBIDDEN,"media_path_not_allowed","Stored media path is outside the allowed document area."));}
    let relative=Path::new(&normalized);
    if relative.components().any(|component|matches!(component,Component::ParentDir|Component::RootDir|Component::Prefix(_))){return Err(api_error(StatusCode::FORBIDDEN,"media_path_invalid","Stored media path is invalid."));}
    let root_real=tokio::fs::canonicalize(root).await.map_err(|_|api_error(StatusCode::SERVICE_UNAVAILABLE,"media_root_unavailable","Document media storage is unavailable."))?;
    let candidate=tokio::fs::canonicalize(root.join(relative)).await.map_err(|_|api_error(StatusCode::NOT_FOUND,"media_file_not_found","The requested file is unavailable."))?;
    if !candidate.starts_with(&root_real){return Err(api_error(StatusCode::FORBIDDEN,"media_path_escape","Stored media path failed the runtime containment check."));}
    Ok(candidate)
}

async fn stream_file(path:PathBuf,mime_type:&str,filename:&str,as_attachment:bool,known_size:Option<i64>)->Response{
    let file=match tokio::fs::File::open(&path).await{Ok(v)=>v,Err(_)=>return api_error(StatusCode::NOT_FOUND,"media_file_not_found","The requested file is unavailable.")};
    let size=match known_size.filter(|v|*v>=0){Some(v)=>v as u64,None=>tokio::fs::metadata(&path).await.map(|m|m.len()).unwrap_or(0)};
    let stream=ReaderStream::new(file); let mut response=Body::from_stream(stream).into_response();
    if let Ok(value)=HeaderValue::from_str(if mime_type.trim().is_empty(){"application/octet-stream"}else{mime_type}){response.headers_mut().insert(header::CONTENT_TYPE,value);}
    let disposition=if as_attachment{"attachment"}else{"inline"};
    if let Ok(value)=HeaderValue::from_str(&format!("{disposition}; filename=\"{}\"",header_safe_filename(filename))){response.headers_mut().insert(header::CONTENT_DISPOSITION,value);}
    if let Ok(value)=HeaderValue::from_str(&size.to_string()){response.headers_mut().insert(header::CONTENT_LENGTH,value);}
    response.headers_mut().insert(header::CACHE_CONTROL,HeaderValue::from_static("private, no-store"));
    response.headers_mut().insert(header::PRAGMA,HeaderValue::from_static("no-cache"));
    response.headers_mut().insert(HeaderName::from_static("x-content-type-options"),HeaderValue::from_static("nosniff"));
    response.headers_mut().insert(HeaderName::from_static("x-robots-tag"),HeaderValue::from_static("noindex, nofollow, noarchive"));
    response.headers_mut().insert(HeaderName::from_static("referrer-policy"),HeaderValue::from_static("no-referrer"));
    response
}

#[derive(Debug, Deserialize)]
pub(super) struct DeliveryTokenQuery {
    token: String,
}

const REPORTING_MANUAL_RETRY_LIMIT:i32=3;

#[derive(Debug,Clone,FromRow)]
struct ReportingRecoveryRow{
    record_id:Uuid,
    invoice_profile:String,
    compliance_status:String,
    is_immutable:bool,
    has_xml:bool,
    reporting_job_id:Uuid,
    job_status:String,
    reporting_attempt_count:i32,
    next_attempt_at:Option<DateTime<Utc>>,
    attempt_id:Uuid,
    attempt_status:String,
    attempt_action:String,
    is_retryable:bool,
    remote_status:String,
    remote_error_code:String,
    engine_job_id:Uuid,
    engine_state:String,
    engine_attempt_count:i32,
    engine_max_attempts:i16,
    engine_subject:String,
    engine_job_type:String,
    engine_priority:i16,
    manual_retry_count:i32,
    manual_retry_key:String,
    has_ambiguous:bool,
    has_success_exchange:bool,
    has_clearance_disabled_instruction:bool,
}

const REPORTING_RECOVERY_SELECT:&str=r#"
SELECT
  r.id AS record_id,
  COALESCE(r.invoice_profile,'') AS invoice_profile,
  COALESCE(r.compliance_status,'') AS compliance_status,
  r.is_immutable,
  (NULLIF(BTRIM(COALESCE(r.xml_content,'')),'') IS NOT NULL) AS has_xml,
  j.id AS reporting_job_id,
  COALESCE(j.status,'') AS job_status,
  j.attempt_count::int AS reporting_attempt_count,
  j.next_attempt_at,
  a.id AS attempt_id,
  COALESCE(a.status,'') AS attempt_status,
  COALESCE(a.action,'') AS attempt_action,
  a.is_retryable,
  COALESCE(a.remote_status,'') AS remote_status,
  COALESCE(a.remote_error_code,'') AS remote_error_code,
  e.id AS engine_job_id,
  COALESCE(e.state,'') AS engine_state,
  e.attempt_count::int AS engine_attempt_count,
  e.max_attempts::smallint AS engine_max_attempts,
  COALESCE(e.subject,'') AS engine_subject,
  COALESCE(e.job_type,'') AS engine_job_type,
  e.priority::smallint AS engine_priority,
  CASE WHEN COALESCE(e.metadata->>'manual_reporting_retry_count','') ~ '^[0-9]+$'
       THEN (e.metadata->>'manual_reporting_retry_count')::int ELSE 0 END AS manual_retry_count,
  COALESCE(e.metadata->>'manual_reporting_retry_key','') AS manual_retry_key,
  EXISTS(
    SELECT 1 FROM zatca_zatcatransportexchange x
    WHERE x.engine_job_id=e.id AND (x.state='ambiguous' OR x.remote_status='transport_ambiguous')
  ) AS has_ambiguous,
  EXISTS(
    SELECT 1 FROM zatca_zatcatransportexchange x
    WHERE x.engine_job_id=e.id AND x.state='succeeded'
  ) AS has_success_exchange,
  EXISTS(
    SELECT 1 FROM zatca_zatcasubmissionattempt source
    JOIN zatca_zatcatransportexchange instruction ON instruction.submission_attempt_id=source.id
    WHERE source.id::text=a.request_payload#>>'{clearance_disabled_source,attempt_id}'
      AND instruction.id::text=a.request_payload#>>'{clearance_disabled_source,exchange_id}'
      AND source.record_id=r.id AND source.business_id=r.business_id
      AND source.action='clearance' AND source.transport_executor='rust' AND source.http_status_code=303
      AND source.request_hash=a.request_hash AND instruction.request_hash=a.request_hash
      AND source.metadata->>'clearance_disabled_reporting_attempt_id'=a.id::text
      AND instruction.engine_job_id=source.engine_job_id AND instruction.environment=a.queue_name
      AND instruction.http_status_code=303 AND instruction.action='clearance'
      AND instruction.state='failed' AND instruction.completed_at IS NOT NULL
  ) AS has_clearance_disabled_instruction
FROM zatca_zatcadocumentrecord r
JOIN zatca_zatcareportingjob j ON j.record_id=r.id
JOIN zatca_zatcasubmissionattempt a ON a.id=j.last_attempt_id
JOIN engine_enginejob e ON e.id=a.engine_job_id
WHERE r.business_id=$1 AND r.document_id=$2
ORDER BY j.created_at DESC
LIMIT 1
"#;

fn reporting_recovery_payload(row:&ReportingRecoveryRow)->Value{
    let accepted=row.compliance_status=="phase2_accepted"||row.job_status=="succeeded"||row.attempt_status=="succeeded";
    let rejected=row.compliance_status=="phase2_rejected"||row.job_status=="rejected"||row.attempt_status=="rejected";
    let ambiguous=row.has_ambiguous||row.remote_status=="transport_ambiguous"||row.remote_error_code.eq_ignore_ascii_case("TRANSPORT_AMBIGUOUS");
    let engine_active=matches!(row.engine_state.as_str(),"pending"|"running");
    let auto_exhausted=row.engine_state=="failed"&&row.engine_attempt_count>=i32::from(row.engine_max_attempts);
    let correct_lane=(row.invoice_profile=="simplified"||(row.invoice_profile=="standard"&&row.has_clearance_disabled_instruction))&&row.attempt_action=="reporting"&&row.engine_job_type=="zatca.transport.reporting.v1";
    let retained_success_recovery=!accepted&&!rejected&&!ambiguous&&row.has_success_exchange&&correct_lane&&row.is_immutable&&row.has_xml&&auto_exhausted;
    let can_manual_retry=!accepted&&!rejected&&!ambiguous&&correct_lane&&row.is_immutable&&row.has_xml&&(row.is_retryable||retained_success_recovery)&&auto_exhausted&&row.manual_retry_count<REPORTING_MANUAL_RETRY_LIMIT;
    let state=if accepted{"reported"}else if rejected{"rejected_correction_required"}else if retained_success_recovery{"retained_success_recovery"}else if ambiguous{"reconciliation_required"}else if engine_active{"automatic_retry_active"}else if can_manual_retry{"manual_retry_available"}else{"manual_review"};
    let message=match state{
        "reported"=>"Reporting is complete. No retransmission is allowed.",
        "rejected_correction_required"=>"ZATCA rejected the reporting payload. Create a corrected document instead of retransmitting the same evidence.",
        "retained_success_recovery"=>"A successful ZATCA exchange is already retained. Re-running the same job will finalize that stored success without retransmitting the XML.",
        "reconciliation_required"=>"The remote outcome is ambiguous. Automatic and manual retransmission are blocked until the ZATCA outcome is reconciled externally.",
        "automatic_retry_active"=>"The durable Rust transport job is pending/running and owns the next safe retry.",
        "manual_retry_available"=>"Automatic attempts were exhausted on an explicitly retryable transport failure. One reviewed retry can re-arm the same immutable transport job.",
        _=>"Reporting requires manual review. The server does not consider a retransmission safe at this time.",
    };
    json!({
      "state":state,"message":message,
      "record_id":row.record_id,"reporting_job_id":row.reporting_job_id,"submission_attempt_id":row.attempt_id,"engine_job_id":row.engine_job_id,
      "job_status":row.job_status,"attempt_status":row.attempt_status,"remote_status":row.remote_status,"remote_error_code":row.remote_error_code,
      "next_attempt_at":row.next_attempt_at,"reporting_attempt_count":row.reporting_attempt_count,
      "engine_state":row.engine_state,"engine_attempt_count":row.engine_attempt_count,"engine_max_attempts":row.engine_max_attempts,
      "is_retryable":row.is_retryable,"automatic_retry_managed":engine_active,"can_manual_retry":can_manual_retry,"retained_success_recovery":retained_success_recovery,
      "reconciliation_required":ambiguous,"correction_required":rejected,
      "manual_retry_count":row.manual_retry_count,"manual_retry_limit":REPORTING_MANUAL_RETRY_LIMIT,
    })
}

async fn load_reporting_recovery(pool:&sqlx::PgPool,business_id:Uuid,document_id:Uuid)->Result<Option<ReportingRecoveryRow>,sqlx::Error>{
    sqlx::query_as::<_,ReportingRecoveryRow>(REPORTING_RECOVERY_SELECT).bind(business_id).bind(document_id).fetch_optional(pool).await
}

async fn user_can_retry_reporting(pool:&sqlx::PgPool,principal:&Principal)->Result<bool,sqlx::Error>{
    if principal.is_superuser{return Ok(true);}
    sqlx::query_scalar(r#"SELECT EXISTS(
      SELECT 1 FROM accounts_user_user_permissions up JOIN auth_permission p ON p.id=up.permission_id
      JOIN django_content_type ct ON ct.id=p.content_type_id WHERE up.user_id=$1 AND p.codename='submit_zatca_production_document' AND ct.app_label='zatca'
      UNION ALL
      SELECT 1 FROM accounts_user_groups ug JOIN auth_group_permissions gp ON gp.group_id=ug.group_id JOIN auth_permission p ON p.id=gp.permission_id
      JOIN django_content_type ct ON ct.id=p.content_type_id WHERE ug.user_id=$1 AND p.codename='submit_zatca_production_document' AND ct.app_label='zatca'
    )"#).bind(principal.user_id).fetch_one(pool).await
}

pub(super) async fn reporting_recovery_handler(
    State(state):State<AppState>,Extension(principal):Extension<Principal>,AxumPath(document_id):AxumPath<String>,headers:HeaderMap,
)->Response{
    let (business_id,access,document_id)=match scoped_document_retained_read(&state,&principal,&headers,None,&document_id).await{Ok(v)=>v,Err(r)=>return r};
    if !access.has_zatca_access{return billing_error(true);}
    match load_reporting_recovery(&state.db,business_id,document_id).await{
        Ok(Some(row))=>Json(json!({"success":true,"data":reporting_recovery_payload(&row)})).into_response(),
        Ok(None)=>api_error(StatusCode::NOT_FOUND,"zatca_reporting_recovery_not_found","No authoritative B2C reporting recovery state exists for this document."),
        Err(error)=>{warn!(%error,"failed to load ZATCA reporting recovery state");api_error(StatusCode::SERVICE_UNAVAILABLE,"zatca_reporting_recovery_unavailable","Reporting recovery state is temporarily unavailable.")}
    }
}

pub(super) async fn retry_reporting_handler(
    State(state):State<AppState>,Extension(principal):Extension<Principal>,AxumPath(document_id):AxumPath<String>,headers:HeaderMap,
)->Response{
    let (business_id,access,document_id)=match scoped_document(&state,&principal,&headers,None,&document_id).await{Ok(v)=>v,Err(r)=>return r};
    if !access.has_zatca_access{return billing_error(true);}
    let idempotency_key=match required_idempotency_key(&headers){Ok(v)=>v,Err(r)=>return r};
    match user_can_retry_reporting(&state.db,&principal).await{Ok(true)=>{},Ok(false)=>return api_error(StatusCode::FORBIDDEN,"zatca_reporting_retry_forbidden","Reporting retry requires the production ZATCA submission permission."),Err(error)=>{warn!(%error,"failed to check ZATCA reporting retry permission");return api_error(StatusCode::SERVICE_UNAVAILABLE,"zatca_reporting_retry_permission_unavailable","Reporting retry permission could not be verified.");}}
    let mut tx=match state.db.begin().await{Ok(v)=>v,Err(error)=>{warn!(%error,"failed to start ZATCA reporting retry transaction");return api_error(StatusCode::SERVICE_UNAVAILABLE,"zatca_reporting_retry_unavailable","Reporting retry is temporarily unavailable.");}};
    let row=match sqlx::query_as::<_,ReportingRecoveryRow>(&format!("{} FOR UPDATE OF r,j,a,e",REPORTING_RECOVERY_SELECT.trim_end())).bind(business_id).bind(document_id).fetch_optional(&mut *tx).await{
        Ok(Some(v))=>v,Ok(None)=>{let _=tx.rollback().await;return api_error(StatusCode::NOT_FOUND,"zatca_reporting_recovery_not_found","No authoritative B2C reporting recovery state exists for this document.");},
        Err(error)=>{let _=tx.rollback().await;warn!(%error,"failed to lock ZATCA reporting recovery state");return api_error(StatusCode::SERVICE_UNAVAILABLE,"zatca_reporting_retry_unavailable","Reporting retry is temporarily unavailable.");}
    };
    let snapshot=reporting_recovery_payload(&row);
    let state_key=snapshot.get("state").and_then(Value::as_str).unwrap_or("manual_review");
    if row.manual_retry_key==idempotency_key{
        let _=tx.rollback().await;
        return (StatusCode::OK,Json(json!({"success":true,"created":false,"idempotent":true,"data":snapshot}))).into_response();
    }
    if state_key!="manual_retry_available"&&state_key!="retained_success_recovery"{
        let _=tx.rollback().await;
        let (code,message)=match state_key{
            "automatic_retry_active"=>("zatca_reporting_retry_already_managed","The durable Rust transport job already owns the next safe retry."),
            "reconciliation_required"=>("zatca_reporting_reconciliation_required","The previous remote outcome is ambiguous. Retransmission is blocked until reconciliation proves it is safe."),
            "rejected_correction_required"=>("zatca_reporting_correction_required","The reporting payload was rejected. Create a corrected document instead of retrying the same evidence."),
            "reported"=>("zatca_reporting_already_complete","Reporting is already complete; duplicate retransmission is not allowed."),
            _=>("zatca_reporting_retry_not_safe","The authoritative transport state does not permit a reviewed manual retry."),
        };
        return api_error(StatusCode::CONFLICT,code,message);
    }
    let next_manual=row.manual_retry_count+1;
    if let Err(error)=sqlx::query(r#"
      UPDATE engine_enginejob SET state='pending',available_at=NOW(),max_attempts=GREATEST(max_attempts,attempt_count+1),
        lease_owner='',lease_expires_at=NULL,heartbeat_at=NULL,finished_at=NULL,last_error_code='',last_error_message='',
        metadata=COALESCE(metadata,'{}'::jsonb)||jsonb_build_object('manual_reporting_retry_count',$2,'manual_reporting_retry_key',$3,'manual_reporting_retry_actor',$4,'manual_reporting_retry_requested_at',NOW()),updated_at=NOW()
      WHERE id=$1 AND state='failed'
    "#).bind(row.engine_job_id).bind(next_manual).bind(&idempotency_key).bind(principal.user_id).execute(&mut *tx).await{let _=tx.rollback().await;warn!(%error,"failed to re-arm ZATCA reporting transport job");return api_error(StatusCode::SERVICE_UNAVAILABLE,"zatca_reporting_retry_unavailable","Reporting retry could not be queued.");}
    if let Err(error)=sqlx::query(r#"UPDATE zatca_zatcareportingjob SET next_attempt_at=NOW(),metadata=COALESCE(metadata,'{}'::jsonb)||jsonb_build_object('manual_retry_requested',TRUE,'manual_retry_count',$2,'manual_retry_actor',$3),updated_at=NOW() WHERE id=$1"#).bind(row.reporting_job_id).bind(next_manual).bind(principal.user_id).execute(&mut *tx).await{let _=tx.rollback().await;warn!(%error,"failed to update ZATCA reporting queue state");return api_error(StatusCode::SERVICE_UNAVAILABLE,"zatca_reporting_retry_unavailable","Reporting retry could not be queued.");}
    if let Err(error)=sqlx::query(r#"UPDATE zatca_zatcasubmissionattempt SET next_retry_at=NOW(),updated_at=NOW(),metadata=COALESCE(metadata,'{}'::jsonb)||jsonb_build_object('manual_retry_requested',TRUE,'manual_retry_count',$2) WHERE id=$1"#).bind(row.attempt_id).bind(next_manual).execute(&mut *tx).await{let _=tx.rollback().await;warn!(%error,"failed to update ZATCA reporting attempt retry marker");return api_error(StatusCode::SERVICE_UNAVAILABLE,"zatca_reporting_retry_unavailable","Reporting retry could not be queued.");}
    let outbox_payload=json!({"schema_version":1,"event_id":format!("manual-reporting-retry:{}:{}",row.engine_job_id,next_manual),"job_id":row.engine_job_id.to_string(),"job_type":row.engine_job_type});
    if let Err(error)=sqlx::query(r#"
      INSERT INTO engine_outboxevent(id,created_at,updated_at,job_id,event_type,subject,schema_version,aggregate_type,aggregate_id,payload,headers,priority,state,available_at,publish_attempts,max_publish_attempts,locked_by,locked_until,published_at,last_error)
      VALUES(gen_random_uuid(),NOW(),NOW(),$1,'engine.job.requested.v1',$2,1,'zatca_record',$3,$4,'{}'::jsonb,$5,'pending',NOW(),0,50,'',NULL,NULL,'manual reviewed reporting retry')
    "#).bind(row.engine_job_id).bind(&row.engine_subject).bind(row.record_id.to_string()).bind(outbox_payload).bind(row.engine_priority).execute(&mut *tx).await{let _=tx.rollback().await;warn!(%error,"failed to enqueue ZATCA reporting retry outbox event");return api_error(StatusCode::SERVICE_UNAVAILABLE,"zatca_reporting_retry_unavailable","Reporting retry could not be queued.");}
    if let Err(error)=tx.commit().await{warn!(%error,"failed to commit ZATCA reporting retry");return api_error(StatusCode::SERVICE_UNAVAILABLE,"zatca_reporting_retry_unavailable","Reporting retry could not be queued.");}
    match load_reporting_recovery(&state.db,business_id,document_id).await{
        Ok(Some(next))=>(StatusCode::ACCEPTED,Json(json!({"success":true,"created":true,"message":"The same immutable Rust reporting job was re-armed for controlled recovery. Stored successful exchanges are finalized without retransmission; otherwise exactly one reviewed transport attempt is permitted.","data":reporting_recovery_payload(&next)}))).into_response(),
        _=>(StatusCode::ACCEPTED,Json(json!({"success":true,"created":true,"message":"The same immutable Rust reporting job was re-armed for controlled recovery."}))).into_response(),
    }
}

pub(super) async fn send_to_customer_handler(
    State(state): State<AppState>,
    Extension(principal): Extension<Principal>,
    AxumPath(document_id): AxumPath<String>,
    headers: HeaderMap,
    Json(request): Json<docgen_document_delivery::DeliveryRequest>,
) -> Response {
    let delivery = state.delivery.as_ref();
    let (business_id, _, document_id) = match scoped_document(&state, &principal, &headers, None, &document_id).await {
        Ok(value) => value,
        Err(response) => return response,
    };
    let idempotency_key=match required_idempotency_key(&headers){Ok(value)=>value,Err(response)=>return response};
    match docgen_document_delivery::enqueue_customer_delivery(
        &state.db,
        delivery,
        business_id,
        principal.user_id,
        document_id,
        request,
        &idempotency_key,
        &state.job_subject_prefix,
    )
    .await
    {
        Ok(receipt) => {
            let status = if receipt.engine_job_id.is_some() { StatusCode::ACCEPTED } else { StatusCode::OK };
            (status, Json(json!({"success":true,"data":receipt}))).into_response()
        }
        Err(error) => delivery_error_response(error),
    }
}

pub(super) async fn delivery_history_handler(
    State(state): State<AppState>,
    Extension(principal): Extension<Principal>,
    AxumPath(document_id): AxumPath<String>,
    headers: HeaderMap,
    Query(query): Query<SupportQuery>,
) -> Response {
    let (business_id, _, document_id) = match scoped_document_retained_read(&state, &principal, &headers, query.business_id.as_deref(), &document_id).await {
        Ok(value) => value,
        Err(response) => return response,
    };
    match docgen_document_delivery::delivery_history(&state.db, business_id, document_id, query.limit.unwrap_or(100)).await {
        Ok(value) => Json(value).into_response(),
        Err(error) => delivery_error_response(error),
    }
}

pub(super) async fn public_delivery_page_handler(
    State(state): State<AppState>,
    AxumPath(document_id): AxumPath<String>,
    Query(query): Query<DeliveryTokenQuery>,
) -> Response {
    let runtime = state.delivery.as_ref();
    let document_id = match Uuid::parse_str(&document_id) {
        Ok(value) => value,
        Err(_) => return api_error(StatusCode::BAD_REQUEST, "invalid_document_id", "The document id is invalid."),
    };
    let claims = match runtime.verify(&query.token, document_id, "page") {
        Ok(value) => value,
        Err(error) => return delivery_error_response(error),
    };
    let summary = match docgen_document_delivery::public_document_summary(&state.db, &claims).await {
        Ok(value) => value,
        Err(error) => return delivery_error_response(error),
    };
    if let Err(error) = docgen_document_delivery::record_public_event(&state.db, &claims, "page_viewed").await {
        warn!(%error, document_id=%claims.document_id, "failed to record customer delivery page view");
    }
    let pdf_token = match runtime.sibling_token(&claims, "pdf") {
        Ok(token) => format!("{}/api/v1/documents/{}/customer-delivery/pdf/?token={}", runtime.public_base_url, claims.document_id, token),
        Err(error) => return delivery_error_response(error),
    };
    let seller = summary.get("seller_name").and_then(Value::as_str).unwrap_or("Seller");
    let label = summary.get("definition_name").and_then(Value::as_str).unwrap_or("Document");
    let number = summary.get("document_number").and_then(Value::as_str).unwrap_or("");
    let verification_code = summary.get("verification_code").and_then(Value::as_str).unwrap_or("");
    let attachment_count = summary.get("recipient_attachment_count").and_then(Value::as_i64).unwrap_or(0);
    let attachment_html = if attachment_count > 0 && !verification_code.trim().is_empty() {
        let verification_url = format!("{}/verify/{}", runtime.public_base_url.trim_end_matches('/'), verification_code);
        let noun = if attachment_count == 1 { "1 supporting attachment".to_owned() } else { format!("{} supporting attachments", attachment_count) };
        format!("<p><a style=\"color:#111;font-weight:600\" href=\"{}\">View {}</a></p>", html_escape(&verification_url), html_escape(&noun))
    } else { String::new() };
    let html = format!(
        "<!doctype html><html><head><meta charset=\"utf-8\"><meta name=\"viewport\" content=\"width=device-width,initial-scale=1\"><title>{} {}</title></head><body style=\"font-family:system-ui,-apple-system,Segoe UI,sans-serif;max-width:680px;margin:48px auto;padding:0 24px;color:#111\"><main><p style=\"color:#666;margin:0 0 8px\">{}</p><h1 style=\"font-size:28px;margin:0 0 24px\">{} {}</h1><p>This secure customer-delivery link is valid until <strong>{}</strong>.</p><p><a style=\"display:inline-block;background:#111;color:#fff;text-decoration:none;padding:12px 18px;border-radius:7px\" href=\"{}\">Download PDF</a></p>{}</main></body></html>",
        html_escape(label), html_escape(number), html_escape(seller), html_escape(label), html_escape(number), html_escape(&claims.expires_at.to_rfc3339()), html_escape(&pdf_token), attachment_html
    );
    let mut response = (StatusCode::OK, html).into_response();
    response.headers_mut().insert(header::CONTENT_TYPE, HeaderValue::from_static("text/html; charset=utf-8"));
    response.headers_mut().insert(header::CACHE_CONTROL, HeaderValue::from_static("private, no-store"));
    response.headers_mut().insert(HeaderName::from_static("x-robots-tag"), HeaderValue::from_static("noindex, nofollow, noarchive"));
    response.headers_mut().insert(HeaderName::from_static("x-content-type-options"), HeaderValue::from_static("nosniff"));
    response
}

pub(super) async fn public_delivery_pdf_handler(
    State(state): State<AppState>,
    AxumPath(document_id): AxumPath<String>,
    Query(query): Query<DeliveryTokenQuery>,
) -> Response {
    let runtime = state.delivery.as_ref();
    let document_id = match Uuid::parse_str(&document_id) {
        Ok(value) => value,
        Err(_) => return api_error(StatusCode::BAD_REQUEST, "invalid_document_id", "The document id is invalid."),
    };
    let claims = match runtime.verify(&query.token, document_id, "pdf") {
        Ok(value) => value,
        Err(error) => return delivery_error_response(error),
    };
    if let Err(error) = docgen_document_delivery::public_document_summary(&state.db, &claims).await {
        return delivery_error_response(error);
    }
    let artifact_id = match claims.pdf_artifact_id {
        Some(value) => value,
        None => return api_error(StatusCode::FORBIDDEN, "delivery_token_unbound", "Secure delivery token is not bound to a PDF artifact."),
    };
    let artifact = match get_artifact_by_id_for_stream(&state.db, claims.business_id, claims.document_id, artifact_id).await {
        Ok(value) => value,
        Err(error) => return support_error_response(error),
    };
    if artifact.kind != "pdf" || claims.pdf_sha256.as_deref() != Some(artifact.checksum.as_str()) {
        return api_error(StatusCode::GONE, "delivery_artifact_changed", "The PDF bound to this secure delivery link is no longer available with the expected checksum.");
    }
    let path = match resolve_media_path(&state.media_root, &artifact.file, &["documents/artifacts/"]).await {
        Ok(value) => value,
        Err(response) => return response,
    };
    if let Err(error) = docgen_document_delivery::record_public_event(&state.db, &claims, "pdf_downloaded").await {
        warn!(%error, document_id=%claims.document_id, "failed to record customer PDF download");
    }
    let filename = artifact.safe_filename();
    stream_file(path, &artifact.mime_type, &filename, true, artifact.size_bytes).await
}

pub(super) async fn public_delivery_xml_handler(
    State(state): State<AppState>,
    AxumPath(document_id): AxumPath<String>,
    Query(query): Query<DeliveryTokenQuery>,
) -> Response {
    let runtime = state.delivery.as_ref();
    let document_id = match Uuid::parse_str(&document_id) {
        Ok(value) => value,
        Err(_) => return api_error(StatusCode::BAD_REQUEST, "invalid_document_id", "The document id is invalid."),
    };
    let claims = match runtime.verify(&query.token, document_id, "xml") {
        Ok(value) => value,
        Err(error) => return delivery_error_response(error),
    };
    if let Err(error) = docgen_document_delivery::public_document_summary(&state.db, &claims).await {
        return delivery_error_response(error);
    }
    let (xml, source, hash, filename) = match official_xml(&state.db, claims.business_id, claims.document_id).await {
        Ok(value) => value,
        Err(error) => return support_error_response(error),
    };
    if claims.xml_sha256.as_deref() != Some(hash.as_str()) {
        return api_error(StatusCode::GONE, "delivery_xml_changed", "The official XML bound to this secure delivery link is no longer available with the expected checksum.");
    }
    if let Err(error) = docgen_document_delivery::record_public_event(&state.db, &claims, "xml_downloaded").await {
        warn!(%error, document_id=%claims.document_id, "failed to record customer XML download");
    }
    let mut response = (StatusCode::OK, xml).into_response();
    response.headers_mut().insert(header::CONTENT_TYPE, HeaderValue::from_static("application/xml; charset=utf-8"));
    if let Ok(value) = HeaderValue::from_str(&format!("attachment; filename=\"{}\"", header_safe_filename(&filename))) {
        response.headers_mut().insert(header::CONTENT_DISPOSITION, value);
    }
    if let Ok(value) = HeaderValue::from_str(&source) { response.headers_mut().insert("x-zatca-evidence-source", value); }
    if let Ok(value) = HeaderValue::from_str(&hash) { response.headers_mut().insert("x-zatca-evidence-sha256", value); }
    response.headers_mut().insert(header::CACHE_CONTROL, HeaderValue::from_static("private, no-store"));
    response
}

fn delivery_error_response(error: docgen_document_delivery::DeliveryError) -> Response {
    let code = error.code();
    match error {
        docgen_document_delivery::DeliveryError::Invalid(message) => api_error_detail(StatusCode::BAD_REQUEST, code, message),
        docgen_document_delivery::DeliveryError::NotFound => api_error(StatusCode::NOT_FOUND, code, "Document delivery resource was not found."),
        docgen_document_delivery::DeliveryError::Lifecycle(message) => api_error_detail(StatusCode::CONFLICT, code, message),
        docgen_document_delivery::DeliveryError::InvalidToken => api_error(StatusCode::FORBIDDEN, code, "Secure delivery token is invalid."),
        docgen_document_delivery::DeliveryError::ExpiredToken => api_error(StatusCode::GONE, code, "Secure delivery token has expired."),
        docgen_document_delivery::DeliveryError::Configuration(message) => api_error_detail(StatusCode::SERVICE_UNAVAILABLE, code, message),
        docgen_document_delivery::DeliveryError::Smtp(message) => api_error_detail(StatusCode::BAD_GATEWAY, code, message),
        docgen_document_delivery::DeliveryError::MailerRetryable(message) => api_error_detail(StatusCode::BAD_GATEWAY, code, message),
        docgen_document_delivery::DeliveryError::MailerPermanent(message) => api_error_detail(StatusCode::BAD_GATEWAY, code, message),
        docgen_document_delivery::DeliveryError::Database(error) => {
            warn!(%error, "Rust customer-delivery database operation failed");
            api_error(StatusCode::SERVICE_UNAVAILABLE, code, "Customer delivery data is temporarily unavailable.")
        }
        docgen_document_delivery::DeliveryError::Json(error) => api_error_detail(StatusCode::BAD_REQUEST, code, error.to_string()),
    }
}

fn html_escape(value:&str)->String{value.replace('&',"&amp;").replace('<',"&lt;").replace('>',"&gt;").replace('\"',"&quot;").replace('\'',"&#39;")}


// Historical GET paths keep strict command resolvers separate.
async fn scoped_document_retained_read(state:&AppState,principal:&Principal,headers:&HeaderMap,query_business:Option<&str>,document_id:&str)->Result<(Uuid,BillingAccess,Uuid),Response>{
    let document_id=parse_uuid(document_id,"invalid_document_id","The document id is invalid.")?;
    let (business,access)=resolve_business_read_access(state,principal,selected_business(headers,query_business)).await?;
    let business_id=Uuid::parse_str(&business.business_id).map_err(|_|api_error(StatusCode::SERVICE_UNAVAILABLE,"business_context_invalid","Business context is invalid."))?;
    match get_document(&state.db,business_id,document_id,state.document_read_options.phase2_enabled).await{
        Ok(Some(document))=>{if document.workspace_area=="phase2"&&!access.has_zatca_access{return Err(billing_error(true));} if document.workspace_area!="phase2"&&!access.has_general_access{return Err(billing_error(false));}}
        Ok(None)=>return Err(api_error(StatusCode::NOT_FOUND,"document_not_found","Document was not found.")),
        Err(error)=>return Err(document_read_error_response(error)),
    }
    Ok((business_id,access,document_id))
}

async fn artifact_handler_retained_read(state: AppState, principal: Principal, document_id: String, query: SupportQuery, headers: HeaderMap, as_attachment: bool) -> Response {
    let (business_id, _access, document_id) = match scoped_document_retained_read(&state, &principal, &headers, query.business_id.as_deref(), &document_id).await { Ok(v)=>v, Err(r)=>return r };
    let record = match query.artifact_id {
        Some(artifact_id) => match get_artifact_by_id_for_stream(&state.db, business_id, document_id, artifact_id).await { Ok(v)=>v, Err(e)=>return support_error_response(e) },
        None => match get_artifact_for_stream(&state.db, business_id, document_id, query.format.as_deref()).await { Ok(v)=>v, Err(e)=>return support_error_response(e) },
    };
    let allowed = if record.preview_artifact() { true } else if as_attachment { record.download_allowed() } else { record.preview_allowed() };
    if !allowed { return api_error(StatusCode::CONFLICT, "artifact_lifecycle_blocked", "The artifact is not available in the current document/ZATCA lifecycle state."); }
    let path = match resolve_media_path(&state.media_root, &record.file, &["documents/artifacts/"]).await { Ok(v)=>v, Err(r)=>return r };
    if as_attachment {
        let action = if record.phase2() { "zatca.phase2.artifact_downloaded" } else { "document.artifact_downloaded" };
        if let Err(error) = record_evidence_access(&state.db, Some(principal.user_id), document_id, action, json!({"artifact_id": record.artifact_id, "format": record.kind, "runtime_owner":"rust"})).await {
            return support_error_response(error);
        }
    }
    stream_file(path, &record.mime_type, &record.safe_filename(), as_attachment, record.size_bytes).await
}
