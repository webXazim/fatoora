from __future__ import annotations

import pytest
from django.utils import timezone
from rest_framework.exceptions import ValidationError
from rest_framework.test import APIRequestFactory

from apps.documents.enums import DocumentMode, DocumentStatus
from apps.zatca.enums import (
    ZatcaComplianceStatus,
    ZatcaEnvironment,
    ZatcaInvoiceKind,
    ZatcaInvoiceProfile,
    ZatcaPhaseLevel,
    ZatcaTransportMode,
)
from apps.zatca.models import ZatcaDocumentRecord, ZatcaIntegrationProfile
from apps.zatca.services.phase2.delivery import (
    build_phase2_delivery_summary,
    list_phase2_customer_delivery_events,
    send_phase2_customer_delivery,
)


def _profile(business, *, environment=ZatcaEnvironment.PRODUCTION):
    return ZatcaIntegrationProfile.objects.create(
        business=business,
        environment=environment,
        transport_mode=ZatcaTransportMode.LIVE,
        phase2_enabled=True,
        is_active=True,
        solution_name="CS Fatoora Phase 2",
        device_id="DELIVERY-EGS-1",
    )


def _phase2_document(document, *, lane="b2b"):
    document.document_mode = DocumentMode.ZATCA_PHASE2_PRODUCTION
    document.metadata = {
        **(document.metadata or {}),
        "workspace_area": "phase2",
        "phase2_isolated": True,
        "phase2_lane": lane,
    }
    document.is_locked = True
    if lane == "b2c":
        document.status = DocumentStatus.ISSUED
        document.issued_at = timezone.now()
    document.save(update_fields=["document_mode", "metadata", "is_locked", "status", "issued_at", "updated_at"])
    return document


def _record(*, business, document, profile, invoice_profile, status, cleared=False):
    return ZatcaDocumentRecord.objects.create(
        business=business,
        document=document,
        integration_profile=profile,
        invoice_kind=ZatcaInvoiceKind.INVOICE,
        invoice_profile=invoice_profile,
        phase_level=ZatcaPhaseLevel.PHASE2,
        compliance_status=status,
        xml_content="<Invoice><ID>DELIVERY</ID></Invoice>",
        cleared_xml_content="<Invoice><ID>DELIVERY-CLEARED</ID></Invoice>" if cleared else "",
    )


@pytest.mark.django_db
def test_phase2_customer_delivery_blocks_b2b_before_cleared_xml(business, vat_document):
    document = _phase2_document(vat_document, lane="b2b")
    profile = _profile(business)
    _record(
        business=business,
        document=document,
        profile=profile,
        invoice_profile=ZatcaInvoiceProfile.STANDARD,
        status=ZatcaComplianceStatus.PHASE2_ACCEPTED,
        cleared=False,
    )
    request = APIRequestFactory().post("/api/v1/documents/send/")
    request.user = business.owner

    with pytest.raises(ValidationError):
        send_phase2_customer_delivery(
            document=document,
            actor=business.owner,
            request=request,
            recipient_email="customer@example.com",
            dry_run=True,
        )


@pytest.mark.django_db
def test_phase2_customer_delivery_dry_run_creates_links_and_audit_events(business, vat_document):
    document = _phase2_document(vat_document, lane="b2b")
    profile = _profile(business)
    _record(
        business=business,
        document=document,
        profile=profile,
        invoice_profile=ZatcaInvoiceProfile.STANDARD,
        status=ZatcaComplianceStatus.PHASE2_ACCEPTED,
        cleared=True,
    )
    request = APIRequestFactory().post("/api/v1/documents/send/")
    request.user = business.owner

    result = send_phase2_customer_delivery(
        document=document,
        actor=business.owner,
        request=request,
        recipient_email="customer@example.com",
        dry_run=True,
    )

    assert result.status == "drafted"
    assert result.links.pdf_url
    assert result.links.xml_url
    events = list_phase2_customer_delivery_events(document=document)
    assert {event["status"] for event in events} >= {"requested", "preview_created"}
    summary = build_phase2_delivery_summary(document)
    assert summary["send_allowed"] is True
    assert summary["link_expiry_seconds"] > 300


@pytest.mark.django_db
def test_phase2_customer_delivery_preview_uses_branded_download_page(business, vat_document):
    document = _phase2_document(vat_document, lane="b2b")
    profile = _profile(business)
    _record(
        business=business,
        document=document,
        profile=profile,
        invoice_profile=ZatcaInvoiceProfile.STANDARD,
        status=ZatcaComplianceStatus.PHASE2_ACCEPTED,
        cleared=True,
    )
    request = APIRequestFactory().post("/api/v1/documents/send/")
    request.user = business.owner

    result = send_phase2_customer_delivery(
        document=document,
        actor=business.owner,
        request=request,
        recipient_email="customer@example.com",
        recipient_name="Customer",
        message="Thank you for your business.",
        dry_run=True,
    )

    assert result.links.page_url
    assert result.preview
    assert "customer_page_url" in result.preview
    assert "Open secure download page" in result.preview["text_body"]
    assert "Open secure invoice page" in result.preview["html_body"]


@pytest.mark.django_db
def test_phase2_customer_delivery_summary_exposes_polish_flags(business, vat_document):
    document = _phase2_document(vat_document, lane="b2b")
    profile = _profile(business)
    _record(
        business=business,
        document=document,
        profile=profile,
        invoice_profile=ZatcaInvoiceProfile.STANDARD,
        status=ZatcaComplianceStatus.PHASE2_ACCEPTED,
        cleared=True,
    )

    summary = build_phase2_delivery_summary(document)

    assert summary["delivery_page_enabled"] is True
    assert summary["can_preview_delivery"] is True
    assert summary["latest_delivery_label"] == "Not sent yet"
