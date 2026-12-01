//! Customer tax output is a projection of the immutable invoice, never live masters.
use super::*;
use docgen_zatca_evidence::FrozenOutput;

pub(super) fn apply(source: &mut RenderSource, frozen: &FrozenOutput) -> Result<(), RenderError> {
    let p = &frozen.canonical;
    let string = |key: &str| p[key].as_str().unwrap_or("").to_owned();
    let number = |key: &str| {
        p[key]
            .as_str()
            .unwrap_or("0")
            .parse::<rust_decimal::Decimal>()
            .map_err(|_| RenderError::Invalid(format!("invalid frozen {key}")))
    };
    source.title = frozen.title.clone();
    source.document_number = string("document_number");
    source.issue_date = NaiveDate::parse_from_str(&string("issue_date"), "%Y-%m-%d").ok();
    source.due_date = p["due_date"]
        .as_str()
        .and_then(|v| NaiveDate::parse_from_str(v, "%Y-%m-%d").ok());
    source.currency = string("currency_code");
    source.subtotal_amount = number("subtotal_amount")?;
    source.discount_amount = number("discount_amount")?;
    source.tax_amount = number("tax_amount")?;
    source.total_amount = number("total_amount")?;
    source.business_name = p["seller"]["name"].as_str().unwrap_or("").into();
    source.business_legal_name = p["seller"]["legal_name"].as_str().unwrap_or("").into();
    source.business_vat_number = p["seller"]["vat_number"].as_str().unwrap_or("").into();
    source.business_cr_number = p["seller"]["commercial_registration_number"]
        .as_str()
        .unwrap_or("")
        .into();
    source.business_metadata = json!({});
    let seller = &p["seller"];
    let buyer = &p["buyer"];
    let field = |party: &Value, key: &str| Some(party[key].as_str().unwrap_or("").to_owned());
    source.seller_name = field(seller, "name");
    source.seller_legal_name = field(seller, "legal_name");
    source.seller_name_ar = field(seller, "name_ar");
    source.seller_legal_name_ar = field(seller, "legal_name_ar");
    source.seller_vat = field(seller, "vat_number");
    source.seller_cr = field(seller, "commercial_registration_number");
    source.seller_address = Some(address(seller));
    source.seller_city = Some(bilingual(seller, "city"));
    source.seller_postal_code = field(seller, "postal_code");
    source.seller_country = Some(country(seller));
    source.seller_email = field(seller, "email");
    source.seller_phone = field(seller, "phone");
    source.buyer_name = Some(
        ["legal_name", "name"]
            .iter()
            .find_map(|k| buyer[k].as_str().filter(|v| !v.trim().is_empty()))
            .unwrap_or("")
            .into(),
    );
    source.buyer_name_ar = Some(
        ["legal_name_ar", "name_ar"]
            .iter()
            .find_map(|k| buyer[k].as_str().filter(|v| !v.trim().is_empty()))
            .unwrap_or("")
            .into(),
    );
    source.buyer_vat = field(buyer, "vat_number");
    source.buyer_cr = field(buyer, "commercial_registration_number");
    source.buyer_address = Some(address(buyer));
    source.buyer_city = Some(bilingual(buyer, "city"));
    source.buyer_postal_code = field(buyer, "postal_code");
    source.buyer_country = Some(country(buyer));
    source.buyer_email = field(buyer, "email");
    source.buyer_phone = field(buyer, "phone");
    let mut payload = frozen
        .presentation_payload
        .as_object()
        .cloned()
        .unwrap_or_default();
    // Required fields cannot be hidden/relabelled by current editor output preferences.
    for key in [
        "seller",
        "buyer",
        "issuer",
        "customer",
        "amount_in_words",
        "total_in_words",
        "amount_words",
    ] {
        payload.remove(key);
    }
    payload.insert("items".into(),Value::Array(p["lines"].as_array().unwrap_or(&Vec::new()).iter().map(|line|json!({
        "description":bilingual(line,"description"),"quantity":line["quantity"],"unit_price":line["unit_price"],
        "taxable_amount":line["net_amount"],"tax_amount":line["tax_amount"],"net_amount":line["gross_amount"],
        "vat_rate":line["vat_rate"],"discount_amount":line["discount_amount"],"unit_code":line["unit_code"],
    })).collect()));
    payload.insert("_phase2_canonical".into(),p.clone());
    for key in ["supply_date","supply_end_date"]{payload.insert(key.into(),p[key].clone());}
    payload.insert("reference_invoice_number".into(),p["previous_invoice_number"].clone());
    payload.insert("reason".into(),p["note_reason"].clone());
    source.input_payload = Value::Object(payload.clone());
    source.normalized_payload = Value::Object(payload);
    source.metadata = frozen.frozen_metadata.clone();
    source.metadata["phase2_frozen_issue_datetime"] = p["issue_datetime"].clone();
    source.metadata["phase2_environment"] = json!(frozen.environment);
    source.ui_state = json!({"includeAcceptance":false});
    source.zatca_qr = Some(frozen.qr_base64.clone());
    source.invoice_profile=Some(frozen.invoice_profile.clone());
    source.outstanding_amount=source.total_amount;
    source.official_xml_hash = Some(frozen.invoice_hash.clone());
    docgen_zatca_evidence::validate_customer_content(&frozen.canonical, &frozen.invoice_profile)
        .map_err(|e| RenderError::Invalid(e.to_string()))?;
    Ok(())
}

pub(super) fn decorate(model:&mut PresentationModel){
    let p=&model.payload["_phase2_canonical"];
    if p.is_null(){return;}
    if model.definition_code=="vat_invoice" {
        let self_billed=p.pointer("/transaction_flags/selfBilled").and_then(Value::as_bool)==Some(true);
        let prepayment=p["document_type_code"]=="386";
        let (title,ar)=if self_billed {("Self-billed Tax Invoice","فاتورة ضريبية بالفوترة الذاتية")}
            else if model.invoice_profile=="simplified" {if prepayment{("Simplified Prepayment Tax Invoice","فاتورة ضريبية مبسطة لدفعة مقدمة")}else{("Simplified Tax Invoice","فاتورة ضريبية مبسطة")}}
            else if prepayment {("Prepayment Tax Invoice","فاتورة ضريبية لدفعة مقدمة")}else{("Tax Invoice","فاتورة ضريبية")};
        model.title=title.into();model.title_ar=ar.into();
    }
    // Totals for all output formats come from the frozen legal amounts.
    let decimal=|key:&str|p[key].as_str().and_then(|v|v.parse::<rust_decimal::Decimal>().ok()).unwrap_or_default();
    let exclusive=decimal("subtotal_amount")-decimal("discount_amount")+decimal("charge_total_amount");
    model.totals=vec![("Subtotal".into(),money(decimal("subtotal_amount"),&model.currency)),("VAT / Tax".into(),money(decimal("tax_amount"),&model.currency)),("Total excluding VAT".into(),money(exclusive,&model.currency)),("Gross Total".into(),money(decimal("total_amount"),&model.currency)),("Total".into(),money(decimal("total_amount"),&model.currency))];
    if decimal("prepaid_amount")>rust_decimal::Decimal::ZERO {model.totals.push(("Prepaid amount".into(),money(decimal("prepaid_amount"),&model.currency)));model.totals.push(("Amount due".into(),money(decimal("payable_amount"),&model.currency)));}
    let mut reasons=std::collections::BTreeSet::new();
    for item in p["lines"].as_array().into_iter().flatten().chain(p["document_adjustments"].as_array().into_iter().flatten()) {
        if let Some(reason)=item["tax_exemption_reason"].as_str().filter(|v|!v.trim().is_empty()){reasons.insert(reason.to_owned());}
    }
    for reason in reasons{model.notes.push(format!("VAT exemption / سبب الإعفاء: {reason}"));}
}

pub(super) fn totals_html(model:&PresentationModel)->Option<String>{
    let p=&model.payload["_phase2_canonical"];if p.is_null(){return None;}
    let d=|key:&str|p[key].as_str().and_then(|v|v.parse::<rust_decimal::Decimal>().ok()).unwrap_or_default();
    let mut rows=vec![("Line net total","إجمالي البنود",d("subtotal_amount"))];
    if !d("discount_amount").is_zero(){rows.push(("Document allowances","الخصومات",-d("discount_amount")));}
    if !d("charge_total_amount").is_zero(){rows.push(("Document charges","الرسوم الإضافية",d("charge_total_amount")));}
    rows.extend([("Total excluding VAT","الإجمالي دون الضريبة",d("subtotal_amount")-d("discount_amount")+d("charge_total_amount")),("VAT","ضريبة القيمة المضافة",d("tax_amount")),("Total including VAT","الإجمالي شامل الضريبة",d("total_amount"))]);
    if d("prepaid_amount")>rust_decimal::Decimal::ZERO {rows.push(("Prepaid amount (-)","المبلغ المدفوع مقدماً",d("prepaid_amount")));rows.push(("Amount due","المبلغ المستحق",d("payable_amount")));}
    Some(rows.into_iter().map(|(label,ar,value)|format!("<tr class=\"summary-row\"><td colspan=\"6\" class=\"summary-label\">{} / <span dir=\"rtl\">{}</span></td><td class=\"right\">{}</td></tr>",esc(label),esc(ar),esc(&money(value,&model.currency)))).collect())
}

pub(super) fn prepayment_html(model:&PresentationModel)->String{
    let refs=model.payload["_phase2_canonical"]["prepayment_references"].as_array();
    let Some(refs)=refs.filter(|v|!v.is_empty()) else{return String::new();};
    let rows=refs.iter().map(|r|format!("<tr><td>{}</td><td>{}</td><td>{}</td><td>{}</td><td>{}</td></tr>",esc(r["document_number"].as_str().unwrap_or("")),esc(r["issue_date"].as_str().unwrap_or("")),esc(r["taxable_applied"].as_str().unwrap_or("")),esc(r["vat_applied"].as_str().unwrap_or("")),esc(r["amount_applied"].as_str().unwrap_or("")))).collect::<String>();
    format!("<section class=\"notes\"><h3>Applied prepayments / الدفعات المقدمة ({})</h3><table class=\"tax-table\"><tr><th>Invoice / الفاتورة</th><th>Date / التاريخ</th><th>Taxable / الخاضع للضريبة</th><th>VAT / الضريبة</th><th>Applied / المستخدم</th></tr>{rows}</table></section>",esc(&model.currency))
}

pub(super) fn metadata_height(model:&PresentationModel)->f32{
    let rows=4+usize::from(model.payload["supply_date"].as_str().is_some_and(|v|!v.is_empty()))+usize::from(model.payload["supply_end_date"].as_str().is_some_and(|v|!v.is_empty()));
    (rows as f32*9.0+3.0).max(50.0)
}

fn bilingual(p: &Value, key: &str) -> String {
    let primary = p[key].as_str().unwrap_or("").trim();
    let ar = p[format!("{key}_ar")].as_str().unwrap_or("").trim();
    if ar.is_empty() || primary == ar {
        primary.into()
    } else {
        format!("{primary}\n{ar}")
    }
}
fn address(p: &Value) -> String {
    [
        bilingual(p, "address"),
        p["building_number"].as_str().unwrap_or("").into(),
        bilingual(p, "district"),
    ]
    .into_iter()
    .filter(|v| !v.trim().is_empty())
    .collect::<Vec<_>>()
    .join(" · ")
}
fn country(p: &Value) -> String {
    match p["country_code"].as_str().unwrap_or("") {
        "SA" => "المملكة العربية السعودية / Saudi Arabia".into(),
        v => v.into(),
    }
}

pub(super) fn seller_extra_html(party: &PartyView) -> String {
    if party.cr.is_empty() {
        String::new()
    } else {
        format!(
            "<div>CR / <span dir=\"rtl\">السجل التجاري</span>: {}</div>",
            esc(&party.cr)
        )
    }
}
pub(super) fn buyer_html(party: &PartyView) -> String {
    let mut html = tax_buyer_html(party);
    if !party.cr.is_empty() {
        html.push_str(&format!(
            "<div class=\"buyer-line\">CR / <span dir=\"rtl\">السجل التجاري</span>: {}</div>",
            esc(&party.cr)
        ));
    }
    let address = [
        party.address.as_str(),
        party.city.as_str(),
        party.postal_code.as_str(),
        party.country.as_str(),
    ]
    .into_iter()
    .filter(|v| !v.trim().is_empty())
    .collect::<Vec<_>>()
    .join(", ");
    if !address.is_empty() {
        html.push_str(&format!(
            "<div class=\"buyer-line\" dir=\"auto\">{}</div>",
            esc(&address)
        ));
    }
    html
}

#[cfg(test)]
mod tests {
    use super::*;
    pub(super) fn frozen() -> FrozenOutput {
        let seller = json!({"name":"Frozen Seller","legal_name":"Frozen Seller Ltd","legal_name_ar":"شركة البائع", "vat_number":"300000000000003","commercial_registration_number":"1010000000","address":"شارع الملك","building_number":"1234","district":"العليا","city":"الرياض","country_code":"SA","postal_code":"12345"});
        let mut source = fixture_invoice_113_source();
        source.id = Uuid::new_v4();
        let canonical = json!({"document_id":source.id,"document_number":"INV/001","issue_date":"2026-11-02","issue_datetime":"2026-11-02T00:01:02+03:00","currency_code":"SAR","seller":seller,"buyer":{"name":"Frozen Buyer","name_ar":"شركة المشتري","address":"شارع الأمير","city":"الرياض","country_code":"SA","vat_number":"311111111111113"},"subtotal_amount":"100.00","discount_amount":"0.00","tax_amount":"15.00","total_amount":"115.00","payable_amount":"115.00","lines":[{"description":"Consulting","description_ar":"خدمات استشارية","quantity":"1","unit_price":"100.00","net_amount":"100.00","tax_amount":"15.00","gross_amount":"115.00","vat_rate":"15","discount_amount":"0","unit_code":"C62"}]});
        FrozenOutput {
            document_id: source.id,
            record_id: Uuid::new_v4(),
            environment: "simulation".into(),
            document_status: "issued".into(),
            invoice_profile: "standard".into(),
            compliance_status: "phase2_accepted".into(),
            canonical,
            canonical_payload_hash: "canonical".into(),
            snapshot_hash: "snapshot".into(),
            presentation_payload: json!({"items":[],"amount_in_words":"WRONG LIVE WORDS"}),
            frozen_metadata: json!({}),
            title: "Frozen tax invoice".into(),
            signed_xml: String::new(),
            signed_xml_artifact_path: String::new(),
            cleared_xml: String::new(),
            cleared_xml_artifact_path: String::new(),
            invoice_hash: "invoicehash".into(),
            qr_base64: phase1_qr_payload(
                "Frozen Seller",
                "300000000000003",
                "2026-11-02T00:01:02+03:00",
                "115.00",
                "15.00",
            )
            .unwrap(),
            sdk_validation_status: "passed".into(),
            sdk_validated_at: Some(Utc::now()),
            is_immutable: true,
            compliance_only: false,
        }
    }
    #[test]
    fn regenerated_model_uses_frozen_legal_values_amounts_timestamp_and_qr() {
        let mut source = fixture_invoice_113_source();
        source.document_mode = "zatca_phase2_sandbox".into();
        let frozen = frozen();
        apply(&mut source, &frozen).unwrap();
        let model = build_model(&source, "https://docs.example", &OutputSpec::standard());
        assert_eq!(model.number, "INV/001");
        assert_eq!(model.seller.name, "Frozen Seller Ltd");
        assert_eq!(model.seller.name_ar, "شركة البائع");
        assert_eq!(model.buyer.name, "Frozen Buyer");
        assert!(model.lines[0].description.contains("خدمات استشارية"));
        assert_eq!(model.issue_datetime, "2026-11-02T00:01:02+03:00");
        assert_eq!(model.zatca_qr_payload, frozen.qr_base64);
        assert_eq!(source.total_amount, rust_decimal::Decimal::from(115));
        assert!(!model.amount_in_words.contains("WRONG"));
        assert!(!model.seller.address.contains("Tabuk"));
        let output=OutputSpec::standard();
        let html=render_tax_document_html(&model,&output,&TaxTextMetrics::fallback());
        assert!(html.contains("TEST COPY"));
        source.document_mode="zatca_phase2_production".into();
        let production=build_model(&source,"https://docs.example",&output);
        assert!(!render_tax_document_html(&production,&output,&TaxTextMetrics::fallback()).contains("TEST COPY"));
    }
    #[test]
    fn legal_customer_fields_cover_prepayment_exemption_self_billing_and_summary() {
        let mut frozen=frozen();
        frozen.canonical["transaction_flags"]=json!({"selfBilled":true});
        frozen.canonical["prepaid_amount"]=json!("23.00");frozen.canonical["payable_amount"]=json!("92.00");
        frozen.canonical["prepayment_references"]=json!([{"document_number":"ADV-001","issue_date":"2026-10-01","taxable_applied":"20.00","vat_applied":"3.00","amount_applied":"23.00"}]);
        frozen.canonical["lines"][0]["tax_exemption_reason"]=json!("Explicit exemption reason / سبب الإعفاء");
        frozen.canonical["supply_date"]=json!("2026-10-01");frozen.canonical["supply_end_date"]=json!("2026-10-31");
        let mut source=fixture_invoice_113_source();source.document_mode="zatca_phase2_sandbox".into();
        apply(&mut source,&frozen).unwrap();let model=build_model(&source,"https://docs.example",&OutputSpec::standard());
        let html=render_tax_document_html(&model,&OutputSpec::standard(),&TaxTextMetrics::fallback()).replace("&nbsp;"," ");
        let html=format!("{html}{}",tax_metadata_html(&model));
        for value in ["Self-billed Tax Invoice","Prepaid amount","23.00","Amount due","92.00","ADV-001","20.00","3.00","Explicit exemption reason","2026-10-01","2026-10-31"]{assert!(html.contains(value),"missing {value}");}
        frozen.invoice_profile="simplified".into();frozen.canonical["transaction_flags"]=json!({"summary":true});
        apply(&mut source,&frozen).unwrap();let model=build_model(&source,"https://docs.example",&OutputSpec::standard());
        let html=render_tax_document_html(&model,&OutputSpec::standard(),&TaxTextMetrics::fallback()).replace("&nbsp;"," ");
        assert!(html.contains("Simplified Tax Invoice"));assert!(html.contains("inclusive of VAT"));
    }
    #[test]
    fn missing_arabic_content_blocks_customer_output_without_making_up_translations() {
        let mut f = frozen();
        f.canonical["lines"][0]["description_ar"] = json!("");
        assert!(apply(&mut fixture_invoice_113_source(), &f)
            .unwrap_err()
            .to_string()
            .contains("Arabic"));
    }
    #[test]
    #[ignore = "visual Arabic Phase 2 qualification fixture"]
    fn render_arabic_phase2_fixture() {
        let mut source = fixture_invoice_113_source();
        source.document_mode = "zatca_phase2_sandbox".into();
        let mut frozen=frozen();
        match std::env::var("DOCGEN_FIXTURE_VARIANT").as_deref() {
            Ok("prepayment")=>{frozen.canonical["prepaid_amount"]=json!("23.00");frozen.canonical["payable_amount"]=json!("92.00");frozen.canonical["prepayment_references"]=json!([{"document_number":"ADV-001","issue_date":"2026-10-01","taxable_applied":"20.00","vat_applied":"3.00","amount_applied":"23.00"}]);}
            Ok("summary")=>{frozen.invoice_profile="simplified".into();frozen.canonical["transaction_flags"]=json!({"summary":true});frozen.canonical["supply_date"]=json!("2026-10-01");frozen.canonical["supply_end_date"]=json!("2026-10-31");}
            Ok("self-billed")=>{frozen.canonical["transaction_flags"]=json!({"selfBilled":true});}
            Ok("long")=>{let item=frozen.canonical["lines"][0].clone();frozen.canonical["lines"]=json!((0..45).map(|_|item.clone()).collect::<Vec<_>>());frozen.canonical["subtotal_amount"]=json!("4500.00");frozen.canonical["tax_amount"]=json!("675.00");frozen.canonical["total_amount"]=json!("5175.00");frozen.canonical["payable_amount"]=json!("5175.00");}
            _=>{}
        }
        apply(&mut source, &frozen).unwrap();
        let model = build_model(&source, "https://docs.example", &OutputSpec::standard());
        let read = |key: &str| std::fs::read(std::env::var(key).expect(key)).unwrap();
        let pdf = render_pdf(
            &model,
            read("DOCGEN_FIXTURE_FONT_REGULAR"),
            read("DOCGEN_FIXTURE_FONT_BOLD"),
            read("DOCGEN_FIXTURE_FONT_ARABIC"),
            read("DOCGEN_FIXTURE_FONT_ARABIC_BOLD"),
            &OutputSpec::standard(),
            None,
        )
        .unwrap();
        std::fs::write(
            std::env::var("DOCGEN_FIXTURE_PDF").expect("DOCGEN_FIXTURE_PDF"),
            pdf,
        )
        .unwrap();
    }
}
