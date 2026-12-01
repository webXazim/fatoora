from __future__ import annotations

import hashlib
import secrets
from datetime import timedelta

from urllib.parse import urlencode
from uuid import UUID, uuid4

from django.conf import settings
from django.utils.cache import patch_vary_headers
from django.contrib.sites.models import Site
from django.contrib.auth import authenticate, get_user_model, login as establish_django_session, logout as end_django_session
from django.contrib.auth.password_validation import validate_password
from django.db import transaction
from django.utils import timezone
from django.utils.text import slugify
from rest_framework_simplejwt.exceptions import TokenError
from rest_framework_simplejwt.tokens import RefreshToken
from oauth2_provider.contrib.rest_framework import OAuth2Authentication, TokenHasScope

try:
    from allauth.account.models import EmailAddress
except ImportError:  # pragma: no cover - allauth is a project dependency.
    EmailAddress = None

try:
    from allauth.socialaccount.models import SocialAccount, SocialApp
except ImportError:  # pragma: no cover
    SocialAccount = None
    SocialApp = None


from apps.accounts.models import AccountOTP, AccountSecurityEvent, AccountSocialProviderSetting, FederatedIdentity
from apps.accounts.authentication import LocalSessionJWTAuthentication, active_session
from apps.accounts.federation import callback_response, consume_ticket, federation_is_configured, federation_peer_origin, get_ticket, start_response
from apps.accounts.throttles import AuthOTPThrottle, AuthSensitiveRateThrottle, AuthSocialRateThrottle
from apps.accounts.services import (
    AccountEmailDeliveryError,
    LoginLocked,
    OTPRateLimited,
    OTPResendTooSoon,
    assert_login_not_locked,
    create_account_otp,
    create_account_session,
    end_current_account_session,
    ensure_default_business_for_user,
    get_account_security_policy,
    get_current_session_id,
    has_verified_mfa_session,
    log_security_event,
    public_security_policy_payload,
    revoke_account_session,
    revoke_account_credentials,
    serialize_account_session,
    send_account_notification_email,
    sync_allauth_email_verification,
    touch_current_account_session,
    verify_account_otp,
)
from rest_framework import permissions, serializers, status
from rest_framework.authentication import SessionAuthentication
from rest_framework.decorators import api_view, authentication_classes, permission_classes, throttle_classes
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.zatca.services.phase2.ui_access import build_phase2_ui_access_policy


class FederationUserInfoView(APIView):
    """OIDC userinfo with an immutable subject and verified-email signal."""
    authentication_classes = [OAuth2Authentication]
    permission_classes = [permissions.IsAuthenticated, TokenHasScope]
    required_scopes = ["openid", "email", "profile"]

    def get(self, request):
        user = request.user
        return Response({
            "sub": str(user.pk),
            "email": user.email,
            "email_verified": bool(user.is_email_verified),
            "name": user.full_name or user.get_full_name() or user.email,
            "preferred_username": user.username,
        })


@api_view(["GET"])
@permission_classes([permissions.AllowAny])
def federation_status(request):
    enabled = federation_is_configured()
    session_url = f"{federation_peer_origin()}/api/v1/accounts/federation/session-account/" if enabled else ""
    return Response({"enabled": enabled, "session_account_url": session_url})


def _establish_browser_session(request, user, account_session):
    establish_django_session(request, user, backend="django.contrib.auth.backends.ModelBackend")
    request.session["account_mfa_sid"] = str(account_session.session_id)


@api_view(["POST"])
@authentication_classes([LocalSessionJWTAuthentication])
@permission_classes([permissions.IsAuthenticated])
def browser_session_sync(request):
    from datetime import timedelta
    from apps.accounts.browser_sessions import establish_browser_session
    session = active_session(request.auth)
    establish_browser_session(request, request.user, session.session_id, session.created_at + timedelta(days=7))
    return Response({"detail": "Browser sign-in session synchronized."})


def _browser_account_session(request):
    from apps.accounts.models import AccountSession
    cookie_session = getattr(request, "session", {})
    try:
        sid = UUID(str(cookie_session.get("account_mfa_sid")))
        uid = int(cookie_session.get("_auth_user_id"))
    except (ValueError, TypeError, AttributeError):
        return None
    return AccountSession.objects.filter(session_id=sid, user_id=uid).first()


def _has_active_browser_session(request, user):
    session = _browser_account_session(request)
    if not session or session.user_id != user.pk or not session.is_active:
        return False
    from apps.accounts import authenticator
    return not (user.two_factor_enabled or authenticator.enabled(user)) or bool(session.metadata.get("mfa_verified"))


@api_view(["GET"])
@authentication_classes([SessionAuthentication])
@permission_classes([permissions.AllowAny])
def federation_session_account(request):
    origin = str(request.headers.get("Origin") or "").rstrip("/")
    presence_only = request.query_params.get("presence") == "1"
    trusted_origins = {"https://connect.crescentsphere.com", "https://docs.crescentsphere.com", "https://mail.crescentsphere.com", "https://mailer.crescentsphere.com", "https://notes.crescentsphere.com", "https://keylang.crescentsphere.com"}
    if presence_only:
        # Native issuer discovery must not depend on upstream provider credentials.
        allowed = origin in trusted_origins
    else:
        try:
            allowed = origin == federation_peer_origin()
        except Exception:
            return Response({"detail": "Unavailable."}, status=status.HTTP_404_NOT_FOUND)
    if not allowed:
        return Response({"detail": "Unavailable."}, status=status.HTTP_403_FORBIDDEN)
    user = request.user
    payload: dict[str, object] = {"signed_in": bool(user.is_authenticated and user.is_active and user.is_email_verified and (not presence_only or not user.created_via_federation) and _has_active_browser_session(request, user))}
    if payload["signed_in"] and not presence_only:
        payload["account"] = {
            "provider": "notes",
            "email": user.email,
            "name": user.full_name or user.get_full_name() or user.email,
        }
    response = Response(payload)
    response["Access-Control-Allow-Origin"] = origin
    response["Access-Control-Allow-Credentials"] = "true"
    response["Cache-Control"] = "no-store, private"
    patch_vary_headers(response, ("Origin", "Cookie"))
    return response


@api_view(["POST"])
@permission_classes([permissions.AllowAny])
def federation_start(request):
    return start_response(str(request.data.get("next") or "/"), str(request.data.get("identity_provider") or "connect"))


@api_view(["GET"])
@permission_classes([permissions.AllowAny])
def federation_callback(request):
    return callback_response(request)


@api_view(["POST"])
@permission_classes([permissions.AllowAny])
@transaction.atomic
def federation_complete(request):
    ticket = str(request.data.get("ticket") or "")
    payload = get_ticket(ticket)
    provider = str(payload["provider"])
    profile = payload["profile"]
    subject = str(profile["sub"])
    email = get_user_model().objects.normalize_email(str(profile["email"])).lower()
    identity = FederatedIdentity.objects.select_related("user").filter(provider=provider, subject=subject).first()
    if identity:
        user = identity.user
    else:
        existing = get_user_model().objects.filter(email__iexact=email).first()
        if existing:
            if not request.user.is_authenticated or request.user.pk != existing.pk:
                return Response({
                    "detail": "This email already has a CS Fatoora account. Sign in to that account once to link CS Connect.",
                    "code": "local_account_link_required",
                    "email": email,
                }, status=status.HTTP_409_CONFLICT)
            user = get_user_model().objects.select_for_update().get(pk=existing.pk)
            from datetime import timedelta
            from apps.accounts.models import AccountSession
            sid = get_current_session_id(request) or getattr(request, "session", {}).get("account_mfa_sid")
            source = AccountSession.objects.filter(user=user, session_id=sid, revoked_at__isnull=True, ended_at__isnull=True, created_at__gt=timezone.now()-timedelta(days=7)).first()
            from apps.accounts import authenticator
            factor_required = authenticator.enabled(user) or user.two_factor_enabled
            if user.password != request.user.password or source is None or (factor_required and not source.metadata.get("mfa_verified")):
                return Response({"detail": "Sign in locally again before linking CS Connect.", "code": "local_account_link_required", "email": email}, status=status.HTTP_409_CONFLICT)
        else:
            base = slugify(str(profile.get("preferred_username") or email.split("@", 1)[0]))[:130] or "notes-user"
            username = base
            suffix = 1
            while get_user_model().objects.filter(username=username).exists():
                suffix += 1
                username = f"{base[:140-len(str(suffix))]}-{suffix}"
            user = get_user_model().objects.create(
                username=username,
                email=email,
                full_name=str(profile.get("name") or "")[:255],
                is_email_verified=True,
                created_via_federation=True,
            )
            user.set_unusable_password()
            user.save(update_fields=["password"])
            from apps.billing.trials import start_signup_trial
            start_signup_trial(user)
        conflict = FederatedIdentity.objects.filter(user=user, provider=provider).exclude(subject=subject).exists()
        if conflict:
            return Response({"detail": "A different provider account is already linked.", "code": "provider_already_linked"}, status=status.HTTP_409_CONFLICT)
        identity, _ = FederatedIdentity.objects.get_or_create(
            provider=provider,
            subject=subject,
            defaults={"user": user, "email_at_link": email},
        )
    user = get_user_model().objects.select_for_update().get(pk=user.pk)
    if not user.is_active:
        return Response({"detail": "This CS Fatoora account is inactive."}, status=status.HTTP_403_FORBIDDEN)
    mfa_verified = has_verified_mfa_session(request, user)
    from apps.accounts import authenticator
    if authenticator.enabled(user) and not mfa_verified:
        consume_ticket(ticket)
        return Response({**authenticator.begin_login(user, request), "provider_account": {"provider": provider, "email": email, "name": str(profile.get("name") or email)[:255]}})
    if user.two_factor_enabled and not mfa_verified:
        return Response({"detail": "This CS Fatoora account requires local verification. Sign in with your password or an email code.", "code": "local_mfa_required"}, status=status.HTTP_403_FORBIDDEN)
    identity.last_login_at = timezone.now()
    identity.save(update_fields=["last_login_at", "updated_at"])
    ensure_default_business_for_user(user)
    account_session = create_account_session(user=user, request=request, metadata={"mfa_verified": mfa_verified})
    _establish_browser_session(request, user, account_session)
    consume_ticket(ticket)
    return Response({
        **_token_payload(user, account_session=account_session),
        "user": _profile_payload(user),
        "provider_account": {
            "provider": provider,
            "email": email,
            "name": str(profile.get("name") or email)[:255],
        },
    })


def _token_payload(user, *, account_session=None) -> dict[str, str]:
    from apps.accounts import authenticator
    if (user.two_factor_enabled or authenticator.enabled(user)) and not (account_session and account_session.metadata.get("mfa_verified")):
        from rest_framework.exceptions import PermissionDenied
        raise PermissionDenied("Complete local account verification before signing in.")
    refresh = RefreshToken.for_user(user)
    if account_session is not None:
        refresh["sid"] = str(account_session.session_id)
        account_session.refresh_jti = str(refresh.get("jti", ""))
        account_session.save(update_fields=["refresh_jti", "updated_at"])
    payload = {"refresh": str(refresh), "access": str(refresh.access_token)}
    if account_session is not None:
        payload["session_id"] = str(account_session.session_id)
    return payload


def _profile_payload(user) -> dict[str, object]:
    full_name = getattr(user, "full_name", "") or user.get_full_name() or user.get_username()
    parts = str(full_name or "").split()
    return {
        "id": str(user.pk),
        "username": user.get_username(),
        "email": user.email,
        "display_name": full_name,
        "full_name": getattr(user, "full_name", ""),
        "first_name": getattr(user, "first_name", ""),
        "last_name": getattr(user, "last_name", ""),
        "derived_first_name": parts[0] if parts else "",
        "derived_last_name": " ".join(parts[1:]) if len(parts) > 1 else "",
        "phone_number": getattr(user, "phone_number", ""),
        "job_title": getattr(user, "job_title", ""),
        "preferred_language": getattr(user, "preferred_language", "en"),
        "preferred_timezone": getattr(user, "preferred_timezone", "Asia/Riyadh"),
        "email_notifications": bool(getattr(user, "email_notifications", True)),
        "product_updates": bool(getattr(user, "product_updates", True)),
        "compact_ui": bool(getattr(user, "compact_ui", False)),
        "default_landing_page": getattr(user, "default_landing_page", "dashboard"),
        "document_creation_landing_page": getattr(user, "document_creation_landing_page", "general_documents"),
        "last_password_change_at": user.last_password_change_at.isoformat() if getattr(user, "last_password_change_at", None) else None,
        "two_factor_enabled": bool(getattr(user, "two_factor_enabled", False)),
        "email_verified": bool(getattr(user, "is_email_verified", False)),
        "is_email_verified": bool(getattr(user, "is_email_verified", False)),
        "created_at": user.date_joined.isoformat() if getattr(user, "date_joined", None) else None,
        "date_joined": user.date_joined.isoformat() if getattr(user, "date_joined", None) else None,
        "last_login": user.last_login.isoformat() if getattr(user, "last_login", None) else None,
        "is_active": bool(getattr(user, "is_active", True)),
        "is_staff": bool(getattr(user, "is_staff", False)),
        "is_superuser": bool(getattr(user, "is_superuser", False)),
        "zatca_phase2_ui_policy": build_phase2_ui_access_policy(user).as_dict(),
        "zatca_phase2_role": build_phase2_ui_access_policy(user).role,
        "can_view_zatca_technical_details": build_phase2_ui_access_policy(user).can_view_technical_details,
    }


def _unique_username(email: str) -> str:
    User = get_user_model()
    base = slugify(email.split("@", 1)[0])[:140] or "user"
    candidate = base
    suffix = 1
    while User.objects.filter(username=candidate).exists():
        suffix += 1
        candidate = f"{base[:140 - len(str(suffix)) - 1]}-{suffix}"
    return candidate[:150]


def _should_expose_debug_codes() -> bool:
    """Expose OTP codes only when explicitly allowed for local QA.

    This keeps debug OTP payloads out of staging/production even if a deployment
    accidentally enables DEBUG. Production settings also fail-fast when this flag
    is enabled.
    """

    return bool(getattr(settings, "DEBUG", False)) and bool(getattr(settings, "DOCGEN_EXPOSE_DEBUG_OTP_CODES", False))

def _otp_rate_limited_response(exc: OTPResendTooSoon) -> Response:
    return Response(
        {
            "detail": str(exc),
            "wait_seconds": exc.wait_seconds,
        },
        status=status.HTTP_429_TOO_MANY_REQUESTS,
    )


def _create_otp_or_429(**kwargs):
    try:
        return create_account_otp(**kwargs)
    except (OTPResendTooSoon, OTPRateLimited) as exc:
        return _otp_rate_limited_response(exc)
    except AccountEmailDeliveryError:
        return Response(
            {
                "detail": "We could not send the verification email. Please try again shortly.",
                "code": "email_delivery_unavailable",
                "retryable": True,
            },
            status=status.HTTP_503_SERVICE_UNAVAILABLE,
        )


def _login_locked_response(exc: LoginLocked) -> Response:
    return Response(
        {
            "detail": str(exc),
            "wait_seconds": exc.wait_seconds,
        },
        status=status.HTTP_429_TOO_MANY_REQUESTS,
    )


def _frontend_callback_url() -> str:
    base_url = getattr(settings, "DOCGEN_FRONTEND_BASE_URL", "").strip().rstrip("/")
    callback_path = getattr(settings, "DOCGEN_SOCIAL_LOGIN_CALLBACK_PATH", "/auth/social/callback").strip() or "/auth/social/callback"
    if not callback_path.startswith("/"):
        callback_path = f"/{callback_path}"
    return f"{base_url}{callback_path}" if base_url else callback_path


def _social_app_configured(provider: str) -> bool:
    if SocialApp is None:
        return False
    try:
        site = Site.objects.get_current()
        return SocialApp.objects.filter(provider=provider, sites=site).exists() or SocialApp.objects.filter(provider=provider, sites__isnull=True).exists()
    except Exception:
        return SocialApp.objects.filter(provider=provider).exists()


def _social_provider_payload(setting: AccountSocialProviderSetting, *, request=None, user=None) -> dict[str, object]:
    provider = setting.provider
    callback_url = _frontend_callback_url()
    auth_url = f"/accounts/{provider}/login/?{urlencode({'process': 'login', 'next': callback_url})}"
    if request is not None:
        auth_url = request.build_absolute_uri(auth_url)
    connected = False
    account_email = ""
    if user is not None and SocialAccount is not None:
        account = SocialAccount.objects.filter(user=user, provider=provider).first()
        connected = account is not None
        account_email = (getattr(account, "extra_data", {}) or {}).get("email", "") if account is not None else ""
    return {
        "id": provider,
        "provider": provider,
        "label": setting.get_provider_display(),
        "button_label": setting.button_label or f"Continue with {setting.get_provider_display()}",
        "description": setting.description,
        "enabled": bool(setting.is_active),
        "allow_login": bool(setting.allow_login),
        "allow_signup": bool(setting.allow_signup),
        "configured": _social_app_configured(provider),
        "auth_url": auth_url,
        "connected": connected,
        "account_email": account_email,
    }



class LoginSerializer(serializers.Serializer):
    email = serializers.EmailField(max_length=254)
    password = serializers.CharField(trim_whitespace=False, max_length=1024)


class LogoutSerializer(serializers.Serializer):
    refresh = serializers.CharField(required=False, allow_blank=True)


class SignupSerializer(serializers.Serializer):
    email = serializers.EmailField()
    password = serializers.CharField(trim_whitespace=False, min_length=12)
    full_name = serializers.CharField(required=False, allow_blank=True, max_length=255)
    business_name = serializers.CharField(required=False, allow_blank=True, max_length=255)

    def validate_email(self, value: str) -> str:
        email = value.strip().lower()
        if get_user_model().objects.filter(email=email).exists():
            raise serializers.ValidationError("A user with this email already exists.")
        return email

    def validate_password(self, value: str) -> str:
        validate_password(value)
        return value


class OTPSendSerializer(serializers.Serializer):
    email = serializers.EmailField(required=False)
    purpose = serializers.ChoiceField(choices=AccountOTP.Purpose.choices)


class OTPVerifySerializer(serializers.Serializer):
    email = serializers.EmailField()
    purpose = serializers.ChoiceField(choices=AccountOTP.Purpose.choices)
    code = serializers.RegexField(r"\A[0-9]{6}\Z", trim_whitespace=False)


class PasswordResetStartSerializer(serializers.Serializer):
    email = serializers.EmailField()


class PasswordResetConfirmSerializer(serializers.Serializer):
    email = serializers.EmailField()
    code = serializers.RegexField(r"\A[0-9]{6}\Z", trim_whitespace=False, required=False)
    reset_token = serializers.CharField(max_length=128, required=False, trim_whitespace=False)
    password = serializers.CharField(trim_whitespace=False, min_length=12)

    def validate(self, attrs):
        if bool(attrs.get("code")) == bool(attrs.get("reset_token")):
            raise serializers.ValidationError("Provide a reset token or a reset code.")
        return attrs

    def validate_password(self, value: str) -> str:
        validate_password(value)
        return value




class PasswordlessStartSerializer(serializers.Serializer):
    email = serializers.EmailField()


class PasswordlessConfirmSerializer(serializers.Serializer):
    email = serializers.EmailField()
    code = serializers.RegexField(r"^[0-9]{6}$")
    challenge_id = serializers.UUIDField()


class TwoFactorLoginConfirmSerializer(serializers.Serializer):
    email = serializers.EmailField()
    code = serializers.CharField(min_length=4, max_length=12)


class TwoFactorSettingsStartSerializer(serializers.Serializer):
    enabled = serializers.BooleanField()


class TwoFactorSettingsConfirmSerializer(serializers.Serializer):
    code = serializers.CharField(min_length=4, max_length=12)
    enabled = serializers.BooleanField()


class SocialDisconnectSerializer(serializers.Serializer):
    provider = serializers.CharField(max_length=32)

    def validate_provider(self, value):
        allowed = {choice[0] for choice in AccountSocialProviderSetting.Provider.choices} | {"messenger"}
        if value not in allowed:
            raise serializers.ValidationError("Unsupported login provider.")
        return value

class ChangeEmailStartSerializer(serializers.Serializer):
    new_email = serializers.EmailField()
    confirm_new_email = serializers.EmailField(required=False)
    password = serializers.CharField(trim_whitespace=False, max_length=1024)

    def validate(self, attrs):
        new_email = attrs["new_email"].strip().lower()
        confirm = attrs.get("confirm_new_email")
        if confirm and confirm.strip().lower() != new_email:
            raise serializers.ValidationError({"confirm_new_email": "Email addresses do not match."})
        if get_user_model().objects.filter(email=new_email).exclude(pk=self.context["request"].user.pk).exists():
            raise serializers.ValidationError({"new_email": "This email is already in use."})
        attrs["new_email"] = new_email
        return attrs


class ChangeEmailConfirmSerializer(serializers.Serializer):
    new_email = serializers.EmailField()
    code = serializers.CharField(min_length=4, max_length=12)


class ProfileUpdateSerializer(serializers.Serializer):
    full_name = serializers.CharField(required=False, allow_blank=True, max_length=255)
    first_name = serializers.CharField(required=False, allow_blank=True, max_length=150)
    last_name = serializers.CharField(required=False, allow_blank=True, max_length=150)
    username = serializers.CharField(required=False, allow_blank=True, max_length=150)
    phone_number = serializers.CharField(required=False, allow_blank=True, max_length=32)
    job_title = serializers.CharField(required=False, allow_blank=True, max_length=120)
    preferred_language = serializers.CharField(required=False, allow_blank=True, max_length=24)
    preferred_timezone = serializers.CharField(required=False, allow_blank=True, max_length=64)
    email_notifications = serializers.BooleanField(required=False)
    product_updates = serializers.BooleanField(required=False)
    compact_ui = serializers.BooleanField(required=False)
    default_landing_page = serializers.CharField(required=False, allow_blank=True, max_length=64)
    document_creation_landing_page = serializers.CharField(required=False, allow_blank=True, max_length=64)

    def validate_username(self, value: str) -> str:
        username = value.strip()
        if not username:
            return username
        user = self.context["request"].user
        if get_user_model().objects.filter(username=username).exclude(pk=user.pk).exists():
            raise serializers.ValidationError("This username is already taken.")
        return username


@api_view(["POST"])
@permission_classes([permissions.AllowAny])
@throttle_classes([AuthSensitiveRateThrottle])
@transaction.atomic
def login(request):
    serializer = LoginSerializer(data=request.data)
    serializer.is_valid(raise_exception=True)

    email = serializer.validated_data["email"].strip().lower()
    try:
        assert_login_not_locked(email=email, request=request)
    except LoginLocked as exc:
        return _login_locked_response(exc)

    user = authenticate(
        request=request,
        username=email,
        email=email,
        password=serializer.validated_data["password"],
    )
    if user is None:
        log_security_event(event_type=AccountSecurityEvent.EventType.SIGN_IN_FAILED, title="Failed sign-in", detail=f"Failed sign-in for {email}.", request=request, metadata={"email": email})
        return Response({"detail": "Unable to log in with the provided credentials."}, status=status.HTTP_400_BAD_REQUEST)
    current = get_user_model().objects.select_for_update().get(pk=user.pk)
    if current.password != user.password or current.email != user.email:
        return Response({"detail": "Account credentials changed. Sign in again."}, status=status.HTTP_400_BAD_REQUEST)
    user = current
    if not user.is_active:
        return Response({"detail": "This account is inactive."}, status=status.HTTP_403_FORBIDDEN)

    policy = get_account_security_policy()
    if (bool(policy.require_email_verification_for_login) or getattr(settings, "DOCGEN_REQUIRE_EMAIL_VERIFICATION", False)) and not bool(getattr(user, "is_email_verified", False)):
        otp_result = _create_otp_or_429(
            email=email,
            purpose=AccountOTP.Purpose.EMAIL_VERIFICATION,
            user=user,
            request=request,
            metadata={"login_email_verification": True},
        )
        if isinstance(otp_result, Response):
            return otp_result
        otp, code = otp_result
        payload = {
            "requires_email_verification": True,
            "email": email,
            "detail": "Verify your email with the code we sent before signing in.",
            "otp_expires_at": otp.expires_at.isoformat(),
        }
        if _should_expose_debug_codes():
            payload["debug_code"] = code
        return Response(payload, status=status.HTTP_202_ACCEPTED)

    from apps.accounts import authenticator
    challenge = authenticator.begin_login(user, request)
    if challenge:
        return Response(challenge, status=status.HTTP_202_ACCEPTED)
    if bool(getattr(user, "two_factor_enabled", False)):
        otp_result = _create_otp_or_429(
            email=email,
            purpose=AccountOTP.Purpose.TWO_FACTOR_LOGIN,
            user=user,
            request=request,
            metadata={"login_challenge": True},
        )
        if isinstance(otp_result, Response):
            return otp_result
        otp, code = otp_result
        payload = {
            "requires_2fa": True,
            "email": email,
            "detail": "Enter the two-factor code sent to your email to finish signing in.",
            "otp_expires_at": otp.expires_at.isoformat(),
        }
        if _should_expose_debug_codes():
            payload["debug_code"] = code
        return Response(payload, status=status.HTTP_202_ACCEPTED)

    ensure_default_business_for_user(user)
    user.last_login = timezone.now()
    user.save(update_fields=["last_login"])
    account_session = create_account_session(user=user, request=request)
    _establish_browser_session(request, user, account_session)
    log_security_event(user=user, event_type=AccountSecurityEvent.EventType.SIGN_IN, title="Successful sign-in", detail="Signed in with email and password.", request=request)
    return Response({**_token_payload(user, account_session=account_session), "user": _profile_payload(user)})


@api_view(["POST"])
@authentication_classes([])
@permission_classes([permissions.AllowAny])
@throttle_classes([AuthSensitiveRateThrottle])
def browser_session_logout(request):
    # A stale/expired bearer token must never block clearing browser sign-in.
    session = _browser_account_session(request)
    if session is not None:
        from apps.accounts.models import AccountSession
        from apps.accounts.services import _blacklist_refresh_jti
        now = timezone.now()
        AccountSession.objects.filter(pk=session.pk, ended_at__isnull=True).update(ended_at=now, revoked_at=now)
        _blacklist_refresh_jti(session.refresh_jti)
    end_django_session(request)
    return Response({"detail": "Browser sign-in session ended."})


@api_view(["POST"])
@throttle_classes([AuthSensitiveRateThrottle])
def logout(request):
    user = request.user
    serializer = LogoutSerializer(data=request.data)
    serializer.is_valid(raise_exception=True)
    refresh_token = serializer.validated_data.get("refresh")
    if refresh_token:
        try:
            RefreshToken(refresh_token).blacklist()
        except (AttributeError, TokenError, Exception):
            # AttributeError covers installations without the JWT blacklist app;
            # TokenError covers invalid/expired tokens. Logout should remain idempotent.
            pass
    end_current_account_session(request)
    end_django_session(request)
    log_security_event(
        user=user,
        event_type=AccountSecurityEvent.EventType.SIGN_OUT,
        title="Signed out",
        detail="Refresh token was revoked where supported.",
        request=request,
    )
    return Response({"detail": "Signed out successfully."})


@api_view(["POST"])
@permission_classes([permissions.AllowAny])
@throttle_classes([AuthSensitiveRateThrottle])
@transaction.atomic
def signup(request):
    serializer = SignupSerializer(data=request.data)
    serializer.is_valid(raise_exception=True)
    policy = get_account_security_policy()
    if not bool(policy.allow_signup):
        return Response({"detail": "New account registration is temporarily unavailable."}, status=status.HTTP_403_FORBIDDEN)

    email = serializer.validated_data["email"]
    full_name = serializer.validated_data.get("full_name", "").strip()
    User = get_user_model()
    user = User.objects.create_user(
        username=_unique_username(email),
        email=email,
        password=serializer.validated_data["password"],
        full_name=full_name,
        is_email_verified=False,
        last_password_change_at=timezone.now(),
    )
    if EmailAddress is not None:
        EmailAddress.objects.get_or_create(user=user, email=email, defaults={"primary": True, "verified": False})
    ensure_default_business_for_user(user)
    log_security_event(user=user, event_type=AccountSecurityEvent.EventType.SIGN_UP, title="Account created", detail="Created account and workspace.", request=request)
    from apps.billing.trials import start_signup_trial
    start_signup_trial(user)
    otp_result = _create_otp_or_429(email=email, purpose=AccountOTP.Purpose.EMAIL_VERIFICATION, user=user, request=request)
    if isinstance(otp_result, Response):
        if otp_result.status_code >= 500:
            # Signup is atomic: do not leave behind a half-created account whose
            # mandatory verification message was never accepted for delivery.
            transaction.set_rollback(True)
        return otp_result
    otp, code = otp_result
    account_session = create_account_session(user=user, request=request)
    _establish_browser_session(request, user, account_session)
    payload = {**_token_payload(user, account_session=account_session), "user": _profile_payload(user), "otp_expires_at": otp.expires_at.isoformat()}
    if _should_expose_debug_codes():
        payload["debug_code"] = code
    return Response(payload, status=status.HTTP_201_CREATED)


@api_view(["GET", "PATCH"])
def me(request):
    if request.method == "GET":
        touch_current_account_session(request)
        if request.user.is_email_verified:
            # Bootstrap before the SPA mounts business and Rust entitlement reads,
            # including sessions created before automatic trial provisioning.
            from apps.billing.trials import recover_missing_signup_trial
            ensure_default_business_for_user(request.user)
            recover_missing_signup_trial(request.user)
        return Response(_profile_payload(request.user))
    serializer = ProfileUpdateSerializer(data=request.data, context={"request": request})
    serializer.is_valid(raise_exception=True)
    user = request.user
    for field, value in serializer.validated_data.items():
        if hasattr(user, field):
            setattr(user, field, value)
    if "first_name" in serializer.validated_data or "last_name" in serializer.validated_data:
        full_name = f"{user.first_name} {user.last_name}".strip()
        if full_name:
            user.full_name = full_name
    user.save()
    log_security_event(user=user, event_type=AccountSecurityEvent.EventType.PROFILE_UPDATED, title="Profile updated", detail="Updated profile settings.", request=request)
    return Response(_profile_payload(user))


@api_view(["POST"])
@permission_classes([permissions.AllowAny])
@throttle_classes([AuthOTPThrottle])
def send_otp(request):
    serializer = OTPSendSerializer(data=request.data)
    serializer.is_valid(raise_exception=True)
    purpose = serializer.validated_data["purpose"]
    if purpose != AccountOTP.Purpose.EMAIL_VERIFICATION:
        return Response({"detail": "Use the dedicated account security flow for this code."}, status=status.HTTP_403_FORBIDDEN)
    email = (serializer.validated_data.get("email") or getattr(request.user, "email", "")).strip().lower()
    if not email:
        return Response({"detail": "Email is required."}, status=status.HTTP_400_BAD_REQUEST)
    if getattr(request.user, "is_authenticated", False) and email != request.user.email.strip().lower():
        return Response({"detail": "Use the password-confirmed change-email flow to update your address."}, status=status.HTTP_403_FORBIDDEN)
    user = request.user if getattr(request.user, "is_authenticated", False) else get_user_model().objects.filter(email=email).first()
    otp_result = _create_otp_or_429(email=email, purpose=purpose, user=user, request=request)
    if isinstance(otp_result, Response):
        return otp_result
    otp, code = otp_result
    payload = {"detail": "Verification code sent.", "expires_at": otp.expires_at.isoformat(), "resend_available_at": otp.resend_available_at.isoformat() if otp.resend_available_at else None}
    if _should_expose_debug_codes():
        payload["debug_code"] = code
    return Response(payload)


@api_view(["POST"])
@permission_classes([permissions.AllowAny])
@throttle_classes([AuthOTPThrottle])
@transaction.atomic
def verify_otp(request):
    serializer = OTPVerifySerializer(data=request.data)
    serializer.is_valid(raise_exception=True)
    email = serializer.validated_data["email"].strip().lower()
    purpose = serializer.validated_data["purpose"]
    if purpose != AccountOTP.Purpose.EMAIL_VERIFICATION:
        return Response({"detail": "Use the dedicated account security flow for this code."}, status=status.HTTP_403_FORBIDDEN)
    if getattr(request.user, "is_authenticated", False) and email != request.user.email.strip().lower():
        return Response({"detail": "Use the password-confirmed change-email flow to update your address."}, status=status.HTTP_403_FORBIDDEN)
    user = get_user_model().objects.select_for_update().filter(email=email, is_active=True).first()
    ok, message, otp = verify_account_otp(email=email, purpose=purpose, code=serializer.validated_data["code"], user=user, request=request)
    if not ok:
        return Response({"detail": message}, status=status.HTTP_400_BAD_REQUEST)
    if purpose == AccountOTP.Purpose.EMAIL_VERIFICATION and user is not None:
        user.is_email_verified = True
        user.save(update_fields=["is_email_verified"])
        sync_allauth_email_verification(user)
        log_security_event(user=user, event_type=AccountSecurityEvent.EventType.EMAIL_VERIFIED, title="Email verified", detail=f"Verified {email}.", request=request)
    return Response({"detail": message, "verified": True, "user": _profile_payload(user) if user is not None else None})


@api_view(["POST"])
@permission_classes([permissions.AllowAny])
@throttle_classes([AuthSensitiveRateThrottle])
def password_reset_start(request):
    serializer = PasswordResetStartSerializer(data=request.data)
    serializer.is_valid(raise_exception=True)
    email = serializer.validated_data["email"].strip().lower()
    user = get_user_model().objects.filter(email=email, is_active=True).first()
    challenge_id = str(uuid4())
    result = _create_otp_or_429(email=email, purpose=AccountOTP.Purpose.PASSWORD_RESET, user=user, request=request, send_email=user is not None, queue_email=True, metadata={"challenge_id": challenge_id})
    if isinstance(result, Response):
        return result
    otp, _code = result
    return Response({"detail": "If that email has an eligible account, a reset code was requested.", "challenge_id": challenge_id, "resend_after_seconds": max(0, int((otp.resend_available_at - timezone.now()).total_seconds())) if otp.resend_available_at else 60, "expires_in_seconds": max(0, int((otp.expires_at - timezone.now()).total_seconds()))})


@api_view(["POST"])
@permission_classes([permissions.AllowAny])
@throttle_classes([AuthSensitiveRateThrottle])
@transaction.atomic
def password_reset_verify(request):
    class VerifySerializer(serializers.Serializer):
        email = serializers.EmailField()
        code = serializers.RegexField(r"\A[0-9]{6}\Z", trim_whitespace=False)
        challenge_id = serializers.UUIDField()
    serializer = VerifySerializer(data=request.data)
    serializer.is_valid(raise_exception=True)
    data = serializer.validated_data
    email = data["email"].strip().lower()
    user = get_user_model().objects.select_for_update().filter(email=email, is_active=True).first()
    ok, message, otp = verify_account_otp(email=email, purpose=AccountOTP.Purpose.PASSWORD_RESET, code=data["code"], challenge_id=data["challenge_id"], user=user, request=request)
    if not ok or user is None:
        return Response({"detail": message if not ok else "Code is invalid or expired."}, status=400)
    token = secrets.token_urlsafe(32)
    otp.metadata = {**otp.metadata, "reset_token_hash": hashlib.sha256(token.encode()).hexdigest(), "password_fingerprint": hashlib.sha256(user.password.encode()).hexdigest()}
    otp.expires_at = min(otp.expires_at, timezone.now() + timedelta(minutes=5))
    otp.save(update_fields=["metadata", "expires_at", "updated_at"])
    return Response({"reset_token": token, "expires_in_seconds": max(0, int((otp.expires_at - timezone.now()).total_seconds()))})


@api_view(["POST"])
@permission_classes([permissions.AllowAny])
@throttle_classes([AuthSensitiveRateThrottle])
@transaction.atomic
def password_reset_confirm(request):
    serializer = PasswordResetConfirmSerializer(data=request.data)
    serializer.is_valid(raise_exception=True)
    email = serializer.validated_data["email"].strip().lower()
    user = get_user_model().objects.select_for_update().filter(email=email, is_active=True).first()
    token = serializer.validated_data.get("reset_token")
    if token:
        otp = AccountOTP.objects.select_for_update().filter(email=email, user=user, purpose=AccountOTP.Purpose.PASSWORD_RESET, used_at__isnull=False, expires_at__gt=timezone.now(), metadata__reset_token_hash=hashlib.sha256(token.encode()).hexdigest()).first()
        if user is None or otp is None or otp.metadata.get("password_fingerprint") != hashlib.sha256(user.password.encode()).hexdigest():
            return Response({"detail": "Reset verification is invalid or expired. Request a new code."}, status=400)
        otp.metadata.pop("reset_token_hash", None)
        otp.save(update_fields=["metadata", "updated_at"])
    else:
        ok, message, _otp = verify_account_otp(email=email, purpose=AccountOTP.Purpose.PASSWORD_RESET, code=serializer.validated_data["code"], user=user, request=request)
        if not ok or user is None:
            return Response({"detail": message}, status=status.HTTP_400_BAD_REQUEST)
    if user is not None:
        user.set_password(serializer.validated_data["password"])
        user.last_password_change_at = timezone.now()
        user.save(update_fields=["password", "last_password_change_at"])
        revoke_account_credentials(user=user)
        log_security_event(user=user, event_type=AccountSecurityEvent.EventType.PASSWORD_RESET, title="Password reset", detail="Password was reset using OTP verification.", request=request)
    return Response({"detail": "Password updated successfully."})


@api_view(["POST"])
@throttle_classes([AuthSensitiveRateThrottle])
def change_email_start(request):
    serializer = ChangeEmailStartSerializer(data=request.data, context={"request": request})
    serializer.is_valid(raise_exception=True)
    password = serializer.validated_data.get("password")
    if not request.user.check_password(password):
        return Response({"password": ["Password is not correct."]}, status=status.HTTP_400_BAD_REQUEST)
    new_email = serializer.validated_data["new_email"]
    otp_result = _create_otp_or_429(email=new_email, purpose=AccountOTP.Purpose.CHANGE_EMAIL, user=request.user, request=request, metadata={"old_email": request.user.email})
    if isinstance(otp_result, Response):
        return otp_result
    otp, code = otp_result
    payload = {"detail": "Verification code sent to the new email.", "expires_at": otp.expires_at.isoformat()}
    if _should_expose_debug_codes():
        payload["debug_code"] = code
    return Response(payload)


@api_view(["POST"])
@throttle_classes([AuthSensitiveRateThrottle])
@transaction.atomic
def change_email_confirm(request):
    request.user = get_user_model().objects.select_for_update().get(pk=request.user.pk)
    serializer = ChangeEmailConfirmSerializer(data=request.data)
    serializer.is_valid(raise_exception=True)
    new_email = serializer.validated_data["new_email"].strip().lower()
    if get_user_model().objects.filter(email=new_email).exclude(pk=request.user.pk).exists():
        return Response({"new_email": ["This email is already in use."]}, status=status.HTTP_400_BAD_REQUEST)
    ok, message, _otp = verify_account_otp(email=new_email, purpose=AccountOTP.Purpose.CHANGE_EMAIL, code=serializer.validated_data["code"], user=request.user, request=request)
    if not ok:
        return Response({"detail": message}, status=status.HTTP_400_BAD_REQUEST)
    old_email = request.user.email
    request.user.email = new_email
    request.user.is_email_verified = True
    request.user.save(update_fields=["email", "is_email_verified"])
    revoke_account_credentials(user=request.user, exclude_session_id=get_current_session_id(request))
    sync_allauth_email_verification(request.user)
    log_security_event(user=request.user, event_type=AccountSecurityEvent.EventType.EMAIL_CHANGED, title="Email changed", detail=f"Changed email from {old_email} to {new_email}.", request=request, metadata={"old_email": old_email, "new_email": new_email})
    return Response({"detail": "Email changed successfully.", "user": _profile_payload(request.user)})


@api_view(["POST"])
@permission_classes([permissions.AllowAny])
@throttle_classes([AuthOTPThrottle])
def passwordless_start(request):
    serializer = PasswordlessStartSerializer(data=request.data)
    serializer.is_valid(raise_exception=True)
    policy = get_account_security_policy()
    if not bool(policy.allow_passwordless_login):
        return Response({"detail": "One-time passcode sign-in is not enabled for this workspace."}, status=status.HTTP_403_FORBIDDEN)
    email = serializer.validated_data["email"].strip().lower()
    user = get_user_model().objects.filter(email=email, is_active=True, is_email_verified=True).first()
    challenge_id = str(uuid4())
    payload = {"challenge_id": challenge_id, "detail": "If that email has an eligible account, a sign-in code was requested.", "resend_after_seconds": max(60, int(policy.otp_resend_seconds)), "expires_in_seconds": min(10, max(1, int(policy.otp_expiry_minutes))) * 60}
    otp_result = _create_otp_or_429(
        email=email, purpose=AccountOTP.Purpose.PASSWORDLESS_LOGIN, user=user, request=request,
        metadata={"challenge_id": challenge_id}, send_email=user is not None, queue_email=True,
    )
    if isinstance(otp_result, Response):
        # Delivery failure must not reveal whether an address has an account.
        # The failed challenge is rolled back by create_account_otp.
        if otp_result.status_code == status.HTTP_503_SERVICE_UNAVAILABLE:
            return Response(payload)
        return otp_result
    otp, code = otp_result
    if user is not None and _should_expose_debug_codes():
        payload["debug_code"] = code
    return Response(payload)


@api_view(["POST"])
@permission_classes([permissions.AllowAny])
@throttle_classes([AuthOTPThrottle])
@transaction.atomic
def passwordless_confirm(request):
    serializer = PasswordlessConfirmSerializer(data=request.data)
    serializer.is_valid(raise_exception=True)
    if not bool(get_account_security_policy().allow_passwordless_login):
        return Response({"detail": "One-time passcode sign-in is not enabled for this workspace."}, status=status.HTTP_403_FORBIDDEN)
    email = serializer.validated_data["email"].strip().lower()
    user = get_user_model().objects.select_for_update().filter(email=email, is_active=True, is_email_verified=True).first()
    ok, message, _otp = verify_account_otp(
        email=email,
        purpose=AccountOTP.Purpose.PASSWORDLESS_LOGIN,
        code=serializer.validated_data["code"],
        user=user,
        request=request,
        challenge_id=serializer.validated_data["challenge_id"],
    )
    if not ok or user is None:
        return Response({"detail": message if user is not None else "Unable to sign in with this code."}, status=status.HTTP_400_BAD_REQUEST)
    from apps.accounts import authenticator
    challenge = authenticator.begin_login(user, request)
    if challenge:
        return Response(challenge)
    if bool(getattr(user, "two_factor_enabled", False)):
        otp_result = _create_otp_or_429(email=email, purpose=AccountOTP.Purpose.TWO_FACTOR_LOGIN, user=user, request=request, metadata={"login_challenge": True})
        if isinstance(otp_result, Response):
            return otp_result
        otp, code = otp_result
        return Response({"requires_2fa": True, "email": email, "detail": "Enter the two-factor code to finish signing in.", "otp_expires_at": otp.expires_at.isoformat()})
    ensure_default_business_for_user(user)
    user.last_login = timezone.now()
    user.save(update_fields=["last_login"])
    account_session = create_account_session(user=user, request=request)
    _establish_browser_session(request, user, account_session)
    log_security_event(user=user, event_type=AccountSecurityEvent.EventType.SIGN_IN, title="Successful sign-in", detail="Signed in with one-time passcode.", request=request)
    return Response({**_token_payload(user, account_session=account_session), "user": _profile_payload(user)})


@api_view(["POST"])
@permission_classes([permissions.AllowAny])
@throttle_classes([AuthSensitiveRateThrottle])
@transaction.atomic
def two_factor_login_confirm(request):
    serializer = TwoFactorLoginConfirmSerializer(data=request.data)
    serializer.is_valid(raise_exception=True)
    email = serializer.validated_data["email"].strip().lower()
    user = get_user_model().objects.select_for_update().filter(email=email, is_active=True).first()
    from apps.accounts import authenticator
    if user and authenticator.enabled(user):
        return Response({"detail": "Use your authenticator challenge to finish signing in."}, status=400)
    ok, message, otp = verify_account_otp(
        email=email,
        purpose=AccountOTP.Purpose.TWO_FACTOR_LOGIN,
        code=serializer.validated_data["code"],
        user=user,
        request=request,
    )
    if not ok or user is None:
        return Response({"detail": message if user is not None else "Unable to complete two-factor sign-in."}, status=status.HTTP_400_BAD_REQUEST)
    if not bool((otp.metadata or {}).get("login_challenge")):
        return Response({"detail": "This two-factor code is not valid for sign-in."}, status=status.HTTP_400_BAD_REQUEST)
    ensure_default_business_for_user(user)
    user.last_login = timezone.now()
    user.save(update_fields=["last_login"])
    account_session = create_account_session(user=user, request=request, metadata={"mfa_verified": True})
    _establish_browser_session(request, user, account_session)
    log_security_event(user=user, event_type=AccountSecurityEvent.EventType.SIGN_IN, title="Successful sign-in", detail="Signed in with password and two-factor OTP.", request=request)
    return Response({**_token_payload(user, account_session=account_session), "user": _profile_payload(user)})


@api_view(["POST"])
@throttle_classes([AuthSensitiveRateThrottle])
def two_factor_settings_start(request):
    from apps.accounts import authenticator
    if authenticator.enabled(request.user):
        return Response({"detail": "Manage your authenticator in account security."}, status=409)
    serializer = TwoFactorSettingsStartSerializer(data=request.data)
    serializer.is_valid(raise_exception=True)
    target_enabled = bool(serializer.validated_data["enabled"])
    otp_result = _create_otp_or_429(
        email=request.user.email,
        purpose=AccountOTP.Purpose.TWO_FACTOR_LOGIN,
        user=request.user,
        request=request,
        metadata={"target_enabled": target_enabled, "settings_challenge": True},
    )
    if isinstance(otp_result, Response):
        return otp_result
    otp, code = otp_result
    payload = {
        "detail": "Security code sent to your email.",
        "expires_at": otp.expires_at.isoformat(),
        "target_enabled": target_enabled,
    }
    if _should_expose_debug_codes():
        payload["debug_code"] = code
    return Response(payload)


@api_view(["POST"])
@throttle_classes([AuthSensitiveRateThrottle])
def two_factor_settings_confirm(request):
    from apps.accounts import authenticator
    if authenticator.enabled(request.user):
        return Response({"detail": "Manage your authenticator in account security."}, status=409)
    serializer = TwoFactorSettingsConfirmSerializer(data=request.data)
    serializer.is_valid(raise_exception=True)
    target_enabled = bool(serializer.validated_data["enabled"])
    ok, message, otp = verify_account_otp(
        email=request.user.email,
        purpose=AccountOTP.Purpose.TWO_FACTOR_LOGIN,
        code=serializer.validated_data["code"],
        user=request.user,
        request=request,
    )
    if not ok:
        return Response({"detail": message}, status=status.HTTP_400_BAD_REQUEST)
    metadata = otp.metadata or {}
    if not bool(metadata.get("settings_challenge")) or bool(metadata.get("target_enabled")) != target_enabled:
        return Response({"detail": "This security code is not valid for the requested two-factor change."}, status=status.HTTP_400_BAD_REQUEST)
    request.user.two_factor_enabled = target_enabled
    request.user.save(update_fields=["two_factor_enabled"])
    log_security_event(
        user=request.user,
        event_type=AccountSecurityEvent.EventType.TWO_FACTOR_UPDATED,
        title="Two-factor authentication updated",
        detail="Two-factor authentication was enabled." if target_enabled else "Two-factor authentication was disabled.",
        request=request,
        metadata={"enabled": target_enabled},
    )
    return Response({"detail": "Two-factor authentication updated.", "two_factor_enabled": target_enabled, "user": _profile_payload(request.user)})



@api_view(["GET"])
@permission_classes([permissions.AllowAny])
@throttle_classes([AuthSocialRateThrottle])
def social_providers(request):
    settings_qs = AccountSocialProviderSetting.objects.all()
    if not settings_qs.exists():
        setting, _ = AccountSocialProviderSetting.objects.get_or_create(
            provider=AccountSocialProviderSetting.Provider.GOOGLE,
            defaults={
                "is_active": False,
                "button_label": "Continue with Google",
                "description": "Use a verified Google account for sign-in.",
                "display_order": 10,
            },
        )
        settings_qs = AccountSocialProviderSetting.objects.filter(pk=setting.pk)
    user = request.user if getattr(request.user, "is_authenticated", False) else None
    return Response({"providers": [_social_provider_payload(setting, request=request, user=user) for setting in settings_qs]})


@api_view(["POST"])
@throttle_classes([AuthSocialRateThrottle])
def social_disconnect(request):
    serializer = SocialDisconnectSerializer(data=request.data)
    serializer.is_valid(raise_exception=True)
    if SocialAccount is None:
        return Response({"detail": "Social login is not installed."}, status=status.HTTP_400_BAD_REQUEST)
    provider = serializer.validated_data["provider"]
    if provider == "messenger":
        identity = FederatedIdentity.objects.filter(user=request.user, provider=provider).first()
        if identity is None:
            return Response({"detail": "Messenger login is not connected."}, status=status.HTTP_400_BAD_REQUEST)
        has_social = bool(SocialAccount is not None and SocialAccount.objects.filter(user=request.user).exists())
        has_other_federation = FederatedIdentity.objects.filter(user=request.user).exclude(pk=identity.pk).exists()
        if not request.user.has_usable_password() and not has_social and not has_other_federation:
            return Response({"detail": "Add a CS Fatoora password or another login method before disconnecting Connect."}, status=status.HTTP_400_BAD_REQUEST)
        identity.delete()
        return Response({"detail": "Messenger login disconnected. Your Messenger account was not changed."})
    account = SocialAccount.objects.filter(user=request.user, provider=provider).first()
    if account is None:
        return Response({"detail": "This social login is not connected."}, status=status.HTTP_400_BAD_REQUEST)
    remaining_social_count = SocialAccount.objects.filter(user=request.user).exclude(pk=account.pk).count()
    has_federation = FederatedIdentity.objects.filter(user=request.user).exists()
    if not request.user.has_usable_password() and remaining_social_count == 0 and not has_federation:
        return Response({"detail": "Add a password or connect another login method before disconnecting this provider."}, status=status.HTTP_400_BAD_REQUEST)
    provider_label = account.get_provider().name if hasattr(account, "get_provider") else provider.title()
    account.delete()
    log_security_event(
        user=request.user,
        event_type=AccountSecurityEvent.EventType.PROFILE_UPDATED,
        title="Social login disconnected",
        detail=f"Disconnected {provider_label} login.",
        request=request,
        metadata={"provider": provider, "suppress_notification": True},
    )
    send_account_notification_email(
        user=request.user,
        key="social_login_disconnected",
        request=request,
        metadata={"event_detail": f"Disconnected {provider_label} login.", "provider": provider},
    )
    return Response({"detail": f"{provider_label} login disconnected."})


@api_view(["GET"])
@authentication_classes([SessionAuthentication])
@throttle_classes([AuthSocialRateThrottle])
@transaction.atomic
def social_session_token(request):
    # Called after allauth finishes OAuth and redirects the browser back to the SPA.
    # It exchanges the server-side allauth session for API JWT tokens used by the React app.
    user = get_user_model().objects.select_for_update().get(pk=request.user.pk)
    from apps.accounts import authenticator
    if authenticator.enabled(user) and not has_verified_mfa_session(request, user):
        return Response(authenticator.begin_login(user, request))
    mfa_verified = has_verified_mfa_session(request, user)
    if user.two_factor_enabled and not mfa_verified:
        return Response({"detail": "Complete local account verification using your password or email code.", "code": "local_mfa_required"}, status=status.HTTP_403_FORBIDDEN)
    ensure_default_business_for_user(user)
    sync_allauth_email_verification(user)
    user.last_login = timezone.now()
    user.save(update_fields=["last_login"])
    account_session = create_account_session(user=user, request=request, metadata={"auth_method": "social", "mfa_verified": mfa_verified})
    log_security_event(
        user=user,
        event_type=AccountSecurityEvent.EventType.SIGN_IN,
        title="Successful sign-in",
        detail="Signed in with social login.",
        request=request,
        metadata={"auth_method": "social", "suppress_notification": True},
    )
    _establish_browser_session(request, user, account_session)
    return Response({**_token_payload(user, account_session=account_session), "user": _profile_payload(user)})


@api_view(["GET"])
@permission_classes([permissions.AllowAny])
def security_policy(request):
    return Response(public_security_policy_payload())


@api_view(["GET"])
def security_overview(request):
    user = request.user
    touch_current_account_session(request)
    current_session_id = get_current_session_id(request)
    events = [
        {
            "id": str(event.pk),
            "type": event.event_type,
            "title": event.title,
            "detail": event.detail,
            "created_at": event.created_at.isoformat(),
            "ip_address": event.ip_address,
            "user_agent": event.user_agent,
        }
        for event in user.security_events.all()[:20]
    ]
    sessions = [
        serialize_account_session(session, current_session_id=current_session_id)
        for session in user.account_sessions.filter(ended_at__isnull=True, revoked_at__isnull=True)[:20]
    ]
    if not sessions:
        current_agent = request.META.get("HTTP_USER_AGENT", "Current browser")
        sessions = [{
            "id": "current",
            "device": "Current device",
            "browser": current_agent[:90] or "Browser session",
            "ip_address": request.META.get("REMOTE_ADDR"),
            "location": "Approx location unavailable",
            "last_active": timezone.now().isoformat(),
            "current": True,
            "active": True,
        }]
    return Response({
        "account_status": "active" if user.is_active else "inactive",
        "email_verified": bool(user.is_email_verified),
        "two_factor_enabled": bool(getattr(user, "two_factor_enabled", False)),
        "last_password_change_at": user.last_password_change_at.isoformat() if getattr(user, "last_password_change_at", None) else None,
        "sessions": sessions,
        "connected_methods": [
            {"id": "email", "label": "Email login", "detail": user.email, "status": "enabled", "disconnectable": False},
            {"id": "passwordless", "label": "One-time passcode", "detail": "Email OTP sign-in", "status": "enabled", "disconnectable": False},
            {"id": "two_factor", "label": "Two-factor authentication", "detail": "Email OTP challenge after password sign-in", "status": "enabled" if bool(getattr(user, "two_factor_enabled", False)) else "disabled", "disconnectable": False},
            *[
                {
                    "id": f"social:{provider_payload['provider']}",
                    "provider": provider_payload["provider"],
                    "label": f"{provider_payload['label']} login",
                    "detail": provider_payload.get("account_email") or "Connected social account",
                    "status": "connected" if provider_payload.get("connected") else "available" if provider_payload.get("enabled") else "disabled",
                    "disconnectable": bool(provider_payload.get("connected")),
                }
                for provider_payload in [_social_provider_payload(setting, request=request, user=user) for setting in AccountSocialProviderSetting.objects.all()]
            ],
            *[
                {
                    "id": f"federated:{identity.provider}",
                    "provider": identity.provider,
                    "label": "Crescentsphere Messenger login",
                    "detail": identity.email_at_link or "Connected Messenger account",
                    "status": "connected",
                    "disconnectable": True,
                }
                for identity in user.federated_identities.all()
            ],
        ],
        "events": events,
        "security_policy": public_security_policy_payload(),
    })


class SessionRevokeSerializer(serializers.Serializer):
    session_id = serializers.UUIDField()


@api_view(["POST"])
@throttle_classes([AuthSensitiveRateThrottle])
def revoke_session(request):
    serializer = SessionRevokeSerializer(data=request.data)
    serializer.is_valid(raise_exception=True)
    ok, message = revoke_account_session(
        user=request.user,
        session_id=str(serializer.validated_data["session_id"]),
        request=request,
    )
    if not ok:
        return Response({"detail": message}, status=status.HTTP_400_BAD_REQUEST)
    return Response({"detail": message})


@api_view(["POST"])
@throttle_classes([AuthSensitiveRateThrottle])
@transaction.atomic
def change_password(request):
    from apps.accounts.authenticator_api import current_account
    current_account(request)
    current_password = request.data.get("current_password", "")
    new_password = request.data.get("new_password", "")
    if not isinstance(current_password, str) or not isinstance(new_password, str) or len(current_password) > 1024 or len(new_password) > 1024:
        return Response({"detail": "Invalid password input."}, status=status.HTTP_400_BAD_REQUEST)
    if not request.user.check_password(current_password):
        return Response({"current_password": ["Current password is not correct."]}, status=status.HTTP_400_BAD_REQUEST)
    try:
        validate_password(new_password, user=request.user)
    except Exception as exc:
        return Response({"new_password": list(getattr(exc, "messages", [str(exc)]))}, status=status.HTTP_400_BAD_REQUEST)
    request.user.set_password(new_password)
    request.user.last_password_change_at = timezone.now()
    request.user.save(update_fields=["password", "last_password_change_at"])
    revoke_account_credentials(user=request.user, exclude_session_id=get_current_session_id(request))
    log_security_event(user=request.user, event_type=AccountSecurityEvent.EventType.PASSWORD_CHANGED, title="Password changed", detail="Password was changed from account security settings.", request=request)
    from apps.accounts.models import AccountSession
    session = AccountSession.objects.filter(user=request.user, session_id=get_current_session_id(request)).first() if get_current_session_id(request) else None
    if session is None:
        session = create_account_session(user=request.user, request=request)
    tokens = _token_payload(request.user, account_session=session)
    from django.contrib.auth import update_session_auth_hash
    update_session_auth_hash(request, request.user)
    return Response({"detail": "Password changed successfully.", **tokens})
