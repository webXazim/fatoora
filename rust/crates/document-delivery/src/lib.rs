use std::{str::FromStr, time::Duration};

use base64::{engine::general_purpose::URL_SAFE_NO_PAD, Engine as _};
use chrono::{DateTime, Duration as ChronoDuration, Utc};
use hmac::{Hmac, Mac};
use lettre::{
    message::{header::ContentType, Mailbox, MultiPart, SinglePart},
    transport::smtp::authentication::Credentials,
    AsyncSmtpTransport, AsyncTransport, Message, Tokio1Executor,
};
use serde::{Deserialize, Serialize};
use serde_json::{json, Value};
use sha2::Sha256;
use sqlx::{FromRow, PgPool};
use thiserror::Error;
use tracing::warn;
use uuid::Uuid;

pub const DELIVERY_JOB_TYPE: &str = "document.delivery.email.v1";
pub const DELIVERY_CONTRACT_VERSION: u16 = 1;
const PHASE2_DELIVERY_AUDIT_PREFIX: &str = "zatca.phase2.customer_delivery";
const GENERAL_DELIVERY_AUDIT_PREFIX: &str = "documents.customer_delivery";

type HmacSha256 = Hmac<Sha256>;

#[derive(Debug, Clone)]
pub struct DeliveryRuntimeConfig {
    pub public_base_url: String,
    signing_key: Vec<u8>,
    pub link_max_age: Duration,
}

impl DeliveryRuntimeConfig {
    pub fn from_env() -> Result<Self, DeliveryError> {
        let public_base_url = std::env::var("DOCGEN_PUBLIC_BASE_URL")
            .unwrap_or_default()
            .trim()
            .trim_end_matches('/')
            .to_owned();
        if !(public_base_url.starts_with("https://") || public_base_url.starts_with("http://localhost") || public_base_url.starts_with("http://127.0.0.1")) {
            return Err(DeliveryError::Configuration("DOCGEN_PUBLIC_BASE_URL must be HTTPS in production".into()));
        }
        let signing_raw = std::env::var("RUST_DELIVERY_SIGNING_KEY")
            .map_err(|_| DeliveryError::Configuration("RUST_DELIVERY_SIGNING_KEY is required".into()))?;
        let signing_key = URL_SAFE_NO_PAD
            .decode(signing_raw.trim())
            .map_err(|_| DeliveryError::Configuration("RUST_DELIVERY_SIGNING_KEY must be URL-safe base64".into()))?;
        if signing_key.len() < 32 {
            return Err(DeliveryError::Configuration("RUST_DELIVERY_SIGNING_KEY must decode to at least 32 bytes".into()));
        }
        let max_age: i64 = std::env::var("RUST_DELIVERY_LINK_MAX_AGE_SECONDS")
            .unwrap_or_else(|_| "604800".into())
            .parse()
            .map_err(|_| DeliveryError::Configuration("RUST_DELIVERY_LINK_MAX_AGE_SECONDS must be an integer".into()))?;
        if !(300..=2_592_000).contains(&max_age) {
            return Err(DeliveryError::Configuration("RUST_DELIVERY_LINK_MAX_AGE_SECONDS must be between 300 and 2592000".into()));
        }
        Ok(Self { public_base_url, signing_key, link_max_age: Duration::from_secs(max_age as u64) })
    }

    pub fn links(
        &self, document_id: Uuid, business_id: Uuid, delivery_id: Uuid, include_xml: bool,
        pdf_artifact_id: Uuid, pdf_sha256: String, xml_sha256: Option<String>,
    ) -> Result<DeliveryLinks, DeliveryError> {
        let base = DeliveryToken {
            version: 2, document_id, business_id, delivery_id, artifact: "page".into(),
            pdf_artifact_id: Some(pdf_artifact_id), pdf_sha256: Some(pdf_sha256),
            xml_sha256,
            expires_at: Utc::now() + ChronoDuration::seconds(self.link_max_age.as_secs() as i64),
        };
        let page = self.sign_claims(base.clone())?;
        let pdf = self.sign_claims(DeliveryToken { artifact: "pdf".into(), ..base.clone() })?;
        let xml = if include_xml { Some(self.sign_claims(DeliveryToken { artifact: "xml".into(), ..base })?) } else { None };
        Ok(DeliveryLinks {
            pdf_url: format!("{}/api/v1/documents/{}/customer-delivery/pdf/?token={}", self.public_base_url, document_id, pdf),
            xml_url: xml.map(|token| format!("{}/api/v1/documents/{}/customer-delivery/xml/?token={}", self.public_base_url, document_id, token)),
            page_url: Some(format!("{}/api/v1/documents/{}/customer-delivery/?token={}", self.public_base_url, document_id, page)),
            expires_in_seconds: self.link_max_age.as_secs(),
            expires_in_label: human_duration(self.link_max_age.as_secs()),
        })
    }

    pub fn verify(&self, token: &str, expected_document: Uuid, expected_artifact: &str) -> Result<DeliveryToken, DeliveryError> {
        let (payload, signature) = token.split_once('.').ok_or(DeliveryError::InvalidToken)?;
        let signature = URL_SAFE_NO_PAD.decode(signature).map_err(|_| DeliveryError::InvalidToken)?;
        let mut mac = HmacSha256::new_from_slice(&self.signing_key).map_err(|_| DeliveryError::InvalidToken)?;
        mac.update(payload.as_bytes());
        mac.verify_slice(&signature).map_err(|_| DeliveryError::InvalidToken)?;
        let raw = URL_SAFE_NO_PAD.decode(payload).map_err(|_| DeliveryError::InvalidToken)?;
        let claims: DeliveryToken = serde_json::from_slice(&raw).map_err(|_| DeliveryError::InvalidToken)?;
        if claims.version != 2 || claims.document_id != expected_document || claims.artifact != expected_artifact {
            return Err(DeliveryError::InvalidToken);
        }
        if claims.expires_at <= Utc::now() {
            return Err(DeliveryError::ExpiredToken);
        }
        Ok(claims)
    }

    pub fn sibling_token(&self, claims: &DeliveryToken, artifact: &str) -> Result<String, DeliveryError> {
        if claims.expires_at <= Utc::now() { return Err(DeliveryError::ExpiredToken); }
        self.sign_claims(DeliveryToken { artifact: artifact.into(), ..claims.clone() })
    }

    fn sign_claims(&self, claims: DeliveryToken) -> Result<String, DeliveryError> {
        let payload = URL_SAFE_NO_PAD.encode(serde_json::to_vec(&claims)?);
        let mut mac = HmacSha256::new_from_slice(&self.signing_key)
            .map_err(|_| DeliveryError::Configuration("unable to initialize delivery signer".into()))?;
        mac.update(payload.as_bytes());
        let sig = URL_SAFE_NO_PAD.encode(mac.finalize().into_bytes());
        Ok(format!("{payload}.{sig}"))
    }
}

#[derive(Debug, Clone)]
pub struct SmtpConfig {
    host: String,
    port: u16,
    username: String,
    password: String,
    default_from: String,
    timeout: Duration,
}

impl SmtpConfig {
    pub fn from_env() -> Result<Self, DeliveryError> {
        let host = required_env("EMAIL_HOST")?;
        let port: u16 = std::env::var("EMAIL_PORT").unwrap_or_else(|_| "587".into()).parse()
            .map_err(|_| DeliveryError::Configuration("EMAIL_PORT must be valid".into()))?;
        let username = required_env("EMAIL_HOST_USER")?;
        let password = required_env("EMAIL_HOST_PASSWORD")?;
        let default_from = std::env::var("DEFAULT_FROM_EMAIL").unwrap_or_else(|_| username.clone());
        let timeout = std::env::var("EMAIL_TIMEOUT").unwrap_or_else(|_| "15".into()).parse::<u64>()
            .map_err(|_| DeliveryError::Configuration("EMAIL_TIMEOUT must be an integer".into()))?;
        let use_tls = env_bool("EMAIL_USE_TLS", true);
        let use_ssl = env_bool("EMAIL_USE_SSL", false);
        if !use_tls || use_ssl {
            return Err(DeliveryError::Configuration("Rust delivery worker currently requires EMAIL_USE_TLS=true and EMAIL_USE_SSL=false".into()));
        }
        Ok(Self { host, port, username, password, default_from, timeout: Duration::from_secs(timeout) })
    }
}

#[derive(Clone)]
pub struct DeliveryEngine {
    transport: DeliveryTransport,
    from: Mailbox,
}

#[derive(Clone)]
enum DeliveryTransport {
    Smtp(AsyncSmtpTransport<Tokio1Executor>),
    Mailer {
        client: reqwest::Client,
        endpoint: String,
        api_key: String,
    },
}

impl DeliveryEngine {
    pub fn new(config: SmtpConfig) -> Result<Self, DeliveryError> {
        let creds = Credentials::new(config.username, config.password);
        let mailer = AsyncSmtpTransport::<Tokio1Executor>::starttls_relay(&config.host)
            .map_err(|error| DeliveryError::Configuration(format!("invalid SMTP relay: {error}")))?
            .port(config.port)
            .credentials(creds)
            .timeout(Some(config.timeout))
            .build();
        let from = Mailbox::from_str(&config.default_from)
            .map_err(|error| DeliveryError::Configuration(format!("DEFAULT_FROM_EMAIL is invalid: {error}")))?;
        Ok(Self { transport: DeliveryTransport::Smtp(mailer), from })
    }

    pub fn from_env() -> Result<Self, DeliveryError> {
        let endpoint = std::env::var("CS_MAILER_API_URL").unwrap_or_default();
        if endpoint.trim().is_empty() {
            return Self::new(SmtpConfig::from_env()?);
        }
        let url = reqwest::Url::parse(endpoint.trim()).map_err(|_| {
            DeliveryError::Configuration("CS_MAILER_API_URL is invalid".into())
        })?;
        if url.scheme() != "https" || url.path() != "/api/v1/emails" || url.host_str().is_none() {
            return Err(DeliveryError::Configuration(
                "CS_MAILER_API_URL must be an HTTPS /api/v1/emails endpoint".into(),
            ));
        }
        let api_key = required_env("CS_MAILER_API_KEY")?;
        if !api_key.starts_with("cs_live_") {
            return Err(DeliveryError::Configuration(
                "CS_MAILER_API_KEY must be a production sending key".into(),
            ));
        }
        let from: Mailbox = required_env("DEFAULT_FROM_EMAIL")?.parse().map_err(|error| {
            DeliveryError::Configuration(format!("DEFAULT_FROM_EMAIL is invalid: {error}"))
        })?;
        if !from.email.domain().eq_ignore_ascii_case("crescentsphere.com") {
            return Err(DeliveryError::Configuration(
                "DEFAULT_FROM_EMAIL must use crescentsphere.com".into(),
            ));
        }
        let client = reqwest::Client::builder()
            .timeout(Duration::from_secs(20))
            .build()
            .map_err(|error| DeliveryError::Configuration(error.to_string()))?;
        Ok(Self {
            transport: DeliveryTransport::Mailer { client, endpoint: endpoint.trim().into(), api_key },
            from,
        })
    }

    pub async fn ready(&self) -> Result<(), DeliveryError> {
        // Health probes validate that the delivery engine was configured and built.
        // Do not open a new SMTP session every Docker healthcheck; actual sends are
        // durable jobs with retry/error persistence.
        Ok(())
    }

    pub async fn execute(&self, pool: &PgPool, payload_json: &str) -> Result<Value, DeliveryError> {
        let payload: DeliveryJobPayload = serde_json::from_str(payload_json)?;
        if payload.document_mode.starts_with("zatca_phase2_") {
            let document=load_delivery_document(pool,payload.business_id,payload.document_id).await?;
            validate_delivery_lifecycle(&document)?;
            validate_xml_inclusion(&document,payload.include_xml && payload.links.xml_url.is_some())?;
            let (_,proof)=docgen_zatca_evidence::load(pool,payload.business_id,payload.document_id).await.map_err(|e|DeliveryError::Lifecycle(e.to_string()))?;
            docgen_zatca_evidence::verify_artifact(&document.current_artifact_metadata,&proof).map_err(|e|DeliveryError::Lifecycle(e.to_string()))?;
        }
        let recipient: Mailbox = if payload.recipient_name.trim().is_empty() {
            payload.recipient_email.parse().map_err(|_| DeliveryError::Invalid("recipient email is invalid".into()))?
        } else {
            Mailbox::new(Some(payload.recipient_name.clone()), payload.recipient_email.parse().map_err(|_| DeliveryError::Invalid("recipient email is invalid".into()))?)
        };
        let delivery_result = match &self.transport {
            DeliveryTransport::Smtp(mailer) => {
                let message = Message::builder()
                    .from(self.from.clone())
                    .to(recipient)
                    .subject(payload.subject.clone())
                    .multipart(
                        MultiPart::alternative()
                            .singlepart(SinglePart::builder().header(ContentType::TEXT_PLAIN).body(payload.text_body.clone()))
                            .singlepart(SinglePart::builder().header(ContentType::TEXT_HTML).body(payload.html_body.clone())),
                    )
                    .map_err(|error| DeliveryError::Invalid(format!("email build failed: {error}")))?;
                mailer.send(message).await.map(|_| ()).map_err(|error| DeliveryError::Smtp(error.to_string()))
            }
            DeliveryTransport::Mailer { client, endpoint, api_key } => {
                let response = client.post(endpoint)
                    .bearer_auth(api_key)
                    .header("Idempotency-Key", format!("notes-document-{}", payload.delivery_id))
                    .json(&json!({
                        "from": self.from.to_string(),
                        "to": [payload.recipient_email],
                        "subject": payload.subject,
                        "text": payload.text_body,
                        "html": payload.html_body,
                        "environment": "production",
                    }))
                    .send().await;
                match response {
                    Ok(response) if response.status().is_success() => {
                        match response.json::<Value>().await {
                            Ok(receipt) if receipt["data"]["status"] == "queued"
                                && receipt["data"]["id"].as_str().is_some() => Ok(()),
                            _ => Err(DeliveryError::MailerRetryable("Mailer API returned an invalid receipt".into())),
                        }
                    }
                    Ok(response) if response.status().as_u16() == 429 || response.status().is_server_error() => {
                        Err(DeliveryError::MailerRetryable(format!("Mailer API returned HTTP {}", response.status())))
                    }
                    Ok(response) => Err(DeliveryError::MailerPermanent(format!("Mailer API returned HTTP {}", response.status()))),
                    Err(_) => Err(DeliveryError::MailerRetryable("Mailer API request failed".into())),
                }
            }
        };
        match delivery_result {
            Ok(_) => {
                insert_delivery_audit(pool, Some(payload.actor_id), "sent", payload.document_id, &payload, json!({"email_sent":true})).await?;
                Ok(json!({"delivery_id":payload.delivery_id,"status":"sent","email_sent":true}))
            }
            Err(error) => {
                let _ = insert_delivery_audit(pool, Some(payload.actor_id), "failed", payload.document_id, &payload, json!({"email_sent":false,"error":error.to_string()})).await;
                Err(error)
            }
        }
    }
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct DeliveryRequest {
    #[serde(default)]
    pub recipient_email: String,
    #[serde(default)]
    pub recipient_name: String,
    #[serde(default)]
    pub message: String,
    #[serde(default = "default_true")]
    pub include_xml: bool,
    #[serde(default)]
    pub dry_run: bool,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct DeliveryLinks {
    pub pdf_url: String,
    pub xml_url: Option<String>,
    pub page_url: Option<String>,
    pub expires_in_seconds: u64,
    pub expires_in_label: String,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct DeliveryToken {
    pub version: u16,
    pub document_id: Uuid,
    pub business_id: Uuid,
    pub delivery_id: Uuid,
    pub artifact: String,
    pub pdf_artifact_id: Option<Uuid>,
    pub pdf_sha256: Option<String>,
    pub xml_sha256: Option<String>,
    pub expires_at: DateTime<Utc>,
}

#[derive(Debug, Clone, Serialize)]
pub struct DeliveryReceipt {
    pub delivery_id: Uuid,
    pub status: String,
    pub status_label: String,
    pub recipient: Value,
    pub links: DeliveryLinks,
    pub email_sent: bool,
    pub message: String,
    pub sent_at: Option<DateTime<Utc>>,
    pub preview: Value,
    pub engine_job_id: Option<Uuid>,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
struct DeliveryJobPayload {
    schema_version: u16,
    #[serde(default)]
    document_mode: String,
    delivery_id: Uuid,
    document_id: Uuid,
    business_id: Uuid,
    actor_id: i64,
    recipient_email: String,
    recipient_name: String,
    include_xml: bool,
    subject: String,
    text_body: String,
    html_body: String,
    links: DeliveryLinks,
}

#[derive(Debug, FromRow)]
struct DeliveryDocument {
    document_id: Uuid,
    document_number: String,
    title: String,
    definition_name: String,
    document_status: String,
    document_mode: String,
    business_name: String,
    input_payload: Value,
    buyer_name: Option<String>,
    buyer_email: Option<String>,
    invoice_profile: Option<String>,
    compliance_status: Option<String>,
    official_xml_hash: Option<String>,
    current_artifact_id: Option<Uuid>,
    current_artifact_kind: Option<String>,
    current_artifact_checksum: Option<String>,
    current_artifact_metadata: Value,
    verification_code: String,
    recipient_attachment_count: i64,
}

#[derive(Debug, Error)]
pub enum DeliveryError {
    #[error("delivery configuration error: {0}")]
    Configuration(String),
    #[error("invalid delivery request: {0}")]
    Invalid(String),
    #[error("document was not found")]
    NotFound,
    #[error("delivery is blocked by document lifecycle: {0}")]
    Lifecycle(String),
    #[error("delivery token is invalid")]
    InvalidToken,
    #[error("delivery token has expired")]
    ExpiredToken,
    #[error("SMTP delivery failed: {0}")]
    Smtp(String),
    #[error("Mailer API delivery failed: {0}")]
    MailerRetryable(String),
    #[error("Mailer API rejected delivery: {0}")]
    MailerPermanent(String),
    #[error("database error: {0}")]
    Database(#[from] sqlx::Error),
    #[error("JSON error: {0}")]
    Json(#[from] serde_json::Error),
}

impl DeliveryError {
    pub fn code(&self) -> &'static str {
        match self {
            Self::Configuration(_) => "delivery_configuration_invalid",
            Self::Invalid(_) => "delivery_invalid",
            Self::NotFound => "document_not_found",
            Self::Lifecycle(_) => "delivery_lifecycle_blocked",
            Self::InvalidToken => "delivery_token_invalid",
            Self::ExpiredToken => "delivery_token_expired",
            Self::Smtp(_) => "delivery_smtp_failed",
            Self::MailerRetryable(_) | Self::MailerPermanent(_) => "delivery_mailer_failed",
            Self::Database(_) => "delivery_database_error",
            Self::Json(_) => "delivery_payload_invalid",
        }
    }
    pub fn retryable(&self) -> bool { matches!(self, Self::Smtp(_) | Self::MailerRetryable(_) | Self::Database(_)) }
}

pub async fn enqueue_customer_delivery(
    pool: &PgPool,
    runtime: &DeliveryRuntimeConfig,
    business_id: Uuid,
    actor_id: i64,
    document_id: Uuid,
    request: DeliveryRequest,
    idempotency_key: &str,
    subject_prefix: &str,
) -> Result<DeliveryReceipt, DeliveryError> {
    let mut document = load_delivery_document(pool, business_id, document_id).await?;
    if document.document_mode.starts_with("zatca_phase2_") {
        let (_,proof)=docgen_zatca_evidence::load(pool,business_id,document_id).await.map_err(|e|DeliveryError::Lifecycle(e.to_string()))?;
        docgen_zatca_evidence::verify_artifact(&document.current_artifact_metadata,&proof).map_err(|e|DeliveryError::Lifecycle(e.to_string()))?;
        document.official_xml_hash=Some(proof.official_xml_sha256);
    }
    validate_delivery_lifecycle(&document)?;
    let email = normalize_email(if request.recipient_email.trim().is_empty() {
        document.buyer_email.as_deref().or_else(|| payload_text(&document.input_payload, &["customer_email","buyer_email","email"])).unwrap_or("")
    } else { &request.recipient_email });
    if email.is_empty() { return Err(DeliveryError::Invalid("customer email is required before sending".into())); }
    let name = if request.recipient_name.trim().is_empty() {
        document.buyer_name.clone().filter(|v|!v.trim().is_empty()).or_else(||payload_text(&document.input_payload,&["customer_name","buyer_name","client_name","name"]).map(str::to_owned)).unwrap_or_default()
    } else { request.recipient_name.trim().to_owned() };
    let include_xml = request.include_xml && xml_delivery_allowed(&document);
    validate_xml_inclusion(&document,include_xml)?;
    let idempotency_key = idempotency_key.trim();
    if idempotency_key.len() < 8 || idempotency_key.len() > 200 { return Err(DeliveryError::Invalid("Idempotency-Key must be between 8 and 200 characters".into())); }
    let scoped_idempotency = format!("delivery:{business_id}:{document_id}:{idempotency_key}");
    let request_hash = sha256_hex(&serde_json::to_vec(&json!({"recipient_email":email.clone(),"recipient_name":name.clone(),"message":request.message.trim(),"include_xml":include_xml,"dry_run":request.dry_run}))?);
    let delivery_id = Uuid::new_v4();
    let pdf_artifact_id = document.current_artifact_id.ok_or_else(|| DeliveryError::Lifecycle("customer PDF artifact is missing".into()))?;
    let pdf_sha256 = document.current_artifact_checksum.clone().filter(|value| !value.trim().is_empty())
        .ok_or_else(|| DeliveryError::Lifecycle("customer PDF checksum is missing".into()))?;
    let xml_sha256 = if include_xml { document.official_xml_hash.clone().filter(|value| !value.trim().is_empty()) } else { None };
    let links = runtime.links(document_id, business_id, delivery_id, include_xml, pdf_artifact_id, pdf_sha256, xml_sha256)?;
    let label = format!("{} {}", document.definition_name, document.document_number).trim().to_owned();
    let seller = if document.business_name.trim().is_empty() { "the seller".into() } else { document.business_name.clone() };
    let subject = format!("{label} from {seller}");
    let greeting = if name.trim().is_empty() { "Hello,".into() } else { format!("Hello {},", name.trim()) };
    let note = if request.message.trim().is_empty() { String::new() } else { format!("\n\nMessage from {seller}:\n{}", request.message.trim()) };
    let xml_line = links.xml_url.as_ref().map(|url|format!("\nOfficial XML: {url}")).unwrap_or_default();
    let verification_url = if document.recipient_attachment_count > 0 && !document.verification_code.trim().is_empty() {
        Some(format!("{}/verify/{}", runtime.public_base_url.trim_end_matches('/'), document.verification_code))
    } else { None };
    let attachment_line = verification_url.as_ref().map(|url| format!("\nSupporting attachments: {url}")).unwrap_or_default();
    let text_body = format!("{greeting}\n\n{seller} has sent you {label}.\n\nOpen secure download page: {}\nDownload PDF directly: {}{}{}{}\n\nThese secure links expire in {}.\n", links.page_url.as_deref().unwrap_or(&links.pdf_url), links.pdf_url, xml_line, attachment_line, note, links.expires_in_label);
    let html_body = build_html_email(&greeting, &seller, &label, &links, request.message.trim(), verification_url.as_deref(), document.recipient_attachment_count);
    let preview = json!({"subject":subject.clone(),"text_body":text_body.clone(),"html_body":html_body.clone(),"customer_page_url":links.page_url.clone(),"document_label":label.clone(),"seller_name":seller.clone(),"expires_in_label":links.expires_in_label.clone()});
    let base = DeliveryJobPayload { schema_version:1, document_mode:document.document_mode.clone(), delivery_id, document_id, business_id, actor_id, recipient_email:email.clone(), recipient_name:name.clone(), include_xml, subject:subject.clone(), text_body:text_body.clone(), html_body:html_body.clone(), links:links.clone() };
    if request.dry_run {
        insert_delivery_audit(pool, Some(actor_id), "requested", document_id, &base, json!({"dry_run":true})).await?;
        insert_delivery_audit(pool, Some(actor_id), "preview_created", document_id, &base, json!({"status":"drafted"})).await?;
        return Ok(DeliveryReceipt { delivery_id, status:"drafted".into(), status_label:"Delivery preview created".into(), recipient:json!({"email":email,"name":name}), links, email_sent:false, message:"Delivery preview created. No email was sent.".into(), sent_at:Some(Utc::now()), preview, engine_job_id:None });
    }
    let subject_prefix = subject_prefix.trim().trim_end_matches('.');
    if subject_prefix.is_empty() || subject_prefix.contains('*') || subject_prefix.contains('>') { return Err(DeliveryError::Configuration("invalid NATS subject prefix".into())); }
    let job_id=Uuid::new_v4(); let event_id=Uuid::new_v4(); let subject_name=format!("{subject_prefix}.document.delivery.email.v1");
    let envelope=json!({"schema_version":1,"event_id":event_id,"job_id":job_id,"job_type":DELIVERY_JOB_TYPE});
    let mut tx=pool.begin().await?;
    sqlx::query("SELECT pg_advisory_xact_lock(hashtextextended($1,0))").bind(&scoped_idempotency).execute(&mut *tx).await?;
    if let Some((existing_job_id,state,payload,metadata,finished_at)) = sqlx::query_as::<_,(Uuid,String,Value,Value,Option<DateTime<Utc>>)>("SELECT id,state,payload,metadata,finished_at FROM engine_enginejob WHERE job_type=$1 AND idempotency_key=$2 LIMIT 1 FOR UPDATE")
        .bind(DELIVERY_JOB_TYPE).bind(&scoped_idempotency).fetch_optional(&mut *tx).await? {
        let stored_hash=metadata.get("request_hash").and_then(Value::as_str).unwrap_or("");
        if stored_hash!=request_hash { return Err(DeliveryError::Invalid("Idempotency-Key was already used for a different delivery request".into())); }
        let stored:DeliveryJobPayload=serde_json::from_value(payload)?;
        tx.commit().await?;
        let status_label=match state.as_str(){"succeeded"=>"Secure email delivered","failed"=>"Delivery failed","running"=>"Sending secure email",_=>"Queued for secure email delivery"};
        return Ok(DeliveryReceipt{delivery_id:stored.delivery_id,status:state.clone(),status_label:status_label.into(),recipient:json!({"email":stored.recipient_email,"name":stored.recipient_name}),links:stored.links,email_sent:state=="succeeded",message:if state=="succeeded"{"Customer delivery completed.".into()}else{"Customer delivery already exists for this idempotency key.".into()},sent_at:finished_at,preview:json!({"subject":stored.subject}),engine_job_id:Some(existing_job_id)});
    }
    sqlx::query(r#"INSERT INTO engine_enginejob(id,created_at,updated_at,job_type,subject,schema_version,idempotency_key,priority,business_id,actor_id,aggregate_type,aggregate_id,payload,result,state,available_at,attempt_count,max_attempts,lease_owner,lease_expires_at,heartbeat_at,dispatch_count,last_dispatched_at,started_at,finished_at,last_error_code,last_error_message,metadata)
        VALUES($1,NOW(),NOW(),$2,$3,1,$4,50,$5,$6,'document',$7,$8,'{}'::jsonb,'pending',NOW(),0,5,'',NULL,NULL,0,NULL,NULL,NULL,'','',$9)"#)
        .bind(job_id).bind(DELIVERY_JOB_TYPE).bind(&subject_name).bind(&scoped_idempotency).bind(business_id).bind(actor_id).bind(document_id.to_string()).bind(serde_json::to_value(&base)?).bind(json!({"runtime_owner":"rust","delivery_id":delivery_id,"request_hash":request_hash})).execute(&mut *tx).await?;
    sqlx::query(r#"INSERT INTO engine_outboxevent(id,created_at,updated_at,job_id,event_type,subject,schema_version,aggregate_type,aggregate_id,payload,headers,priority,state,available_at,publish_attempts,max_publish_attempts,locked_by,locked_until,published_at,last_error)
        VALUES($1,NOW(),NOW(),$2,'engine.job.requested.v1',$3,1,'document',$4,$5,'{}'::jsonb,50,'pending',NOW(),0,50,'',NULL,NULL,'')"#)
        .bind(event_id).bind(job_id).bind(&subject_name).bind(document_id.to_string()).bind(envelope).execute(&mut *tx).await?;
    tx.commit().await?;
    if let Err(error) = insert_delivery_audit(pool, Some(actor_id), "requested", document_id, &base, json!({"dry_run":false,"engine_job_id":job_id})).await {
        warn!(%error, %job_id, %document_id, "delivery job committed but request audit could not be written");
    }
    Ok(DeliveryReceipt { delivery_id, status:"queued".into(), status_label:"Queued for secure email delivery".into(), recipient:json!({"email":email,"name":name}), links, email_sent:false, message:"Customer delivery queued on the Rust runtime.".into(), sent_at:None, preview:json!({"subject":subject,"customer_page_url":base.links.page_url}), engine_job_id:Some(job_id) })
}

pub async fn delivery_history(pool:&PgPool,business_id:Uuid,document_id:Uuid,limit:i64)->Result<Value,DeliveryError>{
    let exists=sqlx::query_scalar::<_,bool>("SELECT EXISTS(SELECT 1 FROM documents_document WHERE id=$1 AND business_id=$2)").bind(document_id).bind(business_id).fetch_one(pool).await?;
    if !exists{return Err(DeliveryError::NotFound)}
    #[derive(FromRow)] struct Row{id:Uuid,action:String,payload:Value,actor_id:Option<i64>,created_at:DateTime<Utc>}
    let rows=sqlx::query_as::<_,Row>(r#"SELECT id,action,payload,actor_id,created_at FROM audits_auditevent WHERE payload->>'document_id'=$1 AND (action LIKE 'zatca.phase2.customer_delivery.%' OR action LIKE 'documents.customer_delivery.%') ORDER BY created_at DESC LIMIT $2"#)
        .bind(document_id.to_string()).bind(limit.clamp(1,200)).fetch_all(pool).await?;
    let events=rows.into_iter().map(|row|{let status=row.action.rsplit('.').next().unwrap_or("");json!({"id":row.id,"action":row.action,"status":status,"actor":row.actor_id.map(|v|v.to_string()).unwrap_or_else(||"System".into()),"delivery_id":row.payload.get("delivery_id").cloned().unwrap_or(Value::String(String::new())),"recipient_email":row.payload.get("recipient_email").cloned().unwrap_or(Value::String(String::new())),"recipient_name":row.payload.get("recipient_name").cloned().unwrap_or(Value::String(String::new())),"xml_link_included":row.payload.get("xml_link_included").and_then(Value::as_bool).unwrap_or(false),"created_at":row.created_at,"resend_allowed":status=="sent","status_label":delivery_status_label(status),"payload":row.payload})}).collect::<Vec<_>>();
    Ok(json!({"document_id":document_id,"events":events,"runtime_owner":"rust"}))
}

pub async fn record_public_event(pool:&PgPool,claims:&DeliveryToken,status:&str)->Result<(),DeliveryError>{
    let document_mode = sqlx::query_scalar::<_, String>("SELECT document_mode FROM documents_document WHERE id=$1 AND business_id=$2")
        .bind(claims.document_id).bind(claims.business_id).fetch_optional(pool).await?.ok_or(DeliveryError::NotFound)?;
    let payload=DeliveryJobPayload{schema_version:1,document_mode,delivery_id:claims.delivery_id,document_id:claims.document_id,business_id:claims.business_id,actor_id:0,recipient_email:String::new(),recipient_name:String::new(),include_xml:claims.artifact=="xml",subject:String::new(),text_body:String::new(),html_body:String::new(),links:DeliveryLinks{pdf_url:String::new(),xml_url:None,page_url:None,expires_in_seconds:0,expires_in_label:String::new()}};
    insert_delivery_audit(pool,None,status,claims.document_id,&payload,json!({"artifact":claims.artifact.clone()})).await
}

pub async fn public_document_summary(pool:&PgPool,claims:&DeliveryToken)->Result<Value,DeliveryError>{
    let row=load_delivery_document(pool,claims.business_id,claims.document_id).await?; validate_delivery_lifecycle(&row)?;
    if row.document_mode.starts_with("zatca_phase2_") { let (_,proof)=docgen_zatca_evidence::load(pool,claims.business_id,claims.document_id).await.map_err(|e|DeliveryError::Lifecycle(e.to_string()))?; docgen_zatca_evidence::verify_artifact(&row.current_artifact_metadata,&proof).map_err(|e|DeliveryError::Lifecycle(e.to_string()))?; }
    Ok(json!({"document_id":row.document_id,"document_number":row.document_number,"title":row.title,"definition_name":row.definition_name,"seller_name":row.business_name,"status":row.document_status,"expires_at":claims.expires_at,"verification_code":row.verification_code,"recipient_attachment_count":row.recipient_attachment_count,"runtime_owner":"rust"}))
}

async fn load_delivery_document(pool:&PgPool,business_id:Uuid,document_id:Uuid)->Result<DeliveryDocument,DeliveryError>{
    sqlx::query_as::<_,DeliveryDocument>(r#"SELECT d.id AS document_id,d.document_number,d.title,def.name AS definition_name,d.status AS document_status,d.document_mode,b.name AS business_name,d.input_payload,
        buyer.name AS buyer_name,buyer.email AS buyer_email,zr.invoice_profile,zr.compliance_status,zr.official_xml_hash,a.id AS current_artifact_id,a.kind AS current_artifact_kind,a.checksum AS current_artifact_checksum,COALESCE(a.metadata,'{}'::jsonb) AS current_artifact_metadata,
        d.verification_code,
        (SELECT COUNT(*)::bigint FROM documents_documentattachment da WHERE da.document_id=d.id AND da.is_public_verification_visible=TRUE AND da.recipient_download_enabled=TRUE) AS recipient_attachment_count
        FROM documents_document d JOIN documents_businessaccount b ON b.id=d.business_id JOIN documents_documentdefinition def ON def.id=d.definition_id
        LEFT JOIN parties_businessparty buyer ON buyer.id=d.buyer_party_id LEFT JOIN zatca_zatcadocumentrecord zr ON zr.document_id=d.id
        LEFT JOIN LATERAL (
            SELECT artifact.id, artifact.kind, artifact.checksum, artifact.metadata
            FROM documents_documentartifact artifact
            WHERE artifact.document_id=d.id AND artifact.kind='pdf'
              AND COALESCE((artifact.metadata->>'preview_only')::boolean, FALSE)=FALSE
              AND COALESCE((artifact.metadata->>'recipient_attachment_state_stale')::boolean, FALSE)=FALSE
            ORDER BY artifact.version DESC, artifact.created_at DESC
            LIMIT 1
        ) a ON TRUE
        WHERE d.id=$1 AND d.business_id=$2"#).bind(document_id).bind(business_id).fetch_optional(pool).await?.ok_or(DeliveryError::NotFound)
}

fn validate_delivery_lifecycle(document:&DeliveryDocument)->Result<(),DeliveryError>{
    if document.current_artifact_kind.as_deref()!=Some("pdf"){return Err(DeliveryError::Lifecycle("customer PDF must be generated before delivery".into()));}
    if !document.document_mode.starts_with("zatca_phase2_") {
        if matches!(document.document_status.as_str(), "cancelled" | "void") {
            return Err(DeliveryError::Lifecycle("cancelled or void documents cannot be sent to the customer".into()));
        }
        return Ok(());
    }
    let profile=document.invoice_profile.as_deref().unwrap_or(""); let compliance=document.compliance_status.as_deref().unwrap_or("");
    let allowed=if profile=="standard"{compliance=="phase2_accepted"}else if profile=="simplified"{matches!(document.document_status.as_str(),"issued"|"sent"|"accepted"|"partially_paid"|"paid"|"archived")&&matches!(compliance,"phase2_pending"|"phase2_submitted"|"phase2_accepted")}else{false};
    if !allowed{return Err(DeliveryError::Lifecycle("document is not ready to be sent to the customer".into()));} Ok(())
}
fn xml_delivery_allowed(d:&DeliveryDocument)->bool{!d.official_xml_hash.as_deref().unwrap_or("").trim().is_empty()&&(d.invoice_profile.as_deref()!=Some("standard")||d.compliance_status.as_deref()==Some("phase2_accepted"))}

fn validate_xml_inclusion(document:&DeliveryDocument,include_xml:bool)->Result<(),DeliveryError>{
    if document.document_mode.starts_with("zatca_phase2_") && document.invoice_profile.as_deref()==Some("standard") && !include_xml {
        return Err(DeliveryError::Lifecycle("Standard invoice and note delivery requires the official XML together with the PDF viewing copy.".into()));
    }
    Ok(())
}

async fn insert_delivery_audit(pool:&PgPool,actor_id:Option<i64>,status:&str,document_id:Uuid,payload:&DeliveryJobPayload,extra:Value)->Result<(),DeliveryError>{
    let mut body=json!({"business_id":payload.business_id,"document_id":document_id,"delivery_id":payload.delivery_id,"recipient_email":mask_email(&payload.recipient_email),"recipient_name":payload.recipient_name.clone(),"include_xml":payload.include_xml,"xml_link_included":payload.links.xml_url.is_some(),"pdf_link_expires_in_seconds":payload.links.expires_in_seconds,"runtime_owner":"rust"});
    if let (Some(object),Some(extra))=(body.as_object_mut(),extra.as_object()){for(k,v)in extra{object.insert(k.clone(),v.clone());}}
    sqlx::query(r#"INSERT INTO audits_auditevent(id,created_at,updated_at,actor_id,action,target_type,target_id,payload,request_id,ip_address,user_agent) VALUES($1,NOW(),NOW(),$2,$3,'document',$4,$5,'',NULL,'')"#)
        .bind(Uuid::new_v4()).bind(actor_id).bind(format!("{}.{}", delivery_audit_prefix(&payload.document_mode), status)).bind(document_id.to_string()).bind(body).execute(pool).await?; Ok(())
}


fn delivery_audit_prefix(document_mode: &str) -> &'static str {
    if document_mode.starts_with("zatca_phase2_") || document_mode.trim().is_empty() { PHASE2_DELIVERY_AUDIT_PREFIX } else { GENERAL_DELIVERY_AUDIT_PREFIX }
}
fn normalize_email(raw:&str)->String{let value=raw.trim().to_ascii_lowercase();if value.len()<=254&&value.contains('@')&&!value.chars().any(char::is_whitespace){value}else{String::new()}}
fn mask_email(email:&str)->String{let Some((local,domain))=email.split_once('@')else{return String::new()};let first=local.chars().next().unwrap_or('*');format!("{first}***@{domain}")}
fn payload_text<'a>(payload:&'a Value,keys:&[&str])->Option<&'a str>{let obj=payload.as_object()?;keys.iter().find_map(|key|obj.get(*key).and_then(Value::as_str).filter(|v|!v.trim().is_empty()))}
fn human_duration(seconds:u64)->String{if seconds%86400==0{format!("{} days",seconds/86400)}else if seconds%3600==0{format!("{} hours",seconds/3600)}else{format!("{} minutes",seconds/60)}}
fn html_escape(value:&str)->String{value.replace('&',"&amp;").replace('<',"&lt;").replace('>',"&gt;").replace('"',"&quot;").replace('\'',"&#39;")}
fn build_html_email(greeting:&str,seller:&str,label:&str,links:&DeliveryLinks,note:&str,verification_url:Option<&str>,attachment_count:i64)->String{let xml=links.xml_url.as_ref().map(|url|format!("<p><a href=\"{}\">Download official XML</a></p>",html_escape(url))).unwrap_or_default();let attachments=verification_url.map(|url|{let noun=if attachment_count==1{"1 attachment".to_owned()}else{format!("{} attachments",attachment_count)};format!("<p><a href=\"{}\">View supporting {}</a></p>",html_escape(url),html_escape(&noun))}).unwrap_or_default();let note=if note.is_empty(){String::new()}else{format!("<p><strong>Message from {}:</strong><br>{}</p>",html_escape(seller),html_escape(note).replace('\n',"<br>"))};format!("<!doctype html><html><body style=\"font-family:Arial,sans-serif;line-height:1.55;color:#111;max-width:680px;margin:auto;padding:28px\"><h2 style=\"margin:0 0 18px\">{}</h2><p>{}</p><p>{} has sent you <strong>{}</strong>.</p><p><a href=\"{}\" style=\"display:inline-block;padding:11px 16px;background:#111;color:#fff;text-decoration:none;border-radius:6px\">Open secure document</a></p><p><a href=\"{}\">Download PDF directly</a></p>{}{}{}<p style=\"color:#666;font-size:13px\">These secure links expire in {}.</p></body></html>",html_escape(label),html_escape(greeting),html_escape(seller),html_escape(label),html_escape(links.page_url.as_deref().unwrap_or(&links.pdf_url)),html_escape(&links.pdf_url),xml,attachments,note,html_escape(&links.expires_in_label))}
fn delivery_status_label(status:&str)->String{match status{"requested"=>"Delivery requested","preview_created"=>"Preview created","queued"=>"Queued for delivery","sent"=>"Sent to customer","failed"=>"Delivery failed","page_viewed"=>"Customer opened download page","pdf_downloaded"=>"Customer downloaded PDF","xml_downloaded"=>"Customer downloaded XML",_=>status}.into()}
fn required_env(key:&'static str)->Result<String,DeliveryError>{std::env::var(key).map(|v|v.trim().to_owned()).ok().filter(|v|!v.is_empty()).ok_or_else(||DeliveryError::Configuration(format!("{key} is required")))}
fn env_bool(key:&str,default:bool)->bool{std::env::var(key).ok().map(|v|matches!(v.trim().to_ascii_lowercase().as_str(),"1"|"true"|"yes"|"on")).unwrap_or(default)}
fn default_true()->bool{true}

fn sha256_hex(bytes:&[u8])->String{ use sha2::{Digest,Sha256}; let digest=Sha256::digest(bytes); digest.iter().map(|b|format!("{b:02x}")).collect() }

#[cfg(test)]
mod tests {
    use super::*;

    fn phase2_document(profile: &str, compliance: &str, status: &str) -> DeliveryDocument {
        DeliveryDocument {
            document_id: Uuid::new_v4(), document_number: "INV-1".into(), title: "Invoice".into(),
            definition_name: "VAT Invoice".into(), document_status: status.into(),
            document_mode: "zatca_phase2_production".into(), business_name: "Seller".into(),
            input_payload: json!({}), buyer_name: None, buyer_email: None,
            invoice_profile: Some(profile.into()), compliance_status: Some(compliance.into()),
            official_xml_hash: None, current_artifact_id: Some(Uuid::new_v4()),
            current_artifact_kind: Some("pdf".into()), current_artifact_checksum: Some("hash".into()),current_artifact_metadata:json!({}),
            verification_code: "CSN-TEST".into(), recipient_attachment_count: 0,
        }
    }

    #[test]
    fn standard_customer_copy_requires_clearance_and_official_xml() {
        let mut document = phase2_document("standard", "phase2_submitted", "issued");
        assert!(validate_delivery_lifecycle(&document).is_err());
        document.compliance_status = Some("phase2_accepted".into());
        assert!(validate_delivery_lifecycle(&document).is_ok());
        assert!(!xml_delivery_allowed(&document));
        document.official_xml_hash = Some("official-hash".into());
        assert!(xml_delivery_allowed(&document));
    }

    #[test]
    fn simplified_customer_copy_can_precede_reporting_acceptance() {
        let mut document = phase2_document("simplified", "phase2_pending", "issued");
        assert!(validate_delivery_lifecycle(&document).is_ok());
        assert!(!xml_delivery_allowed(&document));
        document.document_status = "draft".into();
        assert!(validate_delivery_lifecycle(&document).is_err());
    }
    #[test] fn standard_delivery_cannot_omit_structured_invoice(){
        assert!(validate_xml_inclusion(&phase2_document("standard","phase2_accepted","issued"),false).is_err());
        assert!(validate_xml_inclusion(&phase2_document("standard","phase2_accepted","issued"),true).is_ok());
        assert!(validate_xml_inclusion(&phase2_document("simplified","phase2_pending","issued"),false).is_ok());
    }
}
