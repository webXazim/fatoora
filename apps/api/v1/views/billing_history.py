from __future__ import annotations

from django.core.exceptions import ValidationError as DjangoValidationError
from django.http import FileResponse, HttpResponse
from rest_framework import permissions, status
from rest_framework.decorators import api_view, permission_classes
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.response import Response

from apps.billing.billing_records import (
    billing_history_snapshot,
    email_record_copy,
    history_csv_bytes,
    record_download,
)
from apps.business_access.services import resolve_access_business


def _selected_owned_business(request):
    try:
        business = resolve_access_business(request)
    except (PermissionDenied, ValidationError):
        return None
    return business if business.owner_id == request.user.pk else None


def _validation(exc: DjangoValidationError):
    if hasattr(exc, "message_dict"):
        raise ValidationError(exc.message_dict) from exc
    raise ValidationError({"detail": exc.messages}) from exc


def _filters(request):
    try:
        page = max(int(request.query_params.get("page", 1)), 1)
        page_size = min(max(int(request.query_params.get("pageSize", 50)), 1), 100)
    except (TypeError, ValueError) as exc:
        raise ValidationError({"page": "Page and pageSize must be integers."}) from exc
    return {
        "query": str(request.query_params.get("q") or "").strip(),
        "status_filter": str(request.query_params.get("status") or "").strip(),
        "page": page,
        "page_size": page_size,
    }


@api_view(["GET"])
@permission_classes([permissions.IsAuthenticated])
def billing_history(request):
    business = _selected_owned_business(request)
    try:
        payload = billing_history_snapshot(user=request.user, selected_business=business, **_filters(request))
    except DjangoValidationError as exc:
        _validation(exc)
    return Response(payload, status=status.HTTP_200_OK)


@api_view(["GET"])
@permission_classes([permissions.IsAuthenticated])
def billing_history_export(request):
    business = _selected_owned_business(request)
    filters = _filters(request)
    try:
        payload = history_csv_bytes(
            user=request.user,
            selected_business=business,
            query=filters["query"],
            status_filter=filters["status_filter"],
        )
    except DjangoValidationError as exc:
        _validation(exc)
    response = HttpResponse(payload, content_type="text/csv; charset=utf-8")
    response["Content-Disposition"] = 'attachment; filename="billing-history.csv"'
    response["Cache-Control"] = "private, no-store"
    return response


@api_view(["GET"])
@permission_classes([permissions.IsAuthenticated])
def billing_history_record_download(request, kind: str, record_id):
    try:
        file_obj, filename, fallback = record_download(user=request.user, kind=kind, record_id=record_id)
    except DjangoValidationError as exc:
        _validation(exc)
    if file_obj:
        file_obj.open("rb")
        response = FileResponse(file_obj, as_attachment=True, filename=filename)
    else:
        response = HttpResponse(fallback, content_type="text/csv; charset=utf-8")
        response["Content-Disposition"] = f'attachment; filename="{filename}"'
    response["Cache-Control"] = "private, no-store"
    return response


@api_view(["POST"])
@permission_classes([permissions.IsAuthenticated])
def billing_history_record_email(request, kind: str, record_id):
    try:
        payload = email_record_copy(user=request.user, kind=kind, record_id=record_id)
    except DjangoValidationError as exc:
        _validation(exc)
    return Response(payload, status=status.HTTP_200_OK)
