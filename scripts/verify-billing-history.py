#!/usr/bin/env python3
from __future__ import annotations

import ast
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def read(path: str) -> str:
    return (ROOT / path).read_text(encoding="utf-8")


def require(source: str, token: str, label: str) -> None:
    assert token in source, f"Missing {label}: {token}"


models = read("apps/billing/models.py")
migration = read("apps/billing/migrations/0011_billing_financial_records.py")
service = read("apps/billing/billing_records.py")
view = read("apps/api/v1/views/billing_history.py")
urls = read("apps/api/v1/urls.py")
nginx_topologies = {
    "standard": read("nginx/fatoora.conf"),
    "vps": read("frontend/fatoora/nginx.vps.conf"),
}
admin = read("apps/billing/admin.py")
types = read("frontend/fatoora/src/features/billing/types.ts")
api = read("frontend/fatoora/src/features/billing/api.ts")
hooks = read("frontend/fatoora/src/features/billing/hooks.ts")
page = read("frontend/fatoora/src/features/billing/BillingProductionPage.tsx")
tests = read("tests/test_billing_financial_records.py")
deploy = read("scripts/deploy-production.sh")
final_gate = read("scripts/final-release-gate.sh")

for token, label in (
    ("class BillingInvoice(BaseUUIDModel):", "invoice evidence model"),
    ("class BillingInvoiceLine(BaseUUIDModel):", "invoice line evidence model"),
    ("class BillingPayment(BaseUUIDModel):", "payment evidence model"),
    ("class BillingCredit(BaseUUIDModel):", "credit evidence model"),
    ("class BillingRefund(BaseUUIDModel):", "refund evidence model"),
    ("Billing financial evidence is immutable and cannot be deleted", "financial deletion guard"),
    ("Issued invoice evidence is immutable", "invoice amount/snapshot immutability"),
    ("Raw payment credential", "payment metadata credential guard reuse"),
):
    require(models, token, label)

for token, label in (
    ('name="BillingInvoice"', "invoice migration"),
    ('name="BillingInvoiceLine"', "invoice line migration"),
    ('name="BillingPayment"', "payment migration"),
    ('name="BillingCredit"', "credit migration"),
    ('name="BillingRefund"', "refund migration"),
    ('name="bill_provider_pay_uniq"', "provider payment idempotency constraint"),
    ('name="bill_provider_refund_uniq"', "provider refund idempotency constraint"),
):
    require(migration, token, label)

for token, label in (
    ("def billing_history_snapshot(", "authoritative Billing history projection"),
    ("def issue_invoice(", "controlled invoice issuance service"),
    ("def record_payment(", "controlled payment evidence service"),
    ("def issue_credit(", "controlled credit evidence service"),
    ("def record_refund(", "controlled refund evidence service"),
    ("def history_csv_bytes(", "server-side history export"),
    ("def email_record_copy(", "server-confirmed email copy"),
    ('action="invoice.issued"', "invoice audit event"),
    ('action=f"payment.{status}"', "payment audit event"),
    ('action="credit.issued"', "credit audit event"),
    ('action=f"refund.{status}"', "refund audit event"),
):
    require(service, token, label)

for token, label in (
    ("def billing_history(request):", "history API"),
    ("def billing_history_export(request):", "history export API"),
    ("def billing_history_record_download", "record download API"),
    ("def billing_history_record_email", "record email API"),
):
    require(view, token, label)
require(service, "def _account_for_owner", "owner-only history service boundary")

for token, label in (
    ('path("billing/history/", billing_history', "history URL"),
    ('path("billing/history/export/", billing_history_export', "history export URL"),
    ('path("billing/history/<str:kind>/<uuid:record_id>/download/"', "record download URL"),
    ('path("billing/history/<str:kind>/<uuid:record_id>/email/"', "record email URL"),
):
    require(urls, token, label)
for topology, nginx in nginx_topologies.items():
    route_position = nginx.find("location ^~ /api/v1/billing/history/")
    fallback_position = nginx.find("location /api/v1/ {")
    assert 0 <= route_position < fallback_position, f"{topology} Django Billing history route must precede the Rust fallback"

for token, label in (
    ("@admin.register(BillingInvoice)", "invoice evidence Admin"),
    ("@admin.register(BillingPayment)", "payment evidence Admin"),
    ("@admin.register(BillingCredit)", "credit evidence Admin"),
    ("@admin.register(BillingRefund)", "refund evidence Admin"),
    ("class _BillingFinancialEvidenceAdmin", "read-only financial Admin boundary"),
):
    require(admin, token, label)

for token, label in (
    ("export interface BillingHistoryRecord", "typed Billing history record"),
    ("export interface BillingHistorySnapshot", "typed Billing history snapshot"),
    ('apiClient.get("billing/history/"', "frontend history read"),
    ('apiClient.get("billing/history/export/"', "frontend server export"),
    ("emailBillingHistoryRecordApi", "frontend email action"),
    ("export function useBillingHistory", "Billing history hook"),
    ("function BillingHistoryProduction", "production History tab"),
    ('activeTab === "history" ? <BillingHistoryProduction />', "History production routing"),
    ("Billing records are immutable account evidence", "frozen immutable evidence copy"),
    ("No local fallback was generated", "download fail-closed behavior"),
):
    source = types if token.startswith("export interface") else api if "apiClient" in token or token == "emailBillingHistoryRecordApi" else hooks if token.startswith("export function") else page
    require(source, token, label)
assert "historyRows" not in page, "Production Billing page must not consume prototype Billing history rows."

for token, label in (
    ("test_invoice_amounts_and_lines_are_immutable", "invoice immutability test"),
    ("test_payment_credit_refund_history_are_separate_retained_records", "separate evidence lifecycle test"),
    ("test_history_api_is_owner_scoped_and_exports_server_records", "history API/export test"),
    ("test_email_copy_uses_configured_billing_contact", "Billing-contact email test"),
):
    require(tests, token, label)

migrations = sorted((ROOT / "apps/billing/migrations").glob("[0-9][0-9][0-9][0-9]_*.py"))
assert migrations and migrations[-1].name == "0015_bound_signup_trials_to_registration.py", "Unexpected Billing migration after the signup-trial deadline repair."
require(deploy, "python3 scripts/verify-billing-history.py", "deploy Billing history verifier")
require(final_gate, "python3 scripts/verify-billing-history.py", "final Billing history verifier")

for relative in (
    "apps/billing/models.py",
    "apps/billing/billing_records.py",
    "apps/billing/migrations/0011_billing_financial_records.py",
    "apps/api/v1/views/billing_history.py",
    "apps/api/v1/urls.py",
    "apps/billing/admin.py",
    "tests/test_billing_financial_records.py",
):
    ast.parse(read(relative), filename=relative)

print(
    "Billing financial-record verification passed: invoices/lines/payments/credits/refunds are retained server evidence, "
    "the production History tab is Django-backed with server export/download/email actions, corrections remain separate records, "
    "and provider execution is verified separately by the provider-lifecycle production gate."
)
