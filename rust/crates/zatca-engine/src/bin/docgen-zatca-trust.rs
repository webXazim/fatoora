use docgen_zatca_engine::{EngineConfig, trust};
#[tokio::main]
async fn main() {
    let args:Vec<String>=std::env::args().collect();
    if args.len()!=4 || args[1]!="refresh" || args[2]!="--environment" {eprintln!("Usage: docgen-zatca-trust refresh --environment sandbox|simulation|production");std::process::exit(2);}
    let result=async {let config=EngineConfig::from_env()?;trust::refresh(&args[3],&config.artifact_root).await}.await;
    if let Err(error)=result{eprintln!("{error}");std::process::exit(1);}println!("Fresh authenticated revocation lists installed.");
}
