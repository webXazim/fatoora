from __future__ import annotations

from django.utils import timezone
from requests.exceptions import RequestException
from rest_framework.exceptions import ValidationError

from apps.zatca.enums import ZatcaComplianceStatus, ZatcaSubmissionAction, ZatcaSubmissionStatus, ZatcaTransportMode
from apps.zatca.models import ZatcaSubmissionAttempt
from apps.zatca.services.phase2.production_submit import queue_name_for_profile
from apps.zatca.services.phase2.lifecycle import (
    apply_submission_result_to_record,
    extract_cleared_xml_from_response,
    lock_phase2_record,
    persist_official_clearance_xml,
)
from apps.zatca.services.phase2.transport import send_phase2_submission
from apps.zatca.services.phase2.transport_hardening import (
    classify_transport_response,
    save_transport_attempt_response,
    save_transport_exception,
)
from apps.zatca.services.shared.helpers import serialize_json_safe, sha256_hex


def _create_clearance_attempt(*, profile, record, xml_content: str, security_metadata: dict, actor=None) -> ZatcaSubmissionAttempt:
    return ZatcaSubmissionAttempt.objects.create(
        business=record.business,
        record=record,
        action=ZatcaSubmissionAction.CLEARANCE,
        status=ZatcaSubmissionStatus.PROCESSING,
        queue_name=queue_name_for_profile(profile),
        request_payload=serialize_json_safe({
            'xml_content': xml_content,
            'security_metadata': security_metadata,
            'environment': profile.environment,
            'transport_mode': profile.transport_mode,
            'submission_contract': {
                'action': 'clearance',
                'requires_official_cleared_xml_archive': True,
            },
        }),
        request_hash=sha256_hex(xml_content),
        submitted_at=timezone.now(),
        created_by=actor,
        metadata={
            'invoice_counter_value': security_metadata.get('invoice_counter_value', 0),
            'previous_invoice_hash': security_metadata.get('previous_invoice_hash_sha256_hex', ''),
            'requires_cleared_invoice_archive': True,
            'zatca_transport_hardened': True,
            'queue_name': queue_name_for_profile(profile),
        },
    )


def _record_transport_failure(*, record, attempt: ZatcaSubmissionAttempt, action_name: str) -> ZatcaSubmissionAttempt:
    lock_phase2_record(record=record, status=ZatcaComplianceStatus.PHASE2_FAILED)
    retry_msg = ' Retry is scheduled automatically.' if attempt.is_retryable else ' Manual review is required before retry.'
    record.last_compliance_message = f'Live ZATCA {action_name} failed at transport level: {attempt.remote_message or attempt.error_message}.{retry_msg}'
    record.phase2_synced_at = timezone.now()
    record.save(update_fields=['compliance_status', 'is_immutable', 'locked_at', 'last_compliance_message', 'phase2_synced_at', 'updated_at'])
    return attempt


def submit_for_clearance(*, profile, record, xml_content: str, security_metadata: dict, actor=None):
    action_name = 'clearance'
    request_hash = sha256_hex(xml_content)
    latest = record.submission_attempts.filter(
        action=ZatcaSubmissionAction.CLEARANCE,
        status=ZatcaSubmissionStatus.SUCCEEDED,
        request_hash=request_hash,
    ).order_by('-created_at').first()
    if latest is not None:
        return latest

    attempt = _create_clearance_attempt(
        profile=profile,
        record=record,
        xml_content=xml_content,
        security_metadata=security_metadata,
        actor=actor,
    )

    if profile.transport_mode == ZatcaTransportMode.SIMULATED:
        save_transport_attempt_response(
            attempt,
            payload={
                'mode': 'simulated',
                'message': 'Phase 2 clearance simulated successfully.',
                'cleared_invoice_required_in_live': True,
            },
            status=ZatcaSubmissionStatus.SUCCEEDED,
            external_reference=f'SIM-CLEAR-{attempt.pk}',
            classification=classify_transport_response(payload={'status': 'accepted', 'message': 'Phase 2 clearance simulated successfully.'}, http_status_code=200),
        )
        lock_phase2_record(record=record, status=ZatcaComplianceStatus.PHASE2_ACCEPTED)
        record.last_submission_reference = attempt.external_reference
        record.last_compliance_message = 'Phase 2 clearance simulated successfully. Live clearance must archive the cleared XML returned by ZATCA.'
        record.phase2_synced_at = timezone.now()
        record.save(update_fields=['compliance_status', 'is_immutable', 'locked_at', 'last_submission_reference', 'last_compliance_message', 'phase2_synced_at', 'updated_at'])
        return attempt

    if profile.transport_mode == ZatcaTransportMode.MANUAL:
        save_transport_attempt_response(
            attempt,
            payload={'mode': profile.transport_mode, 'message': 'Manual ZATCA mode selected. XML was prepared but not transmitted automatically.'},
            status=ZatcaSubmissionStatus.SKIPPED,
            classification=classify_transport_response(payload={'status': 'manual', 'message': 'Manual ZATCA mode selected.'}, http_status_code=200),
        )
        record.compliance_status = ZatcaComplianceStatus.PHASE2_PENDING
        record.last_compliance_message = 'Manual ZATCA clearance is pending external processing.'
        record.phase2_synced_at = timezone.now()
        record.save(update_fields=['compliance_status', 'last_compliance_message', 'phase2_synced_at', 'updated_at'])
        return attempt

    if profile.transport_mode == ZatcaTransportMode.LIVE:
        try:
            result = send_phase2_submission(
                profile=profile,
                action=ZatcaSubmissionAction.CLEARANCE,
                signed_xml_content=xml_content,
                security_metadata=security_metadata,
            )
        except (RequestException, ValidationError) as exc:
            save_transport_exception(attempt, exc=exc)
            return _record_transport_failure(record=record, attempt=attempt, action_name=action_name)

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
        if result.ok:
            cleared_xml = extract_cleared_xml_from_response(result.payload)
            if cleared_xml:
                persist_official_clearance_xml(record=record, xml_content=cleared_xml)
            else:
                metadata = dict(attempt.metadata or {})
                metadata['evidence_error'] = 'Remote clearance succeeded but no cleared invoice XML field was found in response payload.'
                metadata['customer_pdf_blocked'] = True
                attempt.metadata = metadata
                attempt.status = ZatcaSubmissionStatus.FAILED
                attempt.remote_status = attempt.remote_status or 'clearance_incomplete'
                attempt.remote_severity = attempt.remote_severity or 'error'
                attempt.error_message = 'ZATCA clearance did not return official cleared XML. Final B2B customer copy remains blocked.'
                attempt.is_retryable = False
                attempt.completed_at = timezone.now()
                attempt.save(update_fields=['metadata', 'status', 'remote_status', 'remote_severity', 'error_message', 'is_retryable', 'completed_at', 'updated_at'])
        remote_status = (attempt.remote_status or result.remote_status or 'rejected').strip()
        remote_message = str(attempt.remote_message or result.remote_message or '').strip()
        detail = f'{remote_status} {remote_message}'.strip()
        apply_submission_result_to_record(
            record=record,
            attempt=attempt,
            accepted_message='Live Phase 2 clearance accepted by remote API and official cleared XML archived.',
            rejected_message=f'Live Phase 2 {action_name} rejected by remote API: {detail}',
        )
        record.save(update_fields=['compliance_status', 'is_immutable', 'locked_at', 'last_submission_reference', 'last_compliance_message', 'phase2_synced_at', 'xml_content', 'xml_artifact_path', 'cleared_xml_content', 'cleared_xml_artifact_path', 'official_xml_hash', 'updated_at'])
        return attempt

    save_transport_attempt_response(
        attempt,
        payload={'mode': profile.transport_mode, 'message': 'Phase 2 clearance transport is configured structurally but not connected to a live transport.'},
        status=ZatcaSubmissionStatus.SKIPPED,
        classification=classify_transport_response(payload={'status': 'skipped', 'message': 'Transport is not connected.'}, http_status_code=200),
    )
    record.compliance_status = ZatcaComplianceStatus.PHASE2_PENDING
    record.last_compliance_message = 'Phase 2 clearance transport is configured structurally but not connected to a live transport.'
    record.phase2_synced_at = timezone.now()
    record.save(update_fields=['compliance_status', 'last_compliance_message', 'phase2_synced_at', 'updated_at'])
    return attempt
