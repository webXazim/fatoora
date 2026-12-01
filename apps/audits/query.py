from __future__ import annotations

import csv
import io
from dataclasses import dataclass
from datetime import datetime
from typing import Iterable

from django.db.models import Q, QuerySet
from django.utils.dateparse import parse_datetime


from .models import AuditEvent


INVENTORY_CATEGORY_LABELS = {
    "stock": "Stock",
    "approval": "Approvals",
    "project": "Projects",
    "master-data": "Master data",
    "import": "Imports",
    "trash": "Trash",
    "configuration": "Configuration",
    "accounting": "Accounting",
    "export": "Exports",
    "access": "Users & access",
}

BUSINESS_AREAS = {"Access", "Configuration", "Organization", "Integration", "Inventory", "System"}


@dataclass(frozen=True)
class AuditQuery:
    q: str = ""
    category: str = "all"
    area: str = "all"
    actor_id: str = ""
    action: str = ""
    date_from: datetime | None = None
    date_to: datetime | None = None


def _text(value) -> str:
    return str(value or "").strip()


def parse_audit_query(params, *, inventory: bool) -> AuditQuery:
    category = _text(params.get("category") or "all")
    if inventory and category != "all" and category not in INVENTORY_CATEGORY_LABELS:
        raise ValueError("Unsupported Inventory audit category.")
    area = _text(params.get("area") or "all")
    if not inventory and area != "all" and area not in BUSINESS_AREAS:
        raise ValueError("Unsupported business audit area.")
    date_from = parse_datetime(_text(params.get("dateFrom"))) if params.get("dateFrom") else None
    date_to = parse_datetime(_text(params.get("dateTo"))) if params.get("dateTo") else None
    if params.get("dateFrom") and date_from is None:
        raise ValueError("dateFrom must be an ISO-8601 timestamp.")
    if params.get("dateTo") and date_to is None:
        raise ValueError("dateTo must be an ISO-8601 timestamp.")
    if date_from and date_to and date_from > date_to:
        raise ValueError("dateFrom cannot be after dateTo.")
    return AuditQuery(
        q=_text(params.get("q")), category=category, area=area,
        actor_id=_text(params.get("actorId")), action=_text(params.get("action")),
        date_from=date_from, date_to=date_to,
    )


def inventory_category(action: str, target_type: str = "") -> str:
    action = _text(action)
    target_type = _text(target_type).lower()
    if action.startswith(("inventory.user.", "business.module-role.", "business.module-assignment.")):
        return "access"
    if action.startswith("inventory.approval."):
        return "approval"
    if action.startswith("inventory.stock.") or action.startswith("inventory.movement."):
        return "stock"
    if action.startswith("inventory.project."):
        return "project"
    if action.startswith(("inventory.item.", "inventory.location.", "inventory.unit.", "inventory.supplier.")):
        return "master-data"
    if action.startswith("inventory.import."):
        return "import"
    if action.startswith("inventory.trash."):
        return "trash"
    if action.startswith("inventory.accounting."):
        return "accounting"
    if action.startswith("inventory.export."):
        return "export"
    if action.startswith("inventory.saved-view."):
        return "configuration"
    if action.startswith("business.inventory-") or action.startswith("business.inventory_"):
        return "configuration"
    if "approval" in target_type:
        return "approval"
    return "master-data"


def business_area(action: str) -> str:
    action = _text(action)
    if action.startswith((
        "business.membership.", "business.module-", "business.user.",
        "business.user-assignments.", "business.role.", "business.access-policy.",
    )):
        return "Access"
    if action.startswith((
        "business.setup.", "business.profile.", "business.inventory-",
        "business.inventory_", "business.payroll-", "inventory.saved-view.",
    )):
        return "Configuration"
    if action.startswith(("business.integrations.", "inventory.accounting.")):
        return "Integration"
    if action.startswith("business.organization."):
        return "Organization"
    if action.startswith("inventory."):
        return "Inventory"
    return "System"


def _actor_label(event: AuditEvent) -> str:
    actor = event.actor
    if actor is None:
        return _text(event.payload.get("actor_name")) or "System"
    return actor.full_name or actor.get_full_name() or actor.username or actor.email or f"User {actor.pk}"


def _subject_detail(event: AuditEvent) -> tuple[str, str, str]:
    payload = event.payload or {}
    action = event.action
    reference = _text(
        payload.get("movement_reference") or payload.get("reversal_movement_reference")
        or payload.get("transfer_reference") or payload.get("reference")
        or payload.get("stock_reference") or payload.get("approval_reference") or event.target_id
    )
    subject = _text(payload.get("subject") or payload.get("label") or payload.get("title"))
    detail = _text(payload.get("detail") or payload.get("reason") or payload.get("note"))
    after = payload.get("after") if isinstance(payload.get("after"), dict) else {}
    before = payload.get("before") if isinstance(payload.get("before"), dict) else {}
    if not subject and after:
        identity = _text(after.get("code") or after.get("name") or after.get("symbol") or after.get("phone"))
        label = _text(after.get("name"))
        subject = " · ".join(value for value in [identity, label] if value and value != identity) or identity
    if not detail and before and after:
        changes = []
        for key in sorted(set(before) | set(after)):
            if before.get(key) != after.get(key):
                changes.append(f"{key}: {before.get(key, '—')} → {after.get(key, '—')}")
            if len(changes) >= 8:
                break
        detail = " · ".join(changes)

    if not subject:
        if action == "inventory.stock.received": subject = f"Stock receipt · {reference}"
        elif action == "inventory.stock.issued": subject = f"Stock issue · {reference}"
        elif action == "inventory.stock.transferred": subject = f"Stock transfer · {reference}"
        elif action == "inventory.stock.adjusted": subject = f"Stock adjustment · {reference}"
        elif action == "inventory.movement.reversed": subject = f"Movement reversal · {reference}"
        elif action.startswith("inventory.import."): subject = _text(payload.get("filename")) or f"Import · {reference}"
        elif action.startswith("inventory.trash."): subject = _text(payload.get("identifier")) or f"Trash · {reference}"
        elif action.startswith("inventory.approval."): subject = _text(payload.get("workflow_name")) or f"Approval · {reference}"
        elif action.startswith("business.inventory-"): subject = "Inventory configuration"
        elif action.startswith("inventory.accounting."): subject = "Inventory Accounting"
        elif action.startswith("inventory.export."): subject = _text(payload.get("export_type")) or "Inventory export"
        else: subject = f"{event.target_type} · {event.target_id}"

    if not detail:
        parts = []
        for key, label in (
            ("quantity", "Quantity"), ("previous_quantity", "Before"), ("new_quantity", "After"),
            ("imported_rows", "Imported"), ("skipped_rows", "Skipped"), ("row_count", "Rows"),
            ("revision", "Revision"), ("status", "Status"), ("workflow_name", "Workflow"),
        ):
            value = payload.get(key)
            if value not in (None, ""):
                parts.append(f"{label}: {value}")
        detail = " · ".join(parts) or action
    return subject[:500], detail[:2000], reference[:200]


def _base_business_events(*, business_id) -> QuerySet[AuditEvent]:
    return AuditEvent.objects.filter(payload__business_id=str(business_id)).select_related("actor")






def business_events_queryset(*, business, query: AuditQuery, governance_only: bool = False) -> QuerySet[AuditEvent]:
    qs = _base_business_events(business_id=business.id)
    if governance_only:
        governance_q = (
            Q(action__startswith="business.membership.") | Q(action__startswith="business.module-")
            | Q(action__startswith="business.user.") | Q(action__startswith="business.user-assignments.")
            | Q(action__startswith="business.role.") | Q(action__startswith="business.access-policy.")
            | Q(action__startswith="business.setup.") | Q(action__startswith="business.profile.")
            | Q(action__startswith="business.inventory-") | Q(action__startswith="business.inventory_")
            | Q(action__startswith="business.payroll-") | Q(action__startswith="business.organization.")
            | Q(action__startswith="business.integrations.")
        )
        qs = qs.filter(governance_q)
    if query.area != "all":
        area_prefixes = {
            "Access": ("business.membership.", "business.module-", "business.user.", "business.user-assignments.", "business.role.", "business.access-policy."),
            "Configuration": ("business.setup.", "business.profile.", "business.inventory-", "business.inventory_", "business.payroll-", "inventory.saved-view."),
            "Organization": ("business.organization.",),
            "Integration": ("business.integrations.", "inventory.accounting."),
            "Inventory": ("inventory.",),
            "System": (),
        }
        prefixes = area_prefixes[query.area]
        if prefixes:
            area_q = Q(pk__isnull=True)
            for prefix in prefixes:
                area_q |= Q(action__startswith=prefix)
            qs = qs.filter(area_q)
        else:
            known = (
                Q(action__startswith="business.membership.") | Q(action__startswith="business.module-")
                | Q(action__startswith="business.user.") | Q(action__startswith="business.user-assignments.")
                | Q(action__startswith="business.role.") | Q(action__startswith="business.access-policy.")
                | Q(action__startswith="business.setup.") | Q(action__startswith="business.profile.")
                | Q(action__startswith="business.inventory-") | Q(action__startswith="business.inventory_")
                | Q(action__startswith="business.payroll-") | Q(action__startswith="business.organization.")
                | Q(action__startswith="business.integrations.") | Q(action__startswith="inventory.")
            )
            qs = qs.exclude(known)
    return apply_common_filters(qs, query)


def apply_common_filters(qs: QuerySet[AuditEvent], query: AuditQuery) -> QuerySet[AuditEvent]:
    if query.actor_id:
        qs = qs.filter(actor_id=query.actor_id)
    if query.action:
        qs = qs.filter(action=query.action)
    if query.date_from:
        qs = qs.filter(created_at__gte=query.date_from)
    if query.date_to:
        qs = qs.filter(created_at__lte=query.date_to)
    if query.q:
        qs = qs.filter(
            Q(action__icontains=query.q) | Q(target_type__icontains=query.q) | Q(target_id__icontains=query.q)
            | Q(request_id__icontains=query.q) | Q(actor__username__icontains=query.q)
            | Q(actor__email__icontains=query.q) | Q(actor__full_name__icontains=query.q)
        )
    return qs.order_by("-created_at", "-id")


def serialize_event(event: AuditEvent, *, inventory: bool) -> dict:
    subject, detail, reference = _subject_detail(event)
    payload = event.payload or {}
    data = {
        "id": str(event.id),
        "occurredAt": event.created_at.isoformat(),
        "actorId": str(event.actor_id) if event.actor_id else None,
        "actor": _actor_label(event),
        "action": event.action,
        "subject": subject,
        "detail": detail,
        "reference": reference or None,
        "targetType": event.target_type,
        "targetId": event.target_id,
        "requestId": event.request_id or None,
        "ipAddress": str(event.ip_address) if event.ip_address else None,
    }
    if inventory:
        data["category"] = inventory_category(event.action, event.target_type)
        data["categoryLabel"] = INVENTORY_CATEGORY_LABELS[data["category"]]
    else:
        data["area"] = business_area(event.action)
    return data


def audit_csv(events: Iterable[AuditEvent], *, inventory: bool) -> bytes:
    buffer = io.StringIO(newline="")
    writer = csv.writer(buffer)
    if inventory:
        writer.writerow(["Date", "Actor", "Category", "Action", "Subject", "Detail", "Reference", "Request ID", "IP address", "User agent", "Target type", "Target ID"])
    else:
        writer.writerow(["Date", "Actor", "Area", "Action", "Subject", "Detail", "Reference", "Request ID", "Target type", "Target ID"])
    for event in events:
        row = serialize_event(event, inventory=inventory)
        if inventory:
            writer.writerow([
                row["occurredAt"], row["actor"], row["categoryLabel"], row["action"], row["subject"], row["detail"],
                row["reference"] or "", row["requestId"] or "", row["ipAddress"] or "", event.user_agent or "", row["targetType"], row["targetId"],
            ])
        else:
            writer.writerow([
                row["occurredAt"], row["actor"], row["area"], row["action"], row["subject"], row["detail"],
                row["reference"] or "", row["requestId"] or "", row["targetType"], row["targetId"],
            ])
    return buffer.getvalue().encode("utf-8-sig")
