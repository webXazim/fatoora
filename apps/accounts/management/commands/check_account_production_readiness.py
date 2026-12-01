from __future__ import annotations

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from apps.accounts.models import (
    AccountEmailTemplate,
    AccountNotificationEmailTemplate,
    AccountSecurityPolicy,
    AccountSocialProviderSetting,
)


class Command(BaseCommand):
    help = "Check account/auth production readiness settings and admin-managed security content."

    def add_arguments(self, parser):
        parser.add_argument(
            "--strict",
            action="store_true",
            help="Fail on warnings that are strongly recommended for production.",
        )

    def handle(self, *args, **options):
        strict = bool(options.get("strict"))
        errors: list[str] = []
        warnings: list[str] = []

        policy = AccountSecurityPolicy.objects.filter(is_active=True).order_by("priority", "name").first()
        if policy is None:
            errors.append("No active AccountSecurityPolicy exists.")
        else:
            if policy.otp_expiry_minutes > 15:
                warnings.append("OTP expiry is longer than 15 minutes.")
            if policy.otp_resend_seconds < 30:
                warnings.append("OTP resend cooldown is shorter than 30 seconds.")
            if policy.otp_max_attempts > 6:
                warnings.append("OTP max attempts is higher than 6.")
            if policy.login_max_failed_attempts > 8:
                warnings.append("Failed-login lockout threshold is higher than 8 attempts.")
            if not policy.require_email_verification_for_login:
                warnings.append("Email verification is not required before login by active policy.")

        required_otp_templates = {choice[0] for choice in AccountEmailTemplate._meta.get_field("purpose").choices}
        active_otp_templates = set(
            AccountEmailTemplate.objects.filter(is_active=True).values_list("purpose", flat=True)
        )
        missing_otp = sorted(required_otp_templates - active_otp_templates)
        if missing_otp:
            warnings.append(f"Missing/inactive OTP email templates: {', '.join(missing_otp)}.")

        enabled_notifications = AccountNotificationEmailTemplate.objects.filter(is_active=True, send_email=True).count()
        if enabled_notifications < 5:
            warnings.append("Fewer than 5 account notification templates are enabled.")

        active_social = AccountSocialProviderSetting.objects.filter(is_active=True).values_list("provider", flat=True)
        for provider in active_social:
            # allauth SocialApp availability is checked dynamically by the API; here we only warn.
            warnings.append(
                f"Social provider '{provider}' is active. Confirm the matching allauth SocialApp has production credentials."
            )

        if not getattr(settings, "DEBUG", False):
            if getattr(settings, "DOCGEN_EXPOSE_DEBUG_OTP_CODES", False):
                errors.append("DOCGEN_EXPOSE_DEBUG_OTP_CODES must be false in production.")
            if not getattr(settings, "DOCGEN_SECURITY_HEADERS_ENABLED", False):
                errors.append("DOCGEN_SECURITY_HEADERS_ENABLED must be true in production.")
            if getattr(settings, "ACCOUNT_EMAIL_VERIFICATION", "") != "mandatory":
                errors.append("ACCOUNT_EMAIL_VERIFICATION must be mandatory in production.")
            if not getattr(settings, "SESSION_COOKIE_SECURE", False):
                errors.append("SESSION_COOKIE_SECURE must be true in production.")
            if not getattr(settings, "CSRF_COOKIE_SECURE", False):
                errors.append("CSRF_COOKIE_SECURE must be true in production.")

        if strict:
            errors.extend(warnings)
            warnings = []

        for warning in warnings:
            self.stdout.write(self.style.WARNING(f"WARNING: {warning}"))

        if errors:
            for error in errors:
                self.stderr.write(self.style.ERROR(f"ERROR: {error}"))
            raise CommandError("Account production readiness check failed.")

        self.stdout.write(self.style.SUCCESS("Account production readiness check passed."))
