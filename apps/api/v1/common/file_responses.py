from __future__ import annotations

import base64
import re
from html import escape
from urllib.parse import quote

from django.http import FileResponse, HttpResponse
from rest_framework.exceptions import ValidationError

from apps.documents.enums import DocumentStatus
from apps.documents.models import Document, DocumentArtifact

DOWNLOADABLE_DOCUMENT_STATUSES = {
    DocumentStatus.ISSUED,
    DocumentStatus.SENT,
    DocumentStatus.ACCEPTED,
    DocumentStatus.PARTIALLY_FULFILLED,
    DocumentStatus.FULFILLED,
    DocumentStatus.PARTIALLY_PAID,
    DocumentStatus.PAID,
    DocumentStatus.APPLIED,
    DocumentStatus.ARCHIVED,
}


def _document_download_filename(document, fmt: str, output_metadata=None) -> str:
    definition = getattr(document, "definition", None)
    code = str(getattr(definition, "code", "") or "").strip()
    label = (
        " ".join("VAT" if word.lower() == "vat" else word.capitalize() for word in code.split("_"))
        if code else str(getattr(definition, "name", "") or "Document")
    )

    def component(value, fallback):
        return re.sub(r"[^A-Za-z0-9_-]+", "_", str(value or "").strip()).strip("_-")[:80] or fallback

    identity = component(getattr(document, "document_number", ""), str(getattr(document, "id", "document")))
    metadata = output_metadata if isinstance(output_metadata, dict) else {}
    output = metadata.get("output_snapshot") or metadata.get("output") or {}
    suffix = ""
    if fmt == "pdf" and isinstance(output, dict) and output.get("paper_layout") == "letterhead":
        suffix = "-blank-letterhead" if output.get("letterhead_selection") == "blank" else "-letterhead"
    extension = fmt if fmt in {"pdf", "docx"} else "bin"
    return f"{component(label, 'Document')}_{identity}{suffix}.{extension}"


def document_can_be_downloaded(document: Document) -> bool:
    # ZATCA Phase 2 documents have stricter business gates than normal PDFs:
    # B2B can only be shared after clearance; B2C can be shared after issue
    # while reporting continues in the background. Keep this decision centralized.
    try:
        from apps.zatca.services.phase2.business_lifecycle import document_customer_pdf_allowed

        metadata = getattr(document, "metadata", None) or {}
        mode = str(getattr(document, "document_mode", "") or "").strip().lower()
        if (
            mode in {"zatca_phase2_sandbox", "zatca_phase2_production"}
            or str(metadata.get("workspace_area") or "").strip().lower() == "phase2"
            or metadata.get("phase2_isolated") is True
        ):
            return document_customer_pdf_allowed(document)
    except Exception:
        # Fall back to the legacy rule rather than breaking general downloads if
        # the optional ZATCA app is not available during a non-ZATCA deployment.
        pass

    status = str(getattr(document, "status", "") or "").strip().lower()
    if status in DOWNLOADABLE_DOCUMENT_STATUSES:
        return True

    metadata = getattr(document, "metadata", None) or {}
    if bool(metadata.get("render_as_final")):
        return True

    source_status = str(
        metadata.get("source_document_status") or ""
    ).strip().lower()
    return source_status in DOWNLOADABLE_DOCUMENT_STATUSES


def validate_document_downloadable(document: Document) -> None:
    if document_can_be_downloaded(document):
        return

    raise ValidationError(
        {
            "download": (
                "Download is available only after the document is issued. "
                "Use preview while the document is still a draft."
            )
        }
    )


def _default_mime_type_for_format(fmt: str | None) -> str:
    normalized = str(fmt or "").strip().lower()
    if normalized == "pdf":
        return "application/pdf"
    if normalized == "docx":
        return "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
    return "application/octet-stream"


def _is_pdf_preview_shell_required(
    document,
    *,
    as_attachment: bool,
    mime_type: str | None,
    requested_format: str | None = None,
) -> bool:
    if as_attachment:
        return False

    normalized_format = str(requested_format or "").strip().lower()
    normalized_mime = str(mime_type or "").strip().lower()
    if normalized_format != "pdf" and normalized_mime != "application/pdf":
        return False

    return not document_can_be_downloaded(document)


def _build_draft_pdf_preview_shell(content: bytes, *, filename: str) -> HttpResponse:
    encoded_pdf = base64.b64encode(content).decode("ascii")
    safe_title = escape(filename or "Document preview")
    html = f"""<!doctype html>
<html>
<head>
  <meta charset="utf-8">
  <meta name="robots" content="noindex,nofollow,noarchive">
  <title>{safe_title}</title>
  <style>
    html, body {{ height: 100%; margin: 0; background: #2b2b2b; overflow: hidden; }}
    iframe {{ border: 0; width: 100%; height: 100%; display: block; }}
  </style>
</head>
<body>
  <iframe title="Draft document preview" src="data:application/pdf;base64,{encoded_pdf}#toolbar=0&navpanes=0"></iframe>
</body>
</html>"""
    response = HttpResponse(html, content_type="text/html; charset=utf-8")
    response["Cache-Control"] = "no-store, no-cache, must-revalidate, private"
    response["Pragma"] = "no-cache"
    response["Expires"] = "0"
    response["Referrer-Policy"] = "no-referrer"
    response["X-Content-Type-Options"] = "nosniff"
    return response


def get_persisted_artifact(
    document,
    *,
    requested_format: str | None = None,
) -> DocumentArtifact | None:
    artifact = getattr(document, "current_artifact", None)
    if artifact is None:
        return None

    field_file = getattr(artifact, "file", None)
    if not field_file or not getattr(field_file, "name", None):
        return None

    artifact_kind = str(getattr(artifact, "kind", "") or "").strip().lower()
    if requested_format:
        expected = str(requested_format).strip().lower()
        if artifact_kind and artifact_kind != expected:
            return None

    if artifact_kind == "pdf":
        metadata = getattr(artifact, "metadata", {}) or {}
        if isinstance(metadata, dict):
            stale = metadata.get("recipient_attachment_state_stale")
            if stale is True or str(stale).strip().lower() in {"1", "true", "yes", "on"}:
                return None

    return artifact


def document_has_generated_output(
    document,
    *,
    requested_format: str | None = None,
) -> bool:
    if get_persisted_artifact(document, requested_format=requested_format):
        return True

    # Document-style in-memory output
    content = getattr(document, "generated_file_content", None)
    filename = getattr(document, "generated_file_name", None)
    mime_type = getattr(document, "generated_file_mime_type", None)
    kind = str(getattr(document, "generated_file_kind", "")
               or "").strip().lower()

    if content is not None and filename and mime_type:
        if requested_format:
            expected = str(requested_format).strip().lower()
            if kind and kind != expected:
                return False
        return True

    # GenerationResult-style output
    result_content = getattr(document, "content", None)
    result_filename = getattr(document, "filename", None)
    result_mime_type = getattr(document, "mime_type", None)

    if result_content is None or not result_filename or not result_mime_type:
        return False

    if requested_format:
        expected = str(requested_format).strip().lower()
        filename_lower = str(result_filename).strip().lower()
        if expected == "pdf" and not filename_lower.endswith(".pdf"):
            return False
        if expected == "docx" and not filename_lower.endswith(".docx"):
            return False

    return True


def _build_persisted_artifact_response(
    document,
    artifact: DocumentArtifact,
    *,
    as_attachment: bool,
    requested_format: str | None = None,
):
    artifact.file.open("rb")
    safe_filename = _document_download_filename(
        document,
        str(artifact.kind or requested_format or "bin").strip().lower(),
        getattr(artifact, "metadata", None),
    )
    content_type = artifact.mime_type or _default_mime_type_for_format(
        requested_format or getattr(artifact, "kind", None)
    )

    if _is_pdf_preview_shell_required(
        document,
        as_attachment=as_attachment,
        mime_type=content_type,
        requested_format=requested_format,
    ):
        return _build_draft_pdf_preview_shell(
            artifact.file.read(),
            filename=safe_filename,
        )

    response = FileResponse(
        artifact.file,
        content_type=content_type,
        as_attachment=as_attachment,
        filename=safe_filename,
    )
    response["Cache-Control"] = "no-store, no-cache, must-revalidate, private"
    response["Pragma"] = "no-cache"
    response["Expires"] = "0"
    response["Referrer-Policy"] = "no-referrer"
    response["X-Content-Type-Options"] = "nosniff"

    if artifact.size_bytes is not None:
        response["Content-Length"] = str(artifact.size_bytes)

    if artifact.checksum:
        response["ETag"] = f'"{artifact.checksum}"'

    return response


def _extract_inline_output(source):
    # Document-style output
    content = getattr(source, "generated_file_content", None)
    filename = getattr(source, "generated_file_name", None)
    mime_type = getattr(source, "generated_file_mime_type", None)
    checksum = getattr(source, "generated_file_checksum", None)

    if content is not None and filename and mime_type:
        return content, filename, mime_type, checksum

    # GenerationResult-style output
    content = getattr(source, "content", None)
    filename = getattr(source, "filename", None)
    mime_type = getattr(source, "mime_type", None)
    metadata = getattr(source, "metadata", None) or {}
    checksum = getattr(source, "checksum", None) or metadata.get("checksum")

    if content is not None and filename and mime_type:
        return content, filename, mime_type, checksum

    return None, None, None, None


def build_file_response(
    generated_document,
    *,
    as_attachment: bool,
    requested_format: str | None = None,
):
    persisted_artifact = get_persisted_artifact(
        generated_document,
        requested_format=requested_format,
    )
    if persisted_artifact is not None:
        return _build_persisted_artifact_response(
            generated_document,
            persisted_artifact,
            as_attachment=as_attachment,
            requested_format=requested_format,
        )

    content, filename, mime_type, checksum = _extract_inline_output(
        generated_document)

    if content is None or not filename or not mime_type:
        raise ValidationError(
            {
                "generation": (
                    "Generated file content is unavailable. "
                    "Regenerate the document and try again."
                )
            }
        )

    disposition = "attachment" if as_attachment else "inline"
    safe_filename = str(filename).replace("\\", "_").replace('"', "")
    if getattr(generated_document, "definition", None) is not None:
        output_format = requested_format or getattr(generated_document, "generated_file_kind", "") or str(filename).rsplit(".", 1)[-1]
        safe_filename = _document_download_filename(
            generated_document,
            str(output_format).strip().lower(),
            getattr(generated_document, "metadata", None),
        )

    if _is_pdf_preview_shell_required(
        generated_document,
        as_attachment=as_attachment,
        mime_type=mime_type,
        requested_format=requested_format,
    ):
        return _build_draft_pdf_preview_shell(content, filename=safe_filename)

    quoted_filename = quote(safe_filename)

    response = HttpResponse(content, content_type=mime_type)
    response["Content-Disposition"] = f"{disposition}; filename*=UTF-8''{quoted_filename}"
    response["Content-Length"] = str(len(content))
    response["Cache-Control"] = "no-store, no-cache, must-revalidate, private"
    response["Pragma"] = "no-cache"
    response["Expires"] = "0"
    response["Referrer-Policy"] = "no-referrer"
    response["X-Content-Type-Options"] = "nosniff"

    if checksum:
        response["ETag"] = f'"{checksum}"'

    return response
