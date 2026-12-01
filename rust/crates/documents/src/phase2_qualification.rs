//! Runs only against a disposable Django-created fixture; no gateway or email transport.
use super::*;
use serde_json::{json, Value};
use sqlx::postgres::PgPoolOptions;

#[tokio::test]
#[ignore = "requires disposable PostgreSQL Phase 2 output fixture"]
async fn postgres_customer_output_boundaries() {
    let url = std::env::var("ZATCA_QUALIFICATION_DATABASE_URL").expect("disposable test DB URL");
    assert!(url.rsplit('/').next().unwrap_or("").starts_with("test_"));
    let input: Value =
        serde_json::from_str(&std::env::var("ZATCA_OUTPUT_FIXTURE").unwrap()).unwrap();
    let business = Uuid::parse_str(input["business_id"].as_str().unwrap()).unwrap();
    let document = Uuid::parse_str(input["document_id"].as_str().unwrap()).unwrap();
    let artifact = Uuid::parse_str(input["artifact_id"].as_str().unwrap()).unwrap();
    let pool = PgPoolOptions::new()
        .max_connections(2)
        .connect(&url)
        .await
        .unwrap();
    let accepted = input["allowed"].as_bool().unwrap();
    let result = docgen_zatca_evidence::load(&pool, business, document).await;
    assert_eq!(result.is_ok(), accepted, "{result:?}");
    assert!(docgen_zatca_evidence::load(&pool, Uuid::new_v4(), document)
        .await
        .is_err());
    let xml = official_xml(&pool, business, document).await;
    assert_eq!(xml.is_ok(), accepted, "{xml:?}");
    let artifact_ready = accepted && input["pdf_bound"].as_bool().unwrap();
    let pdf = get_artifact_by_id_for_stream(&pool, business, document, artifact).await;
    assert_eq!(pdf.is_ok(), artifact_ready, "{pdf:?}");
    let claims = docgen_document_delivery::DeliveryToken {
        version: 2,
        document_id: document,
        business_id: business,
        delivery_id: Uuid::new_v4(),
        artifact: "page".into(),
        pdf_artifact_id: Some(artifact),
        pdf_sha256: None,
        xml_sha256: None,
        expires_at: Utc::now() + chrono::Duration::minutes(5),
    };
    let public = docgen_document_delivery::public_document_summary(&pool, &claims).await;
    assert_eq!(public.is_ok(), artifact_ready, "{public:?}");
    let generate = docgen_generation::enqueue_render_job(
        &pool,
        business,
        input["actor_id"].as_i64().unwrap(),
        document,
        "pdf",
        &format!("qualification-{}", Uuid::new_v4()),
        true,
        true,
        "qualification.jobs",
    )
    .await;
    assert_eq!(generate.is_ok(), accepted, "{generate:?}");
    if artifact_ready {
        let runtime=docgen_document_delivery::DeliveryRuntimeConfig::from_env().unwrap();
        let without_xml=docgen_document_delivery::enqueue_customer_delivery(&pool,&runtime,business,input["actor_id"].as_i64().unwrap(),document,
            docgen_document_delivery::DeliveryRequest{recipient_email:"customer@example.invalid".into(),recipient_name:"Test Customer".into(),message:String::new(),include_xml:false,dry_run:true},
            &format!("qualification-no-xml-{}",Uuid::new_v4()),"qualification.jobs").await;
        let standard=input["source"].as_str()!=Some("signed_xml");
        if standard {
            assert!(without_xml.is_err(),"standard delivery cannot omit XML");assert!(without_xml.unwrap_err().to_string().contains("XML"));
            let with_xml=docgen_document_delivery::enqueue_customer_delivery(&pool,&runtime,business,input["actor_id"].as_i64().unwrap(),document,
                docgen_document_delivery::DeliveryRequest{recipient_email:"customer@example.invalid".into(),recipient_name:"Test Customer".into(),message:String::new(),include_xml:true,dry_run:true},
                &format!("qualification-with-xml-{}",Uuid::new_v4()),"qualification.jobs").await.unwrap();
            assert!(with_xml.links.xml_url.is_some());
            let engine=docgen_document_delivery::DeliveryEngine::from_env().unwrap();
            let old_job=json!({"schema_version":1,"document_mode":"zatca_phase2_production","delivery_id":Uuid::new_v4(),"document_id":document,"business_id":business,"actor_id":input["actor_id"],"recipient_email":"customer@example.invalid","recipient_name":"Test Customer","include_xml":false,"subject":"Legacy","text_body":"Legacy","html_body":"Legacy","links":{"pdf_url":"https://docs.example.invalid/fixture","xml_url":null,"page_url":null,"expires_in_seconds":300,"expires_in_label":"5 minutes"}});
            let blocked=engine.execute(&pool,&old_job.to_string()).await.unwrap_err();
            assert!(blocked.to_string().contains("XML"),"{blocked}");
        }
        else {assert!(without_xml.is_ok(),"{without_xml:?}");}
    }
    if let Ok((frozen, proof)) = result {
        let (bytes, source, hash, filename) = xml.unwrap();
        assert_eq!(filename, input["filename"].as_str().unwrap());
        assert_eq!(source, input["source"].as_str().unwrap());
        assert_eq!(docgen_zatca_evidence::sha256(bytes.as_bytes()), hash);
        assert_eq!(proof.official_xml_sha256, hash);
        assert_eq!(frozen.qr_base64, input["qr"].as_str().unwrap());
    }
    pool.close().await;
}

#[tokio::test]
#[ignore = "requires disposable PostgreSQL timestamp fixture"]
async fn postgres_snapshot_time_and_replacement_boundaries() {
    let url = std::env::var("ZATCA_QUALIFICATION_DATABASE_URL").unwrap();
    assert!(url.rsplit('/').next().unwrap_or("").starts_with("test_"));
    let input: Value = serde_json::from_str(&std::env::var("ZATCA_TIME_FIXTURE").unwrap()).unwrap();
    let id = |key: &str| Uuid::parse_str(input[key].as_str().unwrap()).unwrap();
    let pool = PgPoolOptions::new()
        .max_connections(2)
        .connect(&url)
        .await
        .unwrap();
    let result = ensure_phase2_snapshot_authoritative(
        &pool,
        id("business_id"),
        input["actor_id"].as_i64().unwrap(),
        id("document_id"),
        Some(id("profile_id")),
        None,
    )
    .await;
    assert_eq!(
        result.is_ok(),
        input["allowed"].as_bool().unwrap(),
        "{result:?}"
    );
    if let Err(error)=&result {
        assert!(error.to_string().contains(input["expected_error"].as_str().unwrap()),"{error}");
    }
    if let Ok(snapshot) = result {
        let canonical: Value = sqlx::query_scalar(
            "SELECT frozen_canonical_payload FROM zatca_zatcadocumentsnapshot WHERE id=$1",
        )
        .bind(snapshot)
        .fetch_one(&pool)
        .await
        .unwrap();
        let generated = docgen_zatca_evidence::generated_at(&canonical).unwrap();
        assert!(
            (Utc::now() - generated).num_seconds().abs() < 30,
            "generation time is server-authoritative"
        );
        assert_eq!(canonical["issue_date"], input["expected_date"]);
        assert_eq!(canonical["currency_code"],"SAR");
        if let Some(end)=input["expected_supply_end"].as_str(){assert_eq!(canonical["supply_end_date"],end);}
        let origin = docgen_zatca_evidence::reporting_origin(&canonical).unwrap();
        if let Some(expected) = input["expected_origin"].as_str() {
            assert_eq!(
                origin,
                DateTime::parse_from_rfc3339(expected)
                    .unwrap()
                    .with_timezone(&Utc)
            );
        }
        if let Some(other) = input["duplicate_document_id"].as_str() {
            let duplicate = ensure_phase2_snapshot_authoritative(
                &pool,
                id("business_id"),
                input["actor_id"].as_i64().unwrap(),
                Uuid::parse_str(other).unwrap(),
                Some(id("profile_id")),
                None,
            )
            .await;
            assert!(
                duplicate.is_err(),
                "a second replacement must not freeze for the same original"
            );
        }
    }
    pool.close().await;
}
