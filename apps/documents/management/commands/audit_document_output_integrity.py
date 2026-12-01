from __future__ import annotations

import json

from django.core.management.base import BaseCommand, CommandError

from apps.documents.output_integrity import audit_document_output_integrity


class Command(BaseCommand):
    help = (
        "Audit CS Fatoora letterhead, output-freeze, recipient-attachment and "
        "historical artifact integrity without mutating production data."
    )

    def add_arguments(self, parser):
        parser.add_argument("--business-id", dest="business_id")
        parser.add_argument(
            "--check-storage",
            action="store_true",
            help="Verify that render-ready letterhead source/render objects exist in storage.",
        )
        parser.add_argument(
            "--verify-checksums",
            action="store_true",
            help="Stream letterhead source objects and verify their stored SHA-256 checksums. Implies --check-storage.",
        )
        parser.add_argument(
            "--strict",
            action="store_true",
            help="Exit non-zero when critical integrity issues are found.",
        )
        parser.add_argument(
            "--fail-on-warnings",
            action="store_true",
            help="With --strict, also exit non-zero when warnings are found.",
        )
        parser.add_argument(
            "--json",
            action="store_true",
            dest="as_json",
            help="Emit a machine-readable JSON report.",
        )
        parser.add_argument(
            "--issue-limit",
            type=int,
            default=200,
            help="Maximum number of issue details printed (counts always cover the full audit).",
        )

    def handle(self, *args, **options):
        verify_checksums = bool(options.get("verify_checksums"))
        report = audit_document_output_integrity(
            business_id=options.get("business_id"),
            check_storage=bool(options.get("check_storage")) or verify_checksums,
            verify_checksums=verify_checksums,
        )
        issue_limit = max(int(options.get("issue_limit") or 0), 0)
        payload = report.as_dict(limit=issue_limit)

        if options.get("as_json"):
            self.stdout.write(json.dumps(payload, indent=2, sort_keys=True, default=str))
        else:
            self.stdout.write(
                "CS Fatoora document output integrity: "
                f"critical={report.critical_count}, warnings={report.warning_count}, "
                f"issues={len(report.issues)}"
            )
            for key, value in sorted(report.scanned.items()):
                self.stdout.write(f"  scanned {key}: {value}")
            if report.storage_checked:
                self.stdout.write(
                    "  storage: checked" + (" + source checksums verified" if report.checksums_verified else "")
                )
            for issue in report.issues[:issue_limit]:
                self.stdout.write(
                    f"[{issue.severity.upper()}] {issue.code} "
                    f"{issue.object_type}:{issue.object_id} — {issue.message}"
                )
            if len(report.issues) > issue_limit:
                self.stdout.write(f"  ... {len(report.issues) - issue_limit} additional issue(s) omitted")

        strict = bool(options.get("strict"))
        fail_on_warnings = bool(options.get("fail_on_warnings"))
        if strict and (report.critical_count or (fail_on_warnings and report.warning_count)):
            raise CommandError(
                "Document output integrity gate failed: "
                f"{report.critical_count} critical issue(s), {report.warning_count} warning(s)."
            )

        if report.ok:
            self.stdout.write(self.style.SUCCESS("Document output integrity audit passed."))
        else:
            self.stdout.write(self.style.WARNING("Document output integrity audit completed with critical findings."))
