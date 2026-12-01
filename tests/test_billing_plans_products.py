from __future__ import annotations

from datetime import timedelta

import pytest
from django.test import override_settings
from rest_framework.test import APIRequestFactory, force_authenticate
from django.core.exceptions import ValidationError
from django.utils import timezone

from apps.billing.customer_changes import (
    customer_add_product,
    customer_assign_business,
    customer_cancel_product_removal,
    customer_change_plan,
    customer_schedule_product_removal,
    customer_unassign_business,
    plans_products_snapshot,
)
from apps.billing.domain import ASSIGNMENT_ENTITLEMENT_AUTHORITY, activate_subscription_product, ensure_billing_account
from apps.billing.product_access import get_business_product_access
from apps.billing.models import (
    BillingAccountSubscription,
    BillingAuditEvent,
    BillingAuditSource,
    BillingBusinessAssignmentStatus,
    BillingCustomerMutation,
    BillingOperatingPlan,
    BillingSubscriptionProduct,
    BillingSubscriptionProductStatus,
)
from apps.api.v1.views.billing_plans_products import billing_plans_products


pytestmark = pytest.mark.django_db


def _subscription(*, user, plan_code: str = "business") -> BillingAccountSubscription:
    account = ensure_billing_account(owner=user)
    account.metadata = {**(account.metadata or {}), "entitlement_authority": ASSIGNMENT_ENTITLEMENT_AUTHORITY}
    account.save(update_fields=["metadata", "updated_at"])
    now = timezone.now()
    return BillingAccountSubscription.objects.create(
        billing_account=account,
        plan=BillingOperatingPlan.objects.get(code=plan_code),
        billing_interval="monthly",
        current_period_start=now,
        current_period_end=now + timedelta(days=30),
    )


def test_plans_products_snapshot_is_catalog_and_assignment_authoritative(user, business):
    subscription = _subscription(user=user)
    zatca = activate_subscription_product(subscription=subscription, product_code="zatca")
    customer_assign_business(
        user=user,
        product_code="zatca",
        business=business,
        expected_revision=zatca.revision,
        idempotency_key="assign-zatca-1",
    )

    snapshot = plans_products_snapshot(user=user, selected_business=business)

    assert snapshot["writesEnabled"] is True
    assert snapshot["authority"] == ASSIGNMENT_ENTITLEMENT_AUTHORITY
    assert snapshot["subscription"]["planCode"] == "business"
    assert {plan["code"] for plan in snapshot["plans"]} >= {"essentials", "business", "scale"}
    zatca_row = next(row for row in snapshot["products"] if row["code"] == "zatca")
    assert zatca_row["subscriptionProduct"]["effective"] is True
    assert any(item["businessId"] == str(business.pk) and item["effective"] for item in zatca_row["assignments"])
    business_plan = next(plan for plan in snapshot["plans"] if plan["code"] == "business")
    price = next(item for item in business_plan["products"] if item["code"] == "zatca")["prices"]["monthly"]
    assert price["amountExVat"] == "159.00"
    assert price["amountInclVat"] == "182.85"


def test_plans_products_catalog_read_ignores_an_unavailable_business_selection(user, business, django_user_model):
    member = django_user_model.objects.create_user(username="billing-catalog-member", password="not-used")
    # Keep this account outside automatic signup-trial recovery: this test covers
    # catalog access without a subscription, not newly registered trial owners.
    member.date_joined = timezone.now() - timedelta(days=30)
    member.save(update_fields=["date_joined"])
    request = APIRequestFactory().get(
        "/api/v1/billing/plans-products/",
        HTTP_X_BUSINESS_ID=str(business.pk),
    )
    force_authenticate(request, user=member)

    response = billing_plans_products(request)

    assert response.status_code == 200
    assert {plan["code"] for plan in response.data["plans"]} >= {"essentials", "business", "scale"}
    assert response.data["writesEnabled"] is False
    assert response.data["selectedBusinessId"] is None


def test_paid_product_addition_returns_authoritative_payment_quote_without_granting_access(user):
    subscription = _subscription(user=user)

    result = customer_add_product(
        user=user,
        product_code="zatca",
        expected_revision=subscription.revision,
        idempotency_key="paid-zatca-1",
    )

    assert result["status"] == "payment_required"
    assert result["paymentInfrastructureReady"] is False
    assert result["quote"]["amountExVat"] == "159.00"
    assert result["quote"]["amountInclVat"] == "182.85"
    assert not BillingSubscriptionProduct.objects.filter(subscription=subscription, product__code="zatca").exists()
    receipt = BillingCustomerMutation.objects.get(idempotency_key="paid-zatca-1")
    assert receipt.status == "blocked"


def test_product_reduction_is_period_end_scheduled_idempotent_and_api_audited(user):
    subscription = _subscription(user=user)
    product = activate_subscription_product(subscription=subscription, product_code="zatca")

    first = customer_schedule_product_removal(
        user=user,
        product_code="zatca",
        expected_revision=product.revision,
        idempotency_key="remove-zatca-1",
    )
    replay = customer_schedule_product_removal(
        user=user,
        product_code="zatca",
        expected_revision=product.revision,
        idempotency_key="remove-zatca-1",
    )

    product.refresh_from_db()
    assert first["status"] == "scheduled"
    assert replay["idempotentReplay"] is True
    assert product.status == BillingSubscriptionProductStatus.SCHEDULED_REMOVAL
    assert product.removal_effective_at == subscription.current_period_end
    event = BillingAuditEvent.objects.get(action="product.removal_scheduled")
    assert event.source == BillingAuditSource.API
    assert event.actor_id == user.id

    cancelled = customer_cancel_product_removal(
        user=user,
        product_code="zatca",
        expected_revision=product.revision,
        idempotency_key="keep-zatca-1",
    )
    product.refresh_from_db()
    assert cancelled["status"] == "cancelled"
    assert product.status == BillingSubscriptionProductStatus.ACTIVE
    assert product.removal_effective_at is None


def test_business_assignment_changes_use_product_and_assignment_revisions(user, business):
    subscription = _subscription(user=user)
    product = activate_subscription_product(subscription=subscription, product_code="documents")

    assigned = customer_assign_business(
        user=user,
        product_code="documents",
        business=business,
        expected_revision=product.revision,
        idempotency_key="assign-documents-1",
    )
    assert assigned["status"] == "applied"

    assignment = product.business_assignments.get(business=business)
    removed = customer_unassign_business(
        user=user,
        product_code="documents",
        business=business,
        expected_revision=assignment.revision,
        idempotency_key="unassign-documents-1",
    )
    assignment.refresh_from_db()
    assert removed["status"] == "applied"
    assert assignment.status == BillingBusinessAssignmentStatus.INACTIVE

    with pytest.raises(ValidationError, match="revision conflict"):
        customer_unassign_business(
            user=user,
            product_code="documents",
            business=business,
            expected_revision=1,
            idempotency_key="unassign-documents-stale",
        )


def test_plan_expansion_requires_payment_and_reduction_is_scheduled(user):
    subscription = _subscription(user=user, plan_code="business")
    activate_subscription_product(subscription=subscription, product_code="zatca")

    expansion = customer_change_plan(
        user=user,
        target_plan_code="scale",
        expected_revision=subscription.revision,
        idempotency_key="plan-scale-1",
    )
    assert expansion["status"] == "payment_required"
    subscription.refresh_from_db()
    assert subscription.plan.code == "business"
    assert "scheduled_plan_change" not in (subscription.metadata or {})

    reduction = customer_change_plan(
        user=user,
        target_plan_code="essentials",
        expected_revision=subscription.revision,
        idempotency_key="plan-essentials-1",
    )
    subscription.refresh_from_db()
    assert reduction["status"] == "scheduled"
    assert subscription.plan.code == "business"
    assert subscription.metadata["scheduled_plan_change"]["targetPlanCode"] == "essentials"
    assert subscription.metadata["scheduled_plan_change"]["capacityValidationPending"] is False


@override_settings(BILLING_TEST_PLAN_ACTIVATION=True)
def test_test_plan_selection_immediately_activates_all_products_for_owned_business(user, business):
    subscription = _subscription(user=user, plan_code="essentials")

    result = customer_change_plan(
        user=user,
        target_plan_code="essentials",
        expected_revision=subscription.revision,
        idempotency_key="test-plan-essentials-activation",
    )

    subscription.refresh_from_db()
    assert result["status"] == "applied"
    assert result["testingMode"] is True
    assert set(result["activatedProducts"]) == {"documents", "zatca"}
    assert subscription.plan.code == "essentials"
    assert subscription.metadata["test_plan_activation"]["requestId"]
    assert set(
        BillingSubscriptionProduct.objects.filter(
            subscription=subscription,
            status=BillingSubscriptionProductStatus.ACTIVE,
            business_assignments__business=business,
            business_assignments__status=BillingBusinessAssignmentStatus.ACTIVE,
        ).values_list("product__code", flat=True)
    ) == {"documents", "zatca"}
    assert all(
        state.commercial_access == "active" and state.business_assignment == "active"
        for state in get_business_product_access(user=user, business=business)
    )


@override_settings(BILLING_TEST_PLAN_ACTIVATION=True)
def test_test_product_addition_immediately_activates_and_assigns_business(user, business):
    subscription = _subscription(user=user, plan_code="essentials")

    result = customer_add_product(
        user=user,
        product_code="documents",
        expected_revision=subscription.revision,
        idempotency_key="test-add-documents",
    )

    assert result["status"] == "applied"
    assert result["testingMode"] is True
    assert result["productCode"] == "documents"
    assert result["assignedBusinessIds"] == [str(business.pk)]
    assert BillingSubscriptionProduct.objects.filter(
        subscription=subscription,
        product__code="documents",
        status=BillingSubscriptionProductStatus.ACTIVE,
        business_assignments__business=business,
        business_assignments__status=BillingBusinessAssignmentStatus.ACTIVE,
    ).exists()


def test_idempotency_key_cannot_be_reused_for_different_payload(user):
    subscription = _subscription(user=user)
    customer_add_product(
        user=user,
        product_code="zatca",
        expected_revision=subscription.revision,
        idempotency_key="same-key",
    )

    with pytest.raises(ValidationError, match="different Billing request"):
        customer_add_product(
            user=user,
            product_code="documents",
            expected_revision=subscription.revision,
            idempotency_key="same-key",
        )
