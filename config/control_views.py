from __future__ import annotations

from django.db import connection
from django.http import JsonResponse


def control_health(request):
    """Private container health endpoint for the Django control plane."""
    try:
        with connection.cursor() as cursor:
            cursor.execute("SELECT 1")
            cursor.fetchone()
    except Exception:
        return JsonResponse({"status": "unavailable", "service": "django-control"}, status=503)
    return JsonResponse({"status": "ok", "service": "django-control"})
