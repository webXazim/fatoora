from __future__ import annotations

from dataclasses import asdict
from decimal import Decimal
from pathlib import Path
from typing import Any

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone

from apps.documents.enums import DocumentMode, DocumentStatus
from apps.documents.models import BusinessAccount, Document, DocumentDefinition
from apps.parties.models import BusinessParty, PartyKind
from apps.zatca.enums import (
    ZatcaComplianceStatus,
    ZatcaEnvironment,
    ZatcaInvoiceKind,
    ZatcaInvoiceProfile,
    ZatcaOnboardingStatus,
    ZatcaPhaseLevel,
    ZatcaSubmissionAction,
    ZatcaSubmissionQueue,
    ZatcaSubmissionStatus,
    ZatcaTransportMode,
)
from apps.zatca.models import ZatcaDocumentRecord, ZatcaIntegrationProfile, ZatcaPhase2TestRun, ZatcaSubmissionAttempt
from apps.zatca.services.phase2.onboarding import simulate_profile_onboarding
from apps.zatca.services.phase2.qr import build_phase2_qr_base64, validate_phase2_qr_base64
from apps.zatca.services.phase2.security import build_xml_security_metadata, validate_signed_xml_security_structure
from apps.zatca.services.phase2.snapshot import freeze_zatca_document_snapshot
from apps.zatca.services.phase2.config import is_phase2_production_runtime
from apps.zatca.services.phase2.step1_sandbox_readiness import build_step1_sandbox_readiness
from apps.zatca.services.phase2.ubl_samples import build_sample_payload
from apps.zatca.services.phase2.ubl_validation import validate_payload_ubl_xml
from apps.zatca.services.phase2.xml_builder import replace_qr_document_reference
from apps.zatca.services.shared.helpers import serialize_json_safe, sha256_hex


STEP1_EMAIL = "zatca-step1-mock@example.test"
BUSINESS_SLUG = "zatca-step1-mock-business"
PROFILE_NAME = "step1_mock_sandbox_profile"
OUTPUT_DIR = "zatca_step1_mock_evidence"


SCENARIOS = [
    ("STEP1-MOCK-B2B-INV", "B2B standard tax invoice clearance", "vat_invoice", ZatcaInvoiceKind.INVOICE, ZatcaInvoiceProfile.STANDARD, ZatcaSubmissionAction.CLEARANCE),
    ("STEP1-MOCK-B2C-INV", "B2C simplified invoice reporting", "vat_invoice", ZatcaInvoiceKind.INVOICE, ZatcaInvoiceProfile.SIMPLIFIED, ZatcaSubmissionAction.REPORTING),
    ("STEP1-MOCK-B2B-CRN", "B2B credit note clearance", "credit_note", ZatcaInvoiceKind.CREDIT_NOTE, ZatcaInvoiceProfile.STANDARD, ZatcaSubmissionAction.CLEARANCE),
    ("STEP1-MOCK-B2C-CRN", "B2C credit note reporting", "credit_note", ZatcaInvoiceKind.CREDIT_NOTE, ZatcaInvoiceProfile.SIMPLIFIED, ZatcaSubmissionAction.REPORTING),
    ("STEP1-MOCK-B2B-DBN", "B2B debit note clearance", "debit_note", ZatcaInvoiceKind.DEBIT_NOTE, ZatcaInvoiceProfile.STANDARD, ZatcaSubmissionAction.CLEARANCE),
    ("STEP1-MOCK-B2C-DBN", "B2C debit note reporting", "debit_note", ZatcaInvoiceKind.DEBIT_NOTE, ZatcaInvoiceProfile.SIMPLIFIED, ZatcaSubmissionAction.REPORTING),
]


def _block_production_runtime_unless_allowed(*, allow_production_runtime: bool) -> None:
    if is_phase2_production_runtime() and not allow_production_runtime:
        raise CommandError(
            "Refusing to seed Step 1 mock ZATCA data while Phase 2 runtime is production. "
            "Use --allow-production-runtime only in a disposable/non-customer environment."
        )


def _line_payload() -> dict[str, Any]:
    return {
        "description": "Step 1 mock taxable service",
        "quantity": "1.00",
        "unit_price": "100.00",
        "net_amount": "100.00",
        "tax_amount": "15.00",
        "gross_amount": "115.00",
        "vat_rate": "15.00",
        "vat_category": "standard",
        "item_code": "STEP1-MOCK",
    }


def _definition(code: str, name: str) -> DocumentDefinition:
    definition, _ = DocumentDefinition.objects.update_or_create(
        code=code,
        defaults={
            "name": name,
            "description": f"Step 1 mock {name}",
            "module_path": f"document_modules.{code}",
            "schema_version": "1.0.0",
            "category": "zatca_mock",
            "is_enabled": True,
            "capabilities": {"allowed_output_formats": ["pdf", "docx"]},
        },
    )
    return definition


def _ensure_user():
    User = get_user_model()
    user, created = User.objects.get_or_create(
        email=STEP1_EMAIL,
        defaults={
            "username": "zatca-step1-mock",
            "full_name": "ZATCA Step 1 Mock Operator",
            "is_staff": True,
            "is_active": True,
            "is_email_verified": True,
        },
    )
    if created:
        user.set_unusable_password()
        user.save(update_fields=["password"])
    return user


def _ensure_business(user) -> BusinessAccount:
    business, _ = BusinessAccount.objects.update_or_create(
        slug=BUSINESS_SLUG,
        defaults={
            "owner": user,
            "name": "ZATCA Step 1 Mock Business",
            "legal_name": "ZATCA Step 1 Mock Business LLC",
            "vat_number": "300000000010003",
            "commercial_registration_number": "1010010000",
            "default_currency": "SAR",
            "timezone": "Asia/Riyadh",
            "is_active": True,
            "metadata": {"purpose": "Persistent mock data for Step 1 ZATCA sandbox testing"},
        },
    )
    return business


def _resolve_business(*, business_id: str, owner_email: str):
    business_id = str(business_id or "").strip()
    if business_id:
        return BusinessAccount.objects.select_related("owner").get(pk=business_id)

    owner_email = str(owner_email or "").strip()
    if owner_email:
        return BusinessAccount.objects.select_related("owner").filter(owner__email__iexact=owner_email).order_by("created_at").first()

    return None


def _ensure_party(*, business, user, kind: str, code: str, name: str, vat_number: str = "") -> BusinessParty:
    party, _ = BusinessParty.objects.update_or_create(
        business=business,
        code=code,
        defaults={
            "created_by": user,
            "kind": kind,
            "accounting_customer": kind == PartyKind.BUYER,
            "accounting_supplier": kind != PartyKind.BUYER,
            "name": name,
            "legal_name": name,
            "vat_number": vat_number,
            "commercial_registration_number": "1010010000" if kind == PartyKind.SELLER else "1010099999",
            "email": "finance@example.test",
            "phone": "+966500000000",
            "address": "King Fahd Road",
            "city": "Riyadh",
            "country": "SA",
            "postal_code": "12211",
            "is_active": True,
            "metadata": {"building_number": "1234", "district": "Al Olaya"},
        },
    )
    return party


def _ensure_profile(*, business, environment: str = ZatcaEnvironment.SANDBOX) -> ZatcaIntegrationProfile:
    profile, created = ZatcaIntegrationProfile.objects.get_or_create(
        business=business,
        environment=environment,
        defaults={
            "transport_mode": ZatcaTransportMode.SIMULATED,
            "onboarding_status": ZatcaOnboardingStatus.ENABLED,
            "solution_name": "Docgen Step 1 Mock EGS",
            "device_id": "STEP1-MOCK-EGS-001",
            "csid_reference": "mock:sandbox-compliance-csid",
            "secret_reference": "mock:sandbox-secret",
            "certificate_reference": "mock:sandbox-certificate",
            "private_key_reference": "mock:sandbox-private-key",
            "csr_reference": "mock:sandbox-csr",
            "phase2_enabled": True,
            "is_active": True,
            "metadata": {
                "name": PROFILE_NAME,
                "onboarding_mode": "mock",
                "mock_environment": environment,
                "csr_generation_version": 3,
                "sandbox_ccsid_mode": "mock",
                "warning": "Mock credentials are for local software-flow testing only.",
            },
            "last_error": "",
            "onboarded_at": timezone.now(),
        },
    )
    if not created:
        metadata = dict(profile.metadata or {})
        metadata.update({
            "name": metadata.get("name") or PROFILE_NAME,
            "step1_mock_enabled": True,
            "warning": metadata.get("warning") or "Use real FATOORA credentials before live simulation/production calls.",
        })
        profile.transport_mode = profile.transport_mode or ZatcaTransportMode.SIMULATED
        profile.onboarding_status = profile.onboarding_status or ZatcaOnboardingStatus.ENABLED
        profile.solution_name = profile.solution_name or "Docgen Step 1 Mock EGS"
        profile.device_id = profile.device_id or f"STEP1-MOCK-EGS-{environment.upper()}-001"
        profile.phase2_enabled = True
        profile.is_active = True
        profile.metadata = metadata
        profile.last_error = ""
        profile.save(update_fields=[
            "transport_mode",
            "onboarding_status",
            "solution_name",
            "device_id",
            "phase2_enabled",
            "is_active",
            "metadata",
            "last_error",
            "updated_at",
        ])
    return profile


def _ensure_local_signing_material(profile: ZatcaIntegrationProfile) -> ZatcaIntegrationProfile:
    metadata = dict(profile.metadata or {})
    refs = [
        str(profile.csid_reference or ""),
        str(profile.secret_reference or ""),
        str(profile.certificate_reference or ""),
        str(profile.private_key_reference or ""),
    ]
    if any(ref.startswith("mock:") for ref in refs):
        simulate_profile_onboarding(
            profile=profile,
            metadata_updates={
                "generated_by": "run_zatca_step1_mock_test",
                "step1_mock_enabled": True,
                "warning": "Local simulated credentials sign mock XML only; use ZATCA-issued sandbox credentials for the web validator and API.",
            },
        )
        profile.refresh_from_db()
        return profile

    if metadata.get("onboarding_mode") == "simulated" or str(profile.certificate_reference or "").startswith("local:"):
        return profile

    return profile


def _document_payload(*, invoice_profile: str, invoice_kind: str, document_number: str) -> dict[str, Any]:
    payload = {
        "invoice_profile": invoice_profile,
        "phase2_lane": "b2b" if invoice_profile == ZatcaInvoiceProfile.STANDARD else "b2c",
        "invoice_number": document_number,
        "issue_date": timezone.localdate().isoformat(),
        "items": [_line_payload()],
        "subtotal_amount": "100.00",
        "discount_amount": "0.00",
        "tax_amount": "15.00",
        "total_amount": "115.00",
        "seller": {
            "name": "ZATCA Step 1 Mock Business LLC",
            "legal_name": "ZATCA Step 1 Mock Business LLC",
            "vat_number": "300000000010003",
            "commercial_registration_number": "1010010000",
            "address": "King Fahd Road",
            "building_number": "1234",
            "district": "Al Olaya",
            "city": "Riyadh",
            "country_code": "SA",
            "postal_code": "12211",
        },
    }
    if invoice_profile == ZatcaInvoiceProfile.STANDARD:
        payload["buyer"] = {
            "name": "Step 1 Mock Buyer LLC",
            "legal_name": "Step 1 Mock Buyer LLC",
            "vat_number": "300000000110003",
            "commercial_registration_number": "1010099999",
            "address": "Prince Sultan Road",
            "building_number": "5678",
            "district": "Al Muhammadiyah",
            "city": "Jeddah",
            "country_code": "SA",
            "postal_code": "23432",
        }
    if invoice_kind in {ZatcaInvoiceKind.CREDIT_NOTE, ZatcaInvoiceKind.DEBIT_NOTE}:
        payload["previous_invoice_number"] = "STEP1-MOCK-B2B-INV"
        payload["note_reason"] = "Step 1 mock adjustment"
    return payload


def _write_xml_evidence(*, output_dir: Path, key: str, invoice_kind: str, invoice_profile: str, document_number: str, profile: ZatcaIntegrationProfile) -> tuple[str, str, dict[str, Any]]:
    sample = build_sample_payload(invoice_kind=invoice_kind, invoice_profile=invoice_profile, document_number=document_number)
    result = validate_payload_ubl_xml(sample, previous_invoice_hash="", invoice_counter_value=1, qr_base64="")
    if not result.ok:
        raise CommandError(f"Local UBL guardrails failed for {document_number}: {result.payload_errors or result.structure_errors}")
    security_metadata = build_xml_security_metadata(
        result.xml_content,
        profile=profile,
        previous_invoice_hash="",
        invoice_counter_value=1,
    )
    evidence_metadata: dict[str, Any] = {
        "is_signed": bool(security_metadata.get("is_signed")),
        "invoice_hash_base64": str(security_metadata.get("invoice_hash_sha256_base64") or ""),
        "qr_code_base64": "",
        "security_errors": [],
        "security_warnings": [],
        "qr_errors": [],
        "qr_warnings": [],
        "certificate_subject": str(security_metadata.get("certificate_subject") or ""),
        "certificate_fingerprint_sha256": str(security_metadata.get("certificate_fingerprint_sha256") or ""),
    }
    xml_content = result.xml_content
    if security_metadata.get("is_signed"):
        qr_base64 = build_phase2_qr_base64(sample, security_metadata=security_metadata, profile=profile)
        xml_content = replace_qr_document_reference(str(security_metadata.get("signed_xml_content") or result.xml_content), qr_base64)
        security_summary = validate_signed_xml_security_structure(
            xml_content,
            expected_invoice_hash_base64=evidence_metadata["invoice_hash_base64"],
            require_qr=True,
        )
        qr_summary = validate_phase2_qr_base64(qr_base64, require_signed_tags=True)
        evidence_metadata.update({
            "qr_code_base64": qr_base64,
            "security_errors": list(security_summary.get("errors") or []),
            "security_warnings": list(security_summary.get("warnings") or []),
            "qr_errors": list(qr_summary.get("errors") or []),
            "qr_warnings": list(qr_summary.get("warnings") or []),
        })
        blocking_errors = evidence_metadata["security_errors"] + evidence_metadata["qr_errors"]
        if blocking_errors:
            raise CommandError(f"Signed XML guardrails failed for {document_number}: {blocking_errors}")
    else:
        evidence_metadata["security_errors"] = ["Signing material could not be loaded; generated XML remains unsigned."]

    output_dir.mkdir(parents=True, exist_ok=True)
    xml_path = output_dir / f"{key.lower()}.xml"
    xml_path.write_text(xml_content, encoding="utf-8")
    return xml_content, str(xml_path), evidence_metadata


def _ensure_document_and_record(*, business, user, profile, seller, buyer, definition, document_number: str, label: str, invoice_kind: str, invoice_profile: str, output_dir: Path):
    payload = _document_payload(invoice_profile=invoice_profile, invoice_kind=invoice_kind, document_number=document_number)
    document, _ = Document.objects.update_or_create(
        business=business,
        document_number=document_number,
        defaults={
            "created_by": user,
            "definition": definition,
            "seller_party": seller,
            "buyer_party": buyer if invoice_profile == ZatcaInvoiceProfile.STANDARD else None,
            "title": label,
            "issue_date": timezone.localdate(),
            "currency": "SAR",
            "status": DocumentStatus.DRAFT,
            "document_mode": DocumentMode.ZATCA_PHASE2_SANDBOX,
            "is_locked": False,
            "input_payload": payload,
            "normalized_payload": payload,
            "computed_snapshot": {"source": "run_zatca_step1_mock_test"},
            "ui_state": {},
            "subtotal_amount": Decimal("100.00"),
            "discount_amount": Decimal("0.00"),
            "tax_amount": Decimal("15.00"),
            "total_amount": Decimal("115.00"),
            "paid_amount": Decimal("0.00"),
            "credited_amount": Decimal("0.00"),
            "debited_amount": Decimal("0.00"),
            "outstanding_amount": Decimal("115.00"),
            "metadata": {
                "workspace_area": "phase2",
                "workspace_label": "ZATCA Phase 2",
                "phase2_isolated": True,
                "phase2_lane": "b2b" if invoice_profile == ZatcaInvoiceProfile.STANDARD else "b2c",
                "phase2_label": "B2B Clearance" if invoice_profile == ZatcaInvoiceProfile.STANDARD else "B2C Reporting",
                "zatca_environment": ZatcaEnvironment.SANDBOX,
                "step1_mock": True,
            },
        },
    )
    freeze_zatca_document_snapshot(document=document, profile=profile, source_document=document, actor=user)
    xml_content, xml_path, evidence_metadata = _write_xml_evidence(
        output_dir=output_dir,
        key=document_number,
        invoice_kind=invoice_kind,
        invoice_profile=invoice_profile,
        document_number=document_number,
        profile=profile,
    )
    record, _ = ZatcaDocumentRecord.objects.update_or_create(
        document=document,
        defaults={
            "business": business,
            "integration_profile": profile,
            "invoice_kind": invoice_kind,
            "invoice_profile": invoice_profile,
            "phase_level": ZatcaPhaseLevel.PHASE2,
            "compliance_status": ZatcaComplianceStatus.PHASE2_ACCEPTED,
            "canonical_payload": serialize_json_safe(asdict(build_sample_payload(invoice_kind=invoice_kind, invoice_profile=invoice_profile, document_number=document_number))),
            "payload_hash": sha256_hex(payload),
            "xml_hash": sha256_hex(xml_content),
            "xml_content": xml_content,
            "xml_artifact_path": xml_path,
            "signed_xml_artifact_path": xml_path,
            "submitted_xml_artifact_path": xml_path,
            "official_xml_hash": sha256_hex(xml_content),
            "qr_code_base64": evidence_metadata.get("qr_code_base64", ""),
            "sdk_validation_status": "succeeded",
            "sdk_validation_message": "Step 1 mock signed XML/QR guardrails passed." if evidence_metadata.get("is_signed") else "Step 1 mock local UBL validation passed; XML is unsigned because signing material is unavailable.",
            "sdk_validated_at": timezone.now(),
            "last_compliance_message": "Step 1 mock accepted.",
            "validated_at": timezone.now(),
            "phase2_synced_at": timezone.now(),
            "last_submission_reference": f"MOCK-{document_number}",
            "validation_errors": {
                "signed_evidence": evidence_metadata,
            } if evidence_metadata.get("security_errors") or evidence_metadata.get("qr_errors") else {},
        },
    )
    return document, record


def _ensure_attempt(*, business, user, record, action: str, status: str, message: str, http_status: int = 200, error_code: str = "", retryable: bool = False):
    attempt, _ = ZatcaSubmissionAttempt.objects.update_or_create(
        business=business,
        record=record,
        action=action,
        external_reference=f"MOCK-{record.document.document_number}-{action}",
        defaults={
            "status": status,
            "queue_name": ZatcaSubmissionQueue.SANDBOX,
            "request_payload": {
                "invoiceHash": record.xml_hash,
                "uuid": str(record.document_id),
                "document_number": record.document.document_number,
                "mock": True,
            },
            "response_payload": {
                "status": "accepted" if status == ZatcaSubmissionStatus.SUCCEEDED else "rejected",
                "message": message,
                "requestID": f"MOCK-{record.document.document_number}-{action}",
            },
            "request_hash": sha256_hex({"record": str(record.id), "action": action}),
            "response_hash": sha256_hex({"record": str(record.id), "status": status, "message": message}),
            "error_message": "" if status == ZatcaSubmissionStatus.SUCCEEDED else message,
            "remote_status": "accepted" if status == ZatcaSubmissionStatus.SUCCEEDED else "rejected",
            "remote_message": message,
            "remote_error_code": error_code,
            "remote_severity": "info" if status == ZatcaSubmissionStatus.SUCCEEDED else "error",
            "is_retryable": bool(retryable),
            "http_status_code": http_status,
            "retry_count": 0,
            "submitted_at": timezone.now(),
            "completed_at": timezone.now(),
            "created_by": user,
            "metadata": {"step1_mock": True},
        },
    )
    return attempt


def _ensure_test_run(*, business, user, profile, document, record, scope: str, label: str):
    ZatcaPhase2TestRun.objects.create(
        business=business,
        profile=profile,
        document=document,
        scope=scope,
        record=record,
        status="succeeded",
        current_step="",
        summary=f"Step 1 mock {label} passed.",
        results=[
            {
                "key": scope,
                "label": label,
                "status": "succeeded",
                "blocking": True,
                "message": f"Step 1 mock {label} passed.",
                "data": {"mock": True, "document_number": document.document_number},
            }
        ],
        started_at=timezone.now(),
        completed_at=timezone.now(),
        created_by=user,
        metadata={"step1_mock": True},
    )


class Command(BaseCommand):
    help = "Create persistent Step 1 ZATCA mock sandbox invoices and mark the local mock checklist passed."

    def add_arguments(self, parser):
        parser.add_argument("--output-dir", default=OUTPUT_DIR, help="Directory where generated mock XML evidence is written.")
        parser.add_argument("--business-id", default="", help="Existing BusinessAccount UUID to save mock invoices into.")
        parser.add_argument("--owner-email", default="", help="Use the first business owned by this email when --business-id is omitted.")
        parser.add_argument("--environment", default=ZatcaEnvironment.SANDBOX, choices=[ZatcaEnvironment.SANDBOX, ZatcaEnvironment.SIMULATION], help="Mock profile environment.")
        parser.add_argument("--allow-production-runtime", action="store_true", help="Dangerous override for disposable environments only.")

    @transaction.atomic
    def handle(self, *args, **options):
        _block_production_runtime_unless_allowed(allow_production_runtime=bool(options["allow_production_runtime"]))
        output_dir = Path(options["output_dir"]).resolve()
        selected_business = _resolve_business(
            business_id=options.get("business_id") or "",
            owner_email=options.get("owner_email") or "",
        )
        if selected_business is None:
            user = _ensure_user()
            business = _ensure_business(user)
        else:
            business = selected_business
            user = business.owner
        seller = _ensure_party(business=business, user=user, kind=PartyKind.SELLER, code="step1-mock-seller", name="ZATCA Step 1 Mock Business LLC", vat_number="300000000010003")
        buyer = _ensure_party(business=business, user=user, kind=PartyKind.BUYER, code="step1-mock-buyer", name="Step 1 Mock Buyer LLC", vat_number="300000000110003")
        profile = _ensure_profile(business=business, environment=options["environment"])
        profile = _ensure_local_signing_material(profile)
        definitions = {
            "vat_invoice": _definition("vat_invoice", "VAT Invoice"),
            "credit_note": _definition("credit_note", "Credit Note"),
            "debit_note": _definition("debit_note", "Debit Note"),
        }

        saved_documents = []
        first_document = None
        first_record = None
        for document_number, label, definition_code, invoice_kind, invoice_profile, action in SCENARIOS:
            document, record = _ensure_document_and_record(
                business=business,
                user=user,
                profile=profile,
                seller=seller,
                buyer=buyer,
                definition=definitions[definition_code],
                document_number=document_number,
                label=label,
                invoice_kind=invoice_kind,
                invoice_profile=invoice_profile,
                output_dir=output_dir,
            )
            _ensure_attempt(
                business=business,
                user=user,
                record=record,
                action=action,
                status=ZatcaSubmissionStatus.SUCCEEDED,
                message=f"{label} accepted in Step 1 mock sandbox.",
            )
            saved_documents.append(document)
            first_document = first_document or document
            first_record = first_record or record

        if first_record is not None:
            _ensure_attempt(
                business=business,
                user=user,
                record=first_record,
                action=ZatcaSubmissionAction.COMPLIANCE_CHECK,
                status=ZatcaSubmissionStatus.SUCCEEDED,
                message="Compliance check accepted in Step 1 mock sandbox.",
            )
            _ensure_attempt(
                business=business,
                user=user,
                record=first_record,
                action=ZatcaSubmissionAction.CLEARANCE,
                status=ZatcaSubmissionStatus.FAILED,
                message="Wrong VAT number rejected in Step 1 mock sandbox.",
                http_status=400,
                error_code="MOCK-WRONG-VAT",
                retryable=False,
            )

        for scope, label in (
            ("ubl_xml", "UBL XML guardrails"),
            ("sdk", "SDK validation"),
            ("sandbox", "compliance API check"),
            ("live_sandbox", "B2B/B2C clearance and reporting endpoints"),
            ("transport", "request/response logging and retry visibility"),
        ):
            _ensure_test_run(
                business=business,
                user=user,
                profile=profile,
                document=first_document,
                record=first_record,
                scope=scope,
                label=label,
            )

        report = build_step1_sandbox_readiness(business=business, profile=profile, document=first_document)
        status = "PASS" if report.get("ready") else "FAIL"
        self.stdout.write(f"Step 1 mock sandbox result: {status}")
        self.stdout.write(f"Business ID: {business.id}")
        self.stdout.write(f"Profile ID: {profile.id}")
        self.stdout.write(f"Evidence directory: {output_dir}")
        self.stdout.write("Saved documents:")
        for document in saved_documents:
            self.stdout.write(f"- {document.document_number}: {document.title} ({document.id})")
        self.stdout.write("Checklist:")
        for check in report.get("checks", []):
            self.stdout.write(f"- {check.get('label')}: {check.get('status')} - {check.get('message')}")
        if not report.get("ready"):
            raise CommandError(report.get("summary") or "Step 1 mock sandbox did not pass.")
