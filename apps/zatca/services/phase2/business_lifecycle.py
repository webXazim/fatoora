from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from apps.documents.enums import DocumentMode, DocumentStatus
from apps.zatca.services.phase2.reporting_queue import build_reporting_queue_state, ReportingQueueStateKey
from apps.zatca.enums import (
    ZatcaComplianceStatus,
    ZatcaEnvironment,
    ZatcaInvoiceKind,
    ZatcaInvoiceProfile,
    ZatcaSubmissionAction,
    ZatcaSubmissionStatus,
)


class Phase2BusinessStatus:
    DRAFT = "Draft"
    READY = "Ready"
    SUBMITTING = "Submitting"
    CLEARED = "Cleared"
    ISSUED = "Issued"
    REPORTED = "Reported"
    ACCEPTED_WITH_WARNINGS = "Accepted with warnings"
    REJECTED = "Rejected"
    REPORTING_FAILED = "Reporting failed"
    CANCELLED_BY_CREDIT_NOTE = "Cancelled by credit note"


@dataclass(frozen=True)
class Phase2Action:
    key: str
    label: str
    tone: str = "secondary"

    def as_dict(self) -> dict[str, str]:
        return {"key": self.key, "label": self.label, "tone": self.tone}


@dataclass(frozen=True)
class Phase2LifecycleState:
    applicable: bool
    business_status: str = ""
    business_status_key: str = ""
    invoice_profile: str = ""
    invoice_kind: str = ""
    lane: str = ""
    is_b2b: bool = False
    is_b2c: bool = False
    is_note: bool = False
    is_production: bool = False
    editable: bool = True
    preview_allowed: bool = True
    customer_copy_allowed: bool = False
    final_pdf_allowed: bool = False
    official_xml_allowed: bool = False
    send_allowed: bool = False
    can_create_credit_note: bool = False
    can_create_debit_note: bool = False
    can_retry_reporting: bool = False
    needs_attention: bool = False
    blocking_reason: str = ""
    allowed_actions: tuple[Phase2Action, ...] = field(default_factory=tuple)
    evidence: dict[str, Any] = field(default_factory=dict)
    reporting: dict[str, Any] = field(default_factory=dict)
    technical_status: str = ""
    message: str = ""

    def as_dict(self) -> dict[str, Any]:
        return {
            "applicable": self.applicable,
            "business_status": self.business_status,
            "business_status_key": self.business_status_key,
            "invoice_profile": self.invoice_profile,
            "invoice_kind": self.invoice_kind,
            "lane": self.lane,
            "is_b2b": self.is_b2b,
            "is_b2c": self.is_b2c,
            "is_note": self.is_note,
            "is_production": self.is_production,
            "editable": self.editable,
            "preview_allowed": self.preview_allowed,
            "customer_copy_allowed": self.customer_copy_allowed,
            "final_pdf_allowed": self.final_pdf_allowed,
            "official_xml_allowed": self.official_xml_allowed,
            "send_allowed": self.send_allowed,
            "can_create_credit_note": self.can_create_credit_note,
            "can_create_debit_note": self.can_create_debit_note,
            "can_retry_reporting": self.can_retry_reporting,
            "needs_attention": self.needs_attention,
            "blocking_reason": self.blocking_reason,
            "allowed_actions": [action.as_dict() for action in self.allowed_actions],
            "allowed_action_keys": [action.key for action in self.allowed_actions],
            "evidence": self.evidence,
            "reporting": self.reporting,
            "technical_status": self.technical_status,
            "message": self.message,
        }


def _norm(value: Any) -> str:
    return str(value or "").strip().lower()


def _safe_latest_attempt(record, *, action: str | None = None):
    if record is None:
        return None
    try:
        queryset = record.submission_attempts.all().order_by("-submitted_at", "-created_at")
        if action:
            queryset = queryset.filter(action=action)
        return queryset.first()
    except Exception:
        return None


def _safe_reporting_job(record):
    if record is None:
        return None
    try:
        return getattr(record, "reporting_job", None)
    except Exception:
        return None


def _has_warning_attempt(attempt) -> bool:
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


def _document_is_phase2(document) -> bool:
    if document is None:
        return False
    mode = getattr(document, "document_mode", DocumentMode.GENERAL)
    if DocumentMode.is_zatca_phase2(mode):
        return True
    metadata = getattr(document, "metadata", None) or {}
    if isinstance(metadata, dict):
        return _norm(metadata.get("workspace_area")) == "phase2" or metadata.get("phase2_isolated") is True
    return False


def _status_key(label: str) -> str:
    return _norm(label).replace(" ", "_")


def _infer_profile(record, document):
    profile = getattr(record, "integration_profile", None) if record is not None else None
    if profile is not None:
        return profile
    return None


def _infer_invoice_profile(record, document) -> str:
    value = _norm(getattr(record, "invoice_profile", "") if record is not None else "")
    if value in {ZatcaInvoiceProfile.STANDARD, ZatcaInvoiceProfile.SIMPLIFIED}:
        return value
    metadata = getattr(document, "metadata", None) or {}
    if isinstance(metadata, dict):
        lane = _norm(metadata.get("phase2_lane"))
        profile = _norm(metadata.get("invoice_profile"))
        if lane == "b2b" or profile == "standard":
            return ZatcaInvoiceProfile.STANDARD
        if lane == "b2c" or profile == "simplified":
            return ZatcaInvoiceProfile.SIMPLIFIED
    return ""


def _infer_invoice_kind(record, document) -> str:
    value = _norm(getattr(record, "invoice_kind", "") if record is not None else "")
    if value:
        return value
    definition_code = _norm(getattr(getattr(document, "definition", None), "code", ""))
    if definition_code in {ZatcaInvoiceKind.CREDIT_NOTE, "credit-note", "creditnote"}:
        return ZatcaInvoiceKind.CREDIT_NOTE
    if definition_code in {ZatcaInvoiceKind.DEBIT_NOTE, "debit-note", "debitnote"}:
        return ZatcaInvoiceKind.DEBIT_NOTE
    return ZatcaInvoiceKind.INVOICE


def _has_official_xml(record, *, require_cleared: bool = False, is_production: bool = False) -> bool:
    if record is None:
        return False
    if require_cleared:
        if str(getattr(record, "cleared_xml_artifact_path", "") or "").strip():
            return True
        if str(getattr(record, "cleared_xml_content", "") or "").strip():
            return True
        # Live simulation follows the same evidence rules as production. Locally
        # signed XML alone must not be presented as an authority-cleared invoice.
        return False
    return bool(
        str(getattr(record, "cleared_xml_artifact_path", "") or "").strip()
        or str(getattr(record, "cleared_xml_content", "") or "").strip()
        or str(getattr(record, "submitted_xml_artifact_path", "") or "").strip()
        or str(getattr(record, "signed_xml_artifact_path", "") or "").strip()
        or str(getattr(record, "xml_content", "") or "").strip()
    )


def _actions(*keys: str) -> tuple[Phase2Action, ...]:
    labels = {
        "save_draft": ("Save draft", "secondary"),
        "preview": ("Preview", "secondary"),
        "submit_for_clearance": ("Submit for clearance", "primary"),
        "issue_invoice": ("Issue invoice", "primary"),
        "submit_note_to_zatca": ("Submit note to ZATCA", "primary"),
        "print": ("Print", "secondary"),
        "download_pdf": ("Download PDF", "secondary"),
        "download_xml": ("Download XML", "secondary"),
        "send_to_customer": ("Send to customer", "primary"),
        "create_credit_note": ("Create credit note", "secondary"),
        "create_debit_note": ("Create debit note", "secondary"),
        "view_zatca_errors": ("View ZATCA errors", "danger"),
        "create_corrected_invoice": ("Create corrected invoice", "primary"),
        "view_issue": ("View issue", "danger"),
        "retry_reporting": ("Retry reporting", "primary"),
    }
    return tuple(Phase2Action(key=key, label=labels[key][0], tone=labels[key][1]) for key in keys if key in labels)


def build_phase2_business_lifecycle(document, record=None) -> Phase2LifecycleState:
    """Business-facing ZATCA Phase 2 lifecycle evaluator.

    This is the single source of truth for customer UI actions. Technical details
    remain on the record/attempt models and admin evidence pages.
    """
    if document is None or not _document_is_phase2(document):
        return Phase2LifecycleState(applicable=False)

    if record is None:
        try:
            record = getattr(document, "zatca_record", None)
        except Exception:
            record = None

    profile = _infer_profile(record, document)
    environment = _norm(getattr(profile, "environment", "") if profile is not None else "")
    if not environment:
        mode = _norm(getattr(document, "document_mode", ""))
        environment = ZatcaEnvironment.PRODUCTION if "production" in mode else ""
    is_production = environment == ZatcaEnvironment.PRODUCTION

    invoice_profile = _infer_invoice_profile(record, document)
    invoice_kind = _infer_invoice_kind(record, document)
    is_b2b = invoice_profile == ZatcaInvoiceProfile.STANDARD
    is_b2c = invoice_profile == ZatcaInvoiceProfile.SIMPLIFIED
    is_note = invoice_kind in {ZatcaInvoiceKind.CREDIT_NOTE, ZatcaInvoiceKind.DEBIT_NOTE}
    lane = "b2b" if is_b2b else "b2c" if is_b2c else ""

    technical_status = _norm(getattr(record, "compliance_status", "") if record is not None else "")
    document_status = _norm(getattr(document, "status", ""))
    immutable = bool(getattr(record, "is_immutable", False) if record is not None else False) or bool(getattr(document, "is_locked", False))

    latest_attempt = _safe_latest_attempt(record)
    clearance_attempt = _safe_latest_attempt(record, action=ZatcaSubmissionAction.CLEARANCE)
    reporting_attempt = _safe_latest_attempt(record, action=ZatcaSubmissionAction.REPORTING)
    reporting_job = _safe_reporting_job(record)

    has_any_xml = _has_official_xml(record)
    has_cleared_xml = _has_official_xml(record, require_cleared=True, is_production=is_production)
    has_warnings = _has_warning_attempt(latest_attempt) or _has_warning_attempt(clearance_attempt) or _has_warning_attempt(reporting_attempt)

    reporting_queue_state = build_reporting_queue_state(reporting_job)
    reporting_status = _norm(getattr(reporting_job, "status", "") if reporting_job is not None else "")
    reporting_overdue = bool(reporting_queue_state.is_overdue)
    reporting_retryable = bool(reporting_queue_state.can_retry_now or getattr(reporting_attempt, "is_retryable", False) if reporting_attempt is not None else reporting_queue_state.can_retry_now)

    status_label = Phase2BusinessStatus.DRAFT
    blocking_reason = ""
    customer_copy_allowed = False
    final_pdf_allowed = False
    official_xml_allowed = False
    can_retry_reporting = False
    needs_attention = False

    if document_status == DocumentStatus.CANCELLED:
        status_label = Phase2BusinessStatus.CANCELLED_BY_CREDIT_NOTE
    elif technical_status == ZatcaComplianceStatus.PHASE2_REJECTED:
        status_label = Phase2BusinessStatus.REJECTED
        needs_attention = True
        blocking_reason = "ZATCA rejected this document. Create a corrected invoice/note instead of editing the locked document."
    elif technical_status == ZatcaComplianceStatus.PHASE2_FAILED:
        if is_b2c:
            status_label = Phase2BusinessStatus.REPORTING_FAILED
            customer_copy_allowed = True
            final_pdf_allowed = document_status == DocumentStatus.ISSUED or bool(getattr(document, "issued_at", None))
            official_xml_allowed = has_any_xml
            can_retry_reporting = reporting_retryable
            needs_attention = True
            blocking_reason = reporting_queue_state.retry_locked_reason or "Reporting failed. The issued customer copy remains available; review the issue and retry reporting when safe."
        else:
            status_label = Phase2BusinessStatus.REJECTED
            needs_attention = True
            blocking_reason = "Clearance failed. Do not share this B2B invoice; create a corrected invoice."
    elif technical_status == ZatcaComplianceStatus.PHASE2_ACCEPTED:
        if is_b2b:
            if has_cleared_xml:
                status_label = Phase2BusinessStatus.ACCEPTED_WITH_WARNINGS if has_warnings else Phase2BusinessStatus.CLEARED
                customer_copy_allowed = True
                final_pdf_allowed = True
                official_xml_allowed = True
            else:
                from apps.zatca.services.phase2.clearance_disabled import accepted_clearance_disabled_reporting
                reported = accepted_clearance_disabled_reporting(record)
                if reported:
                    status_label = Phase2BusinessStatus.ACCEPTED_WITH_WARNINGS if has_warnings else Phase2BusinessStatus.REPORTED
                    customer_copy_allowed = True
                    final_pdf_allowed = True
                    official_xml_allowed = has_any_xml
                else:
                    status_label = Phase2BusinessStatus.SUBMITTING
                    blocking_reason = "Clearance response is incomplete. Final B2B sharing is blocked until official cleared XML/stamp evidence is stored."
        elif is_b2c:
            status_label = Phase2BusinessStatus.ACCEPTED_WITH_WARNINGS if has_warnings else Phase2BusinessStatus.REPORTED
            customer_copy_allowed = True
            final_pdf_allowed = True
            official_xml_allowed = has_any_xml
        else:
            status_label = Phase2BusinessStatus.ACCEPTED_WITH_WARNINGS if has_warnings else Phase2BusinessStatus.REPORTED
            customer_copy_allowed = True
            final_pdf_allowed = True
            official_xml_allowed = has_any_xml
    elif technical_status in {ZatcaComplianceStatus.PHASE2_SUBMITTED, ZatcaComplianceStatus.PHASE2_PENDING}:
        if is_b2c and (document_status == DocumentStatus.ISSUED or getattr(document, "issued_at", None)):
            if reporting_queue_state.key in {ReportingQueueStateKey.OVERDUE, ReportingQueueStateKey.FAILED_NEEDS_ATTENTION, ReportingQueueStateKey.REJECTED_NEEDS_CORRECTION}:
                status_label = Phase2BusinessStatus.REPORTING_FAILED
                can_retry_reporting = bool(reporting_queue_state.can_retry_now)
            else:
                status_label = Phase2BusinessStatus.ISSUED
            customer_copy_allowed = True
            final_pdf_allowed = True
            official_xml_allowed = has_any_xml
            needs_attention = bool(reporting_queue_state.needs_attention)
            blocking_reason = reporting_queue_state.retry_locked_reason or (
                "Reporting is overdue. The customer copy remains available; review the issue immediately."
                if reporting_overdue else
                "Reporting is due soon. Confirm the background worker is running."
                if reporting_queue_state.is_at_risk else
                ""
            )
        else:
            status_label = Phase2BusinessStatus.SUBMITTING
            blocking_reason = "Official XML is not available until ZATCA clearance completes; the customer copy cannot be shared yet." if is_b2b else "Submission is being processed."
    elif technical_status in {ZatcaComplianceStatus.PHASE1_READY, ZatcaComplianceStatus.DRAFT, ""}:
        status_label = Phase2BusinessStatus.READY if technical_status == ZatcaComplianceStatus.PHASE1_READY else Phase2BusinessStatus.DRAFT
    elif technical_status == ZatcaComplianceStatus.PHASE1_INVALID:
        status_label = Phase2BusinessStatus.DRAFT
        needs_attention = True
        blocking_reason = "Fix invoice validation issues before submitting to ZATCA."

    if status_label == Phase2BusinessStatus.CANCELLED_BY_CREDIT_NOTE:
        actions = _actions("download_pdf", "download_xml") if final_pdf_allowed or official_xml_allowed else _actions("preview")
    elif status_label in {Phase2BusinessStatus.DRAFT, Phase2BusinessStatus.READY} and not immutable:
        if is_note:
            actions = _actions("save_draft", "preview", "submit_note_to_zatca")
        elif is_b2b:
            actions = _actions("save_draft", "preview", "submit_for_clearance")
        elif is_b2c:
            actions = _actions("save_draft", "preview", "issue_invoice")
        else:
            actions = _actions("save_draft", "preview")
    elif status_label == Phase2BusinessStatus.SUBMITTING:
        actions = _actions("preview")
    elif status_label in {Phase2BusinessStatus.CLEARED, Phase2BusinessStatus.REPORTED, Phase2BusinessStatus.ACCEPTED_WITH_WARNINGS}:
        base_keys = ["download_pdf", "download_xml", "send_to_customer"]
        if invoice_kind == ZatcaInvoiceKind.INVOICE:
            base_keys.extend(["create_credit_note", "create_debit_note"])
        actions = _actions(*base_keys)
    elif status_label == Phase2BusinessStatus.ISSUED:
        base_keys = ["print", "download_pdf", "send_to_customer"]
        if can_retry_reporting:
            base_keys.insert(0, "retry_reporting")
        if invoice_kind == ZatcaInvoiceKind.INVOICE:
            base_keys.extend(["create_credit_note", "create_debit_note"])
        actions = _actions(*base_keys)
    elif status_label == Phase2BusinessStatus.REPORTING_FAILED:
        base_keys = ["view_issue"]
        if can_retry_reporting:
            base_keys.append("retry_reporting")
        base_keys.extend(["print", "download_pdf", "send_to_customer"])
        if invoice_kind == ZatcaInvoiceKind.INVOICE:
            base_keys.extend(["create_credit_note", "create_debit_note"])
        actions = _actions(*base_keys)
    elif status_label == Phase2BusinessStatus.REJECTED:
        if (is_b2b or is_b2c) and invoice_kind == ZatcaInvoiceKind.INVOICE:
            actions = _actions("view_zatca_errors", "create_corrected_invoice")
        else:
            actions = _actions("view_zatca_errors")
    else:
        actions = _actions("preview")

    can_create_notes = customer_copy_allowed and invoice_kind == ZatcaInvoiceKind.INVOICE

    return Phase2LifecycleState(
        applicable=True,
        business_status=status_label,
        business_status_key=_status_key(status_label),
        invoice_profile=invoice_profile,
        invoice_kind=invoice_kind,
        lane=lane,
        is_b2b=is_b2b,
        is_b2c=is_b2c,
        is_note=is_note,
        is_production=is_production,
        editable=(not immutable and status_label in {Phase2BusinessStatus.DRAFT, Phase2BusinessStatus.READY}),
        preview_allowed=True,
        customer_copy_allowed=customer_copy_allowed,
        final_pdf_allowed=final_pdf_allowed,
        official_xml_allowed=official_xml_allowed,
        send_allowed=customer_copy_allowed,
        can_create_credit_note=can_create_notes,
        can_create_debit_note=can_create_notes,
        can_retry_reporting=can_retry_reporting,
        needs_attention=needs_attention,
        blocking_reason=blocking_reason,
        allowed_actions=actions,
        evidence={
            "has_signed_xml": bool(str(getattr(record, "signed_xml_artifact_path", "") if record is not None else "").strip()),
            "has_submitted_xml": bool(str(getattr(record, "submitted_xml_artifact_path", "") if record is not None else "").strip()),
            "has_cleared_xml": has_cleared_xml,
            "has_any_xml": has_any_xml,
            "invoice_counter_value": getattr(record, "invoice_counter_value", 0) if record is not None else 0,
            "official_xml_hash": getattr(record, "official_xml_hash", "") if record is not None else "",
        },
        reporting={
            "status": reporting_status,
            "first_due_at": getattr(reporting_job, "first_due_at", None).isoformat() if getattr(reporting_job, "first_due_at", None) else None,
            "next_attempt_at": getattr(reporting_job, "next_attempt_at", None).isoformat() if getattr(reporting_job, "next_attempt_at", None) else None,
            "is_overdue": reporting_overdue,
            "attempt_count": getattr(reporting_job, "attempt_count", 0) if reporting_job is not None else 0,
            "queue_state": reporting_queue_state.as_dict(),
            "queue_status": reporting_queue_state.key,
            "queue_status_label": reporting_queue_state.label,
            "next_action_label": reporting_queue_state.next_action_label,
            "can_retry_now": reporting_queue_state.can_retry_now,
            "is_at_risk": reporting_queue_state.is_at_risk,
        },
        technical_status=technical_status,
        message=str(getattr(record, "last_compliance_message", "") if record is not None else ""),
    )


def build_phase2_business_lifecycle_dict(document, record=None) -> dict[str, Any]:
    return build_phase2_business_lifecycle(document, record=record).as_dict()


def document_customer_pdf_allowed(document, record=None) -> bool:
    state = build_phase2_business_lifecycle(document, record=record)
    return not state.applicable or state.final_pdf_allowed


def document_official_xml_allowed(document, record=None) -> bool:
    state = build_phase2_business_lifecycle(document, record=record)
    return bool(state.applicable and state.official_xml_allowed)
