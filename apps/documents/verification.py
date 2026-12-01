from __future__ import annotations

import base64
import hashlib
import html
import secrets
from urllib.parse import quote, urljoin, urlparse

from django.conf import settings
from django.http import JsonResponse
from django.urls import reverse
from django.utils import timezone


def generate_verification_code() -> str:
    token = base64.b32encode(secrets.token_bytes(10)).decode("ascii").rstrip("=")
    token = token[:16]
    chunks = [token[i : i + 4] for i in range(0, len(token), 4)]
    return f"DG-{'-'.join(chunks)}"


def normalize_verification_code(value: str | None) -> str:
    raw = "".join(ch for ch in str(value or "").upper() if ch.isalnum())
    if raw.startswith("DG"):
        raw = raw[2:]
    chunks = [raw[i : i + 4] for i in range(0, len(raw), 4) if raw[i : i + 4]]
    return f"DG-{'-'.join(chunks[:4])}" if chunks else ""


def ensure_document_verification_code(document, *, save: bool = True) -> str | None:
    if document is None:
        return None

    current = normalize_verification_code(getattr(document, "verification_code", ""))
    if current:
        if current != getattr(document, "verification_code", ""):
            document.verification_code = current
            if save and getattr(document, "pk", None):
                document.save(update_fields=["verification_code", "updated_at"])
        return current

    code = generate_verification_code()
    document.verification_code = code
    if save and getattr(document, "pk", None):
        document.save(update_fields=["verification_code", "updated_at"])
    return code


def _clean_base_url(value: str | None) -> str:
    return str(value or "").strip().rstrip("/")


def _join_public_url(base_url: str, path: str) -> str:
    return urljoin(base_url.rstrip("/") + "/", path.lstrip("/"))


def _request_origin(request) -> str:
    if request is None:
        return ""

    try:
        return str(request.build_absolute_uri("/")).rstrip("/")
    except Exception:
        return ""


def _is_local_origin(url: str) -> bool:
    parsed = urlparse(url or "")
    hostname = (parsed.hostname or "").strip().lower()
    return hostname in {"localhost", "127.0.0.1", "::1"}


def _resolve_frontend_origin(*, request=None) -> str:
    """
    Preferred QR/public page origin order:

    1) DOCGEN_FRONTEND_BASE_URL
    2) current request origin
    3) DOCGEN_PUBLIC_BASE_URL
    4) local fallback
    """
    explicit_frontend = _clean_base_url(getattr(settings, "DOCGEN_FRONTEND_BASE_URL", ""))
    request_origin = _request_origin(request)
    if explicit_frontend and not (
        _is_local_origin(explicit_frontend)
        and request_origin
        and not _is_local_origin(request_origin)
    ):
        return explicit_frontend

    if request_origin:
        return request_origin

    public_base = _clean_base_url(getattr(settings, "DOCGEN_PUBLIC_BASE_URL", ""))
    if public_base:
        return public_base

    return "http://127.0.0.1:5173"


def _resolve_api_origin(*, request=None) -> str:
    """
    Preferred API origin order:

    1) current request origin
    2) DOCGEN_PUBLIC_BASE_URL
    3) local fallback
    """
    request_origin = _request_origin(request)
    if request_origin:
        return request_origin

    public_base = _clean_base_url(getattr(settings, "DOCGEN_PUBLIC_BASE_URL", ""))
    if public_base:
        return public_base

    return "http://127.0.0.1:8000"


def _build_frontend_verification_path(code: str) -> str:
    template = getattr(settings, "DOCGEN_VERIFICATION_FRONTEND_PATH_TEMPLATE", "/verify/{code}")
    return template.format(code=quote(code))


def _build_display_url(url: str) -> str:
    if not url:
        return ""
    parsed = urlparse(url)
    if parsed.netloc and parsed.path:
        return f"{parsed.netloc}{parsed.path}"
    if parsed.netloc:
        return parsed.netloc
    return url


def _shorten_text(value: str, max_chars: int) -> str:
    text = str(value or "").strip()
    if len(text) <= max_chars:
        return text
    return f"{text[: max_chars - 1]}..."


def build_document_verification_api_url(document, *, request=None) -> str | None:
    if document is None:
        return None

    code = ensure_document_verification_code(document, save=bool(getattr(document, "pk", None)))
    if not code:
        return None

    path = reverse("api_v1:document-verification-public-api", kwargs={"code": code})
    api_origin = _resolve_api_origin(request=request)
    return _join_public_url(api_origin, path)


def build_document_verification_url(document, *, request=None) -> str | None:
    """
    Always return the frontend/public verification page URL.

    This keeps QR codes pointing to the frontend route instead of
    falling back to the backend HTML verification page.
    """
    if document is None:
        return None

    code = ensure_document_verification_code(document, save=bool(getattr(document, "pk", None)))
    if not code:
        return None

    frontend_origin = _resolve_frontend_origin(request=request)
    frontend_path = _build_frontend_verification_path(code)
    return _join_public_url(frontend_origin, frontend_path)


def _resolve_primary_party_name(document) -> str:
    if getattr(document, "seller_party", None) and getattr(document.seller_party, "name", None):
        return str(document.seller_party.name)

    payload = getattr(document, "normalized_payload", None) or getattr(document, "input_payload", None) or {}
    for key in ("seller", "issuer", "paid_by", "provider"):
        value = payload.get(key)
        if isinstance(value, dict) and value.get("name"):
            return str(value["name"])

    business = getattr(document, "business", None)
    if business is not None:
        return str(getattr(business, "legal_name", "") or getattr(business, "name", "") or "")

    return ""


def _resolve_counterparty_name(document) -> str:
    if getattr(document, "buyer_party", None) and getattr(document.buyer_party, "name", None):
        return str(document.buyer_party.name)

    payload = getattr(document, "normalized_payload", None) or getattr(document, "input_payload", None) or {}
    for key in ("buyer", "recipient", "paid_to", "customer"):
        value = payload.get(key)
        if isinstance(value, dict) and value.get("name"):
            return str(value["name"])

    return ""


def _format_amount(amount, currency: str | None) -> str:
    if amount in (None, ""):
        return ""
    try:
        return f"{str(currency or '').upper()} {amount:.2f}".strip()
    except Exception:
        return f"{str(currency or '').upper()} {amount}".strip()


def compute_document_fingerprint(document) -> str:
    digest_input = "|".join(
        [
            str(getattr(document, "id", "") or ""),
            str(getattr(document, "definition_id", "") or ""),
            str(getattr(document, "document_number", "") or ""),
            str(getattr(document, "issue_date", "") or ""),
            str(getattr(document, "updated_at", "") or ""),
        ]
    )
    digest = hashlib.sha256(digest_input.encode("utf-8")).hexdigest().upper()
    return f"{digest[:6]}-{digest[6:12]}"


def _relation_direction_label(direction: str) -> str:
    return "From this document" if direction == "outgoing" else "To this document"


def _relation_badge_tone(relation_type: str) -> str:
    financial = {"credits", "debits", "settles", "partially_settles", "adjusts"}
    workflow = {"supports", "fulfills", "partially_fulfills", "converted_from", "derived_from", "generated_from"}
    if relation_type in financial:
        return "financial"
    if relation_type in workflow:
        return "workflow"
    return "neutral"


def _relation_headline(direction: str, relation_type: str, document_type: str) -> str:
    normalized_type = str(relation_type or "").strip()
    normalized_doc_type = str(document_type or "Related Document").strip() or "Related Document"

    outgoing_map = {
        "credits": f"Credits {normalized_doc_type}",
        "debits": f"Debits {normalized_doc_type}",
        "adjusts": f"Adjusts {normalized_doc_type}",
        "settles": f"Settles {normalized_doc_type}",
        "partially_settles": f"Partially settles {normalized_doc_type}",
        "converted_from": f"Converted from {normalized_doc_type}",
        "derived_from": f"Derived from {normalized_doc_type}",
        "generated_from": f"Generated from {normalized_doc_type}",
        "supports": f"Supports {normalized_doc_type}",
        "fulfills": f"Fulfills {normalized_doc_type}",
        "partially_fulfills": f"Partially fulfills {normalized_doc_type}",
        "references": f"References {normalized_doc_type}",
        "replaces": f"Replaces {normalized_doc_type}",
        "attached_to": f"Attached to {normalized_doc_type}",
    }
    incoming_map = {
        "credits": f"Credited against this {normalized_doc_type}",
        "debits": f"Debited against this {normalized_doc_type}",
        "adjusts": f"Adjusted against this {normalized_doc_type}",
        "settles": f"Settles this {normalized_doc_type}",
        "partially_settles": f"Partially settles this {normalized_doc_type}",
        "converted_from": f"Converted into this {normalized_doc_type}",
        "derived_from": f"Used to derive this {normalized_doc_type}",
        "generated_from": f"Used to generate this {normalized_doc_type}",
        "supports": f"Supports this {normalized_doc_type}",
        "fulfills": f"Fulfills this {normalized_doc_type}",
        "partially_fulfills": f"Partially fulfills this {normalized_doc_type}",
        "references": f"Referenced by this {normalized_doc_type}",
        "replaces": f"Replaced by this {normalized_doc_type}",
        "attached_to": f"Attached to this {normalized_doc_type}",
    }
    lookup = outgoing_map if direction == "outgoing" else incoming_map
    return lookup.get(normalized_type, f"Related to {normalized_doc_type}")


def _build_relation_description(*, direction: str, relation_type: str, this_document_type: str, related_document_type: str) -> str:
    this_document_type = str(this_document_type or "document").strip() or "document"
    related_document_type = str(related_document_type or "related document").strip() or "related document"

    outgoing_map = {
        "credits": f"This {this_document_type.lower()} reduces or reverses amounts from the related {related_document_type.lower()}.",
        "debits": f"This {this_document_type.lower()} adds value or charges against the related {related_document_type.lower()}.",
        "adjusts": f"This {this_document_type.lower()} adjusts the related {related_document_type.lower()}.",
        "settles": f"This {this_document_type.lower()} records settlement against the related {related_document_type.lower()}.",
        "partially_settles": f"This {this_document_type.lower()} records a partial settlement against the related {related_document_type.lower()}.",
        "converted_from": f"This {this_document_type.lower()} was converted from the related {related_document_type.lower()}.",
        "derived_from": f"This {this_document_type.lower()} was derived from the related {related_document_type.lower()}.",
        "generated_from": f"This {this_document_type.lower()} was generated from the related {related_document_type.lower()}.",
        "supports": f"This {this_document_type.lower()} supports the related {related_document_type.lower()} in the business workflow.",
        "fulfills": f"This {this_document_type.lower()} fulfills the related {related_document_type.lower()}.",
        "partially_fulfills": f"This {this_document_type.lower()} partially fulfills the related {related_document_type.lower()}.",
        "references": f"This {this_document_type.lower()} references the related {related_document_type.lower()}.",
        "replaces": f"This {this_document_type.lower()} replaces the related {related_document_type.lower()}.",
        "attached_to": f"This {this_document_type.lower()} is attached to the related {related_document_type.lower()}.",
    }
    incoming_map = {
        "credits": f"The related {related_document_type.lower()} credits this {this_document_type.lower()}.",
        "debits": f"The related {related_document_type.lower()} debits this {this_document_type.lower()}.",
        "adjusts": f"The related {related_document_type.lower()} adjusts this {this_document_type.lower()}.",
        "settles": f"The related {related_document_type.lower()} settles this {this_document_type.lower()}.",
        "partially_settles": f"The related {related_document_type.lower()} partially settles this {this_document_type.lower()}.",
        "converted_from": f"This {this_document_type.lower()} was created from the related {related_document_type.lower()}.",
        "derived_from": f"This {this_document_type.lower()} derives from the related {related_document_type.lower()}.",
        "generated_from": f"This {this_document_type.lower()} was generated from the related {related_document_type.lower()}.",
        "supports": f"The related {related_document_type.lower()} supports this {this_document_type.lower()}.",
        "fulfills": f"The related {related_document_type.lower()} fulfills this {this_document_type.lower()}.",
        "partially_fulfills": f"The related {related_document_type.lower()} partially fulfills this {this_document_type.lower()}.",
        "references": f"This {this_document_type.lower()} references the related {related_document_type.lower()}.",
        "replaces": f"The related {related_document_type.lower()} replaces this {this_document_type.lower()}.",
        "attached_to": f"This {this_document_type.lower()} is attached to the related {related_document_type.lower()}.",
    }
    lookup = outgoing_map if direction == "outgoing" else incoming_map
    return lookup.get(
        str(relation_type or "").strip(),
        f"This {this_document_type.lower()} is related to the related {related_document_type.lower()}.",
    )


def _serialize_relation(*, document, relation, direction: str, request=None) -> dict:
    related_document = relation.to_document if direction == "outgoing" else relation.from_document
    related_definition = getattr(related_document, "definition", None)
    related_type = str(getattr(related_definition, "name", "") or getattr(related_definition, "code", "") or "Related Document")
    this_type = str(
        getattr(getattr(document, "definition", None), "name", "")
        or getattr(getattr(document, "definition", None), "code", "")
        or "Document"
    )
    relation_label = str(getattr(relation, "get_relation_type_display", lambda: relation.relation_type)() or relation.relation_type)

    return {
        "id": str(getattr(relation, "id", "") or ""),
        "direction": direction,
        "direction_label": _relation_direction_label(direction),
        "relation_type": str(getattr(relation, "relation_type", "") or ""),
        "relation_label": relation_label,
        "headline": _relation_headline(direction, relation.relation_type, related_type),
        "description": _build_relation_description(
            direction=direction,
            relation_type=relation.relation_type,
            this_document_type=this_type,
            related_document_type=related_type,
        ),
        "tone": _relation_badge_tone(str(getattr(relation, "relation_type", "") or "")),
        "notes": str(getattr(relation, "notes", "") or ""),
        "created_at": getattr(relation, "created_at", None).isoformat() if getattr(relation, "created_at", None) else "",
        "related_document": {
            "id": str(getattr(related_document, "id", "") or ""),
            "document_type": related_type,
            "document_code": str(getattr(related_definition, "code", "") or ""),
            "document_number": str(getattr(related_document, "document_number", "") or ""),
            "status": str(getattr(related_document, "status", "") or "").replace("_", " ").title(),
            "issue_date": getattr(related_document, "issue_date", None).isoformat() if getattr(related_document, "issue_date", None) else "",
            "currency": str(getattr(related_document, "currency", "") or ""),
            "total_amount": str(getattr(related_document, "total_amount", "") or ""),
            "total_amount_display": _format_amount(getattr(related_document, "total_amount", None), getattr(related_document, "currency", None)),
            "verification_code": ensure_document_verification_code(related_document, save=False),
            "verification_url": build_document_verification_url(related_document, request=request),
        },
    }


def _collect_document_relations(document, *, request=None) -> list[dict]:
    if document is None:
        return []

    outgoing_manager = getattr(document, "outgoing_relations", None)
    incoming_manager = getattr(document, "incoming_relations", None)
    outgoing_relations = list(outgoing_manager.all() if hasattr(outgoing_manager, "all") else outgoing_manager or [])
    incoming_relations = list(incoming_manager.all() if hasattr(incoming_manager, "all") else incoming_manager or [])

    serialized: list[dict] = []
    for relation in outgoing_relations:
        if getattr(relation, "to_document", None) is None:
            continue
        serialized.append(_serialize_relation(document=document, relation=relation, direction="outgoing", request=request))

    for relation in incoming_relations:
        if getattr(relation, "from_document", None) is None:
            continue
        serialized.append(_serialize_relation(document=document, relation=relation, direction="incoming", request=request))

    serialized.sort(
        key=lambda item: (
            0 if item.get("direction") == "outgoing" else 1,
            item.get("relation_label") or "",
            item.get("related_document", {}).get("document_type") or "",
            item.get("related_document", {}).get("document_number") or "",
        )
    )
    return serialized


def _build_relations_html(summary: dict) -> str:
    relations = summary.get("relations") or []
    if not relations:
        return ""

    items: list[str] = []
    for relation in relations:
        related_document = relation.get("related_document") or {}
        badge_tone = str(relation.get("tone") or "neutral")
        badge_class = {
            "financial": "badge badge-financial",
            "workflow": "badge badge-workflow",
        }.get(badge_tone, "badge")

        relation_notes = str(relation.get("notes") or "").strip()
        notes_html = f'<div class="relation-note">{html.escape(relation_notes)}</div>' if relation_notes else ""
        related_total = str(related_document.get("total_amount_display") or "").strip()
        related_total_html = (
            f'<div class="kv"><span>Total</span><strong>{html.escape(related_total)}</strong></div>'
            if related_total
            else ""
        )

        items.append(
            f"""
            <div class=\"relation-card\">
              <div class=\"relation-top\">
                <div>
                  <div class=\"relation-eyebrow\">{html.escape(str(relation.get('direction_label') or 'Related document'))}</div>
                  <div class=\"relation-title\">{html.escape(str(relation.get('headline') or 'Related document'))}</div>
                </div>
                <div class=\"{badge_class}\">{html.escape(str(relation.get('relation_label') or 'Related'))}</div>
              </div>
              <div class=\"relation-copy\">{html.escape(str(relation.get('description') or ''))}</div>
              <div class=\"relation-grid\">
                <div class=\"kv\"><span>Document Type</span><strong>{html.escape(str(related_document.get('document_type') or '—'))}</strong></div>
                <div class=\"kv\"><span>Document Number</span><strong>{html.escape(str(related_document.get('document_number') or '—'))}</strong></div>
                <div class=\"kv\"><span>Status</span><strong>{html.escape(str(related_document.get('status') or '—'))}</strong></div>
                <div class=\"kv\"><span>Issue Date</span><strong>{html.escape(str(related_document.get('issue_date') or '—'))}</strong></div>
                {related_total_html}
              </div>
              {notes_html}
            </div>
            """
        )

    return f"""
    <div class=\"relations-wrap\">
      <div class=\"section-head\">
        <h2>Related documents</h2>
        <p>Business document links associated with this record.</p>
      </div>
      <div class=\"relations-list\">
        {''.join(items)}
      </div>
    </div>
    """


def _collect_verification_attachments(document) -> list[dict]:
    manager = getattr(document, "attachments", None)
    if manager is None:
        return []

    try:
        queryset = manager.filter(is_public_verification_visible=True).order_by("created_at", "original_filename")
    except Exception:
        return []

    attachments: list[dict] = []
    for attachment in queryset:
        uploaded_at = getattr(attachment, "created_at", None)
        attachments.append(
            {
                "id": str(getattr(attachment, "id", "") or ""),
                "display_name": str(
                    getattr(attachment, "label", "")
                    or getattr(attachment, "original_filename", "")
                    or "Attachment"
                ),
                "original_filename": str(getattr(attachment, "original_filename", "") or ""),
                "mime_type": str(getattr(attachment, "mime_type", "") or ""),
                "size_bytes": getattr(attachment, "size_bytes", None),
                "checksum": str(getattr(attachment, "checksum", "") or ""),
                "uploaded_at": uploaded_at.isoformat() if uploaded_at else "",
                "recipient_download_enabled": bool(getattr(attachment, "recipient_download_enabled", False)),
                "download_url": (
                    f"/api/v1/public/document-verifications/{normalize_verification_code(getattr(document, 'verification_code', ''))}/attachments/{getattr(attachment, 'id', '')}/"
                    if bool(getattr(attachment, "recipient_download_enabled", False))
                    else None
                ),
            }
        )
    return attachments


def _format_attachment_size(size_bytes) -> str:
    try:
        size = int(size_bytes or 0)
    except (TypeError, ValueError):
        return ""
    if size <= 0:
        return ""
    if size >= 1024 * 1024:
        return f"{size / (1024 * 1024):.1f} MB"
    if size >= 1024:
        return f"{size / 1024:.1f} KB"
    return f"{size} B"


def _public_attachment_count(document) -> int:
    manager = getattr(document, "attachments", None)
    if manager is None:
        return 0

    try:
        return manager.filter(is_public_verification_visible=True, recipient_download_enabled=True).count()
    except Exception:
        return 0


def _public_relation_count(document) -> int:
    if document is None:
        return 0

    total = 0
    for attr in ("outgoing_relations", "incoming_relations"):
        manager = getattr(document, attr, None)
        if manager is None:
            continue
        try:
            total += manager.count()
        except Exception:
            try:
                total += len(manager.all() if hasattr(manager, "all") else manager or [])
            except Exception:
                continue
    return total


def _build_attachments_html(summary: dict) -> str:
    attachments = summary.get("attachments") or []
    if not attachments:
        return ""

    items: list[str] = []
    for attachment in attachments:
        name = str(attachment.get("display_name") or attachment.get("original_filename") or "Attachment")
        mime_type = str(attachment.get("mime_type") or "Supporting evidence")
        size = _format_attachment_size(attachment.get("size_bytes"))
        checksum = str(attachment.get("checksum") or "")
        checksum_short = checksum[:16] if checksum else "—"
        meta = " · ".join(part for part in (mime_type, size) if part)
        download_url = str(attachment.get("download_url") or "")
        action = (
            f'<a class="attachment-download" href="{html.escape(download_url)}">View attachment</a>'
            if download_url
            else '<span class="attachment-private">Metadata only</span>'
        )
        items.append(
            f"""
            <div class="attachment-card">
              <div>
                <div class="attachment-title">{html.escape(name)}</div>
                <div class="attachment-meta">{html.escape(meta or 'Supporting evidence')}</div>
              </div>
              <div class="attachment-actions"><div class="attachment-hash">{html.escape(checksum_short)}</div>{action}</div>
            </div>
            """
        )

    return f"""
    <div class="attachments-wrap">
      <div class="section-head">
        <h2>Uploaded evidence</h2>
        <p>Recipient-visible files attached by the issuer. Download actions appear only for files explicitly shared with the recipient.</p>
      </div>
      <div class="attachments-list">
        {''.join(items)}
      </div>
    </div>
    """


def build_document_verification_summary(document, *, request=None) -> dict:
    business = getattr(document, "business", None)
    definition = getattr(document, "definition", None)
    relations = _collect_document_relations(document, request=request)
    attachments = _collect_verification_attachments(document)

    return {
        "verification_code": ensure_document_verification_code(document, save=bool(getattr(document, "pk", None))),
        "verification_url": build_document_verification_url(document, request=request),
        "verification_api_url": build_document_verification_api_url(document, request=request),
        "status": str(getattr(document, "status", "") or "").replace("_", " ").title(),
        "document_type": str(getattr(definition, "name", "") or getattr(definition, "code", "") or "Document"),
        "document_code": str(getattr(definition, "code", "") or ""),
        "document_number": str(getattr(document, "document_number", "") or ""),
        "business_name": str(getattr(business, "legal_name", "") or getattr(business, "name", "") or ""),
        "issuer_name": _resolve_primary_party_name(document),
        "counterparty_name": _resolve_counterparty_name(document),
        "issue_date": getattr(document, "issue_date", None).isoformat() if getattr(document, "issue_date", None) else "",
        "currency": str(getattr(document, "currency", "") or ""),
        "total_amount": str(getattr(document, "total_amount", "") or ""),
        "total_amount_display": _format_amount(getattr(document, "total_amount", None), getattr(document, "currency", None)),
        "fingerprint": compute_document_fingerprint(document),
        "verified_at": timezone.now().isoformat(),
        "attachments": attachments,
        "attachment_count": len(attachments),
        "downloadable_attachment_count": sum(1 for item in attachments if item.get("download_url")),
        "relations": relations,
        "has_relations": bool(relations),
    }


def _security_headers(response) -> None:
    response["Cache-Control"] = "no-store, max-age=0"
    response["Pragma"] = "no-cache"
    response["Referrer-Policy"] = "same-origin"
    response["X-Content-Type-Options"] = "nosniff"
    response["X-Robots-Tag"] = "noindex, nofollow, noarchive"


def build_document_verification_response(document, *, request=None):
    summary = build_document_verification_summary(document, request=request)
    wants_json = (
        str(getattr(request, "GET", {}).get("format", "")).lower() == "json"
        or "application/json" in str(getattr(request, "headers", {}).get("Accept", ""))
    )

    if wants_json:
        response = JsonResponse({"verified": True, "data": summary})
        _security_headers(response)
        return response

    status = summary["status"]
    status_tone = "warning" if status.lower() in {"draft", "cancelled", "void"} else "ok"
    relations_html = _build_relations_html(summary)
    attachments_html = _build_attachments_html(summary)

    html_body = f"""
<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>Document verification · {html.escape(summary['verification_code'])}</title>
  <style>
    :root {{ color-scheme: light; }}
    * {{ box-sizing: border-box; }}
    body {{ margin: 0; font-family: Inter, Arial, sans-serif; background: #f5f5f5; color: #111; }}
    .wrap {{ max-width: 880px; margin: 0 auto; padding: 28px 18px 48px; }}
    .card {{ background: #fff; border: 1px solid #dedede; border-radius: 22px; overflow: hidden; box-shadow: 0 10px 30px rgba(0,0,0,.06); }}
    .hero {{ padding: 22px 22px 16px; border-bottom: 1px solid #ececec; background: linear-gradient(180deg, #fff 0%, #fafafa 100%); }}
    .brand {{ display: inline-flex; align-items: center; gap: 10px; font-size: 12px; letter-spacing: .08em; text-transform: uppercase; color: #3f3f3f; }}
    .mark {{ width: 34px; height: 34px; border: 1px solid #d7d7d7; border-radius: 10px; display:flex; align-items:center; justify-content:center; overflow:hidden; background:#fff; }}
    .mark img {{ width:100%; height:100%; object-fit:contain; display:block; padding:3px; }}
    h1 {{ margin: 18px 0 8px; font-size: 28px; line-height: 1.1; }}
    h2 {{ margin: 0; font-size: 18px; line-height: 1.2; }}
    .sub {{ color: #555; font-size: 14px; }}
    .status {{ display:inline-flex; align-items:center; gap:8px; padding:8px 12px; border-radius:999px; font-size:12px; font-weight:700; margin-top:16px; }}
    .status.ok {{ background:#f1f1f1; border:1px solid #d6d6d6; }}
    .status.warning {{ background:#fff8e8; border:1px solid #ead8a6; }}
    .grid {{ display:grid; grid-template-columns: repeat(auto-fit,minmax(220px,1fr)); gap:14px; padding: 18px 22px 24px; }}
    .item {{ border:1px solid #ececec; border-radius:16px; padding:14px 14px 12px; background:#fcfcfc; }}
    .label {{ color:#666; font-size:12px; text-transform:uppercase; letter-spacing:.06em; margin-bottom:6px; }}
    .value {{ font-size:16px; font-weight:600; word-break:break-word; }}
    .muted {{ color:#666; font-weight:500; }}
    .foot {{ padding: 0 22px 22px; color:#666; font-size:12px; }}
    .relations-wrap {{ padding: 0 22px 24px; }}
    .attachments-wrap {{ padding: 0 22px 24px; }}
    .section-head {{ display:flex; flex-direction:column; gap:6px; padding: 4px 0 16px; }}
    .section-head p {{ margin:0; color:#666; font-size:13px; }}
    .relations-list {{ display:grid; gap:12px; }}
    .attachments-list {{ display:grid; gap:10px; }}
    .attachment-card {{ display:flex; align-items:center; justify-content:space-between; gap:14px; border:1px solid #ececec; border-radius:16px; padding:13px 14px; background:#fcfcfc; }}
    .attachment-title {{ font-size:14px; font-weight:700; line-height:1.35; word-break:break-word; }}
    .attachment-meta {{ margin-top:4px; color:#666; font-size:12px; }}
    .attachment-hash {{ flex:0 0 auto; font-family: ui-monospace, SFMono-Regular, Consolas, monospace; font-size:12px; color:#555; }}
    .attachment-actions {{ display:flex; flex-direction:column; align-items:flex-end; gap:7px; flex:0 0 auto; }}
    .attachment-download {{ display:inline-flex; align-items:center; justify-content:center; color:#111; font-size:12px; font-weight:700; text-decoration:none; border:1px solid #d8d8d8; padding:7px 10px; border-radius:8px; background:#fff; }}
    .attachment-private {{ color:#777; font-size:11px; }}
    .relation-card {{ border:1px solid #ececec; border-radius:18px; padding:16px; background:#fcfcfc; }}
    .relation-top {{ display:flex; align-items:flex-start; justify-content:space-between; gap:12px; margin-bottom:10px; }}
    .relation-eyebrow {{ color:#666; font-size:11px; text-transform:uppercase; letter-spacing:.08em; margin-bottom:6px; }}
    .relation-title {{ font-size:17px; font-weight:700; line-height:1.25; }}
    .relation-copy {{ color:#555; font-size:13px; line-height:1.55; margin-bottom:12px; }}
    .badge {{ display:inline-flex; align-items:center; padding:8px 10px; border-radius:999px; border:1px solid #d8d8d8; background:#f5f5f5; font-size:12px; font-weight:700; white-space:nowrap; }}
    .badge-financial {{ background:#f7f7f7; border-color:#cfcfcf; }}
    .badge-workflow {{ background:#fafafa; border-color:#dcdcdc; }}
    .relation-grid {{ display:grid; grid-template-columns: repeat(auto-fit,minmax(170px,1fr)); gap:10px; }}
    .kv {{ border:1px solid #ececec; border-radius:14px; padding:10px 12px; background:#fff; }}
    .kv span {{ display:block; color:#666; font-size:11px; text-transform:uppercase; letter-spacing:.06em; margin-bottom:4px; }}
    .kv strong {{ display:block; font-size:14px; line-height:1.4; word-break:break-word; }}
    .relation-note {{ margin-top:12px; padding:12px 13px; border-radius:14px; background:#fff; border:1px solid #ececec; color:#444; font-size:13px; line-height:1.55; }}
    @media (max-width: 640px) {{
      .relation-top {{ flex-direction:column; align-items:flex-start; }}
    }}
  </style>
</head>
<body>
  <div class="wrap">
    <div class="card">
      <div class="hero">
        <div class="brand"><span class="mark"><img src="/cs-notes-logo.png" alt="" /></span><span>Verifiable via CS Fatoora</span></div>
        <h1>Document verified</h1>
        <div class="sub">This document can be checked against issuer records using the verification code and current document status.</div>
        <div class="status {status_tone}">Status · {html.escape(status)}</div>
      </div>
      <div class="grid">
        <div class="item"><div class="label">Document Type</div><div class="value">{html.escape(summary['document_type'])}</div></div>
        <div class="item"><div class="label">Document Number</div><div class="value">{html.escape(summary['document_number'] or '—')}</div></div>
        <div class="item"><div class="label">Verification Code</div><div class="value">{html.escape(summary['verification_code'])}</div></div>
        <div class="item"><div class="label">Business</div><div class="value">{html.escape(summary['business_name'] or '—')}</div></div>
        <div class="item"><div class="label">Issuer / Seller</div><div class="value">{html.escape(summary['issuer_name'] or '—')}</div></div>
        <div class="item"><div class="label">Buyer / Counterparty</div><div class="value">{html.escape(summary['counterparty_name'] or '—')}</div></div>
        <div class="item"><div class="label">Issue Date</div><div class="value">{html.escape(summary['issue_date'] or '—')}</div></div>
        <div class="item"><div class="label">Total</div><div class="value">{html.escape(summary['total_amount_display'] or '—')}</div></div>
        <div class="item"><div class="label">Fingerprint</div><div class="value">{html.escape(summary['fingerprint'])}</div></div>
      </div>
      {attachments_html}
      {relations_html}
      <div class="foot">Checked on {html.escape(summary['verified_at'])}. This is a business-side verification result and does not replace any official regulatory validation requirements.</div>
    </div>
  </div>
</body>
</html>
"""
    from django.http import HttpResponse

    response = HttpResponse(html_body, content_type="text/html; charset=utf-8")
    _security_headers(response)
    return response


def build_document_verification_not_found_response(code: str, *, request=None):
    wants_json = (
        str(getattr(request, "GET", {}).get("format", "")).lower() == "json"
        or "application/json" in str(getattr(request, "headers", {}).get("Accept", ""))
    )

    normalized = normalize_verification_code(code)
    if wants_json:
        response = JsonResponse(
            {"verified": False, "message": "Document verification code was not found.", "code": normalized},
            status=404,
        )
        _security_headers(response)
        return response

    html_body = f"""
<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Verification not found</title>
<style>
body {{ margin:0; font-family:Inter,Arial,sans-serif; background:#f5f5f5; color:#111; }}
.wrap {{ min-height:100vh; display:grid; place-items:center; padding:18px; }}
.card {{ max-width:620px; width:100%; background:#fff; border:1px solid #dfdfdf; border-radius:22px; padding:28px; box-shadow:0 10px 30px rgba(0,0,0,.06); }}
.mark {{ width:34px; height:34px; border:1px solid #111; border-radius:10px; display:flex; align-items:center; justify-content:center; font-weight:700; margin-bottom:18px; }}
h1 {{ margin:0 0 10px; font-size:28px; }}
p {{ color:#555; line-height:1.55; }}
.code {{ margin-top:14px; font-weight:700; }}
</style>
</head>
<body>
<div class="wrap">
  <div class="card">
    <div class="mark">DG</div>
    <h1>Verification unavailable</h1>
    <p>We could not find a document matching this verification code in the current issuer records.</p>
    <div class="code">Code · {html.escape(normalized or code)}</div>
  </div>
</div>
</body>
</html>
"""
    from django.http import HttpResponse

    response = HttpResponse(html_body, content_type="text/html; charset=utf-8", status=404)
    _security_headers(response)
    return response
