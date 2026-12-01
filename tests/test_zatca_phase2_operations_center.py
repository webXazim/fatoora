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
    ZatcaSubmissionAction,
    ZatcaSubmissionStatus,
    ZatcaTransportMode,
)
from apps.zatca.models import ZatcaDocumentRecord, ZatcaIntegrationProfile, ZatcaReportingJob, ZatcaSubmissionAttempt
from apps.zatca.services.phase2.operations import build_phase2_operations_center


def _profile(business, *, environment=ZatcaEnvironment.PRODUCTION):
    return ZatcaIntegrationProfile.objects.create(
        business=business,
        environment=environment,
        transport_mode=ZatcaTransportMode.LIVE,
        phase2_enabled=True,
        is_active=True,
        solution_name="CS Fatoora Phase 2",
        device_id="OPS-EGS-1",
        csid_reference="csid-ref",
        secret_reference="secret-ref",
        certificate_reference="cert-ref",
        private_key_reference="key-ref",
    )


def _phase2_document(document, *, lane="b2c"):
    document.document_mode = DocumentMode.ZATCA_PHASE2_PRODUCTION
    document.metadata = {
        **(document.metadata or {}),
        "workspace_area": "phase2",
        "phase2_isolated": True,
        "phase2_lane": lane,
    }
    document.status = DocumentStatus.ISSUED if lane == "b2c" else DocumentStatus.DRAFT
    document.issued_at = timezone.now() if lane == "b2c" else None
    document.is_locked = lane == "b2c"
    document.save(update_fields=["document_mode", "metadata", "status", "issued_at", "is_locked", "updated_at"])
    return document


def _record(*, business, document, profile, invoice_profile, status, xml="<Invoice />"):
    return ZatcaDocumentRecord.objects.create(
        business=business,
        document=document,
        integration_profile=profile,
        invoice_kind=ZatcaInvoiceKind.INVOICE,
        invoice_profile=invoice_profile,
        phase_level=ZatcaPhaseLevel.PHASE2,
        compliance_status=status,
        xml_content=xml,
    )


@pytest.mark.django_db
def test_operations_center_flags_overdue_reporting_job(business, vat_document):
    profile = _profile(business)
    document = _phase2_document(vat_document, lane="b2c")
    record = _record(
        business=business,
        document=document,
        profile=profile,
        invoice_profile=ZatcaInvoiceProfile.SIMPLIFIED,
        status=ZatcaComplianceStatus.PHASE2_SUBMITTED,
    )
    attempt = ZatcaSubmissionAttempt.objects.create(
        business=business,
        record=record,
        action=ZatcaSubmissionAction.REPORTING,
        status=ZatcaSubmissionStatus.FAILED,
        is_retryable=True,
        next_retry_at=timezone.now(),
        error_message="Temporary failure",
    )
    ZatcaReportingJob.objects.create(
        business=business,
        record=record,
        status=ZatcaSubmissionStatus.FAILED,
        first_due_at=timezone.now() - timezone.timedelta(minutes=30),
        next_attempt_at=timezone.now(),
        last_attempt=attempt,
        attempt_count=1,
        last_error="Temporary failure",
    )

    dashboard = build_phase2_operations_center(business=business, profile=profile)

    assert dashboard["status"] == "blocked"
    assert dashboard["kpis"]["reporting_overdue"] == 1
    assert dashboard["kpis"]["reporting_retry_due"] == 1
    assert any(item["key"] == "b2c-reporting-overdue" for item in dashboard["action_items"])
    assert dashboard["reporting_queue"][0]["queue_state"]["key"] == "overdue"


@pytest.mark.django_db
def test_operations_center_flags_b2b_missing_cleared_xml_evidence(business, vat_document):
    profile = _profile(business)
    document = _phase2_document(vat_document, lane="b2b")
    _record(
        business=business,
        document=document,
        profile=profile,
        invoice_profile=ZatcaInvoiceProfile.STANDARD,
        status=ZatcaComplianceStatus.PHASE2_ACCEPTED,
        xml="<Invoice><ID>B2B-NO-CLEARED-XML</ID></Invoice>",
    )

    dashboard = build_phase2_operations_center(business=business, profile=profile)

    assert dashboard["status"] == "blocked"
    assert dashboard["kpis"]["b2b_evidence_incomplete"] == 1
    assert any(item["key"] == "b2b-evidence-incomplete" for item in dashboard["action_items"])


@pytest.mark.django_db
def test_operations_center_healthy_when_no_action_items(business, vat_document):
    profile = _profile(business)
    document = _phase2_document(vat_document, lane="b2b")
    record = _record(
        business=business,
        document=document,
        profile=profile,
        invoice_profile=ZatcaInvoiceProfile.STANDARD,
        status=ZatcaComplianceStatus.PHASE2_ACCEPTED,
        xml="<Invoice><ID>B2B-CLEARED</ID></Invoice>",
    )
    record.cleared_xml_content = "<Invoice><ID>B2B-CLEARED-OFFICIAL</ID></Invoice>"
    record.official_xml_hash = "sha256-cleared"
    record.save(update_fields=["cleared_xml_content", "official_xml_hash", "updated_at"])

    dashboard = build_phase2_operations_center(business=business, profile=profile)

    assert dashboard["status"] == "healthy"
    assert dashboard["action_items"] == []
    assert dashboard["kpis"]["cleared_or_reported"] == 1
