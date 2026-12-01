from __future__ import annotations

from dataclasses import dataclass
from datetime import timedelta
from typing import Any

from django.db.models import Q
from django.utils import timezone

from apps.zatca.services.phase2.operations import build_phase2_operations_center
from apps.zatca.services.phase2.production_onboarding import build_production_onboarding_readiness
from apps.zatca.services.phase2.audit import redact_sensitive_payload
from apps.zatca.services.shared.helpers import serialize_json_safe

PHASE2_CUSTOMER_DELIVERY_ACTION_PREFIX = "zatca.phase2.customer_delivery"


@dataclass(frozen=True, slots=True)
class Phase2NotificationItem:
    key: str
    title: str
    message: str
    severity: str = "info"
    category: str = "general"
    source: str = "phase2"
    action_label: str = "Review"
    action_url: str = "/zatca"
    count: int = 1
    document_id: str = ""
    record_id: str = ""
    reporting_job_id: str = ""
    delivery_id: str = ""
    due_at: Any | None = None
    created_at: Any | None = None
    computed: bool = True
    dismissible: bool = False

    def as_dict(self) -> dict[str, Any]:
        return serialize_json_safe({
            "key": self.key,
            "title": self.title,
            "message": self.message,
            "severity": self.severity,
            "category": self.category,
            "source": self.source,
            "action_label": self.action_label,
            "action_url": self.action_url,
            "count": self.count,
            "document_id": self.document_id,
            "record_id": self.record_id,
            "reporting_job_id": self.reporting_job_id,
            "delivery_id": self.delivery_id,
            "due_at": self.due_at,
            "created_at": self.created_at,
            "computed": self.computed,
            "dismissible": self.dismissible,
        })


def _severity_rank(value: str) -> int:
    return {"danger": 0, "warning": 1, "info": 2, "success": 3}.get(str(value or "").lower(), 9)


def _category_for_operations_item(item: dict[str, Any]) -> str:
    key = str(item.get("key") or "").lower()
    label = str(item.get("label") or "").lower()
    if "b2c" in key or "reporting" in key or "reporting" in label:
        return "b2c_reporting"
    if "b2b" in key or "clearance" in key or "evidence" in key or "clearance" in label:
        return "b2b_clearance"
    if "corrected" in key or "rejected" in label:
        return "document_correction"
    return "operations"


def _notifications_from_operations(operations: dict[str, Any]) -> list[Phase2NotificationItem]:
    items: list[Phase2NotificationItem] = []
    for item in operations.get("action_items") or []:
        if not isinstance(item, dict):
            continue
        title = str(item.get("label") or "Phase 2 action needed")
        message = str(item.get("message") or "Review this Phase 2 item.")
        severity = str(item.get("severity") or "info")
        key = str(item.get("key") or title).strip().replace(" ", "-").lower()
        items.append(Phase2NotificationItem(
            key=f"operations:{key}",
            title=title,
            message=message,
            severity=severity,
            category=_category_for_operations_item(item),
            source="operations_center",
            action_label=str(item.get("action_label") or "Review"),
            action_url=str(item.get("action_url") or "/zatca/operations"),
            count=int(item.get("count") or 1),
            document_id=str(item.get("document_id") or ""),
            record_id=str(item.get("record_id") or ""),
            reporting_job_id=str(item.get("reporting_job_id") or ""),
            due_at=item.get("due_at"),
            created_at=operations.get("checked_at"),
        ))
    return items


def _notifications_from_readiness(*, business, profile) -> list[Phase2NotificationItem]:
    if profile is None:
        return [Phase2NotificationItem(
            key="readiness:no-profile",
            title="Production profile missing",
            message="Create or activate a ZATCA Phase 2 production profile before issuing real invoices.",
            severity="warning",
            category="production_readiness",
            source="onboarding_readiness",
            action_label="Open setup",
            action_url="/zatca/setup",
        )]

    try:
        readiness = build_production_onboarding_readiness(business=business, profile=profile)
    except Exception:
        return []

    notifications: list[Phase2NotificationItem] = []
    status = str(readiness.get("status") or "")
    if status not in {"ready_for_business_use"}:
        progress = readiness.get("progress") or {}
        blocking = int(progress.get("blocking") or 0)
        attention = int(progress.get("attention") or 0)
        severity = "danger" if blocking else "warning" if attention else "info"
        next_action = readiness.get("next_action") or {}
        notifications.append(Phase2NotificationItem(
            key=f"readiness:{status or 'review'}",
            title="Production readiness needs review",
            message=str(readiness.get("summary") or "Review the production onboarding checklist before live use."),
            severity=severity,
            category="production_readiness",
            source="onboarding_readiness",
            action_label=str(next_action.get("label") or "Open setup"),
            action_url="/zatca/setup",
            count=max(1, blocking + attention),
            created_at=readiness.get("checked_at"),
        ))

    for step in readiness.get("steps") or []:
        if not isinstance(step, dict):
            continue
        step_status = str(step.get("status") or "").lower()
        if step_status not in {"blocked", "attention"}:
            continue
        notifications.append(Phase2NotificationItem(
            key=f"readiness-step:{step.get('key') or step.get('label')}",
            title=str(step.get("label") or "Readiness step"),
            message=str(step.get("message") or "Complete this production readiness step."),
            severity="danger" if step_status == "blocked" and step.get("blocking", True) else "warning",
            category="production_readiness",
            source="onboarding_readiness",
            action_label=str(step.get("action_label") or "Open setup"),
            action_url="/zatca/setup",
            count=1,
            created_at=readiness.get("checked_at"),
        ))
    return notifications


def _notifications_from_delivery_failures(*, business, profile=None, since, limit: int = 20) -> list[Phase2NotificationItem]:
    try:
        from apps.audits.models import AuditEvent
    except Exception:
        return []

    queryset = AuditEvent.objects.filter(
        created_at__gte=since,
        action=f"{PHASE2_CUSTOMER_DELIVERY_ACTION_PREFIX}.failed",
        payload__business_id=str(getattr(business, "id", "")),
    ).order_by("-created_at")

    if profile is not None:
        # Delivery audit rows include record_id/document_id but not profile_id. Keep the
        # filter business-scoped so delivery failures remain visible to operators.
        pass

    notifications: list[Phase2NotificationItem] = []
    for event in queryset[: max(1, min(limit, 100))]:
        payload = redact_sensitive_payload(event.payload or {})
        doc_number = str(payload.get("document_number") or payload.get("document_id") or "document")
        error = str(payload.get("error") or "The email provider did not complete the delivery.")
        document_id = str(payload.get("document_id") or "")
        delivery_id = str(payload.get("delivery_id") or "")
        profile_value = str(payload.get("invoice_profile") or "").lower()
        lane = "b2b" if "standard" in profile_value else "b2c"
        notifications.append(Phase2NotificationItem(
            key=f"delivery-failed:{event.id}",
            title="Customer delivery failed",
            message=f"Delivery for {doc_number} failed. {error}",
            severity="warning",
            category="customer_delivery",
            source="delivery_audit",
            action_label="Open document" if document_id else "Open operations",
            action_url=f"/zatca/{lane}/{document_id}/edit" if document_id else "/zatca/operations",
            document_id=document_id,
            record_id=str(payload.get("record_id") or ""),
            delivery_id=delivery_id,
            created_at=event.created_at,
            computed=False,
        ))
    return notifications


def _build_sections(items: list[Phase2NotificationItem]) -> list[dict[str, Any]]:
    definitions = [
        ("critical", "Critical", "Items that can block clearance, reporting SLA, or production readiness.", lambda item: item.severity == "danger"),
        ("reporting", "B2C reporting", "Simplified invoice reporting queue and 24-hour SLA follow-up.", lambda item: item.category == "b2c_reporting"),
        ("clearance", "B2B clearance", "Standard invoice clearance and official evidence attention.", lambda item: item.category == "b2b_clearance"),
        ("delivery", "Customer delivery", "Failed customer emails and sharing actions that need follow-up.", lambda item: item.category == "customer_delivery"),
        ("readiness", "Production readiness", "Onboarding and production activation items.", lambda item: item.category == "production_readiness"),
    ]
    sections = []
    for key, title, description, predicate in definitions:
        section_items = [item.as_dict() for item in items if predicate(item)]
        sections.append({
            "key": key,
            "title": title,
            "description": description,
            "count": len(section_items),
            "items": section_items,
        })
    return sections


def build_phase2_notification_center(*, business, profile=None, window_days: int = 7, limit: int = 25) -> dict[str, Any]:
    """Build a business notification center without exposing raw ZATCA internals.

    This is intentionally computed from operations/readiness/audit evidence so it
    can be shipped without a notification database migration. It gives operators a
    single place to see items that need same-day follow-up.
    """
    now = timezone.now()
    window_days = max(1, int(window_days or 7))
    limit = max(1, min(int(limit or 25), 100))
    since = now - timedelta(days=window_days)

    operations = build_phase2_operations_center(business=business, profile=profile, window_days=window_days, limit=limit)
    items: list[Phase2NotificationItem] = []
    items.extend(_notifications_from_operations(operations))
    items.extend(_notifications_from_readiness(business=business, profile=profile))
    items.extend(_notifications_from_delivery_failures(business=business, profile=profile, since=since, limit=limit))

    deduped: dict[str, Phase2NotificationItem] = {}
    for item in items:
        deduped.setdefault(item.key, item)
    items = sorted(
        deduped.values(),
        key=lambda item: (
            _severity_rank(item.severity),
            item.due_at is None,
            str(item.due_at or item.created_at or ""),
            item.title,
        ),
    )[:limit]

    critical_count = sum(1 for item in items if item.severity == "danger")
    warning_count = sum(1 for item in items if item.severity == "warning")
    info_count = sum(1 for item in items if item.severity == "info")
    delivery_failed_count = sum(1 for item in items if item.category == "customer_delivery")

    if critical_count:
        status = "blocked"
        summary = "Phase 2 has critical notifications that need immediate business follow-up."
    elif warning_count:
        status = "attention"
        summary = "Phase 2 is running, with notifications that should be reviewed today."
    else:
        status = "healthy"
        summary = "No urgent Phase 2 notifications were found for this business."

    return serialize_json_safe({
        "status": status,
        "summary": summary,
        "checked_at": now,
        "window_days": window_days,
        "profile": operations.get("profile"),
        "counts": {
            "total": len(items),
            "critical": critical_count,
            "warning": warning_count,
            "info": info_count,
            "delivery_failed": delivery_failed_count,
            "reporting": sum(1 for item in items if item.category == "b2c_reporting"),
            "clearance": sum(1 for item in items if item.category == "b2b_clearance"),
            "readiness": sum(1 for item in items if item.category == "production_readiness"),
        },
        "items": [item.as_dict() for item in items],
        "sections": _build_sections(items),
        "operator_policy": {
            "computed_from_evidence": True,
            "raw_payloads_hidden": True,
            "dismissal_persistence": False,
            "refresh_recommended": "Use Refresh after resolving an item. Notifications disappear when the underlying lifecycle/evidence issue is resolved.",
        },
        "next_actions": {
            "operations": "/zatca/operations",
            "setup": "/zatca/setup",
            "submissions": "/zatca/submissions",
            "errors": "/zatca/errors",
        },
    })


__all__ = ["build_phase2_notification_center"]
