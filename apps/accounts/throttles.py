"""Atomic database budgets shared by every authentication API replica."""
import hashlib
import time

from django.db import DatabaseError, connection, transaction
from django.db.models import F
from rest_framework.exceptions import APIException
from rest_framework.throttling import SimpleRateThrottle

from .models import AccountAuthRateBucket
from .services import get_request_ip


class AuthBudgetUnavailable(APIException):
    status_code = 503
    default_detail = "Authentication is temporarily unavailable. Please try again."


class SharedAuthThrottle(SimpleRateThrottle):
    def allow_request(self, request, view):
        if self.rate is None:
            return True
        now = int(time.time())
        start = now - now % self.duration
        key = hashlib.sha256(f"{self.scope}:{get_request_ip(request)}:{start}".encode()).hexdigest()
        try:
            if connection.vendor == "postgresql":
                with connection.cursor() as cursor:
                    cursor.execute("""
                        INSERT INTO accounts_accountauthratebucket (key, window_start, attempts)
                        VALUES (%s, %s, 1)
                        ON CONFLICT (key) DO UPDATE
                        SET attempts = LEAST(accounts_accountauthratebucket.attempts + 1, %s)
                        RETURNING attempts
                    """, [key, start, self.num_requests + 1])
                    attempts = cursor.fetchone()[0]
            else:
                with transaction.atomic():
                    bucket, created = AccountAuthRateBucket.objects.get_or_create(key=key, defaults={"window_start": start, "attempts": 1})
                    if not created:
                        AccountAuthRateBucket.objects.filter(pk=key).update(attempts=F("attempts") + 1)
                        bucket.refresh_from_db()
                    attempts = bucket.attempts
        except DatabaseError:
            raise AuthBudgetUnavailable() from None
        self.retry_after = start + self.duration - now
        return attempts <= self.num_requests

    def wait(self):
        return self.retry_after


class AuthSensitiveRateThrottle(SharedAuthThrottle):
    scope = "auth_sensitive"


class AuthOTPThrottle(SharedAuthThrottle):
    scope = "auth_otp"


class AuthSocialRateThrottle(SharedAuthThrottle):
    scope = "auth_social"
