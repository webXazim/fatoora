from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from django.db.models import Q

from apps.zatca.services.phase2.business_lifecycle import build_phase2_business_lifecycle
from apps.zatca.services.shared.helpers import serialize_json_safe


SENSITIVE_KEY_PARTS = {
    "authorization",
    "binarysecuritytoken",
    "certificate",
    "client_secret",
    "compliance_request_id",
    "csr",
    "otp",
    "password",
    "private_key",
    "secret",
    "token",
}

MAX_AUDIT_TEXT_LENGTH = 4000


@dataclass(frozen=True, slots=True)
class Phase2AuditEventRow:
    id: str
    action: str
    actor: str
    target_type: str
    target_id: str
    payload: dict[str, Any]
    created_at: Any

    def as_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "action": self.action,
            "actor": self.actor,
            "target_type": self.target_type,
            "target_id": self.target_id,
            "payload": self.payload,
            "created_at": self.created_at.isoformat() if self.created_at else None,
        }


def _is_sensitive_key(key: str) -> bool:
    normalized = str(key or "").strip().lower().replace("-", "_")
    compact = normalized.replace("_", "")
    return any(part in normalized or part in compact for part in SENSITIVE_KEY_PARTS)


def redact_sensitive_payload(value: Any, *, depth: int = 0) -> Any:
    """Return a JSON-safe payload suitable for audit logs and support screens.

    Official XML evidence is still stored separately as compliance evidence. Audit
    rows should be searchable and useful without leaking certificates, tokens,
    private keys, passwords, or transport authorization details.
    """
    if depth > 12:
        return "[truncated]"

    if isinstance(value, dict):
        redacted: dict[str, Any] = {}
        for raw_key, raw_value in value.items():
            key = str(raw_key)
            if _is_sensitive_key(key):
                redacted[key] = "[redacted]"
            else:
                redacted[key] = redact_sensitive_payload(raw_value, depth=depth + 1)
        return redacted

    if isinstance(value, (list, tuple, set)):
        return [redact_sensitive_payload(item, depth=depth + 1) for item in list(value)[:200]]

    if isinstance(value, str):
        if len(value) > MAX_AUDIT_TEXT_LENGTH:
            return f"{value[:MAX_AUDIT_TEXT_LENGTH]}...[truncated:{len(value)} chars]"
        return value

    return serialize_json_safe(value)


def build_phase2_audit_payload(*, document=None, record=None, payload: dict[str, Any] | None = None) -> dict[str, Any]:
    document = document or getattr(record, "document", None)
    record = record or getattr(document, "zatca_record", None) if document is not None else record
    business = getattr(document, "business", None) or getattr(record, "business", None)

    lifecycle = None
    if document is not None:
        try:
            lifecycle = build_phase2_business_lifecycle(document, record=record).as_dict()
        except Exception:
            lifecycle = None

    base = {
        "business_id": str(getattr(business, "id", "") or ""),
        "document_id": str(getattr(document, "id", "") or ""),
        "document_number": str(getattr(document, "document_number", "") or ""),
        "document_mode": str(getattr(document, "document_mode", "") or ""),
        "record_id": str(getattr(record, "id", "") or ""),
        "invoice_kind": str(getattr(record, "invoice_kind", "") or ""),
        "invoice_profile": str(getattr(record, "invoice_profile", "") or ""),
        "compliance_status": str(getattr(record, "compliance_status", "") or ""),
        "is_immutable": bool(getattr(record, "is_immutable", False)) if record is not None else bool(getattr(document, "is_locked", False)),
        "business_status": lifecycle.get("business_status") if isinstance(lifecycle, dict) else "",
    }
    if isinstance(payload, dict):
        base.update(payload)
    return redact_sensitive_payload(base)


def log_phase2_audit_event(*, actor=None, action: str, document=None, record=None, payload=None, request=None):
    try:
        from apps.audits.services import AuditService
    except Exception:
        return None

    document = document or getattr(record, "document", None)
    if document is None and record is None:
        return None

    target = document or record
    target_type = "ZATCA Phase 2 Document" if document is not None else "ZATCA Phase 2 Record"
    return AuditService.log(
        actor=actor,
        action=action,
        target_type=target_type,
        target_id=str(getattr(target, "pk", "")),
        payload=build_phase2_audit_payload(document=document, record=record, payload=payload or {}),
        request=request,
    )


def list_phase2_audit_events(*, document=None, record=None, limit: int = 100) -> list[dict[str, Any]]:
    try:
        from apps.audits.models import AuditEvent
    except Exception:
        return []

    document = document or getattr(record, "document", None)
    record_id = str(getattr(record, "id", "") or "")
    document_id = str(getattr(document, "id", "") or "")

    query = Q()
    if document_id:
        query |= Q(target_id=document_id) | Q(payload__document_id=document_id)
    if record_id:
        query |= Q(target_id=record_id) | Q(payload__record_id=record_id)
    if not query:
        return []

    limit = max(1, min(int(limit or 100), 300))
    rows = []
    for event in AuditEvent.objects.filter(query).select_related("actor").order_by("-created_at")[:limit]:
        actor = getattr(event, "actor", None)
        actor_label = (
            getattr(actor, "get_full_name", lambda: "")()
            or getattr(actor, "email", "")
            or getattr(actor, "username", "")
            or "System"
        )
        rows.append(
            Phase2AuditEventRow(
                id=str(event.id),
                action=event.action,
                actor=actor_label,
                target_type=event.target_type,
                target_id=event.target_id,
                payload=redact_sensitive_payload(event.payload or {}),
                created_at=event.created_at,
            ).as_dict()
        )
    return rows
