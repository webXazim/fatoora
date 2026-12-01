from __future__ import annotations

from django.core.management.base import BaseCommand, CommandError

from apps.billing.domain import (
    assignment_entitlement_parity,
    promote_assignment_entitlement_authority,
)
from apps.billing.models import BillingAccount


class Command(BaseCommand):
    help = "Verify and explicitly promote one billing account to subscription-assignment entitlement authority."

    def add_arguments(self, parser):
        parser.add_argument("--owner-id", required=True, type=int, help="Owning Django user id.")
        parser.add_argument(
            "--apply",
            action="store_true",
            help="Persist the promotion after parity passes. Without this flag the command is read-only.",
        )

    def handle(self, *args, **options):
        owner_id = options["owner_id"]
        account = BillingAccount.objects.select_related("owner").filter(owner_id=owner_id).first()
        if account is None:
            raise CommandError(f"No billing account exists for owner id {owner_id}.")

        report = assignment_entitlement_parity(billing_account=account)
        self.stdout.write(f"Checked {report.checked_businesses} active business(es) for owner {owner_id}.")
        if report.mismatches:
            for mismatch in report.mismatches:
                self.stdout.write(
                    self.style.ERROR(
                        f"MISMATCH {mismatch.business_id} {mismatch.business_name}: "
                        f"legacy={sorted(mismatch.legacy_product_codes)} "
                        f"assignments={sorted(mismatch.assignment_product_codes)}"
                    )
                )
            raise CommandError("Entitlement parity failed; account was not promoted.")

        self.stdout.write(self.style.SUCCESS("Legacy and subscription-assignment entitlement are in parity."))
        if not options["apply"]:
            self.stdout.write("Dry run only. Re-run with --apply to promote this account.")
            return

        promoted = promote_assignment_entitlement_authority(billing_account=account)
        self.stdout.write(
            self.style.SUCCESS(
                f"Billing account {promoted.pk} now uses subscription-assignment entitlement authority."
            )
        )
