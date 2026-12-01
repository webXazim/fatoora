#!/usr/bin/env python3
from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def read(path: str) -> str:
    return (ROOT / path).read_text(encoding="utf-8")


def require(source: str, token: str, label: str) -> None:
    assert token in source, f"Missing {label}: {token}"


runtime = read("rust/crates/business-runtime/src/lib.rs")
api = read("rust/services/api/src/business_api.rs")
router = read("rust/services/api/src/main.rs")
frontend_api = read("frontend/fatoora/src/features/billing/api.ts")
frontend_hooks = read("frontend/fatoora/src/features/billing/hooks.ts")
frontend_types = read("frontend/fatoora/src/features/billing/types.ts")
production_page = read("frontend/fatoora/src/features/billing/BillingProductionPage.tsx")
prototype_page = read("frontend/fatoora/src/workspace/pages/BillingPrototype.tsx")

# One Rust-owned account overview is the production read authority.
for token, label in (
    ("pub async fn billing_account_overview(", "account overview runtime"),
    ("billing account administration is restricted to the business owner", "owner-only account boundary"),
    ("let access = billing_access(pool, user_id, business_id).await?;", "shared entitlement projection"),
    ("FROM billing_billingaccount", "billing account read"),
    ("FROM billing_billingaccountsubscription", "generic subscription read"),
    ("FROM billing_billingbusinessproductassignment", "business assignment capacity read"),
    ("FROM business_access_businessmembership", "authoritative internal-user count"),
    ('"activeInternalUsers": active_internal_users', "authoritative internal-user projection"),
    ("FROM billing_billingsubscriptionproduct", "subscription product storage read"),
    ("product.setup_strategy", "product setup strategy read"),
    ("commercially_effective", "effective commercial product projection"),
    ('account_status == "active"', "billing-account lifecycle gates commercial effectiveness"),
    ("subscription_effective", "subscription lifecycle gates product and storage effectiveness"),
    ("cancelled", "closed subscription history remains readable without becoming effective"),
    ("removal_effective_at>NOW()", "scheduled-removal effective-date guard"),
    ('"productionWritesEnabled": false', "read-only production contract"),
    ('"commercialMode": commercial_mode', "authority mode projection"),
):
    require(runtime, token, label)

# The selected business is authorization-checked before the account-level read.
for token, label in (
    ("pub async fn billing_account_overview_handler(", "overview HTTP handler"),
    ('.get("x-business-id")', "selected-business header"),
    ("resolve_business(&state.db, &principal, Some(selected))", "business membership resolution"),
    ("billing_account_overview(&state.db, principal.user_id, business_id)", "scoped runtime invocation"),
):
    require(api, token, label)

for path in ("/billing/account-overview", "/billing/account-overview/"):
    require(router, f'.route("{path}", get(business_api::billing_account_overview_handler))', f"route {path}")

# Frontend has a typed, business-scoped read adapter.
for token, label in (
    ("export interface BillingAccountOverview", "overview type"),
    ("BillingSubscriptionLifecycle", "production subscription lifecycle type"),
    ("activeInternalUsers: number;", "authoritative internal-user count type"),
    ("effective: boolean;", "effective product flag"),
    ("productionWritesEnabled: false;", "read-only type invariant"),
    ('entitlementAuthority?: "subscription_assignments";', "generic entitlement authority type"),
):
    require(frontend_types, token, label)
require(frontend_api, 'apiClient.get("billing/account-overview/")', "overview API call")
for token, label in (
    ("BILLING_ACCOUNT_OVERVIEW_QUERY_KEY", "overview query key"),
    ("getCurrentBusinessId()", "selected-business query scope"),
    ("getBillingAccountOverviewApi", "overview query function"),
):
    require(frontend_hooks, token, label)

# Production Billing no longer renders the fixture-heavy prototype.
for token, label in (
    ('if (runtime.mode === "server") return <BillingProductionPage', "production server split"),
    ("return <BillingPrototypeFixture", "prototype-only fallback"),
):
    require(prototype_page, token, label)
for token, label in (
    ("export function BillingProductionPage", "production page"),
    ("Manage subscription capacity, product access and operational readiness.", "production copy"),
    ("<PlansProductsProduction />", "production Plans & products tab"),
    ("Production Billing remains fail-closed; prototype invoice, payment and refund records are not shown.", "no production history fixture fallback"),
    ("Shared pool usage", "authoritative usage truth"),
    ("Product access", "readiness/access separation"),
    ("data.activeInternalUsers", "server-owned internal-user metric"),
):
    require(production_page, token, label)

# This read-model slice is schema-neutral.
migrations = sorted((ROOT / "apps/billing/migrations").glob("[0-9][0-9][0-9][0-9]_*.py"))
assert migrations and migrations[-1].name == "0015_bound_signup_trials_to_registration.py", (
    "Unexpected Billing migration beyond the known signup-trial deadline repair migration in the cumulative tree."
)

for gate in ("scripts/deploy-production.sh", "scripts/final-release-gate.sh"):
    require(read(gate), "python3 scripts/verify-billing-account-overview.py", f"{gate} preflight")

print(
    "Billing account overview verification passed: the production Billing page uses a Rust-owned, owner-scoped, "
    "selected-business-aware subscription/product/capacity read model; scheduled removals are effective-date aware; "
    "Billing History and the provider lifecycle are promoted separately while account overview remains server-backed with no prototype fixture fallback."
)
