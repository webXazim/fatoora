from __future__ import annotations

from dataclasses import dataclass
from datetime import timedelta
from typing import Any

from django.db.models import Count, Q
from django.utils import timezone

from apps.zatca.enums import (
    ZatcaComplianceStatus,
    ZatcaEnvironment,
    ZatcaInvoiceProfile,
    ZatcaSubmissionStatus,
)
from apps.zatca.models import ZatcaDocumentRecord, ZatcaReportingJob, ZatcaSubmissionAttempt
from apps.zatca.services.phase2.business_lifecycle import build_phase2_business_lifecycle_dict
from apps.zatca.services.phase2.reporting_queue import build_reporting_queue_state
from apps.zatca.services.phase2.transport_hardening import build_transport_health
from apps.zatca.services.shared.helpers import serialize_json_safe


@dataclass(frozen=True)
class OperationsActionItem:
    key: str
    label: str
    message: str
    severity: str = "info"
    count: int = 0
    action_label: str = "Review"
    action_url: str = "/zatca"
    document_id: str = ""
    record_id: str = ""
    reporting_job_id: str = ""
    due_at: Any | None = None

    def as_dict(self) -> dict[str, Any]:
        return serialize_json_safe({
            "key": self.key,
            "label": self.label,
            "message": self.message,
            "severity": self.severity,
            "count": self.count,
            "action_label": self.action_label,
            "action_url": self.action_url,
            "document_id": self.document_id,
            "record_id": self.record_id,
            "reporting_job_id": self.reporting_job_id,
            "due_at": self.due_at,
        })


def _profile_filter(queryset, profile):
    if profile is None:
        return queryset
    return queryset.filter(integration_profile=profile)


def _job_profile_filter(queryset, profile):
    if profile is None:
        return queryset
    return queryset.filter(record__integration_profile=profile)


def _attempt_profile_filter(queryset, profile):
    if profile is None:
        return queryset
    return queryset.filter(record__integration_profile=profile)


def _document_url(record) -> str:
    document = getattr(record, "document", None)
    if document is None:
        return "/zatca"
    lane = str((getattr(document, "metadata", None) or {}).get("phase2_lane") or "").lower()
    if not lane:
        lane = "b2c" if getattr(record, "invoice_profile", "") == ZatcaInvoiceProfile.SIMPLIFIED else "b2b"
    return f"/zatca/{lane}/{document.id}/edit"


def _document_label(record) -> str:
    document = getattr(record, "document", None)
    if document is None:
        return "ZATCA document"
    return str(getattr(document, "document_number", "") or getattr(document, "title", "") or document.id)


def _latest_attempt_summary(attempt) -> dict[str, Any]:
    record = getattr(attempt, "record", None)
    document = getattr(record, "document", None)
    return serialize_json_safe({
        "id": attempt.id,
        "record_id": getattr(attempt, "record_id", "") or "",
        "document_id": getattr(document, "id", "") or "",
        "document_number": getattr(document, "document_number", "") or getattr(document, "title", "") or "",
        "action": attempt.action,
        "status": attempt.status,
        "queue_name": attempt.queue_name,
        "remote_status": attempt.remote_status,
        "remote_error_code": attempt.remote_error_code,
        "remote_severity": attempt.remote_severity,
        "remote_message": attempt.remote_message or attempt.error_message,
        "http_status_code": attempt.http_status_code,
        "is_retryable": attempt.is_retryable,
        "next_retry_at": attempt.next_retry_at,
        "created_at": attempt.created_at,
        "completed_at": attempt.completed_at,
    })


def _reporting_job_summary(job) -> dict[str, Any]:
    record = getattr(job, "record", None)
    document = getattr(record, "document", None)
    state = build_reporting_queue_state(job).as_dict()
    return serialize_json_safe({
        "id": job.id,
        "record_id": getattr(record, "id", "") or "",
        "document_id": getattr(document, "id", "") or "",
        "document_number": getattr(document, "document_number", "") or getattr(document, "title", "") or "",
        "status": job.status,
        "queue_state": state,
        "first_due_at": job.first_due_at,
        "next_attempt_at": job.next_attempt_at,
        "attempt_count": job.attempt_count,
        "last_error": job.last_error,
        "action_url": _document_url(record) if record is not None else "/zatca/errors",
    })


def _build_document_attention_items(records) -> list[OperationsActionItem]:
    items: list[OperationsActionItem] = []
    for record in records:
        document = getattr(record, "document", None)
        lifecycle = build_phase2_business_lifecycle_dict(document, record=record) if document is not None else {}
        status = str(lifecycle.get("business_status") or record.compliance_status or "")
        allowed = set(lifecycle.get("allowed_action_keys") or [])
        label = _document_label(record)
        if "create_corrected_invoice" in allowed:
            items.append(OperationsActionItem(
                key=f"corrected-invoice:{record.id}",
                label="Rejected B2B document",
                message=f"{label} was rejected. Create a corrected invoice instead of editing the retained record.",
                severity="danger",
                count=1,
                action_label="Create corrected invoice",
                action_url=_document_url(record),
                document_id=str(getattr(document, "id", "") or ""),
                record_id=str(record.id),
            ))
        elif "view_issue" in allowed or status in {"Rejected", "Reporting failed"}:
            items.append(OperationsActionItem(
                key=f"view-issue:{record.id}",
                label=status or "Document needs review",
                message=f"{label} needs review before the lifecycle can be completed.",
                severity="danger" if status == "Rejected" else "warning",
                count=1,
                action_label="View issue",
                action_url=_document_url(record),
                document_id=str(getattr(document, "id", "") or ""),
                record_id=str(record.id),
            ))
    return items


def build_phase2_operations_center(*, business, profile=None, window_days: int = 7, limit: int = 10) -> dict[str, Any]:
    """Build a production operations view for Phase 2 support and daily follow-up.

    The onboarding page answers whether the business can go live. This service
    answers what needs attention after the business is live: stuck B2B clearance,
    B2C reporting SLA risk, rejected documents, transport failures, and recent
    submission outcomes.
    """
    now = timezone.now()
    window_days = max(1, int(window_days or 7))
    since = now - timedelta(days=window_days)

    normal_document = Q(document__metadata__zatca_compliance_sample__isnull=True) | Q(document__metadata__zatca_compliance_sample=False)
    normal_record = Q(record__document__metadata__zatca_compliance_sample__isnull=True) | Q(record__document__metadata__zatca_compliance_sample=False)
    records = ZatcaDocumentRecord.objects.select_related("document", "integration_profile").filter(normal_document, business=business)
    records = _profile_filter(records, profile)
    jobs = ZatcaReportingJob.objects.select_related("record", "record__document", "last_attempt").filter(normal_record, business=business)
    jobs = _job_profile_filter(jobs, profile)
    attempts = ZatcaSubmissionAttempt.objects.select_related("record", "record__document").filter(normal_record, business=business, created_at__gte=since)
    attempts = _attempt_profile_filter(attempts, profile)

    record_counts = records.aggregate(
        total=Count("id"),
        b2b=Count("id", filter=Q(invoice_profile=ZatcaInvoiceProfile.STANDARD)),
        b2c=Count("id", filter=Q(invoice_profile=ZatcaInvoiceProfile.SIMPLIFIED)),
        cleared_or_reported=Count("id", filter=Q(compliance_status=ZatcaComplianceStatus.PHASE2_ACCEPTED)),
        rejected=Count("id", filter=Q(compliance_status=ZatcaComplianceStatus.PHASE2_REJECTED)),
        failed=Count("id", filter=Q(compliance_status=ZatcaComplianceStatus.PHASE2_FAILED)),
        submitted=Count("id", filter=Q(compliance_status=ZatcaComplianceStatus.PHASE2_SUBMITTED)),
        pending=Count("id", filter=Q(compliance_status=ZatcaComplianceStatus.PHASE2_PENDING)),
    )
    attempt_counts = attempts.aggregate(
        total=Count("id"),
        succeeded=Count("id", filter=Q(status=ZatcaSubmissionStatus.SUCCEEDED)),
        failed=Count("id", filter=Q(status=ZatcaSubmissionStatus.FAILED)),
        rejected=Count("id", filter=Q(status=ZatcaSubmissionStatus.REJECTED)),
        retryable=Count("id", filter=Q(is_retryable=True)),
        warnings=Count("id", filter=Q(remote_severity="warning")),
    )

    open_jobs = list(jobs.exclude(status__in=[ZatcaSubmissionStatus.SUCCEEDED, ZatcaSubmissionStatus.SKIPPED]).order_by("first_due_at", "next_attempt_at")[:500])
    queue_states = [(job, build_reporting_queue_state(job)) for job in open_jobs]
    overdue_jobs = [job for job, state in queue_states if state.is_overdue]
    at_risk_jobs = [job for job, state in queue_states if state.is_at_risk]
    action_needed_jobs = [job for job, state in queue_states if state.needs_attention]
    retry_due_jobs = [job for job, state in queue_states if state.can_auto_retry]

    b2b_waiting_for_clearance = records.filter(
        invoice_profile=ZatcaInvoiceProfile.STANDARD,
        compliance_status__in=[ZatcaComplianceStatus.PHASE2_PENDING, ZatcaComplianceStatus.PHASE2_SUBMITTED],
    ).count()
    b2b_evidence_incomplete = records.filter(
        invoice_profile=ZatcaInvoiceProfile.STANDARD,
        compliance_status=ZatcaComplianceStatus.PHASE2_ACCEPTED,
        cleared_xml_content="",
        cleared_xml_artifact_path="",
    ).count()

    attention_records = list(
        records.filter(compliance_status__in=[ZatcaComplianceStatus.PHASE2_REJECTED, ZatcaComplianceStatus.PHASE2_FAILED])
        .select_related("document")
        .order_by("-updated_at")[:limit]
    )
    action_items: list[OperationsActionItem] = []
    action_items.extend(_build_document_attention_items(attention_records))

    if b2b_evidence_incomplete:
        action_items.append(OperationsActionItem(
            key="b2b-evidence-incomplete",
            label="B2B clearance evidence incomplete",
            message=f"{b2b_evidence_incomplete} B2B document(s) are accepted but missing cleared XML evidence. Keep customer sharing blocked until evidence is stored.",
            severity="danger",
            count=b2b_evidence_incomplete,
            action_label="Review submissions",
            action_url="/zatca/submissions",
        ))
    if overdue_jobs:
        first = overdue_jobs[0]
        action_items.append(OperationsActionItem(
            key="b2c-reporting-overdue",
            label="B2C reporting overdue",
            message=f"{len(overdue_jobs)} simplified invoice/reporting job(s) passed the 24-hour reporting SLA.",
            severity="danger",
            count=len(overdue_jobs),
            action_label="Open reporting issues",
            action_url="/zatca/errors",
            reporting_job_id=str(first.id),
            due_at=first.first_due_at,
        ))
    elif at_risk_jobs:
        first = at_risk_jobs[0]
        action_items.append(OperationsActionItem(
            key="b2c-reporting-at-risk",
            label="B2C reporting due soon",
            message=f"{len(at_risk_jobs)} simplified invoice/reporting job(s) are within the SLA risk window.",
            severity="warning",
            count=len(at_risk_jobs),
            action_label="Monitor reporting",
            action_url="/zatca/submissions",
            reporting_job_id=str(first.id),
            due_at=first.first_due_at,
        ))
    if retry_due_jobs:
        first = retry_due_jobs[0]
        action_items.append(OperationsActionItem(
            key="b2c-reporting-retry-due",
            label="Reporting retry due",
            message=f"{len(retry_due_jobs)} reporting job(s) are ready for safe retry.",
            severity="warning",
            count=len(retry_due_jobs),
            action_label="Retry reporting",
            action_url="/zatca/errors",
            reporting_job_id=str(first.id),
            due_at=first.next_attempt_at,
        ))
    if action_needed_jobs and not overdue_jobs:
        first = action_needed_jobs[0]
        action_items.append(OperationsActionItem(
            key="b2c-reporting-needs-attention",
            label="Reporting needs attention",
            message=f"{len(action_needed_jobs)} reporting job(s) need review before automatic retry.",
            severity="warning",
            count=len(action_needed_jobs),
            action_label="View issues",
            action_url="/zatca/errors",
            reporting_job_id=str(first.id),
            due_at=first.first_due_at,
        ))

    # Deduplicate and cap action items while keeping the highest-severity items first.
    severity_rank = {"danger": 0, "warning": 1, "info": 2, "success": 3}
    deduped: dict[str, OperationsActionItem] = {}
    for item in action_items:
        deduped.setdefault(item.key, item)
    action_items = sorted(deduped.values(), key=lambda item: (severity_rank.get(item.severity, 9), item.label))[:limit]

    if any(item.severity == "danger" for item in action_items):
        status = "blocked"
        summary = "Phase 2 operations need immediate attention before the business can treat the day as healthy."
    elif any(item.severity == "warning" for item in action_items):
        status = "attention"
        summary = "Phase 2 operations are running, with items that should be reviewed today."
    else:
        status = "healthy"
        summary = "Phase 2 operations are healthy. No urgent clearance, reporting, or evidence issues found."

    latest_attempts = [_latest_attempt_summary(attempt) for attempt in attempts.order_by("-created_at")[:limit]]
    reporting_queue = [_reporting_job_summary(job) for job, state in sorted(
        queue_states,
        key=lambda pair: (
            0 if pair[1].needs_attention else 1,
            pair[0].first_due_at or now,
        ),
    )[:limit]]

    transport_health = build_transport_health(business=business, profile=profile, window_days=window_days)

    return serialize_json_safe({
        "status": status,
        "summary": summary,
        "checked_at": now,
        "window_days": window_days,
        "profile": {
            "id": str(profile.id),
            "environment": profile.environment,
            "transport_mode": profile.transport_mode,
            "display_name": getattr(getattr(profile, "business", None), "name", "") or f"ZATCA {profile.environment.title()} Profile",
            "is_production": profile.environment == ZatcaEnvironment.PRODUCTION,
        } if profile is not None else None,
        "kpis": {
            "records_total": record_counts.get("total", 0) or 0,
            "b2b_records": record_counts.get("b2b", 0) or 0,
            "b2c_records": record_counts.get("b2c", 0) or 0,
            "cleared_or_reported": record_counts.get("cleared_or_reported", 0) or 0,
            "submitted": record_counts.get("submitted", 0) or 0,
            "pending": record_counts.get("pending", 0) or 0,
            "rejected": record_counts.get("rejected", 0) or 0,
            "failed": record_counts.get("failed", 0) or 0,
            "b2b_waiting_for_clearance": b2b_waiting_for_clearance,
            "b2b_evidence_incomplete": b2b_evidence_incomplete,
            "reporting_open": len(open_jobs),
            "reporting_overdue": len(overdue_jobs),
            "reporting_at_risk": len(at_risk_jobs),
            "reporting_retry_due": len(retry_due_jobs),
            "reporting_needs_attention": len(action_needed_jobs),
            "attempts_total_window": attempt_counts.get("total", 0) or 0,
            "attempts_succeeded_window": attempt_counts.get("succeeded", 0) or 0,
            "attempts_failed_window": attempt_counts.get("failed", 0) or 0,
            "attempts_rejected_window": attempt_counts.get("rejected", 0) or 0,
            "attempts_retryable_window": attempt_counts.get("retryable", 0) or 0,
            "attempts_warnings_window": attempt_counts.get("warnings", 0) or 0,
        },
        "action_items": [item.as_dict() for item in action_items],
        "reporting_queue": reporting_queue,
        "latest_attempts": latest_attempts,
        "transport_health": transport_health,
        "business_rules": {
            "b2b": "Submit for clearance first. Share only after cleared XML evidence exists.",
            "b2c": "Issue customer copy first. Report to ZATCA within 24 hours and monitor retry/SLA state.",
            "notes": "Credit and debit notes follow the original invoice lane and remain audit-retained.",
        },
    })
