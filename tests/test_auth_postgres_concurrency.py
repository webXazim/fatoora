"""Real PostgreSQL races; skipped by the SQLite smoke harness."""
from concurrent.futures import ThreadPoolExecutor

import pytest
from django.contrib.auth import get_user_model
from django.apps import apps
from django.db import close_old_connections, connection
from rest_framework.test import APIClient, APIRequestFactory

from apps.accounts import services
from apps.accounts.models import AccountSession
from apps.accounts.throttles import AuthOTPThrottle

# Explicit available_apps enables Django's TRUNCATE CASCADE for retained
# unmanaged ZATCA tables that still reference managed tables in this schema.
pytestmark = pytest.mark.django_db(transaction=True, available_apps=[app.name for app in apps.get_app_configs()])


@pytest.fixture(autouse=True)
def postgres_only():
    if connection.vendor != "postgresql":
        pytest.skip("PostgreSQL transaction test")


def test_independent_replica_budgets_are_atomic(monkeypatch):
    from apps.accounts import throttles
    monkeypatch.setattr(throttles.time, "time", lambda: 1800000000)
    def attempt(_):
        close_old_connections()
        try:
            request = APIRequestFactory().post("/", REMOTE_ADDR="192.0.2.123")
            return AuthOTPThrottle().allow_request(request, None)
        finally:
            close_old_connections()
    with ThreadPoolExecutor(max_workers=12) as workers:
        assert sum(workers.map(attempt, range(20))) == 8


def test_simultaneous_email_confirms_create_exactly_one_session(monkeypatch):
    monkeypatch.setattr(services, "_generate_otp_code", lambda: "123456")
    user = get_user_model().objects.create_user(username="concurrent-owner", email="race@example.com", is_email_verified=True)
    client = APIClient()
    challenge = client.post("/api/v1/auth/passwordless/start/", {"email": user.email}, format="json").data["challenge_id"]
    def confirm(_):
        close_old_connections()
        try:
            response = APIClient().post("/api/v1/auth/passwordless/confirm/", {"email": user.email, "challenge_id": challenge, "code": "123456"}, format="json")
            return response.status_code
        finally:
            close_old_connections()
    with ThreadPoolExecutor(max_workers=2) as workers:
        assert sorted(workers.map(confirm, range(2))) == [200, 400]
    assert AccountSession.objects.filter(user=user).count() == 1
