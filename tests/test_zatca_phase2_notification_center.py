from __future__ import annotations

import pytest
from django.utils import timezone

from apps.audits.models import AuditEvent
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
from apps.zatca.services.phase2.notifications import PHASE2_CUSTOMER_DELIVERY_ACTION_PREFIX
from apps.zatca.services.phase2.notifications import build_phase2_notification_center


def _profile(business, *, environment=ZatcaEnvironment.PRODUCTION):
    return ZatcaIntegrationProfile.objects.create(
        business=business,
        environment=environment,
        transport_mode=ZatcaTransportMode.LIVE,
        phase2_enabled=True,
        is_active=True,
        solution_name="CS Fatoora Phase 2",
        device_id="NOTIFY-EGS-1",
        csid_reference="csid-ref",
        secret_reference="secret-ref",
        certificate_reference="cert-ref",
        private_key_reference="key-ref",
        production_csid_reference="prod-csid-ref",
        production_secret_reference="prod-secret-ref",
        production_certificate_reference="prod-cert-ref",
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
def test_notification_center_surfaces_overdue_reporting_job(business, vat_document):
    profile = _profile(business)
    document = _phase2_document(vat_document, lane="b2c")
    record = _record(
        business=business,
        document=document,
        profile=profile,
        invoice_profile=ZatcaInvoiceProfile.SIMPLIFIED,
        status=ZatcaComplianceStatus.PHASE2_SUBMITTED,
    )
    ZatcaReportingJob.objects.create(
        business=business,
        record=record,
        status=ZatcaSubmissionStatus.FAILED,
        first_due_at=timezone.now() - timezone.timedelta(hours=1),
        next_attempt_at=timezone.now(),
        attempt_count=1,
        last_error="Temporary failure",
    )

    center = build_phase2_notification_center(business=business, profile=profile)

    assert center["status"] == "blocked"
    assert center["counts"]["critical"] >= 1
    assert any(item["category"] == "b2c_reporting" for item in center["items"])
    assert any(section["key"] == "reporting" and section["count"] >= 1 for section in center["sections"])


@pytest.mark.django_db
def test_notification_center_surfaces_b2b_missing_clearance_evidence(business, vat_document):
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

    center = build_phase2_notification_center(business=business, profile=profile)

    assert center["counts"]["clearance"] >= 1
    assert any(item["category"] == "b2b_clearance" for item in center["items"])


@pytest.mark.django_db
def test_notification_center_surfaces_failed_customer_delivery(business, vat_document, user):
    profile = _profile(business)
    document = _phase2_document(vat_document, lane="b2c")
    record = _record(
        business=business,
        document=document,
        profile=profile,
        invoice_profile=ZatcaInvoiceProfile.SIMPLIFIED,
        status=ZatcaComplianceStatus.PHASE2_ACCEPTED,
    )
    AuditEvent.objects.create(
        actor=user,
        action=f"{PHASE2_CUSTOMER_DELIVERY_ACTION_PREFIX}.failed",
        target_type="ZATCA Phase 2 Document",
        target_id=str(document.id),
        payload={
            "business_id": str(business.id),
            "document_id": str(document.id),
            "document_number": "INV-DELIVERY-FAIL",
            "record_id": str(record.id),
            "invoice_profile": ZatcaInvoiceProfile.SIMPLIFIED,
            "delivery_id": "delivery-1",
            "recipient_email": "c***@example.com",
            "error": "SMTP unavailable",
        },
    )

    center = build_phase2_notification_center(business=business, profile=profile)

    assert center["counts"]["delivery_failed"] == 1
    delivery_items = [item for item in center["items"] if item["category"] == "customer_delivery"]
    assert delivery_items
    assert delivery_items[0]["severity"] == "warning"
    assert delivery_items[0]["action_url"].endswith(f"/{document.id}/edit")
