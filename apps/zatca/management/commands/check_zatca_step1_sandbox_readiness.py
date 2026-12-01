from __future__ import annotations

import json

from django.core.management.base import BaseCommand, CommandError

from apps.documents.models import BusinessAccount, Document
from apps.zatca.models import ZatcaIntegrationProfile
from apps.zatca.services.phase2.step1_sandbox_readiness import build_step1_sandbox_readiness
from apps.zatca.services.shared.helpers import serialize_json_safe


class Command(BaseCommand):
    help = "Check readiness for Step 1 ZATCA Developer Portal sandbox testing."

    def add_arguments(self, parser):
        parser.add_argument("--business-id", required=True, help="BusinessAccount UUID.")
        parser.add_argument("--profile-id", default="", help="Sandbox/simulation ZATCA integration profile UUID.")
        parser.add_argument("--document-id", default="", help="Optional Phase 2 sandbox document UUID.")
        parser.add_argument("--json", action="store_true", help="Print the full JSON report.")
        parser.add_argument("--commands-only", action="store_true", help="Print only the recommended commands.")
        parser.add_argument("--fail-on-blocked", action="store_true", help="Exit non-zero when Step 1 is blocked.")

    def handle(self, *args, **options):
        try:
            business = BusinessAccount.objects.get(pk=options["business_id"])
        except BusinessAccount.DoesNotExist as exc:
            raise CommandError("Business was not found.") from exc

        profile = None
        profile_id = str(options.get("profile_id") or "").strip()
        if profile_id:
            try:
                profile = ZatcaIntegrationProfile.objects.get(pk=profile_id, business=business)
            except ZatcaIntegrationProfile.DoesNotExist as exc:
                raise CommandError("ZATCA profile was not found for this business.") from exc

        document = None
        document_id = str(options.get("document_id") or "").strip()
        if document_id:
            try:
                document = Document.objects.get(pk=document_id, business=business)
            except Document.DoesNotExist as exc:
                raise CommandError("Document was not found for this business.") from exc

        report = build_step1_sandbox_readiness(business=business, profile=profile, document=document)

        if options.get("json"):
            self.stdout.write(json.dumps(serialize_json_safe(report), indent=2, ensure_ascii=False))
        elif options.get("commands_only"):
            for command in report.get("commands", []):
                self.stdout.write(command)
        else:
            style = self.style.SUCCESS if report.get("ready") else self.style.ERROR
            self.stdout.write(style(f"Status: {report.get('status')}"))
            self.stdout.write(report.get("summary") or "")
            self.stdout.write("")
            self.stdout.write("Step 1 checks:")
            for check in report.get("checks", []):
                check_style = self.style.SUCCESS if check.get("status") in {"ready", "passed", "covered"} else self.style.WARNING
                if check.get("blocking") and check.get("status") == "blocked":
                    check_style = self.style.ERROR
                self.stdout.write(check_style(f"- {check.get('label')}: {check.get('status')} - {check.get('message')}"))
            self.stdout.write("")
            self.stdout.write("Recommended commands:")
            for command in report.get("commands", []):
                self.stdout.write(command)

        if options.get("fail_on_blocked") and not report.get("ready"):
            raise CommandError("Step 1 sandbox readiness is blocked.")
