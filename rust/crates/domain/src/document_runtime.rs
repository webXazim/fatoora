use std::str::FromStr;

use rust_decimal::{Decimal, RoundingStrategy};
use serde_json::{Map, Value};

fn hundred() -> Decimal { Decimal::new(100, 0) }

#[derive(Debug, Clone)]
pub struct CanonicalDocumentPayload {
    pub payload: Value,
    pub subtotal: Decimal,
    pub discount: Decimal,
    pub tax: Decimal,
    pub total: Decimal,
}

pub fn canonicalize_document_payload(
    definition_code: &str,
    payload: &Value,
) -> Result<CanonicalDocumentPayload, String> {
    let mut object = payload
        .as_object()
        .cloned()
        .ok_or_else(|| "input_payload must be a JSON object".to_owned())?;
    let code = definition_code.trim().to_ascii_lowercase().replace('-', "_");

    if matches!(code.as_str(), "vat_invoice" | "credit_note" | "debit_note") {
        canonicalize_invoice_like(&mut object)?;
    } else if matches!(code.as_str(), "payment_voucher" | "receipt_voucher") {
        canonicalize_voucher(&mut object, &code)?;
    } else if has_calculable_items(&object) {
        canonicalize_sales_like(&mut object)?;
    }

    let payload = Value::Object(object);
    let subtotal = first_decimal(&payload, &["subtotal_amount", "subtotal", "taxable_amount"]);
    let discount = first_decimal(&payload, &["discount_amount", "discount"]);
    let tax = first_decimal(&payload, &["tax_amount", "vat_amount"]);
    let mut total = first_decimal(&payload, &["total_amount", "total", "grand_total", "net_amount", "amount"]);
    if total.is_zero() && (!subtotal.is_zero() || !tax.is_zero() || !discount.is_zero()) {
        total = money(subtotal + tax - discount);
    }

    Ok(CanonicalDocumentPayload {
        payload,
        subtotal: money(subtotal),
        discount: money(discount),
        tax: money(tax),
        total: money(total),
    })
}

fn canonicalize_invoice_like(object: &mut Map<String, Value>) -> Result<(), String> {
    let global_vat_rate = decimal_from(object.get("vat_rate")).unwrap_or(Decimal::ZERO);
    validate_rate(global_vat_rate, "vat_rate")?;

    let raw_items = object
        .get("items")
        .and_then(Value::as_array)
        .cloned()
        .ok_or_else(|| "at least one invoice item is required".to_owned())?;
    if raw_items.is_empty() {
        return Err("at least one invoice item is required".into());
    }

    let mut computed_items = Vec::with_capacity(raw_items.len());
    let mut subtotal = Decimal::ZERO;
    let mut tax_total = Decimal::ZERO;
    let mut line_discount_total = Decimal::ZERO;

    for (index, raw) in raw_items.iter().enumerate() {
        let mut item = raw
            .as_object()
            .cloned()
            .ok_or_else(|| format!("invoice item {} must be an object", index + 1))?;
        let description = text(item.get("description"));
        if description.is_empty() {
            return Err(format!("invoice item {} requires a description", index + 1));
        }

        let quantity = decimal_from(item.get("quantity")).unwrap_or(Decimal::ZERO);
        let unit_price = decimal_from(item.get("unit_price")).unwrap_or(Decimal::ZERO);
        let discount_value = decimal_from(item.get("discount_value")).unwrap_or(Decimal::ZERO);
        let discount_type = text(item.get("discount_type"));
        let vat_rate = decimal_from(item.get("vat_rate")).unwrap_or(global_vat_rate);

        if quantity <= Decimal::ZERO {
            return Err(format!("quantity must be greater than zero for item `{description}`"));
        }
        if unit_price < Decimal::ZERO {
            return Err(format!("unit price cannot be negative for item `{description}`"));
        }
        if discount_value < Decimal::ZERO {
            return Err(format!("discount cannot be negative for item `{description}`"));
        }
        validate_rate(vat_rate, "vat_rate")?;

        let base = money(quantity * unit_price);
        let discount_amount = if discount_type == "%" {
            if discount_value > hundred() {
                return Err(format!("percentage discount cannot exceed 100 for item `{description}`"));
            }
            money(base * discount_value / hundred())
        } else {
            let fixed = money(discount_value);
            if fixed > base {
                return Err(format!("fixed discount cannot exceed line base amount for item `{description}`"));
            }
            fixed
        };
        let line_total = money((base - discount_amount).max(Decimal::ZERO));
        let tax_amount = money(line_total * vat_rate / hundred());
        let net_amount = money(line_total + tax_amount);
        let unit_type = {
            let primary = text(item.get("unit_type"));
            if !primary.is_empty() {
                primary.to_ascii_uppercase()
            } else {
                let unit = text(item.get("unit"));
                if unit.is_empty() { "EA".into() } else { unit.to_ascii_uppercase() }
            }
        };

        item.insert("quantity".into(), decimal_json(quantity));
        item.insert("unit_price".into(), decimal_json(unit_price));
        item.insert("discount_value".into(), decimal_json(discount_value));
        item.insert("discount_type".into(), Value::String(if discount_type == "%" { "%" } else { "#" }.into()));
        item.insert("vat_rate".into(), decimal_json(vat_rate));
        item.insert("unit_type".into(), Value::String(unit_type.clone()));
        item.insert("unit".into(), Value::String(unit_type));
        item.insert("line_total".into(), decimal_json(line_total));
        item.insert("taxable_amount".into(), decimal_json(line_total));
        item.insert("tax_amount".into(), decimal_json(tax_amount));
        item.insert("net_amount".into(), decimal_json(net_amount));
        item.insert("discount_amount".into(), decimal_json(discount_amount));

        subtotal += line_total;
        tax_total += tax_amount;
        line_discount_total += discount_amount;
        computed_items.push(Value::Object(item));
    }

    subtotal = money(subtotal);
    tax_total = money(tax_total);
    line_discount_total = money(line_discount_total);
    let gross_total = money(subtotal + tax_total);

    let (adjustments, charge_total, deduction_total, discount_total, adjustment_total, adjustment_tax_total) =
        canonicalize_adjustments(object.get("adjustments"), object.get("shipping_charges"), subtotal, global_vat_rate)?;
    tax_total = money(tax_total + adjustment_tax_total);
    let total = money(subtotal + tax_total + adjustment_total);

    object.insert("items".into(), Value::Array(computed_items));
    object.insert("adjustments".into(), Value::Array(adjustments));
    object.insert("subtotal".into(), decimal_json(subtotal));
    object.insert("subtotal_amount".into(), decimal_json(subtotal));
    object.insert("vat_amount".into(), decimal_json(tax_total));
    object.insert("tax_amount".into(), decimal_json(tax_total));
    object.insert("gross_total".into(), decimal_json(gross_total));
    object.insert("line_discount_total".into(), decimal_json(line_discount_total));
    // Retention and other settlement deductions remain separately itemized.
    // `discount_amount` is reserved for an actual document-level discount;
    // line discounts already live on each item and in line_discount_total.
    object.insert("discount_amount".into(), decimal_json(discount_total));
    object.insert("charge_total".into(), decimal_json(charge_total));
    object.insert("deduction_total".into(), decimal_json(deduction_total));
    object.insert("adjustment_total".into(), decimal_json(adjustment_total));
    object.insert("adjustment_tax_total".into(), decimal_json(adjustment_tax_total));
    object.insert("total".into(), decimal_json(total));
    object.insert("total_amount".into(), decimal_json(total));
    object.insert("grand_total".into(), decimal_json(total));
    Ok(())
}

fn canonicalize_sales_like(object: &mut Map<String, Value>) -> Result<(), String> {
    let raw_items = object.get("items").and_then(Value::as_array).cloned().unwrap_or_default();
    let global_rate = decimal_from(object.get("vat_rate")).or_else(|| decimal_from(object.get("tax_rate"))).unwrap_or(Decimal::ZERO);
    validate_rate(global_rate, "tax_rate")?;

    let mut subtotal = Decimal::ZERO;
    let mut tax = Decimal::ZERO;
    let mut computed = Vec::with_capacity(raw_items.len());
    for raw in raw_items {
        let mut item = raw.as_object().cloned().ok_or_else(|| "document items must be objects".to_owned())?;
        let qty = decimal_from(item.get("quantity")).unwrap_or(Decimal::ZERO);
        let unit = decimal_from(item.get("unit_price")).unwrap_or(Decimal::ZERO);
        if qty < Decimal::ZERO || unit < Decimal::ZERO {
            return Err("quantity and unit price cannot be negative".into());
        }
        let line_discount = decimal_from(item.get("discount_amount")).unwrap_or(Decimal::ZERO);
        let base = money(qty * unit);
        let line = money((base - line_discount).max(Decimal::ZERO));
        let rate = decimal_from(item.get("vat_rate")).or_else(|| decimal_from(item.get("tax_rate"))).unwrap_or(global_rate);
        validate_rate(rate, "tax_rate")?;
        let line_tax = money(line * rate / hundred());
        item.insert("line_total".into(), decimal_json(line));
        item.insert("taxable_amount".into(), decimal_json(line));
        item.insert("tax_amount".into(), decimal_json(line_tax));
        item.insert("net_amount".into(), decimal_json(money(line + line_tax)));
        subtotal += line;
        tax += line_tax;
        computed.push(Value::Object(item));
    }
    subtotal = money(subtotal);
    tax = money(tax);
    let explicit_discount = decimal_from(object.get("document_discount_amount"))
        .or_else(|| if object.contains_key("adjustment_total") { None } else { decimal_from(object.get("discount_amount")) })
        .unwrap_or(Decimal::ZERO);
    let (adjustments, charge_total, deduction_total, adjustment_discount, adjustment_total, adjustment_tax) =
        canonicalize_adjustments(object.get("adjustments"), object.get("shipping_charges"), subtotal, global_rate)?;
    tax = money(tax + adjustment_tax);
    let total = money(subtotal + tax + adjustment_total - explicit_discount);
    object.insert("adjustments".into(), Value::Array(adjustments));
    object.insert("document_discount_amount".into(), decimal_json(explicit_discount));
    object.insert("discount_amount".into(), decimal_json(explicit_discount + adjustment_discount));
    object.insert("charge_total".into(), decimal_json(charge_total));
    object.insert("deduction_total".into(), decimal_json(deduction_total));
    object.insert("adjustment_total".into(), decimal_json(adjustment_total));
    object.insert("adjustment_tax_total".into(), decimal_json(adjustment_tax));
    object.insert("items".into(), Value::Array(computed));
    object.insert("subtotal".into(), decimal_json(subtotal));
    object.insert("subtotal_amount".into(), decimal_json(subtotal));
    object.insert("tax_amount".into(), decimal_json(tax));
    object.insert("vat_amount".into(), decimal_json(tax));
    object.insert("total".into(), decimal_json(total));
    object.insert("total_amount".into(), decimal_json(total));
    Ok(())
}

fn canonicalize_voucher(object: &mut Map<String, Value>, code: &str) -> Result<(), String> {
    // Editable keys take precedence over a historical computed amount.
    if let Some(rows) = object.get_mut("allocations").and_then(Value::as_array_mut) {
        for row in rows.iter_mut().filter_map(Value::as_object_mut) {
            let key = if code == "receipt_voucher" { "allocated" } else { "payment" };
            if let Some(value) = row.get(key).cloned() { row.insert("amount".into(), value); }
        }
    }
    let allocations = object.get("allocations").and_then(Value::as_array).cloned().unwrap_or_default();
    let allocation_total = money(allocations.iter().filter_map(|row| row.as_object())
        .map(|row| decimal_from(row.get("amount")).unwrap_or(Decimal::ZERO)).sum());
    let gross = first_decimal_object(object, &["gross_amount", "subtotal_amount", "subtotal", "amount"]);
    let vat = first_decimal_object(object, &["vat_amount", "tax_amount"]);
    let withholding = first_decimal_object(object, &["withholding_tax", "withholding_tax_amount"]);
    let discount = first_decimal_object(object, &["discount_deduction", "deduction_amount", "discount_amount"]);
    let bank_charges = decimal_from(object.get("bank_charges")).unwrap_or(Decimal::ZERO);
    let explicit = first_decimal_object(object, &["net_paid_amount", "net_received_amount", "net_amount", "amount"]);
    let amount = if let Some(entered) = decimal_from(object.get("amount")) {
        money(entered)
    } else if explicit > Decimal::ZERO {
        money(explicit)
    } else if allocation_total > Decimal::ZERO {
        allocation_total
    } else if gross > Decimal::ZERO {
        money(gross + vat - withholding - discount - bank_charges)
    } else {
        Decimal::ZERO
    };
    object.insert("allocation_total".into(), decimal_json(allocation_total));
    object.insert("amount".into(), decimal_json(amount));
    object.insert("subtotal".into(), decimal_json(amount));
    object.insert("subtotal_amount".into(), decimal_json(amount));
    object.insert("tax_amount".into(), decimal_json(vat));
    object.insert("vat_amount".into(), decimal_json(vat));
    object.insert("discount_amount".into(), decimal_json(discount));
    object.insert("total".into(), decimal_json(amount));
    object.insert("total_amount".into(), decimal_json(amount));
    Ok(())
}

fn canonicalize_adjustments(
    raw: Option<&Value>,
    legacy_shipping: Option<&Value>,
    taxable_base: Decimal,
    default_vat_rate: Decimal,
) -> Result<(Vec<Value>, Decimal, Decimal, Decimal, Decimal, Decimal), String> {
    let mut output = Vec::new();
    let mut charge = Decimal::ZERO;
    let mut deduction = Decimal::ZERO;
    let mut discount = Decimal::ZERO;
    let mut adjustment_tax = Decimal::ZERO;
    if let Some(rows) = raw.and_then(Value::as_array) {
        for row in rows {
            let Some(item) = row.as_object() else { return Err("invoice adjustments must be objects".into()); };
            let kind = normalize_adjustment_type(text(item.get("type")).as_str());
            let amount_type = if text(item.get("amount_type")) == "%" || text(item.get("value_type")) == "%" { "%" } else { "#" };
            // Percentage adjustments retain the user's entered percentage in
            // `value`; `amount` is the calculated monetary result. Prefer the
            // former when a canonical payload is normalized again.
            let value = if amount_type == "%" {
                decimal_from(item.get("value"))
                    .or_else(|| decimal_from(item.get("percentage")))
                    .or_else(|| decimal_from(item.get("amount")))
            } else {
                decimal_from(item.get("amount")).or_else(|| decimal_from(item.get("value")))
            }.unwrap_or(Decimal::ZERO).abs();
            let actual = if amount_type == "%" {
                if value > hundred() { return Err("document adjustment percentage cannot exceed 100".into()); }
                money(taxable_base * value / hundred())
            } else { money(value) };
            if actual.is_zero() { continue; }
            let is_deduction = matches!(kind.as_str(), "discount" | "deduction" | "retention" | "round_off");
            if is_deduction { deduction += actual; } else { charge += actual; }
            if kind == "discount" { discount += actual; }
            let signed = if is_deduction { -actual } else { actual };
            let category_raw = text(item.get("vat_category"));
            let category = match category_raw.trim().to_ascii_lowercase().replace('-', "_").as_str() {
                "z" | "zero" | "zero_rated" => "zero_rated",
                "e" | "exempt" => "exempt",
                "o" | "out_of_scope" | "outside_scope" => "outside_scope",
                _ => "standard",
            };
            let post_tax = matches!(kind.as_str(), "retention" | "round_off");
            let mut vat_rate = if post_tax { Decimal::ZERO } else { decimal_from(item.get("vat_rate")).unwrap_or(default_vat_rate) };
            if category != "standard" { vat_rate = Decimal::ZERO; }
            validate_rate(vat_rate, "adjustments.vat_rate")?;
            if !post_tax && category == "standard" && vat_rate != Decimal::new(1500, 2) {
                return Err("standard-rated document adjustments must use 15.00% VAT".into());
            }
            let tax_amount = money(actual * vat_rate / hundred());
            let signed_tax = if tax_amount.is_zero() { Decimal::ZERO } else if is_deduction { -tax_amount } else { tax_amount };
            adjustment_tax += signed_tax;
            let mut normalized = item.clone();
            normalized.insert("type".into(), Value::String(kind));
            normalized.insert("amount_type".into(), Value::String(amount_type.into()));
            normalized.insert("value_type".into(), Value::String(amount_type.into()));
            normalized.insert("value".into(), decimal_json(value));
            normalized.insert("amount".into(), decimal_json(actual));
            normalized.insert("signed_amount".into(), decimal_json(signed));
            normalized.insert("is_charge".into(), Value::Bool(!is_deduction));
            normalized.insert("vat_category".into(), Value::String(category.into()));
            normalized.insert("vat_rate".into(), decimal_json(vat_rate));
            normalized.insert("tax_amount".into(), decimal_json(tax_amount));
            normalized.insert("signed_tax_amount".into(), decimal_json(signed_tax));
            normalized.insert("tax_treatment".into(), Value::String(if post_tax { "post_tax" } else { "taxable_adjustment" }.into()));
            output.push(Value::Object(normalized));
        }
    }
    let legacy = decimal_from(legacy_shipping).unwrap_or(Decimal::ZERO);
    if !legacy.is_zero() && !output.iter().any(|v| v.get("type").and_then(Value::as_str) == Some("shipping_charges")) {
        let actual = money(legacy.abs());
        if legacy.is_sign_negative() { deduction += actual; } else { charge += actual; }
        let tax_amount = money(actual * default_vat_rate / hundred());
        let signed_tax = if tax_amount.is_zero() { Decimal::ZERO } else if legacy.is_sign_negative() { -tax_amount } else { tax_amount };
        adjustment_tax += signed_tax;
        output.push(serde_json::json!({
            "type":"shipping_charges",
            "label":"Shipping Charges",
            "amount": money_string(actual),
            "signed_amount": money_string(money(legacy)),
            "is_charge": !legacy.is_sign_negative(),
            "vat_category":"standard",
            "vat_rate":money_string(default_vat_rate),
            "tax_amount":money_string(tax_amount),
            "signed_tax_amount":money_string(signed_tax)
        }));
    }
    let charge = money(charge);
    let deduction = money(deduction);
    let discount = money(discount);
    let adjustment = money(charge - deduction);
    let adjustment_tax = money(adjustment_tax);
    Ok((output, charge, deduction, discount, adjustment, adjustment_tax))
}

fn normalize_adjustment_type(value: &str) -> String {
    let normalized = value.trim().to_ascii_lowercase().replace(' ', "_").replace('-', "_");
    match normalized.as_str() {
        "shipping" | "shipping_charge" => "shipping_charges".into(),
        "convenience" => "convenience_fee".into(),
        "courier" => "courier_charges".into(),
        "delivery" => "delivery_charges".into(),
        "roundoff" | "rounding" => "round_off".into(),
        "shipping_charges" | "convenience_fee" | "courier_charges" | "delivery_charges" | "gratuity" |
        "other_charges" | "discount" | "deduction" | "retention" | "round_off" => normalized,
        _ => "shipping_charges".into(),
    }
}

fn has_calculable_items(object: &Map<String, Value>) -> bool {
    object.get("items").and_then(Value::as_array).is_some_and(|items| {
        !items.is_empty() && items.iter().any(|item| item.get("quantity").is_some() && item.get("unit_price").is_some())
    })
}

fn validate_rate(value: Decimal, field: &str) -> Result<(), String> {
    if value < Decimal::ZERO || value > hundred() {
        Err(format!("{field} must be between 0 and 100"))
    } else {
        Ok(())
    }
}

pub fn money(value: Decimal) -> Decimal {
    value.round_dp_with_strategy(2, RoundingStrategy::MidpointAwayFromZero)
}

pub fn money_string(value: Decimal) -> String {
    format!("{:.2}", money(value))
}

pub fn decimal_from(value: Option<&Value>) -> Option<Decimal> {
    match value? {
        Value::String(value) => Decimal::from_str(value.trim()).ok(),
        Value::Number(value) => Decimal::from_str(&value.to_string()).ok(),
        _ => None,
    }
}

fn first_decimal(value: &Value, keys: &[&str]) -> Decimal {
    value.as_object().map(|object| first_decimal_object(object, keys)).unwrap_or(Decimal::ZERO)
}

fn first_decimal_object(object: &Map<String, Value>, keys: &[&str]) -> Decimal {
    keys.iter().find_map(|key| decimal_from(object.get(*key))).unwrap_or(Decimal::ZERO)
}

fn decimal_json(value: Decimal) -> Value {
    Value::String(money_string(value))
}

fn text(value: Option<&Value>) -> String {
    match value {
        Some(Value::String(value)) => value.trim().to_owned(),
        Some(Value::Number(value)) => value.to_string(),
        _ => String::new(),
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;

    #[test]
    fn invoice_totals_are_recomputed_from_lines() {
        let payload = json!({
            "vat_rate": 15,
            "items": [{"description":"A", "quantity":2, "unit_price":100, "discount_value":10, "discount_type":"#"}]
        });
        let out = canonicalize_document_payload("vat_invoice", &payload).unwrap();
        assert_eq!(money_string(out.subtotal), "190.00");
        assert_eq!(money_string(out.tax), "28.50");
        assert_eq!(money_string(out.total), "218.50");
    }

    #[test]
    fn document_adjustments_include_vat_and_preserve_discount_semantics() {
        let payload = json!({
            "items": [{"description":"A", "quantity":1, "unit_price":100, "vat_rate":15}],
            "adjustments": [
                {"type":"discount", "amount_type":"#", "amount":10, "vat_category":"S", "vat_rate":15},
                {"type":"other_charges", "amount_type":"#", "amount":5, "vat_category":"S", "vat_rate":15}
            ]
        });
        let out = canonicalize_document_payload("vat_invoice", &payload).unwrap();
        assert_eq!(money_string(out.discount), "10.00");
        assert_eq!(money_string(out.tax), "14.25");
        assert_eq!(money_string(out.total), "109.25");
        assert_eq!(out.payload["adjustments"][0]["type"], "discount");
        assert_eq!(out.payload["adjustments"][0]["signed_tax_amount"], "-1.50");
    }

    #[test]
    fn retention_is_post_tax_and_not_reported_as_discount() {
        let payload = json!({
            "items": [{"description":"Interlock paving", "quantity":1, "unit_price":4400, "vat_rate":15}],
            "adjustments": [{"type":"retention", "amount_type":"%", "amount":10, "vat_category":"S", "vat_rate":15}]
        });
        let out = canonicalize_document_payload("vat_invoice", &payload).unwrap();
        assert_eq!(money_string(out.subtotal), "4400.00");
        assert_eq!(money_string(out.discount), "0.00");
        assert_eq!(money_string(out.tax), "660.00");
        assert_eq!(money_string(out.total), "4620.00");
        assert_eq!(out.payload["adjustments"][0]["value"], "10.00");
        assert_eq!(out.payload["adjustments"][0]["amount"], "440.00");
        assert_eq!(out.payload["adjustments"][0]["signed_amount"], "-440.00");
        assert_eq!(out.payload["adjustments"][0]["signed_tax_amount"], "0.00");
        assert_eq!(out.payload["adjustments"][0]["tax_treatment"], "post_tax");

        let repeated = canonicalize_document_payload("vat_invoice", &out.payload).unwrap();
        assert_eq!(repeated.payload["adjustments"][0]["value"], "10.00");
        assert_eq!(repeated.payload["adjustments"][0]["amount"], "440.00");
        assert_eq!(money_string(repeated.total), "4620.00");
    }

    #[test]
    fn voucher_uses_allocations_when_amount_missing() {
        let payload = json!({"allocations":[{"amount":"10.25"},{"amount":"3.75"}]});
        let out = canonicalize_document_payload("receipt_voucher", &payload).unwrap();
        assert_eq!(money_string(out.total), "14.00");
    }

    #[test]
    fn voucher_entered_funds_and_edited_allocations_override_stale_totals() {
        for (kind,key) in [("receipt_voucher","allocated"),("payment_voucher","payment")] {
            let mut payload=json!({"amount":111,"net_amount":1111,"gross_amount":1111,"allocations":[{"amount":1111,"outstanding":1111}]});
            payload["allocations"][0][key]=json!(111);
            let out=canonicalize_document_payload(kind,&payload).unwrap();
            assert_eq!(money_string(out.total),"111.00");
            assert_eq!(out.payload["allocations"][0]["amount"],111);
            assert_eq!(out.payload["allocation_total"],"111.00");
            assert_eq!(canonicalize_document_payload(kind,&out.payload).unwrap().total,out.total);
            payload["amount"]=json!(0);
            assert_eq!(canonicalize_document_payload(kind,&payload).unwrap().total,Decimal::ZERO);
        }
    }

    #[test]
    fn commercial_adjustments_match_editor_totals_and_remain_idempotent() {
        for kind in ["quotation", "proforma_invoice", "purchase_order"] {
            let payload=json!({"items":[{"description":"Supply","quantity":1,"unit_price":100,"discount_amount":10,"vat_rate":15}],
                "adjustments":[{"type":"delivery_charges","amount_type":"%","amount":10,"vat_category":"standard","vat_rate":15},
                    {"type":"retention","amount_type":"%","amount":10}]});
            let out=canonicalize_document_payload(kind,&payload).unwrap();
            assert_eq!(money_string(out.subtotal),"90.00");assert_eq!(money_string(out.tax),"14.85");assert_eq!(money_string(out.total),"104.85");
            assert_eq!(out.payload["adjustments"][0]["amount"],"9.00");assert_eq!(out.payload["adjustments"][1]["signed_amount"],"-9.00");
            let again=canonicalize_document_payload(kind,&out.payload).unwrap();assert_eq!(again.total,out.total);assert_eq!(again.payload["adjustments"],out.payload["adjustments"]);
        }
    }

    #[test]
    fn commercial_fixed_discount_is_not_applied_twice_on_resave() {
        let payload=json!({"items":[{"description":"Supply","quantity":1,"unit_price":100,"vat_rate":15}],"discount_amount":5,
            "adjustments":[{"type":"discount","amount_type":"#","amount":10,"vat_category":"standard","vat_rate":15}]});
        let out=canonicalize_document_payload("quotation",&payload).unwrap();assert_eq!(money_string(out.total),"98.50");
        assert_eq!(canonicalize_document_payload("quotation",&out.payload).unwrap().total,out.total);
    }
}
