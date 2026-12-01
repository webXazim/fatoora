use axum::{
    extract::{Extension, Path, Query, State},
    http::{HeaderMap, StatusCode},
    response::{IntoResponse, Response},
    Json,
};
use docgen_auth::{resolve_business, Principal};
use docgen_business_runtime::{
    billing_access, billing_account_overview, billing_content, bootstrap_sequences, create_business,
    create_party, create_sequence, delete_business, delete_party, delete_sequence, feature_flags,
    get_business, get_business_profile, get_definition, get_party, get_sequence, get_template, get_template_version,
    list_businesses, list_definitions, list_parties, list_sequences, list_template_versions,
    list_templates, normalize_verification_code, public_verification, relation_matrix,
    ui_schema, update_business, update_business_profile, update_party, update_sequence, workflow_guide,
    BusinessProfileWrite, BusinessWrite, PartyFilter, PartyWrite, RuntimeError, SequenceWrite,
    UiSchemaQuery,
};
use serde::Deserialize;
use serde_json::{json, Value};
use tracing::error;
use uuid::Uuid;

use super::{api_error, business_error_response, AppState};

#[derive(Debug, Default, Deserialize)]
pub struct DefinitionsQuery {
    workspace: Option<String>,
    workspace_area: Option<String>,
    document_area: Option<String>,
    area: Option<String>,
    phase2_lane: Option<String>,
    lane: Option<String>,
    invoice_profile: Option<String>,
    profile: Option<String>,
    invoice_experience: Option<String>,
    experience: Option<String>,
    force_phase2: Option<String>,
    phase2: Option<String>,
    document_mode: Option<String>,
}

impl DefinitionsQuery {
    fn phase2_requested(&self) -> bool {
        let workspace = self
            .workspace
            .as_deref()
            .or(self.workspace_area.as_deref())
            .or(self.document_area.as_deref())
            .or(self.area.as_deref())
            .unwrap_or("")
            .trim()
            .to_ascii_lowercase();
        let document_mode = self
            .document_mode
            .as_deref()
            .unwrap_or("")
            .trim()
            .to_ascii_lowercase();
        matches!(workspace.as_str(), "phase2" | "zatca_phase2" | "zatca-phase2" | "zatca")
            || is_truthy(self.force_phase2.as_deref())
            || is_truthy(self.phase2.as_deref())
            || matches!(
                document_mode.as_str(),
                "sandbox" | "simulation" | "test" | "zatca_sandbox" | "zatca_phase2_sandbox"
                    | "production" | "prod" | "live" | "zatca_production" | "zatca_phase2_production"
            )
    }

    fn ui_query(&self) -> UiSchemaQuery {
        UiSchemaQuery {
            workspace: self
                .workspace
                .clone()
                .or_else(|| self.area.clone())
                .or_else(|| self.workspace_area.clone()),
            phase2_lane: self.phase2_lane.clone().or_else(|| self.lane.clone()),
            invoice_profile: self.invoice_profile.clone().or_else(|| self.profile.clone()),
            invoice_experience: self
                .invoice_experience
                .clone()
                .or_else(|| self.experience.clone()),
        }
    }

    fn ui_phase2_requested(&self) -> bool {
        let q = self.ui_query();
        let workspace = q.workspace.as_deref().unwrap_or("").trim().to_ascii_lowercase();
        let lane = q.phase2_lane.as_deref().unwrap_or("").trim().to_ascii_lowercase();
        let experience = q
            .invoice_experience
            .as_deref()
            .unwrap_or("")
            .trim()
            .to_ascii_lowercase();
        workspace == "phase2" || matches!(lane.as_str(), "b2b" | "b2c") || experience.starts_with("phase2")
    }
}

#[derive(Debug, Default, Deserialize)]
pub struct TemplateQuery {
    definition_code: Option<String>,
}

#[derive(Debug, Default, Deserialize)]
pub struct TemplateVersionQuery {
    template_id: Option<Uuid>,
    definition_code: Option<String>,
}

#[derive(Debug, Default, Deserialize)]
pub struct SequenceBootstrapRequest {
    definition_codes: Option<Vec<String>>,
}


pub async fn businesses_list(
    State(state): State<AppState>,
    Extension(principal): Extension<Principal>,
) -> Response {
    runtime_json(list_businesses(&state.db, principal.user_id).await, StatusCode::OK)
}

pub async fn business_create(
    State(state): State<AppState>,
    Extension(principal): Extension<Principal>,
    headers: HeaderMap,
    Json(payload): Json<BusinessWrite>,
) -> Response {
    let request_id = headers.get("x-request-id").and_then(|value| value.to_str().ok()).unwrap_or("");
    runtime_json(create_business(&state.db, principal.user_id, payload, request_id).await, StatusCode::CREATED)
}

pub async fn business_detail(
    State(state): State<AppState>,
    Extension(principal): Extension<Principal>,
    Path(business_id): Path<Uuid>,
) -> Response {
    runtime_json(get_business(&state.db, principal.user_id, business_id).await, StatusCode::OK)
}

pub async fn business_update(
    State(state): State<AppState>,
    Extension(principal): Extension<Principal>,
    Path(business_id): Path<Uuid>,
    headers: HeaderMap,
    Json(payload): Json<BusinessWrite>,
) -> Response {
    let request_id = headers.get("x-request-id").and_then(|value| value.to_str().ok()).unwrap_or("");
    runtime_json(update_business(&state.db, principal.user_id, business_id, payload, request_id).await, StatusCode::OK)
}

pub async fn business_profile_detail(
    State(state): State<AppState>,
    Extension(principal): Extension<Principal>,
    Path(business_id): Path<Uuid>,
) -> Response {
    runtime_json(get_business_profile(&state.db, principal.user_id, business_id).await, StatusCode::OK)
}

pub async fn business_profile_update(
    State(state): State<AppState>,
    Extension(principal): Extension<Principal>,
    Path(business_id): Path<Uuid>,
    headers: HeaderMap,
    Json(payload): Json<BusinessProfileWrite>,
) -> Response {
    let request_id = headers.get("x-request-id").and_then(|value| value.to_str().ok()).unwrap_or("");
    runtime_json(
        update_business_profile(&state.db, principal.user_id, business_id, payload, request_id).await,
        StatusCode::OK,
    )
}

pub async fn business_delete(
    State(state): State<AppState>,
    Extension(principal): Extension<Principal>,
    Path(business_id): Path<Uuid>,
    headers: HeaderMap,
) -> Response {
    let request_id = headers.get("x-request-id").and_then(|value| value.to_str().ok()).unwrap_or("");
    match delete_business(&state.db, principal.user_id, business_id, request_id).await {
        Ok(()) => StatusCode::NO_CONTENT.into_response(),
        Err(error) => runtime_error_response(error),
    }
}

pub async fn parties_list(
    State(state): State<AppState>,
    Extension(principal): Extension<Principal>,
    headers: HeaderMap,
    Query(query): Query<PartyFilter>,
) -> Response {
    let business_id = match selected_business_id(&state, &principal, &headers, None).await {
        Ok(value) => value,
        Err(response) => return response,
    };
    runtime_json(list_parties(&state.db, business_id, query).await, StatusCode::OK)
}

pub async fn party_create(
    State(state): State<AppState>,
    Extension(principal): Extension<Principal>,
    headers: HeaderMap,
    Json(payload): Json<PartyWrite>,
) -> Response {
    let business_id = match selected_business_id(&state, &principal, &headers, None).await {
        Ok(value) => value,
        Err(response) => return response,
    };
    runtime_json(
        create_party(&state.db, business_id, principal.user_id, payload).await,
        StatusCode::CREATED,
    )
}

pub async fn party_detail(
    State(state): State<AppState>,
    Extension(principal): Extension<Principal>,
    headers: HeaderMap,
    Path(party_id): Path<Uuid>,
) -> Response {
    let business_id = match selected_business_id(&state, &principal, &headers, None).await {
        Ok(value) => value,
        Err(response) => return response,
    };
    runtime_json(get_party(&state.db, business_id, party_id).await, StatusCode::OK)
}

pub async fn party_update(
    State(state): State<AppState>,
    Extension(principal): Extension<Principal>,
    headers: HeaderMap,
    Path(party_id): Path<Uuid>,
    Json(payload): Json<PartyWrite>,
) -> Response {
    let business_id = match selected_business_id(&state, &principal, &headers, None).await {
        Ok(value) => value,
        Err(response) => return response,
    };
    runtime_json(update_party(&state.db, business_id, principal.user_id, party_id, payload).await, StatusCode::OK)
}

pub async fn party_delete(
    State(state): State<AppState>,
    Extension(principal): Extension<Principal>,
    headers: HeaderMap,
    Path(party_id): Path<Uuid>,
) -> Response {
    let business_id = match selected_business_id(&state, &principal, &headers, None).await {
        Ok(value) => value,
        Err(response) => return response,
    };
    match delete_party(&state.db, business_id, party_id).await {
        Ok(()) => StatusCode::NO_CONTENT.into_response(),
        Err(error) => runtime_error_response(error),
    }
}

pub async fn definitions_list(
    State(state): State<AppState>,
    Extension(principal): Extension<Principal>,
    Query(query): Query<DefinitionsQuery>,
) -> Response {
    let (has_general, has_zatca) = match entitlement_flags(&state, principal.user_id).await {
        Ok(value) => value,
        Err(response) => return response,
    };
    runtime_json(
        list_definitions(
            &state.db,
            state.document_read_options.phase2_enabled,
            query.phase2_requested(),
            has_general,
            has_zatca,
        )
        .await,
        StatusCode::OK,
    )
}

pub async fn definition_detail(
    State(state): State<AppState>,
    Extension(principal): Extension<Principal>,
    Path(code): Path<String>,
    Query(query): Query<DefinitionsQuery>,
) -> Response {
    let (has_general, has_zatca) = match entitlement_flags(&state, principal.user_id).await {
        Ok(value) => value,
        Err(response) => return response,
    };
    runtime_json(
        get_definition(
            &state.db,
            &code,
            state.document_read_options.phase2_enabled,
            query.phase2_requested(),
            has_general,
            has_zatca,
        )
        .await,
        StatusCode::OK,
    )
}

pub async fn definition_relation_matrix() -> Response {
    runtime_json(relation_matrix(), StatusCode::OK)
}

pub async fn definition_workflow(
    State(state): State<AppState>,
    Extension(principal): Extension<Principal>,
    Path(code): Path<String>,
    Query(query): Query<DefinitionsQuery>,
) -> Response {
    let (has_general, has_zatca) = match entitlement_flags(&state, principal.user_id).await {
        Ok(value) => value,
        Err(response) => return response,
    };
    if let Err(error) = get_definition(
        &state.db,
        &code,
        state.document_read_options.phase2_enabled,
        query.phase2_requested(),
        has_general,
        has_zatca,
    )
    .await
    {
        return runtime_error_response(error);
    }
    runtime_json(workflow_guide(&code), StatusCode::OK)
}

pub async fn definition_ui_schema(
    State(state): State<AppState>,
    Extension(principal): Extension<Principal>,
    Path(code): Path<String>,
    Query(query): Query<DefinitionsQuery>,
) -> Response {
    let (has_general, has_zatca) = match entitlement_flags(&state, principal.user_id).await {
        Ok(value) => value,
        Err(response) => return response,
    };
    let phase2_requested = query.ui_phase2_requested();
    if let Err(error) = get_definition(
        &state.db,
        &code,
        state.document_read_options.phase2_enabled,
        phase2_requested,
        has_general,
        has_zatca,
    )
    .await
    {
        return runtime_error_response(error);
    }
    runtime_json(
        ui_schema(&code, &query.ui_query(), state.document_read_options.phase2_enabled),
        StatusCode::OK,
    )
}

pub async fn sequences_list(
    State(state): State<AppState>,
    Extension(principal): Extension<Principal>,
    headers: HeaderMap,
) -> Response {
    let business_id = match selected_business_id(&state, &principal, &headers, None).await {
        Ok(value) => value,
        Err(response) => return response,
    };
    runtime_json(list_sequences(&state.db, business_id).await, StatusCode::OK)
}

pub async fn sequence_create(
    State(state): State<AppState>,
    Extension(principal): Extension<Principal>,
    headers: HeaderMap,
    Json(payload): Json<SequenceWrite>,
) -> Response {
    let business_id = match selected_business_id(&state, &principal, &headers, None).await {
        Ok(value) => value,
        Err(response) => return response,
    };
    runtime_json(create_sequence(&state.db, business_id, payload).await, StatusCode::CREATED)
}

pub async fn sequence_detail(
    State(state): State<AppState>,
    Extension(principal): Extension<Principal>,
    headers: HeaderMap,
    Path(sequence_id): Path<Uuid>,
) -> Response {
    let business_id = match selected_business_id(&state, &principal, &headers, None).await {
        Ok(value) => value,
        Err(response) => return response,
    };
    runtime_json(get_sequence(&state.db, business_id, sequence_id).await, StatusCode::OK)
}

pub async fn sequence_update(
    State(state): State<AppState>,
    Extension(principal): Extension<Principal>,
    headers: HeaderMap,
    Path(sequence_id): Path<Uuid>,
    Json(payload): Json<SequenceWrite>,
) -> Response {
    let business_id = match selected_business_id(&state, &principal, &headers, None).await {
        Ok(value) => value,
        Err(response) => return response,
    };
    runtime_json(update_sequence(&state.db, business_id, sequence_id, payload).await, StatusCode::OK)
}

pub async fn sequence_delete(
    State(state): State<AppState>,
    Extension(principal): Extension<Principal>,
    headers: HeaderMap,
    Path(sequence_id): Path<Uuid>,
) -> Response {
    let business_id = match selected_business_id(&state, &principal, &headers, None).await {
        Ok(value) => value,
        Err(response) => return response,
    };
    match delete_sequence(&state.db, business_id, sequence_id).await {
        Ok(()) => StatusCode::NO_CONTENT.into_response(),
        Err(error) => runtime_error_response(error),
    }
}

pub async fn sequence_bootstrap(
    State(state): State<AppState>,
    Extension(principal): Extension<Principal>,
    headers: HeaderMap,
    Json(payload): Json<SequenceBootstrapRequest>,
) -> Response {
    let business_id = match selected_business_id(&state, &principal, &headers, None).await {
        Ok(value) => value,
        Err(response) => return response,
    };
    let codes = payload.definition_codes.map(|values| {
        values
            .into_iter()
            .map(|value| value.trim().to_ascii_lowercase())
            .filter(|value| !value.is_empty())
            .collect::<Vec<_>>()
    });
    match bootstrap_sequences(&state.db, business_id, codes).await {
        Ok(data) => Json(json!({
            "success": true,
            "message": "Document sequences bootstrapped successfully.",
            "data": data,
        }))
        .into_response(),
        Err(error) => runtime_error_response(error),
    }
}

pub async fn sequence_preview(
    State(state): State<AppState>,
    Extension(principal): Extension<Principal>,
    headers: HeaderMap,
    Path(sequence_id): Path<Uuid>,
) -> Response {
    let business_id = match selected_business_id(&state, &principal, &headers, None).await {
        Ok(value) => value,
        Err(response) => return response,
    };
    match docgen_business_runtime::preview_next_number(&state.db, business_id, sequence_id).await {
        Ok(data) => Json(json!({
            "success": true,
            "message": "Next document number preview generated successfully.",
            "data": data,
        }))
        .into_response(),
        Err(error) => runtime_error_response(error),
    }
}

pub async fn templates_list(
    State(state): State<AppState>,
    Query(query): Query<TemplateQuery>,
) -> Response {
    runtime_json(
        list_templates(&state.db, query.definition_code.as_deref()).await,
        StatusCode::OK,
    )
}

pub async fn template_detail(
    State(state): State<AppState>,
    Path(template_id): Path<Uuid>,
) -> Response {
    runtime_json(get_template(&state.db, template_id).await, StatusCode::OK)
}

pub async fn template_versions_list(
    State(state): State<AppState>,
    Query(query): Query<TemplateVersionQuery>,
) -> Response {
    runtime_json(
        list_template_versions(
            &state.db,
            query.template_id,
            query.definition_code.as_deref(),
        )
        .await,
        StatusCode::OK,
    )
}

pub async fn template_version_detail(
    State(state): State<AppState>,
    Path(version_id): Path<Uuid>,
) -> Response {
    runtime_json(get_template_version(&state.db, version_id).await, StatusCode::OK)
}

pub async fn billing_content_handler(State(state): State<AppState>) -> Response {
    runtime_json(billing_content(&state.db).await, StatusCode::OK)
}

pub async fn billing_account_overview_handler(
    State(state): State<AppState>,
    Extension(principal): Extension<Principal>,
    headers: HeaderMap,
) -> Response {
    let selected = headers
        .get("x-business-id")
        .and_then(|value| value.to_str().ok())
        .map(str::trim)
        .filter(|value| !value.is_empty());
    let business_id = if let Some(selected) = selected {
        let business = match resolve_business(&state.db, &principal, Some(selected)).await {
            Ok(value) => value,
            Err(error) => return business_error_response(error),
        };
        match Uuid::parse_str(&business.business_id) {
            Ok(value) => Some(value),
            Err(_) => return api_error(
                StatusCode::SERVICE_UNAVAILABLE,
                "business_context_invalid",
                "Resolved business id is invalid.",
            ),
        }
    } else {
        None
    };
    runtime_json(
        billing_account_overview(&state.db, principal.user_id, business_id).await,
        StatusCode::OK,
    )
}

pub async fn billing_access_handler(
    State(state): State<AppState>,
    Extension(principal): Extension<Principal>,
    headers: HeaderMap,
) -> Response {
    let selected = headers
        .get("x-business-id")
        .and_then(|value| value.to_str().ok())
        .map(str::trim)
        .filter(|value| !value.is_empty());
    let business_id = if let Some(selected) = selected {
        let business = match resolve_business(&state.db, &principal, Some(selected)).await {
            Ok(value) => value,
            Err(error) => return business_error_response(error),
        };
        match Uuid::parse_str(&business.business_id) {
            Ok(value) => Some(value),
            Err(_) => return api_error(
                StatusCode::SERVICE_UNAVAILABLE,
                "business_context_invalid",
                "Resolved business id is invalid.",
            ),
        }
    } else {
        None
    };
    runtime_json(
        billing_access(&state.db, principal.user_id, business_id).await,
        StatusCode::OK,
    )
}

pub async fn features_handler(State(state): State<AppState>) -> Response {
    let result = feature_flags(
        &state.db,
        env_bool("ZATCA_ENABLED", true),
        env_bool("ZATCA_PHASE1_ENABLED", true),
        env_bool("ZATCA_PHASE2_ENABLED", true),
        &std::env::var("ZATCA_PHASE2_RUNTIME_MODE").unwrap_or_else(|_| "development".into()),
        env_bool("ZATCA_PHASE2_ALLOW_LIVE_TRANSPORT", false),
        env_bool("ZATCA_PHASE2_REQUIRE_SDK_VALIDATION", true),
    )
    .await;
    runtime_json(result, StatusCode::OK)
}

pub async fn public_verification_handler(
    State(state): State<AppState>,
    Path(code): Path<String>,
) -> Response {
    let mut response = match public_verification(&state.db, &code).await {
        Ok(data) => Json(json!({"verified": true, "data": data})).into_response(),
        Err(RuntimeError::NotFound) => (
            StatusCode::NOT_FOUND,
            Json(json!({
                "verified": false,
                "message": "Document verification code was not found.",
                "code": normalize_verification_code(&code),
            })),
        ).into_response(),
        Err(error) => runtime_error_response(error),
    };
    response.headers_mut().insert(axum::http::header::CACHE_CONTROL, axum::http::HeaderValue::from_static("no-store, max-age=0"));
    response.headers_mut().insert(axum::http::header::PRAGMA, axum::http::HeaderValue::from_static("no-cache"));
    response.headers_mut().insert(axum::http::HeaderName::from_static("x-content-type-options"), axum::http::HeaderValue::from_static("nosniff"));
    response.headers_mut().insert(axum::http::HeaderName::from_static("x-robots-tag"), axum::http::HeaderValue::from_static("noindex, nofollow, noarchive"));
    response
}

async fn entitlement_flags(state: &AppState, user_id: i64) -> Result<(bool, bool), Response> {
    match billing_access(&state.db, user_id, None).await {
        Ok(value) => Ok((
            value
                .get("hasGeneralAccess")
                .and_then(Value::as_bool)
                .unwrap_or(false),
            value
                .get("hasZatcaAccess")
                .and_then(Value::as_bool)
                .unwrap_or(false),
        )),
        Err(error) => Err(runtime_error_response(error)),
    }
}

async fn selected_business_id(
    state: &AppState,
    principal: &Principal,
    headers: &HeaderMap,
    query_business_id: Option<&str>,
) -> Result<Uuid, Response> {
    let selected = headers
        .get("x-business-id")
        .and_then(|value| value.to_str().ok())
        .or(query_business_id);
    let business = resolve_business(&state.db, principal, selected)
        .await
        .map_err(business_error_response)?;
    Uuid::parse_str(&business.business_id).map_err(|_| {
        api_error(
            StatusCode::SERVICE_UNAVAILABLE,
            "business_context_invalid",
            "Resolved business id is invalid.",
        )
    })
}

fn runtime_json<T: serde::Serialize>(result: Result<T, RuntimeError>, status: StatusCode) -> Response {
    match result {
        Ok(value) => (status, Json(value)).into_response(),
        Err(error) => runtime_error_response(error),
    }
}

fn runtime_error_response(error: RuntimeError) -> Response {
    match error {
        RuntimeError::NotFound => api_error(StatusCode::NOT_FOUND, "not_found", "Resource was not found."),
        RuntimeError::Forbidden(message) => api_error(StatusCode::FORBIDDEN, "forbidden", message),
        RuntimeError::Validation(message) => api_error(StatusCode::BAD_REQUEST, "validation_error", message),
        RuntimeError::Conflict(message) => api_error(StatusCode::CONFLICT, "conflict", message),
        RuntimeError::Database(error) => {
            // Keep SQL/schema details in server logs. Returning the raw database
            // error leaks implementation details and turns an internal defect into
            // a confusing production message for the user.
            error!(%error, "business runtime database operation failed");
            api_error(
                StatusCode::SERVICE_UNAVAILABLE,
                "database_unavailable",
                "Business data is temporarily unavailable.",
            )
        }
        RuntimeError::Asset(message) => api_error(
            StatusCode::INTERNAL_SERVER_ERROR,
            "runtime_asset_invalid",
            message,
        ),
    }
}

fn is_truthy(value: Option<&str>) -> bool {
    matches!(
        value.unwrap_or("").trim().to_ascii_lowercase().as_str(),
        "1" | "true" | "yes" | "on"
    )
}

fn env_bool(name: &str, default: bool) -> bool {
    match std::env::var(name) {
        Ok(value) => matches!(
            value.trim().to_ascii_lowercase().as_str(),
            "1" | "true" | "yes" | "on"
        ),
        Err(_) => default,
    }
}
