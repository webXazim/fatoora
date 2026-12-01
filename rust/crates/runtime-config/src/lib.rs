use std::{env, net::SocketAddr, path::PathBuf, str::FromStr, time::Duration};

use thiserror::Error;

#[derive(Debug, Clone)]
pub struct RuntimeConfig {
    pub bind_addr: SocketAddr,
    pub db: DatabaseConfig,
    pub document_max_page_size: usize,
    pub job_subject_prefix: String,
    pub phase2_reads_enabled: bool,
    pub media_root: PathBuf,
    pub attachment_request_max_bytes: usize,
    pub request_timeout: Duration,
    pub graceful_shutdown_timeout: Duration,
    pub log_format: LogFormat,
}


#[derive(Debug, Clone)]
pub struct NatsConfig {
    pub url: String,
    pub stream_name: String,
    pub subject_prefix: String,
    pub max_messages: i64,
    pub max_bytes: i64,
    pub max_age: Duration,
    pub duplicate_window: Duration,
}

#[derive(Debug, Clone)]
pub struct JobRuntimeConfig {
    pub db: DatabaseConfig,
    pub nats: NatsConfig,
    pub service_id: String,
    pub poll_interval: Duration,
    pub lease_duration: Duration,
    pub batch_size: i64,
    pub ack_wait: Duration,
    pub max_ack_pending: i64,
    pub concurrency: usize,
    pub worker_queue: String,
    pub graceful_shutdown_timeout: Duration,
    pub log_format: LogFormat,
}

#[derive(Debug, Clone)]
pub struct DatabaseConfig {
    pub host: String,
    pub port: u16,
    pub name: String,
    pub user: String,
    pub password: String,
    pub max_connections: u32,
    pub min_connections: u32,
    pub acquire_timeout: Duration,
    pub idle_timeout: Duration,
    pub ssl_mode: DatabaseSslMode,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum DatabaseSslMode {
    Disable,
    Prefer,
    Require,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum LogFormat {
    Json,
    Pretty,
}

#[derive(Debug, Error)]
pub enum ConfigError {
    #[error("missing required environment variable {0}")]
    Missing(&'static str),
    #[error("invalid environment variable {key}: {message}")]
    Invalid { key: &'static str, message: String },
}

impl RuntimeConfig {
    pub fn from_env() -> Result<Self, ConfigError> {
        let bind_addr = parse_or("RUST_API_BIND_ADDR", "0.0.0.0:8081")?;
        let db = DatabaseConfig::from_env()?;

        let document_max_page_size: usize = parse_or("RUST_DOCUMENT_MAX_PAGE_SIZE", "100")?;
        if document_max_page_size == 0 || document_max_page_size > 500 {
            return Err(ConfigError::Invalid {
                key: "RUST_DOCUMENT_MAX_PAGE_SIZE",
                message: "must be between 1 and 500".into(),
            });
        }
        let job_subject_prefix = env::var("NATS_JOB_SUBJECT_PREFIX").unwrap_or_else(|_| "docgen.jobs".into());
        if job_subject_prefix.trim().is_empty() || job_subject_prefix.contains('*') || job_subject_prefix.contains('>') {
            return Err(ConfigError::Invalid {
                key: "NATS_JOB_SUBJECT_PREFIX",
                message: "must be a concrete subject prefix without wildcards".into(),
            });
        }
        let phase2_reads_enabled = parse_bool_or("ZATCA_PHASE2_ENABLED", true)?;
        let media_root = PathBuf::from(env::var("RUNTIME_MEDIA_ROOT").unwrap_or_else(|_| "/app/media".into()));
        if !media_root.is_absolute() {
            return Err(ConfigError::Invalid { key: "RUNTIME_MEDIA_ROOT", message: "must be an absolute path".into() });
        }
        let attachment_request_max_bytes: usize = parse_or("RUST_ATTACHMENT_REQUEST_MAX_BYTES", "33554432")?;
        if !(1_048_576..=268_435_456).contains(&attachment_request_max_bytes) {
            return Err(ConfigError::Invalid { key: "RUST_ATTACHMENT_REQUEST_MAX_BYTES", message: "must be between 1 MiB and 256 MiB".into() });
        }
        let request_timeout = Duration::from_secs(parse_or("RUST_REQUEST_TIMEOUT_SECONDS", "15")?);
        let graceful_shutdown_timeout =
            Duration::from_secs(parse_or("RUST_GRACEFUL_SHUTDOWN_SECONDS", "20")?);
        let log_format = parse_log_format()?;

        Ok(Self {
            bind_addr,
            db,
            document_max_page_size,
            job_subject_prefix,
            phase2_reads_enabled,
            media_root,
            attachment_request_max_bytes,
            request_timeout,
            graceful_shutdown_timeout,
            log_format,
        })
    }
}


impl DatabaseConfig {
    pub fn from_env() -> Result<Self, ConfigError> {
        let config = Self {
            host: required("DB_HOST")?,
            port: parse_or("DB_PORT", "5432")?,
            name: required("DB_NAME")?,
            user: required("DB_USER")?,
            password: required("DB_PASSWORD")?,
            max_connections: parse_or("RUST_DB_MAX_CONNECTIONS", "4")?,
            min_connections: parse_or("RUST_DB_MIN_CONNECTIONS", "1")?,
            acquire_timeout: Duration::from_secs(parse_or("RUST_DB_ACQUIRE_TIMEOUT_SECONDS", "5")?),
            idle_timeout: Duration::from_secs(parse_or("RUST_DB_IDLE_TIMEOUT_SECONDS", "300")?),
            ssl_mode: parse_ssl_mode(env::var("RUST_DB_SSL_MODE").unwrap_or_else(|_| "disable".into()))?,
        };
        if config.min_connections > config.max_connections {
            return Err(ConfigError::Invalid {
                key: "RUST_DB_MIN_CONNECTIONS",
                message: "must not exceed RUST_DB_MAX_CONNECTIONS".into(),
            });
        }
        if config.max_connections == 0 {
            return Err(ConfigError::Invalid {
                key: "RUST_DB_MAX_CONNECTIONS",
                message: "must be at least 1".into(),
            });
        }
        Ok(config)
    }
}

impl NatsConfig {
    pub fn from_env() -> Result<Self, ConfigError> {
        let stream_name = env::var("NATS_JETSTREAM_NAME").unwrap_or_else(|_| "DOCGEN_JOBS".into());
        let subject_prefix = env::var("NATS_JOB_SUBJECT_PREFIX").unwrap_or_else(|_| "docgen.jobs".into());
        if stream_name.trim().is_empty() || stream_name.contains('.') || stream_name.contains('*') || stream_name.contains('>') {
            return Err(ConfigError::Invalid {
                key: "NATS_JETSTREAM_NAME",
                message: "must be a non-empty JetStream name without dots or wildcards".into(),
            });
        }
        if subject_prefix.trim().is_empty() || subject_prefix.contains('*') || subject_prefix.contains('>') {
            return Err(ConfigError::Invalid {
                key: "NATS_JOB_SUBJECT_PREFIX",
                message: "must be a concrete NATS subject prefix without wildcards".into(),
            });
        }
        Ok(Self {
            url: env::var("NATS_URL").unwrap_or_else(|_| "nats://nats:4222".into()),
            stream_name,
            subject_prefix,
            max_messages: parse_or("NATS_JETSTREAM_MAX_MESSAGES", "1000000")?,
            max_bytes: parse_or("NATS_JETSTREAM_MAX_BYTES", "536870912")?,
            max_age: Duration::from_secs(parse_or("NATS_JETSTREAM_MAX_AGE_SECONDS", "604800")?),
            duplicate_window: Duration::from_secs(parse_or("NATS_JETSTREAM_DUPLICATE_WINDOW_SECONDS", "120")?),
        })
    }
}

impl JobRuntimeConfig {
    pub fn from_env(role: &'static str) -> Result<Self, ConfigError> {
        let db = DatabaseConfig::from_env()?;
        let nats = NatsConfig::from_env()?;
        let hostname = env::var("HOSTNAME").unwrap_or_else(|_| "unknown-host".into());
        let explicit = env::var("RUST_SERVICE_ID").unwrap_or_default();
        let service_id = if explicit.trim().is_empty() {
            format!("docgen-{role}-{hostname}")
        } else {
            explicit
        };
        let log_format = parse_log_format()?;
        let worker_queue = env::var("RUST_WORKER_QUEUE").unwrap_or_else(|_| "general".into()).trim().to_ascii_lowercase();
        if !matches!(worker_queue.as_str(), "general" | "renderer" | "zatca" | "zatca-orchestrator" | "delivery") {
            return Err(ConfigError::Invalid {
                key: "RUST_WORKER_QUEUE",
                message: "must be general, renderer, zatca, zatca-orchestrator, or delivery".into(),
            });
        }
        let lease_duration = Duration::from_secs(parse_or("RUST_JOB_LEASE_SECONDS", "90")?);
        let ack_wait = Duration::from_secs(parse_or("RUST_JOB_ACK_WAIT_SECONDS", "120")?);
        let concurrency: usize = parse_or("RUST_JOB_CONCURRENCY", "4")?;
        if concurrency == 0 {
            return Err(ConfigError::Invalid {
                key: "RUST_JOB_CONCURRENCY",
                message: "must be at least 1".into(),
            });
        }
        if ack_wait <= lease_duration {
            return Err(ConfigError::Invalid {
                key: "RUST_JOB_ACK_WAIT_SECONDS",
                message: "must be greater than RUST_JOB_LEASE_SECONDS so a crashed worker lease expires before broker redelivery".into(),
            });
        }
        Ok(Self {
            db,
            nats,
            service_id,
            poll_interval: Duration::from_millis(parse_or("RUST_JOB_POLL_INTERVAL_MS", "50")?),
            lease_duration,
            batch_size: parse_or("RUST_JOB_BATCH_SIZE", "32")?,
            ack_wait,
            max_ack_pending: parse_or("RUST_JOB_MAX_ACK_PENDING", "64")?,
            concurrency,
            worker_queue,
            graceful_shutdown_timeout: Duration::from_secs(parse_or("RUST_GRACEFUL_SHUTDOWN_SECONDS", "20")?),
            log_format,
        })
    }
}

fn parse_log_format() -> Result<LogFormat, ConfigError> {
    match env::var("RUST_LOG_FORMAT")
        .unwrap_or_else(|_| "json".into())
        .trim()
        .to_ascii_lowercase()
        .as_str()
    {
        "json" => Ok(LogFormat::Json),
        "pretty" | "text" => Ok(LogFormat::Pretty),
        other => Err(ConfigError::Invalid {
            key: "RUST_LOG_FORMAT",
            message: format!("unsupported value {other:?}; expected json or pretty"),
        }),
    }
}

fn required(key: &'static str) -> Result<String, ConfigError> {
    let value = env::var(key).unwrap_or_default();
    if value.trim().is_empty() {
        return Err(ConfigError::Missing(key));
    }
    Ok(value)
}

fn parse_or<T>(key: &'static str, default: &'static str) -> Result<T, ConfigError>
where
    T: FromStr,
    T::Err: std::fmt::Display,
{
    env::var(key)
        .unwrap_or_else(|_| default.to_owned())
        .parse::<T>()
        .map_err(|error| ConfigError::Invalid {
            key,
            message: error.to_string(),
        })
}

fn parse_ssl_mode(value: String) -> Result<DatabaseSslMode, ConfigError> {
    match value.trim().to_ascii_lowercase().as_str() {
        "disable" => Ok(DatabaseSslMode::Disable),
        "prefer" => Ok(DatabaseSslMode::Prefer),
        "require" => Ok(DatabaseSslMode::Require),
        other => Err(ConfigError::Invalid {
            key: "RUST_DB_SSL_MODE",
            message: format!("unsupported value {other:?}; expected disable, prefer, or require"),
        }),
    }
}


fn parse_bool_or(key: &'static str, default: bool) -> Result<bool, ConfigError> {
    let value = match env::var(key) {
        Ok(value) => value,
        Err(_) => return Ok(default),
    };
    match value.trim().to_ascii_lowercase().as_str() {
        "1" | "true" | "yes" | "on" => Ok(true),
        "0" | "false" | "no" | "off" => Ok(false),
        _ => Err(ConfigError::Invalid {
            key,
            message: format!("unsupported boolean value {value:?}"),
        }),
    }
}
