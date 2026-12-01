mod zatca_external_webhook;
use std::{path::PathBuf, process::ExitCode, sync::Arc, time::Duration};

use async_nats::jetstream::consumer::{self, AckPolicy};
use docgen_database::{connect_named, ready as database_ready};
use docgen_document_delivery::{DeliveryEngine, DELIVERY_JOB_TYPE};
use docgen_events::EventBus;
use docgen_generation::{execute_render_job, mark_run_failure, GenerationError, RENDER_JOB_TYPE};
use docgen_renderer::{NativeRenderer, RendererConfig};
use docgen_jobs::{
    claim_job, complete_job_failure, complete_job_failure_with_delay, complete_job_success, heartbeat_job,
    ClaimOutcome, ClaimedJob, JobEnvelope,
};
use docgen_runtime_config::JobRuntimeConfig;
use docgen_zatca_control::{
    record_control_worker_error, record_local_validation_worker_error, ControlConfig as ZatcaControlConfig, ZatcaControlEngine, COMPLIANCE_CHECK_JOB_TYPE, LOCAL_VALIDATION_JOB_TYPE, ONBOARDING_JOB_TYPE, PRODUCTION_CSID_JOB_TYPE, CREDENTIAL_RENEWAL_JOB_TYPE,
};
use zatca_external_webhook::{enqueue_transport_webhook, execute_webhook, WEBHOOK_JOB_TYPE};
use docgen_zatca_orchestration::{
    record_worker_error as record_orchestration_worker_error,
    OrchestrationConfig as ZatcaOrchestrationConfig, ZatcaOrchestrationEngine,
    ORCHESTRATION_JOB_TYPE,
};
use docgen_zatca_transport::{
    record_worker_error, ExecutionResult as ZatcaExecutionResult,
    TransportConfig as ZatcaTransportConfig, ZatcaTransportEngine, CLEARANCE_JOB_TYPE,
    REPORTING_JOB_TYPE,
};
use futures_util::StreamExt;
use serde_json::{json, Value};
use sqlx::PgPool;
use tokio::{sync::Semaphore, task::JoinSet};
use tracing::{error, info, warn};

const SERVICE_NAME: &str = "docgen-rust-worker";

#[derive(Clone)]
struct RendererContext {
    renderer: NativeRenderer,
    media_root: PathBuf,
    max_bytes: u64,
}

#[tokio::main]
async fn main() -> ExitCode {
    let probe = std::env::args().nth(1).as_deref() == Some("probe-ready");
    match run(probe).await {
        Ok(()) => ExitCode::SUCCESS,
        Err(error) => {
            eprintln!("{SERVICE_NAME} failed: {error}");
            ExitCode::FAILURE
        }
    }
}

async fn run(probe: bool) -> Result<(), Box<dyn std::error::Error + Send + Sync>> {
    let config = JobRuntimeConfig::from_env("worker")?;
    docgen_telemetry::init(config.log_format);
    let db = connect_named(&config.db, SERVICE_NAME).await?;
    database_ready(&db).await?;
    let bus = EventBus::connect(&config.nats).await?;
    bus.ready().await?;

    let renderer = if config.worker_queue == "renderer" {
        Some(load_renderer_context()?)
    } else {
        None
    };
    if let Some(renderer) = renderer.as_ref() {
        // Load and validate fonts in the long-lived worker process. The first
        // customer preview should not pay renderer initialization and disk I/O.
        renderer.renderer.ready().await?;
    }
    let zatca = if config.worker_queue == "zatca" {
        Some(ZatcaTransportEngine::new(ZatcaTransportConfig::from_env()?)?)
    } else {
        None
    };
    let zatca_orchestrator = if config.worker_queue == "zatca-orchestrator" {
        Some(ZatcaOrchestrationEngine::new(ZatcaOrchestrationConfig::from_env()?)?)
    } else {
        None
    };
    let zatca_control = if config.worker_queue == "zatca-orchestrator" {
        Some(ZatcaControlEngine::new(ZatcaControlConfig::from_env()?)?)
    } else {
        None
    };
    let delivery = if config.worker_queue == "delivery" {
        Some(DeliveryEngine::from_env()?)
    } else {
        None
    };

    if probe {
        if let Some(zatca) = zatca.as_ref() {
            zatca.ready().await?;
        }
        if let Some(orchestrator) = zatca_orchestrator.as_ref() {
            orchestrator.ready().await?;
        }
        if let Some(control) = zatca_control.as_ref() {
            control.ready().await?;
        }
        if let Some(delivery) = delivery.as_ref() {
            delivery.ready().await?;
        }
        return Ok(());
    }

    let (consumer_name, filter_subject) = match config.worker_queue.as_str() {
        "renderer" => (
            "DOCGEN_RENDER_WORKERS",
            format!("{}.document.render.>", bus.subject_prefix()),
        ),
        "zatca" => (
            "DOCGEN_ZATCA_TRANSPORT_WORKERS_V1",
            format!("{}.zatca.transport.>", bus.subject_prefix()),
        ),
        "zatca-orchestrator" => (
            "DOCGEN_ZATCA_ORCHESTRATION_WORKERS_V1",
            format!("{}.zatca.orchestration.>", bus.subject_prefix()),
        ),
        "delivery" => (
            "DOCGEN_DOCUMENT_DELIVERY_WORKERS_V1",
            format!("{}.document.delivery.>", bus.subject_prefix()),
        ),
        _ => (
            "DOCGEN_GENERAL_WORKERS_V2",
            format!("{}.runtime.>", bus.subject_prefix()),
        ),
    };

    let stream = bus
        .jetstream()
        .get_stream(bus.stream_name())
        .await
        .map_err(|error| format!("failed to bind JetStream stream: {error}"))?;
    let consumer = stream
        .get_or_create_consumer(
            consumer_name,
            consumer::pull::Config {
                durable_name: Some(consumer_name.into()),
                description: Some(format!("Docgen Rust {} durable workers", config.worker_queue)),
                ack_policy: AckPolicy::Explicit,
                ack_wait: config.ack_wait,
                max_deliver: 20,
                filter_subject,
                max_ack_pending: config.max_ack_pending,
                ..Default::default()
            },
        )
        .await
        .map_err(|error| format!("failed to create/bind JetStream consumer: {error}"))?;
    let mut messages = consumer
        .messages()
        .await
        .map_err(|error| format!("failed to open JetStream message stream: {error}"))?;

    info!(
        service_id = %config.service_id,
        queue = %config.worker_queue,
        concurrency = config.concurrency,
        lease_seconds = config.lease_duration.as_secs(),
        ack_wait_seconds = config.ack_wait.as_secs(),
        "Rust durable worker started"
    );

    let semaphore = Arc::new(Semaphore::new(config.concurrency));
    let mut tasks = JoinSet::new();
    let mut shutdown = Box::pin(shutdown_signal());

    loop {
        tokio::select! {
            _ = &mut shutdown => {
                info!(queue = %config.worker_queue, "worker shutdown requested; draining in-flight jobs");
                break;
            }
            maybe_message = messages.next() => {
                let Some(message_result) = maybe_message else {
                    warn!(queue = %config.worker_queue, "JetStream consumer stream ended");
                    break;
                };
                let message = match message_result {
                    Ok(message) => message,
                    Err(error) => {
                        warn!(%error, "JetStream consumer yielded an error");
                        continue;
                    }
                };
                let permit = semaphore.clone().acquire_owned().await?;
                let db = db.clone();
                let worker_id = config.service_id.clone();
                let lease_seconds = config.lease_duration.as_secs() as i64;
                let renderer = renderer.clone();
                let zatca = zatca.clone();
                let zatca_orchestrator = zatca_orchestrator.clone();
                let zatca_control = zatca_control.clone();
                let delivery = delivery.clone();
                let queue = config.worker_queue.clone();
                tasks.spawn(async move {
                    let _permit = permit;
                    if let Err(error) = process_message(
                        &db,
                        &worker_id,
                        lease_seconds,
                        &queue,
                        renderer.as_ref(),
                        zatca.as_ref(),
                        zatca_orchestrator.as_ref(),
                        zatca_control.as_ref(),
                        delivery.as_ref(),
                        message,
                    ).await {
                        error!(%error, queue = %queue, "job message processing failed before safe acknowledgement");
                    }
                });
            }
            Some(joined) = tasks.join_next(), if !tasks.is_empty() => {
                if let Err(error) = joined {
                    error!(%error, "job task panicked or was cancelled");
                }
            }
        }
    }

    let drain = async {
        while let Some(joined) = tasks.join_next().await {
            if let Err(error) = joined {
                error!(%error, "job task failed during shutdown drain");
            }
        }
    };
    if tokio::time::timeout(config.graceful_shutdown_timeout, drain).await.is_err() {
        warn!("worker graceful shutdown timeout reached with in-flight jobs");
    }
    let _ = tokio::time::timeout(config.graceful_shutdown_timeout, db.close()).await;
    Ok(())
}

fn load_renderer_context() -> Result<RendererContext, Box<dyn std::error::Error + Send + Sync>> {
    let config = RendererConfig::from_env()?;
    let media_root = config.media_root.clone();
    let max_bytes = config.max_output_bytes;
    let renderer = NativeRenderer::new(config);
    Ok(RendererContext { renderer, media_root, max_bytes })
}

async fn process_message(
    db: &PgPool,
    worker_id: &str,
    lease_seconds: i64,
    queue: &str,
    renderer: Option<&RendererContext>,
    zatca: Option<&ZatcaTransportEngine>,
    zatca_orchestrator: Option<&ZatcaOrchestrationEngine>,
    zatca_control: Option<&ZatcaControlEngine>,
    delivery: Option<&DeliveryEngine>,
    message: async_nats::jetstream::Message,
) -> Result<(), Box<dyn std::error::Error + Send + Sync>> {
    let envelope: JobEnvelope = match serde_json::from_slice(&message.payload) {
        Ok(envelope) => envelope,
        Err(error) => {
            error!(%error, subject = %message.subject, "discarding malformed engine envelope");
            message.ack().await?;
            return Ok(());
        }
    };

    match claim_job(db, &envelope.job_id, worker_id, lease_seconds).await? {
        ClaimOutcome::Claimed(job) => {
            if job.job_type != envelope.job_type {
                let _ = complete_job_failure(
                    db,
                    &job,
                    worker_id,
                    "envelope_job_type_mismatch",
                    "JetStream envelope job_type did not match authoritative PostgreSQL job_type",
                    false,
                )
                .await?;
                message.ack().await?;
                return Ok(());
            }

            match execute_with_heartbeat(db, &job, worker_id, lease_seconds, queue, renderer, zatca, zatca_orchestrator, zatca_control, delivery).await {
                Ok(result) => {
                    if complete_job_success(db, &job, worker_id, &result).await? {
                        info!(job_id = %job.id, job_type = %job.job_type, attempt = job.attempt_count, queue = %queue, "job succeeded");
                    } else {
                        warn!(job_id = %job.id, "job lost its PostgreSQL lease before success commit");
                    }
                }
                Err(failure) => {
                    let terminal = !failure.retryable || job.attempt_count >= i32::from(job.max_attempts);
                    if job.job_type == RENDER_JOB_TYPE {
                        if let Err(error) = mark_run_failure(
                            db,
                            &job.id,
                            worker_id,
                            failure.code,
                            &failure.message,
                            terminal,
                        ).await {
                            warn!(%error, job_id = %job.id, "failed to synchronize generation-run failure state");
                        }
                    }
                    if job.job_type == ORCHESTRATION_JOB_TYPE && terminal {
                        if let Err(error) = record_orchestration_worker_error(
                            db,
                            &job.id,
                            failure.code,
                            &failure.message,
                        )
                        .await
                        {
                            warn!(%error, job_id = %job.id, "failed to synchronize terminal ZATCA orchestration state");
                        }
                    }
                    if terminal && job.job_type == LOCAL_VALIDATION_JOB_TYPE {
                        if let Err(error) = record_local_validation_worker_error(db, &job.id, &failure.message).await {
                            warn!(%error, job_id = %job.id, "failed to synchronize terminal ZATCA local-validation state");
                        }
                    }
                    if terminal && [COMPLIANCE_CHECK_JOB_TYPE, ONBOARDING_JOB_TYPE, PRODUCTION_CSID_JOB_TYPE, CREDENTIAL_RENEWAL_JOB_TYPE].contains(&job.job_type.as_str()) {
                        if let Err(error) = record_control_worker_error(db, &job.id, failure.code, &failure.message).await {
                            warn!(%error, job_id = %job.id, "failed to synchronize terminal ZATCA compliance-check state");
                        }
                    }
                    complete_job_failure_with_delay(
                        db,
                        &job,
                        worker_id,
                        failure.code,
                        &failure.message,
                        failure.retryable,
                        failure.retry_after_seconds,
                    )
                    .await?;
                    warn!(job_id = %job.id, code = failure.code, retryable = failure.retryable, queue = %queue, "job failed");
                }
            }
            message.ack().await?;
        }
        ClaimOutcome::Terminal(state) => {
            info!(job_id = %envelope.job_id, %state, "acknowledging duplicate delivery for terminal job");
            message.ack().await?;
        }
        ClaimOutcome::Busy => {
            info!(job_id = %envelope.job_id, "acknowledging duplicate delivery for active leased job");
            message.ack().await?;
        }
        ClaimOutcome::NotReady => {
            info!(job_id = %envelope.job_id, "acknowledging stale delivery for future-scheduled job");
            message.ack().await?;
        }
        ClaimOutcome::Missing => {
            error!(job_id = %envelope.job_id, "JetStream delivery referenced a missing PostgreSQL job");
            message.ack().await?;
        }
    }
    Ok(())
}

async fn execute_with_heartbeat(
    db: &PgPool,
    job: &ClaimedJob,
    worker_id: &str,
    lease_seconds: i64,
    queue: &str,
    renderer: Option<&RendererContext>,
    zatca: Option<&ZatcaTransportEngine>,
    zatca_orchestrator: Option<&ZatcaOrchestrationEngine>,
    zatca_control: Option<&ZatcaControlEngine>,
    delivery: Option<&DeliveryEngine>,
) -> Result<Value, JobFailure> {
    let mut execution = Box::pin(execute_job(db, job, worker_id, queue, renderer, zatca, zatca_orchestrator, zatca_control, delivery));
    let heartbeat_seconds = (lease_seconds / 3).clamp(5, 30) as u64;
    let mut heartbeat = tokio::time::interval(Duration::from_secs(heartbeat_seconds));
    // Consume the immediate first tick; the job was just leased.
    heartbeat.tick().await;

    loop {
        tokio::select! {
            result = &mut execution => return result,
            _ = heartbeat.tick() => {
                match heartbeat_job(db, job, worker_id, lease_seconds).await {
                    Ok(true) => {},
                    Ok(false) => return Err(JobFailure {
                        code: "job_lease_lost",
                        message: "PostgreSQL job lease was lost while work was executing".into(),
                        retryable: true,
                        retry_after_seconds: None,
                    }),
                    Err(error) => return Err(JobFailure {
                        code: "job_heartbeat_failed",
                        message: error.to_string(),
                        retryable: true,
                        retry_after_seconds: None,
                    }),
                }
            }
        }
    }
}

struct JobFailure {
    code: &'static str,
    message: String,
    retryable: bool,
    retry_after_seconds: Option<i64>,
}

async fn execute_job(
    db: &PgPool,
    job: &ClaimedJob,
    worker_id: &str,
    queue: &str,
    renderer: Option<&RendererContext>,
    zatca: Option<&ZatcaTransportEngine>,
    zatca_orchestrator: Option<&ZatcaOrchestrationEngine>,
    zatca_control: Option<&ZatcaControlEngine>,
    delivery: Option<&DeliveryEngine>,
) -> Result<Value, JobFailure> {
    match (queue, job.job_type.as_str()) {
        ("general", "runtime.probe.v1") => {
            let payload: Value = serde_json::from_str(&job.payload_json).map_err(|error| JobFailure {
                code: "invalid_job_payload",
                message: error.to_string(),
                retryable: false,
                retry_after_seconds: None,
            })?;
            Ok(json!({
                "ok": true,
                "worker_id": worker_id,
                "echo": payload,
            }))
        }
        ("renderer", RENDER_JOB_TYPE) => {
            let renderer = renderer.ok_or_else(|| JobFailure {
                code: "renderer_worker_misconfigured",
                message: "renderer worker is missing its native Rust renderer configuration".into(),
                retryable: false,
                retry_after_seconds: None,
            })?;
            let result = execute_render_job(
                db,
                &renderer.renderer,
                &renderer.media_root,
                renderer.max_bytes,
                &job.id,
                worker_id,
                &job.payload_json,
            )
            .await
            .map_err(generation_failure)?;
            serde_json::to_value(result).map_err(|error| JobFailure {
                code: "generation_result_serialization_failed",
                message: error.to_string(),
                retryable: false,
                retry_after_seconds: None,
            })
        }
        ("zatca-orchestrator", ONBOARDING_JOB_TYPE) => {
            let control = zatca_control.ok_or_else(|| JobFailure { code: "zatca_control_worker_misconfigured", message: "ZATCA orchestrator worker is missing its control configuration".into(), retryable: false, retry_after_seconds: None })?;
            control.execute_onboarding(db, &job.id, &job.payload_json).await.map_err(|error| JobFailure { code: error.code(), message: error.to_string(), retryable: error.retryable(), retry_after_seconds: error.retry_after_seconds() })
        }
        ("zatca-orchestrator", PRODUCTION_CSID_JOB_TYPE) => {
            let control = zatca_control.ok_or_else(|| JobFailure { code: "zatca_control_worker_misconfigured", message: "ZATCA orchestrator worker is missing its control configuration".into(), retryable: false, retry_after_seconds: None })?;
            control.execute_production_csid(db, &job.id, &job.payload_json).await.map_err(|error| JobFailure { code: error.code(), message: error.to_string(), retryable: error.retryable(), retry_after_seconds: error.retry_after_seconds() })
        }
        ("zatca-orchestrator", CREDENTIAL_RENEWAL_JOB_TYPE) => {
            let control = zatca_control.ok_or_else(|| JobFailure { code: "zatca_control_worker_misconfigured", message: "ZATCA orchestrator worker is missing its credential-renewal configuration".into(), retryable: false, retry_after_seconds: None })?;
            control.execute_credential_renewal(db, &job.id, &job.payload_json).await.map_err(|error| JobFailure { code: error.code(), message: error.to_string(), retryable: error.retryable(), retry_after_seconds: error.retry_after_seconds() })
        }
        ("zatca-orchestrator", LOCAL_VALIDATION_JOB_TYPE) => {
            let control = zatca_control.ok_or_else(|| JobFailure { code: "zatca_control_worker_misconfigured", message: "ZATCA orchestrator worker is missing its local validation configuration".into(), retryable: false, retry_after_seconds: None })?;
            control.execute_local_validation(db, &job.id, &job.payload_json).await.map_err(|error| JobFailure {
                code: error.code(), message: error.to_string(), retryable: error.retryable(), retry_after_seconds: error.retry_after_seconds(),
            })
        }
        ("zatca-orchestrator", COMPLIANCE_CHECK_JOB_TYPE) => {
            let control = zatca_control.ok_or_else(|| JobFailure {
                code: "zatca_control_worker_misconfigured",
                message: "ZATCA orchestrator worker is missing its control/compliance configuration".into(),
                retryable: false,
                retry_after_seconds: None,
            })?;
            control.execute_compliance_check(db, &job.id, &job.payload_json).await.map_err(|error| JobFailure {
                code: error.code(),
                message: error.to_string(),
                retryable: error.retryable(),
                retry_after_seconds: error.retry_after_seconds(),
            })
        }
        ("zatca-orchestrator", ORCHESTRATION_JOB_TYPE) => {
            let orchestrator = zatca_orchestrator.ok_or_else(|| JobFailure {
                code: "zatca_orchestrator_worker_misconfigured",
                message: "ZATCA orchestrator worker is missing its orchestration configuration".into(),
                retryable: false,
                retry_after_seconds: None,
            })?;
            match orchestrator.execute(db, &job.id, worker_id, &job.payload_json).await {
                Ok(result) => Ok(result),
                Err(error) => {
                    let retryable = error.retryable();
                    if !retryable {
                        if let Err(sync_error) = record_orchestration_worker_error(
                            db,
                            &job.id,
                            error.code(),
                            &error.to_string(),
                        )
                        .await
                        {
                            warn!(%sync_error, job_id = %job.id, "failed to synchronize terminal ZATCA orchestration error");
                        }
                    }
                    Err(JobFailure {
                        code: error.code(),
                        message: error.to_string(),
                        retryable,
                        retry_after_seconds: error.retry_after_seconds(),
                    })
                }
            }
        }
        ("general", WEBHOOK_JOB_TYPE) => {
            execute_webhook(db, &job.payload_json).await.map_err(|error| JobFailure {
                code: error.code, message: error.message, retryable: error.retryable, retry_after_seconds: error.retry_after_seconds,
            })
        }
        ("delivery", DELIVERY_JOB_TYPE) => {
            let delivery = delivery.ok_or_else(|| JobFailure {
                code: "delivery_worker_misconfigured",
                message: "delivery worker is missing SMTP configuration".into(),
                retryable: false,
                retry_after_seconds: None,
            })?;
            delivery.execute(db, &job.payload_json).await.map_err(|error| JobFailure {
                code: error.code(),
                message: error.to_string(),
                retryable: error.retryable(),
                retry_after_seconds: if error.retryable() { Some(30) } else { None },
            })
        }
        ("zatca", job_type) if job_type == CLEARANCE_JOB_TYPE || job_type == REPORTING_JOB_TYPE => {
            let zatca = zatca.ok_or_else(|| JobFailure {
                code: "zatca_worker_misconfigured",
                message: "ZATCA worker is missing its transport engine configuration".into(),
                retryable: false,
                retry_after_seconds: None,
            })?;
            let transport_result = match zatca
                .execute(db, &job.id, job.attempt_count, &job.payload_json)
                .await
            {
                Ok(result) => result,
                Err(error) => {
                    let retryable = error.retryable();
                    if !retryable {
                        if let Err(sync_error) = record_worker_error(db, &job.id, error.code(), &error.to_string()).await {
                            warn!(%sync_error, job_id = %job.id, "failed to synchronize terminal ZATCA worker error");
                        }
                    }
                    return Err(JobFailure {
                        code: error.code(),
                        retryable,
                        retry_after_seconds: if retryable { Some(60) } else { None },
                        message: error.to_string(),
                    });
                }
            };
            match transport_result {
                ZatcaExecutionResult::Success(result) => {
                    if let Err(error)=enqueue_transport_webhook(db,&job.id,job.subject.split(".runtime.").next().unwrap_or("docgen.jobs")).await { warn!(%error, job_id=%job.id, "failed to enqueue external integration webhook evidence"); }
                    Ok(result)
                },
                ZatcaExecutionResult::Retry { code, message, retry_after_seconds, result } => {
                    let _ = result;
                    Err(JobFailure {
                        code,
                        message,
                        retryable: true,
                        retry_after_seconds: Some(retry_after_seconds),
                    })
                }
                ZatcaExecutionResult::Failure { code, message, result } => {
                    let _ = result;
                    if let Err(error)=enqueue_transport_webhook(db,&job.id,job.subject.split(".runtime.").next().unwrap_or("docgen.jobs")).await { warn!(%error, job_id=%job.id, "failed to enqueue terminal external integration webhook evidence"); }
                    Err(JobFailure {
                        code,
                        message,
                        retryable: false,
                        retry_after_seconds: None,
                    })
                }
            }
        }
        _ => Err(JobFailure {
            code: "unsupported_job_type",
            message: format!("worker queue {queue:?} has no registered handler for {}", job.job_type),
            retryable: false,
            retry_after_seconds: None,
        }),
    }
}


fn generation_failure(error: GenerationError) -> JobFailure {
    JobFailure {
        code: error.code(),
        retryable: error.retryable(),
        retry_after_seconds: None,
        message: error.to_string(),
    }
}



async fn shutdown_signal() {
    let ctrl_c = async {
        let _ = tokio::signal::ctrl_c().await;
    };

    #[cfg(unix)]
    let terminate = async {
        if let Ok(mut signal) = tokio::signal::unix::signal(tokio::signal::unix::SignalKind::terminate()) {
            signal.recv().await;
        }
    };

    #[cfg(not(unix))]
    let terminate = std::future::pending::<()>();

    tokio::select! {
        _ = ctrl_c => {},
        _ = terminate => {},
    }
}
