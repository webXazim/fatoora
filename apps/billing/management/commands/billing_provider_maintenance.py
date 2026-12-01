from __future__ import annotations

import json

from django.core.management.base import BaseCommand

from apps.billing.payment_provider import advance_all_subscription_lifecycles, process_due_provider_events
from apps.billing.moyasar import charge_due_renewals, reconcile_pending_refunds


class Command(BaseCommand):
    help = "Retry due Billing provider webhook events and advance effective-date subscription/payment lifecycle state."

    def add_arguments(self, parser):
        parser.add_argument("--webhook-limit", type=int, default=100)
        parser.add_argument("--subscription-limit", type=int, default=500)
        parser.add_argument("--renewal-limit", type=int, default=100)
        parser.add_argument("--refund-limit", type=int, default=100)

    def handle(self, *args, **options):
        renewals = charge_due_renewals(limit=options["renewal_limit"])
        refunds = reconcile_pending_refunds(limit=options["refund_limit"])
        webhook = process_due_provider_events(limit=options["webhook_limit"])
        lifecycle = advance_all_subscription_lifecycles(limit=options["subscription_limit"])
        payload = {"renewals": renewals, "refunds": refunds, "webhooks": webhook, "lifecycle": lifecycle}
        self.stdout.write(json.dumps(payload, sort_keys=True))
