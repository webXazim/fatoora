from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

from .entitlements import assignment_entitlement_snapshot
from .models import BillingPlan, BillingSubscription, SubscriptionStatus


@dataclass(frozen=True)
class BillingAccess:
    """Read-only billing decision used by Django control-plane views.

    Plan mutation and normal entitlement APIs are authoritative in Rust. Django
    keeps this small selector only so admin/ZATCA configuration views can enforce
    the same subscription boundary without becoming a second billing engine.
    """

    active_subscription: Optional[BillingSubscription]
    active_general_plan: Optional[BillingPlan]
    active_zatca_plan: Optional[BillingPlan]
    has_general_access: bool
    has_zatca_access: bool

    @property
    def has_any_access(self) -> bool:
        return self.has_general_access or self.has_zatca_access


def get_active_subscription(*, user, business=None) -> BillingSubscription | None:
    if not user or not getattr(user, "is_authenticated", False):
        return None
    queryset = (
        BillingSubscription.objects
        # Legacy-subscription reads are also used by the pre-migration release
        # parity gate. Keep this projection independent of newly added User and
        # BusinessAccount columns until the candidate migrations are installed.
        .select_related("general_plan", "zatca_plan")
        .only(
            "pk",
            "business_id",
            "general_plan_id",
            "zatca_plan_id",
            "status",
            "billing_interval",
            "general_access_active",
            "zatca_access_active",
            "started_at",
            "current_period_end",
            "cancelled_at",
            "general_plan__id",
            "general_plan__is_active",
            "general_plan__grants_general_documents",
            "zatca_plan__id",
            "zatca_plan__is_active",
            "zatca_plan__grants_zatca_compliance",
        )
        .filter(user_id=user.pk, status__in=[SubscriptionStatus.ACTIVE, SubscriptionStatus.TRIALING])
        .order_by("-updated_at", "-created_at")
    )
    if business is not None:
        business_specific = queryset.filter(business=business).first()
        if business_specific is not None:
            return business_specific
    return queryset.filter(business__isnull=True).first() or queryset.first()


def get_billing_access(*, user, business=None) -> BillingAccess:
    """Return the final generic Billing entitlement projection.

    Retained BillingSubscription/BillingPlan rows are migration/history evidence only and
    never grant runtime access after the production freeze.
    """
    assignment_snapshot = assignment_entitlement_snapshot(user=user, business=business)
    has_general_access = assignment_snapshot.has("documents")
    has_zatca_access = assignment_snapshot.has("zatca")
    return BillingAccess(
        active_subscription=None,
        active_general_plan=None,
        active_zatca_plan=None,
        has_general_access=has_general_access,
        has_zatca_access=has_zatca_access,
    )


def user_has_general_documents_access(user, *, business=None) -> bool:
    return get_billing_access(user=user, business=business).has_general_access


def user_has_zatca_compliance_access(user, *, business=None) -> bool:
    return get_billing_access(user=user, business=business).has_zatca_access
