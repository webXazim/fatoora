"""Shared Django TOTP/recovery primitives. Call mutations under the account lock."""
import base64
import hashlib
import hmac
import secrets
import struct
from datetime import timedelta
from urllib.parse import quote

from cryptography.fernet import Fernet
from django.conf import settings
from django.utils import timezone

from .models import AccountAuthenticator, AccountMfaChallenge


def cipher():
    key = hashlib.sha256(("cs-authenticator-v1:" + getattr(settings, "AUTH_MFA_ENCRYPTION_KEY", settings.SECRET_KEY)).encode()).digest()
    return Fernet(base64.urlsafe_b64encode(key))


def digest(value):
    return hmac.new(getattr(settings, "AUTH_MFA_ENCRYPTION_KEY", settings.SECRET_KEY).encode(), ("cs-mfa-v1:" + value).encode(), hashlib.sha256).hexdigest()


def credential_fingerprint(user):
    return digest(str(user.pk) + ":" + user.password + ":" + user.email.strip().lower())


def context(request):
    from . import models
    if hasattr(models, "UserSession"):
        from .api.views import _client_ip
        ip = _client_ip(request)
    else:
        from .services import get_request_ip
        ip = get_request_ip(request)
    return digest(str(ip or "") + ":" + request.META.get("HTTP_USER_AGENT", "")[:512])


def enabled(user):
    return AccountAuthenticator.objects.filter(user=user, enabled_at__isnull=False).exists()


def code_at(secret, step):
    key = base64.b32decode(secret.upper() + "=" * ((-len(secret)) % 8))
    mac = hmac.new(key, struct.pack(">Q", step), hashlib.sha1).digest()
    offset = mac[-1] & 15
    return f"{(struct.unpack('>I', mac[offset:offset+4])[0] & 0x7fffffff) % 1000000:06d}"


def matching_step(secret, code):
    if len(code) != 6 or not code.isascii() or not code.isdigit():
        return None
    now = int(timezone.now().timestamp()) // 30
    for step in (now, now - 1, now + 1):
        if step >= 0 and hmac.compare_digest(code_at(secret, step), code):
            return step
    return None


def recovery_digest(user, code):
    normalized = code.upper().replace("-", "").replace(" ", "")
    return digest(str(user.pk) + ":recovery:" + normalized)


def new_recovery_codes(factor):
    values = [secrets.token_hex(12).upper() for _ in range(10)]
    codes = ["-".join(value[i:i+6] for i in range(0, 24, 6)) for value in values]
    factor.recovery_hashes = [recovery_digest(factor.user, code) for code in codes]
    factor.save(update_fields=["recovery_hashes"])
    return codes


def verify_factor(factor, code):
    step = matching_step(cipher().decrypt(factor.secret_encrypted.encode()).decode(), code.strip())
    if step is not None and step > factor.last_used_step:
        factor.last_used_step = step
        factor.save(update_fields=["last_used_step"])
        return True
    candidate = recovery_digest(factor.user, code)
    for index, stored in enumerate(factor.recovery_hashes):
        if hmac.compare_digest(stored, candidate):
            factor.recovery_hashes = factor.recovery_hashes[:index] + factor.recovery_hashes[index+1:]
            factor.save(update_fields=["recovery_hashes"])
            return True
    return False


def begin_login(user, request):
    if not enabled(user):
        return None
    token = secrets.token_urlsafe(32)
    AccountMfaChallenge.objects.filter(user=user, used_at__isnull=True).update(used_at=timezone.now())
    AccountMfaChallenge.objects.create(user=user, token_hash=digest(token), credential_fingerprint=credential_fingerprint(user), context_hash=context(request), expires_at=timezone.now() + timedelta(minutes=5))
    return {"requires_mfa": True, "challenge_token": token, "expires_in_seconds": 300}


def start_setup(user, issuer):
    factor, _ = AccountAuthenticator.objects.select_for_update().get_or_create(user=user)
    if factor.enabled_at:
        return None
    secret = base64.b32encode(secrets.token_bytes(20)).decode().rstrip("=")
    factor.pending_secret_encrypted = cipher().encrypt(secret.encode()).decode()
    factor.pending_expires_at = timezone.now() + timedelta(minutes=10)
    factor.save(update_fields=["pending_secret_encrypted", "pending_expires_at"])
    return {"secret": secret, "otpauth_uri": f"otpauth://totp/{quote(issuer+':'+user.email, safe='')}?secret={secret}&issuer={quote(issuer, safe='')}&algorithm=SHA1&digits=6&period=30", "expires_in_seconds": 600}
