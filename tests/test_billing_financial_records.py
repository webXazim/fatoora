from __future__ import annotations

from datetime import timedelta
from decimal import Decimal
import uuid

import pytest
from django.core import mail
from django.core.exceptions import ValidationError
from django.utils import timezone

from apps.billing.billing_records import (
    billing_history_snapshot,
    email_record_copy,
    issue_credit,
    issue_invoice,
    record_payment,
    record_refund,
)
from apps.billing.domain import ensure_billing_account
from apps.billing.models import (
    BillingAccountSubscription,
    BillingCredit,
    BillingInvoice,
    BillingInvoiceStatus,
    BillingOperatingPlan,
    BillingPaymentStatus,
    BillingProfile,
    BillingRefundStatus,
)

pytestmark = pytest.mark.django_db


def _subscription(user):
    account = ensure_billing_account(owner=user)
    now = timezone.now()
    subscription = BillingAccountSubscription.objects.create(
        billing_account=account,
        plan=BillingOperatingPlan.objects.get(code="business"),
        billing_interval="monthly",
        current_period_start=now,
        current_period_end=now + timedelta(days=30),
    )
    return account, subscription


def _invoice(account, subscription):
    BillingProfile.objects.get_or_create(
        billing_account=account,
        defaults={
            "legal_name": "Example LLC",
            "billing_email": "billing@example.com",
            "country": "Saudi Arabia",
            "address": "Riyadh",
            "city": "Riyadh",
        },
    )
    return issue_invoice(
        billing_account=account,
        subscription=subscription,
        invoice_number="BILL-TEST-001",
        period_start=subscription.current_period_start,
        period_end=subscription.current_period_end,
        plan_name="Business",
        products_summary="Documents + ZATCA Phase 2",
        lines=[
            {"product_code": "documents", "product_name": "Documents", "description": "Documents monthly", "unit_amount_ex_vat": "69.00", "vat_rate": "15"},
            {"product_code": "zatca", "product_name": "ZATCA Phase 2", "description": "ZATCA Phase 2 monthly", "unit_amount_ex_vat": "159.00", "vat_rate": "15"},
        ],
    )


def test_invoice_amounts_and_lines_are_immutable(user):
    account, subscription = _subscription(user)
    invoice = _invoice(account, subscription)

    assert invoice.subtotal == Decimal("228.00")
    assert invoice.vat_amount == Decimal("34.20")
    assert invoice.total == Decimal("262.20")
    assert invoice.lines.count() == 2

    invoice.total = Decimal("1.00")
    with pytest.raises(ValidationError, match="immutable"):
        invoice.save()
    with pytest.raises(ValidationError, match="cannot be deleted"):
        invoice.delete()


def test_payment_credit_refund_history_are_separate_retained_records(user, business):
    account, subscription = _subscription(user)
    invoice = _invoice(account, subscription)
    payment = record_payment(
        billing_account=account,
        invoice=invoice,
        reference="PAY-TEST-001",
        amount=invoice.total,
        currency="SAR",
        status=BillingPaymentStatus.SUCCEEDED,
        paid_at=timezone.now(),
    )
    credit = issue_credit(
        billing_account=account,
        invoice=invoice,
        reference="CR-TEST-001",
        reason="Storage adjustment",
        subtotal=Decimal("10.00"),
        vat_rate=Decimal("15"),
    )
    refund = record_refund(
        billing_account=account,
        payment=payment,
        reference="RF-TEST-001",
        reason="Product change",
        subtotal=Decimal("20.00"),
        vat_rate=Decimal("15"),
        status=BillingRefundStatus.SUCCEEDED,
        refunded_at=timezone.now(),
    )

    invoice.refresh_from_db()
    assert invoice.status == BillingInvoiceStatus.PAID
    snapshot = billing_history_snapshot(user=user, selected_business=business)
    rows = {row["reference"]: row for row in snapshot["records"]}
    assert rows[invoice.invoice_number]["status"] == "Paid"
    assert rows[invoice.invoice_number]["paymentReference"] == payment.reference
    assert rows[credit.reference]["status"] == "Credited"
    assert rows[credit.reference]["total"] == "-11.50"
    assert rows[refund.reference]["status"] == "Refunded"
    assert rows[refund.reference]["total"] == "-23.00"
    assert snapshot["summary"]["paidTotal"] == "262.20"
    assert snapshot["summary"]["creditsRefundsTotal"] == "34.50"

    credit.reason = "Rewrite history"
    with pytest.raises(ValidationError, match="immutable"):
        credit.save()


def test_history_api_is_owner_scoped_and_exports_server_records(auth_client_factory, user, business):
    account, subscription = _subscription(user)
    _invoice(account, subscription)
    client = auth_client_factory(user=user, business=business)
    client.defaults["HTTP_X_BUSINESS_ID"] = str(uuid.uuid4())

    history = client.get("/api/v1/billing/history/")
    assert history.status_code == 200
    assert history.json()["records"][0]["reference"] == "BILL-TEST-001"

    exported = client.get("/api/v1/billing/history/export/")
    assert exported.status_code == 200
    assert b"BILL-TEST-001" in exported.content


def test_email_copy_uses_configured_billing_contact(user, business, settings):
    settings.EMAIL_BACKEND = "django.core.mail.backends.locmem.EmailBackend"
    account, subscription = _subscription(user)
    invoice = _invoice(account, subscription)
    profile = BillingProfile.objects.get(billing_account=account)
    profile.billing_email = "billing@example.com"
    profile.save(update_fields=["billing_email", "updated_at"])

    result = email_record_copy(user=user, kind="invoice", record_id=invoice.pk)
    assert result["recipient"] == "billing@example.com"
    assert len(mail.outbox) == 1
    assert mail.outbox[0].to == ["billing@example.com"]
    assert mail.outbox[0].attachments
