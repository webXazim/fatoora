from __future__ import annotations

from datetime import timedelta
import uuid

import pytest
from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.utils import timezone

from apps.billing.customer_changes import customer_schedule_product_removal
from apps.billing.domain import ASSIGNMENT_ENTITLEMENT_AUTHORITY, activate_subscription_product, ensure_billing_account
from apps.billing.models import (
    BillingAccountSubscription,
    BillingOperatingPlan,
    BillingStorageAddon,
    BillingStorageAddonStatus,
    BillingStorageAdjustment,
    BillingStorageEntitlement,
)
from apps.billing.storage_usage import refresh_storage_entitlement, usage_storage_snapshot
from apps.documents.models import DocumentAttachment


pytestmark = pytest.mark.django_db
GIB = 1024 * 1024 * 1024


def _subscription(*, user, product_codes=("documents", "zatca")) -> BillingAccountSubscription:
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
    for code in product_codes:
        activate_subscription_product(subscription=subscription, product_code=code)
    return subscription


def _attachment(*, document, user, size_bytes: int | None):
    return DocumentAttachment.objects.create(
        document=document,
        file=SimpleUploadedFile("evidence.pdf", b"x"),
        original_filename="evidence.pdf",
        mime_type="application/pdf",
        size_bytes=size_bytes,
        created_by=user,
    )


def test_shared_storage_entitlement_is_one_pool_contributed_by_active_products(user):
    subscription = _subscription(user=user)

    entitlement = refresh_storage_entitlement(subscription=subscription)

    assert entitlement.included_product_bytes == 10 * GIB
    assert entitlement.addon_bytes == 0
    assert entitlement.adjustment_bytes == 0
    assert entitlement.total_bytes == 10 * GIB
    assert BillingStorageEntitlement.objects.get(subscription=subscription).pk == entitlement.pk


def test_usage_snapshot_aggregates_authoritative_document_file_metadata(user, business, vat_definition, document_factory):
    subscription = _subscription(user=user)
    document = document_factory(business=business, created_by=user, definition=vat_definition)
    _attachment(document=document, user=user, size_bytes=6 * GIB)

    snapshot = usage_storage_snapshot(user=user, selected_business=business, refresh=True)

    assert snapshot["available"] is True
    assert snapshot["storage"]["usedBytes"] == 6 * GIB
    assert snapshot["storage"]["totalBytes"] == 10 * GIB
    assert snapshot["storage"]["remainingBytes"] == 4 * GIB
    assert snapshot["storage"]["measurementComplete"] is True
    documents = next(row for row in snapshot["products"] if row["code"] == "documents")
    zatca = next(row for row in snapshot["products"] if row["code"] == "zatca")
    assert documents["usedBytes"] == 6 * GIB
    assert documents["contributionBytes"] == 5 * GIB
    assert zatca["usedBytes"] == 0
    assert zatca["contributionBytes"] == 5 * GIB


def test_product_removal_is_blocked_when_retained_usage_exceeds_resulting_pool(user, business, vat_definition, document_factory):
    subscription = _subscription(user=user)
    document = document_factory(business=business, created_by=user, definition=vat_definition)
    _attachment(document=document, user=user, size_bytes=6 * GIB)
    zatca = subscription.subscription_products.get(product__code="zatca")

    result = customer_schedule_product_removal(
        user=user,
        product_code="zatca",
        expected_revision=zatca.revision,
        idempotency_key="remove-zatca-storage-overage",
    )

    assert result["status"] == "blocked"
    assert result["reasonCode"] == "storage_capacity_exceeded"
    assert result["usedBytes"] == 6 * GIB
    assert result["prospectiveEntitlementBytes"] == 5 * GIB
    zatca.refresh_from_db()
    assert zatca.status == "active"


def test_capacity_reduction_fails_closed_when_file_size_metadata_is_incomplete(user, business, vat_definition, document_factory):
    subscription = _subscription(user=user)
    document = document_factory(business=business, created_by=user, definition=vat_definition)
    _attachment(document=document, user=user, size_bytes=None)
    zatca = subscription.subscription_products.get(product__code="zatca")

    result = customer_schedule_product_removal(
        user=user,
        product_code="zatca",
        expected_revision=zatca.revision,
        idempotency_key="remove-zatca-incomplete-measurement",
    )

    assert result["status"] == "blocked"
    assert result["reasonCode"] == "storage_measurement_incomplete"
    zatca.refresh_from_db()
    assert zatca.status == "active"


def test_usage_storage_api_is_owner_scoped(auth_client_factory, user, business):
    _subscription(user=user, product_codes=("documents",))
    client = auth_client_factory(user=user, business=business)
    client.defaults["HTTP_X_BUSINESS_ID"] = str(uuid.uuid4())

    response = client.get("/api/v1/billing/usage-storage/")

    assert response.status_code == 200
    payload = response.json()
    assert payload["available"] is True
    assert payload["storageAddonPurchasesEnabled"] is False
    assert payload["storage"]["totalBytes"] == 5 * GIB


def test_storage_addon_does_not_contribute_before_activation_time(user):
    subscription = _subscription(user=user, product_codes=("documents",))
    BillingStorageAddon.objects.create(
        subscription=subscription,
        capacity_bytes=2 * GIB,
        status=BillingStorageAddonStatus.ACTIVE,
        activated_at=timezone.now() + timedelta(days=1),
    )

    entitlement = refresh_storage_entitlement(subscription=subscription)

    assert entitlement.included_product_bytes == 5 * GIB
    assert entitlement.addon_bytes == 0
    assert entitlement.total_bytes == 5 * GIB


def test_storage_adjustment_is_append_only_evidence(user):
    subscription = _subscription(user=user, product_codes=("documents",))
    adjustment = BillingStorageAdjustment.objects.create(
        billing_account=subscription.billing_account,
        bytes_delta=GIB,
        reason="Temporary support capacity",
        created_by=user,
    )

    adjustment.reason = "Rewrite history"
    with pytest.raises(ValidationError, match="immutable"):
        adjustment.save()
    with pytest.raises(ValidationError, match="cannot be deleted"):
        adjustment.delete()
