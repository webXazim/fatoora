from __future__ import annotations

from django.utils import timezone

from apps.zatca.enums import ZatcaComplianceStatus, ZatcaPhaseLevel
from apps.zatca.selectors import get_or_none_active_profile
from apps.zatca.services.phase1.orchestration import ensure_phase1_record
from apps.zatca.services.phase2.chain import get_previous_invoice_chain
from apps.zatca.services.phase2.compliance import validate_phase2_payload
from apps.zatca.services.phase2.onboarding import refresh_profile_certificate_metadata
from apps.zatca.services.phase2.qr import build_phase2_qr_base64
from apps.zatca.services.phase2.security import build_xml_security_metadata
from apps.zatca.services.phase2.xml_builder import build_phase2_xml, replace_qr_document_reference
from apps.zatca.services.shared.helpers import sha256_hex
from apps.zatca.services.shared.payloads import CanonicalInvoicePayload


def _is_phase2_document(document) -> bool:
    metadata = getattr(document, "metadata", {}) or {}
    workspace_area = str(metadata.get("workspace_area") or "").strip().lower()
    return workspace_area == "phase2" or metadata.get("phase2_isolated") is True


def _looks_like_phase2_qr(qr_code_base64: str) -> bool:
    return len(str(qr_code_base64 or "")) > 255


def prepare_phase2_qr_for_render(*, document, actor=None, request=None, ignore_chain: bool = True):
    if document is None or not _is_phase2_document(document):
        return None

    existing_record = getattr(document, "zatca_record", None)
    if existing_record is not None and _looks_like_phase2_qr(existing_record.qr_code_base64):
        return existing_record

    record = ensure_phase1_record(document=document, actor=actor, request=request, raise_on_invalid=False)
    if _looks_like_phase2_qr(record.qr_code_base64):
        return record

    canonical_payload = CanonicalInvoicePayload(**record.canonical_payload)
    validation_errors = validate_phase2_payload(canonical_payload)
    if validation_errors:
        return record

    profile = get_or_none_active_profile(business=document.business)
    if profile is None:
        return record
    refresh_profile_certificate_metadata(profile=profile)

    previous_hash, icv = ("", 1) if ignore_chain else get_previous_invoice_chain(
        business=document.business,
        profile=profile,
        exclude_record_id=record.id,
    )
    xml_content = build_phase2_xml(
        canonical_payload,
        previous_invoice_hash=previous_hash,
        invoice_counter_value=icv,
        qr_base64=record.qr_code_base64 or "",
    )
    security_metadata = build_xml_security_metadata(
        xml_content,
        profile=profile,
        previous_invoice_hash=previous_hash,
        invoice_counter_value=icv,
    )
    if not security_metadata.get("is_signed"):
        return record

    phase2_qr = build_phase2_qr_base64(
        canonical_payload,
        security_metadata=security_metadata,
        profile=profile,
    )
    signed_xml = replace_qr_document_reference(
        security_metadata.get("signed_xml_content") or xml_content,
        phase2_qr,
    )

    now = timezone.now()
    record.phase_level = ZatcaPhaseLevel.PHASE2
    record.compliance_status = ZatcaComplianceStatus.PHASE2_SUBMITTED
    record.qr_code_base64 = phase2_qr
    record.xml_content = signed_xml
    record.xml_hash = security_metadata["invoice_hash_sha256_hex"]
    record.previous_invoice_hash = previous_hash
    record.invoice_counter_value = icv
    record.payload_hash = sha256_hex(record.canonical_payload)
    record.validation_errors = {}
    record.last_compliance_message = "Phase 2 QR prepared locally for PDF render without live API transport."
    record.sdk_validated_at = record.sdk_validated_at
    record.phase2_synced_at = now
    record.save(
        update_fields=[
            "phase_level",
            "compliance_status",
            "qr_code_base64",
            "xml_content",
            "xml_hash",
            "previous_invoice_hash",
            "invoice_counter_value",
            "payload_hash",
            "validation_errors",
            "last_compliance_message",
            "phase2_synced_at",
            "updated_at",
        ]
    )
    try:
        document.zatca_record = record
    except Exception:
        pass
    return record
