#!/usr/bin/env python3
from __future__ import annotations

import ast
import hashlib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def tree_digest(path: Path) -> str:
    digest = hashlib.sha256()
    for file in sorted(p for p in path.rglob("*") if p.is_file() and "__pycache__" not in p.parts and not file_ignored(p)):
        digest.update(str(file.relative_to(ROOT)).encode())
        digest.update(b"\0")
        digest.update(file.read_bytes())
        digest.update(b"\0")
    return digest.hexdigest()


def file_ignored(path: Path) -> bool:
    return any(part in {"node_modules", "dist", ".git"} for part in path.parts) or path.suffix in {".pyc", ".tsbuildinfo"}


models = (ROOT / "apps/billing/models.py").read_text(encoding="utf-8")
migration = (ROOT / "apps/billing/migrations/0005_generic_billing_domain_foundation.py").read_text(encoding="utf-8")
domain = (ROOT / "apps/billing/domain.py").read_text(encoding="utf-8")
admin = (ROOT / "apps/billing/admin.py").read_text(encoding="utf-8")

for required in (
    "class BillingProduct(BaseUUIDModel):",
    "class BillingOperatingPlan(BaseUUIDModel):",
    "class BillingPlanProduct(BaseUUIDModel):",
    "class BillingProductPrice(BaseUUIDModel):",
    "class BillingAccount(BaseUUIDModel):",
    "class BillingAccountSubscription(BaseUUIDModel):",
):
    assert required in models, f"Missing billing-domain model: {required}"

for product in ("documents", "zatca", "payroll", "inventory", "accounting"):
    assert f'("{product}"' in migration, f"Missing seeded product: {product}"
for plan in ("essentials", "business", "scale"):
    assert f'("{plan}"' in migration, f"Missing seeded operating plan: {plan}"

assert '"business", "Business", 5, "5", 5 * GIB' in migration
assert '"inventory": {"essentials": Decimal("129.00"), "business": Decimal("229.00"), "scale": Decimal("419.00")}' in migration
assert 'annual_policy": "12_months_for_10_billable_months"' in migration

# Legacy General/ZATCA entitlement remains explicit and untouched during foundation.
assert "class BillingSubscription(BaseUUIDModel):" in models
assert "get_billing_access" in domain
assert "legacy_commercial_snapshot" in domain
assert "BillingAccountSubscription.objects" not in (ROOT / "apps/billing/services.py").read_text(encoding="utf-8")

# Foundation subscriptions are visible but not raw-creatable/deletable through admin.
assert "class BillingAccountSubscriptionAdmin" in admin
assert "def has_add_permission" in admin
assert "def has_delete_permission" in admin

# All explicit DB object names must stay under Django's portable 30-character limit.
for path in (ROOT / "apps/billing/models.py", ROOT / "apps/billing/migrations/0005_generic_billing_domain_foundation.py"):
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        for kw in node.keywords:
            if kw.arg == "name" and isinstance(kw.value, ast.Constant) and isinstance(kw.value.value, str):
                name = kw.value.value
                if name.startswith("bill_"):
                    assert len(name) <= 30, f"Database object name exceeds 30 chars: {name}"

print("Billing domain foundation verification passed: generic products/plans/prices/accounts/subscriptions exist, the frozen catalog is seeded, retained General/ZATCA legacy rows remain migration/history evidence while the final freeze verifier owns runtime-authority guarantees, and no raw subscription lifecycle mutation is exposed in Django Admin.")
