from datetime import timedelta
from unittest.mock import Mock

import pytest
from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.core.management.base import CommandError
from django.utils import timezone
from rest_framework.test import APIClient

from apps.accounts import services
from apps.accounts.email_delivery import cipher, deliver_due
from apps.accounts.models import AccountCodeDelivery, AccountEmailWorkerHeartbeat, AccountOTP

pytestmark = pytest.mark.django_db


@pytest.fixture
def owner(monkeypatch):
    monkeypatch.setattr(services, "_generate_otp_code", lambda: "123456")
    return get_user_model().objects.create_user(username="outbox-owner", email="outbox@example.com", is_email_verified=True)


def queue(owner):
    otp, _ = services.create_account_otp(email=owner.email, purpose="passwordless_login", user=owner, queue_email=True)
    return otp.delivery


def test_public_start_never_calls_email_transport_and_encrypts_codes(owner, monkeypatch):
    send = Mock(side_effect=AssertionError("SMTP cannot run in the request"))
    monkeypatch.setattr(services, "send_account_otp_email", send)
    client = APIClient()
    known = client.post("/api/v1/auth/passwordless/start/", {"email": owner.email}, format="json")
    unknown = client.post("/api/v1/auth/passwordless/start/", {"email": "missing@example.com"}, format="json")
    assert known.status_code == unknown.status_code == 200
    assert set(known.data) == set(unknown.data)
    assert not send.called
    assert AccountCodeDelivery.objects.count() == 2
    for job in AccountCodeDelivery.objects.all():
        assert "123456" not in job.encrypted_code
        assert cipher().decrypt(job.encrypted_code.encode()) == b"123456"


def test_worker_sends_only_an_eligible_live_code_and_erases_payload(owner, monkeypatch):
    send = Mock()
    monkeypatch.setattr(services, "send_account_otp_email", send)
    job = queue(owner)
    services.create_account_otp(email="missing@example.com", purpose="passwordless_login", user=None, queue_email=True)
    assert deliver_due() == 2
    send.assert_called_once()
    assert send.call_args.kwargs["email"] == owner.email
    job.refresh_from_db()
    assert job.state == "sent" and job.encrypted_code == ""
    assert deliver_due() == 0
    call_command("deliver_account_codes", check=True)


def test_failed_delivery_retries_three_times_then_invalidates_code(owner, monkeypatch):
    send = Mock(side_effect=services.AccountEmailDeliveryError("test failure"))
    monkeypatch.setattr(services, "send_account_otp_email", send)
    job = queue(owner)
    for attempt in range(3):
        AccountCodeDelivery.objects.filter(pk=job.pk).update(available_at=timezone.now())
        deliver_due()
        job.refresh_from_db()
        assert job.attempts == attempt + 1
    job.otp.refresh_from_db()
    assert job.state == "failed" and job.encrypted_code == ""
    assert job.otp.used_at is not None
    assert send.call_count == 3
    assert not services.verify_account_otp(email=owner.email, purpose="passwordless_login", code="123456", user=owner)[0]


@pytest.mark.parametrize("reason", ["expired", "consumed", "disabled", "email_changed"])
def test_worker_never_sends_stale_or_ineligible_code(owner, monkeypatch, reason):
    send = Mock()
    monkeypatch.setattr(services, "send_account_otp_email", send)
    job = queue(owner)
    if reason == "expired":
        AccountOTP.objects.filter(pk=job.otp_id).update(expires_at=timezone.now()-timedelta(seconds=1))
    elif reason == "consumed":
        AccountOTP.objects.filter(pk=job.otp_id).update(used_at=timezone.now())
    elif reason == "disabled":
        owner.is_active = False
        owner.save(update_fields=["is_active"])
    else:
        owner.email = "changed@example.com"
        owner.save(update_fields=["email"])
    deliver_due()
    assert not send.called
    job.refresh_from_db()
    assert job.state == "cancelled" and job.encrypted_code == ""


def test_worker_health_fails_when_heartbeat_is_stale():
    AccountEmailWorkerHeartbeat.objects.create(name="account-code-delivery", last_seen_at=timezone.now()-timedelta(minutes=2))
    with pytest.raises(CommandError):
        call_command("deliver_account_codes", check=True)


def test_worker_heartbeat_advances_between_slow_deliveries(owner, monkeypatch):
    queue(owner)
    other = get_user_model().objects.create_user(username='second-outbox-owner', email='second@example.com', is_email_verified=True)
    queue(other)
    clock = [timezone.now()]
    AccountEmailWorkerHeartbeat.objects.update_or_create(name='account-code-delivery', defaults={'last_seen_at': clock[0]-timedelta(minutes=3)})
    monkeypatch.setattr('apps.accounts.email_delivery.timezone.now', lambda: clock[0])
    calls = []
    def send(**kwargs):
        heartbeat = AccountEmailWorkerHeartbeat.objects.get(name='account-code-delivery')
        assert heartbeat.last_seen_at == clock[0]
        calls.append(True)
        clock[0] += timedelta(seconds=60)
    monkeypatch.setattr(services, 'send_account_otp_email', send)
    assert deliver_due() == 2
    assert len(calls) == 2
    call_command('deliver_account_codes', check=True)


def test_worker_health_rejects_a_future_heartbeat():
    AccountEmailWorkerHeartbeat.objects.create(name='account-code-delivery', last_seen_at=timezone.now()+timedelta(minutes=2))
    with pytest.raises(CommandError):
        call_command('deliver_account_codes', check=True)
