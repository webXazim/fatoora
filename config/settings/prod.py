from __future__ import annotations

from django.core.exceptions import ImproperlyConfigured

from .base import *
from .base import _get_bool_env

DEBUG = False
if len(os.getenv("AUTH_MFA_ENCRYPTION_KEY", "")) < 32:
    raise ImproperlyConfigured("AUTH_MFA_ENCRYPTION_KEY must be a dedicated production secret of at least 32 characters.")
# The private backend is reachable only through the deployed Nginx ingress.
DOCGEN_TRUSTED_PROXY_HOPS = int(os.getenv("DOCGEN_TRUSTED_PROXY_HOPS", "1"))
DOCGEN_REQUIRE_EMAIL_VERIFICATION = _get_bool_env("DOCGEN_REQUIRE_EMAIL_VERIFICATION", True)
if not DOCGEN_REQUIRE_EMAIL_VERIFICATION:
    raise ImproperlyConfigured("Email verification must remain required in production.")

if SECRET_KEY == "unsafe-dev-secret":
    raise ImproperlyConfigured("SECRET_KEY must be set in production.")

if SECRET_KEY in {"unsafe-dev-secret", "change-me"} or len(SECRET_KEY) < 50:
    raise ImproperlyConfigured("SECRET_KEY must be a strong environment secret in production.")


def _contains_localhost(items: list[str]) -> bool:
    local_markers = ("localhost", "127.0.0.1", "0.0.0.0")
    return any(any(marker in item.lower() for marker in local_markers) for item in items)


def _contains_wildcard(items: list[str]) -> bool:
    return any("*" in str(item) or str(item).strip().startswith(".") for item in items)


if not ALLOWED_HOSTS or _contains_wildcard(ALLOWED_HOSTS) or _contains_localhost(ALLOWED_HOSTS):
    raise ImproperlyConfigured("ALLOWED_HOSTS must contain explicit public production hosts only; wildcard/subdomain patterns are not allowed.")

SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
SECURE_SSL_REDIRECT = _get_bool_env("SECURE_SSL_REDIRECT", True)
SESSION_COOKIE_SECURE = True
CSRF_COOKIE_SECURE = True
SECURE_CONTENT_TYPE_NOSNIFF = True
SECURE_HSTS_SECONDS = int(os.getenv("SECURE_HSTS_SECONDS", "31536000"))
SECURE_HSTS_INCLUDE_SUBDOMAINS = True
SECURE_HSTS_PRELOAD = True
SECURE_REFERRER_POLICY = os.getenv("SECURE_REFERRER_POLICY", "same-origin")
SECURE_CROSS_ORIGIN_OPENER_POLICY = os.getenv(
    "SECURE_CROSS_ORIGIN_OPENER_POLICY",
    "same-origin",
)
X_FRAME_OPTIONS = "DENY"
USE_X_FORWARDED_HOST = _get_bool_env("USE_X_FORWARDED_HOST", True)


DOCGEN_PUBLIC_BASE_URL = os.getenv("DOCGEN_PUBLIC_BASE_URL", DOCGEN_PUBLIC_BASE_URL).strip().rstrip("/")
DOCGEN_FRONTEND_BASE_URL = os.getenv("DOCGEN_FRONTEND_BASE_URL", DOCGEN_PUBLIC_BASE_URL).strip().rstrip("/")
DOCGEN_VERIFICATION_FRONTEND_PATH_TEMPLATE = "/verify/{code}"

USE_X_FORWARDED_HOST = True
SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")


if not CSRF_TRUSTED_ORIGINS:
    raise ImproperlyConfigured("CSRF_TRUSTED_ORIGINS must not be empty in production.")

DOCGEN_SSH_ADMIN_ENABLED = _get_bool_env("DOCGEN_SSH_ADMIN_ENABLED", False)
ssh_admin_origin = "http://localhost:18084"
if _contains_wildcard(CSRF_TRUSTED_ORIGINS) or any(
    not ((origin.startswith("https://") and not _contains_localhost([origin])) or
         (DOCGEN_SSH_ADMIN_ENABLED and origin == ssh_admin_origin))
    for origin in CSRF_TRUSTED_ORIGINS
):
    raise ImproperlyConfigured("CSRF_TRUSTED_ORIGINS must use HTTPS except for the enabled localhost SSH admin origin.")
if DOCGEN_SSH_ADMIN_ENABLED and ssh_admin_origin not in CSRF_TRUSTED_ORIGINS:
    raise ImproperlyConfigured("CSRF_TRUSTED_ORIGINS must include the localhost SSH admin origin.")

if CORS_ALLOW_CREDENTIALS and not CORS_ALLOWED_ORIGINS:
    raise ImproperlyConfigured(
        "CORS_ALLOWED_ORIGINS must be set when CORS_ALLOW_CREDENTIALS is enabled in production."
    )

if CORS_ALLOWED_ORIGINS and (
    _contains_wildcard(CORS_ALLOWED_ORIGINS)
    or _contains_localhost(CORS_ALLOWED_ORIGINS)
    or not all(origin.startswith("https://") for origin in CORS_ALLOWED_ORIGINS)
):
    raise ImproperlyConfigured("CORS_ALLOWED_ORIGINS must contain explicit HTTPS production origins without wildcards.")

if str(SESSION_COOKIE_SAMESITE).lower() not in {"lax", "strict"}:
    raise ImproperlyConfigured("SESSION_COOKIE_SAMESITE must be Lax or Strict in production.")
if str(CSRF_COOKIE_SAMESITE).lower() not in {"lax", "strict"}:
    raise ImproperlyConfigured("CSRF_COOKIE_SAMESITE must be Lax or Strict in production.")
if not SIMPLE_JWT.get("AUDIENCE"):
    raise ImproperlyConfigured("JWT_AUDIENCE is required in production.")
if not SIMPLE_JWT.get("SIGNING_KEY") or not SIMPLE_JWT.get("VERIFYING_KEY"):
    raise ImproperlyConfigured("JWT RS256 signing and verifying keys are required in production.")

if not DATABASES.get("default", {}).get("NAME"):
    raise ImproperlyConfigured("Production database settings are incomplete.")

if DATABASES["default"].get("ENGINE") != "django.db.backends.postgresql":
    raise ImproperlyConfigured("DB_ENGINE must be django.db.backends.postgresql in production.")

if not os.getenv("DB_PASSWORD", "").strip() or os.getenv("DB_PASSWORD") == "postgres":
    raise ImproperlyConfigured("DB_PASSWORD must be set to a non-default production secret.")


if ZATCA_PHASE2_ENABLED and not ZATCA_PHASE2_REQUIRE_SDK_VALIDATION:
    raise ImproperlyConfigured("ZATCA_PHASE2_REQUIRE_SDK_VALIDATION must be true in production.")

if DOCGEN_EXPOSE_DEBUG_OTP_CODES:
    raise ImproperlyConfigured("DOCGEN_EXPOSE_DEBUG_OTP_CODES must be false in production.")

if not DOCGEN_SECURITY_HEADERS_ENABLED:
    raise ImproperlyConfigured("DOCGEN_SECURITY_HEADERS_ENABLED must be true in production.")

if ACCOUNT_EMAIL_VERIFICATION != "mandatory":
    raise ImproperlyConfigured("ACCOUNT_EMAIL_VERIFICATION must remain mandatory in production.")

if EMAIL_BACKEND == "django.core.mail.backends.smtp.EmailBackend":
    if not EMAIL_HOST or not EMAIL_HOST_USER or not EMAIL_HOST_PASSWORD:
        raise ImproperlyConfigured(
            "EMAIL_HOST, EMAIL_HOST_USER, and EMAIL_HOST_PASSWORD are required for production SMTP."
        )
    if EMAIL_USE_TLS and EMAIL_USE_SSL:
        raise ImproperlyConfigured("EMAIL_USE_TLS and EMAIL_USE_SSL cannot both be enabled.")
elif EMAIL_BACKEND == "config.mailer_email_backend.MailerEmailBackend":
    from config.mailer_email_backend import MailerEmailBackend

    MailerEmailBackend()

if DEFAULT_FROM_EMAIL.endswith(".local"):
    raise ImproperlyConfigured("DEFAULT_FROM_EMAIL must use a deliverable production domain.")

if SOCIALACCOUNT_LOGIN_ON_GET and not _get_bool_env("ALLOW_SOCIAL_LOGIN_ON_GET_IN_PRODUCTION", False):
    raise ImproperlyConfigured(
        "SOCIALACCOUNT_LOGIN_ON_GET should be disabled in production unless ALLOW_SOCIAL_LOGIN_ON_GET_IN_PRODUCTION=true."
    )

if FEDERATION_ENABLED:
    required_federation_values = {
        "OIDC_RSA_PRIVATE_KEY": OIDC_RSA_PRIVATE_KEY,
        "FEDERATION_PEER_AUTHORIZE_URL": FEDERATION_PEER_AUTHORIZE_URL,
        "FEDERATION_PEER_TOKEN_URL": FEDERATION_PEER_TOKEN_URL,
        "FEDERATION_PEER_USERINFO_URL": FEDERATION_PEER_USERINFO_URL,
        "FEDERATION_PEER_CLIENT_ID": FEDERATION_PEER_CLIENT_ID,
        "FEDERATION_PEER_CLIENT_SECRET": FEDERATION_PEER_CLIENT_SECRET,
        "FEDERATION_CALLBACK_URL": FEDERATION_CALLBACK_URL,
        "FEDERATION_FRONTEND_CALLBACK_URL": FEDERATION_FRONTEND_CALLBACK_URL,
    }
    missing = [name for name, value in required_federation_values.items() if not str(value).strip()]
    if missing:
        raise ImproperlyConfigured(f"Federation is enabled but required settings are missing: {', '.join(missing)}")
    endpoint_values = [FEDERATION_ISSUER, FEDERATION_PEER_AUTHORIZE_URL, FEDERATION_PEER_TOKEN_URL, FEDERATION_PEER_USERINFO_URL, FEDERATION_CALLBACK_URL, FEDERATION_FRONTEND_CALLBACK_URL]
    if not all(value.startswith("https://") for value in endpoint_values):
        raise ImproperlyConfigured("All production federation endpoints must use HTTPS.")
