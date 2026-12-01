from __future__ import annotations

from django.core.exceptions import ValidationError as DjangoValidationError
from rest_framework import permissions, status
from rest_framework.decorators import api_view, permission_classes
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.response import Response

from apps.billing.storage_usage import usage_storage_snapshot
from apps.business_access.services import resolve_access_business


def _selected_owned_business(request):
    try:
        business = resolve_access_business(request)
    except (PermissionDenied, ValidationError):
        return None
    return business if business.owner_id == request.user.pk else None


@api_view(["GET"])
@permission_classes([permissions.IsAuthenticated])
def billing_usage_storage(request):
    business = _selected_owned_business(request)
    try:
        payload = usage_storage_snapshot(user=request.user, selected_business=business, refresh=True)
    except DjangoValidationError as exc:
        if hasattr(exc, "message_dict"):
            raise ValidationError(exc.message_dict) from exc
        raise ValidationError({"detail": exc.messages}) from exc
    return Response(payload, status=status.HTTP_200_OK)
