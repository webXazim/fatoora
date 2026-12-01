from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from django.db import transaction
from django.utils import timezone
from rest_framework.exceptions import ValidationError

from apps.documents.enums import DocumentMode, DocumentStatus
from apps.documents.services.statuses import set_document_status
from apps.api.v1.common.phase2_workspace import (
    PHASE2_WORKSPACE,
    document_has_phase2_evidence,
    get_document_workspace_area,
)
from apps.zatca.services.phase2.audit import log_phase2_audit_event
from apps.zatca.services.phase2.business_lifecycle import build_phase2_business_lifecycle


ARCHIVABLE_PHASE2_STATUSES = {
    DocumentStatus.DRAFT,
    DocumentStatus.ISSUED,
    DocumentStatus.SENT,
    DocumentStatus.ACCEPTED,
    DocumentStatus.REJECTED,
    DocumentStatus.CANCELLED,
    DocumentStatus.VOID,
    DocumentStatus.EXPIRED,
    DocumentStatus.PAID,
    DocumentStatus.APPLIED,
    DocumentStatus.PARTIALLY_PAID,
    DocumentStatus.PARTIALLY_FULFILLED,
    DocumentStatus.FULFILLED,
}


@dataclass(frozen=True, slots=True)
class Phase2DocumentActionPolicy:
    applicable: bool
    can_edit: bool = True
    can_hard_delete: bool = True
    can_archive: bool = False
    can_delete_attachments: bool = True
    can_change_business_payload: bool = True
    destructive_action: str = "delete"
    destructive_action_label: str = "Delete"
    blocking_reason: str = ""
    delete_blocking_reason: str = ""
    archive_blocking_reason: str = ""
    immutable_reason: str = ""
    evidence_retained: bool = False
    has_zatca_record: bool = False
    has_submission_attempts: bool = False
    has_reporting_job: bool = False
    has_snapshot: bool = False
    has_official_artifacts: bool = False
    business_status: str = ""
    allowed_list_actions: tuple[str, ...] = field(default_factory=tuple)

    def as_dict(self) -> dict[str, Any]:
        return {
            "applicable": self.applicable,
            "can_edit": self.can_edit,
            "can_hard_delete": self.can_hard_delete,
            "can_archive": self.can_archive,
            "can_delete_attachments": self.can_delete_attachments,
            "can_change_business_payload": self.can_change_business_payload,
            "destructive_action": self.destructive_action,
            "destructive_action_label": self.destructive_action_label,
            "blocking_reason": self.blocking_reason,
            "delete_blocking_reason": self.delete_blocking_reason,
            "archive_blocking_reason": self.archive_blocking_reason,
            "immutable_reason": self.immutable_reason,
            "evidence_retained": self.evidence_retained,
            "has_zatca_record": self.has_zatca_record,
            "has_submission_attempts": self.has_submission_attempts,
            "has_reporting_job": self.has_reporting_job,
            "has_snapshot": self.has_snapshot,
            "has_official_artifacts": self.has_official_artifacts,
            "business_status": self.business_status,
            "allowed_list_actions": list(self.allowed_list_actions),
        }


def _norm(value: Any) -> str:
    return str(value or "").strip().lower()


def _is_phase2_document(document) -> bool:
    if document is None:
        return False
    if get_document_workspace_area(document) == PHASE2_WORKSPACE:
        return True
    return DocumentMode.is_zatca_phase2(getattr(document, "document_mode", None))


def _get_record(document):
    try:
        return getattr(document, "zatca_record", None)
    except Exception:
        return None


def _has_snapshot(document) -> bool:
    try:
        return getattr(document, "zatca_snapshot", None) is not None
    except Exception:
        return False


def _has_submission_attempts(record) -> bool:
    if record is None:
        return False
    try:
        return record.submission_attempts.exists()
    except Exception:
        return False


def _has_reporting_job(record) -> bool:
    if record is None:
        return False
    try:
        return getattr(record, "reporting_job", None) is not None
    except Exception:
        return False


def _has_official_artifacts(record) -> bool:
    if record is None:
        return False
    artifact_fields = (
        "xml_content",
        "cleared_xml_content",
        "xml_artifact_path",
        "signed_xml_artifact_path",
        "submitted_xml_artifact_path",
        "cleared_xml_artifact_path",
        "official_xml_hash",
        "payload_hash",
        "xml_hash",
        "previous_invoice_hash",
    )
    return any(str(getattr(record, field_name, "") or "").strip() for field_name in artifact_fields)


def _document_is_archived(document) -> bool:
    return _norm(getattr(document, "status", "")) == DocumentStatus.ARCHIVED or bool(getattr(document, "archived_at", None))


def build_phase2_document_action_policy(document, *, record=None) -> Phase2DocumentActionPolicy:
    if document is None or not _is_phase2_document(document):
        return Phase2DocumentActionPolicy(applicable=False)

    record = record if record is not None else _get_record(document)
    lifecycle = build_phase2_business_lifecycle(document, record=record)
    status = _norm(getattr(document, "status", "")) or DocumentStatus.DRAFT
    has_record = record is not None
    has_attempts = _has_submission_attempts(record)
    has_job = _has_reporting_job(record)
    has_snapshot = _has_snapshot(document)
    has_artifacts = _has_official_artifacts(record)
    has_evidence = bool(document_has_phase2_evidence(document) or has_attempts or has_job or has_snapshot or has_artifacts)
    locked = bool(getattr(document, "is_locked", False))
    immutable_record = bool(getattr(record, "is_immutable", False)) if record is not None else False
    archived = _document_is_archived(document)

    # Hard deletion is intentionally narrow. Once there is a ZATCA record,
    # frozen snapshot, submission job/attempt, XML artifact, or non-draft status,
    # the compliance row must be retained and archived instead of deleted.
    can_hard_delete = (
        status == DocumentStatus.DRAFT
        and not locked
        and not immutable_record
        and not has_record
        and not has_evidence
    )

    if can_hard_delete:
        delete_blocking_reason = ""
        destructive_action = "delete"
        destructive_action_label = "Delete draft"
    else:
        delete_blocking_reason = (
            "ZATCA Phase 2 records with onboarding, XML, reporting, submission, or issue evidence cannot be deleted. "
            "Archive the record or correct it with a credit/debit note instead."
        )
        destructive_action = "archive"
        destructive_action_label = "Archive record"

    can_archive = bool(
        not archived
        and status in ARCHIVABLE_PHASE2_STATUSES
        and (has_record or has_evidence or status != DocumentStatus.DRAFT or locked or immutable_record)
    )
    archive_blocking_reason = "" if can_archive else (
        "This Phase 2 draft has no retained evidence and can be deleted instead."
        if can_hard_delete else
        "This Phase 2 document is already archived or cannot be archived from its current state."
    )

    immutable_reason = ""
    if immutable_record:
        immutable_reason = "The linked ZATCA evidence record is immutable."
    elif locked:
        immutable_reason = "The document is locked by its compliance lifecycle."
    elif has_evidence and not can_hard_delete:
        immutable_reason = "ZATCA evidence exists and must be retained."

    evidence_locked = bool(has_evidence or has_attempts or has_job or has_snapshot or has_artifacts)
    can_edit = bool(lifecycle.editable and not archived and not evidence_locked)
    can_change_payload = can_edit
    allowed_actions = ["open"]
    if can_edit:
        allowed_actions.append("edit")
    if lifecycle.preview_allowed:
        allowed_actions.append("preview")
    if lifecycle.final_pdf_allowed:
        allowed_actions.append("download_pdf")
    if lifecycle.official_xml_allowed:
        allowed_actions.append("download_xml")
    allowed_actions.extend(action.key for action in lifecycle.allowed_actions)
    if can_archive:
        allowed_actions.append("archive")
    if can_hard_delete:
        allowed_actions.append("delete")

    return Phase2DocumentActionPolicy(
        applicable=True,
        can_edit=can_edit,
        can_hard_delete=can_hard_delete,
        can_archive=can_archive,
        can_delete_attachments=can_edit,
        can_change_business_payload=can_change_payload,
        destructive_action=destructive_action,
        destructive_action_label=destructive_action_label,
        blocking_reason=immutable_reason or delete_blocking_reason,
        delete_blocking_reason=delete_blocking_reason,
        archive_blocking_reason=archive_blocking_reason,
        immutable_reason=immutable_reason,
        evidence_retained=has_evidence,
        has_zatca_record=has_record,
        has_submission_attempts=has_attempts,
        has_reporting_job=has_job,
        has_snapshot=has_snapshot,
        has_official_artifacts=has_artifacts,
        business_status=lifecycle.business_status,
        allowed_list_actions=tuple(dict.fromkeys(allowed_actions)),
    )


def validate_phase2_hard_delete_allowed(document, *, actor=None, request=None) -> Phase2DocumentActionPolicy:
    policy = build_phase2_document_action_policy(document)
    if not policy.applicable:
        return policy
    if policy.can_hard_delete:
        return policy

    log_phase2_audit_event(
        actor=actor,
        action="zatca.phase2.delete_blocked",
        document=document,
        request=request,
        payload={
            "delete_blocking_reason": policy.delete_blocking_reason,
            "destructive_action": policy.destructive_action,
            "allowed_list_actions": list(policy.allowed_list_actions),
        },
    )
    raise ValidationError({
        "document": policy.delete_blocking_reason,
        "recommended_action": "archive_record" if policy.can_archive else "open_compliance_flow",
        "zatca_action_policy": policy.as_dict(),
    })


@transaction.atomic
def archive_phase2_document(document, *, actor=None, request=None, reason: str = "Archived from Phase 2 document register"):
    policy = build_phase2_document_action_policy(document)
    if not policy.applicable:
        raise ValidationError({"document": "Archive policy is available only for ZATCA Phase 2 documents."})
    if not policy.can_archive and _document_is_archived(document):
        return document
    if not policy.can_archive:
        raise ValidationError({
            "document": policy.archive_blocking_reason,
            "zatca_action_policy": policy.as_dict(),
        })

    previous_status = str(getattr(document, "status", "") or "")
    set_document_status(
        document=document,
        new_status=DocumentStatus.ARCHIVED,
        actor=actor,
        reason=reason,
        metadata={
            "source": "zatca_phase2_archive_action",
            "previous_status": previous_status,
            "business_status": policy.business_status,
            "evidence_retained": policy.evidence_retained,
        },
        allow_same_status=True,
    )
    if not getattr(document, "archived_at", None):
        document.archived_at = timezone.now()
    document.is_locked = True
    metadata = dict(getattr(document, "metadata", {}) or {})
    metadata["phase2_archived"] = True
    metadata["phase2_archived_at"] = document.archived_at.isoformat() if document.archived_at else ""
    metadata["phase2_delete_policy"] = "retained_not_deleted"
    document.metadata = metadata
    document.save(update_fields=["is_locked", "metadata", "archived_at", "updated_at"])

    log_phase2_audit_event(
        actor=actor,
        action="zatca.phase2.document_archived",
        document=document,
        request=request,
        payload={
            "previous_status": previous_status,
            "new_status": DocumentStatus.ARCHIVED,
            "evidence_retained": policy.evidence_retained,
            "delete_policy": "hard_delete_blocked_archive_only",
        },
    )
    return document


def validate_phase2_content_change_allowed(
    document,
    *,
    actor=None,
    request=None,
    change_type: str = "document",
) -> Phase2DocumentActionPolicy:
    """Block unsafe edits once a Phase 2 document has compliance evidence.

    `validate_document_mutable` protects locked/immutable rows. This policy closes
    the remaining production gap: a draft that already has ZATCA XML, a snapshot,
    submission attempt, or reporting job must not keep accepting payload or
    attachment changes through alternate API routes.
    """

    policy = build_phase2_document_action_policy(document)
    if not policy.applicable:
        return policy

    allowed = (
        policy.can_delete_attachments
        if change_type == "attachment"
        else policy.can_change_business_payload
    )
    if allowed:
        return policy

    reason = (
        policy.immutable_reason
        or policy.blocking_reason
        or "This ZATCA Phase 2 document has retained compliance evidence and cannot be changed. Archive it or create the required correction document instead."
    )
    log_phase2_audit_event(
        actor=actor,
        document=document,
        action="zatca.phase2.content_change_blocked",
        payload={
            "change_type": change_type,
            "business_status": policy.business_status,
            "reason": reason,
        },
        request=request,
    )
    raise ValidationError({"document": reason})
