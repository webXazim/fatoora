from __future__ import annotations

import csv
import io
from dataclasses import dataclass
from decimal import Decimal, ROUND_HALF_UP
from typing import Any

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.mail import EmailMessage
from django.db import transaction
from django.db.models import Q, Sum
from django.utils import timezone

from .admin_control import append_billing_audit_event
from .models import (
    BillingAccount,
    BillingAccountSubscription,
    BillingAuditSource,
    BillingCredit,
    BillingCreditStatus,
    BillingInvoice,
    BillingInvoiceLine,
    BillingInvoiceStatus,
    BillingPayment,
    BillingPaymentMethodReference,
    BillingPaymentStatus,
    BillingProfile,
    BillingRefund,
    BillingRefundStatus,
)

DEFAULT_VAT_RATE_PERCENT = Decimal(str(getattr(settings, "BILLING_VAT_RATE", "0.15"))) * Decimal("100")


def _money(value: Decimal) -> str:
    return str(Decimal(value).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


def _iso(value):
    return value.isoformat() if value else None


def _account_for_owner(user, *, lock=False) -> BillingAccount:
    qs = BillingAccount.objects.select_related("owner")
    if lock:
        qs = qs.select_for_update()
    account = qs.filter(owner=user).first()
    if account is None:
        raise ValidationError({"billing_account": "Generic Billing account is not backfilled yet."})
    return account


def _open_subscription(account: BillingAccount) -> BillingAccountSubscription | None:
    return (
        BillingAccountSubscription.objects.select_related("plan")
        .filter(billing_account=account, status__in=BillingAccountSubscription.OPEN_STATES)
        .order_by("-updated_at", "-created_at")
        .first()
    )


def _profile_snapshot(account: BillingAccount) -> dict[str, str]:
    profile = BillingProfile.objects.filter(billing_account=account).first()
    if profile is None:
        return {}
    return {
        "legalName": profile.legal_name,
        "vatNumber": profile.vat_number,
        "billingEmail": profile.billing_email,
        "country": profile.country,
        "address": profile.address,
        "city": profile.city,
        "postalCode": profile.postal_code,
    }


def _record_period(start, end, *, prefix="") -> str:
    if start and end:
        return f"{start.strftime('%d %b %Y')} – {end.strftime('%d %b %Y')}"
    return prefix or "Account adjustment"


def _invoice_status_label(status: str) -> str:
    return {
        BillingInvoiceStatus.PAID: "Paid",
        BillingInvoiceStatus.PENDING: "Pending",
        BillingInvoiceStatus.FAILED: "Failed",
    }.get(status, "Pending")


def _refund_status_label(status: str) -> str:
    if status == BillingRefundStatus.SUCCEEDED:
        return "Refunded"
    if status == BillingRefundStatus.FAILED:
        return "Failed"
    return "Pending"


def _latest_payment_reference(invoice: BillingInvoice) -> str | None:
    payment = invoice.payments.order_by("-created_at").first()
    return payment.reference if payment else None


def _invoice_row(invoice: BillingInvoice) -> dict[str, Any]:
    return {
        "id": str(invoice.pk),
        "recordKind": "invoice",
        "reference": invoice.invoice_number,
        "type": "Invoice",
        "date": _iso(invoice.issued_at),
        "period": _record_period(invoice.period_start, invoice.period_end),
        "plan": invoice.plan_name,
        "products": invoice.products_summary,
        "subtotal": _money(invoice.subtotal),
        "vat": _money(invoice.vat_amount),
        "total": _money(invoice.total),
        "currency": invoice.currency,
        "status": _invoice_status_label(invoice.status),
        "paymentReference": _latest_payment_reference(invoice),
        "evidenceAvailable": bool(invoice.evidence_file),
        "evidenceFileName": invoice.evidence_file.name.rsplit("/", 1)[-1] if invoice.evidence_file else None,
    }


def _credit_row(credit: BillingCredit) -> dict[str, Any]:
    invoice = credit.invoice
    return {
        "id": str(credit.pk),
        "recordKind": "credit",
        "reference": credit.reference,
        "type": "Credit note",
        "date": _iso(credit.issued_at),
        "period": f"Adjustment · {credit.issued_at.strftime('%b %Y')}",
        "plan": invoice.plan_name if invoice else "Account adjustment",
        "products": credit.reason,
        "subtotal": _money(-credit.subtotal),
        "vat": _money(-credit.vat_amount),
        "total": _money(-credit.total),
        "currency": credit.currency,
        "status": "Credited",
        "paymentReference": None,
        "evidenceAvailable": bool(credit.evidence_file),
        "evidenceFileName": credit.evidence_file.name.rsplit("/", 1)[-1] if credit.evidence_file else None,
    }


def _refund_row(refund: BillingRefund) -> dict[str, Any]:
    invoice = refund.invoice or refund.payment.invoice
    at = refund.refunded_at or refund.created_at
    return {
        "id": str(refund.pk),
        "recordKind": "refund",
        "reference": refund.reference,
        "type": "Refund",
        "date": _iso(at),
        "period": f"Refund · {at.strftime('%b %Y')}",
        "plan": invoice.plan_name if invoice else "Account refund",
        "products": refund.reason,
        "subtotal": _money(-refund.subtotal),
        "vat": _money(-refund.vat_amount),
        "total": _money(-refund.total),
        "currency": refund.currency,
        "status": _refund_status_label(refund.status),
        "paymentReference": refund.payment.reference,
        "evidenceAvailable": bool(refund.evidence_file),
        "evidenceFileName": refund.evidence_file.name.rsplit("/", 1)[-1] if refund.evidence_file else None,
    }


def _record_sort_key(row: dict[str, Any]):
    return row.get("date") or ""


def billing_history_snapshot(*, user, selected_business=None, query="", status_filter="", page=1, page_size=50) -> dict[str, Any]:
    account = _account_for_owner(user)
    page = max(int(page or 1), 1)
    page_size = min(max(int(page_size or 50), 1), 100)

    invoices = list(BillingInvoice.objects.filter(billing_account=account).prefetch_related("payments"))
    credits = list(BillingCredit.objects.filter(billing_account=account).select_related("invoice"))
    refunds = list(BillingRefund.objects.filter(billing_account=account).select_related("invoice", "payment", "payment__invoice"))
    rows = [_invoice_row(row) for row in invoices] + [_credit_row(row) for row in credits] + [_refund_row(row) for row in refunds]
    rows.sort(key=_record_sort_key, reverse=True)

    normalized_status = str(status_filter or "").strip().lower()
    if normalized_status and normalized_status != "all":
        rows = [row for row in rows if str(row["status"]).lower() == normalized_status]
    normalized_query = str(query or "").strip().lower()
    if normalized_query:
        searchable = ("reference", "type", "period", "plan", "products", "status", "paymentReference")
        rows = [row for row in rows if normalized_query in " ".join(str(row.get(key) or "") for key in searchable).lower()]

    total_count = len(rows)
    start = (page - 1) * page_size
    visible = rows[start:start + page_size]
    all_invoice_rows = [_invoice_row(row) for row in invoices]
    all_credit_rows = [_credit_row(row) for row in credits]
    all_refund_rows = [_refund_row(row) for row in refunds]
    paid_rows = [row for row in all_invoice_rows if row["status"] == "Paid"]
    paid_total = sum((Decimal(row["total"]) for row in paid_rows), Decimal("0"))
    credit_refund_total = sum((abs(Decimal(row["total"])) for row in all_credit_rows + all_refund_rows if row["status"] in {"Credited", "Refunded"}), Decimal("0"))

    subscription = _open_subscription(account)
    profile = BillingProfile.objects.filter(billing_account=account).first()
    paypal_enabled = "paypal" in set(getattr(settings, "BILLING_INVOICE_PAYMENT_METHODS", ())) and all(
        str(getattr(settings, key, "") or "").strip()
        for key in ("BILLING_PAYPAL_CLIENT_ID", "BILLING_PAYPAL_CLIENT_SECRET", "BILLING_PAYPAL_STATE_SECRET")
    )
    return {
        "records": visible,
        "summary": {
            "paidTotal": _money(paid_total),
            "paidCount": len(paid_rows),
            "creditsRefundsTotal": _money(credit_refund_total),
            "currency": account.default_currency,
            "nextRenewal": _iso(subscription.current_period_end) if subscription else None,
            "planName": subscription.plan.name if subscription else None,
            "billingInterval": subscription.billing_interval if subscription else None,
            "billingContact": profile.billing_email if profile else "",
        },
        "pagination": {
            "page": page,
            "pageSize": page_size,
            "total": total_count,
            "pageCount": max((total_count + page_size - 1) // page_size, 1),
        },
        "selectedBusinessId": str(getattr(selected_business, "pk", "")) or None,
        "emailCopyEnabled": bool(profile and profile.billing_email),
        "paypalCheckoutEnabled": paypal_enabled,
        "serverTime": timezone.now().isoformat(),
    }


def _record_for_account(*, account: BillingAccount, kind: str, record_id):
    kind = str(kind or "").strip().lower()
    if kind == "invoice":
        return BillingInvoice.objects.filter(billing_account=account, pk=record_id).first()
    if kind == "credit":
        return BillingCredit.objects.select_related("invoice").filter(billing_account=account, pk=record_id).first()
    if kind == "refund":
        return BillingRefund.objects.select_related("invoice", "payment", "payment__invoice").filter(billing_account=account, pk=record_id).first()
    return None


def record_payload(*, account: BillingAccount, kind: str, record_id) -> dict[str, Any]:
    row = _record_for_account(account=account, kind=kind, record_id=record_id)
    if row is None:
        raise ValidationError({"record": "Billing record was not found for this account."})
    if kind == "invoice":
        return _invoice_row(row)
    if kind == "credit":
        return _credit_row(row)
    return _refund_row(row)


def record_csv_bytes(payload: dict[str, Any]) -> bytes:
    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(["Billing record"])
    for label, key in (
        ("Reference", "reference"), ("Type", "type"), ("Date", "date"), ("Period", "period"),
        ("Plan", "plan"), ("Products", "products"), ("Subtotal", "subtotal"), ("VAT", "vat"),
        ("Total", "total"), ("Currency", "currency"), ("Status", "status"), ("Payment reference", "paymentReference"),
    ):
        writer.writerow([label, payload.get(key) or ""])
    return output.getvalue().encode("utf-8")


def history_csv_bytes(*, user, selected_business=None, query="", status_filter="") -> bytes:
    first = billing_history_snapshot(user=user, selected_business=selected_business, query=query, status_filter=status_filter, page=1, page_size=100)
    rows = list(first["records"])
    for page in range(2, int(first["pagination"]["pageCount"]) + 1):
        chunk = billing_history_snapshot(user=user, selected_business=selected_business, query=query, status_filter=status_filter, page=page, page_size=100)
        rows.extend(chunk["records"])
    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(["Reference", "Type", "Date", "Period", "Plan", "Products", "Subtotal", "VAT", "Total", "Currency", "Status", "Payment reference"])
    for row in rows:
        writer.writerow([row["reference"], row["type"], row["date"], row["period"], row["plan"], row["products"], row["subtotal"], row["vat"], row["total"], row["currency"], row["status"], row.get("paymentReference") or ""])
    return output.getvalue().encode("utf-8")


def record_download(*, user, kind: str, record_id):
    account = _account_for_owner(user)
    record = _record_for_account(account=account, kind=kind, record_id=record_id)
    if record is None:
        raise ValidationError({"record": "Billing record was not found for this account."})
    evidence = getattr(record, "evidence_file", None)
    if evidence:
        return evidence, evidence.name.rsplit("/", 1)[-1], None
    payload = record_payload(account=account, kind=kind, record_id=record_id)
    return None, f"{payload['reference']}.csv", record_csv_bytes(payload)


def email_record_copy(*, user, kind: str, record_id) -> dict[str, Any]:
    account = _account_for_owner(user)
    profile = BillingProfile.objects.filter(billing_account=account).first()
    if profile is None or not profile.billing_email:
        raise ValidationError({"billing_email": "Billing contact is not configured."})
    payload = record_payload(account=account, kind=kind, record_id=record_id)
    file_obj, filename, fallback = record_download(user=user, kind=kind, record_id=record_id)
    message = EmailMessage(
        subject=f"Billing record {payload['reference']}",
        body="Attached is the retained billing record copy requested from your account Billing history.",
        to=[profile.billing_email],
    )
    if file_obj:
        file_obj.open("rb")
        try:
            message.attach(filename, file_obj.read())
        finally:
            file_obj.close()
    else:
        message.attach(filename, fallback, "text/csv")
    message.send(fail_silently=False)
    return {"status": "sent", "reference": payload["reference"], "recipient": profile.billing_email}


@transaction.atomic
def issue_invoice(*, billing_account: BillingAccount, invoice_number: str, period_start, period_end, plan_name: str, products_summary: str, lines: list[dict[str, Any]], subscription=None, due_at=None, provider_reference="", evidence_file=None, evidence_sha256="", actor=None, source=BillingAuditSource.SYSTEM, reason="Invoice issued") -> BillingInvoice:
    account = BillingAccount.objects.select_for_update().get(pk=billing_account.pk)
    if subscription is not None and subscription.billing_account_id != account.pk:
        raise ValidationError({"subscription": "Invoice subscription must belong to the Billing account."})
    if BillingInvoice.objects.filter(invoice_number=invoice_number).exists():
        raise ValidationError({"invoice_number": "Invoice number already exists."})
    if not lines:
        raise ValidationError({"lines": "At least one invoice line is required."})
    subtotal = Decimal("0.00")
    vat_amount = Decimal("0.00")
    normalized = []
    for index, raw in enumerate(lines, start=1):
        quantity = Decimal(str(raw.get("quantity", "1")))
        unit = Decimal(str(raw.get("unit_amount_ex_vat", "0"))).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        rate = Decimal(str(raw.get("vat_rate", DEFAULT_VAT_RATE_PERCENT)))
        line_subtotal = (quantity * unit).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        line_vat = (line_subtotal * rate / Decimal("100")).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        line_total = line_subtotal + line_vat
        subtotal += line_subtotal
        vat_amount += line_vat
        normalized.append((index, raw, quantity, unit, rate, line_subtotal, line_vat, line_total))
    total = subtotal + vat_amount
    profile_snapshot = _profile_snapshot(account)
    if not profile_snapshot:
        raise ValidationError({"billing_profile": "Configure Billing identity before issuing an invoice."})
    invoice = BillingInvoice(
        billing_account=account,
        subscription=subscription,
        invoice_number=invoice_number,
        period_start=period_start,
        period_end=period_end,
        plan_name=plan_name,
        products_summary=products_summary,
        subtotal=subtotal,
        vat_rate=DEFAULT_VAT_RATE_PERCENT,
        vat_amount=vat_amount,
        total=total,
        currency=account.default_currency,
        due_at=due_at,
        provider_reference=provider_reference,
        billing_profile_snapshot=profile_snapshot,
        evidence_file=evidence_file or "",
        evidence_sha256=evidence_sha256,
    )
    invoice.save()
    for index, raw, quantity, unit, rate, line_subtotal, line_vat, line_total in normalized:
        BillingInvoiceLine(
            invoice=invoice,
            sequence=index,
            product=raw.get("product"),
            product_code=str(raw.get("product_code") or getattr(raw.get("product"), "code", "")),
            product_name=str(raw.get("product_name") or getattr(raw.get("product"), "name", "")),
            description=str(raw.get("description") or "Billing item"),
            quantity=quantity,
            unit_amount_ex_vat=unit,
            subtotal=line_subtotal,
            vat_rate=rate,
            vat_amount=line_vat,
            total=line_total,
        ).save()
    append_billing_audit_event(billing_account=account, actor=actor, action="invoice.issued", reason=reason, subscription=subscription, source=source, new_state={"invoice": invoice.invoice_number, "total": _money(invoice.total), "currency": invoice.currency})
    return invoice


@transaction.atomic
def record_payment(*, billing_account: BillingAccount, reference: str, amount: Decimal, currency: str, status: str, invoice=None, payment_method: BillingPaymentMethodReference | None = None, provider="", provider_payment_id="", paid_at=None, failed_at=None, failure_code="", failure_message="", actor=None, source=BillingAuditSource.SYSTEM, reason="Payment recorded") -> BillingPayment:
    account = BillingAccount.objects.select_for_update().get(pk=billing_account.pk)
    if invoice is not None and invoice.billing_account_id != account.pk:
        raise ValidationError({"invoice": "Payment invoice must belong to the Billing account."})
    if payment_method is not None and payment_method.provider_customer.billing_account_id != account.pk:
        raise ValidationError({"payment_method": "Payment method must belong to the Billing account."})
    if invoice is not None and Decimal(amount) > invoice.total:
        raise ValidationError({"amount": "Payment amount cannot exceed the invoice total."})
    if status in {BillingPaymentStatus.SUCCEEDED, BillingPaymentStatus.PARTIALLY_REFUNDED, BillingPaymentStatus.REFUNDED} and paid_at is None:
        paid_at = timezone.now()
    if status == BillingPaymentStatus.FAILED and failed_at is None:
        failed_at = timezone.now()
    row = BillingPayment(
        billing_account=account, invoice=invoice, payment_method=payment_method, reference=reference,
        provider=provider, provider_payment_id=provider_payment_id, amount=amount, currency=currency,
        status=status, paid_at=paid_at, failed_at=failed_at, failure_code=failure_code, failure_message=failure_message,
    )
    row.save()
    if invoice is not None and status == BillingPaymentStatus.SUCCEEDED:
        locked_invoice = BillingInvoice.objects.select_for_update().get(pk=invoice.pk)
        settled = BillingPayment.objects.filter(invoice=locked_invoice, status__in=[BillingPaymentStatus.SUCCEEDED, BillingPaymentStatus.PARTIALLY_REFUNDED, BillingPaymentStatus.REFUNDED]).aggregate(total=Sum("amount"))["total"] or Decimal("0.00")
        if settled >= locked_invoice.total:
            locked_invoice.status = BillingInvoiceStatus.PAID
            locked_invoice.paid_at = paid_at or timezone.now()
            locked_invoice.save(update_fields=["status", "paid_at", "updated_at"])
    elif invoice is not None and status == BillingPaymentStatus.FAILED and invoice.status != BillingInvoiceStatus.PAID:
        locked_invoice = BillingInvoice.objects.select_for_update().get(pk=invoice.pk)
        successful = BillingPayment.objects.filter(invoice=locked_invoice, status__in=[BillingPaymentStatus.SUCCEEDED, BillingPaymentStatus.PARTIALLY_REFUNDED, BillingPaymentStatus.REFUNDED]).aggregate(total=Sum("amount"))["total"] or Decimal("0.00")
        locked_invoice.status = BillingInvoiceStatus.PENDING if successful > 0 else BillingInvoiceStatus.FAILED
        locked_invoice.save(update_fields=["status", "updated_at"])
    append_billing_audit_event(billing_account=account, actor=actor, action=f"payment.{status}", reason=reason, subscription=invoice.subscription if invoice else None, source=source, new_state={"payment": row.reference, "amount": _money(row.amount), "currency": row.currency, "status": row.status})
    return row


@transaction.atomic
def issue_credit(*, billing_account: BillingAccount, reference: str, reason: str, subtotal: Decimal, vat_rate: Decimal, invoice=None, actor=None, source=BillingAuditSource.SYSTEM) -> BillingCredit:
    account = BillingAccount.objects.select_for_update().get(pk=billing_account.pk)
    if invoice is not None and invoice.billing_account_id != account.pk:
        raise ValidationError({"invoice": "Credit invoice must belong to the Billing account."})
    subtotal = Decimal(subtotal).quantize(Decimal("0.01"))
    rate = Decimal(vat_rate)
    vat = (subtotal * rate / Decimal("100")).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    total = subtotal + vat
    if invoice is not None:
        credited = BillingCredit.objects.filter(invoice=invoice).aggregate(total=Sum("total"))["total"] or Decimal("0.00")
        if credited + total > invoice.total:
            raise ValidationError({"total": "Credit total cannot exceed the remaining invoice amount."})
    row = BillingCredit(billing_account=account, invoice=invoice, reference=reference, reason=reason, subtotal=subtotal, vat_rate=rate, vat_amount=vat, total=total, currency=account.default_currency, status=BillingCreditStatus.ISSUED)
    row.save()
    append_billing_audit_event(billing_account=account, actor=actor, action="credit.issued", reason=reason, subscription=invoice.subscription if invoice else None, source=source, new_state={"credit": row.reference, "total": _money(row.total), "currency": row.currency})
    return row


@transaction.atomic
def record_refund(*, billing_account: BillingAccount, payment: BillingPayment, reference: str, reason: str, subtotal: Decimal, vat_rate: Decimal, status: str, provider="", provider_refund_id="", refunded_at=None, actor=None, source=BillingAuditSource.SYSTEM) -> BillingRefund:
    account = BillingAccount.objects.select_for_update().get(pk=billing_account.pk)
    locked_payment = BillingPayment.objects.select_for_update(of=("self",)).select_related("invoice").get(pk=payment.pk)
    if locked_payment.billing_account_id != account.pk:
        raise ValidationError({"payment": "Refund payment must belong to the Billing account."})
    if locked_payment.status not in {BillingPaymentStatus.SUCCEEDED, BillingPaymentStatus.PARTIALLY_REFUNDED, BillingPaymentStatus.REFUNDED}:
        raise ValidationError({"payment": "Only a successful payment can be refunded."})
    subtotal = Decimal(subtotal).quantize(Decimal("0.01"))
    rate = Decimal(vat_rate)
    vat = (subtotal * rate / Decimal("100")).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    total = subtotal + vat
    succeeded_refunds = BillingRefund.objects.filter(payment=locked_payment, status=BillingRefundStatus.SUCCEEDED).aggregate(total=Sum("total"))["total"] or Decimal("0.00")
    if status == BillingRefundStatus.SUCCEEDED and refunded_at is None:
        refunded_at = timezone.now()
    if status == BillingRefundStatus.SUCCEEDED and succeeded_refunds + total > locked_payment.amount:
        raise ValidationError({"total": "Refund total cannot exceed the remaining successful payment amount."})
    row = BillingRefund(billing_account=account, payment=locked_payment, invoice=locked_payment.invoice, reference=reference, provider=provider, provider_refund_id=provider_refund_id, reason=reason, subtotal=subtotal, vat_rate=rate, vat_amount=vat, total=total, currency=locked_payment.currency, status=status, refunded_at=refunded_at)
    row.save()
    if status == BillingRefundStatus.SUCCEEDED:
        refunded_total = succeeded_refunds + row.total
        locked_payment.status = BillingPaymentStatus.REFUNDED if refunded_total >= locked_payment.amount else BillingPaymentStatus.PARTIALLY_REFUNDED
        locked_payment.save(update_fields=["status", "updated_at"])
    append_billing_audit_event(billing_account=account, actor=actor, action=f"refund.{status}", reason=reason, subscription=locked_payment.invoice.subscription if locked_payment.invoice else None, source=source, new_state={"refund": row.reference, "total": _money(row.total), "currency": row.currency, "status": row.status})
    return row
