from __future__ import annotations

import pytest
from django.contrib.auth import get_user_model
from django.utils import timezone
from rest_framework.test import APIClient

from apps.accounts import services as account_services
from apps.accounts.models import AccountOTP, AccountSecurityPolicy

pytestmark = pytest.mark.django_db


def _set_policy(**overrides) -> AccountSecurityPolicy:
    AccountSecurityPolicy.objects.update(is_active=False)
    defaults = {
        "name": "Production hardening policy",
        "is_active": True,
        "priority": 1,
        "allow_signup": True,
        "allow_passwordless_login": True,
        "require_email_verification_for_login": True,
        "otp_expiry_minutes": 10,
        "otp_resend_seconds": 0,
        "otp_max_attempts": 3,
        "otp_hourly_limit": 20,
        "otp_daily_limit": 100,
        "login_max_failed_attempts": 5,
        "login_failure_window_minutes": 15,
        "login_lockout_minutes": 10,
    }
    defaults.update(overrides)
    return AccountSecurityPolicy.objects.create(**defaults)


@pytest.fixture(autouse=True)
def fixed_otp(monkeypatch, settings):
    monkeypatch.setattr(account_services, "_generate_otp_code", lambda: "123456")
    settings.EMAIL_BACKEND = "django.core.mail.backends.locmem.EmailBackend"


def _make_user(email: str = "hardening@example.com", password: str = "Str0ng!Passw0rd123"):
    User = get_user_model()
    return User.objects.create_user(
        username=email.split("@", 1)[0],
        email=email,
        password=password,
        full_name="Hardening User",
        is_email_verified=False,
        last_password_change_at=timezone.now(),
    )


def test_debug_otp_code_is_hidden_unless_explicitly_enabled(settings):
    _set_policy(require_email_verification_for_login=True)
    user = _make_user()
    settings.DEBUG = True
    settings.DOCGEN_EXPOSE_DEBUG_OTP_CODES = False

    response = APIClient().post(
        "/api/v1/auth/token/",
        {"email": user.email, "password": "Str0ng!Passw0rd123"},
        format="json",
    )

    assert response.status_code == 202
    assert response.data["requires_email_verification"] is True
    assert "debug_code" not in response.data
    assert AccountOTP.objects.filter(user=user, purpose=AccountOTP.Purpose.EMAIL_VERIFICATION).exists()


def test_debug_otp_code_can_be_enabled_for_local_qa(settings):
    _set_policy(require_email_verification_for_login=True)
    user = _make_user(email="local-qa@example.com")
    settings.DEBUG = True
    settings.DOCGEN_EXPOSE_DEBUG_OTP_CODES = True

    response = APIClient().post(
        "/api/v1/auth/token/",
        {"email": user.email, "password": "Str0ng!Passw0rd123"},
        format="json",
    )

    assert response.status_code == 202
    assert response.data["debug_code"] == "123456"


def test_security_headers_are_added_when_enabled(settings):
    settings.DOCGEN_SECURITY_HEADERS_ENABLED = True
    settings.DOCGEN_CONTENT_SECURITY_POLICY = "default-src 'self'; frame-ancestors 'none'"
    settings.DOCGEN_PERMISSIONS_POLICY = "camera=(), microphone=(), geolocation=()"

    response = APIClient().get("/api/v1/auth/security-policy/")

    assert response.status_code == 200
    assert response["Content-Security-Policy"] == "default-src 'self'; frame-ancestors 'none'"
    assert response["Permissions-Policy"] == "camera=(), microphone=(), geolocation=()"
    assert response["Cross-Origin-Resource-Policy"] == "same-origin"
