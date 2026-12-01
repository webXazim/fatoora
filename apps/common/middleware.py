from __future__ import annotations

import re
import uuid

REQUEST_ID_PATTERN = re.compile(r"^[A-Za-z0-9._:-]{1,200}$")


class RequestIDMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        incoming = str(request.headers.get("X-Request-ID") or "").strip()
        if REQUEST_ID_PATTERN.match(incoming):
            request_id = incoming
        else:
            request_id = str(uuid.uuid4())

        request.request_id = request_id
        response = self.get_response(request)
        response["X-Request-ID"] = request_id
        return response


class SecurityHeadersMiddleware:
    """Add conservative browser security headers for the SPA/API surface.

    Django's built-in SecurityMiddleware covers HSTS, referrer policy, content
    sniffing, and SSL redirects. This middleware adds the headers that Django
    does not manage directly and keeps them environment-configurable so local
    development remains smooth.
    """

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        from django.conf import settings

        response = self.get_response(request)
        if request.path.startswith(("/api/v1/auth/", "/api/v1/users/me/", "/accounts/")):
            response["Cache-Control"] = "no-store, private"
            response["Referrer-Policy"] = "no-referrer"
        if not getattr(settings, "DOCGEN_SECURITY_HEADERS_ENABLED", False):
            return response

        csp = str(getattr(settings, "DOCGEN_CONTENT_SECURITY_POLICY", "") or "").strip()
        if csp and "Content-Security-Policy" not in response:
            response["Content-Security-Policy"] = csp

        permissions_policy = str(getattr(settings, "DOCGEN_PERMISSIONS_POLICY", "") or "").strip()
        if permissions_policy and "Permissions-Policy" not in response:
            response["Permissions-Policy"] = permissions_policy

        coep = str(getattr(settings, "DOCGEN_CROSS_ORIGIN_EMBEDDER_POLICY", "") or "").strip()
        if coep and "Cross-Origin-Embedder-Policy" not in response:
            response["Cross-Origin-Embedder-Policy"] = coep

        if "Cross-Origin-Resource-Policy" not in response:
            response["Cross-Origin-Resource-Policy"] = "same-origin"

        return response
