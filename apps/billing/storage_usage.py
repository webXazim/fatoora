from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from django.db import transaction
from django.db.models import Count, Q, Sum
from django.utils import timezone

from apps.common.product_scope import FATOORA_PRODUCTS
from apps.documents.enums import DocumentMode
from apps.documents.models import BusinessAccount, DocumentArtifact, DocumentAttachment
from apps.business_access.models import BusinessMembership
from apps.zatca.models import ZatcaDocumentRecord, ZatcaOrchestrationRun
from apps.zatca.services.phase2.config import get_artifact_root

from .domain import account_subscription_is_operational, subscription_capacity_snapshot
from .models import (
    BillingAccount,
    BillingAccountSubscription,
    BillingProduct,
    BillingStorageAddon,
    BillingStorageAddonStatus,
    BillingStorageAddonOffer,
    BillingStorageAdjustment,
    BillingStorageEntitlement,
    BillingStorageUsageSnapshot,
    BillingSubscriptionProduct,
    BillingSubscriptionProductStatus,
)


BUILT_IN_STORAGE_PRODUCTS = FATOORA_PRODUCTS


@dataclass(frozen=True)
class StorageUsageMeasurement:
    product_code: str
    used_bytes: int
    source: str
    is_complete: bool
    metadata: dict[str, Any]


def _effective_subscription_product(row: BillingSubscriptionProduct, *, at=None) -> bool:
    at = at or timezone.now()
    if row.status == BillingSubscriptionProductStatus.ACTIVE:
        return True
    return bool(
        row.status == BillingSubscriptionProductStatus.SCHEDULED_REMOVAL
        and row.removal_effective_at
        and row.removal_effective_at > at
    )


def _effective_storage_addon(row: BillingStorageAddon, *, at=None) -> bool:
    at = at or timezone.now()
    if row.activated_at is None or row.activated_at > at:
        return False
    if row.status == BillingStorageAddonStatus.ACTIVE:
        return True
    return bool(
        row.status == BillingStorageAddonStatus.SCHEDULED_REMOVAL
        and row.removal_effective_at
        and row.removal_effective_at > at
    )


def _effective_adjustment_total(*, billing_account: BillingAccount, at=None) -> int:
    at = at or timezone.now()
    rows = BillingStorageAdjustment.objects.filter(
        billing_account=billing_account,
        effective_from__lte=at,
    ).filter(Q(effective_until__isnull=True) | Q(effective_until__gt=at))
    return int(rows.aggregate(total=Sum("bytes_delta"))["total"] or 0)


def _storage_components(*, subscription: BillingAccountSubscription, at=None, excluded_product_code: str | None = None, plan_storage_contribution_bytes: int | None = None) -> tuple[int, int, int, int]:
    at = at or timezone.now()
    included = 0
    if account_subscription_is_operational(subscription):
        products = BillingSubscriptionProduct.objects.select_related("product").filter(subscription=subscription)
        for row in products:
            if not _effective_subscription_product(row, at=at):
                continue
            if excluded_product_code and row.product.code == excluded_product_code:
                continue
            contribution = int(row.storage_contribution_bytes)
            if plan_storage_contribution_bytes is not None and row.product.storage_contribution_enabled:
                contribution = int(plan_storage_contribution_bytes)
            included += max(contribution, 0)

    addon = sum(
        int(row.capacity_bytes)
        for row in BillingStorageAddon.objects.filter(subscription=subscription)
        if _effective_storage_addon(row, at=at)
    )
    adjustment = _effective_adjustment_total(billing_account=subscription.billing_account, at=at)
    total = max(included + addon + adjustment, 0)
    return included, addon, adjustment, total


@transaction.atomic
def refresh_storage_entitlement(*, subscription: BillingAccountSubscription) -> BillingStorageEntitlement:
    locked_subscription = (
        BillingAccountSubscription.objects.select_for_update()
        .select_related("billing_account", "plan")
        .get(pk=subscription.pk)
    )
    BillingAccount.objects.select_for_update().get(pk=locked_subscription.billing_account_id)
    included, addon, adjustment, total = _storage_components(subscription=locked_subscription)
    now = timezone.now()
    row, created = BillingStorageEntitlement.objects.select_for_update().get_or_create(
        subscription=locked_subscription,
        defaults={
            "included_product_bytes": included,
            "addon_bytes": addon,
            "adjustment_bytes": adjustment,
            "total_bytes": total,
            "calculated_at": now,
            "revision": 1,
            "metadata": {"source": "billing_subscription_projection"},
        },
    )
    if not created:
        changed = (
            int(row.included_product_bytes) != included
            or int(row.addon_bytes) != addon
            or int(row.adjustment_bytes) != adjustment
            or int(row.total_bytes) != total
        )
        row.included_product_bytes = included
        row.addon_bytes = addon
        row.adjustment_bytes = adjustment
        row.total_bytes = total
        row.calculated_at = now
        row.metadata = {"source": "billing_subscription_projection"}
        if changed:
            row.revision += 1
        row.full_clean()
        row.save(update_fields=[
            "included_product_bytes", "addon_bytes", "adjustment_bytes", "total_bytes",
            "calculated_at", "revision", "metadata", "updated_at",
        ])
    return row


def prospective_storage_entitlement_bytes(*, subscription: BillingAccountSubscription, excluded_product_code: str | None = None, plan_storage_contribution_bytes: int | None = None, at=None) -> int:
    return _storage_components(
        subscription=subscription,
        excluded_product_code=excluded_product_code,
        plan_storage_contribution_bytes=plan_storage_contribution_bytes,
        at=at,
    )[3]


def _sum_known_sizes(queryset) -> tuple[int, int, int]:
    summary = queryset.aggregate(
        total=Sum("size_bytes"),
        rows=Count("pk"),
        unknown=Count("pk", filter=Q(size_bytes__isnull=True)),
    )
    return int(summary["total"] or 0), int(summary["rows"] or 0), int(summary["unknown"] or 0)


def _document_usage(*, business: BusinessAccount, zatca: bool) -> StorageUsageMeasurement:
    modes = [DocumentMode.ZATCA_PHASE2_SANDBOX, DocumentMode.ZATCA_PHASE2_PRODUCTION] if zatca else [DocumentMode.GENERAL]
    attachments = DocumentAttachment.objects.filter(document__business=business, document__document_mode__in=modes)
    artifacts = DocumentArtifact.objects.filter(document__business=business, document__document_mode__in=modes)
    attachment_bytes, attachment_rows, attachment_unknown = _sum_known_sizes(attachments)
    artifact_bytes, artifact_rows, artifact_unknown = _sum_known_sizes(artifacts)
    code = "zatca" if zatca else "documents"
    return StorageUsageMeasurement(
        product_code=code,
        used_bytes=attachment_bytes + artifact_bytes,
        source="documents_file_metadata",
        is_complete=(attachment_unknown + artifact_unknown) == 0,
        metadata={
            "attachments": attachment_rows,
            "artifacts": artifact_rows,
            "unknownSizeRows": attachment_unknown + artifact_unknown,
        },
    )


def _safe_phase2_size(reference: str, *, root: Path) -> tuple[int, bool]:
    ref = str(reference or "").strip().replace("\\", "/").lstrip("/")
    if not ref:
        return 0, True
    relative = Path(ref)
    if relative.is_absolute() or ".." in relative.parts:
        return 0, False
    try:
        full = (root / relative).resolve()
        full.relative_to(root)
        if not full.exists() or not full.is_file():
            return 0, False
        return max(int(full.stat().st_size), 0), True
    except (OSError, ValueError):
        return 0, False


def _zatca_phase2_artifact_usage(*, business: BusinessAccount) -> StorageUsageMeasurement:
    references: set[str] = set()
    for values in ZatcaDocumentRecord.objects.filter(business=business).values_list(
        "xml_artifact_path", "signed_xml_artifact_path", "submitted_xml_artifact_path", "cleared_xml_artifact_path"
    ):
        references.update(str(value or "").strip() for value in values if str(value or "").strip())
    references.update(
        str(value or "").strip()
        for value in ZatcaOrchestrationRun.objects.filter(business=business).values_list("compliance_artifact_path", flat=True)
        if str(value or "").strip()
    )
    root = get_artifact_root().resolve()
    total = 0
    missing = 0
    for reference in references:
        size, complete = _safe_phase2_size(reference, root=root)
        total += size
        if not complete:
            missing += 1
    return StorageUsageMeasurement(
        product_code="zatca",
        used_bytes=total,
        source="zatca_phase2_artifact_stat",
        is_complete=missing == 0,
        metadata={"artifactReferences": len(references), "unresolvedArtifactReferences": missing},
    )










def measure_business_storage(*, business: BusinessAccount) -> dict[str, StorageUsageMeasurement]:
    general = _document_usage(business=business, zatca=False)
    zatca_documents = _document_usage(business=business, zatca=True)
    zatca_artifacts = _zatca_phase2_artifact_usage(business=business)
    zatca = StorageUsageMeasurement(
        product_code="zatca",
        used_bytes=zatca_documents.used_bytes + zatca_artifacts.used_bytes,
        source="zatca_documents_and_phase2_artifacts",
        is_complete=zatca_documents.is_complete and zatca_artifacts.is_complete,
        metadata={"documentFiles": zatca_documents.metadata, "phase2Artifacts": zatca_artifacts.metadata},
    )
    return {
        "documents": general,
        "zatca": zatca,
    }


@transaction.atomic
def refresh_account_storage_usage(*, billing_account: BillingAccount) -> list[BillingStorageUsageSnapshot]:
    account = BillingAccount.objects.select_for_update().select_related("owner").get(pk=billing_account.pk)
    products = {
        row.code: row
        for row in BillingProduct.objects.filter(code__in=BUILT_IN_STORAGE_PRODUCTS).order_by("display_order", "name")
    }
    missing_products = [code for code in BUILT_IN_STORAGE_PRODUCTS if code not in products]
    if missing_products:
        raise ValueError(f"Billing product catalog is missing storage products: {', '.join(missing_products)}")
    businesses = list(BusinessAccount.objects.filter(owner_id=account.owner_id).order_by("name", "created_at", "id"))
    measured_at = timezone.now()
    rows: list[BillingStorageUsageSnapshot] = []
    for business in businesses:
        measurements = measure_business_storage(business=business)
        for code in BUILT_IN_STORAGE_PRODUCTS:
            measurement = measurements[code]
            row, _ = BillingStorageUsageSnapshot.objects.update_or_create(
                billing_account=account,
                business=business,
                product=products[code],
                defaults={
                    "used_bytes": max(int(measurement.used_bytes), 0),
                    "measured_at": measured_at,
                    "source": measurement.source,
                    "is_complete": bool(measurement.is_complete),
                    "metadata": measurement.metadata,
                },
            )
            rows.append(row)
    valid_business_ids = {business.pk for business in businesses}
    stale = BillingStorageUsageSnapshot.objects.filter(billing_account=account)
    if valid_business_ids:
        stale = stale.exclude(business_id__in=valid_business_ids)
    stale.delete()
    return rows


def _storage_status(*, used: int, entitlement: int, complete: bool) -> str:
    if not complete:
        return "measurement_incomplete"
    if entitlement <= 0:
        return "within_limits" if used <= 0 else "over_capacity"
    percent = (used / entitlement) * 100
    if percent > 100:
        return "over_capacity"
    if percent >= 100:
        return "at_capacity"
    if percent >= 90:
        return "near_capacity"
    if percent >= 80:
        return "monitor_usage"
    return "within_limits"


def usage_storage_snapshot(*, user, selected_business: BusinessAccount | None = None, refresh: bool = True) -> dict[str, Any]:
    account = BillingAccount.objects.select_related("owner").filter(owner=user).first()
    if account is None:
        return {
            "available": False,
            "reasonCode": "billing_account_required",
            "storage": None,
            "businesses": [],
            "products": [],
            "selectedBusinessId": str(selected_business.pk) if selected_business else None,
            "serverTime": timezone.now().isoformat(),
        }
    subscription = (
        BillingAccountSubscription.objects.select_related("plan", "billing_account")
        .filter(billing_account=account, status__in=BillingAccountSubscription.OPEN_STATES)
        .order_by("-updated_at", "-created_at")
        .first()
    )
    if subscription is None:
        return {
            "available": False,
            "reasonCode": "subscription_required",
            "storage": None,
            "businesses": [],
            "products": [],
            "selectedBusinessId": str(selected_business.pk) if selected_business else None,
            "serverTime": timezone.now().isoformat(),
        }

    entitlement = refresh_storage_entitlement(subscription=subscription)
    if refresh:
        refresh_account_storage_usage(billing_account=account)
    snapshots = list(
        BillingStorageUsageSnapshot.objects.filter(billing_account=account)
        .select_related("business", "product")
        .order_by("business__name", "product__display_order", "product__name")
    )
    total_used = sum(int(row.used_bytes) for row in snapshots)
    complete = all(row.is_complete for row in snapshots)
    measured_at = min((row.measured_at for row in snapshots), default=timezone.now())
    total_entitlement = int(entitlement.total_bytes)
    remaining = max(total_entitlement - total_used, 0)
    percentage = 0 if total_entitlement <= 0 else round((total_used / total_entitlement) * 100, 1)

    product_totals: dict[str, dict[str, Any]] = {}
    for code in BUILT_IN_STORAGE_PRODUCTS:
        product_totals[code] = {"code": code, "usedBytes": 0, "complete": True, "businessCount": 0}
    business_totals: dict[str, dict[str, Any]] = {}
    for row in snapshots:
        p = product_totals.setdefault(row.product.code, {"code": row.product.code, "usedBytes": 0, "complete": True, "businessCount": 0})
        p["name"] = row.product.name
        p["usedBytes"] += int(row.used_bytes)
        p["complete"] = bool(p["complete"] and row.is_complete)
        p["businessCount"] += 1
        key = str(row.business_id)
        b = business_totals.setdefault(key, {"id": key, "name": row.business.name, "usedBytes": 0, "complete": True})
        b["usedBytes"] += int(row.used_bytes)
        b["complete"] = bool(b["complete"] and row.is_complete)

    business_capacity = subscription_capacity_snapshot(subscription=subscription)

    contribution_by_code = defaultdict(int)
    for row in BillingSubscriptionProduct.objects.select_related("product").filter(subscription=subscription):
        if _effective_subscription_product(row):
            contribution_by_code[row.product.code] += int(row.storage_contribution_bytes)
    for code, payload in product_totals.items():
        payload["contributionBytes"] = int(contribution_by_code.get(code, 0))
        if "name" not in payload:
            product = BillingProduct.objects.filter(code=code).only("name").first()
            payload["name"] = product.name if product else code.title()

    from .payment_provider import payment_provider_status
    provider_status = payment_provider_status()
    storage_offer_available = BillingStorageAddonOffer.objects.filter(is_active=True).exists()
    storage_purchase_enabled = bool(storage_offer_available and provider_status["checkoutEnabled"])

    return {
        "available": True,
        "reasonCode": None,
        "storage": {
            "usedBytes": total_used,
            "includedBytes": int(entitlement.included_product_bytes),
            "addonBytes": int(entitlement.addon_bytes),
            "adjustmentBytes": int(entitlement.adjustment_bytes),
            "totalBytes": total_entitlement,
            "remainingBytes": remaining,
            "percentage": percentage,
            "status": _storage_status(used=total_used, entitlement=total_entitlement, complete=complete),
            "measurementComplete": complete,
            "measuredAt": measured_at.isoformat(),
            "entitlementCalculatedAt": entitlement.calculated_at.isoformat(),
            "entitlementRevision": int(entitlement.revision),
        },
        "capacity": {
            "usedBusinesses": business_capacity.used_businesses,
            "businessLimit": business_capacity.business_limit,
            "availableBusinesses": business_capacity.available_businesses,
            "activeInternalUsers": 1 + BusinessMembership.objects.filter(business__owner_id=account.owner_id, status=BusinessMembership.Status.ACTIVE).values("user_id").distinct().count(),
            "activeProducts": sum(1 for row in BillingSubscriptionProduct.objects.filter(subscription=subscription) if _effective_subscription_product(row)),
            "storageContributionPerProductBytes": int(subscription.plan.storage_contribution_bytes),
        },
        "products": list(product_totals.values()),
        "businesses": list(business_totals.values()),
        "selectedBusinessId": str(selected_business.pk) if selected_business else None,
        "subscription": {"id": str(subscription.pk), "planCode": subscription.plan.code, "planName": subscription.plan.name},
        "storageAddonPurchasesEnabled": storage_purchase_enabled,
        "storageAddonBlockReason": None if storage_purchase_enabled else ("no_storage_offers" if not storage_offer_available else "payment_provider_unavailable"),
        "serverTime": timezone.now().isoformat(),
    }


def assert_reduction_fits_current_usage(*, subscription: BillingAccountSubscription, prospective_entitlement_bytes: int) -> dict[str, Any]:
    """Synchronously measure retained account files before allowing a capacity reduction."""
    account = subscription.billing_account
    refresh_account_storage_usage(billing_account=account)
    snapshots = list(BillingStorageUsageSnapshot.objects.filter(billing_account=account))
    complete = all(row.is_complete for row in snapshots)
    used = sum(int(row.used_bytes) for row in snapshots)
    if not complete:
        return {
            "allowed": False,
            "reasonCode": "storage_measurement_incomplete",
            "usedBytes": used,
            "prospectiveEntitlementBytes": int(prospective_entitlement_bytes),
        }
    if used > int(prospective_entitlement_bytes):
        return {
            "allowed": False,
            "reasonCode": "storage_capacity_exceeded",
            "usedBytes": used,
            "prospectiveEntitlementBytes": int(prospective_entitlement_bytes),
            "overageBytes": used - int(prospective_entitlement_bytes),
        }
    return {
        "allowed": True,
        "reasonCode": None,
        "usedBytes": used,
        "prospectiveEntitlementBytes": int(prospective_entitlement_bytes),
        "overageBytes": 0,
    }
