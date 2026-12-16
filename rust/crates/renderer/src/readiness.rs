//! Draft saving remains permissive; business output requires usable content.
use super::*;
use rust_decimal::Decimal;
fn text(map: &Value, key: &str) -> String {
    map.get(key)
        .and_then(value_scalar_text)
        .unwrap_or_default()
        .trim()
        .to_owned()
}
fn amount(map: &Value, keys: &[&str]) -> Option<Decimal> {
    map.as_object().and_then(|map| decimal_value_any(map, keys))
}
fn rows<'a>(map: &'a Value, key: &str) -> &'a [Value] {
    map.get(key)
        .and_then(Value::as_array)
        .map(Vec::as_slice)
        .unwrap_or_default()
}
fn date(value: &str) -> bool {
    NaiveDate::parse_from_str(value, "%Y-%m-%d").is_ok()
}
fn positive(value: Option<Decimal>) -> bool {
    value.is_some_and(|v| v > Decimal::ZERO)
}
fn nonnegative(value: Option<Decimal>) -> bool {
    value.is_some_and(|v| v >= Decimal::ZERO)
}

pub(super) fn validate(source: &RenderSource, preview_only: bool) -> Result<(), RenderError> {
    // Retained Phase 2 and universal schema validation own their output lanes.
    if source.document_mode != "general"
        || !matches!(
            source.definition_code.as_str(),
            "vat_invoice"
                | "quotation"
                | "proforma_invoice"
                | "purchase_order"
                | "delivery_note"
                | "receipt_voucher"
                | "payment_voucher"
                | "credit_note"
                | "debit_note"
                | "service_agreement"
        )
    {
        return Ok(());
    }
    error(source, preview_only).map_or(Ok(()), |message| Err(RenderError::Invalid(message)))
}
fn error(source: &RenderSource, preview_only: bool) -> Option<String> {
    let kind = source.definition_code.as_str();
    let p = &source.input_payload;
    let fail = |message: &str| Some(message.to_owned());
    if source.document_number.trim().is_empty() && !(preview_only && is_tax_document_family(kind)) {
        return fail("Save the document to assign its number before creating output.");
    }
    let Some(issue) = source.issue_date else {
        return fail("Enter a valid document date.");
    };
    if source.currency.len() != 3 || !source.currency.chars().all(|c| c.is_ascii_uppercase()) {
        return fail("Select a valid currency.");
    }
    let supplier = matches!(kind, "purchase_order" | "payment_voucher");
    let name = if supplier {
        source
            .seller_legal_name
            .as_deref()
            .filter(|value| !value.trim().is_empty())
            .or(source.seller_name.as_deref())
    } else {
        source.buyer_name.as_deref()
    };
    if source.invoice_profile.as_deref() != Some("simplified") && name.is_none_or(|value| value.trim().is_empty()) {
        return fail(if supplier {
            "Select a supplier / payee before creating output."
        } else {
            "Select a customer / client before creating output."
        });
    }
    if !is_tax_document_family(kind) {
        let issuer = if supplier { source.buyer_name.as_deref() }
            else { source.seller_legal_name.as_deref().filter(|v| !v.trim().is_empty()).or(source.seller_name.as_deref()) };
        if issuer.is_none_or(|name| name.trim().is_empty()) && source.business_legal_name.trim().is_empty() {
            return fail("Select the issuing legal entity or complete the business legal name before creating output.");
        }
    }
    if source.due_date.is_some_and(|date| date < issue) {
        return fail("The due date must be on or after the document date.");
    }
    for key in ["valid_until", "requested_delivery"] {
        let value = text(p, key);
        if !value.is_empty()
            && NaiveDate::parse_from_str(&value, "%Y-%m-%d").map_or(true, |d| d < issue)
        {
            return fail("Validity and delivery dates must be on or after the document date.");
        }
    }
    if matches!(kind, "quotation" | "proforma_invoice") && !date(&text(p, "valid_until")) {
        return fail("Enter a valid quotation / proforma validity date.");
    }
    if kind == "quotation" && text(p, "subject").is_empty() {
        return fail("Enter the quotation subject.");
    }
    if kind == "purchase_order" && !date(&text(p, "requested_delivery")) {
        return fail("Enter the requested delivery date.");
    }
    if matches!(kind, "credit_note" | "debit_note")
        && ([ "original_invoice", "reference_invoice_number", "previous_invoice_number", "reference_document_number"].iter().all(|key| text(p, key).is_empty())
            || ["reason_code", "reason", "note_reason", "correction_reason"].iter().all(|key| text(p, key).is_empty()))
    {
        return fail("Add the original invoice reference and adjustment reason.");
    }
    let items = rows(
        p,
        if p.get("items").is_some() {
            "items"
        } else {
            "line_items"
        },
    );
    if kind == "delivery_note" {
        if !items.iter().any(|r| positive(amount(r, &["delivered"]))) {
            return fail("Add at least one delivered item with a positive quantity.");
        }
        for (i, r) in items.iter().enumerate() {
            let ordered = amount(r, &["ordered"]);
            let prior = amount(r, &["previous"]).unwrap_or_default();
            let delivered = amount(r, &["delivered"]);
            if text(r, "description").is_empty()
                || !nonnegative(ordered.or(Some(Decimal::ZERO)))
                || (!text(r,"ordered").is_empty() && ordered.is_none())
                || prior < Decimal::ZERO
                || !nonnegative(delivered)
                || (if positive(ordered) { prior + delivered.unwrap_or_default() > ordered.unwrap_or_default() } else { prior > Decimal::ZERO })
            {
                return Some(format!("Delivery line {}: enter a description and valid quantities within the ordered amount.",i+1));
            }
            if positive(ordered) && p.get("partial_delivery") == Some(&Value::Bool(false))
                && prior + delivered.unwrap_or_default() != ordered.unwrap_or_default()
            {
                return fail("Enable partial delivery or complete all ordered quantities.");
            }
        }
        let received = text(&p["receiving_proof"], "received_date");
        if !received.is_empty() && NaiveDate::parse_from_str(&received, "%Y-%m-%d").map_or(true, |d| d < issue) {
            return fail("The receiving date must be on or after the delivery date.");
        }
        return None;
    }
    if matches!(kind, "receipt_voucher" | "payment_voucher") {
        let total = amount(p, &["amount"]);
        if !positive(total) {
            return fail("Enter a positive voucher amount.");
        }
        if total.is_some_and(|v| v != v.round_dp(2)) {
            return fail("Voucher amounts must use at most two decimal places.");
        }
        if source.total_amount != total.unwrap_or_default().round_dp(2) {
            return fail("The saved voucher total does not match the entered amount. Save the document again before creating output.");
        }
        let instrument = &p["payment_instrument"];
        let required: &[&str] = match text(instrument, "method").as_str() {
            "bank" => &["bankAccount", "transactionReference", "valueDate"],
            "cash" => &["cashAccount", "cashDesk"],
            "cheque" => &["chequeNumber", "chequeDate", "issuingBank"],
            "card" => &[
                "terminalReference",
                "authorizationCode",
                "settlementAccount",
            ],
            _ => return fail("Select a payment method."),
        };
        if required.iter().any(|key| {
            let value = text(instrument, key);
            value.is_empty() || (key.ends_with("Date") && !date(&value))
        }) {
            return fail("Complete the required details for the selected payment method.");
        }
        if kind == "receipt_voucher" && text(p, "allocation_mode") == "on-account" {
            return None;
        }
        let allocations = rows(p, "allocations");
        if allocations.is_empty() {
            return fail("Add the document / account allocation for this voucher.");
        }
        let mut sum = Decimal::ZERO;
        for (i, r) in allocations.iter().enumerate() {
            let paid = amount(r, if kind == "receipt_voucher" { &["allocated", "amount"] } else { &["payment", "amount"] });
            if paid.is_some_and(|v| v != v.round_dp(2)) { return fail("Allocation amounts must use at most two decimal places."); }
            let balance = amount(r, &["outstanding"]);
            let purpose = text(r, "type");
            let bounded = kind == "receipt_voucher" || matches!(purpose.as_str(), "" | "Supplier invoice" | "Settlement") || positive(balance);
            if text(r, "reference").is_empty()
                || !positive(paid)
                || !nonnegative(balance.or(Some(Decimal::ZERO))) || (!text(r,"outstanding").is_empty() && balance.is_none())
                || (bounded && (!positive(balance) || paid.unwrap_or_default() > balance.unwrap_or_default()))
            {
                return Some(format!("Allocation {}: enter a reference and positive amount within its outstanding / approved balance.",i+1));
            }
            if kind == "payment_voucher" && !matches!(purpose.as_str(), "" | "Supplier invoice" | "Expense" | "Employee advance" | "Advance to supplier" | "Settlement" | "Other") { return fail("Select a valid payment purpose type."); }
            if kind == "payment_voucher" && purpose == "Expense" && text(r, "account").is_empty() { return fail("Enter the expense account."); }
            let document_date = text(r, "documentDate");
            if !document_date.is_empty() && !date(&document_date) { return fail("Enter a valid allocation document date."); }
            sum += paid.unwrap_or_default();
        }
        if (sum - total.unwrap_or_default()).abs() > Decimal::new(5, 3) {
            return fail("The voucher allocations must equal the voucher amount.");
        }
        return None;
    }
    if kind == "service_agreement" {
        if text(p, "agreement_title").is_empty() {
            return fail("Enter the agreement title.");
        }
        let start = text(p, "commencement_date");
        let end = text(p, "expiry_date");
        if !date(&start) || !date(&end) || end < start {
            return fail("Enter valid commencement and expiry dates in order.");
        }
        let clauses = rows(p, "clauses")
            .iter()
            .filter(|r| r.get("included") != Some(&Value::Bool(false)))
            .collect::<Vec<_>>();
        if clauses.is_empty()
            || clauses.iter().any(|r| {
                text(r, "title").is_empty()
                    || rich_text_plain(&text(r, "content")).trim().is_empty()
            })
        {
            return fail("Include at least one complete agreement clause.");
        }
        if !rows(p, "deliverables")
            .iter()
            .any(|r| !text(r, "description").is_empty())
        {
            return fail("Describe at least one service deliverable.");
        }
        if rows(p,"deliverables").iter().any(|r| text(r,"description").is_empty() && (!text(r,"due").is_empty() || !text(r,"narration").is_empty())) { return fail("Complete each entered service deliverable."); }
        if ["provider_name", "provider_title", "client_name", "client_title"].iter().any(|key| text(&p["representatives"],key).is_empty()) { return fail("Enter both authorized representative names and titles."); }
        for key in ["advance_percent", "retention_percent"] {
            if p.get(key).is_some() && (!nonnegative(amount(p,&[key])) || amount(p,&[key]).is_some_and(|v| v > Decimal::from(100))) { return fail("Advance and retention percentages must be between 0 and 100."); }
        }
        for key in ["provider_signature_date", "client_signature_date"] {
            let v=text(p,key); if !v.is_empty() && !date(&v) { return fail("Enter valid signature dates or leave them blank for signing."); }
        }
        if p.get("notice_period").is_some() && (!nonnegative(amount(p,&["notice_period"])) || amount(p,&["notice_period"]).is_some_and(|v| !v.fract().is_zero())) { return fail("Enter a whole, nonnegative notice period in days."); }
        if text(p,"renewal_model")=="Automatic renewal" && (!positive(amount(p,&["renewal_period"])) || amount(p,&["renewal_period"]).is_some_and(|v| !v.fract().is_zero())) { return fail("Enter the automatic renewal period in whole months."); }
        if rows(p,"service_levels").iter().any(|r| ["description","target","measurement","narration"].iter().any(|key| !text(r,key).is_empty()) && ["description","target","measurement"].iter().any(|key| text(r,key).is_empty())) { return fail("Complete each entered service level, target and measurement."); }
        let value = amount(p, &["contract_value"]);
        if !nonnegative(value) {
            return fail("Enter a valid agreement value.");
        }
        let mut sum = Decimal::ZERO;
        for r in rows(p, "fee_schedule") {
            let periods = amount(r, &["periods"]);
            let fee = amount(r, &["unitFee", "unit_fee"]);
            if text(r, "milestone").is_empty() || !positive(periods) || !nonnegative(fee) {
                return fail("Complete each fee schedule milestone, period and fee.");
            }
            sum += periods.unwrap_or_default() * fee.unwrap_or_default();
        }
        if text(p, "pricing_model") != "Time & materials"
            && (sum - value.unwrap_or_default()).abs() > Decimal::new(5, 3)
        {
            return fail("Reconcile the fee schedule with the agreement value.");
        }
        return None;
    }
    if items.is_empty() {
        return fail("Add at least one priced item.");
    }
    for (i, r) in items.iter().enumerate() {
        let qty = amount(r, &["quantity"]);
        let price = amount(r, &["unit_price", "unitPrice"]);
        let discount =
            amount(r, &["discount_value", "discount", "discount_amount"]).unwrap_or_default();
        let tax = amount(r, &["vat_rate", "vatRate"]).unwrap_or_default();
        let limit = if text(r, "discount_type") == "%" || text(r, "discountType") == "%" {
            Decimal::from(100)
        } else {
            qty.unwrap_or_default() * price.unwrap_or_default()
        };
        if text(r, "description").is_empty()
            || !positive(qty)
            || !nonnegative(price)
            || discount < Decimal::ZERO
            || discount > limit
            || tax < Decimal::ZERO
            || tax > Decimal::from(100)
        {
            return Some(format!("Item {}: enter a description, positive quantity, valid price, discount and tax rate.",i+1));
        }
    }
    if source.total_amount <= Decimal::ZERO {
        return fail("The document must have a positive total.");
    }
    None
}
#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn usable_quotes_and_invalid_quantities() {
        let mut s = fixture_invoice_113_source();
        s.definition_code = "quotation".into();
        s.input_payload["subject"] = json!("Materials supply");
        s.input_payload["valid_until"] = json!("2026-10-29");
        assert!(validate(&s, false).is_ok());
        s.input_payload["items"][0]["quantity"] = json!(-1);
        assert!(validate(&s, false).is_err());
        s.document_mode = "zatca".into();
        assert!(validate(&s, false).is_ok());
    }
    #[test]
    fn reconciled_receipts_and_on_account() {
        let mut s = fixture_invoice_113_source();
        s.definition_code = "receipt_voucher".into();
        s.total_amount = Decimal::from(100);
        s.input_payload = json!({"amount":100,"payment_instrument":{"method":"cash","cashAccount":"Cash","cashDesk":"Office"},"allocations":[{"reference":"INV-1","amount":100,"outstanding":100}]});
        assert!(validate(&s, false).is_ok());
        s.input_payload["allocations"][0]["amount"] = json!(90);
        assert!(validate(&s, false).is_err());
        s.input_payload["allocation_mode"] = json!("on-account");
        assert!(validate(&s, false).is_ok());
    }
    #[test]
    fn delivered_quantities_within_order() {
        let mut s = fixture_invoice_113_source();
        s.definition_code = "delivery_note".into();
        s.input_payload = json!({"line_items":[{"description":"Panels","ordered":10,"previous":4,"delivered":6}],"partial_delivery":false});
        assert!(validate(&s, false).is_ok());
        s.input_payload["line_items"][0]["delivered"] = json!(7);
        assert!(validate(&s, false).is_err());
    }
    #[test]
    fn ad_hoc_delivery_and_receiving_dates() {
        let mut s=fixture_invoice_113_source();s.definition_code="delivery_note".into();
        s.input_payload=json!({"line_items":[{"description":"Panels","ordered":"","previous":0,"delivered":1.25,"uom":"M²"}]});
        assert!(validate(&s, false).is_ok());
        s.input_payload["line_items"][0]["previous"]=json!(1);assert!(validate(&s, false).is_err());
        s.input_payload["line_items"][0]["previous"]=json!(0);s.input_payload["receiving_proof"]=json!({"received_date":"2026-10-10"});assert!(validate(&s, false).is_err());
    }
    #[test]
    fn payment_expenses_and_advances_are_not_invoice_balances() {
        let mut s=fixture_invoice_113_source();s.definition_code="payment_voucher".into();
        s.total_amount=Decimal::from(100);
        s.seller_name=Some("Employee Payee".into());
        s.input_payload=json!({"amount":100,"payment_instrument":{"method":"cash","cashAccount":"Cash","cashDesk":"Office"},"allocations":[{"type":"Expense","reference":"Fuel","account":"Transport","amount":100,"outstanding":0}]});
        assert!(validate(&s, false).is_ok());
        s.input_payload["allocations"][0]["account"]=json!("");assert!(validate(&s, false).is_err());
        s.input_payload["allocations"][0]["type"]=json!("Employee advance");assert!(validate(&s, false).is_ok());
        s.input_payload["allocations"][0]["type"]=json!("Supplier invoice");assert!(validate(&s, false).is_err());
    }
    #[test]
    fn agreement_commercial_controls_and_authority() {
        let mut s=fixture_invoice_113_source();s.definition_code="service_agreement".into();
        s.input_payload=json!({"agreement_title":"Maintenance","commencement_date":"2026-10-15","expiry_date":"2027-10-14","contract_value":1200,"clauses":[{"title":"Scope","content":"Maintain equipment"}],"deliverables":[{"description":"Monthly report"}],"fee_schedule":[{"milestone":"Monthly","periods":12,"unitFee":100}],"representatives":{"provider_name":"Ahmed","provider_title":"Manager","client_name":"Omar","client_title":"Director"}});
        assert!(validate(&s, false).is_ok());
        s.input_payload["advance_percent"]=json!(101);assert!(validate(&s, false).is_err());
        s.input_payload["advance_percent"]=json!(20);s.input_payload["notice_period"]=json!(1.5);assert!(validate(&s, false).is_err());
        s.input_payload["notice_period"]=json!(30);s.input_payload["representatives"]["provider_name"]=json!("");assert!(validate(&s, false).is_err());
    }

    #[test]
    fn workspace_labels_are_not_legal_issuers_for_business_output() {
        for kind in ["quotation", "proforma_invoice", "purchase_order", "delivery_note", "receipt_voucher", "payment_voucher", "service_agreement"] {
            let mut s=fixture_invoice_113_source();s.definition_code=kind.into();
            s.business_legal_name.clear();s.business_name="User X Workspace".into();
            if matches!(kind,"purchase_order"|"payment_voucher") {s.buyer_name=None;s.seller_name=Some("Selected Supplier".into());} else {s.seller_name=None;s.seller_legal_name=None;}
            assert!(error(&s, false).unwrap().contains("issuing legal entity"),"{kind}");
        }
    }

    #[test]
    fn vouchers_require_current_reconciled_two_decimal_amounts() {
        for kind in ["receipt_voucher","payment_voucher"] {
            let mut s=fixture_invoice_113_source();s.definition_code=kind.into();s.total_amount=Decimal::from(100);
            if kind=="payment_voucher" {s.seller_name=Some("Selected Payee".into());}
            s.input_payload=json!({"amount":100,"payment_instrument":{"method":"cash","cashAccount":"Office cash","cashDesk":"Main office"},"allocations":[{"reference":"INV-1","amount":100,"outstanding":100}]});
            assert!(validate(&s, false).is_ok());
            let key=if kind=="receipt_voucher" {"allocated"} else {"payment"};
            s.input_payload["allocations"][0][key]=json!(90);
            assert!(error(&s, false).unwrap().contains("must equal"));
            s.input_payload["allocations"][0][key]=json!(100.001);
            assert!(error(&s, false).unwrap().contains("decimal places"));
            s.input_payload["allocations"][0][key]=json!(100);
            s.total_amount=Decimal::from(999);
            assert!(error(&s, false).unwrap().contains("saved voucher total"));
            s.input_payload["amount"]=json!(100.001);
            assert!(error(&s, false).unwrap().contains("decimal places"));
            s.input_payload["amount"]=json!(0);
            assert!(error(&s, false).unwrap().contains("positive voucher amount"));
        }
    }
}
