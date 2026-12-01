from __future__ import annotations

import hashlib
from dataclasses import dataclass
from typing import Any

from rest_framework.exceptions import PermissionDenied, ValidationError

from apps.business_access.services import has_platform_tenant_access

from apps.zatca.enums import ZatcaInvoiceProfile
from apps.zatca.models import ZatcaDocumentRecord
from apps.zatca.services.phase2.audit import log_phase2_audit_event
from apps.zatca.services.phase2.business_lifecycle import build_phase2_business_lifecycle, document_official_xml_allowed
from apps.zatca.services.phase2.storage import build_phase2_artifact_integrity_summary
from apps.zatca.services.shared.helpers import sha256_hex


@dataclass(frozen=True, slots=True)
class EvidenceAccessDecision:
    allowed: bool
    reason: str
    policy: str

    def as_dict(self) -> dict[str, Any]:
        return {"allowed": self.allowed, "reason": self.reason, "policy": self.policy}


def user_can_access_phase2_evidence(*, user, business, record: ZatcaDocumentRecord | None = None) -> EvidenceAccessDecision:
    if user is None or not getattr(user, "is_authenticated", False):
        return EvidenceAccessDecision(False, "Authentication is required.", "authenticated_business_owner_or_permission")

    if has_platform_tenant_access(user):
        return EvidenceAccessDecision(True, "Authorized platform operator access.", "platform_tenant_access")

    if business is not None and str(getattr(business, "owner_id", "")) == str(getattr(user, "id", "")):
        return EvidenceAccessDecision(True, "Business owner access.", "business_owner")

    if hasattr(user, "has_perm") and user.has_perm("zatca.download_zatca_evidence_pack"):
        return EvidenceAccessDecision(True, "User has ZATCA evidence permission.", "django_permission")

    return EvidenceAccessDecision(False, "You do not have permission to access ZATCA evidence for this business.", "authenticated_business_owner_or_permission")


def assert_phase2_evidence_access(*, user, business, record: ZatcaDocumentRecord | None = None) -> EvidenceAccessDecision:
    decision = user_can_access_phase2_evidence(user=user, business=business, record=record)
    if not decision.allowed:
        raise PermissionDenied(decision.reason)
    return decision


def _hash_text(value: str) -> str:
    return sha256_hex(str(value or "").encode("utf-8")) if value else ""


def select_official_xml_for_download(record: ZatcaDocumentRecord) -> tuple[str, str, str]:
    """Return official XML content, source label, and checksum.

    For B2B, the cleared XML is the customer-shareable official evidence. For
    B2C, the locally signed/stamped XML can be the issued customer evidence while
    reporting evidence is tracked separately.
    """
    if record is None:
        raise ValidationError({"zatca_xml": "ZATCA record is required."})

    document = getattr(record, "document", None)
    if document is None:
        raise ValidationError({"zatca_xml": "Linked document is required."})

    state = build_phase2_business_lifecycle(document, record=record)
    if not document_official_xml_allowed(document, record=record):
        raise ValidationError({
            "zatca_xml": state.blocking_reason or "Official XML is not available for this lifecycle state.",
            "business_status": state.business_status,
            "allowed_actions": [action.as_dict() for action in state.allowed_actions],
        })

    profile = str(getattr(record, "invoice_profile", "") or "").strip().lower()
    cleared_xml = str(getattr(record, "cleared_xml_content", "") or "").strip()
    signed_xml = str(getattr(record, "xml_content", "") or "").strip()

    if profile == ZatcaInvoiceProfile.STANDARD:
        if not cleared_xml:
            from apps.zatca.services.phase2.clearance_disabled import accepted_clearance_disabled_reporting
            if signed_xml and accepted_clearance_disabled_reporting(record):
                return signed_xml, "reported_signed_xml", _hash_text(signed_xml)
            raise ValidationError({"zatca_xml": "B2B official XML is available only after cleared XML evidence is stored."})
        return cleared_xml, "cleared_xml", _hash_text(cleared_xml)

    if cleared_xml:
        return cleared_xml, "cleared_xml", _hash_text(cleared_xml)
    if signed_xml:
        return signed_xml, "signed_xml", _hash_text(signed_xml)

    raise ValidationError({"zatca_xml": "Official XML content is not stored yet."})


def build_evidence_security_summary(record: ZatcaDocumentRecord | None) -> dict[str, Any]:
    if record is None:
        return {
            "available": False,
            "official_xml_available": False,
            "customer_pdf_evidence_available": False,
            "policy": "No ZATCA record is available yet.",
        }

    document = getattr(record, "document", None)
    state = build_phase2_business_lifecycle(document, record=record) if document is not None else None
    signed_xml = str(getattr(record, "xml_content", "") or "").strip()
    cleared_xml = str(getattr(record, "cleared_xml_content", "") or "").strip()
    official_xml_source = "none"
    official_xml_hash = ""
    try:
        _, official_xml_source, official_xml_hash = select_official_xml_for_download(record)
    except Exception:
        pass

    artifact = getattr(document, "current_artifact", None) if document is not None else None
    artifact_metadata = getattr(artifact, "metadata", None) or {}
    result_metadata = artifact_metadata.get("result_metadata") if isinstance(artifact_metadata, dict) else {}
    if not isinstance(result_metadata, dict):
        result_metadata = {}
    pdfa3_validation = result_metadata.get("pdfa3_validation") if isinstance(result_metadata, dict) else {}
    if not isinstance(pdfa3_validation, dict):
        pdfa3_validation = {}

    return {
        "available": bool(signed_xml or cleared_xml),
        "official_xml_available": bool(official_xml_hash),
        "official_xml_source": official_xml_source,
        "official_xml_sha256": official_xml_hash,
        "signed_xml_sha256": _hash_text(signed_xml),
        "cleared_xml_sha256": _hash_text(cleared_xml),
        "customer_pdf_evidence_available": bool(getattr(document, "current_artifact_id", None)) if document is not None else False,
        "customer_pdf_sha256": str(getattr(artifact, "checksum", "") or "") if artifact is not None else "",
        "customer_pdf_size_bytes": int(getattr(artifact, "size_bytes", 0) or 0) if artifact is not None else 0,
        "customer_pdf_label": result_metadata.get("zatca_pdf_output_label") or "",
        "pdfa3_claim_allowed": bool(result_metadata.get("pdfa3_claim_allowed")),
        "pdfa3_status": str(result_metadata.get("pdfa3_status") or ""),
        "pdfa3_validation": pdfa3_validation,
        "artifact_integrity": build_phase2_artifact_integrity_summary(record),
        "is_immutable": bool(getattr(record, "is_immutable", False)),
        "locked_at": record.locked_at.isoformat() if getattr(record, "locked_at", None) else None,
        "business_status": getattr(state, "business_status", "") if state is not None else "",
        "policy": "Official evidence is permission-checked, no-cache, audit-logged, immutable after submission/issue, and cannot be called PDF/A-3 unless external validation passed.",
    }


def record_phase2_evidence_access(*, actor=None, action: str, record: ZatcaDocumentRecord, request=None, payload=None):
    return log_phase2_audit_event(
        actor=actor,
        action=action,
        document=getattr(record, "document", None),
        record=record,
        payload={"evidence_access": True, **(payload or {})},
        request=request,
    )
