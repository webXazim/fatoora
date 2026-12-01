use std::{path::{Component, Path, PathBuf}, sync::Arc};

use aes_gcm::{
    aead::{Aead, AeadCore, OsRng, Payload},
    Aes256Gcm, KeyInit, Nonce,
};
use base64::{engine::general_purpose::{URL_SAFE, URL_SAFE_NO_PAD}, Engine as _};
use chrono::Utc;
use thiserror::Error;
use tokio::io::AsyncWriteExt;

const LOCAL_SECRET_PREFIX: &str = "enc:v1:";
const JOB_SECRET_PREFIX: &str = "job:v1:";
const CHECKPOINT_SECRET_PREFIX: &str = "checkpoint:v1:";
const LOCAL_SECRET_AAD: &[u8] = b"zatca.phase2.local-secret:v1";
const JOB_SECRET_AAD: &[u8] = b"zatca.runtime.job-secret:v1";
const CHECKPOINT_SECRET_AAD: &[u8] = b"zatca.runtime.checkpoint-secret:v1";

#[derive(Debug, Error)]
pub enum SecretError {
    #[error("missing required secret environment variable {0}")]
    Missing(&'static str),
    #[error("{0} must be URL-safe base64 decoding to exactly 32 bytes")]
    InvalidKey(&'static str),
    #[error("unsupported ZATCA secret reference")]
    UnsupportedReference,
    #[error("unsafe ZATCA secret reference")]
    UnsafeReference,
    #[error("encrypted secret has an invalid envelope")]
    InvalidEnvelope,
    #[error("encrypted secret authentication failed")]
    Authentication,
    #[error("encrypted secret is not UTF-8")]
    InvalidUtf8,
    #[error("secret I/O failed: {0}")]
    Io(#[from] std::io::Error),
}

#[derive(Clone)]
struct SecretBox {
    cipher: Arc<Aes256Gcm>,
    prefix: &'static str,
    aad: &'static [u8],
}

impl SecretBox {
    fn from_env(name: &'static str, prefix: &'static str, aad: &'static [u8]) -> Result<Self, SecretError> {
        let raw = std::env::var(name).map_err(|_| SecretError::Missing(name))?;
        let key = decode_key(name, &raw)?;
        Ok(Self {
            cipher: Arc::new(Aes256Gcm::new_from_slice(&key).map_err(|_| SecretError::InvalidKey(name))?),
            prefix,
            aad,
        })
    }

    fn seal(&self, plaintext: &str) -> Result<String, SecretError> {
        let nonce = Aes256Gcm::generate_nonce(&mut OsRng);
        let ciphertext = self.cipher
            .encrypt(&nonce, Payload { msg: plaintext.as_bytes(), aad: self.aad })
            .map_err(|_| SecretError::Authentication)?;
        let mut envelope = Vec::with_capacity(nonce.len() + ciphertext.len());
        envelope.extend_from_slice(&nonce);
        envelope.extend_from_slice(&ciphertext);
        Ok(format!("{}{}", self.prefix, URL_SAFE_NO_PAD.encode(envelope)))
    }

    fn open(&self, sealed: &str) -> Result<String, SecretError> {
        let token = sealed.strip_prefix(self.prefix).ok_or(SecretError::InvalidEnvelope)?;
        let raw = URL_SAFE_NO_PAD.decode(token.as_bytes())
            .or_else(|_| URL_SAFE.decode(token.as_bytes()))
            .map_err(|_| SecretError::InvalidEnvelope)?;
        if raw.len() <= 12 {
            return Err(SecretError::InvalidEnvelope);
        }
        let (nonce_bytes, ciphertext) = raw.split_at(12);
        let nonce = Nonce::from_slice(nonce_bytes);
        let plaintext = self.cipher
            .decrypt(nonce, Payload { msg: ciphertext, aad: self.aad })
            .map_err(|_| SecretError::Authentication)?;
        String::from_utf8(plaintext).map_err(|_| SecretError::InvalidUtf8)
    }
}

#[derive(Clone)]
pub struct JobSecretBox(SecretBox);

impl JobSecretBox {
    pub fn from_env() -> Result<Self, SecretError> {
        SecretBox::from_env("RUST_ZATCA_JOB_SECRET_KEY", JOB_SECRET_PREFIX, JOB_SECRET_AAD).map(Self)
    }
    pub fn seal(&self, plaintext: &str) -> Result<String, SecretError> { self.0.seal(plaintext) }
    pub fn open(&self, sealed: &str) -> Result<String, SecretError> { self.0.open(sealed) }
}

#[derive(Clone)]
pub struct CheckpointSecretBox(SecretBox);

impl CheckpointSecretBox {
    pub fn from_env() -> Result<Self, SecretError> {
        SecretBox::from_env(
            "RUST_ZATCA_CHECKPOINT_SECRET_KEY",
            CHECKPOINT_SECRET_PREFIX,
            CHECKPOINT_SECRET_AAD,
        ).map(Self)
    }
    pub fn seal(&self, plaintext: &str) -> Result<String, SecretError> { self.0.seal(plaintext) }
    pub fn open(&self, sealed: &str) -> Result<String, SecretError> { self.0.open(sealed) }
}

#[derive(Clone)]
pub struct ZatcaSecretStore {
    root: PathBuf,
    box_: SecretBox,
}

impl ZatcaSecretStore {
    pub fn from_env() -> Result<Self, SecretError> {
        let artifact_root = PathBuf::from(
            std::env::var("ZATCA_PHASE2_ARTIFACT_ROOT").unwrap_or_else(|_| "/app/media/zatca/xml".into()),
        );
        Ok(Self {
            root: artifact_root.join("_secrets"),
            box_: SecretBox::from_env(
                "ZATCA_PHASE2_LOCAL_SECRET_ENCRYPTION_KEY",
                LOCAL_SECRET_PREFIX,
                LOCAL_SECRET_AAD,
            )?,
        })
    }

    pub async fn ready(&self) -> Result<(), SecretError> {
        tokio::fs::create_dir_all(&self.root).await?;
        set_dir_mode(&self.root).await?;
        let metadata = tokio::fs::metadata(&self.root).await?;
        if !metadata.is_dir() {
            return Err(SecretError::UnsafeReference);
        }
        Ok(())
    }

    pub async fn read(&self, reference: &str) -> Result<String, SecretError> {
        let relative = reference.trim().strip_prefix("local:").ok_or(SecretError::UnsupportedReference)?;
        let relative = safe_relative(relative)?;
        let full = self.root.join(relative);
        ensure_beneath(&self.root, &full)?;
        ensure_existing_beneath(&self.root, &full).await?;
        let sealed = tokio::fs::read_to_string(full).await?;
        self.box_.open(sealed.trim())
    }

    pub async fn write(
        &self,
        business_id: &str,
        profile_id: &str,
        kind: &str,
        extension: &str,
        content: &str,
    ) -> Result<String, SecretError> {
        self.ready().await?;
        let business = safe_token(business_id, "business");
        let profile = safe_token(profile_id, "profile");
        let kind = safe_token(kind, "secret");
        let extension = safe_token(extension.trim_start_matches('.'), "txt");
        let timestamp = Utc::now().format("%Y%m%dT%H%M%S%6f");
        let relative = PathBuf::from(business)
            .join(profile)
            .join(format!("{kind}_{timestamp}.{extension}"));
        let full = self.root.join(&relative);
        ensure_beneath(&self.root, &full)?;
        if let Some(parent) = full.parent() {
            tokio::fs::create_dir_all(parent).await?;
            set_dir_mode(parent).await?;
            ensure_existing_beneath(&self.root, parent).await?;
        }
        let sealed = self.box_.seal(content)?;
        let mut file = tokio::fs::OpenOptions::new()
            .write(true)
            .create_new(true)
            .open(&full)
            .await?;
        file.write_all(sealed.as_bytes()).await?;
        file.flush().await?;
        drop(file);
        set_file_mode(&full).await?;
        Ok(format!("local:{}", relative.to_string_lossy().replace('\\', "/")))
    }
}

fn decode_key(name: &'static str, raw: &str) -> Result<[u8; 32], SecretError> {
    let encoded = raw.trim().as_bytes();
    let decoded = URL_SAFE_NO_PAD.decode(encoded)
        .or_else(|_| URL_SAFE.decode(encoded))
        .map_err(|_| SecretError::InvalidKey(name))?;
    decoded.try_into().map_err(|_| SecretError::InvalidKey(name))
}


async fn ensure_existing_beneath(root: &Path, path: &Path) -> Result<(), SecretError> {
    let root = tokio::fs::canonicalize(root).await?;
    let path = tokio::fs::canonicalize(path).await?;
    if !path.starts_with(&root) {
        return Err(SecretError::UnsafeReference);
    }
    Ok(())
}

fn safe_relative(value: &str) -> Result<PathBuf, SecretError> {
    let normalized = value.trim().replace('\\', "/");
    let path = Path::new(normalized.trim_start_matches('/'));
    if normalized.is_empty() || path.as_os_str().is_empty() || path.is_absolute() {
        return Err(SecretError::UnsafeReference);
    }
    if path.components().any(|component| !matches!(component, Component::Normal(_))) {
        return Err(SecretError::UnsafeReference);
    }
    Ok(path.to_path_buf())
}

fn safe_token(value: &str, fallback: &str) -> String {
    let out: String = value.trim().chars()
        .map(|ch| if ch.is_ascii_alphanumeric() || matches!(ch, '_' | '-') { ch } else { '_' })
        .collect();
    if out.is_empty() { fallback.to_owned() } else { out }
}

fn ensure_beneath(root: &Path, path: &Path) -> Result<(), SecretError> {
    let root = root.components().collect::<Vec<_>>();
    let path = path.components().collect::<Vec<_>>();
    if path.len() < root.len() || path[..root.len()] != root[..] {
        return Err(SecretError::UnsafeReference);
    }
    Ok(())
}

#[cfg(unix)]
async fn set_dir_mode(path: &Path) -> Result<(), SecretError> {
    use std::os::unix::fs::PermissionsExt;
    tokio::fs::set_permissions(path, std::fs::Permissions::from_mode(0o700)).await?;
    Ok(())
}

#[cfg(not(unix))]
async fn set_dir_mode(_path: &Path) -> Result<(), SecretError> { Ok(()) }

#[cfg(unix)]
async fn set_file_mode(path: &Path) -> Result<(), SecretError> {
    use std::os::unix::fs::PermissionsExt;
    tokio::fs::set_permissions(path, std::fs::Permissions::from_mode(0o600)).await?;
    Ok(())
}

#[cfg(not(unix))]
async fn set_file_mode(_path: &Path) -> Result<(), SecretError> { Ok(()) }

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn secret_box_rejects_wrong_envelope() {
        let key = [7_u8; 32];
        let box_ = SecretBox {
            cipher: Arc::new(Aes256Gcm::new_from_slice(&key).unwrap()),
            prefix: JOB_SECRET_PREFIX,
            aad: JOB_SECRET_AAD,
        };
        assert!(matches!(box_.open("checkpoint:v1:abc"), Err(SecretError::InvalidEnvelope)));
    }

    #[test]
    fn safe_relative_rejects_traversal() {
        assert!(safe_relative("../../secret").is_err());
        assert!(safe_relative("business/profile/key.txt").is_ok());
    }
}
