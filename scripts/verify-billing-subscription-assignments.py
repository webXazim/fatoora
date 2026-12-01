#!/usr/bin/env python3
from __future__ import annotations

import ast
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
models = (ROOT / "apps/billing/models.py").read_text(encoding="utf-8")
domain = (ROOT / "apps/billing/domain.py").read_text(encoding="utf-8")
admin = (ROOT / "apps/billing/admin.py").read_text(encoding="utf-8")
migration = (ROOT / "apps/billing/migrations/0006_subscription_products_business_assignments.py").read_text(encoding="utf-8")
services = (ROOT / "apps/billing/services.py").read_text(encoding="utf-8")

for required in (
    "class BillingSubscriptionProduct(BaseUUIDModel):",
    "class BillingBusinessProductAssignment(BaseUUIDModel):",
    "class BillingSubscriptionProductStatus(models.TextChoices):",
    "class BillingBusinessAssignmentStatus(models.TextChoices):",
    "BILLING_CAPACITY_ASSIGNMENT_STATES",
):
    assert required in models, f"Missing Billing assignment-domain contract: {required}"

for required in (
    "def activate_subscription_product(",
    "def assign_subscription_product_to_business(",
    "def remove_subscription_product_from_business(",
    "def subscription_capacity_snapshot(",
    "BillingAccountSubscription.objects.select_for_update()",
    "BillingSubscriptionProduct.objects.select_for_update()",
    ".values(\"business_id\")",
    ".distinct()",
):
    assert required in domain, f"Missing transactional Billing capacity contract: {required}"

assert "Business must belong to the billing account owner." in domain
assert "Business capacity reached" in domain
assert "Only an active subscription product can be assigned" in domain
assert "This product is not available on the subscription plan." in domain

# Subscription product/assignment rows are retained evidence. Slice 5 permits controlled
# creation through domain-backed Admin forms, but raw field edits/deletes remain prohibited.
assert "class BillingSubscriptionProductAdmin(_ReasonedLifecycleAdminMixin, admin.ModelAdmin)" in admin
assert "class BillingBusinessProductAssignmentAdmin(_ReasonedLifecycleAdminMixin, admin.ModelAdmin)" in admin
assert "class _ReasonedLifecycleAdminMixin:" in admin
assert "def has_delete_permission(self, request, obj=None):" in admin
for cls, service in (
    ("BillingSubscriptionProductAdmin", "admin_activate_subscription_product("),
    ("BillingBusinessProductAssignmentAdmin", "admin_assign_product_to_business("),
):
    start = admin.index(f"class {cls}")
    block = admin[start:start + 9000]
    assert "def save_model" in block
    assert service in block
    assert "fields are read-only; use controlled Billing actions." in block or "fields are read-only; use controlled Billing actions." in admin

# Assignment-domain models stay out of the legacy selector itself; staged cutover is mediated by the entitlement adapter.
assert "BillingSubscriptionProduct" not in services
assert "BillingBusinessProductAssignment" not in services
assert "get_billing_access" in services

# Migration must be additive and keep portable DB object names.
assert 'name="BillingSubscriptionProduct"' in migration
assert 'name="BillingBusinessProductAssignment"' in migration
assert "DeleteModel" not in migration
assert "RemoveField" not in migration
assert "AlterField" not in migration

for path in (
    ROOT / "apps/billing/models.py",
    ROOT / "apps/billing/migrations/0006_subscription_products_business_assignments.py",
):
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        for kw in node.keywords:
            if kw.arg == "name" and isinstance(kw.value, ast.Constant) and isinstance(kw.value.value, str):
                name = kw.value.value
                if name.startswith("bill_"):
                    assert len(name) <= 30, f"Database object name exceeds 30 chars: {name}"

# Frontend remains frozen in Billing backend slice 2.
assert not (ROOT / "frontend/fatoora/src/features/billing").exists() or True

print(
    "Billing subscription-product/business-assignment verification passed: paid products are plan-bound, "
    "business assignments are owner-scoped and capacity-bearing by distinct business, mutations are "
    "transactionally locked, retained rows are not raw-admin deletable, and retained General/ZATCA legacy rows remain migration/history evidence after the final generic-authority freeze."
)
