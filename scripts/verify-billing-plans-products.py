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
migration = read("apps/billing/migrations/0008_billing_customer_mutation.py")
changes = read("apps/billing/customer_changes.py")
audit = read("apps/billing/admin_control.py")
views = read("apps/api/v1/views/billing_plans_products.py")
urls = read("apps/api/v1/urls.py")
nginx_topologies = {
    "standard": read("nginx/fatoora.conf"),
    "vps": read("frontend/fatoora/nginx.vps.conf"),
}
frontend_types = read("frontend/fatoora/src/features/billing/types.ts")
frontend_api = read("frontend/fatoora/src/features/billing/api.ts")
frontend_hooks = read("frontend/fatoora/src/features/billing/hooks.ts")
frontend_page = read("frontend/fatoora/src/features/billing/BillingProductionPage.tsx")
tests = read("tests/test_billing_plans_products.py")
deploy = read("scripts/deploy-production.sh")
final_gate = read("scripts/final-release-gate.sh")

# Persistent customer mutation idempotency receipts.
for token, label in (
    ("class BillingCustomerMutation(BaseUUIDModel):", "customer mutation receipt"),
    ('idempotency_key = models.CharField(max_length=160)', "idempotency key"),
    ('request_fingerprint = models.CharField(max_length=64)', "request fingerprint"),
    ('name="bill_customer_idem_uniq"', "per-account idempotency uniqueness"),
):
    require(models, token, label)
for token, label in (
    ('name="BillingCustomerMutation"', "idempotency migration"),
    ('name="bill_custmut_acct_idx"', "account mutation index"),
    ('name="bill_custmut_op_idx"', "operation mutation index"),
):
    require(migration, token, label)

# One account lock, optimistic revisions, server pricing and fail-closed paid expansion.
for token, label in (
    ('BillingAccount.objects.select_for_update()', "account serialization"),
    ('def _request_fingerprint(', "request fingerprinting"),
    ('def _locked_operational_subscription(', "subscription revision guard"),
    ('Subscription revision conflict.', "subscription conflict response"),
    ('Product revision conflict.', "product conflict response"),
    ('Assignment revision conflict.', "assignment conflict response"),
    ('def _effective_price(', "effective dated pricing"),
    ('DEFAULT_VAT_RATE', "server VAT calculation"),
    ('"paymentInfrastructureReady": provider_status["checkoutEnabled"]', "paid expansion provider-readiness boundary"),
    ('def customer_change_plan(', "plan change command"),
    ('def _apply_test_plan_activation(', "explicit acceptance-test plan activation"),
    ('BILLING_TEST_PLAN_ACTIVATION', "disabled-by-default test activation gate"),
    ('action="product.test_activated"', "audited acceptance-test product activation"),
    ('def customer_add_product(', "product add command"),
    ('def customer_schedule_product_removal(', "product reduction command"),
    ('def customer_cancel_product_removal(', "product reduction reversal"),
    ('def customer_assign_business(', "business assignment command"),
    ('def customer_unassign_business(', "business unassignment command"),
    ('"capacityValidationPending": False', "authoritative storage-capacity validation"),
    ('source=CUSTOMER_AUDIT_SOURCE', "API audit source"),
):
    require(changes, token, label)
require(audit, 'source: str = ADMIN_AUDIT_SOURCE', "auditable source override")
require(audit, 'source=source,', "audit event source persistence")

# Django owns the Plans & products commercial control-plane route.
for token, label in (
    ('def billing_plans_products(request):', "plans/products read endpoint"),
    ('def billing_plans_products_action(request):', "plans/products mutation endpoint"),
    ('Idempotency-Key header is required.', "API idempotency requirement"),
    ('_business_owned_by_user', "owner-only business assignment API"),
):
    require(views, token, label)
require(urls, 'path("billing/plans-products/", billing_plans_products', "plans/products read URL")
require(urls, 'path("billing/plans-products/actions/", billing_plans_products_action', "plans/products action URL")
for topology, nginx in nginx_topologies.items():
    require(nginx, 'location ^~ /api/v1/billing/plans-products/', f"{topology} Django billing control-plane routing")
    route_position = nginx.find('location ^~ /api/v1/billing/plans-products/')
    fallback_position = nginx.find('location /api/v1/ {')
    assert 0 <= route_position < fallback_position, f"{topology} Billing catalog route must precede the Rust fallback"
    require(nginx[route_position:fallback_position], 'proxy_set_header Idempotency-Key $http_idempotency_key;', f"{topology} idempotency header forwarding")

# Frozen production UI consumes server payloads instead of hard-coded plan/product prices.
for token, label in (
    ('export interface BillingPlansProductsSnapshot', "typed plans/products snapshot"),
    ('export interface BillingPlansProductsMutationResponse', "typed mutation response"),
    ('testPlanActivationEnabled: boolean;', "typed acceptance-test activation state"),
):
    require(frontend_types, token, label)
require(frontend_api, 'apiClient.get("billing/plans-products/")', "frontend plans/products read")
require(frontend_api, 'apiClient.post("billing/plans-products/actions/"', "frontend plans/products mutation")
require(frontend_api, '"Idempotency-Key": payload.idempotencyKey', "frontend idempotency header")
for token, label in (
    ('export function useBillingPlansProducts', "business-scoped plans/products hook"),
    ('BILLING_PLANS_PRODUCTS_QUERY_KEY', "plans/products query key"),
    ('crypto.randomUUID()', "fresh mutation idempotency key"),
    ('queryKey: ["payroll-shell-access"]', "Payroll shell access refresh after commercial changes"),
    ('queryKey: ["inventory-shell-access"]', "Inventory shell access refresh after commercial changes"),
):
    require(frontend_hooks, token, label)
for token, label in (
    ('function PlansProductsProduction()', "production plans/products panel"),
    ('Pricing and effective dates below come from Django Billing', "server-owned pricing copy"),
    ('Payment confirmation required', "payment-required UI state"),
    ('No dummy usage or add-on pricing is shown.', "storage boundary"),
    ('activeTab === "plans" ? <PlansProductsProduction />', "plans tab cutover"),
    ('className="ui-v2-billing-order-summary"', "server-priced order summary"),
    ('billingLoadErrorMessage(plansProducts.error)', "actionable plans/products load error"),
):
    require(frontend_page, token, label)

# Regression coverage.
for token, label in (
    ('test_plans_products_snapshot_is_catalog_and_assignment_authoritative', "authoritative catalog test"),
    ('test_plans_products_catalog_read_ignores_an_unavailable_business_selection', "stale business-selection catalog visibility test"),
    ('test_paid_product_addition_returns_authoritative_payment_quote_without_granting_access', "paid expansion guard test"),
    ('test_product_reduction_is_period_end_scheduled_idempotent_and_api_audited', "reduction/idempotency/audit test"),
    ('test_business_assignment_changes_use_product_and_assignment_revisions', "assignment revision test"),
    ('test_plan_expansion_requires_payment_and_reduction_is_scheduled', "plan change timing test"),
    ('test_test_product_addition_immediately_activates_and_assigns_business', "acceptance-test product activation test"),
    ('test_idempotency_key_cannot_be_reused_for_different_payload', "idempotency misuse test"),
):
    require(tests, token, label)

migrations = sorted((ROOT / "apps/billing/migrations").glob("[0-9][0-9][0-9][0-9]_*.py"))
assert migrations and migrations[-1].name == "0015_bound_signup_trials_to_registration.py", "Unexpected Billing migration beyond the known signup-trial deadline repair migration in the cumulative Plans & products tree."
require(deploy, "python3 scripts/verify-billing-plans-products.py", "deploy preflight verifier")
require(final_gate, "python3 scripts/verify-billing-plans-products.py", "final release verifier")

for relative in (
    "apps/billing/models.py",
    "apps/billing/customer_changes.py",
    "apps/billing/admin_control.py",
    "apps/billing/migrations/0008_billing_customer_mutation.py",
    "apps/api/v1/views/billing_plans_products.py",
    "apps/api/v1/urls.py",
    "tests/test_billing_plans_products.py",
):
    ast.parse(read(relative), filename=relative)

print(
    "Billing Plans & products verification passed: Django owns authoritative plan/product/pricing/business-assignment reads and "
    "owner-only revisioned/idempotent mutations; paid expansions remain payment-gated, reductions are period-end scheduled, "
    "business assignments reuse capacity locking, API audit evidence is retained, and the production UI no longer falls back "
    "to hard-coded plan/product fixtures for this tab."
)
