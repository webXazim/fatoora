from __future__ import annotations

import base64
from rest_framework.exceptions import ValidationError

from apps.zatca.services.shared.helpers import money, normalize_text
from apps.zatca.services.shared.payloads import CanonicalInvoicePayload


def _tlv(tag: int, value: str | bytes) -> bytes:
    encoded = value if isinstance(value, bytes) else normalize_text(value).encode("utf-8")
    if len(encoded) > 255:
        raise ValidationError({'zatca': f'QR TLV field {tag} exceeds the 1-byte length limit ({len(encoded)} bytes).'})
    return bytes([tag, len(encoded)]) + encoded


def _base64_value_bytes(value: str) -> bytes | str:
    normalized = normalize_text(value)
    if not normalized:
        return ''
    try:
        return base64.b64decode(normalized, validate=True)
    except Exception:
        return normalized


def _party_get(payload_party, key: str, default=''):
    if payload_party is None:
        return default
    if isinstance(payload_party, dict):
        return payload_party.get(key, default)
    return getattr(payload_party, key, default)


def build_phase2_qr_base64(payload: CanonicalInvoicePayload, *, security_metadata: dict, profile=None) -> str:
    """Builds a Phase 2 QR payload.

    Tags 1-5 are the base invoice values. Tags 6-9 are included when signed metadata
    and certificate material are available, which is primarily relevant for simplified invoices.
    """
    seller_name = _party_get(payload.seller, 'legal_name') or _party_get(payload.seller, 'name')
    tlv_parts = [
        _tlv(1, seller_name),
        _tlv(2, _party_get(payload.seller, 'vat_number')),
        _tlv(3, payload.issue_datetime or payload.issue_date or ''),
        _tlv(4, str(money(payload.total_amount))),
        _tlv(5, str(money(payload.tax_amount))),
    ]

    invoice_hash_b64 = str(security_metadata.get('invoice_hash_sha256_base64') or '').strip()
    signature_b64 = str(security_metadata.get('signature_value_base64') or '').strip()
    public_key_b64 = str(security_metadata.get('public_key_base64') or '').strip()
    technical_ca_sig_b64 = str(security_metadata.get('certificate_signature_base64') or '').strip()

    if invoice_hash_b64:
        tlv_parts.append(_tlv(6, invoice_hash_b64))
    if signature_b64:
        tlv_parts.append(_tlv(7, signature_b64))
    if public_key_b64:
        tlv_parts.append(_tlv(8, _base64_value_bytes(public_key_b64)))
    if technical_ca_sig_b64:
        tlv_parts.append(_tlv(9, _base64_value_bytes(technical_ca_sig_b64)))

    return base64.b64encode(b''.join(tlv_parts)).decode('ascii')


def decode_phase2_qr_tlv(qr_base64: str) -> list[dict[str, str | int]]:
    """Decode the local ZATCA QR TLV payload for deterministic guardrail checks."""
    try:
        raw = base64.b64decode(str(qr_base64 or '').strip(), validate=True)
    except Exception as exc:
        raise ValidationError({'zatca': f'QR payload is not valid base64: {exc}'})
    items: list[dict[str, str | int]] = []
    cursor = 0
    while cursor < len(raw):
        if cursor + 2 > len(raw):
            raise ValidationError({'zatca': 'QR TLV payload is truncated before tag/length.'})
        tag = raw[cursor]
        length = raw[cursor + 1]
        cursor += 2
        value = raw[cursor:cursor + length]
        if len(value) != length:
            raise ValidationError({'zatca': f'QR TLV tag {tag} is truncated.'})
        cursor += length
        try:
            decoded_value = value.decode('utf-8')
        except Exception:
            decoded_value = base64.b64encode(value).decode('ascii')
        items.append({'tag': tag, 'length': length, 'value': decoded_value})
    return items


def validate_phase2_qr_base64(qr_base64: str, *, require_signed_tags: bool = True) -> dict:
    errors: list[str] = []
    warnings: list[str] = []
    try:
        items = decode_phase2_qr_tlv(qr_base64)
    except ValidationError as exc:
        detail = getattr(exc, 'detail', exc)
        return {'ok': False, 'status': 'failed', 'errors': [str(detail)], 'warnings': [], 'tags': []}

    tags = [int(item['tag']) for item in items]
    required = {1, 2, 3, 4, 5}
    signed_required = {6, 7, 8} if require_signed_tags else set()
    for tag in sorted(required | signed_required):
        if tag not in tags:
            errors.append(f'QR TLV tag {tag} is missing.')
    if tags != sorted(tags):
        warnings.append('QR TLV tags are not in ascending order.')
    if len(tags) != len(set(tags)):
        errors.append('QR TLV payload has duplicate tags.')
    for item in items:
        if not str(item.get('value') or '').strip():
            errors.append(f"QR TLV tag {item.get('tag')} has an empty value.")
    if require_signed_tags and 9 not in tags:
        warnings.append('QR TLV tag 9 is missing; this may be accepted only for certificate types that do not expose a separate CA signature requirement.')

    return {
        'ok': not errors,
        'status': 'passed' if not errors else 'failed',
        'errors': errors,
        'warnings': warnings,
        'tags': [{'tag': item['tag'], 'length': item['length']} for item in items],
    }
