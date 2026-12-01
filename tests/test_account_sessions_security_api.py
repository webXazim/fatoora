from __future__ import annotations

import pytest
from django.contrib.auth import get_user_model
from django.utils import timezone
from rest_framework.test import APIClient

from apps.accounts.models import AccountSecurityEvent, AccountSecurityPolicy, AccountSession
from apps.accounts.services import create_account_session

pytestmark = pytest.mark.django_db


def _set_policy() -> AccountSecurityPolicy:
    AccountSecurityPolicy.objects.update(is_active=False)
    return AccountSecurityPolicy.objects.create(
        name="Session API policy",
        is_active=True,
        priority=1,
        otp_resend_seconds=0,
        otp_expiry_minutes=10,
        otp_max_attempts=3,
        otp_hourly_limit=20,
        otp_daily_limit=100,
        login_max_failed_attempts=5,
        login_failure_window_minutes=15,
        login_lockout_minutes=10,
    )


def _make_user(email: str = "sessions@example.com", password: str = "Str0ng!Passw0rd123"):
    User = get_user_model()
    return User.objects.create_user(
        username=email.split("@", 1)[0],
        email=email,
        password=password,
        full_name="Session User",
        is_email_verified=True,
        last_password_change_at=timezone.now(),
    )


def test_login_creates_user_visible_account_session_with_jwt_session_id():
    _set_policy()
    user = _make_user()

    response = APIClient(HTTP_USER_AGENT="Mozilla/5.0 (Windows NT 10.0) Chrome/124.0").post(
        "/api/v1/auth/token/",
        {"email": user.email, "password": "Str0ng!Passw0rd123"},
        format="json",
    )

    assert response.status_code == 200
    assert response.data["session_id"]
    session = AccountSession.objects.get(user=user, session_id=response.data["session_id"])
    assert session.is_active is True
    assert "Windows" in session.device_label
    assert session.browser_label == "Chrome"
    assert session.refresh_jti
    assert AccountSecurityEvent.objects.filter(user=user, event_type=AccountSecurityEvent.EventType.SESSION_CREATED).exists()


def test_security_overview_returns_real_sessions_events_and_connected_methods():
    _set_policy()
    user = _make_user(email="overview@example.com")
    create_account_session(user=user, metadata={"fixture": True})
    AccountSecurityEvent.objects.create(
        user=user,
        event_type=AccountSecurityEvent.EventType.PASSWORD_CHANGED,
        title="Password changed",
        detail="Password changed in test.",
    )
    client = APIClient()
    client.force_authenticate(user=user)

    response = client.get("/api/v1/auth/security/")

    assert response.status_code == 200
    assert response.data["account_status"] == "active"
    assert response.data["email_verified"] is True
    assert len(response.data["sessions"]) == 1
    assert response.data["sessions"][0]["active"] is True
    method_ids = {method["id"] for method in response.data["connected_methods"]}
    assert {"email", "passwordless", "two_factor"}.issubset(method_ids)
    assert any(event["type"] == AccountSecurityEvent.EventType.PASSWORD_CHANGED for event in response.data["events"])


def test_revoke_session_marks_other_session_inactive_and_logs_event():
    _set_policy()
    user = _make_user(email="revoke@example.com")
    other_session = create_account_session(user=user, metadata={"device": "other"})
    current_session = create_account_session(user=user, metadata={"device": "current"})
    client = APIClient()
    client.force_authenticate(user=user)

    response = client.post(
        "/api/v1/auth/sessions/revoke/",
        {"session_id": str(other_session.session_id)},
        format="json",
    )

    assert response.status_code == 200
    other_session.refresh_from_db()
    current_session.refresh_from_db()
    assert other_session.is_active is False
    assert other_session.revoked_at is not None
    assert current_session.is_active is True
    assert AccountSecurityEvent.objects.filter(
        user=user,
        event_type=AccountSecurityEvent.EventType.SESSION_REVOKED,
        metadata__session_id=str(other_session.session_id),
    ).exists()


def test_revoke_missing_session_returns_validation_error():
    _set_policy()
    user = _make_user(email="missing-session@example.com")
    client = APIClient()
    client.force_authenticate(user=user)

    response = client.post(
        "/api/v1/auth/sessions/revoke/",
        {"session_id": "00000000-0000-0000-0000-000000000000"},
        format="json",
    )

    assert response.status_code == 400
    assert "not found" in response.data["detail"]


def test_logout_ends_current_session_when_jwt_sid_is_present():
    _set_policy()
    user = _make_user(email="logout@example.com")
    login_response = APIClient().post(
        "/api/v1/auth/token/",
        {"email": user.email, "password": "Str0ng!Passw0rd123"},
        format="json",
    )
    assert login_response.status_code == 200
    access = login_response.data["access"]
    refresh = login_response.data["refresh"]
    session = AccountSession.objects.get(user=user, session_id=login_response.data["session_id"])

    client = APIClient(HTTP_AUTHORIZATION=f"Bearer {access}")
    logout_response = client.post("/api/v1/auth/logout/", {"refresh": refresh}, format="json")

    assert logout_response.status_code == 200
    session.refresh_from_db()
    assert session.is_active is False
    assert session.ended_at is not None
    assert AccountSecurityEvent.objects.filter(user=user, event_type=AccountSecurityEvent.EventType.SIGN_OUT).exists()
