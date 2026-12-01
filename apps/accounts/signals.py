from __future__ import annotations

from django.dispatch import receiver
from oauth2_provider.signals import app_authorized

from allauth.account.signals import email_confirmed, user_logged_in, user_signed_up

try:
    from allauth.socialaccount.signals import social_account_added, social_account_updated
except Exception:  # pragma: no cover - socialaccount is expected but optional in tests.
    social_account_added = None
    social_account_updated = None

from .models import AccountSecurityEvent, FederationConsent
from .services import ensure_default_business_for_user, log_security_event, send_account_notification_email, sync_allauth_email_verification


@receiver(app_authorized)
def remember_federation_consent(sender, request, token, **kwargs):
    if token.user_id is None or token.application_id is None:
        return
    scopes = " ".join(sorted(set((token.scope or "").split())))
    FederationConsent.objects.update_or_create(
        user_id=token.user_id,
        client_id=token.application.client_id,
        defaults={"scopes": scopes},
    )


def _hydrate_user_from_social(user, sociallogin=None) -> None:
    if user is None:
        return
    changed = []
    account = getattr(sociallogin, "account", None) if sociallogin is not None else None
    extra = getattr(account, "extra_data", {}) or {}
    full_name = (extra.get("name") or "").strip()
    first_name = (extra.get("given_name") or "").strip()
    last_name = (extra.get("family_name") or "").strip()
    if full_name and not getattr(user, "full_name", ""):
        user.full_name = full_name
        changed.append("full_name")
    if first_name and not getattr(user, "first_name", ""):
        user.first_name = first_name
        changed.append("first_name")
    if last_name and not getattr(user, "last_name", ""):
        user.last_name = last_name
        changed.append("last_name")
    # Most OAuth providers used here only return verified emails. Keep local and
    # allauth email state in sync so the SPA account pages show the same truth.
    email_verified = bool(extra.get("email_verified") or extra.get("verified_email"))
    if email_verified and not getattr(user, "is_email_verified", False):
        user.is_email_verified = True
        changed.append("is_email_verified")
    if changed:
        user.save(update_fields=[*changed, "updated_at"] if hasattr(user, "updated_at") else changed)
    sync_allauth_email_verification(user)
    ensure_default_business_for_user(user)


@receiver(user_signed_up)
def handle_user_signed_up(request, user, sociallogin=None, **kwargs):
    _hydrate_user_from_social(user, sociallogin=sociallogin)
    from apps.billing.trials import start_signup_trial
    start_signup_trial(user)
    log_security_event(
        user=user,
        event_type=AccountSecurityEvent.EventType.SIGN_UP,
        title="Account created",
        detail="Account was created using social sign-up." if sociallogin is not None else "Account was created.",
        request=request,
    )


@receiver(user_logged_in)
def handle_user_logged_in(request, user, **kwargs):
    sync_allauth_email_verification(user)
    ensure_default_business_for_user(user)
    log_security_event(
        user=user,
        event_type=AccountSecurityEvent.EventType.SIGN_IN,
        title="Successful sign-in",
        detail="Signed in using allauth session flow.",
        request=request,
    )


@receiver(email_confirmed)
def handle_email_confirmed(request, email_address, **kwargs):
    user = getattr(email_address, "user", None)
    if user is None:
        return
    user.email = email_address.email
    user.is_email_verified = True
    user.save(update_fields=["email", "is_email_verified", "updated_at"] if hasattr(user, "updated_at") else ["email", "is_email_verified"])
    log_security_event(
        user=user,
        event_type=AccountSecurityEvent.EventType.EMAIL_VERIFIED,
        title="Email verified",
        detail=f"Verified {email_address.email} using allauth confirmation.",
        request=request,
    )


if social_account_added is not None:
    @receiver(social_account_added)
    def handle_social_account_added(request, sociallogin, **kwargs):
        user = getattr(sociallogin, "user", None)
        _hydrate_user_from_social(user, sociallogin=sociallogin)
        provider = getattr(getattr(sociallogin, 'account', None), 'provider', 'social')
        detail = f"Connected {provider} login."
        log_security_event(
            user=user,
            event_type=AccountSecurityEvent.EventType.PROFILE_UPDATED,
            title="Social login connected",
            detail=detail,
            request=request,
            metadata={"provider": provider, "suppress_notification": True},
        )
        send_account_notification_email(
            user=user,
            key="social_login_connected",
            request=request,
            metadata={"event_detail": detail, "provider": provider},
        )

if social_account_updated is not None:
    @receiver(social_account_updated)
    def handle_social_account_updated(request, sociallogin, **kwargs):
        _hydrate_user_from_social(getattr(sociallogin, "user", None), sociallogin=sociallogin)
