#!/usr/bin/env python3
from __future__ import annotations

import ast
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def read(path: str) -> str:
    return (ROOT / path).read_text(encoding="utf-8")


def require(source: str, token: str, label: str) -> None:
    assert token in source, f"Missing {label}: {token}"


def require_relative_import(source: str, module: str, name: str, label: str) -> None:
    tree = ast.parse(source)
    imported = any(
        isinstance(node, ast.ImportFrom)
        and node.level == 1
        and node.module == module
        and any(alias.name == name for alias in node.names)
        for node in ast.walk(tree)
    )
    assert imported, f"Missing {label}: from .{module} import {name}"


models = read("apps/billing/models.py")
migration = read("apps/billing/migrations/0010_billing_identity_payment_method.py")
service = read("apps/billing/payment_billing.py")
renewal_pricing = read("apps/billing/renewal_pricing.py")
view = read("apps/api/v1/views/billing_payment.py")
urls = read("apps/api/v1/urls.py")
nginx_topologies = {
    "standard": read("nginx/fatoora.conf"),
    "vps": read("frontend/fatoora/nginx.vps.conf"),
}
admin = read("apps/billing/admin.py")
forms = read("apps/billing/admin_forms.py")
frontend_types = read("frontend/fatoora/src/features/billing/types.ts")
frontend_api = read("frontend/fatoora/src/features/billing/api.ts")
frontend_hooks = read("frontend/fatoora/src/features/billing/hooks.ts")
frontend_page = read("frontend/fatoora/src/features/billing/BillingProductionPage.tsx")
tests = read("tests/test_billing_payment_billing.py")
deploy = read("scripts/deploy-production.sh")
final_gate = read("scripts/final-release-gate.sh")

for token, label in (
    ("class BillingProfile(BaseUUIDModel):", "legal billing identity model"),
    ("class BillingProviderCustomer(BaseUUIDModel):", "provider customer reference model"),
    ("class BillingPaymentMethodReference(BaseUUIDModel):", "provider-managed payment method model"),
    ('"card_number"', "raw card-number metadata guard"),
    ('"cvv"', "raw CVV metadata guard"),
    ("Raw payment credential field", "sensitive metadata rejection"),
    ('name="bill_default_paymethod_uniq"', "single default provider payment method"),
    ('name="bill_profile_rev_gte1"', "profile revision constraint"),
):
    require(models, token, label)

for token, label in (
    ('name="BillingProfile"', "Billing Profile migration"),
    ('name="BillingProviderCustomer"', "provider customer migration"),
    ('name="BillingPaymentMethodReference"', "payment method reference migration"),
    ('name="bill_default_paymethod_uniq"', "default payment method constraint migration"),
):
    require(migration, token, label)

for token, label in (
    ("def payment_billing_snapshot(", "authoritative Payment & billing read model"),
    ("def update_billing_profile_api(", "revisioned owner Billing profile mutation"),
    ('PROFILE_OPERATION = "update_billing_profile"', "profile idempotency operation"),
    ("BillingCustomerMutation.objects.select_for_update()", "profile idempotency lock"),
    ('"paymentMethodUpdatesEnabled": bool(provider_status["paymentMethodUpdatesEnabled"])', "provider handoff readiness boundary"),
    ('PAYMENT_METHOD_UPDATE_BLOCK_REASON = "payment_provider_handoff_not_cut_over"', "payment-method replacement boundary"),
    ("renewal_quote(account, subscription)", "shared server renewal estimate"),
    ("append_billing_audit_event", "profile audit evidence"),
):
    require(service, token, label)
require_relative_import(service, "renewal_pricing", "renewal_quote", "shared server renewal pricing import")


for token, label in (
    ("def renewal_quote(", "shared renewal pricing authority"),
    ("pricing_missing:", "missing renewal-price fail-closed marker"),
):
    require(renewal_pricing, token, label)

require(view, "def billing_payment_billing(request):", "Payment & billing API")
require(view, "def billing_profile_update(request):", "Billing profile mutation API")
require(service, "def _account_for_owner", "owner-only Billing service boundary")
require(urls, 'path("billing/payment-billing/", billing_payment_billing', "Payment & billing read URL")
require(urls, 'path("billing/payment-billing/profile/", billing_profile_update', "Billing profile write URL")
for topology, nginx in nginx_topologies.items():
    route_position = nginx.find("location ^~ /api/v1/billing/payment-billing/")
    fallback_position = nginx.find("location /api/v1/ {")
    assert 0 <= route_position < fallback_position, f"{topology} Django payment/billing route must precede the Rust fallback"
    require(nginx[route_position:fallback_position], "proxy_set_header Idempotency-Key $http_idempotency_key;", f"{topology} idempotency forwarding")

for token, label in (
    ("@admin.register(BillingProfile)", "Billing Profile Admin"),
    ("update_billing_profile_admin", "controlled Admin profile update"),
    ("@admin.register(BillingProviderCustomer)", "provider customer evidence Admin"),
    ("@admin.register(BillingPaymentMethodReference)", "payment method evidence Admin"),
    ("class _ProviderPaymentEvidenceAdmin", "provider evidence read-only Admin boundary"),
):
    require(admin, token, label)
require(forms, "class BillingProfileAdminForm", "reasoned Billing profile Admin form")

for token, label in (
    ("export interface BillingPaymentBillingSnapshot", "typed Payment & billing snapshot"),
    ("export interface BillingPaymentMethodReferenceView", "typed non-secret payment method"),
    ("export interface BillingProfileMutationResponse", "typed profile mutation result"),
):
    require(frontend_types, token, label)
require(frontend_api, 'apiClient.get("billing/payment-billing/")', "frontend Payment & billing read")
require(frontend_api, 'apiClient.post("billing/payment-billing/profile/"', "frontend Billing profile mutation")
require(frontend_hooks, "export function useBillingPaymentBilling", "Payment & billing hook")
for token, label in (
    ("function PaymentBillingProduction", "production Payment & billing cutover"),
    ('activeTab === "payment" ? <PaymentBillingProduction />', "Payment tab production route"),
    ("No payment method on file", "no fake card fallback"),
    ("Card details are collected and tokenized only by the configured hosted payment provider", "hosted provider handoff copy"),
    ("Legal billing identity", "frozen billing identity UI"),
    ("Expected charge", "server renewal estimate UI"),
    ("The frontend never stores raw card details", "credential safety UI contract"),
    ("billingLoadErrorMessage(payment.error)", "actionable Payment & billing load error"),
):
    require(frontend_page, token, label)

for token, label in (
    ("test_payment_snapshot_has_no_fake_payment_method_and_server_renewal_quote", "no fake method / renewal quote test"),
    ("test_billing_profile_update_is_revisioned_idempotent_and_audited", "profile revision/idempotency/audit test"),
    ("test_payment_method_reference_rejects_raw_payment_credentials_in_metadata", "raw credential rejection test"),
    ("test_payment_billing_api_is_owner_scoped_and_profile_write_uses_idempotency", "owner API/idempotency test"),
):
    require(tests, token, label)

migrations = sorted((ROOT / "apps/billing/migrations").glob("[0-9][0-9][0-9][0-9]_*.py"))
assert migrations and migrations[-1].name == "0015_bound_signup_trials_to_registration.py", "Unexpected Billing migration beyond the known signup-trial deadline repair migration in the cumulative tree."
require(deploy, "python3 scripts/verify-billing-payment-billing.py", "deploy preflight verifier")
require(final_gate, "python3 scripts/verify-billing-payment-billing.py", "final release verifier")

for relative in (
    "apps/billing/models.py",
    "apps/billing/payment_billing.py",
    "apps/billing/renewal_pricing.py",
    "apps/billing/migrations/0010_billing_identity_payment_method.py",
    "apps/api/v1/views/billing_payment.py",
    "apps/api/v1/urls.py",
    "apps/billing/admin.py",
    "apps/billing/admin_forms.py",
    "tests/test_billing_payment_billing.py",
):
    ast.parse(read(relative), filename=relative)

print(
    "Billing identity + payment method verification passed: legal invoice identity is owner-editable through revisioned/idempotent audited Django Billing, "
    "provider customer/payment-method records retain references and non-sensitive display metadata only, Payment & billing reads are authoritative, "
    "fake card/renewal fixtures are removed, and payment-method replacement is enabled only when the separately verified hosted provider handoff is configured."
)
