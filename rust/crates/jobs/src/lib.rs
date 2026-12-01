use serde::{Deserialize, Serialize};
use serde_json::Value;
use sqlx::{FromRow, PgPool, Postgres, Transaction};
use uuid::Uuid;
use thiserror::Error;



pub const ACCOUNTING_SOURCE_POST_JOB_TYPE: &str = "accounting.source-post.v1";
pub const ACCOUNTING_SOURCE_POST_SUBJECT_SUFFIX: &str = "runtime.accounting.source-post.v1";

#[derive(Debug, Clone)]
pub struct TransactionalJobSpec<'a> {
    pub job_type: &'a str,
    pub subject: &'a str,
    pub idempotency_key: &'a str,
    pub priority: i16,
    pub business_id: Option<Uuid>,
    pub actor_id: Option<i64>,
    pub aggregate_type: &'a str,
    pub aggregate_id: &'a str,
    pub payload: Value,
    pub metadata: Value,
    pub max_attempts: i16,
}

/// Insert an EngineJob and its publish event in the caller's PostgreSQL transaction.
/// The `(job_type,idempotency_key)` database constraint is the durable idempotency authority.
/// Existing jobs are returned without creating another outbox event.
pub async fn enqueue_transactional_job(
    tx: &mut Transaction<'_, Postgres>,
    spec: TransactionalJobSpec<'_>,
) -> Result<Uuid, sqlx::Error> {
    if let Some(existing) = sqlx::query_scalar::<_, Uuid>(
        "SELECT id FROM engine_enginejob WHERE job_type=$1 AND idempotency_key=$2",
    )
    .bind(spec.job_type)
    .bind(spec.idempotency_key)
    .fetch_optional(&mut **tx)
    .await? {
        return Ok(existing);
    }

    let job_id = Uuid::new_v4();
    let event_id = Uuid::new_v4();
    let inserted = sqlx::query_scalar::<_, Uuid>(
        r#"INSERT INTO engine_enginejob (
             id,created_at,updated_at,job_type,subject,schema_version,idempotency_key,priority,business_id,actor_id,
             aggregate_type,aggregate_id,payload,result,state,available_at,attempt_count,max_attempts,lease_owner,
             lease_expires_at,heartbeat_at,dispatch_count,last_dispatched_at,started_at,finished_at,last_error_code,last_error_message,metadata
           ) VALUES ($1,NOW(),NOW(),$2,$3,1,$4,$5,$6,$7,$8,$9,$10,'{}'::jsonb,'pending',NOW(),0,$11,'',NULL,NULL,0,NULL,NULL,NULL,'','',$12)
           ON CONFLICT (job_type,idempotency_key) DO NOTHING
           RETURNING id"#,
    )
    .bind(job_id)
    .bind(spec.job_type)
    .bind(spec.subject)
    .bind(spec.idempotency_key)
    .bind(spec.priority)
    .bind(spec.business_id)
    .bind(spec.actor_id)
    .bind(spec.aggregate_type)
    .bind(spec.aggregate_id)
    .bind(&spec.payload)
    .bind(spec.max_attempts.max(1))
    .bind(&spec.metadata)
    .fetch_optional(&mut **tx)
    .await?;

    let Some(job_id) = inserted else {
        return sqlx::query_scalar::<_, Uuid>(
            "SELECT id FROM engine_enginejob WHERE job_type=$1 AND idempotency_key=$2",
        )
        .bind(spec.job_type)
        .bind(spec.idempotency_key)
        .fetch_one(&mut **tx)
        .await;
    };

    let envelope = serde_json::json!({
        "schema_version": 1,
        "event_id": event_id,
        "job_id": job_id,
        "job_type": spec.job_type,
    });
    sqlx::query(
        r#"INSERT INTO engine_outboxevent (
             id,created_at,updated_at,job_id,event_type,subject,schema_version,aggregate_type,aggregate_id,payload,headers,priority,state,available_at,
             publish_attempts,max_publish_attempts,locked_by,locked_until,published_at,last_error
           ) VALUES ($1,NOW(),NOW(),$2,'engine.job.requested.v1',$3,1,$4,$5,$6,'{}'::jsonb,$7,'pending',NOW(),0,50,'',NULL,NULL,'')"#,
    )
    .bind(event_id)
    .bind(job_id)
    .bind(spec.subject)
    .bind(spec.aggregate_type)
    .bind(spec.aggregate_id)
    .bind(envelope)
    .bind(spec.priority)
    .execute(&mut **tx)
    .await?;
    Ok(job_id)
}

#[derive(Debug, Clone, Deserialize, Serialize)]
pub struct JobEnvelope {
    pub schema_version: u16,
    pub event_id: String,
    pub job_id: String,
    pub job_type: String,
}

#[derive(Debug, Clone, FromRow)]
pub struct OutboxRecord {
    pub id: String,
    pub job_id: Option<String>,
    pub subject: String,
    pub payload_json: String,
    pub publish_attempts: i32,
    pub max_publish_attempts: i16,
}

#[derive(Debug, Clone, FromRow)]
pub struct ClaimedJob {
    pub id: String,
    pub job_type: String,
    pub subject: String,
    pub payload_json: String,
    pub attempt_count: i32,
    pub max_attempts: i16,
    pub attempt_id: String,
}

#[derive(Debug, Clone)]
pub enum ClaimOutcome {
    Claimed(ClaimedJob),
    Busy,
    NotReady,
    Terminal(String),
    Missing,
}

#[derive(Debug, Error)]
pub enum JobStoreError {
    #[error("database error: {0}")]
    Database(#[from] sqlx::Error),
    #[error("job payload is invalid JSON: {0}")]
    InvalidPayload(#[from] serde_json::Error),
}

#[derive(Debug, FromRow)]
struct JobStateRow {
    state: String,
    not_ready: bool,
}

pub async fn recover_expired_outbox_leases(pool: &PgPool) -> Result<u64, JobStoreError> {
    let result = sqlx::query(
        r#"
        UPDATE engine_outboxevent
        SET state = 'pending',
            locked_by = '',
            locked_until = NULL,
            updated_at = NOW(),
            last_error = CASE
                WHEN last_error = '' THEN 'dispatcher lease expired before publish completion'
                ELSE last_error
            END
        WHERE state = 'publishing'
          AND locked_until IS NOT NULL
          AND locked_until <= NOW()
        "#,
    )
    .execute(pool)
    .await?;
    Ok(result.rows_affected())
}

pub async fn claim_outbox_batch(
    pool: &PgPool,
    dispatcher_id: &str,
    lease_seconds: i64,
    batch_size: i64,
) -> Result<Vec<OutboxRecord>, JobStoreError> {
    let rows = sqlx::query_as::<_, OutboxRecord>(
        r#"
        WITH candidates AS (
            SELECT id
            FROM engine_outboxevent
            WHERE state = 'pending'
              AND available_at <= NOW()
              AND publish_attempts < max_publish_attempts
            ORDER BY priority DESC, created_at ASC
            FOR UPDATE SKIP LOCKED
            LIMIT $1
        )
        UPDATE engine_outboxevent AS event
        SET state = 'publishing',
            locked_by = $2,
            locked_until = NOW() + ($3::bigint * INTERVAL '1 second'),
            publish_attempts = publish_attempts + 1,
            updated_at = NOW()
        FROM candidates
        WHERE event.id = candidates.id
        RETURNING
            event.id::text AS id,
            event.job_id::text AS job_id,
            event.subject,
            event.payload::text AS payload_json,
            event.publish_attempts::int AS publish_attempts,
            event.max_publish_attempts::smallint AS max_publish_attempts
        "#,
    )
    .bind(batch_size)
    .bind(dispatcher_id)
    .bind(lease_seconds)
    .fetch_all(pool)
    .await?;
    Ok(rows)
}

pub async fn mark_outbox_published(pool: &PgPool, event: &OutboxRecord) -> Result<(), JobStoreError> {
    let mut tx = pool.begin().await?;
    sqlx::query(
        r#"
        UPDATE engine_outboxevent
        SET state = 'published',
            published_at = NOW(),
            locked_by = '',
            locked_until = NULL,
            last_error = '',
            updated_at = NOW()
        WHERE id = $1::uuid
        "#,
    )
    .bind(&event.id)
    .execute(&mut *tx)
    .await?;

    if let Some(job_id) = event.job_id.as_deref() {
        sqlx::query(
            r#"
            UPDATE engine_enginejob
            SET dispatch_count = dispatch_count + 1,
                last_dispatched_at = NOW(),
                updated_at = NOW()
            WHERE id = $1::uuid
            "#,
        )
        .bind(job_id)
        .execute(&mut *tx)
        .await?;
    }
    tx.commit().await?;
    Ok(())
}

pub async fn mark_outbox_failed(
    pool: &PgPool,
    event: &OutboxRecord,
    error_message: &str,
) -> Result<(), JobStoreError> {
    let terminal = event.publish_attempts >= i32::from(event.max_publish_attempts);
    let delay = publish_backoff_seconds(event.publish_attempts);
    sqlx::query(
        r#"
        UPDATE engine_outboxevent
        SET state = CASE WHEN $2 THEN 'failed' ELSE 'pending' END,
            available_at = CASE
                WHEN $2 THEN available_at
                ELSE NOW() + ($3::bigint * INTERVAL '1 second')
            END,
            locked_by = '',
            locked_until = NULL,
            last_error = LEFT($4, 4000),
            updated_at = NOW()
        WHERE id = $1::uuid
        "#,
    )
    .bind(&event.id)
    .bind(terminal)
    .bind(delay)
    .bind(error_message)
    .execute(pool)
    .await?;
    Ok(())
}

pub async fn reconcile_pending_jobs(pool: &PgPool, stale_seconds: i64, limit: i64) -> Result<u64, JobStoreError> {
    let mut tx = pool.begin().await?;
    let acquired = sqlx::query_scalar::<_, bool>("SELECT pg_try_advisory_xact_lock(742871204)")
        .fetch_one(&mut *tx)
        .await?;
    if !acquired {
        tx.rollback().await?;
        return Ok(0);
    }

    // A broker redelivery normally recovers a crashed worker. This database
    // sweep is the second safety net: even if JetStream state is lost, an
    // expired PostgreSQL lease is converted back into durable pending work.
    sqlx::query(
        r#"
        UPDATE engine_enginejobattempt AS attempt
        SET finished_at = NOW(),
            outcome = 'lease_expired',
            error_code = 'worker_lease_expired',
            error_message = 'worker lease expired before the attempt committed a terminal state',
            updated_at = NOW()
        FROM engine_enginejob AS job
        WHERE attempt.job_id = job.id
          AND attempt.attempt_number = job.attempt_count
          AND attempt.finished_at IS NULL
          AND job.state = 'running'
          AND job.lease_expires_at IS NOT NULL
          AND job.lease_expires_at <= NOW()
        "#,
    )
    .execute(&mut *tx)
    .await?;

    sqlx::query(
        r#"
        UPDATE engine_enginejob
        SET state = CASE WHEN attempt_count < max_attempts THEN 'pending' ELSE 'failed' END,
            available_at = CASE WHEN attempt_count < max_attempts THEN NOW() ELSE available_at END,
            lease_owner = '',
            lease_expires_at = NULL,
            heartbeat_at = NOW(),
            finished_at = CASE WHEN attempt_count < max_attempts THEN NULL ELSE NOW() END,
            last_error_code = 'worker_lease_expired',
            last_error_message = 'worker lease expired before completion; recovered by dispatcher reconciliation',
            updated_at = NOW()
        WHERE state = 'running'
          AND lease_expires_at IS NOT NULL
          AND lease_expires_at <= NOW()
        "#,
    )
    .execute(&mut *tx)
    .await?;

    let result = sqlx::query(
        r#"
        INSERT INTO engine_outboxevent (
            id, created_at, updated_at, job_id, event_type, subject, schema_version,
            aggregate_type, aggregate_id, payload, headers, priority, state,
            available_at, publish_attempts, max_publish_attempts, locked_by,
            locked_until, published_at, last_error
        )
        SELECT
            gen_random_uuid(), NOW(), NOW(), job.id, 'engine.job.requested.v1', job.subject, 1,
            job.aggregate_type, job.aggregate_id,
            jsonb_build_object(
                'schema_version', 1,
                'event_id', 'reconciled:' || job.id::text || ':' || job.attempt_count::text,
                'job_id', job.id::text,
                'job_type', job.job_type
            ),
            '{}'::jsonb, job.priority, 'pending', GREATEST(job.available_at, NOW()),
            0, 50, '', NULL, NULL, 'reconciled missing/stale delivery event'
        FROM engine_enginejob AS job
        WHERE job.state = 'pending'
          AND job.available_at <= NOW()
          AND (
              job.last_dispatched_at IS NULL
              OR job.last_dispatched_at <= NOW() - ($1::bigint * INTERVAL '1 second')
          )
          AND NOT EXISTS (
              SELECT 1
              FROM engine_outboxevent AS event
              WHERE event.job_id = job.id
                AND event.state IN ('pending', 'publishing', 'failed')
          )
        ORDER BY job.priority DESC, job.created_at ASC
        LIMIT $2
        "#,
    )
    .bind(stale_seconds)
    .bind(limit)
    .execute(&mut *tx)
    .await?;
    let count = result.rows_affected();
    tx.commit().await?;
    Ok(count)
}

pub async fn claim_job(
    pool: &PgPool,
    job_id: &str,
    worker_id: &str,
    lease_seconds: i64,
) -> Result<ClaimOutcome, JobStoreError> {
    let mut tx = pool.begin().await?;

    // If this is a broker redelivery after a worker crash, close the expired
    // attempt before incrementing the authoritative attempt counter.
    sqlx::query(
        r#"
        UPDATE engine_enginejobattempt AS attempt
        SET finished_at = NOW(),
            outcome = 'lease_expired',
            error_code = 'worker_lease_expired',
            error_message = 'worker lease expired before completion; reclaimed by another worker',
            updated_at = NOW()
        FROM engine_enginejob AS job
        WHERE job.id = $1::uuid
          AND attempt.job_id = job.id
          AND attempt.attempt_number = job.attempt_count
          AND attempt.finished_at IS NULL
          AND job.state = 'running'
          AND job.lease_expires_at IS NOT NULL
          AND job.lease_expires_at <= NOW()
        "#,
    )
    .bind(job_id)
    .execute(&mut *tx)
    .await?;

    let row = sqlx::query_as::<_, ClaimedJob>(
        r#"
        WITH claimed AS (
            UPDATE engine_enginejob
            SET state = 'running',
                attempt_count = attempt_count + 1,
                lease_owner = $2,
                lease_expires_at = NOW() + ($3::bigint * INTERVAL '1 second'),
                heartbeat_at = NOW(),
                started_at = COALESCE(started_at, NOW()),
                last_error_code = '',
                last_error_message = '',
                updated_at = NOW()
            WHERE id = $1::uuid
              AND attempt_count < max_attempts
              AND (
                  (state = 'pending' AND available_at <= NOW())
                  OR (state = 'running' AND lease_expires_at IS NOT NULL AND lease_expires_at <= NOW())
              )
            RETURNING id, job_type, subject, payload, attempt_count, max_attempts
        ), inserted_attempt AS (
            INSERT INTO engine_enginejobattempt (
                id, created_at, updated_at, job_id, attempt_number, worker_id,
                started_at, finished_at, outcome, error_code, error_message, metadata
            )
            SELECT gen_random_uuid(), NOW(), NOW(), id, attempt_count, $2,
                   NOW(), NULL, '', '', '', '{}'::jsonb
            FROM claimed
            RETURNING id, job_id
        )
        SELECT
            claimed.id::text AS id,
            claimed.job_type,
            claimed.subject,
            claimed.payload::text AS payload_json,
            claimed.attempt_count::int AS attempt_count,
            claimed.max_attempts::smallint AS max_attempts,
            inserted_attempt.id::text AS attempt_id
        FROM claimed
        JOIN inserted_attempt ON inserted_attempt.job_id = claimed.id
        "#,
    )
    .bind(job_id)
    .bind(worker_id)
    .bind(lease_seconds)
    .fetch_optional(&mut *tx)
    .await?;

    if let Some(claimed) = row {
        tx.commit().await?;
        return Ok(ClaimOutcome::Claimed(claimed));
    }

    let state = sqlx::query_as::<_, JobStateRow>(
        r#"
        SELECT state,
               (available_at > NOW()) AS not_ready
        FROM engine_enginejob
        WHERE id = $1::uuid
        "#,
    )
    .bind(job_id)
    .fetch_optional(&mut *tx)
    .await?;

    tx.commit().await?;
    Ok(match state {
        None => ClaimOutcome::Missing,
        Some(row) if matches!(row.state.as_str(), "succeeded" | "failed" | "cancelled") => ClaimOutcome::Terminal(row.state),
        Some(row) if row.not_ready => ClaimOutcome::NotReady,
        Some(_) => ClaimOutcome::Busy,
    })
}

pub async fn heartbeat_job(
    pool: &PgPool,
    job: &ClaimedJob,
    worker_id: &str,
    lease_seconds: i64,
) -> Result<bool, JobStoreError> {
    let result = sqlx::query(
        r#"
        UPDATE engine_enginejob
        SET heartbeat_at = NOW(),
            lease_expires_at = NOW() + ($3::bigint * INTERVAL '1 second'),
            updated_at = NOW()
        WHERE id = $1::uuid
          AND state = 'running'
          AND lease_owner = $2
        "#,
    )
    .bind(&job.id)
    .bind(worker_id)
    .bind(lease_seconds)
    .execute(pool)
    .await?;
    Ok(result.rows_affected() == 1)
}

pub async fn complete_job_success(
    pool: &PgPool,
    job: &ClaimedJob,
    worker_id: &str,
    result: &serde_json::Value,
) -> Result<bool, JobStoreError> {
    let mut tx = pool.begin().await?;
    let result_json = serde_json::to_string(result)?;
    let updated = sqlx::query(
        r#"
        UPDATE engine_enginejob
        SET state = 'succeeded',
            result = $3::jsonb,
            lease_owner = '',
            lease_expires_at = NULL,
            heartbeat_at = NOW(),
            finished_at = NOW(),
            updated_at = NOW()
        WHERE id = $1::uuid
          AND state = 'running'
          AND lease_owner = $2
        "#,
    )
    .bind(&job.id)
    .bind(worker_id)
    .bind(result_json)
    .execute(&mut *tx)
    .await?;

    if updated.rows_affected() == 1 {
        sqlx::query(
            r#"
            UPDATE engine_enginejobattempt
            SET finished_at = NOW(), outcome = 'succeeded', updated_at = NOW()
            WHERE id = $1::uuid
            "#,
        )
        .bind(&job.attempt_id)
        .execute(&mut *tx)
        .await?;
        tx.commit().await?;
        Ok(true)
    } else {
        tx.rollback().await?;
        Ok(false)
    }
}

pub async fn complete_job_failure(
    pool: &PgPool,
    job: &ClaimedJob,
    worker_id: &str,
    error_code: &str,
    error_message: &str,
    retryable: bool,
) -> Result<bool, JobStoreError> {
    complete_job_failure_with_delay(
        pool, job, worker_id, error_code, error_message, retryable, None,
    ).await
}

pub async fn complete_job_failure_with_delay(
    pool: &PgPool,
    job: &ClaimedJob,
    worker_id: &str,
    error_code: &str,
    error_message: &str,
    retryable: bool,
    retry_after_seconds: Option<i64>,
) -> Result<bool, JobStoreError> {
    let mut tx = pool.begin().await?;
    let can_retry = retryable && job.attempt_count < i32::from(job.max_attempts);
    let retry_delay = retry_after_seconds
        .unwrap_or_else(|| job_backoff_seconds(job.attempt_count))
        .clamp(1, 6 * 60 * 60);
    let outcome = if can_retry { "retry" } else { "failed" };

    sqlx::query(
        r#"
        UPDATE engine_enginejobattempt
        SET finished_at = NOW(), outcome = $2,
            error_code = LEFT($3, 128), error_message = LEFT($4, 4000), updated_at = NOW()
        WHERE id = $1::uuid
        "#,
    )
    .bind(&job.attempt_id)
    .bind(outcome)
    .bind(error_code)
    .bind(error_message)
    .execute(&mut *tx)
    .await?;

    let updated = sqlx::query(
        r#"
        UPDATE engine_enginejob
        SET state = CASE WHEN $3 THEN 'pending' ELSE 'failed' END,
            available_at = CASE
                WHEN $3 THEN NOW() + ($4::bigint * INTERVAL '1 second')
                ELSE available_at
            END,
            lease_owner = '',
            lease_expires_at = NULL,
            heartbeat_at = NOW(),
            finished_at = CASE WHEN $3 THEN NULL ELSE NOW() END,
            last_error_code = LEFT($5, 128),
            last_error_message = LEFT($6, 4000),
            updated_at = NOW()
        WHERE id = $1::uuid
          AND state = 'running'
          AND lease_owner = $2
        "#,
    )
    .bind(&job.id)
    .bind(worker_id)
    .bind(can_retry)
    .bind(retry_delay)
    .bind(error_code)
    .bind(error_message)
    .execute(&mut *tx)
    .await?;

    if updated.rows_affected() != 1 {
        tx.rollback().await?;
        return Ok(false);
    }

    if can_retry {
        sqlx::query(
            r#"
            INSERT INTO engine_outboxevent (
                id, created_at, updated_at, job_id, event_type, subject, schema_version,
                aggregate_type, aggregate_id, payload, headers, priority, state,
                available_at, publish_attempts, max_publish_attempts, locked_by,
                locked_until, published_at, last_error
            )
            SELECT
                gen_random_uuid(), NOW(), NOW(), id, 'engine.job.requested.v1', subject, 1,
                aggregate_type, aggregate_id,
                jsonb_build_object(
                    'schema_version', 1,
                    'event_id', 'retry:' || id::text || ':' || attempt_count::text,
                    'job_id', id::text,
                    'job_type', job_type
                ),
                '{}'::jsonb, priority, 'pending',
                NOW() + ($2::bigint * INTERVAL '1 second'), 0, 50, '', NULL, NULL, ''
            FROM engine_enginejob
            WHERE id = $1::uuid
            "#,
        )
        .bind(&job.id)
        .bind(retry_delay)
        .execute(&mut *tx)
        .await?;
    }

    tx.commit().await?;
    Ok(true)
}

fn publish_backoff_seconds(attempt: i32) -> i64 {
    let exponent = attempt.clamp(1, 8) as u32;
    i64::from(2_i32.pow(exponent)).min(300)
}

fn job_backoff_seconds(attempt: i32) -> i64 {
    let exponent = attempt.clamp(1, 7) as u32;
    i64::from(2_i32.pow(exponent)).min(120)
}
