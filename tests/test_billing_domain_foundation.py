from __future__ import annotations

from django.db import IntegrityError, transaction
import pytest

from apps.billing.domain import ensure_billing_account, legacy_commercial_snapshot
from apps.billing.models import (
    BillingAccountSubscription,
    BillingInterval,
    BillingOperatingPlan,
    BillingPlan,
    BillingPlanFamily,
    BillingPlanProduct,
    BillingProduct,
    BillingProductPrice,
    BillingSubscription,
)


pytestmark = pytest.mark.django_db


def test_generic_catalog_seed_matches_frozen_billing_contract():
    assert set(BillingProduct.objects.values_list("code", flat=True)) >= {
        "documents",
        "zatca",
    }
    assert set(BillingOperatingPlan.objects.values_list("code", flat=True)) >= {
        "essentials",
        "business",
        "scale",
    }

    business_plan = BillingOperatingPlan.objects.get(code="business")
    assert business_plan.business_limit == 5
    assert business_plan.business_limit_label == "5"
    assert business_plan.storage_contribution_bytes == 5 * 1024 * 1024 * 1024
    assert business_plan.unlimited_internal_users is True

    zatca = BillingProduct.objects.get(code="zatca")
    option = BillingPlanProduct.objects.get(plan=business_plan, product=zatca)
    monthly = BillingProductPrice.objects.get(
        plan_product=option,
        interval=BillingInterval.MONTHLY,
        currency="SAR",
        effective_until__isnull=True,
    )
    yearly = BillingProductPrice.objects.get(
        plan_product=option,
        interval=BillingInterval.YEARLY,
        currency="SAR",
        effective_until__isnull=True,
    )
    assert monthly.amount_ex_vat == 159
    assert yearly.amount_ex_vat == monthly.amount_ex_vat * 10


def test_billing_account_is_one_per_owner(user):
    first = ensure_billing_account(owner=user)
    second = ensure_billing_account(owner=user)
    assert first.pk == second.pk
    assert first.default_currency == "SAR"
    assert first.timezone == "Asia/Riyadh"


def test_only_one_open_account_subscription_per_billing_account(user):
    account = ensure_billing_account(owner=user)
    essentials = BillingOperatingPlan.objects.get(code="essentials")
    business = BillingOperatingPlan.objects.get(code="business")
    BillingAccountSubscription.objects.create(billing_account=account, plan=essentials)

    with pytest.raises(IntegrityError):
        with transaction.atomic():
            BillingAccountSubscription.objects.create(billing_account=account, plan=business)


def test_new_domain_does_not_replace_legacy_entitlement_authority(user, business):
    account = ensure_billing_account(owner=user)
    BillingAccountSubscription.objects.create(
        billing_account=account,
        plan=BillingOperatingPlan.objects.get(code="business"),
    )

    snapshot = legacy_commercial_snapshot(user=user, business=business)
    assert snapshot.product_codes == frozenset()

    general = BillingPlan.objects.create(
        slug="legacy-general-foundation-test",
        family=BillingPlanFamily.GENERAL,
        name="Legacy General Foundation Test",
    )
    zatca = BillingPlan.objects.create(
        slug="legacy-zatca-foundation-test",
        family=BillingPlanFamily.ZATCA,
        name="Legacy ZATCA Foundation Test",
    )
    BillingSubscription.objects.create(
        user=user,
        business=business,
        general_plan=general,
        zatca_plan=zatca,
        selected_by=user,
    )

    snapshot = legacy_commercial_snapshot(user=user, business=business)
    assert snapshot.product_codes == frozenset({"documents", "zatca"})
