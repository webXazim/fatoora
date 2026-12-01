from __future__ import annotations

import json
from decimal import Decimal

from django.core.management.base import BaseCommand, CommandError

from apps.billing.models import BillingPayment
from apps.billing.moyasar import request_refund


class Command(BaseCommand):
    help = "Issue a controlled Moyasar refund for a retained Billing payment; reconciliation remains provider-authoritative."

    def add_arguments(self, parser):
        parser.add_argument("payment_id")
        parser.add_argument("--amount", default="")
        parser.add_argument("--reason", required=True)
        parser.add_argument("--request-id", required=True)

    def handle(self, *args, **options):
        payment = BillingPayment.objects.filter(pk=options["payment_id"]).first()
        if payment is None:
            raise CommandError("Billing payment was not found.")
        amount = Decimal(options["amount"]) if str(options["amount"] or "").strip() else None
        try:
            row = request_refund(
                payment=payment,
                amount=amount,
                reason=options["reason"],
                request_id=str(options["request_id"]),
            )
        except Exception as exc:
            raise CommandError(str(exc)) from exc
        self.stdout.write(json.dumps({
            "refundId": str(row.pk),
            "reference": row.reference,
            "status": row.status,
            "providerRefundId": row.provider_refund_id,
            "reconciliationRequired": True,
        }, sort_keys=True))
