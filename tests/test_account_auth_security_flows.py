from __future__ import annotations

import pytest
from django.contrib.auth import get_user_model
from django.core import mail
from django.core.cache import cache
from django.utils import timezone
from rest_framework.test import APIClient

from apps.accounts import services as account_services
from apps.accounts.models import AccountOTP, AccountSecurityEvent, AccountSecurityPolicy, AccountSession

pytestmark = pytest.mark.django_db


def test_passwordless_login_keeps_two_factor_challenge_and_rejects_replay():
    _set_security_policy(allow_passwordless_login=True)
    user = _make_user(email="code-twofactor@example.com", verified=True, two_factor=True)
    client = APIClient()
    started = client.post("/api/v1/auth/passwordless/start/", {"email": user.email}, format="json")
    assert started.status_code == 200
    result = client.post("/api/v1/auth/passwordless/confirm/", {"email": user.email, "code": "123456", "challenge_id": started.data["challenge_id"]}, format="json")
    assert result.status_code == 200
    assert result.data["requires_2fa"] is True
    assert "access" not in result.data
    assert not AccountSession.objects.filter(user=user).exists()
    challenge = AccountOTP.objects.get(user=user, purpose=AccountOTP.Purpose.TWO_FACTOR_LOGIN, used_at__isnull=True)
    assert challenge.metadata["login_challenge"] is True
    assert client.post("/api/v1/auth/passwordless/confirm/", {"email": user.email, "code": "123456", "challenge_id": started.data["challenge_id"]}, format="json").status_code == 400


def test_passwordless_policy_disabling_blocks_an_existing_code():
    _set_security_policy(allow_passwordless_login=True)
    user = _make_user(email="disabled-code@example.com", verified=True)
    client = APIClient()
    started = client.post("/api/v1/auth/passwordless/start/", {"email": user.email}, format="json")
    assert started.status_code == 200
    _set_security_policy(allow_passwordless_login=False)
    result = client.post("/api/v1/auth/passwordless/confirm/", {"email": user.email, "code": "123456", "challenge_id": started.data["challenge_id"]}, format="json")
    assert result.status_code == 403
    assert "access" not in result.data


def _set_security_policy(**overrides) -> AccountSecurityPolicy:
    AccountSecurityPolicy.objects.update(is_active=False)
    defaults = {
        "name": "Test account security policy",
        "is_active": True,
        "priority": 1,
        "allow_signup": True,
        "allow_passwordless_login": True,
        "require_email_verification_for_login": False,
        "otp_expiry_minutes": 10,
        "otp_resend_seconds": 0,
        "otp_max_attempts": 3,
        "otp_hourly_limit": 20,
        "otp_daily_limit": 100,
        "login_max_failed_attempts": 3,
        "login_failure_window_minutes": 15,
        "login_lockout_minutes": 10,
    }
    defaults.update(overrides)
    return AccountSecurityPolicy.objects.create(**defaults)


def _make_user(*, email: str = "member@example.com", password: str = "Str0ng!Passw0rd123", verified: bool = True, two_factor: bool = False):
    User = get_user_model()
    user = User.objects.create_user(
        username=email.split("@", 1)[0],
        email=email,
        password=password,
        full_name="Member Example",
        is_email_verified=verified,
        two_factor_enabled=two_factor,
        last_password_change_at=timezone.now(),
    )
    return user


@pytest.fixture(autouse=True)
def fixed_otp_code(monkeypatch, settings):
    # Deterministic codes keep endpoint-level OTP flows testable without
    # relying on DEBUG-only response fields.
    monkeypatch.setattr(account_services, "_generate_otp_code", lambda: "123456")
    cache.clear()
    settings.EMAIL_BACKEND = "django.core.mail.backends.locmem.EmailBackend"


def test_signup_creates_email_otp_session_and_security_events(generic_billing_catalog):
    _set_security_policy()

    response = APIClient().post(
        "/api/v1/auth/signup/",
        {
            "email": "new.member@example.com",
            "password": "Str0ng!Passw0rd123",
            "full_name": "New Member",
            "business_name": "New Member Trading",
        },
        format="json",
    )

    assert response.status_code == 201
    assert response.data["access"]
    assert response.data["refresh"]
    assert response.data["session_id"]
    user = get_user_model().objects.get(email="new.member@example.com")
    assert user.is_email_verified is False
    assert user.owned_business_accounts.exists()

    otp = AccountOTP.objects.get(user=user, purpose=AccountOTP.Purpose.EMAIL_VERIFICATION)
    assert otp.email == "new.member@example.com"
    assert otp.used_at is None
    assert AccountSession.objects.filter(user=user, session_id=response.data["session_id"], ended_at__isnull=True).exists()
    assert AccountSecurityEvent.objects.filter(user=user, event_type=AccountSecurityEvent.EventType.SIGN_UP).exists()
    assert AccountSecurityEvent.objects.filter(user=user, event_type=AccountSecurityEvent.EventType.OTP_SENT).exists()
    assert len(mail.outbox) >= 1
    assert "123456" in mail.outbox[-1].body


def test_email_verification_otp_marks_user_verified_and_rejects_reuse():
    _set_security_policy()
    user = _make_user(email="verify@example.com", verified=False)
    account_services.create_account_otp(email=user.email, purpose=AccountOTP.Purpose.EMAIL_VERIFICATION, user=user)

    response = APIClient().post(
        "/api/v1/auth/otp/verify/",
        {"email": user.email, "purpose": AccountOTP.Purpose.EMAIL_VERIFICATION, "code": "123456"},
        format="json",
    )

    assert response.status_code == 200
    user.refresh_from_db()
    assert user.is_email_verified is True
    assert AccountOTP.objects.get(user=user, purpose=AccountOTP.Purpose.EMAIL_VERIFICATION).used_at is not None
    assert AccountSecurityEvent.objects.filter(user=user, event_type=AccountSecurityEvent.EventType.EMAIL_VERIFIED).exists()

    reuse_response = APIClient().post(
        "/api/v1/auth/otp/verify/",
        {"email": user.email, "purpose": AccountOTP.Purpose.EMAIL_VERIFICATION, "code": "123456"},
        format="json",
    )
    assert reuse_response.status_code == 400


def test_login_requires_email_verification_when_policy_demands_it():
    _set_security_policy(require_email_verification_for_login=True)
    user = _make_user(email="needs.verify@example.com", password="Str0ng!Passw0rd123", verified=False)

    response = APIClient().post(
        "/api/v1/auth/token/",
        {"email": user.email, "password": "Str0ng!Passw0rd123"},
        format="json",
    )

    assert response.status_code == 202
    assert response.data["requires_email_verification"] is True
    assert "access" not in response.data
    assert AccountOTP.objects.filter(user=user, purpose=AccountOTP.Purpose.EMAIL_VERIFICATION, used_at__isnull=True).exists()


def test_passwordless_login_uses_generic_start_response_and_issues_session_on_valid_otp():
    _set_security_policy(allow_passwordless_login=True)
    user = _make_user(email="passwordless@example.com", verified=True)
    client = APIClient()

    unknown_response = client.post("/api/v1/auth/passwordless/start/", {"email": "missing@example.com"}, format="json")
    known_response = client.post("/api/v1/auth/passwordless/start/", {"email": user.email}, format="json")

    assert unknown_response.status_code == 200
    assert known_response.status_code == 200
    assert unknown_response.data["detail"] == known_response.data["detail"]
    assert AccountOTP.objects.filter(user=user, purpose=AccountOTP.Purpose.PASSWORDLESS_LOGIN).exists()

    confirm_response = client.post(
        "/api/v1/auth/passwordless/confirm/",
        {"email": user.email, "code": "123456", "challenge_id": known_response.data["challenge_id"]},
        format="json",
    )

    assert confirm_response.status_code == 200
    assert confirm_response.data["access"]
    assert confirm_response.data["refresh"]
    assert AccountSession.objects.filter(user=user, session_id=confirm_response.data["session_id"], ended_at__isnull=True).exists()
    assert AccountSecurityEvent.objects.filter(user=user, event_type=AccountSecurityEvent.EventType.SIGN_IN).exists()


def test_two_factor_password_login_requires_and_confirms_login_challenge():
    _set_security_policy()
    user = _make_user(email="twofactor@example.com", password="Str0ng!Passw0rd123", verified=True, two_factor=True)
    client = APIClient()

    login_response = client.post(
        "/api/v1/auth/token/",
        {"email": user.email, "password": "Str0ng!Passw0rd123"},
        format="json",
    )

    assert login_response.status_code == 202
    assert login_response.data["requires_2fa"] is True
    assert "access" not in login_response.data
    challenge = AccountOTP.objects.get(user=user, purpose=AccountOTP.Purpose.TWO_FACTOR_LOGIN, used_at__isnull=True)
    assert challenge.metadata["login_challenge"] is True

    confirm_response = client.post(
        "/api/v1/auth/2fa/login/confirm/",
        {"email": user.email, "code": "123456"},
        format="json",
    )

    assert confirm_response.status_code == 200
    assert confirm_response.data["access"]
    assert confirm_response.data["session_id"]
    challenge.refresh_from_db()
    assert challenge.used_at is not None


def test_two_factor_login_rejects_codes_from_settings_challenge():
    _set_security_policy()
    user = _make_user(email="settings-2fa@example.com", verified=True, two_factor=False)
    client = APIClient()
    client.force_authenticate(user=user)

    start_response = client.post("/api/v1/auth/2fa/settings/start/", {"enabled": True}, format="json")
    assert start_response.status_code == 200

    anon_client = APIClient()
    login_confirm = anon_client.post(
        "/api/v1/auth/2fa/login/confirm/",
        {"email": user.email, "code": "123456"},
        format="json",
    )

    assert login_confirm.status_code == 400
    assert "not valid for sign-in" in login_confirm.data["detail"]
    user.refresh_from_db()
    assert user.two_factor_enabled is False


def test_two_factor_settings_enable_and_disable_with_otp():
    _set_security_policy()
    user = _make_user(email="toggle-2fa@example.com", verified=True, two_factor=False)
    client = APIClient()
    client.force_authenticate(user=user)

    enable_start = client.post("/api/v1/auth/2fa/settings/start/", {"enabled": True}, format="json")
    assert enable_start.status_code == 200
    enable_confirm = client.post("/api/v1/auth/2fa/settings/confirm/", {"enabled": True, "code": "123456"}, format="json")
    assert enable_confirm.status_code == 200
    user.refresh_from_db()
    assert user.two_factor_enabled is True

    disable_start = client.post("/api/v1/auth/2fa/settings/start/", {"enabled": False}, format="json")
    assert disable_start.status_code == 200
    disable_confirm = client.post("/api/v1/auth/2fa/settings/confirm/", {"enabled": False, "code": "123456"}, format="json")
    assert disable_confirm.status_code == 200
    user.refresh_from_db()
    assert user.two_factor_enabled is False
    assert AccountSecurityEvent.objects.filter(user=user, event_type=AccountSecurityEvent.EventType.TWO_FACTOR_UPDATED).count() == 2


def test_public_two_factor_otp_send_is_blocked_outside_valid_flow():
    _set_security_policy()

    response = APIClient().post(
        "/api/v1/auth/otp/send/",
        {"email": "public@example.com", "purpose": AccountOTP.Purpose.TWO_FACTOR_LOGIN},
        format="json",
    )

    assert response.status_code == 403
    assert not AccountOTP.objects.filter(email="public@example.com", purpose=AccountOTP.Purpose.TWO_FACTOR_LOGIN).exists()


def test_password_reset_otp_flow_updates_password_without_account_enumeration():
    _set_security_policy()
    user = _make_user(email="reset@example.com", password="OldStr0ng!Pass123", verified=True)
    client = APIClient()

    missing_response = client.post("/api/v1/auth/password-reset/start/", {"email": "missing-reset@example.com"}, format="json")
    start_response = client.post("/api/v1/auth/password-reset/start/", {"email": user.email}, format="json")

    assert missing_response.status_code == 200
    assert start_response.status_code == 200
    assert missing_response.data["detail"] == start_response.data["detail"]
    assert AccountOTP.objects.filter(user=user, purpose=AccountOTP.Purpose.PASSWORD_RESET).exists()

    confirm_response = client.post(
        "/api/v1/auth/password-reset/confirm/",
        {"email": user.email, "code": "123456", "password": "NewStr0ng!Pass123"},
        format="json",
    )

    assert confirm_response.status_code == 200
    user.refresh_from_db()
    assert user.check_password("NewStr0ng!Pass123")
    assert AccountSecurityEvent.objects.filter(user=user, event_type=AccountSecurityEvent.EventType.PASSWORD_RESET).exists()


def test_change_email_requires_new_email_otp_and_updates_login_email():
    _set_security_policy()
    user = _make_user(email="old@example.com", password="Str0ng!Passw0rd123", verified=True)
    client = APIClient()
    client.force_authenticate(user=user)

    start_response = client.post(
        "/api/v1/auth/change-email/start/",
        {"new_email": "new@example.com", "confirm_new_email": "new@example.com", "password": "Str0ng!Passw0rd123"},
        format="json",
    )
    assert start_response.status_code == 200
    otp = AccountOTP.objects.get(user=user, purpose=AccountOTP.Purpose.CHANGE_EMAIL, email="new@example.com")
    assert otp.metadata["old_email"] == "old@example.com"

    confirm_response = client.post(
        "/api/v1/auth/change-email/confirm/",
        {"new_email": "new@example.com", "code": "123456"},
        format="json",
    )

    assert confirm_response.status_code == 200
    user.refresh_from_db()
    assert user.email == "new@example.com"
    assert user.is_email_verified is True
    assert AccountSecurityEvent.objects.filter(user=user, event_type=AccountSecurityEvent.EventType.EMAIL_CHANGED).exists()


def test_otp_attempt_limit_blocks_later_correct_code():
    _set_security_policy(otp_max_attempts=2)
    user = _make_user(email="attempts@example.com", verified=True)
    account_services.create_account_otp(email=user.email, purpose=AccountOTP.Purpose.PASSWORD_RESET, user=user)

    for _ in range(2):
        ok, message, otp = account_services.verify_account_otp(
            email=user.email,
            purpose=AccountOTP.Purpose.PASSWORD_RESET,
            code="000000",
            user=user,
        )
        assert ok is False
        assert "not correct" in message

    ok, message, otp = account_services.verify_account_otp(
        email=user.email,
        purpose=AccountOTP.Purpose.PASSWORD_RESET,
        code="123456",
        user=user,
    )
    assert ok is False
    assert "Too many attempts" in message
    assert otp.used_at is None


def test_otp_resend_cooldown_returns_429_with_wait_seconds():
    _set_security_policy(otp_resend_seconds=60)
    user = _make_user(email="cooldown@example.com", verified=True)
    client = APIClient()
    client.force_authenticate(user=user)

    first = client.post(
        "/api/v1/auth/otp/send/",
        {"email": user.email, "purpose": AccountOTP.Purpose.EMAIL_VERIFICATION},
        format="json",
    )
    second = client.post(
        "/api/v1/auth/otp/send/",
        {"email": user.email, "purpose": AccountOTP.Purpose.EMAIL_VERIFICATION},
        format="json",
    )

    assert first.status_code == 200
    assert second.status_code == 429
    assert second.data["wait_seconds"] > 0


def test_failed_login_lockout_uses_admin_security_policy():
    _set_security_policy(login_max_failed_attempts=2, login_failure_window_minutes=15, login_lockout_minutes=10)
    user = _make_user(email="lockout@example.com", password="CorrectStr0ng!Pass123", verified=True)
    client = APIClient()

    for _ in range(2):
        response = client.post(
            "/api/v1/auth/token/",
            {"email": user.email, "password": "WrongPassword123!"},
            format="json",
        )
        assert response.status_code == 400

    locked_response = client.post(
        "/api/v1/auth/token/",
        {"email": user.email, "password": "CorrectStr0ng!Pass123"},
        format="json",
    )

    assert locked_response.status_code == 429
    assert locked_response.data["wait_seconds"] > 0


def test_security_policy_api_returns_public_safe_policy_values():
    _set_security_policy(
        allow_signup=False,
        allow_passwordless_login=False,
        require_email_verification_for_login=True,
        otp_expiry_minutes=6,
        otp_resend_seconds=35,
        otp_max_attempts=4,
        login_lockout_minutes=12,
    )

    response = APIClient().get("/api/v1/auth/security-policy/")

    assert response.status_code == 200
    assert response.data == {
        "allow_signup": False,
        "allow_passwordless_login": False,
        "require_email_verification_for_login": True,
        "otp_expiry_minutes": 6,
        "otp_resend_seconds": 35,
        "otp_max_attempts": 4,
        "login_lockout_minutes": 12,
    }


def test_otp_delivery_failure_does_not_create_cooldown_or_sent_event(monkeypatch):
    _set_security_policy(otp_resend_seconds=45)
    user = _make_user(email="delivery-failure@example.com", verified=False)

    def fail_delivery(**_kwargs):
        raise account_services.AccountEmailDeliveryError("submission failed")

    monkeypatch.setattr(account_services, "send_account_otp_email", fail_delivery)

    with pytest.raises(account_services.AccountEmailDeliveryError):
        account_services.create_account_otp(
            email=user.email,
            purpose=AccountOTP.Purpose.EMAIL_VERIFICATION,
            user=user,
        )

    assert not AccountOTP.objects.filter(
        user=user,
        purpose=AccountOTP.Purpose.EMAIL_VERIFICATION,
        used_at__isnull=True,
    ).exists()
    assert not AccountSecurityEvent.objects.filter(
        user=user,
        event_type=AccountSecurityEvent.EventType.OTP_SENT,
    ).exists()


def test_send_otp_returns_retryable_503_when_mailer_submission_fails(monkeypatch):
    _set_security_policy(otp_resend_seconds=45)
    user = _make_user(email="retryable-delivery@example.com", verified=False)

    def fail_delivery(**_kwargs):
        raise account_services.AccountEmailDeliveryError("submission failed")

    monkeypatch.setattr(account_services, "send_account_otp_email", fail_delivery)
    response = APIClient().post(
        "/api/v1/auth/otp/send/",
        {"email": user.email, "purpose": AccountOTP.Purpose.EMAIL_VERIFICATION},
        format="json",
    )

    assert response.status_code == 503
    assert response.data["code"] == "email_delivery_unavailable"
    assert response.data["retryable"] is True
    assert not AccountOTP.objects.filter(
        user=user,
        purpose=AccountOTP.Purpose.EMAIL_VERIFICATION,
        used_at__isnull=True,
    ).exists()


def test_signup_rolls_back_when_mandatory_verification_email_cannot_be_sent(monkeypatch, generic_billing_catalog):
    _set_security_policy()

    def fail_delivery(**_kwargs):
        raise account_services.AccountEmailDeliveryError("submission failed")

    monkeypatch.setattr(account_services, "send_account_otp_email", fail_delivery)
    response = APIClient().post(
        "/api/v1/auth/signup/",
        {
            "email": "signup-delivery-failure@example.com",
            "password": "Str0ng!Passw0rd123",
            "full_name": "Delivery Failure",
        },
        format="json",
    )

    assert response.status_code == 503
    assert response.data["code"] == "email_delivery_unavailable"
    assert not get_user_model().objects.filter(email="signup-delivery-failure@example.com").exists()


def test_otp_delivery_logs_structured_mailer_failure_without_sensitive_data(monkeypatch, caplog):
    from config.mailer_email_backend import MailerAPIError
    _set_security_policy()
    def reject_message(*_args, **_kwargs):
        raise MailerAPIError("cs_live_private_key and code 987654", status_code=401, code="invalid_api_key")
    monkeypatch.setattr(account_services.EmailMultiAlternatives, "send", reject_message)
    with pytest.raises(account_services.AccountEmailDeliveryError):
        account_services.send_account_otp_email(email="private-recipient@example.com", purpose=AccountOTP.Purpose.EMAIL_VERIFICATION, code="987654")
    assert "status=401, code=invalid_api_key" in caplog.text
    assert "cs_live_private_key" not in caplog.text
    assert "987654" not in caplog.text
    assert "private-recipient@example.com" not in caplog.text
