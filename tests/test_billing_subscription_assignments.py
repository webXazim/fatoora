from __future__ import annotations

import pytest
from django.core.exceptions import ValidationError

from apps.billing.domain import (
    activate_subscription_product,
    assign_subscription_product_to_business,
    ensure_billing_account,
    legacy_commercial_snapshot,
    remove_subscription_product_from_business,
    subscription_capacity_snapshot,
)
from apps.billing.models import (
    BillingAccountSubscription,
    BillingBusinessAssignmentStatus,
    BillingOperatingPlan,
    BillingSubscriptionProductStatus,
)


pytestmark = pytest.mark.django_db


def _subscription(*, user, plan_code: str = "essentials") -> BillingAccountSubscription:
    account = ensure_billing_account(owner=user)
    return BillingAccountSubscription.objects.create(
        billing_account=account,
        plan=BillingOperatingPlan.objects.get(code=plan_code),
    )


def test_subscription_product_activation_is_plan_bound_and_idempotent(user):
    subscription = _subscription(user=user, plan_code="business")

    first = activate_subscription_product(subscription=subscription, product_code="zatca")
    second = activate_subscription_product(subscription=subscription, product_code="zatca")

    assert first.pk == second.pk
    assert second.status == BillingSubscriptionProductStatus.ACTIVE
    assert second.storage_contribution_bytes == 5 * 1024 * 1024 * 1024
    assert second.revision == 2


def test_business_capacity_counts_distinct_businesses_not_products(user, business, second_business_same_owner):
    subscription = _subscription(user=user, plan_code="essentials")
    documents = activate_subscription_product(subscription=subscription, product_code="documents")
    zatca = activate_subscription_product(subscription=subscription, product_code="zatca")

    first = assign_subscription_product_to_business(subscription_product=documents, business=business)
    same_business_other_product = assign_subscription_product_to_business(
        subscription_product=zatca,
        business=business,
    )

    assert first.status == BillingBusinessAssignmentStatus.ACTIVE
    assert same_business_other_product.status == BillingBusinessAssignmentStatus.ACTIVE
    snapshot = subscription_capacity_snapshot(subscription=subscription)
    assert snapshot.used_businesses == 1
    assert snapshot.business_limit == 1
    assert snapshot.available_businesses == 0

    with pytest.raises(ValidationError, match="Business capacity reached"):
        assign_subscription_product_to_business(
            subscription_product=zatca,
            business=second_business_same_owner,
        )


def test_removing_last_assignment_for_business_releases_capacity(user, business, second_business_same_owner):
    subscription = _subscription(user=user, plan_code="essentials")
    zatca = activate_subscription_product(subscription=subscription, product_code="zatca")
    assignment = assign_subscription_product_to_business(subscription_product=zatca, business=business)

    removed = remove_subscription_product_from_business(assignment=assignment)
    assert removed.status == BillingBusinessAssignmentStatus.INACTIVE
    assert subscription_capacity_snapshot(subscription=subscription).used_businesses == 0

    replacement = assign_subscription_product_to_business(
        subscription_product=zatca,
        business=second_business_same_owner,
    )
    assert replacement.status == BillingBusinessAssignmentStatus.ACTIVE


def test_foreign_business_cannot_be_assigned_to_billing_account(user, foreign_business):
    subscription = _subscription(user=user, plan_code="business")
    zatca = activate_subscription_product(subscription=subscription, product_code="zatca")

    with pytest.raises(ValidationError, match="billing account owner"):
        assign_subscription_product_to_business(subscription_product=zatca, business=foreign_business)


def test_new_assignment_domain_does_not_change_legacy_entitlement(user, business):
    subscription = _subscription(user=user, plan_code="business")
    zatca = activate_subscription_product(subscription=subscription, product_code="zatca")
    assign_subscription_product_to_business(subscription_product=zatca, business=business)

    assert legacy_commercial_snapshot(user=user, business=business).product_codes == frozenset()
