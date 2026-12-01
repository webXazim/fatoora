from __future__ import annotations

from urllib.parse import urlencode

from django.conf import settings
from django.core.exceptions import ValidationError as DjangoValidationError
from django.http import HttpResponseRedirect
from rest_framework import permissions, status
from rest_framework.decorators import api_view, permission_classes
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.response import Response

from apps.billing.paypal import capture_invoice_order, create_invoice_order, verify_return_state
from apps.business_access.services import resolve_access_business


def _validation(exc: DjangoValidationError):
    if hasattr(exc, "message_dict"):
        raise ValidationError(exc.message_dict) from exc
    raise ValidationError({"detail": exc.messages}) from exc


@api_view(["POST"])
@permission_classes([permissions.IsAuthenticated])
def paypal_invoice_order(request, invoice_id):
    business = resolve_access_business(request)
    if business.owner_id != request.user.pk:
        raise PermissionDenied("Billing account administration is restricted to the business owner.")
    try:
        payload = create_invoice_order(invoice_id=invoice_id, user=request.user)
    except DjangoValidationError as exc:
        _validation(exc)
    return Response(payload, status=status.HTTP_200_OK)


@api_view(["GET"])
@permission_classes([permissions.AllowAny])
def paypal_invoice_return(request):
    frontend = str(getattr(settings, "DOCGEN_FRONTEND_BASE_URL", "") or "").rstrip("/")
    checkout_id = str(request.query_params.get("checkout_id") or "")
    order_id = str(request.query_params.get("token") or "")
    try:
        verify_return_state(
            checkout_id=checkout_id,
            expires=str(request.query_params.get("expires") or ""),
            signature=str(request.query_params.get("signature") or ""),
        )
        result = capture_invoice_order(checkout_id=checkout_id, order_id=order_id)
        outcome = "success" if result["applied"] else "review"
    except DjangoValidationError:
        outcome = "error"
    return HttpResponseRedirect(f"{frontend}/billing?{urlencode({'paypal': outcome})}")
