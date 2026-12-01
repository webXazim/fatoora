//! Handler-level qualification against disposable Django fixtures; no remote calls.
use super::*;
use axum::{
    extract::{Extension, Query, State},
    http::HeaderMap,
    Json,
};
use serde_json::{json, Value};

async fn response_json(response: axum::response::Response, expected: u16) -> Value {
    let status = response.status().as_u16();
    let body = axum::body::to_bytes(response.into_body(), 65536)
        .await
        .unwrap();
    let value: Value = serde_json::from_slice(&body).unwrap();
    assert_eq!(status, expected, "{value}");
    value
}

#[tokio::test]
#[ignore = "requires disposable PostgreSQL outage fixture"]
async fn postgres_outage_handlers_preserve_order_scope_and_replay() {
    let url = std::env::var("ZATCA_QUALIFICATION_DATABASE_URL").unwrap();
    assert!(url.rsplit('/').next().unwrap_or("").starts_with("test_"));
    let fixture: Value =
        serde_json::from_str(&std::env::var("ZATCA_OUTAGE_FIXTURE").unwrap()).unwrap();
    let db = sqlx::postgres::PgPoolOptions::new()
        .max_connections(2)
        .connect(&url)
        .await
        .unwrap();
    let state = AppState {
        db: db.clone(),
        auth: Arc::new(JwtVerifier::new(&docgen_auth::JwtConfig::from_env().unwrap()).unwrap()),
        started_at: Instant::now(),
        document_read_options: ReadOptions::default(),
        job_subject_prefix: "qualification.jobs".into(),
        media_root: std::env::temp_dir(),
        attachment_request_max_bytes: 1024,
        delivery: Arc::new(DeliveryRuntimeConfig::from_env().unwrap()),
    };
    let principal = Principal {
        user_id: fixture["actor_id"].as_i64().unwrap(),
        username: "qualification".into(),
        is_staff: false,
        is_superuser: false,
        session_id: None,
    };
    let profile = Uuid::parse_str(fixture["profile_id"].as_str().unwrap()).unwrap();
    let foreign = Uuid::parse_str(fixture["foreign_profile_id"].as_str().unwrap()).unwrap();
    let mut headers = HeaderMap::new();
    headers.insert(
        "x-business-id",
        fixture["business_id"].as_str().unwrap().parse().unwrap(),
    );
    let incident = Uuid::new_v4();
    let mut prior = None;
    let mut first = None;
    let occurred = chrono::Utc::now() - chrono::Duration::minutes(10);
    for (index, stage) in [
        "started",
        "notified",
        "restored",
        "resolution_notified",
        "reconciled",
    ]
    .iter()
    .enumerate()
    {
        let input = json!({"profile_id":profile,"incident_id":incident,"stage":stage,"expected_event_id":prior,
            "occurred_at":if index==0 {Some(occurred)} else {None},"reference":"TEST-QUALIFICATION","reason":"Verified synthetic outage evidence only"});
        headers.insert(
            "idempotency-key",
            format!("qualification-{incident}-{index}").parse().unwrap(),
        );
        let call = |input: Value, headers: HeaderMap| {
            zatca_outages_api::record_handler(
                State(state.clone()),
                Extension(principal.clone()),
                headers,
                Json(serde_json::from_value(input).unwrap()),
            )
        };
        if index == 0 {
            let mut bad = input.clone();
            bad["profile_id"] = json!(foreign);
            response_json(call(bad, headers.clone()).await, 404).await;
            first = Some((input.clone(), headers.clone()));
        } else {
            let mut stale = input.clone();
            stale["expected_event_id"] = Value::Null;
            response_json(call(stale, headers.clone()).await, 409).await;
        }
        if *stage == "notified" {
            let mut bad = input.clone();
            bad["reference"] = json!("REAL-REFERENCE");
            response_json(call(bad, headers.clone()).await, 400).await;
            let mut skipped = input.clone();
            skipped["stage"] = json!("reconciled");
            response_json(call(skipped, headers.clone()).await, 400).await;
        }
        if *stage=="reconciled" {
            response_json(call(input.clone(),headers.clone()).await,409).await;
            sqlx::query("UPDATE zatca_zatcadocumentrecord SET compliance_status='phase2_accepted' WHERE id=$1")
                .bind(Uuid::parse_str(fixture["pending_record_id"].as_str().unwrap()).unwrap()).execute(&db).await.unwrap();
        }
        let saved = response_json(call(input.clone(), headers.clone()).await, 200).await;
        prior = Some(Uuid::parse_str(saved["id"].as_str().unwrap()).unwrap());
        let replay = response_json(call(input.clone(), headers.clone()).await, 200).await;
        assert_eq!(saved["id"], replay["id"]);
        assert_eq!(replay["idempotent"], true);
        let mut conflict = input;
        conflict["reason"] = json!("Different evidence under the same request key");
        response_json(call(conflict, headers.clone()).await, 409).await;
    }
    let (input, first_headers) = first.unwrap();
    let replay = response_json(
        zatca_outages_api::record_handler(
            State(state.clone()),
            Extension(principal.clone()),
            first_headers,
            Json(serde_json::from_value(input).unwrap()),
        )
        .await,
        200,
    )
    .await;
    assert_eq!(
        replay["idempotent"], true,
        "older event retries remain idempotent"
    );
    let history = response_json(
        zatca_outages_api::list_handler(
            State(state.clone()),
            Extension(principal.clone()),
            headers.clone(),
            Query(zatca_outages_api::OutageQuery {
                profile_id: profile,
            }),
        )
        .await,
        200,
    )
    .await;
    assert_eq!(history["events"].as_array().unwrap().len(), 5);
    assert_eq!(history["environment"], "simulation");
    let operations = |profile_id| {
        zatca_operations_branch_api::submission_operations_handler(
            State(state.clone()),
            Extension(principal.clone()),
            headers.clone(),
            Query(zatca_operations_branch_api::OperationsQuery {
                business_id: None,
                profile_id,
                page: Some(1),
                page_size: Some(10),
            }),
        )
    };
    response_json(operations(Some(profile.to_string())).await, 404).await;
    let production = response_json(operations(None).await, 200).await;
    assert_eq!(production["operations"]["kpis"]["records_total"], 0);
    assert_eq!(production["operations"]["kpis"]["reporting_overdue"], 0);
    let ack = |id| {
        zatca_operations_branch_api::acknowledge_alert_handler(
            State(state.clone()),
            Extension(principal.clone()),
            headers.clone(),
            axum::extract::Path(id),
            Json(zatca_operations_branch_api::AlertAcknowledgeRequest {
                business_id: None,
                note: "Qualification only".into(),
            }),
        )
    };
    response_json(ack(format!("credential:{foreign}")).await, 404).await;
    let prod_profile = fixture["production_profile_id"].as_str().unwrap();
    response_json(ack(format!("credential:{prod_profile}")).await, 200).await;
    assert_eq!(
        response_json(ack(format!("credential:{prod_profile}")).await, 200).await["idempotent"],
        true
    );
    let stranger = Principal {
        user_id: fixture["other_actor_id"].as_i64().unwrap(),
        ..principal
    };
    let denied = zatca_outages_api::list_handler(
        State(state),
        Extension(stranger),
        headers,
        Query(zatca_outages_api::OutageQuery {
            profile_id: profile,
        }),
    )
    .await;
    assert!([403, 404].contains(&denied.status().as_u16()));
    let changed = sqlx::query("UPDATE audits_auditevent SET payload='{}'::jsonb WHERE id=$1")
        .bind(prior.unwrap())
        .execute(&db)
        .await;
    assert!(changed.is_err(), "audit events are append-only");
    db.close().await;
}
