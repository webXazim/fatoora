"""Same authenticator/recovery endpoint behavior in Connect and Docs."""
from django.contrib.auth import get_user_model
from django.db import transaction
from django.utils import timezone
from rest_framework import permissions, serializers
from rest_framework.decorators import api_view, permission_classes, throttle_classes
from rest_framework.response import Response
from rest_framework.exceptions import AuthenticationFailed

from . import authenticator as mfa
from .models import AccountAuthenticator, AccountMfaChallenge
from .throttles import AuthSensitiveRateThrottle


class Input(serializers.Serializer):
    current_password = serializers.CharField(required=False, trim_whitespace=False, max_length=1024)
    code = serializers.CharField(required=False, trim_whitespace=True, max_length=128)
    challenge_token = serializers.CharField(required=False, max_length=128)


def values(request):
    serializer = Input(data=request.data)
    serializer.is_valid(raise_exception=True)
    return serializer.validated_data


def verified(user):
    return bool(getattr(user, "email_verified", getattr(user, "is_email_verified", False)))


def session_proof(request):
    from . import models
    from datetime import timedelta
    if hasattr(models, "UserSession"):
        sid = request.auth.get("session_id") if request.auth else None
        return models.UserSession.objects.select_for_update().filter(pk=sid, user=request.user, revoked_at__isnull=True, expires_at__gt=timezone.now()).first() if sid else None
    sid = request.auth.get("sid") if request.auth else None
    return models.AccountSession.objects.select_for_update().filter(session_id=sid, user=request.user, revoked_at__isnull=True, ended_at__isnull=True, created_at__gt=timezone.now()-timedelta(days=7)).first() if sid else None


def current_account(request):
    """Recheck the authenticated actor after taking the account mutation lock."""
    previous = request.user
    current = get_user_model().objects.select_for_update().get(pk=previous.pk)
    if not current.is_active or current.password != previous.password or current.email != previous.email:
        raise AuthenticationFailed("Account credentials changed. Sign in again.")
    request.user = current
    session = session_proof(request)
    proof = bool(getattr(session, "mfa_verified", False) or getattr(session, "metadata", {}).get("mfa_verified"))
    if session is None or ((mfa.enabled(current) or getattr(current, "two_factor_enabled", False)) and not proof):
        raise AuthenticationFailed("Session expired. Sign in again.")
    return current


def changed(request, enabled):
    current = session_proof(request)
    if hasattr(current, "mfa_verified"):
        current.mfa_verified = enabled
        current.save(update_fields=["mfa_verified"])
    elif current:
        current.metadata = {**current.metadata, "mfa_verified": enabled}
        current.save(update_fields=["metadata"])
    if hasattr(request.user, "two_factor_enabled"):
        request.user.two_factor_enabled = enabled
        request.user.save(update_fields=["two_factor_enabled"])
    AccountMfaChallenge.objects.filter(user=request.user, used_at__isnull=True).update(used_at=timezone.now())
    if hasattr(request.user, "email_verified"):
        from .api.views import _revoke_user_sessions
        _revoke_user_sessions(request.user, exclude_session_id=current.pk if current else None)
    else:
        from .services import revoke_account_credentials
        revoke_account_credentials(user=request.user, exclude_session_id=current.session_id if current else None)
    if current and hasattr(request, "session"):
        request.session["account_mfa_sid"] = str(getattr(current, "session_id", current.pk))


def error():
    return Response({"detail": "Unable to verify these credentials."}, status=400)


@api_view(["GET"])
def status(request):
    factor = AccountAuthenticator.objects.filter(user=request.user).first()
    return Response({"enabled": bool(factor and factor.enabled_at), "recovery_codes_remaining": len(factor.recovery_hashes) if factor else 0, "has_password": request.user.has_usable_password()})


@api_view(["POST"])
@throttle_classes([AuthSensitiveRateThrottle])
@transaction.atomic
def revoke_others(request):
    current_account(request)
    current = session_proof(request)
    if current is None:
        return error()
    if hasattr(current, "mfa_verified"):
        from .api.views import _revoke_user_sessions
        count = _revoke_user_sessions(request.user, exclude_session_id=current.pk)
    else:
        from .models import AccountSession
        from .services import revoke_account_credentials
        count = AccountSession.objects.filter(user=request.user, revoked_at__isnull=True, ended_at__isnull=True).exclude(pk=current.pk).count()
        revoke_account_credentials(user=request.user, exclude_session_id=current.session_id)
    return Response({"revoked": count})


@api_view(["POST"])
@throttle_classes([AuthSensitiveRateThrottle])
@transaction.atomic
def setup(request):
    data = values(request)
    current_account(request)
    if not verified(request.user) or not request.user.check_password(data.get("current_password", "")):
        return error()
    issuer = "CS Connect" if hasattr(request.user, "email_verified") else "CS Fatoora"
    result = mfa.start_setup(request.user, issuer)
    return Response(result) if result else Response({"detail": "Authenticator already enabled."}, status=409)


@api_view(["POST"])
@throttle_classes([AuthSensitiveRateThrottle])
@transaction.atomic
def enable(request):
    data = values(request)
    current_account(request)
    factor = AccountAuthenticator.objects.select_for_update().filter(user=request.user, enabled_at__isnull=True, pending_expires_at__gt=timezone.now()).first()
    if factor is None or not request.user.check_password(data.get("current_password", "")):
        return error()
    secret = mfa.cipher().decrypt(factor.pending_secret_encrypted.encode()).decode()
    step = mfa.matching_step(secret, data.get("code", ""))
    if step is None:
        return error()
    factor.secret_encrypted, factor.pending_secret_encrypted = factor.pending_secret_encrypted, ""
    factor.pending_expires_at, factor.enabled_at, factor.last_used_step = None, timezone.now(), step
    factor.save()
    codes = mfa.new_recovery_codes(factor)
    changed(request, True)
    return Response({"enabled": True, "recovery_codes": codes})


@api_view(["POST"])
@throttle_classes([AuthSensitiveRateThrottle])
@transaction.atomic
def disable(request):
    data = values(request)
    current_account(request)
    factor = AccountAuthenticator.objects.select_for_update().filter(user=request.user, enabled_at__isnull=False).first()
    if factor is None or not request.user.check_password(data.get("current_password", "")) or not mfa.verify_factor(factor, data.get("code", "")):
        return error()
    factor.delete()
    changed(request, False)
    return Response({"enabled": False})


@api_view(["POST"])
@throttle_classes([AuthSensitiveRateThrottle])
@transaction.atomic
def recovery(request):
    data = values(request)
    current_account(request)
    factor = AccountAuthenticator.objects.select_for_update().filter(user=request.user, enabled_at__isnull=False).first()
    if factor is None or not request.user.check_password(data.get("current_password", "")) or not mfa.verify_factor(factor, data.get("code", "")):
        return error()
    codes = mfa.new_recovery_codes(factor)
    changed(request, True)
    return Response({"recovery_codes": codes})


@api_view(["POST"])
@permission_classes([permissions.AllowAny])
@throttle_classes([AuthSensitiveRateThrottle])
@transaction.atomic
def login(request):
    data = values(request)
    hashed = mfa.digest(data.get("challenge_token", ""))
    owner = AccountMfaChallenge.objects.filter(token_hash=hashed).values("user_id")[:1]
    user = get_user_model().objects.select_for_update().filter(pk=owner, is_active=True).first()
    if user is None or not verified(user):
        return error()
    challenge = AccountMfaChallenge.objects.select_for_update().filter(token_hash=hashed, user=user, used_at__isnull=True, expires_at__gt=timezone.now(), attempts__lt=5).first()
    factor = AccountAuthenticator.objects.select_for_update().filter(user=user, enabled_at__isnull=False).first()
    if challenge is None or factor is None:
        return error()
    challenge.attempts += 1
    good = challenge.context_hash == mfa.context(request) and challenge.credential_fingerprint == mfa.credential_fingerprint(user) and mfa.verify_factor(factor, data.get("code", ""))
    if good or challenge.attempts >= 5:
        challenge.used_at = timezone.now()
    challenge.save(update_fields=["attempts", "used_at"])
    if not good:
        return error()
    if hasattr(user, "email_verified"):
        from .api.views import _issue_session_tokens
        result = _issue_session_tokens(user=user, request=request, mfa_verified=True)
    else:
        from .services import create_account_session, ensure_default_business_for_user
        from apps.api.v1.views.auth import _token_payload, _profile_payload
        from django.contrib.auth import login as establish_session
        ensure_default_business_for_user(user)
        session = create_account_session(user=user, request=request, metadata={"mfa_verified": True})
        establish_session(request, user, backend="django.contrib.auth.backends.ModelBackend")
        request.session["account_mfa_sid"] = str(session.session_id)
        result = {**_token_payload(user, account_session=session), "user": _profile_payload(user)}
    return Response(result)
