from __future__ import annotations

from rest_framework.response import Response


def _resolve_request_id(request) -> str | None:
    return getattr(request, "request_id", None)


def success_response(data=None, message: str = "OK", status_code: int = 200, *, request=None, meta: dict | None = None):
    payload = {"success": True, "message": message, "data": data}
    request_id = _resolve_request_id(request)
    if request_id:
        payload["request_id"] = request_id
    if meta:
        payload["meta"] = meta
    return Response(payload, status=status_code)


def error_response(message: str = "Error", errors=None, status_code: int = 400, *, request=None, meta: dict | None = None):
    payload = {"success": False, "message": message, "errors": errors or {}}
    request_id = _resolve_request_id(request)
    if request_id:
        payload["request_id"] = request_id
    if meta:
        payload["meta"] = meta
    return Response(payload, status=status_code)
