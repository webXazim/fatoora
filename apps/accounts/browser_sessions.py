"""Keep cookie discovery bound to the app's existing, validated token session."""
from urllib.parse import urlsplit

from django.conf import settings
from django.contrib.auth import login


def may_restore_on_refresh(request):
    # A cross-site HTML form must not turn an attacker's refresh token into a
    # signed-in victim browser. Native clients may refresh without creating cookies.
    if request is None or request.content_type != "application/json":
        return False
    if request.headers.get("Sec-Fetch-Site") == "cross-site":
        return False
    origin = request.headers.get("Origin")
    if not origin:
        return True
    frontend = getattr(settings, "FRONTEND_BASE_URL", "") or getattr(settings, "DOCGEN_FRONTEND_BASE_URL", "")
    allowed = set()
    for value in (frontend, request.build_absolute_uri("/")):
        parsed = urlsplit(value)
        if parsed.scheme and parsed.netloc:
            allowed.add(f"{parsed.scheme}://{parsed.netloc}")
    return origin in allowed


def establish_browser_session(request, user, session_id, expires_at):
    cookie = request.session
    # Preserve an already matching cookie; don't rotate CSRF on every app focus.
    if (
        str(cookie.get("_auth_user_id")) != str(user.pk)
        or cookie.get("_auth_user_hash") != user.get_session_auth_hash()
        or cookie.get("account_mfa_sid") != str(session_id)
    ):
        login(request, user, backend="django.contrib.auth.backends.ModelBackend")
        cookie["account_mfa_sid"] = str(session_id)
    cookie.set_expiry(expires_at)
