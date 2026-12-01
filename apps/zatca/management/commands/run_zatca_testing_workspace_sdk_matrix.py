from __future__ import annotations

import json

from django.core.management.base import BaseCommand, CommandError

from apps.documents.enums import DocumentMode
from apps.documents.models import BusinessAccount, Document
from apps.zatca.enums import ZatcaEnvironment
from apps.zatca.models import ZatcaIntegrationProfile
from apps.zatca.services.phase2.config import is_phase2_production_runtime
from apps.zatca.services.phase2.test_suite import run_phase2_test_suite
from apps.zatca.services.shared.helpers import serialize_json_safe


SUPPORTED_CODES = {"vat_invoice", "credit_note", "debit_note"}
SAFE_SCOPES = {"ubl_xml", "signing", "sdk"}


def _profile_for_business(*, business, profile_id: str, environment: str):
    profile_id = str(profile_id or "").strip()
    if profile_id:
        return ZatcaIntegrationProfile.objects.get(pk=profile_id, business=business)
    queryset = business.zatca_integration_profiles.filter(is_active=True)
    if environment:
        queryset = queryset.filter(environment=environment)
    return queryset.order_by("-updated_at", "-created_at").first()


def _candidate_documents(*, business, profile, document_id: str):
    document_id = str(document_id or "").strip()
    if document_id:
        return Document.objects.select_related("definition").filter(pk=document_id, business=business)

    queryset = Document.objects.select_related("definition").filter(
        business=business,
        definition__code__in=SUPPORTED_CODES,
        document_mode=DocumentMode.ZATCA_PHASE2_SANDBOX,
    )
    if profile is not None:
        queryset = queryset.filter(zatca_record__integration_profile=profile)
    return queryset.order_by("document_number", "created_at")


class Command(BaseCommand):
    help = "Run safe local ZATCA SDK/UBL/signing tests across the testing workspace document matrix."

    def add_arguments(self, parser):
        parser.add_argument("--business-id", required=True, help="BusinessAccount UUID.")
        parser.add_argument("--profile-id", default="", help="Sandbox/simulation ZATCA profile UUID.")
        parser.add_argument("--environment", default=ZatcaEnvironment.SIMULATION, choices=[ZatcaEnvironment.SANDBOX, ZatcaEnvironment.SIMULATION])
        parser.add_argument("--document-id", default="", help="Optional single document UUID.")
        parser.add_argument("--scope", default="sdk", choices=sorted(SAFE_SCOPES), help="Safe local scope to run.")
        parser.add_argument("--json", action="store_true", help="Print the full JSON matrix.")
        parser.add_argument("--fail-on-error", action="store_true", help="Exit non-zero when any matrix row fails.")
        parser.add_argument("--allow-production-runtime", action="store_true", help="Dangerous override for disposable environments only.")

    def handle(self, *args, **options):
        if is_phase2_production_runtime() and not options["allow_production_runtime"]:
            raise CommandError(
                "Refusing to run the local testing matrix while Phase 2 runtime is production. "
                "Use --allow-production-runtime only in a disposable/non-customer environment."
            )

        business = BusinessAccount.objects.get(pk=options["business_id"])
        profile = _profile_for_business(
            business=business,
            profile_id=options["profile_id"],
            environment=options["environment"],
        )
        if profile is None:
            raise CommandError("No active sandbox/simulation ZATCA profile was found for this business.")
        if profile.environment == ZatcaEnvironment.PRODUCTION:
            raise CommandError("The testing matrix refuses production profiles.")

        documents = list(_candidate_documents(business=business, profile=profile, document_id=options["document_id"]))
        if not documents:
            raise CommandError("No matching ZATCA Phase 2 sandbox documents were found.")

        rows = []
        failed = []
        for document in documents:
            test_run = run_phase2_test_suite(
                business=business,
                profile=profile,
                document=document,
                scope=options["scope"],
                confirm_submission=False,
                force_resubmit=False,
                metadata={
                    "source": "testing_workspace_sdk_matrix",
                    "safe_local_scope": True,
                },
            )
            row = {
                "document_id": str(document.id),
                "document_number": document.document_number,
                "title": document.title,
                "definition_code": getattr(document.definition, "code", ""),
                "run_id": str(test_run.id),
                "status": test_run.status,
                "summary": test_run.summary,
                "scope": test_run.scope,
                "results": test_run.results,
            }
            rows.append(row)
            if test_run.status != "succeeded":
                failed.append(row)

        report = {
            "ok": not failed,
            "business_id": str(business.id),
            "profile_id": str(profile.id),
            "profile_environment": profile.environment,
            "scope": options["scope"],
            "document_count": len(rows),
            "failed_count": len(failed),
            "rows": rows,
        }

        if options["json"]:
            self.stdout.write(json.dumps(serialize_json_safe(report), indent=2, ensure_ascii=False))
        else:
            self.stdout.write(self.style.SUCCESS("ZATCA local testing matrix completed.") if not failed else self.style.ERROR("ZATCA local testing matrix has failures."))
            self.stdout.write(f"Business: {business.id}")
            self.stdout.write(f"Profile: {profile.id} / {profile.environment}")
            self.stdout.write(f"Scope: {options['scope']}")
            for row in rows:
                style = self.style.SUCCESS if row["status"] == "succeeded" else self.style.ERROR
                self.stdout.write(style(f"- {row['document_number'] or row['document_id']}: {row['status']} - {row['summary']}"))

        if failed and options["fail_on_error"]:
            raise CommandError(f"{len(failed)} document(s) failed the {options['scope']} matrix.")
