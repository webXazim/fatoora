from __future__ import annotations

import pytest
from rest_framework.exceptions import ValidationError

from apps.audits.models import AuditEvent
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
from apps.zatca.services.phase2.audit import list_phase2_audit_events, log_phase2_audit_event, redact_sensitive_payload
from apps.zatca.services.phase2.evidence_policy import build_evidence_security_summary, select_official_xml_for_download


@pytest.fixture
def production_profile(business):
    return ZatcaIntegrationProfile.objects.create(
        business=business,
        environment=ZatcaEnvironment.PRODUCTION,
        transport_mode=ZatcaTransportMode.LIVE,
        phase2_enabled=True,
        is_active=True,
    )


def _phase2_document(document):
    document.document_mode = DocumentMode.ZATCA_PHASE2_PRODUCTION
    document.status = DocumentStatus.ISSUED
    document.is_locked = True
    document.metadata = {**(document.metadata or {}), "workspace_area": "phase2", "phase2_isolated": True}
    document.save(update_fields=["document_mode", "status", "is_locked", "metadata", "updated_at"])
    return document


def _record(document, profile, *, invoice_profile=ZatcaInvoiceProfile.STANDARD, cleared=True):
    return ZatcaDocumentRecord.objects.create(
        business=document.business,
        document=document,
        integration_profile=profile,
        invoice_kind=ZatcaInvoiceKind.INVOICE,
        invoice_profile=invoice_profile,
        phase_level=ZatcaPhaseLevel.PHASE2,
        compliance_status=ZatcaComplianceStatus.PHASE2_ACCEPTED,
        xml_content="<Invoice><ID>SIGNED</ID></Invoice>",
        cleared_xml_content="<Invoice><ID>CLEARED</ID></Invoice>" if cleared else "",
        is_immutable=True,
    )


def test_redact_sensitive_payload_masks_zatca_credentials():
    payload = {
        "secret": "abc",
        "binarySecurityToken": "token",
        "nested": {"private_key_reference": "kms://key", "safe": "ok"},
    }

    redacted = redact_sensitive_payload(payload)

    assert redacted["secret"] == "[redacted]"
    assert redacted["binarySecurityToken"] == "[redacted]"
    assert redacted["nested"]["private_key_reference"] == "[redacted]"
    assert redacted["nested"]["safe"] == "ok"


@pytest.mark.django_db
def test_b2b_official_xml_download_selects_cleared_xml(vat_document, production_profile):
    document = _phase2_document(vat_document)
    record = _record(document, production_profile, invoice_profile=ZatcaInvoiceProfile.STANDARD, cleared=True)

    content, source, checksum = select_official_xml_for_download(record)

    assert "CLEARED" in content
    assert source == "cleared_xml"
    assert len(checksum) == 64


@pytest.mark.django_db
def test_b2b_official_xml_download_blocks_when_cleared_xml_missing(vat_document, production_profile):
    document = _phase2_document(vat_document)
    record = _record(document, production_profile, invoice_profile=ZatcaInvoiceProfile.STANDARD, cleared=False)

    with pytest.raises(ValidationError):
        select_official_xml_for_download(record)


@pytest.mark.django_db
def test_phase2_audit_event_is_redacted_and_listed(user, vat_document, production_profile):
    document = _phase2_document(vat_document)
    record = _record(document, production_profile)

    log_phase2_audit_event(
        actor=user,
        action="zatca.phase2.evidence_pack.downloaded",
        document=document,
        record=record,
        payload={"secret": "should-not-leak", "file_count": 3},
    )

    event = AuditEvent.objects.get(action="zatca.phase2.evidence_pack.downloaded")
    assert event.payload["secret"] == "[redacted]"
    assert event.payload["file_count"] == 3

    rows = list_phase2_audit_events(document=document, record=record)
    assert rows[0]["action"] == "zatca.phase2.evidence_pack.downloaded"
    assert rows[0]["payload"]["secret"] == "[redacted]"


@pytest.mark.django_db
def test_evidence_security_summary_exposes_hashes_without_raw_xml(vat_document, production_profile):
    document = _phase2_document(vat_document)
    record = _record(document, production_profile)

    summary = build_evidence_security_summary(record)

    assert summary["official_xml_available"] is True
    assert summary["official_xml_source"] == "cleared_xml"
    assert len(summary["official_xml_sha256"]) == 64
    assert "<Invoice" not in str(summary)
