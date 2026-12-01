//! Exercises actual reservation SQL against a disposable Django test schema.
use super::*;

#[tokio::test]
#[ignore = "requires an isolated PostgreSQL Django test database"]
async fn postgres_signing_intent_boundaries() {
    let url = std::env::var("ZATCA_QUALIFICATION_DATABASE_URL").unwrap();
    let database = url.rsplit('/').next().unwrap();
    assert!(database.starts_with("test_"), "qualification must use a test database");
    let pool = PgPool::connect(&url).await.unwrap();
    let f: Value = serde_json::from_str(&std::env::var("ZATCA_SIGNING_INTENT_FIXTURE").unwrap()).unwrap();
    let payload: OrchestrationJobPayload = serde_json::from_value(json!({"contract_version":1,
        "record_id":f["record_id"],"profile_id":f["profile_id"],"snapshot_id":f["snapshot_id"],"document_id":f["document_id"],
        "expected_snapshot_hash":"synthetic-snapshot","expected_record_updated_at":f["expected_record_updated_at"]})).unwrap();
    let job_id=f["engine_job_id"].as_str().unwrap();
    let config=OrchestrationConfig { allow_production:false,artifact_root:PathBuf::new(),max_artifact_bytes:1024,chain_lease_seconds:900,subject_prefix:"test".into() };
    // Load the real worker query, not a hand-built context: missing SELECT
    // columns and profile lifecycle mapping must fail this qualification.
    let context=load_context(&pool,job_id,&payload).await.unwrap();
    assert_eq!(context.credential_generation,1);
    validate_context(&config,&context,&payload).await.unwrap();
    let case = f["case"].as_str().unwrap();
    let reservation = reserve_chain(&pool, &context, "qualification", 900).await.unwrap();
    assert_eq!(reservation.invoice_counter_value, 1);
    if case == "lost_reservation" {
        sqlx::query("UPDATE zatca_zatcaegssequence SET reservation_id=$2 WHERE profile_id=$1::uuid")
            .bind(&context.profile_id).bind(Uuid::new_v4()).execute(&pool).await.unwrap();
        assert!(mark_signing_started(&pool, &context, &reservation).await.is_err());
    } else if case != "preflight_failure" {
        mark_signing_started(&pool, &context, &reservation).await.unwrap();
    }
    match case {
        "preflight_failure" | "post_intent_failure" => {
            release_reservation_after_failure(&pool, &context, &reservation, "synthetic_failure", "Synthetic failure at signing boundary", true).await.unwrap();
        }
        "same_record_restart" => {
            assert!(matches!(reserve_chain(&pool, &context, "restarted", 900).await, Err(OrchestrationError::ChainManualReview(_))));
        }
        "expired_other_record" => {
            sqlx::query("UPDATE zatca_zatcaegssequence SET reservation_expires_at=NOW()-INTERVAL '1 second' WHERE profile_id=$1::uuid")
                .bind(&context.profile_id).execute(&pool).await.unwrap();
            let other = ContextRow { run_id: f["other_run_id"].as_str().unwrap().into(), record_id: f["other_record_id"].as_str().unwrap().into(),
                business_id: context.business_id.clone(), profile_id: context.profile_id.clone(), ..Default::default() };
            assert!(matches!(reserve_chain(&pool, &other, "other", 900).await, Err(OrchestrationError::ChainManualReview(_))));
            let state: String = sqlx::query_scalar("SELECT state FROM zatca_zatcaorchestrationrun WHERE id=$1::uuid")
                .bind(&other.run_id).fetch_one(&pool).await.unwrap();
            assert_eq!(state, "manual_review");
        }
        "duplicate_guard" => assert!(mark_signing_started(&pool, &context, &reservation).await.is_err()),
        "lost_reservation" => {},
        _ => panic!("unknown qualification case"),
    }
    let run = sqlx::query("SELECT state,metadata,compliance_artifact_hash FROM zatca_zatcaorchestrationrun WHERE id=$1::uuid")
        .bind(&context.run_id).fetch_one(&pool).await.unwrap();
    let metadata: Value = run.try_get("metadata").unwrap();
    assert_eq!(metadata.get("signing_intent").is_some(), !matches!(case, "preflight_failure" | "lost_reservation"));
    assert_eq!(run.try_get::<String,_>("compliance_artifact_hash").unwrap(), "");
    let seq = sqlx::query("SELECT latest_invoice_counter_value::bigint AS icv,reservation_id::text AS reservation_id FROM zatca_zatcaegssequence WHERE profile_id=$1::uuid")
        .bind(&context.profile_id).fetch_one(&pool).await.unwrap();
    if case == "preflight_failure" {
        assert_eq!(seq.try_get::<i64,_>("icv").unwrap(), 0);
        assert!(seq.try_get::<Option<String>,_>("reservation_id").unwrap().is_none());
        assert_eq!(run.try_get::<String,_>("state").unwrap(), "queued");
        let recovered=load_context(&pool,job_id,&payload).await.unwrap();
        assert_ne!(recovered.record_updated_at,context.record_updated_at);
        validate_context(&config,&recovered,&payload).await.unwrap();
        // Only the exact reservation-authored revision is exempt. A later
        // external change remains stale and must not reach the signing SDK.
        sqlx::query("UPDATE zatca_zatcadocumentrecord SET updated_at=updated_at+INTERVAL '1 second' WHERE id=$1::uuid")
            .bind(&context.record_id).execute(&pool).await.unwrap();
        let changed=load_context(&pool,job_id,&payload).await.unwrap();
        assert!(validate_context(&config,&changed,&payload).await.is_err());
    } else {
        assert_eq!(seq.try_get::<i64,_>("icv").unwrap(), 1);
        assert!(seq.try_get::<Option<String>,_>("reservation_id").unwrap().is_some());
        if case == "post_intent_failure" { assert_eq!(run.try_get::<String,_>("state").unwrap(), "manual_review"); }
    }
    pool.close().await;
}

#[tokio::test]
async fn committed_handoff_redelivery_ignores_obsolete_signing_revision() {
    let config = OrchestrationConfig { allow_production: false, artifact_root: PathBuf::new(), max_artifact_bytes: 1024, chain_lease_seconds: 900, subject_prefix: "test".into() };
    let payload: OrchestrationJobPayload = serde_json::from_value(json!({"contract_version":1,"record_id":"record","profile_id":"profile","snapshot_id":"snapshot","document_id":"document","expected_snapshot_hash":"frozen","expected_record_updated_at":"2020-01-01T00:00:00Z"})).unwrap();
    let mut context = ContextRow { run_state: "transport_queued".into(), transport_attempt_id: Some("attempt".into()),
        record_id: "record".into(), profile_id: "profile".into(), snapshot_id: "snapshot".into(), document_id: "document".into(), snapshot_hash: "frozen".into(),
        credential_status: "revoked".into(), record_updated_at: Utc::now(), ..Default::default() };
    assert!(validate_context(&config, &context, &payload).await.is_ok());
    context.snapshot_hash = "changed".into();
    assert!(validate_context(&config, &context, &payload).await.is_err());
    context.snapshot_hash = "frozen".into(); context.transport_attempt_id = None;
    assert!(validate_context(&config, &context, &payload).await.is_err());
}

#[tokio::test]
#[ignore = "requires isolated PostgreSQL, disposable PKI, the pinned SDK and Java 11"]
async fn postgres_sdk_signed_handoff_is_atomic_and_replay_safe() {
    let url=std::env::var("ZATCA_QUALIFICATION_DATABASE_URL").unwrap();
    assert!(url.rsplit('/').next().unwrap().starts_with("test_"));
    let pool=PgPool::connect(&url).await.unwrap();
    let f:Value=serde_json::from_str(&std::env::var("ZATCA_HANDOFF_FIXTURE").unwrap()).unwrap();
    let pki:Value=serde_json::from_str(&std::env::var("ZATCA_TRUST_FIXTURE").unwrap()).unwrap();
    let root=PathBuf::from(pki["root"].as_str().unwrap());
    let secrets=docgen_zatca_secrets::ZatcaSecretStore::from_env().unwrap();
    let business=f["business_id"].as_str().unwrap();let profile=f["payload"]["profile_id"].as_str().unwrap();
    let certificate=tokio::fs::read_to_string(root.join("leaf.pem")).await.unwrap();
    let key=tokio::fs::read_to_string(root.join("key.pem")).await.unwrap();
    let cert_ref=secrets.write(business,profile,"synthetic-certificate","pem",&certificate).await.unwrap();
    let key_ref=secrets.write(business,profile,"synthetic-key","pem",&key).await.unwrap();
    sqlx::query("UPDATE zatca_zatcaintegrationprofile SET certificate_reference=$2,private_key_reference=$3 WHERE id=$1::uuid")
        .bind(profile).bind(cert_ref).bind(key_ref).execute(&pool).await.unwrap();
    let config=OrchestrationConfig { allow_production:false,artifact_root:root.join("valid"),max_artifact_bytes:10_485_760,chain_lease_seconds:900,subject_prefix:"qualification".into() };
    let engine=ZatcaOrchestrationEngine::new(config).unwrap();
    let payload=serde_json::to_string(&f["payload"]).unwrap();let job=f["engine_job_id"].as_str().unwrap();
    let first=engine.execute(&pool,job,"synthetic-worker",&payload).await.unwrap();
    assert_eq!(first["state"],"transport_queued");assert_eq!(first["invoice_counter_value"],1);
    let record=f["payload"]["record_id"].as_str().unwrap();
    let retained=sqlx::query("SELECT record.xml_hash,record.is_immutable,record.sdk_validation_status,run.metadata,run.compliance_result,attempt.queue_name,attempt.action FROM zatca_zatcadocumentrecord record JOIN zatca_zatcaorchestrationrun run ON run.record_id=record.id JOIN zatca_zatcasubmissionattempt attempt ON attempt.id=run.transport_attempt_id WHERE record.id=$1::uuid")
        .bind(record).fetch_one(&pool).await.unwrap();
    assert!(retained.try_get::<bool,_>("is_immutable").unwrap());
    assert_eq!(retained.try_get::<String,_>("sdk_validation_status").unwrap(),"passed");
    assert_eq!(retained.try_get::<String,_>("queue_name").unwrap(),"simulation");
    assert!(retained.try_get::<Value,_>("metadata").unwrap().get("signing_intent").is_some());
    assert!(retained.try_get::<Value,_>("compliance_result").unwrap().get("signing_trust").is_some());
    let sequence=sqlx::query("SELECT latest_invoice_hash,reservation_id FROM zatca_zatcaegssequence WHERE profile_id=$1::uuid")
        .bind(profile).fetch_one(&pool).await.unwrap();
    assert_eq!(sequence.try_get::<String,_>("latest_invoice_hash").unwrap(),retained.try_get::<String,_>("xml_hash").unwrap());
    assert!(sequence.try_get::<Option<Uuid>,_>("reservation_id").unwrap().is_none());
    // Simulate credential revocation after the atomic handoff, then redelivery.
    sqlx::query("UPDATE zatca_zatcaintegrationprofile SET production_credential_status='revoked',phase2_enabled=FALSE,is_active=FALSE,transport_mode='disabled' WHERE id=$1::uuid")
        .bind(profile).execute(&pool).await.unwrap();
    let replay=engine.execute(&pool,job,"restarted-worker",&payload).await.unwrap();
    assert_eq!(replay["recovered"],true);assert_eq!(replay["transport_attempt_id"],first["transport_attempt_id"]);
    let count:i64=sqlx::query_scalar("SELECT COUNT(*) FROM zatca_zatcasubmissionattempt WHERE record_id=$1::uuid")
        .bind(record).fetch_one(&pool).await.unwrap();assert_eq!(count,1);
    pool.close().await;
}
