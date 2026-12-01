"""Generic verification cannot replace password, MFA or change-email proof."""
import pytest
from django.contrib.auth import get_user_model
from rest_framework.test import APIClient
from apps.accounts import services
from apps.accounts.models import AccountOTP

pytestmark = pytest.mark.django_db


@pytest.fixture
def owner():
    return get_user_model().objects.create_user(username="verification-owner", email="owner@example.com", password="Old-password-123!")


@pytest.mark.parametrize("purpose", ["password_reset", "change_email", "passwordless_login", "two_factor_login"])
def test_generic_otp_endpoints_reject_other_security_purposes(owner, purpose):
    otp, code = services.create_account_otp(email=owner.email, purpose=purpose, user=owner, send_email=False)
    for signed_in in [False, True]:
        client = APIClient()
        if signed_in:
            client.force_authenticate(user=owner)
        assert client.post("/api/v1/auth/otp/send/", {"email": owner.email, "purpose": purpose}, format="json").status_code == 403
        assert client.post("/api/v1/auth/otp/verify/", {"email": owner.email, "purpose": purpose, "code": code}, format="json").status_code == 403
    otp.refresh_from_db()
    assert otp.used_at is None
    assert otp.attempts == 0
    assert AccountOTP.objects.filter(user=owner).count() == 1


def test_generic_verification_cannot_change_authenticated_email(owner):
    client = APIClient()
    client.force_authenticate(user=owner)
    other = "new@example.com"
    assert client.post("/api/v1/auth/otp/send/", {"email": other, "purpose": "email_verification"}, format="json").status_code == 403
    # Even an existing code bound to this user and another address cannot be
    # repurposed into the password-confirmed change-email flow.
    otp, code = services.create_account_otp(email=other, purpose="email_verification", user=owner, send_email=False)
    assert client.post("/api/v1/auth/otp/verify/", {"email": other, "purpose": "email_verification", "code": code}, format="json").status_code == 403
    owner.refresh_from_db()
    otp.refresh_from_db()
    assert owner.email == "owner@example.com"
    assert not owner.is_email_verified
    assert otp.used_at is None


def test_verification_cannot_rebind_an_old_email_code(owner):
    otp, code = services.create_account_otp(email=owner.email, purpose="email_verification", user=owner, send_email=False)
    old_email = owner.email
    owner.email = "changed@example.com"
    owner.save(update_fields=["email"])
    client = APIClient()
    assert client.post("/api/v1/auth/otp/verify/", {"email": old_email, "purpose": "email_verification", "code": code}, format="json").status_code == 400
    owner.refresh_from_db()
    assert owner.email == "changed@example.com"
    assert not owner.is_email_verified


def test_loading_verification_endpoints_cannot_issue_or_consume_codes(owner):
    client = APIClient()
    for path in ["/api/v1/auth/otp/send/", "/api/v1/auth/otp/verify/", "/api/v1/auth/passwordless/start/", "/api/v1/auth/passwordless/confirm/"]:
        assert client.get(path, {"email": owner.email, "purpose": "email_verification"}).status_code == 405
    assert not AccountOTP.objects.exists()


@pytest.mark.parametrize("code", ["12345", "1234567", "12345x", "１２３４５６", "123456\n", " 123456", "123456 "])
def test_verification_and_reset_reject_noncanonical_codes(owner, monkeypatch, code):
    monkeypatch.setattr(services, "_generate_otp_code", lambda: "123456")
    verification, _ = services.create_account_otp(email=owner.email, purpose="email_verification", user=owner, send_email=False)
    reset, _ = services.create_account_otp(email=owner.email, purpose="password_reset", user=owner, send_email=False)
    client = APIClient()
    assert client.post("/api/v1/auth/otp/verify/", {"email": owner.email, "purpose": "email_verification", "code": code}, format="json").status_code == 400
    assert client.post("/api/v1/auth/password-reset/confirm/", {"email": owner.email, "code": code, "password": "New-strong-password-932!"}, format="json").status_code == 400
    verification.refresh_from_db()
    reset.refresh_from_db()
    assert verification.used_at is None
    assert reset.used_at is None
    owner.refresh_from_db()
    assert not owner.is_email_verified
