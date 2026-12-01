"""Security regressions exercised through real OTP and JWT endpoints."""
from datetime import timedelta
from uuid import uuid4

import pytest
from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.utils import timezone
from rest_framework.test import APIClient
from rest_framework_simplejwt.tokens import RefreshToken

from apps.accounts import services
from apps.accounts.models import AccountOTP, AccountSession
from apps.api.v1.views.auth import _token_payload
from django.urls import reverse

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def code_and_cache(monkeypatch):
    cache.clear()
    monkeypatch.setattr(services, "_generate_otp_code", lambda: "123456")
    monkeypatch.setattr(services, "send_account_otp_email", lambda **kwargs: None)


@pytest.fixture
def member():
    return get_user_model().objects.create_user(
        username="member", email="member@example.com", password="Old-password-123!",
        is_email_verified=True,
    )


def start(client, email):
    return client.post("/api/v1/auth/passwordless/start/", {"email": email}, format="json")


def confirm(client, email, challenge, code="123456"):
    return client.post("/api/v1/auth/passwordless/confirm/", {
        "email": email, "challenge_id": challenge, "code": code,
    }, format="json")


def credentials(member):
    session = services.create_account_session(user=member)
    return session, _token_payload(member, account_session=session)


def test_unknown_and_unverified_accounts_share_challenge_and_cooldown(member):
    member.is_email_verified = False
    member.save(update_fields=["is_email_verified"])
    client = APIClient()
    known = start(client, member.email)
    unknown = start(client, "unknown@example.com")
    assert known.status_code == unknown.status_code == 200
    assert known["Cache-Control"] == "no-store, private"
    assert known["Referrer-Policy"] == "no-referrer"
    assert set(known.data) == set(unknown.data)
    assert known.data["resend_after_seconds"] >= 60
    assert AccountOTP.objects.filter(purpose="passwordless_login", user__isnull=True).count() == 2
    assert start(client, member.email).status_code == start(client, "unknown@example.com").status_code == 429
    assert confirm(client, member.email, known.data["challenge_id"]).status_code == 400
    assert not AccountSession.objects.exists()


def test_login_code_requires_exact_challenge_and_cannot_replay(member):
    client = APIClient()
    issued = start(client, member.email).data["challenge_id"]
    assert confirm(client, member.email, str(uuid4())).status_code == 400
    assert confirm(client, "different@example.com", issued).status_code == 400
    assert confirm(client, member.email, issued).status_code == 200
    assert confirm(client, member.email, issued).status_code == 400
    assert AccountSession.objects.filter(user=member).count() == 1


def test_resend_retires_old_challenge_even_when_random_code_repeats(member):
    client = APIClient()
    old = start(client, member.email).data["challenge_id"]
    AccountOTP.objects.filter(user=member).update(
        created_at=timezone.now() - timedelta(minutes=2), resend_available_at=timezone.now(),
    )
    fresh = start(client, member.email).data["challenge_id"]
    assert fresh != old
    assert confirm(client, member.email, old).status_code == 400
    assert confirm(client, member.email, fresh).status_code == 200


def test_change_email_code_cannot_be_consumed_by_another_account(member):
    other = get_user_model().objects.create_user(username="other", email="other@example.com")
    otp, _ = services.create_account_otp(email="new@example.com", purpose="change_email", user=member)
    client = APIClient()
    client.force_authenticate(user=other)
    result = client.post("/api/v1/auth/change-email/confirm/", {"new_email": "new@example.com", "code": "123456"}, format="json")
    # Verify directly as well so route naming cannot hide the ownership check.
    assert result.status_code == 400
    assert not services.verify_account_otp(email="new@example.com", purpose="change_email", code="123456", user=other)[0]
    otp.refresh_from_db()
    assert otp.used_at is None
    assert services.verify_account_otp(email="new@example.com", purpose="change_email", code="123456", user=member)[0]


def test_revocation_rejects_existing_access_and_refresh(member):
    session, tokens = credentials(member)
    client = APIClient(HTTP_AUTHORIZATION=f"Bearer {tokens['access']}")
    assert client.get("/api/v1/users/me/").status_code == 200
    session.revoked_at = timezone.now()
    session.save(update_fields=["revoked_at"])
    assert client.get("/api/v1/users/me/").status_code == 401
    assert APIClient().post("/api/v1/auth/token/refresh/", {"refresh": tokens["refresh"]}, format="json").status_code == 401


def test_refresh_rotation_updates_session_and_old_refresh_is_rejected(member):
    session, tokens = credentials(member)
    client = APIClient()
    rotated = client.post("/api/v1/auth/token/refresh/", {"refresh": tokens["refresh"]}, format="json")
    assert rotated.status_code == 200
    session.refresh_from_db()
    assert session.refresh_jti == RefreshToken(rotated.data["refresh"])["jti"]
    assert client.post("/api/v1/auth/token/refresh/", {"refresh": tokens["refresh"]}, format="json").status_code == 401
    assert client.post("/api/v1/auth/token/refresh/", {"refresh": rotated.data["refresh"]}, format="json").status_code == 200


def test_password_reset_invalidates_sessions_and_other_codes(member):
    session, tokens = credentials(member)
    client = APIClient()
    issued = start(client, member.email).data["challenge_id"]
    services.create_account_otp(email=member.email, purpose="password_reset", user=member)
    result = client.post("/api/v1/auth/password-reset/confirm/", {
        "email": member.email, "code": "123456", "password": "New-password-123!",
    }, format="json")
    assert result.status_code == 200
    session.refresh_from_db()
    assert not session.is_active
    assert confirm(client, member.email, issued).status_code == 400
    assert APIClient(HTTP_AUTHORIZATION=f"Bearer {tokens['access']}").get("/api/v1/users/me/").status_code == 401


def test_new_password_policy_does_not_block_existing_short_password_login(member):
    member.set_password("OldPass1!")
    member.save(update_fields=["password"])
    client = APIClient()
    result = client.post("/api/v1/auth/token/", {"email": member.email, "password": "OldPass1!"}, format="json")
    assert result.status_code == 200
    assert client.post("/api/v1/auth/signup/", {"email": "short@example.com", "password": "ShortPass1!"}, format="json").status_code == 400


def test_production_verification_gate_protects_private_routes(member, settings):
    settings.DOCGEN_REQUIRE_EMAIL_VERIFICATION = True
    member.is_email_verified = False
    member.save(update_fields=["is_email_verified"])
    _, tokens = credentials(member)
    client = APIClient(HTTP_AUTHORIZATION=f"Bearer {tokens['access']}")
    assert client.get("/api/v1/users/me/").status_code == 200
    # Authentication must reject an unverified identity before private routing.
    assert client.get("/api/v1/business-admin/users/").status_code == 403
    response = APIClient().post("/api/v1/auth/token/", {"email": member.email, "password": "Old-password-123!"}, format="json")
    assert response.status_code == 202 and response.data["requires_email_verification"]
    assert "access" not in response.data


def test_email_change_requires_primary_password(member):
    client = APIClient()
    client.force_authenticate(user=member)
    response = client.post("/api/v1/auth/change-email/start/", {"new_email": "new@example.com"}, format="json")
    assert response.status_code == 400
    assert not AccountOTP.objects.filter(user=member, purpose="change_email").exists()


def test_expired_session_cannot_rotate_or_use_access(member):
    session, tokens = credentials(member)
    AccountSession.objects.filter(pk=session.pk).update(created_at=timezone.now() - timedelta(days=8))
    assert APIClient(HTTP_AUTHORIZATION=f"Bearer {tokens['access']}").get("/api/v1/users/me/").status_code == 401
    assert APIClient().post("/api/v1/auth/token/refresh/", {"refresh": tokens["refresh"]}, format="json").status_code == 401


def test_password_change_rotates_current_credentials_and_preserves_only_current_session(member):
    session, tokens = credentials(member)
    other, _ = credentials(member)
    client = APIClient(HTTP_AUTHORIZATION=f"Bearer {tokens['access']}")
    changed = client.post("/api/v1/auth/change-password/", {"current_password": "Old-password-123!", "new_password": "New-password-8472!"}, format="json")
    assert changed.status_code == 200
    assert changed.data["session_id"] == str(session.session_id)
    assert APIClient(HTTP_AUTHORIZATION=f"Bearer {tokens['access']}").get("/api/v1/users/me/").status_code == 401
    assert APIClient(HTTP_AUTHORIZATION=f"Bearer {changed.data['access']}").get("/api/v1/users/me/").status_code == 200
    assert APIClient().post("/api/v1/auth/token/refresh/", {"refresh": tokens["refresh"]}, format="json").status_code == 401
    other.refresh_from_db()
    assert not other.is_active


def test_auth_ip_limit_is_active_on_function_views(member, monkeypatch):
    from apps.accounts import throttles
    monkeypatch.setattr(throttles.time, "time", lambda: 1800000000)
    client = APIClient()
    responses = [start(client, f"missing-{i}@example.com") for i in range(9)]
    assert [response.status_code for response in responses] == [200] * 8 + [429]
    # Forging a different leftmost forwarded IP cannot create another budget.
    assert client.post("/api/v1/auth/passwordless/start/", {"email": "one-more@example.com"}, format="json", HTTP_X_FORWARDED_FOR="192.0.2.8").status_code == 429


def test_proxy_chain_uses_only_the_configured_ingress_hop(settings):
    from django.test import RequestFactory
    request = RequestFactory().get("/", HTTP_X_FORWARDED_FOR="192.0.2.10, 198.51.100.8", REMOTE_ADDR="10.0.0.2")
    settings.DOCGEN_TRUSTED_PROXY_HOPS = 0
    assert services.get_request_ip(request) == "10.0.0.2"
    settings.DOCGEN_TRUSTED_PROXY_HOPS = 1
    assert services.get_request_ip(request) == "198.51.100.8"


def test_social_and_admin_sessions_cannot_bypass_enabled_factor(member):
    member.two_factor_enabled = True
    member.is_staff = True
    member.save(update_fields=["two_factor_enabled", "is_staff"])
    client = APIClient()
    client.force_login(member)
    response = client.get("/api/v1/auth/social/session-token/")
    assert response.status_code == 403
    assert response.data["code"] == "local_mfa_required"
    assert not AccountSession.objects.filter(user=member).exists()
    response = client.get("/admin/")
    assert response.status_code == 302 and response["Location"].startswith("/login?")


def test_revoking_mfa_session_removes_its_django_consent_proof(member, settings):
    settings.CROSS_SERVICE_LOGIN_ENABLED = True
    member.two_factor_enabled = True
    member.save(update_fields=["two_factor_enabled"])
    session = services.create_account_session(user=member, metadata={"mfa_verified": True})
    client = APIClient()
    client.force_login(member)
    cookie = client.session
    cookie["account_mfa_sid"] = str(session.session_id)
    cookie.save()
    session.revoked_at = timezone.now()
    session.save(update_fields=["revoked_at"])
    response = client.get("/o/authorize/")
    assert response.status_code == 302 and response["Location"].startswith("/login?")
