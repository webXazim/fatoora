from __future__ import annotations

import json

from django.core.management.base import BaseCommand, CommandError

from apps.zatca.services.phase2.lane_setup import build_phase2_lane_setup_report


class Command(BaseCommand):
    help = "Check local B2B/B2C Phase 2 lane setup and required tax document definitions."

    def add_arguments(self, parser):
        parser.add_argument("--json", action="store_true", dest="as_json")
        parser.add_argument("--fail-on-error", action="store_true")

    def handle(self, *args, **options):
        report = build_phase2_lane_setup_report()

        if options.get("as_json"):
            self.stdout.write(json.dumps(report, indent=2, default=str))
        else:
            ready = report.get("ready")
            self.stdout.write(self.style.SUCCESS("Phase 2 lane setup ready") if ready else self.style.ERROR("Phase 2 lane setup blocked"))
            for check in report.get("checks", []):
                status = check.get("status")
                line = f"[{status}] {check.get('label')}: {check.get('detail')}"
                if status == "pass":
                    self.stdout.write(self.style.SUCCESS(line))
                elif status == "warning":
                    self.stdout.write(self.style.WARNING(line))
                else:
                    self.stdout.write(self.style.ERROR(line))
                if check.get("remediation"):
                    self.stdout.write(f"  fix: {check['remediation']}")

        if options.get("fail_on_error") and not report.get("ready"):
            raise CommandError("Phase 2 lane setup has blockers.")
