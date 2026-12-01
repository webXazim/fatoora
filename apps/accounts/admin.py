from django.contrib import admin
from django.contrib.auth.admin import UserAdmin as DjangoUserAdmin

from .models import AccountEmailTemplate, AccountNotificationEmailTemplate, AccountOTP, AccountSecurityEvent, AccountSecurityPolicy, AccountSession, AccountSocialProviderSetting, FederatedIdentity, User


@admin.register(User)
class UserAdmin(DjangoUserAdmin):
    fieldsets = DjangoUserAdmin.fieldsets + (
        ("CS Fatoora profile", {"fields": ("full_name", "is_email_verified", "phone_number", "job_title")}),
        ("Preferences", {"fields": ("preferred_language", "preferred_timezone", "email_notifications", "product_updates", "compact_ui", "default_landing_page", "document_creation_landing_page")}),
        ("Security", {"fields": ("last_password_change_at", "two_factor_enabled")}),
    )
    list_display = ("username", "email", "full_name", "is_email_verified", "is_active", "date_joined")
    list_filter = DjangoUserAdmin.list_filter + ("is_email_verified", "two_factor_enabled")
    search_fields = ("username", "email", "full_name")

    def save_model(self, request, obj, form, change):
        super().save_model(request, obj, form, change)
        if not change:
            from apps.billing.trials import start_signup_trial
            start_signup_trial(obj)


@admin.register(AccountOTP)
class AccountOTPAdmin(admin.ModelAdmin):
    list_display = ("email", "purpose", "user", "expires_at", "used_at", "attempts", "created_at")
    list_filter = ("purpose", "used_at", "created_at")
    search_fields = ("email", "user__email", "user__username")
    readonly_fields = ("code_hash", "created_at", "updated_at", "attempts", "used_at")
    date_hierarchy = "created_at"


@admin.register(AccountSecurityEvent)
class AccountSecurityEventAdmin(admin.ModelAdmin):
    list_display = ("title", "event_type", "user", "ip_address", "created_at")
    list_filter = ("event_type", "created_at")
    search_fields = ("title", "detail", "user__email", "user__username")
    readonly_fields = ("created_at", "updated_at")
    date_hierarchy = "created_at"


@admin.register(AccountSession)
class AccountSessionAdmin(admin.ModelAdmin):
    list_display = ("user", "device_label", "browser_label", "ip_address", "last_seen_at", "revoked_at", "ended_at")
    list_filter = ("revoked_at", "ended_at", "started_at", "last_seen_at")
    search_fields = ("user__email", "user__username", "device_label", "browser_label", "ip_address", "session_id", "refresh_jti")
    readonly_fields = ("session_id", "refresh_jti", "ip_address", "user_agent", "device_label", "browser_label", "location_label", "started_at", "last_seen_at", "revoked_at", "ended_at", "metadata", "created_at", "updated_at")
    date_hierarchy = "last_seen_at"


@admin.register(FederatedIdentity)
class FederatedIdentityAdmin(admin.ModelAdmin):
    list_display = ("user", "provider", "email_at_link", "last_login_at", "created_at")
    list_filter = ("provider", "last_login_at", "created_at")
    search_fields = ("user__email", "user__username", "email_at_link", "subject")
    raw_id_fields = ("user",)
    readonly_fields = ("provider", "subject", "email_at_link", "last_login_at", "created_at", "updated_at")


@admin.register(AccountEmailTemplate)
class AccountEmailTemplateAdmin(admin.ModelAdmin):
    list_display = ("purpose", "subject", "is_active", "updated_at")
    list_filter = ("purpose", "is_active")
    search_fields = ("subject", "heading", "body_text")
    fieldsets = (
        ("Template", {"fields": ("purpose", "is_active", "subject", "preheader", "heading", "body_text")}),
        ("Presentation", {"fields": ("action_label", "accent_color", "footer_note")}),
    )




@admin.register(AccountNotificationEmailTemplate)
class AccountNotificationEmailTemplateAdmin(admin.ModelAdmin):
    list_display = ("key", "subject", "send_email", "is_active", "display_order", "updated_at")
    list_filter = ("key", "send_email", "is_active")
    search_fields = ("subject", "heading", "body_text", "preheader")
    fieldsets = (
        ("Template", {"fields": ("key", "is_active", "send_email", "subject", "preheader", "heading", "body_text")}),
        ("Action", {"fields": ("action_label", "action_url")}),
        ("Presentation", {"fields": ("accent_color", "footer_note", "display_order")}),
    )


@admin.register(AccountSecurityPolicy)
class AccountSecurityPolicyAdmin(admin.ModelAdmin):
    list_display = ("name", "is_active", "priority", "otp_expiry_minutes", "otp_resend_seconds", "otp_hourly_limit", "login_max_failed_attempts", "login_lockout_minutes", "require_email_verification_for_login")
    list_filter = ("is_active", "allow_signup", "allow_passwordless_login", "require_email_verification_for_login")
    search_fields = ("name",)
    fieldsets = (
        ("Policy", {"fields": ("name", "is_active", "priority")}),
        ("Access gates", {"fields": ("allow_signup", "allow_passwordless_login", "require_email_verification_for_login")}),
        ("OTP controls", {"fields": ("otp_expiry_minutes", "otp_resend_seconds", "otp_max_attempts", "otp_hourly_limit", "otp_daily_limit")}),
        ("Sign-in lockout", {"fields": ("login_failure_window_minutes", "login_max_failed_attempts", "login_lockout_minutes")}),
    )


@admin.register(AccountSocialProviderSetting)
class AccountSocialProviderSettingAdmin(admin.ModelAdmin):
    list_display = ("provider", "is_active", "allow_login", "allow_signup", "button_label", "display_order")
    list_filter = ("is_active", "allow_login", "allow_signup")
    search_fields = ("provider", "button_label", "description")
    fieldsets = (
        ("Provider", {"fields": ("provider", "is_active", "display_order")}),
        ("Availability", {"fields": ("allow_login", "allow_signup")}),
        ("Frontend copy", {"fields": ("button_label", "description")}),
    )
