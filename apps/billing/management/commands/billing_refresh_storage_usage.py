from __future__ import annotations

from django.core.management.base import BaseCommand, CommandError

from apps.billing.models import BillingAccount, BillingAccountSubscription
from apps.billing.storage_usage import refresh_account_storage_usage, refresh_storage_entitlement


class Command(BaseCommand):
    help = "Refresh authoritative shared-storage entitlement and usage snapshots for Billing accounts."

    def add_arguments(self, parser):
        parser.add_argument("--owner-id", dest="owner_id", help="Refresh one Billing account by owner user id.")
        parser.add_argument("--account-id", dest="account_id", help="Refresh one Billing account by BillingAccount id.")

    def handle(self, *args, **options):
        accounts = BillingAccount.objects.select_related("owner").order_by("created_at", "id")
        if options.get("owner_id"):
            accounts = accounts.filter(owner_id=options["owner_id"])
        if options.get("account_id"):
            accounts = accounts.filter(pk=options["account_id"])
        if not accounts.exists():
            raise CommandError("No matching Billing account was found.")

        refreshed = 0
        for account in accounts:
            subscription = (
                BillingAccountSubscription.objects.select_related("plan", "billing_account")
                .filter(billing_account=account, status__in=BillingAccountSubscription.OPEN_STATES)
                .order_by("-updated_at", "-created_at")
                .first()
            )
            if subscription is not None:
                entitlement = refresh_storage_entitlement(subscription=subscription)
                self.stdout.write(
                    f"{account.pk}: entitlement={entitlement.total_bytes} bytes revision={entitlement.revision}"
                )
            rows = refresh_account_storage_usage(billing_account=account)
            used = sum(int(row.used_bytes) for row in rows)
            complete = all(row.is_complete for row in rows)
            self.stdout.write(f"{account.pk}: usage={used} bytes scopes={len(rows)} complete={complete}")
            refreshed += 1

        self.stdout.write(self.style.SUCCESS(f"Refreshed shared storage for {refreshed} Billing account(s)."))
