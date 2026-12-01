from __future__ import annotations

import inspect
import re
from copy import deepcopy

from django.conf import settings
from rest_framework.exceptions import ValidationError

from apps.documents.enums import DocumentMode
from apps.documents.models import BusinessAccount, Document, DocumentDefinition
from apps.generation.services import GenerateDocumentService
from apps.documents.services.builder_payload import normalize_builder_payload
from apps.documents.services.sequences import DEFAULT_SEQUENCE_CONFIGS
from .phase2_workspace import PHASE2_WORKSPACE, get_document_workspace_area

IMMUTABLE_DOCUMENT_STATUSES = {
    str(value).strip().lower()
    for value in getattr(
        settings,
        "DOCGEN_IMMUTABLE_DOCUMENT_STATUSES",
        ("issued", "finalized", "cancelled", "void"),
    )
}

DRAFT_MINIMUM_REQUIRED_DEFINITION_CODES = set()
PHASE1_DUPLICATE_NUMBER_DEFINITION_CODES = {"vat_invoice", "credit_note", "debit_note"}


def validate_requested_format(requested_format: str) -> str:
    fmt = str(requested_format or "pdf").strip().lower()
    if fmt not in {"pdf", "docx"}:
        raise ValidationError(
            {"requested_format": "Requested format must be either 'pdf' or 'docx'."}
        )
    return fmt


def validate_pdf_variant(variant: str | None) -> str | None:
    if variant in (None, ""):
        return None

    normalized = str(variant or "").strip().lower()
    if normalized not in {"standard", "letterhead"}:
        raise ValidationError(
            {"variant": "PDF variant must be either 'standard' or 'letterhead'."}
        )
    return normalized


def payload_with_pdf_variant(payload: dict | None, variant: str | None) -> dict:
    next_payload = deepcopy(payload or {})
    normalized = validate_pdf_variant(variant)
    if not normalized:
        return next_payload

    print_settings = deepcopy(next_payload.get("print_settings") or {})
    margins = deepcopy(print_settings.get("margins_mm") or {})
    margins["top"] = 35 if normalized == "letterhead" else 10
    print_settings["variant"] = normalized
    print_settings["margins_mm"] = margins
    next_payload["print_settings"] = print_settings
    return next_payload


def validate_document_mutable(document: Document, *, action: str):
    metadata = getattr(document, "metadata", {}) or {}
    raw_workspace_area = str(metadata.get("workspace_area") or "").strip().lower()
    is_phase2_document = (
        DocumentMode.is_zatca_phase2(getattr(document, "document_mode", None))
        or get_document_workspace_area(document) == PHASE2_WORKSPACE
        or raw_workspace_area == PHASE2_WORKSPACE
        or metadata.get("phase2_isolated") is True
    )

    try:
        zatca_record = getattr(document, "zatca_record", None)
    except Exception:
        zatca_record = None
    if zatca_record is not None and getattr(zatca_record, "is_immutable", False):
        raise ValidationError(
            {"document": f"This document has an immutable ZATCA Phase 2 record and cannot be {action}. Issue a credit/debit note instead."}
        )

    if not is_phase2_document:
        return

    if getattr(document, "is_locked", False):
        raise ValidationError(
            {"document": f"This document is locked and cannot be {action}."}
        )

    status_value = str(getattr(document, "status", "") or "").strip().lower()
    if status_value and status_value in IMMUTABLE_DOCUMENT_STATUSES:
        raise ValidationError(
            {
                "document": (
                    f"Documents with status '{status_value}' cannot be {action}."
                )
            }
        )


def validate_manual_document_number(
    *,
    business: BusinessAccount,
    document_number: str | None,
    definition: DocumentDefinition | None = None,
    exclude_document_id=None,
    allow_duplicates: bool = False,
) -> str:
    normalized = normalize_manual_document_number(
        document_number=document_number,
        definition=definition,
    )
    if not normalized:
        return ""
    if allow_duplicates:
        return normalized

    queryset = Document.objects.filter(
        business=business,
        document_number__iexact=normalized,
    )
    if exclude_document_id is not None:
        queryset = queryset.exclude(pk=exclude_document_id)

    if queryset.exists():
        raise ValidationError(
            {
                "document_number": (
                    "This document number is already used in the current business."
                )
            }
        )

    return normalized


def _fallback_document_number_prefix(definition: DocumentDefinition | None) -> str:
    code = str(getattr(definition, "code", "") or "").strip().lower()
    if not code:
        return "DOC"

    parts = [part for part in code.replace("-", "_").split("_") if part]
    if not parts:
        return "DOC"

    if len(parts) == 1:
        return parts[0][:3].upper()

    return "".join(part[0].upper() for part in parts[:4])


def normalize_manual_document_number(
    *,
    document_number: str | None,
    definition: DocumentDefinition | None = None,
) -> str:
    normalized = str(document_number or "").strip()
    if not normalized:
        return ""

    compact_prefixed_number = re.match(r"^([A-Za-z]{2,4})\s*0*(\d+)$", normalized)
    if compact_prefixed_number:
        return f"{compact_prefixed_number.group(1).upper()}-{compact_prefixed_number.group(2)}"

    separated_prefixed_number = re.match(r"^([A-Za-z]{2,4})[-\s]+0*(\d+)$", normalized)
    if separated_prefixed_number:
        return f"{separated_prefixed_number.group(1).upper()}-{separated_prefixed_number.group(2)}"

    if any(character.isalpha() for character in normalized):
        return normalized

    definition_code = str(getattr(definition, "code", "") or "").strip().lower()
    prefix = getattr(DEFAULT_SEQUENCE_CONFIGS.get(definition_code), "prefix", "")
    prefix = str(prefix or _fallback_document_number_prefix(definition)).strip().upper()
    if not prefix:
        return normalized

    visible_number = normalized.lstrip("0") or normalized
    return f"{prefix}-{visible_number}"


def validate_template_version_matches_definition(*, template_version, definition):
    if template_version is None:
        return

    template = getattr(template_version, "template", None)
    if template is None or template.definition_id != definition.id:
        raise ValidationError(
            {
                "template_version": (
                    "Selected template version does not belong to the selected document definition."
                )
            }
        )


def _extract_document_number_from_payload(payload) -> str:
    if not isinstance(payload, dict):
        return ""

    for key in ("document_number", "invoice_number"):
        value = str(payload.get(key) or "").strip()
        if value:
            return value

    return ""


def _has_minimum_invoice_description(payload) -> bool:
    if not isinstance(payload, dict):
        return False

    items = payload.get("items")
    if not isinstance(items, list):
        return False

    for item in items:
        if isinstance(item, dict) and str(item.get("description") or "").strip():
            return True

    return False


def validate_minimum_draft_requirements(
    *,
    definition: DocumentDefinition,
    seller_party,
    buyer_party,
    document_number: str | None,
    input_payload,
    require_business_parties: bool = True,
):
    definition_code = str(getattr(definition, "code", "")
                          or "").strip().lower()
    if definition_code not in DRAFT_MINIMUM_REQUIRED_DEFINITION_CODES:
        return

    normalized_document_number = str(
        document_number or _extract_document_number_from_payload(
            input_payload) or ""
    ).strip()

    errors = {}

    if require_business_parties and seller_party is None:
        errors["seller_party"] = "Seller is required to save the draft."

    if require_business_parties and buyer_party is None:
        errors["buyer_party"] = "Buyer is required to save the draft."

    if not normalized_document_number:
        errors["document_number"] = "Invoice number is required to save the draft."

    if not _has_minimum_invoice_description(input_payload):
        errors["items"] = (
            "At least one invoice line description is required to save the draft."
        )

    if errors:
        raise ValidationError(errors)


def _invoke_service_callable(service_callable, **kwargs):
    try:
        signature = inspect.signature(service_callable)
    except (TypeError, ValueError):
        return service_callable(**kwargs)

    accepts_var_kwargs = any(
        parameter.kind == inspect.Parameter.VAR_KEYWORD
        for parameter in signature.parameters.values()
    )

    if accepts_var_kwargs:
        return service_callable(**kwargs)

    filtered_kwargs = {
        key: value
        for key, value in kwargs.items()
        if key in signature.parameters
    }
    return service_callable(**filtered_kwargs)


def run_document_generation(
    *,
    actor,
    document_code: str,
    payload,
    requested_format,
    template_version_id=None,
    request=None,
    existing_document=None,
    read_only: bool = False,
    side_effects: bool = True,
    create_generation_run: bool = True,
    update_status: bool = True,
    sync_money_flow: bool = True,
    sync_relations: bool = True,
    persist_output: bool = False,
    persist_artifact: bool = False,
):
    service = GenerateDocumentService()
    payload = normalize_builder_payload(definition_code=document_code, payload=payload or {})
    return _invoke_service_callable(
        service.execute,
        actor=actor,
        document_code=document_code,
        payload=payload,
        requested_format=requested_format,
        template_version_id=template_version_id,
        request=request,
        existing_document=existing_document,
        read_only=read_only,
        side_effects=side_effects,
        create_generation_run=create_generation_run,
        update_status=update_status,
        sync_money_flow=sync_money_flow,
        sync_relations=sync_relations,
        persist_output=persist_output,
        persist_artifact=persist_artifact,
    )


def run_document_render(
    *,
    actor,
    document_code: str,
    payload,
    requested_format,
    template_version_id=None,
    request=None,
    existing_document=None,
):
    """
    Return a generated file result object for preview/download flows.

    Preferred return shape:
    - filename
    - content
    - mime_type

    This should not return a Document instance.
    """
    service = GenerateDocumentService()
    payload = normalize_builder_payload(definition_code=document_code, payload=payload or {})

    render_callable = (
        getattr(service, "render_result", None)
        or getattr(service, "render_only", None)
        or getattr(service, "render", None)
        or getattr(service, "execute")
    )

    result = _invoke_service_callable(
        render_callable,
        actor=actor,
        document_code=document_code,
        payload=payload,
        requested_format=requested_format,
        template_version_id=template_version_id,
        request=request,
        existing_document=existing_document,
        read_only=True,
        side_effects=False,
        create_generation_run=False,
        update_status=False,
        sync_money_flow=False,
        sync_relations=False,
        persist_output=False,
        persist_artifact=False,
    )

    if isinstance(result, Document):
        raise ValidationError(
            {
                "generation": (
                    "Render flow returned a Document instance instead of a generated "
                    "file result. Ensure GenerateDocumentService.render_result() is used."
                ),
                "document_code": document_code,
                "requested_format": requested_format,
            }
        )

    filename = getattr(result, "filename", None)
    content = getattr(result, "content", None)
    mime_type = getattr(result, "mime_type", None)

    if content is None or not filename or not mime_type:
        raise ValidationError(
            {
                "generation": (
                    "Render flow did not return a valid generated file result."
                ),
                "document_code": document_code,
                "requested_format": requested_format,
            }
        )

    return result
