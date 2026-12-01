from __future__ import annotations

from typing import Any

from rest_framework.exceptions import ValidationError

from apps.documents.enums import DocumentMode
from apps.documents.models import Document
from apps.zatca.enums import ZatcaEnvironment
from apps.zatca.selectors import get_record_for_document


def _normalize(value: Any) -> str:
    return str(value or "").strip().lower()


def document_mode_for_profile(profile) -> str:
    environment = _normalize(getattr(profile, "environment", ""))
    if environment == ZatcaEnvironment.PRODUCTION:
        return DocumentMode.ZATCA_PHASE2_PRODUCTION
    if environment in {ZatcaEnvironment.SANDBOX, ZatcaEnvironment.SIMULATION}:
        return DocumentMode.ZATCA_PHASE2_SANDBOX
    raise ValidationError({"profile": "Unsupported ZATCA profile environment."})


def document_mode_label(value: str | None) -> str:
    value = str(value or DocumentMode.GENERAL).strip()
    return {
        DocumentMode.GENERAL: "General Document",
        DocumentMode.ZATCA_PHASE2_SANDBOX: "ZATCA Phase 2 Sandbox",
        DocumentMode.ZATCA_PHASE2_PRODUCTION: "ZATCA Phase 2 Production",
    }.get(value, "Unknown")


def is_zatca_document(document) -> bool:
    return DocumentMode.is_zatca_phase2(getattr(document, "document_mode", DocumentMode.GENERAL))


def audit_zatca_document_boundaries(*, business=None, profile=None) -> dict[str, Any]:
    """Read-only control-plane audit of Rust-owned Phase 2 document boundaries."""
    queryset = Document.objects.select_related("business", "definition").all()
    if business is not None:
        queryset = queryset.filter(business=business)
    if profile is not None:
        queryset = queryset.filter(zatca_record__integration_profile=profile)

    violations: list[dict[str, Any]] = []
    counts = {"general": 0, "zatca_phase2_sandbox": 0, "zatca_phase2_production": 0, "violations": 0}
    for document in queryset.iterator():
        mode = str(getattr(document, "document_mode", DocumentMode.GENERAL) or DocumentMode.GENERAL).strip()
        if mode in counts:
            counts[mode] += 1
        metadata = getattr(document, "metadata", {}) or {}
        record = get_record_for_document(document)
        record_profile = getattr(record, "integration_profile", None) if record is not None else None
        record_env = str(getattr(record_profile, "environment", "") or "").strip()
        issues: list[str] = []
        if metadata.get("workspace_area") == "phase2" and mode == DocumentMode.GENERAL:
            issues.append("metadata marks Phase 2 but document_mode is general")
        if record is not None and getattr(record, "phase_level", "") == "phase2" and mode == DocumentMode.GENERAL:
            issues.append("Phase 2 ZATCA record attached to General document")
        if record_env == ZatcaEnvironment.PRODUCTION and mode != DocumentMode.ZATCA_PHASE2_PRODUCTION:
            issues.append("production ZATCA record attached to non-production document")
        if record_env in {ZatcaEnvironment.SANDBOX, ZatcaEnvironment.SIMULATION} and mode == DocumentMode.ZATCA_PHASE2_PRODUCTION:
            issues.append("sandbox/simulation ZATCA record attached to production document")
        try:
            snapshot = document.zatca_snapshot
        except Exception:
            snapshot = None
        if mode in {DocumentMode.ZATCA_PHASE2_SANDBOX, DocumentMode.ZATCA_PHASE2_PRODUCTION}:
            if snapshot is None:
                issues.append("ZATCA Phase 2 document is missing a frozen business-content snapshot")
            else:
                if getattr(snapshot, "document_mode", "") != mode:
                    issues.append("frozen snapshot document_mode does not match document mode")
                if record_env and getattr(snapshot, "environment", "") != record_env:
                    issues.append("frozen snapshot environment does not match ZATCA record environment")
                if not getattr(snapshot, "frozen_canonical_payload", None):
                    issues.append("frozen snapshot has no canonical payload")
        if mode == DocumentMode.GENERAL and snapshot is not None:
            issues.append("General document should not have a ZATCA Phase 2 frozen snapshot")
        if issues:
            violations.append({
                "document_id": str(document.id),
                "document_number": getattr(document, "document_number", "") or "",
                "definition_code": getattr(getattr(document, "definition", None), "code", "") or "",
                "document_mode": mode,
                "record_id": str(getattr(record, "id", "") or "") if record is not None else "",
                "record_environment": record_env,
                "issues": issues,
            })
    counts["violations"] = len(violations)
    return {"ok": not violations, "counts": counts, "violations": violations}
