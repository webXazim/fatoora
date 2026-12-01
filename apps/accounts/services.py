from __future__ import annotations

from django.db import connection, transaction
from django.utils.text import slugify


def _user_display_name(user) -> str:
    for value in (
        getattr(user, "full_name", ""),
        getattr(user, "username", ""),
        getattr(user, "email", ""),
    ):
        normalized = str(value or "").strip()
        if normalized:
            return normalized
    return "Business"


def _unique_business_slug(*, base: str) -> str:
    from apps.documents.models import BusinessAccount

    normalized_base = slugify(base or "business")[:80] or "business"
    candidate = normalized_base
    suffix = 1

    while BusinessAccount.objects.filter(slug=candidate).exists():
        suffix += 1
        suffix_text = str(suffix)
        candidate = f"{normalized_base[:100 - len(suffix_text) - 1]}-{suffix_text}"

    return candidate[:100]


@transaction.atomic
def ensure_default_business_for_user(user):
    """
    Ensure a newly onboarded user can enter the production workspace immediately.

    Existing active businesses are respected; this only creates the first default
    workspace for new local users.
    """
    from apps.documents.models import BusinessAccount

    if user is None or getattr(user, "pk", None) is None:
        return None

    # Multiple tabs/bootstrap requests must not create competing first workspaces.
    type(user).objects.select_for_update().get(pk=user.pk)
    existing = (
        BusinessAccount.objects
        .filter(owner=user, is_active=True)
        .order_by("created_at", "pk")
        .first()
    )
    if existing is not None:
        return existing

    display_name = _user_display_name(user)
    business_name = f"{display_name} Workspace"
    business = BusinessAccount.objects.create(
        owner=user,
        name=business_name,
        slug=_unique_business_slug(base=business_name),
        default_currency="SAR",
        timezone="Asia/Riyadh",
        is_active=True,
        metadata={"source": "default_onboarding"},
    )
    return business

# ---------------------------------------------------------------------------
# Account OTP + security helpers
# ---------------------------------------------------------------------------
from datetime import timedelta
from html import escape
import logging
import hmac
import secrets

from django.conf import settings
from django.core.mail import EmailMultiAlternatives
from django.template import Context, Template
from django.utils import timezone
from config.mailer_email_backend import MailerAPIError
from config.transactional_email import render as render_transactional_email

from .models import AccountEmailTemplate, AccountNotificationEmailTemplate, AccountOTP, AccountSecurityEvent, AccountSecurityPolicy, AccountSession


logger = logging.getLogger(__name__)


class AccountEmailDeliveryError(Exception):
    """Raised when an account-security email could not be submitted to CS Mailer."""


class OTPResendTooSoon(Exception):
    """Raised when a new OTP is requested before the resend window opens."""

    def __init__(self, wait_seconds: int):
        self.wait_seconds = max(1, int(wait_seconds))
        super().__init__(f"Please wait {self.wait_seconds} seconds before requesting another code.")


class OTPRateLimited(Exception):
    """Raised when an email/purpose exceeds configured OTP send limits."""

    def __init__(self, wait_seconds: int, message: str = "Too many verification code requests."):
        self.wait_seconds = max(1, int(wait_seconds))
        super().__init__(f"{message} Try again in {self.wait_seconds} seconds.")


class LoginLocked(Exception):
    """Raised when an email is temporarily locked after repeated failed sign-ins."""

    def __init__(self, wait_seconds: int):
        self.wait_seconds = max(1, int(wait_seconds))
        super().__init__(f"Too many failed sign-in attempts. Try again in {self.wait_seconds} seconds.")


def get_account_security_policy() -> AccountSecurityPolicy:
    policy = AccountSecurityPolicy.objects.filter(is_active=True).order_by("priority", "pk").first()
    if policy is not None:
        return policy
    return AccountSecurityPolicy(
        name="Runtime default account security policy",
        is_active=True,
        priority=999,
        otp_expiry_minutes=int(getattr(settings, "ACCOUNT_OTP_EXPIRY_MINUTES", 10)),
        otp_resend_seconds=int(getattr(settings, "ACCOUNT_OTP_RESEND_SECONDS", 45)),
    )


def get_request_ip(request) -> str | None:
    from ipaddress import ip_address
    proxies = int(getattr(settings, "DOCGEN_TRUSTED_PROXY_HOPS", 0))
    forwarded = (request.META.get("HTTP_X_FORWARDED_FOR") or "").split(",")
    candidate = forwarded[-proxies].strip() if proxies > 0 and len(forwarded) >= proxies else request.META.get("REMOTE_ADDR")
    try:
        return str(ip_address(candidate))
    except (ValueError, TypeError):
        return None


def get_request_user_agent(request) -> str:
    return (request.META.get("HTTP_USER_AGENT") or "")[:2000]


def log_security_event(*, user=None, event_type: str, title: str, detail: str = "", request=None, metadata: dict | None = None) -> AccountSecurityEvent:
    event = AccountSecurityEvent.objects.create(
        user=user if getattr(user, "is_authenticated", False) else user,
        event_type=event_type,
        title=title,
        detail=detail,
        ip_address=get_request_ip(request) if request is not None else None,
        user_agent=get_request_user_agent(request) if request is not None else "",
        metadata=metadata or {},
    )
    if not (metadata or {}).get("suppress_notification"):
        try:
            _send_security_event_notification(event=event, request=request)
        except Exception:  # pragma: no cover - notification delivery must not block auth.
            pass
    return event


def _generate_otp_code() -> str:
    return f"{secrets.randbelow(1_000_000):06d}"


def _get_latest_active_otp(*, email: str, purpose: str, user=None) -> AccountOTP | None:
    queryset = AccountOTP.objects.filter(
        email=email,
        purpose=purpose,
        used_at__isnull=True,
    ).order_by("-created_at")
    if getattr(user, "pk", None):
        queryset = queryset.filter(user=user)
    return queryset.first()


def _assert_can_send_otp(*, email: str, purpose: str, user=None) -> None:
    policy = get_account_security_policy()
    latest = _get_latest_active_otp(email=email, purpose=purpose, user=user)
    now = timezone.now()
    if latest and latest.resend_available_at and latest.resend_available_at > now and not latest.is_expired:
        wait_seconds = int((latest.resend_available_at - now).total_seconds()) + 1
        raise OTPResendTooSoon(wait_seconds)

    hourly_since = now - timedelta(hours=1)
    daily_since = now - timedelta(days=1)
    base_queryset = AccountOTP.objects.filter(email=email, purpose=purpose)
    if getattr(user, "pk", None):
        base_queryset = base_queryset.filter(user=user)

    hourly_count = base_queryset.filter(created_at__gte=hourly_since).count()
    if policy.otp_hourly_limit and hourly_count >= policy.otp_hourly_limit:
        oldest = base_queryset.filter(created_at__gte=hourly_since).order_by("created_at").first()
        wait_until = (oldest.created_at + timedelta(hours=1)) if oldest else (now + timedelta(hours=1))
        raise OTPRateLimited(int((wait_until - now).total_seconds()) + 1, "Hourly verification code limit reached.")

    daily_count = base_queryset.filter(created_at__gte=daily_since).count()
    if policy.otp_daily_limit and daily_count >= policy.otp_daily_limit:
        oldest = base_queryset.filter(created_at__gte=daily_since).order_by("created_at").first()
        wait_until = (oldest.created_at + timedelta(days=1)) if oldest else (now + timedelta(days=1))
        raise OTPRateLimited(int((wait_until - now).total_seconds()) + 1, "Daily verification code limit reached.")


def _purpose_title(purpose: str) -> str:
    return dict(AccountOTP.Purpose.choices).get(purpose, "Account verification")


def _default_email_copy(purpose: str) -> dict[str, str]:
    defaults = {
        AccountOTP.Purpose.EMAIL_VERIFICATION: {
            "subject": "Verify your CS Fatoora email",
            "preheader": "Use this one-time code to verify your email address.",
            "heading": "Verify your email",
            "body_text": "Your verification code is {{ code }}. Enter this code in CS Fatoora to verify {{ email }}.",
            "action_label": "Email verification code",
        },
        AccountOTP.Purpose.PASSWORD_RESET: {
            "subject": "Reset your CS Fatoora password",
            "preheader": "Use this one-time code to reset your password securely.",
            "heading": "Reset your password",
            "body_text": "Your password reset code is {{ code }}. Enter this code to create a new password for {{ email }}.",
            "action_label": "Password reset code",
        },
        AccountOTP.Purpose.CHANGE_EMAIL: {
            "subject": "Confirm your new CS Fatoora email",
            "preheader": "Use this one-time code to confirm ownership of your new email address.",
            "heading": "Confirm your new email",
            "body_text": "Your email change code is {{ code }}. Enter this code in CS Fatoora to confirm {{ email }} as your new login email.",
            "action_label": "Email change code",
        },
        AccountOTP.Purpose.PASSWORDLESS_LOGIN: {
            "subject": "Your CS Fatoora sign-in code",
            "preheader": "Use this one-time code to sign in securely.",
            "heading": "Sign in to CS Fatoora",
            "body_text": "Your sign-in code is {{ code }}. Enter this code to continue to your CS Fatoora workspace.",
            "action_label": "Sign-in code",
        },
        AccountOTP.Purpose.TWO_FACTOR_LOGIN: {
            "subject": "Your CS Fatoora two-factor code",
            "preheader": "Use this one-time code to complete sign-in.",
            "heading": "Two-factor verification",
            "body_text": "Your two-factor authentication code is {{ code }}. Enter this code to finish signing in.",
            "action_label": "Two-factor code",
        },
    }
    copy = defaults.get(purpose, defaults[AccountOTP.Purpose.EMAIL_VERIFICATION]).copy()
    copy.setdefault("footer_note", "Never share this code with anyone. CS Fatoora will never ask for it by phone or chat.")
    copy.setdefault("accent_color", "#0f5ef7")
    return copy


def _render_string(value: str, context: dict[str, object]) -> str:
    # Copy and URLs are plain text; HTML is escaped once by the email renderer.
    return Template(value or "").render(Context(context, autoescape=False)).strip()


def _email_template_context(*, code: str, email: str, purpose: str, user=None, metadata: dict | None = None) -> dict[str, object]:
    policy = get_account_security_policy()
    expiry_minutes = int(policy.otp_expiry_minutes or getattr(settings, "ACCOUNT_OTP_EXPIRY_MINUTES", 10))
    return {
        "code": code,
        "email": email,
        "purpose": purpose,
        "purpose_title": _purpose_title(purpose),
        "expiry_minutes": expiry_minutes,
        "product_name": getattr(settings, "DOCGEN_PRODUCT_NAME", "CS Fatoora"),
        "brand_logo_url": f"{getattr(settings, 'DOCGEN_PUBLIC_BASE_URL', '').rstrip('/')}/email-assets/docs.png" if getattr(settings, "DOCGEN_PUBLIC_BASE_URL", "") else "",
        "support_email": getattr(settings, "DOCGEN_SUPPORT_EMAIL", "support@crescentsphere.com"),
        "user_name": _user_display_name(user) if user is not None else "there",
        "current_year": timezone.now().year,
        "metadata": metadata or {},
    }


def _load_email_copy(*, purpose: str, context: dict[str, object]) -> dict[str, str]:
    template = AccountEmailTemplate.objects.filter(purpose=purpose, is_active=True).first()
    if template is None:
        copy = _default_email_copy(purpose)
    else:
        copy = {
            "subject": template.subject,
            "preheader": template.preheader,
            "heading": template.heading or _purpose_title(purpose),
            "body_text": template.body_text,
            "action_label": template.action_label,
            "footer_note": template.footer_note,
            "accent_color": template.accent_color or "#0f5ef7",
        }
    return {key: _render_string(value, context) for key, value in copy.items()}


def _build_otp_html(copy: dict[str, str], *, code: str, context: dict[str, object]) -> str:
    body = (copy.get("body_text") or "Enter this code in CS Fatoora to continue.").replace(f"is {code}", "is shown below").replace(f": {code}", " below")
    return render_transactional_email(
        "docs", copy.get("heading") or "Verify your email",
        body,
        code=code, code_label=copy.get("action_label") or "Verification code",
        preheader=copy.get("preheader") or "Your CS Fatoora account code.",
        security_note=f"This code expires in {context.get('expiry_minutes') or 10} minutes. " + (copy.get("footer_note") or "Never share this code with anyone."),
    )


def send_account_otp_email(*, email: str, purpose: str, code: str, user=None, metadata: dict | None = None) -> None:
    context = _email_template_context(code=code, email=email, purpose=purpose, user=user, metadata=metadata)
    copy = _load_email_copy(purpose=purpose, context=context)
    text_body = (
        f"{copy.get('heading') or 'Your verification code'}\n\n"
        f"{copy.get('body_text') or ''}\n\n"
        f"{copy.get('action_label') or 'Verification code'}: {code}\n"
        f"This code expires in {context['expiry_minutes']} minutes.\n"
        f"{copy.get('footer_note') or 'Never share this code with anyone.'}"
    )
    html_body = _build_otp_html(copy, code=code, context=context)
    from_email = getattr(settings, "DEFAULT_FROM_EMAIL", "CS Fatoora <no-reply@crescentsphere.com>")
    message = EmailMultiAlternatives(copy.get("subject") or "Your CS Fatoora verification code", text_body, from_email, [email])
    message.attach_alternative(html_body, "text/html")
    try:
        sent_count = message.send(fail_silently=False)
    except Exception as exc:
        # Log only structured transport metadata. Exception text can contain
        # addresses, provider response bodies, or credentials.
        status_code = exc.status_code if isinstance(exc, MailerAPIError) else None
        error_code = exc.code if isinstance(exc, MailerAPIError) else type(exc).__name__
        error_code = "".join(character for character in str(error_code) if character.isalnum() or character == "_")[:80]
        logger.error(
            "Account OTP email submission failed (status=%s, code=%s)",
            status_code, error_code,
            extra={"otp_purpose": purpose, "recipient_domain": email.rsplit("@", 1)[-1].lower() if "@" in email else ""},
        )
        raise AccountEmailDeliveryError("Verification email could not be submitted.") from exc
    if sent_count != 1:
        logger.error(
            "Account OTP email backend reported no accepted message",
            extra={"otp_purpose": purpose, "recipient_domain": email.rsplit("@", 1)[-1].lower() if "@" in email else ""},
        )
        raise AccountEmailDeliveryError("Verification email could not be submitted.")




# ---------------------------------------------------------------------------
# Account notification emails
# ---------------------------------------------------------------------------

_EVENT_NOTIFICATION_MAP = {
    AccountSecurityEvent.EventType.SIGN_UP: AccountNotificationEmailTemplate.Key.WELCOME,
    AccountSecurityEvent.EventType.SIGN_IN: AccountNotificationEmailTemplate.Key.NEW_SIGN_IN,
    AccountSecurityEvent.EventType.SIGN_IN_FAILED: AccountNotificationEmailTemplate.Key.SIGN_IN_FAILED,
    AccountSecurityEvent.EventType.EMAIL_VERIFIED: AccountNotificationEmailTemplate.Key.EMAIL_VERIFIED,
    AccountSecurityEvent.EventType.EMAIL_CHANGED: AccountNotificationEmailTemplate.Key.EMAIL_CHANGED,
    AccountSecurityEvent.EventType.PASSWORD_RESET: AccountNotificationEmailTemplate.Key.PASSWORD_RESET_COMPLETED,
    AccountSecurityEvent.EventType.PASSWORD_CHANGED: AccountNotificationEmailTemplate.Key.PASSWORD_CHANGED,
    AccountSecurityEvent.EventType.SESSION_REVOKED: AccountNotificationEmailTemplate.Key.SESSION_REVOKED,
    AccountSecurityEvent.EventType.TWO_FACTOR_UPDATED: AccountNotificationEmailTemplate.Key.TWO_FACTOR_UPDATED,
    AccountSecurityEvent.EventType.PROFILE_UPDATED: AccountNotificationEmailTemplate.Key.PROFILE_UPDATED,
}


def _default_notification_copy(key: str) -> dict[str, object]:
    defaults: dict[str, dict[str, object]] = {
        AccountNotificationEmailTemplate.Key.WELCOME: {
            "subject": "Welcome to CS Fatoora",
            "preheader": "Your account and workspace are ready.",
            "heading": "Welcome to CS Fatoora",
            "body_text": "Hi {{ user_name }}, your CS Fatoora account has been created. You can now manage notes, documents, business records, billing, and compliance access from one secure workspace.",
            "action_label": "Open workspace",
            "action_url": "/",
            "footer_note": "If you did not create this account, contact {{ support_email }}.",
            "send_email": True,
        },
        AccountNotificationEmailTemplate.Key.EMAIL_VERIFIED: {
            "subject": "Your CS Fatoora email is verified",
            "preheader": "Email verification was completed successfully.",
            "heading": "Email verified",
            "body_text": "Your email address {{ email }} has been verified for CS Fatoora.",
            "action_label": "View account security",
            "action_url": "/profile/security",
            "footer_note": "We send important security and billing notices to this address.",
            "send_email": True,
        },
        AccountNotificationEmailTemplate.Key.EMAIL_CHANGED: {
            "subject": "Your CS Fatoora email was changed",
            "preheader": "Your login email was updated after OTP verification.",
            "heading": "Email changed",
            "body_text": "Your CS Fatoora login email was changed from {{ old_email }} to {{ email }}. If this was not you, contact {{ support_email }} immediately.",
            "action_label": "Review security",
            "action_url": "/profile/security",
            "footer_note": "Email changes require one-time passcode verification.",
            "send_email": True,
        },
        AccountNotificationEmailTemplate.Key.PASSWORD_CHANGED: {
            "subject": "Your CS Fatoora password was changed",
            "preheader": "A password change was completed on your account.",
            "heading": "Password changed",
            "body_text": "The password for {{ email }} was changed. Device: {{ device }}. Browser: {{ browser }}. IP: {{ ip_address }}. If this was not you, reset your password immediately.",
            "action_label": "Review security",
            "action_url": "/profile/security",
            "footer_note": "CS Fatoora will never ask for your password or OTP code.",
            "send_email": True,
        },
        AccountNotificationEmailTemplate.Key.PASSWORD_RESET_COMPLETED: {
            "subject": "Your CS Fatoora password was reset",
            "preheader": "Your password was reset using OTP verification.",
            "heading": "Password reset completed",
            "body_text": "Your password was reset successfully for {{ email }}. If this was not you, contact {{ support_email }} immediately.",
            "action_label": "Sign in",
            "action_url": "/login",
            "footer_note": "Password reset requires a one-time code sent to your email.",
            "send_email": True,
        },
        AccountNotificationEmailTemplate.Key.NEW_SIGN_IN: {
            "subject": "New sign-in to your CS Fatoora account",
            "preheader": "A new session was created for your account.",
            "heading": "New sign-in",
            "body_text": "A new sign-in was detected for {{ email }}. Device: {{ device }}. Browser: {{ browser }}. IP: {{ ip_address }}.",
            "action_label": "Review sessions",
            "action_url": "/profile/security",
            "footer_note": "If this was you, no action is needed. If not, revoke the session and change your password.",
            "send_email": True,
        },
        AccountNotificationEmailTemplate.Key.SIGN_IN_FAILED: {
            "subject": "Failed sign-in attempt on CS Fatoora",
            "preheader": "A failed sign-in attempt was recorded.",
            "heading": "Failed sign-in attempt",
            "body_text": "A failed sign-in attempt was recorded for {{ email }}. IP: {{ ip_address }}. If this was not you, keep two-factor authentication enabled.",
            "action_label": "Review security",
            "action_url": "/profile/security",
            "footer_note": "This notification is disabled by default to avoid noisy alerts. Enable it in Django Admin if needed.",
            "send_email": False,
        },
        AccountNotificationEmailTemplate.Key.SESSION_REVOKED: {
            "subject": "CS Fatoora session revoked",
            "preheader": "A signed-in device/session was revoked.",
            "heading": "Session revoked",
            "body_text": "A session was revoked for {{ email }}. {{ event_detail }}",
            "action_label": "View sessions",
            "action_url": "/profile/security",
            "footer_note": "You can manage active sessions from Security & verification.",
            "send_email": True,
        },
        AccountNotificationEmailTemplate.Key.TWO_FACTOR_UPDATED: {
            "subject": "CS Fatoora two-factor setting changed",
            "preheader": "Your two-factor authentication status changed.",
            "heading": "Two-factor setting updated",
            "body_text": "Two-factor authentication was updated for {{ email }}. {{ event_detail }}",
            "action_label": "Review security",
            "action_url": "/profile/security",
            "footer_note": "2FA changes require one-time passcode verification.",
            "send_email": True,
        },
        AccountNotificationEmailTemplate.Key.PROFILE_UPDATED: {
            "subject": "CS Fatoora profile settings updated",
            "preheader": "Your profile or account settings were updated.",
            "heading": "Profile updated",
            "body_text": "Profile settings were updated for {{ email }}. {{ event_detail }}",
            "action_label": "Open profile",
            "action_url": "/profile",
            "footer_note": "This notification is disabled by default. Enable it from Django Admin if you need profile update alerts.",
            "send_email": False,
        },
        AccountNotificationEmailTemplate.Key.SOCIAL_LOGIN_CONNECTED: {
            "subject": "Social login connected to CS Fatoora",
            "preheader": "A social login method was connected.",
            "heading": "Social login connected",
            "body_text": "{{ event_detail }} You can manage connected login methods from Security & verification.",
            "action_label": "Manage login methods",
            "action_url": "/profile/security",
            "footer_note": "Keep connected accounts up to date to protect access.",
            "send_email": True,
        },
        AccountNotificationEmailTemplate.Key.SOCIAL_LOGIN_DISCONNECTED: {
            "subject": "Social login disconnected from CS Fatoora",
            "preheader": "A social login method was removed.",
            "heading": "Social login disconnected",
            "body_text": "{{ event_detail }} If this was not you, review your account security.",
            "action_label": "Review security",
            "action_url": "/profile/security",
            "footer_note": "You can reconnect supported login methods from the sign-in flow.",
            "send_email": True,
        },
        AccountNotificationEmailTemplate.Key.PLAN_ACTIVATED: {
            "subject": "CS Fatoora plan activated",
            "preheader": "Your selected access plan is active.",
            "heading": "Plan activated",
            "body_text": "{{ plan_name }} is now active for {{ email }}. Access family: {{ plan_family }}.",
            "action_label": "Open billing",
            "action_url": "/billing",
            "footer_note": "This is a test activation notice until payment integration is connected.",
            "send_email": True,
        },
        AccountNotificationEmailTemplate.Key.PLAN_DEACTIVATED: {
            "subject": "CS Fatoora plan access changed",
            "preheader": "One of your plan access families was deactivated.",
            "heading": "Plan access changed",
            "body_text": "{{ plan_family }} access was deactivated for {{ email }}. Current plan context: {{ plan_name }}.",
            "action_label": "Open billing",
            "action_url": "/billing",
            "footer_note": "You can reactivate access from Billing & Plans while test activation is enabled.",
            "send_email": True,
        },
    }
    copy = defaults.get(key, {
        "subject": "CS Fatoora account notification",
        "preheader": "CS Fatoora account update.",
        "heading": "Account update",
        "body_text": "There was an account update for {{ email }}.",
        "action_label": "Open CS Fatoora",
        "action_url": "/",
        "footer_note": "Contact {{ support_email }} if you need help.",
        "send_email": True,
    }).copy()
    copy.setdefault("accent_color", "#0f5ef7")
    copy.setdefault("display_order", 0)
    return copy


def _notification_template_context(*, user, key: str, request=None, event: AccountSecurityEvent | None = None, metadata: dict | None = None) -> dict[str, object]:
    metadata = metadata or {}
    user_agent = get_request_user_agent(request) if request is not None else (getattr(event, "user_agent", "") if event is not None else "")
    return {
        "user_name": _user_display_name(user) if user is not None else "there",
        "email": getattr(user, "email", "") or metadata.get("email", ""),
        "old_email": metadata.get("old_email", ""),
        "new_email": metadata.get("new_email", ""),
        "product_name": getattr(settings, "DOCGEN_PRODUCT_NAME", "CS Fatoora"),
        "brand_logo_url": f"{getattr(settings, 'DOCGEN_PUBLIC_BASE_URL', '').rstrip('/')}/email-assets/docs.png" if getattr(settings, "DOCGEN_PUBLIC_BASE_URL", "") else "",
        "support_email": getattr(settings, "DOCGEN_SUPPORT_EMAIL", "support@crescentsphere.com"),
        "current_year": timezone.now().year,
        "ip_address": get_request_ip(request) if request is not None else (getattr(event, "ip_address", "") or ""),
        "device": metadata.get("device") or _device_label(user_agent),
        "browser": metadata.get("browser") or _browser_label(user_agent),
        "event_title": getattr(event, "title", "") if event is not None else metadata.get("event_title", ""),
        "event_detail": getattr(event, "detail", "") if event is not None else metadata.get("event_detail", ""),
        "plan_name": metadata.get("plan_name", ""),
        "plan_family": metadata.get("plan_family", ""),
        "action_url": metadata.get("action_url", ""),
        "metadata": metadata,
    }


def _load_notification_copy(*, key: str, context: dict[str, object]) -> dict[str, object] | None:
    template = AccountNotificationEmailTemplate.objects.filter(key=key, is_active=True).first()
    if template is None:
        copy = _default_notification_copy(key)
    else:
        copy = {
            "subject": template.subject,
            "preheader": template.preheader,
            "heading": template.heading or template.get_key_display(),
            "body_text": template.body_text,
            "action_label": template.action_label,
            "action_url": template.action_url,
            "footer_note": template.footer_note,
            "accent_color": template.accent_color or "#0f5ef7",
            "send_email": bool(template.send_email),
        }
    if not bool(copy.get("send_email", True)):
        return None
    return {key_name: (_render_string(str(value), context) if isinstance(value, str) else value) for key_name, value in copy.items()}


def _absolute_action_url(action_url: str, request=None) -> str:
    action_url = (action_url or "").strip()
    if not action_url:
        return ""
    if action_url.startswith("http://") or action_url.startswith("https://"):
        return action_url
    base_url = getattr(settings, "DOCGEN_FRONTEND_BASE_URL", "").strip().rstrip("/")
    if base_url:
        return f"{base_url}/{action_url.lstrip('/')}"
    if request is not None:
        try:
            return request.build_absolute_uri(action_url)
        except Exception:
            return action_url
    return action_url


def _build_notification_html(copy: dict[str, object], context: dict[str, object], *, request=None) -> str:
    details = tuple((label, context.get(key)) for label, key in (("Device", "device"), ("Browser", "browser"), ("IP address", "ip_address")))
    return render_transactional_email(
        "docs", str(copy.get("heading") or "Account update"), str(copy.get("body_text") or ""),
        action_url=_absolute_action_url(str(copy.get("action_url") or context.get("action_url") or ""), request=request),
        action_label=str(copy.get("action_label") or "Open CS Fatoora"),
        preheader=str(copy.get("preheader") or ""), security_note=str(copy.get("footer_note") or ""),
        details=details,
    )


def send_account_notification_email(*, user, key: str, request=None, metadata: dict | None = None, to_email: str | None = None, event: AccountSecurityEvent | None = None) -> bool:
    if user is None and not to_email:
        return False
    context = _notification_template_context(user=user, key=key, request=request, event=event, metadata=metadata)
    if to_email:
        context["email"] = to_email
    copy = _load_notification_copy(key=key, context=context)
    if copy is None:
        return False
    recipient = to_email or getattr(user, "email", "")
    if not recipient:
        return False
    text_body = (
        f"{copy.get('heading') or 'CS Fatoora account update'}\n\n"
        f"{copy.get('body_text') or ''}\n\n"
        f"{copy.get('footer_note') or ''}"
    )
    action_url = _absolute_action_url(str(copy.get("action_url") or context.get("action_url") or ""), request=request)
    if copy.get("action_label") and action_url:
        text_body = f"{text_body}\n\n{copy.get('action_label')}: {action_url}"
    html_body = _build_notification_html(copy, context, request=request)
    from_email = getattr(settings, "DEFAULT_FROM_EMAIL", "CS Fatoora <no-reply@crescentsphere.com>")
    message = EmailMultiAlternatives(str(copy.get("subject") or "CS Fatoora account notification"), text_body, from_email, [recipient])
    message.attach_alternative(html_body, "text/html")
    try:
        message.send(fail_silently=True)
        return True
    except Exception:  # pragma: no cover - email backends vary by environment.
        return False


def _send_security_event_notification(*, event: AccountSecurityEvent, request=None) -> None:
    key = _EVENT_NOTIFICATION_MAP.get(event.event_type)
    if not key or event.user is None:
        return
    metadata = dict(event.metadata or {})
    metadata.setdefault("event_title", event.title)
    metadata.setdefault("event_detail", event.detail)
    send_account_notification_email(user=event.user, key=key, request=request, metadata=metadata, event=event)
    if key == AccountNotificationEmailTemplate.Key.EMAIL_CHANGED:
        old_email = str(metadata.get("old_email") or "").strip().lower()
        if old_email and old_email != str(getattr(event.user, "email", "")).strip().lower():
            send_account_notification_email(user=event.user, key=key, request=request, metadata=metadata, to_email=old_email, event=event)


@transaction.atomic
def create_account_otp(*, email: str, purpose: str, user=None, request=None, metadata: dict | None = None, send_email: bool = True, queue_email: bool = False) -> tuple[AccountOTP, str]:
    normalized_email = str(email or "").strip().lower()
    # Serialize issuance across API workers, including addresses without a user.
    if connection.vendor == "postgresql":
        with connection.cursor() as cursor:
            cursor.execute("SELECT pg_advisory_xact_lock(hashtext(%s)::bigint)", [f"account-otp:{normalized_email}:{purpose}"])
    policy = get_account_security_policy()
    _assert_can_send_otp(email=normalized_email, purpose=purpose, user=user)
    code = _generate_otp_code()
    now = timezone.now()
    resend_seconds = int(policy.otp_resend_seconds)
    expiry_minutes = int(policy.otp_expiry_minutes)
    max_attempts = int(policy.otp_max_attempts)
    if purpose == AccountOTP.Purpose.PASSWORDLESS_LOGIN:
        recent = AccountOTP.objects.filter(email=normalized_email, purpose=purpose)
        latest = recent.order_by("-created_at").first()
        if latest and latest.created_at > now - timedelta(seconds=60):
            raise OTPResendTooSoon(max(1, 60 - int((now - latest.created_at).total_seconds())))
        if recent.filter(created_at__gt=now - timedelta(hours=1)).count() >= 5:
            raise OTPRateLimited(3600, "Hourly sign-in code limit reached.")
        resend_seconds = max(60, resend_seconds)
        expiry_minutes = min(10, max(1, expiry_minutes))
        max_attempts = min(5, max(1, max_attempts))
    AccountOTP.objects.filter(email=normalized_email, purpose=purpose, used_at__isnull=True).update(used_at=now)
    otp = AccountOTP.objects.create(
        user=user if getattr(user, "pk", None) else None,
        email=normalized_email,
        purpose=purpose,
        code_hash=AccountOTP.hash_code(code),
        expires_at=now + timedelta(minutes=expiry_minutes),
        resend_available_at=now + timedelta(seconds=resend_seconds),
        max_attempts=max_attempts,
        ip_address=get_request_ip(request) if request is not None else None,
        user_agent=get_request_user_agent(request) if request is not None else "",
        metadata=metadata or {},
    )
    try:
        if queue_email:
            from .email_delivery import queue_code
            queue_code(otp, code)
        elif send_email:
            send_account_otp_email(email=normalized_email, purpose=purpose, code=code, user=user, metadata=metadata)
    except AccountEmailDeliveryError:
        # A failed submission must not create a resend cooldown for a code the
        # user never received. Remove only this newly-created challenge and let
        # the API return a retryable delivery error.
        otp.delete()
        raise
    log_security_event(
        user=user if getattr(user, "pk", None) else None,
        event_type=AccountSecurityEvent.EventType.OTP_SENT,
        title="OTP requested" if queue_email or not send_email else "OTP sent",
        detail=f"Requested {purpose.replace('_', ' ')} code." if queue_email or not send_email else f"Sent {purpose.replace('_', ' ')} code to {normalized_email}.",
        request=request,
        metadata={"purpose": purpose, "email": normalized_email},
    )
    return otp, code


@transaction.atomic
def verify_account_otp(*, email: str, purpose: str, code: str, user=None, request=None, challenge_id=None) -> tuple[bool, str, AccountOTP | None]:
    normalized_email = str(email or "").strip().lower()
    queryset = AccountOTP.objects.select_for_update().filter(
        email=normalized_email, purpose=purpose, used_at__isnull=True,
        user_id=getattr(user, "pk", None),
    )
    if challenge_id is not None:
        queryset = queryset.filter(metadata__challenge_id=str(challenge_id))
    otp = queryset.order_by("-created_at").first()
    if otp is None:
        return False, "No active verification code was found. Request a new code.", None
    if otp.is_expired:
        return False, "This verification code has expired. Request a new code.", otp
    if otp.attempts >= otp.max_attempts:
        return False, "Too many attempts. Request a new code.", otp

    otp.attempts += 1
    if not hmac.compare_digest(otp.code_hash, AccountOTP.hash_code(code)):
        otp.save(update_fields=["attempts", "updated_at"])
        return False, "The code is not correct. Please check and try again.", otp

    otp.used_at = timezone.now()
    otp.save(update_fields=["attempts", "used_at", "updated_at"])
    log_security_event(
        user=user or otp.user,
        event_type=AccountSecurityEvent.EventType.OTP_VERIFIED,
        title="OTP verified",
        detail=f"Verified {purpose.replace('_', ' ')} code for {normalized_email}.",
        request=request,
        metadata={"purpose": purpose, "email": normalized_email},
    )
    return True, "Code verified.", otp



# ---------------------------------------------------------------------------
# Sign-in lockout controls
# ---------------------------------------------------------------------------

def get_login_lockout_wait_seconds(*, email: str, request=None) -> int:
    policy = get_account_security_policy()
    now = timezone.now()
    failure_window_start = now - timedelta(minutes=int(policy.login_failure_window_minutes))
    queryset = AccountSecurityEvent.objects.filter(
        event_type=AccountSecurityEvent.EventType.SIGN_IN_FAILED,
        created_at__gte=failure_window_start,
    )
    normalized_email = str(email or "").strip().lower()
    if normalized_email:
        queryset = queryset.filter(metadata__email=normalized_email)
    ip_address = get_request_ip(request) if request is not None else None
    if ip_address and not normalized_email:
        queryset = queryset.filter(ip_address=ip_address)
    failures = list(queryset.order_by("-created_at")[: int(policy.login_max_failed_attempts)])
    if len(failures) < int(policy.login_max_failed_attempts):
        return 0
    latest_failure = failures[0]
    lockout_until = latest_failure.created_at + timedelta(minutes=int(policy.login_lockout_minutes))
    wait_seconds = int((lockout_until - now).total_seconds())
    return max(0, wait_seconds)


def assert_login_not_locked(*, email: str, request=None) -> None:
    wait_seconds = get_login_lockout_wait_seconds(email=email, request=request)
    if wait_seconds > 0:
        raise LoginLocked(wait_seconds)


def public_security_policy_payload() -> dict[str, object]:
    policy = get_account_security_policy()
    return {
        "allow_signup": bool(policy.allow_signup),
        "allow_passwordless_login": bool(policy.allow_passwordless_login),
        "require_email_verification_for_login": bool(policy.require_email_verification_for_login) or getattr(settings, "DOCGEN_REQUIRE_EMAIL_VERIFICATION", False),
        "otp_expiry_minutes": int(policy.otp_expiry_minutes),
        "otp_resend_seconds": int(policy.otp_resend_seconds),
        "otp_max_attempts": int(policy.otp_max_attempts),
        "login_lockout_minutes": int(policy.login_lockout_minutes),
    }


# ---------------------------------------------------------------------------
# User-visible account sessions
# ---------------------------------------------------------------------------

def _browser_label(user_agent: str) -> str:
    ua = user_agent or ""
    if "Edg/" in ua:
        return "Microsoft Edge"
    if "OPR/" in ua or "Opera" in ua:
        return "Opera"
    if "Chrome/" in ua and "Chromium" not in ua:
        return "Chrome"
    if "Firefox/" in ua:
        return "Firefox"
    if "Safari/" in ua and "Chrome/" not in ua:
        return "Safari"
    if "Postman" in ua:
        return "Postman"
    return "Browser session"


def _device_label(user_agent: str) -> str:
    ua = user_agent or ""
    if any(token in ua for token in ("iPhone", "Android", "Mobile")):
        if "iPhone" in ua:
            return "iPhone • Mobile"
        if "Android" in ua:
            return "Android • Mobile"
        return "Mobile device"
    if "iPad" in ua or "Tablet" in ua:
        return "Tablet device"
    if "Windows" in ua:
        return "Windows • Desktop"
    if "Macintosh" in ua or "Mac OS" in ua:
        return "macOS • Desktop"
    if "Linux" in ua:
        return "Linux • Desktop"
    return "Current device"


def create_account_session(*, user, request=None, metadata: dict | None = None) -> AccountSession:
    """Create a user-visible account session for JWT sign-in/signup."""
    user_agent = get_request_user_agent(request) if request is not None else ""
    ip_address = get_request_ip(request) if request is not None else None
    session = AccountSession.objects.create(
        user=user,
        ip_address=ip_address,
        user_agent=user_agent,
        device_label=_device_label(user_agent),
        browser_label=_browser_label(user_agent),
        location_label="Approx location unavailable",
        metadata=metadata or {},
    )
    log_security_event(
        user=user,
        event_type=AccountSecurityEvent.EventType.SESSION_CREATED,
        title="New session created",
        detail=f"{session.device_label} signed in.",
        request=request,
        metadata={"session_id": str(session.session_id), "device": session.device_label, "browser": session.browser_label},
    )
    return session


def get_current_session_id(request) -> str | None:
    auth = getattr(request, "auth", None)
    try:
        sid = auth.get("sid") if auth is not None else None
    except AttributeError:
        sid = None
    return str(sid) if sid else None


def has_verified_mfa_session(request, user):
    from uuid import UUID
    sid = get_current_session_id(request) or getattr(request, "session", {}).get("account_mfa_sid")
    try:
        sid = UUID(str(sid))
    except (ValueError, TypeError):
        return False
    return AccountSession.objects.filter(user=user, session_id=sid, revoked_at__isnull=True, ended_at__isnull=True, metadata__mfa_verified=True, created_at__gt=timezone.now() - timedelta(days=7)).exists()

def touch_current_account_session(request) -> AccountSession | None:
    sid = get_current_session_id(request)
    if not sid or not getattr(request.user, "is_authenticated", False):
        return None


    session = AccountSession.objects.filter(user=request.user, session_id=sid).first()
    if session and session.is_active:
        session.last_seen_at = timezone.now()
        session.ip_address = get_request_ip(request) or session.ip_address
        session.user_agent = get_request_user_agent(request) or session.user_agent
        session.save(update_fields=["last_seen_at", "ip_address", "user_agent", "updated_at"])
        return session
    return session


def end_current_account_session(request, *, revoked: bool = False) -> AccountSession | None:
    session = touch_current_account_session(request)
    if not session:
        return None
    now = timezone.now()
    if revoked:
        session.revoked_at = session.revoked_at or now
    session.ended_at = session.ended_at or now
    session.save(update_fields=["revoked_at", "ended_at", "updated_at"])
    return session



def _blacklist_refresh_jti(refresh_jti: str) -> None:
    if not refresh_jti:
        return
    try:
        from rest_framework_simplejwt.token_blacklist.models import BlacklistedToken, OutstandingToken
    except Exception:  # pragma: no cover - blacklist app may be disabled in some deployments.
        return
    token = OutstandingToken.objects.filter(jti=refresh_jti).first()
    if token is not None:
        BlacklistedToken.objects.get_or_create(token=token)

def revoke_account_session(*, user, session_id: str, request=None) -> tuple[bool, str]:
    session = AccountSession.objects.filter(user=user, session_id=session_id).first()
    if session is None:
        return False, "Session was not found."
    current_sid = get_current_session_id(request) if request is not None else None
    if current_sid and str(session.session_id) == current_sid:
        return False, "You cannot revoke the current session from this list. Use Sign out instead."
    if not session.is_active:
        return True, "Session is already inactive."
    now = timezone.now()
    session.revoked_at = now
    session.ended_at = now
    session.save(update_fields=["revoked_at", "ended_at", "updated_at"])
    _blacklist_refresh_jti(session.refresh_jti)
    log_security_event(
        user=user,
        event_type=AccountSecurityEvent.EventType.SESSION_REVOKED,
        title="Session revoked",
        detail=f"Revoked {session.device_label} session.",
        request=request,
        metadata={"session_id": str(session.session_id), "device": session.device_label, "browser": session.browser_label},
    )
    return True, "Session revoked successfully."


def revoke_account_credentials(*, user, exclude_session_id=None):
    """Recovery invalidates sessions and every outstanding account challenge."""
    now = timezone.now()
    from .models import AccountMfaChallenge
    AccountMfaChallenge.objects.filter(user=user, used_at__isnull=True).update(used_at=now)
    AccountOTP.objects.filter(user=user, used_at__isnull=True).update(used_at=now)
    sessions = AccountSession.objects.filter(user=user, revoked_at__isnull=True, ended_at__isnull=True)
    if exclude_session_id:
        sessions = sessions.exclude(session_id=exclude_session_id)
    for jti in sessions.values_list("refresh_jti", flat=True):
        _blacklist_refresh_jti(jti)
    sessions.update(revoked_at=now, ended_at=now)
    from oauth2_provider.models import get_access_token_model, get_refresh_token_model, get_grant_model
    get_refresh_token_model().objects.filter(user=user).delete()
    get_access_token_model().objects.filter(user=user).delete()
    get_grant_model().objects.filter(user=user).delete()


def serialize_account_session(session: AccountSession, *, current_session_id: str | None = None) -> dict[str, object]:
    return {
        "id": str(session.session_id),
        "device": session.device_label,
        "browser": session.browser_label,
        "ip_address": session.ip_address,
        "location": session.location_label,
        "last_active": session.last_seen_at.isoformat(),
        "started_at": session.started_at.isoformat(),
        "current": str(session.session_id) == str(current_session_id) if current_session_id else False,
        "active": session.is_active,
        "revoked_at": session.revoked_at.isoformat() if session.revoked_at else None,
        "ended_at": session.ended_at.isoformat() if session.ended_at else None,
    }

def sync_allauth_email_verification(user) -> None:
    try:
        from allauth.account.models import EmailAddress
    except Exception:  # pragma: no cover
        return
    if user is None or not getattr(user, "email", None):
        return
    EmailAddress.objects.update_or_create(
        user=user,
        email=user.email,
        defaults={"primary": True, "verified": bool(getattr(user, "is_email_verified", False))},
    )
