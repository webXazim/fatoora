from __future__ import annotations

from datetime import timedelta

import pytest
from django.core.exceptions import ValidationError
from django.utils import timezone

from apps.billing.admin_control import (
    admin_activate_subscription_product,
    admin_assign_product_to_business,
    admin_remove_business_assignment,
    cancel_scheduled_subscription_product_removal,
    cancel_scheduled_subscription_cancellation,
    create_account_subscription,
    schedule_account_subscription_cancellation,
    schedule_subscription_product_removal,
    suspend_account_subscription,
    reactivate_account_subscription,
)
from apps.billing.domain import ensure_billing_account
from apps.billing.models import (
    BillingAccountSubscription,
    BillingAuditEvent,
    BillingAuditSource,
    BillingBusinessAssignmentStatus,
    BillingOperatingPlan,
    BillingProduct,
    BillingSubscriptionProductStatus,
    BillingSubscriptionState,
)


pytestmark = pytest.mark.django_db


def _new_subscription(*, user, reason: str = "Approved manual subscription activation") -> BillingAccountSubscription:
    account = ensure_billing_account(owner=user)
    plan = BillingOperatingPlan.objects.get(code="business")
    now = timezone.now()
    return create_account_subscription(
        billing_account=account,
        plan=plan,
        billing_interval="monthly",
        current_period_start=now,
        current_period_end=now + timedelta(days=30),
        actor=user,
        reason=reason,
        request_id="admin-test-request",
    )


def test_admin_subscription_creation_is_reasoned_audited_and_rejects_second_open_subscription(user):
    subscription = _new_subscription(user=user)

    assert subscription.status == BillingSubscriptionState.ACTIVE
    assert subscription.revision == 1
    event = BillingAuditEvent.objects.get(action="subscription.activated")
    assert event.billing_account_id == subscription.billing_account_id
    assert event.subscription_id == subscription.id
    assert event.actor_id == user.id
    assert event.reason == "Approved manual subscription activation"
    assert event.request_id == "admin-test-request"
    assert event.source == BillingAuditSource.DJANGO_ADMIN

    with pytest.raises(ValidationError, match="already has an open subscription"):
        _new_subscription(user=user, reason="Duplicate should fail")
    assert BillingAccountSubscription.objects.filter(billing_account=subscription.billing_account).count() == 1


def test_subscription_admin_lifecycle_uses_revisioned_transitions_and_preserves_cancel_origin(user):
    subscription = _new_subscription(user=user)
    subscription.status = BillingSubscriptionState.PAST_DUE
    subscription.save(update_fields=["status", "updated_at"])

    scheduled = schedule_account_subscription_cancellation(
        subscription=subscription,
        actor=user,
        reason="Customer requested cancellation at renewal",
    )
    assert scheduled.status == BillingSubscriptionState.CANCEL_SCHEDULED
    assert scheduled.cancel_at_period_end is True
    assert scheduled.cancellation_effective_at == scheduled.current_period_end
    assert scheduled.revision == 2

    restored = cancel_scheduled_subscription_cancellation(
        subscription=scheduled,
        actor=user,
        reason="Customer withdrew cancellation request",
    )
    assert restored.status == BillingSubscriptionState.PAST_DUE
    assert restored.cancel_at_period_end is False
    assert restored.cancellation_effective_at is None
    assert restored.revision == 3

    suspended = suspend_account_subscription(
        subscription=restored,
        actor=user,
        reason="Support suspension approved",
    )
    assert suspended.status == BillingSubscriptionState.SUSPENDED
    assert suspended.revision == 4

    reactivated = reactivate_account_subscription(
        subscription=suspended,
        actor=user,
        reason="Support suspension resolved",
    )
    assert reactivated.status == BillingSubscriptionState.ACTIVE
    assert reactivated.revision == 5

    assert set(BillingAuditEvent.objects.values_list("action", flat=True)) >= {
        "subscription.activated",
        "subscription.cancel_scheduled",
        "subscription.cancel_schedule_removed",
        "subscription.suspended",
        "subscription.reactivated",
    }


def test_subscription_product_admin_actions_are_plan_bound_scheduled_and_audited(user):
    subscription = _new_subscription(user=user)
    product = BillingProduct.objects.get(code="zatca")

    row = admin_activate_subscription_product(
        subscription=subscription,
        product=product,
        actor=user,
        reason="Inventory purchased by customer",
    )
    assert row.status == BillingSubscriptionProductStatus.ACTIVE

    scheduled = schedule_subscription_product_removal(
        row=row,
        actor=user,
        reason="Remove Inventory at renewal",
    )
    assert scheduled.status == BillingSubscriptionProductStatus.SCHEDULED_REMOVAL
    assert scheduled.removal_effective_at == subscription.current_period_end

    restored = cancel_scheduled_subscription_product_removal(
        row=scheduled,
        actor=user,
        reason="Customer retained Inventory",
    )
    assert restored.status == BillingSubscriptionProductStatus.ACTIVE
    assert restored.removal_effective_at is None
    assert restored.revision == 3

    assert BillingAuditEvent.objects.filter(action="product.added", product=product).exists()
    assert BillingAuditEvent.objects.filter(action="product.removal_scheduled", product=product).exists()
    assert BillingAuditEvent.objects.filter(action="product.removal_cancelled", product=product).exists()


def test_business_assignment_admin_action_reuses_capacity_guard_and_retains_inactive_evidence(
    user, business, second_business_same_owner
):
    account = ensure_billing_account(owner=user)
    plan = BillingOperatingPlan.objects.get(code="essentials")
    now = timezone.now()
    subscription = create_account_subscription(
        billing_account=account,
        plan=plan,
        billing_interval="monthly",
        current_period_start=now,
        current_period_end=now + timedelta(days=30),
        actor=user,
        reason="Essentials account activation",
    )
    product = BillingProduct.objects.get(code="zatca")
    subscription_product = admin_activate_subscription_product(
        subscription=subscription,
        product=product,
        actor=user,
        reason="Inventory purchased",
    )
    assignment = admin_assign_product_to_business(
        subscription_product=subscription_product,
        business=business,
        actor=user,
        reason="Primary business assignment",
    )

    with pytest.raises(ValidationError, match="Business capacity reached"):
        admin_assign_product_to_business(
            subscription_product=subscription_product,
            business=second_business_same_owner,
            actor=user,
            reason="Capacity overflow should fail",
        )

    removed = admin_remove_business_assignment(
        assignment=assignment,
        actor=user,
        reason="Business no longer uses Inventory",
    )
    assert removed.status == BillingBusinessAssignmentStatus.INACTIVE
    assert BillingAuditEvent.objects.filter(action="business.unassigned", business=business).exists()

    replacement = admin_assign_product_to_business(
        subscription_product=subscription_product,
        business=second_business_same_owner,
        actor=user,
        reason="Reassign released capacity",
    )
    assert replacement.status == BillingBusinessAssignmentStatus.ACTIVE


def test_admin_reason_is_required_before_lifecycle_mutation(user):
    subscription = _new_subscription(user=user)
    revision_before = subscription.revision

    with pytest.raises(ValidationError, match="reason is required"):
        suspend_account_subscription(subscription=subscription, actor=user, reason="   ")

    subscription.refresh_from_db()
    assert subscription.status == BillingSubscriptionState.ACTIVE
    assert subscription.revision == revision_before


def test_billing_audit_event_is_append_only(user):
    subscription = _new_subscription(user=user)
    event = BillingAuditEvent.objects.get(action="subscription.activated")
    event.reason = "Attempted rewrite"

    with pytest.raises(ValidationError, match="immutable"):
        event.save()
    with pytest.raises(ValidationError, match="cannot be deleted"):
        event.delete()

    persisted = BillingAuditEvent.objects.get(pk=event.pk)
    assert persisted.reason == "Approved manual subscription activation"
