from __future__ import annotations

from apps.zatca.services.shared.helpers import serialize_json_safe


def _safe_audit_payload(payload):
    try:
        from apps.zatca.services.phase2.audit import redact_sensitive_payload
        return redact_sensitive_payload(serialize_json_safe(payload or {}))
    except Exception:
        return serialize_json_safe(payload or {})


def log_zatca_event(*, actor=None, action: str, document=None, payload=None, request=None):
    try:
        from apps.audits.services import AuditService
    except Exception:
        return None

    if document is None:
        return None

    return AuditService.log(
        actor=actor,
        action=action,
        target_type="Document",
        target_id=str(document.pk),
        payload=_safe_audit_payload(payload or {}),
        request=request,
    )
