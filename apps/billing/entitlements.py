from __future__ import annotations

from dataclasses import dataclass
from datetime import timedelta
from typing import FrozenSet

from django.conf import settings
from django.db.models import Q
from django.utils import timezone

from .models import (
    BillingAccount,
    BillingAccountStatus,
    BillingAccountSubscription,
    BillingBusinessAssignmentStatus,
    BillingBusinessProductAssignment,
    BillingSubscriptionProduct,
    BillingSubscriptionProductStatus,
    BillingSubscriptionState,
)

ASSIGNMENT_ENTITLEMENT_AUTHORITY = "subscription_assignments"  # retained response/evidence label; no longer a runtime selector
LEGACY_COMPATIBILITY_PRODUCTS: FrozenSet[str] = frozenset({"documents", "zatca"})


@dataclass(frozen=True)
class AssignmentEntitlementSnapshot:
    authoritative: bool
    product_codes: FrozenSet[str]
    billing_account_id: str | None = None
    subscription_id: str | None = None
    operating_plan_code: str | None = None

    def has(self, product_code: str) -> bool:
        return str(product_code or "").strip().lower() in self.product_codes


@dataclass(frozen=True)
class AssignmentProductAccessSnapshot:
    authoritative: bool
    commercially_active: bool
    business_assigned: bool
    billing_account_id: str | None = None
    subscription_id: str | None = None



def _subscription_is_effective(subscription: BillingAccountSubscription, *, now=None) -> bool:
    now = now or timezone.now()
    status = subscription.status

    if status in {
        BillingSubscriptionState.TRIALING,
        BillingSubscriptionState.ACTIVE,
        BillingSubscriptionState.CANCEL_SCHEDULED,
    }:
        if subscription.current_period_end is not None and subscription.current_period_end <= now:
            return False
        if subscription.cancellation_effective_at is not None and subscription.cancellation_effective_at <= now:
            return False
        if status == BillingSubscriptionState.TRIALING and subscription.trial_end is not None and subscription.trial_end <= now:
            return False
        return True

    if status == BillingSubscriptionState.PAYMENT_PENDING:
        pending_deadline = subscription.grace_until
        if pending_deadline is None and subscription.current_period_end is not None:
            pending_deadline = subscription.current_period_end + timedelta(
                hours=max(int(getattr(settings, "BILLING_PAYMENT_PENDING_HOURS", 6)), 1)
            )
        return pending_deadline is not None and pending_deadline > now

    if status in {BillingSubscriptionState.PAST_DUE, BillingSubscriptionState.GRACE}:
        grace_deadline = subscription.grace_until or subscription.current_period_end
        return grace_deadline is not None and grace_deadline > now

    return False


def _effective_assignment_filter(*, now=None) -> Q:
    now = now or timezone.now()
    return Q(status=BillingBusinessAssignmentStatus.ACTIVE) | Q(
        status=BillingBusinessAssignmentStatus.SCHEDULED_REMOVAL,
        removal_effective_at__gt=now,
    )


def _effective_subscription_product_filter(*, now=None) -> Q:
    now = now or timezone.now()
    return Q(subscription_product__status=BillingSubscriptionProductStatus.ACTIVE) | Q(
        subscription_product__status=BillingSubscriptionProductStatus.SCHEDULED_REMOVAL,
        subscription_product__removal_effective_at__gt=now,
    )


def _resolve_account(*, user=None, business=None) -> BillingAccount | None:
    owner_id = None
    if business is not None:
        owner_id = getattr(business, "owner_id", None)
    elif user is not None and getattr(user, "is_authenticated", False):
        owner_id = getattr(user, "pk", None)
    if owner_id is None:
        return None
    return BillingAccount.objects.filter(owner_id=owner_id).first()


def retained_product_read_access(*, user=None, business=None, product_code: str) -> bool:
    """Historical assignments retain records after commercial expiry, never write rights.

    Explicitly unassigned businesses and suspended accounts/subscriptions fail closed.
    RBAC and record scopes remain the caller's separate responsibility.
    """
    account = _resolve_account(user=user, business=business)
    if account is None or account.status != BillingAccountStatus.ACTIVE:
        return False
    if account.subscriptions.filter(status=BillingSubscriptionState.SUSPENDED).exists():
        return False
    assignments = BillingBusinessProductAssignment.objects.filter(
        subscription_product__subscription__billing_account=account,
        subscription_product__subscription__status__in=[
            BillingSubscriptionState.TRIALING, BillingSubscriptionState.ACTIVE,
            BillingSubscriptionState.PAYMENT_PENDING, BillingSubscriptionState.PAST_DUE,
            BillingSubscriptionState.GRACE, BillingSubscriptionState.CANCEL_SCHEDULED,
            BillingSubscriptionState.CANCELLED, BillingSubscriptionState.EXPIRED,
            BillingSubscriptionState.RESTRICTED,
        ],
        subscription_product__product__code=str(product_code or "").strip().lower(),
        subscription_product__product__is_active=True,
        subscription_product__status__in=["active", "scheduled-removal", "inactive"],
        business__owner_id=account.owner_id,
        business__is_active=True,
        status__in=["active", "scheduled-removal"],
    )
    if business is not None:
        assignments = assignments.filter(business=business)
    return assignments.exists()


def assignment_product_access_snapshot(*, user=None, business=None, product_code: str) -> AssignmentProductAccessSnapshot:
    """Return subscription and business-assignment state separately for one product.

    Generic subscription-product/business assignments are the sole commercial authority.
    Missing/inactive Billing accounts fail closed and never fall back to legacy fields.
    """

    code = str(product_code or "").strip().lower()
    account = _resolve_account(user=user, business=business)
    if account is None or account.status != BillingAccountStatus.ACTIVE:
        return AssignmentProductAccessSnapshot(True, False, False)

    subscription = (
        BillingAccountSubscription.objects
        .filter(billing_account=account, status__in=BillingAccountSubscription.OPEN_STATES)
        .order_by("-updated_at", "-created_at")
        .first()
    )
    if subscription is None or not _subscription_is_effective(subscription):
        return AssignmentProductAccessSnapshot(
            True, False, False, billing_account_id=str(account.pk)
        )

    now = timezone.now()
    subscription_product = (
        BillingSubscriptionProduct.objects
        .filter(
            subscription=subscription,
            product__code=code,
            product__is_active=True,
        )
        .filter(
            Q(status=BillingSubscriptionProductStatus.ACTIVE)
            | Q(
                status=BillingSubscriptionProductStatus.SCHEDULED_REMOVAL,
                removal_effective_at__gt=now,
            )
        )
        .first()
    )
    if subscription_product is None:
        return AssignmentProductAccessSnapshot(
            True, False, False,
            billing_account_id=str(account.pk),
            subscription_id=str(subscription.pk),
        )

    if business is None:
        assigned = BillingBusinessProductAssignment.objects.filter(
            subscription_product=subscription_product,
            business__owner_id=account.owner_id,
            business__is_active=True,
        ).filter(_effective_assignment_filter(now=now)).exists()
    else:
        assigned = (
            bool(getattr(business, "is_active", False))
            and BillingBusinessProductAssignment.objects.filter(
                subscription_product=subscription_product,
                business=business,
            ).filter(_effective_assignment_filter(now=now)).exists()
        )

    return AssignmentProductAccessSnapshot(
        True, True, assigned,
        billing_account_id=str(account.pk),
        subscription_id=str(subscription.pk),
    )


def candidate_assignment_product_codes(*, billing_account: BillingAccount, business=None) -> FrozenSet[str]:
    """Return commercially effective assigned products without consulting the authority flag.

    This is used by the parity gate before an account is promoted. Runtime access should
    use assignment_entitlement_snapshot(), which respects the account-level authority flag.
    """

    if billing_account.status != BillingAccountStatus.ACTIVE:
        return frozenset()

    subscription = (
        BillingAccountSubscription.objects
        .only(
            "pk",
            "billing_account_id",
            "status",
            "current_period_end",
            "cancellation_effective_at",
            "trial_end",
            "grace_until",
        )
        .filter(billing_account=billing_account, status__in=BillingAccountSubscription.OPEN_STATES)
        .order_by("-updated_at", "-created_at")
        .first()
    )
    if subscription is None or not _subscription_is_effective(subscription):
        return frozenset()

    now = timezone.now()
    assignments = (
        BillingBusinessProductAssignment.objects
        .select_related("subscription_product__product", "business")
        .filter(
            subscription_product__subscription=subscription,
            subscription_product__product__is_active=True,
            business__is_active=True,
        )
        .filter(_effective_assignment_filter(now=now))
        .filter(_effective_subscription_product_filter(now=now))
    )
    if business is not None:
        assignments = assignments.filter(business=business)
    else:
        assignments = assignments.filter(business__owner_id=billing_account.owner_id)

    return frozenset(assignments.values_list("subscription_product__product__code", flat=True).distinct())


def assignment_entitlement_snapshot(*, user=None, business=None) -> AssignmentEntitlementSnapshot:
    """Resolve the sole production commercial authority.

    Legacy General/ZATCA subscription rows and Inventory footprints are retained only as
    historical/backfill evidence. They never participate in runtime access decisions.
    Missing/inactive Billing accounts therefore fail closed with an empty authoritative set.
    """

    account = _resolve_account(user=user, business=business)
    if account is None or account.status != BillingAccountStatus.ACTIVE:
        return AssignmentEntitlementSnapshot(authoritative=True, product_codes=frozenset())

    subscription = (
        BillingAccountSubscription.objects
        .select_related("plan")
        .filter(billing_account=account, status__in=BillingAccountSubscription.OPEN_STATES)
        .order_by("-updated_at", "-created_at")
        .first()
    )
    if subscription is None or not _subscription_is_effective(subscription):
        return AssignmentEntitlementSnapshot(
            authoritative=True,
            product_codes=frozenset(),
            billing_account_id=str(account.pk),
        )

    return AssignmentEntitlementSnapshot(
        authoritative=True,
        product_codes=candidate_assignment_product_codes(billing_account=account, business=business),
        billing_account_id=str(account.pk),
        subscription_id=str(subscription.pk),
        operating_plan_code=subscription.plan.code,
    )
