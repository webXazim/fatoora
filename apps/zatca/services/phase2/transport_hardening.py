from __future__ import annotations

from dataclasses import dataclass, field
from datetime import timedelta
from typing import Any

from django.db.models import Count, Q
from django.utils import timezone

from apps.zatca.enums import ZatcaSubmissionStatus
from apps.zatca.models import ZatcaReportingJob, ZatcaSubmissionAttempt
from apps.zatca.services.phase2.reporting_queue import build_reporting_queue_state
from apps.zatca.services.shared.helpers import serialize_json_safe, sha256_hex

_RETRYABLE_HTTP_STATUSES = {408, 409, 425, 429, 500, 502, 503, 504}
_NON_RETRYABLE_HTTP_STATUSES = {400, 401, 403, 404, 405, 406, 410, 422}
_SUCCESS_STATUS_TOKENS = {'accepted', 'cleared', 'reported', 'success', 'succeeded', 'passed', 'valid'}
_WARNING_STATUS_TOKENS = {'accepted_with_warnings', 'warning', 'warnings', 'partially_accepted'}
_FAILURE_STATUS_TOKENS = {'rejected', 'failed', 'failure', 'error', 'invalid', 'not_cleared', 'not_reported'}


@dataclass(slots=True)
class TransportIssue:
    code: str = ''
    category: str = ''
    message: str = ''
    status: str = ''
    severity: str = 'info'

    def as_dict(self) -> dict[str, str]:
        return {
            'code': self.code,
            'category': self.category,
            'message': self.message,
            'status': self.status,
            'severity': self.severity,
        }


@dataclass(slots=True)
class TransportClassification:
    remote_status: str
    remote_message: str
    error_code: str = ''
    severity: str = 'info'
    retryable: bool = False
    retry_after_seconds: int | None = None
    next_retry_at: Any | None = None
    issue_counts: dict[str, int] = field(default_factory=dict)
    issues: list[dict[str, str]] = field(default_factory=list)

    @property
    def has_errors(self) -> bool:
        return int(self.issue_counts.get('errors', 0) or 0) > 0

    @property
    def has_warnings(self) -> bool:
        return int(self.issue_counts.get('warnings', 0) or 0) > 0

    def as_dict(self) -> dict[str, Any]:
        return {
            'remote_status': self.remote_status,
            'remote_message': self.remote_message,
            'error_code': self.error_code,
            'severity': self.severity,
            'retryable': self.retryable,
            'retry_after_seconds': self.retry_after_seconds,
            'next_retry_at': self.next_retry_at.isoformat() if self.next_retry_at else None,
            'issue_counts': self.issue_counts,
            'issues': self.issues,
        }


def _text(value: Any) -> str:
    return str(value or '').strip()


def _first_non_empty(*values: Any) -> str:
    for value in values:
        text = _text(value)
        if text:
            return text
    return ''


def _collect_text_chunks(value: Any) -> list[str]:
    if not value:
        return []
    if isinstance(value, str):
        return [value.strip()] if value.strip() else []
    if isinstance(value, dict):
        chunk = _first_non_empty(
            value.get('message'),
            value.get('messageText'),
            value.get('description'),
            value.get('detail'),
            value.get('errorMessage'),
            value.get('code'),
        )
        return [chunk] if chunk else []
    if isinstance(value, list):
        chunks: list[str] = []
        for item in value:
            chunks.extend(_collect_text_chunks(item))
        return chunks
    text = _text(value)
    return [text] if text else []


def _issue_from(value: Any, *, fallback_severity: str) -> TransportIssue | None:
    if isinstance(value, dict):
        message = _first_non_empty(
            value.get('message'),
            value.get('messageText'),
            value.get('description'),
            value.get('detail'),
            value.get('errorMessage'),
        )
        code = _first_non_empty(value.get('code'), value.get('errorCode'), value.get('statusCode'))
        category = _first_non_empty(value.get('category'), value.get('type'), value.get('source'))
        status = _first_non_empty(value.get('status'), value.get('validationStatus'))
        severity = _first_non_empty(value.get('severity'), value.get('level'), fallback_severity).lower()
        if not message and not code:
            return None
        return TransportIssue(code=code, category=category, message=message or code, status=status, severity=severity)
    text = _text(value)
    if not text:
        return None
    return TransportIssue(message=text, severity=fallback_severity)


def _extend_issues(target: list[TransportIssue], value: Any, *, fallback_severity: str) -> None:
    if not value:
        return
    if isinstance(value, list):
        for item in value:
            issue = _issue_from(item, fallback_severity=fallback_severity)
            if issue is not None:
                target.append(issue)
        return
    issue = _issue_from(value, fallback_severity=fallback_severity)
    if issue is not None:
        target.append(issue)


def extract_validation_issues(payload: dict[str, Any] | None) -> tuple[list[TransportIssue], dict[str, int]]:
    payload = payload or {}
    issues: list[TransportIssue] = []
    validation_results = payload.get('validationResults') or payload.get('validation_results') or {}
    containers = [payload]
    if isinstance(validation_results, dict):
        containers.insert(0, validation_results)
    for container in containers:
        if not isinstance(container, dict):
            continue
        for key, severity in (
            ('errorMessages', 'error'),
            ('errors', 'error'),
            ('warningMessages', 'warning'),
            ('warnings', 'warning'),
            ('infoMessages', 'info'),
            ('infos', 'info'),
        ):
            _extend_issues(issues, container.get(key), fallback_severity=severity)
    counts = {
        'errors': sum(1 for item in issues if item.severity.startswith('error')),
        'warnings': sum(1 for item in issues if item.severity.startswith('warn')),
        'infos': sum(1 for item in issues if item.severity not in {'error', 'warning'} and not item.severity.startswith(('error', 'warn'))),
    }
    return issues, counts


def compute_retry_delay_seconds(*, attempt_count: int = 0, retry_after_seconds: int | None = None) -> int:
    if retry_after_seconds is not None and retry_after_seconds > 0:
        return min(retry_after_seconds, 6 * 60 * 60)
    # 5m, 10m, 20m, 40m, 80m, capped at 4h.
    safe_count = max(0, min(8, int(attempt_count or 0)))
    return min(4 * 60 * 60, 5 * 60 * (2 ** safe_count))


def _is_retryable_http_status(http_status_code: int | None) -> bool:
    if http_status_code is None:
        return True
    if http_status_code in _RETRYABLE_HTTP_STATUSES:
        return True
    if http_status_code in _NON_RETRYABLE_HTTP_STATUSES:
        return False
    return bool(http_status_code >= 500)


def _extract_error_code(payload: dict[str, Any], issues: list[TransportIssue], http_status_code: int | None) -> str:
    for key in ('errorCode', 'code', 'statusCode', 'validationCode'):
        value = _text(payload.get(key))
        if value:
            return value[:120]
    for issue in issues:
        if issue.code:
            return issue.code[:120]
    if http_status_code:
        return f'HTTP_{http_status_code}'
    return ''


def _extract_remote_status(payload: dict[str, Any], http_status_code: int | None) -> str:
    status = _first_non_empty(
        payload.get('reportingStatus'),
        payload.get('clearanceStatus'),
        payload.get('processingStatus'),
        payload.get('status'),
        payload.get('validationStatus'),
    ).lower()
    if status:
        return status.replace(' ', '_')
    if http_status_code and 200 <= http_status_code < 300:
        return 'accepted'
    if http_status_code:
        return 'failed'
    return 'transport_error'


def _extract_remote_message(payload: dict[str, Any], issues: list[TransportIssue], exception: Exception | None = None) -> str:
    if exception is not None:
        return _text(exception)
    direct = _first_non_empty(
        payload.get('message'),
        payload.get('msg'),
        payload.get('errorMessage'),
        payload.get('error'),
        payload.get('warning'),
        payload.get('status'),
    )
    if direct:
        return direct
    chunks = [item.message for item in issues if item.message]
    if chunks:
        return ' | '.join(chunks[:5])
    raw_chunks = []
    for key in ('errors', 'warnings', 'validationResults'):
        raw_chunks.extend(_collect_text_chunks(payload.get(key)))
    return ' | '.join(raw_chunks[:5])


def classify_transport_response(
    *,
    payload: dict[str, Any] | None = None,
    http_status_code: int | None = None,
    exception: Exception | None = None,
    retry_after_seconds: int | None = None,
    attempt_count: int = 0,
) -> TransportClassification:
    payload = payload or {}
    issues, counts = extract_validation_issues(payload)
    remote_status = _extract_remote_status(payload, http_status_code)
    remote_message = _extract_remote_message(payload, issues, exception=exception)
    lowered_status = remote_status.lower()
    lowered_message = remote_message.lower()
    has_errors = counts.get('errors', 0) > 0

    if exception is not None:
        severity = 'error'
        retryable = exception is not None or http_status_code is None
    elif has_errors or lowered_status in _FAILURE_STATUS_TOKENS or any(token in lowered_message for token in ('reject', 'failed', 'invalid', 'error')):
        severity = 'error'
        retryable = _is_retryable_http_status(http_status_code) and not has_errors
    elif counts.get('warnings', 0) > 0 or lowered_status in _WARNING_STATUS_TOKENS:
        severity = 'warning'
        retryable = False
    elif (http_status_code and 200 <= http_status_code < 300) or lowered_status in _SUCCESS_STATUS_TOKENS:
        severity = 'info'
        retryable = False
    else:
        severity = 'error'
        retryable = _is_retryable_http_status(http_status_code)

    next_retry_at = None
    if retryable:
        next_retry_at = timezone.now() + timedelta(seconds=compute_retry_delay_seconds(
            attempt_count=attempt_count,
            retry_after_seconds=retry_after_seconds,
        ))

    return TransportClassification(
        remote_status=remote_status,
        remote_message=remote_message,
        error_code=_extract_error_code(payload, issues, http_status_code),
        severity=severity,
        retryable=retryable,
        retry_after_seconds=retry_after_seconds,
        next_retry_at=next_retry_at,
        issue_counts=counts,
        issues=[issue.as_dict() for issue in issues[:100]],
    )

def build_transport_health(*, business, profile=None, window_days: int = 7) -> dict[str, Any]:
    now = timezone.now()
    since = now - timedelta(days=max(1, int(window_days or 7)))
    attempts = ZatcaSubmissionAttempt.objects.filter(business=business, created_at__gte=since)
    if profile is not None:
        attempts = attempts.filter(record__integration_profile=profile)
    aggregate = attempts.aggregate(
        total=Count('id'),
        succeeded=Count('id', filter=Q(status=ZatcaSubmissionStatus.SUCCEEDED)),
        failed=Count('id', filter=Q(status=ZatcaSubmissionStatus.FAILED)),
        rejected=Count('id', filter=Q(status=ZatcaSubmissionStatus.REJECTED)),
        retryable=Count('id', filter=Q(is_retryable=True)),
        warnings=Count('id', filter=Q(remote_severity='warning')),
    )
    latest_failures = list(
        attempts.exclude(status=ZatcaSubmissionStatus.SUCCEEDED)
        .order_by('-created_at')
        .values('id', 'record_id', 'action', 'status', 'http_status_code', 'remote_status', 'remote_error_code', 'remote_message', 'is_retryable', 'next_retry_at', 'created_at')[:10]
    )
    reporting_jobs = ZatcaReportingJob.objects.filter(business=business)
    if profile is not None:
        reporting_jobs = reporting_jobs.filter(record__integration_profile=profile)
    unresolved_jobs = reporting_jobs.exclude(status__in=[ZatcaSubmissionStatus.SUCCEEDED, ZatcaSubmissionStatus.SKIPPED])
    overdue_jobs = unresolved_jobs.filter(first_due_at__lte=now)
    risk_window = now + timedelta(hours=2)
    at_risk_jobs = unresolved_jobs.filter(first_due_at__gt=now, first_due_at__lte=risk_window)
    blocked_jobs = unresolved_jobs.filter(next_attempt_at__isnull=True)
    due_jobs = unresolved_jobs.filter(next_attempt_at__isnull=False, next_attempt_at__lte=now)

    queue_states = [build_reporting_queue_state(job) for job in unresolved_jobs.select_related('last_attempt')[:500]]
    auto_retry_due_count = sum(1 for state in queue_states if state.can_auto_retry)
    action_needed_count = sum(1 for state in queue_states if state.needs_attention)

    blockers = []
    if overdue_jobs.exists():
        blockers.append(f'{overdue_jobs.count()} simplified reporting job(s) are overdue.')
    if blocked_jobs.exists():
        blockers.append(f'{blocked_jobs.count()} reporting job(s) have no next retry scheduled.')
    if action_needed_count:
        blockers.append(f'{action_needed_count} reporting job(s) need business review.')
    elif aggregate.get('retryable', 0):
        blockers.append(f'{aggregate["retryable"]} retryable transport attempt(s) need attention.')

    return serialize_json_safe({
        'status': 'blocked' if blockers else ('warning' if at_risk_jobs.exists() else 'ready'),
        'ready': not blockers,
        'summary': blockers[0] if blockers else ('Reporting jobs are approaching the 24-hour SLA.' if at_risk_jobs.exists() else 'Transport attempts and reporting SLA queue are healthy.'),
        'checked_at': now.isoformat(),
        'window_days': window_days,
        'profile_id': str(profile.id) if profile else '',
        'attempts': aggregate,
        'reporting_jobs': {
            'unresolved': unresolved_jobs.count(),
            'due_now': due_jobs.count(),
            'overdue': overdue_jobs.count(),
            'at_risk_within_2h': at_risk_jobs.count(),
            'blocked_without_retry': blocked_jobs.count(),
            'auto_retry_due': auto_retry_due_count,
            'action_needed': action_needed_count,
        },
        'latest_failures': latest_failures,
        'blockers': blockers,
    })
