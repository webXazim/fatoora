from __future__ import annotations

from dataclasses import dataclass
from datetime import timedelta
from typing import Any

from django.utils import timezone

from apps.zatca.enums import ZatcaSubmissionStatus


REPORTING_SLA_HOURS = 24
REPORTING_RISK_WINDOW_HOURS = 2
REPORTING_MAX_AUTO_ATTEMPTS = 8


class ReportingQueueStateKey:
    NOT_CREATED = "not_created"
    PENDING = "pending"
    PROCESSING = "processing"
    RETRY_DUE = "retry_due"
    RETRY_SCHEDULED = "retry_scheduled"
    AT_RISK = "at_risk"
    OVERDUE = "overdue"
    REPORTED = "reported"
    ACCEPTED_WITH_WARNINGS = "accepted_with_warnings"
    REJECTED_NEEDS_CORRECTION = "rejected_needs_correction"
    FAILED_NEEDS_ATTENTION = "failed_needs_attention"
    MANUAL_REVIEW = "manual_review"


_TERMINAL_SUCCESS = {ZatcaSubmissionStatus.SUCCEEDED}
_TERMINAL_NON_RETRY = {ZatcaSubmissionStatus.REJECTED, ZatcaSubmissionStatus.SKIPPED}
_OPEN_STATUSES = {ZatcaSubmissionStatus.PENDING, ZatcaSubmissionStatus.PROCESSING, ZatcaSubmissionStatus.FAILED}


@dataclass(frozen=True)
class ReportingQueueState:
    key: str
    label: str
    next_action_label: str
    status: str = ""
    first_due_at: Any | None = None
    next_attempt_at: Any | None = None
    attempt_count: int = 0
    last_error: str = ""
    is_overdue: bool = False
    is_at_risk: bool = False
    can_retry_now: bool = False
    can_auto_retry: bool = False
    needs_attention: bool = False
    retry_locked_reason: str = ""
    seconds_until_due: int | None = None
    seconds_until_next_attempt: int | None = None

    def as_dict(self) -> dict[str, Any]:
        return {
            "key": self.key,
            "label": self.label,
            "next_action_label": self.next_action_label,
            "status": self.status,
            "first_due_at": self.first_due_at.isoformat() if self.first_due_at else None,
            "next_attempt_at": self.next_attempt_at.isoformat() if self.next_attempt_at else None,
            "attempt_count": self.attempt_count,
            "last_error": self.last_error,
            "is_overdue": self.is_overdue,
            "is_at_risk": self.is_at_risk,
            "can_retry_now": self.can_retry_now,
            "can_auto_retry": self.can_auto_retry,
            "needs_attention": self.needs_attention,
            "retry_locked_reason": self.retry_locked_reason,
            "seconds_until_due": self.seconds_until_due,
            "seconds_until_next_attempt": self.seconds_until_next_attempt,
            "sla_hours": REPORTING_SLA_HOURS,
            "risk_window_hours": REPORTING_RISK_WINDOW_HOURS,
            "max_auto_attempts": REPORTING_MAX_AUTO_ATTEMPTS,
        }


def _seconds_until(value) -> int | None:
    if value is None:
        return None
    return int((value - timezone.now()).total_seconds())


def _attempt_has_warnings(attempt) -> bool:
    if attempt is None:
        return False
    values = [
        getattr(attempt, "remote_status", ""),
        getattr(attempt, "remote_message", ""),
        getattr(attempt, "remote_severity", ""),
        getattr(attempt, "error_message", ""),
    ]
    metadata = getattr(attempt, "metadata", None) or {}
    if isinstance(metadata, dict):
        values.extend([metadata.get("warning", ""), metadata.get("severity", "")])
    joined = " ".join(str(value or "") for value in values).lower()
    return "warning" in joined or "warn" in joined


def build_reporting_queue_state(job) -> ReportingQueueState:
    """Return a business-safe queue/SLA state for a B2C reporting job.

    This intentionally avoids adding new database statuses. It derives the
    production UI state from the existing job + latest attempt fields so it can
    be merged safely before a future schema migration.
    """
    if job is None:
        return ReportingQueueState(
            key=ReportingQueueStateKey.NOT_CREATED,
            label="Reporting not queued",
            next_action_label="Issue invoice",
            needs_attention=False,
        )

    now = timezone.now()
    status = str(getattr(job, "status", "") or "")
    first_due_at = getattr(job, "first_due_at", None)
    next_attempt_at = getattr(job, "next_attempt_at", None)
    attempt_count = int(getattr(job, "attempt_count", 0) or 0)
    last_attempt = getattr(job, "last_attempt", None)
    last_error = str(getattr(job, "last_error", "") or "").strip()
    if not last_error and last_attempt is not None:
        last_error = str(getattr(last_attempt, "remote_message", "") or getattr(last_attempt, "error_message", "") or "").strip()

    seconds_until_due = _seconds_until(first_due_at)
    seconds_until_next_attempt = _seconds_until(next_attempt_at)
    is_overdue = bool(first_due_at and first_due_at <= now and status not in _TERMINAL_SUCCESS)
    is_at_risk = bool(
        first_due_at
        and status not in _TERMINAL_SUCCESS
        and first_due_at > now
        and first_due_at <= now + timedelta(hours=REPORTING_RISK_WINDOW_HOURS)
    )
    retry_due = bool(next_attempt_at and next_attempt_at <= now)
    reached_auto_limit = attempt_count >= REPORTING_MAX_AUTO_ATTEMPTS
    last_retryable = bool(getattr(last_attempt, "is_retryable", False) if last_attempt is not None else False)

    can_auto_retry = bool(
        status in _OPEN_STATUSES
        and retry_due
        and not reached_auto_limit
        and (attempt_count == 0 or last_retryable or status == ZatcaSubmissionStatus.PENDING)
    )
    retry_locked_reason = ""
    if status == ZatcaSubmissionStatus.REJECTED:
        retry_locked_reason = "ZATCA rejected the reporting payload. Create a corrected document or fix the underlying issue before reporting again."
    elif reached_auto_limit and status in _OPEN_STATUSES:
        retry_locked_reason = "Automatic reporting retry limit reached. Manual review is required."
    elif status == ZatcaSubmissionStatus.FAILED and not last_retryable and attempt_count > 0:
        retry_locked_reason = "The last reporting failure is not marked safe for automatic retry. Manual review is required."
    elif status == ZatcaSubmissionStatus.SKIPPED:
        retry_locked_reason = "Automatic reporting is skipped for this profile/transport mode. Manual reporting follow-up is required."

    if status == ZatcaSubmissionStatus.SUCCEEDED:
        key = ReportingQueueStateKey.ACCEPTED_WITH_WARNINGS if _attempt_has_warnings(last_attempt) else ReportingQueueStateKey.REPORTED
        label = "Reported with warnings" if key == ReportingQueueStateKey.ACCEPTED_WITH_WARNINGS else "Reported"
        next_action = "No action needed" if key == ReportingQueueStateKey.REPORTED else "Review warnings"
        needs_attention = key == ReportingQueueStateKey.ACCEPTED_WITH_WARNINGS
    elif status == ZatcaSubmissionStatus.REJECTED:
        key = ReportingQueueStateKey.REJECTED_NEEDS_CORRECTION
        label = "Reporting rejected"
        next_action = "Review issue"
        needs_attention = True
    elif status == ZatcaSubmissionStatus.SKIPPED:
        key = ReportingQueueStateKey.MANUAL_REVIEW
        label = "Manual reporting required"
        next_action = "Complete manual reporting"
        needs_attention = True
    elif is_overdue:
        key = ReportingQueueStateKey.OVERDUE
        label = "Reporting overdue"
        next_action = "Retry reporting" if can_auto_retry else "Review issue"
        needs_attention = True
    elif can_auto_retry:
        key = ReportingQueueStateKey.RETRY_DUE
        label = "Retry due"
        next_action = "Retry reporting"
        needs_attention = False
    elif status == ZatcaSubmissionStatus.FAILED:
        if next_attempt_at and not reached_auto_limit:
            key = ReportingQueueStateKey.RETRY_SCHEDULED
            label = "Retry scheduled"
            next_action = "Wait for automatic retry"
            needs_attention = is_at_risk
        else:
            key = ReportingQueueStateKey.FAILED_NEEDS_ATTENTION
            label = "Reporting failed"
            next_action = "Review issue"
            needs_attention = True
    elif is_at_risk:
        key = ReportingQueueStateKey.AT_RISK
        label = "Reporting due soon"
        next_action = "Monitor reporting"
        needs_attention = True
    elif status == ZatcaSubmissionStatus.PROCESSING:
        key = ReportingQueueStateKey.PROCESSING
        label = "Reporting in progress"
        next_action = "Wait for response"
        needs_attention = False
    else:
        key = ReportingQueueStateKey.PENDING
        label = "Reporting queued"
        next_action = "Report automatically"
        needs_attention = False

    can_retry_now = bool(can_auto_retry or key in {ReportingQueueStateKey.OVERDUE, ReportingQueueStateKey.FAILED_NEEDS_ATTENTION})
    if retry_locked_reason:
        can_retry_now = False

    return ReportingQueueState(
        key=key,
        label=label,
        next_action_label=next_action,
        status=status,
        first_due_at=first_due_at,
        next_attempt_at=next_attempt_at,
        attempt_count=attempt_count,
        last_error=last_error,
        is_overdue=is_overdue,
        is_at_risk=is_at_risk,
        can_retry_now=can_retry_now,
        can_auto_retry=can_auto_retry,
        needs_attention=needs_attention,
        retry_locked_reason=retry_locked_reason,
        seconds_until_due=seconds_until_due,
        seconds_until_next_attempt=seconds_until_next_attempt,
    )


def build_reporting_queue_state_dict(job) -> dict[str, Any]:
    return build_reporting_queue_state(job).as_dict()
