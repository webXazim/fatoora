//! Explicitly enabled offline integration tests against the real Java SDK.
//! No database, gateway or taxpayer credentials are used.
use super::*;

#[tokio::test]
#[ignore = "requires the pinned official SDK, Java 11 and disposable sample credentials"]
async fn official_sdk_native_invoice_matrix() {
    let config = EngineConfig::from_env().unwrap();
    assert!(config.artifact_root.starts_with(std::env::temp_dir().join("docs-zatca-sdk-test")), "use a disposable test artifact root");
    let samples = PathBuf::from(std::env::var("ZATCA_SDK_TEST_SAMPLE_DIR").expect("sample directory required"));
    tokio::fs::create_dir_all(&config.artifact_root).await.unwrap();
    let engine = ZatcaComplianceEngine::new(config.clone()).unwrap();
    engine.ready().await.unwrap();
    for environment in ["sandbox", "simulation", "production"] {
        let request = CsrInput {
            business_id:Uuid::new_v4().to_string(),profile_id:Uuid::new_v4().to_string(),
            environment: environment.into(), common_name: "offline-test".into(),
            serial_number: format!("1-TST|2-TST|3-{}", Uuid::new_v4()), organization_identifier: "310000000110003".into(),
            organization_unit_name: "1010000000".into(), organization_name: "Test Seller".into(), country_name: "SA".into(),
            invoice_type: "1100".into(), location_address: "Riyadh".into(), industry_business_category: "Testing".into(),
        };
        if environment=="production" {assert!(engine.generate_csr(request.clone()).await.unwrap_err().to_string().contains("non-exportable"));}
        let csr=engine.generate_csr_sdk_fixture(request).await.unwrap();
        assert!(csr.csr_pem.contains("BEGIN CERTIFICATE REQUEST"));
        assert!(csr.private_key_pem.contains("PRIVATE KEY"));
        let mut work = tokio::fs::read_dir(config.private_work_root.clone()).await.unwrap();
        assert!(work.next_entry().await.unwrap().is_none(), "CSR plaintext work must be removed");
        println!("official SDK: {environment} CSR generated locally");
    }
    let business = Uuid::new_v4().to_string();
    let profile = Uuid::new_v4().to_string();
    let cert = tokio::fs::read_to_string(samples.join("cert.pem")).await.unwrap();
    let key = tokio::fs::read_to_string(samples.join("ec-secp256k1-priv-key.pem")).await.unwrap();
    let certificate_reference = engine.secrets.write(&business, &profile, "test-cert", "txt", &cert).await.unwrap();
    let private_key_reference = engine.secrets.write(&business, &profile, "test-key", "txt", &key).await.unwrap();
    let mut previous_hash = String::new();
    let mut icv = 0;
    let mut last_result = None;
    let mut simplified_signed = None;
    for invoice_profile in ["standard", "simplified"] {
        for (kind, code) in [("invoice", "388"), ("credit_note", "381"), ("debit_note", "383"), ("invoice", "386")] {
            let mut payload = super::tests::valid_payload();
            payload["document_id"] = json!(Uuid::new_v4().to_string());
            payload["invoice_profile"] = json!(invoice_profile);
            payload["invoice_kind"] = json!(kind);
            payload["document_type_code"] = json!(code);
            payload["seller"]["legal_name"] = json!("شركة اختبار & Test Seller");
            if kind != "invoice" {
                payload["previous_invoice_number"] = json!("ORIGINAL-1001");
                payload["note_reason"] = json!("Returned goods / correction");
            }
            if invoice_profile == "simplified" { payload["buyer"] = Value::Null; }
            icv += 1;
            let input = ProcessInput {
                environment: "simulation".into(),
                orchestration_run_id: Uuid::new_v4().to_string(), business_id: business.clone(),
                record_id: Uuid::new_v4().to_string(), profile_id: profile.clone(), snapshot_hash: "test-snapshot".into(),
                invoice_profile: invoice_profile.into(), invoice_counter_value: icv, previous_invoice_hash: previous_hash.clone(),
                canonical_payload: payload, certificate_reference: certificate_reference.clone(), private_key_reference: private_key_reference.clone(),
            };
            let result = engine.process_sdk_fixture(input).await.unwrap_or_else(|e| panic!("{invoice_profile}/{kind}/{code}: {e}"));
            assert_eq!(result.sdk_validation_status, "passed");
            assert_eq!(result.previous_invoice_hash, previous_hash);
            assert_eq!(result.invoice_counter_value, icv);
            let signed = tokio::fs::read(config.artifact_root.join(&result.signed_xml_artifact_path)).await.unwrap();
            let submitted = tokio::fs::read(config.artifact_root.join(&result.submitted_xml_artifact_path)).await.unwrap();
            assert_eq!(signed, submitted);
            if invoice_profile == "simplified" { simplified_signed = Some(String::from_utf8(signed.clone()).unwrap()); }
            assert_eq!(hex::encode(Sha256::digest(&submitted)), result.artifact_sha256);
            verify_signed_xml_identity(&signed, &result.document_uuid, &result.invoice_hash_sha256_base64).unwrap();
            assert!(verify_signed_xml_identity(&signed, &Uuid::new_v4().to_string(), &result.invoice_hash_sha256_base64).is_err());
            assert!(tokio::fs::read_dir(&config.private_work_root).await.unwrap().next_entry().await.unwrap().is_none());
            println!("official SDK: {invoice_profile}/{kind}/{code} passed, ICV={icv}");
            previous_hash = result.invoice_hash_sha256_hex.clone();
            last_result = Some(result);
        }
    }
    for scenario in ["ksa-midnight", "rejected-simplified-resubmission", "fractional-discount", "document-charge", "document-allowance", "zero-rated", "exempt", "outside-scope", "prepayment-applied", "zero-rated-prepayment", "website-payment-unit-supply", "third-party-summary", "simplified-summary", "self-billed", "export", "national-id-exemption"] {
        let mut payload = super::tests::valid_payload();
        payload["document_id"] = json!(Uuid::new_v4().to_string());
        match scenario {
            "ksa-midnight" => {payload["issue_date"]=json!("2026-08-10");payload["issue_datetime"]=json!("2026-08-10T00:01:02+03:00");}
            "rejected-simplified-resubmission" => {
                payload["invoice_profile"]=json!("simplified");payload["buyer"]=Value::Null;
                payload["issue_date"]=json!("2026-08-08");payload["issue_datetime"]=json!("2026-08-10T00:01:02+03:00");
                payload["reporting_origin"]=json!("2026-08-08T12:00:00+03:00");
            }
            "website-payment-unit-supply" => {
                payload["seller"]["vat_number"]=json!("300526831400003");
                payload["metadata"]=json!({"payment_means_code":"42","buyer_reference":"PO-1002"});
                payload["lines"][0]["unit_code"]=json!("MTK");
                payload["supply_date"]=json!("2026-08-10");
            }
            "simplified-summary" => {
                payload["invoice_profile"]=json!("simplified");
                payload["transaction_flags"]=json!({"summary":true});
                payload["supply_date"]=json!("2026-08-01");payload["supply_end_date"]=json!("2026-08-10");
            }
            "third-party-summary" => { payload["transaction_flags"]=json!({"thirdParty":true,"summary":true}); }
            "self-billed" => { payload["transaction_flags"]=json!({"selfBilled":true}); }
            "export" | "national-id-exemption" => {
                payload["lines"][0]["vat_category"]=json!("zero_rated");
                payload["lines"][0]["vat_rate"]=json!("0");
                payload["lines"][0]["tax_amount"]=json!("0.00");
                payload["lines"][0]["gross_amount"]=json!("100.00");
                payload["tax_amount"]=json!("0.00");
                payload["total_amount"]=json!("100.00");
                payload["payable_amount"]=json!("100.00");
                payload["buyer"]["vat_number"]=json!("");
                if scenario=="export" {
                    payload["transaction_flags"]=json!({"export":true});
                    payload["buyer"]["country_code"]=json!("AE");
                    payload["lines"][0]["tax_exemption_reason_code"]=json!("VATEX-SA-33");
                    payload["lines"][0]["tax_exemption_reason"]=json!("Export of services");
                } else {
                    payload["buyer"]["buyer_id_type"]=json!("NAT");
                    payload["buyer"]["buyer_id"]=json!("1234567890");
                    payload["lines"][0]["tax_exemption_reason_code"]=json!("VATEX-SA-EDU");
                    payload["lines"][0]["tax_exemption_reason"]=json!("Private education to citizens");
                }
            }
            "fractional-discount" => {
                payload["lines"][0]["quantity"] = json!("0.333");
                payload["lines"][0]["unit_price"] = json!("300.003");
                payload["lines"][0]["discount_amount"] = json!("9.90");
                payload["lines"][0]["net_amount"] = json!("90.00");
                payload["lines"][0]["tax_amount"] = json!("13.50");
                payload["lines"][0]["gross_amount"] = json!("103.50");
                payload["subtotal_amount"] = json!("90.00");
                payload["tax_amount"] = json!("13.50");
                payload["total_amount"] = json!("103.50");
                payload["payable_amount"] = json!("103.50");
            }
            "document-charge" | "document-allowance" => {
                let charge = scenario == "document-charge";
                payload["document_adjustments"] = json!([{"is_charge":charge, "amount":"10.00", "tax_amount":"1.50", "vat_rate":"15.00", "vat_category":"standard", "reason":"Delivery / discount"}]);
                payload[if charge {"charge_total_amount"} else {"discount_amount"}] = json!("10.00");
                payload["tax_amount"] = json!(if charge {"16.50"} else {"13.50"});
                payload["total_amount"] = json!(if charge {"126.50"} else {"103.50"});
                payload["payable_amount"] = payload["total_amount"].clone();
            }
            "zero-rated" | "exempt" | "outside-scope" | "zero-rated-prepayment" => {
                let (category, code, reason) = match scenario {
                    "zero-rated" | "zero-rated-prepayment" => ("zero_rated", "VATEX-SA-33", "Export of services"),
                    "exempt" => ("exempt", "VATEX-SA-30", "Real estate transactions mentioned in Article 30 of the VAT Regulations"),
                    _ => ("out_of_scope", "VATEX-SA-OOS", "Outside scope of VAT"),
                };
                payload["lines"][0]["vat_category"] = json!(category);
                payload["lines"][0]["vat_rate"] = json!("0.00");
                payload["lines"][0]["tax_exemption_reason_code"] = json!(code);
                payload["lines"][0]["tax_exemption_reason"] = json!(reason);
                payload["lines"][0]["tax_amount"] = json!("0.00");
                payload["lines"][0]["gross_amount"] = json!("100.00");
                payload["tax_amount"] = json!("0.00");
                payload["total_amount"] = json!("100.00");
                payload["payable_amount"] = json!("100.00");
                if scenario == "zero-rated-prepayment" {
                    payload["prepayment_references"] = json!([{"document_number":"ADVANCE-1002", "document_type_code":"386", "issue_date":"2026-08-01", "issue_time":"12:00:00Z", "vat_category":category, "vat_rate":"0.00", "tax_exemption_reason_code":code, "tax_exemption_reason":reason, "taxable_applied":"20.00", "vat_applied":"0.00", "amount_applied":"20.00"}]);
                    payload["prepaid_amount"] = json!("20.00");
                    payload["payable_amount"] = json!("80.00");
                }
            }
            "prepayment-applied" => {
                payload["prepayment_references"] = json!([{"document_number":"ADVANCE-1001", "document_type_code":"386", "issue_date":"2026-08-01", "issue_time":"12:00:00Z", "vat_category":"standard", "vat_rate":"15.00", "taxable_applied":"20.00", "vat_applied":"3.00", "amount_applied":"23.00"}]);
                payload["prepaid_amount"] = json!("23.00");
                payload["payable_amount"] = json!("92.00");
            }
            _ => unreachable!(),
        }
        icv += 1;
        let result = engine.process_sdk_fixture(ProcessInput {
                environment: "simulation".into(),
            orchestration_run_id: Uuid::new_v4().to_string(), business_id: business.clone(), record_id: Uuid::new_v4().to_string(),
            profile_id: profile.clone(), snapshot_hash: "test-snapshot".into(), invoice_profile: if matches!(scenario,"rejected-simplified-resubmission"|"simplified-summary"){"simplified".into()}else{"standard".into()},
            invoice_counter_value: icv, previous_invoice_hash: previous_hash.clone(), canonical_payload: payload,
            certificate_reference: certificate_reference.clone(), private_key_reference: private_key_reference.clone(),
        }).await.unwrap_or_else(|e| panic!("{scenario}: {e}"));
        previous_hash = result.invoice_hash_sha256_hex.clone();
        last_result = Some(result);
        println!("official SDK: {scenario} passed, ICV={icv}");
    }
    // Exercise the SDK's actual failure output (often exit code zero), not a
    // fake Java executable or a mocked validator.
    let result = last_result.unwrap();
    let signed = tokio::fs::read_to_string(config.artifact_root.join(result.signed_xml_artifact_path)).await.unwrap();
    let work = config.artifact_root.join("negative-sdk");
    tokio::fs::create_dir_all(&work).await.unwrap();
    let cfg = engine.write_sdk_config(&work, &cert, &key, &signed).await.unwrap();
    let tampered = work.join("tampered.xml");
    let modified = signed.replace(&result.document_uuid, &Uuid::new_v4().to_string());
    assert_ne!(signed, modified);
    // The SDK does not check a standard invoice's supplier signature in the
    // same way as a simplified invoice. Our identity/artifact gates apply to
    // both profiles independently of that SDK scope.
    assert!(verify_signed_xml_identity(modified.as_bytes(), &result.document_uuid, &result.invoice_hash_sha256_base64).is_err());
    println!("native identity gate: tampered standard invoice UUID rejected");
    let simplified = simplified_signed.unwrap();
    let original_uuid = extract_signed_values(simplified.as_bytes()).unwrap().uuid;
    tokio::fs::write(&tampered, simplified.replace(&original_uuid, &Uuid::new_v4().to_string())).await.unwrap();
    assert!(matches!(engine.run_sdk(&cfg, &["-invoice", path_str(&tampered).unwrap(), "-validate"]).await, Err(EngineError::Sdk(_))));
    println!("official SDK: tampered simplified signed XML rejected");

    // A signing failure must not leave its plaintext key/SDK work directory.
    let bad_key = engine.secrets.write(&business, &profile, "bad-test-key", "txt", "not-a-private-key").await.unwrap();
    let run = Uuid::new_v4().to_string();
    let failure = engine.process_sdk_fixture(ProcessInput {
                environment: "simulation".into(),
        orchestration_run_id: run.clone(), business_id: business, record_id: Uuid::new_v4().to_string(), profile_id: profile,
        snapshot_hash: "test-snapshot".into(), invoice_profile: "standard".into(), invoice_counter_value: icv + 1,
        previous_invoice_hash: previous_hash, canonical_payload: super::tests::valid_payload(),
        certificate_reference, private_key_reference: bad_key,
    }).await;
    assert!(failure.is_err());
    assert!(tokio::fs::read_dir(&config.private_work_root).await.unwrap().next_entry().await.unwrap().is_none());
    println!("official SDK: invalid signing key rejected and plaintext work removed");
}
