//! A FATOORA 303 creates a separate, durable reporting attempt. It is never an
//! HTTP redirect and never regenerates the signed XML or reserves another ICV.
use super::*;
use sqlx::Row;

pub(super) fn is_instruction(status: StatusCode, action: &str, invoice_profile: &str) -> bool {
    status == StatusCode::SEE_OTHER && action == "clearance" && invoice_profile == "standard"
}

pub(super) async fn retained_instruction(pool: &PgPool, context: &TransportContextRow) -> Result<Option<String>, TransportError> {
    if context.attempt_action != "clearance" || context.invoice_profile != "standard" {
        return Ok(None);
    }
    Ok(sqlx::query_scalar(r#"
        SELECT id::text FROM zatca_zatcatransportexchange
        WHERE submission_attempt_id=$1::uuid AND engine_job_id=$2::uuid
          AND action='clearance' AND environment=$3 AND request_hash=$4
          AND http_status_code=303 AND state='failed' AND completed_at IS NOT NULL
        ORDER BY engine_attempt_number DESC LIMIT 1
    "#).bind(&context.attempt_id).bind(&context.engine_job_id).bind(&context.environment)
        .bind(&context.request_hash).fetch_optional(pool).await?)
}

pub(super) async fn reporting_has_instruction(pool: &PgPool, context: &TransportContextRow) -> Result<bool, TransportError> {
    Ok(sqlx::query_scalar(r#"
        SELECT EXISTS (
          SELECT 1 FROM zatca_zatcasubmissionattempt source
          JOIN zatca_zatcatransportexchange exchange ON exchange.submission_attempt_id=source.id
          WHERE source.id::text=$1 AND exchange.id::text=$2
            AND source.record_id=$3::uuid AND source.business_id=$4::uuid
            AND source.action='clearance' AND source.transport_executor='rust' AND source.http_status_code=303
            AND source.metadata->>'clearance_disabled_reporting_attempt_id'=$5
            AND source.request_hash=$6 AND exchange.request_hash=source.request_hash
            AND exchange.engine_job_id=source.engine_job_id AND exchange.environment=$7
            AND exchange.action='clearance' AND exchange.http_status_code=303
            AND exchange.state='failed' AND exchange.completed_at IS NOT NULL
        )
    "#).bind(context.attempt_request_payload.pointer("/clearance_disabled_source/attempt_id").and_then(Value::as_str).unwrap_or(""))
        .bind(context.attempt_request_payload.pointer("/clearance_disabled_source/exchange_id").and_then(Value::as_str).unwrap_or(""))
        .bind(&context.record_id).bind(&context.business_id).bind(&context.attempt_id)
        .bind(&context.request_hash).bind(&context.environment).fetch_one(pool).await?)
}

pub(super) async fn queue_reporting(pool: &PgPool, context: &TransportContextRow, exchange_id: &str) -> Result<ExecutionResult, TransportError> {
    if !is_instruction(StatusCode::SEE_OTHER, &context.attempt_action, &context.invoice_profile) {
        return Err(TransportError::Contract("clearance-disabled reporting requires a standard clearance attempt".into()));
    }
    let mut tx = pool.begin().await?;
    // The original attempt is the serialization point for retries and recovery.
    let row = sqlx::query(r#"
        SELECT attempt.metadata, job.actor_id
        FROM zatca_zatcasubmissionattempt attempt
        JOIN engine_enginejob job ON job.id=attempt.engine_job_id
        JOIN zatca_zatcadocumentrecord record ON record.id=attempt.record_id
        JOIN zatca_zatcatransportexchange exchange ON exchange.submission_attempt_id=attempt.id
        WHERE attempt.id=$1::uuid AND attempt.engine_job_id=$2::uuid
          AND attempt.record_id=$3::uuid AND attempt.business_id=$4::uuid
          AND attempt.action='clearance' AND attempt.transport_executor='rust'
          AND record.integration_profile_id=$5::uuid AND record.invoice_profile='standard'
          AND record.is_immutable AND record.sdk_validation_status='passed'
          AND attempt.request_hash=$6 AND record.xml_content=$7
          AND exchange.id=$8::uuid AND exchange.engine_job_id=job.id
          AND exchange.http_status_code=303 AND exchange.action='clearance'
          AND exchange.environment=$9 AND exchange.request_hash=attempt.request_hash
          AND exchange.state='failed' AND exchange.completed_at IS NOT NULL
        FOR UPDATE OF attempt
    "#).bind(&context.attempt_id).bind(&context.engine_job_id).bind(&context.record_id)
        .bind(&context.business_id).bind(&context.record_profile_id).bind(&context.request_hash)
        .bind(&context.xml_content).bind(exchange_id).bind(&context.environment)
        .fetch_optional(&mut *tx).await?
        .ok_or_else(|| TransportError::Contract("retained clearance-disabled evidence does not match the immutable invoice".into()))?;
    let metadata: Value = row.try_get("metadata")?;
    if let Some(job) = metadata.get("clearance_disabled_reporting_job_id").and_then(Value::as_str) {
        return Ok(ExecutionResult::Success(json!({"status":"reporting_queued", "reporting_job_id":job, "recovered":true})));
    }
    if sha256_hex(context.xml_content.as_bytes()) != context.request_hash {
        return Err(TransportError::Contract("clearance-disabled XML no longer matches its signed artifact".into()));
    }
    let business_id = Uuid::parse_str(&context.business_id).map_err(|_| TransportError::Contract("invalid reporting business id".into()))?;
    let actor_id: Option<i64> = row.try_get("actor_id")?;
    let attempt_id = Uuid::new_v4();
    let subject = format!("{}.{}", std::env::var("NATS_JOB_SUBJECT_PREFIX").unwrap_or_else(|_| "docgen.jobs".into()).trim_end_matches('.'), REPORTING_JOB_TYPE);
    let key = format!("zatca:clearance-disabled:{}", context.attempt_id);
    let source = json!({"attempt_id":context.attempt_id, "exchange_id":exchange_id});
    let job_id = enqueue_transactional_job(&mut tx, TransactionalJobSpec {
        job_type:REPORTING_JOB_TYPE, subject:&subject, idempotency_key:&key, priority:100,
        business_id:Some(business_id), actor_id, aggregate_type:"zatca_submission_attempt",
        aggregate_id:&attempt_id.to_string(), max_attempts:8,
        payload:json!({"contract_version":1, "submission_attempt_id":attempt_id, "record_id":context.record_id,
            "profile_id":context.record_profile_id, "action":"reporting", "request_hash":context.request_hash, "expected_environment":context.environment}),
        metadata:json!({"zatca":true, "environment":context.environment, "clearance_disabled_source":source}),
    }).await?;
    sqlx::query(r#"
        INSERT INTO zatca_zatcasubmissionattempt (
            id,created_at,updated_at,business_id,record_id,action,status,queue_name,
            request_payload,response_payload,request_hash,response_hash,external_reference,error_message,
            remote_status,remote_message,remote_error_code,remote_severity,is_retryable,next_retry_at,
            http_status_code,retry_count,pre_submit_review,pre_submit_review_hash,pre_submit_confirmed_at,
            pre_submit_confirmed_by_id,production_confirmation_text,submitted_at,completed_at,created_by_id,
            metadata,transport_executor,transport_contract_version,engine_job_id
        ) SELECT $2,NOW(),NOW(),business_id,record_id,'reporting','pending',$3,
            request_payload || jsonb_build_object('clearance_disabled_source',$4::jsonb,'submission_contract',
                jsonb_build_object('version',1,'action','reporting','executor','rust','requires_official_cleared_xml_archive',false,'zatca_sla_hours',24)),
            '{}'::jsonb,request_hash,'','','','','','','',FALSE,NULL,NULL,0,
            pre_submit_review,pre_submit_review_hash,pre_submit_confirmed_at,pre_submit_confirmed_by_id,
            production_confirmation_text,NOW(),NULL,created_by_id,
            metadata || jsonb_build_object('clearance_disabled_source',$4::jsonb),'rust',1,$5
        FROM zatca_zatcasubmissionattempt WHERE id=$1::uuid
    "#).bind(&context.attempt_id).bind(attempt_id).bind(&context.environment).bind(&source).bind(job_id)
        .execute(&mut *tx).await?;
    sqlx::query(r#"
        UPDATE zatca_zatcasubmissionattempt SET status='failed',http_status_code=303,
            remote_status='clearance_disabled',remote_severity='info',is_retryable=FALSE,next_retry_at=NULL,
            completed_at=NOW(),updated_at=NOW(),metadata=metadata || jsonb_build_object(
                'clearance_disabled_reporting_job_id',$2::text,'clearance_disabled_reporting_attempt_id',$3::text)
        WHERE id=$1::uuid
    "#).bind(&context.attempt_id).bind(job_id.to_string()).bind(attempt_id.to_string()).execute(&mut *tx).await?;
    sqlx::query(r#"
        INSERT INTO zatca_zatcareportingjob (id,created_at,updated_at,business_id,record_id,status,
            first_due_at,next_attempt_at,last_attempt_id,attempt_count,last_error,metadata)
        SELECT $2,NOW(),NOW(),attempt.business_id,attempt.record_id,'pending',
            LEAST(document.issued_at, COALESCE(NULLIF(record.canonical_payload->>'reporting_origin',''),record.canonical_payload->>'issue_datetime')::timestamptz, attempt.submitted_at)+INTERVAL '24 hours',NOW(),NULL,0,'',
            jsonb_build_object('sla_hours',24,'clearance_disabled_source',$3::jsonb)
        FROM zatca_zatcasubmissionattempt attempt JOIN zatca_zatcadocumentrecord record ON record.id=attempt.record_id
        JOIN documents_document document ON document.id=record.document_id WHERE attempt.id=$1::uuid
        ON CONFLICT (record_id) DO NOTHING
    "#).bind(&context.attempt_id).bind(Uuid::new_v4()).bind(&source).execute(&mut *tx).await?;
    sqlx::query(r#"
        UPDATE zatca_zatcaorchestrationrun SET state='transport_queued',transport_attempt_id=$2,
            last_error_code='',last_error_message='',completed_at=NULL,updated_at=NOW()
        WHERE transport_attempt_id=$1::uuid AND business_id=$3::uuid
    "#).bind(&context.attempt_id).bind(attempt_id).bind(&context.business_id).execute(&mut *tx).await?;
    sqlx::query(r#"
        UPDATE zatca_zatcadocumentrecord SET compliance_status='phase2_submitted',
            last_compliance_message='Clearance disabled by ZATCA; reporting queued for the same signed invoice.',updated_at=NOW()
        WHERE id=$1::uuid AND business_id=$2::uuid
    "#).bind(&context.record_id).bind(&context.business_id).execute(&mut *tx).await?;
    tx.commit().await?;
    Ok(ExecutionResult::Success(json!({"status":"reporting_queued", "reporting_job_id":job_id,
        "reporting_attempt_id":attempt_id, "clearance_exchange_id":exchange_id})))
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn only_explicit_standard_clearance_303_can_switch_lanes() {
        assert!(is_instruction(StatusCode::SEE_OTHER,"clearance","standard"));
        for status in [StatusCode::OK,StatusCode::FOUND,StatusCode::TEMPORARY_REDIRECT,StatusCode::BAD_REQUEST,StatusCode::CONFLICT,StatusCode::SERVICE_UNAVAILABLE] {
            assert!(!is_instruction(status,"clearance","standard"));
        }
        assert!(!is_instruction(StatusCode::SEE_OTHER,"reporting","standard"));
        assert!(!is_instruction(StatusCode::SEE_OTHER,"clearance","simplified"));
    }

    #[tokio::test]
    #[ignore = "requires the disposable Django PostgreSQL fixture from test_zatca_clearance_disabled.py"]
    async fn postgres_reporting_transition_is_idempotent() {
        let pool = sqlx::postgres::PgPoolOptions::new().max_connections(2)
            .connect(&std::env::var("ZATCA_QUALIFICATION_DATABASE_URL").unwrap()).await.unwrap();
        let job_id = std::env::var("ZATCA_QUALIFICATION_JOB_ID").unwrap();
        let raw = std::env::var("ZATCA_QUALIFICATION_JOB_PAYLOAD").unwrap();
        let payload: TransportJobPayload = serde_json::from_str(&raw).unwrap();
        let context = load_context(&pool, &job_id, &payload).await.unwrap();
        let exchange = retained_instruction(&pool, &context).await.unwrap().unwrap();
        assert!(matches!(queue_reporting(&pool, &context, &exchange).await.unwrap(), ExecutionResult::Success(_)));
        assert!(matches!(queue_reporting(&pool, &context, &exchange).await.unwrap(), ExecutionResult::Success(_)));
        let row = sqlx::query("SELECT engine_job_id::text AS job_id,id::text AS id,queue_name FROM zatca_zatcasubmissionattempt WHERE record_id=$1::uuid AND action='reporting'")
            .bind(&context.record_id).fetch_one(&pool).await.unwrap();
        let next_id: String = row.try_get("id").unwrap();
        let next_job: String = row.try_get("job_id").unwrap();
        assert_eq!(row.try_get::<String,_>("queue_name").unwrap(), context.environment);
        let next_raw: Value = sqlx::query_scalar("SELECT payload FROM engine_enginejob WHERE id=$1::uuid").bind(&next_job).fetch_one(&pool).await.unwrap();
        let next_payload: TransportJobPayload = serde_json::from_value(next_raw).unwrap();
        let mut next = load_context(&pool, &next_job, &next_payload).await.unwrap();
        assert_eq!(next.attempt_id, next_id);
        assert_eq!(next.request_hash, context.request_hash);
        assert_eq!(next.xml_content, context.xml_content);
        assert!(reporting_has_instruction(&pool, &next).await.unwrap());
        next.environment = "unrelated-environment".into();
        assert!(!reporting_has_instruction(&pool, &next).await.unwrap());
        let count: i64 = sqlx::query_scalar("SELECT COUNT(*) FROM zatca_zatcasubmissionattempt WHERE record_id=$1::uuid")
            .bind(&context.record_id).fetch_one(&pool).await.unwrap();
        assert_eq!(count, 2);
        let outbox: i64 = sqlx::query_scalar("SELECT COUNT(*) FROM engine_outboxevent WHERE job_id=$1::uuid")
            .bind(next_job).fetch_one(&pool).await.unwrap();
        assert_eq!(outbox, 1);
    }
}
