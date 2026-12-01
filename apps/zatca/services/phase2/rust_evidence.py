from __future__ import annotations

from typing import Any
from django.db.models import Q

from apps.zatca.enums import ZatcaSubmissionStatus
from apps.zatca.models import ZatcaSubmissionAttempt
from apps.zatca.services.shared.helpers import serialize_json_safe

RUST_EXECUTOR = 'rust'


def rust_attempts(*, business, profile=None, action: str | None = None):
    queryset = ZatcaSubmissionAttempt.objects.select_related(
        'record', 'record__document', 'record__integration_profile'
    ).filter(business=business, transport_executor=RUST_EXECUTOR)
    if profile is not None:
        queryset = queryset.filter(record__integration_profile=profile, queue_name=profile.environment)
    if action:
        queryset = queryset.filter(action=action)
    return queryset


def successful_rust_attempts(*, business, profile=None, action: str | None = None):
    """Success labels alone are insufficient for readiness or cutover proof."""
    queryset = rust_attempts(business=business, profile=profile, action=action).filter(
        status=ZatcaSubmissionStatus.SUCCEEDED, http_status_code__gte=200, http_status_code__lt=300,
        response_payload__validationResults__status__in=['PASS', 'PASSED', 'WARNING'],
    )
    for key in ('errorMessages', 'errors'):
        field = f'response_payload__validationResults__{key}'
        queryset = queryset.filter(Q(**{field: []}) | Q(**{field: None}) | Q(**{f'{field}__isnull': True}))
    signed = Q(record__sdk_validation_status='passed', record__sdk_validated_at__isnull=False, record__is_immutable=True)
    return queryset.filter(
        Q(action='compliance_check', request_payload__sdk_validation_status='passed')
        | (Q(action='reporting', response_payload__reportingStatus='REPORTED') & signed)
        | (Q(action='clearance', response_payload__clearanceStatus='CLEARED') & signed
            & ~Q(record__cleared_xml_content='') & ~Q(record__cleared_xml_artifact_path=''))
    )


def latest_rust_attempt(*, business, profile=None, action: str | None = None, succeeded_only: bool = False):
    queryset = rust_attempts(business=business, profile=profile, action=action)
    if succeeded_only:
        queryset = successful_rust_attempts(business=business, profile=profile, action=action)
    return queryset.order_by('-completed_at', '-submitted_at', '-created_at').first()


def successful_rust_attempt_count(*, business, profile=None, action: str | None = None) -> int:
    return successful_rust_attempts(business=business, profile=profile, action=action).count()


def rust_compliance_sdk_evidence(*, business, profile=None, since=None):
    queryset = successful_rust_attempts(business=business, profile=profile, action='compliance_check')
    if since is not None:
        queryset = queryset.filter(completed_at__gte=since)
    return queryset.order_by('-completed_at', '-created_at').first()


def attempt_payload(attempt) -> dict[str, Any]:
    if attempt is None:
        return {'status': 'not_run', 'executor': RUST_EXECUTOR}
    record = getattr(attempt, 'record', None)
    document = getattr(record, 'document', None) if record else None
    return serialize_json_safe({
        'id': str(attempt.id),
        'executor': attempt.transport_executor,
        'action': attempt.action,
        'status': attempt.status,
        'queue_name': attempt.queue_name,
        'record_id': str(attempt.record_id or ''),
        'document_id': str(getattr(document, 'id', '') or ''),
        'document_number': getattr(document, 'document_number', '') or '',
        'http_status_code': attempt.http_status_code,
        'remote_status': attempt.remote_status,
        'remote_message': attempt.remote_message,
        'remote_error_code': attempt.remote_error_code,
        'remote_severity': attempt.remote_severity,
        'external_reference': attempt.external_reference,
        'sdk_validation_status': (attempt.request_payload or {}).get('sdk_validation_status'),
        'submitted_at': attempt.submitted_at.isoformat() if attempt.submitted_at else None,
        'completed_at': attempt.completed_at.isoformat() if attempt.completed_at else None,
        'error_message': attempt.error_message,
    })
