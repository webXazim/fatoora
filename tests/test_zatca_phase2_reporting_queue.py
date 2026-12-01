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
from apps.zatca.services.phase2.business_lifecycle import build_phase2_business_lifecycle_dict
from apps.zatca.services.phase2.reporting_queue import build_reporting_queue_state


def _phase2_b2c_record(business, document, *, compliance_status=ZatcaComplianceStatus.PHASE2_SUBMITTED):
    document.document_mode = DocumentMode.ZATCA_PHASE2_PRODUCTION
    document.metadata = {**(document.metadata or {}), "workspace_area": "phase2", "phase2_isolated": True, "phase2_lane": "b2c"}
    document.status = DocumentStatus.ISSUED
    document.issued_at = timezone.now()
    document.is_locked = True
    document.save(update_fields=["document_mode", "metadata", "status", "issued_at", "is_locked", "updated_at"])
    profile = ZatcaIntegrationProfile.objects.create(
        business=business,
        environment=ZatcaEnvironment.PRODUCTION,
        transport_mode=ZatcaTransportMode.LIVE,
        phase2_enabled=True,
        is_active=True,
    )
    return ZatcaDocumentRecord.objects.create(
        business=business,
        document=document,
        integration_profile=profile,
        invoice_kind=ZatcaInvoiceKind.INVOICE,
        invoice_profile=ZatcaInvoiceProfile.SIMPLIFIED,
        phase_level=ZatcaPhaseLevel.PHASE2,
        compliance_status=compliance_status,
        xml_content="<Invoice><ID>B2C-Q</ID></Invoice>",
    )


@pytest.mark.django_db
def test_reporting_queue_marks_due_retry_as_auto_retryable(business, vat_document):
    record = _phase2_b2c_record(business, vat_document, compliance_status=ZatcaComplianceStatus.PHASE2_FAILED)
    attempt = ZatcaSubmissionAttempt.objects.create(
        business=business,
        record=record,
        action=ZatcaSubmissionAction.REPORTING,
        status=ZatcaSubmissionStatus.FAILED,
        is_retryable=True,
        next_retry_at=timezone.now(),
        error_message="Temporary network failure",
    )
    job = ZatcaReportingJob.objects.create(
        business=business,
        record=record,
        status=ZatcaSubmissionStatus.FAILED,
        first_due_at=timezone.now() + timezone.timedelta(hours=3),
        next_attempt_at=timezone.now(),
        last_attempt=attempt,
        attempt_count=1,
        last_error="Temporary network failure",
    )

    queue_state = build_reporting_queue_state(job)
    lifecycle = build_phase2_business_lifecycle_dict(vat_document, record=record)

    assert queue_state.can_auto_retry is True
    assert queue_state.key == "retry_due"
    assert "retry_reporting" in lifecycle["allowed_action_keys"]
    assert lifecycle["customer_copy_allowed"] is True


@pytest.mark.django_db
def test_reporting_queue_rejected_payload_requires_attention_not_auto_retry(business, vat_document):
    record = _phase2_b2c_record(business, vat_document, compliance_status=ZatcaComplianceStatus.PHASE2_FAILED)
    attempt = ZatcaSubmissionAttempt.objects.create(
        business=business,
        record=record,
        action=ZatcaSubmissionAction.REPORTING,
        status=ZatcaSubmissionStatus.REJECTED,
        is_retryable=False,
        error_message="XML business rule error",
    )
    job = ZatcaReportingJob.objects.create(
        business=business,
        record=record,
        status=ZatcaSubmissionStatus.REJECTED,
        first_due_at=timezone.now() + timezone.timedelta(hours=3),
        next_attempt_at=None,
        last_attempt=attempt,
        attempt_count=1,
        last_error="XML business rule error",
    )

    queue_state = build_reporting_queue_state(job)
    lifecycle = build_phase2_business_lifecycle_dict(vat_document, record=record)

    assert queue_state.needs_attention is True
    assert queue_state.can_auto_retry is False
    assert queue_state.can_retry_now is False
    assert "retry_reporting" not in lifecycle["allowed_action_keys"]
    assert "view_issue" in lifecycle["allowed_action_keys"]
    assert lifecycle["customer_copy_allowed"] is True


@pytest.mark.django_db
def test_reporting_queue_overdue_keeps_customer_copy_available(business, vat_document):
    record = _phase2_b2c_record(business, vat_document, compliance_status=ZatcaComplianceStatus.PHASE2_SUBMITTED)
    job = ZatcaReportingJob.objects.create(
        business=business,
        record=record,
        status=ZatcaSubmissionStatus.PENDING,
        first_due_at=timezone.now() - timezone.timedelta(minutes=5),
        next_attempt_at=timezone.now(),
    )

    queue_state = build_reporting_queue_state(job)
    lifecycle = build_phase2_business_lifecycle_dict(vat_document, record=record)

    assert queue_state.key == "overdue"
    assert lifecycle["business_status"] == "Reporting failed"
    assert lifecycle["customer_copy_allowed"] is True
    assert lifecycle["final_pdf_allowed"] is True
    assert "view_issue" in lifecycle["allowed_action_keys"]
