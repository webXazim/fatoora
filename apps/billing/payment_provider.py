from __future__ import annotations

import hashlib
import hmac
import json
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone as dt_timezone
from decimal import Decimal, ROUND_HALF_UP
from typing import Any
from urllib.parse import urlencode, urlparse, urlunparse, parse_qsl

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.db.models import Q, Sum
from django.utils import timezone
from django.utils.dateparse import parse_datetime

from .admin_control import append_billing_audit_event, subscription_state
from .billing_records import issue_credit, issue_invoice, record_payment, record_refund
from .domain import activate_subscription_product, subscription_capacity_snapshot
from .models import (
    BillingAccount,
    BillingAccountStatus,
    BillingAccountSubscription,
    BillingAuditSource,
    BillingBusinessAssignmentStatus,
    BillingBusinessProductAssignment,
    BillingCredit,
    BillingCheckoutStatus,
    BillingCustomerMutation,
    BillingCustomerMutationStatus,
    BillingInvoice,
    BillingInvoiceStatus,
    BillingOperatingPlan,
    BillingPayment,
    BillingPaymentCheckout,
    BillingPaymentMethodReference,
    BillingPaymentMethodStatus,
    BillingPaymentMethodType,
    BillingPaymentStatus,
    BillingProduct,
    BillingProviderCustomer,
    BillingProviderCustomerStatus,
    BillingProviderWebhookEvent,
    BillingProviderWebhookStatus,
    BillingRefund,
    BillingRefundStatus,
    BillingSubscriptionProduct,
    BillingSubscriptionProductStatus,
    BillingSubscriptionState,
    BillingStorageAddon,
    BillingStorageAddonOffer,
    BillingStorageAddonStatus,
)
from .storage_usage import assert_reduction_fits_current_usage, prospective_storage_entitlement_bytes

PROVIDER_AUDIT_SOURCE = BillingAuditSource.PROVIDER
SUPPORTED_PROVIDER_EVENTS = {
    "checkout.succeeded",
    "checkout.failed",
    "payment.succeeded",
    "payment.failed",
    "refund.succeeded",
    "refund.failed",
    "subscription.renewed",
    "subscription.cancelled",
    "payment_method.updated",
}
_SENSITIVE_PROVIDER_KEYS = {
    "card_number", "cardnumber", "pan", "cvv", "cvc", "security_code", "securitycode",
    "pin", "track1", "track2", "track_data", "trackdata", "raw_card", "rawcard",
    "full_card", "fullcard", "magstripe", "cryptogram",
}


@dataclass(frozen=True)
class ProviderConfiguration:
    provider: str
    webhook_secret: str
    checkout_url: str
    payment_method_url: str

    @property
    def webhook_enabled(self) -> bool:
        return bool(self.provider and self.webhook_secret)

    @property
    def checkout_enabled(self) -> bool:
        return self.provider == "invoice" or bool(self.webhook_enabled and self.checkout_url)

    @property
    def payment_method_enabled(self) -> bool:
        return bool(self.webhook_enabled and self.payment_method_url)


def _slug(value: Any) -> str:
    return str(value or "").strip().lower().replace("_", "-")[:40]


def provider_configuration(provider: str | None = None) -> ProviderConfiguration:
    name = _slug(provider or getattr(settings, "BILLING_PROVIDER_DEFAULT", ""))
    if name == "moyasar":
        publishable = str(getattr(settings, "BILLING_MOYASAR_PUBLISHABLE_KEY", "") or "").strip()
        secret_key = str(getattr(settings, "BILLING_MOYASAR_SECRET_KEY", "") or "").strip()
        webhook_secret = str(getattr(settings, "BILLING_MOYASAR_WEBHOOK_SECRET", "") or "").strip()
        base = str(getattr(settings, "DOCGEN_PUBLIC_BASE_URL", "") or "").strip().rstrip("/")
        ready = bool(publishable and secret_key and webhook_secret and base)
        return ProviderConfiguration(
            provider=name,
            webhook_secret=webhook_secret,
            checkout_url=f"{base}/api/v1/billing/payment-billing/moyasar/checkout/" if ready else "",
            payment_method_url=f"{base}/api/v1/billing/payment-billing/moyasar/payment-method/" if ready else "",
        )
    secrets = getattr(settings, "BILLING_PROVIDER_WEBHOOK_SECRETS", {}) or {}
    checkout_urls = getattr(settings, "BILLING_PROVIDER_CHECKOUT_URLS", {}) or {}
    payment_urls = getattr(settings, "BILLING_PROVIDER_PAYMENT_METHOD_URLS", {}) or {}
    return ProviderConfiguration(
        provider=name,
        webhook_secret=str(secrets.get(name) or "").strip(),
        checkout_url=str(checkout_urls.get(name) or "").strip(),
        payment_method_url=str(payment_urls.get(name) or "").strip(),
    )


def payment_provider_status() -> dict[str, Any]:
    cfg = provider_configuration()
    return {
        "provider": cfg.provider or None,
        "webhookEnabled": cfg.webhook_enabled,
        "checkoutEnabled": cfg.checkout_enabled,
        "paymentMethodUpdatesEnabled": cfg.payment_method_enabled,
        "paymentMethods": list(getattr(settings, "BILLING_INVOICE_PAYMENT_METHODS", ())) if cfg.provider == "invoice" else [],
    }


def _money(value: Any) -> Decimal:
    return Decimal(str(value or "0")).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def _parse_event_datetime(value: Any) -> datetime:
    if isinstance(value, datetime):
        parsed = value
    elif isinstance(value, (int, float)):
        parsed = datetime.fromtimestamp(float(value), tz=dt_timezone.utc)
    else:
        raw = str(value or "").strip()
        parsed = parse_datetime(raw) if raw else None
        if parsed is None:
            raise ValidationError({"occurredAt": "Provider event occurredAt must be an ISO-8601 timestamp."})
    if timezone.is_naive(parsed):
        parsed = timezone.make_aware(parsed, dt_timezone.utc)
    return parsed


def _sanitize_provider_payload(value: Any, *, depth: int = 0):
    if depth > 12:
        return "[TRUNCATED]"
    if isinstance(value, dict):
        result: dict[str, Any] = {}
        for raw_key, item in list(value.items())[:200]:
            key = str(raw_key)[:160]
            normalized = "".join(ch for ch in key.lower() if ch.isalnum() or ch == "_")
            if normalized in _SENSITIVE_PROVIDER_KEYS:
                result[key] = "[REDACTED]"
            else:
                result[key] = _sanitize_provider_payload(item, depth=depth + 1)
        return result
    if isinstance(value, list):
        return [_sanitize_provider_payload(item, depth=depth + 1) for item in value[:200]]
    if value is None or isinstance(value, (bool, int, float)):
        return value
    return str(value)[:4000]


def _append_query(url: str, params: dict[str, Any]) -> str:
    parsed = urlparse(url)
    query = dict(parse_qsl(parsed.query, keep_blank_values=True))
    query.update({key: str(value) for key, value in params.items() if value not in (None, "")})
    return urlunparse(parsed._replace(query=urlencode(query)))


def _handoff_signature(*, cfg: ProviderConfiguration, purpose: str, identity: str, expires_at: datetime) -> tuple[int, str]:
    if not cfg.webhook_enabled:
        raise ValidationError({"payment_provider": "Payment provider signing secret is not configured."})
    expires = int(expires_at.timestamp())
    message = f"{purpose}.{identity}.{expires}".encode("utf-8")
    signature = hmac.new(cfg.webhook_secret.encode("utf-8"), message, hashlib.sha256).hexdigest()
    return expires, signature


def verify_handoff_signature(*, provider: str, purpose: str, identity: str, expires: Any, signature: str) -> None:
    cfg = provider_configuration(provider)
    if not cfg.webhook_enabled:
        raise ValidationError({"payment_provider": "Payment provider signing secret is not configured."})
    try:
        expires_at = datetime.fromtimestamp(int(expires), tz=dt_timezone.utc)
    except (TypeError, ValueError, OSError) as exc:
        raise ValidationError({"handoff": "Payment handoff expiry is invalid."}) from exc
    if timezone.now() >= expires_at:
        raise ValidationError({"handoff": "Payment handoff has expired."})
    expected_expires, expected = _handoff_signature(cfg=cfg, purpose=purpose, identity=str(identity), expires_at=expires_at)
    if expected_expires != int(expires) or not hmac.compare_digest(expected, str(signature or "")):
        raise ValidationError({"handoff": "Payment handoff signature is invalid."})


def _owner_account(user, *, lock=False) -> BillingAccount:
    qs = BillingAccount.objects.select_related("owner")
    if lock:
        qs = qs.select_for_update()
    account = qs.filter(owner=user).first()
    if account is None:
        raise ValidationError({"billing_account": "Generic Billing account is not backfilled yet."})
    if account.owner_id != getattr(user, "pk", None):
        raise ValidationError({"billing_account": "Billing administration is restricted to the account owner."})
    return account


def _quote_from_mutation(receipt: BillingCustomerMutation) -> tuple[Decimal, Decimal, Decimal, str]:
    response = receipt.response if isinstance(receipt.response, dict) else {}
    if response.get("status") != "payment_required":
        raise ValidationError({"mutation": "This Billing change does not require provider payment."})
    quote = response.get("quote") if isinstance(response.get("quote"), dict) else {}
    amount_ex_vat = _money(quote.get("amountExVat") if quote else response.get("recurringDeltaExVat"))
    vat_amount = _money(quote.get("vatAmount") if quote else response.get("vatOnDelta"))
    total = _money(quote.get("amountInclVat") if quote else response.get("recurringDeltaInclVat"))
    currency = str((quote.get("currency") if quote else response.get("currency")) or "SAR").strip().upper()
    if total <= 0 or total != amount_ex_vat + vat_amount:
        raise ValidationError({"quote": "The retained Billing quote is incomplete or inconsistent."})
    return amount_ex_vat, vat_amount, total, currency


@transaction.atomic
def prepare_paid_change_checkout(*, user, mutation_id, provider: str | None = None) -> dict[str, Any]:
    account = _owner_account(user, lock=True)
    if account.status != BillingAccountStatus.ACTIVE:
        raise ValidationError({"billing_account": "Billing account is not active."})
    receipt = BillingCustomerMutation.objects.select_for_update().filter(pk=mutation_id, billing_account=account).first()
    if receipt is None:
        raise ValidationError({"mutation": "Billing mutation was not found for this account."})
    subscription = (
        BillingAccountSubscription.objects.select_for_update().select_related("plan")
        .filter(billing_account=account, status__in=BillingAccountSubscription.OPEN_STATES)
        .order_by("-updated_at", "-created_at").first()
    )
    if subscription is None:
        raise ValidationError({"subscription": "No open generic subscription is available for payment."})
    amount_ex_vat, vat_amount, total, currency = _quote_from_mutation(receipt)
    response = receipt.response if isinstance(receipt.response, dict) else {}
    expected_revision = int(response.get("subscriptionRevision") or subscription.revision)
    cfg = provider_configuration(provider)
    expires_at = timezone.now() + timedelta(minutes=max(int(getattr(settings, "BILLING_PAYMENT_CHECKOUT_TTL_MINUTES", 30)), 5))
    checkout = BillingPaymentCheckout.objects.select_for_update().filter(customer_mutation=receipt).first()
    if checkout is None:
        checkout = BillingPaymentCheckout(
            billing_account=account,
            subscription=subscription,
            customer_mutation=receipt,
            operation=receipt.operation,
            expected_subscription_revision=expected_revision,
            amount_ex_vat=amount_ex_vat,
            vat_rate=(vat_amount / amount_ex_vat * Decimal("100")) if amount_ex_vat else Decimal("0"),
            vat_amount=vat_amount,
            total=total,
            currency=currency,
            provider=cfg.provider,
            status=BillingCheckoutStatus.AWAITING_PAYMENT if cfg.checkout_enabled else BillingCheckoutStatus.CREATED,
            expires_at=expires_at,
            metadata={"created_from_mutation": str(receipt.pk)},
        )
        checkout.save()
        append_billing_audit_event(
            billing_account=account,
            actor=user,
            action="checkout.created",
            reason=f"Customer payment handoff created for {receipt.operation}",
            subscription=subscription,
            request_id=str(receipt.pk),
            source=BillingAuditSource.API,
            new_state={"checkout": str(checkout.pk), "operation": checkout.operation, "total": str(checkout.total), "currency": checkout.currency},
        )
    elif checkout.status in {BillingCheckoutStatus.EXPIRED, BillingCheckoutStatus.CANCELLED, BillingCheckoutStatus.FAILED}:
        raise ValidationError({"checkout": "This checkout is closed. Submit the Billing change again to receive a fresh quote."})
    if timezone.now() >= checkout.expires_at and checkout.status not in {BillingCheckoutStatus.PAYMENT_CONFIRMED, BillingCheckoutStatus.APPLIED}:
        checkout.status = BillingCheckoutStatus.EXPIRED
        checkout.revision += 1
        checkout.save(update_fields=["status", "revision", "updated_at"])
        raise ValidationError({"checkout": "The retained checkout quote expired. Submit the Billing change again."})

    invoice = None
    if cfg.provider == "invoice":
        invoice_id = str((checkout.metadata or {}).get("invoice_id") or "").strip()
        if invoice_id:
            invoice = BillingInvoice.objects.filter(pk=invoice_id, billing_account=account).first()
        if invoice is None:
            description = {
                "change_plan": f"Plan change to {response.get('targetPlan') or 'selected plan'}",
                "add_product": f"Product activation: {response.get('productCode') or 'selected product'}",
                "add_storage": f"Storage add-on: {response.get('offerCode') or 'selected offer'}",
            }.get(checkout.operation, checkout.operation.replace("_", " ").title())
            invoice = issue_invoice(
                billing_account=account,
                invoice_number=f"BILL-{timezone.now():%Y%m%d}-{str(checkout.pk).split('-')[0].upper()}",
                period_start=subscription.current_period_start or timezone.now(),
                period_end=subscription.current_period_end or timezone.now(),
                plan_name=subscription.plan.name,
                products_summary=description,
                lines=[{"description": description, "quantity": "1", "unit_amount_ex_vat": amount_ex_vat, "vat_rate": checkout.vat_rate}],
                subscription=subscription,
                due_at=timezone.now() + timedelta(days=max(int(getattr(settings, "BILLING_INVOICE_DUE_DAYS", 7)), 1)),
                provider_reference=str(checkout.pk),
                actor=user,
                source=BillingAuditSource.API,
                reason=f"Invoice issued for customer order {receipt.pk}",
            )
            checkout.metadata = {**(checkout.metadata or {}), "invoice_id": str(invoice.pk), "invoice_number": invoice.invoice_number}
            checkout.status = BillingCheckoutStatus.AWAITING_PAYMENT
            checkout.expires_at = invoice.due_at
            checkout.revision += 1
            checkout.save(update_fields=["metadata", "status", "expires_at", "revision", "updated_at"])

    handoff_url = None
    if cfg.checkout_enabled and cfg.provider != "invoice":
        handoff_expires, handoff_signature = _handoff_signature(
            cfg=cfg, purpose="checkout", identity=str(checkout.pk), expires_at=checkout.expires_at
        )
        handoff_url = _append_query(cfg.checkout_url, {
            "checkout_id": checkout.pk,
            "amount": checkout.total,
            "currency": checkout.currency,
            "handoff_expires": handoff_expires,
            "handoff_signature": handoff_signature,
            "return_url": f"{str(getattr(settings, 'DOCGEN_FRONTEND_BASE_URL', '')).rstrip('/')}/billing",
        })
        if checkout.provider != cfg.provider or checkout.status == BillingCheckoutStatus.CREATED:
            checkout.provider = cfg.provider
            checkout.status = BillingCheckoutStatus.AWAITING_PAYMENT
            checkout.revision += 1
            checkout.save(update_fields=["provider", "status", "revision", "updated_at"])
    return {
        "id": str(checkout.pk),
        "status": checkout.status,
        "provider": checkout.provider or None,
        "amountExVat": str(checkout.amount_ex_vat),
        "vatAmount": str(checkout.vat_amount),
        "total": str(checkout.total),
        "currency": checkout.currency,
        "expiresAt": checkout.expires_at.isoformat(),
        "handoffReady": bool(handoff_url),
        "checkoutUrl": handoff_url,
        "invoiceId": str(invoice.pk) if invoice else None,
        "invoiceNumber": invoice.invoice_number if invoice else None,
        "paymentMethods": list(getattr(settings, "BILLING_INVOICE_PAYMENT_METHODS", ())) if cfg.provider == "invoice" else [],
        "bankTransferInstructions": str(getattr(settings, "BILLING_BANK_TRANSFER_INSTRUCTIONS", "") or "") if cfg.provider == "invoice" else "",
        "paypalCheckoutEnabled": cfg.provider == "invoice" and "paypal" in set(getattr(settings, "BILLING_INVOICE_PAYMENT_METHODS", ())),
        "subscriptionRevision": checkout.expected_subscription_revision,
    }


@dataclass(frozen=True)
class _ManualPaymentConfirmation:
    provider_event_id: str
    event_type: str
    occurred_at: datetime


@transaction.atomic
def confirm_invoice_checkout_payment(
    *, checkout_id, payment_method: str, payment_reference: str, actor, reason: str
) -> dict[str, Any]:
    """Settle an invoice checkout from operator-verified bank-transfer evidence."""
    if not getattr(actor, "is_authenticated", False) or not getattr(actor, "is_superuser", False):
        raise ValidationError({"permission": "Only a platform superuser may confirm an offline invoice payment."})
    method = _slug(payment_method)
    allowed = set(getattr(settings, "BILLING_INVOICE_PAYMENT_METHODS", ()))
    if method != "bank-transfer" or method not in allowed:
        raise ValidationError({"paymentMethod": "Only an enabled bank transfer may be confirmed manually; PayPal is verified through its API."})
    reference = str(payment_reference or "").strip()[:100]
    audit_reason = str(reason or "").strip()[:500]
    if not reference:
        raise ValidationError({"paymentReference": "Bank payment reference is required."})
    if not audit_reason:
        raise ValidationError({"reason": "An operator verification reason is required."})

    checkout = (
        BillingPaymentCheckout.objects.select_for_update()
        .select_related("billing_account", "subscription", "customer_mutation")
        .filter(pk=checkout_id).first()
    )
    if checkout is None:
        raise ValidationError({"checkout": "Billing checkout was not found."})
    if checkout.provider != "invoice":
        raise ValidationError({"checkout": "Only invoice-mode checkouts accept manual confirmation."})
    if checkout.status == BillingCheckoutStatus.APPLIED:
        return {"checkoutId": str(checkout.pk), "status": checkout.status, "applied": True}
    if checkout.status not in {BillingCheckoutStatus.CREATED, BillingCheckoutStatus.AWAITING_PAYMENT}:
        raise ValidationError({"checkout": f"Checkout cannot be confirmed from status {checkout.status}."})
    invoice_id = str((checkout.metadata or {}).get("invoice_id") or "").strip()
    if not invoice_id:
        raise ValidationError({"invoice": "Checkout has no retained invoice."})
    invoice = BillingInvoice.objects.select_for_update().filter(pk=invoice_id, billing_account=checkout.billing_account).first()
    if invoice is None:
        raise ValidationError({"invoice": "Checkout has no retained invoice."})
    provider_payment_id = f"{method}:{reference}"[:200]
    if BillingPayment.objects.filter(provider="invoice", provider_payment_id=provider_payment_id).exists():
        raise ValidationError({"paymentReference": "This payment reference has already been used."})

    confirmed_at = timezone.now()
    payment = record_payment(
        billing_account=checkout.billing_account,
        reference=reference,
        amount=checkout.total,
        currency=checkout.currency,
        status=BillingPaymentStatus.SUCCEEDED,
        invoice=invoice,
        provider="invoice",
        provider_payment_id=provider_payment_id,
        paid_at=confirmed_at,
        actor=actor,
        source=BillingAuditSource.DJANGO_ADMIN,
        reason=f"{audit_reason} ({method})",
    )
    confirmation = _ManualPaymentConfirmation(
        provider_event_id=f"manual:{payment.pk}",
        event_type="checkout.manual-payment-confirmed",
        occurred_at=confirmed_at,
    )
    checkout.status = BillingCheckoutStatus.PAYMENT_CONFIRMED
    checkout.paid_at = confirmed_at
    checkout.metadata = {**(checkout.metadata or {}), "payment_method": method, "payment_reference": reference}
    checkout.revision += 1
    checkout.save(update_fields=["status", "paid_at", "metadata", "revision", "updated_at"])
    applied = _apply_checkout_change(
        checkout=checkout,
        event=confirmation,
        audit_source=BillingAuditSource.DJANGO_ADMIN,
        confirmation_label="Operator-verified invoice payment",
        created_via="invoice_payment",
        audit_actor=actor,
    )
    return {
        "checkoutId": str(checkout.pk),
        "invoiceId": str(invoice.pk),
        "invoiceNumber": invoice.invoice_number,
        "paymentId": str(payment.pk),
        "status": BillingCheckoutStatus.APPLIED if applied else BillingCheckoutStatus.REVIEW_REQUIRED,
        "applied": applied,
    }


def payment_method_handoff(*, user, provider: str | None = None) -> dict[str, Any]:
    account = _owner_account(user)
    cfg = provider_configuration(provider)
    if not cfg.payment_method_enabled:
        raise ValidationError({"payment_provider": "Hosted payment-method setup is not configured for this Billing deployment."})
    expires_at = timezone.now() + timedelta(minutes=max(int(getattr(settings, "BILLING_PAYMENT_CHECKOUT_TTL_MINUTES", 30)), 5))
    handoff_expires, handoff_signature = _handoff_signature(
        cfg=cfg, purpose="payment-method", identity=str(account.pk), expires_at=expires_at
    )
    url = _append_query(cfg.payment_method_url, {
        "billing_account_id": account.pk,
        "handoff_expires": handoff_expires,
        "handoff_signature": handoff_signature,
        "return_url": f"{str(getattr(settings, 'DOCGEN_FRONTEND_BASE_URL', '')).rstrip('/')}/billing",
    })
    return {"provider": cfg.provider, "handoffReady": True, "url": url}


def _signature_parts(signature_header: str) -> str:
    value = str(signature_header or "").strip()
    if value.startswith("sha256="):
        value = value.split("=", 1)[1]
    if len(value) != 64:
        raise ValidationError({"signature": "Provider webhook signature is invalid."})
    return value.lower()


def verify_provider_signature(*, provider: str, raw_body: bytes, timestamp_header: str, signature_header: str) -> tuple[str, str]:
    cfg = provider_configuration(provider)
    if not cfg.webhook_enabled:
        raise ValidationError({"provider": "This payment provider webhook is not configured."})
    try:
        timestamp = int(str(timestamp_header or "").strip())
    except (TypeError, ValueError) as exc:
        raise ValidationError({"timestamp": "Provider webhook timestamp is required."}) from exc
    tolerance = max(int(getattr(settings, "BILLING_PROVIDER_WEBHOOK_TOLERANCE_SECONDS", 300)), 30)
    if abs(int(timezone.now().timestamp()) - timestamp) > tolerance:
        raise ValidationError({"timestamp": "Provider webhook timestamp is outside the accepted replay window."})
    supplied = _signature_parts(signature_header)
    signed = str(timestamp).encode("ascii") + b"." + raw_body
    expected = hmac.new(cfg.webhook_secret.encode("utf-8"), signed, hashlib.sha256).hexdigest()
    if not hmac.compare_digest(supplied, expected):
        raise ValidationError({"signature": "Provider webhook signature verification failed."})
    return hashlib.sha256(raw_body).hexdigest(), hashlib.sha256(supplied.encode("ascii")).hexdigest()


def _event_identity(payload: dict[str, Any]) -> tuple[str, str, datetime]:
    event_id = str(payload.get("id") or payload.get("eventId") or "").strip()
    event_type = str(payload.get("type") or "").strip().lower()
    occurred_at = _parse_event_datetime(payload.get("occurredAt") or payload.get("createdAt") or payload.get("created"))
    if not event_id or not event_type:
        raise ValidationError({"event": "Provider event id and type are required."})
    return event_id[:200], event_type[:100], occurred_at


@transaction.atomic
def retain_normalized_provider_event(
    *,
    provider: str,
    payload: dict[str, Any],
    payload_sha256: str | None = None,
    signature_sha256: str | None = None,
    metadata: dict[str, Any] | None = None,
) -> tuple[BillingProviderWebhookEvent, bool]:
    if not isinstance(payload, dict):
        raise ValidationError({"payload": "Normalized provider event must be an object."})
    event_id, event_type, occurred_at = _event_identity(payload)
    safe_payload = _sanitize_provider_payload(payload)
    canonical = json.dumps(safe_payload, sort_keys=True, separators=(",", ":"), default=str).encode("utf-8")
    payload_digest = str(payload_sha256 or hashlib.sha256(canonical).hexdigest()).lower()
    signature_digest = str(signature_sha256 or hashlib.sha256(f"verified:{_slug(provider)}:{event_id}".encode("utf-8")).hexdigest()).lower()
    name = _slug(provider)
    try:
        event, created = BillingProviderWebhookEvent.objects.select_for_update().get_or_create(
            provider=name,
            provider_event_id=event_id,
            defaults={
                "event_type": event_type,
                "occurred_at": occurred_at,
                "payload_sha256": payload_digest,
                "signature_sha256": signature_digest,
                "payload": safe_payload,
                "status": BillingProviderWebhookStatus.RECEIVED,
                "metadata": _sanitize_provider_payload(metadata or {}),
            },
        )
    except IntegrityError:
        event = BillingProviderWebhookEvent.objects.select_for_update().get(provider=name, provider_event_id=event_id)
        created = False
    if not created and (event.payload_sha256 != payload_digest or event.event_type != event_type):
        raise ValidationError({"event": "Provider event id was reused with a different payload or event type."})
    return event, not created


@transaction.atomic
def accept_provider_webhook(*, provider: str, raw_body: bytes, timestamp_header: str, signature_header: str) -> tuple[BillingProviderWebhookEvent, bool]:
    payload_sha256, signature_sha256 = verify_provider_signature(
        provider=provider,
        raw_body=raw_body,
        timestamp_header=timestamp_header,
        signature_header=signature_header,
    )
    try:
        decoded = json.loads(raw_body.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValidationError({"payload": "Provider webhook body must be valid UTF-8 JSON."}) from exc
    if not isinstance(decoded, dict):
        raise ValidationError({"payload": "Provider webhook body must be a JSON object."})
    return retain_normalized_provider_event(
        provider=provider, payload=decoded, payload_sha256=payload_sha256, signature_sha256=signature_sha256
    )


def _event_data(event: BillingProviderWebhookEvent) -> dict[str, Any]:
    payload = event.payload if isinstance(event.payload, dict) else {}
    data = payload.get("data")
    if not isinstance(data, dict):
        raise ValidationError({"data": "Provider event data must be an object."})
    return data


def _last_provider_event_at(metadata: Any) -> datetime | None:
    if not isinstance(metadata, dict):
        return None
    raw = str(metadata.get("provider_last_event_at") or "").strip()
    if not raw:
        return None
    parsed = parse_datetime(raw)
    if parsed and timezone.is_naive(parsed):
        parsed = timezone.make_aware(parsed, dt_timezone.utc)
    return parsed


def _stale(metadata: Any, event: BillingProviderWebhookEvent) -> bool:
    last = _last_provider_event_at(metadata)
    return bool(last and event.occurred_at < last)


def _stamp(metadata: Any, event: BillingProviderWebhookEvent) -> dict[str, Any]:
    value = dict(metadata) if isinstance(metadata, dict) else {}
    value["provider_last_event_at"] = event.occurred_at.isoformat()
    value["provider_last_event_id"] = event.provider_event_id
    value["provider_last_event_type"] = event.event_type
    return value


def _sync_invoice_from_payments(invoice: BillingInvoice):
    locked = BillingInvoice.objects.select_for_update().get(pk=invoice.pk)
    successful = BillingPayment.objects.filter(
        invoice=locked,
        status__in=[BillingPaymentStatus.SUCCEEDED, BillingPaymentStatus.PARTIALLY_REFUNDED, BillingPaymentStatus.REFUNDED],
    ).aggregate(total=Sum("amount"))["total"] or Decimal("0.00")
    if successful >= locked.total:
        latest = BillingPayment.objects.filter(invoice=locked, paid_at__isnull=False).order_by("-paid_at").first()
        locked.status = BillingInvoiceStatus.PAID
        locked.paid_at = latest.paid_at if latest else timezone.now()
    elif successful > 0:
        locked.status = BillingInvoiceStatus.PENDING
        locked.paid_at = None
    else:
        failures = BillingPayment.objects.filter(invoice=locked, status=BillingPaymentStatus.FAILED).exists()
        locked.status = BillingInvoiceStatus.FAILED if failures else BillingInvoiceStatus.PENDING
        locked.paid_at = None
    locked.save(update_fields=["status", "paid_at", "updated_at"])


def _record_provider_payment(*, event: BillingProviderWebhookEvent, account: BillingAccount, data: dict[str, Any], succeeded: bool) -> BillingPayment:
    provider_payment_id = str(data.get("providerPaymentId") or "").strip()
    reference = str(data.get("paymentReference") or provider_payment_id or f"PAY-{event.provider_event_id}").strip()[:100]
    amount = _money(data.get("amount"))
    currency = str(data.get("currency") or account.default_currency).strip().upper()
    if amount <= 0 or not provider_payment_id:
        raise ValidationError({"payment": "Provider payment id and positive amount are required."})
    invoice = None
    invoice_id = str(data.get("invoiceId") or "").strip()
    if invoice_id:
        invoice = BillingInvoice.objects.filter(pk=invoice_id, billing_account=account).first()
        if invoice is None:
            raise ValidationError({"invoice": "Provider payment references an unknown Billing invoice."})
    existing = BillingPayment.objects.select_for_update().filter(provider=event.provider, provider_payment_id=provider_payment_id).first()
    target = BillingPaymentStatus.SUCCEEDED if succeeded else BillingPaymentStatus.FAILED
    if existing is None:
        row = record_payment(
            billing_account=account,
            reference=reference,
            amount=amount,
            currency=currency,
            status=target,
            invoice=invoice,
            provider=event.provider,
            provider_payment_id=provider_payment_id,
            paid_at=event.occurred_at if succeeded else None,
            failed_at=None if succeeded else event.occurred_at,
            failure_code=str(data.get("failureCode") or "")[:120],
            failure_message=str(data.get("failureMessage") or "")[:500],
            source=PROVIDER_AUDIT_SOURCE,
            reason=f"Verified provider event {event.provider_event_id}",
        )
        row.metadata = _stamp(row.metadata, event)
        row.save(update_fields=["metadata", "updated_at"])
        return row
    if existing.billing_account_id != account.pk or existing.amount != amount or existing.currency != currency:
        raise ValidationError({"payment": "Provider payment identity conflicts with retained Billing payment evidence."})
    if invoice and existing.invoice_id not in {None, invoice.pk}:
        raise ValidationError({"payment": "Provider payment invoice conflicts with retained evidence."})
    if _stale(existing.metadata, event):
        return existing
    successful_states = {BillingPaymentStatus.SUCCEEDED, BillingPaymentStatus.PARTIALLY_REFUNDED, BillingPaymentStatus.REFUNDED}
    if not succeeded and existing.status in successful_states:
        return existing
    if succeeded and existing.status in successful_states:
        if not _stale(existing.metadata, event):
            existing.metadata = _stamp(existing.metadata, event)
            existing.save(update_fields=["metadata", "updated_at"])
        return existing
    existing.status = target
    existing.paid_at = event.occurred_at if succeeded else None
    existing.failed_at = None if succeeded else event.occurred_at
    existing.failure_code = "" if succeeded else str(data.get("failureCode") or "")[:120]
    existing.failure_message = "" if succeeded else str(data.get("failureMessage") or "")[:500]
    existing.metadata = _stamp(existing.metadata, event)
    existing.save(update_fields=["status", "paid_at", "failed_at", "failure_code", "failure_message", "metadata", "updated_at"])
    if existing.invoice_id:
        _sync_invoice_from_payments(existing.invoice)
    append_billing_audit_event(
        billing_account=account,
        actor=None,
        action=f"payment.{target}",
        reason=f"Verified provider event {event.provider_event_id}",
        subscription=existing.invoice.subscription if existing.invoice else None,
        request_id=event.provider_event_id,
        source=PROVIDER_AUDIT_SOURCE,
        new_state={"payment": existing.reference, "status": existing.status, "providerPaymentId": provider_payment_id},
    )
    return existing


def _subscription_for_data(account: BillingAccount, data: dict[str, Any], *, lock=True) -> BillingAccountSubscription | None:
    qs = BillingAccountSubscription.objects.select_related("plan")
    if lock:
        qs = qs.select_for_update()
    subscription_id = str(data.get("subscriptionId") or "").strip()
    if subscription_id:
        row = qs.filter(pk=subscription_id, billing_account=account).first()
    else:
        row = qs.filter(billing_account=account, status__in=BillingAccountSubscription.OPEN_STATES).order_by("-updated_at", "-created_at").first()
    return row


def _transition_subscription_payment(*, event: BillingProviderWebhookEvent, subscription: BillingAccountSubscription, succeeded: bool, failure_code="") -> bool:
    if _stale(subscription.metadata, event):
        return False
    old = subscription_state(subscription)
    metadata = _stamp(subscription.metadata, event)
    if succeeded:
        metadata.pop("past_due_at", None)
        metadata.pop("payment_pending_at", None)
        metadata.pop("last_payment_failure_code", None)
        if subscription.status not in {BillingSubscriptionState.CANCEL_SCHEDULED, BillingSubscriptionState.SUSPENDED, BillingSubscriptionState.CANCELLED, BillingSubscriptionState.EXPIRED}:
            subscription.status = BillingSubscriptionState.ACTIVE
        subscription.grace_until = None
        action = "subscription.payment_recovered"
    else:
        now = event.occurred_at
        metadata["last_payment_failure_code"] = str(failure_code or "")[:120]
        if subscription.status in {BillingSubscriptionState.ACTIVE, BillingSubscriptionState.PAYMENT_PENDING}:
            subscription.status = BillingSubscriptionState.PAST_DUE
            metadata["past_due_at"] = now.isoformat()
            subscription.grace_until = now + timedelta(days=max(int(getattr(settings, "BILLING_PAYMENT_GRACE_DAYS", 7)), 1))
        action = "subscription.payment_failed"
    subscription.metadata = metadata
    subscription.revision += 1
    subscription.full_clean()
    subscription.save(update_fields=["status", "grace_until", "metadata", "revision", "updated_at"])
    append_billing_audit_event(
        billing_account=subscription.billing_account,
        actor=None,
        action=action,
        reason=f"Verified provider event {event.provider_event_id}",
        old_state=old,
        new_state=subscription_state(subscription),
        subscription=subscription,
        request_id=event.provider_event_id,
        source=PROVIDER_AUDIT_SOURCE,
    )
    return True


def _apply_checkout_change(
    *, checkout: BillingPaymentCheckout, event, audit_source=PROVIDER_AUDIT_SOURCE,
    confirmation_label="Verified provider payment", created_via="provider_checkout", audit_actor=None
) -> bool:
    subscription = BillingAccountSubscription.objects.select_for_update().select_related("plan", "billing_account").get(pk=checkout.subscription_id)
    BillingAccount.objects.select_for_update().get(pk=checkout.billing_account_id)
    if int(subscription.revision) != int(checkout.expected_subscription_revision):
        checkout.status = BillingCheckoutStatus.REVIEW_REQUIRED
        checkout.failure_code = "subscription_revision_conflict"
        checkout.failure_message = f"Expected subscription revision {checkout.expected_subscription_revision}, current revision is {subscription.revision}."
        checkout.metadata = _stamp(checkout.metadata, event)
        checkout.revision += 1
        checkout.save(update_fields=["status", "failure_code", "failure_message", "metadata", "revision", "updated_at"])
        append_billing_audit_event(
            billing_account=checkout.billing_account,
            actor=audit_actor,
            action="checkout.review_required",
            reason="Paid Billing checkout requires operator review because the subscription changed after pricing.",
            subscription=subscription,
            request_id=event.provider_event_id,
            source=audit_source,
            new_state={"checkout": str(checkout.pk), "reasonCode": checkout.failure_code, "currentRevision": subscription.revision},
        )
        return False
    response = checkout.customer_mutation.response if isinstance(checkout.customer_mutation.response, dict) else {}
    if checkout.operation == "change_plan":
        target_code = str(response.get("targetPlan") or "").strip().lower()
        target = BillingOperatingPlan.objects.filter(code=target_code, is_active=True).first()
        if target is None:
            raise ValidationError({"plan": "Paid checkout target plan is no longer available."})
        active_products = list(
            BillingSubscriptionProduct.objects.select_related("product")
            .filter(subscription=subscription, status__in=[BillingSubscriptionProductStatus.ACTIVE, BillingSubscriptionProductStatus.SCHEDULED_REMOVAL])
        )
        missing = [row.product.code for row in active_products if not target.product_options.filter(product=row.product, is_available=True).exists()]
        if missing:
            raise ValidationError({"plan": f"Target plan no longer supports active products: {', '.join(missing)}."})
        capacity = subscription_capacity_snapshot(subscription=subscription)
        if target.business_limit is not None and capacity.used_businesses > target.business_limit:
            raise ValidationError({"plan": "Target plan business capacity is no longer sufficient."})
        old = subscription_state(subscription)
        subscription.plan = target
        metadata = dict(subscription.metadata) if isinstance(subscription.metadata, dict) else {}
        metadata.pop("scheduled_plan_change", None)
        subscription.metadata = metadata
        subscription.revision += 1
        subscription.full_clean()
        subscription.save(update_fields=["plan", "metadata", "revision", "updated_at"])
        for row in active_products:
            row.storage_contribution_bytes = target.storage_contribution_bytes if row.product.storage_contribution_enabled else 0
            row.revision += 1
            row.save(update_fields=["storage_contribution_bytes", "revision", "updated_at"])
        append_billing_audit_event(
            billing_account=checkout.billing_account,
            actor=audit_actor,
            action="plan.changed_after_payment",
            reason=f"{confirmation_label} applied paid plan change.",
            old_state=old,
            new_state=subscription_state(subscription),
            subscription=subscription,
            request_id=event.provider_event_id,
            source=audit_source,
        )
    elif checkout.operation == "add_product":
        product_code = str(response.get("productCode") or "").strip().lower()
        product = BillingProduct.objects.filter(code=product_code, is_active=True).first()
        if product is None:
            raise ValidationError({"product": "Paid checkout product is no longer available."})
        row = activate_subscription_product(subscription=subscription, product_code=product.code, metadata={"created_via": created_via, "checkout_id": str(checkout.pk)})
        append_billing_audit_event(
            billing_account=checkout.billing_account,
            actor=audit_actor,
            action="product.added_after_payment",
            reason=f"{confirmation_label} activated paid product.",
            product=product,
            subscription=subscription,
            request_id=event.provider_event_id,
            source=audit_source,
            new_state={"subscriptionProduct": str(row.pk), "product": product.code, "status": row.status},
        )
    elif checkout.operation == "add_storage":
        offer_code = str(response.get("offerCode") or "").strip().lower()
        retained_capacity = int(response.get("capacityBytes") or 0)
        offer = BillingStorageAddonOffer.objects.select_for_update().filter(code=offer_code).first()
        if offer is None or retained_capacity <= 0 or int(offer.capacity_bytes) != retained_capacity:
            raise ValidationError({"storage": "Paid storage offer no longer matches the retained authoritative quote."})
        addon = BillingStorageAddon(
            subscription=subscription,
            offer=offer,
            capacity_bytes=retained_capacity,
            status=BillingStorageAddonStatus.ACTIVE,
            activated_at=event.occurred_at,
            provider_reference=str(checkout.provider_checkout_id or event.provider_event_id)[:160],
            metadata={
                "created_via": created_via,
                "checkout_id": str(checkout.pk),
                "offer_code": offer.code,
                "quoted_amount_ex_vat": str(checkout.amount_ex_vat),
                "quoted_vat_amount": str(checkout.vat_amount),
                "quoted_total": str(checkout.total),
                "currency": checkout.currency,
            },
        )
        addon.full_clean()
        addon.save()
        append_billing_audit_event(
            billing_account=checkout.billing_account,
            actor=audit_actor,
            action="storage.addon_activated_after_payment",
            reason=f"{confirmation_label} activated pooled storage capacity.",
            subscription=subscription,
            request_id=event.provider_event_id,
            source=audit_source,
            new_state={
                "storageAddon": str(addon.pk),
                "offerCode": offer.code,
                "capacityBytes": int(addon.capacity_bytes),
                "status": addon.status,
            },
        )
    else:
        raise ValidationError({"checkout": f"Unsupported paid Billing operation: {checkout.operation}."})
    checkout.status = BillingCheckoutStatus.APPLIED
    checkout.applied_at = event.occurred_at
    checkout.metadata = _stamp(checkout.metadata, event)
    checkout.failure_code = ""
    checkout.failure_message = ""
    checkout.revision += 1
    checkout.save(update_fields=["status", "applied_at", "metadata", "failure_code", "failure_message", "revision", "updated_at"])
    receipt = BillingCustomerMutation.objects.select_for_update().get(pk=checkout.customer_mutation_id)
    final_response = dict(receipt.response) if isinstance(receipt.response, dict) else {}
    final_response.update({"status": "applied", "paymentConfirmed": True, "checkoutId": str(checkout.pk), "appliedAt": checkout.applied_at.isoformat()})
    receipt.status = BillingCustomerMutationStatus.APPLIED
    receipt.response = final_response
    receipt.save(update_fields=["status", "response", "updated_at"])
    return True


def _handle_checkout(event: BillingProviderWebhookEvent, *, succeeded: bool) -> dict[str, Any]:
    data = _event_data(event)
    checkout_id = str(data.get("checkoutId") or "").strip()
    if not checkout_id:
        raise ValidationError({"checkoutId": "Checkout provider event requires checkoutId."})
    checkout = BillingPaymentCheckout.objects.select_for_update().select_related("billing_account", "subscription", "customer_mutation").filter(pk=checkout_id).first()
    if checkout is None:
        raise ValidationError({"checkout": "Provider event references an unknown Billing checkout."})
    if _stale(checkout.metadata, event):
        return {"ignored": True, "reason": "stale_checkout_event"}
    if checkout.provider and checkout.provider != event.provider:
        raise ValidationError({"provider": "Checkout provider conflicts with retained checkout evidence."})
    incoming_checkout_id = str(data.get("providerCheckoutId") or "").strip()
    if checkout.provider_checkout_id and incoming_checkout_id and checkout.provider_checkout_id != incoming_checkout_id:
        raise ValidationError({"providerCheckoutId": "Provider checkout id conflicts with retained checkout evidence."})
    if succeeded and not (incoming_checkout_id or checkout.provider_checkout_id):
        raise ValidationError({"providerCheckoutId": "Successful provider checkout requires a provider checkout id."})
    if incoming_checkout_id and BillingPaymentCheckout.objects.filter(
        provider=event.provider, provider_checkout_id=incoming_checkout_id
    ).exclude(pk=checkout.pk).exists():
        raise ValidationError({"providerCheckoutId": "Provider checkout id is already retained by another Billing checkout."})
    if checkout.status == BillingCheckoutStatus.APPLIED:
        return {"ignored": True, "reason": "checkout_already_applied"}
    if not succeeded and checkout.status in {BillingCheckoutStatus.PAYMENT_CONFIRMED, BillingCheckoutStatus.REVIEW_REQUIRED}:
        return {"ignored": True, "reason": "checkout_payment_already_confirmed"}
    supplied_amount = data.get("amount")
    supplied_currency = str(data.get("currency") or checkout.currency).strip().upper()
    if supplied_amount not in (None, "") and _money(supplied_amount) != checkout.total:
        raise ValidationError({"amount": "Provider checkout amount does not match the authoritative Billing quote."})
    if supplied_currency != checkout.currency:
        raise ValidationError({"currency": "Provider checkout currency does not match the authoritative Billing quote."})
    checkout.provider = event.provider
    checkout.provider_checkout_id = str(incoming_checkout_id or checkout.provider_checkout_id or "").strip()[:200]
    checkout.metadata = _stamp(checkout.metadata, event)
    if not succeeded:
        checkout.status = BillingCheckoutStatus.FAILED
        checkout.failed_at = event.occurred_at
        checkout.failure_code = str(data.get("failureCode") or "payment_failed")[:120]
        checkout.failure_message = str(data.get("failureMessage") or "Provider checkout failed.")[:500]
        checkout.revision += 1
        checkout.save(update_fields=["provider", "provider_checkout_id", "metadata", "status", "failed_at", "failure_code", "failure_message", "revision", "updated_at"])
        append_billing_audit_event(
            billing_account=checkout.billing_account,
            actor=None,
            action="checkout.failed",
            reason=f"Verified provider event {event.provider_event_id}",
            subscription=checkout.subscription,
            request_id=event.provider_event_id,
            source=PROVIDER_AUDIT_SOURCE,
            new_state={"checkout": str(checkout.pk), "failureCode": checkout.failure_code},
        )
        return {"ignored": False, "checkout": str(checkout.pk), "applied": False}

    payment = _record_provider_payment(event=event, account=checkout.billing_account, data={
        **data,
        "amount": str(checkout.total),
        "currency": checkout.currency,
        "paymentReference": str(data.get("paymentReference") or f"PAY-{str(checkout.pk)[:8]}").strip(),
    }, succeeded=True)
    if str(data.get("providerMethodId") or "").strip():
        _handle_payment_method(event)
    checkout.status = BillingCheckoutStatus.PAYMENT_CONFIRMED
    checkout.paid_at = event.occurred_at
    checkout.revision += 1
    checkout.save(update_fields=["provider", "provider_checkout_id", "metadata", "status", "paid_at", "revision", "updated_at"])
    if event.occurred_at > checkout.expires_at:
        checkout.status = BillingCheckoutStatus.REVIEW_REQUIRED
        checkout.failure_code = "payment_after_checkout_expiry"
        checkout.failure_message = "Provider confirmed payment after the authoritative checkout quote expired."
        checkout.revision += 1
        checkout.save(update_fields=["status", "failure_code", "failure_message", "revision", "updated_at"])
        return {"ignored": False, "checkout": str(checkout.pk), "payment": str(payment.pk), "applied": False}
    applied = _apply_checkout_change(checkout=checkout, event=event)
    return {"ignored": False, "checkout": str(checkout.pk), "payment": str(payment.pk), "applied": applied}


def _handle_payment(event: BillingProviderWebhookEvent, *, succeeded: bool) -> dict[str, Any]:
    data = _event_data(event)
    account_id = str(data.get("billingAccountId") or "").strip()
    account = BillingAccount.objects.select_for_update().filter(pk=account_id).first()
    if account is None:
        raise ValidationError({"billingAccountId": "Provider payment references an unknown Billing account."})
    row = _record_provider_payment(event=event, account=account, data=data, succeeded=succeeded)
    successful_states = {BillingPaymentStatus.SUCCEEDED, BillingPaymentStatus.PARTIALLY_REFUNDED, BillingPaymentStatus.REFUNDED}
    if not succeeded and row.status in successful_states:
        return {"ignored": True, "reason": "payment_success_is_terminal", "payment": str(row.pk)}
    subscription = _subscription_for_data(account, data)
    if subscription is not None:
        _transition_subscription_payment(event=event, subscription=subscription, succeeded=succeeded, failure_code=data.get("failureCode"))
    return {"ignored": False, "payment": str(row.pk), "subscription": str(subscription.pk) if subscription else None}


def _refund_components(payment: BillingPayment, total: Decimal) -> tuple[Decimal, Decimal]:
    total = _money(total)
    if payment.invoice_id and payment.invoice and payment.invoice.total > 0:
        rate = Decimal(payment.invoice.vat_rate)
        factor = Decimal("1") + (rate / Decimal("100"))
        subtotal = (total / factor).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        # Resolve cent rounding so record_refund's VAT calculation reproduces the exact provider total.
        for offset in range(-4, 5):
            candidate = subtotal + (Decimal(offset) * Decimal("0.01"))
            if candidate < 0:
                continue
            vat = (candidate * rate / Decimal("100")).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
            if candidate + vat == total:
                return candidate, rate
    return total, Decimal("0")


def _ensure_refund_credit(row: BillingRefund, event: BillingProviderWebhookEvent) -> None:
    if row.status != BillingRefundStatus.SUCCEEDED or row.invoice_id is None:
        return
    reference = f"CR-RF-{row.pk}"[:100]
    if BillingCredit.objects.filter(reference=reference).exists():
        return
    credit = issue_credit(
        billing_account=row.billing_account,
        invoice=row.invoice,
        reference=reference,
        reason=f"Refund credit — {row.reason}"[:500],
        subtotal=row.subtotal,
        vat_rate=row.vat_rate,
        source=PROVIDER_AUDIT_SOURCE,
    )
    credit.metadata = {
        **(credit.metadata if isinstance(credit.metadata, dict) else {}),
        "provider": event.provider,
        "providerEventId": event.provider_event_id,
        "refundId": str(row.pk),
        "providerRefundId": row.provider_refund_id,
    }
    credit.save(update_fields=["metadata", "updated_at"])


def _handle_refund(event: BillingProviderWebhookEvent, *, succeeded: bool) -> dict[str, Any]:
    data = _event_data(event)
    provider_refund_id = str(data.get("providerRefundId") or "").strip()
    provider_payment_id = str(data.get("providerPaymentId") or "").strip()
    if not provider_refund_id or not provider_payment_id:
        raise ValidationError({"refund": "Provider refund/payment ids are required."})
    payment = BillingPayment.objects.select_for_update().select_related("invoice").filter(provider=event.provider, provider_payment_id=provider_payment_id).first()
    if payment is None:
        raise ValidationError({"payment": "Provider refund references an unknown successful Billing payment."})
    successful_total = (
        BillingRefund.objects.filter(payment=payment, status=BillingRefundStatus.SUCCEEDED)
        .aggregate(total=Sum("total"))["total"] or Decimal("0.00")
    )
    cumulative_raw = data.get("cumulativeRefunded")
    cumulative = _money(cumulative_raw) if cumulative_raw not in (None, "") else None
    existing = BillingRefund.objects.select_for_update().filter(provider=event.provider, provider_refund_id=provider_refund_id).first()
    target = BillingRefundStatus.SUCCEEDED if succeeded else BillingRefundStatus.FAILED
    if existing is not None:
        if _stale(existing.metadata, event):
            return {"ignored": True, "reason": "stale_refund_event"}
        if not succeeded and existing.status == BillingRefundStatus.SUCCEEDED:
            return {"ignored": True, "reason": "refund_success_is_terminal"}
        previous_status = existing.status
        if succeeded and existing.status != BillingRefundStatus.SUCCEEDED:
            other_success = successful_total
            if cumulative is not None and cumulative + Decimal("0.001") < other_success + existing.total:
                return {"ignored": True, "reason": "provider_cumulative_refund_not_yet_confirmed"}
            if other_success + existing.total > payment.amount:
                raise ValidationError({"total": "Refund total cannot exceed the remaining successful payment amount."})
        existing.status = target
        existing.refunded_at = event.occurred_at if succeeded else None
        existing.metadata = _stamp(existing.metadata, event)
        existing.save(update_fields=["status", "refunded_at", "metadata", "updated_at"])
        if previous_status != existing.status:
            append_billing_audit_event(
                billing_account=payment.billing_account, actor=None, action=f"refund.{existing.status}",
                reason=f"Verified provider event {event.provider_event_id}",
                subscription=payment.invoice.subscription if payment.invoice else None, request_id=event.provider_event_id,
                source=PROVIDER_AUDIT_SOURCE, old_state={"refund": existing.reference, "status": previous_status},
                new_state={"refund": existing.reference, "status": existing.status, "total": str(existing.total)},
            )
        if succeeded:
            refunded_total = (BillingRefund.objects.filter(payment=payment, status=BillingRefundStatus.SUCCEEDED).aggregate(total=Sum("total"))["total"] or Decimal("0.00"))
            payment.status = BillingPaymentStatus.REFUNDED if refunded_total >= payment.amount else BillingPaymentStatus.PARTIALLY_REFUNDED
            payment.save(update_fields=["status", "updated_at"])
            _ensure_refund_credit(existing, event)
        return {"ignored": False, "refund": str(existing.pk)}

    if succeeded and cumulative is not None:
        amount_total = cumulative - successful_total
        if amount_total <= 0:
            return {"ignored": True, "reason": "cumulative_refund_already_accounted"}
    else:
        amount_total = _money(data.get("amount"))
    if amount_total <= 0:
        raise ValidationError({"amount": "Provider refund amount must be positive."})
    if data.get("subtotal") not in (None, "") or data.get("amountExVat") not in (None, ""):
        subtotal = _money(data.get("subtotal") or data.get("amountExVat"))
        vat_rate = Decimal(str(data.get("vatRate") or "0"))
    else:
        subtotal, vat_rate = _refund_components(payment, amount_total)
    row = record_refund(
        billing_account=payment.billing_account, payment=payment,
        reference=str(data.get("refundReference") or provider_refund_id)[:100],
        reason=str(data.get("reason") or "Provider refund")[:500], subtotal=subtotal, vat_rate=vat_rate, status=target,
        provider=event.provider, provider_refund_id=provider_refund_id,
        refunded_at=event.occurred_at if succeeded else None, source=PROVIDER_AUDIT_SOURCE,
    )
    if row.total != amount_total:
        raise ValidationError({"refund": "Provider refund VAT breakdown does not reproduce the exact refunded total."})
    row.metadata = _stamp(row.metadata, event)
    row.save(update_fields=["metadata", "updated_at"])
    if succeeded:
        _ensure_refund_credit(row, event)
    return {"ignored": False, "refund": str(row.pk)}


def _handle_subscription(event: BillingProviderWebhookEvent, *, renewed: bool) -> dict[str, Any]:
    data = _event_data(event)
    account_id = str(data.get("billingAccountId") or "").strip()
    account = BillingAccount.objects.select_for_update().filter(pk=account_id).first()
    if account is None:
        raise ValidationError({"billingAccountId": "Provider subscription event references an unknown Billing account."})
    subscription = _subscription_for_data(account, data)
    if subscription is None:
        raise ValidationError({"subscriptionId": "Provider subscription event references an unknown subscription."})
    if _stale(subscription.metadata, event):
        return {"ignored": True, "reason": "stale_subscription_event"}
    old = subscription_state(subscription)
    metadata = _stamp(subscription.metadata, event)
    if renewed:
        if str(data.get("providerPaymentId") or "").strip():
            _record_provider_payment(event=event, account=account, data=data, succeeded=True)
        period_start = _parse_event_datetime(data.get("periodStart"))
        period_end = _parse_event_datetime(data.get("periodEnd"))
        if period_end <= period_start:
            raise ValidationError({"periodEnd": "Renewal period end must be after period start."})
        subscription.current_period_start = period_start
        subscription.current_period_end = period_end
        subscription.grace_until = None
        metadata.pop("payment_pending_at", None)
        metadata.pop("past_due_at", None)
        if subscription.status not in {BillingSubscriptionState.CANCEL_SCHEDULED, BillingSubscriptionState.SUSPENDED, BillingSubscriptionState.CANCELLED, BillingSubscriptionState.EXPIRED}:
            subscription.status = BillingSubscriptionState.ACTIVE
        action = "subscription.renewed"
        update_fields = ["current_period_start", "current_period_end", "grace_until", "status", "metadata", "revision", "updated_at"]
    else:
        subscription.status = BillingSubscriptionState.CANCELLED
        subscription.cancel_at_period_end = False
        subscription.cancellation_effective_at = event.occurred_at
        action = "subscription.cancelled_by_provider"
        update_fields = ["status", "cancel_at_period_end", "cancellation_effective_at", "metadata", "revision", "updated_at"]
    subscription.metadata = metadata
    subscription.revision += 1
    subscription.full_clean()
    subscription.save(update_fields=update_fields)
    append_billing_audit_event(
        billing_account=account,
        actor=None,
        action=action,
        reason=f"Verified provider event {event.provider_event_id}",
        old_state=old,
        new_state=subscription_state(subscription),
        subscription=subscription,
        request_id=event.provider_event_id,
        source=PROVIDER_AUDIT_SOURCE,
    )
    return {"ignored": False, "subscription": str(subscription.pk)}


def _handle_payment_method(event: BillingProviderWebhookEvent) -> dict[str, Any]:
    data = _event_data(event)
    account_id = str(data.get("billingAccountId") or "").strip()
    customer_id = str(data.get("providerCustomerId") or "").strip()
    method_id = str(data.get("providerMethodId") or "").strip()
    account = BillingAccount.objects.select_for_update().filter(pk=account_id).first()
    if account is None or not customer_id or not method_id:
        raise ValidationError({"payment_method": "Billing account, provider customer and method ids are required."})
    customer = BillingProviderCustomer.objects.select_for_update().filter(billing_account=account, provider=event.provider).first()
    if customer is None:
        customer = BillingProviderCustomer(billing_account=account, provider=event.provider, provider_customer_id=customer_id, status=BillingProviderCustomerStatus.ACTIVE, metadata={})
        customer.save()
    elif customer.provider_customer_id != customer_id:
        raise ValidationError({"providerCustomerId": "Provider customer id conflicts with retained Billing identity."})
    method = BillingPaymentMethodReference.objects.select_for_update().filter(provider_customer=customer, provider_method_id=method_id).first()
    if method is not None and _stale(method.metadata, event):
        return {"ignored": True, "reason": "stale_payment_method_event"}
    if bool(data.get("isDefault", True)):
        BillingPaymentMethodReference.objects.select_for_update().filter(provider_customer=customer, is_default=True).exclude(provider_method_id=method_id).update(is_default=False, updated_at=timezone.now())
    values = {
        "method_type": str(data.get("methodType") or BillingPaymentMethodType.CARD),
        "status": BillingPaymentMethodStatus.ACTIVE if str(data.get("status") or "active").lower() == "active" else BillingPaymentMethodStatus.INACTIVE,
        "brand": str(data.get("brand") or "")[:80],
        "last_four": str(data.get("lastFour") or "")[:4],
        "expiry_month": int(data["expiryMonth"]) if data.get("expiryMonth") not in (None, "") else None,
        "expiry_year": int(data["expiryYear"]) if data.get("expiryYear") not in (None, "") else None,
        "display_label": str(data.get("displayLabel") or "")[:160],
        "is_default": bool(data.get("isDefault", True)),
        "metadata": _stamp(method.metadata if method else {}, event),
    }
    if method is None:
        method = BillingPaymentMethodReference(provider_customer=customer, provider_method_id=method_id, **values)
    else:
        for key, value in values.items():
            setattr(method, key, value)
    method.save()
    append_billing_audit_event(
        billing_account=account,
        actor=None,
        action="payment_method.updated",
        reason=f"Verified provider event {event.provider_event_id}",
        request_id=event.provider_event_id,
        source=PROVIDER_AUDIT_SOURCE,
        new_state={"paymentMethod": str(method.pk), "provider": event.provider, "brand": method.brand, "lastFour": method.last_four, "isDefault": method.is_default},
    )
    return {"ignored": False, "paymentMethod": str(method.pk)}


def _dispatch_provider_event(event: BillingProviderWebhookEvent) -> dict[str, Any]:
    if event.event_type not in SUPPORTED_PROVIDER_EVENTS:
        return {"ignored": True, "reason": "unsupported_provider_event"}
    if event.event_type == "checkout.succeeded":
        return _handle_checkout(event, succeeded=True)
    if event.event_type == "checkout.failed":
        return _handle_checkout(event, succeeded=False)
    if event.event_type == "payment.succeeded":
        return _handle_payment(event, succeeded=True)
    if event.event_type == "payment.failed":
        return _handle_payment(event, succeeded=False)
    if event.event_type == "refund.succeeded":
        return _handle_refund(event, succeeded=True)
    if event.event_type == "refund.failed":
        return _handle_refund(event, succeeded=False)
    if event.event_type == "subscription.renewed":
        return _handle_subscription(event, renewed=True)
    if event.event_type == "subscription.cancelled":
        return _handle_subscription(event, renewed=False)
    return _handle_payment_method(event)


def _retry_delay(attempt: int) -> timedelta:
    base = max(int(getattr(settings, "BILLING_PROVIDER_WEBHOOK_RETRY_BASE_SECONDS", 60)), 10)
    seconds = min(base * (2 ** max(attempt - 1, 0)), 3600)
    return timedelta(seconds=seconds)


@transaction.atomic
def process_provider_event(event_id) -> BillingProviderWebhookEvent:
    event = BillingProviderWebhookEvent.objects.select_for_update().get(pk=event_id)
    if event.status in {BillingProviderWebhookStatus.PROCESSED, BillingProviderWebhookStatus.IGNORED, BillingProviderWebhookStatus.DEAD_LETTER}:
        return event
    event.status = BillingProviderWebhookStatus.PROCESSING
    event.attempt_count += 1
    event.next_attempt_at = None
    event.save(update_fields=["status", "attempt_count", "next_attempt_at", "updated_at"])
    try:
        # Provider effects run in a savepoint so any partial mutation is rolled back
        # before the retained event is marked retry/dead-letter in the outer transaction.
        with transaction.atomic():
            result = _dispatch_provider_event(event)
    except ValidationError as exc:
        event.status = BillingProviderWebhookStatus.DEAD_LETTER
        event.last_error = "; ".join(exc.messages)[:4000]
        event.processed_at = timezone.now()
        event.metadata = {**(event.metadata if isinstance(event.metadata, dict) else {}), "failureKind": "validation"}
        event.save(update_fields=["status", "last_error", "processed_at", "metadata", "updated_at"])
        return event
    except Exception as exc:  # transient DB/provider integration failures are retried by maintenance
        max_attempts = max(int(getattr(settings, "BILLING_PROVIDER_WEBHOOK_MAX_ATTEMPTS", 8)), 1)
        event.last_error = f"{type(exc).__name__}: {exc}"[:4000]
        if event.attempt_count >= max_attempts:
            event.status = BillingProviderWebhookStatus.DEAD_LETTER
            event.processed_at = timezone.now()
        else:
            event.status = BillingProviderWebhookStatus.RETRY
            event.next_attempt_at = timezone.now() + _retry_delay(event.attempt_count)
        event.save(update_fields=["status", "last_error", "processed_at", "next_attempt_at", "updated_at"])
        return event
    event.status = BillingProviderWebhookStatus.IGNORED if result.get("ignored") else BillingProviderWebhookStatus.PROCESSED
    event.last_error = ""
    event.processed_at = timezone.now()
    event.metadata = {**(event.metadata if isinstance(event.metadata, dict) else {}), "result": _sanitize_provider_payload(result)}
    event.save(update_fields=["status", "last_error", "processed_at", "metadata", "updated_at"])
    return event


def process_due_provider_events(*, limit=100) -> dict[str, int]:
    now = timezone.now()
    ids = list(
        BillingProviderWebhookEvent.objects.filter(status__in=[BillingProviderWebhookStatus.RECEIVED, BillingProviderWebhookStatus.RETRY])
        .filter(Q(next_attempt_at__isnull=True) | Q(next_attempt_at__lte=now))
        .order_by("next_attempt_at", "received_at")
        .values_list("pk", flat=True)[: max(min(int(limit), 500), 1)]
    )
    counts = {"processed": 0, "ignored": 0, "retry": 0, "deadLetter": 0}
    for event_id in ids:
        row = process_provider_event(event_id)
        if row.status == BillingProviderWebhookStatus.PROCESSED:
            counts["processed"] += 1
        elif row.status == BillingProviderWebhookStatus.IGNORED:
            counts["ignored"] += 1
        elif row.status == BillingProviderWebhookStatus.RETRY:
            counts["retry"] += 1
        elif row.status == BillingProviderWebhookStatus.DEAD_LETTER:
            counts["deadLetter"] += 1
    return counts


def _parse_metadata_datetime(metadata: dict[str, Any], key: str) -> datetime | None:
    raw = str(metadata.get(key) or "").strip()
    if not raw:
        return None
    value = parse_datetime(raw)
    if value and timezone.is_naive(value):
        value = timezone.make_aware(value, dt_timezone.utc)
    return value


@transaction.atomic
def advance_subscription_lifecycle(subscription_id, *, at=None) -> bool:
    now = at or timezone.now()
    subscription = BillingAccountSubscription.objects.select_for_update().select_related("billing_account", "plan").get(pk=subscription_id)
    BillingAccount.objects.select_for_update().get(pk=subscription.billing_account_id)
    changed = False
    old = subscription_state(subscription)
    metadata = dict(subscription.metadata) if isinstance(subscription.metadata, dict) else {}

    if subscription.status == BillingSubscriptionState.CANCEL_SCHEDULED and subscription.cancellation_effective_at and subscription.cancellation_effective_at <= now:
        subscription.status = BillingSubscriptionState.CANCELLED
        subscription.cancel_at_period_end = False
        changed = True
    elif subscription.status == BillingSubscriptionState.ACTIVE and subscription.current_period_end and subscription.current_period_end <= now:
        pending_hours = max(int(getattr(settings, "BILLING_PAYMENT_PENDING_HOURS", 6)), 1)
        if subscription.current_period_end + timedelta(hours=pending_hours) <= now:
            subscription.status = BillingSubscriptionState.PAST_DUE
            metadata["past_due_at"] = subscription.current_period_end.isoformat()
            subscription.grace_until = subscription.current_period_end + timedelta(days=max(int(getattr(settings, "BILLING_PAYMENT_GRACE_DAYS", 7)), 1))
        else:
            subscription.status = BillingSubscriptionState.PAYMENT_PENDING
            metadata["payment_pending_at"] = subscription.current_period_end.isoformat()
            subscription.grace_until = subscription.current_period_end + timedelta(hours=pending_hours)
        changed = True
    elif subscription.status == BillingSubscriptionState.PAYMENT_PENDING:
        pending_at = _parse_metadata_datetime(metadata, "payment_pending_at") or subscription.current_period_end
        if pending_at and pending_at + timedelta(hours=max(int(getattr(settings, "BILLING_PAYMENT_PENDING_HOURS", 6)), 1)) <= now:
            subscription.status = BillingSubscriptionState.PAST_DUE
            metadata["past_due_at"] = pending_at.isoformat()
            subscription.grace_until = pending_at + timedelta(days=max(int(getattr(settings, "BILLING_PAYMENT_GRACE_DAYS", 7)), 1))
            changed = True
    elif subscription.status == BillingSubscriptionState.PAST_DUE:
        past_due_at = _parse_metadata_datetime(metadata, "past_due_at") or subscription.current_period_end
        if past_due_at and past_due_at + timedelta(hours=max(int(getattr(settings, "BILLING_PAYMENT_PAST_DUE_HOURS", 24)), 1)) <= now:
            if subscription.grace_until and subscription.grace_until > now:
                subscription.status = BillingSubscriptionState.GRACE
            else:
                subscription.status = BillingSubscriptionState.RESTRICTED
            changed = True
    elif subscription.status == BillingSubscriptionState.GRACE and subscription.grace_until and subscription.grace_until <= now:
        subscription.status = BillingSubscriptionState.RESTRICTED
        changed = True

    # Apply business/product reductions due at this instant before evaluating a
    # simultaneous plan reduction. This makes the effective-date capacity/product
    # graph deterministic and avoids blocking a valid downgrade on rows that are
    # themselves scheduled to leave at period end.
    for assignment in list(
        BillingBusinessProductAssignment.objects.select_for_update()
        .filter(
            subscription_product__subscription=subscription,
            status=BillingBusinessAssignmentStatus.SCHEDULED_REMOVAL,
            removal_effective_at__lte=now,
        )
    ):
        assignment.status = BillingBusinessAssignmentStatus.INACTIVE
        assignment.removal_effective_at = None
        assignment.revision += 1
        assignment.save(update_fields=["status", "removal_effective_at", "revision", "updated_at"])
        changed = True

    for product in list(
        BillingSubscriptionProduct.objects.select_for_update().select_related("product")
        .filter(
            subscription=subscription,
            status=BillingSubscriptionProductStatus.SCHEDULED_REMOVAL,
            removal_effective_at__lte=now,
        )
    ):
        prospective = prospective_storage_entitlement_bytes(
            subscription=subscription, excluded_product_code=product.product.code, at=now
        )
        check = assert_reduction_fits_current_usage(
            subscription=subscription, prospective_entitlement_bytes=prospective
        )
        if check["allowed"]:
            product.status = BillingSubscriptionProductStatus.INACTIVE
            product.removal_effective_at = None
            product.revision += 1
            product.save(update_fields=["status", "removal_effective_at", "revision", "updated_at"])
            for assignment in list(
                BillingBusinessProductAssignment.objects.select_for_update().filter(
                    subscription_product=product,
                    status__in=[
                        BillingBusinessAssignmentStatus.ACTIVE,
                        BillingBusinessAssignmentStatus.SCHEDULED_REMOVAL,
                    ],
                )
            ):
                assignment.status = BillingBusinessAssignmentStatus.INACTIVE
                assignment.removal_effective_at = None
                assignment.revision += 1
                assignment.save(update_fields=["status", "removal_effective_at", "revision", "updated_at"])
        else:
            product.status = BillingSubscriptionProductStatus.ACTIVE
            product.removal_effective_at = None
            product.metadata = {
                **(product.metadata if isinstance(product.metadata, dict) else {}),
                "last_removal_blocked": {"reasonCode": check.get("reasonCode"), "at": now.isoformat()},
            }
            product.revision += 1
            product.save(update_fields=["status", "removal_effective_at", "metadata", "revision", "updated_at"])
        changed = True

    scheduled_plan = metadata.get("scheduled_plan_change") if isinstance(metadata.get("scheduled_plan_change"), dict) else None
    if scheduled_plan:
        effective_at = _parse_event_datetime(scheduled_plan.get("effectiveAt"))
        if effective_at <= now:
            target = BillingOperatingPlan.objects.filter(pk=scheduled_plan.get("targetPlanId"), is_active=True).first()
            failure = None
            if target is None:
                failure = {"reasonCode": "target_plan_unavailable", "at": now.isoformat()}
            else:
                active_rows = list(
                    BillingSubscriptionProduct.objects.select_related("product")
                    .filter(subscription=subscription)
                    .filter(
                        Q(status=BillingSubscriptionProductStatus.ACTIVE)
                        | Q(
                            status=BillingSubscriptionProductStatus.SCHEDULED_REMOVAL,
                            removal_effective_at__gt=now,
                        )
                    )
                )
                active_product_ids = [row.product_id for row in active_rows]
                allowed_ids = set(
                    target.product_options.filter(
                        product_id__in=active_product_ids, is_available=True
                    ).values_list("product_id", flat=True)
                )
                unsupported = sorted(
                    row.product.code for row in active_rows if row.product_id not in allowed_ids
                )
                capacity = subscription_capacity_snapshot(subscription=subscription)
                if unsupported:
                    failure = {
                        "reasonCode": "target_plan_product_incompatible",
                        "at": now.isoformat(),
                        "products": unsupported,
                    }
                elif target.business_limit is not None and capacity.used_businesses > target.business_limit:
                    failure = {
                        "reasonCode": "business_capacity_exceeded",
                        "at": now.isoformat(),
                        "usedBusinesses": capacity.used_businesses,
                        "targetBusinessLimit": target.business_limit,
                    }
                else:
                    prospective = prospective_storage_entitlement_bytes(
                        subscription=subscription,
                        plan_storage_contribution_bytes=int(target.storage_contribution_bytes),
                        at=now,
                    )
                    check = assert_reduction_fits_current_usage(
                        subscription=subscription, prospective_entitlement_bytes=prospective
                    )
                    if not check["allowed"]:
                        failure = {
                            "reasonCode": check.get("reasonCode"),
                            "at": now.isoformat(),
                            "usedBytes": check.get("usedBytes"),
                            "prospectiveEntitlementBytes": check.get("prospectiveEntitlementBytes"),
                        }
            metadata.pop("scheduled_plan_change", None)
            if failure is not None:
                metadata["last_scheduled_plan_failure"] = failure
                changed = True
            else:
                subscription.plan = target
                for row in BillingSubscriptionProduct.objects.select_for_update().select_related("product").filter(subscription=subscription):
                    row.storage_contribution_bytes = (
                        target.storage_contribution_bytes if row.product.storage_contribution_enabled else 0
                    )
                    row.revision += 1
                    row.save(update_fields=["storage_contribution_bytes", "revision", "updated_at"])
                changed = True

    if changed:
        subscription.metadata = metadata
        subscription.revision += 1
        subscription.full_clean()
        subscription.save(update_fields=["status", "plan", "cancel_at_period_end", "grace_until", "metadata", "revision", "updated_at"])
        append_billing_audit_event(
            billing_account=subscription.billing_account,
            actor=None,
            action="subscription.lifecycle_advanced",
            reason="Scheduled Billing lifecycle maintenance applied authoritative effective-date rules.",
            old_state=old,
            new_state=subscription_state(subscription),
            subscription=subscription,
            source=BillingAuditSource.SYSTEM,
        )
    return changed


def advance_all_subscription_lifecycles(*, limit=500) -> dict[str, int]:
    ids = list(
        BillingAccountSubscription.objects.filter(status__in=BillingAccountSubscription.OPEN_STATES)
        .order_by("current_period_end", "created_at")
        .values_list("pk", flat=True)[: max(min(int(limit), 2000), 1)]
    )
    changed = 0
    for subscription_id in ids:
        if advance_subscription_lifecycle(subscription_id):
            changed += 1
    now = timezone.now()
    expired = BillingPaymentCheckout.objects.filter(
        status__in=[BillingCheckoutStatus.CREATED, BillingCheckoutStatus.AWAITING_PAYMENT],
        expires_at__lte=now,
    ).update(status=BillingCheckoutStatus.EXPIRED, failure_code="checkout_expired", failure_message="Authoritative checkout quote expired before payment confirmation.", updated_at=now)
    return {"scanned": len(ids), "changed": changed, "expiredCheckouts": int(expired)}
