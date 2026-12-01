from __future__ import annotations

import hashlib
import json
from decimal import Decimal, ROUND_HALF_UP
from typing import Any

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone

from .admin_control import append_billing_audit_event
from .payment_provider import payment_provider_status
from .renewal_pricing import DEFAULT_VAT_RATE, renewal_quote
from .models import (
    BillingAccount,
    BillingAccountStatus,
    BillingAccountSubscription,
    BillingAuditSource,
    BillingCustomerMutation,
    BillingCustomerMutationStatus,
    BillingOperatingPlan,
    BillingPaymentMethodReference,
    BillingPaymentMethodStatus,
    BillingProfile,
    BillingProviderCustomerStatus,
)

PROFILE_OPERATION = "update_billing_profile"
PAYMENT_METHOD_UPDATE_BLOCK_REASON = "payment_provider_handoff_not_cut_over"


def _money(value: Decimal) -> str:
    return str(value.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


def _iso(value) -> str | None:
    return value.isoformat() if value else None


def _fingerprint(operation: str, payload: dict[str, Any]) -> str:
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
        raise ValidationError({"idempotency_key": "Idempotency-Key header is required for Billing profile mutations."})
    if len(key) > 160:
        raise ValidationError({"idempotency_key": "Idempotency key is too long."})
    return key


def _account_for_owner(user, *, lock: bool = False) -> BillingAccount:
    queryset = BillingAccount.objects.select_related("owner")
    if lock:
        queryset = queryset.select_for_update()
    account = queryset.filter(owner=user).first()
    if account is None:
        raise ValidationError({"billing_account": "Generic Billing account is not backfilled yet."})
    if account.owner_id != getattr(user, "pk", None):
        raise ValidationError({"billing_account": "Billing account administration is restricted to the account owner."})
    return account


def _open_subscription(account: BillingAccount) -> BillingAccountSubscription | None:
    return (
        BillingAccountSubscription.objects.select_related("plan")
        .filter(billing_account=account, status__in=BillingAccountSubscription.OPEN_STATES)
        .order_by("-updated_at", "-created_at")
        .first()
    )


def _profile_payload(profile: BillingProfile | None) -> dict[str, Any]:
    if profile is None:
        return {
            "configured": False,
            "revision": 0,
            "legalName": "",
            "vatNumber": "",
            "billingEmail": "",
            "address": "",
            "city": "",
            "country": "",
            "postalCode": "",
        }
    return {
        "configured": True,
        "revision": int(profile.revision),
        "legalName": profile.legal_name,
        "vatNumber": profile.vat_number,
        "billingEmail": profile.billing_email,
        "address": profile.address,
        "city": profile.city,
        "country": profile.country,
        "postalCode": profile.postal_code,
    }


def _profile_state(profile: BillingProfile | None) -> dict[str, Any]:
    payload = _profile_payload(profile)
    payload.pop("configured", None)
    return payload


def _payment_method_payload(account: BillingAccount) -> dict[str, Any] | None:
    row = (
        BillingPaymentMethodReference.objects.select_related("provider_customer")
        .filter(
            provider_customer__billing_account=account,
            provider_customer__status=BillingProviderCustomerStatus.ACTIVE,
            status=BillingPaymentMethodStatus.ACTIVE,
            is_default=True,
        )
        .order_by("-updated_at", "-created_at")
        .first()
    )
    if row is None:
        return None
    label = row.display_label or row.brand or row.get_method_type_display()
    return {
        "id": str(row.pk),
        "provider": row.provider_customer.provider,
        "type": row.method_type,
        "brand": row.brand,
        "lastFour": row.last_four,
        "expiryMonth": row.expiry_month,
        "expiryYear": row.expiry_year,
        "displayLabel": label,
        "status": row.status,
        "isDefault": bool(row.is_default),
        "providerManaged": True,
    }


def payment_billing_snapshot(*, user, selected_business=None) -> dict[str, Any]:
    account = _account_for_owner(user)
    profile = BillingProfile.objects.filter(billing_account=account).first()
    subscription = _open_subscription(account)
    quote, quote_reason = renewal_quote(account, subscription)
    provider_customer_configured = account.provider_customers.filter(status=BillingProviderCustomerStatus.ACTIVE).exists()
    provider_status = payment_provider_status()
    return {
        "profile": _profile_payload(profile),
        "profileWritesEnabled": account.status == BillingAccountStatus.ACTIVE,
        "profileWriteBlockReason": None if account.status == BillingAccountStatus.ACTIVE else "billing_account_not_active",
        "paymentMethod": _payment_method_payload(account),
        "paymentMethodUpdatesEnabled": bool(provider_status["paymentMethodUpdatesEnabled"]),
        "paymentMethodUpdateBlockReason": None if provider_status["paymentMethodUpdatesEnabled"] else PAYMENT_METHOD_UPDATE_BLOCK_REASON,
        "providerCustomerConfigured": provider_customer_configured,
        "provider": provider_status,
        "subscription": None if subscription is None else {
            "id": str(subscription.pk),
            "status": subscription.status,
            "planName": subscription.plan.name,
            "planCode": subscription.plan.code,
            "billingInterval": subscription.billing_interval,
            "currentPeriodEnd": _iso(subscription.current_period_end),
            "cancelAtPeriodEnd": bool(subscription.cancel_at_period_end),
            "automaticRenewal": bool(subscription.is_open and not subscription.cancel_at_period_end),
            "currency": account.default_currency,
        },
        "renewalEstimate": quote,
        "renewalEstimateAvailable": quote is not None,
        "renewalEstimateBlockReason": quote_reason,
        "invoiceDeliveryEmail": profile.billing_email if profile else "",
        "vatRate": str(DEFAULT_VAT_RATE),
        "selectedBusinessId": str(selected_business.pk) if selected_business else None,
        "serverTime": timezone.now().isoformat(),
    }


def _normalized_profile_input(data: dict[str, Any]) -> dict[str, str]:
    return {
        "legal_name": str(data.get("legal_name") or data.get("legalName") or "").strip(),
        "vat_number": str(data.get("vat_number") or data.get("vatNumber") or "").strip(),
        "billing_email": str(data.get("billing_email") or data.get("billingEmail") or "").strip().lower(),
        "address": str(data.get("address") or "").strip(),
        "city": str(data.get("city") or "").strip(),
        "country": str(data.get("country") or "").strip(),
        "postal_code": str(data.get("postal_code") or data.get("postalCode") or "").strip(),
    }


def _apply_profile_update(*, account: BillingAccount, actor, expected_revision: int, values: dict[str, str], reason: str, request_id: str, source: str) -> BillingProfile:
    profile = BillingProfile.objects.select_for_update().filter(billing_account=account).first()
    current_revision = int(profile.revision) if profile else 0
    if int(expected_revision) != current_revision:
        raise ValidationError({"revision": f"Billing profile changed. Expected revision {current_revision}."})
    old_state = _profile_state(profile) if profile else {}
    if profile is None:
        profile = BillingProfile(billing_account=account, revision=1, **values)
        action = "billing_profile.created"
    else:
        for field, value in values.items():
            setattr(profile, field, value)
        profile.revision += 1
        action = "billing_profile.updated"
    profile.full_clean()
    profile.save()
    append_billing_audit_event(
        billing_account=account,
        actor=actor,
        action=action,
        reason=reason,
        old_state=old_state,
        new_state=_profile_state(profile),
        request_id=request_id,
        source=source,
        metadata={"profile_revision": int(profile.revision)},
    )
    return profile


@transaction.atomic
def update_billing_profile_api(*, user, data: dict[str, Any], expected_revision: int, idempotency_key: str, request_id: str = "") -> dict[str, Any]:
    key = _required_idempotency_key(idempotency_key)
    account = _account_for_owner(user, lock=True)
    if account.status != BillingAccountStatus.ACTIVE:
        raise ValidationError({"billing_account": "Billing profile cannot be changed while the Billing account is inactive."})
    values = _normalized_profile_input(data)
    fingerprint_payload = {**values, "revision": int(expected_revision)}
    request_fingerprint = _fingerprint(PROFILE_OPERATION, fingerprint_payload)
    receipt = BillingCustomerMutation.objects.select_for_update().filter(billing_account=account, idempotency_key=key).first()
    if receipt is not None:
        if receipt.operation != PROFILE_OPERATION or receipt.request_fingerprint != request_fingerprint:
            raise ValidationError({"idempotency_key": "This idempotency key was already used for a different Billing request."})
        response = dict(receipt.response or {})
        response["idempotentReplay"] = True
        return response

    profile = _apply_profile_update(
        account=account,
        actor=user,
        expected_revision=int(expected_revision),
        values=values,
        reason="Customer updated legal billing identity.",
        request_id=request_id,
        source=BillingAuditSource.API,
    )
    response = {
        "status": "applied",
        "profile": _profile_payload(profile),
        "profileRevision": int(profile.revision),
        "idempotentReplay": False,
    }
    BillingCustomerMutation.objects.create(
        billing_account=account,
        actor=user,
        idempotency_key=key,
        operation=PROFILE_OPERATION,
        request_fingerprint=request_fingerprint,
        status=BillingCustomerMutationStatus.APPLIED,
        response=response,
    )
    return response


@transaction.atomic
def update_billing_profile_admin(*, billing_account: BillingAccount, actor, data: dict[str, Any], expected_revision: int, reason: str, request_id: str = "") -> BillingProfile:
    account = BillingAccount.objects.select_for_update().get(pk=billing_account.pk)
    values = _normalized_profile_input(data)
    return _apply_profile_update(
        account=account,
        actor=actor,
        expected_revision=int(expected_revision),
        values=values,
        reason=str(reason or "").strip(),
        request_id=request_id,
        source=BillingAuditSource.DJANGO_ADMIN,
    )
