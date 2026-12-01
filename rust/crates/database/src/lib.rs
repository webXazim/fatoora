use std::time::Duration;

use docgen_runtime_config::{DatabaseConfig, DatabaseSslMode};
use sqlx::{
    postgres::{PgConnectOptions, PgPoolOptions, PgSslMode},
    PgPool,
};
use thiserror::Error;

#[derive(Debug, Error)]
pub enum DatabaseError {
    #[error("database connection failed: {0}")]
    Connect(#[source] sqlx::Error),
    #[error("database readiness query failed: {0}")]
    Ready(#[source] sqlx::Error),
}

pub async fn connect(config: &DatabaseConfig) -> Result<PgPool, DatabaseError> {
    connect_named(config, "docgen-rust-api").await
}

pub async fn connect_named(config: &DatabaseConfig, application_name: &str) -> Result<PgPool, DatabaseError> {
    let ssl_mode = match config.ssl_mode {
        DatabaseSslMode::Disable => PgSslMode::Disable,
        DatabaseSslMode::Prefer => PgSslMode::Prefer,
        DatabaseSslMode::Require => PgSslMode::Require,
    };

    let options = PgConnectOptions::new()
        .host(&config.host)
        .port(config.port)
        .username(&config.user)
        .password(&config.password)
        .database(&config.name)
        .ssl_mode(ssl_mode)
        .application_name(application_name);

    PgPoolOptions::new()
        .min_connections(config.min_connections)
        .max_connections(config.max_connections)
        .acquire_timeout(config.acquire_timeout)
        .idle_timeout(Some(config.idle_timeout))
        .max_lifetime(Some(Duration::from_secs(30 * 60)))
        .connect_with(options)
        .await
        .map_err(DatabaseError::Connect)
}

pub async fn ready(pool: &PgPool) -> Result<(), DatabaseError> {
    sqlx::query_scalar::<_, i32>("SELECT 1")
        .fetch_one(pool)
        .await
        .map(|_| ())
        .map_err(DatabaseError::Ready)
}
