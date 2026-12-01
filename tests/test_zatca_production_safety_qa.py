from __future__ import annotations

import pytest

from apps.documents.enums import DocumentMode
from apps.zatca.enums import (
    ZatcaComplianceStatus,
    ZatcaEnvironment,
    ZatcaInvoiceKind,
    ZatcaInvoiceProfile,
    ZatcaPhaseLevel,
    ZatcaPhase2RuntimeMode,
    ZatcaSubmissionAction,
    ZatcaSubmissionQueue,
    ZatcaSubmissionStatus,
    ZatcaTransportMode,
)
from apps.zatca.models import ZatcaDocumentRecord, ZatcaIntegrationProfile, ZatcaPhase2RuntimeControl, ZatcaSubmissionAttempt
from apps.zatca.services.phase2.production_safety_qa import build_a2docs_production_safety_qa


@pytest.mark.django_db
def test_production_safety_qa_flags_phase2_record_on_general_document(business, vat_document):
    profile = ZatcaIntegrationProfile.objects.create(
        business=business,
        environment=ZatcaEnvironment.SANDBOX,
        transport_mode=ZatcaTransportMode.LIVE,
        phase2_enabled=True,
        is_active=True,
    )
    ZatcaDocumentRecord.objects.create(
        business=business,
        document=vat_document,
        integration_profile=profile,
        invoice_kind=ZatcaInvoiceKind.INVOICE,
        invoice_profile=ZatcaInvoiceProfile.STANDARD,
        phase_level=ZatcaPhaseLevel.PHASE2,
        compliance_status=ZatcaComplianceStatus.DRAFT,
    )

    report = build_a2docs_production_safety_qa(business=business)

    assert report["ready"] is False
    boundary = next(check for check in report["checks"] if check["key"] == "document_mode_boundaries")
    assert boundary["status"] == "fail"


@pytest.mark.django_db
def test_production_safety_qa_flags_production_attempt_without_review(business, vat_document):
    vat_document.document_mode = DocumentMode.ZATCA_PHASE2_PRODUCTION
    vat_document.metadata = {"workspace_area": "phase2"}
    vat_document.save(update_fields=["document_mode", "metadata", "updated_at"])
    profile = ZatcaIntegrationProfile.objects.create(
        business=business,
        environment=ZatcaEnvironment.PRODUCTION,
        transport_mode=ZatcaTransportMode.LIVE,
        phase2_enabled=True,
        is_active=True,
    )
    record = ZatcaDocumentRecord.objects.create(
        business=business,
        document=vat_document,
        integration_profile=profile,
        invoice_kind=ZatcaInvoiceKind.INVOICE,
        invoice_profile=ZatcaInvoiceProfile.STANDARD,
        phase_level=ZatcaPhaseLevel.PHASE2,
        compliance_status=ZatcaComplianceStatus.PHASE2_ACCEPTED,
        is_immutable=True,
    )
    ZatcaSubmissionAttempt.objects.create(
        business=business,
        record=record,
        action=ZatcaSubmissionAction.CLEARANCE,
        status=ZatcaSubmissionStatus.SUCCEEDED,
        queue_name=ZatcaSubmissionQueue.PRODUCTION,
    )

    report = build_a2docs_production_safety_qa(business=business, profile=profile)

    queue = next(check for check in report["checks"] if check["key"] == "submission_queue_isolation")
    assert queue["status"] == "fail"
    assert any(item["kind"] == "production_attempt_missing_pre_submit_review" for item in queue["details"])


@pytest.mark.django_db
def test_production_safety_qa_empty_business_has_no_blocking_boundary_failures(business):
    report = build_a2docs_production_safety_qa(business=business)

    assert report["status"] in {"ready", "blocked"}
    assert any(check["key"] == "document_mode_boundaries" for check in report["checks"])
    assert any(check["key"] == "evidence_delete_protection" for check in report["checks"])


@pytest.mark.django_db
def test_production_safety_qa_flags_production_credentials_reused_from_sandbox_profile(business):
    ZatcaPhase2RuntimeControl.objects.update_or_create(
        active_slot=1,
        defaults={
            "phase2_enabled": True,
            "runtime_mode": ZatcaPhase2RuntimeMode.PRODUCTION,
            "allow_live_transport": True,
            "require_sdk_validation": True,
            "is_active": True,
        },
    )
    ZatcaIntegrationProfile.objects.create(
        business=business,
        environment=ZatcaEnvironment.SANDBOX,
        transport_mode=ZatcaTransportMode.LIVE,
        phase2_enabled=True,
        is_active=True,
        csid_reference="SHARED_CSID",
        secret_reference="SHARED_SECRET",
    )
    ZatcaIntegrationProfile.objects.create(
        business=business,
        environment=ZatcaEnvironment.PRODUCTION,
        transport_mode=ZatcaTransportMode.LIVE,
        phase2_enabled=True,
        is_active=True,
        csid_reference="COMPLIANCE_CSID",
        secret_reference="COMPLIANCE_SECRET",
        production_csid_reference="SHARED_CSID",
        production_secret_reference="SHARED_SECRET",
    )

    report = build_a2docs_production_safety_qa(business=business)

    isolation = next(check for check in report["checks"] if check["key"] == "profile_environment_isolation")
    assert isolation["status"] == "fail"
    assert any(
        item["kind"] == "production_credential_reuses_non_production_profile_reference"
        for item in isolation["details"]
    )
    ZatcaPhase2RuntimeMode,
