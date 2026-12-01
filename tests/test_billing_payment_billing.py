from __future__ import annotations

from datetime import timedelta
import uuid

import pytest
from django.core.exceptions import ValidationError
from django.utils import timezone

from apps.billing.customer_changes import customer_cancel_product_removal, customer_change_plan, customer_schedule_product_removal
from apps.billing.domain import ASSIGNMENT_ENTITLEMENT_AUTHORITY, activate_subscription_product, ensure_billing_account
from apps.billing.models import (
    BillingAccountSubscription,
    BillingAuditEvent,
    BillingCustomerMutation,
    BillingOperatingPlan,
    BillingPaymentMethodReference,
    BillingPaymentMethodStatus,
    BillingProfile,
    BillingProviderCustomer,
)
from apps.billing.payment_billing import payment_billing_snapshot, update_billing_profile_api


pytestmark = pytest.mark.django_db


def _subscription(*, user):
    account = ensure_billing_account(owner=user)
    account.metadata = {**(account.metadata or {}), "entitlement_authority": ASSIGNMENT_ENTITLEMENT_AUTHORITY}
    account.save(update_fields=["metadata", "updated_at"])
    now = timezone.now()
    subscription = BillingAccountSubscription.objects.create(
        billing_account=account,
        plan=BillingOperatingPlan.objects.get(code="business"),
        billing_interval="monthly",
        current_period_start=now,
        current_period_end=now + timedelta(days=30),
    )
    activate_subscription_product(subscription=subscription, product_code="documents")
    activate_subscription_product(subscription=subscription, product_code="zatca")
    return subscription


def test_payment_snapshot_has_no_fake_payment_method_and_server_renewal_quote(user, business):
    subscription = _subscription(user=user)

    snapshot = payment_billing_snapshot(user=user, selected_business=business)

    assert snapshot["profile"]["configured"] is False
    assert snapshot["paymentMethod"] is None
    assert snapshot["paymentMethodUpdatesEnabled"] is False
    assert snapshot["paymentMethodUpdateBlockReason"] == "payment_provider_handoff_not_cut_over"
    assert snapshot["subscription"]["id"] == str(subscription.pk)
    assert snapshot["renewalEstimateAvailable"] is True
    assert snapshot["renewalEstimate"]["currency"] == "SAR"
    assert snapshot["renewalEstimate"]["amountExVat"] == "228.00"
    assert snapshot["renewalEstimate"]["vatAmount"] == "34.20"
    assert snapshot["renewalEstimate"]["amountInclVat"] == "262.20"


def test_billing_profile_update_is_revisioned_idempotent_and_audited(user):
    subscription = _subscription(user=user)
    account = subscription.billing_account
    data = {
        "legalName": "A2TDEV LLC",
        "vatNumber": "310123456700003",
        "billingEmail": "billing@example.com",
        "country": "Saudi Arabia",
        "address": "Riyadh business address",
        "city": "Riyadh",
        "postalCode": "12345",
    }

    first = update_billing_profile_api(
        user=user,
        data=data,
        expected_revision=0,
        idempotency_key="profile-1",
        request_id="req-profile-1",
    )
    replay = update_billing_profile_api(
        user=user,
        data=data,
        expected_revision=0,
        idempotency_key="profile-1",
        request_id="req-profile-1",
    )

    profile = BillingProfile.objects.get(billing_account=account)
    assert first["status"] == "applied"
    assert first["profileRevision"] == 1
    assert replay["idempotentReplay"] is True
    assert profile.legal_name == "A2TDEV LLC"
    assert profile.billing_email == "billing@example.com"
    assert BillingCustomerMutation.objects.filter(billing_account=account, operation="update_billing_profile").count() == 1
    event = BillingAuditEvent.objects.get(action="billing_profile.created")
    assert event.actor_id == user.id
    assert event.request_id == "req-profile-1"

    changed = update_billing_profile_api(
        user=user,
        data={**data, "city": "Jeddah"},
        expected_revision=profile.revision,
        idempotency_key="profile-2",
    )
    profile.refresh_from_db()
    assert changed["profileRevision"] == 2
    assert profile.city == "Jeddah"

    with pytest.raises(ValidationError, match="Expected revision 2"):
        update_billing_profile_api(
            user=user,
            data={**data, "city": "Dammam"},
            expected_revision=1,
            idempotency_key="profile-stale",
        )



def test_renewal_estimate_uses_period_end_product_and_plan_state(user, business):
    subscription = _subscription(user=user)
    zatca = subscription.subscription_products.get(product__code="zatca")
    customer_schedule_product_removal(
        user=user,
        product_code="zatca",
        expected_revision=zatca.revision,
        idempotency_key="payment-estimate-remove-zatca",
    )

    snapshot = payment_billing_snapshot(user=user, selected_business=business)
    assert snapshot["renewalEstimate"]["planCode"] == "business"
    assert snapshot["renewalEstimate"]["productCount"] == 1
    assert snapshot["renewalEstimate"]["amountExVat"] == "69.00"
    assert snapshot["renewalEstimate"]["amountInclVat"] == "79.35"

    zatca.refresh_from_db()
    customer_cancel_product_removal(
        user=user,
        product_code="zatca",
        expected_revision=zatca.revision,
        idempotency_key="payment-estimate-keep-zatca",
    )
    subscription.refresh_from_db()
    customer_change_plan(
        user=user,
        target_plan_code="essentials",
        expected_revision=subscription.revision,
        idempotency_key="payment-estimate-plan-essentials",
    )
    snapshot = payment_billing_snapshot(user=user, selected_business=business)
    assert snapshot["renewalEstimate"]["planCode"] == "essentials"
    assert snapshot["renewalEstimate"]["productCount"] == 2
    assert snapshot["renewalEstimate"]["amountExVat"] == "128.00"
    assert snapshot["renewalEstimate"]["amountInclVat"] == "147.20"


def test_payment_method_reference_rejects_raw_payment_credentials_in_metadata(user):
    subscription = _subscription(user=user)
    customer = BillingProviderCustomer(
        billing_account=subscription.billing_account,
        provider="example-pay",
        provider_customer_id="cus_123",
        metadata={"safe_reference": "external"},
    )
    customer.full_clean()
    customer.save()

    method = BillingPaymentMethodReference(
        provider_customer=customer,
        provider_method_id="pm_123",
        method_type="card",
        status=BillingPaymentMethodStatus.ACTIVE,
        brand="Visa",
        last_four="4821",
        expiry_month=8,
        expiry_year=2029,
        is_default=True,
        metadata={"card_number": "4111111111111111"},
    )
    with pytest.raises(ValidationError, match="Raw payment credential"):
        method.full_clean()


def test_payment_billing_api_is_owner_scoped_and_profile_write_uses_idempotency(auth_client_factory, user, business):
    _subscription(user=user)
    client = auth_client_factory(user=user, business=business)
    client.defaults["HTTP_X_BUSINESS_ID"] = str(uuid.uuid4())

    response = client.get("/api/v1/billing/payment-billing/")
    assert response.status_code == 200
    assert response.json()["paymentMethod"] is None

    payload = {
        "revision": 0,
        "legalName": "A2TDEV LLC",
        "vatNumber": "310123456700003",
        "billingEmail": "billing@example.com",
        "country": "Saudi Arabia",
        "address": "Riyadh business address",
        "city": "Riyadh",
        "postalCode": "12345",
    }
    missing = client.post("/api/v1/billing/payment-billing/profile/", payload, format="json")
    assert missing.status_code == 400

    saved = client.post(
        "/api/v1/billing/payment-billing/profile/",
        payload,
        format="json",
        HTTP_IDEMPOTENCY_KEY="profile-api-1",
    )
    assert saved.status_code == 200
    assert saved.json()["profile"]["billingEmail"] == "billing@example.com"
