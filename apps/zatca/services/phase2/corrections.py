from __future__ import annotations

from copy import deepcopy
from typing import Any, Callable

from django.db import transaction
from django.utils import timezone
from rest_framework.exceptions import ValidationError

from apps.documents.enums import DocumentMode, DocumentRelationType, DocumentStatus
from apps.documents.models import Document, DocumentRelation
from apps.documents.services.document_creation import create_document
from apps.documents.services.corrections import (
    create_credit_note_from_invoice,
    create_debit_note_from_invoice,
    reverse_invoice,
)
from apps.zatca.enums import (
    ZatcaComplianceStatus,
    ZatcaInvoiceKind,
    ZatcaInvoiceProfile,
)
from apps.zatca.selectors import get_record_for_document
from apps.zatca.services.phase2.business_lifecycle import build_phase2_business_lifecycle
from apps.zatca.services.phase2.document_boundary import document_mode_for_profile


_NUMBER_FIELDS = {
    "invoice_number",
    "document_number",
    "uuid",
    "zatca_uuid",
    "icv",
    "invoice_counter_value",
    "previous_invoice_hash",
    "pih",
    "hash",
    "xml_hash",
    "official_xml_hash",
}


def _copy_json(value: Any) -> dict[str, Any]:
    return deepcopy(value) if isinstance(value, dict) else {}


def _norm(value: Any) -> str:
    return str(value or "").strip().lower()


def _definition_code(document: Document) -> str:
    return _norm(getattr(getattr(document, "definition", None), "code", ""))


def _phase2_source_context(source_document: Document):
    if source_document is None or getattr(source_document, "pk", None) is None:
        raise ValidationError({"document": "A saved ZATCA Phase 2 source document is required."})
    if not DocumentMode.is_zatca_phase2(getattr(source_document, "document_mode", None)):
        raise ValidationError({"document": "This action is only available for isolated ZATCA Phase 2 documents."})
    record = get_record_for_document(source_document)
    if record is None:
        raise ValidationError({"zatca": "The source document has no ZATCA evidence record."})
    profile = getattr(record, "integration_profile", None)
    if profile is None:
        raise ValidationError({"zatca": "The source document has no ZATCA integration profile."})
    expected_mode = document_mode_for_profile(profile)
    if getattr(source_document, "document_mode", None) != expected_mode:
        raise ValidationError({"document_mode": "Source document mode does not match its ZATCA profile environment."})
    return record, profile, expected_mode


def _phase2_lane_from_record(source_document: Document, record) -> str:
    metadata = getattr(source_document, "metadata", None) or {}
    lane = _norm(metadata.get("phase2_lane"))
    if lane in {"b2b", "b2c"}:
        return lane
    if getattr(record, "invoice_profile", "") == ZatcaInvoiceProfile.STANDARD:
        return "b2b"
    if getattr(record, "invoice_profile", "") == ZatcaInvoiceProfile.SIMPLIFIED:
        return "b2c"
    return ""


def _stamp_phase2_correction_document(
    *,
    note: Document,
    source_document: Document,
    source_record,
    profile,
    expected_mode: str,
    correction_kind: str,
    actor=None,
) -> Document:
    lane = _phase2_lane_from_record(source_document, source_record)
    payload = _copy_json(getattr(note, "input_payload", None))
    payload.update({
        "source_document_id": str(source_document.id),
        "source_zatca_record_id": str(getattr(source_record, "id", "") or ""),
        "billing_reference_id": getattr(source_document, "document_number", "") or payload.get("reference_document_number") or "",
        "original_invoice_uuid": getattr(source_record, "canonical_payload", {}).get("uuid", "") if isinstance(getattr(source_record, "canonical_payload", None), dict) else "",
        "original_invoice_counter_value": getattr(source_record, "invoice_counter_value", 0) or 0,
    })

    metadata = _copy_json(getattr(note, "metadata", None))
    metadata.update({
        "workspace_area": "phase2",
        "workspace_label": "ZATCA Phase 2",
        "phase2_isolated": True,
        "zatca_environment": getattr(profile, "environment", "") or "",
        "phase2_lane": lane,
        "phase2_label": "B2B Clearance" if lane == "b2b" else "B2C Reporting" if lane == "b2c" else "ZATCA Phase 2",
        "invoice_profile": getattr(source_record, "invoice_profile", "") or "",
        "source_document_id": str(source_document.id),
        "source_document_number": getattr(source_document, "document_number", "") or "",
        "source_zatca_record_id": str(getattr(source_record, "id", "") or ""),
        "source_zatca_invoice_counter_value": getattr(source_record, "invoice_counter_value", 0) or 0,
        "correction_kind": correction_kind,
        "requires_phase2_submission": True,
        "phase2_payload_source": "correction_note_draft",
    })

    update_fields: list[str] = []
    if getattr(note, "document_mode", None) != expected_mode:
        note.document_mode = expected_mode
        update_fields.append("document_mode")
    if payload != (getattr(note, "input_payload", None) or {}):
        note.input_payload = payload
        update_fields.append("input_payload")
    if metadata != (getattr(note, "metadata", None) or {}):
        note.metadata = metadata
        update_fields.append("metadata")
    if update_fields:
        note.save(update_fields=[*update_fields, "updated_at"])

    DocumentRelation.objects.get_or_create(
        from_document=note,
        to_document=source_document,
        relation_type=DocumentRelationType.DERIVED_FROM,
        defaults={
            "created_by": actor if getattr(actor, "is_authenticated", False) else None,
            "metadata": {
                "purpose": "zatca_phase2_correction_note",
                "profile_id": str(getattr(profile, "id", "") or ""),
                "profile_environment": getattr(profile, "environment", "") or "",
            },
        },
    )
    return note


def _validate_phase2_note_source(*, source_document: Document):
    source_record, profile, expected_mode = _phase2_source_context(source_document)
    state = build_phase2_business_lifecycle(source_document, record=source_record)
    if getattr(source_record, "invoice_kind", "") != ZatcaInvoiceKind.INVOICE:
        raise ValidationError({"document": "Credit and debit notes can only be created from original invoice documents."})
    if not state.customer_copy_allowed:
        raise ValidationError({"document": "Create credit/debit notes only after the source invoice is issued or cleared."})
    return source_record, profile, expected_mode


def _create_phase2_note(
    *,
    actor,
    invoice: Document,
    reason: str = "",
    notes: str = "",
    note_date=None,
    correction_callable: Callable[..., Document],
    correction_kind: str,
) -> Document:
    source_record, profile, expected_mode = _validate_phase2_note_source(source_document=invoice)
    note = correction_callable(
        actor=actor,
        invoice=invoice,
        reason=reason,
        notes=notes,
        note_date=note_date,
    )
    return _stamp_phase2_correction_document(
        note=note,
        source_document=invoice,
        source_record=source_record,
        profile=profile,
        expected_mode=expected_mode,
        correction_kind=correction_kind,
        actor=actor,
    )


@transaction.atomic
def create_phase2_credit_note_from_invoice(*, actor, invoice: Document, reason: str = "", notes: str = "", note_date=None) -> Document:
    return _create_phase2_note(
        actor=actor,
        invoice=invoice,
        reason=reason,
        notes=notes,
        note_date=note_date,
        correction_callable=create_credit_note_from_invoice,
        correction_kind="credit_note",
    )


@transaction.atomic
def create_phase2_debit_note_from_invoice(*, actor, invoice: Document, reason: str = "", notes: str = "", note_date=None) -> Document:
    return _create_phase2_note(
        actor=actor,
        invoice=invoice,
        reason=reason,
        notes=notes,
        note_date=note_date,
        correction_callable=create_debit_note_from_invoice,
        correction_kind="debit_note",
    )


@transaction.atomic
def reverse_phase2_invoice(*, actor, invoice: Document, reason: str = "", notes: str = "", note_date=None) -> Document:
    source_record, profile, expected_mode = _validate_phase2_note_source(source_document=invoice)
    note = reverse_invoice(actor=actor, invoice=invoice, reason=reason, notes=notes, note_date=note_date)
    return _stamp_phase2_correction_document(
        note=note,
        source_document=invoice,
        source_record=source_record,
        profile=profile,
        expected_mode=expected_mode,
        correction_kind="credit_note",
        actor=actor,
    )


def _payload_without_official_numbering(source_document: Document) -> dict[str, Any]:
    payload = _copy_json(getattr(source_document, "input_payload", None) or getattr(source_document, "normalized_payload", None))
    for key in list(payload.keys()):
        if _norm(key) in _NUMBER_FIELDS:
            payload[key] = ""
    payload["corrected_from_document_id"] = str(source_document.id)
    payload["corrected_from_document_number"] = getattr(source_document, "document_number", "") or ""
    payload["correction_reason"] = payload.get("correction_reason") or "Corrected after ZATCA rejection"
    return payload


@transaction.atomic
def create_corrected_phase2_invoice_from_rejected_invoice(
    *,
    actor,
    source_document: Document,
    reason: str = "",
    notes: str = "",
) -> Document:
    """Create a new editable Phase 2 invoice draft from a rejected B2B invoice.

    This does not reuse the rejected invoice's UUID/hash/ICV. Those are assigned
    only when the corrected draft is submitted through the normal Phase 2 flow.
    """
    source_record, profile, expected_mode = _phase2_source_context(source_document)
    if _definition_code(source_document) != "vat_invoice" or getattr(source_record, "invoice_kind", "") != ZatcaInvoiceKind.INVOICE:
        raise ValidationError({"document": "Corrected invoice creation is only available for VAT invoice documents."})
    if getattr(source_record, "invoice_profile", "") != ZatcaInvoiceProfile.STANDARD:
        raise ValidationError({"document": "Use this action for rejected B2B standard tax invoices only."})
    if getattr(source_record, "compliance_status", "") not in {ZatcaComplianceStatus.PHASE2_REJECTED, ZatcaComplianceStatus.PHASE2_FAILED}:
        raise ValidationError({"document": "A corrected invoice can only be created after ZATCA rejection or failed B2B clearance."})

    lane = _phase2_lane_from_record(source_document, source_record) or "b2b"
    metadata = _copy_json(getattr(source_document, "metadata", None))
    metadata.update({
        "workspace_area": "phase2",
        "workspace_label": "ZATCA Phase 2",
        "phase2_isolated": True,
        "zatca_environment": getattr(profile, "environment", "") or "",
        "phase2_lane": lane,
        "phase2_label": "B2B Clearance",
        "invoice_profile": ZatcaInvoiceProfile.STANDARD,
        "corrected_from_document_id": str(source_document.id),
        "corrected_from_document_number": getattr(source_document, "document_number", "") or "",
        "corrected_from_zatca_record_id": str(getattr(source_record, "id", "") or ""),
        "corrected_from_icv": getattr(source_record, "invoice_counter_value", 0) or 0,
        "correction_reason": str(reason or "").strip() or "Corrected after ZATCA rejection",
        "correction_notes": str(notes or "").strip(),
        "requires_new_uuid_hash_icv_timestamp": True,
        "phase2_payload_source": "corrected_invoice_draft",
        "zatca_snapshot_id": "",
        "zatca_snapshot_hash": "",
        "zatca_snapshot_frozen_at": "",
    })

    corrected = create_document(
        business=source_document.business,
        actor=actor,
        definition=source_document.definition,
        template_version=source_document.template_version,
        seller_party=source_document.seller_party,
        buyer_party=source_document.buyer_party,
        title=f"Corrected invoice — {getattr(source_document, 'document_number', '') or source_document.title}",
        issue_date=timezone.localdate(),
        due_date=getattr(source_document, "due_date", None),
        currency=source_document.currency,
        status=DocumentStatus.DRAFT,
        input_payload=_payload_without_official_numbering(source_document),
        normalized_payload={},
        computed_snapshot={},
        ui_state=_copy_json(getattr(source_document, "ui_state", None)),
        metadata=metadata,
        assign_number=False,
        status_reason="Corrected Phase 2 invoice draft created after rejection",
    )
    corrected.document_mode = expected_mode
    corrected.document_number = ""
    corrected.save(update_fields=["document_mode", "document_number", "updated_at"])

    DocumentRelation.objects.create(
        from_document=corrected,
        to_document=source_document,
        relation_type=DocumentRelationType.REPLACES,
        created_by=actor if getattr(actor, "is_authenticated", False) else None,
        notes=str(reason or "").strip(),
        metadata={
            "purpose": "zatca_phase2_corrected_invoice",
            "source_zatca_record_id": str(getattr(source_record, "id", "") or ""),
            "profile_id": str(getattr(profile, "id", "") or ""),
            "profile_environment": getattr(profile, "environment", "") or "",
            "requires_new_uuid_hash_icv_timestamp": True,
        },
    )
    return corrected
