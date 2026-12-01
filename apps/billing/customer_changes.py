from __future__ import annotations

import hashlib
import json
from decimal import Decimal, ROUND_HALF_UP
import calendar
from typing import Any

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from .admin_control import (
    append_billing_audit_event,
    assignment_state,
    subscription_product_state,
    subscription_state,
)
from .domain import (
    ASSIGNMENT_ENTITLEMENT_AUTHORITY,
    account_subscription_is_operational,
    activate_subscription_product,
    assign_subscription_product_to_business,
    subscription_capacity_snapshot,
)
from .entitlements import _subscription_is_effective
from apps.common.product_scope import FATOORA_PRODUCTS

from .storage_usage import assert_reduction_fits_current_usage, prospective_storage_entitlement_bytes
from .payment_provider import payment_provider_status

from .models import (
    BILLING_CAPACITY_ASSIGNMENT_STATES,
    BillingAccount,
    BillingAccountStatus,
    BillingAccountSubscription,
    BillingAuditSource,
    BillingBusinessAssignmentStatus,
    BillingBusinessProductAssignment,
    BillingCustomerMutation,
    BillingCustomerMutationStatus,
    BillingOperatingPlan,
    BillingPlanProduct,
    BillingProduct,
    BillingProductPrice,
    BillingSubscriptionProduct,
    BillingSubscriptionProductStatus,
    BillingSubscriptionState,
    BillingInterval,
    BillingStorageAddonOffer,
)


DEFAULT_VAT_RATE = Decimal(str(getattr(settings, "BILLING_VAT_RATE", "0.15")))
CUSTOMER_AUDIT_SOURCE = BillingAuditSource.API


def _money(value: Decimal) -> str:
    return str(value.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


def _now_iso() -> str:
    return timezone.now().isoformat()


def _date_iso(value) -> str | None:
    return value.isoformat() if value else None


def _request_fingerprint(operation: str, payload: dict[str, Any]) -> str:
    raw = json.dumps(
        {"operation": operation, "payload": payload},
        sort_keys=True,
        separators=(",", ":"),
        default=str,
    ).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def _required_idempotency_key(value: str | None) -> str:
    key = str(value or "").strip()
    if not key:
        raise ValidationError({"idempotency_key": "Idempotency-Key header is required for Billing mutations."})
    if len(key) > 160:
        raise ValidationError({"idempotency_key": "Idempotency key is too long."})
    return key


def _require_owner_account(*, user) -> BillingAccount:
    account = BillingAccount.objects.select_related("owner").filter(owner=user).first()
    if account is None:
        raise ValidationError({"billing_account": "Generic Billing account is not backfilled yet."})
    if account.owner_id != getattr(user, "pk", None):
        raise ValidationError({"billing_account": "Billing account administration is restricted to the account owner."})
    return account


def _open_subscription(account: BillingAccount) -> BillingAccountSubscription | None:
    return (
        BillingAccountSubscription.objects.select_related("plan", "billing_account")
        .filter(billing_account=account, status__in=BillingAccountSubscription.OPEN_STATES)
        .order_by("-updated_at", "-created_at")
        .first()
    )


def _effective_price(*, plan: BillingOperatingPlan, product: BillingProduct, interval: str, currency: str) -> BillingProductPrice | None:
    today = timezone.localdate()
    return (
        BillingProductPrice.objects.select_related("plan_product", "plan_product__product", "plan_product__plan")
        .filter(
            plan_product__plan=plan,
            plan_product__product=product,
            plan_product__is_available=True,
            interval=interval,
            currency=currency,
            is_active=True,
            effective_from__lte=today,
        )
        .filter(Q(effective_until__isnull=True) | Q(effective_until__gte=today))
        .order_by("-effective_from", "-created_at")
        .first()
    )


def _price_payload(price: BillingProductPrice | None) -> dict[str, Any] | None:
    if price is None:
        return None
    ex_vat = price.amount_ex_vat
    vat = (ex_vat * DEFAULT_VAT_RATE).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    return {
        "currency": price.currency,
        "amountExVat": _money(ex_vat),
        "vatRate": str(DEFAULT_VAT_RATE),
        "vatAmount": _money(vat),
        "amountInclVat": _money(ex_vat + vat),
        "effectiveFrom": price.effective_from.isoformat(),
        "effectiveUntil": _date_iso(price.effective_until),
    }


def _plan_price_total(*, plan: BillingOperatingPlan, products: list[BillingProduct], interval: str, currency: str) -> Decimal:
    total = Decimal("0.00")
    for product in products:
        price = _effective_price(plan=plan, product=product, interval=interval, currency=currency)
        if price is None:
            raise ValidationError({"pricing": f"No active {interval} {currency} price exists for {product.name} on {plan.name}."})
        total += price.amount_ex_vat
    return total


def _subscription_product_effective(row: BillingSubscriptionProduct) -> bool:
    if row.status == BillingSubscriptionProductStatus.ACTIVE:
        return True
    return bool(
        row.status == BillingSubscriptionProductStatus.SCHEDULED_REMOVAL
        and row.removal_effective_at
        and row.removal_effective_at > timezone.now()
    )


def _assignment_effective(row: BillingBusinessProductAssignment) -> bool:
    if row.status == BillingBusinessAssignmentStatus.ACTIVE:
        return True
    return bool(
        row.status == BillingBusinessAssignmentStatus.SCHEDULED_REMOVAL
        and row.removal_effective_at
        and row.removal_effective_at > timezone.now()
    )


def _plan_payload(plan: BillingOperatingPlan, products: list[BillingProduct]) -> dict[str, Any]:
    availability = {
        row.product_id: row
        for row in BillingPlanProduct.objects.filter(plan=plan, product__in=products).select_related("product")
    }
    price_rows = (
        BillingProductPrice.objects.select_related("plan_product", "plan_product__product")
        .filter(plan_product__plan=plan, plan_product__product__in=products, plan_product__is_available=True, is_active=True)
        .order_by("plan_product__product__display_order", "interval", "-effective_from")
    )
    prices: dict[str, dict[str, Any]] = {product.code: {} for product in products}
    today = timezone.localdate()
    for row in price_rows:
        if row.effective_from > today or (row.effective_until and row.effective_until < today):
            continue
        code = row.plan_product.product.code
        if row.interval not in prices[code]:
            prices[code][row.interval] = _price_payload(row)
    return {
        "id": str(plan.pk),
        "code": plan.code,
        "name": plan.name,
        "badge": plan.badge,
        "description": plan.description,
        "businessLimit": plan.business_limit,
        "businessLimitLabel": plan.business_limit_label,
        "storageContributionBytes": int(plan.storage_contribution_bytes),
        "unlimitedInternalUsers": bool(plan.unlimited_internal_users),
        "supportLevel": plan.support_level,
        "currency": plan.default_currency,
        "products": [
            {
                "code": product.code,
                "available": bool(availability.get(product.pk) and availability[product.pk].is_available),
                "prices": prices.get(product.code, {}),
            }
            for product in products
        ],
    }


def plans_products_snapshot(*, user, selected_business=None) -> dict[str, Any]:
    account = BillingAccount.objects.select_related("owner").filter(owner=user).first()
    products = list(BillingProduct.objects.filter(is_active=True, code__in=FATOORA_PRODUCTS).order_by("display_order", "name", "code"))
    plans = list(BillingOperatingPlan.objects.filter(is_active=True).order_by("display_order", "name", "code"))
    storage_offers = list(BillingStorageAddonOffer.objects.filter(is_active=True).order_by("display_order", "capacity_bytes", "name"))
    storage_offer_payloads = [
        {
            "code": offer.code,
            "name": offer.name,
            "capacityBytes": int(offer.capacity_bytes),
            "currency": offer.currency,
            "amountExVat": _money(offer.amount_ex_vat),
            "vatRate": str(offer.vat_rate),
            "vatAmount": _money((offer.amount_ex_vat * offer.vat_rate).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)),
            "amountInclVat": _money((offer.amount_ex_vat * (Decimal("1.00") + offer.vat_rate)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)),
        }
        for offer in storage_offers
    ]
    if account is None:
        return {
            "authority": ASSIGNMENT_ENTITLEMENT_AUTHORITY,
            "writesEnabled": False,
            "testPlanActivationEnabled": bool(getattr(settings, "BILLING_TEST_PLAN_ACTIVATION", False)),
            "writeBlockReason": "billing_account_required",
            "subscription": None,
            "plans": [_plan_payload(plan, products) for plan in plans],
            "products": [
                {"id": str(product.pk), "code": product.code, "name": product.name, "description": product.description, "sellable": product.is_sellable, "setupStrategy": product.setup_strategy}
                for product in products
            ],
            "businesses": [],
            "storageOffers": storage_offer_payloads,
            "selectedBusinessId": str(selected_business.pk) if selected_business else None,
            "serverTime": _now_iso(),
        }

    subscription = _open_subscription(account)
    test_reactivation = bool(getattr(settings, "BILLING_TEST_PLAN_ACTIVATION", False))
    if subscription is None and test_reactivation:
        subscription = account.subscriptions.select_related("plan").filter(status__in=[BillingSubscriptionState.EXPIRED, BillingSubscriptionState.CANCELLED]).first()
    test_reactivation = test_reactivation and subscription is not None and subscription.status in {BillingSubscriptionState.EXPIRED, BillingSubscriptionState.CANCELLED}
    authority = ASSIGNMENT_ENTITLEMENT_AUTHORITY
    writes_enabled = bool(
        account.status == BillingAccountStatus.ACTIVE
        and (account_subscription_is_operational(subscription) or test_reactivation)
    )
    write_block_reason = None
    if account.status != BillingAccountStatus.ACTIVE:
        write_block_reason = "billing_account_not_active"
    elif not account_subscription_is_operational(subscription) and not test_reactivation:
        write_block_reason = "subscription_not_operational"

    businesses = list(account.owner.owned_business_accounts.filter(is_active=True).order_by("name", "created_at", "id"))
    subscription_products: dict[str, BillingSubscriptionProduct] = {}
    assignments_by_product: dict[str, list[BillingBusinessProductAssignment]] = {}
    if subscription is not None:
        rows = list(
            BillingSubscriptionProduct.objects.filter(subscription=subscription)
            .select_related("product")
            .prefetch_related("business_assignments__business")
            .order_by("product__display_order", "product__name")
        )
        for row in rows:
            subscription_products[row.product.code] = row
            assignments_by_product[row.product.code] = list(row.business_assignments.all())

    product_rows = []
    for product in products:
        sub_product = subscription_products.get(product.code)
        assignment_rows = assignments_by_product.get(product.code, [])
        product_rows.append({
            "id": str(product.pk),
            "code": product.code,
            "name": product.name,
            "description": product.description,
            "sellable": bool(product.is_sellable),
            "setupStrategy": product.setup_strategy,
            "subscriptionProduct": None if sub_product is None else {
                "id": str(sub_product.pk),
                "status": sub_product.status,
                "revision": int(sub_product.revision),
                "effective": _subscription_product_effective(sub_product),
                "removalEffectiveAt": _date_iso(sub_product.removal_effective_at),
                "storageContributionBytes": int(sub_product.storage_contribution_bytes),
            },
            "assignments": [
                {
                    "id": str(assignment.pk),
                    "businessId": str(assignment.business_id),
                    "businessName": assignment.business.name,
                    "status": assignment.status,
                    "revision": int(assignment.revision),
                    "effective": _assignment_effective(assignment),
                    "removalEffectiveAt": _date_iso(assignment.removal_effective_at),
                }
                for assignment in assignment_rows
            ],
        })

    subscription_payload = None
    if subscription is not None:
        capacity = subscription_capacity_snapshot(subscription=subscription)
        metadata = subscription.metadata if isinstance(subscription.metadata, dict) else {}
        subscription_payload = {
            "id": str(subscription.pk),
            "status": subscription.status,
            "effective": account.status == BillingAccountStatus.ACTIVE and _subscription_is_effective(subscription),
            "revision": int(subscription.revision),
            "billingInterval": subscription.billing_interval,
            "currentPeriodEnd": _date_iso(subscription.current_period_end),
            "planCode": subscription.plan.code,
            "planId": str(subscription.plan_id),
            "capacity": {
                "usedBusinesses": capacity.used_businesses,
                "businessLimit": capacity.business_limit,
                "availableBusinesses": capacity.available_businesses,
            },
            "scheduledPlanChange": metadata.get("scheduled_plan_change"),
        }

    return {
        "authority": authority,
        "writesEnabled": writes_enabled,
        "testPlanActivationEnabled": bool(getattr(settings, "BILLING_TEST_PLAN_ACTIVATION", False)),
        "writeBlockReason": write_block_reason,
        "subscription": subscription_payload,
        "plans": [_plan_payload(plan, products) for plan in plans],
        "products": product_rows,
        "businesses": [{"id": str(b.pk), "name": b.name} for b in businesses],
        "storageOffers": storage_offer_payloads,
        "selectedBusinessId": str(selected_business.pk) if selected_business else None,
        "serverTime": _now_iso(),
    }


def _lock_mutation(*, user, operation: str, payload: dict[str, Any], idempotency_key: str) -> tuple[BillingAccount, BillingCustomerMutation, bool]:
    account = _require_owner_account(user=user)
    account = BillingAccount.objects.select_for_update().select_related("owner").get(pk=account.pk)
    if account.status != BillingAccountStatus.ACTIVE:
        raise ValidationError({"billing_account": "Billing account is not active."})
    key = _required_idempotency_key(idempotency_key)
    fingerprint = _request_fingerprint(operation, payload)
    existing = BillingCustomerMutation.objects.select_for_update().filter(
        billing_account=account,
        idempotency_key=key,
    ).first()
    if existing is not None:
        if existing.operation != operation or existing.request_fingerprint != fingerprint:
            raise ValidationError({"idempotency_key": "This idempotency key was already used for a different Billing request."})
        if existing.status == BillingCustomerMutationStatus.PROCESSING:
            raise ValidationError({"idempotency_key": "An identical Billing request is already processing."})
        return account, existing, True

    receipt = BillingCustomerMutation(
        billing_account=account,
        actor=user,
        idempotency_key=key,
        operation=operation,
        request_fingerprint=fingerprint,
        status=BillingCustomerMutationStatus.PROCESSING,
        response={},
    )
    receipt.full_clean()
    receipt.save()
    return account, receipt, False


def _finish_receipt(receipt: BillingCustomerMutation, *, response: dict[str, Any], blocked: bool = False) -> dict[str, Any]:
    receipt.status = BillingCustomerMutationStatus.BLOCKED if blocked else BillingCustomerMutationStatus.APPLIED
    receipt.response = response
    receipt.save(update_fields=["status", "response", "updated_at"])
    return response


def _replay_response(receipt: BillingCustomerMutation) -> dict[str, Any]:
    response = dict(receipt.response) if isinstance(receipt.response, dict) else {}
    response["idempotentReplay"] = True
    return response


def _locked_operational_subscription(account: BillingAccount, expected_revision: int, *, allow_test_activation: bool = False) -> BillingAccountSubscription:
    subscription = (
        BillingAccountSubscription.objects.select_for_update()
        .select_related("billing_account", "plan")
        .filter(billing_account=account, status__in=BillingAccountSubscription.OPEN_STATES)
        .order_by("-updated_at", "-created_at")
        .first()
    )
    if subscription is None and allow_test_activation:
        subscription = (BillingAccountSubscription.objects.select_for_update().select_related("billing_account", "plan")
            .filter(billing_account=account, status__in=[BillingSubscriptionState.EXPIRED, BillingSubscriptionState.CANCELLED])
            .order_by("-updated_at", "-created_at").first())
    test_reactivation = allow_test_activation and subscription is not None and subscription.status in {BillingSubscriptionState.EXPIRED, BillingSubscriptionState.CANCELLED}
    if not account_subscription_is_operational(subscription) and not test_reactivation:
        raise ValidationError({"subscription": "The current subscription is not operational for customer changes."})
    if int(expected_revision) != int(subscription.revision):
        raise ValidationError({"revision": f"Subscription revision conflict. Current revision is {subscription.revision}."})
    return subscription


def _customer_reason(operation: str, subject: str) -> str:
    return f"Customer self-service {operation}: {subject}"[:500]


def _apply_test_plan_activation(*, account, subscription, target, user, receipt) -> dict[str, Any]:
    """Immediately activate a complete plan during explicit acceptance testing."""

    businesses = list(
        account.owner.owned_business_accounts
        .filter(is_active=True)
        .order_by("created_at", "id")
    )
    if target.business_limit is not None and len(businesses) > target.business_limit:
        return _finish_receipt(receipt, blocked=True, response={
            "status": "blocked",
            "reasonCode": "business_capacity_exceeded",
            "usedBusinesses": len(businesses),
            "targetBusinessLimit": target.business_limit,
            "testingMode": True,
        })

    old = subscription_state(subscription)
    metadata = dict(subscription.metadata) if isinstance(subscription.metadata, dict) else {}
    metadata.pop("scheduled_plan_change", None)
    metadata["test_plan_activation"] = {
        "planCode": target.code,
        "activatedAt": _now_iso(),
        "requestId": str(receipt.pk),
    }
    # Acceptance activation is a new, bounded operational period, not another trial.
    # Preserve a live paid period; replace expired/trial dates so both runtimes agree.
    now = timezone.now()
    if subscription.status != BillingSubscriptionState.ACTIVE or subscription.current_period_end is None or subscription.current_period_end <= now:
        subscription.current_period_start = now
        months = 1 if subscription.billing_interval == BillingInterval.MONTHLY else (60 if subscription.billing_interval == BillingInterval.FIVE_YEAR else 12)
        year, month = divmod(now.year * 12 + now.month - 1 + months, 12)
        subscription.current_period_end = now.replace(year=year, month=month + 1, day=min(now.day, calendar.monthrange(year, month + 1)[1]))
    subscription.status = BillingSubscriptionState.ACTIVE
    subscription.trial_end = None
    subscription.grace_until = None
    subscription.cancel_at_period_end = False
    subscription.cancellation_effective_at = None
    subscription.plan = target
    subscription.metadata = metadata
    subscription.revision += 1
    subscription.full_clean()
    subscription.save(update_fields=["plan", "metadata", "revision", "updated_at", "status", "current_period_start", "current_period_end", "trial_end", "grace_until", "cancel_at_period_end", "cancellation_effective_at"])

    plan_products = list(
        BillingPlanProduct.objects
        .select_related("product")
        .filter(plan=target, is_available=True, product__is_active=True)
        .order_by("product__display_order", "product__code")
    )
    activated_products: list[str] = []
    for plan_product in plan_products:
        subscription_product = activate_subscription_product(
            subscription=subscription,
            product_code=plan_product.product.code,
        )
        activated_products.append(plan_product.product.code)
        for business in businesses:
            assign_subscription_product_to_business(
                subscription_product=subscription_product,
                business=business,
            )

    append_billing_audit_event(
        billing_account=account,
        actor=user,
        action="plan.test_activated",
        reason=_customer_reason("test plan activation", target.code),
        old_state=old,
        new_state=subscription_state(subscription) | {
            "testingMode": True,
            "activatedProducts": activated_products,
            "businessIds": [str(business.pk) for business in businesses],
        },
        subscription=subscription,
        request_id=str(receipt.pk),
        source=CUSTOMER_AUDIT_SOURCE,
    )
    return _finish_receipt(receipt, response={
        "status": "applied",
        "testingMode": True,
        "targetPlan": target.code,
        "activatedProducts": activated_products,
        "assignedBusinessIds": [str(business.pk) for business in businesses],
        "effectiveAt": _now_iso(),
        "subscriptionRevision": subscription.revision,
    })


@transaction.atomic
def customer_change_plan(*, user, target_plan_code: str, expected_revision: int, idempotency_key: str) -> dict[str, Any]:
    payload = {"targetPlanCode": str(target_plan_code or "").strip().lower(), "expectedRevision": int(expected_revision)}
    account, receipt, replay = _lock_mutation(user=user, operation="change_plan", payload=payload, idempotency_key=idempotency_key)
    if replay:
        return _replay_response(receipt)
    subscription = _locked_operational_subscription(account, expected_revision, allow_test_activation=bool(getattr(settings, "BILLING_TEST_PLAN_ACTIVATION", False)))
    target = BillingOperatingPlan.objects.filter(code=payload["targetPlanCode"], is_active=True).first()
    if target is None:
        raise ValidationError({"plan": "Target operating plan is unavailable."})
    if bool(getattr(settings, "BILLING_TEST_PLAN_ACTIVATION", False)):
        return _apply_test_plan_activation(
            account=account,
            subscription=subscription,
            target=target,
            user=user,
            receipt=receipt,
        )
    if target.pk == subscription.plan_id:
        return _finish_receipt(receipt, response={"status": "no_change", "subscriptionRevision": subscription.revision, "effectiveAt": _now_iso()})

    active_rows = list(
        BillingSubscriptionProduct.objects.select_related("product")
        .filter(subscription=subscription)
        .filter(Q(status=BillingSubscriptionProductStatus.ACTIVE) | Q(status=BillingSubscriptionProductStatus.SCHEDULED_REMOVAL, removal_effective_at__gt=timezone.now()))
    )
    active_products = [row.product for row in active_rows]
    unavailable = [
        product.code
        for product in active_products
        if not BillingPlanProduct.objects.filter(plan=target, product=product, is_available=True).exists()
    ]
    if unavailable:
        return _finish_receipt(receipt, blocked=True, response={"status": "blocked", "reasonCode": "target_plan_missing_products", "products": unavailable})

    capacity = subscription_capacity_snapshot(subscription=subscription)
    if target.business_limit is not None and capacity.used_businesses > target.business_limit:
        return _finish_receipt(receipt, blocked=True, response={
            "status": "blocked",
            "reasonCode": "business_capacity_exceeded",
            "usedBusinesses": capacity.used_businesses,
            "targetBusinessLimit": target.business_limit,
        })

    currency = subscription.billing_account.default_currency
    current_total = _plan_price_total(plan=subscription.plan, products=active_products, interval=subscription.billing_interval, currency=currency)
    target_total = _plan_price_total(plan=target, products=active_products, interval=subscription.billing_interval, currency=currency)
    if target_total > current_total:
        vat = ((target_total - current_total) * DEFAULT_VAT_RATE).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        provider_status = payment_provider_status()
        return _finish_receipt(receipt, blocked=True, response={
            "status": "payment_required",
            "reasonCode": "plan_expansion_requires_payment",
            "mutationId": str(receipt.pk),
            "subscriptionRevision": subscription.revision,
            "currentPlan": subscription.plan.code,
            "targetPlan": target.code,
            "currency": currency,
            "recurringDeltaExVat": _money(target_total - current_total),
            "vatRate": str(DEFAULT_VAT_RATE),
            "vatOnDelta": _money(vat),
            "recurringDeltaInclVat": _money((target_total - current_total) + vat),
            "paymentInfrastructureReady": provider_status["checkoutEnabled"],
            "paymentProvider": provider_status["provider"],
        })

    effective_at = subscription.current_period_end
    if effective_at is None or effective_at <= timezone.now():
        raise ValidationError({"current_period_end": "A future subscription period end is required to schedule a plan reduction."})
    prospective_storage = prospective_storage_entitlement_bytes(
        subscription=subscription,
        plan_storage_contribution_bytes=int(target.storage_contribution_bytes),
        at=effective_at,
    )
    storage_check = assert_reduction_fits_current_usage(
        subscription=subscription,
        prospective_entitlement_bytes=prospective_storage,
    )
    if not storage_check["allowed"]:
        return _finish_receipt(receipt, blocked=True, response={
            "status": "blocked",
            **storage_check,
            "targetPlan": target.code,
            "capacityValidationPending": False,
        })

    old = subscription_state(subscription)
    metadata = dict(subscription.metadata) if isinstance(subscription.metadata, dict) else {}
    metadata["scheduled_plan_change"] = {
        "targetPlanId": str(target.pk),
        "targetPlanCode": target.code,
        "effectiveAt": effective_at.isoformat(),
        "requestedAt": _now_iso(),
        "requestId": str(receipt.pk),
        "capacityValidationPending": False,
        "storageUsedBytesAtValidation": storage_check["usedBytes"],
        "storageEntitlementAfterBytes": storage_check["prospectiveEntitlementBytes"],
    }
    subscription.metadata = metadata
    subscription.revision += 1
    subscription.full_clean()
    subscription.save(update_fields=["metadata", "revision", "updated_at"])
    append_billing_audit_event(
        billing_account=account,
        actor=user,
        action="plan.change_scheduled",
        reason=_customer_reason("plan change", f"{old['plan']} → {target.code}"),
        old_state=old,
        new_state=subscription_state(subscription) | {"scheduled_plan_change": metadata["scheduled_plan_change"]},
        subscription=subscription,
        request_id=str(receipt.pk),
        source=CUSTOMER_AUDIT_SOURCE,
    )
    return _finish_receipt(receipt, response={
        "status": "scheduled",
        "targetPlan": target.code,
        "effectiveAt": effective_at.isoformat(),
        "subscriptionRevision": subscription.revision,
        "capacityValidationPending": False,
        "storageUsedBytesAtValidation": storage_check["usedBytes"],
        "storageEntitlementAfterBytes": storage_check["prospectiveEntitlementBytes"],
    })


@transaction.atomic
def customer_cancel_scheduled_plan_change(*, user, expected_revision: int, idempotency_key: str) -> dict[str, Any]:
    payload = {"expectedRevision": int(expected_revision)}
    account, receipt, replay = _lock_mutation(user=user, operation="cancel_plan_change", payload=payload, idempotency_key=idempotency_key)
    if replay:
        return _replay_response(receipt)
    subscription = _locked_operational_subscription(account, expected_revision)
    metadata = dict(subscription.metadata) if isinstance(subscription.metadata, dict) else {}
    scheduled = metadata.pop("scheduled_plan_change", None)
    if not scheduled:
        return _finish_receipt(receipt, response={"status": "no_change", "subscriptionRevision": subscription.revision, "effectiveAt": _now_iso()})
    old = subscription_state(subscription) | {"scheduled_plan_change": scheduled}
    subscription.metadata = metadata
    subscription.revision += 1
    subscription.save(update_fields=["metadata", "revision", "updated_at"])
    append_billing_audit_event(
        billing_account=account,
        actor=user,
        action="plan.change_cancelled",
        reason=_customer_reason("plan change cancellation", str(scheduled.get("targetPlanCode") or "scheduled plan")),
        old_state=old,
        new_state=subscription_state(subscription),
        subscription=subscription,
        request_id=str(receipt.pk),
        source=CUSTOMER_AUDIT_SOURCE,
    )
    return _finish_receipt(receipt, response={"status": "cancelled", "subscriptionRevision": subscription.revision, "effectiveAt": _now_iso()})


@transaction.atomic
def customer_add_product(*, user, product_code: str, expected_revision: int, idempotency_key: str) -> dict[str, Any]:
    payload = {"productCode": str(product_code or "").strip().lower(), "expectedRevision": int(expected_revision)}
    account, receipt, replay = _lock_mutation(user=user, operation="add_product", payload=payload, idempotency_key=idempotency_key)
    if replay:
        return _replay_response(receipt)
    subscription = _locked_operational_subscription(account, expected_revision)
    product = BillingProduct.objects.filter(code=payload["productCode"], code__in=FATOORA_PRODUCTS, is_active=True, is_sellable=True).first()
    if product is None:
        raise ValidationError({"product": "Product is unavailable for self-service purchase."})
    if not BillingPlanProduct.objects.filter(plan=subscription.plan, product=product, is_available=True).exists():
        raise ValidationError({"product": "This product is unavailable on the current plan."})
    existing = BillingSubscriptionProduct.objects.select_for_update().filter(subscription=subscription, product=product).first()
    if existing is not None and _subscription_product_effective(existing):
        return _finish_receipt(receipt, response={"status": "no_change", "productCode": product.code, "subscriptionProductRevision": existing.revision, "effectiveAt": _now_iso()})

    if bool(getattr(settings, "BILLING_TEST_PLAN_ACTIVATION", False)):
        businesses = list(
            account.owner.owned_business_accounts
            .filter(is_active=True)
            .order_by("created_at", "id")
        )
        if subscription.plan.business_limit is not None and len(businesses) > subscription.plan.business_limit:
            return _finish_receipt(receipt, blocked=True, response={
                "status": "blocked",
                "reasonCode": "business_capacity_exceeded",
                "usedBusinesses": len(businesses),
                "targetBusinessLimit": subscription.plan.business_limit,
                "testingMode": True,
            })
        old = subscription_product_state(existing) if existing is not None else {}
        row = activate_subscription_product(
            subscription=subscription,
            product_code=product.code,
            metadata={"created_via": "customer_api", "testing_mode": True},
        )
        for business in businesses:
            assign_subscription_product_to_business(subscription_product=row, business=business)
        append_billing_audit_event(
            billing_account=account,
            actor=user,
            action="product.test_activated",
            reason=_customer_reason("test product activation", product.code),
            old_state=old,
            new_state=subscription_product_state(row) | {
                "testingMode": True,
                "businessIds": [str(business.pk) for business in businesses],
            },
            product=product,
            subscription=subscription,
            request_id=str(receipt.pk),
            source=CUSTOMER_AUDIT_SOURCE,
        )
        return _finish_receipt(receipt, response={
            "status": "applied",
            "testingMode": True,
            "productCode": product.code,
            "assignedBusinessIds": [str(business.pk) for business in businesses],
            "subscriptionProductRevision": row.revision,
            "effectiveAt": _now_iso(),
        })

    price = _effective_price(plan=subscription.plan, product=product, interval=subscription.billing_interval, currency=account.default_currency)
    if price is None:
        raise ValidationError({"pricing": "No active price is configured for this product and billing interval."})
    if price.amount_ex_vat > Decimal("0.00"):
        quote = _price_payload(price)
        provider_status = payment_provider_status()
        return _finish_receipt(receipt, blocked=True, response={
            "status": "payment_required",
            "reasonCode": "product_activation_requires_payment",
            "mutationId": str(receipt.pk),
            "subscriptionRevision": subscription.revision,
            "productCode": product.code,
            "quote": quote,
            "paymentInfrastructureReady": provider_status["checkoutEnabled"],
            "paymentProvider": provider_status["provider"],
        })

    old = subscription_product_state(existing) if existing is not None else {}
    row = activate_subscription_product(subscription=subscription, product_code=product.code, metadata={"created_via": "customer_api"})
    subscription.refresh_from_db()
    append_billing_audit_event(
        billing_account=account,
        actor=user,
        action="product.added",
        reason=_customer_reason("product activation", product.code),
        old_state=old,
        new_state=subscription_product_state(row),
        product=product,
        subscription=subscription,
        request_id=str(receipt.pk),
        source=CUSTOMER_AUDIT_SOURCE,
    )
    return _finish_receipt(receipt, response={"status": "applied", "productCode": product.code, "subscriptionProductRevision": row.revision, "effectiveAt": _now_iso()})


@transaction.atomic
def customer_add_storage(*, user, offer_code: str, expected_revision: int, idempotency_key: str) -> dict[str, Any]:
    payload = {"offerCode": str(offer_code or "").strip().lower(), "expectedRevision": int(expected_revision)}
    account, receipt, replay = _lock_mutation(user=user, operation="add_storage", payload=payload, idempotency_key=idempotency_key)
    if replay:
        return _replay_response(receipt)
    subscription = _locked_operational_subscription(account, expected_revision)
    offer = BillingStorageAddonOffer.objects.filter(code=payload["offerCode"], is_active=True).first()
    if offer is None:
        raise ValidationError({"offer": "Storage add-on offer is unavailable."})
    if offer.currency != account.default_currency:
        raise ValidationError({"offer": "Storage offer currency does not match the Billing account currency."})
    vat = (offer.amount_ex_vat * offer.vat_rate).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    quote = {
        "currency": offer.currency,
        "amountExVat": _money(offer.amount_ex_vat),
        "vatRate": str(offer.vat_rate),
        "vatAmount": _money(vat),
        "amountInclVat": _money(offer.amount_ex_vat + vat),
    }
    provider_status = payment_provider_status()
    return _finish_receipt(receipt, blocked=True, response={
        "status": "payment_required",
        "reasonCode": "storage_addon_requires_payment",
        "mutationId": str(receipt.pk),
        "subscriptionRevision": subscription.revision,
        "offerCode": offer.code,
        "capacityBytes": int(offer.capacity_bytes),
        "quote": quote,
        "paymentInfrastructureReady": provider_status["checkoutEnabled"],
        "paymentProvider": provider_status["provider"],
    })


@transaction.atomic
def customer_schedule_product_removal(*, user, product_code: str, expected_revision: int, idempotency_key: str) -> dict[str, Any]:
    payload = {"productCode": str(product_code or "").strip().lower(), "expectedRevision": int(expected_revision)}
    account, receipt, replay = _lock_mutation(user=user, operation="remove_product", payload=payload, idempotency_key=idempotency_key)
    if replay:
        return _replay_response(receipt)
    subscription = _open_subscription(account)
    if not account_subscription_is_operational(subscription):
        raise ValidationError({"subscription": "The current subscription is not operational for customer changes."})
    row = (
        BillingSubscriptionProduct.objects.select_for_update()
        .select_related("product", "subscription")
        .filter(subscription=subscription, product__code=payload["productCode"])
        .first()
    )
    if row is None or not _subscription_product_effective(row):
        raise ValidationError({"product": "The product is not currently active on this subscription."})
    if int(expected_revision) != int(row.revision):
        raise ValidationError({"revision": f"Product revision conflict. Current revision is {row.revision}."})
    if row.status == BillingSubscriptionProductStatus.SCHEDULED_REMOVAL:
        return _finish_receipt(receipt, response={"status": "no_change", "productCode": row.product.code, "subscriptionProductRevision": row.revision, "effectiveAt": _date_iso(row.removal_effective_at)})
    effective_at = subscription.current_period_end
    if effective_at is None or effective_at <= timezone.now():
        raise ValidationError({"current_period_end": "A future period end is required to schedule product removal."})
    prospective_storage = prospective_storage_entitlement_bytes(
        subscription=subscription,
        excluded_product_code=row.product.code,
        at=effective_at,
    )
    storage_check = assert_reduction_fits_current_usage(
        subscription=subscription,
        prospective_entitlement_bytes=prospective_storage,
    )
    if not storage_check["allowed"]:
        return _finish_receipt(receipt, blocked=True, response={
            "status": "blocked",
            **storage_check,
            "productCode": row.product.code,
            "capacityValidationPending": False,
        })

    old = subscription_product_state(row)
    row.status = BillingSubscriptionProductStatus.SCHEDULED_REMOVAL
    row.removal_effective_at = effective_at
    row.revision += 1
    row.full_clean()
    row.save(update_fields=["status", "removal_effective_at", "revision", "updated_at"])
    append_billing_audit_event(
        billing_account=account,
        actor=user,
        action="product.removal_scheduled",
        reason=_customer_reason("product removal", row.product.code),
        old_state=old,
        new_state=subscription_product_state(row),
        product=row.product,
        subscription=subscription,
        request_id=str(receipt.pk),
        source=CUSTOMER_AUDIT_SOURCE,
        metadata={"capacity_validation_pending": False, "storage_used_bytes": storage_check["usedBytes"], "storage_entitlement_after_bytes": storage_check["prospectiveEntitlementBytes"]},
    )
    return _finish_receipt(receipt, response={
        "status": "scheduled",
        "productCode": row.product.code,
        "subscriptionProductRevision": row.revision,
        "effectiveAt": effective_at.isoformat(),
        "capacityValidationPending": False,
        "storageUsedBytesAtValidation": storage_check["usedBytes"],
        "storageEntitlementAfterBytes": storage_check["prospectiveEntitlementBytes"],
    })


@transaction.atomic
def customer_cancel_product_removal(*, user, product_code: str, expected_revision: int, idempotency_key: str) -> dict[str, Any]:
    payload = {"productCode": str(product_code or "").strip().lower(), "expectedRevision": int(expected_revision)}
    account, receipt, replay = _lock_mutation(user=user, operation="cancel_product_removal", payload=payload, idempotency_key=idempotency_key)
    if replay:
        return _replay_response(receipt)
    subscription = _open_subscription(account)
    if subscription is None:
        raise ValidationError({"subscription": "No generic subscription exists."})
    row = (
        BillingSubscriptionProduct.objects.select_for_update()
        .select_related("product", "subscription")
        .filter(subscription=subscription, product__code=payload["productCode"])
        .first()
    )
    if row is None:
        raise ValidationError({"product": "Product is not attached to this subscription."})
    if int(expected_revision) != int(row.revision):
        raise ValidationError({"revision": f"Product revision conflict. Current revision is {row.revision}."})
    if row.status != BillingSubscriptionProductStatus.SCHEDULED_REMOVAL:
        return _finish_receipt(receipt, response={"status": "no_change", "productCode": row.product.code, "subscriptionProductRevision": row.revision, "effectiveAt": _now_iso()})
    old = subscription_product_state(row)
    row.status = BillingSubscriptionProductStatus.ACTIVE
    row.removal_effective_at = None
    row.revision += 1
    row.full_clean()
    row.save(update_fields=["status", "removal_effective_at", "revision", "updated_at"])
    append_billing_audit_event(
        billing_account=account,
        actor=user,
        action="product.removal_cancelled",
        reason=_customer_reason("product removal cancellation", row.product.code),
        old_state=old,
        new_state=subscription_product_state(row),
        product=row.product,
        subscription=subscription,
        request_id=str(receipt.pk),
        source=CUSTOMER_AUDIT_SOURCE,
    )
    return _finish_receipt(receipt, response={"status": "cancelled", "productCode": row.product.code, "subscriptionProductRevision": row.revision, "effectiveAt": _now_iso()})


@transaction.atomic
def customer_assign_business(*, user, product_code: str, business, expected_revision: int, idempotency_key: str) -> dict[str, Any]:
    payload = {"productCode": str(product_code or "").strip().lower(), "businessId": str(business.pk), "expectedRevision": int(expected_revision)}
    account, receipt, replay = _lock_mutation(user=user, operation="assign_business", payload=payload, idempotency_key=idempotency_key)
    if replay:
        return _replay_response(receipt)
    subscription = _open_subscription(account)
    if not account_subscription_is_operational(subscription):
        raise ValidationError({"subscription": "The current subscription is not operational for assignment changes."})
    row = (
        BillingSubscriptionProduct.objects.select_for_update()
        .select_related("product", "subscription__billing_account", "subscription__plan")
        .filter(subscription=subscription, product__code=payload["productCode"])
        .first()
    )
    if row is None or row.status != BillingSubscriptionProductStatus.ACTIVE:
        raise ValidationError({"product": "Only an active subscription product can be assigned to a business."})
    if int(expected_revision) != int(row.revision):
        raise ValidationError({"revision": f"Product revision conflict. Current revision is {row.revision}."})
    existing = BillingBusinessProductAssignment.objects.select_for_update().filter(subscription_product=row, business=business).first()
    if existing is not None and _assignment_effective(existing):
        return _finish_receipt(receipt, response={"status": "no_change", "productCode": row.product.code, "businessId": str(business.pk), "assignmentRevision": existing.revision, "effectiveAt": _now_iso()})
    old = assignment_state(existing) if existing is not None else {}
    assignment = assign_subscription_product_to_business(subscription_product=row, business=business, metadata={"created_via": "customer_api"})
    append_billing_audit_event(
        billing_account=account,
        actor=user,
        action="business.assigned" if not old else "business.assignment_reactivated",
        reason=_customer_reason("business assignment", f"{row.product.code} → {business.name}"),
        old_state=old,
        new_state=assignment_state(assignment),
        business=business,
        product=row.product,
        subscription=subscription,
        request_id=str(receipt.pk),
        source=CUSTOMER_AUDIT_SOURCE,
    )
    return _finish_receipt(receipt, response={"status": "applied", "productCode": row.product.code, "businessId": str(business.pk), "assignmentRevision": assignment.revision, "effectiveAt": _now_iso()})


@transaction.atomic
def customer_unassign_business(*, user, product_code: str, business, expected_revision: int, idempotency_key: str) -> dict[str, Any]:
    payload = {"productCode": str(product_code or "").strip().lower(), "businessId": str(business.pk), "expectedRevision": int(expected_revision)}
    account, receipt, replay = _lock_mutation(user=user, operation="unassign_business", payload=payload, idempotency_key=idempotency_key)
    if replay:
        return _replay_response(receipt)
    subscription = _open_subscription(account)
    if subscription is None:
        raise ValidationError({"subscription": "No generic subscription exists."})
    assignment = (
        BillingBusinessProductAssignment.objects.select_for_update()
        .select_related("subscription_product__product", "subscription_product__subscription", "business")
        .filter(
            subscription_product__subscription=subscription,
            subscription_product__product__code=payload["productCode"],
            business=business,
        )
        .first()
    )
    if assignment is None:
        raise ValidationError({"assignment": "This business is not assigned to the product."})
    if int(expected_revision) != int(assignment.revision):
        raise ValidationError({"revision": f"Assignment revision conflict. Current revision is {assignment.revision}."})
    if assignment.status == BillingBusinessAssignmentStatus.INACTIVE:
        return _finish_receipt(receipt, response={"status": "no_change", "businessId": str(business.pk), "assignmentRevision": assignment.revision, "effectiveAt": _now_iso()})
    old = assignment_state(assignment)
    assignment.status = BillingBusinessAssignmentStatus.INACTIVE
    assignment.removal_effective_at = None
    assignment.revision += 1
    assignment.full_clean()
    assignment.save(update_fields=["status", "removal_effective_at", "revision", "updated_at"])
    append_billing_audit_event(
        billing_account=account,
        actor=user,
        action="business.unassigned",
        reason=_customer_reason("business unassignment", f"{assignment.subscription_product.product.code} → {business.name}"),
        old_state=old,
        new_state=assignment_state(assignment),
        business=business,
        product=assignment.subscription_product.product,
        subscription=subscription,
        request_id=str(receipt.pk),
        source=CUSTOMER_AUDIT_SOURCE,
    )
    return _finish_receipt(receipt, response={"status": "applied", "productCode": assignment.subscription_product.product.code, "businessId": str(business.pk), "assignmentRevision": assignment.revision, "effectiveAt": _now_iso()})
