from __future__ import annotations

from datetime import timedelta

import pytest
from django.utils import timezone

from apps.billing.domain import (
    activate_subscription_product,
    assign_subscription_product_to_business,
    ensure_billing_account,
)
from apps.billing.entitlements import ASSIGNMENT_ENTITLEMENT_AUTHORITY
from apps.billing.models import (
    BillingAccountSubscription,
    BillingOperatingPlan,
    BillingPlan,
    BillingPlanFamily,
    BillingSubscription,
)
from apps.billing.product_access import get_product_access_snapshot


pytestmark = pytest.mark.django_db


def _promoted_subscription(*, user, plan_code: str = "business") -> BillingAccountSubscription:
    account = ensure_billing_account(owner=user)
    return BillingAccountSubscription.objects.create(
        billing_account=account,
        plan=BillingOperatingPlan.objects.get(code=plan_code),
        current_period_end=timezone.now() + timedelta(days=30),
    )


def test_subscription_product_and_business_assignment_are_separate_states(user, business):
    subscription = _promoted_subscription(user=user)
    activate_subscription_product(subscription=subscription, product_code="zatca")

    snapshot = get_product_access_snapshot(user=user, business=business, product_code="zatca")

    assert snapshot.commercial_access == "active"
    assert snapshot.business_assignment == "inactive"
    assert snapshot.effective_access == "none"
    assert snapshot.action == "manage_assignment"
    assert snapshot.reason_code == "business_not_assigned"


def test_zatca_paid_access_without_production_onboarding_is_setup_required(user, business):
    # A retained legacy row may coexist for evidence, but only generic subscription/assignment
    # state is allowed to grant production access after the Billing freeze.
    plan = BillingPlan.objects.create(
        slug=f"legacy-zatca-{business.pk}",
        family=BillingPlanFamily.ZATCA,
        name="Legacy ZATCA",
    )
    BillingSubscription.objects.create(
        user=user,
        business=business,
        zatca_plan=plan,
        zatca_access_active=True,
        selected_by=user,
        current_period_end=timezone.now() + timedelta(days=30),
    )
    subscription = _promoted_subscription(user=user)
    zatca = activate_subscription_product(subscription=subscription, product_code="zatca")
    assign_subscription_product_to_business(subscription_product=zatca, business=business)

    snapshot = get_product_access_snapshot(user=user, business=business, product_code="zatca")

    assert snapshot.commercial_access == "active"
    assert snapshot.business_assignment == "active"
    assert snapshot.readiness == "setup_required"
    assert snapshot.effective_access == "setup_only"
    assert snapshot.action == "complete_setup"
    assert snapshot.reason_code == "zatca_onboarding_required"
