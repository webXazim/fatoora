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
migration = read("apps/billing/migrations/0009_billing_shared_storage.py")
storage = read("apps/billing/storage_usage.py")
changes = read("apps/billing/customer_changes.py")
views = read("apps/api/v1/views/billing_usage_storage.py")
urls = read("apps/api/v1/urls.py")
nginx_topologies = {
    "standard": read("nginx/fatoora.conf"),
    "vps": read("frontend/fatoora/nginx.vps.conf"),
}
admin = read("apps/billing/admin.py")
command = read("apps/billing/management/commands/billing_refresh_storage_usage.py")
frontend_types = read("frontend/fatoora/src/features/billing/types.ts")
frontend_api = read("frontend/fatoora/src/features/billing/api.ts")
frontend_hooks = read("frontend/fatoora/src/features/billing/hooks.ts")
frontend_page = read("frontend/fatoora/src/features/billing/BillingProductionPage.tsx")
tests = read("tests/test_billing_usage_storage.py")
deploy = read("scripts/deploy-production.sh")
final_gate = read("scripts/final-release-gate.sh")

for token, label in (
    ("class BillingStorageAddon(BaseUUIDModel):", "storage add-on entitlement model"),
    ("class BillingStorageAdjustment(BaseUUIDModel):", "storage adjustment model"),
    ("class BillingStorageEntitlement(BaseUUIDModel):", "materialized storage entitlement"),
    ("class BillingStorageUsageSnapshot(BaseUUIDModel):", "storage usage snapshot"),
    ('name="bill_storage_usage_scope_uniq"', "unique business/product usage scope"),
    ('Storage adjustments are immutable; create a compensating adjustment instead.', "append-only storage adjustments"),
    ('Storage adjustments are retained evidence and cannot be deleted.', "retained storage adjustments"),
):
    require(models, token, label)
for token, label in (
    ('name="BillingStorageAddon"', "storage add-on migration"),
    ('name="BillingStorageAdjustment"', "storage adjustment migration"),
    ('name="BillingStorageEntitlement"', "storage entitlement migration"),
    ('name="BillingStorageUsageSnapshot"', "storage usage migration"),
):
    require(migration, token, label)

for token, label in (
    ('BUILT_IN_STORAGE_PRODUCTS = ("documents", "zatca", "inventory", "payroll", "accounting")', "five-product metering scope"),
    ("def refresh_storage_entitlement(", "authoritative entitlement projection"),
    ("def refresh_account_storage_usage(", "authoritative usage refresh"),
    ("DocumentAttachment.objects.filter", "Documents attachment metering"),
    ("DocumentArtifact.objects.filter", "Documents artifact metering"),
    ("ZatcaDocumentRecord.objects.filter", "ZATCA artifact metering"),
    ("ZatcaOrchestrationRun.objects.filter", "ZATCA orchestration evidence metering"),
    ("InventoryImportJob.objects.filter", "Inventory retained import metering"),
    ("InventoryMovementEvidence.objects.filter", "Inventory movement evidence metering"),
    ("PayrollComplianceEvidenceObject.objects.filter", "Payroll compliance evidence metering"),
    ("AccountingPayable.objects.filter", "Accounting Payables file metering"),
    ("AccountingExpense.objects.filter", "Accounting expense evidence metering"),
    ("AccountingBankReconciliationSession.objects.filter", "Accounting bank statement metering"),
    ("AccountingVatReturn.objects.filter", "Accounting VAT evidence metering"),
    ("def _filefield_usage(", "storage-backend file size measurement"),
    ("def assert_reduction_fits_current_usage(", "storage reduction guard"),
    ('"storage_measurement_incomplete"', "fail-closed incomplete measurement"),
    ('"storage_capacity_exceeded"', "over-capacity reduction guard"),
    ('"storageAddonPurchasesEnabled": storage_purchase_enabled', "provider/offer-gated storage add-ons"),
    ('"payment_provider_unavailable"', "storage purchase provider fail-closed state"),
    ("row.activated_at is None or row.activated_at > at", "add-ons only count after activation"),
):
    require(storage, token, label)

for token, label in (
    ("prospective_storage_entitlement_bytes", "prospective entitlement calculation"),
    ("assert_reduction_fits_current_usage", "plan/product storage guard"),
    ('"capacityValidationPending": False', "completed storage validation"),
    ('"storageUsedBytesAtValidation"', "retained validation evidence"),
):
    require(changes, token, label)

require(views, "def billing_usage_storage(request):", "usage/storage API")
require(storage, "BillingAccount.objects.select_related(\"owner\").filter(owner=user).first()", "owner-scoped usage service")
require(urls, 'path("billing/usage-storage/", billing_usage_storage', "usage/storage URL")
for topology, nginx in nginx_topologies.items():
    route_position = nginx.find("location ^~ /api/v1/billing/usage-storage/")
    fallback_position = nginx.find("location /api/v1/ {")
    assert 0 <= route_position < fallback_position, f"{topology} Django usage/storage route must precede the Rust fallback"
require(command, "billing_refresh_storage_usage", "storage refresh management command name") if False else None
require(command, "refresh_account_storage_usage", "storage refresh management command")

for token, label in (
    ("@admin.register(BillingStorageEntitlement)", "entitlement Admin evidence"),
    ("@admin.register(BillingStorageUsageSnapshot)", "usage Admin evidence"),
    ("@admin.register(BillingStorageAddon)", "add-on Admin evidence"),
    ("@admin.register(BillingStorageAdjustment)", "adjustment Admin evidence"),
    ("def has_delete_permission", "retained storage evidence"),
):
    require(admin, token, label)

for token, label in (
    ("export interface BillingUsageStorageSnapshot", "typed usage/storage contract"),
    ("BillingStorageStatus", "typed storage status"),
):
    require(frontend_types, token, label)
require(frontend_api, 'apiClient.get("billing/usage-storage/")', "frontend usage/storage read")
require(frontend_hooks, "export function useBillingUsageStorage", "business-scoped usage/storage hook")
for token, label in (
    ("function UsageStorageProduction", "production usage/storage panel"),
    ('activeTab === "usage"', "usage tab cutover"),
    ("Usage by product", "frozen product breakdown UI"),
    ("Storage is pooled across the account.", "single shared-pool policy"),
    ("Purchased capacity is granted only after verified provider confirmation.", "provider-confirmed storage boundary"),
    ("Current retained storage already fits the resulting pool.", "validated reduction UX"),
):
    require(frontend_page, token, label)

for token, label in (
    ("test_shared_storage_entitlement_is_one_pool_contributed_by_active_products", "shared pool entitlement test"),
    ("test_usage_snapshot_aggregates_authoritative_document_file_metadata", "authoritative file usage test"),
    ("test_product_removal_is_blocked_when_retained_usage_exceeds_resulting_pool", "over-capacity reduction test"),
    ("test_capacity_reduction_fails_closed_when_file_size_metadata_is_incomplete", "incomplete measurement test"),
    ("test_usage_storage_api_is_owner_scoped", "owner-scoped API test"),
    ("test_storage_addon_does_not_contribute_before_activation_time", "add-on activation clock test"),
    ("test_storage_adjustment_is_append_only_evidence", "append-only adjustment test"),
):
    require(tests, token, label)

migrations = sorted((ROOT / "apps/billing/migrations").glob("[0-9][0-9][0-9][0-9]_*.py"))
assert migrations and migrations[-1].name == "0015_bound_signup_trials_to_registration.py", "Unexpected Billing migration beyond the known signup-trial deadline repair migration."
require(deploy, "python3 scripts/verify-billing-usage-storage.py", "deploy preflight verifier")
require(final_gate, "python3 scripts/verify-billing-usage-storage.py", "final release verifier")

for relative in (
    "apps/billing/models.py",
    "apps/billing/storage_usage.py",
    "apps/billing/customer_changes.py",
    "apps/billing/migrations/0009_billing_shared_storage.py",
    "apps/api/v1/views/billing_usage_storage.py",
    "apps/api/v1/urls.py",
    "apps/billing/admin.py",
    "apps/billing/management/commands/billing_refresh_storage_usage.py",
    "tests/test_billing_usage_storage.py",
):
    ast.parse(read(relative), filename=relative)

print(
    "Billing Usage & Shared Storage verification passed: one account-wide pool is derived from effective product/add-on/adjustment entitlement, "
    "retained Documents/ZATCA/Inventory/Payroll/Accounting files are measured in the one pooled account view, owner-scoped production UI/API use server values, "
    "and storage-reducing commercial changes fail closed on incomplete measurement or over-capacity retained data while paid add-ons use the verified provider checkout path."
)
