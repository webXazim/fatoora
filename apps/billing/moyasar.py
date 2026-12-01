from __future__ import annotations

import calendar
import hashlib
import hmac
import json
import re
import uuid
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal, ROUND_HALF_UP
from typing import Any

import requests
from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone
from django.utils.dateparse import parse_datetime

from .models import (
    BillingAccountSubscription,
    BillingInterval,
    BillingPayment,
    BillingPaymentMethodReference,
    BillingPaymentMethodStatus,
    BillingPaymentStatus,
    BillingProviderWebhookEvent,
    BillingRefund,
    BillingRefundStatus,
    BillingSubscriptionState,
)
from .payment_provider import process_provider_event, retain_normalized_provider_event
from .renewal_pricing import renewal_quote

PROVIDER = "moyasar"
PAID_STATUSES = {"paid", "captured"}
FAILED_STATUSES = {"failed", "voided"}
NON_TERMINAL_STATUSES = {"initiated", "authorized", "verified"}
OBSERVATION_STATUSES = NON_TERMINAL_STATUSES | {"refunded"}
WEBHOOK_PAID = {"payment_paid", "payment_captured"}
WEBHOOK_FAILED = {"payment_faild", "payment_failed", "payment_voided"}
WEBHOOK_REFUNDED = {"payment_refunded"}


@dataclass(frozen=True)
class MoyasarConfiguration:
    api_base_url: str
    publishable_key: str
    secret_key: str
    webhook_secret: str
    expect_live: bool
    timeout_seconds: int
    form_js_url: str
    form_css_url: str

    @property
    def configured(self) -> bool:
        return bool(self.api_base_url and self.publishable_key and self.secret_key and self.webhook_secret)


def configuration() -> MoyasarConfiguration:
    return MoyasarConfiguration(
        api_base_url=str(getattr(settings, "BILLING_MOYASAR_API_BASE_URL", "https://api.moyasar.com/v1") or "").strip().rstrip("/"),
        publishable_key=str(getattr(settings, "BILLING_MOYASAR_PUBLISHABLE_KEY", "") or "").strip(),
        secret_key=str(getattr(settings, "BILLING_MOYASAR_SECRET_KEY", "") or "").strip(),
        webhook_secret=str(getattr(settings, "BILLING_MOYASAR_WEBHOOK_SECRET", "") or "").strip(),
        expect_live=bool(getattr(settings, "BILLING_MOYASAR_EXPECT_LIVE", True)),
        timeout_seconds=max(int(getattr(settings, "BILLING_MOYASAR_TIMEOUT_SECONDS", 15)), 3),
        form_js_url=str(getattr(settings, "BILLING_MOYASAR_FORM_JS_URL", "https://cdn.moyasar.com/mpf/1.15.0/moyasar.js") or "").strip(),
        form_css_url=str(getattr(settings, "BILLING_MOYASAR_FORM_CSS_URL", "https://cdn.moyasar.com/mpf/1.15.0/moyasar.css") or "").strip(),
    )


def _require_configured() -> MoyasarConfiguration:
    cfg = configuration()
    if not cfg.configured:
        raise ValidationError({"moyasar": "Moyasar production adapter is not fully configured."})
    return cfg


def _api_request(method: str, path: str, *, data: dict[str, Any] | None = None) -> dict[str, Any]:
    cfg = _require_configured()
    try:
        response = requests.request(
            method.upper(),
            f"{cfg.api_base_url}/{path.lstrip('/')}",
            auth=(cfg.secret_key, ""),
            data=data,
            timeout=cfg.timeout_seconds,
            headers={"Accept": "application/json"},
        )
    except requests.RequestException as exc:
        raise ValidationError({"moyasar": f"Moyasar API request failed: {type(exc).__name__}."}) from exc
    try:
        payload = response.json()
    except ValueError as exc:
        raise ValidationError({"moyasar": "Moyasar returned a non-JSON response."}) from exc
    if response.status_code >= 400:
        message = payload.get("message") if isinstance(payload, dict) else None
        raise ValidationError({"moyasar": str(message or f"Moyasar API returned HTTP {response.status_code}.")[:500]})
    if not isinstance(payload, dict):
        raise ValidationError({"moyasar": "Moyasar API response must be a JSON object."})
    return payload


def fetch_payment(payment_id: str) -> dict[str, Any]:
    value = str(payment_id or "").strip()
    if not value:
        raise ValidationError({"payment": "Moyasar payment id is required."})
    return _api_request("GET", f"payments/{value}")


def fetch_token(token_id: str) -> dict[str, Any]:
    value = str(token_id or "").strip()
    if not value:
        raise ValidationError({"token": "Moyasar token id is required."})
    return _api_request("GET", f"tokens/{value}")


def _decimal_major(minor: Any, currency: str) -> Decimal:
    code = str(currency or "SAR").upper()
    exponent = 3 if code in {"KWD", "BHD", "OMR"} else 0 if code in {"JPY"} else 2
    try:
        value = Decimal(str(minor or "0")) / (Decimal(10) ** exponent)
    except Exception as exc:
        raise ValidationError({"amount": "Moyasar amount is invalid."}) from exc
    return value.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def to_minor_units(amount: Decimal | str, currency: str) -> int:
    code = str(currency or "SAR").upper()
    exponent = 3 if code in {"KWD", "BHD", "OMR"} else 0 if code in {"JPY"} else 2
    value = Decimal(str(amount)) * (Decimal(10) ** exponent)
    return int(value.quantize(Decimal("1"), rounding=ROUND_HALF_UP))


def _created_at(value: Any) -> str:
    raw = str(value or "").strip()
    if raw and parse_datetime(raw):
        return raw
    return timezone.now().isoformat()


def _metadata(obj: dict[str, Any]) -> dict[str, Any]:
    value = obj.get("metadata")
    return value if isinstance(value, dict) else {}


def _source(obj: dict[str, Any]) -> dict[str, Any]:
    value = obj.get("source")
    return value if isinstance(value, dict) else {}


def _last_four(source: dict[str, Any]) -> str:
    raw = str(source.get("number") or source.get("last_four") or source.get("last4") or "")
    digits = re.sub(r"\D", "", raw)
    return digits[-4:] if len(digits) >= 4 else ""


def _method_fields(payment_or_token: dict[str, Any]) -> dict[str, Any]:
    source = _source(payment_or_token)
    token_value = source.get("token") or (payment_or_token.get("id") if payment_or_token.get("object") == "token" else "")
    token = str(token_value or "").strip()
    expiry_month = source.get("month") or source.get("expiry_month") or payment_or_token.get("month")
    expiry_year = source.get("year") or source.get("expiry_year") or payment_or_token.get("year")
    brand = str(source.get("company") or source.get("brand") or payment_or_token.get("company") or "").strip()
    return {
        "providerMethodId": token,
        "methodType": "card",
        "status": "active",
        "brand": brand,
        "lastFour": _last_four(source) or _last_four(payment_or_token),
        "expiryMonth": expiry_month,
        "expiryYear": expiry_year,
        "displayLabel": brand,
        "isDefault": True,
    }


def _customer_ref(account_id: str) -> str:
    return f"moyasar-account:{account_id}"


def verify_webhook(raw_body: bytes) -> tuple[dict[str, Any], str, str]:
    cfg = _require_configured()
    try:
        decoded = json.loads(raw_body.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValidationError({"payload": "Moyasar webhook body must be valid UTF-8 JSON."}) from exc
    if not isinstance(decoded, dict):
        raise ValidationError({"payload": "Moyasar webhook body must be a JSON object."})
    supplied = str(decoded.get("secret_token") or "")
    if not supplied or not hmac.compare_digest(supplied, cfg.webhook_secret):
        raise ValidationError({"signature": "Moyasar webhook secret_token is invalid."})
    live = bool(decoded.get("live"))
    if live != cfg.expect_live:
        raise ValidationError({"environment": "Moyasar webhook live/test mode does not match this deployment."})
    payload_sha256 = hashlib.sha256(raw_body).hexdigest()
    signature_sha256 = hashlib.sha256(supplied.encode("utf-8")).hexdigest()
    safe = dict(decoded)
    safe.pop("secret_token", None)
    return safe, payload_sha256, signature_sha256


def normalize_webhook(decoded: dict[str, Any]) -> dict[str, Any] | None:
    kind = str(decoded.get("type") or "").strip().lower()
    payment = decoded.get("data") if isinstance(decoded.get("data"), dict) else {}
    if not payment:
        return None
    payment_id = str(payment.get("id") or "").strip()
    if not payment_id:
        return None
    metadata = _metadata(payment)
    account_id = str(metadata.get("billing_account_id") or metadata.get("billingAccountId") or "").strip()
    subscription_id = str(metadata.get("subscription_id") or metadata.get("subscriptionId") or "").strip()
    checkout_id = str(metadata.get("checkout_id") or metadata.get("checkoutId") or "").strip()
    billing_kind = str(metadata.get("billing_kind") or "").strip().lower()
    currency = str(payment.get("currency") or "SAR").upper()
    amount = _decimal_major(payment.get("amount"), currency)
    source = _source(payment)
    base_data: dict[str, Any] = {
        "billingAccountId": account_id,
        "subscriptionId": subscription_id,
        "providerPaymentId": payment_id,
        "paymentReference": str(payment.get("given_id") or payment_id)[:100],
        "amount": str(amount),
        "currency": currency,
        "failureCode": str(source.get("failure_reason") or payment.get("status") or "")[:120],
        "failureMessage": str(source.get("message") or payment.get("message") or "")[:500],
    }
    method = _method_fields(payment)
    if method.get("providerMethodId"):
        base_data.update(method)
        base_data["providerCustomerId"] = _customer_ref(account_id)
    event_type = None
    if kind in WEBHOOK_PAID:
        if billing_kind == "renewal" and subscription_id:
            event_type = "subscription.renewed"
            base_data["periodStart"] = str(metadata.get("period_start") or metadata.get("periodStart") or "")
            base_data["periodEnd"] = str(metadata.get("period_end") or metadata.get("periodEnd") or "")
        elif checkout_id:
            event_type = "checkout.succeeded"
            base_data["checkoutId"] = checkout_id
            base_data["providerCheckoutId"] = payment_id
        else:
            event_type = "payment.succeeded"
    elif kind in WEBHOOK_FAILED:
        if checkout_id:
            event_type = "checkout.failed"
            base_data["checkoutId"] = checkout_id
            base_data["providerCheckoutId"] = payment_id
        else:
            event_type = "payment.failed"
    elif kind in WEBHOOK_REFUNDED:
        event_type = "refund.succeeded"
        refunded_minor = payment.get("refunded") if payment.get("refunded") is not None else payment.get("refunded_amount")
        cumulative = _decimal_major(refunded_minor, currency)
        base_data.update({
            "providerRefundId": str(decoded.get("id") or f"refund:{payment_id}:{refunded_minor}"),
            "cumulativeRefunded": str(cumulative),
            "amount": str(cumulative),
            "refundReference": str(decoded.get("id") or f"RF-{payment_id}")[:100],
            "reason": "Moyasar provider refund",
        })
    else:
        return None
    return {
        "id": str(decoded.get("id") or f"{kind}:{payment_id}")[:200],
        "type": event_type,
        "occurredAt": _created_at(decoded.get("created_at") or payment.get("updated_at") or payment.get("created_at")),
        "data": base_data,
    }


def _payment_outcome(payment: dict[str, Any]) -> str:
    status = str(payment.get("status") or "").strip().lower()
    if status in PAID_STATUSES:
        return "succeeded"
    if status in FAILED_STATUSES:
        return "failed"
    if status in OBSERVATION_STATUSES:
        return "pending"
    raise ValidationError({"moyasar": f"Unsupported Moyasar payment status: {status or 'missing'}."})


def normalize_verified_payment(payment: dict[str, Any], *, event_id: str | None = None) -> dict[str, Any]:
    metadata = _metadata(payment)
    if not metadata:
        raise ValidationError({"moyasar": "Moyasar payment is missing Billing metadata."})
    outcome = _payment_outcome(payment)
    status = str(payment.get("status") or "").strip().lower()
    if outcome == "pending":
        return {
            "id": event_id or f"verified-payment:{payment.get('id')}:{status}",
            "type": f"moyasar.payment.{status}"[:100],
            "occurredAt": _created_at(payment.get("updated_at") or payment.get("created_at")),
            "data": {
                "billingAccountId": str(metadata.get("billing_account_id") or metadata.get("billingAccountId") or ""),
                "subscriptionId": str(metadata.get("subscription_id") or metadata.get("subscriptionId") or ""),
                "checkoutId": str(metadata.get("checkout_id") or metadata.get("checkoutId") or ""),
                "providerPaymentId": str(payment.get("id") or ""),
                "providerStatus": status,
            },
        }
    synthetic = {
        "id": event_id or f"verified-payment:{payment.get('id')}:{status}",
        "type": "payment_paid" if outcome == "succeeded" else "payment_faild",
        "created_at": payment.get("updated_at") or payment.get("created_at") or timezone.now().isoformat(),
        "data": payment,
        "live": configuration().expect_live,
    }
    normalized = normalize_webhook(synthetic)
    if normalized is None:
        raise ValidationError({"moyasar": "Moyasar terminal payment state cannot be normalized."})
    return normalized


def retain_verified_payment(payment: dict[str, Any], *, event_id: str | None = None, process: bool = True) -> BillingProviderWebhookEvent:
    normalized = normalize_verified_payment(payment, event_id=event_id)
    proof = hashlib.sha256(
        f"moyasar-api-verified:{payment.get('id')}:{payment.get('status')}:{payment.get('updated_at') or payment.get('created_at')}".encode("utf-8")
    ).hexdigest()
    event, _ = retain_normalized_provider_event(
        provider=PROVIDER,
        payload=normalized,
        signature_sha256=proof,
        metadata={"verification": "moyasar-secret-key-api-fetch"},
    )
    return process_provider_event(event.pk) if process else event


def validate_checkout_payment(payment: dict[str, Any], *, checkout) -> None:
    metadata = _metadata(payment)
    if str(metadata.get("checkout_id") or "") != str(checkout.pk):
        raise ValidationError({"checkout": "Moyasar payment metadata does not match this Billing checkout."})
    if str(metadata.get("billing_account_id") or "") != str(checkout.billing_account_id):
        raise ValidationError({"checkout": "Moyasar payment Billing-account metadata does not match."})
    currency = str(payment.get("currency") or "").upper()
    if currency != checkout.currency or _decimal_major(payment.get("amount"), currency) != checkout.total:
        raise ValidationError({"checkout": "Moyasar payment amount/currency does not match the authoritative quote."})


def validate_token(token: dict[str, Any], *, billing_account_id: str, require_active: bool) -> None:
    metadata = _metadata(token)
    if str(metadata.get("billing_account_id") or "") != str(billing_account_id):
        raise ValidationError({"token": "Moyasar token metadata does not match this Billing account."})
    status = str(token.get("status") or "").lower()
    if require_active and status != "active":
        raise ValidationError({"token": "Moyasar payment token is not active."})


def payment_method_event(*, token: dict[str, Any], billing_account_id: str, event_id: str | None = None) -> dict[str, Any]:
    fields = _method_fields({**token, "object": "token"})
    token_id = str(token.get("id") or fields.get("providerMethodId") or "").strip()
    fields["providerMethodId"] = token_id
    fields["providerCustomerId"] = _customer_ref(str(billing_account_id))
    fields["billingAccountId"] = str(billing_account_id)
    return {
        "id": event_id or f"token-active:{token_id}",
        "type": "payment_method.updated",
        "occurredAt": _created_at(token.get("updated_at") or token.get("created_at")),
        "data": fields,
    }


def _next_period_end(period_start: datetime, interval: str) -> datetime:
    if interval == BillingInterval.MONTHLY:
        year = period_start.year + (1 if period_start.month == 12 else 0)
        month = 1 if period_start.month == 12 else period_start.month + 1
        day = min(period_start.day, calendar.monthrange(year, month)[1])
        return period_start.replace(year=year, month=month, day=day)
    years = 5 if interval == BillingInterval.FIVE_YEAR else 1
    year = period_start.year + years
    day = min(period_start.day, calendar.monthrange(year, period_start.month)[1])
    return period_start.replace(year=year, day=day)


def _renewal_given_id(subscription: BillingAccountSubscription, period_start: datetime) -> str:
    return str(uuid.uuid5(uuid.NAMESPACE_URL, f"docgen:moyasar:renewal:{subscription.pk}:{period_start.isoformat()}"))


def charge_subscription_renewal(subscription: BillingAccountSubscription) -> dict[str, Any]:
    if subscription.current_period_end is None:
        raise ValidationError({"subscription": "Subscription renewal period end is missing."})
    method = (
        BillingPaymentMethodReference.objects.select_related("provider_customer")
        .filter(
            provider_customer__billing_account=subscription.billing_account,
            provider_customer__provider=PROVIDER,
            status=BillingPaymentMethodStatus.ACTIVE,
            is_default=True,
        )
        .order_by("-updated_at")
        .first()
    )
    if method is None:
        raise ValidationError({"payment_method": "Active default Moyasar payment token is required for automatic renewal."})
    quote, reason = renewal_quote(subscription.billing_account, subscription)
    if quote is None:
        raise ValidationError({"renewal_quote": f"Recurring quote unavailable: {reason}."})
    period_start = subscription.current_period_end
    period_end = _next_period_end(period_start, subscription.billing_interval)
    given_id = _renewal_given_id(subscription, period_start)
    payload = {
        "given_id": given_id,
        "amount": to_minor_units(quote["amountInclVat"], quote["currency"]),
        "currency": quote["currency"],
        "description": f"Subscription renewal {subscription.plan.name}"[:255],
        "source[type]": "token",
        "source[token]": method.provider_method_id,
        "metadata[billing_kind]": "renewal",
        "metadata[billing_account_id]": str(subscription.billing_account_id),
        "metadata[subscription_id]": str(subscription.pk),
        "metadata[period_start]": period_start.isoformat(),
        "metadata[period_end]": period_end.isoformat(),
    }
    payment = _api_request("POST", "payments", data=payload)
    normalized = normalize_verified_payment(payment, event_id=f"renewal-api:{given_id}:{payment.get('status')}")
    event, _ = retain_normalized_provider_event(
        provider=PROVIDER,
        payload=normalized,
        signature_sha256=hashlib.sha256(f"moyasar-renewal-api:{payment.get('id')}:{given_id}".encode()).hexdigest(),
        metadata={"verification": "moyasar-secret-key-api-create", "givenId": given_id},
    )
    processed = process_provider_event(event.pk)
    return {
        "subscription": str(subscription.pk),
        "providerPaymentId": str(payment.get("id") or ""),
        "providerStatus": str(payment.get("status") or "").strip().lower(),
        "outcome": _payment_outcome(payment),
        "status": processed.status,
    }


def charge_due_renewals(*, limit: int = 100) -> dict[str, int]:
    if str(getattr(settings, "BILLING_PROVIDER_DEFAULT", "") or "").strip().lower() != PROVIDER or not configuration().configured:
        return {"charged": 0, "pending": 0, "failed": 0, "skipped": 0}
    now = timezone.now()
    ids = list(
        BillingAccountSubscription.objects.filter(
            status__in=[BillingSubscriptionState.ACTIVE, BillingSubscriptionState.PAYMENT_PENDING, BillingSubscriptionState.PAST_DUE],
            current_period_end__isnull=False,
            current_period_end__lte=now,
            cancel_at_period_end=False,
        )
        .order_by("current_period_end")
        .values_list("pk", flat=True)[: max(min(int(limit), 500), 1)]
    )
    counts = {"charged": 0, "pending": 0, "failed": 0, "skipped": 0}
    for subscription_id in ids:
        subscription = BillingAccountSubscription.objects.select_related("billing_account", "plan").filter(pk=subscription_id).first()
        if subscription is None:
            counts["skipped"] += 1
            continue
        # A deterministic given_id makes retrying the same renewal request provider-idempotent.
        try:
            result = charge_subscription_renewal(subscription)
            if result.get("outcome") == "succeeded":
                counts["charged"] += 1
            elif result.get("outcome") == "pending":
                counts["pending"] += 1
            else:
                counts["failed"] += 1
        except ValidationError:
            counts["failed"] += 1
    return counts


def _successful_refunded_total(payment: BillingPayment) -> Decimal:
    from django.db.models import Sum
    return BillingRefund.objects.filter(payment=payment, status=BillingRefundStatus.SUCCEEDED).aggregate(total=Sum("total"))["total"] or Decimal("0.00")


def request_refund(*, payment: BillingPayment, amount: Decimal | str | None, reason: str, request_id: str) -> BillingRefund:
    locked = BillingPayment.objects.select_related("billing_account", "invoice").get(pk=payment.pk)
    if locked.provider != PROVIDER or locked.status not in {BillingPaymentStatus.SUCCEEDED, BillingPaymentStatus.PARTIALLY_REFUNDED}:
        raise ValidationError({"payment": "Only a successful Moyasar payment can be refunded."})
    current = fetch_payment(locked.provider_payment_id)
    currency = str(current.get("currency") or locked.currency).upper()
    provider_cumulative = _decimal_major(current.get("refunded") or current.get("refunded_amount"), currency)
    local_cumulative = _successful_refunded_total(locked)
    if provider_cumulative > local_cumulative:
        # Reconcile provider truth first; maintenance/webhook will create the missing delta.
        raise ValidationError({"refund": "Provider refund evidence is ahead of local records; reconcile before issuing another refund."})
    remaining = locked.amount - local_cumulative
    requested = remaining if amount in (None, "") else Decimal(str(amount)).quantize(Decimal("0.01"))
    if requested <= 0 or requested > remaining:
        raise ValidationError({"amount": "Refund amount must be positive and cannot exceed the remaining payment."})
    provider_refund_id = f"operator:{request_id}"[:200]
    from .billing_records import record_refund
    subtotal = requested
    vat_rate = Decimal("0")
    pending = record_refund(
        billing_account=locked.billing_account,
        payment=locked,
        reference=f"RF-{request_id}"[:100],
        reason=str(reason or "Operator refund")[:500],
        subtotal=subtotal,
        vat_rate=vat_rate,
        status=BillingRefundStatus.PENDING,
        provider=PROVIDER,
        provider_refund_id=provider_refund_id,
    )
    payload = None if requested == remaining else {"amount": to_minor_units(requested, currency)}
    try:
        _api_request("POST", f"payments/{locked.provider_payment_id}/refund", data=payload)
    except ValidationError:
        pending.metadata = {**(pending.metadata or {}), "reconcileRequired": True, "requestedTotal": str(requested)}
        pending.save(update_fields=["metadata", "updated_at"])
        raise
    pending.metadata = {**(pending.metadata or {}), "reconcileRequired": True, "requestedTotal": str(requested)}
    pending.save(update_fields=["metadata", "updated_at"])
    return pending


def reconcile_pending_refunds(*, limit: int = 100) -> dict[str, int]:
    rows = list(
        BillingRefund.objects.select_related("payment", "billing_account")
        .filter(provider=PROVIDER, status=BillingRefundStatus.PENDING)
        .order_by("created_at")[: max(min(int(limit), 500), 1)]
    )
    counts = {"reconciled": 0, "pending": 0, "failed": 0}
    for row in rows:
        try:
            payment = fetch_payment(row.payment.provider_payment_id)
            currency = str(payment.get("currency") or row.currency).upper()
            cumulative = _decimal_major(payment.get("refunded") or payment.get("refunded_amount"), currency)
            local = _successful_refunded_total(row.payment)
            requested = Decimal(str((row.metadata or {}).get("requestedTotal") or row.total))
            if cumulative >= local + requested:
                normalized = {
                    "id": f"refund-reconcile:{row.pk}:{payment.get('updated_at') or cumulative}",
                    "type": "refund.succeeded",
                    "occurredAt": _created_at(payment.get("updated_at") or timezone.now().isoformat()),
                    "data": {
                        "providerRefundId": row.provider_refund_id,
                        "providerPaymentId": row.payment.provider_payment_id,
                        "cumulativeRefunded": str(cumulative),
                        "amount": str(requested),
                        "refundReference": row.reference,
                        "reason": row.reason,
                    },
                }
                event, _ = retain_normalized_provider_event(provider=PROVIDER, payload=normalized, metadata={"verification": "moyasar-refund-reconciliation"})
                process_provider_event(event.pk)
                counts["reconciled"] += 1
            else:
                counts["pending"] += 1
        except ValidationError:
            counts["failed"] += 1
    return counts
