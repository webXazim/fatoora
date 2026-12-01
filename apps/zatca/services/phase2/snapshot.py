from __future__ import annotations

from copy import deepcopy

from rest_framework.exceptions import ValidationError

from apps.documents.models import Document
from apps.zatca.models import ZatcaDocumentSnapshot
from apps.zatca.services.phase2.document_boundary import document_mode_for_profile


def get_zatca_snapshot(document: Document) -> ZatcaDocumentSnapshot | None:
    try:
        return document.zatca_snapshot
    except ZatcaDocumentSnapshot.DoesNotExist:
        return None


def ensure_zatca_document_snapshot(*, document: Document, profile=None, actor=None) -> ZatcaDocumentSnapshot:
    """Read/validate a snapshot created by the authoritative Rust runtime.

    Django deliberately cannot create or mutate ZATCA business snapshots.
    """
    snapshot = get_zatca_snapshot(document)
    if snapshot is None:
        raise ValidationError({'snapshot': 'ZATCA Phase 2 document is missing its Rust-frozen snapshot.'})
    if profile is not None:
        expected_mode = document_mode_for_profile(profile)
        if snapshot.environment != getattr(profile, 'environment', None) or snapshot.document_mode != expected_mode:
            raise ValidationError({'snapshot': 'Frozen ZATCA snapshot does not match the selected profile/environment.'})
    return snapshot


def canonical_payload_from_snapshot(*, document: Document, profile=None, actor=None) -> dict:
    snapshot = ensure_zatca_document_snapshot(document=document, profile=profile)
    payload = deepcopy(snapshot.frozen_canonical_payload) if isinstance(snapshot.frozen_canonical_payload, dict) else {}
    if not payload:
        raise ValidationError({'snapshot': 'Frozen ZATCA snapshot has no canonical payload.'})
    return payload
