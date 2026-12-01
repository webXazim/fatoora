from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any

from apps.documents.models import Document
from apps.zatca.services.phase1.orchestration import ensure_phase1_record
from apps.zatca.services.phase2.document_boundary import validate_document_profile_boundary
from apps.zatca.services.phase2.chain import get_previous_invoice_chain
from apps.zatca.services.phase2.compliance import validate_phase2_payload
from apps.zatca.services.phase2.onboarding import refresh_profile_certificate_metadata
from apps.zatca.services.phase2.qr import build_phase2_qr_base64, validate_phase2_qr_base64
from apps.zatca.services.phase2.security import (
    build_xml_security_metadata,
    load_signing_material,
    signing_key_profile,
    signing_material_matches,
    validate_signed_xml_security_structure,
)
from apps.zatca.services.phase2.xml_builder import build_phase2_xml, replace_qr_document_reference
from apps.zatca.services.phase2.xml_standard import validate_zatca_xml_structure
from apps.zatca.services.shared.payloads import CanonicalInvoicePayload


@dataclass(frozen=True, slots=True)
class SigningGuardrailResult:
    ok: bool
    status: str
    message: str
    unsigned_xml_size_bytes: int
    signed_xml_size_bytes: int
    payload_errors: dict[str, list[str]]
    unsigned_structure_errors: list[str]
    signed_structure_errors: list[str]
    security_errors: list[str]
    security_warnings: list[str]
    qr_errors: list[str]
    qr_warnings: list[str]
    invoice_hash_base64: str
    invoice_hash_hex: str
    signed_xml_hash_base64: str
    signed_xml_hash_hex: str
    invoice_counter_value: int
    previous_invoice_hash: str
    signing_material: dict[str, Any]
    security_summary: dict[str, Any]
    qr_summary: dict[str, Any]
    signed_xml_content: str = ''

    def as_dict(self, *, include_xml: bool = False) -> dict[str, Any]:
        data = asdict(self)
        if not include_xml:
            data.pop('signed_xml_content', None)
        return data


def _fail_result(
    *,
    message: str,
    payload_errors: dict[str, list[str]] | None = None,
    unsigned_structure_errors: list[str] | None = None,
    security_errors: list[str] | None = None,
    security_warnings: list[str] | None = None,
    signing_material: dict[str, Any] | None = None,
) -> SigningGuardrailResult:
    return SigningGuardrailResult(
        ok=False,
        status='failed',
        message=message,
        unsigned_xml_size_bytes=0,
        signed_xml_size_bytes=0,
        payload_errors=payload_errors or {},
        unsigned_structure_errors=unsigned_structure_errors or [],
        signed_structure_errors=[],
        security_errors=security_errors or [],
        security_warnings=security_warnings or [],
        qr_errors=[],
        qr_warnings=[],
        invoice_hash_base64='',
        invoice_hash_hex='',
        signed_xml_hash_base64='',
        signed_xml_hash_hex='',
        invoice_counter_value=0,
        previous_invoice_hash='',
        signing_material=signing_material or {},
        security_summary={},
        qr_summary={},
    )


def validate_payload_signing_guardrails(
    payload: CanonicalInvoicePayload,
    *,
    profile,
    previous_invoice_hash: str = '',
    invoice_counter_value: int = 1,
    include_xml: bool = False,
) -> SigningGuardrailResult:
    """Build and locally validate the signed XML security/QR layer before SDK/API tests.

    This is a deterministic application-side gate. It does not claim official ZATCA
    acceptance, but it catches missing signing material, certificate/key mismatch,
    broken ds:Reference digests, missing QR signed tags, and malformed UBL/XAdES
    scaffolding before a developer starts official SDK/sandbox testing.
    """
    payload_errors = validate_phase2_payload(payload)
    if payload_errors:
        return _fail_result(
            message='Payload validation failed before signing guardrails.',
            payload_errors=payload_errors,
        )

    unsigned_xml = build_phase2_xml(
        payload,
        previous_invoice_hash=previous_invoice_hash,
        invoice_counter_value=invoice_counter_value,
        qr_base64='',
    )
    unsigned_structure_errors = validate_zatca_xml_structure(unsigned_xml, invoice_profile=payload.invoice_profile)
    if unsigned_structure_errors:
        return _fail_result(
            message='Unsigned UBL XML structure failed before signing guardrails.',
            unsigned_structure_errors=unsigned_structure_errors,
        )

    refresh_profile_certificate_metadata(profile=profile)
    material = load_signing_material(profile)
    material_profile = signing_key_profile(material)
    if material.certificate is None or material.private_key is None:
        return _fail_result(
            message='Signing material is incomplete.',
            security_errors=['Certificate and private key must be loadable before signing guardrails can pass.'],
            signing_material=material_profile,
        )
    if not signing_material_matches(material):
        return _fail_result(
            message='Signing material mismatch.',
            security_errors=['Loaded certificate and private key do not match.'],
            signing_material=material_profile,
        )

    security_metadata = build_xml_security_metadata(
        unsigned_xml,
        profile=profile,
        previous_invoice_hash=previous_invoice_hash,
        invoice_counter_value=invoice_counter_value,
    )
    if not security_metadata.get('is_signed'):
        return _fail_result(
            message='Signed XML could not be generated from the configured certificate/private key.',
            security_errors=['build_xml_security_metadata returned is_signed=false.'],
            signing_material=material_profile,
        )

    qr_base64 = build_phase2_qr_base64(payload, security_metadata=security_metadata, profile=profile)
    signed_xml = replace_qr_document_reference(str(security_metadata.get('signed_xml_content') or ''), qr_base64)
    signed_structure_errors = validate_zatca_xml_structure(signed_xml, invoice_profile=payload.invoice_profile)
    security_summary = validate_signed_xml_security_structure(
        signed_xml,
        expected_invoice_hash_base64=str(security_metadata.get('invoice_hash_sha256_base64') or ''),
        require_qr=True,
    )
    qr_summary = validate_phase2_qr_base64(qr_base64, require_signed_tags=True)

    security_errors = list(security_summary.get('errors') or [])
    security_warnings = list(security_summary.get('warnings') or [])
    qr_errors = list(qr_summary.get('errors') or [])
    qr_warnings = list(qr_summary.get('warnings') or [])

    if not material_profile.get('is_ec'):
        security_warnings.append('Signing material is not EC based; use ZATCA-issued EC certificate/private key before production cutover.')

    ok = not signed_structure_errors and not security_errors and not qr_errors
    return SigningGuardrailResult(
        ok=ok,
        status='passed' if ok else 'failed',
        message='Signed XML, XAdES references, invoice hash, and QR guardrails passed.' if ok else 'Signing/QR guardrails failed before SDK validation.',
        unsigned_xml_size_bytes=len(unsigned_xml.encode('utf-8')),
        signed_xml_size_bytes=len(signed_xml.encode('utf-8')),
        payload_errors={},
        unsigned_structure_errors=[],
        signed_structure_errors=signed_structure_errors,
        security_errors=security_errors,
        security_warnings=security_warnings,
        qr_errors=qr_errors,
        qr_warnings=qr_warnings,
        invoice_hash_base64=str(security_metadata.get('invoice_hash_sha256_base64') or ''),
        invoice_hash_hex=str(security_metadata.get('invoice_hash_sha256_hex') or ''),
        signed_xml_hash_base64=str(security_metadata.get('signed_xml_hash_sha256_base64') or ''),
        signed_xml_hash_hex=str(security_metadata.get('signed_xml_hash_sha256_hex') or ''),
        invoice_counter_value=int(invoice_counter_value or 0),
        previous_invoice_hash=str(previous_invoice_hash or ''),
        signing_material=material_profile,
        security_summary=security_summary,
        qr_summary=qr_summary,
        signed_xml_content=signed_xml if include_xml else '',
    )


def validate_document_signing_guardrails(
    *,
    document: Document,
    profile,
    use_invoice_chain: bool = False,
    include_xml: bool = False,
) -> dict[str, Any]:
    validate_document_profile_boundary(document=document, profile=profile, action_label='Signing/QR guardrails')
    record = ensure_phase1_record(document=document, actor=None, request=None, raise_on_invalid=False)
    payload = CanonicalInvoicePayload(**record.canonical_payload)
    if use_invoice_chain:
        previous_hash, icv = get_previous_invoice_chain(business=document.business, profile=profile, exclude_record_id=record.id)
    else:
        previous_hash, icv = '', 1
    result = validate_payload_signing_guardrails(
        payload,
        profile=profile,
        previous_invoice_hash=previous_hash,
        invoice_counter_value=icv,
        include_xml=include_xml,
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
