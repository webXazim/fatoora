from __future__ import annotations

from dataclasses import asdict, is_dataclass

from rest_framework.exceptions import ValidationError

from apps.documents.models import Document
from apps.zatca.enums import ZatcaEnvironment, ZatcaTransportMode
from apps.zatca.services.phase1.orchestration import ensure_phase1_record
from apps.zatca.services.phase2.document_boundary import validate_document_profile_boundary
from apps.zatca.services.phase2.chain import get_previous_invoice_chain
from apps.zatca.services.phase2.config import is_phase2_production_runtime
from apps.zatca.services.phase2.onboarding import ensure_active_phase2_profile, refresh_profile_certificate_metadata
from apps.zatca.services.phase2.qr import build_phase2_qr_base64
from apps.zatca.services.phase2.signing_validation import validate_document_signing_guardrails
from apps.zatca.services.phase2.sdk import run_sdk_signing, run_sdk_validation
from apps.zatca.services.phase2.security import build_xml_security_metadata
from apps.zatca.services.phase2.snapshot import ensure_zatca_document_snapshot
from apps.zatca.services.phase2.xml_builder import build_phase2_xml, replace_qr_document_reference
from apps.zatca.services.shared.payloads import CanonicalInvoicePayload


def _result_dict(result):
    if is_dataclass(result):
        return asdict(result)
    return {
        'ok': getattr(result, 'ok', False),
        'status': getattr(result, 'status', 'unknown'),
        'message': getattr(result, 'message', ''),
        'raw_output': getattr(result, 'raw_output', ''),
        'stage': getattr(result, 'stage', ''),
    }


def should_use_invoice_chain_for_sdk(*, profile=None, use_invoice_chain: bool | None = None) -> bool:
    if use_invoice_chain is not None:
        return bool(use_invoice_chain)
    if profile is None:
        return False
    return (
        is_phase2_production_runtime()
        and
        getattr(profile, 'environment', '') == ZatcaEnvironment.PRODUCTION
        and getattr(profile, 'transport_mode', '') == ZatcaTransportMode.LIVE
    )


def validate_document_with_sdk(*, document: Document, profile=None, stage: str = 'both', use_invoice_chain: bool | None = None):
    profile = profile or ensure_active_phase2_profile(business=document.business)
    validate_document_profile_boundary(document=document, profile=profile, action_label='SDK validation')
    ensure_zatca_document_snapshot(document=document, profile=profile, actor=None)
    record = ensure_phase1_record(document=document, actor=None, request=None, raise_on_invalid=False)
    canonical_payload = CanonicalInvoicePayload(**record.canonical_payload)
    use_chain = should_use_invoice_chain_for_sdk(
        profile=profile,
        use_invoice_chain=use_invoice_chain,
    )
    if use_chain:
        previous_hash, icv = get_previous_invoice_chain(business=document.business, profile=profile, exclude_record_id=record.id)
    else:
        previous_hash, icv = '', 1
    unsigned_xml = build_phase2_xml(
        canonical_payload,
        previous_invoice_hash=previous_hash,
        invoice_counter_value=icv,
        qr_base64=record.qr_code_base64 or '',
    )

    normalized_stage = (stage or 'both').strip().lower()
    if normalized_stage not in {'unsigned', 'signed', 'both'}:
        raise ValidationError({'stage': 'Stage must be one of unsigned, signed, or both.'})

    results = []
    unsigned_result = None
    signed_result = None
    signing_guardrails = None

    if normalized_stage in {'unsigned', 'both'}:
        unsigned_result = run_sdk_validation(unsigned_xml, stage='unsigned', profile=profile)
        results.append(unsigned_result)

    if normalized_stage in {'signed', 'both'}:
        refresh_profile_certificate_metadata(profile=profile)
        signing_guardrails = validate_document_signing_guardrails(
            document=document,
            profile=profile,
            use_invoice_chain=use_chain,
            include_xml=True,
        )
        if signing_guardrails.get('ok'):
            signed_xml = signing_guardrails.get('signed_xml_content') or ''
            sdk_signing = run_sdk_signing(unsigned_xml, profile=profile)
            if sdk_signing.ok:
                signed_xml = sdk_signing.signed_xml
            signed_result = run_sdk_validation(signed_xml, stage='signed', profile=profile)
            results.append(signed_result)

    ok = all(item.ok for item in results) if results else False
    if normalized_stage in {'signed', 'both'} and signing_guardrails and not signing_guardrails.get('ok'):
        ok = False
    return {
        'ok': ok,
        'stage': normalized_stage,
        'uses_invoice_chain': use_chain,
        'previous_invoice_hash': previous_hash,
        'invoice_counter_value': icv,
        'signing_guardrails': {k: v for k, v in (signing_guardrails or {}).items() if k != 'signed_xml_content'},
        'sdk_signing': {
            'ok': sdk_signing.ok,
            'status': sdk_signing.status,
            'message': sdk_signing.message,
            'raw_output': sdk_signing.raw_output,
        } if normalized_stage in {'signed', 'both'} and 'sdk_signing' in locals() else None,
        'unsigned': _result_dict(unsigned_result) if unsigned_result else None,
        'signed': _result_dict(signed_result) if signed_result else None,
        'results': [_result_dict(item) for item in results],
    }
