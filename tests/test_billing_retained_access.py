from datetime import timedelta

import pytest
from django.core.exceptions import ValidationError
from django.utils import timezone
from rest_framework.exceptions import PermissionDenied

from apps.billing.customer_changes import customer_change_plan, plans_products_snapshot
from apps.billing.domain import activate_subscription_product, assign_subscription_product_to_business, ensure_billing_account
from apps.billing.entitlements import assignment_entitlement_snapshot, retained_product_read_access
from apps.billing.models import BillingAccountSubscription, BillingOperatingPlan, BillingInvoice, BillingAuditEvent
from apps.billing.product_access import get_product_access_snapshot
from apps.business_access.models import BusinessPermission
from apps.business_access.services import module_access_snapshot, require_module_permission

pytestmark = pytest.mark.django_db


@pytest.fixture
def assigned(user, business, generic_billing_catalog):
    now = timezone.now()
    subscription = BillingAccountSubscription.objects.create(
        billing_account=ensure_billing_account(owner=user),
        plan=BillingOperatingPlan.objects.get(code="essentials"),
        status="trialing", current_period_start=now-timedelta(days=15),
        current_period_end=now-timedelta(days=1), trial_end=now-timedelta(days=1),
    )
    # Assign while the commercial lifecycle is operational, as an actual signup does.
    for code in ("documents", "zatca"):
        product = activate_subscription_product(subscription=subscription, product_code=code)
        assign_subscription_product_to_business(subscription_product=product, business=business)
        BusinessPermission.objects.get_or_create(code=f"{code}.view", defaults={"module": code, "label": "Read existing records"})
        BusinessPermission.objects.get_or_create(code=f"{code}.manage", defaults={"module": code, "label": "Manage records"})
    return subscription


@pytest.mark.parametrize("status", ["trialing", "active", "expired", "cancelled", "restricted"])
def test_expired_products_keep_authorized_read_access_without_paid_rights(assigned, user, business, status):
    assigned.status = status
    assigned.save(update_fields=["status"])
    assert not assignment_entitlement_snapshot(user=user, business=business).product_codes
    snapshot = plans_products_snapshot(user=user, selected_business=business)
    if snapshot["subscription"] is not None:
        assert snapshot["subscription"]["effective"] is False
    for code in ("documents", "zatca"):
        state = get_product_access_snapshot(user=user, business=business, product_code=code)
        assert state.effective_access == "read_only"
        assert state.commercial_access == "inactive"
        assert state.business_assignment == "active"
        assert module_access_snapshot(user=user, business=business, module=code) is None
        access = module_access_snapshot(user=user, business=business, module=code, read_only=True)
        assert access.can(f"{code}.view")
        assert not access.can(f"{code}.manage")
        with pytest.raises(PermissionDenied):
            require_module_permission(user=user, business=business, module=code, permission=f"{code}.manage")


@pytest.mark.parametrize("block", ["account", "subscription", "product", "assignment", "business"])
def test_suspension_and_explicit_revocation_do_not_grant_retained_access(assigned, user, business, block):
    if block == "account":
        account = assigned.billing_account
        account.status = "suspended"
        account.save(update_fields=["status"])
    elif block == "subscription":
        assigned.status = "suspended"
        assigned.save(update_fields=["status"])
    elif block == "product":
        assigned.subscription_products.filter(product__code="documents").update(status="suspended")
    elif block == "assignment":
        from apps.billing.models import BillingBusinessProductAssignment
        BillingBusinessProductAssignment.objects.filter(business=business, subscription_product__product__code="documents").update(status="inactive")
    else:
        business.is_active = False
        business.save(update_fields=["is_active"])
    assert not retained_product_read_access(user=user, business=business, product_code="documents")
    assert get_product_access_snapshot(user=user, business=business, product_code="documents").effective_access == "none"


def test_retained_history_never_grants_another_tenant_or_an_unassigned_product(assigned, user, business, other_user, business_factory):
    other_business = business_factory(owner=other_user)
    assert module_access_snapshot(user=other_user, business=business, module="documents", read_only=True) is None
    assert not retained_product_read_access(user=user, business=other_business, product_code="documents")
    assert not retained_product_read_access(user=user, business=business, product_code="never-purchased")


@pytest.mark.parametrize("status", ["trialing", "active", "expired", "cancelled"])
def test_explicit_test_activation_replaces_expired_dates_without_new_trial_or_invoice(assigned, user, business, settings, status):
    settings.BILLING_TEST_PLAN_ACTIVATION = True
    assigned.status = status
    assigned.save(update_fields=["status"])
    assert plans_products_snapshot(user=user, selected_business=business)["writesEnabled"]
    result = customer_change_plan(user=user, target_plan_code="essentials", expected_revision=assigned.revision, idempotency_key="reactivate-expired-test")
    assigned.refresh_from_db()
    assert result["testingMode"] and result["status"] == "applied"
    assert assigned.status == "active"
    assert assigned.current_period_start <= timezone.now() < assigned.current_period_end
    assert assigned.trial_end is None and assigned.cancellation_effective_at is None
    assert plans_products_snapshot(user=user, selected_business=business)["subscription"]["effective"] is True
    assert assignment_entitlement_snapshot(user=user, business=business).product_codes == {"documents", "zatca"}
    assert not BillingInvoice.objects.exists()
    assert BillingAuditEvent.objects.filter(action="plan.test_activated").count() == 1
    period_end = assigned.current_period_end
    replay = customer_change_plan(user=user, target_plan_code="essentials", expected_revision=1, idempotency_key="reactivate-expired-test")
    assert replay["idempotentReplay"]
    assigned.refresh_from_db()
    assert assigned.current_period_end == period_end


def test_expired_test_activation_cannot_be_used_when_testing_is_disabled(assigned, user, settings):
    settings.BILLING_TEST_PLAN_ACTIVATION = False
    assigned.status = "expired"
    assigned.save(update_fields=["status"])
    with pytest.raises(ValidationError):
        customer_change_plan(user=user, target_plan_code="essentials", expected_revision=assigned.revision, idempotency_key="reject-free-renewal")







def test_test_activation_preserves_an_existing_live_period(assigned, user, settings):
    settings.BILLING_TEST_PLAN_ACTIVATION = True
    assigned.status = "active"
    assigned.current_period_end = timezone.now() + timedelta(days=25)
    assigned.save(update_fields=["status", "current_period_end"])
    start, end = assigned.current_period_start, assigned.current_period_end
    customer_change_plan(user=user, target_plan_code="essentials", expected_revision=assigned.revision, idempotency_key="preserve-live-period")
    assigned.refresh_from_db()
    assert (assigned.current_period_start, assigned.current_period_end) == (start, end)
