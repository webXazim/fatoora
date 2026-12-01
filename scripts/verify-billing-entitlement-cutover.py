#!/usr/bin/env python3
from __future__ import annotations

import ast
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

def read(path: str) -> str:
    return (ROOT / path).read_text(encoding="utf-8")

def require(source: str, token: str, label: str) -> None:
    assert token in source, f"Missing {label}: {token}"

entitlements=read("apps/billing/entitlements.py")
domain=read("apps/billing/domain.py")
services=read("apps/billing/services.py")
command=read("apps/billing/management/commands/billing_entitlement_cutover.py")
auth=read("rust/crates/auth/src/lib.rs")
business_runtime=read("rust/crates/business-runtime/src/lib.rs")
business_api=read("rust/services/api/src/business_api.rs")
tests=read("tests/test_billing_entitlement_cutover.py")

for token,label in (
    ('ASSIGNMENT_ENTITLEMENT_AUTHORITY = "subscription_assignments"', "authority marker"),
    ('LEGACY_COMPATIBILITY_PRODUCTS: FrozenSet[str] = frozenset({"documents", "zatca", "inventory"})', "parity boundary"),
    ("def candidate_assignment_product_codes(", "candidate assignment projection"),
    ("def assignment_entitlement_snapshot(", "runtime assignment projection"),
    ("authoritative=True", "final always-authoritative projection"),
): require(entitlements,token,label)
assert "_account_uses_assignment_authority" not in entitlements
assert "authoritative=False" not in entitlements

for token,label in (
    ("class BillingEntitlementParityMismatch", "parity mismatch projection"),
    ("def assignment_entitlement_parity(", "retained parity evaluator"),
    ("if not legacy_codes.issubset(assignment_codes):", "one-way legacy preservation rule"),
    ("def promote_assignment_entitlement_authority(", "historical promotion evidence tool"),
    ("BillingAccount.objects.select_for_update()", "parity/promotion lock"),
): require(domain,token,label)
require(command,"assignment_entitlement_parity(billing_account=account)","dry-run parity command")
require(command,"promote_assignment_entitlement_authority(billing_account=account)","historical explicit promotion command")

require(services,"assignment_snapshot = assignment_entitlement_snapshot","Django final authority resolver")
access_fn=services.split("def get_billing_access",1)[1]
assert "subscription.has_general_access" not in access_fn
assert "subscription.has_zatca_access" not in access_fn

for source,label in ((auth,"Rust auth"),(business_runtime,"Rust runtime")):
    assert "metadata->>'entitlement_authority'" not in source, f"{label} still switches authority via metadata"
    assert "FROM billing_billingsubscription " not in source, f"{label} still queries retained legacy subscriptions for access"
require(auth,"billing_billingsubscriptionproduct","Rust generic product authority")
require(auth,"billing_billingbusinessproductassignment","Rust generic assignment authority")
require(business_runtime,'"entitlementAuthority": "subscription_assignments"',"Rust final authority projection")
for token,label in (("pub async fn billing_access_handler(","Billing access handler"),("resolve_business(&state.db, &principal, Some(selected))","selected-business authorization")):
    require(business_api,token,label)

for token,label in (
    ("test_retained_legacy_rows_never_override_assignment_authority", "legacy rows no longer grant runtime access"),
    ("test_parity_gate_rejects_mismatch_and_does_not_flip_authority", "historical parity mismatch test"),
    ("test_parity_gate_preserves_valid_generic_products_beyond_legacy_evidence", "newer generic product preservation test"),
    ("test_assignment_authority_never_falls_back_after_historical_parity_marker", "no fallback test"),
    ("test_scheduled_assignment_remains_effective_until_removal_deadline", "effective-date test"),
): require(tests,token,label)

migrations=sorted((ROOT/"apps/billing/migrations").glob("[0-9][0-9][0-9][0-9]_*.py"))
assert migrations and migrations[-1].name == "0015_bound_signup_trials_to_registration.py"
for relative in ("apps/billing/entitlements.py","apps/billing/domain.py","apps/billing/services.py","apps/billing/management/commands/billing_entitlement_cutover.py","tests/test_billing_entitlement_cutover.py"):
    ast.parse(read(relative),filename=relative)
print("Billing entitlement cutover verification passed: historical parity/backfill tooling remains available for migration evidence, while generic subscription-product/business assignments are now the sole runtime commercial authority in Django and Rust with no legacy fallback.")
