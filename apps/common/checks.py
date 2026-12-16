from __future__ import annotations

from django.conf import settings
from django.core.checks import Error, Tags, Warning, register
from cryptography.hazmat.primitives import serialization

from config.settings.origins import valid_production_csrf_origins


def _contains_localhost(items: list[str]) -> bool:
    local_markers = ("localhost", "127.0.0.1", "0.0.0.0")
    return any(any(marker in item for marker in local_markers) for item in items)


@register(Tags.security, deploy=True)
def production_security_checks(app_configs, **kwargs):
    messages = []
    if getattr(settings, "DEBUG", False):
        messages.append(Error("DEBUG must be false for production deploys.", id="docgen.E001"))

    secret_key = getattr(settings, "SECRET_KEY", "")
    if secret_key in {"unsafe-dev-secret", "change-me"} or len(secret_key) < 50:
        messages.append(Error("SECRET_KEY must be a long unique production secret.", id="docgen.E002"))

    allowed_hosts = list(getattr(settings, "ALLOWED_HOSTS", []))
    if not allowed_hosts or "*" in allowed_hosts or _contains_localhost(allowed_hosts):
        messages.append(Error("ALLOWED_HOSTS must contain explicit public hosts only.", id="docgen.E003"))

    csrf_origins = list(getattr(settings, "CSRF_TRUSTED_ORIGINS", []))
    if not valid_production_csrf_origins(csrf_origins, ssh_admin_enabled=getattr(settings, "DOCGEN_SSH_ADMIN_ENABLED", False)):
        messages.append(Error("CSRF_TRUSTED_ORIGINS must contain public HTTPS origins and the localhost SSH admin origin when enabled.", id="docgen.E004"))

    database = getattr(settings, "DATABASES", {}).get("default", {})
    if database.get("ENGINE") != "django.db.backends.postgresql":
        messages.append(Error("Production deployments must use PostgreSQL.", id="docgen.E005"))
    if not database.get("PASSWORD") or database.get("PASSWORD") == "postgres":
        messages.append(Error("DB_PASSWORD must be a non-default secret.", id="docgen.E006"))

    if not getattr(settings, "SECURE_SSL_REDIRECT", False):
        messages.append(Error("SECURE_SSL_REDIRECT must be enabled for production.", id="docgen.E010"))
    if not getattr(settings, "SESSION_COOKIE_SECURE", False) or not getattr(settings, "CSRF_COOKIE_SECURE", False):
        messages.append(Error("Secure session and CSRF cookies are required for production.", id="docgen.E011"))
    if getattr(settings, "SECURE_HSTS_SECONDS", 0) < 31536000:
        messages.append(Error("SECURE_HSTS_SECONDS must be at least 31536000.", id="docgen.E012"))

    if not getattr(settings, "DOCGEN_PUBLIC_BASE_URL", ""):
        messages.append(Warning("DOCGEN_PUBLIC_BASE_URL is empty; generated verification links may be incomplete.", id="docgen.W001"))

    jwt = getattr(settings, "SIMPLE_JWT", {}) or {}
    jwt_algorithm = str(jwt.get("ALGORITHM") or "").upper()
    jwt_signing_key = str(jwt.get("SIGNING_KEY") or "")
    jwt_verifying_key = str(jwt.get("VERIFYING_KEY") or "")

    if jwt_algorithm != "RS256":
        messages.append(Error("JWT_ALGORITHM is fixed to RS256 for the Rust runtime.", id="docgen.E030"))
    elif not jwt_signing_key or not jwt_verifying_key:
        messages.append(Error("RS256 requires JWT_SIGNING_KEY_B64 and JWT_VERIFYING_KEY_B64.", id="docgen.E031"))
    else:
        try:
            private_key = serialization.load_pem_private_key(jwt_signing_key.encode("utf-8"), password=None)
            public_key = serialization.load_pem_public_key(jwt_verifying_key.encode("utf-8"))
            if private_key.public_key().public_numbers() != public_key.public_numbers():
                messages.append(Error("JWT RS256 private/public keys do not form a matching pair.", id="docgen.E032"))
            if getattr(private_key, "key_size", 0) < 2048:
                messages.append(Error("JWT RSA key must be at least 2048 bits.", id="docgen.E033"))
        except (TypeError, ValueError, AttributeError) as exc:
            messages.append(Error(f"JWT RS256 PEM key material is invalid: {exc}", id="docgen.E034"))

    return messages
