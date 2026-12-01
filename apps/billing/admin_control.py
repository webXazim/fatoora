from __future__ import annotations

from typing import Any

from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone

from .domain import (
    account_subscription_is_operational,
    activate_subscription_product,
    assign_subscription_product_to_business,
    remove_subscription_product_from_business,
)
from .models import (
    BILLING_OPEN_SUBSCRIPTION_STATES,
    BillingAccount,
    BillingAccountStatus,
    BillingAccountSubscription,
    BillingAuditEvent,
    BillingAuditSource,
    BillingBusinessAssignmentStatus,
    BillingBusinessProductAssignment,
    BillingInterval,
    BillingOperatingPlan,
    BillingProduct,
    BillingSubscriptionProduct,
    BillingSubscriptionProductStatus,
    BillingSubscriptionState,
)


ADMIN_AUDIT_SOURCE = BillingAuditSource.DJANGO_ADMIN


def _required_reason(reason: str) -> str:
    value = str(reason or "").strip()
    if not value:
        raise ValidationError({"reason": "A reason is required for every Billing control-plane change."})
    return value


def _request_id(value: str | None) -> str:
    return str(value or "").strip()[:160]


def _json_value(value: Any):
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    return str(value)


def subscription_state(subscription: BillingAccountSubscription) -> dict[str, Any]:
    return {
        "id": str(subscription.pk),
        "plan": subscription.plan.code,
        "status": subscription.status,
        "billing_interval": subscription.billing_interval,
        "current_period_start": _json_value(subscription.current_period_start),
        "current_period_end": _json_value(subscription.current_period_end),
        "cancel_at_period_end": bool(subscription.cancel_at_period_end),
        "cancellation_effective_at": _json_value(subscription.cancellation_effective_at),
        "revision": int(subscription.revision),
    }


def subscription_product_state(row: BillingSubscriptionProduct) -> dict[str, Any]:
    return {
        "id": str(row.pk),
        "subscription_id": str(row.subscription_id),
        "product": row.product.code,
        "status": row.status,
        "activated_at": _json_value(row.activated_at),
        "removal_effective_at": _json_value(row.removal_effective_at),
        "storage_contribution_bytes": int(row.storage_contribution_bytes),
        "revision": int(row.revision),
    }


def assignment_state(row: BillingBusinessProductAssignment) -> dict[str, Any]:
    return {
        "id": str(row.pk),
        "subscription_product_id": str(row.subscription_product_id),
        "product": row.subscription_product.product.code,
        "business_id": str(row.business_id),
        "status": row.status,
        "assigned_at": _json_value(row.assigned_at),
        "removal_effective_at": _json_value(row.removal_effective_at),
        "revision": int(row.revision),
    }


def append_billing_audit_event(
    *,
    billing_account: BillingAccount | None,
    actor,
    action: str,
    reason: str,
    old_state: dict[str, Any] | None = None,
    new_state: dict[str, Any] | None = None,
    business=None,
    product: BillingProduct | None = None,
    subscription: BillingAccountSubscription | None = None,
    request_id: str | None = None,
    metadata: dict[str, Any] | None = None,
    source: str = ADMIN_AUDIT_SOURCE,
) -> BillingAuditEvent:
    """Append immutable evidence inside the caller's transaction."""

    event = BillingAuditEvent(
        billing_account=billing_account,
        business=business,
        product=product,
        subscription=subscription,
        actor=actor,
        action=str(action or "").strip(),
        old_state=old_state or {},
        new_state=new_state or {},
        reason=_required_reason(reason),
        request_id=_request_id(request_id),
        source=source,
        metadata=metadata or {},
    )
    event.save()
    return event


def _locked_subscription(subscription_id) -> BillingAccountSubscription:
    row = (
        BillingAccountSubscription.objects.select_for_update()
        .select_related("billing_account", "plan", "billing_account__owner")
        .get(pk=subscription_id)
    )
    BillingAccount.objects.select_for_update().get(pk=row.billing_account_id)
    return row


@transaction.atomic
def create_account_subscription(
    *,
    billing_account: BillingAccount,
    plan: BillingOperatingPlan,
    billing_interval: str,
    current_period_start,
    current_period_end,
    actor,
    reason: str,
    request_id: str | None = None,
) -> BillingAccountSubscription:
    reason = _required_reason(reason)
    account = BillingAccount.objects.select_for_update().select_related("owner").get(pk=billing_account.pk)
    if account.status != BillingAccountStatus.ACTIVE:
        raise ValidationError({"billing_account": "Only an active Billing account can receive a new subscription."})
    plan = BillingOperatingPlan.objects.get(pk=plan.pk)
    if not plan.is_active:
        raise ValidationError({"plan": "Inactive operating plans cannot be assigned to a new subscription."})
    if billing_interval not in BillingInterval.values:
        raise ValidationError({"billing_interval": "Unsupported billing interval."})
    if BillingAccountSubscription.objects.filter(
        billing_account=account,
        status__in=BILLING_OPEN_SUBSCRIPTION_STATES,
    ).exists():
        raise ValidationError({"billing_account": "This billing account already has an open subscription."})

    subscription = BillingAccountSubscription(
        billing_account=account,
        plan=plan,
        status=BillingSubscriptionState.ACTIVE,
        billing_interval=billing_interval,
        current_period_start=current_period_start,
        current_period_end=current_period_end,
        revision=1,
        metadata={"created_via": "django_admin"},
    )
    subscription.full_clean()
    subscription.save()
    append_billing_audit_event(
        billing_account=account,
        actor=actor,
        action="subscription.activated",
        reason=reason,
        old_state={},
        new_state=subscription_state(subscription),
        subscription=subscription,
        request_id=request_id,
    )
    return subscription


@transaction.atomic
def suspend_account_subscription(
    *, subscription: BillingAccountSubscription, actor, reason: str, request_id: str | None = None
) -> BillingAccountSubscription:
    reason = _required_reason(reason)
    row = _locked_subscription(subscription.pk)
    if row.status == BillingSubscriptionState.SUSPENDED:
        return row
    if row.status in {BillingSubscriptionState.CANCELLED, BillingSubscriptionState.EXPIRED}:
        raise ValidationError({"status": "Cancelled or expired subscriptions cannot be suspended."})
    if row.status == BillingSubscriptionState.CANCEL_SCHEDULED:
        raise ValidationError({"status": "Cancel the scheduled cancellation before suspending this subscription."})
    old = subscription_state(row)
    row.status = BillingSubscriptionState.SUSPENDED
    row.revision += 1
    row.full_clean()
    row.save(update_fields=["status", "revision", "updated_at"])
    append_billing_audit_event(
        billing_account=row.billing_account,
        actor=actor,
        action="subscription.suspended",
        reason=reason,
        old_state=old,
        new_state=subscription_state(row),
        subscription=row,
        request_id=request_id,
    )
    return row


@transaction.atomic
def reactivate_account_subscription(
    *, subscription: BillingAccountSubscription, actor, reason: str, request_id: str | None = None
) -> BillingAccountSubscription:
    reason = _required_reason(reason)
    row = _locked_subscription(subscription.pk)
    if row.status == BillingSubscriptionState.ACTIVE:
        return row
    if row.status != BillingSubscriptionState.SUSPENDED:
        raise ValidationError({"status": "Only a suspended subscription can be manually reactivated."})
    old = subscription_state(row)
    row.status = BillingSubscriptionState.ACTIVE
    row.revision += 1
    row.full_clean()
    row.save(update_fields=["status", "revision", "updated_at"])
    append_billing_audit_event(
        billing_account=row.billing_account,
        actor=actor,
        action="subscription.reactivated",
        reason=reason,
        old_state=old,
        new_state=subscription_state(row),
        subscription=row,
        request_id=request_id,
    )
    return row


@transaction.atomic
def schedule_account_subscription_cancellation(
    *, subscription: BillingAccountSubscription, actor, reason: str, request_id: str | None = None
) -> BillingAccountSubscription:
    reason = _required_reason(reason)
    row = _locked_subscription(subscription.pk)
    if row.status == BillingSubscriptionState.CANCEL_SCHEDULED:
        return row
    if row.status in {BillingSubscriptionState.CANCELLED, BillingSubscriptionState.EXPIRED, BillingSubscriptionState.SUSPENDED}:
        raise ValidationError({"status": "This subscription cannot schedule cancellation from its current state."})
    if row.current_period_end is None or row.current_period_end <= timezone.now():
        raise ValidationError({"current_period_end": "A future current-period end is required to schedule cancellation."})
    old = subscription_state(row)
    metadata = dict(row.metadata) if isinstance(row.metadata, dict) else {}
    metadata["cancel_scheduled_from_status"] = row.status
    row.metadata = metadata
    row.status = BillingSubscriptionState.CANCEL_SCHEDULED
    row.cancel_at_period_end = True
    row.cancellation_effective_at = row.current_period_end
    row.revision += 1
    row.full_clean()
    row.save(update_fields=[
        "status",
        "cancel_at_period_end",
        "cancellation_effective_at",
        "revision",
        "metadata",
        "updated_at",
    ])
    append_billing_audit_event(
        billing_account=row.billing_account,
        actor=actor,
        action="subscription.cancel_scheduled",
        reason=reason,
        old_state=old,
        new_state=subscription_state(row),
        subscription=row,
        request_id=request_id,
    )
    return row


@transaction.atomic
def cancel_scheduled_subscription_cancellation(
    *, subscription: BillingAccountSubscription, actor, reason: str, request_id: str | None = None
) -> BillingAccountSubscription:
    reason = _required_reason(reason)
    row = _locked_subscription(subscription.pk)
    if row.status != BillingSubscriptionState.CANCEL_SCHEDULED:
        raise ValidationError({"status": "This subscription does not have a scheduled cancellation."})
    old = subscription_state(row)
    metadata = dict(row.metadata) if isinstance(row.metadata, dict) else {}
    restore_status = metadata.pop("cancel_scheduled_from_status", BillingSubscriptionState.ACTIVE)
    if restore_status not in {
        BillingSubscriptionState.TRIALING,
        BillingSubscriptionState.ACTIVE,
        BillingSubscriptionState.PAYMENT_PENDING,
        BillingSubscriptionState.PAST_DUE,
        BillingSubscriptionState.GRACE,
        BillingSubscriptionState.RESTRICTED,
    }:
        restore_status = BillingSubscriptionState.ACTIVE
    row.metadata = metadata
    row.status = restore_status
    row.cancel_at_period_end = False
    row.cancellation_effective_at = None
    row.revision += 1
    row.full_clean()
    row.save(update_fields=[
        "status",
        "cancel_at_period_end",
        "cancellation_effective_at",
        "revision",
        "metadata",
        "updated_at",
    ])
    append_billing_audit_event(
        billing_account=row.billing_account,
        actor=actor,
        action="subscription.cancel_schedule_removed",
        reason=reason,
        old_state=old,
        new_state=subscription_state(row),
        subscription=row,
        request_id=request_id,
    )
    return row


@transaction.atomic
def admin_activate_subscription_product(
    *,
    subscription: BillingAccountSubscription,
    product: BillingProduct,
    actor,
    reason: str,
    request_id: str | None = None,
) -> BillingSubscriptionProduct:
    reason = _required_reason(reason)
    subscription = BillingAccountSubscription.objects.select_related("billing_account", "plan").get(pk=subscription.pk)
    if not account_subscription_is_operational(subscription):
        raise ValidationError({"subscription": "Products can only be changed on an operational subscription."})
    existing = (
        BillingSubscriptionProduct.objects.select_related("product", "subscription__billing_account", "subscription__plan")
        .filter(subscription=subscription, product=product)
        .first()
    )
    old = subscription_product_state(existing) if existing is not None else {}
    if existing is not None and existing.status == BillingSubscriptionProductStatus.ACTIVE and existing.removal_effective_at is None:
        return existing
    row = activate_subscription_product(subscription=subscription, product_code=product.code)
    row = BillingSubscriptionProduct.objects.select_related(
        "product", "subscription__billing_account", "subscription__plan"
    ).get(pk=row.pk)
    append_billing_audit_event(
        billing_account=row.subscription.billing_account,
        actor=actor,
        action="product.added" if not old else "product.reactivated",
        reason=reason,
        old_state=old,
        new_state=subscription_product_state(row),
        product=row.product,
        subscription=row.subscription,
        request_id=request_id,
    )
    return row


@transaction.atomic
def schedule_subscription_product_removal(
    *, row: BillingSubscriptionProduct, actor, reason: str, request_id: str | None = None
) -> BillingSubscriptionProduct:
    reason = _required_reason(reason)
    locked = (
        BillingSubscriptionProduct.objects.select_for_update()
        .select_related("product", "subscription__billing_account", "subscription__plan")
        .get(pk=row.pk)
    )
    BillingAccount.objects.select_for_update().get(pk=locked.subscription.billing_account_id)
    if locked.status == BillingSubscriptionProductStatus.SCHEDULED_REMOVAL:
        return locked
    if locked.status != BillingSubscriptionProductStatus.ACTIVE:
        raise ValidationError({"status": "Only an active product can be scheduled for removal."})
    effective_at = locked.subscription.current_period_end
    if effective_at is None or effective_at <= timezone.now():
        raise ValidationError({"removal_effective_at": "A future subscription period end is required to schedule product removal."})
    old = subscription_product_state(locked)
    locked.status = BillingSubscriptionProductStatus.SCHEDULED_REMOVAL
    locked.removal_effective_at = effective_at
    locked.revision += 1
    locked.full_clean()
    locked.save(update_fields=["status", "removal_effective_at", "revision", "updated_at"])
    append_billing_audit_event(
        billing_account=locked.subscription.billing_account,
        actor=actor,
        action="product.removal_scheduled",
        reason=reason,
        old_state=old,
        new_state=subscription_product_state(locked),
        product=locked.product,
        subscription=locked.subscription,
        request_id=request_id,
    )
    return locked


@transaction.atomic
def cancel_scheduled_subscription_product_removal(
    *, row: BillingSubscriptionProduct, actor, reason: str, request_id: str | None = None
) -> BillingSubscriptionProduct:
    reason = _required_reason(reason)
    locked = (
        BillingSubscriptionProduct.objects.select_for_update()
        .select_related("product", "subscription__billing_account", "subscription__plan")
        .get(pk=row.pk)
    )
    BillingAccount.objects.select_for_update().get(pk=locked.subscription.billing_account_id)
    if locked.status != BillingSubscriptionProductStatus.SCHEDULED_REMOVAL:
        raise ValidationError({"status": "This product does not have a scheduled removal."})
    old = subscription_product_state(locked)
    locked.status = BillingSubscriptionProductStatus.ACTIVE
    locked.removal_effective_at = None
    locked.revision += 1
    locked.full_clean()
    locked.save(update_fields=["status", "removal_effective_at", "revision", "updated_at"])
    append_billing_audit_event(
        billing_account=locked.subscription.billing_account,
        actor=actor,
        action="product.removal_cancelled",
        reason=reason,
        old_state=old,
        new_state=subscription_product_state(locked),
        product=locked.product,
        subscription=locked.subscription,
        request_id=request_id,
    )
    return locked


@transaction.atomic
def admin_assign_product_to_business(
    *,
    subscription_product: BillingSubscriptionProduct,
    business,
    actor,
    reason: str,
    request_id: str | None = None,
) -> BillingBusinessProductAssignment:
    reason = _required_reason(reason)
    subscription_product = BillingSubscriptionProduct.objects.select_related(
        "product", "subscription__billing_account", "subscription__plan"
    ).get(pk=subscription_product.pk)
    if not account_subscription_is_operational(subscription_product.subscription):
        raise ValidationError({"subscription": "Business assignments can only change on an operational subscription."})
    existing = (
        BillingBusinessProductAssignment.objects.select_related(
            "subscription_product__product",
            "subscription_product__subscription__billing_account",
            "business",
        )
        .filter(subscription_product=subscription_product, business=business)
        .first()
    )
    old = assignment_state(existing) if existing is not None else {}
    row = assign_subscription_product_to_business(
        subscription_product=subscription_product,
        business=business,
    )
    row = BillingBusinessProductAssignment.objects.select_related(
        "subscription_product__product",
        "subscription_product__subscription__billing_account",
        "business",
    ).get(pk=row.pk)
    append_billing_audit_event(
        billing_account=row.subscription_product.subscription.billing_account,
        actor=actor,
        action="business.assigned" if not old else "business.assignment_reactivated",
        reason=reason,
        old_state=old,
        new_state=assignment_state(row),
        business=row.business,
        product=row.subscription_product.product,
        subscription=row.subscription_product.subscription,
        request_id=request_id,
    )
    return row


@transaction.atomic
def admin_remove_business_assignment(
    *, assignment: BillingBusinessProductAssignment, actor, reason: str, request_id: str | None = None
) -> BillingBusinessProductAssignment:
    reason = _required_reason(reason)
    locked = BillingBusinessProductAssignment.objects.select_related(
        "subscription_product__product",
        "subscription_product__subscription__billing_account",
        "business",
    ).get(pk=assignment.pk)
    old = assignment_state(locked)
    row = remove_subscription_product_from_business(assignment=locked)
    row = BillingBusinessProductAssignment.objects.select_related(
        "subscription_product__product",
        "subscription_product__subscription__billing_account",
        "business",
    ).get(pk=row.pk)
    if old.get("status") != row.status:
        append_billing_audit_event(
            billing_account=row.subscription_product.subscription.billing_account,
            actor=actor,
            action="business.unassigned",
            reason=reason,
            old_state=old,
            new_state=assignment_state(row),
            business=row.business,
            product=row.subscription_product.product,
            subscription=row.subscription_product.subscription,
            request_id=request_id,
        )
    return row
