//! Fail-closed, environment-pinned PKI validation before applying an invoice stamp.
use std::{path::{Path, PathBuf}, process::Stdio, time::Duration};
use chrono::{DateTime, Utc};
use serde::{Deserialize, Serialize};
use sha2::{Digest, Sha256};
use tokio::process::Command;
use crate::EngineError;

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct SigningTrustEvidence {
    pub environment: String,
    pub certificate_sha256: String,
    pub roots_sha256: String,
    pub issuers_sha256: String,
    pub crls_sha256: String,
    pub checked_at: DateTime<Utc>,
    pub valid_until: DateTime<Utc>,
    #[serde(default)]
    pub key_protection: Option<serde_json::Value>,
}
impl SigningTrustEvidence {
    pub fn non_exportable_key(&self) -> bool {self.key_protection.as_ref().is_some_and(crate::pkcs11::proof_is_valid)}
}

fn invalid(message: &str) -> EngineError { EngineError::Configuration(format!("signing trust: {message}")) }
fn environment_key(environment: &str) -> Result<String, EngineError> {
    match environment { "sandbox" | "simulation" | "production" => Ok(environment.to_ascii_uppercase()), _ => Err(invalid("unknown environment")) }
}
pub fn trust_root() -> PathBuf {
    PathBuf::from(std::env::var("RUST_ZATCA_TRUST_ROOT").unwrap_or_else(|_| "/app/zatca-trust".into()))
}
pub async fn openssl(args: &[&str]) -> Result<Vec<u8>, EngineError> {
    let bin = std::env::var("RUST_ZATCA_OPENSSL_BIN").unwrap_or_else(|_| "openssl".into());
    let result = tokio::time::timeout(Duration::from_secs(20), Command::new(bin).args(args)
        .kill_on_drop(true).stdin(Stdio::null()).output()).await
        .map_err(|_| invalid("OpenSSL timed out"))??;
    // Never return stderr: it may contain a taxpayer DN or filesystem credential path.
    if !result.status.success() { return Err(invalid("certificate, key or revocation verification failed")); }
    Ok(result.stdout)
}
fn path(path: &Path) -> Result<&str, EngineError> { path.to_str().ok_or_else(|| invalid("non-UTF8 trust path")) }
fn date(output: &str, key: &str) -> Result<DateTime<Utc>, EngineError> {
    let value = output.lines().find_map(|l| l.strip_prefix(key)).ok_or_else(|| invalid("missing validity timestamp"))?;
    DateTime::parse_from_str(value.trim(), "%b %e %H:%M:%S %Y %Z").map(|d|d.with_timezone(&Utc))
        .or_else(|_| chrono::NaiveDateTime::parse_from_str(value.trim().trim_end_matches(" GMT"), "%b %e %H:%M:%S %Y").map(|d|d.and_utc()))
        .map_err(|_| invalid("invalid validity timestamp"))
}
fn sha(bytes: &[u8]) -> String { hex::encode(Sha256::digest(bytes)) }

fn validate_leaf_identity(der: &[u8], taxpayer_vat: &str) -> Result<(), EngineError> {
    use x509_parser::{extensions::GeneralName, prelude::parse_x509_certificate};
    let (remaining, cert) = parse_x509_certificate(der).map_err(|_| invalid("invalid certificate DER"))?;
    if !remaining.is_empty() || cert.is_ca() {
        return Err(invalid("an end-entity signing certificate is required"));
    }
    if !cert.key_usage().map_err(|_| invalid("ambiguous certificate key usage"))?
        .is_some_and(|usage| usage.value.digital_signature()) {
        return Err(invalid("certificate is not authorized for digital signatures"));
    }
    // ZATCA places the taxpayer UID in SAN directoryName. CN, URI, DNS and
    // arbitrary subject strings are not taxpayer-identity authorities.
    let san = cert.subject_alternative_name().map_err(|_| invalid("ambiguous certificate subject alternative name"))?
        .ok_or_else(|| invalid("certificate taxpayer UID is missing"))?;
    let mut identities = Vec::new();
    for name in &san.value.general_names {
        if let GeneralName::DirectoryName(name) = name {
            for attribute in name.iter_attributes() {
                if attribute.attr_type().to_id_string() == "0.9.2342.19200300.100.1.1" {
                    identities.push(attribute.as_str().map_err(|_| invalid("invalid certificate taxpayer UID"))?);
                }
            }
        }
    }
    if taxpayer_vat.len() != 15 || !taxpayer_vat.bytes().all(|b| b.is_ascii_digit())
        || identities.as_slice() != [taxpayer_vat] {
        return Err(invalid("certificate taxpayer UID differs from the frozen seller VAT number"));
    }
    Ok(())
}

/// Add the verified public chain to KeyInfo. X509Data is outside SignedInfo
/// and the invoice digest excludes UBLExtensions, so this does not change the
/// signature or invoice identity. The completed XML is validated by the SDK.
pub async fn embed_verified_chain(xml: &[u8], work: &Path) -> Result<Vec<u8>, EngineError> {
    use base64::{engine::general_purpose::STANDARD, Engine as _};
    use quick_xml::{events::Event, Reader};
    let mut reader=Reader::from_reader(xml);
    reader.config_mut().trim_text(true);
    let mut inside=false;let mut certificate=false;let mut insertion=None;
    let mut prefix=String::new();let mut existing=std::collections::BTreeSet::new();
    loop {
        let start=reader.buffer_position() as usize;
        match reader.read_event().map_err(|_|invalid("invalid signed XML while packaging chain"))? {
            Event::Start(e)=>{
                let qname=e.name();let name=std::str::from_utf8(qname.as_ref()).map_err(|_|invalid("invalid XML name"))?;
                let local=name.rsplit(':').next().unwrap_or(name);
                if local=="X509Data" {
                    if inside || insertion.is_some(){return Err(invalid("ambiguous signature certificate container"));}
                    inside=true;prefix=name.strip_suffix("X509Data").unwrap_or("").into();
                }
                certificate=inside && local=="X509Certificate";
            }
            Event::Text(e) if certificate=>{
                let body=e.decode().map_err(|_|invalid("invalid embedded certificate"))?;
                let body:String=body.chars().filter(|c|!c.is_whitespace()).collect();
                existing.insert(sha(&STANDARD.decode(body).map_err(|_|invalid("invalid embedded certificate encoding"))?));
            }
            Event::End(e)=>{
                if crate::local_name(e.name().as_ref())=="X509Data" {inside=false;insertion=Some(start);}
                certificate=false;
            }
            Event::Eof=>break,
            _=>{}
        }
    }
    if existing.len()!=1{return Err(invalid("expected one SDK signing certificate before chain packaging"));}
    let offset=insertion.ok_or_else(||invalid("signed XML has no certificate container"))?;
    let mut additions=String::new();let mut count=0;
    for name in ["trust-issuers.pem","trust-roots.pem"] {
        let bundle=String::from_utf8(bounded_read(&work.join(name)).await?).map_err(|_|invalid("invalid issuer PEM bundle"))?;
        for section in bundle.split("-----END CERTIFICATE-----") {
            if section.trim().is_empty(){continue;}
            let body=section.trim().strip_prefix("-----BEGIN CERTIFICATE-----").ok_or_else(||invalid("invalid issuer PEM section"))?;
            let body:String=body.chars().filter(|c|!c.is_whitespace()).collect();
            let der=STANDARD.decode(&body).map_err(|_|invalid("invalid issuer certificate encoding"))?;
            if existing.insert(sha(&der)) {
                additions.push_str(&format!("<{prefix}X509Certificate>{body}</{prefix}X509Certificate>"));count+=1;
            }
        }
    }
    if count==0{return Err(invalid("verified issuer/root chain is missing"));}
    let mut result=Vec::with_capacity(xml.len()+additions.len());result.extend_from_slice(&xml[..offset]);result.extend_from_slice(additions.as_bytes());result.extend_from_slice(&xml[offset..]);Ok(result)
}
async fn bounded_read(path: &Path) -> Result<Vec<u8>, EngineError> {
    if tokio::fs::metadata(path).await?.len() > 10_485_760 { return Err(invalid("trust material exceeds size limit")); }
    Ok(tokio::fs::read(path).await?)
}
async fn pinned_material(environment: &str) -> Result<(PathBuf, PathBuf, Vec<u8>, Vec<u8>), EngineError> {
    let key = environment_key(environment)?;
    let pin = std::env::var(format!("RUST_ZATCA_{key}_TRUST_SHA256")).map_err(|_| invalid("environment root fingerprint is not configured"))?.to_ascii_lowercase();
    if pin.len()!=64 || !pin.bytes().all(|b|b.is_ascii_hexdigit()) { return Err(invalid("invalid root fingerprint")); }
    if environment=="production" {
        for test in ["SANDBOX", "SIMULATION"] {
            if std::env::var(format!("RUST_ZATCA_{test}_TRUST_SHA256")).is_ok_and(|p|p.eq_ignore_ascii_case(&pin)) {
                return Err(invalid("production and test roots must be distinct"));
            }
        }
    }
    let root=trust_root().join(environment);
    let roots=root.join("roots.pem");let issuers=root.join("issuers.pem");
    let root_bytes=bounded_read(&roots).await?;let issuer_bytes=bounded_read(&issuers).await?;
    if sha(&root_bytes)!=pin {return Err(invalid("root bundle fingerprint does not match the environment pin"));}
    Ok((roots,issuers,root_bytes,issuer_bytes))
}

/// Validates every CRL, including root/intermediate revocation lists. OpenSSL's
/// chain verifier subsequently checks issuer coverage and all CRL signatures.
async fn crl_freshness(bytes: &[u8], work: &Path, now: DateTime<Utc>) -> Result<DateTime<Utc>, EngineError> {
    let text=std::str::from_utf8(bytes).map_err(|_|invalid("CRL bundle must be PEM"))?;
    let mut until=now+chrono::Duration::days(7);let mut count=0;
    for section in text.split("-----END X509 CRL-----") {
        if section.trim().is_empty(){continue;}
        if !section.trim_start().starts_with("-----BEGIN X509 CRL-----"){return Err(invalid("invalid CRL bundle"));}
        let file=work.join(format!("crl-{count}.pem"));
        tokio::fs::write(&file,format!("{}\n-----END X509 CRL-----\n",section.trim())).await?;
        let output=String::from_utf8(openssl(&["crl","-in",path(&file)?,"-noout","-lastupdate","-nextupdate"]).await?).map_err(|_|invalid("CRL metadata encoding"))?;
        let this=date(&output,"lastUpdate=")?;let next=date(&output,"nextUpdate=")?;
        if this>now || this<now-chrono::Duration::days(7) || next<=now || next<=this {return Err(invalid("CRL is stale, expired or future-dated"));}
        until=until.min(next).min(this+chrono::Duration::days(7));count+=1;
    }
    if count==0 {return Err(invalid("no revocation lists available"));}
    Ok(until)
}

pub async fn verify(environment: &str, taxpayer_vat: &str, certificate: &str, private_key: &str, cache_root: &Path, work: &Path) -> Result<SigningTrustEvidence, EngineError> {
    verify_key(environment,taxpayer_vat,certificate,Some(private_key),None,cache_root,work).await
}
pub async fn verify_public_key(environment: &str,taxpayer_vat: &str,certificate: &str,public_key: &[u8],cache_root: &Path,work: &Path) -> Result<SigningTrustEvidence,EngineError> {
    verify_key(environment,taxpayer_vat,certificate,None,Some(public_key),cache_root,work).await
}
async fn verify_key(environment: &str,taxpayer_vat: &str,certificate: &str,private_key: Option<&str>,public_key: Option<&[u8]>,cache_root: &Path,work: &Path) -> Result<SigningTrustEvidence,EngineError> {
    let now=Utc::now();
    let (roots,issuers,root_bytes,issuer_bytes)=pinned_material(environment).await?;
    // Copy the verified bundles into private work storage so refresh/rotation
    // cannot swap bytes between fingerprinting and OpenSSL verification.
    let root_copy=work.join("trust-roots.pem");let issuer_copy=work.join("trust-issuers.pem");
    tokio::fs::write(&root_copy,&root_bytes).await?;tokio::fs::write(&issuer_copy,&issuer_bytes).await?;
    let _=(roots,issuers);
    let crl_bytes=bounded_read(&cache_root.join("_trust").join(environment).join("crls.pem")).await?;
    let valid_until=crl_freshness(&crl_bytes,work,now).await?;
    let crls=work.join("trust-crls.pem");tokio::fs::write(&crls,&crl_bytes).await?;
    let cert=work.join("trust-leaf.pem");let key=work.join("trust-key.pem");
    // Onboarding stores either a PEM certificate or the official base64 DER token.
    let cert_pem=if certificate.contains("-----BEGIN CERTIFICATE-----"){certificate.to_owned()}else{format!("-----BEGIN CERTIFICATE-----\n{}\n-----END CERTIFICATE-----\n",certificate.trim())};
    tokio::fs::write(&cert,cert_pem).await?;
    let metadata=String::from_utf8(openssl(&["x509","-in",path(&cert)?,"-noout","-dates"]).await?).map_err(|_|invalid("certificate metadata encoding"))?;
    let not_before=date(&metadata,"notBefore=")?;let not_after=date(&metadata,"notAfter=")?;
    if now<not_before || now>=not_after{return Err(invalid("certificate is not currently valid"));}
    let cert_der=openssl(&["x509","-in",path(&cert)?,"-outform","DER"]).await?;
    validate_leaf_identity(&cert_der,taxpayer_vat)?;
    let cert_pub=work.join("trust-public.pem");
    tokio::fs::write(&cert_pub,openssl(&["x509","-in",path(&cert)?,"-pubkey","-noout"]).await?).await?;
    let public=openssl(&["pkey","-pubin","-in",path(&cert_pub)?,"-outform","DER"]).await?;
    let key_public=if let Some(private_key)=private_key {
        tokio::fs::write(&key,private_key).await?;crate::set_private_file(&key).await?;
        openssl(&["pkey","-in",path(&key)?,"-pubout","-outform","DER"]).await?
    } else {public_key.ok_or_else(||invalid("signing public key is unavailable"))?.to_vec()};
    if public!=key_public{return Err(invalid("private key does not match the certificate"));}
    openssl(&["pkey","-pubin","-in",path(&cert_pub)?,"-pubcheck","-noout"]).await?;
    let algorithm=String::from_utf8_lossy(&openssl(&["pkey","-pubin","-in",path(&cert_pub)?,"-text","-noout"]).await?).into_owned();
    if !algorithm.contains("secp256k1") || !algorithm.contains("256 bit"){return Err(invalid("certificate must use ECDSA secp256k1"));}
    openssl(&["verify","-purpose","any","-attime",&now.timestamp().to_string(),"-no-CApath","-no-CAstore","-CAfile",path(&root_copy)?,"-untrusted",path(&issuer_copy)?,"-CRLfile",path(&crls)?,"-crl_check_all",path(&cert)?]).await?;
    Ok(SigningTrustEvidence{environment:environment.into(),certificate_sha256:sha(&cert_der),roots_sha256:sha(&root_bytes),issuers_sha256:sha(&issuer_bytes),crls_sha256:sha(&crl_bytes),checked_at:now,valid_until:valid_until.min(not_after),key_protection:None})
}

/// Downloads only operator-pinned CA URLs, authenticates each CRL against the
/// configured issuer bundle, and atomically promotes the complete fresh bundle.
pub async fn refresh(environment: &str, cache_root: &Path) -> Result<(), EngineError> {
    let key=environment_key(environment)?;
    let (roots,issuers,root_bytes,issuer_bytes)=pinned_material(environment).await?;
    let _=(roots,issuers);
    let urls=std::env::var(format!("RUST_ZATCA_{key}_CRL_URLS")).map_err(|_|invalid("CRL URLs are not configured"))?;
    let dir=cache_root.join("_trust").join(environment);tokio::fs::create_dir_all(&dir).await?;
    let work=dir.join(uuid::Uuid::new_v4().to_string());tokio::fs::create_dir(&work).await?;crate::set_private_dir(&work).await?;
    let result=async {
        let ca=work.join("ca.pem");let mut authorities=root_bytes;authorities.extend_from_slice(&issuer_bytes);tokio::fs::write(&ca,authorities).await?;
        let client=reqwest::Client::builder().redirect(reqwest::redirect::Policy::none()).timeout(Duration::from_secs(20)).build().map_err(|_|invalid("CRL HTTP client unavailable"))?;
        let mut bundle=Vec::new();let mut count=0;
        for url in urls.split(',').map(str::trim).filter(|u|!u.is_empty()) {
            let parsed=reqwest::Url::parse(url).map_err(|_|invalid("invalid CRL URL"))?;
            if !matches!(parsed.scheme(),"https"|"http") || !parsed.username().is_empty() || parsed.password().is_some(){return Err(invalid("invalid CRL URL scheme/credentials"));}
            let mut response=client.get(parsed).send().await.map_err(|_|invalid("CRL download failed"))?.error_for_status().map_err(|_|invalid("CRL endpoint returned an error"))?;
            let mut bytes=Vec::new();while let Some(chunk)=response.chunk().await.map_err(|_|invalid("CRL download interrupted"))? {if bytes.len()+chunk.len()>10_485_760{return Err(invalid("CRL exceeds size limit"));}bytes.extend_from_slice(&chunk);}
            let raw=work.join(format!("download-{count}"));tokio::fs::write(&raw,&bytes).await?;
            let format=if bytes.starts_with(b"-----BEGIN"){"PEM"}else{"DER"};
            let pem=openssl(&["crl","-inform",format,"-in",path(&raw)?,"-outform","PEM"]).await?;
            let file=work.join(format!("verified-{count}.pem"));tokio::fs::write(&file,&pem).await?;
            openssl(&["crl","-in",path(&file)?,"-noout","-verify","-CAfile",path(&ca)?]).await?;
            bundle.extend_from_slice(&pem);count+=1;
        }
        if count==0 || bundle.len()>10_485_760{return Err(invalid("empty or oversized CRL bundle"));}
        crl_freshness(&bundle,&work,Utc::now()).await?;
        crate::atomic_write(&dir.join("crls.pem"),&bundle).await?;
        Ok(())
    }.await;
    let cleanup=tokio::fs::remove_dir_all(&work).await;if result.is_ok(){cleanup?;}result
}

#[cfg(test)]
mod tests {
    use super::*;
    #[tokio::test]
    #[ignore = "requires disposable synthetic CA/CRL qualification material"]
    async fn synthetic_pki_boundaries() {
        let fixture:serde_json::Value=serde_json::from_str(&std::env::var("ZATCA_TRUST_FIXTURE").unwrap()).unwrap();
        let root=PathBuf::from(fixture["root"].as_str().unwrap());
        let cert=tokio::fs::read_to_string(root.join("leaf.pem")).await.unwrap();
        let key=tokio::fs::read_to_string(root.join("key.pem")).await.unwrap();
        for case in fixture["cases"].as_array().unwrap() {
            let name=case["name"].as_str().unwrap();let cache=root.join(name);let work=cache.join("work");
            tokio::fs::create_dir_all(&work).await.unwrap();
            let leaf=if let Some(file)=case["cert"].as_str(){tokio::fs::read_to_string(root.join(file)).await.unwrap()}else{cert.clone()};
            let private=if let Some(file)=case["key"].as_str(){tokio::fs::read_to_string(root.join(file)).await.unwrap()}else{key.clone()};
            let vat=case["vat"].as_str().unwrap_or("300000000000003");
            let result=verify(case["environment"].as_str().unwrap_or("simulation"),vat,&leaf,&private,&cache,&work).await;
            assert_eq!(result.is_ok(),case["allowed"].as_bool().unwrap(),"{name}: {result:?}");
            if let Ok(proof)=result {assert!(proof.valid_until>Utc::now());assert_eq!(proof.certificate_sha256.len(),64);}
            println!("PKI boundary passed: {name}");
        }
        use base64::{engine::general_purpose::STANDARD, Engine as _};
        let leaf=openssl(&["x509","-in",path(&root.join("leaf.pem")).unwrap(),"-outform","DER"]).await.unwrap();
        let original=format!("<Invoice xmlns:ds=\"http://www.w3.org/2000/09/xmldsig#\"><ds:SignedInfo>unchanged</ds:SignedInfo><ds:KeyInfo><ds:X509Data><ds:X509Certificate>{}</ds:X509Certificate></ds:X509Data></ds:KeyInfo></Invoice>",STANDARD.encode(leaf));
        let completed=embed_verified_chain(original.as_bytes(),&root.join("valid/work")).await.unwrap();
        let completed=String::from_utf8(completed).unwrap();
        assert_eq!(completed.matches("<ds:X509Certificate>").count(),3);
        assert!(completed.contains("<ds:SignedInfo>unchanged</ds:SignedInfo>"));
        assert!(embed_verified_chain(b"<Invoice/>",&root.join("valid/work")).await.is_err());
        println!("PKI chain packaging passed: leaf, issuer and root; SignedInfo preserved");
        if std::env::var("ZATCA_TRUST_RUN_SDK").as_deref()==Ok("1") {
            let mut config=crate::EngineConfig::from_env().unwrap();config.artifact_root=root.join("valid");
            let engine=crate::ZatcaComplianceEngine::new(config.clone()).unwrap();
            let business=uuid::Uuid::new_v4().to_string();let profile_id=uuid::Uuid::new_v4().to_string();
            let certificate_reference=engine.secrets.write(&business,&profile_id,"synthetic-certificate","pem",&cert).await.unwrap();
            let private_key_reference=engine.secrets.write(&business,&profile_id,"synthetic-key","pem",&key).await.unwrap();
            let guards=std::sync::atomic::AtomicUsize::new(0);
            let mut icv=0;let mut previous=hex::encode(Sha256::digest(b"0"));
            for profile in ["standard","simplified"] {
                for (kind,code) in [("invoice","388"),("credit_note","381"),("debit_note","383"),("invoice","386")] {
                    let mut canonical=crate::tests::valid_payload();canonical["invoice_profile"]=serde_json::json!(profile);
                    canonical["document_id"]=serde_json::json!(uuid::Uuid::new_v4().to_string());
                    canonical["invoice_kind"]=serde_json::json!(kind);canonical["document_type_code"]=serde_json::json!(code);
                    canonical["seller"]["vat_number"]=serde_json::json!("300000000000003");
                    if profile=="simplified"{canonical["buyer"]=serde_json::Value::Null;}
                    if kind!="invoice"{canonical["previous_invoice_number"]=serde_json::json!("REF-001");canonical["note_reason"]=serde_json::json!("Correction");}
                    icv+=1;
                    let input=crate::ProcessInput{environment:"simulation".into(),orchestration_run_id:uuid::Uuid::new_v4().to_string(),business_id:business.clone(),profile_id:profile_id.clone(),record_id:uuid::Uuid::new_v4().to_string(),snapshot_hash:"synthetic-pki".into(),invoice_profile:profile.into(),invoice_counter_value:icv,previous_invoice_hash:previous.clone(),canonical_payload:canonical,certificate_reference:certificate_reference.clone(),private_key_reference:private_key_reference.clone()};
                    if icv==1 {
                        let rejected=engine.process_with_signing_guard(input.clone(), || async { Err(crate::EngineError::Artifact("synthetic durable intent failure".into())) }).await.unwrap_err();
                        assert!(rejected.to_string().contains("synthetic durable intent failure"));
                        assert!(!config.artifact_root.join("runtime").join(&business).join(&input.record_id).join(&input.orchestration_run_id).join("stamp-candidate.xml").exists());
                        assert!(tokio::fs::read_dir(&config.private_work_root).await.unwrap().next_entry().await.unwrap().is_none());
                        println!("Signing guard rejection blocked SDK signing and cleaned plaintext work files");
                    }
                    let proof=engine.process_with_signing_guard(input, || async { guards.fetch_add(1,std::sync::atomic::Ordering::SeqCst); Ok(()) }).await.unwrap();
                    assert!(proof.signing_trust.is_some());assert_eq!(proof.sdk_validation_status,"passed");
                    let xml=tokio::fs::read_to_string(config.artifact_root.join(proof.signed_xml_artifact_path)).await.unwrap();
                    assert_eq!(xml.matches("<ds:X509Certificate>").count(),3);
                    previous=proof.invoice_hash_sha256_hex;
                    println!("Official SDK + signing trust + full chain passed: {profile}/{kind}/{code}");
                }
            }
            assert_eq!(guards.load(std::sync::atomic::Ordering::SeqCst),8);
        }
    }
}
