from __future__ import annotations

import hashlib
import hmac
import time
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from typing import Any
from urllib.parse import urlencode, urlparse

import requests
from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone

from .billing_records import record_payment
from .models import (
    BillingAuditSource,
    BillingCheckoutStatus,
    BillingInvoice,
    BillingInvoiceStatus,
    BillingPayment,
    BillingPaymentCheckout,
    BillingPaymentStatus,
)
from .payment_provider import _apply_checkout_change


def _configured() -> None:
    missing = [
        name
        for name in ("BILLING_PAYPAL_CLIENT_ID", "BILLING_PAYPAL_CLIENT_SECRET", "BILLING_PAYPAL_STATE_SECRET")
        if not str(getattr(settings, name, "") or "").strip()
    ]
    if missing:
        raise ValidationError({"paypal": f"PayPal checkout is not configured ({', '.join(missing)})."})
    base = str(getattr(settings, "BILLING_PAYPAL_API_BASE_URL", "") or "").rstrip("/")
    if bool(getattr(settings, "BILLING_PAYPAL_EXPECT_LIVE", False)) and base != "https://api-m.paypal.com":
        raise ValidationError({"paypal": "Live PayPal mode requires the production PayPal API."})


def _money(value: Decimal) -> str:
    return f"{Decimal(value):.2f}"


def _api(method: str, path: str, *, token: str | None = None, json: dict | None = None, request_id: str = "") -> dict:
    _configured()
    base = str(getattr(settings, "BILLING_PAYPAL_API_BASE_URL", "https://api-m.sandbox.paypal.com")).rstrip("/")
    headers = {"Accept": "application/json"}
    auth = None
    data = None
    if token:
        headers["Authorization"] = f"Bearer {token}"
        headers["Content-Type"] = "application/json"
        if request_id:
            headers["PayPal-Request-Id"] = request_id[:108]
    else:
        auth = (settings.BILLING_PAYPAL_CLIENT_ID, settings.BILLING_PAYPAL_CLIENT_SECRET)
        data = {"grant_type": "client_credentials"}
    try:
        response = requests.request(
            method,
            f"{base}{path}",
            headers=headers,
            auth=auth,
            data=data,
            json=json,
            timeout=max(int(getattr(settings, "BILLING_PAYPAL_TIMEOUT_SECONDS", 15)), 3),
        )
        payload = response.json() if response.content else {}
    except (requests.RequestException, ValueError) as exc:
        raise ValidationError({"paypal": "PayPal could not be reached safely. Please try again."}) from exc
    if response.status_code >= 400:
        raise ValidationError({"paypal": "PayPal rejected the payment request. No access was activated."})
    if not isinstance(payload, dict):
        raise ValidationError({"paypal": "PayPal returned an invalid response."})
    return payload


def _access_token() -> str:
    payload = _api("POST", "/v1/oauth2/token")
    token = str(payload.get("access_token") or "")
    if not token:
        raise ValidationError({"paypal": "PayPal authentication did not return an access token."})
    return token


def _state(checkout_id: str, expires: int) -> str:
    secret = str(getattr(settings, "BILLING_PAYPAL_STATE_SECRET", "") or "").encode()
    return hmac.new(secret, f"{checkout_id}:{expires}".encode(), hashlib.sha256).hexdigest()


def verify_return_state(*, checkout_id: str, expires: str, signature: str) -> None:
    try:
        expiry = int(expires)
    except (TypeError, ValueError) as exc:
        raise ValidationError({"paypal": "PayPal return state is invalid."}) from exc
    if expiry < int(time.time()) or not hmac.compare_digest(_state(checkout_id, expiry), str(signature or "")):
        raise ValidationError({"paypal": "PayPal return state is invalid or expired."})


def _checkout_invoice_for_owner(*, invoice_id, user) -> tuple[BillingPaymentCheckout, BillingInvoice]:
    invoice = BillingInvoice.objects.filter(pk=invoice_id, billing_account__owner=user).first()
    if invoice is None:
        raise ValidationError({"invoice": "Invoice was not found for this Billing account."})
    if invoice.status != BillingInvoiceStatus.PENDING:
        raise ValidationError({"invoice": "Only a pending invoice can be paid."})
    checkout = BillingPaymentCheckout.objects.filter(pk=invoice.provider_reference, billing_account=invoice.billing_account).first()
    if checkout is None or checkout.provider != "invoice":
        raise ValidationError({"invoice": "Invoice is not linked to an active customer order."})
    if checkout.status not in {BillingCheckoutStatus.CREATED, BillingCheckoutStatus.AWAITING_PAYMENT}:
        raise ValidationError({"invoice": "The linked customer order cannot accept payment."})
    if checkout.expires_at <= timezone.now():
        raise ValidationError({"invoice": "This invoice has expired. Create a new order."})
    if checkout.total != invoice.total or checkout.currency != invoice.currency:
        raise ValidationError({"invoice": "Invoice and order totals do not match."})
    return checkout, invoice


def create_invoice_order(*, invoice_id, user) -> dict[str, Any]:
    if "paypal" not in set(getattr(settings, "BILLING_INVOICE_PAYMENT_METHODS", ())):
        raise ValidationError({"paypal": "PayPal invoice payment is not enabled."})
    checkout, invoice = _checkout_invoice_for_owner(invoice_id=invoice_id, user=user)
    expiry = min(int(checkout.expires_at.timestamp()), int(time.time()) + 3600)
    query = urlencode({"checkout_id": str(checkout.pk), "expires": expiry, "signature": _state(str(checkout.pk), expiry)})
    public = str(getattr(settings, "DOCGEN_PUBLIC_BASE_URL", "") or "").rstrip("/")
    frontend = str(getattr(settings, "DOCGEN_FRONTEND_BASE_URL", "") or "").rstrip("/")
    payload = _api(
        "POST",
        "/v2/checkout/orders",
        token=_access_token(),
        request_id=f"invoice-{checkout.pk}",
        json={
            "intent": "CAPTURE",
            "purchase_units": [{
                "reference_id": str(checkout.pk),
                "custom_id": str(checkout.pk),
                "invoice_id": invoice.invoice_number,
                "description": invoice.products_summary[:127],
                "amount": {"currency_code": invoice.currency, "value": _money(invoice.total)},
            }],
            "application_context": {
                "brand_name": "CS Fatoora",
                "user_action": "PAY_NOW",
                "return_url": f"{public}/api/v1/billing/paypal/return/?{query}",
                "cancel_url": f"{frontend}/billing?paypal=cancelled",
            },
        },
    )
    order_id = str(payload.get("id") or "")
    approval_url = next((str(link.get("href")) for link in payload.get("links", []) if link.get("rel") == "approve"), "")
    parsed_approval = urlparse(approval_url)
    approval_host = (parsed_approval.hostname or "").lower()
    if not order_id or parsed_approval.scheme != "https" or not (approval_host == "paypal.com" or approval_host.endswith(".paypal.com")):
        raise ValidationError({"paypal": "PayPal did not return a hosted approval page."})
    with transaction.atomic():
        locked = BillingPaymentCheckout.objects.select_for_update().get(pk=checkout.pk)
        if locked.provider_checkout_id and locked.provider_checkout_id != order_id:
            raise ValidationError({"paypal": "A different PayPal order is already linked to this invoice."})
        locked.provider_checkout_id = order_id
        locked.metadata = {**(locked.metadata or {}), "paypal_order_id": order_id}
        locked.revision += 1
        locked.save(update_fields=["provider_checkout_id", "metadata", "revision", "updated_at"])
    return {"invoiceId": str(invoice.pk), "invoiceNumber": invoice.invoice_number, "amount": _money(invoice.total), "currency": invoice.currency, "approvalUrl": approval_url}


def _validated_capture(payload: dict, checkout: BillingPaymentCheckout, invoice: BillingInvoice) -> tuple[str, datetime]:
    units = payload.get("purchase_units") or []
    if len(units) != 1:
        raise ValidationError({"paypal": "PayPal order structure did not match this invoice."})
    unit = units[0]
    if str(unit.get("custom_id") or unit.get("reference_id") or "") != str(checkout.pk) or str(unit.get("invoice_id") or "") != invoice.invoice_number:
        raise ValidationError({"paypal": "PayPal order identity did not match this invoice."})
    captures = (unit.get("payments") or {}).get("captures") or []
    completed = [row for row in captures if row.get("status") == "COMPLETED"]
    if len(completed) != 1:
        raise ValidationError({"paypal": "PayPal has not confirmed one completed capture for this invoice."})
    capture = completed[0]
    amount = capture.get("amount") or {}
    if str(amount.get("currency_code") or "").upper() != invoice.currency or str(amount.get("value") or "") != _money(invoice.total):
        raise ValidationError({"paypal": "PayPal captured amount or currency did not match the invoice."})
    captured_at = timezone.now()
    raw_time = str(capture.get("create_time") or "")
    if raw_time:
        try:
            captured_at = datetime.fromisoformat(raw_time.replace("Z", "+00:00"))
        except ValueError:
            pass
    return str(capture.get("id") or ""), captured_at


@dataclass(frozen=True)
class _PayPalConfirmation:
    provider_event_id: str
    event_type: str
    occurred_at: datetime


def capture_invoice_order(*, checkout_id: str, order_id: str) -> dict[str, Any]:
    checkout = BillingPaymentCheckout.objects.filter(pk=checkout_id).first()
    if checkout is None or checkout.provider != "invoice" or checkout.provider_checkout_id != order_id:
        raise ValidationError({"paypal": "PayPal order is not linked to this invoice."})
    invoice = BillingInvoice.objects.filter(pk=(checkout.metadata or {}).get("invoice_id"), billing_account=checkout.billing_account).first()
    if invoice is None:
        raise ValidationError({"invoice": "The retained invoice could not be found."})
    if checkout.status == BillingCheckoutStatus.APPLIED:
        payment = BillingPayment.objects.filter(invoice=invoice, provider="paypal").order_by("-paid_at").first()
        return {"invoiceId": str(invoice.pk), "paymentId": str(payment.pk) if payment else None, "applied": True}
    token = _access_token()
    try:
        payload = _api("POST", f"/v2/checkout/orders/{order_id}/capture", token=token, request_id=f"capture-{checkout.pk}", json={})
    except ValidationError:
        payload = _api("GET", f"/v2/checkout/orders/{order_id}", token=token)
    capture_id, captured_at = _validated_capture(payload, checkout, invoice)
    if not capture_id:
        raise ValidationError({"paypal": "PayPal capture has no transaction reference."})
    with transaction.atomic():
        checkout = BillingPaymentCheckout.objects.select_for_update().get(pk=checkout.pk)
        invoice = BillingInvoice.objects.select_for_update().get(pk=invoice.pk)
        if checkout.status == BillingCheckoutStatus.APPLIED:
            payment = BillingPayment.objects.filter(invoice=invoice, provider="paypal").order_by("-paid_at").first()
            return {"invoiceId": str(invoice.pk), "paymentId": str(payment.pk) if payment else None, "applied": True}
        payment = BillingPayment.objects.filter(provider="paypal", provider_payment_id=capture_id).first()
        if payment is None:
            payment = record_payment(
                billing_account=checkout.billing_account,
                invoice=invoice,
                reference=f"PAYPAL-{capture_id}"[:100],
                amount=invoice.total,
                currency=invoice.currency,
                status=BillingPaymentStatus.SUCCEEDED,
                provider="paypal",
                provider_payment_id=capture_id,
                paid_at=captured_at,
                source=BillingAuditSource.API,
                reason=f"Verified PayPal capture for invoice {invoice.invoice_number}",
            )
        checkout.status = BillingCheckoutStatus.PAYMENT_CONFIRMED
        checkout.paid_at = captured_at
        checkout.metadata = {**(checkout.metadata or {}), "payment_method": "paypal", "payment_reference": capture_id}
        checkout.revision += 1
        checkout.save(update_fields=["status", "paid_at", "metadata", "revision", "updated_at"])
        applied = _apply_checkout_change(
            checkout=checkout,
            event=_PayPalConfirmation(f"paypal:{capture_id}", "PAYMENT.CAPTURE.COMPLETED", captured_at),
            audit_source=BillingAuditSource.API,
            confirmation_label="Verified PayPal invoice capture",
            created_via="paypal_invoice_payment",
        )
    return {"invoiceId": str(invoice.pk), "paymentId": str(payment.pk), "applied": applied}
