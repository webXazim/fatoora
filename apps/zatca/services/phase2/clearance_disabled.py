"""Verify the retained authority instruction before sharing reported B2B XML."""
from __future__ import annotations

from uuid import UUID

from apps.zatca.models import ZatcaSubmissionAttempt, ZatcaTransportExchange
from apps.zatca.services.phase2.rust_evidence import successful_rust_attempts
from apps.zatca.services.shared.helpers import sha256_hex


def accepted_clearance_disabled_reporting(record):
    if record is None or getattr(record, 'invoice_profile', '') != 'standard' or not getattr(record, 'integration_profile_id', None):
        return None
    profile = record.integration_profile
    xml_hash = sha256_hex(str(record.xml_content or '').encode('utf-8'))
    for attempt in successful_rust_attempts(business=record.business, profile=profile, action='reporting').filter(record=record).order_by('-completed_at'):
        source = (attempt.request_payload or {}).get('clearance_disabled_source')
        if not isinstance(source, dict) or attempt.request_hash != xml_hash:
            continue
        try:
            source_id, exchange_id = UUID(str(source.get('attempt_id', ''))), UUID(str(source.get('exchange_id', '')))
        except (ValueError, TypeError, AttributeError):
            continue
        original = ZatcaSubmissionAttempt.objects.filter(
            id=source_id, record=record, business_id=record.business_id, action='clearance',
            transport_executor='rust', queue_name=profile.environment, http_status_code=303,
            request_hash=attempt.request_hash,
            metadata__clearance_disabled_reporting_attempt_id=str(attempt.id),
        ).first()
        if original and ZatcaTransportExchange.objects.filter(
            id=exchange_id, submission_attempt=original, engine_job_id=original.engine_job_id,
            action='clearance', environment=profile.environment, request_hash=attempt.request_hash,
            http_status_code=303, state='failed', completed_at__isnull=False,
        ).exists():
            return attempt
    return None
