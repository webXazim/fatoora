from __future__ import annotations

import json
import zipfile
from dataclasses import dataclass, field
from io import BytesIO
from pathlib import Path
from typing import Any

from django.utils import timezone
from rest_framework.exceptions import ValidationError

from apps.zatca.models import ZatcaDocumentRecord
from apps.zatca.services.shared.helpers import serialize_json_safe, sha256_hex
from apps.zatca.services.phase2.audit import redact_sensitive_payload
from apps.zatca.services.phase2.evidence_policy import build_evidence_security_summary
from apps.zatca.services.phase2.storage import build_phase2_artifact_integrity_summary


@dataclass(slots=True)
class EvidenceFile:
    name: str
    content: bytes
    content_type: str = 'application/octet-stream'
    sha256: str = ''

    def as_manifest_item(self) -> dict[str, Any]:
        checksum = self.sha256 or sha256_hex(self.content)
        return {
            'name': self.name,
            'content_type': self.content_type,
            'size_bytes': len(self.content),
            'sha256': checksum,
        }


@dataclass(slots=True)
class EvidencePack:
    record: ZatcaDocumentRecord
    files: list[EvidenceFile] = field(default_factory=list)

    def manifest(self) -> dict[str, Any]:
        record = self.record
        document = getattr(record, 'document', None)
        attempts = list(getattr(record, 'submission_attempts', None).all() if hasattr(record, 'submission_attempts') else [])
        snapshot = None
        try:
            snapshot = document.zatca_snapshot if document is not None else None
        except Exception:
            snapshot = None
        return {
            'generated_at': timezone.now().isoformat(),
            'record': {
                'id': str(record.id),
                'document_id': str(record.document_id),
                'document_number': getattr(document, 'document_number', '') or '',
                'invoice_kind': record.invoice_kind,
                'invoice_profile': record.invoice_profile,
                'phase_level': record.phase_level,
                'compliance_status': record.compliance_status,
                'is_immutable': record.is_immutable,
                'locked_at': record.locked_at.isoformat() if record.locked_at else None,
                'invoice_counter_value': record.invoice_counter_value,
                'previous_invoice_hash': record.previous_invoice_hash,
                'xml_hash': record.xml_hash,
                'official_xml_hash': record.official_xml_hash,
                'last_submission_reference': record.last_submission_reference,
                'sdk_validation_status': record.sdk_validation_status,
                'sdk_validated_at': record.sdk_validated_at.isoformat() if record.sdk_validated_at else None,
                'integration_profile_id': str(record.integration_profile_id or ''),
            },
            'frozen_snapshot': {
                'id': str(getattr(snapshot, 'id', '') or ''),
                'environment': getattr(snapshot, 'environment', '') or '',
                'document_mode': getattr(snapshot, 'document_mode', '') or '',
                'frozen_document_number': getattr(snapshot, 'frozen_document_number', '') or '',
                'frozen_source_document_number': getattr(snapshot, 'frozen_source_document_number', '') or '',
                'snapshot_hash': getattr(snapshot, 'snapshot_hash', '') or '',
                'canonical_payload_hash': getattr(snapshot, 'canonical_payload_hash', '') or '',
                'source_payload_hash': getattr(snapshot, 'source_payload_hash', '') or '',
                'frozen_at': snapshot.frozen_at.isoformat() if getattr(snapshot, 'frozen_at', None) else None,
            } if snapshot is not None else None,
            'attempts': [
                {
                    'id': str(attempt.id),
                    'action': attempt.action,
                    'status': attempt.status,
                    'http_status_code': attempt.http_status_code,
                    'external_reference': attempt.external_reference,
                    'submitted_at': attempt.submitted_at.isoformat() if attempt.submitted_at else None,
                    'completed_at': attempt.completed_at.isoformat() if attempt.completed_at else None,
                    'request_hash': attempt.request_hash,
                    'response_hash': attempt.response_hash,
                    'error_message': attempt.error_message,
                }
                for attempt in attempts
            ],
            'files': [file.as_manifest_item() for file in self.files],
            'security': build_evidence_security_summary(record),
            'artifact_integrity': build_phase2_artifact_integrity_summary(record),
            'pdf_policy': {
                'pdfa3_claim_requires_external_validation': True,
                'fallback_customer_label': 'PDF with embedded ZATCA XML',
                'do_not_claim_pdfa3_when_unvalidated': True,
            },
            'archive_rules': {
                'submitted_records_are_immutable': True,
                'source_of_truth': 'B2B cleared XML after clearance; B2C signed/stamped XML at issue plus reporting evidence',
                'delete_policy': 'do not hard-delete submitted ZATCA records; void/cancel/archive through business lifecycle',
            },
        }

    def zip_bytes(self) -> bytes:
        buffer = BytesIO()
        with zipfile.ZipFile(buffer, 'w', compression=zipfile.ZIP_DEFLATED) as zf:
            manifest = self.manifest()
            zf.writestr('manifest.json', json.dumps(serialize_json_safe(manifest), indent=2, ensure_ascii=False))
            for file in self.files:
                zf.writestr(file.name, file.content)
        return buffer.getvalue()


def _safe_name(value: str, fallback: str) -> str:
    raw = ''.join(ch if ch.isalnum() or ch in {'-', '_', '.'} else '-' for ch in str(value or '').strip())
    return raw.strip('-') or fallback


def _append_text_file(files: list[EvidenceFile], name: str, content: str, content_type: str = 'text/plain; charset=utf-8') -> None:
    if content in (None, ''):
        return
    payload = str(content).encode('utf-8')
    files.append(EvidenceFile(name=name, content=payload, content_type=content_type, sha256=sha256_hex(payload)))


def build_zatca_evidence_pack(record: ZatcaDocumentRecord) -> EvidencePack:
    if record is None:
        raise ValidationError({'record': 'ZATCA record is required.'})
    files: list[EvidenceFile] = []
    number = _safe_name(getattr(getattr(record, 'document', None), 'document_number', ''), str(record.id))

    _append_text_file(files, f'{number}/canonical-payload.json', json.dumps(serialize_json_safe(record.canonical_payload), indent=2, ensure_ascii=False), 'application/json')
    try:
        snapshot = record.document.zatca_snapshot
    except Exception:
        snapshot = None
    if snapshot is not None:
        _append_text_file(files, f'{number}/frozen-snapshot.json', json.dumps(serialize_json_safe({
            'id': snapshot.id,
            'environment': snapshot.environment,
            'document_mode': snapshot.document_mode,
            'invoice_kind': snapshot.invoice_kind,
            'invoice_profile': snapshot.invoice_profile,
            'frozen_document_number': snapshot.frozen_document_number,
            'frozen_source_document_number': snapshot.frozen_source_document_number,
            'frozen_canonical_payload': snapshot.frozen_canonical_payload,
            'snapshot_hash': snapshot.snapshot_hash,
            'canonical_payload_hash': snapshot.canonical_payload_hash,
            'source_payload_hash': snapshot.source_payload_hash,
            'frozen_at': snapshot.frozen_at,
        }), indent=2, ensure_ascii=False), 'application/json')
    _append_text_file(files, f'{number}/validation-errors.json', json.dumps(serialize_json_safe(record.validation_errors), indent=2, ensure_ascii=False), 'application/json')
    _append_text_file(files, f'{number}/signed.xml', record.xml_content or '', 'application/xml')
    _append_text_file(files, f'{number}/cleared.xml', record.cleared_xml_content or '', 'application/xml')
    _append_text_file(
        files,
        f'{number}/artifact-integrity.json',
        json.dumps(serialize_json_safe(build_phase2_artifact_integrity_summary(record)), indent=2, ensure_ascii=False),
        'application/json',
    )

    attempts = record.submission_attempts.all().order_by('created_at')
    for attempt in attempts:
        attempt_name = f'{number}/attempts/{attempt.created_at:%Y%m%d%H%M%S}-{attempt.action}-{attempt.status}'
        _append_text_file(files, f'{attempt_name}-request.json', json.dumps(serialize_json_safe(redact_sensitive_payload(attempt.request_payload)), indent=2, ensure_ascii=False), 'application/json')
        _append_text_file(files, f'{attempt_name}-response.json', json.dumps(serialize_json_safe(redact_sensitive_payload(attempt.response_payload)), indent=2, ensure_ascii=False), 'application/json')
        if attempt.error_message:
            _append_text_file(files, f'{attempt_name}-error.txt', attempt.error_message)

    return EvidencePack(record=record, files=files)


def build_zatca_evidence_manifest(record: ZatcaDocumentRecord) -> dict[str, Any]:
    pack = build_zatca_evidence_pack(record)
    return pack.manifest()


def evidence_pack_filename(record: ZatcaDocumentRecord) -> str:
    document_number = _safe_name(getattr(getattr(record, 'document', None), 'document_number', ''), str(record.id))
    return f'zatca-evidence-{document_number}.zip'
