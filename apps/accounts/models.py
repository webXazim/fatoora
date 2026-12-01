from __future__ import annotations

import hashlib
import uuid
from datetime import timedelta

from django.conf import settings
from django.contrib.auth.models import AbstractUser
from django.db import models
from django.utils import timezone
from apps.common.models import TimeStampedModel


class User(AbstractUser, TimeStampedModel):
    # Creation provenance survives password changes and unlinking.
    created_via_federation = models.BooleanField(default=False, editable=False)
    email = models.EmailField(unique=True)
    full_name = models.CharField(max_length=255, blank=True)
    is_email_verified = models.BooleanField(default=False)
    phone_number = models.CharField(max_length=32, blank=True)
    job_title = models.CharField(max_length=120, blank=True)
    preferred_language = models.CharField(max_length=24, default="en")
    preferred_timezone = models.CharField(max_length=64, default="Asia/Riyadh")
    email_notifications = models.BooleanField(default=True)
    product_updates = models.BooleanField(default=True)
    compact_ui = models.BooleanField(default=False)
    default_landing_page = models.CharField(max_length=64, default="dashboard")
    document_creation_landing_page = models.CharField(max_length=64, default="general_documents")
    last_password_change_at = models.DateTimeField(null=True, blank=True)
    password_change_required = models.BooleanField(default=False)
    two_factor_enabled = models.BooleanField(default=False)

    def __str__(self) -> str:
        return self.username


class FederatedIdentity(TimeStampedModel):
    """Optional login link to another Crescentsphere product account."""

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="federated_identities")
    provider = models.CharField(max_length=32)
    subject = models.CharField(max_length=255)
    email_at_link = models.EmailField(blank=True)
    last_login_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["provider", "subject"], name="accounts_unique_federated_subject"),
            models.UniqueConstraint(fields=["user", "provider"], name="accounts_unique_user_federation_provider"),
        ]
        indexes = [models.Index(fields=["provider", "subject"], name="accounts_fe_provide_689e8c_idx")]

    def __str__(self) -> str:
        return f"{self.provider}:{self.subject} -> {self.user_id}"


class FederationConsent(TimeStampedModel):
    """A user's remembered approval for one OAuth client and scope set."""

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="federation_consents")
    client_id = models.CharField(max_length=255)
    scopes = models.TextField()

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["user", "client_id"], name="accounts_unique_federation_consent"),
        ]

    def __str__(self) -> str:
        return f"FederationConsent<{self.user_id}:{self.client_id}>"


class AccountOTP(TimeStampedModel):
    class Purpose(models.TextChoices):
        EMAIL_VERIFICATION = "email_verification", "Email verification"
        PASSWORD_RESET = "password_reset", "Password reset"
        CHANGE_EMAIL = "change_email", "Change email"
        PASSWORDLESS_LOGIN = "passwordless_login", "Passwordless login"
        TWO_FACTOR_LOGIN = "two_factor_login", "Two-factor login"

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="account_otps", null=True, blank=True)
    email = models.EmailField()
    purpose = models.CharField(max_length=32, choices=Purpose.choices)
    code_hash = models.CharField(max_length=96)
    expires_at = models.DateTimeField()
    used_at = models.DateTimeField(null=True, blank=True)
    attempts = models.PositiveSmallIntegerField(default=0)
    max_attempts = models.PositiveSmallIntegerField(default=5)
    resend_available_at = models.DateTimeField(null=True, blank=True)
    ip_address = models.GenericIPAddressField(null=True, blank=True)
    user_agent = models.TextField(blank=True)
    metadata = models.JSONField(default=dict, blank=True)

    class Meta:
        indexes = [
            models.Index(fields=["email", "purpose", "created_at"]),
            models.Index(fields=["user", "purpose", "created_at"]),
            models.Index(fields=["expires_at", "used_at"]),
        ]
        ordering = ["-created_at"]

    def __str__(self) -> str:
        return f"{self.email} / {self.purpose} / {self.created_at:%Y-%m-%d %H:%M}"

    @staticmethod
    def hash_code(code: str) -> str:
        salt = getattr(settings, "SECRET_KEY", "docgen")
        normalized = str(code or "").strip()
        return hashlib.sha256(f"{salt}:{normalized}".encode("utf-8")).hexdigest()

    @property
    def is_expired(self) -> bool:
        return timezone.now() >= self.expires_at

    @property
    def is_used(self) -> bool:
        return self.used_at is not None


class AccountCodeDelivery(TimeStampedModel):
    otp = models.OneToOneField(AccountOTP, on_delete=models.CASCADE, related_name="delivery")
    encrypted_code = models.TextField()
    state = models.CharField(max_length=16, default="pending")
    attempts = models.PositiveSmallIntegerField(default=0)
    available_at = models.DateTimeField(default=timezone.now)
    last_error = models.CharField(max_length=40, blank=True)

    class Meta:
        indexes = [models.Index(fields=["state", "available_at"], name="account_code_delivery_due_idx")]


class AccountEmailWorkerHeartbeat(models.Model):
    name = models.CharField(max_length=32, primary_key=True)
    last_seen_at = models.DateTimeField(default=timezone.now)


class AccountAuthRateBucket(models.Model):
    key = models.CharField(max_length=64, primary_key=True)
    window_start = models.BigIntegerField(db_index=True)
    attempts = models.BigIntegerField(default=0)


class AccountEmailTemplate(TimeStampedModel):
    """Admin-editable transactional email content for OTP/account flows.

    The service renders these fields with a small variable context. Supported
    variables include: {{ code }}, {{ email }}, {{ user_name }},
    {{ expiry_minutes }}, {{ product_name }}, {{ support_email }}, and
    {{ current_year }}.
    """

    purpose = models.CharField(max_length=32, choices=AccountOTP.Purpose.choices, unique=True)
    is_active = models.BooleanField(default=True)
    subject = models.CharField(max_length=180)
    preheader = models.CharField(max_length=220, blank=True)
    heading = models.CharField(max_length=160, blank=True)
    body_text = models.TextField(
        help_text=(
            "Plain text body. You can use {{ code }}, {{ email }}, "
            "{{ user_name }}, {{ expiry_minutes }}, {{ product_name }}, "
            "{{ support_email }}, and {{ current_year }}."
        )
    )
    action_label = models.CharField(max_length=80, default="Verification code")
    footer_note = models.CharField(max_length=240, blank=True)
    accent_color = models.CharField(max_length=24, default="#0f5ef7")

    class Meta:
        ordering = ["purpose"]

    def __str__(self) -> str:
        return f"{self.get_purpose_display()} email"




class AccountNotificationEmailTemplate(TimeStampedModel):
    """Admin-editable account/security notification emails.

    OTP messages are managed by AccountEmailTemplate. This model is for
    event-based notices such as welcome emails, new sign-ins, password changes,
    email changes, billing activation/deactivation, session revocation, and
    2FA changes. Supported template variables include: {{ user_name }},
    {{ email }}, {{ product_name }}, {{ support_email }}, {{ ip_address }},
    {{ device }}, {{ browser }}, {{ event_title }}, {{ event_detail }},
    {{ plan_name }}, {{ plan_family }}, {{ action_url }}, and
    {{ current_year }}.
    """

    class Key(models.TextChoices):
        WELCOME = "welcome", "Welcome / account created"
        EMAIL_VERIFIED = "email_verified", "Email verified"
        EMAIL_CHANGED = "email_changed", "Email changed"
        PASSWORD_CHANGED = "password_changed", "Password changed"
        PASSWORD_RESET_COMPLETED = "password_reset_completed", "Password reset completed"
        NEW_SIGN_IN = "new_sign_in", "New sign-in"
        SIGN_IN_FAILED = "sign_in_failed", "Failed sign-in"
        SESSION_REVOKED = "session_revoked", "Session revoked"
        TWO_FACTOR_UPDATED = "two_factor_updated", "Two-factor updated"
        PROFILE_UPDATED = "profile_updated", "Profile updated"
        SOCIAL_LOGIN_CONNECTED = "social_login_connected", "Social login connected"
        SOCIAL_LOGIN_DISCONNECTED = "social_login_disconnected", "Social login disconnected"
        PLAN_ACTIVATED = "plan_activated", "Plan activated"
        PLAN_DEACTIVATED = "plan_deactivated", "Plan deactivated"

    key = models.CharField(max_length=64, choices=Key.choices, unique=True)
    is_active = models.BooleanField(default=True)
    send_email = models.BooleanField(default=True)
    subject = models.CharField(max_length=180)
    preheader = models.CharField(max_length=220, blank=True)
    heading = models.CharField(max_length=160, blank=True)
    body_text = models.TextField(
        help_text=(
            "Plain text body. You can use {{ user_name }}, {{ email }}, "
            "{{ product_name }}, {{ support_email }}, {{ ip_address }}, "
            "{{ device }}, {{ browser }}, {{ event_title }}, "
            "{{ event_detail }}, {{ plan_name }}, {{ plan_family }}, "
            "{{ action_url }}, and {{ current_year }}."
        )
    )
    action_label = models.CharField(max_length=80, blank=True)
    action_url = models.CharField(max_length=240, blank=True)
    footer_note = models.CharField(max_length=240, blank=True)
    accent_color = models.CharField(max_length=24, default="#0f5ef7")
    display_order = models.PositiveSmallIntegerField(default=0)

    class Meta:
        ordering = ["display_order", "key"]

    def __str__(self) -> str:
        return f"{self.get_key_display()} notification"


class AccountSession(TimeStampedModel):
    """Track JWT-backed account sessions for account security UX.

    This is not a replacement for Django sessions; it gives the SPA a durable,
    user-visible device/session register that can be revoked independently from
    the browser UI. The access token carries ``sid`` so the API can identify the
    current session without exposing internal database IDs.
    """

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="account_sessions")
    session_id = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    refresh_jti = models.CharField(max_length=128, blank=True, db_index=True)
    ip_address = models.GenericIPAddressField(null=True, blank=True)
    user_agent = models.TextField(blank=True)
    device_label = models.CharField(max_length=120, default="Unknown device")
    browser_label = models.CharField(max_length=120, default="Browser session")
    location_label = models.CharField(max_length=180, default="Approx location unavailable")
    started_at = models.DateTimeField(default=timezone.now)
    last_seen_at = models.DateTimeField(default=timezone.now)
    ended_at = models.DateTimeField(null=True, blank=True)
    revoked_at = models.DateTimeField(null=True, blank=True)
    metadata = models.JSONField(default=dict, blank=True)

    class Meta:
        ordering = ["-last_seen_at"]
        indexes = [
            models.Index(fields=["user", "last_seen_at"]),
            models.Index(fields=["session_id"]),
            models.Index(fields=["refresh_jti"]),
            models.Index(fields=["revoked_at", "ended_at"]),
        ]

    def __str__(self) -> str:
        return f"{self.user} / {self.device_label} / {self.started_at:%Y-%m-%d %H:%M}"

    @property
    def is_active(self) -> bool:
        return self.revoked_at is None and self.ended_at is None and self.created_at > timezone.now() - timedelta(days=7)


class AccountSecurityPolicy(TimeStampedModel):
    """Admin-managed account security controls for OTP and sign-in flows.

    Keep this as a small singleton-style policy so production teams can tune
    verification expiry, resend limits, and lockout behavior without changing
    code. The active policy with the highest priority is used.
    """

    name = models.CharField(max_length=120, default="Default account security policy")
    is_active = models.BooleanField(default=True)
    priority = models.PositiveSmallIntegerField(default=10)

    allow_signup = models.BooleanField(default=True)
    allow_passwordless_login = models.BooleanField(default=True)
    require_email_verification_for_login = models.BooleanField(default=False)

    otp_expiry_minutes = models.PositiveSmallIntegerField(default=10)
    otp_resend_seconds = models.PositiveSmallIntegerField(default=45)
    otp_max_attempts = models.PositiveSmallIntegerField(default=5)
    otp_hourly_limit = models.PositiveSmallIntegerField(default=8)
    otp_daily_limit = models.PositiveSmallIntegerField(default=24)

    login_failure_window_minutes = models.PositiveSmallIntegerField(default=15)
    login_max_failed_attempts = models.PositiveSmallIntegerField(default=6)
    login_lockout_minutes = models.PositiveSmallIntegerField(default=15)

    class Meta:
        ordering = ["priority", "name"]
        verbose_name_plural = "Account security policies"

    def __str__(self) -> str:
        return self.name


class AccountSocialProviderSetting(TimeStampedModel):
    """Admin-managed presentation/access bridge for allauth social login providers.

    OAuth credentials remain in allauth's SocialApp admin model. This model
    controls whether the frontend should show a provider button and how it
    should be labelled in the auth UI.
    """

    class Provider(models.TextChoices):
        GOOGLE = "google", "Google"

    provider = models.CharField(max_length=40, choices=Provider.choices, unique=True)
    is_active = models.BooleanField(default=False)
    allow_login = models.BooleanField(default=True)
    allow_signup = models.BooleanField(default=True)
    button_label = models.CharField(max_length=80, default="Continue with Google")
    description = models.CharField(max_length=180, blank=True)
    display_order = models.PositiveSmallIntegerField(default=10)

    class Meta:
        ordering = ["display_order", "provider"]

    def __str__(self) -> str:
        return self.get_provider_display()


class AccountSecurityEvent(TimeStampedModel):
    class EventType(models.TextChoices):
        SIGN_IN = "sign_in", "Successful sign-in"
        SIGN_IN_FAILED = "sign_in_failed", "Failed sign-in"
        SIGN_UP = "sign_up", "Account created"
        OTP_SENT = "otp_sent", "OTP sent"
        OTP_VERIFIED = "otp_verified", "OTP verified"
        EMAIL_VERIFIED = "email_verified", "Email verified"
        EMAIL_CHANGED = "email_changed", "Email changed"
        PASSWORD_RESET = "password_reset", "Password reset"
        PASSWORD_CHANGED = "password_changed", "Password changed"
        PROFILE_UPDATED = "profile_updated", "Profile updated"
        SESSION_CREATED = "session_created", "Session created"
        SESSION_REVOKED = "session_revoked", "Session revoked"
        SIGN_OUT = "sign_out", "Signed out"
        TWO_FACTOR_UPDATED = "two_factor_updated", "Two-factor updated"

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="security_events", null=True, blank=True)
    event_type = models.CharField(max_length=40, choices=EventType.choices)
    title = models.CharField(max_length=160)
    detail = models.TextField(blank=True)
    ip_address = models.GenericIPAddressField(null=True, blank=True)
    user_agent = models.TextField(blank=True)
    metadata = models.JSONField(default=dict, blank=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["user", "event_type", "created_at"]),
            models.Index(fields=["created_at"]),
        ]

    def __str__(self) -> str:
        return self.title


class AccountAuthenticator(models.Model):
    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="authenticator")
    secret_encrypted = models.TextField(blank=True)
    pending_secret_encrypted = models.TextField(blank=True)
    pending_expires_at = models.DateTimeField(null=True, blank=True)
    enabled_at = models.DateTimeField(null=True, blank=True)
    last_used_step = models.BigIntegerField(default=-1)
    recovery_hashes = models.JSONField(default=list)


class AccountMfaChallenge(models.Model):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="mfa_challenges")
    token_hash = models.CharField(max_length=64, unique=True)
    credential_fingerprint = models.CharField(max_length=64)
    context_hash = models.CharField(max_length=64)
    attempts = models.PositiveSmallIntegerField(default=0)
    expires_at = models.DateTimeField(db_index=True)
    used_at = models.DateTimeField(null=True, blank=True)
