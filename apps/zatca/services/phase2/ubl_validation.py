from __future__ import annotations

import hashlib
from dataclasses import asdict, dataclass
from typing import Any

from apps.documents.models import Document
from apps.zatca.services.phase1.orchestration import ensure_phase1_record
from apps.zatca.services.phase2.document_boundary import validate_document_profile_boundary
from apps.zatca.services.phase2.chain import get_previous_invoice_chain
from apps.zatca.services.phase2.compliance import validate_phase2_payload
from apps.zatca.services.phase2.security import canonicalize_for_invoice_hash
from apps.zatca.services.phase2.ubl21 import ubl_profile_payload
from apps.zatca.services.phase2.xml_builder import build_phase2_xml
from apps.zatca.services.phase2.xml_standard import validate_zatca_xml_structure
from apps.zatca.services.shared.payloads import CanonicalInvoicePayload


@dataclass(frozen=True, slots=True)
class UblXmlValidationResult:
    ok: bool
    status: str
    message: str
    xml_content: str
    payload_errors: dict[str, list[str]]
    structure_errors: list[str]
    invoice_hash: str
    invoice_counter_value: int
    previous_invoice_hash: str
    ubl_profile: dict[str, Any]

    def as_dict(self, *, include_xml: bool = False) -> dict[str, Any]:
        data = asdict(self)
        if not include_xml:
            data.pop('xml_content', None)
        data['xml_size_bytes'] = len(self.xml_content.encode('utf-8'))
        return data


def validate_payload_ubl_xml(
    payload: CanonicalInvoicePayload,
    *,
    previous_invoice_hash: str = '',
    invoice_counter_value: int = 1,
    qr_base64: str = '',
) -> UblXmlValidationResult:
    xml_content = build_phase2_xml(
        payload,
        previous_invoice_hash=previous_invoice_hash,
        invoice_counter_value=invoice_counter_value,
        qr_base64=qr_base64,
    )
    payload_errors = validate_phase2_payload(payload)
    structure_errors = validate_zatca_xml_structure(xml_content, invoice_profile=payload.invoice_profile)
    ok = not payload_errors and not structure_errors
    return UblXmlValidationResult(
        ok=ok,
        status='passed' if ok else 'failed',
        message='UBL 2.1 XML local guardrails passed.' if ok else 'UBL 2.1 XML local guardrails failed.',
        xml_content=xml_content,
        payload_errors=payload_errors,
        structure_errors=structure_errors,
        invoice_hash=hashlib.sha256(canonicalize_for_invoice_hash(xml_content)).hexdigest(),
        invoice_counter_value=invoice_counter_value,
        previous_invoice_hash=previous_invoice_hash,
        ubl_profile=ubl_profile_payload(),
    )


def validate_document_ubl_xml(
    *,
    document: Document,
    profile=None,
    use_invoice_chain: bool = False,
    include_xml: bool = False,
) -> dict[str, Any]:
    if profile is not None:
        validate_document_profile_boundary(document=document, profile=profile, action_label='UBL 2.1 XML guardrails')
    record = ensure_phase1_record(document=document, actor=None, request=None, raise_on_invalid=False)
    payload = CanonicalInvoicePayload(**record.canonical_payload)
    if use_invoice_chain:
        previous_hash, icv = get_previous_invoice_chain(business=document.business, profile=profile, exclude_record_id=record.id)
    else:
        previous_hash, icv = '', 1
    result = validate_payload_ubl_xml(
        payload,
        previous_invoice_hash=previous_hash,
        invoice_counter_value=icv,
        qr_base64=record.qr_code_base64 or '',
    )
    data = result.as_dict(include_xml=include_xml)
    data.update({
        'record_id': str(record.id),
        'document_id': str(document.id),
        'document_number': payload.document_number,
        'invoice_kind': payload.invoice_kind,
        'invoice_profile': payload.invoice_profile,
    })
    return data
