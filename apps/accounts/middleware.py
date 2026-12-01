from urllib.parse import urlencode
from django.http import HttpResponseForbidden, HttpResponseRedirect
from .services import has_verified_mfa_session
from django.conf import settings


class AccountMfaSessionMiddleware:
    """Django admin and OAuth consent must honor an enabled account factor too."""
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        user = getattr(request, "user", None)
        if user and user.is_authenticated:
            user._cs_cookie_factor_sid = getattr(request, "session", {}).get("account_mfa_sid")
        if request.path.startswith(("/admin/", "/o/authorize")) and user and user.is_authenticated and getattr(settings, "DOCGEN_REQUIRE_EMAIL_VERIFICATION", False) and not user.is_email_verified:
            if request.method != "GET":
                return HttpResponseForbidden("Verify your account email before continuing.")
            return HttpResponseRedirect("/verify-email?" + urlencode({"email": user.email}))
        if request.path.startswith(("/admin/", "/o/authorize")) and user and user.is_authenticated and user.two_factor_enabled:
            if not has_verified_mfa_session(request, user):
                if request.method != "GET":
                    return HttpResponseForbidden("Complete local account verification before continuing.")
                return HttpResponseRedirect("/login?" + urlencode({"next": request.get_full_path()}))
        return self.get_response(request)
