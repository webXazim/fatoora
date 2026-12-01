from __future__ import annotations

from django.core.exceptions import ValidationError as DjangoValidationError
from django.views.decorators.csrf import csrf_exempt
from django.conf import settings
from django.utils import timezone
from rest_framework import permissions, status
from rest_framework.decorators import api_view, permission_classes
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.response import Response

from apps.billing.models import BillingPaymentCheckout, BillingProviderWebhookStatus
from apps.billing.moyasar import normalize_webhook as normalize_moyasar_webhook, verify_webhook as verify_moyasar_webhook
from apps.billing.payment_provider import (
    accept_provider_webhook,
    confirm_invoice_checkout_payment,
    payment_method_handoff,
    prepare_paid_change_checkout,
    process_provider_event,
    retain_normalized_provider_event,
)


def _validation(exc: DjangoValidationError):
    if hasattr(exc, "message_dict"):
        raise ValidationError(exc.message_dict) from exc
    raise ValidationError({"detail": exc.messages}) from exc


def _checkout_payload(row: BillingPaymentCheckout) -> dict:
    invoice_id = str((row.metadata or {}).get("invoice_id") or "").strip()
    return {
        "id": str(row.pk),
        "status": row.status,
        "provider": row.provider or None,
        "amountExVat": str(row.amount_ex_vat),
        "vatAmount": str(row.vat_amount),
        "total": str(row.total),
        "currency": row.currency,
        "expiresAt": row.expires_at.isoformat(),
        "paidAt": row.paid_at.isoformat() if row.paid_at else None,
        "appliedAt": row.applied_at.isoformat() if row.applied_at else None,
        "failureCode": row.failure_code or None,
        "failureMessage": row.failure_message or None,
        "revision": int(row.revision),
        "invoiceId": invoice_id or None,
        "invoiceNumber": str((row.metadata or {}).get("invoice_number") or "") or None,
        "paymentMethods": list(getattr(settings, "BILLING_INVOICE_PAYMENT_METHODS", ())) if row.provider == "invoice" else [],
        "bankTransferInstructions": str(getattr(settings, "BILLING_BANK_TRANSFER_INSTRUCTIONS", "") or "") if row.provider == "invoice" else "",
        "paypalCheckoutEnabled": row.provider == "invoice" and "paypal" in set(getattr(settings, "BILLING_INVOICE_PAYMENT_METHODS", ())),
    }


@api_view(["POST"])
@permission_classes([permissions.IsAuthenticated])
def billing_checkout_prepare(request):
    mutation_id = str(request.data.get("mutationId") or "").strip()
    provider = str(request.data.get("provider") or "").strip() or None
    if not mutation_id:
        raise ValidationError({"mutationId": "Payment-required Billing mutation id is required."})
    try:
        payload = prepare_paid_change_checkout(user=request.user, mutation_id=mutation_id, provider=provider)
    except DjangoValidationError as exc:
        _validation(exc)
    return Response(payload, status=status.HTTP_200_OK)


@api_view(["GET"])
@permission_classes([permissions.IsAuthenticated])
def billing_checkout_status(request, checkout_id):
    row = BillingPaymentCheckout.objects.select_related("billing_account").filter(pk=checkout_id, billing_account__owner=request.user).first()
    if row is None:
        raise ValidationError({"checkout": "Billing checkout was not found for this account."})
    return Response(_checkout_payload(row), status=status.HTTP_200_OK)


@api_view(["POST"])
@permission_classes([permissions.IsAuthenticated])
def billing_checkout_confirm_invoice_payment(request, checkout_id):
    if not request.user.is_superuser:
        raise PermissionDenied("Only a platform superuser may confirm an offline invoice payment.")
    try:
        payload = confirm_invoice_checkout_payment(
            checkout_id=checkout_id,
            payment_method=request.data.get("paymentMethod"),
            payment_reference=request.data.get("paymentReference"),
            actor=request.user,
            reason=request.data.get("reason"),
        )
    except DjangoValidationError as exc:
        _validation(exc)
    return Response(payload, status=status.HTTP_200_OK)


@api_view(["POST"])
@permission_classes([permissions.IsAuthenticated])
def billing_payment_method_handoff(request):
    provider = str(request.data.get("provider") or "").strip() or None
    try:
        payload = payment_method_handoff(user=request.user, provider=provider)
    except DjangoValidationError as exc:
        _validation(exc)
    return Response(payload, status=status.HTTP_200_OK)


@csrf_exempt
@api_view(["POST"])
@permission_classes([permissions.AllowAny])
def billing_provider_webhook(request, provider: str):
    raw_body = bytes(request.body or b"")
    try:
        if str(provider or "").strip().lower() == "moyasar":
            decoded, payload_sha256, signature_sha256 = verify_moyasar_webhook(raw_body)
            normalized = normalize_moyasar_webhook(decoded)
            if normalized is None:
                normalized = {
                    "id": str(decoded.get("id") or payload_sha256)[:200],
                    "type": f"moyasar.{str(decoded.get('type') or 'unknown').lower()}"[:100],
                    "occurredAt": str(decoded.get("created_at") or timezone.now().isoformat()),
                    "data": {},
                }
            event, duplicate = retain_normalized_provider_event(
                provider="moyasar", payload=normalized, payload_sha256=payload_sha256,
                signature_sha256=signature_sha256, metadata={"source": "moyasar-webhook"},
            )
            # Moyasar requires a quick 2xx. Heavy Billing effects are processed by the maintenance worker.
            return Response({
                "accepted": True, "duplicate": duplicate, "eventId": str(event.pk),
                "providerEventId": event.provider_event_id, "status": event.status,
            }, status=status.HTTP_202_ACCEPTED)
        timestamp_header = str(request.headers.get("X-Billing-Timestamp") or "")
        signature_header = str(request.headers.get("X-Billing-Signature") or "")
        event, duplicate = accept_provider_webhook(
            provider=provider, raw_body=raw_body, timestamp_header=timestamp_header, signature_header=signature_header,
        )
        if not duplicate or event.status in {BillingProviderWebhookStatus.RECEIVED, BillingProviderWebhookStatus.RETRY}:
            event = process_provider_event(event.pk)
    except DjangoValidationError as exc:
        _validation(exc)
    code = status.HTTP_202_ACCEPTED if event.status in {BillingProviderWebhookStatus.RETRY, BillingProviderWebhookStatus.DEAD_LETTER} else status.HTTP_200_OK
    return Response({
        "accepted": True, "duplicate": duplicate, "eventId": str(event.pk),
        "providerEventId": event.provider_event_id, "status": event.status, "attemptCount": event.attempt_count,
    }, status=code)
