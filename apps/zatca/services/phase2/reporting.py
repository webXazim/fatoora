from __future__ import annotations

from django.utils import timezone
from requests.exceptions import RequestException
from rest_framework.exceptions import ValidationError

from apps.zatca.enums import ZatcaComplianceStatus, ZatcaSubmissionAction, ZatcaSubmissionStatus, ZatcaTransportMode
from apps.zatca.models import ZatcaSubmissionAttempt
from apps.zatca.services.phase2.production_submit import queue_name_for_profile
from apps.zatca.services.phase2.lifecycle import apply_submission_result_to_record, ensure_reporting_job, lock_phase2_record
from apps.zatca.services.phase2.transport import send_phase2_submission
from apps.zatca.services.phase2.transport_hardening import (
    classify_transport_response,
    save_transport_attempt_response,
    save_transport_exception,
)
from apps.zatca.services.shared.helpers import serialize_json_safe, sha256_hex


def _create_reporting_attempt(*, profile, record, xml_content: str, security_metadata: dict, actor=None, job=None) -> ZatcaSubmissionAttempt:
    return ZatcaSubmissionAttempt.objects.create(
        business=record.business,
        record=record,
        action=ZatcaSubmissionAction.REPORTING,
        status=ZatcaSubmissionStatus.PROCESSING,
        queue_name=queue_name_for_profile(profile),
        request_payload=serialize_json_safe({
            'xml_content': xml_content,
            'security_metadata': security_metadata,
            'environment': profile.environment,
            'transport_mode': profile.transport_mode,
            'reporting_due_at': job.first_due_at.isoformat() if job and job.first_due_at else None,
            'submission_contract': {
                'action': 'reporting',
                'zatca_sla_hours': 24,
            },
        }),
        request_hash=sha256_hex(xml_content),
        submitted_at=timezone.now(),
        created_by=actor,
        metadata={
            'invoice_counter_value': security_metadata.get('invoice_counter_value', 0),
            'previous_invoice_hash': security_metadata.get('previous_invoice_hash_sha256_hex', ''),
            'reporting_due_at': job.first_due_at.isoformat() if job and job.first_due_at else None,
            'zatca_sla_hours': 24,
            'zatca_transport_hardened': True,
            'queue_name': queue_name_for_profile(profile),
        },
    )


def _record_reporting_failure(*, record, attempt: ZatcaSubmissionAttempt, action_name: str) -> ZatcaSubmissionAttempt:
    lock_phase2_record(record=record, status=ZatcaComplianceStatus.PHASE2_FAILED)
    retry_msg = ' Retry is scheduled automatically before the 24-hour SLA expires.' if attempt.is_retryable else ' Manual review is required before retry.'
    record.last_compliance_message = f'Live ZATCA {action_name} failed at transport level: {attempt.remote_message or attempt.error_message}.{retry_msg}'
    record.phase2_synced_at = timezone.now()
    record.save(update_fields=['compliance_status', 'is_immutable', 'locked_at', 'last_compliance_message', 'phase2_synced_at', 'updated_at'])
    return attempt


def submit_for_reporting(*, profile, record, xml_content: str, security_metadata: dict, actor=None):
    action_name = 'reporting'
    request_hash = sha256_hex(xml_content)
    latest = record.submission_attempts.filter(
        action=ZatcaSubmissionAction.REPORTING,
        status=ZatcaSubmissionStatus.SUCCEEDED,
        request_hash=request_hash,
    ).order_by('-created_at').first()
    if latest is not None:
        ensure_reporting_job(record=record, attempt=latest)
        return latest

    job = ensure_reporting_job(record=record)
    attempt = _create_reporting_attempt(
        profile=profile,
        record=record,
        xml_content=xml_content,
        security_metadata=security_metadata,
        actor=actor,
        job=job,
    )

    if profile.transport_mode == ZatcaTransportMode.SIMULATED:
        save_transport_attempt_response(
            attempt,
            payload={
                'mode': 'simulated',
                'message': 'Phase 2 reporting simulated successfully.',
                'reporting_due_at': job.first_due_at.isoformat() if job.first_due_at else None,
            },
            status=ZatcaSubmissionStatus.SUCCEEDED,
            external_reference=f'SIM-REP-{attempt.pk}',
            classification=classify_transport_response(payload={'status': 'accepted', 'message': 'Phase 2 reporting simulated successfully.'}, http_status_code=200),
        )
        ensure_reporting_job(record=record, attempt=attempt)
        lock_phase2_record(record=record, status=ZatcaComplianceStatus.PHASE2_ACCEPTED)
        record.last_submission_reference = attempt.external_reference
        record.last_compliance_message = 'Phase 2 reporting simulated successfully.'
        record.phase2_synced_at = timezone.now()
        record.save(update_fields=['compliance_status', 'is_immutable', 'locked_at', 'last_submission_reference', 'last_compliance_message', 'phase2_synced_at', 'updated_at'])
        return attempt

    if profile.transport_mode == ZatcaTransportMode.MANUAL:
        save_transport_attempt_response(
            attempt,
            payload={'mode': profile.transport_mode, 'message': 'Manual ZATCA mode selected. XML was prepared but not transmitted automatically.', 'reporting_due_at': job.first_due_at.isoformat() if job.first_due_at else None},
            status=ZatcaSubmissionStatus.SKIPPED,
            classification=classify_transport_response(payload={'status': 'manual', 'message': 'Manual ZATCA mode selected.'}, http_status_code=200),
        )
        ensure_reporting_job(record=record, attempt=attempt)
        record.compliance_status = ZatcaComplianceStatus.PHASE2_PENDING
        record.last_compliance_message = 'Manual ZATCA reporting is pending external processing and must be reported within the 24-hour SLA.'
        record.phase2_synced_at = timezone.now()
        record.save(update_fields=['compliance_status', 'last_compliance_message', 'phase2_synced_at', 'updated_at'])
        return attempt

    if profile.transport_mode == ZatcaTransportMode.LIVE:
        try:
            result = send_phase2_submission(
                profile=profile,
                action=ZatcaSubmissionAction.REPORTING,
                signed_xml_content=xml_content,
                security_metadata=security_metadata,
            )
        except (RequestException, ValidationError) as exc:
            save_transport_exception(attempt, exc=exc)
            ensure_reporting_job(record=record, attempt=attempt)
            return _record_reporting_failure(record=record, attempt=attempt, action_name=action_name)

        classification = classify_transport_response(
            payload=result.payload,
            http_status_code=result.http_status_code,
            retry_after_seconds=result.retry_after_seconds,
        )
        save_transport_attempt_response(
            attempt,
            payload=result.payload,
            status=ZatcaSubmissionStatus.SUCCEEDED if result.ok else (ZatcaSubmissionStatus.FAILED if result.retryable else ZatcaSubmissionStatus.REJECTED),
            external_reference=result.external_reference,
            http_status_code=result.http_status_code,
            classification=classification,
        )
        ensure_reporting_job(record=record, attempt=attempt)
        remote_status = (attempt.remote_status or result.remote_status or 'rejected').strip()
        remote_message = str(attempt.remote_message or result.remote_message or '').strip()
        detail = f'{remote_status} {remote_message}'.strip()
        apply_submission_result_to_record(
            record=record,
            attempt=attempt,
            accepted_message='Live Phase 2 reporting accepted by remote API.',
            rejected_message=f'Live Phase 2 {action_name} rejected by remote API: {detail}',
        )
        record.save(update_fields=['compliance_status', 'is_immutable', 'locked_at', 'last_submission_reference', 'last_compliance_message', 'phase2_synced_at', 'updated_at'])
        return attempt

    save_transport_attempt_response(
        attempt,
        payload={'mode': profile.transport_mode, 'message': 'Phase 2 reporting transport is configured structurally but not connected to a live transport.', 'reporting_due_at': job.first_due_at.isoformat() if job.first_due_at else None},
        status=ZatcaSubmissionStatus.SKIPPED,
        classification=classify_transport_response(payload={'status': 'skipped', 'message': 'Transport is not connected.'}, http_status_code=200),
    )
    ensure_reporting_job(record=record, attempt=attempt)
    record.compliance_status = ZatcaComplianceStatus.PHASE2_PENDING
    record.last_compliance_message = 'Phase 2 reporting transport is configured structurally but not connected to a live transport.'
    record.phase2_synced_at = timezone.now()
    record.save(update_fields=['compliance_status', 'last_compliance_message', 'phase2_synced_at', 'updated_at'])
    return attempt


def retry_reporting_for_record(*, record, actor=None, force: bool = False):
    """Retry a B2C simplified invoice/note reporting job when it is safe.

    This is a business action, not a low-level transport action. It preserves
    the issued customer copy and only retransmits the already locked XML
    evidence for the existing Phase 2 record.
    """
    from apps.zatca.selectors import get_or_none_active_profile
    from apps.zatca.services.phase2.reporting_queue import build_reporting_queue_state
    from apps.zatca.services.shared.helpers import sha256_base64

    job = ensure_reporting_job(record=record)
    queue_state = build_reporting_queue_state(job)
    if not force and not queue_state.can_retry_now:
        raise ValidationError({
            'reporting': queue_state.retry_locked_reason or 'Reporting is not ready for retry yet.',
            'queue_state': queue_state.as_dict(),
        })
    if not record.xml_content:
        raise ValidationError({'reporting': 'Signed XML evidence is missing; reporting cannot be retried safely.'})
    profile = record.integration_profile or get_or_none_active_profile(business=record.business)
    if profile is None:
        raise ValidationError({'reporting': 'No active ZATCA profile is available for reporting retry.'})
    return submit_for_reporting(
        profile=profile,
        record=record,
        xml_content=record.xml_content,
        security_metadata={
            'invoice_counter_value': record.invoice_counter_value,
            'previous_invoice_hash_sha256_hex': record.previous_invoice_hash,
            'invoice_hash_sha256_base64': sha256_base64(record.xml_content),
            'xml_hash_sha256_base64': sha256_base64(record.xml_content),
            'signed_xml_base64': '',
        },
        actor=actor,
    )
