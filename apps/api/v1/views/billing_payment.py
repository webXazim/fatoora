from __future__ import annotations

from django.core.exceptions import ValidationError as DjangoValidationError
from rest_framework import permissions, status
from rest_framework.decorators import api_view, permission_classes
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.response import Response

from apps.billing.payment_billing import payment_billing_snapshot, update_billing_profile_api
from apps.business_access.services import resolve_access_business


def _selected_owned_business(request):
    try:
        business = resolve_access_business(request)
    except (PermissionDenied, ValidationError):
        return None
    return business if business.owner_id == request.user.pk else None


def _raise_validation(exc: DjangoValidationError):
    if hasattr(exc, "message_dict"):
        raise ValidationError(exc.message_dict) from exc
    raise ValidationError({"detail": exc.messages}) from exc


@api_view(["GET"])
@permission_classes([permissions.IsAuthenticated])
def billing_payment_billing(request):
    business = _selected_owned_business(request)
    try:
        payload = payment_billing_snapshot(user=request.user, selected_business=business)
    except DjangoValidationError as exc:
        _raise_validation(exc)
    return Response(payload, status=status.HTTP_200_OK)


@api_view(["POST"])
@permission_classes([permissions.IsAuthenticated])
def billing_profile_update(request):
    try:
        revision = int(request.data.get("revision"))
    except (TypeError, ValueError):
        raise ValidationError({"revision": "Current Billing profile revision is required."})
    idempotency_key = str(request.headers.get("Idempotency-Key") or "").strip()
    request_id = str(request.headers.get("X-Request-ID") or "").strip()[:160]
    try:
        payload = update_billing_profile_api(
            user=request.user,
            data=request.data,
            expected_revision=revision,
            idempotency_key=idempotency_key,
            request_id=request_id,
        )
    except DjangoValidationError as exc:
        _raise_validation(exc)
    return Response(payload, status=status.HTTP_200_OK)
