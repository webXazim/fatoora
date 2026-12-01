from __future__ import annotations

from dataclasses import dataclass

from apps.zatca.constants import SIMPLIFIED_PROFILE_HINTS, STANDARD_PROFILE_HINTS, SUPPORTED_TAX_DOCUMENT_CODES
from apps.zatca.enums import ZatcaInvoiceKind, ZatcaInvoiceProfile
from apps.zatca.services.shared.helpers import ensure_dict, normalize_code, normalize_text, safe_getattr


@dataclass(slots=True)
class ZatcaClassification:
    is_applicable: bool
    invoice_kind: str | None = None
    invoice_profile: str | None = None
    reason: str = ""


def _detect_profile(document, payload: dict) -> str:
    explicit_profile = normalize_code(payload.get("invoice_profile") or payload.get("profile"))
    explicit_lane = normalize_code(payload.get("phase2_lane") or payload.get("lane"))
    if explicit_profile in STANDARD_PROFILE_HINTS:
        return ZatcaInvoiceProfile.STANDARD
    if explicit_profile in SIMPLIFIED_PROFILE_HINTS:
        return ZatcaInvoiceProfile.SIMPLIFIED

    if explicit_lane in {"b2c", "reporting", "simplified"}:
        return ZatcaInvoiceProfile.SIMPLIFIED
    if explicit_lane in {"b2b", "clearance", "standard"}:
        return ZatcaInvoiceProfile.STANDARD

    if payload.get("is_simplified") is True:
        return ZatcaInvoiceProfile.SIMPLIFIED
    if payload.get("is_standard") is True:
        return ZatcaInvoiceProfile.STANDARD

    buyer_party = getattr(document, "buyer_party", None)
    buyer_vat = normalize_text(
        payload.get("buyer_vat_number")
        or safe_getattr(buyer_party, "vat_number")
        or ensure_dict(payload.get("buyer")).get("vat_number")
    )
    return ZatcaInvoiceProfile.STANDARD if buyer_vat else ZatcaInvoiceProfile.SIMPLIFIED


def classify_document_for_zatca(document) -> ZatcaClassification:
    payload = ensure_dict(getattr(document, "normalized_payload", None) or getattr(document, "input_payload", None))
    document_code = normalize_code(safe_getattr(getattr(document, "definition", None), "code"))

    if document_code not in SUPPORTED_TAX_DOCUMENT_CODES:
        return ZatcaClassification(
            is_applicable=False,
            reason=f"Document code '{document_code}' is not ZATCA applicable.",
        )

    kind_map = {
        "vat_invoice": ZatcaInvoiceKind.INVOICE,
        "credit_note": ZatcaInvoiceKind.CREDIT_NOTE,
        "debit_note": ZatcaInvoiceKind.DEBIT_NOTE,
    }
    return ZatcaClassification(
        is_applicable=True,
        invoice_kind=kind_map[document_code],
        invoice_profile=_detect_profile(document, payload),
    )
