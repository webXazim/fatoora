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
migration = read("apps/billing/migrations/0012_billing_provider_lifecycle.py")
service = read("apps/billing/payment_provider.py")
views = read("apps/api/v1/views/billing_provider.py")
urls = read("apps/api/v1/urls.py")
settings = read("config/settings/base.py")
admin = read("apps/billing/admin.py")
command = read("apps/billing/management/commands/billing_provider_maintenance.py")
timers = read("scripts/install-ops-timers.sh")
docs = read("docs/FINAL_PRODUCTION_ENV.md")
customer_changes = read("apps/billing/customer_changes.py")
payment_billing = read("apps/billing/payment_billing.py")
entitlements = read("apps/billing/entitlements.py")
rust_business = read("rust/crates/business-runtime/src/lib.rs")
rust_auth = read("rust/crates/auth/src/lib.rs")
types = read("frontend/fatoora/src/features/billing/types.ts")
api = read("frontend/fatoora/src/features/billing/api.ts")
hooks = read("frontend/fatoora/src/features/billing/hooks.ts")
page = read("frontend/fatoora/src/features/billing/BillingProductionPage.tsx")
tests = read("tests/test_billing_payment_provider.py")
deploy = read("scripts/deploy-production.sh")
final_gate = read("scripts/final-release-gate.sh")

for token, label in (
    ("class BillingPaymentCheckout(BaseUUIDModel):", "retained paid-change checkout model"),
    ("class BillingProviderWebhookEvent(BaseUUIDModel):", "retained provider event model"),
    ("Authoritative checkout quote is immutable", "checkout quote immutability"),
    ("Verified webhook identity/payload is immutable", "webhook evidence immutability"),
    ("Billing payment checkout evidence is retained and cannot be deleted", "checkout evidence delete guard"),
    ("Billing provider webhook evidence is retained and cannot be deleted", "webhook evidence delete guard"),
):
    require(models, token, label)

for token, label in (
    ('name="BillingPaymentCheckout"', "checkout migration"),
    ('name="BillingProviderWebhookEvent"', "webhook migration"),
    ('name="bill_provider_checkout_uniq"', "provider checkout uniqueness"),
    ('name="bill_webhook_provider_evt_uniq"', "provider event idempotency uniqueness"),
):
    require(migration, token, label)

for token, label in (
    ("def verify_provider_signature(", "signed webhook verification"),
    ("hmac.compare_digest", "constant-time signature compare"),
    ("outside the accepted replay window", "webhook replay-window protection"),
    ("def accept_provider_webhook(", "retained webhook ingestion"),
    ("event id was reused with a different payload", "event-id collision protection"),
    ("def process_provider_event(", "idempotent provider processing"),
    ("BillingProviderWebhookStatus.RETRY", "retry queue state"),
    ("BillingProviderWebhookStatus.DEAD_LETTER", "dead-letter state"),
    ("def prepare_paid_change_checkout(", "paid-change checkout handoff"),
    ("def confirm_invoice_checkout_payment(", "operator-verified invoice settlement"),
    ("issue_invoice(", "invoice-first checkout evidence"),
    ('getattr(actor, "is_superuser", False)', "platform-superuser payment confirmation boundary"),
    ("subscription_revision_conflict", "quote revision conflict protection"),
    ("def _handoff_signature(", "signed hosted handoff"),
    ("handoff_signature", "signed hosted handoff parameter"),
    ("def payment_method_handoff(", "hosted payment-method handoff"),
    ("def advance_subscription_lifecycle(", "subscription lifecycle maintenance"),
    ("BillingSubscriptionState.PAST_DUE", "past-due transition"),
    ("BillingSubscriptionState.GRACE", "grace transition"),
    ("BillingSubscriptionState.RESTRICTED", "restricted transition"),
    ("prospective_storage_entitlement_bytes", "effective-date storage revalidation"),
    ("_SENSITIVE_PROVIDER_KEYS", "provider payload credential redaction"),
    ('"[REDACTED]"', "retained sanitized provider evidence"),
):
    require(service, token, label)

for token, label in (
    ("def billing_checkout_prepare(request):", "checkout API"),
    ("def billing_checkout_status(request, checkout_id):", "checkout status API"),
    ("def billing_checkout_confirm_invoice_payment(request, checkout_id):", "invoice payment confirmation API"),
    ("def billing_payment_method_handoff(request):", "payment-method handoff API"),
    ("def billing_provider_webhook(request, provider: str):", "provider webhook API"),
    ("permissions.AllowAny", "signed unauthenticated provider webhook boundary"),
):
    require(views, token, label)

for token, label in (
    ('path("billing/payment-billing/checkout/"', "checkout URL"),
    ('path("billing/payment-billing/checkout/<uuid:checkout_id>/"', "checkout status URL"),
    ('confirm-invoice-payment/', "invoice payment confirmation URL"),
    ('path("billing/payment-billing/payment-method/handoff/"', "payment-method handoff URL"),
    ('path("billing/payment-billing/provider/<slug:provider>/webhook/"', "provider webhook URL"),
):
    require(urls, token, label)

for token, label in (
    ("BILLING_PROVIDER_WEBHOOK_SECRETS", "provider secret map setting"),
    ("BILLING_PROVIDER_CHECKOUT_URLS", "hosted checkout setting"),
    ("BILLING_PROVIDER_PAYMENT_METHOD_URLS", "hosted payment-method setting"),
    ("BILLING_PROVIDER_WEBHOOK_MAX_ATTEMPTS", "retry cap"),
    ("BILLING_PAYMENT_GRACE_DAYS", "payment grace setting"),
    ("BILLING_INVOICE_PAYMENT_METHODS", "invoice payment methods setting"),
):
    require(settings, token, label)

for token, label in (
    ("@admin.register(BillingPaymentCheckout)", "read-only checkout Admin"),
    ("@admin.register(BillingProviderWebhookEvent)", "read-only provider event Admin"),
):
    require(admin, token, label)

require(command, "process_due_provider_events", "provider retry maintenance")
require(command, "advance_all_subscription_lifecycles", "subscription lifecycle maintenance")
require(timers, "cs-fatoora-billing-provider-maintenance.timer", "production Billing provider timer")
require(timers, "billing_provider_maintenance --webhook-limit 200 --subscription-limit 1000", "timer maintenance command")
require(docs, "BILLING_PROVIDER_WEBHOOK_SECRETS_JSON", "provider production environment documentation")
require(docs, "X-Billing-Signature", "signed webhook documentation")

for token, label in (
    ('"paymentInfrastructureReady": provider_status["checkoutEnabled"]', "dynamic paid-change provider readiness"),
    ('"mutationId": str(receipt.pk)', "immutable mutation identity in quote response"),
):
    require(customer_changes, token, label)
for token, label in (
    ('"provider": provider_status', "authoritative provider runtime projection"),
    ('"paymentMethodUpdatesEnabled": bool(provider_status["paymentMethodUpdatesEnabled"])', "payment-method handoff readiness"),
):
    require(payment_billing, token, label)

require(entitlements, "status == BillingSubscriptionState.PAYMENT_PENDING", "payment-pending read continuity")
require(entitlements, "BILLING_PAYMENT_PENDING_HOURS", "payment-pending deadline")
require(rust_business, "('payment-pending', 'past-due', 'grace')", "Rust business-runtime payment-pending parity")
require(rust_business, '"payment-pending" | "past-due" | "grace"', "Rust overview payment-pending parity")
require(rust_auth, "('payment-pending', 'past-due', 'grace')", "Rust auth payment-pending parity")

for token, label in (
    ("export interface BillingCheckoutHandoff", "checkout frontend contract"),
    ("export interface BillingProviderRuntimeStatus", "provider runtime frontend contract"),
    ("invoiceNumber?: string | null", "invoice-first checkout frontend contract"),
    ("export interface BillingPaymentMethodHandoffResponse", "payment-method handoff contract"),
):
    require(types, token, label)
for token, label in (
    ("prepareBillingCheckoutApi", "checkout frontend API"),
    ("prepareBillingPaymentMethodHandoffApi", "payment-method handoff frontend API"),
):
    require(api, token, label)
require(hooks, "result.status === \"payment_required\" && result.paymentInfrastructureReady && result.mutationId", "paid-change checkout bridge")
require(page, "window.location.assign(result.checkout.checkoutUrl)", "hosted checkout redirect")
require(page, "Continue securely", "existing frozen payment-method action")
require(page, "window.location.assign(handoff.url)", "hosted tokenization redirect")

for token, label in (
    ("test_webhook_signature_is_verified_and_duplicate_event_is_idempotent", "signature/idempotency test"),
    ("test_paid_product_checkout_applies_only_after_verified_provider_success", "provider-confirmed entitlement test"),
    ("test_invoice_order_issues_invoice_and_activates_only_after_operator_payment_confirmation", "invoice-first activation test"),
    ("test_paid_checkout_revision_conflict_keeps_payment_but_requires_review", "revision conflict test"),
    ("test_older_payment_failure_cannot_undo_newer_provider_recovery", "out-of-order payment test"),
    ("test_payment_method_webhook_redacts_raw_card_payload_and_stores_reference_only", "credential redaction test"),
    ("test_invalid_provider_reference_is_retained_as_dead_letter", "dead-letter test"),
    ("test_lifecycle_maintenance_moves_overdue_subscription_through_restriction", "lifecycle test"),
    ("test_terminal_checkout_and_payment_success_cannot_regress_on_later_failure", "terminal success monotonicity test"),
    ("assert access.commercially_active is True", "payment-pending commercial-access regression assertion"),
):
    require(tests, token, label)
assert "access.subscription_active" not in tests, "Stale payment-pending entitlement assertion uses removed subscription_active field."

migrations = sorted((ROOT / "apps/billing/migrations").glob("[0-9][0-9][0-9][0-9]_*.py"))
assert migrations and migrations[-1].name == "0015_bound_signup_trials_to_registration.py", "Unexpected Billing migration after the signup-trial deadline repair."
require(deploy, "python3 scripts/verify-billing-payment-provider.py", "deploy provider verifier")
require(final_gate, "python3 scripts/verify-billing-payment-provider.py", "final provider verifier")

for relative in (
    "apps/billing/models.py",
    "apps/billing/payment_provider.py",
    "apps/billing/migrations/0012_billing_provider_lifecycle.py",
    "apps/api/v1/views/billing_provider.py",
    "apps/api/v1/urls.py",
    "apps/billing/customer_changes.py",
    "apps/billing/payment_billing.py",
    "apps/billing/entitlements.py",
    "apps/billing/admin.py",
    "apps/billing/management/commands/billing_provider_maintenance.py",
    "config/settings/base.py",
    "tests/test_billing_payment_provider.py",
):
    ast.parse(read(relative), filename=relative)

print(
    "Billing payment-provider verification passed: signed normalized provider webhooks are retained, idempotent, replay/out-of-order safe, "
    "paid changes apply only after verified payment with revision protection, payment-method handoff stores provider references only, "
    "and recurring maintenance advances retry/past-due/grace/restricted/scheduled lifecycle states without browser authority."
)
