from __future__ import annotations

import hashlib
import hmac
import json
from datetime import timedelta

import pytest
from django.core.exceptions import ValidationError
from django.contrib.auth import get_user_model
from django.utils import timezone

from apps.billing.customer_changes import customer_add_product, customer_add_storage, customer_assign_business
from apps.billing.domain import ASSIGNMENT_ENTITLEMENT_AUTHORITY, activate_subscription_product, ensure_billing_account
from apps.billing.entitlements import assignment_product_access_snapshot
from apps.billing.models import (
    BillingAccountSubscription,
    BillingCheckoutStatus,
    BillingBusinessAssignmentStatus,
    BillingBusinessProductAssignment,
    BillingCustomerMutation,
    BillingOperatingPlan,
    BillingPayment,
    BillingPaymentCheckout,
    BillingPaymentMethodReference,
    BillingPaymentStatus,
    BillingProfile,
    BillingProviderWebhookEvent,
    BillingProviderWebhookStatus,
    BillingSubscriptionProduct,
    BillingSubscriptionState,
    BillingStorageAddon,
    BillingStorageAddonOffer,
)
from apps.billing.payment_provider import (
    accept_provider_webhook,
    advance_subscription_lifecycle,
    confirm_invoice_checkout_payment,
    prepare_paid_change_checkout,
    process_provider_event,
)

pytestmark = pytest.mark.django_db


def _configure_provider(settings):
    settings.BILLING_PROVIDER_DEFAULT = "gateway"
    settings.BILLING_PROVIDER_WEBHOOK_SECRETS = {"gateway": "test-webhook-secret"}
    settings.BILLING_PROVIDER_CHECKOUT_URLS = {"gateway": "https://payments.example.test/checkout"}
    settings.BILLING_PROVIDER_PAYMENT_METHOD_URLS = {"gateway": "https://payments.example.test/payment-method"}
    settings.BILLING_PROVIDER_WEBHOOK_TOLERANCE_SECONDS = 300
    settings.BILLING_PROVIDER_WEBHOOK_MAX_ATTEMPTS = 3
    settings.BILLING_PROVIDER_WEBHOOK_RETRY_BASE_SECONDS = 1


def _subscription(user):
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
    return account, subscription


def _signed_event(settings, payload: dict, *, timestamp=None):
    timestamp = int(timestamp or timezone.now().timestamp())
    raw = json.dumps(payload, separators=(",", ":"), sort_keys=True).encode("utf-8")
    digest = hmac.new(
        settings.BILLING_PROVIDER_WEBHOOK_SECRETS["gateway"].encode("utf-8"),
        str(timestamp).encode("ascii") + b"." + raw,
        hashlib.sha256,
    ).hexdigest()
    return raw, str(timestamp), f"sha256={digest}"


def _accept_and_process(settings, payload: dict):
    raw, timestamp, signature = _signed_event(settings, payload)
    event, duplicate = accept_provider_webhook(
        provider="gateway",
        raw_body=raw,
        timestamp_header=timestamp,
        signature_header=signature,
    )
    return process_provider_event(event.pk), duplicate


def test_webhook_signature_is_verified_and_duplicate_event_is_idempotent(settings):
    _configure_provider(settings)
    payload = {"id": "evt-ignore-1", "type": "provider.noop", "occurredAt": timezone.now().isoformat(), "data": {}}
    raw, timestamp, signature = _signed_event(settings, payload)

    event, duplicate = accept_provider_webhook(provider="gateway", raw_body=raw, timestamp_header=timestamp, signature_header=signature)
    assert duplicate is False
    processed = process_provider_event(event.pk)
    assert processed.status == BillingProviderWebhookStatus.IGNORED

    same, duplicate = accept_provider_webhook(provider="gateway", raw_body=raw, timestamp_header=timestamp, signature_header=signature)
    assert duplicate is True
    assert same.pk == event.pk

    with pytest.raises(ValidationError, match="signature verification failed"):
        accept_provider_webhook(provider="gateway", raw_body=raw, timestamp_header=timestamp, signature_header="sha256=" + "0" * 64)


def test_paid_product_checkout_applies_only_after_verified_provider_success(user, settings):
    _configure_provider(settings)
    account, subscription = _subscription(user)
    quoted = customer_add_product(
        user=user,
        product_code="zatca",
        expected_revision=subscription.revision,
        idempotency_key="checkout-zatca",
    )
    assert quoted["status"] == "payment_required"
    assert quoted["paymentInfrastructureReady"] is True
    checkout_payload = prepare_paid_change_checkout(user=user, mutation_id=quoted["mutationId"])
    assert checkout_payload["handoffReady"] is True
    assert "checkout_id=" in checkout_payload["checkoutUrl"]
    assert "handoff_expires=" in checkout_payload["checkoutUrl"]
    assert "handoff_signature=" in checkout_payload["checkoutUrl"]
    assert not BillingSubscriptionProduct.objects.filter(subscription=subscription, product__code="zatca").exists()

    event, _ = _accept_and_process(settings, {
        "id": "evt-checkout-success-1",
        "type": "checkout.succeeded",
        "occurredAt": timezone.now().isoformat(),
        "data": {
            "checkoutId": checkout_payload["id"],
            "providerCheckoutId": "co_001",
            "providerPaymentId": "pay_001",
            "paymentReference": "PAY-001",
            "amount": checkout_payload["total"],
            "currency": checkout_payload["currency"],
        },
    })
    assert event.status == BillingProviderWebhookStatus.PROCESSED
    checkout = BillingPaymentCheckout.objects.get(pk=checkout_payload["id"])
    assert checkout.status == BillingCheckoutStatus.APPLIED
    assert BillingSubscriptionProduct.objects.filter(subscription=subscription, product__code="zatca", status="active").exists()
    payment = BillingPayment.objects.get(provider="gateway", provider_payment_id="pay_001")
    assert payment.status == BillingPaymentStatus.SUCCEEDED
    receipt = BillingCustomerMutation.objects.get(pk=quoted["mutationId"])
    assert receipt.status == "applied"
    assert receipt.response["paymentConfirmed"] is True


def test_invoice_order_issues_invoice_and_activates_only_after_operator_payment_confirmation(user, settings):
    settings.BILLING_PROVIDER_DEFAULT = "invoice"
    settings.BILLING_INVOICE_PAYMENT_METHODS = ("bank-transfer", "paypal")
    settings.BILLING_BANK_TRANSFER_INSTRUCTIONS = "Transfer using the invoice number."
    settings.BILLING_PAYPAL_CLIENT_ID = "paypal-client"
    settings.BILLING_INVOICE_DUE_DAYS = 7
    account, subscription = _subscription(user)
    BillingProfile.objects.create(
        billing_account=account,
        legal_name="Example LLC",
        billing_email="billing@example.com",
        country="Saudi Arabia",
        address="Riyadh",
        city="Riyadh",
    )
    quoted = customer_add_product(
        user=user,
        product_code="zatca",
        expected_revision=subscription.revision,
        idempotency_key="invoice-checkout-zatca",
    )
    checkout_payload = prepare_paid_change_checkout(user=user, mutation_id=quoted["mutationId"])
    assert checkout_payload["provider"] == "invoice"
    assert checkout_payload["invoiceId"]
    assert checkout_payload["invoiceNumber"].startswith("BILL-")
    assert checkout_payload["handoffReady"] is False
    assert checkout_payload["paymentMethods"] == ["bank-transfer", "paypal"]
    assert not BillingSubscriptionProduct.objects.filter(subscription=subscription, product__code="zatca").exists()

    operator = get_user_model().objects.create_superuser(
        username="billing_operator",
        email="billing-operator@example.com",
        password="testpass123",
    )
    confirmed = confirm_invoice_checkout_payment(
        checkout_id=checkout_payload["id"],
        payment_method="bank-transfer",
        payment_reference="BANK-2026-001",
        actor=operator,
        reason="Matched settled bank transaction to invoice",
    )
    assert confirmed["applied"] is True
    assert BillingSubscriptionProduct.objects.filter(subscription=subscription, product__code="zatca", status="active").exists()
    payment = BillingPayment.objects.get(provider="invoice", provider_payment_id="bank-transfer:BANK-2026-001")
    assert str(payment.invoice_id) == confirmed["invoiceId"]
    assert payment.status == BillingPaymentStatus.SUCCEEDED



def test_paid_storage_checkout_grants_capacity_only_after_verified_provider_success(user, settings):
    _configure_provider(settings)
    _, subscription = _subscription(user)
    offer = BillingStorageAddonOffer.objects.create(
        code="extra-5gb",
        name="Extra 5 GB",
        capacity_bytes=5 * 1024 * 1024 * 1024,
        amount_ex_vat="20.00",
        vat_rate="0.150",
        currency="SAR",
    )
    quoted = customer_add_storage(
        user=user,
        offer_code=offer.code,
        expected_revision=subscription.revision,
        idempotency_key="checkout-storage-5gb",
    )
    assert quoted["status"] == "payment_required"
    assert quoted["capacityBytes"] == offer.capacity_bytes
    assert not BillingStorageAddon.objects.filter(subscription=subscription).exists()

    checkout_payload = prepare_paid_change_checkout(user=user, mutation_id=quoted["mutationId"])
    _accept_and_process(settings, {
        "id": "evt-storage-checkout-success",
        "type": "checkout.succeeded",
        "occurredAt": timezone.now().isoformat(),
        "data": {
            "checkoutId": checkout_payload["id"],
            "providerCheckoutId": "co_storage_001",
            "providerPaymentId": "pay_storage_001",
            "paymentReference": "PAY-STORAGE-001",
            "amount": checkout_payload["total"],
            "currency": checkout_payload["currency"],
        },
    })
    addon = BillingStorageAddon.objects.get(subscription=subscription)
    assert addon.offer_id == offer.pk
    assert addon.capacity_bytes == offer.capacity_bytes
    assert addon.status == "active"
    assert addon.activated_at is not None
    assert addon.provider_reference == "co_storage_001"

def test_paid_checkout_revision_conflict_keeps_payment_but_requires_review(user, settings):
    _configure_provider(settings)
    _, subscription = _subscription(user)
    quoted = customer_add_product(
        user=user,
        product_code="zatca",
        expected_revision=subscription.revision,
        idempotency_key="checkout-conflict",
    )
    checkout_payload = prepare_paid_change_checkout(user=user, mutation_id=quoted["mutationId"])
    subscription.revision += 1
    subscription.save(update_fields=["revision", "updated_at"])

    _accept_and_process(settings, {
        "id": "evt-checkout-conflict",
        "type": "checkout.succeeded",
        "occurredAt": timezone.now().isoformat(),
        "data": {
            "checkoutId": checkout_payload["id"],
            "providerCheckoutId": "co_conflict",
            "providerPaymentId": "pay_conflict",
            "amount": checkout_payload["total"],
            "currency": "SAR",
        },
    })
    checkout = BillingPaymentCheckout.objects.get(pk=checkout_payload["id"])
    assert checkout.status == BillingCheckoutStatus.REVIEW_REQUIRED
    assert checkout.failure_code == "subscription_revision_conflict"
    assert BillingPayment.objects.filter(provider_payment_id="pay_conflict", status=BillingPaymentStatus.SUCCEEDED).exists()
    assert not BillingSubscriptionProduct.objects.filter(subscription=subscription, product__code="zatca").exists()


def test_older_payment_failure_cannot_undo_newer_provider_recovery(user, settings):
    _configure_provider(settings)
    account, subscription = _subscription(user)
    newer = timezone.now()
    success = {
        "id": "evt-pay-success-new",
        "type": "payment.succeeded",
        "occurredAt": newer.isoformat(),
        "data": {"billingAccountId": str(account.pk), "subscriptionId": str(subscription.pk), "providerPaymentId": "renew_001", "paymentReference": "RENEW-001", "amount": "100.00", "currency": "SAR"},
    }
    _accept_and_process(settings, success)
    old_failure = {
        "id": "evt-pay-failed-old",
        "type": "payment.failed",
        "occurredAt": (newer - timedelta(minutes=5)).isoformat(),
        "data": {"billingAccountId": str(account.pk), "subscriptionId": str(subscription.pk), "providerPaymentId": "renew_001", "paymentReference": "RENEW-001", "amount": "100.00", "currency": "SAR", "failureCode": "declined"},
    }
    _accept_and_process(settings, old_failure)
    payment = BillingPayment.objects.get(provider_payment_id="renew_001")
    subscription.refresh_from_db()
    assert payment.status == BillingPaymentStatus.SUCCEEDED
    assert subscription.status == BillingSubscriptionState.ACTIVE


def test_payment_method_webhook_redacts_raw_card_payload_and_stores_reference_only(user, settings):
    _configure_provider(settings)
    account, _ = _subscription(user)
    event, _ = _accept_and_process(settings, {
        "id": "evt-method-1",
        "type": "payment_method.updated",
        "occurredAt": timezone.now().isoformat(),
        "data": {
            "billingAccountId": str(account.pk),
            "providerCustomerId": "cus_001",
            "providerMethodId": "pm_001",
            "methodType": "card",
            "brand": "Visa",
            "lastFour": "4242",
            "expiryMonth": 12,
            "expiryYear": 2030,
            "isDefault": True,
            "card_number": "4242424242424242",
        },
    })
    assert event.status == BillingProviderWebhookStatus.PROCESSED
    retained = BillingProviderWebhookEvent.objects.get(pk=event.pk)
    assert retained.payload["data"]["card_number"] == "[REDACTED]"
    method = BillingPaymentMethodReference.objects.get(provider_method_id="pm_001")
    assert method.last_four == "4242"
    assert "4242424242424242" not in json.dumps(method.metadata)


def test_invalid_provider_reference_is_retained_as_dead_letter(settings):
    _configure_provider(settings)
    event, _ = _accept_and_process(settings, {
        "id": "evt-dead-1",
        "type": "payment.failed",
        "occurredAt": timezone.now().isoformat(),
        "data": {"billingAccountId": "00000000-0000-0000-0000-000000000000", "providerPaymentId": "missing", "amount": "10.00", "currency": "SAR"},
    })
    assert event.status == BillingProviderWebhookStatus.DEAD_LETTER
    assert "unknown Billing account" in event.last_error


def test_lifecycle_maintenance_moves_overdue_subscription_through_restriction(user, settings):
    _configure_provider(settings)
    settings.BILLING_PAYMENT_PENDING_HOURS = 1
    settings.BILLING_PAYMENT_PAST_DUE_HOURS = 1
    settings.BILLING_PAYMENT_GRACE_DAYS = 1
    _, subscription = _subscription(user)
    period_end = timezone.now() - timedelta(hours=3)
    subscription.current_period_start = period_end - timedelta(days=30)
    subscription.current_period_end = period_end
    subscription.save(update_fields=["current_period_start", "current_period_end", "updated_at"])

    advance_subscription_lifecycle(subscription.pk, at=timezone.now())
    subscription.refresh_from_db()
    assert subscription.status == BillingSubscriptionState.PAST_DUE

    subscription.grace_until = timezone.now() - timedelta(minutes=1)
    subscription.metadata = {**subscription.metadata, "past_due_at": (timezone.now() - timedelta(hours=3)).isoformat()}
    subscription.save(update_fields=["grace_until", "metadata", "updated_at"])
    advance_subscription_lifecycle(subscription.pk, at=timezone.now())
    subscription.refresh_from_db()
    assert subscription.status == BillingSubscriptionState.RESTRICTED


def test_terminal_checkout_and_payment_success_cannot_regress_on_later_failure(user, settings):
    _configure_provider(settings)
    account, subscription = _subscription(user)
    quoted = customer_add_product(
        user=user,
        product_code="zatca",
        expected_revision=subscription.revision,
        idempotency_key="terminal-success",
    )
    checkout_payload = prepare_paid_change_checkout(user=user, mutation_id=quoted["mutationId"])
    occurred = timezone.now()
    _accept_and_process(settings, {
        "id": "evt-terminal-checkout-success",
        "type": "checkout.succeeded",
        "occurredAt": occurred.isoformat(),
        "data": {
            "checkoutId": checkout_payload["id"],
            "providerCheckoutId": "co_terminal",
            "providerPaymentId": "pay_terminal",
            "paymentReference": "PAY-TERMINAL",
            "amount": checkout_payload["total"],
            "currency": checkout_payload["currency"],
        },
    })
    later = occurred + timedelta(minutes=2)
    _accept_and_process(settings, {
        "id": "evt-terminal-checkout-failure",
        "type": "checkout.failed",
        "occurredAt": later.isoformat(),
        "data": {"checkoutId": checkout_payload["id"], "providerCheckoutId": "co_terminal", "failureCode": "late_failure"},
    })
    _accept_and_process(settings, {
        "id": "evt-terminal-payment-failure",
        "type": "payment.failed",
        "occurredAt": later.isoformat(),
        "data": {
            "billingAccountId": str(account.pk),
            "subscriptionId": str(subscription.pk),
            "providerPaymentId": "pay_terminal",
            "paymentReference": "PAY-TERMINAL",
            "amount": checkout_payload["total"],
            "currency": checkout_payload["currency"],
            "failureCode": "late_failure",
        },
    })
    checkout = BillingPaymentCheckout.objects.get(pk=checkout_payload["id"])
    payment = BillingPayment.objects.get(provider="gateway", provider_payment_id="pay_terminal")
    subscription.refresh_from_db()
    assert checkout.status == BillingCheckoutStatus.APPLIED
    assert payment.status == BillingPaymentStatus.SUCCEEDED
    assert subscription.status == BillingSubscriptionState.ACTIVE
    assert BillingSubscriptionProduct.objects.filter(subscription=subscription, product__code="zatca", status="active").exists()


def test_payment_pending_keeps_read_access_but_background_customer_changes_remain_blocked(user, business, settings):
    settings.BILLING_PAYMENT_PENDING_HOURS = 6
    _, subscription = _subscription(user)
    product = activate_subscription_product(subscription=subscription, product_code="documents")
    customer_assign_business(
        user=user,
        product_code="documents",
        business=business,
        expected_revision=product.revision,
        idempotency_key="pending-access-assignment",
    )
    subscription.status = BillingSubscriptionState.PAYMENT_PENDING
    subscription.current_period_end = timezone.now() - timedelta(minutes=5)
    subscription.grace_until = timezone.now() + timedelta(hours=5)
    subscription.save(update_fields=["status", "current_period_end", "grace_until", "updated_at"])

    access = assignment_product_access_snapshot(user=user, business=business, product_code="documents")
    assert access.commercially_active is True
    assert access.business_assigned is True
    with pytest.raises(ValidationError, match="not operational for customer changes"):
        customer_add_product(
            user=user,
            product_code="zatca",
            expected_revision=subscription.revision,
            idempotency_key="pending-change-blocked",
        )


def test_lifecycle_finalizes_due_business_assignment_removal(user, business):
    _, subscription = _subscription(user)
    product = activate_subscription_product(subscription=subscription, product_code="documents")
    customer_assign_business(
        user=user,
        product_code="documents",
        business=business,
        expected_revision=product.revision,
        idempotency_key="due-assignment",
    )
    assignment = BillingBusinessProductAssignment.objects.get(subscription_product=product, business=business)
    assignment.status = BillingBusinessAssignmentStatus.SCHEDULED_REMOVAL
    assignment.removal_effective_at = timezone.now() - timedelta(minutes=1)
    assignment.revision += 1
    assignment.save(update_fields=["status", "removal_effective_at", "revision", "updated_at"])

    advance_subscription_lifecycle(subscription.pk, at=timezone.now())
    assignment.refresh_from_db()
    assert assignment.status == BillingBusinessAssignmentStatus.INACTIVE
    assert assignment.removal_effective_at is None
