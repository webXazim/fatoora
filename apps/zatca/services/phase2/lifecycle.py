from __future__ import annotations

import base64
from datetime import datetime, time, timedelta
from typing import Any

from django.utils import timezone

from apps.documents.enums import DocumentStatus

from apps.zatca.enums import ZatcaComplianceStatus, ZatcaSubmissionStatus
from apps.zatca.services.phase2.reporting_queue import REPORTING_MAX_AUTO_ATTEMPTS, build_reporting_queue_state
from apps.zatca.models import ZatcaReportingJob
from apps.zatca.services.phase2.storage import persist_xml_artifact
from apps.zatca.services.shared.helpers import sha256_hex


_CLEARED_XML_KEYS = (
    'clearedInvoice',
    'cleared_invoice',
    'clearedInvoiceXml',
    'cleared_invoice_xml',
    'invoice',
)


def extract_cleared_xml_from_response(payload: dict[str, Any] | None) -> str:
    payload = payload or {}
    for key in _CLEARED_XML_KEYS:
        value = payload.get(key)
        if not value:
            continue
        text = str(value).strip()
        if text.startswith('<?xml') or '<Invoice' in text:
            return text
        try:
            decoded = base64.b64decode(text, validate=True).decode('utf-8')
        except Exception:
            decoded = ''
        if decoded.startswith('<?xml') or '<Invoice' in decoded:
            return decoded
    return ''


def persist_official_clearance_xml(*, record, xml_content: str) -> None:
    if not xml_content:
        return
    record.cleared_xml_content = xml_content
    record.cleared_xml_artifact_path = persist_xml_artifact(
        business=record.business,
        record=record,
        xml_content=xml_content,
        kind='cleared',
    )
    record.xml_content = xml_content
    record.xml_artifact_path = record.cleared_xml_artifact_path
    record.official_xml_hash = sha256_hex(xml_content)


def lock_phase2_record(*, record, status: str | None = None) -> None:
    if status:
        record.compliance_status = status
    record.is_immutable = True
    record.locked_at = record.locked_at or timezone.now()

    document = getattr(record, 'document', None)
    if document is not None:
        update_fields = []
        if not getattr(document, 'is_locked', False):
            document.is_locked = True
            update_fields.append('is_locked')
        if status and str(status) == str(getattr(record, 'compliance_status', status)) and status == 'phase2_accepted':
            if getattr(document, 'status', '') == DocumentStatus.DRAFT:
                document.status = DocumentStatus.ISSUED
                update_fields.append('status')
            if getattr(document, 'issued_at', None) is None:
                document.issued_at = timezone.now()
                update_fields.append('issued_at')
        if update_fields:
            document.save(update_fields=[*update_fields, 'updated_at'])


def _parse_issue_datetime(record) -> datetime | None:
    payload = getattr(record, 'canonical_payload', None) or {}
    raw = str(payload.get('issue_datetime') or '').strip()
    if raw:
        try:
            value = datetime.fromisoformat(raw.replace('Z', '+00:00'))
            return value if timezone.is_aware(value) else timezone.make_aware(value, timezone.get_current_timezone())
        except Exception:
            pass
    raw_date = str(payload.get('issue_date') or '').strip()
    if raw_date:
        try:
            value = datetime.combine(datetime.fromisoformat(raw_date[:10]).date(), time.min)
            return timezone.make_aware(value, timezone.get_current_timezone())
        except Exception:
            pass
    return None


def ensure_reporting_job(*, record, attempt=None) -> ZatcaReportingJob:
    issued_at = _parse_issue_datetime(record) or timezone.now()
    first_due_at = issued_at + timedelta(hours=24)
    job, _created = ZatcaReportingJob.objects.get_or_create(
        business=record.business,
        record=record,
        defaults={
            'first_due_at': first_due_at,
            'next_attempt_at': timezone.now(),
            'status': ZatcaSubmissionStatus.PENDING,
            'metadata': {'sla_hours': 24},
        },
    )
    if job.first_due_at is None:
        job.first_due_at = first_due_at
    if attempt is not None:
        job.last_attempt = attempt
        job.attempt_count = int(job.attempt_count or 0) + 1
        job.status = attempt.status
        job.last_error = attempt.remote_message or attempt.error_message
        metadata = dict(job.metadata or {})
        metadata['last_transport'] = {
            'attempt_id': str(attempt.id),
            'remote_status': attempt.remote_status,
            'remote_error_code': attempt.remote_error_code,
            'remote_severity': attempt.remote_severity,
            'is_retryable': attempt.is_retryable,
            'next_retry_at': attempt.next_retry_at.isoformat() if attempt.next_retry_at else None,
        }
        job.metadata = metadata
        if attempt.status == ZatcaSubmissionStatus.FAILED:
            if attempt.is_retryable and job.attempt_count < REPORTING_MAX_AUTO_ATTEMPTS:
                job.next_attempt_at = attempt.next_retry_at or timezone.now()
            else:
                job.next_attempt_at = None
        elif attempt.status == ZatcaSubmissionStatus.REJECTED:
            job.next_attempt_at = None
        elif attempt.status == ZatcaSubmissionStatus.SKIPPED:
            job.next_attempt_at = None
        elif attempt.status == ZatcaSubmissionStatus.SUCCEEDED:
            job.next_attempt_at = None
        queue_state = build_reporting_queue_state(job).as_dict()
        metadata['business_queue_state'] = queue_state
        job.metadata = metadata
    else:
        metadata = dict(job.metadata or {})
        metadata['business_queue_state'] = build_reporting_queue_state(job).as_dict()
        job.metadata = metadata
    job.save(update_fields=['first_due_at', 'next_attempt_at', 'last_attempt', 'attempt_count', 'status', 'last_error', 'metadata', 'updated_at'] if attempt is not None else ['first_due_at', 'metadata', 'updated_at'])
    return job


def apply_submission_result_to_record(*, record, attempt, accepted_message: str, rejected_message: str) -> None:
    if attempt.status == ZatcaSubmissionStatus.SUCCEEDED:
        lock_phase2_record(record=record, status=ZatcaComplianceStatus.PHASE2_ACCEPTED)
        record.last_compliance_message = accepted_message
    elif attempt.status == ZatcaSubmissionStatus.REJECTED:
        lock_phase2_record(record=record, status=ZatcaComplianceStatus.PHASE2_REJECTED)
        record.last_compliance_message = rejected_message
    elif attempt.status == ZatcaSubmissionStatus.FAILED:
        lock_phase2_record(record=record, status=ZatcaComplianceStatus.PHASE2_FAILED)
        record.last_compliance_message = rejected_message
    else:
        record.compliance_status = ZatcaComplianceStatus.PHASE2_PENDING
    record.last_submission_reference = attempt.external_reference
    record.phase2_synced_at = timezone.now()
