mod document_runtime;
mod document_filename;
pub use document_filename::document_filename;
pub use document_runtime::{canonicalize_document_payload, CanonicalDocumentPayload};
use std::str::FromStr;

use rust_decimal::{Decimal, RoundingStrategy};
use serde::Serialize;
use serde_json::Value;

pub const MONEY_SCALE: u32 = 2;
pub const MONEY_IMPACTING_DOCUMENT_CODES: &[&str] = &[
    "vat_invoice",
    "credit_note",
    "debit_note",
    "receipt_voucher",
    "payment_voucher",
];

pub const SUBTOTAL_KEYS: &[&str] = &["subtotal_amount", "subtotal", "taxable_amount"];
pub const DISCOUNT_KEYS: &[&str] = &["discount_amount", "discount"];
pub const TAX_KEYS: &[&str] = &["tax_amount", "vat_amount"];
pub const TOTAL_KEYS: &[&str] = &["total_amount", "total", "grand_total", "net_amount"];

pub fn round_money(value: Decimal) -> Decimal {
    value.round_dp_with_strategy(MONEY_SCALE, RoundingStrategy::MidpointNearestEven)
}

pub fn is_money_impacting_document(code: &str) -> bool {
    MONEY_IMPACTING_DOCUMENT_CODES.contains(&code)
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct MoneySnapshot {
    pub subtotal: Decimal,
    pub discount: Decimal,
    pub tax: Decimal,
    pub total: Decimal,
    pub paid: Decimal,
    pub credited: Decimal,
    pub debited: Decimal,
    pub outstanding: Decimal,
}

impl MoneySnapshot {
    pub fn expected_total_from_components(&self) -> Decimal {
        round_money(self.subtotal + self.tax - self.discount)
    }

    pub fn expected_outstanding(&self) -> Decimal {
        round_money(self.total - self.paid - self.credited + self.debited)
    }

    pub fn components_are_present(&self) -> bool {
        !(self.subtotal.is_zero() && self.tax.is_zero() && self.discount.is_zero())
    }

    pub fn parity(&self, definition_code: &str) -> FinancialParity {
        let expected_total = self.expected_total_from_components();
        let total_matches_components = self.components_are_present().then_some(self.total == expected_total);
        let money_impacting = is_money_impacting_document(definition_code);
        let expected_outstanding = self.expected_outstanding();
        let outstanding_matches = money_impacting.then_some(self.outstanding == expected_outstanding);
        // The current Django metadata extractor stores an explicitly supplied total; it does
        // not universally derive total = subtotal + tax - discount for every document family.
        // Keep that relationship diagnostic-only. The outstanding formula, however, is an
        // explicit Document model invariant for money-impacting document families.
        let consistent = outstanding_matches.unwrap_or(true);

        FinancialParity {
            consistent,
            money_impacting,
            expected_total,
            total_matches_components,
            expected_outstanding,
            outstanding_matches,
        }
    }
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct PayloadMoneySnapshot {
    pub subtotal: Decimal,
    pub discount: Decimal,
    pub tax: Decimal,
    pub total: Decimal,
}

impl PayloadMoneySnapshot {
    /// Mirrors DocumentMetadataExtractor's "first present key + Decimal(str(value))"
    /// behavior, followed by the model's two-decimal normalization.
    pub fn from_payload(payload: &Value) -> Self {
        Self {
            subtotal: first_money(payload, SUBTOTAL_KEYS),
            discount: first_money(payload, DISCOUNT_KEYS),
            tax: first_money(payload, TAX_KEYS),
            total: first_money(payload, TOTAL_KEYS),
        }
    }
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct PayloadParity {
    pub subtotal_matches: bool,
    pub discount_matches: bool,
    pub tax_matches: bool,
    pub total_matches: bool,
}

impl PayloadParity {
    pub fn consistent(&self) -> bool {
        self.subtotal_matches && self.discount_matches && self.tax_matches && self.total_matches
    }
}

pub fn compare_payload_to_persisted(payload: &PayloadMoneySnapshot, persisted: &MoneySnapshot) -> PayloadParity {
    PayloadParity {
        subtotal_matches: payload.subtotal == persisted.subtotal,
        discount_matches: payload.discount == persisted.discount,
        tax_matches: payload.tax == persisted.tax,
        total_matches: payload.total == persisted.total,
    }
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct FinancialParity {
    pub consistent: bool,
    pub money_impacting: bool,
    pub expected_total: Decimal,
    pub total_matches_components: Option<bool>,
    pub expected_outstanding: Decimal,
    pub outstanding_matches: Option<bool>,
}

#[derive(Debug, Clone, Serialize)]
pub struct DecimalStrings {
    pub subtotal: String,
    pub discount: String,
    pub tax: String,
    pub total: String,
    pub paid: String,
    pub credited: String,
    pub debited: String,
    pub outstanding: String,
}

impl From<&MoneySnapshot> for DecimalStrings {
    fn from(value: &MoneySnapshot) -> Self {
        Self {
            subtotal: money_string(value.subtotal),
            discount: money_string(value.discount),
            tax: money_string(value.tax),
            total: money_string(value.total),
            paid: money_string(value.paid),
            credited: money_string(value.credited),
            debited: money_string(value.debited),
            outstanding: money_string(value.outstanding),
        }
    }
}

pub fn money_string(value: Decimal) -> String {
    format!("{:.2}", round_money(value))
}

fn first_money(payload: &Value, keys: &[&str]) -> Decimal {
    let Some(object) = payload.as_object() else {
        return Decimal::ZERO;
    };

    for key in keys {
        let Some(value) = object.get(*key) else {
            continue;
        };
        if value.is_null() || value.as_str().is_some_and(|text| text.is_empty()) {
            continue;
        }
        return parse_json_decimal(value).map(round_money).unwrap_or(Decimal::ZERO);
    }

    Decimal::ZERO
}

fn parse_json_decimal(value: &Value) -> Option<Decimal> {
    match value {
        Value::String(text) => Decimal::from_str(text.trim()).ok(),
        Value::Number(number) => Decimal::from_str(&number.to_string()).ok(),
        Value::Bool(_) | Value::Array(_) | Value::Object(_) | Value::Null => None,
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde::Deserialize;

    #[derive(Debug, Deserialize)]
    struct Fixture {
        name: String,
        payload: Value,
        expected: FixtureExpected,
    }

    #[derive(Debug, Deserialize)]
    struct FixtureExpected {
        subtotal: String,
        discount: String,
        tax: String,
        total: String,
    }

    #[test]
    fn shared_financial_parity_fixtures_match_python_contract() {
        let fixtures: Vec<Fixture> = serde_json::from_str(include_str!(
            "../tests/fixtures/rust_financial_parity.json"
        ))
        .expect("valid parity fixture");

        for fixture in fixtures {
            let actual = PayloadMoneySnapshot::from_payload(&fixture.payload);
            assert_eq!(money_string(actual.subtotal), fixture.expected.subtotal, "{} subtotal", fixture.name);
            assert_eq!(money_string(actual.discount), fixture.expected.discount, "{} discount", fixture.name);
            assert_eq!(money_string(actual.tax), fixture.expected.tax, "{} tax", fixture.name);
            assert_eq!(money_string(actual.total), fixture.expected.total, "{} total", fixture.name);
        }
    }

    #[test]
    fn outstanding_formula_matches_django_document_model() {
        let snapshot = MoneySnapshot {
            subtotal: Decimal::new(10000, 2),
            discount: Decimal::ZERO,
            tax: Decimal::new(1500, 2),
            total: Decimal::new(11500, 2),
            paid: Decimal::new(2000, 2),
            credited: Decimal::new(500, 2),
            debited: Decimal::new(300, 2),
            outstanding: Decimal::new(9300, 2),
        };
        assert_eq!(snapshot.expected_outstanding(), Decimal::new(9300, 2));
        assert!(snapshot.parity("vat_invoice").consistent);
    }
}
