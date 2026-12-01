from __future__ import annotations

from datetime import timedelta

import pytest
from django.core.exceptions import ValidationError
from django.utils import timezone

from apps.billing.domain import (
    activate_subscription_product,
    assign_subscription_product_to_business,
    ensure_billing_account,
    promote_assignment_entitlement_authority,
    remove_subscription_product_from_business,
)
from apps.billing.entitlements import ASSIGNMENT_ENTITLEMENT_AUTHORITY, assignment_entitlement_snapshot
from apps.billing.models import (
    BillingAccountSubscription,
    BillingBusinessAssignmentStatus,
    BillingOperatingPlan,
    BillingPlan,
    BillingPlanFamily,
    BillingSubscription,
)
from apps.billing.services import get_billing_access


pytestmark = [pytest.mark.django_db, pytest.mark.usefixtures("generic_billing_catalog")]


def _legacy_subscription(*, user, business, documents: bool = True, zatca: bool = True):
    general = None
    zatca_plan = None
    if documents:
        general = BillingPlan.objects.create(
            slug=f"legacy-general-{business.pk}",
            family=BillingPlanFamily.GENERAL,
            name="Legacy General",
        )
    if zatca:
        zatca_plan = BillingPlan.objects.create(
            slug=f"legacy-zatca-{business.pk}",
            family=BillingPlanFamily.ZATCA,
            name="Legacy ZATCA",
        )
    return BillingSubscription.objects.create(
        user=user,
        business=business,
        general_plan=general,
        zatca_plan=zatca_plan,
        selected_by=user,
    )


def _new_subscription(*, user, plan_code: str = "business") -> BillingAccountSubscription:
    account = ensure_billing_account(owner=user)
    return BillingAccountSubscription.objects.create(
        billing_account=account,
        plan=BillingOperatingPlan.objects.get(code=plan_code),
        current_period_end=timezone.now() + timedelta(days=30),
    )


def test_retained_legacy_rows_never_override_assignment_authority(user, business):
    _legacy_subscription(user=user, business=business, documents=True, zatca=False)
    subscription = _new_subscription(user=user)
    zatca = activate_subscription_product(subscription=subscription, product_code="zatca")
    assign_subscription_product_to_business(subscription_product=zatca, business=business)

    access = get_billing_access(user=user, business=business)
    assert access.has_general_access is False
    assert access.has_zatca_access is True
    assert assignment_entitlement_snapshot(user=user, business=business).authoritative is True


def test_parity_gate_rejects_mismatch_and_does_not_flip_authority(user, business):
    _legacy_subscription(user=user, business=business, documents=True, zatca=True)
    subscription = _new_subscription(user=user)
    documents = activate_subscription_product(subscription=subscription, product_code="documents")
    assign_subscription_product_to_business(subscription_product=documents, business=business)

    account = subscription.billing_account
    with pytest.raises(ValidationError, match="not in parity"):
        promote_assignment_entitlement_authority(billing_account=account)

    account.refresh_from_db()
    assert account.metadata.get("entitlement_authority") != ASSIGNMENT_ENTITLEMENT_AUTHORITY
    # Parity promotion remains a migration-evidence tool only. Runtime access is already
    # assignment-authoritative and therefore exposes only the retained generic assignment.
    access = get_billing_access(user=user, business=business)
    assert access.has_general_access is True
    assert access.has_zatca_access is False


def test_parity_gate_preserves_valid_generic_products_beyond_legacy_evidence(user, business):
    _legacy_subscription(user=user, business=business, documents=True, zatca=False)
    subscription = _new_subscription(user=user)
    documents = activate_subscription_product(subscription=subscription, product_code="documents")
    zatca = activate_subscription_product(subscription=subscription, product_code="zatca")
    assign_subscription_product_to_business(subscription_product=documents, business=business)
    assign_subscription_product_to_business(subscription_product=zatca, business=business)

    account = promote_assignment_entitlement_authority(billing_account=subscription.billing_account)

    assert account.metadata["entitlement_authority"] == ASSIGNMENT_ENTITLEMENT_AUTHORITY
    snapshot = assignment_entitlement_snapshot(user=user, business=business)
    assert snapshot.has("documents") is True
    assert snapshot.has("zatca") is True


def test_assignment_authority_never_falls_back_after_historical_parity_marker(user, business):
    _legacy_subscription(user=user, business=business, documents=True, zatca=True)
    subscription = _new_subscription(user=user)
    documents = activate_subscription_product(subscription=subscription, product_code="documents")
    zatca = activate_subscription_product(subscription=subscription, product_code="zatca")
    document_assignment = assign_subscription_product_to_business(
        subscription_product=documents,
        business=business,
    )
    assign_subscription_product_to_business(subscription_product=zatca, business=business)

    account = promote_assignment_entitlement_authority(billing_account=subscription.billing_account)
    assert account.metadata["entitlement_authority"] == ASSIGNMENT_ENTITLEMENT_AUTHORITY

    access = get_billing_access(user=user, business=business)
    assert access.has_general_access is True
    assert access.has_zatca_access is True

    remove_subscription_product_from_business(assignment=document_assignment)
    access = get_billing_access(user=user, business=business)
    assert access.has_general_access is False
    assert access.has_zatca_access is True


def test_scheduled_assignment_remains_effective_until_removal_deadline(user, business):
    subscription = _new_subscription(user=user)
    documents = activate_subscription_product(subscription=subscription, product_code="documents")
    assignment = assign_subscription_product_to_business(subscription_product=documents, business=business)
    assignment.status = BillingBusinessAssignmentStatus.SCHEDULED_REMOVAL
    assignment.removal_effective_at = timezone.now() + timedelta(hours=1)
    assignment.save(update_fields=["status", "removal_effective_at", "updated_at"])

    assert assignment_entitlement_snapshot(user=user, business=business).authoritative is True
    assert assignment_entitlement_snapshot(user=user, business=business).has("documents") is True

    assignment.removal_effective_at = timezone.now() - timedelta(seconds=1)
    assignment.save(update_fields=["removal_effective_at", "updated_at"])
    assert assignment_entitlement_snapshot(user=user, business=business).has("documents") is False
