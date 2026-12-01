from __future__ import annotations

import pytest
from django.utils import timezone

from apps.documents.enums import DocumentMode, DocumentStatus
from apps.zatca.enums import (
    ZatcaComplianceStatus,
    ZatcaEnvironment,
    ZatcaInvoiceKind,
    ZatcaInvoiceProfile,
    ZatcaPhaseLevel,
    ZatcaSubmissionStatus,
    ZatcaTransportMode,
)
from apps.zatca.models import ZatcaDocumentRecord, ZatcaIntegrationProfile, ZatcaReportingJob
from apps.zatca.services.phase2.business_lifecycle import build_phase2_business_lifecycle_dict
from apps.zatca.services.phase2.production_onboarding import build_production_onboarding_readiness


def _phase2_document(document, *, production: bool = True, lane: str = "b2b"):
    document.document_mode = DocumentMode.ZATCA_PHASE2_PRODUCTION if production else DocumentMode.ZATCA_PHASE2_SANDBOX
    document.metadata = {
        **(document.metadata or {}),
        "workspace_area": "phase2",
        "phase2_isolated": True,
        "phase2_lane": lane,
    }
    document.save(update_fields=["document_mode", "metadata", "updated_at"])
    return document


def _profile(business, *, environment=ZatcaEnvironment.PRODUCTION):
    return ZatcaIntegrationProfile.objects.create(
        business=business,
        environment=environment,
        transport_mode=ZatcaTransportMode.LIVE,
        phase2_enabled=True,
        is_active=True,
        solution_name="DocGen Phase 2",
        device_id="EGS-RELEASE-GATE-1",
        csid_reference="csid-ref",
        secret_reference="secret-ref",
        certificate_reference="cert-ref",
        private_key_reference="key-ref",
    )


def _record(*, business, document, profile, invoice_profile, invoice_kind=ZatcaInvoiceKind.INVOICE, status=ZatcaComplianceStatus.PHASE2_PENDING, **extra):
    return ZatcaDocumentRecord.objects.create(
        business=business,
        document=document,
        integration_profile=profile,
        invoice_kind=invoice_kind,
        invoice_profile=invoice_profile,
        phase_level=ZatcaPhaseLevel.PHASE2,
        compliance_status=status,
        **extra,
    )


@pytest.mark.django_db
def test_release_gate_b2b_blocks_customer_output_until_cleared_xml_evidence_exists(business, vat_document):
    document = _phase2_document(vat_document, production=True, lane="b2b")
    profile = _profile(business)
    record = _record(
        business=business,
        document=document,
        profile=profile,
        invoice_profile=ZatcaInvoiceProfile.STANDARD,
        status=ZatcaComplianceStatus.PHASE2_ACCEPTED,
        xml_content="<Invoice><ID>B2B-RELEASE-GATE</ID></Invoice>",
    )

    blocked = build_phase2_business_lifecycle_dict(document, record=record)

    assert blocked["business_status"] == "Submitting"
    assert blocked["customer_copy_allowed"] is False
    assert blocked["final_pdf_allowed"] is False
    assert blocked["official_xml_allowed"] is False
    assert blocked["send_allowed"] is False
    assert "download_pdf" not in blocked["allowed_action_keys"]
    assert "download_xml" not in blocked["allowed_action_keys"]
    assert "send_to_customer" not in blocked["allowed_action_keys"]

    record.cleared_xml_content = "<Invoice><ID>B2B-RELEASE-GATE-CLEARED</ID></Invoice>"
    record.official_xml_hash = "cleared-sha256"
    record.save(update_fields=["cleared_xml_content", "official_xml_hash", "updated_at"])

    cleared = build_phase2_business_lifecycle_dict(document, record=record)

    assert cleared["business_status"] == "Cleared"
    assert cleared["customer_copy_allowed"] is True
    assert cleared["final_pdf_allowed"] is True
    assert cleared["official_xml_allowed"] is True
    assert cleared["send_allowed"] is True
    assert {"download_pdf", "download_xml", "send_to_customer"}.issubset(set(cleared["allowed_action_keys"]))


@pytest.mark.django_db
def test_release_gate_b2c_issue_keeps_customer_copy_available_while_reporting_sla_runs(business, vat_document):
    document = _phase2_document(vat_document, production=True, lane="b2c")
    document.status = DocumentStatus.ISSUED
    document.issued_at = timezone.now()
    document.is_locked = True
    document.save(update_fields=["status", "issued_at", "is_locked", "updated_at"])
    profile = _profile(business)
    record = _record(
        business=business,
        document=document,
        profile=profile,
        invoice_profile=ZatcaInvoiceProfile.SIMPLIFIED,
        status=ZatcaComplianceStatus.PHASE2_SUBMITTED,
        xml_content="<Invoice><ID>B2C-ISSUED</ID></Invoice>",
    )
    ZatcaReportingJob.objects.create(
        business=business,
        record=record,
        status=ZatcaSubmissionStatus.PENDING,
        first_due_at=timezone.now() + timezone.timedelta(hours=24),
        next_attempt_at=timezone.now() + timezone.timedelta(minutes=5),
    )

    state = build_phase2_business_lifecycle_dict(document, record=record)

    assert state["business_status"] == "Issued"
    assert state["customer_copy_allowed"] is True
    assert state["final_pdf_allowed"] is True
    assert state["send_allowed"] is True
    assert "download_pdf" in state["allowed_action_keys"]
    assert "send_to_customer" in state["allowed_action_keys"]
    assert state["reporting"]["queue_status"] in {"pending", "retry_scheduled"}


@pytest.mark.django_db
def test_release_gate_rejected_b2b_allows_corrected_invoice_path_only(business, vat_document):
    document = _phase2_document(vat_document, production=True, lane="b2b")
    document.status = DocumentStatus.ISSUED
    document.is_locked = True
    document.save(update_fields=["status", "is_locked", "updated_at"])
    profile = _profile(business)
    record = _record(
        business=business,
        document=document,
        profile=profile,
        invoice_profile=ZatcaInvoiceProfile.STANDARD,
        status=ZatcaComplianceStatus.PHASE2_REJECTED,
        xml_content="<Invoice><ID>B2B-REJECTED</ID></Invoice>",
    )

    state = build_phase2_business_lifecycle_dict(document, record=record)

    assert state["business_status"] == "Rejected"
    assert state["customer_copy_allowed"] is False
    assert state["final_pdf_allowed"] is False
    assert state["send_allowed"] is False
    assert state["allowed_action_keys"] == ["view_zatca_errors", "create_corrected_invoice"]


@pytest.mark.django_db
def test_release_gate_notes_follow_original_lane_without_nested_note_actions(business, vat_document, credit_note_definition):
    document = _phase2_document(vat_document, production=True, lane="b2b")
    document.definition = credit_note_definition
    document.save(update_fields=["definition", "updated_at"])
    profile = _profile(business)
    record = _record(
        business=business,
        document=document,
        profile=profile,
        invoice_profile=ZatcaInvoiceProfile.STANDARD,
        invoice_kind=ZatcaInvoiceKind.CREDIT_NOTE,
        status=ZatcaComplianceStatus.PHASE1_READY,
        xml_content="<CreditNote><ID>CN-DRAFT</ID></CreditNote>",
    )

    draft_note = build_phase2_business_lifecycle_dict(document, record=record)

    assert draft_note["is_note"] is True
    assert draft_note["lane"] == "b2b"
    assert draft_note["allowed_action_keys"] == ["save_draft", "preview", "submit_note_to_zatca"]
    assert "create_credit_note" not in draft_note["allowed_action_keys"]
    assert "create_debit_note" not in draft_note["allowed_action_keys"]

    record.compliance_status = ZatcaComplianceStatus.PHASE2_ACCEPTED
    record.cleared_xml_content = "<CreditNote><ID>CN-CLEARED</ID></CreditNote>"
    record.save(update_fields=["compliance_status", "cleared_xml_content", "updated_at"])

    cleared_note = build_phase2_business_lifecycle_dict(document, record=record)

    assert cleared_note["business_status"] == "Cleared"
    assert {"download_pdf", "download_xml", "send_to_customer"}.issubset(set(cleared_note["allowed_action_keys"]))
    assert "create_credit_note" not in cleared_note["allowed_action_keys"]
    assert "create_debit_note" not in cleared_note["allowed_action_keys"]


@pytest.mark.django_db
def test_release_gate_production_onboarding_customer_policy_uses_business_language(business):
    business.legal_name = "Release Gate Trading Co."
    business.vat_number = "300000000000003"
    business.commercial_registration_number = "1010000000"
    business.save(update_fields=["legal_name", "vat_number", "commercial_registration_number", "updated_at"])
    profile = _profile(business)

    readiness = build_production_onboarding_readiness(business=business, profile=profile)
    policy_text = str(readiness.get("customer_ui_policy", {})).lower()
    forbidden_terms = ["csr", "private key", "pih", "icv", "payload", "hash chain", "api 200"]

    assert readiness["progress"]["total"] >= 1
    assert readiness["customer_ui_policy"]["daily_invoice_confirmation_required"] is False
    assert not any(term in policy_text for term in forbidden_terms)
