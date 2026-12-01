from __future__ import annotations
from apps.accounts import authenticator_api as mfa

from django.urls import path
from rest_framework.routers import DefaultRouter
from rest_framework_simplejwt.views import TokenRefreshView

from apps.api.v1.views.auth import (
    FederationUserInfoView,
    change_email_confirm,
    change_email_start,
    change_password,
    federation_callback,
    federation_complete,
    federation_session_account,
    federation_start,
    federation_status,
    login,
    logout,
    browser_session_logout,
    browser_session_sync,
    me,
    password_reset_confirm,
    password_reset_verify,
    password_reset_start,
    passwordless_confirm,
    passwordless_start,
    revoke_session,
    security_overview,
    security_policy,
    send_otp,
    signup,
    social_disconnect,
    social_providers,
    social_session_token,
    two_factor_login_confirm,
    two_factor_settings_confirm,
    two_factor_settings_start,
    verify_otp,
)

from apps.api.v1.views.audit import (
    business_audit,
    business_audit_export,
)

from apps.api.v1.views.billing_plans_products import (
    billing_plans_products,
    billing_plans_products_action,
)
from apps.api.v1.views.billing_usage_storage import billing_usage_storage
from apps.api.v1.views.billing_payment import billing_payment_billing, billing_profile_update
from apps.api.v1.views.billing_provider import (
    billing_checkout_confirm_invoice_payment,
    billing_checkout_prepare,
    billing_checkout_status,
    billing_payment_method_handoff,
    billing_provider_webhook,
)
from apps.api.v1.views.billing_moyasar import (
    moyasar_checkout_page, moyasar_checkout_claim, moyasar_checkout_return,
    moyasar_payment_method_page, moyasar_payment_method_claim, moyasar_payment_method_return,
)
from apps.api.v1.views.billing_paypal import paypal_invoice_order, paypal_invoice_return
from apps.api.v1.views.billing_history import (
    billing_history,
    billing_history_export,
    billing_history_record_download,
    billing_history_record_email,
)

from apps.api.v1.views.business_access import (
    BusinessMembershipViewSet,
    BusinessModuleAssignmentViewSet,
    BusinessModuleRoleViewSet,
    BusinessPermissionViewSet,
    current_module_access,
)

from apps.api.v1.views.business_users import business_users, business_user_detail, business_user_delete_unused
from apps.api.v1.views.business_assignments import business_assignments, business_user_assignments
from apps.api.v1.views.business_roles import business_roles, business_role_detail, business_role_archive, business_role_policy








from apps.api.v1.views.zatca import (
    ZatcaDocumentRecordViewSet,
    ZatcaEGSSequenceViewSet,
    ZatcaIntegrationProfileViewSet,
    ZatcaProductionCutoverApprovalViewSet,
    ZatcaReportingJobViewSet,
    ZatcaSubmissionAttemptViewSet,
)

app_name = "api_v1"

router = DefaultRouter(trailing_slash=True)

router.register(r"business-admin/memberships", BusinessMembershipViewSet, basename="business-membership")
router.register(r"business-admin/permissions", BusinessPermissionViewSet, basename="business-permission")
router.register(r"business-admin/module-roles", BusinessModuleRoleViewSet, basename="business-module-role")
router.register(r"business-admin/module-assignments", BusinessModuleAssignmentViewSet, basename="business-module-assignment")

router.register(r"zatca/integration-profiles", ZatcaIntegrationProfileViewSet, basename="zatca-integration-profile")
router.register(r"zatca/document-records", ZatcaDocumentRecordViewSet, basename="zatca-document-record")
router.register(r"zatca/submission-attempts", ZatcaSubmissionAttemptViewSet, basename="zatca-submission-attempt")
router.register(r"zatca/egs-sequences", ZatcaEGSSequenceViewSet, basename="zatca-egs-sequence")
router.register(r"zatca/reporting-jobs", ZatcaReportingJobViewSet, basename="zatca-reporting-job")
router.register(r"zatca/production-cutover-approvals", ZatcaProductionCutoverApprovalViewSet, basename="zatca-production-cutover-approval")

urlpatterns = [
    path("auth/mfa/revoke-others/", mfa.revoke_others, name="authenticator-revoke-others"),
    path("auth/mfa/status/", mfa.status, name="authenticator-status"),
    path("auth/mfa/setup/", mfa.setup, name="authenticator-setup"),
    path("auth/mfa/enable/", mfa.enable, name="authenticator-enable"),
    path("auth/mfa/disable/", mfa.disable, name="authenticator-disable"),
    path("auth/mfa/recovery/", mfa.recovery, name="authenticator-recovery"),
    path("auth/mfa/login/", mfa.login, name="authenticator-login"),
    path("auth/token/", login, name="auth-token"),
    path("auth/token/refresh/", TokenRefreshView.as_view(), name="auth-token-refresh"),
    path("auth/logout/", logout, name="auth-logout"),
    path("auth/browser-session/logout/", browser_session_logout, name="auth-browser-session-logout"),
    path("auth/browser-session/sync/", browser_session_sync, name="auth-browser-session-sync"),
    path("auth/signup/", signup, name="auth-signup"),
    path("users/me/", me, name="auth-me"),
    path("billing/plans-products/", billing_plans_products, name="billing-plans-products"),
    path("billing/plans-products/actions/", billing_plans_products_action, name="billing-plans-products-action"),
    path("billing/usage-storage/", billing_usage_storage, name="billing-usage-storage"),
    path("billing/payment-billing/", billing_payment_billing, name="billing-payment-billing"),
    path("billing/payment-billing/profile/", billing_profile_update, name="billing-profile-update"),
    path("billing/payment-billing/checkout/", billing_checkout_prepare, name="billing-checkout-prepare"),
    path("billing/payment-billing/checkout/<uuid:checkout_id>/", billing_checkout_status, name="billing-checkout-status"),
    path("billing/payment-billing/checkout/<uuid:checkout_id>/confirm-invoice-payment/", billing_checkout_confirm_invoice_payment, name="billing-checkout-confirm-invoice-payment"),
    path("billing/payment-billing/payment-method/handoff/", billing_payment_method_handoff, name="billing-payment-method-handoff"),
    path("billing/payment-billing/provider/<slug:provider>/webhook/", billing_provider_webhook, name="billing-provider-webhook"),
    path("billing/payment-billing/moyasar/checkout/", moyasar_checkout_page, name="billing-moyasar-checkout"),
    path("billing/payment-billing/moyasar/checkout/claim/", moyasar_checkout_claim, name="billing-moyasar-checkout-claim"),
    path("billing/payment-billing/moyasar/checkout/return/", moyasar_checkout_return, name="billing-moyasar-checkout-return"),
    path("billing/payment-billing/moyasar/payment-method/", moyasar_payment_method_page, name="billing-moyasar-payment-method"),
    path("billing/payment-billing/moyasar/payment-method/claim/", moyasar_payment_method_claim, name="billing-moyasar-payment-method-claim"),
    path("billing/payment-billing/moyasar/payment-method/return/", moyasar_payment_method_return, name="billing-moyasar-payment-method-return"),
    path("billing/history/", billing_history, name="billing-history"),
    path("billing/history/invoice/<uuid:invoice_id>/paypal/order/", paypal_invoice_order, name="billing-paypal-invoice-order"),
    path("billing/paypal/return/", paypal_invoice_return, name="billing-paypal-invoice-return"),
    path("billing/history/export/", billing_history_export, name="billing-history-export"),
    path("billing/history/<str:kind>/<uuid:record_id>/download/", billing_history_record_download, name="billing-history-record-download"),
    path("billing/history/<str:kind>/<uuid:record_id>/email/", billing_history_record_email, name="billing-history-record-email"),
    path("business-admin/users/", business_users, name="business-admin-users"),
    path("business-admin/users/<int:user_id>/", business_user_detail, name="business-admin-user-detail"),
    path("business-admin/users/<int:user_id>/delete-unused/", business_user_delete_unused, name="business-admin-user-delete-unused"),
    path("business-admin/assignments/", business_assignments, name="business-admin-assignments"),
    path("business-admin/users/<int:user_id>/assignments/", business_user_assignments, name="business-admin-user-assignments"),
    path("business-admin/roles/", business_roles, name="business-admin-roles"),
    path("business-admin/roles/policy/", business_role_policy, name="business-admin-role-policy"),
    path("business-admin/roles/<uuid:role_id>/", business_role_detail, name="business-admin-role-detail"),
    path("business-admin/roles/<uuid:role_id>/archive/", business_role_archive, name="business-admin-role-archive"),
    path("business-admin/current-access/", current_module_access, name="business-admin-current-access"),
    path("business-admin/audit/", business_audit, name="business-admin-audit"),
    path("business-admin/audit/export/", business_audit_export, name="business-admin-audit-export"),
    path("auth/otp/send/", send_otp, name="auth-otp-send"),
    path("auth/otp/verify/", verify_otp, name="auth-otp-verify"),
    path("auth/password-reset/start/", password_reset_start, name="auth-password-reset-start"),
    path("auth/password-reset/verify/", password_reset_verify, name="auth-password-reset-verify"),
    path("auth/password-reset/confirm/", password_reset_confirm, name="auth-password-reset-confirm"),
    path("auth/passwordless/start/", passwordless_start, name="auth-passwordless-start"),
    path("auth/passwordless/confirm/", passwordless_confirm, name="auth-passwordless-confirm"),
    path("auth/2fa/login/confirm/", two_factor_login_confirm, name="auth-two-factor-login-confirm"),
    path("auth/2fa/settings/start/", two_factor_settings_start, name="auth-two-factor-settings-start"),
    path("auth/2fa/settings/confirm/", two_factor_settings_confirm, name="auth-two-factor-settings-confirm"),
    path("auth/change-email/start/", change_email_start, name="auth-change-email-start"),
    path("auth/change-email/confirm/", change_email_confirm, name="auth-change-email-confirm"),
    path("auth/change-password/", change_password, name="auth-change-password"),
    path("auth/security/", security_overview, name="auth-security"),
    path("auth/security-policy/", security_policy, name="auth-security-policy"),
    path("auth/social/providers/", social_providers, name="auth-social-providers"),
    path("auth/social/session-token/", social_session_token, name="auth-social-session-token"),
    path("auth/social/disconnect/", social_disconnect, name="auth-social-disconnect"),
    path("auth/sessions/revoke/", revoke_session, name="auth-session-revoke"),
    path("federation/userinfo/", FederationUserInfoView.as_view(), name="federation-userinfo"),
    path("auth/federation/status/", federation_status, name="federation-status"),
    path("auth/federation/session-account/", federation_session_account, name="federation-session-account"),
    path("auth/federation/start/", federation_start, name="federation-start"),
    path("auth/federation/callback/", federation_callback, name="federation-callback"),
    path("auth/federation/complete/", federation_complete, name="federation-complete"),
    *router.urls,
]
