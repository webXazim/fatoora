use sqlx::postgres::{PgConnectOptions, PgPoolOptions};
use std::path::PathBuf;

#[tokio::main]
async fn main() {
    if let Err(_) = run().await {
        eprintln!("ZATCA restore qualification failed; review the sanitized audit JSON and deployment configuration. No job was dispatched.");
        std::process::exit(1);
    }
}
async fn run() -> Result<(), Box<dyn std::error::Error>> {
    let args: Vec<String> = std::env::args().collect();
    if args.len() != 3 || args[1] != "--database" {
        return Err(
            "Usage: docgen-zatca-restore-audit --database <isolated restored database>".into(),
        );
    }
    let database = &args[2];
    if !database.starts_with("docgen_restore_rehearsal_") && !database.starts_with("test_") {
        return Err("isolated restored database required".into());
    }
    let options = PgConnectOptions::new()
        .host(&std::env::var("DB_HOST")?)
        .port(
            std::env::var("DB_PORT")
                .unwrap_or_else(|_| "5432".into())
                .parse()?,
        )
        .username(&std::env::var("DB_USER")?)
        .password(&std::env::var("DB_PASSWORD").unwrap_or_default())
        .database(database)
        .options([("default_transaction_read_only", "on")]);
    let pool = PgPoolOptions::new()
        .max_connections(1)
        .connect_with(options)
        .await?;
    let root = PathBuf::from(std::env::var("RUNTIME_MEDIA_ROOT")?);
    let result = docgen_zatca_evidence::restore::audit(&pool, &root).await?;
    println!("{}", serde_json::to_string_pretty(&result)?);
    pool.close().await;
    if result["passed"] != true {
        return Err("restore evidence failed".into());
    }
    Ok(())
}
