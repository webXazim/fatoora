"""Durable, encrypted account-code outbox; API timing never includes SMTP."""
import base64
from datetime import timedelta
import hashlib
import logging

from cryptography.fernet import Fernet, InvalidToken
from django.conf import settings
from django.db import transaction
from django.utils import timezone

from .models import AccountAuthRateBucket, AccountCodeDelivery, AccountEmailWorkerHeartbeat, AccountOTP

logger = logging.getLogger(__name__)


def cipher():
    key = hashlib.sha256(("cs-docs-account-code-outbox-v1:" + settings.SECRET_KEY).encode()).digest()
    return Fernet(base64.urlsafe_b64encode(key))


def queue_code(otp, code):
    AccountCodeDelivery.objects.create(otp=otp, encrypted_code=cipher().encrypt(code.encode()).decode())


def deliver_due(limit=25):
    from .services import AccountEmailDeliveryError, send_account_otp_email
    processed = 0
    AccountEmailWorkerHeartbeat.objects.update_or_create(name="account-code-delivery", defaults={"last_seen_at": timezone.now()})
    for _ in range(limit):
        with transaction.atomic():
            job = AccountCodeDelivery.objects.select_for_update(of=("self",), skip_locked=True).select_related("otp", "otp__user").filter(state="pending", available_at__lte=timezone.now()).order_by("available_at", "pk").first()
            if job is None:
                break
            otp, user = job.otp, job.otp.user
            eligible = bool(user and user.is_active and user.email.strip().lower() == otp.email)
            if otp.purpose == AccountOTP.Purpose.PASSWORDLESS_LOGIN:
                eligible = eligible and bool(user and user.is_email_verified)
            if otp.used_at or otp.is_expired or not eligible:
                job.state, job.encrypted_code = "cancelled", ""
            else:
                job.attempts += 1
                try:
                    code = cipher().decrypt(job.encrypted_code.encode()).decode()
                    send_account_otp_email(email=otp.email, purpose=otp.purpose, code=code, user=user, metadata=otp.metadata)
                except (AccountEmailDeliveryError, InvalidToken, UnicodeError):
                    job.last_error = "delivery_unavailable"
                    if job.attempts >= 3:
                        job.state, job.encrypted_code = "failed", ""
                        AccountOTP.objects.filter(pk=otp.pk, used_at__isnull=True).update(used_at=timezone.now())
                        logger.error("Account code delivery exhausted its retry limit")
                    else:
                        job.available_at = timezone.now() + timedelta(seconds=15 * 2 ** (job.attempts - 1))
                else:
                    job.state, job.encrypted_code, job.last_error = "sent", "", ""
            job.save(update_fields=["state", "encrypted_code", "attempts", "available_at", "last_error", "updated_at"])
            processed += 1
        # A slow batch must not look dead while individual deliveries progress.
        # Publish only after the delivery transaction commits.
        AccountEmailWorkerHeartbeat.objects.update_or_create(name="account-code-delivery", defaults={"last_seen_at": timezone.now()})
    AccountCodeDelivery.objects.filter(state__in=["sent", "cancelled", "failed"], updated_at__lt=timezone.now()-timedelta(days=7)).delete()
    AccountAuthRateBucket.objects.filter(window_start__lt=int(timezone.now().timestamp()) - 86400).delete()
    return processed
