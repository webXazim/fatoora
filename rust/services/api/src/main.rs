mod business_api;
mod letterhead_api;
mod support_api;
mod zatca_scale_api;
mod zatca_compliance_audit_api;
mod zatca_operations_branch_api;
mod zatca_outages_api;
#[cfg(test)] mod zatca_outages_qualification;
mod zatca_external_integrations_api;
mod platform_operations_api;

use std::{
    net::{IpAddr, Ipv4Addr, SocketAddr, TcpStream},
    process::ExitCode,
    sync::Arc,
    time::{Duration, Instant},
};

use axum::{
    body::Body,
    extract::{DefaultBodyLimit, Extension, Path as AxumPath, Query, State},
    http::{header::AUTHORIZATION, HeaderMap, HeaderName, Request, StatusCode},
    middleware::{self, Next},
    response::{IntoResponse, Response},
    routing::{delete, get, post, put},
    Json, Router,
};
use docgen_auth::{
    resolve_billing_access, resolve_business, AuthError, BillingAccess, BusinessContext, BusinessError,
    JwtConfig, JwtVerifier, Principal,
};
use docgen_database::{connect as connect_database, ready as database_ready};
use docgen_document_delivery::DeliveryRuntimeConfig;
use docgen_documents::{
    archive_document_authoritative, create_document_authoritative, delete_document_authoritative, financial_parity, get_document,
    issue_document_authoritative, list_documents, prepare_generation_authoritative,
    transition_general_document_authoritative, update_document_authoritative, ensure_phase2_snapshot_authoritative, prepare_phase2_compliance_sample_authoritative, CreateDocumentRequest, DocumentListFilter, DocumentMutationError,
    DocumentReadError, GenerateDocumentRequest, GeneralWorkflowTransitionRequest, IssueDocumentRequest, Phase2ComplianceSampleRequest, ReadOptions, UpdateDocumentRequest,
};
use docgen_runtime_config::RuntimeConfig;
use docgen_generation::{enqueue_preview_render_job, enqueue_render_job, get_generation_job_status, GenerationError};
use docgen_zatca_orchestration::{enqueue_phase2_submission, get_orchestration_status, SubmitError, SubmitRequest};
use docgen_zatca_control::{enqueue_compliance_check, enqueue_local_validation, enqueue_onboarding, enqueue_production_csid, enqueue_credential_renewal, record_production_csid_revocation, BeginOnboardingRequest, RenewCredentialRequest, RevokeCredentialRequest, ComplianceCheckRequest, LocalValidationRequest, EnqueueError as ComplianceEnqueueError};
use serde::{Deserialize, Serialize};
use serde_json::{json, Value};
use sqlx::PgPool;
use tokio::net::TcpListener;
use tower::ServiceBuilder;
use tower_http::{
    catch_panic::CatchPanicLayer,
    request_id::{MakeRequestUuid, PropagateRequestIdLayer, SetRequestIdLayer},
    timeout::TimeoutLayer,
    trace::TraceLayer,
};
use tracing::{error, info, warn};
use uuid::Uuid;

const SERVICE_NAME: &str = "docgen-rust-api";
const VERSION: &str = env!("CARGO_PKG_VERSION");
const BUILD_SHA: &str = match option_env!("DOCGEN_RUST_BUILD_SHA") {
    Some(value) => value,
    None => "unknown",
};

#[derive(Clone)]
struct AppState {
    db: PgPool,
    auth: Arc<JwtVerifier>,
    started_at: Instant,
    document_read_options: ReadOptions,
    job_subject_prefix: String,
    media_root: std::path::PathBuf,
    attachment_request_max_bytes: usize,
    delivery: Arc<DeliveryRuntimeConfig>,
}

#[derive(Serialize)]
struct HealthResponse<'a> {
    status: &'a str,
    service: &'a str,
}

#[derive(Serialize)]
struct ReadyResponse<'a> {
    status: &'a str,
    service: &'a str,
    database: &'a str,
    auth: &'a str,
    document_runtime: &'a str,
    generation: &'a str,
    business_runtime: &'a str,
}

#[derive(Serialize)]
struct VersionResponse<'a> {
    service: &'a str,
    version: &'a str,
    build_sha: &'a str,
    uptime_seconds: u64,
}

#[derive(Debug, Deserialize)]
struct ContextQuery {
    business_id: Option<String>,
}

#[derive(Debug, Deserialize)]
struct GenerationStatusQuery {
    business_id: Option<String>,
    #[serde(default)]
    wait_ms: u64,
}

#[derive(Debug, Deserialize)]
struct DocumentsQuery {
    business_id: Option<String>,
    actions: Option<String>,
    document_code: Option<String>,
    workspace: Option<String>,
    area: Option<String>,
    phase2_lane: Option<String>,
    lane: Option<String>,
    status: Option<String>,
    definition_code: Option<String>,
    definition: Option<String>,
    search: Option<String>,
    issue_date_from: Option<String>,
    issue_date_to: Option<String>,
    created_from: Option<String>,
    created_to: Option<String>,
    min_total: Option<String>,
    max_total: Option<String>,
    cursor: Option<String>,
    limit: Option<usize>,
}

impl DocumentsQuery {
    fn into_filter(self) -> DocumentListFilter {
        DocumentListFilter {
            status: self.status,
            definition_code: self.definition_code.or(self.definition),
            search: self.search,
            workspace: self.workspace.or(self.area),
            phase2_lane: self.phase2_lane.or(self.lane),
            issue_date_from: self.issue_date_from,
            issue_date_to: self.issue_date_to,
            created_from: self.created_from,
            created_to: self.created_to,
            min_total: self.min_total,
            max_total: self.max_total,
            cursor: self.cursor,
            limit: self.limit,
        }
    }
}

#[derive(Debug, Deserialize)]
struct GenerationCreateRequest {
    document_id: String,
    requested_format: Option<String>,
    #[serde(default)]
    promote_artifact: bool,
    #[serde(default)]
    preview_only: bool,
    #[serde(default)]
    pdf_variant: Option<String>,
}

#[derive(Debug, Deserialize)]
struct CreateAndGenerateRequest {
    document_code: String,
    #[serde(default)]
    payload: serde_json::Value,
    #[serde(default)]
    requested_format: Option<String>,
    #[serde(default)]
    template_version_id: Option<Uuid>,
    #[serde(default)]
    seller_party_id: Option<Uuid>,
    #[serde(default)]
    buyer_party_id: Option<Uuid>,
    #[serde(default)]
    issue_date: Option<chrono::NaiveDate>,
    #[serde(default)]
    due_date: Option<chrono::NaiveDate>,
    #[serde(default)]
    currency: Option<String>,
    #[serde(default)]
    workspace_area: Option<String>,
    #[serde(default)]
    phase2_lane: Option<String>,
    #[serde(default)]
    zatca_environment: Option<String>,
    #[serde(default)]
    document_mode: Option<String>,
    #[serde(default)]
    invoice_profile: Option<String>,
}

#[derive(Serialize)]
struct RuntimeContextResponse {
    user: RuntimeUser,
    business: docgen_auth::BusinessContext,
}

#[derive(Serialize)]
struct RuntimeUser {
    id: i64,
    username: String,
    is_staff: bool,
    is_superuser: bool,
}

#[tokio::main]
async fn main() -> ExitCode {
    match std::env::args().nth(1).as_deref() {
        Some("probe-live") => return probe_live(),
        Some("probe-build") => return probe_build(),
        Some("probe-letterhead-storage") => {
            let root = std::env::var("RUNTIME_MEDIA_ROOT").unwrap_or_else(|_| "/app/media".into());
            return match letterhead_api::probe_storage(std::path::Path::new(&root)).await {
                Ok(()) => { println!("PASS: Private letterhead staging, promotion, readback and cleanup."); ExitCode::SUCCESS }
                Err(error) => { eprintln!("Letterhead storage is not ready: {error}"); ExitCode::FAILURE }
            };
        }
        Some("probe-runtime-readiness") => return probe_runtime_readiness().await,
        _ => {}
    }

    match run().await {
        Ok(()) => ExitCode::SUCCESS,
        Err(error) => {
            eprintln!("docgen-rust-api startup failed: {error}");
            ExitCode::FAILURE
        }
    }
}

fn probe_build() -> ExitCode {
    println!("{SERVICE_NAME} {VERSION} {BUILD_SHA}");
    if BUILD_SHA == "unknown" {
        eprintln!("runtime build identity is missing");
        ExitCode::FAILURE
    } else {
        ExitCode::SUCCESS
    }
}

async fn probe_runtime_readiness() -> ExitCode {
    let config = match RuntimeConfig::from_env() {
        Ok(value) => value,
        Err(error) => {
            eprintln!("Runtime readiness probe could not load configuration: {error}");
            return ExitCode::FAILURE;
        }
    };
    let pool = match connect_database(&config.db).await {
        Ok(value) => value,
        Err(error) => {
            eprintln!("Runtime readiness probe could not connect to PostgreSQL: {error}");
            return ExitCode::FAILURE;
        }
    };
    if let Err(error) = database_ready(&pool).await {
        eprintln!("Runtime database readiness failed: {error}");
        return ExitCode::FAILURE;
    }
    if let Err(error) = docgen_business_runtime::readiness(&pool).await {
        eprintln!("Business runtime readiness failed: {error}");
        return ExitCode::FAILURE;
    }
    println!("PASS: Rust API runtime/database readiness probe completed.");
    ExitCode::SUCCESS
}

async fn run() -> Result<(), Box<dyn std::error::Error + Send + Sync>> {
    let config = RuntimeConfig::from_env()?;
    docgen_telemetry::init(config.log_format);

    let auth_config = JwtConfig::from_env()?;
    let auth = Arc::new(JwtVerifier::new(&auth_config)?);

    info!(
        service = SERVICE_NAME,
        version = VERSION,
        build_sha = BUILD_SHA,
        bind_addr = %config.bind_addr,
        db_host = %config.db.host,
        db_name = %config.db.name,
        db_pool_max = config.db.max_connections,
        document_max_page_size = config.document_max_page_size,
        phase2_reads_enabled = config.phase2_reads_enabled,
        "starting Rust runtime"
    );

    let db = connect_database(&config.db).await?;
    database_ready(&db).await?;
    docgen_business_runtime::readiness(&db).await?;

    let state = AppState {
        db,
        auth,
        started_at: Instant::now(),
        document_read_options: ReadOptions {
            max_page_size: config.document_max_page_size,
            phase2_enabled: config.phase2_reads_enabled,
        },
        job_subject_prefix: config.job_subject_prefix.clone(),
        media_root: config.media_root.clone(),
        attachment_request_max_bytes: config.attachment_request_max_bytes,
        delivery: Arc::new(DeliveryRuntimeConfig::from_env()?),
    };

    let request_id_header = HeaderName::from_static("x-request-id");
    let middleware_stack = ServiceBuilder::new()
        .layer(SetRequestIdLayer::new(
            request_id_header.clone(),
            MakeRequestUuid,
        ))
        .layer(TraceLayer::new_for_http().make_span_with(|request: &Request<_>| {
            let request_id = request
                .headers()
                .get("x-request-id")
                .and_then(|value| value.to_str().ok())
                .unwrap_or("unknown");
            tracing::info_span!(
                "http_request",
                request_id = %request_id,
                method = %request.method(),
                uri = %request.uri(),
            )
        }))
        .layer(PropagateRequestIdLayer::new(request_id_header))
        .layer(TimeoutLayer::with_status_code(
            StatusCode::GATEWAY_TIMEOUT,
            config.request_timeout,
        ))
        .layer(CatchPanicLayer::new());

    let protected = Router::new()
        .route("/auth/context", get(auth_context))
        .route("/platform/operations/access", get(platform_operations_api::access_handler))
        .route("/platform/operations/access/", get(platform_operations_api::access_handler))
        .route("/platform/operations/overview", get(platform_operations_api::overview_handler))
        .route("/platform/operations/overview/", get(platform_operations_api::overview_handler))
        .route("/platform/operations/support-actions", post(platform_operations_api::support_action_handler))
        .route("/platform/operations/support-actions/", post(platform_operations_api::support_action_handler))
        .route("/business-accounts", get(business_api::businesses_list).post(business_api::business_create))
        .route("/business-accounts/", get(business_api::businesses_list).post(business_api::business_create))
        .route("/business-accounts/{business_id}", get(business_api::business_detail).put(business_api::business_update).patch(business_api::business_update).delete(business_api::business_delete))
        .route("/business-accounts/{business_id}/", get(business_api::business_detail).put(business_api::business_update).patch(business_api::business_update).delete(business_api::business_delete))
        .route("/business-accounts/{business_id}/profile", get(business_api::business_profile_detail).put(business_api::business_profile_update).patch(business_api::business_profile_update))
        .route("/business-accounts/{business_id}/profile/", get(business_api::business_profile_detail).put(business_api::business_profile_update).patch(business_api::business_profile_update))
        .route("/business-accounts/{business_id}/letterheads", get(letterhead_api::library_handler).post(letterhead_api::create_handler))
        .route("/business-accounts/{business_id}/letterheads/", get(letterhead_api::library_handler).post(letterhead_api::create_handler))
        .route("/business-accounts/{business_id}/letterheads/defaults", put(letterhead_api::set_default_handler).delete(letterhead_api::clear_default_handler))
        .route("/business-accounts/{business_id}/letterheads/defaults/", put(letterhead_api::set_default_handler).delete(letterhead_api::clear_default_handler))
        .route("/business-accounts/{business_id}/letterheads/{profile_id}", axum::routing::patch(letterhead_api::update_profile_handler))
        .route("/business-accounts/{business_id}/letterheads/{profile_id}/", axum::routing::patch(letterhead_api::update_profile_handler))
        .route("/business-accounts/{business_id}/letterheads/{profile_id}/versions", post(letterhead_api::replace_version_handler))
        .route("/business-accounts/{business_id}/letterheads/{profile_id}/versions/", post(letterhead_api::replace_version_handler))
        .route("/business-accounts/{business_id}/letterheads/{profile_id}/versions/{version_id}/calibration", axum::routing::patch(letterhead_api::calibrate_handler))
        .route("/business-accounts/{business_id}/letterheads/{profile_id}/versions/{version_id}/calibration/", axum::routing::patch(letterhead_api::calibrate_handler))
        .route("/business-accounts/{business_id}/letterheads/{profile_id}/archive", post(letterhead_api::archive_handler))
        .route("/business-accounts/{business_id}/letterheads/{profile_id}/archive/", post(letterhead_api::archive_handler))
        .route("/business-accounts/{business_id}/letterheads/{profile_id}/restore", post(letterhead_api::restore_handler))
        .route("/business-accounts/{business_id}/letterheads/{profile_id}/restore/", post(letterhead_api::restore_handler))
        .route("/business-accounts/{business_id}/letterheads/{profile_id}/versions/{version_id}/asset/{asset}", get(letterhead_api::asset_handler))
        .route("/business-accounts/{business_id}/letterheads/{profile_id}/versions/{version_id}/asset/{asset}/", get(letterhead_api::asset_handler))
        .route("/parties", get(business_api::parties_list).post(business_api::party_create))
        .route("/parties/", get(business_api::parties_list).post(business_api::party_create))
        .route("/parties/{party_id}", get(business_api::party_detail).put(business_api::party_update).patch(business_api::party_update).delete(business_api::party_delete))
        .route("/parties/{party_id}/", get(business_api::party_detail).put(business_api::party_update).patch(business_api::party_update).delete(business_api::party_delete))
        .route("/document-definitions", get(business_api::definitions_list))
        .route("/document-definitions/", get(business_api::definitions_list))
        .route("/document-definitions/relation-matrix", get(business_api::definition_relation_matrix))
        .route("/document-definitions/relation-matrix/", get(business_api::definition_relation_matrix))
        .route("/document-definitions/{code}/workflow", get(business_api::definition_workflow))
        .route("/document-definitions/{code}/workflow/", get(business_api::definition_workflow))
        .route("/document-definitions/{code}/ui-schema", get(business_api::definition_ui_schema))
        .route("/document-definitions/{code}/ui-schema/", get(business_api::definition_ui_schema))
        .route("/document-definitions/{code}", get(business_api::definition_detail))
        .route("/document-definitions/{code}/", get(business_api::definition_detail))
        .route("/document-sequences", get(business_api::sequences_list).post(business_api::sequence_create))
        .route("/document-sequences/", get(business_api::sequences_list).post(business_api::sequence_create))
        .route("/document-sequences/bootstrap", post(business_api::sequence_bootstrap))
        .route("/document-sequences/bootstrap/", post(business_api::sequence_bootstrap))
        .route("/document-sequences/{sequence_id}/preview-next-number", get(business_api::sequence_preview))
        .route("/document-sequences/{sequence_id}/preview-next-number/", get(business_api::sequence_preview))
        .route("/document-sequences/{sequence_id}", get(business_api::sequence_detail).put(business_api::sequence_update).patch(business_api::sequence_update).delete(business_api::sequence_delete))
        .route("/document-sequences/{sequence_id}/", get(business_api::sequence_detail).put(business_api::sequence_update).patch(business_api::sequence_update).delete(business_api::sequence_delete))
        .route("/templates", get(business_api::templates_list))
        .route("/templates/", get(business_api::templates_list))
        .route("/templates/{template_id}", get(business_api::template_detail))
        .route("/templates/{template_id}/", get(business_api::template_detail))
        .route("/template-versions", get(business_api::template_versions_list))
        .route("/template-versions/", get(business_api::template_versions_list))
        .route("/template-versions/{version_id}", get(business_api::template_version_detail))
        .route("/template-versions/{version_id}/", get(business_api::template_version_detail))
        .route("/billing/content", get(business_api::billing_content_handler))
        .route("/billing/content/", get(business_api::billing_content_handler))
        .route("/billing/account-overview", get(business_api::billing_account_overview_handler))
        .route("/billing/account-overview/", get(business_api::billing_account_overview_handler))
        .route("/billing/access", get(business_api::billing_access_handler))
        .route("/billing/access/", get(business_api::billing_access_handler))
        .route("/features", get(business_api::features_handler))
        .route("/features/", get(business_api::features_handler))

        .route("/documents", get(documents_list).post(document_create))
        .route("/documents/", get(documents_list).post(document_create))
        .route("/documents/access", get(document_access))
        .route("/documents/access/", get(document_access))
        .route("/documents/phase2", get(phase2_documents_list))
        .route("/documents/phase2/", get(phase2_documents_list))
        .route("/documents/phase2/create-and-generate", post(phase2_create_and_generate_disabled))
        .route("/documents/phase2/create-and-generate/", post(phase2_create_and_generate_disabled))
        .route("/documents/create-and-generate", post(document_create_and_generate))
        .route("/documents/create-and-generate/", post(document_create_and_generate))
        .route("/documents/{document_id}", get(document_detail).patch(document_update).delete(document_delete))
        .route("/documents/{document_id}/", get(document_detail).patch(document_update).delete(document_delete))
        .route("/documents/{document_id}/generate", post(document_generate))
        .route("/documents/{document_id}/generate/", post(document_generate))
        .route("/documents/{document_id}/issue", post(document_issue))
        .route("/documents/{document_id}/issue/", post(document_issue))
        .route("/documents/{document_id}/workflow-transition", post(document_workflow_transition))
        .route("/documents/{document_id}/workflow-transition/", post(document_workflow_transition))
        .route("/documents/{document_id}/workflow-state", get(support_api::workflow_state_handler))
        .route("/documents/{document_id}/workflow-state/", get(support_api::workflow_state_handler))
        .route("/documents/{document_id}/archive", post(document_archive))
        .route("/documents/{document_id}/archive/", post(document_archive))
        .route("/documents/{document_id}/financial-parity", get(document_financial_parity))
        .route("/documents/overview-summary", get(support_api::documents_overview_handler))
        .route("/documents/overview-summary/", get(support_api::documents_overview_handler))
        .route("/documents/report-register", get(support_api::general_report_handler))
        .route("/documents/report-register/", get(support_api::general_report_handler))
        .route("/documents/audit-events", get(support_api::general_audit_handler))
        .route("/documents/audit-events/", get(support_api::general_audit_handler))
        .route("/documents/workflow-registry", get(support_api::workflow_registry_handler))
        .route("/documents/workflow-registry/", get(support_api::workflow_registry_handler))
        .route("/documents/upload-policy", get(support_api::upload_policy_handler))
        .route("/documents/upload-policy/", get(support_api::upload_policy_handler))
        .route("/documents/{document_id}/attachments", get(support_api::attachments_get_handler).post(support_api::attachments_post_handler))
        .route("/documents/{document_id}/attachments/", get(support_api::attachments_get_handler).post(support_api::attachments_post_handler))
        .route("/documents/{document_id}/attachments/{attachment_id}", axum::routing::delete(support_api::attachment_delete_handler).patch(support_api::attachment_access_handler))
        .route("/documents/{document_id}/attachments/{attachment_id}/", axum::routing::delete(support_api::attachment_delete_handler).patch(support_api::attachment_access_handler))
        .route("/documents/{document_id}/attachments/{attachment_id}/download", get(support_api::attachment_download_handler))
        .route("/documents/{document_id}/attachments/{attachment_id}/download/", get(support_api::attachment_download_handler))
        .route("/documents/{document_id}/artifacts", get(support_api::artifacts_get_handler))
        .route("/documents/{document_id}/artifacts/", get(support_api::artifacts_get_handler))
        .route("/documents/{document_id}/preview", get(support_api::artifact_preview_handler))
        .route("/documents/{document_id}/preview/", get(support_api::artifact_preview_handler))
        .route("/documents/{document_id}/download", get(support_api::artifact_download_handler))
        .route("/documents/{document_id}/download/", get(support_api::artifact_download_handler))
        .route("/documents/{document_id}/money-summary", get(support_api::document_money_summary_handler))
        .route("/documents/{document_id}/money-summary/", get(support_api::document_money_summary_handler))
        .route("/documents/{document_id}/money-entries", get(support_api::document_money_entries_handler))
        .route("/documents/{document_id}/money-entries/", get(support_api::document_money_entries_handler))
        .route("/documents/{document_id}/relations", get(support_api::relations_handler))
        .route("/documents/{document_id}/relations/", get(support_api::relations_handler))
        .route("/documents/{document_id}/related-actions", get(support_api::related_actions_handler))
        .route("/documents/{document_id}/related-actions/", get(support_api::related_actions_handler))
        .route("/documents/{document_id}/related-prefill", post(support_api::related_prefill_handler))
        .route("/documents/{document_id}/related-prefill/", post(support_api::related_prefill_handler))
        .route("/documents/{document_id}/create-related-draft", post(support_api::related_draft_handler))
        .route("/documents/{document_id}/create-related-draft/", post(support_api::related_draft_handler))
        .route("/documents/{document_id}/relationship-guide", get(support_api::relationship_guide_handler))
        .route("/documents/{document_id}/relationship-guide/", get(support_api::relationship_guide_handler))
        .route("/documents/{document_id}/create-zatca-phase2-copy", post(support_api::phase2_copy_handler))
        .route("/documents/{document_id}/create-zatca-phase2-copy/", post(support_api::phase2_copy_handler))
        .route("/documents/{document_id}/create-corrected-invoice", post(support_api::corrected_phase2_invoice_handler))
        .route("/documents/{document_id}/create-corrected-invoice/", post(support_api::corrected_phase2_invoice_handler))
        .route("/documents/{document_id}/create-credit-note", post(support_api::credit_note_handler))
        .route("/documents/{document_id}/create-credit-note/", post(support_api::credit_note_handler))
        .route("/documents/{document_id}/create-debit-note", post(support_api::debit_note_handler))
        .route("/documents/{document_id}/create-debit-note/", post(support_api::debit_note_handler))
        .route("/documents/{document_id}/reverse", post(support_api::reverse_handler))
        .route("/documents/{document_id}/reverse/", post(support_api::reverse_handler))
                .route("/documents/{document_id}/phase2-generate-pdf", post(support_api::phase2_generate_pdf_handler))
        .route("/documents/{document_id}/phase2-generate-pdf/", post(support_api::phase2_generate_pdf_handler))
.route("/documents/{document_id}/phase2-audit-trail", get(support_api::phase2_audit_handler))
        .route("/documents/{document_id}/phase2-audit-trail/", get(support_api::phase2_audit_handler))
        .route("/documents/{document_id}/zatca-xml", get(support_api::zatca_xml_handler))
        .route("/documents/{document_id}/zatca-xml/", get(support_api::zatca_xml_handler))
        .route("/documents/{document_id}/reporting-recovery", get(support_api::reporting_recovery_handler))
        .route("/documents/{document_id}/reporting-recovery/", get(support_api::reporting_recovery_handler))
        .route("/documents/{document_id}/retry-reporting", post(support_api::retry_reporting_handler))
        .route("/documents/{document_id}/retry-reporting/", post(support_api::retry_reporting_handler))
        .route("/documents/{document_id}/send-to-customer", post(support_api::send_to_customer_handler))
        .route("/documents/{document_id}/send-to-customer/", post(support_api::send_to_customer_handler))
        .route("/documents/{document_id}/delivery-history", get(support_api::delivery_history_handler))
        .route("/documents/{document_id}/delivery-history/", get(support_api::delivery_history_handler))
        .route("/finance", get(support_api::finance_entries_handler))
        .route("/finance/", get(support_api::finance_entries_handler))
        .route("/finance/summary", get(support_api::finance_summary_handler))
        .route("/finance/summary/", get(support_api::finance_summary_handler))
        .route("/business-accounts/finance-summary", get(support_api::finance_summary_handler))
        .route("/business-accounts/finance-summary/", get(support_api::finance_summary_handler))
        .route("/generation/jobs", post(create_generation_job))
        .route("/generation/jobs/", post(create_generation_job))
        .route("/generation/jobs/{job_id}", get(generation_job_status))
        .route("/generation/jobs/{job_id}/", get(generation_job_status))
        .route("/zatca/phase2-register", get(zatca_scale_api::register_handler))
        .route("/zatca/phase2-register/", get(zatca_scale_api::register_handler))
        .route("/zatca/phase2-register/export", get(zatca_scale_api::register_export_handler))
        .route("/zatca/phase2-register/export/", get(zatca_scale_api::register_export_handler))
        .route("/zatca/saved-views", get(zatca_scale_api::saved_views_list_handler).post(zatca_scale_api::saved_view_create_handler))
        .route("/zatca/saved-views/", get(zatca_scale_api::saved_views_list_handler).post(zatca_scale_api::saved_view_create_handler))
        .route("/zatca/saved-views/{view_id}", delete(zatca_scale_api::saved_view_delete_handler))
        .route("/zatca/saved-views/{view_id}/", delete(zatca_scale_api::saved_view_delete_handler))
        .route("/zatca/compliance-reports", get(zatca_compliance_audit_api::compliance_reports_handler))
        .route("/zatca/compliance-reports/", get(zatca_compliance_audit_api::compliance_reports_handler))
        .route("/zatca/compliance-reports/export", get(zatca_compliance_audit_api::compliance_reports_export_handler))
        .route("/zatca/compliance-reports/export/", get(zatca_compliance_audit_api::compliance_reports_export_handler))
        .route("/zatca/compliance-reports/evidence-manifest", get(zatca_compliance_audit_api::compliance_evidence_manifest_handler))
        .route("/zatca/compliance-reports/evidence-manifest/", get(zatca_compliance_audit_api::compliance_evidence_manifest_handler))
        .route("/zatca/audit-trail", get(zatca_compliance_audit_api::audit_trail_handler))
        .route("/zatca/audit-trail/", get(zatca_compliance_audit_api::audit_trail_handler))
        .route("/zatca/audit-trail/export", get(zatca_compliance_audit_api::audit_trail_export_handler))
        .route("/zatca/audit-trail/export/", get(zatca_compliance_audit_api::audit_trail_export_handler))
        .route("/zatca/outage-events", get(zatca_outages_api::list_handler).post(zatca_outages_api::record_handler))
        .route("/zatca/outage-events/", get(zatca_outages_api::list_handler).post(zatca_outages_api::record_handler))
        .route("/zatca/submission-operations", get(zatca_operations_branch_api::submission_operations_handler))
        .route("/zatca/submission-operations/", get(zatca_operations_branch_api::submission_operations_handler))
        .route("/zatca/submission-operations/alerts/{alert_id}/acknowledge", post(zatca_operations_branch_api::acknowledge_alert_handler))
        .route("/zatca/submission-operations/alerts/{alert_id}/acknowledge/", post(zatca_operations_branch_api::acknowledge_alert_handler))
        .route("/zatca/issuing-branches", get(zatca_operations_branch_api::branches_list_handler).post(zatca_operations_branch_api::branch_create_handler))
        .route("/zatca/issuing-branches/", get(zatca_operations_branch_api::branches_list_handler).post(zatca_operations_branch_api::branch_create_handler))
        .route("/zatca/issuing-branches/{branch_id}", put(zatca_operations_branch_api::branch_update_handler))
        .route("/zatca/issuing-branches/{branch_id}/", put(zatca_operations_branch_api::branch_update_handler))
        .route("/zatca/issuing-branches/{branch_id}/lifecycle", post(zatca_operations_branch_api::branch_lifecycle_handler))
        .route("/zatca/issuing-branches/{branch_id}/lifecycle/", post(zatca_operations_branch_api::branch_lifecycle_handler))
        .route("/zatca/external-integrations", get(zatca_external_integrations_api::list_handler).post(zatca_external_integrations_api::create_handler))
        .route("/zatca/external-integrations/", get(zatca_external_integrations_api::list_handler).post(zatca_external_integrations_api::create_handler))
        .route("/zatca/external-integrations/{integration_id}", put(zatca_external_integrations_api::update_handler))
        .route("/zatca/external-integrations/{integration_id}/", put(zatca_external_integrations_api::update_handler))
        .route("/zatca/external-integrations/{integration_id}/lifecycle", post(zatca_external_integrations_api::lifecycle_handler))
        .route("/zatca/external-integrations/{integration_id}/lifecycle/", post(zatca_external_integrations_api::lifecycle_handler))
        .route("/zatca/external-integrations/{integration_id}/rotate-credential", post(zatca_external_integrations_api::rotate_handler))
        .route("/zatca/external-integrations/{integration_id}/rotate-credential/", post(zatca_external_integrations_api::rotate_handler))
        .route("/zatca/document-records/submit-document/{document_id}", post(zatca_submit_document))
        .route("/zatca/document-records/submit-document/{document_id}/", post(zatca_submit_document))
        .route("/zatca/document-records/validate-document/{document_id}", post(zatca_validate_document))
        .route("/zatca/document-records/validate-document/{document_id}/", post(zatca_validate_document))
        .route("/zatca/document-records/compliance-check/{document_id}", post(zatca_compliance_check))
        .route("/zatca/document-records/compliance-check/{document_id}/", post(zatca_compliance_check))
        .route("/zatca/document-records/orchestration-run/{run_id}", get(zatca_orchestration_status))
        .route("/zatca/document-records/orchestration-run/{run_id}/", get(zatca_orchestration_status))
        .route("/zatca/integration-profiles/{profile_id}/prepare-compliance-sample", post(zatca_prepare_compliance_sample))
        .route("/zatca/integration-profiles/{profile_id}/prepare-compliance-sample/", post(zatca_prepare_compliance_sample))
        .route("/zatca/integration-profiles/{profile_id}/begin-onboarding", post(zatca_begin_onboarding))
        .route("/zatca/integration-profiles/{profile_id}/begin-onboarding/", post(zatca_begin_onboarding))
        .route("/zatca/integration-profiles/{profile_id}/request-production-csid", post(zatca_request_production_csid))
        .route("/zatca/integration-profiles/{profile_id}/request-production-csid/", post(zatca_request_production_csid))
        .route("/zatca/integration-profiles/{profile_id}/renew-credential", post(zatca_renew_credential))
        .route("/zatca/integration-profiles/{profile_id}/renew-credential/", post(zatca_renew_credential))
        .route("/zatca/integration-profiles/{profile_id}/revoke-credential", post(zatca_revoke_credential))
        .route("/zatca/integration-profiles/{profile_id}/revoke-credential/", post(zatca_revoke_credential))
        .layer(DefaultBodyLimit::max(state.attachment_request_max_bytes))
        .route_layer(middleware::from_fn_with_state(state.clone(), authenticate_request));

    // Explicit staging-only candidate routes. Authentication precedes access;
    // only prospective assignment writes are admitted, under a separate opt-in.
    // No attendance, correction executor, payment or financial posting routes.
    let public_delivery = Router::new()
        .route("/integrations/v1/oauth/token", post(zatca_external_integrations_api::token_handler))
        .route("/integrations/v1/oauth/token/", post(zatca_external_integrations_api::token_handler))
        .route("/integrations/v1/invoices", post(zatca_external_integrations_api::invoice_ingress_handler))
        .route("/integrations/v1/invoices/", post(zatca_external_integrations_api::invoice_ingress_handler))
        .route("/public/document-verifications/{code}", get(business_api::public_verification_handler))
        .route("/public/document-verifications/{code}/", get(business_api::public_verification_handler))
        .route("/public/document-verifications/{code}/attachments/{attachment_id}", get(support_api::public_verification_attachment_download_handler))
        .route("/public/document-verifications/{code}/attachments/{attachment_id}/", get(support_api::public_verification_attachment_download_handler))
        .route("/documents/{document_id}/customer-delivery", get(support_api::public_delivery_page_handler))
        .route("/documents/{document_id}/customer-delivery/", get(support_api::public_delivery_page_handler))
        .route("/documents/{document_id}/customer-delivery/pdf", get(support_api::public_delivery_pdf_handler))
        .route("/documents/{document_id}/customer-delivery/pdf/", get(support_api::public_delivery_pdf_handler))
        .route("/documents/{document_id}/customer-delivery/xml", get(support_api::public_delivery_xml_handler))
        .route("/documents/{document_id}/customer-delivery/xml/", get(support_api::public_delivery_xml_handler))
        // Compatibility aliases for secure links issued before Documents Upgrade 8.
        .route("/documents/{document_id}/phase2-customer-delivery", get(support_api::public_delivery_page_handler))
        .route("/documents/{document_id}/phase2-customer-delivery/", get(support_api::public_delivery_page_handler))
        .route("/documents/{document_id}/phase2-customer-delivery/pdf", get(support_api::public_delivery_pdf_handler))
        .route("/documents/{document_id}/phase2-customer-delivery/pdf/", get(support_api::public_delivery_pdf_handler))
        .route("/documents/{document_id}/phase2-customer-delivery/xml", get(support_api::public_delivery_xml_handler))
        .route("/documents/{document_id}/phase2-customer-delivery/xml/", get(support_api::public_delivery_xml_handler));

    let app = Router::new()
        .route("/healthz", get(health))
        .route("/readyz", get(ready))
        .route("/version", get(version))
        .merge(public_delivery)
        .merge(protected)
        .with_state(state.clone())
        .layer(middleware_stack);

    let listener = TcpListener::bind(config.bind_addr).await?;
    info!(local_addr = %listener.local_addr()?, "Rust runtime API listening");

    let server = axum::serve(listener, app).with_graceful_shutdown(shutdown_signal());
    if let Err(error) = server.await {
        error!(%error, "Rust runtime API server failed");
        return Err(error.into());
    }

    let close = state.db.close();
    match tokio::time::timeout(config.graceful_shutdown_timeout, close).await {
        Ok(()) => info!("database pool closed"),
        Err(_) => warn!("database pool close exceeded graceful shutdown timeout"),
    }

    Ok(())
}

async fn authenticate_request(
    State(state): State<AppState>,
    mut request: Request<Body>,
    next: Next,
) -> Response {
    let verifier = state.auth.as_ref();

    let authorization = request
        .headers()
        .get(AUTHORIZATION)
        .and_then(|value| value.to_str().ok());

    match verifier.authenticate(&state.db, authorization).await {
        Ok(principal) => {
            request.extensions_mut().insert(principal);
            next.run(request).await
        }
        Err(error) => {
            warn!(error = %error, "Rust authentication rejected request");
            auth_error_response(error)
        }
    }
}


async fn zatca_submit_document(
    State(state): State<AppState>,
    Extension(principal): Extension<Principal>,
    AxumPath(document_id): AxumPath<String>,
    headers: HeaderMap,
    Json(payload): Json<SubmitRequest>,
) -> Response {
    let selected = headers.get("x-business-id").and_then(|v| v.to_str().ok());
    let business = match resolve_business(&state.db, &principal, selected).await {
        Ok(value) => value,
        Err(error) => return business_error_response(error),
    };
    let access = match resolve_billing_access(&state.db, &principal, &business).await {
        Ok(value) => value,
        Err(error) => return api_error(StatusCode::INTERNAL_SERVER_ERROR, "billing_lookup_failed", &error.to_string()),
    };
    if !access.has_zatca_access {
        return api_error(StatusCode::PAYMENT_REQUIRED, "zatca_plan_required", "The active subscription does not grant ZATCA Compliance access.");
    }
    let document_id = match Uuid::parse_str(&document_id) {
        Ok(value) => value,
        Err(_) => return api_error(StatusCode::BAD_REQUEST, "invalid_document_id", "document_id must be a UUID"),
    };
    let business_id = match Uuid::parse_str(&business.business_id) {
        Ok(value) => value,
        Err(_) => return api_error(StatusCode::INTERNAL_SERVER_ERROR, "invalid_business_context", "Resolved business id is invalid"),
    };
    let requested_profile_id=match payload.profile_id.as_deref().map(str::trim).filter(|v|!v.is_empty()){
        Some(value)=>match Uuid::parse_str(value){Ok(id)=>Some(id),Err(_)=>return api_error(StatusCode::BAD_REQUEST,"invalid_profile_id","profile_id must be a UUID")},
        None=>None,
    };
    if let Err(error)=ensure_phase2_snapshot_authoritative(&state.db,business_id,principal.user_id,document_id,requested_profile_id,None).await{
        return support_api::support_error_response(error);
    }
    match enqueue_phase2_submission(
        &state.db,
        business_id,
        principal.user_id,
        principal.is_staff,
        principal.is_superuser,
        document_id,
        payload,
        &state.job_subject_prefix,
    ).await {
        Ok(receipt) => (StatusCode::ACCEPTED, Json(json!({
            "success": true,
            "message": "ZATCA Phase 2 submission queued on the authoritative Rust runtime.",
            "data": receipt,
        }))).into_response(),
        Err(error) => zatca_submit_error_response(error),
    }
}

async fn zatca_validate_document(
    State(state): State<AppState>, Extension(principal): Extension<Principal>, AxumPath(document_id): AxumPath<String>,
    headers: HeaderMap, Json(payload): Json<LocalValidationRequest>,
) -> Response {
    let selected=headers.get("x-business-id").and_then(|v|v.to_str().ok());
    let business=match resolve_business(&state.db,&principal,selected).await{Ok(v)=>v,Err(e)=>return business_error_response(e)};
    let access=match resolve_billing_access(&state.db,&principal,&business).await{Ok(v)=>v,Err(e)=>return api_error(StatusCode::INTERNAL_SERVER_ERROR,"billing_lookup_failed",&e.to_string())};
    if !access.has_zatca_access{return api_error(StatusCode::PAYMENT_REQUIRED,"zatca_plan_required","The active subscription does not grant ZATCA Compliance access.");}
    let document_id=match Uuid::parse_str(&document_id){Ok(v)=>v,Err(_)=>return api_error(StatusCode::BAD_REQUEST,"invalid_document_id","document_id must be a UUID")};
    let business_id=match Uuid::parse_str(&business.business_id){Ok(v)=>v,Err(_)=>return api_error(StatusCode::INTERNAL_SERVER_ERROR,"invalid_business_context","Resolved business id is invalid")};
    let requested_profile_id=match payload.profile_id.as_deref().map(str::trim).filter(|v|!v.is_empty()){Some(v)=>match Uuid::parse_str(v){Ok(id)=>Some(id),Err(_)=>return api_error(StatusCode::BAD_REQUEST,"invalid_profile_id","profile_id must be a UUID")},None=>None};
    if let Err(error)=ensure_phase2_snapshot_authoritative(&state.db,business_id,principal.user_id,document_id,requested_profile_id,None).await{return support_api::support_error_response(error);}
    match enqueue_local_validation(&state.db,business_id,principal.user_id,document_id,payload,&state.job_subject_prefix).await{
        Ok(r)=>(StatusCode::ACCEPTED,Json(json!({"success":true,"status":"pending","message":"Local XML/signing validation queued on the authoritative Rust runtime. No ZATCA submission will be performed.","data":r}))).into_response(),
        Err(e)=>zatca_compliance_enqueue_error_response(e),
    }
}

async fn user_can_manage_zatca_setup(pool: &PgPool, principal: &Principal, business: &BusinessContext) -> Result<bool, sqlx::Error> {
    if business.role == "owner" || docgen_auth::principal_has_platform_tenant_access(pool, principal).await? {
        return Ok(true);
    }
    sqlx::query_scalar(r#"SELECT EXISTS(
      SELECT 1 FROM accounts_user_user_permissions up JOIN auth_permission p ON p.id=up.permission_id
      JOIN django_content_type ct ON ct.id=p.content_type_id WHERE up.user_id=$1 AND p.codename='manage_zatca_setup' AND ct.app_label='zatca'
      UNION ALL
      SELECT 1 FROM accounts_user_groups ug JOIN auth_group_permissions gp ON gp.group_id=ug.group_id JOIN auth_permission p ON p.id=gp.permission_id
      JOIN django_content_type ct ON ct.id=p.content_type_id WHERE ug.user_id=$1 AND p.codename='manage_zatca_setup' AND ct.app_label='zatca'
    )"#).bind(principal.user_id).fetch_one(pool).await
}

fn zatca_setup_permission_error() -> Response {
    api_error(StatusCode::FORBIDDEN, "zatca_setup_forbidden", "ZATCA onboarding and compliance setup requires the business owner or zatca.manage_zatca_setup permission.")
}

async fn zatca_compliance_check(
    State(state): State<AppState>,
    Extension(principal): Extension<Principal>,
    AxumPath(document_id): AxumPath<String>,
    headers: HeaderMap,
    Json(payload): Json<ComplianceCheckRequest>,
) -> Response {
    let selected = headers.get("x-business-id").and_then(|v| v.to_str().ok());
    let business = match resolve_business(&state.db, &principal, selected).await {
        Ok(value) => value,
        Err(error) => return business_error_response(error),
    };
    let access = match resolve_billing_access(&state.db, &principal, &business).await {
        Ok(value) => value,
        Err(error) => return api_error(StatusCode::INTERNAL_SERVER_ERROR, "billing_lookup_failed", &error.to_string()),
    };
    if !access.has_zatca_access {
        return api_error(StatusCode::PAYMENT_REQUIRED, "zatca_plan_required", "The active subscription does not grant ZATCA Compliance access.");
    }
    match user_can_manage_zatca_setup(&state.db, &principal, &business).await {
        Ok(true) => {}
        Ok(false) => return zatca_setup_permission_error(),
        Err(error) => { warn!(%error, "failed to check ZATCA setup permission"); return api_error(StatusCode::SERVICE_UNAVAILABLE, "zatca_setup_permission_unavailable", "ZATCA setup permission could not be verified."); }
    }
    let document_id = match Uuid::parse_str(&document_id) {
        Ok(value) => value,
        Err(_) => return api_error(StatusCode::BAD_REQUEST, "invalid_document_id", "document_id must be a UUID"),
    };
    let business_id = match Uuid::parse_str(&business.business_id) {
        Ok(value) => value,
        Err(_) => return api_error(StatusCode::INTERNAL_SERVER_ERROR, "invalid_business_context", "Resolved business id is invalid"),
    };
    match enqueue_compliance_check(
        &state.db,
        business_id,
        principal.user_id,
        document_id,
        payload,
        &state.job_subject_prefix,
    ).await {
        Ok(receipt) => (StatusCode::ACCEPTED, Json(json!({
            "success": true,
            "status": "pending",
            "message": "ZATCA compliance check queued on the authoritative Rust runtime.",
            "data": {
                "success": true,
                "message": "ZATCA compliance check queued on the authoritative Rust runtime.",
                "id": receipt.submission_attempt_id,
                "engine_job_id": receipt.engine_job_id,
                "record_id": receipt.record_id,
                "action": "compliance_check",
                "status": receipt.state,
                "transport_executor": "rust",
                "created": receipt.created,
            }
        }))).into_response(),
        Err(error) => zatca_compliance_enqueue_error_response(error),
    }
}


async fn zatca_prepare_compliance_sample(
    State(state): State<AppState>, Extension(principal): Extension<Principal>, AxumPath(profile_id): AxumPath<String>,
    headers: HeaderMap, Json(payload): Json<Phase2ComplianceSampleRequest>,
) -> Response {
    let selected=headers.get("x-business-id").and_then(|v|v.to_str().ok());
    let business=match resolve_business(&state.db,&principal,selected).await{Ok(v)=>v,Err(e)=>return business_error_response(e)};
    let access=match resolve_billing_access(&state.db,&principal,&business).await{Ok(v)=>v,Err(e)=>return api_error(StatusCode::INTERNAL_SERVER_ERROR,"billing_lookup_failed",&e.to_string())};
    if !access.has_zatca_access{return api_error(StatusCode::PAYMENT_REQUIRED,"zatca_plan_required","The active subscription does not grant ZATCA Compliance access.");}
    match user_can_manage_zatca_setup(&state.db,&principal,&business).await{Ok(true)=>{},Ok(false)=>return zatca_setup_permission_error(),Err(error)=>{warn!(%error,"failed to check ZATCA setup permission");return api_error(StatusCode::SERVICE_UNAVAILABLE,"zatca_setup_permission_unavailable","ZATCA setup permission could not be verified.");}}
    let profile_id=match Uuid::parse_str(&profile_id){Ok(v)=>v,Err(_)=>return api_error(StatusCode::BAD_REQUEST,"invalid_profile_id","profile_id must be a UUID")};
    let business_id=match Uuid::parse_str(&business.business_id){Ok(v)=>v,Err(_)=>return api_error(StatusCode::INTERNAL_SERVER_ERROR,"invalid_business_context","Resolved business id is invalid")};
    let key=match required_idempotency_key(&headers){Ok(v)=>v,Err(r)=>return r};
    match prepare_phase2_compliance_sample_authoritative(&state.db,business_id,principal.user_id,profile_id,payload,&key,state.document_read_options.phase2_enabled).await{
        Ok(value)=>(StatusCode::CREATED,Json(value)).into_response(),
        Err(error)=>support_api::support_error_response(error),
    }
}

async fn zatca_begin_onboarding(
    State(state): State<AppState>, Extension(principal): Extension<Principal>, AxumPath(profile_id): AxumPath<String>,
    headers: HeaderMap, Json(payload): Json<BeginOnboardingRequest>,
) -> Response {
    let selected=headers.get("x-business-id").and_then(|v|v.to_str().ok());
    let business=match resolve_business(&state.db,&principal,selected).await{Ok(v)=>v,Err(e)=>return business_error_response(e)};
    let access=match resolve_billing_access(&state.db,&principal,&business).await{Ok(v)=>v,Err(e)=>return api_error(StatusCode::INTERNAL_SERVER_ERROR,"billing_lookup_failed",&e.to_string())};
    if !access.has_zatca_access{return api_error(StatusCode::PAYMENT_REQUIRED,"zatca_plan_required","The active subscription does not grant ZATCA Compliance access.");}
    match user_can_manage_zatca_setup(&state.db,&principal,&business).await{Ok(true)=>{},Ok(false)=>return zatca_setup_permission_error(),Err(error)=>{warn!(%error,"failed to check ZATCA setup permission");return api_error(StatusCode::SERVICE_UNAVAILABLE,"zatca_setup_permission_unavailable","ZATCA setup permission could not be verified.");}}
    let profile_id=match Uuid::parse_str(&profile_id){Ok(v)=>v,Err(_)=>return api_error(StatusCode::BAD_REQUEST,"invalid_profile_id","profile_id must be a UUID")};
    let business_id=match Uuid::parse_str(&business.business_id){Ok(v)=>v,Err(_)=>return api_error(StatusCode::INTERNAL_SERVER_ERROR,"invalid_business_context","Resolved business id is invalid")};
    match enqueue_onboarding(&state.db,business_id,principal.user_id,profile_id,payload,&state.job_subject_prefix).await{
        Ok(r)=>(StatusCode::ACCEPTED,Json(json!({"success":true,"status":"pending","message":"ZATCA onboarding queued on the authoritative Rust runtime.","data":r}))).into_response(),
        Err(e)=>zatca_compliance_enqueue_error_response(e),
    }
}

async fn zatca_request_production_csid(
    State(state): State<AppState>, Extension(principal): Extension<Principal>, AxumPath(profile_id): AxumPath<String>, headers: HeaderMap,
) -> Response {
    let selected=headers.get("x-business-id").and_then(|v|v.to_str().ok());
    let business=match resolve_business(&state.db,&principal,selected).await{Ok(v)=>v,Err(e)=>return business_error_response(e)};
    let access=match resolve_billing_access(&state.db,&principal,&business).await{Ok(v)=>v,Err(e)=>return api_error(StatusCode::INTERNAL_SERVER_ERROR,"billing_lookup_failed",&e.to_string())};
    if !access.has_zatca_access{return api_error(StatusCode::PAYMENT_REQUIRED,"zatca_plan_required","The active subscription does not grant ZATCA Compliance access.");}
    match user_can_manage_zatca_setup(&state.db,&principal,&business).await{Ok(true)=>{},Ok(false)=>return zatca_setup_permission_error(),Err(error)=>{warn!(%error,"failed to check ZATCA setup permission");return api_error(StatusCode::SERVICE_UNAVAILABLE,"zatca_setup_permission_unavailable","ZATCA setup permission could not be verified.");}}
    let profile_id=match Uuid::parse_str(&profile_id){Ok(v)=>v,Err(_)=>return api_error(StatusCode::BAD_REQUEST,"invalid_profile_id","profile_id must be a UUID")};
    let business_id=match Uuid::parse_str(&business.business_id){Ok(v)=>v,Err(_)=>return api_error(StatusCode::INTERNAL_SERVER_ERROR,"invalid_business_context","Resolved business id is invalid")};
    match enqueue_production_csid(&state.db,business_id,principal.user_id,profile_id,&state.job_subject_prefix).await{
        Ok(r)=>(StatusCode::ACCEPTED,Json(json!({"success":true,"status":"pending","message":"Production CSID request queued on the authoritative Rust runtime.","data":r}))).into_response(),
        Err(e)=>zatca_compliance_enqueue_error_response(e),
    }
}

async fn zatca_renew_credential(
    State(state): State<AppState>, Extension(principal): Extension<Principal>, AxumPath(profile_id): AxumPath<String>, headers: HeaderMap, Json(payload): Json<RenewCredentialRequest>,
) -> Response {
    let selected=headers.get("x-business-id").and_then(|v|v.to_str().ok());
    let business=match resolve_business(&state.db,&principal,selected).await{Ok(v)=>v,Err(e)=>return business_error_response(e)};
    let access=match resolve_billing_access(&state.db,&principal,&business).await{Ok(v)=>v,Err(e)=>return api_error(StatusCode::INTERNAL_SERVER_ERROR,"billing_lookup_failed",&e.to_string())};
    if !access.has_zatca_access{return api_error(StatusCode::PAYMENT_REQUIRED,"zatca_plan_required","The active subscription does not grant ZATCA Compliance access.");}
    match user_can_manage_zatca_setup(&state.db,&principal,&business).await{Ok(true)=>{},Ok(false)=>return zatca_setup_permission_error(),Err(error)=>{warn!(%error,"failed to check ZATCA setup permission");return api_error(StatusCode::SERVICE_UNAVAILABLE,"zatca_setup_permission_unavailable","ZATCA setup permission could not be verified.");}}
    let profile_id=match Uuid::parse_str(&profile_id){Ok(v)=>v,Err(_)=>return api_error(StatusCode::BAD_REQUEST,"invalid_profile_id","profile_id must be a UUID")};
    let business_id=match Uuid::parse_str(&business.business_id){Ok(v)=>v,Err(_)=>return api_error(StatusCode::INTERNAL_SERVER_ERROR,"invalid_business_context","Resolved business id is invalid")};
    match enqueue_credential_renewal(&state.db,business_id,principal.user_id,profile_id,payload,&state.job_subject_prefix).await{
        Ok(r)=>(StatusCode::ACCEPTED,Json(json!({"success":true,"status":"pending","message":"Production CSID renewal queued on the authoritative Rust runtime.","data":r}))).into_response(),
        Err(e)=>zatca_compliance_enqueue_error_response(e),
    }
}

async fn zatca_revoke_credential(
    State(state): State<AppState>, Extension(principal): Extension<Principal>, AxumPath(profile_id): AxumPath<String>, headers: HeaderMap, Json(payload): Json<RevokeCredentialRequest>,
) -> Response {
    let selected=headers.get("x-business-id").and_then(|v|v.to_str().ok());
    let business=match resolve_business(&state.db,&principal,selected).await{Ok(v)=>v,Err(e)=>return business_error_response(e)};
    let access=match resolve_billing_access(&state.db,&principal,&business).await{Ok(v)=>v,Err(e)=>return api_error(StatusCode::INTERNAL_SERVER_ERROR,"billing_lookup_failed",&e.to_string())};
    if !access.has_zatca_access{return api_error(StatusCode::PAYMENT_REQUIRED,"zatca_plan_required","The active subscription does not grant ZATCA Compliance access.");}
    match user_can_manage_zatca_setup(&state.db,&principal,&business).await{Ok(true)=>{},Ok(false)=>return zatca_setup_permission_error(),Err(error)=>{warn!(%error,"failed to check ZATCA setup permission");return api_error(StatusCode::SERVICE_UNAVAILABLE,"zatca_setup_permission_unavailable","ZATCA setup permission could not be verified.");}}
    let profile_id=match Uuid::parse_str(&profile_id){Ok(v)=>v,Err(_)=>return api_error(StatusCode::BAD_REQUEST,"invalid_profile_id","profile_id must be a UUID")};
    let business_id=match Uuid::parse_str(&business.business_id){Ok(v)=>v,Err(_)=>return api_error(StatusCode::INTERNAL_SERVER_ERROR,"invalid_business_context","Resolved business id is invalid")};
    match record_production_csid_revocation(&state.db,business_id,principal.user_id,profile_id,payload).await{
        Ok(r)=>(StatusCode::OK,Json(json!({"success":true,"status":"revoked","message":"Production CSID revocation evidence recorded; this EGS is blocked from live transport.","data":r}))).into_response(),
        Err(e)=>zatca_compliance_enqueue_error_response(e),
    }
}

fn zatca_compliance_enqueue_error_response(error: ComplianceEnqueueError) -> Response {
    match error {
        ComplianceEnqueueError::NotFound => api_error(StatusCode::NOT_FOUND, "zatca_document_not_found", "ZATCA document/snapshot was not found"),
        ComplianceEnqueueError::Invalid(message) => api_error(StatusCode::CONFLICT, "zatca_compliance_check_invalid", &message),
        ComplianceEnqueueError::Disabled(message) => api_error(StatusCode::SERVICE_UNAVAILABLE, "zatca_phase2_disabled", &message),
        ComplianceEnqueueError::Database(error) => api_error(StatusCode::INTERNAL_SERVER_ERROR, "zatca_database_error", &error.to_string()),
    }
}

async fn zatca_orchestration_status(
    State(state): State<AppState>,
    Extension(principal): Extension<Principal>,
    AxumPath(run_id): AxumPath<String>,
    headers: HeaderMap,
) -> Response {
    let selected = headers.get("x-business-id").and_then(|v| v.to_str().ok());
    let business = match resolve_business(&state.db, &principal, selected).await {
        Ok(value) => value,
        Err(error) => return business_error_response(error),
    };
    let access = match docgen_auth::resolve_billing_read_access(&state.db, &principal, &business).await {
        Ok(value) => value,
        Err(error) => return api_error(StatusCode::INTERNAL_SERVER_ERROR, "billing_lookup_failed", &error.to_string()),
    };
    if !access.has_zatca_access {
        return api_error(StatusCode::PAYMENT_REQUIRED, "zatca_plan_required", "The active subscription does not grant ZATCA Compliance access.");
    }
    let run_id = match Uuid::parse_str(&run_id) { Ok(v)=>v, Err(_)=>return api_error(StatusCode::BAD_REQUEST,"invalid_orchestration_run_id","run_id must be a UUID") };
    let business_id = match Uuid::parse_str(&business.business_id) { Ok(v)=>v, Err(_)=>return api_error(StatusCode::INTERNAL_SERVER_ERROR,"invalid_business_context","Resolved business id is invalid") };
    match get_orchestration_status(&state.db,business_id,run_id).await {
        Ok(Some(status)) => Json(json!({"success":true,"data":status})).into_response(),
        Ok(None) => api_error(StatusCode::NOT_FOUND,"orchestration_not_found","ZATCA orchestration run was not found"),
        Err(error) => zatca_submit_error_response(error),
    }
}

fn zatca_submit_error_response(error: SubmitError) -> Response {
    match error {
        SubmitError::NotFound => api_error(StatusCode::NOT_FOUND,"zatca_document_not_found","ZATCA document/snapshot was not found"),
        SubmitError::Forbidden(message) => api_error(StatusCode::FORBIDDEN,"zatca_submission_forbidden",&message),
        SubmitError::Invalid(message) => api_error(StatusCode::CONFLICT,"zatca_submission_invalid",&message),
        SubmitError::Disabled(message) => api_error(StatusCode::SERVICE_UNAVAILABLE,"zatca_phase2_disabled",&message),
        SubmitError::Database(error) => api_error(StatusCode::INTERNAL_SERVER_ERROR,"zatca_database_error",&error.to_string()),
    }
}

async fn auth_context(
    State(state): State<AppState>,
    Extension(principal): Extension<Principal>,
    Query(query): Query<ContextQuery>,
    headers: HeaderMap,
) -> Response {
    let selected_header = headers
        .get("x-business-id")
        .and_then(|value| value.to_str().ok());
    let selected = selected_header.or(query.business_id.as_deref());

    match resolve_business(&state.db, &principal, selected).await {
        Ok(business) => Json(RuntimeContextResponse {
            user: RuntimeUser {
                id: principal.user_id,
                username: principal.username,
                is_staff: principal.is_staff,
                is_superuser: principal.is_superuser,
            },
            business,
        })
        .into_response(),
        Err(error) => business_error_response(error),
    }
}

async fn phase2_documents_list(
    State(state): State<AppState>,
    Extension(principal): Extension<Principal>,
    Query(mut query): Query<DocumentsQuery>,
    headers: HeaderMap,
) -> Response {
    query.workspace = Some("phase2".into());
    documents_list(State(state), Extension(principal), Query(query), headers).await
}

async fn phase2_create_and_generate_disabled() -> Response {
    api_error(StatusCode::CONFLICT,"phase2_pdf_first_disabled","Phase 2 PDF-first generation is disabled. Create/review the controlled draft, then submit through the Rust ZATCA lifecycle.")
}

async fn documents_list(
    State(state): State<AppState>,
    Extension(principal): Extension<Principal>,
    Query(query): Query<DocumentsQuery>,
    headers: HeaderMap,
) -> Response {

    let selected = selected_business(&headers, query.business_id.as_deref());
    let (business, access) = match resolve_business_read_access(&state, &principal, selected).await {
        Ok(value) => value,
        Err(response) => return response,
    };
    let business_id = match Uuid::parse_str(&business.business_id) {
        Ok(value) => value,
        Err(_) => return api_error(StatusCode::SERVICE_UNAVAILABLE, "business_context_invalid", "Business context is invalid."),
    };
    let filter = query.into_filter();
    let requests_phase2 = filter.phase2_lane.as_deref().is_some_and(|value| !value.trim().is_empty())
        || filter.workspace.as_deref().is_some_and(|value| value.trim().eq_ignore_ascii_case("phase2"));
    if requests_phase2 && !access.has_zatca_access {
        return billing_error(true);
    }
    if !requests_phase2 && !access.has_general_access {
        return billing_error(false);
    }

    match list_documents(&state.db, business_id, filter, &state.document_read_options).await {
        Ok(page) => Json(page).into_response(),
        Err(error) => document_read_error_response(error),
    }
}

async fn document_detail(
    State(state): State<AppState>,
    Extension(principal): Extension<Principal>,
    AxumPath(document_id): AxumPath<String>,
    Query(query): Query<ContextQuery>,
    headers: HeaderMap,
) -> Response {
    let document_id = match Uuid::parse_str(document_id.trim()) {
        Ok(value) => value,
        Err(_) => return api_error(StatusCode::BAD_REQUEST, "invalid_document_id", "The document id is invalid."),
    };
    let selected = selected_business(&headers, query.business_id.as_deref());
    let (business, access) = match resolve_business_read_access(&state, &principal, selected).await {
        Ok(value) => value,
        Err(response) => return response,
    };
    let business_id = match Uuid::parse_str(&business.business_id) {
        Ok(value) => value,
        Err(_) => return api_error(StatusCode::SERVICE_UNAVAILABLE, "business_context_invalid", "Business context is invalid."),
    };

    match get_document(&state.db, business_id, document_id, state.document_read_options.phase2_enabled).await {
        Ok(Some(document)) => {
            if document.workspace_area == "phase2" && !access.has_zatca_access {
                return billing_error(true);
            }
            if document.workspace_area != "phase2" && !access.has_general_access {
                return billing_error(false);
            }
            Json(docgen_documents::document_detail_to_api(document)).into_response()
        }
        Ok(None) => api_error(StatusCode::NOT_FOUND, "document_not_found", "Document was not found."),
        Err(error) => document_read_error_response(error),
    }
}



async fn document_access(
    State(state): State<AppState>, Extension(principal): Extension<Principal>, Query(query): Query<DocumentsQuery>, headers: HeaderMap,
) -> Response {
    let selected=selected_business(&headers,query.business_id.as_deref());
    let (_business,access)=match resolve_business_access(&state,&principal,selected).await{Ok(v)=>v,Err(r)=>return r};
    let phase2=query.workspace.as_deref().or(query.area.as_deref()).is_some_and(|v|v.eq_ignore_ascii_case("phase2"));
    let allowed=if phase2{access.has_zatca_access}else{access.has_general_access};
    let billing_url=if phase2{"/billing?required=zatca"}else{"/billing?required=general"};
    let action_names=query.actions.as_deref().unwrap_or("generate_document,export_pdf").split(',').map(str::trim).filter(|v|!v.is_empty()).collect::<Vec<_>>();
    let mut decisions=serde_json::Map::new();
    for action in action_names { decisions.insert(action.to_owned(),json!({"allowed":allowed,"reason":if allowed{"plan_active"}else if phase2{"zatca_plan_required"}else{"general_plan_required"},"action":action,"billing_url":if allowed{Value::Null}else{Value::String(billing_url.into())}})); }
    Json(json!({"allowed":allowed,"actions":decisions,"billing_url":if allowed{Value::Null}else{Value::String(billing_url.into())},"document_code":query.document_code,"runtime_owner":"rust"})).into_response()
}

async fn document_create_and_generate(
    State(state): State<AppState>, Extension(principal): Extension<Principal>, headers: HeaderMap,
    Json(body): Json<CreateAndGenerateRequest>,
) -> Response {
    if body.workspace_area.as_deref().is_some_and(|v|v.eq_ignore_ascii_case("phase2")) || body.phase2_lane.as_deref().is_some_and(|v|!v.trim().is_empty()) {
        return api_error(StatusCode::CONFLICT,"phase2_create_and_generate_disabled","Phase 2 documents must use the Rust controlled draft and ZATCA lifecycle.");
    }
    let selected=selected_business(&headers,None); let (business,access)=match resolve_business_access(&state,&principal,selected).await{Ok(v)=>v,Err(r)=>return r};
    if !access.has_general_access{return billing_error(false);} let business_id=match Uuid::parse_str(&business.business_id){Ok(v)=>v,Err(_)=>return api_error(StatusCode::SERVICE_UNAVAILABLE,"business_context_invalid","Business context is invalid.")};
    let definition_id=match sqlx::query_scalar::<_,Uuid>("SELECT id FROM documents_documentdefinition WHERE code=$1 AND is_enabled=TRUE LIMIT 1").bind(body.document_code.trim().to_ascii_lowercase()).fetch_optional(&state.db).await{
        Ok(Some(v))=>v,Ok(None)=>return api_error(StatusCode::BAD_REQUEST,"document_definition_not_found","Document definition was not found or is disabled."),Err(e)=>return api_error(StatusCode::INTERNAL_SERVER_ERROR,"document_database_error",e.to_string())};
    let key=match required_idempotency_key(&headers){Ok(v)=>v,Err(r)=>return r};
    let requested_format=body.requested_format.clone().unwrap_or_else(||"pdf".into());
    let create=CreateDocumentRequest{definition:definition_id,template_version:body.template_version_id,seller_party:body.seller_party_id,buyer_party:body.buyer_party_id,title:String::new(),document_number:String::new(),issue_date:body.issue_date,due_date:body.due_date,currency:body.currency.unwrap_or_else(||"SAR".into()),input_payload:body.payload,ui_state:json!({}),metadata:json!({}),output_preference:None,workspace_area:body.workspace_area,phase2_lane:body.phase2_lane,zatca_environment:body.zatca_environment,document_mode:body.document_mode,invoice_profile:body.invoice_profile,allow_phase2_correction:false};
    let document=match create_document_authoritative(&state.db,business_id,principal.user_id,create,&format!("create-and-generate:{key}"),state.document_read_options.phase2_enabled).await{Ok(v)=>v,Err(e)=>return document_mutation_error_response(e)};
    let document_id=match document.get("id").and_then(Value::as_str).and_then(|v|Uuid::parse_str(v).ok()){Some(v)=>v,None=>return api_error(StatusCode::INTERNAL_SERVER_ERROR,"document_readback_error","Rust document id was missing after create.")};
    let document=match issue_document_authoritative(&state.db,business_id,principal.user_id,document_id,IssueDocumentRequest{requested_format:Some(requested_format.clone()),payload:None},None,state.document_read_options.phase2_enabled).await{Ok(v)=>v.document,Err(e)=>return document_mutation_error_response(e)};
    match enqueue_render_job(&state.db,business_id,principal.user_id,document_id,&requested_format,&format!("render:{key}"),true,true,&state.job_subject_prefix).await{
        Ok(job)=>(StatusCode::ACCEPTED,Json(json!({"success":true,"message":"Document created and rendering queued by Rust.","data":document,"runtime_generation":job}))).into_response(),Err(e)=>generation_error_response(e)
    }
}

async fn document_archive(
    State(state): State<AppState>, Extension(principal): Extension<Principal>, AxumPath(document_id): AxumPath<String>, headers: HeaderMap,
) -> Response {
    let document_id=match parse_uuid(&document_id,"invalid_document_id","The document id is invalid."){Ok(v)=>v,Err(r)=>return r};
    let selected=selected_business(&headers,None); let (business,access)=match resolve_business_access(&state,&principal,selected).await{Ok(v)=>v,Err(r)=>return r};
    let business_id=match Uuid::parse_str(&business.business_id){Ok(v)=>v,Err(_)=>return api_error(StatusCode::SERVICE_UNAVAILABLE,"business_context_invalid","Business context is invalid.")};
    let existing=match get_document(&state.db,business_id,document_id,state.document_read_options.phase2_enabled).await{Ok(Some(v))=>v,Ok(None)=>return api_error(StatusCode::NOT_FOUND,"document_not_found","Document was not found."),Err(e)=>return document_read_error_response(e)};
    if existing.workspace_area=="phase2" && !access.has_zatca_access{return billing_error(true);}
    if existing.workspace_area!="phase2" && !access.has_general_access{return billing_error(false);}
    let expected_revision = expected_revision_header(&headers);
    match archive_document_authoritative(&state.db,business_id,principal.user_id,document_id,expected_revision.as_deref(),state.document_read_options.phase2_enabled).await{Ok(v)=>Json(v).into_response(),Err(e)=>document_mutation_error_response(e)}
}

async fn document_create(
    State(state): State<AppState>, Extension(principal): Extension<Principal>, headers: HeaderMap,
    Json(body): Json<CreateDocumentRequest>,
) -> Response {
    let selected = selected_business(&headers, None);
    let (business, access) = match resolve_business_access(&state, &principal, selected).await { Ok(v)=>v, Err(r)=>return r };
    let requested_phase2 = body.workspace_area.as_deref().is_some_and(|v| v.eq_ignore_ascii_case("phase2"))
        || body.phase2_lane.as_deref().is_some_and(|v| !v.trim().is_empty())
        || body.document_mode.as_deref().is_some_and(|v| v.starts_with("zatca_phase2_"));
    if requested_phase2 && !access.has_zatca_access { return billing_error(true); }
    if !requested_phase2 && !access.has_general_access { return billing_error(false); }
    let business_id = match Uuid::parse_str(&business.business_id) { Ok(v)=>v, Err(_)=>return api_error(StatusCode::SERVICE_UNAVAILABLE,"business_context_invalid","Business context is invalid.") };
    let key = match required_idempotency_key(&headers) { Ok(v)=>v, Err(r)=>return r };
    match create_document_authoritative(&state.db, business_id, principal.user_id, body, &key, state.document_read_options.phase2_enabled).await {
        Ok(document) => (StatusCode::CREATED, Json(json!({"success":true,"message":"Document draft created by the authoritative Rust runtime.","data":document}))).into_response(),
        Err(error) => document_mutation_error_response(error),
    }
}

async fn document_update(
    State(state): State<AppState>, Extension(principal): Extension<Principal>, AxumPath(document_id): AxumPath<String>,
    headers: HeaderMap, Json(body): Json<UpdateDocumentRequest>,
) -> Response {
    let document_id = match parse_uuid(&document_id,"invalid_document_id","The document id is invalid.") { Ok(v)=>v, Err(r)=>return r };
    let selected=selected_business(&headers,None);
    let (business,access)=match resolve_business_access(&state,&principal,selected).await{Ok(v)=>v,Err(r)=>return r};
    let business_id=match Uuid::parse_str(&business.business_id){Ok(v)=>v,Err(_)=>return api_error(StatusCode::SERVICE_UNAVAILABLE,"business_context_invalid","Business context is invalid.")};
    let existing=match get_document(&state.db,business_id,document_id,state.document_read_options.phase2_enabled).await{Ok(Some(v))=>v,Ok(None)=>return api_error(StatusCode::NOT_FOUND,"document_not_found","Document was not found."),Err(e)=>return document_read_error_response(e)};
    if existing.workspace_area=="phase2" && !access.has_zatca_access{return billing_error(true);} if existing.workspace_area!="phase2" && !access.has_general_access{return billing_error(false);}
    let expected_revision = expected_revision_header(&headers);
    match update_document_authoritative(&state.db,business_id,principal.user_id,document_id,body,expected_revision.as_deref(),state.document_read_options.phase2_enabled).await{
        Ok(document)=>Json(document).into_response(), Err(e)=>document_mutation_error_response(e)
    }
}

async fn document_delete(
    State(state): State<AppState>, Extension(principal): Extension<Principal>, AxumPath(document_id): AxumPath<String>, headers: HeaderMap,
) -> Response {
    let document_id=match parse_uuid(&document_id,"invalid_document_id","The document id is invalid."){Ok(v)=>v,Err(r)=>return r};
    let selected=selected_business(&headers,None); let (business,access)=match resolve_business_access(&state,&principal,selected).await{Ok(v)=>v,Err(r)=>return r};
    let business_id=match Uuid::parse_str(&business.business_id){Ok(v)=>v,Err(_)=>return api_error(StatusCode::SERVICE_UNAVAILABLE,"business_context_invalid","Business context is invalid.")};
    let existing=match get_document(&state.db,business_id,document_id,state.document_read_options.phase2_enabled).await{Ok(Some(v))=>v,Ok(None)=>return api_error(StatusCode::NOT_FOUND,"document_not_found","Document was not found."),Err(e)=>return document_read_error_response(e)};
    if existing.workspace_area=="phase2" && !access.has_zatca_access{return billing_error(true);}
    if existing.workspace_area!="phase2" && !access.has_general_access{return billing_error(false);}
    let expected_revision = expected_revision_header(&headers);
    match delete_document_authoritative(&state.db,business_id,principal.user_id,document_id,expected_revision.as_deref()).await{Ok(())=>StatusCode::NO_CONTENT.into_response(),Err(e)=>document_mutation_error_response(e)}
}

async fn document_generate(
    State(state): State<AppState>, Extension(principal): Extension<Principal>, AxumPath(document_id): AxumPath<String>, headers: HeaderMap,
    Json(body): Json<GenerateDocumentRequest>,
) -> Response {
    let document_id=match parse_uuid(&document_id,"invalid_document_id","The document id is invalid."){Ok(v)=>v,Err(r)=>return r};
    let selected=selected_business(&headers,None); let (business,access)=match resolve_business_access(&state,&principal,selected).await{Ok(v)=>v,Err(r)=>return r};
    if !access.has_general_access{return billing_error(false);} let business_id=match Uuid::parse_str(&business.business_id){Ok(v)=>v,Err(_)=>return api_error(StatusCode::SERVICE_UNAVAILABLE,"business_context_invalid","Business context is invalid.")};
    let requested_format=body.requested_format.clone().unwrap_or_else(||"pdf".into());
    let key=match required_idempotency_key(&headers){Ok(v)=>v,Err(r)=>return r};
    let expected_revision = expected_revision_header(&headers);
    let document=match prepare_generation_authoritative(&state.db,business_id,principal.user_id,document_id,body,expected_revision.as_deref(),state.document_read_options.phase2_enabled).await{Ok(v)=>v,Err(e)=>return document_mutation_error_response(e)};
    match enqueue_render_job(&state.db,business_id,principal.user_id,document_id,&requested_format,&key,true,true,&state.job_subject_prefix).await{
        Ok(job)=>(StatusCode::ACCEPTED,Json(json!({"success":true,"message":"Generation queued by the authoritative Rust runtime.","data":document,"runtime_generation":job}))).into_response(),Err(e)=>generation_error_response(e)
    }
}

async fn document_issue(
    State(state): State<AppState>, Extension(principal): Extension<Principal>, AxumPath(document_id): AxumPath<String>, headers: HeaderMap,
    Json(body): Json<IssueDocumentRequest>,
) -> Response {
    let document_id=match parse_uuid(&document_id,"invalid_document_id","The document id is invalid."){Ok(v)=>v,Err(r)=>return r};
    let selected=selected_business(&headers,None); let (business,access)=match resolve_business_access(&state,&principal,selected).await{Ok(v)=>v,Err(r)=>return r};
    if !access.has_general_access{return billing_error(false);} let business_id=match Uuid::parse_str(&business.business_id){Ok(v)=>v,Err(_)=>return api_error(StatusCode::SERVICE_UNAVAILABLE,"business_context_invalid","Business context is invalid.")};
    let requested_format=body.requested_format.clone().unwrap_or_else(||"pdf".into()); let key=match required_idempotency_key(&headers){Ok(v)=>v,Err(r)=>return r};
    let expected_revision = expected_revision_header(&headers);
    let issued=match issue_document_authoritative(&state.db,business_id,principal.user_id,document_id,body,expected_revision.as_deref(),state.document_read_options.phase2_enabled).await{Ok(v)=>v,Err(e)=>return document_mutation_error_response(e)};
    if !issued.should_render { return Json(json!({"success":true,"data":issued.document})).into_response(); }
    match enqueue_render_job(&state.db,business_id,principal.user_id,document_id,&requested_format,&format!("issue:{key}"),true,true,&state.job_subject_prefix).await{
        Ok(job)=>(StatusCode::ACCEPTED,Json(json!({"success":true,"message":"Document issued and rendering queued by Rust.","data":issued.document,"runtime_generation":job}))).into_response(),Err(e)=>generation_error_response(e)
    }
}

async fn document_workflow_transition(
    State(state): State<AppState>, Extension(principal): Extension<Principal>, AxumPath(document_id): AxumPath<String>, headers: HeaderMap,
    Json(body): Json<GeneralWorkflowTransitionRequest>,
) -> Response {
    let document_id = match parse_uuid(&document_id, "invalid_document_id", "The document id is invalid.") { Ok(value) => value, Err(response) => return response };
    let selected = selected_business(&headers, None);
    let (business, access) = match resolve_business_access(&state, &principal, selected).await { Ok(value) => value, Err(response) => return response };
    if !access.has_general_access { return billing_error(false); }
    let business_id = match Uuid::parse_str(&business.business_id) { Ok(value) => value, Err(_) => return api_error(StatusCode::SERVICE_UNAVAILABLE, "business_context_invalid", "Business context is invalid.") };
    let key = match required_idempotency_key(&headers) { Ok(value) => value, Err(response) => return response };
    let expected_revision = expected_revision_header(&headers);
    match transition_general_document_authoritative(
        &state.db, business_id, principal.user_id, document_id, body, expected_revision.as_deref(), &key, state.document_read_options.phase2_enabled,
    ).await {
        Ok(document) => Json(document).into_response(),
        Err(error) => document_mutation_error_response(error),
    }
}

fn expected_revision_header(headers: &HeaderMap) -> Option<String> {
    headers.get("if-match")
        .and_then(|value| value.to_str().ok())
        .map(str::trim)
        .filter(|value| !value.is_empty())
        .map(str::to_owned)
}

fn required_idempotency_key(headers:&HeaderMap)->Result<String,Response>{
    headers.get("idempotency-key").and_then(|v|v.to_str().ok()).map(str::trim).filter(|v|!v.is_empty()).map(str::to_owned)
        .ok_or_else(||api_error(StatusCode::BAD_REQUEST,"idempotency_key_required","Idempotency-Key is required for authoritative document mutations."))
}
fn parse_uuid(value:&str,code:&'static str,message:&'static str)->Result<Uuid,Response>{Uuid::parse_str(value.trim()).map_err(|_|api_error(StatusCode::BAD_REQUEST,code,message))}
fn document_mutation_error_response(error:DocumentMutationError)->Response{
    let code=error.code(); match error{
        DocumentMutationError::Invalid(message)=>api_error_detail(StatusCode::BAD_REQUEST,code,message),
        DocumentMutationError::NotFound=>api_error(StatusCode::NOT_FOUND,code,"Document was not found."),
        DocumentMutationError::Immutable(message)|DocumentMutationError::Conflict(message)=>api_error_detail(StatusCode::CONFLICT,code,message),
        DocumentMutationError::Database(error)=>api_error(StatusCode::INTERNAL_SERVER_ERROR,code,error.to_string()),
        DocumentMutationError::Read(error)=>document_read_error_response(error),
    }
}

async fn document_financial_parity(
    State(state): State<AppState>,
    Extension(principal): Extension<Principal>,
    AxumPath(document_id): AxumPath<String>,
    Query(query): Query<ContextQuery>,
    headers: HeaderMap,
) -> Response {
    let document_id = match Uuid::parse_str(document_id.trim()) {
        Ok(value) => value,
        Err(_) => return api_error(StatusCode::BAD_REQUEST, "invalid_document_id", "The document id is invalid."),
    };
    let selected = selected_business(&headers, query.business_id.as_deref());
    let (business, access) = match resolve_business_read_access(&state, &principal, selected).await {
        Ok(value) => value,
        Err(response) => return response,
    };
    if !access.has_general_access && !access.has_zatca_access {
        return billing_error(false);
    }
    let business_id = match Uuid::parse_str(&business.business_id) {
        Ok(value) => value,
        Err(_) => return api_error(StatusCode::SERVICE_UNAVAILABLE, "business_context_invalid", "Business context is invalid."),
    };

    // Fetch the detail only to apply the same workspace-specific billing gate before
    // revealing diagnostic financial information.
    match get_document(&state.db, business_id, document_id, state.document_read_options.phase2_enabled).await {
        Ok(Some(document)) => {
            if document.workspace_area == "phase2" && !access.has_zatca_access {
                return billing_error(true);
            }
            if document.workspace_area != "phase2" && !access.has_general_access {
                return billing_error(false);
            }
        }
        Ok(None) => return api_error(StatusCode::NOT_FOUND, "document_not_found", "Document was not found."),
        Err(error) => return document_read_error_response(error),
    }

    match financial_parity(&state.db, business_id, document_id).await {
        Ok(Some(report)) => Json(report).into_response(),
        Ok(None) => api_error(StatusCode::NOT_FOUND, "document_not_found", "Document was not found."),
        Err(error) => document_read_error_response(error),
    }
}

async fn create_generation_job(
    State(state): State<AppState>,
    Extension(principal): Extension<Principal>,
    headers: HeaderMap,
    Json(body): Json<GenerationCreateRequest>,
) -> Response {
    let selected = selected_business(&headers, None);
    let (business, access) = match resolve_business_access(&state, &principal, selected).await {
        Ok(value) => value,
        Err(response) => return response,
    };
    let business_id = match Uuid::parse_str(&business.business_id) {
        Ok(value) => value,
        Err(_) => return api_error(StatusCode::SERVICE_UNAVAILABLE, "business_context_invalid", "Business context is invalid."),
    };
    let document_id = match Uuid::parse_str(body.document_id.trim()) {
        Ok(value) => value,
        Err(_) => return api_error(StatusCode::BAD_REQUEST, "invalid_document_id", "The document id is invalid."),
    };
    let document = match get_document(&state.db, business_id, document_id, state.document_read_options.phase2_enabled).await {
        Ok(Some(value)) => value,
        Ok(None) => return api_error(StatusCode::NOT_FOUND, "document_not_found", "Document was not found."),
        Err(error) => return document_read_error_response(error),
    };
    if document.workspace_area == "phase2" {
        if !access.has_zatca_access { return billing_error(true); }
    } else if !access.has_general_access {
        return billing_error(false);
    }
    if body.preview_only && body.promote_artifact {
        return api_error(StatusCode::BAD_REQUEST, "preview_cannot_promote", "Preview-only renders cannot promote the document artifact.");
    }
    let client_idempotency_key = match headers.get("idempotency-key").and_then(|value| value.to_str().ok()) {
        Some(value) if !value.trim().is_empty() => value.trim(),
        _ => return api_error(StatusCode::BAD_REQUEST, "idempotency_key_required", "Idempotency-Key is required for Rust generation jobs."),
    };
    let requested_format = body.requested_format.as_deref().unwrap_or("pdf");
    let result = if body.preview_only {
        // Preview idempotency is revision-derived on the server so browser refreshes/double-clicks
        // converge on one artifact for the same document revision/format/variant. Include the
        // runtime build SHA so a renderer release cannot keep serving a preview produced by an
        // older image for an otherwise unchanged draft.
        let revision_micros = match sqlx::query_scalar::<_, i64>(
            "SELECT (EXTRACT(EPOCH FROM updated_at) * 1000000)::bigint FROM documents_document WHERE id=$1 AND business_id=$2"
        ).bind(document_id).bind(business_id).fetch_optional(&state.db).await {
            Ok(Some(value)) => value,
            Ok(None) => return api_error(StatusCode::NOT_FOUND, "document_not_found", "Document was not found."),
            Err(error) => return api_error(StatusCode::SERVICE_UNAVAILABLE, "document_revision_lookup_failed", &error.to_string()),
        };
        let variant = body.pdf_variant.as_deref().unwrap_or("").trim().to_ascii_lowercase();
        let stable_key = format!(
            "preview:{document_id}:{}:{variant}:{revision_micros}:{BUILD_SHA}",
            requested_format.trim().to_ascii_lowercase(),
        );
        enqueue_preview_render_job(
            &state.db, business_id, principal.user_id, document_id, requested_format,
            &stable_key, body.pdf_variant.as_deref(), &state.job_subject_prefix,
        ).await
    } else {
        enqueue_render_job(
            &state.db, business_id, principal.user_id, document_id, requested_format,
            client_idempotency_key, body.promote_artifact, true,
            &state.job_subject_prefix,
        ).await
    };
    match result {
        Ok(receipt) => {
            let status = if receipt.created { StatusCode::ACCEPTED } else { StatusCode::OK };
            (status, Json(receipt)).into_response()
        }
        Err(error) => generation_error_response(error),
    }
}

async fn generation_job_status(
    State(state): State<AppState>,
    Extension(principal): Extension<Principal>,
    AxumPath(job_id): AxumPath<String>,
    Query(query): Query<GenerationStatusQuery>,
    headers: HeaderMap,
) -> Response {
    let selected = selected_business(&headers, query.business_id.as_deref());
    let (business, access) = match resolve_business_read_access(&state, &principal, selected).await {
        Ok(value) => value,
        Err(response) => return response,
    };
    if !access.has_general_access && !access.has_zatca_access {
        return billing_error(false);
    }
    let business_id = match Uuid::parse_str(&business.business_id) {
        Ok(value) => value,
        Err(_) => return api_error(StatusCode::SERVICE_UNAVAILABLE, "business_context_invalid", "Business context is invalid."),
    };
    let job_id = match Uuid::parse_str(job_id.trim()) {
        Ok(value) => value,
        Err(_) => return api_error(StatusCode::BAD_REQUEST, "invalid_generation_job_id", "The generation job id is invalid."),
    };
    // A bounded long poll returns as soon as the worker commits completion. It
    // removes browser backoff latency and repeated auth/database round trips
    // without weakening the durable outbox/worker generation path.
    let wait_ms = query.wait_ms.min(10_000);
    let deadline = tokio::time::Instant::now() + Duration::from_millis(wait_ms);
    loop {
        match get_generation_job_status(&state.db, business_id, job_id).await {
            Ok(Some(status)) => {
                let job_terminal = matches!(status.job_state.as_str(), "succeeded" | "failed" | "cancelled");
                let run_terminal = matches!(status.run_status.as_str(), "succeeded" | "failed" | "cancelled");
                if wait_ms == 0 || job_terminal || run_terminal || tokio::time::Instant::now() >= deadline {
                    return Json(status).into_response();
                }
            }
            Ok(None) => return api_error(StatusCode::NOT_FOUND, "generation_job_not_found", "Generation job was not found."),
            Err(error) => return generation_error_response(error),
        }
        tokio::time::sleep(Duration::from_millis(40)).await;
    }
}


fn generation_error_response(error: GenerationError) -> Response {
    let code = error.code();
    match error {
        GenerationError::InvalidRequest(message) => api_error_detail(StatusCode::BAD_REQUEST, code, message),
        GenerationError::DocumentNotFound | GenerationError::JobNotFound | GenerationError::RunNotFound => {
            api_error(StatusCode::NOT_FOUND, code, "Generation resource was not found.")
        }
        GenerationError::Phase2NotSupported => api_error(
            StatusCode::CONFLICT,
            code,
            "Phase 2 customer rendering is allowed only when the authoritative Rust ZATCA lifecycle permits it.",
        ),
        other => {
            error!(error = %other, "Rust generation API failed");
            api_error(StatusCode::SERVICE_UNAVAILABLE, code, "Generation orchestration is temporarily unavailable.")
        }
    }
}

async fn resolve_business_access(
    state: &AppState,
    principal: &Principal,
    selected: Option<&str>,
) -> Result<(BusinessContext, BillingAccess), Response> {
    let business = resolve_business(&state.db, principal, selected)
        .await
        .map_err(business_error_response)?;
    let access = resolve_billing_access(&state.db, principal, &business)
        .await
        .map_err(|error| {
            warn!(%error, "Rust billing lookup failed");
            api_error(
                StatusCode::SERVICE_UNAVAILABLE,
                "billing_access_unavailable",
                "Billing access could not be verified.",
            )
        })?;
    Ok((business, access))
}

fn selected_business<'a>(headers: &'a HeaderMap, query_business: Option<&'a str>) -> Option<&'a str> {
    headers
        .get("x-business-id")
        .and_then(|value| value.to_str().ok())
        .or(query_business)
}

fn billing_error(phase2: bool) -> Response {
    if phase2 {
        api_error(
            StatusCode::BAD_REQUEST,
            "zatca_plan_required",
            "A ZATCA Compliance plan is required for Phase 2 documents.",
        )
    } else {
        api_error(
            StatusCode::BAD_REQUEST,
            "general_plan_required",
            "The Phase 1 plan is required for this business.",
        )
    }
}


fn document_read_error_response(error: DocumentReadError) -> Response {
    match error {
        DocumentReadError::InvalidFilter { field, message } => api_error_detail(
            StatusCode::BAD_REQUEST,
            "invalid_document_filter",
            format!("Invalid {field}: {message}"),
        ),
        DocumentReadError::InvalidCursor => api_error(
            StatusCode::BAD_REQUEST,
            "invalid_document_cursor",
            "The document cursor is invalid or expired.",
        ),
        DocumentReadError::Database(error) => {
            error!(%error, "Rust document query failed");
            api_error(
                StatusCode::SERVICE_UNAVAILABLE,
                "document_read_unavailable",
                "Document data could not be loaded.",
            )
        }
    }
}

async fn health() -> impl IntoResponse {
    (
        StatusCode::OK,
        Json(HealthResponse {
            status: "ok",
            service: SERVICE_NAME,
        }),
    )
}

async fn ready(State(state): State<AppState>) -> impl IntoResponse {
    let check = tokio::time::timeout(Duration::from_secs(2), async {
        database_ready(&state.db).await.map_err(|error| error.to_string())?;
        docgen_business_runtime::readiness(&state.db)
            .await
            .map_err(|error| error.to_string())?;
        Ok::<(), String>(())
    })
    .await;
    let auth_status = "configured";
    let document_runtime_status = "authoritative";
    let generation_status = "authoritative";
    match check {
        Ok(Ok(())) => (
            StatusCode::OK,
            Json(ReadyResponse {
                status: "ok",
                service: SERVICE_NAME,
                database: "ok",
                auth: auth_status,
                document_runtime: document_runtime_status,
                generation: generation_status,
                business_runtime: "authoritative",
            }),
        ),
        Ok(Err(error)) => {
            warn!(%error, "readiness check failed");
            (
                StatusCode::SERVICE_UNAVAILABLE,
                Json(ReadyResponse {
                    status: "unavailable",
                    service: SERVICE_NAME,
                    database: "unavailable",
                    auth: auth_status,
                    document_runtime: document_runtime_status,
                    generation: generation_status,
                    business_runtime: "unavailable",
                }),
            )
        }
        Err(_) => {
            warn!("readiness check timed out");
            (
                StatusCode::SERVICE_UNAVAILABLE,
                Json(ReadyResponse {
                    status: "unavailable",
                    service: SERVICE_NAME,
                    database: "unavailable",
                    auth: auth_status,
                    document_runtime: document_runtime_status,
                    generation: generation_status,
                    business_runtime: "unavailable",
                }),
            )
        }
    }
}

async fn version(State(state): State<AppState>) -> impl IntoResponse {
    Json(VersionResponse {
        service: SERVICE_NAME,
        version: VERSION,
        build_sha: BUILD_SHA,
        uptime_seconds: state.started_at.elapsed().as_secs(),
    })
}

fn auth_error_response(error: AuthError) -> Response {
    match error {
        AuthError::MissingAuthorization | AuthError::InvalidAuthorization => api_error(
            StatusCode::UNAUTHORIZED,
            "authentication_required",
            "A valid Bearer access token is required.",
        ),
        AuthError::InactiveUser | AuthError::InactiveSession | AuthError::CredentialsChanged => api_error(
            StatusCode::UNAUTHORIZED,
            "session_inactive",
            "The account session is no longer active.",
        ),
        AuthError::UnverifiedUser => api_error(StatusCode::FORBIDDEN, "email_not_verified", "Verify your email before using this service."),
        AuthError::MissingSession => api_error(
            StatusCode::UNAUTHORIZED,
            "session_required",
            "This access token does not contain an active session identifier.",
        ),
        AuthError::WrongTokenType | AuthError::InvalidUserId | AuthError::InvalidToken(_) => api_error(
            StatusCode::UNAUTHORIZED,
            "invalid_access_token",
            "The access token is invalid or expired.",
        ),
        AuthError::Database(_) => api_error(
            StatusCode::SERVICE_UNAVAILABLE,
            "authentication_unavailable",
            "Authentication state could not be verified.",
        ),
    }
}

fn business_error_response(error: BusinessError) -> Response {
    match error {
        BusinessError::InvalidSelection => api_error(
            StatusCode::BAD_REQUEST,
            "invalid_business_id",
            "The selected business id is invalid.",
        ),
        BusinessError::BusinessNotOwned => api_error(
            StatusCode::FORBIDDEN,
            "business_access_denied",
            "The selected business was not found or does not belong to this account.",
        ),
        BusinessError::ModuleAccessDenied => api_error(
            StatusCode::FORBIDDEN,
            "module_access_denied",
            "The selected business does not grant access to this module.",
        ),
        BusinessError::ModuleEntitlementRequired => api_error(
            StatusCode::PAYMENT_REQUIRED,
            "module_subscription_required",
            "The selected business does not have an active Billing product assignment for this module.",
        ),
        BusinessError::NoActiveBusiness => api_error(
            StatusCode::UNPROCESSABLE_ENTITY,
            "no_active_business",
            "No active business account exists for this user.",
        ),
        BusinessError::SelectionRequired => api_error(
            StatusCode::BAD_REQUEST,
            "business_selection_required",
            "Multiple active businesses exist. Send X-Business-ID to select one.",
        ),
        BusinessError::Database(_) => api_error(
            StatusCode::SERVICE_UNAVAILABLE,
            "business_context_unavailable",
            "Business context could not be loaded.",
        ),
    }
}

fn api_error(status: StatusCode, code: &'static str, detail: impl ToString) -> Response {
    (status, Json(json!({"detail": detail.to_string(), "code": code}))).into_response()
}

fn api_error_detail(status: StatusCode, code: &'static str, detail: String) -> Response {
    (status, Json(json!({"detail": detail, "code": code}))).into_response()
}

async fn shutdown_signal() {
    let ctrl_c = async {
        if let Err(error) = tokio::signal::ctrl_c().await {
            error!(%error, "failed to install Ctrl+C handler");
        }
    };

    #[cfg(unix)]
    let terminate = async {
        match tokio::signal::unix::signal(tokio::signal::unix::SignalKind::terminate()) {
            Ok(mut signal) => {
                signal.recv().await;
            }
            Err(error) => {
                error!(%error, "failed to install SIGTERM handler");
                std::future::pending::<()>().await;
            }
        }
    };

    #[cfg(not(unix))]
    let terminate = std::future::pending::<()>();

    tokio::select! {
        () = ctrl_c => info!("received Ctrl+C"),
        () = terminate => info!("received SIGTERM"),
    }
}

fn probe_live() -> ExitCode {
    let port = std::env::var("RUST_API_PORT")
        .ok()
        .and_then(|value| value.parse::<u16>().ok())
        .unwrap_or(8081);
    let address = SocketAddr::new(IpAddr::V4(Ipv4Addr::LOCALHOST), port);
    match TcpStream::connect_timeout(&address, Duration::from_secs(2)) {
        Ok(_) => ExitCode::SUCCESS,
        Err(_) => ExitCode::FAILURE,
    }
}


// Historical GET paths keep strict command resolvers separate.
async fn resolve_business_read_access(
    state: &AppState,
    principal: &Principal,
    selected: Option<&str>,
) -> Result<(BusinessContext, BillingAccess), Response> {
    let business = resolve_business(&state.db, principal, selected)
        .await
        .map_err(business_error_response)?;
    let access = docgen_auth::resolve_billing_read_access(&state.db, principal, &business)
        .await
        .map_err(|error| {
            warn!(%error, "Rust billing lookup failed");
            api_error(
                StatusCode::SERVICE_UNAVAILABLE,
                "billing_access_unavailable",
                "Billing access could not be verified.",
            )
        })?;
    Ok((business, access))
}
