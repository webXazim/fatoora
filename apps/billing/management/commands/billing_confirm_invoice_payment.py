from __future__ import annotations

import json

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError

from apps.billing.payment_provider import confirm_invoice_checkout_payment


class Command(BaseCommand):
    help = "Confirm operator-verified bank/PayPal payment for an invoice checkout and activate the retained order."

    def add_arguments(self, parser):
        parser.add_argument("checkout_id")
        parser.add_argument("--method", choices=("bank-transfer", "paypal"), required=True)
        parser.add_argument("--reference", required=True)
        parser.add_argument("--reason", required=True)
        parser.add_argument("--actor-email", required=True)

    def handle(self, *args, **options):
        actor = get_user_model().objects.filter(email__iexact=options["actor_email"], is_active=True, is_superuser=True).first()
        if actor is None:
            raise CommandError("--actor-email must identify an active platform superuser.")
        try:
            payload = confirm_invoice_checkout_payment(
                checkout_id=options["checkout_id"],
                payment_method=options["method"],
                payment_reference=options["reference"],
                actor=actor,
                reason=options["reason"],
            )
        except Exception as exc:
            raise CommandError(str(exc)) from exc
        self.stdout.write(json.dumps(payload, sort_keys=True))
