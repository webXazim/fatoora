use std::{process::ExitCode, time::Duration};

use bytes::Bytes;
use docgen_database::{connect_named, ready as database_ready};
use docgen_events::EventBus;
use docgen_jobs::{
    claim_outbox_batch, mark_outbox_failed, mark_outbox_published, reconcile_pending_jobs,
    recover_expired_outbox_leases,
};
use docgen_runtime_config::JobRuntimeConfig;
use futures_util::{stream, StreamExt};
use tokio::time::{interval, MissedTickBehavior};
use tracing::{error, info, warn};

const SERVICE_NAME: &str = "docgen-rust-dispatcher";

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
    let config = JobRuntimeConfig::from_env("dispatcher")?;
    docgen_telemetry::init(config.log_format);
    let db = connect_named(&config.db, SERVICE_NAME).await?;
    database_ready(&db).await?;
    let bus = EventBus::connect(&config.nats).await?;
    bus.ready().await?;

    if probe {
        return Ok(());
    }

    info!(
        service_id = %config.service_id,
        stream = %config.nats.stream_name,
        subject_prefix = %config.nats.subject_prefix,
        batch_size = config.batch_size,
        "Rust outbox dispatcher started"
    );

    let recovered = recover_expired_outbox_leases(&db).await?;
    if recovered > 0 {
        warn!(recovered, "recovered expired outbox publishing leases");
    }

    let mut reconcile_tick = interval(Duration::from_secs(60));
    reconcile_tick.set_missed_tick_behavior(MissedTickBehavior::Delay);
    let mut shutdown = Box::pin(shutdown_signal());

    loop {
        tokio::select! {
            _ = &mut shutdown => {
                info!("dispatcher shutdown requested");
                break;
            }
            _ = reconcile_tick.tick() => {
                match reconcile_pending_jobs(&db, 300, 128).await {
                    Ok(count) if count > 0 => warn!(count, "reconciled pending jobs with missing/stale delivery events"),
                    Ok(_) => {},
                    Err(error) => error!(%error, "pending-job reconciliation failed"),
                }
            }
            _ = tokio::time::sleep(config.poll_interval) => {
                let events = match claim_outbox_batch(
                    &db,
                    &config.service_id,
                    config.lease_duration.as_secs() as i64,
                    config.batch_size,
                ).await {
                    Ok(events) => events,
                    Err(error) => {
                        error!(%error, "failed to claim outbox batch");
                        continue;
                    }
                };

                if events.is_empty() {
                    continue;
                }

                let db = db.clone();
                let bus = bus.clone();
                stream::iter(events)
                    .for_each_concurrent(Some(config.concurrency), move |event| {
                        let db = db.clone();
                        let bus = bus.clone();
                        async move {
                            match bus.publish(&event.subject, Bytes::from(event.payload_json.clone())).await {
                                Ok(()) => {
                                    if let Err(error) = mark_outbox_published(&db, &event).await {
                                        // A crash/failure after the JetStream publish is safe: the event
                                        // will be published again after its lease expires, and the worker
                                        // claim is idempotent at the PostgreSQL job row.
                                        error!(event_id = %event.id, %error, "published event but failed to mark outbox row");
                                    }
                                }
                                Err(error) => {
                                    warn!(event_id = %event.id, subject = %event.subject, %error, "JetStream publish failed");
                                    if let Err(db_error) = mark_outbox_failed(&db, &event, &error.to_string()).await {
                                        error!(event_id = %event.id, %db_error, "failed to return outbox event to pending state");
                                    }
                                }
                            }
                        }
                    })
                    .await;
            }
        }
    }

    let _ = tokio::time::timeout(config.graceful_shutdown_timeout, db.close()).await;
    Ok(())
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
