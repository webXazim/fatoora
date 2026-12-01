from __future__ import annotations

import base64
import json
import os
from datetime import timedelta
from pathlib import Path

from corsheaders.defaults import default_headers
from dotenv import load_dotenv

from config.logging import LOGGING

BASE_DIR = Path(__file__).resolve().parents[2]
load_dotenv(BASE_DIR / ".env")


def _get_bool_env(name: str, default: bool = False) -> bool:
    value = os.getenv(name)
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


def _get_list_env(name: str, default: str = "") -> list[str]:
    raw = os.getenv(name, default)
    return [item.strip() for item in raw.split(",") if item.strip()]


def _get_json_object_env(name: str) -> dict[str, str]:
    raw = os.getenv(name, "").strip()
    if not raw:
        return {}
    try:
        value = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise RuntimeError(f"{name} must contain a JSON object") from exc
    if not isinstance(value, dict):
        raise RuntimeError(f"{name} must contain a JSON object")
    return {str(key).strip().lower(): str(item).strip() for key, item in value.items() if str(key).strip() and str(item).strip()}


def _get_base64_key(name: str) -> str:
    encoded = os.getenv(name, "").strip()
    if not encoded:
        return ""
    try:
        return base64.b64decode(encoded, validate=True).decode("utf-8")
    except (ValueError, UnicodeDecodeError) as exc:
        raise RuntimeError(f"{name} must contain valid base64-encoded UTF-8 PEM key material") from exc


SECRET_KEY = os.getenv("SECRET_KEY", "unsafe-dev-secret")
AUTH_MFA_ENCRYPTION_KEY = os.getenv("AUTH_MFA_ENCRYPTION_KEY", SECRET_KEY)
DEBUG = _get_bool_env("DEBUG", False)

ALLOWED_HOSTS = _get_list_env("ALLOWED_HOSTS", "127.0.0.1,localhost")
CSRF_TRUSTED_ORIGINS = _get_list_env("CSRF_TRUSTED_ORIGINS")
CORS_ALLOWED_ORIGINS = _get_list_env(
    "CORS_ALLOWED_ORIGINS",
    "http://localhost:5173,http://127.0.0.1:5173" if DEBUG else "",
)
CORS_ALLOW_CREDENTIALS = _get_bool_env("CORS_ALLOW_CREDENTIALS", False)
CORS_ALLOW_HEADERS = [*default_headers, "x-business-id", "x-request-id"]
CORS_EXPOSE_HEADERS = ["X-Request-ID"]


def _default_public_base_url() -> str:
    for host in ALLOWED_HOSTS:
        normalized = str(host or "").strip()
        if not normalized or normalized == "*" or normalized.startswith("."):
            continue
        hostname = normalized.split(":", 1)[0].lower()
        if hostname in {"127.0.0.1", "localhost", "0.0.0.0"}:
            continue
        scheme = "http" if DEBUG else "https"
        return f"{scheme}://{normalized}"
    return "http://127.0.0.1:8000" if DEBUG else ""

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.sites",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "allauth",
    "allauth.account",
    "allauth.socialaccount",
    "allauth.socialaccount.providers.google",
    "oauth2_provider",
    "corsheaders",
    "rest_framework",
    "rest_framework_simplejwt.token_blacklist",
    "drf_spectacular",
    "apps.common",
    "apps.accounts",
    "apps.documents",
    "apps.templates",
    "apps.engine",
    "apps.audits",
    "apps.parties",
    "apps.billing",
    "apps.business_access",
    "apps.zatca",
]

MIDDLEWARE = [
    "apps.accounts.cross_service_login.CrossServiceLoginMiddleware",
    "corsheaders.middleware.CorsMiddleware",
    "django.middleware.security.SecurityMiddleware",
    "apps.common.middleware.SecurityHeadersMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "allauth.account.middleware.AccountMiddleware",
    "apps.accounts.middleware.AccountMfaSessionMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
    "apps.common.middleware.RequestIDMiddleware",
]

ROOT_URLCONF = "config.urls"
WSGI_APPLICATION = "config.wsgi.application"
ASGI_APPLICATION = "config.asgi.application"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [BASE_DIR / "templates"],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
            ],
        },
    },
]

DATABASES = {
    "default": {
        "ENGINE": os.getenv("DB_ENGINE", "django.db.backends.postgresql"),
        "NAME": os.getenv("DB_NAME", "cs_fatoora"),
        "USER": os.getenv("DB_USER", "postgres"),
        "PASSWORD": os.getenv("DB_PASSWORD", "postgres"),
        "HOST": os.getenv("DB_HOST", "127.0.0.1"),
        "PORT": os.getenv("DB_PORT", "5432"),
    }
}

AUTH_USER_MODEL = "accounts.User"
SITE_ID = int(os.getenv("SITE_ID", "1"))

AUTHENTICATION_BACKENDS = [
    "django.contrib.auth.backends.ModelBackend",
    "allauth.account.auth_backends.AuthenticationBackend",
]

ACCOUNT_LOGIN_METHODS = {"email"}
ACCOUNT_SIGNUP_FIELDS = ["email*", "password1*", "password2*"]
ACCOUNT_EMAIL_VERIFICATION = os.getenv("ACCOUNT_EMAIL_VERIFICATION", "mandatory")
ACCOUNT_UNIQUE_EMAIL = True
ACCOUNT_USER_MODEL_USERNAME_FIELD = "username"
SOCIALACCOUNT_AUTO_SIGNUP = _get_bool_env("SOCIALACCOUNT_AUTO_SIGNUP", True)
SOCIALACCOUNT_EMAIL_AUTHENTICATION = _get_bool_env("SOCIALACCOUNT_EMAIL_AUTHENTICATION", True)
SOCIALACCOUNT_EMAIL_AUTHENTICATION_AUTO_CONNECT = _get_bool_env("SOCIALACCOUNT_EMAIL_AUTHENTICATION_AUTO_CONNECT", True)
SOCIALACCOUNT_QUERY_EMAIL = True
SOCIALACCOUNT_LOGIN_ON_GET = _get_bool_env("SOCIALACCOUNT_LOGIN_ON_GET", True)
SOCIALACCOUNT_PROVIDERS = {
    "google": {
        "SCOPE": ["profile", "email"],
        "AUTH_PARAMS": {"access_type": "online"},
    }
}
LOGIN_REDIRECT_URL = os.getenv("SOCIALACCOUNT_LOGIN_REDIRECT_URL", "/auth/social/callback")
LOGIN_URL = "/login"
LOGOUT_REDIRECT_URL = "/login"

LANGUAGE_CODE = "en-us"
TIME_ZONE = os.getenv("TIME_ZONE", "Asia/Riyadh")
USE_I18N = True
USE_TZ = True

STATIC_URL = "/static/"
STATIC_ROOT = BASE_DIR / "staticfiles"
MEDIA_URL = os.getenv("MEDIA_URL", "/media/")
MEDIA_ROOT = BASE_DIR / os.getenv("MEDIA_ROOT", "media")

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator", "OPTIONS": {"min_length": 12}},
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

REST_FRAMEWORK = {
    "DEFAULT_AUTHENTICATION_CLASSES": (
        "apps.accounts.authentication.LocalSessionJWTAuthentication",
    ),
    "DEFAULT_PERMISSION_CLASSES": (
        "rest_framework.permissions.IsAuthenticated",
    ),
    "DEFAULT_SCHEMA_CLASS": "drf_spectacular.openapi.AutoSchema",
    "URL_FORMAT_OVERRIDE": None,
    "DEFAULT_PAGINATION_CLASS": "rest_framework.pagination.PageNumberPagination",
    "PAGE_SIZE": int(os.getenv("API_PAGE_SIZE", "50")),
    "DEFAULT_THROTTLE_CLASSES": (
        "rest_framework.throttling.AnonRateThrottle",
        "rest_framework.throttling.UserRateThrottle",
    ),
    "DEFAULT_THROTTLE_RATES": {
        "anon": os.getenv("API_THROTTLE_ANON", "30/minute"),
        "user": os.getenv("API_THROTTLE_USER", "300/minute"),
        "auth_sensitive": os.getenv("API_THROTTLE_AUTH_SENSITIVE", "20/minute"),
        "auth_otp": os.getenv("API_THROTTLE_AUTH_OTP", "8/minute"),
        "auth_social": os.getenv("API_THROTTLE_AUTH_SOCIAL", "30/minute"),
    },
}

SPECTACULAR_SETTINGS = {
    "TITLE": "CS Fatoora API",
    "DESCRIPTION": "Django authentication and administrative control-plane API",
    "VERSION": os.getenv("DOCGEN_API_VERSION", "1.0.0"),
}

JWT_ALGORITHM = "RS256"
JWT_SIGNING_KEY = _get_base64_key("JWT_SIGNING_KEY_B64")
JWT_VERIFYING_KEY = _get_base64_key("JWT_VERIFYING_KEY_B64")

SIMPLE_JWT = {
    "CHECK_REVOKE_TOKEN": True,
    "TOKEN_REFRESH_SERIALIZER": "apps.accounts.authentication.LocalSessionTokenRefreshSerializer",
    "ACCESS_TOKEN_LIFETIME": timedelta(minutes=int(os.getenv("ACCESS_TOKEN_MINUTES", "30"))),
    "REFRESH_TOKEN_LIFETIME": timedelta(days=int(os.getenv("REFRESH_TOKEN_DAYS", "7"))),
    "ROTATE_REFRESH_TOKENS": True,
    "BLACKLIST_AFTER_ROTATION": True,
    "UPDATE_LAST_LOGIN": True,
    "ALGORITHM": JWT_ALGORITHM,
    "SIGNING_KEY": JWT_SIGNING_KEY,
    "VERIFYING_KEY": JWT_VERIFYING_KEY,
    "ISSUER": os.getenv("JWT_ISSUER", "docgen"),
    "AUDIENCE": os.getenv("JWT_AUDIENCE") or None,
}

DOCGEN_PUBLIC_BASE_URL = os.getenv("DOCGEN_PUBLIC_BASE_URL", _default_public_base_url()).strip().rstrip("/")
DOCGEN_FRONTEND_BASE_URL = os.getenv("DOCGEN_FRONTEND_BASE_URL", DOCGEN_PUBLIC_BASE_URL).strip().rstrip("/")
ACCOUNT_LOGIN_URL = os.getenv("ACCOUNT_LOGIN_URL", "/login")
ACCOUNT_SIGNUP_URL = os.getenv("ACCOUNT_SIGNUP_URL", "/signup")
ACCOUNT_LOGOUT_URL = os.getenv("ACCOUNT_LOGOUT_URL", "/login")
ACCOUNT_OTP_EXPIRY_MINUTES = int(os.getenv("ACCOUNT_OTP_EXPIRY_MINUTES", "10"))
DOCGEN_REQUIRE_EMAIL_VERIFICATION = _get_bool_env("DOCGEN_REQUIRE_EMAIL_VERIFICATION", False)
DOCGEN_TRUSTED_PROXY_HOPS = int(os.getenv("DOCGEN_TRUSTED_PROXY_HOPS", "0"))
ACCOUNT_OTP_RESEND_SECONDS = int(os.getenv("ACCOUNT_OTP_RESEND_SECONDS", "45"))
DOCGEN_EXPOSE_DEBUG_OTP_CODES = _get_bool_env("DOCGEN_EXPOSE_DEBUG_OTP_CODES", DEBUG)
DOCGEN_PASSWORDLESS_LOGIN_REDIRECT_ENABLED = _get_bool_env("DOCGEN_PASSWORDLESS_LOGIN_REDIRECT_ENABLED", False)
_configured_product_name = os.getenv("DOCGEN_PRODUCT_NAME", "CS Fatoora").strip() or "CS Fatoora"
DOCGEN_PRODUCT_NAME = "CS Fatoora" if _configured_product_name.casefold() in {"cs docs", "docgen", "cs notes", "crescentsphere notes", "crescent sphere notes"} else _configured_product_name
DOCGEN_SUPPORT_EMAIL = os.getenv("DOCGEN_SUPPORT_EMAIL", "support@crescentsphere.com")
DEFAULT_FROM_EMAIL = os.getenv("DEFAULT_FROM_EMAIL", "CS Fatoora <no-reply@crescentsphere.com>")
# Deliberate release policy: existing provider environment settings cannot enable it.
CROSS_SERVICE_LOGIN_ENABLED = False
FEDERATION_ENABLED = _get_bool_env("FEDERATION_ENABLED", False)
FEDERATION_ISSUER = os.getenv("FEDERATION_ISSUER", "https://docs.crescentsphere.com").rstrip("/")
FEDERATION_PEER_PROVIDER = os.getenv("FEDERATION_PEER_PROVIDER", "messenger")
FEDERATION_PEER_AUTHORIZE_URL = os.getenv("FEDERATION_PEER_AUTHORIZE_URL", "")
FEDERATION_PEER_TOKEN_URL = os.getenv("FEDERATION_PEER_TOKEN_URL", "")
FEDERATION_PEER_USERINFO_URL = os.getenv("FEDERATION_PEER_USERINFO_URL", "")
FEDERATION_PEER_CLIENT_ID = os.getenv("FEDERATION_PEER_CLIENT_ID", "")
FEDERATION_PEER_CLIENT_SECRET = os.getenv("FEDERATION_PEER_CLIENT_SECRET", "")
FEDERATION_CALLBACK_URL = os.getenv("FEDERATION_CALLBACK_URL", "")
FEDERATION_FRONTEND_CALLBACK_URL = os.getenv("FEDERATION_FRONTEND_CALLBACK_URL", "")
OIDC_RSA_PRIVATE_KEY = os.getenv("OIDC_RSA_PRIVATE_KEY", "").replace("\\n", "\n")
OAUTH2_PROVIDER = {
    "OAUTH2_VALIDATOR_CLASS": "apps.accounts.oauth_validator.AccountOAuthValidator",
    "OIDC_ENABLED": bool(FEDERATION_ENABLED and OIDC_RSA_PRIVATE_KEY),
    "OIDC_RSA_PRIVATE_KEY": OIDC_RSA_PRIVATE_KEY,
    "PKCE_REQUIRED": True,
    "ACCESS_TOKEN_EXPIRE_SECONDS": 300,
    "AUTHORIZATION_CODE_EXPIRE_SECONDS": 60,
    "ID_TOKEN_EXPIRE_SECONDS": 300,
    "OIDC_ISS_ENDPOINT": FEDERATION_ISSUER,
    "OIDC_USERINFO_ENDPOINT": f"{FEDERATION_ISSUER}/api/v1/federation/userinfo/",
    "SCOPES": {
        "openid": "Authenticate your CS Fatoora identity",
        "email": "Read your verified email address",
        "profile": "Read your display name",
    },
}
EMAIL_BACKEND = os.getenv(
    "EMAIL_BACKEND",
    "django.core.mail.backends.smtp.EmailBackend",
)
EMAIL_HOST = os.getenv("EMAIL_HOST", "")
EMAIL_PORT = int(os.getenv("EMAIL_PORT", "587"))
EMAIL_HOST_USER = os.getenv("EMAIL_HOST_USER", "")
EMAIL_HOST_PASSWORD = os.getenv("EMAIL_HOST_PASSWORD", "")
EMAIL_USE_TLS = _get_bool_env("EMAIL_USE_TLS", True)
EMAIL_USE_SSL = _get_bool_env("EMAIL_USE_SSL", False)
EMAIL_TIMEOUT = int(os.getenv("EMAIL_TIMEOUT", "15"))
DOCGEN_SOCIAL_LOGIN_CALLBACK_PATH = os.getenv("DOCGEN_SOCIAL_LOGIN_CALLBACK_PATH", "/auth/social/callback")
DOCGEN_VERIFICATION_FRONTEND_PATH_TEMPLATE = os.getenv(
    "DOCGEN_VERIFICATION_FRONTEND_PATH_TEMPLATE",
    "/verify/{code}",
).strip() or "/verify/{code}"
DOCGEN_VERIFICATION_LABEL = os.getenv("DOCGEN_VERIFICATION_LABEL", "Verify this document")
DOCGEN_VERIFICATION_CAPTION = os.getenv(
    "DOCGEN_VERIFICATION_CAPTION",
    "Scan the QR or enter the code to check issuer, totals, and current status.",
)
DOCGEN_VERIFICATION_BRAND = os.getenv("DOCGEN_VERIFICATION_BRAND", "CS Fatoora verification")
DOCGEN_VERIFICATION_BRAND_MARK = os.getenv("DOCGEN_VERIFICATION_BRAND_MARK", "CS")
ENABLE_API_DOCS = _get_bool_env("ENABLE_API_DOCS", DEBUG)

# Billing payment-provider integration. The provider-neutral Billing domain remains
# authoritative; provider adapters only create/verify external payment evidence.
BILLING_PROVIDER_DEFAULT = os.getenv("BILLING_PROVIDER_DEFAULT", "").strip().lower()
BILLING_INVOICE_PAYMENT_METHODS = tuple(
    value.strip().lower().replace("_", "-")
    for value in os.getenv("BILLING_INVOICE_PAYMENT_METHODS", "bank-transfer").split(",")
    if value.strip()
)
BILLING_BANK_TRANSFER_INSTRUCTIONS = os.getenv("BILLING_BANK_TRANSFER_INSTRUCTIONS", "").strip()
BILLING_PAYPAL_API_BASE_URL = os.getenv("BILLING_PAYPAL_API_BASE_URL", "https://api-m.sandbox.paypal.com").strip().rstrip("/")
BILLING_PAYPAL_CLIENT_ID = os.getenv("BILLING_PAYPAL_CLIENT_ID", "").strip()
BILLING_PAYPAL_CLIENT_SECRET = os.getenv("BILLING_PAYPAL_CLIENT_SECRET", "").strip()
BILLING_PAYPAL_STATE_SECRET = os.getenv("BILLING_PAYPAL_STATE_SECRET", "").strip()
BILLING_PAYPAL_EXPECT_LIVE = _get_bool_env("BILLING_PAYPAL_EXPECT_LIVE", not DEBUG)
BILLING_PAYPAL_TIMEOUT_SECONDS = int(os.getenv("BILLING_PAYPAL_TIMEOUT_SECONDS", "15"))
BILLING_INVOICE_DUE_DAYS = int(os.getenv("BILLING_INVOICE_DUE_DAYS", "7"))
BILLING_PROVIDER_WEBHOOK_SECRETS = _get_json_object_env("BILLING_PROVIDER_WEBHOOK_SECRETS_JSON")
BILLING_PROVIDER_CHECKOUT_URLS = _get_json_object_env("BILLING_PROVIDER_CHECKOUT_URLS_JSON")
BILLING_PROVIDER_PAYMENT_METHOD_URLS = _get_json_object_env("BILLING_PROVIDER_PAYMENT_METHOD_URLS_JSON")
BILLING_MOYASAR_API_BASE_URL = os.getenv("BILLING_MOYASAR_API_BASE_URL", "https://api.moyasar.com/v1").strip().rstrip("/")
BILLING_MOYASAR_PUBLISHABLE_KEY = os.getenv("BILLING_MOYASAR_PUBLISHABLE_KEY", "").strip()
BILLING_MOYASAR_SECRET_KEY = os.getenv("BILLING_MOYASAR_SECRET_KEY", "").strip()
BILLING_MOYASAR_WEBHOOK_SECRET = os.getenv("BILLING_MOYASAR_WEBHOOK_SECRET", "").strip()
BILLING_MOYASAR_EXPECT_LIVE = _get_bool_env("BILLING_MOYASAR_EXPECT_LIVE", not DEBUG)
BILLING_MOYASAR_TIMEOUT_SECONDS = int(os.getenv("BILLING_MOYASAR_TIMEOUT_SECONDS", "15"))
BILLING_MOYASAR_FORM_JS_URL = os.getenv("BILLING_MOYASAR_FORM_JS_URL", "https://cdn.moyasar.com/mpf/1.15.0/moyasar.js").strip()
BILLING_MOYASAR_FORM_CSS_URL = os.getenv("BILLING_MOYASAR_FORM_CSS_URL", "https://cdn.moyasar.com/mpf/1.15.0/moyasar.css").strip()
BILLING_PROVIDER_WEBHOOK_TOLERANCE_SECONDS = int(os.getenv("BILLING_PROVIDER_WEBHOOK_TOLERANCE_SECONDS", "300"))
BILLING_PROVIDER_WEBHOOK_MAX_ATTEMPTS = int(os.getenv("BILLING_PROVIDER_WEBHOOK_MAX_ATTEMPTS", "8"))
BILLING_PROVIDER_WEBHOOK_RETRY_BASE_SECONDS = int(os.getenv("BILLING_PROVIDER_WEBHOOK_RETRY_BASE_SECONDS", "60"))
BILLING_PAYMENT_CHECKOUT_TTL_MINUTES = int(os.getenv("BILLING_PAYMENT_CHECKOUT_TTL_MINUTES", "30"))
BILLING_PAYMENT_PENDING_HOURS = int(os.getenv("BILLING_PAYMENT_PENDING_HOURS", "6"))
BILLING_PAYMENT_PAST_DUE_HOURS = int(os.getenv("BILLING_PAYMENT_PAST_DUE_HOURS", "24"))
BILLING_PAYMENT_GRACE_DAYS = int(os.getenv("BILLING_PAYMENT_GRACE_DAYS", "7"))
# Temporary, explicit acceptance-test mode. When enabled, choosing an operating
# plan activates every product offered by that plan for the owner's active
# businesses without creating payment evidence. Keep disabled for paid service.
BILLING_TEST_PLAN_ACTIVATION = _get_bool_env("BILLING_TEST_PLAN_ACTIVATION", False)

SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_NAME = os.getenv("SESSION_COOKIE_NAME", "a2docs_sessionid")
CSRF_COOKIE_NAME = os.getenv("CSRF_COOKIE_NAME", "a2docs_csrftoken")
DOCGEN_SECURITY_HEADERS_ENABLED = _get_bool_env("DOCGEN_SECURITY_HEADERS_ENABLED", not DEBUG)
DOCGEN_CONTENT_SECURITY_POLICY = os.getenv(
    "DOCGEN_CONTENT_SECURITY_POLICY",
    "default-src 'self'; base-uri 'self'; frame-ancestors 'none'; object-src 'none'; img-src 'self' data: blob:; font-src 'self' data:; style-src 'self' 'unsafe-inline'; script-src 'self'; connect-src 'self' https://connect.crescentsphere.com https://docs.crescentsphere.com https://mail.crescentsphere.com https://mailer.crescentsphere.com https://notes.crescentsphere.com https://keylang.crescentsphere.com",
).strip()
DOCGEN_PERMISSIONS_POLICY = os.getenv(
    "DOCGEN_PERMISSIONS_POLICY",
    "camera=(), microphone=(), geolocation=(), payment=(), usb=(), fullscreen=(self)",
).strip()
DOCGEN_CROSS_ORIGIN_EMBEDDER_POLICY = os.getenv("DOCGEN_CROSS_ORIGIN_EMBEDDER_POLICY", "")
SESSION_COOKIE_SAMESITE = os.getenv("SESSION_COOKIE_SAMESITE", "Lax")
CSRF_COOKIE_SAMESITE = os.getenv("CSRF_COOKIE_SAMESITE", "Lax")
DATA_UPLOAD_MAX_MEMORY_SIZE = int(os.getenv("DATA_UPLOAD_MAX_MEMORY_SIZE", str(10 * 1024 * 1024)))
FILE_UPLOAD_MAX_MEMORY_SIZE = int(os.getenv("FILE_UPLOAD_MAX_MEMORY_SIZE", str(10 * 1024 * 1024)))
DATA_UPLOAD_MAX_NUMBER_FIELDS = int(os.getenv("DATA_UPLOAD_MAX_NUMBER_FIELDS", "2000"))
LOGGING = LOGGING

# for ZATCA integration
ZATCA_ENABLED = _get_bool_env("ZATCA_ENABLED", True)
ZATCA_PHASE1_ENABLED = _get_bool_env("ZATCA_PHASE1_ENABLED", True)

ZATCA_PHASE2_ENABLED = _get_bool_env("ZATCA_PHASE2_ENABLED", True)
ZATCA_PHASE2_RUNTIME_MODE = os.getenv("ZATCA_PHASE2_RUNTIME_MODE", "development").strip().lower()
ZATCA_PHASE2_ALLOW_LIVE_TRANSPORT = _get_bool_env("ZATCA_PHASE2_ALLOW_LIVE_TRANSPORT", False)
ZATCA_PHASE2_REQUIRE_SDK_VALIDATION = _get_bool_env("ZATCA_PHASE2_REQUIRE_SDK_VALIDATION", True)
ZATCA_PHASE2_ARTIFACT_ROOT = os.getenv("ZATCA_PHASE2_ARTIFACT_ROOT", "").strip()

ZATCA_PHASE2_SANDBOX_BASE_URL = os.getenv("ZATCA_PHASE2_SANDBOX_BASE_URL", "https://gw-fatoora.zatca.gov.sa").strip()
ZATCA_PHASE2_SIMULATION_BASE_URL = os.getenv("ZATCA_PHASE2_SIMULATION_BASE_URL", "https://gw-fatoora.zatca.gov.sa").strip()
ZATCA_PHASE2_PRODUCTION_BASE_URL = os.getenv("ZATCA_PHASE2_PRODUCTION_BASE_URL", "").strip()

ZATCA_APPLICABLE_DOCUMENT_CODES = ["vat_invoice", "credit_note", "debit_note"]
