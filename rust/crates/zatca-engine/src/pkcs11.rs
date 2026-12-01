//! Small process boundary to Java's token provider and the pinned SDK signer.
use std::{path::{Path,PathBuf},process::Stdio};
use base64::{engine::general_purpose::STANDARD,Engine as _};
use serde_json::{json,Value};
use tokio::process::Command;
use crate::{EngineError,ZatcaComplianceEngine,find_sdk_jar,set_private_file};

pub fn proof_is_valid(value: &Value) -> bool {
    value["module_sha256"].as_str().is_some_and(|v|v.len()==64 && v.bytes().all(|b|b.is_ascii_hexdigit())) &&
    value["backend"]=="pkcs11" && value["extractable"]==false &&
        ["sensitive","always_sensitive","never_extractable","generated_in_module","private_export_rejected"].iter().all(|k|value[*k]==true)
}
pub fn check_binding(reference: &str,environment: &str,business: &str,profile: &str) -> Result<(),EngineError> {
    let bits:Vec<_>=reference.split(':').collect();
    if bits.len()!=6 || bits[..5]!=["pkcs11","v1",environment,business,profile]
        || uuid::Uuid::parse_str(bits[5]).is_err() {
        return Err(EngineError::Configuration("PKCS#11 key does not belong to this environment and invoicing unit".into()));
    }
    Ok(())
}
impl ZatcaComplianceEngine {
    /// Read-only restore qualification: no signing, key generation, database
    /// mutation or secret-store writes. Activation failure stops the audit's
    /// remaining token probes so a wrong PIN is not retried for every unit.
    pub async fn verify_restored_token_key(&self,reference:&str,environment:&str,business:&str,profile:&str,certificate:Option<&str>)->Result<(),EngineError> {
        check_binding(reference,environment,business,profile)?;
        if !self.config.artifact_root.is_dir() {return Err(EngineError::Configuration("restored artifact root is unavailable".into()));}
        let work=crate::work::create(&self.config.private_work_root,&self.config.artifact_root).await?;
        let result=async {
            let (public,_)=self.token_public_key(reference,&work).await?;
            if let Some(certificate)=certificate {
                let pem=if certificate.contains("-----BEGIN CERTIFICATE-----") {certificate.to_owned()} else {format!("-----BEGIN CERTIFICATE-----\n{}\n-----END CERTIFICATE-----\n",certificate.trim())};
                let file=work.join("restored-certificate.pem");tokio::fs::write(&file,pem).await?;
                let certificate_public=crate::trust::openssl(&["x509","-in",crate::path_str(&file)?,"-pubkey","-noout"]).await?;
                let file=work.join("restored-public.pem");tokio::fs::write(&file,certificate_public).await?;
                let der=crate::trust::openssl(&["pkey","-pubin","-in",crate::path_str(&file)?,"-outform","DER"]).await?;
                if public!=der {return Err(EngineError::Configuration("restored token key does not match its certificate".into()));}
            }
            Ok(())
        }.await;
        crate::work::finish(&work,result).await
    }
    pub(crate) async fn token_operation(&self,operation: &str,input: Value,work: &Path) -> Result<Value,EngineError> {
        let id=uuid::Uuid::new_v4();let request=work.join(format!("token-{id}.json"));let response=work.join(format!("token-{id}-result.json"));
        tokio::fs::write(&request,serde_json::to_vec(&input)?).await?;set_private_file(&request).await?;
        let bridge=std::env::var_os("RUST_ZATCA_PKCS11_BRIDGE_ROOT").map(PathBuf::from).unwrap_or_else(||PathBuf::from("/app/zatca-pkcs11"));
        if !bridge.is_absolute() || !bridge.join("CsZatcaPkcs11.class").is_file() {return Err(EngineError::Configuration("PKCS#11 SDK adapter is unavailable".into()));}
        let jar=find_sdk_jar(&self.config.sdk_root).await?.ok_or_else(||EngineError::Configuration("official SDK is unavailable".into()))?;
        let classpath=std::env::join_paths([bridge,jar]).map_err(|_|EngineError::Configuration("invalid PKCS#11 classpath".into()))?;
        let result=tokio::time::timeout(self.config.sdk_timeout,Command::new(&self.config.java_bin)
            .args(["--add-modules","jdk.crypto.cryptoki","--add-exports","jdk.crypto.cryptoki/sun.security.pkcs11.wrapper=ALL-UNNAMED","-Dfile.encoding=UTF-8","-cp"])
            .arg(classpath).args(["CsZatcaPkcs11",operation]).arg(&request).arg(&response)
            .env("FATOORA_HOME",self.config.sdk_root.join("Apps"))
            .env("SDK_CONFIG",work.join("config.json"))
            .stdin(Stdio::null()).kill_on_drop(true).output()).await
            .map_err(|_|EngineError::Configuration("PKCS#11 operation timed out; reconcile any signing intent before retrying".into()))??;
        if !result.status.success() {
            let stderr=String::from_utf8_lossy(&result.stderr);
            let class=stderr.lines().rev().find_map(|line|line.strip_prefix("PKCS11 operation failed: "))
                .filter(|name|name.len()<100 && name.chars().all(|c|c.is_ascii_alphanumeric() || c=='.' || c=='_')).unwrap_or("Unknown");
            #[cfg(test)] eprintln!("Token failure ({operation}): {class}");
            tracing::warn!(operation,failure_class=class,"ZATCA token operation failed; credential data suppressed");
            return Err(EngineError::Configuration("PKCS#11 operation failed; check token availability, activation and non-exportable-key policy".into()));
        }
        if tokio::fs::metadata(&response).await?.len()>1_048_576 {return Err(EngineError::Configuration("PKCS#11 response exceeds the contract".into()));}
        let value:Value=serde_json::from_slice(&tokio::fs::read(response).await?)?;
        if operation!="health" && !value.get("key_protection").is_some_and(proof_is_valid) {return Err(EngineError::Configuration("PKCS#11 non-exportability proof is missing or invalid".into()));}
        Ok(value)
    }
    pub(crate) async fn token_public_key(&self,reference: &str,work: &Path) -> Result<(Vec<u8>,Value),EngineError> {
        let result=self.token_operation("public",json!({"key_reference":reference}),work).await?;
        let encoded=result["public_key_der"].as_str().ok_or_else(||EngineError::Configuration("token public key is unavailable".into()))?;
        if encoded.len()>16384 {return Err(EngineError::Configuration("invalid token public key length".into()));}
        Ok((STANDARD.decode(encoded).map_err(|_|EngineError::Configuration("invalid token public key".into()))?,result["key_protection"].clone()))
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn token_identity_and_export_flags_fail_closed() {
        let reference=format!("pkcs11:v1:simulation:business:profile:{}",uuid::Uuid::new_v4());
        assert!(check_binding(&reference,"simulation","business","profile").is_ok());
        for (environment,business,profile) in [("production","business","profile"),("simulation","other","profile"),("simulation","business","other")] {assert!(check_binding(&reference,environment,business,profile).is_err());}
        let proof=json!({"backend":"pkcs11","module_sha256":"a".repeat(64),"extractable":false,"sensitive":true,"always_sensitive":true,"never_extractable":true,"generated_in_module":true,"private_export_rejected":true});
        assert!(proof_is_valid(&proof));
        for field in ["sensitive","always_sensitive","never_extractable","generated_in_module","private_export_rejected"] {let mut bad=proof.clone();bad[field]=json!(false);assert!(!proof_is_valid(&bad));}
        let mut exported=proof;exported["extractable"]=json!(true);assert!(!proof_is_valid(&exported));
    }
}
