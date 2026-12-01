//! Live local token + actual SDK qualification, never a government request.
use super::*;

#[tokio::test]
#[ignore="requires disposable Linux PKCS#11 token, synthetic CA/CRLs and the pinned SDK"]
async fn non_exportable_sdk_pipeline() {
    let fixture:Value=serde_json::from_str(&std::env::var("ZATCA_TRUST_FIXTURE").unwrap()).unwrap();
    let root=PathBuf::from(fixture["root"].as_str().unwrap());
    let config=EngineConfig::from_env().unwrap();assert_eq!(config.signer_backend,"pkcs11");
    let engine=ZatcaComplianceEngine::new(config.clone()).unwrap();engine.ready().await.unwrap();
    let business=Uuid::new_v4().to_string();let profile_id=Uuid::new_v4().to_string();
    let mut simulation_key=None;
    for environment in ["sandbox","simulation","production"] {
        let csr=engine.generate_csr(CsrInput {business_id:business.clone(),profile_id:profile_id.clone(),environment:environment.into(),common_name:"Token EGS".into(),serial_number:"1-CS|2-Docs|3-PKCS11-test".into(),organization_identifier:"300000000000003".into(),organization_unit_name:"Riyadh".into(),organization_name:"Synthetic Seller".into(),country_name:"SA".into(),invoice_type:"1100".into(),location_address:"Riyadh".into(),industry_business_category:"Testing".into()}).await.unwrap();
        assert!(csr.private_key_pem.starts_with("pkcs11:v1:"));assert!(!csr.private_key_pem.contains("PRIVATE KEY"));
        assert!(csr.key_protection.as_ref().is_some_and(pkcs11::proof_is_valid));
        let file=root.join(format!("{environment}.csr.pem"));tokio::fs::write(&file,&csr.csr_pem).await.unwrap();
        trust::openssl(&["req","-in",path_str(&file).unwrap(),"-noout","-verify"]).await.unwrap();
        let info=String::from_utf8(trust::openssl(&["req","-in",path_str(&file).unwrap(),"-noout","-text"]).await.unwrap()).unwrap();
        let template=match environment {"sandbox"=>"TSTZATCA-Code-Signing","simulation"=>"PREZATCA-Code-Signing",_=>"ZATCA-Code-Signing"};assert!(info.contains(template));
        if environment=="simulation" {simulation_key=Some(csr.private_key_pem);}
        println!("Token CSR proof passed: {environment}; private export rejected");
    }
    let extensions=root.join("leaf-extensions.cnf");tokio::fs::write(&extensions,b"basicConstraints=critical,CA:FALSE\nkeyUsage=critical,digitalSignature,nonRepudiation\n").await.unwrap();
    let certificate_path=root.join("token-leaf.pem");
    trust::openssl(&["x509","-req","-in",path_str(&root.join("simulation.csr.pem")).unwrap(),"-CA",path_str(&root.join("trust/simulation/issuers.pem")).unwrap(),"-CAkey",path_str(&root.join("test-issuer-key.pem")).unwrap(),"-set_serial","3","-days","10","-copy_extensions","copyall","-extfile",path_str(&extensions).unwrap(),"-out",path_str(&certificate_path).unwrap()]).await.unwrap();
    let certificate=tokio::fs::read_to_string(certificate_path).await.unwrap();
    let certificate_reference=engine.secrets.write(&business,&profile_id,"token-certificate","pem",&certificate).await.unwrap();
    let simulation_key=simulation_key.unwrap();
    if let Ok(path)=std::env::var("ZATCA_TOKEN_QA_PUBLIC_BINDING") {
        tokio::fs::write(path,serde_json::to_vec(&json!({"key_reference":simulation_key,"certificate_pem":certificate})).unwrap()).await.unwrap();
    }
    engine.verify_restored_token_key(&simulation_key,"simulation",&business,&profile_id,Some(&certificate)).await.unwrap();
    let wrong_certificate=tokio::fs::read_to_string(root.join("leaf.pem")).await.unwrap();
    assert!(engine.verify_restored_token_key(&simulation_key,"simulation",&business,&profile_id,Some(&wrong_certificate)).await.is_err());
    let key_reference=engine.secrets.write(&business,&profile_id,"token-handle","txt",&simulation_key).await.unwrap();
    let mut icv=0;let mut previous=String::new();
    for profile in ["standard","simplified"] {
        for (kind,code) in [("invoice","388"),("credit_note","381"),("debit_note","383"),("invoice","386")] {
            let mut canonical=tests::valid_payload();canonical["invoice_profile"]=json!(profile);canonical["document_id"]=json!(Uuid::new_v4().to_string());
            canonical["invoice_kind"]=json!(kind);canonical["document_type_code"]=json!(code);canonical["seller"]["vat_number"]=json!("300000000000003");
            if profile=="simplified" {canonical["buyer"]=Value::Null;}
            if kind!="invoice" {canonical["previous_invoice_number"]=json!("REF-001");canonical["note_reason"]=json!("Correction");}
            icv+=1;
            let input=ProcessInput {environment:"simulation".into(),orchestration_run_id:Uuid::new_v4().to_string(),business_id:business.clone(),profile_id:profile_id.clone(),record_id:Uuid::new_v4().to_string(),snapshot_hash:"token-fixture".into(),invoice_profile:profile.into(),invoice_counter_value:icv,previous_invoice_hash:previous.clone(),canonical_payload:canonical,certificate_reference:certificate_reference.clone(),private_key_reference:key_reference.clone()};
            let result=engine.process(input.clone()).await.unwrap();
            assert!(result.signing_trust.as_ref().unwrap().non_exportable_key());assert_eq!(result.sdk_validation_status,"passed");
            let signed=config.artifact_root.join(&result.signed_xml_artifact_path);let bytes=tokio::fs::read_to_string(&signed).await.unwrap();assert!(!bytes.contains("PRIVATE KEY"));
            let candidate=signed.parent().unwrap().join("stamp-candidate.xml");assert_eq!(tokio::fs::read(candidate).await.unwrap(),bytes.as_bytes());
            assert!(tokio::fs::read_dir(&config.private_work_root).await.unwrap().next_entry().await.unwrap().is_none());
            previous=result.invoice_hash_sha256_hex;
            if icv==1 {let mut wrong_unit=input;wrong_unit.business_id=Uuid::new_v4().to_string();assert!(engine.process(wrong_unit).await.is_err());}
            println!("PKCS11 + trust + SDK + durable candidate passed: {profile}/{kind}/{code}");
        }
    }
    assert!(!config.artifact_root.join("runtime-work").exists());
}
