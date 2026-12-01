use docgen_auth::{AuthError, Claims, JwtConfig, JwtVerifier};
use jsonwebtoken::{encode, Algorithm, EncodingKey, Header};
use serde_json::json;
use sqlx::postgres::PgPoolOptions;
use uuid::Uuid;
use std::io::Write;
use std::process::{Command, Stdio};

// Generate disposable signing material instead of committing a private key.
// The ignored PostgreSQL QA suite also requires the OpenSSL CLI.
fn ephemeral_keypair() -> (Vec<u8>, String) {
    let generated = Command::new("openssl")
        .args(["genpkey", "-algorithm", "RSA", "-pkeyopt", "rsa_keygen_bits:2048"])
        .stderr(Stdio::null()).output().expect("OpenSSL is required for isolated JWT QA");
    assert!(generated.status.success(), "generate disposable RSA signing key");
    let private = generated.stdout;
    let mut public = Command::new("openssl").args(["pkey", "-pubout"])
        .stdin(Stdio::piped()).stdout(Stdio::piped()).stderr(Stdio::null())
        .spawn().expect("derive disposable public key");
    public.stdin.take().unwrap().write_all(&private).unwrap();
    let output = public.wait_with_output().unwrap();
    assert!(output.status.success(), "derive disposable RSA verification key");
    (private, String::from_utf8(output.stdout).unwrap())
}

#[tokio::test]
#[ignore = "requires an isolated PostgreSQL QA database"]
async fn django_security_policy_is_enforced_by_the_rust_verifier() {
    let url = std::env::var("EMAIL_CODE_TEST_DATABASE_URL").expect("isolated database required");
    let admin = PgPoolOptions::new().max_connections(2).connect(&url).await.unwrap();
    let mut guard = admin.acquire().await.unwrap();
    sqlx::query("SELECT pg_advisory_lock(71402963)").execute(&mut *guard).await.unwrap();
    sqlx::query("DROP SCHEMA IF EXISTS docs_jwt_qa CASCADE").execute(&mut *guard).await.unwrap();
    sqlx::query("CREATE SCHEMA docs_jwt_qa").execute(&mut *guard).await.unwrap();
    let pool = PgPoolOptions::new().max_connections(2).after_connect(|conn, _| Box::pin(async move {
        sqlx::query("SET search_path TO docs_jwt_qa").execute(conn).await?; Ok(())
    })).connect(&url).await.unwrap();
    sqlx::raw_sql("CREATE TABLE accounts_user(id bigint PRIMARY KEY, username text, is_active bool, is_staff bool, is_superuser bool, is_email_verified bool, two_factor_enabled bool, password text); CREATE TABLE accounts_accountauthenticator(user_id bigint, enabled_at timestamptz); CREATE TABLE accounts_accountsession(user_id bigint, session_id uuid, revoked_at timestamptz, ended_at timestamptz, created_at timestamptz, metadata jsonb); INSERT INTO accounts_user VALUES(1,'qa',true,false,false,true,false,'stored-password-hash');").execute(&pool).await.unwrap();
    let sid = Uuid::new_v4();
    sqlx::query("INSERT INTO accounts_accountsession VALUES(1,$1,NULL,NULL,now(),'{}')").bind(sid).execute(&pool).await.unwrap();
    let fingerprint: String = sqlx::query_scalar("SELECT upper(md5(password)) FROM accounts_user WHERE id=1").fetch_one(&pool).await.unwrap();
    let (private, public) = ephemeral_keypair();
    let config = JwtConfig { verifying_key: public, issuer: "qa".into(), audience: Some("qa-api".into()), require_active_session: true };
    let verifier = JwtVerifier::new(&config).unwrap();
    let claims = Claims { exp: usize::MAX / 2, iat: None, jti: None, token_type: Some("access".into()), user_id: json!(1), sid: Some(sid.to_string()), hash_password: Some(fingerprint) };
    let mut payload = serde_json::to_value(claims).unwrap();
    payload["iss"] = json!("qa"); payload["aud"] = json!("qa-api");
    let token = encode(&Header::new(Algorithm::RS256), &payload, &EncodingKey::from_rsa_pem(&private).unwrap()).unwrap();
    let authorization = format!("Bearer {token}");
    assert!(verifier.authenticate(&pool, Some(&authorization)).await.is_ok());
    sqlx::query("UPDATE accounts_user SET is_email_verified=false").execute(&pool).await.unwrap();
    assert!(matches!(verifier.authenticate(&pool, Some(&authorization)).await, Err(AuthError::UnverifiedUser)));
    sqlx::query("UPDATE accounts_user SET is_email_verified=true, password='changed-password'").execute(&pool).await.unwrap();
    assert!(matches!(verifier.authenticate(&pool, Some(&authorization)).await, Err(AuthError::CredentialsChanged)));
    sqlx::query("UPDATE accounts_user SET password='stored-password-hash',two_factor_enabled=true").execute(&pool).await.unwrap();
    assert!(matches!(verifier.authenticate(&pool, Some(&authorization)).await, Err(AuthError::InactiveSession)));
    sqlx::query("UPDATE accounts_accountsession SET metadata='{\"mfa_verified\":true}'").execute(&pool).await.unwrap();
    assert!(verifier.authenticate(&pool, Some(&authorization)).await.is_ok());
    // An independent factor remains authoritative even if the legacy UI flag
    // has drifted. Both Django and Rust resolve its enrolled account record.
    sqlx::query("UPDATE accounts_user SET two_factor_enabled=false").execute(&pool).await.unwrap();
    sqlx::query("INSERT INTO accounts_accountauthenticator VALUES(1,now())").execute(&pool).await.unwrap();
    sqlx::query("UPDATE accounts_accountsession SET metadata='{}'").execute(&pool).await.unwrap();
    assert!(matches!(verifier.authenticate(&pool, Some(&authorization)).await, Err(AuthError::InactiveSession)));
    sqlx::query("UPDATE accounts_accountsession SET metadata='{\"mfa_verified\":true}'").execute(&pool).await.unwrap();
    assert!(verifier.authenticate(&pool, Some(&authorization)).await.is_ok());
    sqlx::query("UPDATE accounts_accountsession SET created_at=now()-interval '8 days'").execute(&pool).await.unwrap();
    assert!(matches!(verifier.authenticate(&pool, Some(&authorization)).await, Err(AuthError::InactiveSession)));
    sqlx::query("UPDATE accounts_accountsession SET created_at=now(),revoked_at=now()").execute(&pool).await.unwrap();
    assert!(matches!(verifier.authenticate(&pool, Some(&authorization)).await, Err(AuthError::InactiveSession)));
    pool.close().await;
    sqlx::query("DROP SCHEMA docs_jwt_qa CASCADE").execute(&mut *guard).await.unwrap();
    sqlx::query("SELECT pg_advisory_unlock(71402963)").execute(&mut *guard).await.unwrap();
}
