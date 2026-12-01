"""Local JWTs are usable only while their registered account session is active."""
from uuid import UUID
from datetime import timedelta

from django.db import transaction
from django.db.models import Q
from rest_framework.exceptions import AuthenticationFailed, PermissionDenied
from django.conf import settings
from django.utils import timezone
from rest_framework_simplejwt.authentication import JWTAuthentication
from rest_framework_simplejwt.exceptions import InvalidToken
from rest_framework_simplejwt.serializers import TokenRefreshSerializer
from rest_framework_simplejwt.tokens import RefreshToken

from .models import AccountSession


def active_session(token, *, lock=False):
    try:
        sid = UUID(str(token.get("sid", "")))
    except (ValueError, TypeError, AttributeError):
        raise AuthenticationFailed("Session metadata is missing.", code="session_missing")
    if lock:
        from django.contrib.auth import get_user_model
        get_user_model().objects.select_for_update().filter(pk=token.get("user_id")).first()
    queryset = AccountSession.objects.select_for_update(of=("self",)) if lock else AccountSession.objects
    session = queryset.filter((Q(user__two_factor_enabled=False) & Q(user__authenticator__enabled_at__isnull=True)) | Q(metadata__mfa_verified=True)).filter(
        session_id=sid, user_id=token.get("user_id"),
        revoked_at__isnull=True, ended_at__isnull=True, user__is_active=True,
        created_at__gt=timezone.now() - timedelta(days=7),
    ).first()
    if session is None:
        raise AuthenticationFailed("Session expired. Please sign in again.", code="session_revoked")
    return session


class LocalSessionJWTAuthentication(JWTAuthentication):
    def authenticate(self, request):
        result = super().authenticate(request)
        if result and getattr(settings, "DOCGEN_REQUIRE_EMAIL_VERIFICATION", False) and not result[0].is_email_verified:
            if not request.path.startswith(("/api/v1/auth/", "/api/v1/users/me/")):
                raise PermissionDenied({"detail": "Verify your email before using this service.", "code": "email_not_verified"})
        return result

    def get_user(self, validated_token):
        user = super().get_user(validated_token)
        active_session(validated_token)
        return user


class LocalSessionTokenRefreshSerializer(TokenRefreshSerializer):
    @transaction.atomic
    def validate(self, attrs):
        token = RefreshToken(attrs["refresh"])
        session = active_session(token, lock=True)
        if session.refresh_jti != str(token.get("jti", "")):
            raise InvalidToken("Refresh token is no longer current. Please sign in again.")
        data = super().validate(attrs)
        if "refresh" in data:
            session.refresh_jti = str(RefreshToken(data["refresh"]).get("jti", ""))
            session.save(update_fields=["refresh_jti", "updated_at"])
        request = self.context.get("request")
        from .browser_sessions import establish_browser_session, may_restore_on_refresh
        if may_restore_on_refresh(request):
            establish_browser_session(request, session.user, session.session_id, session.created_at + timedelta(days=7))
        return data
