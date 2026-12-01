"""HTTP kill switch for optional sister-service sign-in; keep native auth available."""
from django.conf import settings
from django.http import JsonResponse


class CrossServiceLoginMiddleware:
    prefixes = ("/o", "/oauth", "/api/v1/accounts/federation", "/api/v1/auth/federation", "/api/v1/federation")

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        path = request.path_info.rstrip("/")
        blocked = any(path == prefix or path.startswith(prefix + "/") for prefix in self.prefixes)
        if getattr(settings, "CROSS_SERVICE_LOGIN_ENABLED", False) or not blocked:
            return self.get_response(request)
        if path.endswith("/status"):
            payload, status = {"enabled": False, "session_account_url": "", "providers": {}}, 200
        elif path.endswith("/session-account"):
            payload, status = {"signed_in": False}, 200
        else:
            payload, status = {"detail": "Cross-service sign-in is currently unavailable.", "code": "cross_service_login_disabled"}, 503
        response = JsonResponse(payload, status=status)
        response["Cache-Control"] = "no-store, private"
        return response
