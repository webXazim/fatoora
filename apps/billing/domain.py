from __future__ import annotations

from dataclasses import dataclass
from typing import FrozenSet

from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone

from .entitlements import (
    ASSIGNMENT_ENTITLEMENT_AUTHORITY,
    LEGACY_COMPATIBILITY_PRODUCTS,
    candidate_assignment_product_codes,
)
from .models import (
    BILLING_CAPACITY_ASSIGNMENT_STATES,
    BillingAccount,
    BillingAccountStatus,
    BillingAccountSubscription,
    BillingBusinessAssignmentStatus,
    BillingBusinessProductAssignment,
    BillingPlanProduct,
    BillingProduct,
    BillingSubscriptionProduct,
    BillingSubscriptionProductStatus,
    BillingSubscriptionState,
)
from .services import get_active_subscription, get_billing_access


BUILT_IN_PRODUCT_CODES: FrozenSet[str] = frozenset(
    {"documents", "zatca"}
)


def _lock_billing_account_for_commercial_mutation(*, billing_account_id) -> BillingAccount:
    """Serialize assignment-domain mutations and authority promotion on one account row."""

    return (
        BillingAccount.objects.select_for_update()
        .select_related("owner")
        .get(pk=billing_account_id)
    )


@dataclass(frozen=True)
class LegacyCommercialSnapshot:
    """Compatibility projection only; it does not change current entitlement authority."""

    product_codes: FrozenSet[str]

    def has(self, product_code: str) -> bool:
        return str(product_code or "").strip().lower() in self.product_codes




@dataclass(frozen=True)
class BillingEntitlementParityMismatch:
    business_id: str
    business_name: str
    legacy_product_codes: FrozenSet[str]
    assignment_product_codes: FrozenSet[str]


@dataclass(frozen=True)
class BillingEntitlementParityReport:
    checked_businesses: int
    mismatches: tuple[BillingEntitlementParityMismatch, ...]

    @property
    def is_safe_to_promote(self) -> bool:
        return not self.mismatches


@dataclass(frozen=True)
class BillingCapacitySnapshot:
    used_businesses: int
    business_limit: int | None

    @property
    def available_businesses(self) -> int | None:
        if self.business_limit is None:
            return None
        return max(self.business_limit - self.used_businesses, 0)

    @property
    def is_full(self) -> bool:
        return self.business_limit is not None and self.used_businesses >= self.business_limit


def legacy_commercial_snapshot(*, user, business=None) -> LegacyCommercialSnapshot:
    """Read retained pre-freeze legacy rows for migration/parity evidence only."""
    subscription = get_active_subscription(user=user, business=business)
    products: set[str] = set()
    if subscription is not None and subscription.has_general_access:
        products.add("documents")
    if subscription is not None and subscription.has_zatca_access:
        products.add("zatca")
    return LegacyCommercialSnapshot(frozenset(products))


def _strict_legacy_product_codes(*, user, business=None) -> FrozenSet[str]:
    """Read retained pre-cutover access directly for parity checks.

    Phase 1 and Phase 2 grants come from the legacy Billing subscription.
    """

    products: set[str] = set()
    subscription = get_active_subscription(user=user, business=business)
    if subscription is not None:
        if subscription.has_general_access:
            products.add("documents")
        if subscription.has_zatca_access:
            products.add("zatca")
    return frozenset(products)


def assignment_entitlement_parity(*, billing_account: BillingAccount) -> BillingEntitlementParityReport:
    """Prove every retained legacy entitlement is represented by an effective assignment.

    Retained rows are a lower-bound migration guarantee, not the current commercial
    authority. Effective Generic Billing assignments may legitimately include products
    selected after the legacy snapshot and must not be removed or rejected as drift.
    """

    from apps.documents.models import BusinessAccount

    mismatches: list[BillingEntitlementParityMismatch] = []
    businesses = list(
        BusinessAccount.objects
        .filter(owner_id=billing_account.owner_id, is_active=True)
        .only("pk", "name")
        .order_by("created_at", "id")
    )
    for business in businesses:
        legacy_codes = _strict_legacy_product_codes(user=billing_account.owner, business=business)
        assignment_codes = candidate_assignment_product_codes(
            billing_account=billing_account,
            business=business,
        ) & LEGACY_COMPATIBILITY_PRODUCTS
        if not legacy_codes.issubset(assignment_codes):
            mismatches.append(
                BillingEntitlementParityMismatch(
                    business_id=str(business.pk),
                    business_name=business.name,
                    legacy_product_codes=legacy_codes,
                    assignment_product_codes=assignment_codes,
                )
            )
    return BillingEntitlementParityReport(
        checked_businesses=len(businesses),
        mismatches=tuple(mismatches),
    )


@transaction.atomic
def promote_assignment_entitlement_authority(*, billing_account: BillingAccount) -> BillingAccount:
    """Promote one account only after legacy-access preservation has been proven.

    Once promoted, runtime entitlement is fail-closed on the new assignment domain; it never
    silently falls back to the legacy subscription if the new commercial state later changes.
    """

    locked = _lock_billing_account_for_commercial_mutation(billing_account_id=billing_account.pk)
    report = assignment_entitlement_parity(billing_account=locked)
    if not report.is_safe_to_promote:
        details = [
            (
                f"{mismatch.business_id} {mismatch.business_name}: "
                f"missing={sorted(mismatch.legacy_product_codes - mismatch.assignment_product_codes)} "
                f"required_legacy={sorted(mismatch.legacy_product_codes)} "
                f"assignments={sorted(mismatch.assignment_product_codes)}"
            )
            for mismatch in report.mismatches
        ]
        raise ValidationError({
            "entitlement_authority": "Legacy and assignment entitlement are not in parity: one or more legacy entitlements are missing from effective assignments.",
            "mismatches": details,
        })

    metadata = dict(locked.metadata) if isinstance(locked.metadata, dict) else {}
    metadata["entitlement_authority"] = ASSIGNMENT_ENTITLEMENT_AUTHORITY
    metadata["entitlement_authority_promoted_at"] = timezone.now().isoformat()
    metadata["entitlement_authority_checked_businesses"] = report.checked_businesses
    locked.metadata = metadata
    locked.save(update_fields=["metadata", "updated_at"])
    return locked


@transaction.atomic
def ensure_billing_account(*, owner) -> BillingAccount:
    """Create the generic Billing account shell. Runtime entitlement is assignment-only."""

    account, _ = BillingAccount.objects.get_or_create(
        owner=owner,
        defaults={
            "status": BillingAccountStatus.ACTIVE,
            "default_currency": "SAR",
            "timezone": "Asia/Riyadh",
        },
    )
    return account


def get_open_account_subscription(*, billing_account: BillingAccount) -> BillingAccountSubscription | None:
    return (
        billing_account.subscriptions.select_related("plan")
        .filter(status__in=BillingAccountSubscription.OPEN_STATES)
        .order_by("-updated_at", "-created_at")
        .first()
    )


def account_subscription_is_operational(subscription: BillingAccountSubscription | None) -> bool:
    if subscription is None:
        return False
    return subscription.status in {
        BillingSubscriptionState.TRIALING,
        BillingSubscriptionState.ACTIVE,
        BillingSubscriptionState.PAST_DUE,
        BillingSubscriptionState.GRACE,
        BillingSubscriptionState.CANCEL_SCHEDULED,
    }


def subscription_capacity_snapshot(*, subscription: BillingAccountSubscription) -> BillingCapacitySnapshot:
    used = (
        BillingBusinessProductAssignment.objects
        .filter(
            subscription_product__subscription=subscription,
            status__in=BILLING_CAPACITY_ASSIGNMENT_STATES,
        )
        .values("business_id")
        .distinct()
        .count()
    )
    return BillingCapacitySnapshot(used_businesses=used, business_limit=subscription.plan.business_limit)


@transaction.atomic
def activate_subscription_product(
    *,
    subscription: BillingAccountSubscription,
    product_code: str,
    metadata: dict | None = None,
) -> BillingSubscriptionProduct:
    """Attach/activate a product only when the subscribed operating plan offers it.

    This mutates the sole production commercial domain. Retained legacy rows are untouched evidence.
    """

    locked_subscription = (
        BillingAccountSubscription.objects.select_for_update()
        .select_related("billing_account", "plan")
        .get(pk=subscription.pk)
    )
    _lock_billing_account_for_commercial_mutation(
        billing_account_id=locked_subscription.billing_account_id,
    )
    if not locked_subscription.is_open:
        raise ValidationError("Products can only be activated on an open account subscription.")

    product = BillingProduct.objects.filter(code=str(product_code or "").strip().lower(), is_active=True).first()
    if product is None:
        raise ValidationError({"product": "Unknown or inactive billing product."})

    plan_product = BillingPlanProduct.objects.filter(
        plan=locked_subscription.plan,
        product=product,
        is_available=True,
    ).first()
    if plan_product is None:
        raise ValidationError({"product": "This product is not available on the subscription plan."})

    row = BillingSubscriptionProduct.objects.select_for_update().filter(
        subscription=locked_subscription,
        product=product,
    ).first()
    storage_bytes = locked_subscription.plan.storage_contribution_bytes if product.storage_contribution_enabled else 0
    now = timezone.now()
    if row is None:
        row = BillingSubscriptionProduct(
            subscription=locked_subscription,
            product=product,
            status=BillingSubscriptionProductStatus.ACTIVE,
            activated_at=now,
            storage_contribution_bytes=storage_bytes,
            metadata=metadata or {},
        )
        row.full_clean()
        row.save()
        return row

    row.status = BillingSubscriptionProductStatus.ACTIVE
    row.removal_effective_at = None
    row.storage_contribution_bytes = storage_bytes
    row.activated_at = row.activated_at or now
    row.revision += 1
    if metadata is not None:
        row.metadata = metadata
    row.full_clean()
    row.save(update_fields=[
        "status",
        "removal_effective_at",
        "storage_contribution_bytes",
        "activated_at",
        "revision",
        "metadata",
        "updated_at",
    ])
    return row


@transaction.atomic
def assign_subscription_product_to_business(
    *,
    subscription_product: BillingSubscriptionProduct,
    business,
    metadata: dict | None = None,
) -> BillingBusinessProductAssignment:
    """Assign a paid product to a business with account-wide distinct-business capacity enforcement."""

    locked_product = (
        BillingSubscriptionProduct.objects.select_for_update()
        .select_related("subscription__billing_account", "subscription__plan", "product")
        .get(pk=subscription_product.pk)
    )
    subscription = (
        BillingAccountSubscription.objects.select_for_update()
        .select_related("billing_account", "plan")
        .get(pk=locked_product.subscription_id)
    )
    _lock_billing_account_for_commercial_mutation(
        billing_account_id=subscription.billing_account_id,
    )
    if locked_product.status != BillingSubscriptionProductStatus.ACTIVE:
        raise ValidationError({"product": "Only an active subscription product can be assigned to a business."})
    if business.owner_id != subscription.billing_account.owner_id:
        raise ValidationError({"business": "Business must belong to the billing account owner."})
    if not business.is_active:
        raise ValidationError({"business": "Inactive businesses cannot receive product assignments."})

    existing = BillingBusinessProductAssignment.objects.select_for_update().filter(
        subscription_product=locked_product,
        business=business,
    ).first()
    if existing is not None and existing.status in BILLING_CAPACITY_ASSIGNMENT_STATES:
        return existing

    business_already_counts = BillingBusinessProductAssignment.objects.filter(
        subscription_product__subscription=subscription,
        business=business,
        status__in=BILLING_CAPACITY_ASSIGNMENT_STATES,
    ).exclude(pk=getattr(existing, "pk", None)).exists()

    snapshot = subscription_capacity_snapshot(subscription=subscription)
    if (
        not business_already_counts
        and snapshot.business_limit is not None
        and snapshot.used_businesses >= snapshot.business_limit
    ):
        raise ValidationError({
            "business": f"Business capacity reached for the {subscription.plan.name} plan ({snapshot.business_limit})."
        })

    now = timezone.now()
    if existing is None:
        assignment = BillingBusinessProductAssignment(
            subscription_product=locked_product,
            business=business,
            status=BillingBusinessAssignmentStatus.ACTIVE,
            assigned_at=now,
            metadata=metadata or {},
        )
        assignment.full_clean()
        assignment.save()
        return assignment

    existing.status = BillingBusinessAssignmentStatus.ACTIVE
    existing.removal_effective_at = None
    existing.assigned_at = now
    existing.revision += 1
    if metadata is not None:
        existing.metadata = metadata
    existing.full_clean()
    existing.save(update_fields=[
        "status",
        "removal_effective_at",
        "assigned_at",
        "revision",
        "metadata",
        "updated_at",
    ])
    return existing


@transaction.atomic
def remove_subscription_product_from_business(
    *,
    assignment: BillingBusinessProductAssignment,
) -> BillingBusinessProductAssignment:
    """Deactivate the commercial business assignment without deleting historical evidence."""

    row = (
        BillingBusinessProductAssignment.objects.select_for_update()
        .select_related("subscription_product__subscription")
        .get(pk=assignment.pk)
    )
    _lock_billing_account_for_commercial_mutation(
        billing_account_id=row.subscription_product.subscription.billing_account_id,
    )
    if row.status == BillingBusinessAssignmentStatus.INACTIVE:
        return row
    row.status = BillingBusinessAssignmentStatus.INACTIVE
    row.removal_effective_at = None
    row.revision += 1
    row.full_clean()
    row.save(update_fields=["status", "removal_effective_at", "revision", "updated_at"])
    return row
