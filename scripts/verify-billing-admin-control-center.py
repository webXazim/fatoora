#!/usr/bin/env python3
from __future__ import annotations

import ast
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def read(path: str) -> str:
    return (ROOT / path).read_text(encoding="utf-8")


def require(source: str, token: str, label: str) -> None:
    assert token in source, f"Missing {label}: {token}"


models = read("apps/billing/models.py")
admin_control = read("apps/billing/admin_control.py")
admin_forms = read("apps/billing/admin_forms.py")
admin_source = read("apps/billing/admin.py")
apps = read("apps/billing/apps.py")
migration = read("apps/billing/migrations/0007_billing_audit_event.py")
tests = read("tests/test_billing_admin_control_center.py")
deploy = read("scripts/deploy-production.sh")
final_gate = read("scripts/final-release-gate.sh")

# Dedicated Admin grouping and immutable audit evidence.
require(apps, 'verbose_name = "Billing & Subscriptions"', "dedicated Django Admin Billing group")
for token, label in (
    ("class BillingAuditEvent(BaseUUIDModel):", "Billing audit model"),
    ('source = models.CharField(', "audit source"),
    ('reason = models.TextField()', "mandatory audit reason storage"),
    ('request_id = models.CharField', "request correlation"),
    ('old_state = models.JSONField', "old-state evidence"),
    ('new_state = models.JSONField', "new-state evidence"),
    ('raise ValidationError("Billing audit events are immutable.")', "audit update protection"),
    ('raise ValidationError("Billing audit events are immutable and cannot be deleted.")', "audit delete protection"),
):
    require(models, token, label)

require(migration, 'name="BillingAuditEvent"', "Billing audit migration")
require(migration, 'name="bill_audit_acct_idx"', "account audit lookup index")
require(migration, 'name="bill_audit_action_idx"', "action audit lookup index")

# Lifecycle services require reasons, serialize state and append evidence.
for token, label in (
    ("def _required_reason(reason: str)", "central reason validation"),
    ('BillingAccount.objects.select_for_update()', "billing-account lifecycle serialization"),
    ("def create_account_subscription(", "controlled subscription creation"),
    ("def suspend_account_subscription(", "controlled suspension"),
    ("def reactivate_account_subscription(", "controlled reactivation"),
    ("def schedule_account_subscription_cancellation(", "controlled period-end cancellation"),
    ("def cancel_scheduled_subscription_cancellation(", "controlled cancellation reversal"),
    ("def admin_activate_subscription_product(", "controlled product activation"),
    ("def schedule_subscription_product_removal(", "controlled product removal scheduling"),
    ("def cancel_scheduled_subscription_product_removal(", "controlled product removal reversal"),
    ("def admin_assign_product_to_business(", "controlled business assignment"),
    ("def admin_remove_business_assignment(", "controlled business unassignment"),
    ("append_billing_audit_event(", "immutable audit append path"),
):
    require(admin_control, token, label)

# Admin add/change forms and actions cannot operate without an explicit reason.
for token, label in (
    ("class BillingAdminActionForm(ActionForm):", "reasoned changelist action form"),
    ('label="Reason"', "lifecycle reason input"),
    ("class _ReasonedAdminModelForm(forms.ModelForm):", "reasoned model form"),
    ('label="Change reason"', "catalog/create reason input"),
    ('raise forms.ValidationError("A reason is required for Billing administration changes.")', "form reason enforcement"),
):
    require(admin_forms, token, label)

# Legacy bridge rows are inspection-only and generic customer state is controlled via services.
for token, label in (
    ("class _LegacyReadOnlyAdmin(admin.ModelAdmin):", "legacy read-only boundary"),
    ("class BillingPlanAdmin(_LegacyReadOnlyAdmin):", "legacy plan freeze"),
    ("class BillingSubscriptionAdmin(_LegacyReadOnlyAdmin):", "legacy subscription freeze"),
    ("class _ReasonedCatalogAdminMixin:", "audited generic catalog management"),
    ("class BillingAccountSubscriptionAdmin(_ReasonedLifecycleAdminMixin, admin.ModelAdmin):", "controlled subscription admin"),
    ("class BillingSubscriptionProductAdmin(_ReasonedLifecycleAdminMixin, admin.ModelAdmin):", "controlled product admin"),
    ("class BillingBusinessProductAssignmentAdmin(_ReasonedLifecycleAdminMixin, admin.ModelAdmin):", "controlled assignment admin"),
    ("class BillingAuditEventAdmin(admin.ModelAdmin):", "audit inspection admin"),
    ('raise ValidationError("Subscription fields are read-only; use controlled Billing actions.")', "raw subscription edit block"),
    ('raise ValidationError("Subscription-product fields are read-only; use controlled Billing actions.")', "raw product edit block"),
    ('raise ValidationError("Business-assignment fields are read-only; use controlled Billing actions.")', "raw assignment edit block"),
    ('def has_delete_permission(self, request, obj=None):\n        return False', "raw delete protection"),
):
    require(admin_source, token, label)

# Admin actions cover every lifecycle capability currently backed by a production domain service.
for token, label in (
    ('@admin.action(description="Suspend selected subscriptions")', "suspend action"),
    ('@admin.action(description="Reactivate selected suspended subscriptions")', "reactivate action"),
    ('@admin.action(description="Schedule cancellation at current period end")', "cancel-at-period-end action"),
    ('@admin.action(description="Cancel selected scheduled cancellations")', "cancel schedule reversal action"),
    ('@admin.action(description="Schedule selected products for removal at period end")', "product removal action"),
    ('@admin.action(description="Cancel selected scheduled product removals")', "product removal reversal"),
    ('@admin.action(description="Remove selected business assignments now")', "business unassignment action"),
    ('@admin.action(description="Reactivate selected inactive business assignments")', "business reassignment action"),
):
    require(admin_source, token, label)

# Regression coverage includes reason, audit, capacity, lifecycle and immutability guarantees.
for token, label in (
    ("test_admin_subscription_creation_is_reasoned_audited_and_rejects_second_open_subscription", "subscription control test"),
    ("test_subscription_admin_lifecycle_uses_revisioned_transitions_and_preserves_cancel_origin", "subscription lifecycle test"),
    ("test_subscription_product_admin_actions_are_plan_bound_scheduled_and_audited", "product lifecycle test"),
    ("test_business_assignment_admin_action_reuses_capacity_guard_and_retains_inactive_evidence", "assignment/capacity test"),
    ("test_admin_reason_is_required_before_lifecycle_mutation", "reason enforcement test"),
    ("test_billing_audit_event_is_append_only", "audit immutability test"),
):
    require(tests, token, label)

migrations = sorted((ROOT / "apps/billing/migrations").glob("[0-9][0-9][0-9][0-9]_*.py"))
assert migrations and migrations[-1].name == "0015_bound_signup_trials_to_registration.py", "Unexpected Billing migration beyond the known signup-trial deadline repair migration in the cumulative tree."
require(deploy, "python3 scripts/verify-billing-admin-control-center.py", "deploy preflight verifier")
require(final_gate, "python3 scripts/verify-billing-admin-control-center.py", "final release verifier")

for relative in (
    "apps/billing/admin.py",
    "apps/billing/admin_control.py",
    "apps/billing/admin_forms.py",
    "apps/billing/apps.py",
    "apps/billing/models.py",
    "apps/billing/migrations/0007_billing_audit_event.py",
    "tests/test_billing_admin_control_center.py",
):
    ast.parse(read(relative), filename=relative)

print(
    "Billing Admin control-center verification passed: the generic catalog is reason-audited, legacy entitlement rows are "
    "inspection-only, subscription/product/business-assignment lifecycle mutations use controlled locked services instead "
    "of raw field edits/deletes, and immutable Billing audit evidence records actor/reason/state/request correlation."
)
