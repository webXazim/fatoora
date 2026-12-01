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


def _phase2_document(document, *, production: bool = True):
    document.document_mode = DocumentMode.ZATCA_PHASE2_PRODUCTION if production else DocumentMode.ZATCA_PHASE2_SANDBOX
    document.metadata = {**(document.metadata or {}), "workspace_area": "phase2", "phase2_isolated": True}
    document.save(update_fields=["document_mode", "metadata", "updated_at"])
    return document


def _profile(business, *, environment=ZatcaEnvironment.PRODUCTION):
    return ZatcaIntegrationProfile.objects.create(
        business=business,
        environment=environment,
        transport_mode=ZatcaTransportMode.LIVE,
        phase2_enabled=True,
        is_active=True,
    )


@pytest.mark.django_db
def test_business_lifecycle_blocks_b2b_customer_copy_until_cleared_xml_exists(business, vat_document):
    document = _phase2_document(vat_document, production=True)
    profile = _profile(business)
    record = ZatcaDocumentRecord.objects.create(
        business=business,
        document=document,
        integration_profile=profile,
        invoice_kind=ZatcaInvoiceKind.INVOICE,
        invoice_profile=ZatcaInvoiceProfile.STANDARD,
        phase_level=ZatcaPhaseLevel.PHASE2,
        compliance_status=ZatcaComplianceStatus.PHASE2_ACCEPTED,
        xml_content="<Invoice><ID>B2B-1</ID></Invoice>",
    )

    state = build_phase2_business_lifecycle_dict(document, record=record)

    assert state["business_status"] == "Submitting"
    assert state["final_pdf_allowed"] is False
    assert state["official_xml_allowed"] is False
    assert state["allowed_action_keys"] == ["preview"]


@pytest.mark.django_db
def test_business_lifecycle_allows_b2b_after_official_cleared_xml_exists(business, vat_document):
    document = _phase2_document(vat_document, production=True)
    profile = _profile(business)
    record = ZatcaDocumentRecord.objects.create(
        business=business,
        document=document,
        integration_profile=profile,
        invoice_kind=ZatcaInvoiceKind.INVOICE,
        invoice_profile=ZatcaInvoiceProfile.STANDARD,
        phase_level=ZatcaPhaseLevel.PHASE2,
        compliance_status=ZatcaComplianceStatus.PHASE2_ACCEPTED,
        xml_content="<Invoice><ID>B2B-2</ID></Invoice>",
        cleared_xml_content="<Invoice><ID>B2B-2 CLEARED</ID></Invoice>",
    )

    state = build_phase2_business_lifecycle_dict(document, record=record)

    assert state["business_status"] == "Cleared"
    assert state["final_pdf_allowed"] is True
    assert state["official_xml_allowed"] is True
    assert {"download_pdf", "download_xml", "send_to_customer", "create_credit_note", "create_debit_note"}.issubset(set(state["allowed_action_keys"]))


@pytest.mark.django_db
def test_business_lifecycle_allows_b2c_customer_copy_after_issue_before_reporting_finishes(business, vat_document):
    document = _phase2_document(vat_document, production=True)
    document.status = DocumentStatus.ISSUED
    document.issued_at = timezone.now()
    document.is_locked = True
    document.save(update_fields=["status", "issued_at", "is_locked", "updated_at"])
    profile = _profile(business)
    record = ZatcaDocumentRecord.objects.create(
        business=business,
        document=document,
        integration_profile=profile,
        invoice_kind=ZatcaInvoiceKind.INVOICE,
        invoice_profile=ZatcaInvoiceProfile.SIMPLIFIED,
        phase_level=ZatcaPhaseLevel.PHASE2,
        compliance_status=ZatcaComplianceStatus.PHASE2_SUBMITTED,
        xml_content="<Invoice><ID>B2C-1</ID></Invoice>",
    )
    ZatcaReportingJob.objects.create(
        business=business,
        record=record,
        status=ZatcaSubmissionStatus.PENDING,
        first_due_at=timezone.now() + timezone.timedelta(hours=24),
        next_attempt_at=timezone.now(),
    )

    state = build_phase2_business_lifecycle_dict(document, record=record)

    assert state["business_status"] == "Issued"
    assert state["customer_copy_allowed"] is True
    assert state["final_pdf_allowed"] is True
    assert "download_pdf" in state["allowed_action_keys"]
    assert "download_xml" not in state["allowed_action_keys"]


@pytest.mark.django_db
def test_business_lifecycle_b2c_reporting_failure_keeps_customer_copy_and_allows_retry(business, vat_document):
    document = _phase2_document(vat_document, production=True)
    document.status = DocumentStatus.ISSUED
    document.issued_at = timezone.now()
    document.is_locked = True
    document.save(update_fields=["status", "issued_at", "is_locked", "updated_at"])
    profile = _profile(business)
    record = ZatcaDocumentRecord.objects.create(
        business=business,
        document=document,
        integration_profile=profile,
        invoice_kind=ZatcaInvoiceKind.INVOICE,
        invoice_profile=ZatcaInvoiceProfile.SIMPLIFIED,
        phase_level=ZatcaPhaseLevel.PHASE2,
        compliance_status=ZatcaComplianceStatus.PHASE2_FAILED,
        xml_content="<Invoice><ID>B2C-2</ID></Invoice>",
    )
    ZatcaReportingJob.objects.create(
        business=business,
        record=record,
        status=ZatcaSubmissionStatus.FAILED,
        first_due_at=timezone.now() + timezone.timedelta(hours=6),
        next_attempt_at=timezone.now(),
        last_error="Temporary transport failure",
    )

    state = build_phase2_business_lifecycle_dict(document, record=record)

    assert state["business_status"] == "Reporting failed"
    assert state["customer_copy_allowed"] is True
    assert state["final_pdf_allowed"] is True
    assert {"view_issue", "retry_reporting"}.issubset(set(state["allowed_action_keys"]))
