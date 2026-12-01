from __future__ import annotations

from typing import Any

from django.db.models import Q

from apps.documents.enums import DocumentMode
from apps.zatca.services.phase2.config import is_phase2_enabled as is_zatca_phase2_enabled

PHASE2_SUPPORTED_CODES = {"vat_invoice", "credit_note", "debit_note"}
PHASE2_WORKSPACE = "phase2"
PHASE1_WORKSPACE = "phase1"
PHASE2_LANE_B2B = "b2b"
PHASE2_LANE_B2C = "b2c"
PHASE2_PHASE_LEVEL = "phase2"

PHASE2_EVIDENCE_STATUSES = {
    "phase2_pending",
    "phase2_submitted",
    "phase2_accepted",
    "phase2_rejected",
    "phase2_failed",
}

PHASE2_METADATA_KEYS = {
    "workspace_area",
    "workspace_label",
    "phase2_isolated",
    "phase2_lane",
    "phase2_label",
    "document_mode",
    "document_mode_label",
    "zatca_environment",
}


def normalize_document_mode(value: Any) -> str:
    value = _normalize_str(value)
    if value in {DocumentMode.ZATCA_PHASE2_SANDBOX, "sandbox", "simulation", "test", "zatca_sandbox"}:
        return DocumentMode.ZATCA_PHASE2_SANDBOX
    if value in {DocumentMode.ZATCA_PHASE2_PRODUCTION, "production", "prod", "live", "zatca_production"}:
        return DocumentMode.ZATCA_PHASE2_PRODUCTION
    return DocumentMode.GENERAL


def document_mode_for_environment(value: Any) -> str:
    value = _normalize_str(value)
    if value == "production":
        return DocumentMode.ZATCA_PHASE2_PRODUCTION
    if value in {"sandbox", "simulation"}:
        return DocumentMode.ZATCA_PHASE2_SANDBOX
    return DocumentMode.ZATCA_PHASE2_SANDBOX


def _normalize_str(value: Any) -> str:
    return str(value or "").strip().lower()


def is_phase2_supported_code(code: str | None) -> bool:
    return _normalize_str(code) in PHASE2_SUPPORTED_CODES


def is_phase2_enabled() -> bool:
    return is_zatca_phase2_enabled()


def normalize_phase2_lane(value: Any) -> str:
    value = _normalize_str(value)
    if value in {"b2b", "standard", "clearance"}:
        return PHASE2_LANE_B2B
    if value in {"b2c", "simplified", "reporting"}:
        return PHASE2_LANE_B2C
    return ""


def normalize_workspace_area(value: Any) -> str:
    value = _normalize_str(value)
    if value in {"phase2", "zatca_phase2", "zatca-phase2", "zatca"}:
        return PHASE2_WORKSPACE
    if value in {"phase1", "default", "documents", "general"}:
        return PHASE1_WORKSPACE
    return ""


def is_truthy(value: Any) -> bool:
    return _normalize_str(value) in {"1", "true", "yes", "on"}


def _document_definition_code(document) -> str:
    return _normalize_str(getattr(getattr(document, "definition", None), "code", None))


def _metadata_for_document(document) -> dict[str, Any]:
    metadata = getattr(document, "metadata", {}) or {}
    return metadata if isinstance(metadata, dict) else {}


def document_has_phase2_metadata(document) -> bool:
    """Return True only when the document row itself is marked as a Phase 2 copy.

    This intentionally does not look at ZatcaDocumentRecord. A normal General
    Document can have a Phase 1 readiness record; that must not make preview,
    download, billing, or list filters behave like Phase 2.
    """
    metadata = _metadata_for_document(document)
    return (
        normalize_workspace_area(metadata.get("workspace_area")) == PHASE2_WORKSPACE
        or metadata.get("phase2_isolated") is True
        or normalize_document_mode(metadata.get("document_mode"))
        in {DocumentMode.ZATCA_PHASE2_SANDBOX, DocumentMode.ZATCA_PHASE2_PRODUCTION}
    )


def document_has_phase2_evidence(document) -> bool:
    """Detect actual Phase 2 evidence without classifying the document as Phase 2.

    This is used as a safety guard when deciding whether stale metadata can be
    cleared. It should not be used by normal General Documents preview/download
    routing because that would reintroduce Phase 2 contamination.
    """
    try:
        record = getattr(document, "zatca_record", None)
    except Exception:
        record = None

    if record is not None:
        # `phase_level=phase2` or an integration profile alone can be stale from an
        # earlier mixed-flow build. Treat only actual XML/submission evidence as
        # non-demotable so General Documents can recover without risking accepted
        # Phase 2 audit records.
        if _normalize_str(getattr(record, "compliance_status", None)) in PHASE2_EVIDENCE_STATUSES:
            return True
        if _normalize_str(getattr(record, "xml_content", None)):
            return True
        if _normalize_str(getattr(record, "signed_xml_artifact_path", None)):
            return True
        if _normalize_str(getattr(record, "submitted_xml_artifact_path", None)):
            return True
        if _normalize_str(getattr(record, "cleared_xml_artifact_path", None)):
            return True

    try:
        snapshot = getattr(document, "zatca_snapshot", None)
    except Exception:
        snapshot = None
    return snapshot is not None


def is_controlled_phase2_document(document) -> bool:
    if not is_phase2_enabled():
        return False
    if not is_phase2_supported_code(_document_definition_code(document)):
        return False
    document_mode = str(getattr(document, "document_mode", DocumentMode.GENERAL) or DocumentMode.GENERAL).strip()
    return DocumentMode.is_zatca_phase2(document_mode) or document_has_phase2_metadata(document)


def extract_phase2_workspace_request(request, *, payload: dict | None = None) -> dict[str, Any]:
    data = payload if isinstance(payload, dict) else {}
    metadata = data.get("metadata") if isinstance(data.get("metadata"), dict) else {}
    query_params = getattr(request, "query_params", {}) if request is not None else {}

    workspace_area = normalize_workspace_area(
        data.get("workspace_area")
        or data.get("document_area")
        or data.get("area")
        or metadata.get("workspace_area")
        or metadata.get("document_area")
        or metadata.get("area")
        or query_params.get("workspace_area")
        or query_params.get("document_area")
        or query_params.get("area")
        or query_params.get("workspace")
    )

    phase2_lane = normalize_phase2_lane(
        data.get("phase2_lane")
        or data.get("lane")
        or data.get("invoice_lane")
        or metadata.get("phase2_lane")
        or metadata.get("lane")
        or metadata.get("invoice_lane")
        or query_params.get("phase2_lane")
        or query_params.get("lane")
        or query_params.get("invoice_lane")
    )

    zatca_environment = _normalize_str(
        data.get("zatca_environment")
        or data.get("environment")
        or metadata.get("zatca_environment")
        or metadata.get("environment")
        or query_params.get("zatca_environment")
        or query_params.get("environment")
    )
    if zatca_environment not in {"sandbox", "simulation", "production"}:
        zatca_environment = ""

    requested_document_mode = normalize_document_mode(
        data.get("document_mode")
        or metadata.get("document_mode")
        or query_params.get("document_mode")
    )

    force_phase2 = (
        workspace_area == PHASE2_WORKSPACE
        or is_truthy(data.get("force_phase2"))
        or is_truthy(metadata.get("force_phase2"))
        or is_truthy(query_params.get("force_phase2"))
        or is_truthy(query_params.get("phase2"))
        or requested_document_mode in {DocumentMode.ZATCA_PHASE2_SANDBOX, DocumentMode.ZATCA_PHASE2_PRODUCTION}
    )

    if requested_document_mode == DocumentMode.GENERAL and force_phase2:
        requested_document_mode = document_mode_for_environment(zatca_environment)

    if not is_phase2_enabled():
        workspace_area = PHASE1_WORKSPACE if workspace_area == PHASE2_WORKSPACE else workspace_area
        phase2_lane = ""
        force_phase2 = False
        zatca_environment = ""
        requested_document_mode = DocumentMode.GENERAL

    return {
        "workspace_area": workspace_area,
        "phase2_lane": phase2_lane,
        "zatca_environment": zatca_environment,
        "document_mode": requested_document_mode,
        "force_phase2": force_phase2,
    }


def clear_phase2_metadata(metadata: dict[str, Any] | None) -> dict[str, Any]:
    cleaned = dict(metadata or {})
    for key in PHASE2_METADATA_KEYS:
        cleaned.pop(key, None)
    return cleaned


def build_phase2_document_metadata(*, document, requested: dict[str, Any] | None = None) -> dict[str, Any]:
    requested = requested or {}
    metadata = dict(getattr(document, "metadata", {}) or {})
    definition_code = _document_definition_code(document)
    if not is_phase2_supported_code(definition_code):
        return clear_phase2_metadata(metadata)
    if not is_phase2_enabled():
        return clear_phase2_metadata(metadata)

    workspace_area = normalize_workspace_area(requested.get("workspace_area"))
    phase2_lane = normalize_phase2_lane(requested.get("phase2_lane"))

    if requested.get("force_phase2") and not workspace_area:
        workspace_area = PHASE2_WORKSPACE

    if workspace_area == PHASE2_WORKSPACE:
        document_mode = normalize_document_mode(requested.get("document_mode"))
        if document_mode == DocumentMode.GENERAL:
            document_mode = document_mode_for_environment(requested.get("zatca_environment"))
        metadata["workspace_area"] = PHASE2_WORKSPACE
        metadata["workspace_label"] = "ZATCA Phase 2"
        metadata["phase2_isolated"] = True
        metadata["document_mode"] = document_mode
        metadata["zatca_environment"] = "production" if document_mode == DocumentMode.ZATCA_PHASE2_PRODUCTION else (requested.get("zatca_environment") or "sandbox")
    elif workspace_area == PHASE1_WORKSPACE:
        return clear_phase2_metadata(metadata)

    if phase2_lane:
        if workspace_area != PHASE2_WORKSPACE and not requested.get("force_phase2"):
            return metadata
        metadata["phase2_lane"] = phase2_lane
        metadata["phase2_label"] = "B2B Clearance" if phase2_lane == PHASE2_LANE_B2B else "B2C Reporting"
        metadata.setdefault("workspace_area", PHASE2_WORKSPACE)
        metadata.setdefault("workspace_label", "ZATCA Phase 2")
        metadata["phase2_isolated"] = True

    return metadata


def get_document_workspace_area(document) -> str:
    if is_controlled_phase2_document(document):
        return PHASE2_WORKSPACE
    return PHASE1_WORKSPACE


def get_document_phase2_lane(document) -> str:
    if get_document_workspace_area(document) != PHASE2_WORKSPACE:
        return ""

    metadata = _metadata_for_document(document)
    lane = normalize_phase2_lane(metadata.get("phase2_lane"))
    if lane:
        return lane

    try:
        zatca_record = getattr(document, "zatca_record", None)
    except Exception:
        zatca_record = None
    profile = _normalize_str(getattr(zatca_record, "invoice_profile", None))
    if profile == "standard":
        return PHASE2_LANE_B2B
    if profile == "simplified":
        return PHASE2_LANE_B2C
    return ""


def build_workspace_filter_q(*, workspace: str = "", lane: str = "") -> Q:
    workspace = normalize_workspace_area(workspace)
    lane = normalize_phase2_lane(lane)

    q = Q()
    if not is_phase2_enabled():
        if workspace == PHASE2_WORKSPACE:
            return Q(pk__isnull=True)
        workspace = PHASE1_WORKSPACE
        lane = ""

    if workspace == PHASE2_WORKSPACE:
        q &= (
            Q(document_mode__in=[DocumentMode.ZATCA_PHASE2_SANDBOX, DocumentMode.ZATCA_PHASE2_PRODUCTION])
            | Q(metadata__workspace_area=PHASE2_WORKSPACE)
            | Q(metadata__phase2_isolated=True)
        )
    elif workspace == PHASE1_WORKSPACE:
        q &= (
            Q(document_mode=DocumentMode.GENERAL)
            & (Q(metadata__workspace_area__isnull=True) | ~Q(metadata__workspace_area=PHASE2_WORKSPACE))
            & (Q(metadata__phase2_isolated__isnull=True) | Q(metadata__phase2_isolated=False))
        )

    if lane == PHASE2_LANE_B2B:
        q &= (
            Q(metadata__phase2_lane=PHASE2_LANE_B2B)
            | Q(zatca_record__phase_level=PHASE2_WORKSPACE, zatca_record__invoice_profile="standard")
        )
    elif lane == PHASE2_LANE_B2C:
        q &= (
            Q(metadata__phase2_lane=PHASE2_LANE_B2C)
            | Q(zatca_record__phase_level=PHASE2_WORKSPACE, zatca_record__invoice_profile="simplified")
        )

    return q
