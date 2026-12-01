import pytest
from django.contrib.auth import get_user_model
from django.core.cache import cache
from rest_framework.test import APIClient

from apps.accounts import services
from apps.accounts.models import AccountOTP

pytestmark = pytest.mark.django_db


@pytest.fixture
def reset_owner(monkeypatch):
    cache.clear()
    monkeypatch.setattr(services, "_generate_otp_code", lambda: "123456")
    return get_user_model().objects.create_user(
        username="reset-steps", email="reset-steps@example.com",
        password="Original-password-123!", is_email_verified=True,
    )


def start(client, owner):
    result = client.post("/api/v1/auth/password-reset/start/", {"email": owner.email}, format="json")
    assert result.status_code == 200
    return result.data["challenge_id"]


def verify(client, owner, challenge, code="123456"):
    return client.post("/api/v1/auth/password-reset/verify/", {
        "email": owner.email, "challenge_id": challenge, "code": code,
    }, format="json")


def test_verified_code_issues_a_single_use_grant_without_changing_password(reset_owner):
    client = APIClient()
    challenge = start(client, reset_owner)
    result = verify(client, reset_owner, challenge)
    assert result.status_code == 200
    reset_owner.refresh_from_db()
    assert reset_owner.check_password("Original-password-123!")
    assert verify(client, reset_owner, challenge).status_code == 400
    payload = {"email": reset_owner.email, "reset_token": result.data["reset_token"], "password": "Changed-password-456!"}
    assert client.post("/api/v1/auth/password-reset/confirm/", payload, format="json").status_code == 200
    reset_owner.refresh_from_db()
    assert reset_owner.check_password(payload["password"])
    assert client.post("/api/v1/auth/password-reset/confirm/", payload, format="json").status_code == 400


def test_wrong_code_attempts_commit_and_retire_the_challenge(reset_owner):
    client = APIClient()
    challenge = start(client, reset_owner)
    for _ in range(5):
        assert verify(client, reset_owner, challenge, "999999").status_code == 400
    otp = AccountOTP.objects.get(user=reset_owner, purpose="password_reset")
    assert otp.attempts == 5
    assert verify(client, reset_owner, challenge).status_code == 400


def test_reset_grants_are_bound_to_the_current_password_and_email(reset_owner):
    client = APIClient()
    token = verify(client, reset_owner, start(client, reset_owner)).data["reset_token"]
    payload = {"email": "someone-else@example.com", "reset_token": token, "password": "Changed-password-456!"}
    assert client.post("/api/v1/auth/password-reset/confirm/", payload, format="json").status_code == 400
    payload["email"] = reset_owner.email
    reset_owner.set_password("Another-password-789!")
    reset_owner.save(update_fields=["password"])
    assert client.post("/api/v1/auth/password-reset/confirm/", payload, format="json").status_code == 400
