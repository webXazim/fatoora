from __future__ import annotations

from django.http import HttpResponse
from rest_framework import permissions, status
from rest_framework.decorators import api_view, permission_classes
from rest_framework.exceptions import ValidationError
from rest_framework.response import Response

from apps.audits.query import (
    audit_csv,
    business_events_queryset,
    parse_audit_query,
    serialize_event,
)
from apps.audits.services import AuditService
from apps.business_access.services import require_business_owner_or_staff, resolve_access_business


def _page_params(request):
    try:
        page = max(1, int(request.query_params.get("page", 1)))
        page_size = int(request.query_params.get("pageSize", 25))
    except (TypeError, ValueError) as exc:
        raise ValidationError({"pagination": "page and pageSize must be integers."}) from exc
    if page_size not in {25, 50, 100}:
        raise ValidationError({"pageSize": "Use 25, 50 or 100 rows per page."})
    return page, page_size


def _paginate(qs, *, page, page_size, inventory):
    total = qs.count()
    page_count = max(1, (total + page_size - 1) // page_size)
    page = min(page, page_count)
    start = (page - 1) * page_size
    rows = list(qs[start:start + page_size])
    return {
        "results": [serialize_event(row, inventory=False) for row in rows],
        "page": page,
        "pageSize": page_size,
        "total": total,
        "pageCount": page_count,
    }






@api_view(["GET"])
@permission_classes([permissions.IsAuthenticated])
def business_audit(request):
    business = resolve_access_business(request)
    require_business_owner_or_staff(user=request.user, business=business)
    try:
        query = parse_audit_query(request.query_params, inventory=False)
    except ValueError as exc:
        raise ValidationError({"filters": str(exc)}) from exc
    page, page_size = _page_params(request)
    governance_only = str(request.query_params.get("governanceOnly", "")).strip().lower() in {"1", "true", "yes"}
    payload = _paginate(business_events_queryset(business=business, query=query, governance_only=governance_only), page=page, page_size=page_size, inventory=False)
    payload["business"] = {"id": str(business.id), "name": business.name}
    return Response(payload)








def _audit_export(request):
    business = resolve_access_business(request)
    try:
        query = parse_audit_query(request.query_params, inventory=False)
    except ValueError as exc:
        raise ValidationError({"filters": str(exc)}) from exc
    require_business_owner_or_staff(user=request.user, business=business)
    qs = business_events_queryset(business=business, query=query)
    count = qs.count()
    if count > 50000:
        return Response({"detail": "Audit exports are limited to 50,000 events. Narrow the filters and try again.", "code": "audit_export_too_large"}, status=status.HTTP_409_CONFLICT)
    rows = list(qs[:50000])
    content = audit_csv(rows, inventory=False)
    AuditService.log(
        actor=request.user, action="business.audit.exported", target_type="BusinessAuditExport", target_id=str(business.id),
        payload={"business_id": str(business.id), "row_count": count, "export_type": "CSV", "filters": {k: request.query_params.get(k) for k in request.query_params.keys()}}, request=request,
    )
    response = HttpResponse(content, content_type="text/csv; charset=utf-8")
    response["Content-Disposition"] = 'attachment; filename="business-audit.csv"'
    response["X-Audit-Export-Rows"] = str(count)
    response["Cache-Control"] = "no-store"
    response["X-Content-Type-Options"] = "nosniff"
    return response


@api_view(["GET"])
@permission_classes([permissions.IsAuthenticated])
def business_audit_export(request):
    return _audit_export(request)
