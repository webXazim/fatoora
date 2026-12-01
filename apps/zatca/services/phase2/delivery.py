from __future__ import annotations

from dataclasses import dataclass
from typing import Any
from uuid import uuid4

from django.conf import settings
from django.core import signing
from django.core.mail import EmailMultiAlternatives
from django.template.loader import render_to_string
from django.core.validators import validate_email
from django.urls import reverse
from django.utils import timezone
from django.utils.html import escape
from django.utils.text import slugify
from rest_framework.exceptions import ValidationError

from apps.zatca.services.phase2.audit import log_phase2_audit_event, redact_sensitive_payload
from apps.zatca.services.phase2.business_lifecycle import build_phase2_business_lifecycle
from apps.zatca.services.phase2.evidence_policy import select_official_xml_for_download
from apps.api.v1.common.phase2_workspace import get_document_workspace_area


PHASE2_CUSTOMER_DELIVERY_TOKEN_SALT = "api.v1.zatca.phase2.customer-delivery"
PHASE2_CUSTOMER_DELIVERY_MAX_AGE_SECONDS = int(
    getattr(settings, "ZATCA_PHASE2_CUSTOMER_DELIVERY_LINK_MAX_AGE_SECONDS", 7 * 24 * 60 * 60)
)
PHASE2_CUSTOMER_DELIVERY_ACTION_PREFIX = "zatca.phase2.customer_delivery"


@dataclass(frozen=True, slots=True)
class Phase2DeliveryRecipient:
    email: str
    name: str = ""

    def as_dict(self) -> dict[str, str]:
        return {"email": self.email, "name": self.name}


@dataclass(frozen=True, slots=True)
class Phase2DeliveryLinks:
    pdf_url: str
    xml_url: str | None
    page_url: str | None
    expires_in_seconds: int

    @property
    def expires_in_label(self) -> str:
        return _format_duration(self.expires_in_seconds)

    def as_dict(self) -> dict[str, Any]:
        return {
            "pdf_url": self.pdf_url,
            "xml_url": self.xml_url,
            "page_url": self.page_url,
            "expires_in_seconds": self.expires_in_seconds,
            "expires_in_label": self.expires_in_label,
        }


@dataclass(frozen=True, slots=True)
class Phase2DeliveryResult:
    delivery_id: str
    status: str
    status_label: str
    recipient: Phase2DeliveryRecipient
    links: Phase2DeliveryLinks
    email_sent: bool
    message: str
    sent_at: Any
    preview: dict[str, Any] | None = None

    def as_dict(self) -> dict[str, Any]:
        return {
            "delivery_id": self.delivery_id,
            "status": self.status,
            "status_label": self.status_label,
            "recipient": self.recipient.as_dict(),
            "links": self.links.as_dict(),
            "email_sent": self.email_sent,
            "message": self.message,
            "sent_at": self.sent_at.isoformat() if self.sent_at else None,
            "preview": self.preview or None,
        }


def _format_duration(seconds: int) -> str:
    seconds = max(0, int(seconds or 0))
    days = seconds // 86400
    if days >= 1:
        return f"{days} day{'s' if days != 1 else ''}"
    hours = seconds // 3600
    if hours >= 1:
        return f"{hours} hour{'s' if hours != 1 else ''}"
    minutes = max(1, seconds // 60)
    return f"{minutes} minute{'s' if minutes != 1 else ''}"


def get_phase2_delivery_brand() -> dict[str, str]:
    """Business-safe brand labels for customer-facing delivery screens/emails."""
    product_name = str(getattr(settings, "ZATCA_PHASE2_CUSTOMER_DELIVERY_BRAND_NAME", "") or "").strip()
    support_email = str(getattr(settings, "ZATCA_PHASE2_CUSTOMER_DELIVERY_SUPPORT_EMAIL", "") or getattr(settings, "DEFAULT_FROM_EMAIL", "") or "").strip()
    return {
        "product_name": product_name or "Secure e-invoice delivery",
        "support_email": support_email,
    }


def _document_reference(document) -> str:
    number = str(getattr(document, "document_number", "") or "").strip()
    if number:
        return number
    return str(getattr(document, "id", ""))[:8]


def _document_kind_label(document) -> str:
    code = str(getattr(getattr(document, "definition", None), "code", "") or "").lower()
    if "credit" in code:
        return "Credit note"
    if "debit" in code:
        return "Debit note"
    return "Tax invoice"


def _customer_page_context(*, document, links: Phase2DeliveryLinks, recipient: Phase2DeliveryRecipient | None = None, note: str = "") -> dict[str, Any]:
    seller_name = str(getattr(getattr(document, "business", None), "name", "") or "").strip() or "the seller"
    doc_label = _document_label(document)
    brand = get_phase2_delivery_brand()
    return {
        "brand": brand,
        "seller_name": seller_name,
        "document_label": doc_label,
        "document_reference": _document_reference(document),
        "document_kind_label": _document_kind_label(document),
        "recipient": recipient.as_dict() if recipient else {},
        "note": str(note or "").strip(),
        "pdf_url": links.pdf_url,
        "xml_url": links.xml_url,
        "page_url": links.page_url,
        "expires_in_label": links.expires_in_label,
        "issued_at": getattr(document, "issued_at", None),
        "total_amount": str(getattr(document, "total_amount", "") or ""),
        "currency": str(getattr(document, "currency", "") or "").strip(),
        "safe_title": slugify(doc_label) or "zatca-document",
    }


def _mask_email(email: str) -> str:
    value = str(email or "").strip()
    if "@" not in value:
        return value
    local, domain = value.split("@", 1)
    if not local:
        return f"***@{domain}"
    return f"{local[0]}***@{domain}"


def _normalize_email(value: str | None) -> str:
    email = str(value or "").strip()
    if not email:
        return ""
    validate_email(email)
    return email


def _walk_payload_for_email(value: Any) -> str:
    if isinstance(value, dict):
        preferred_keys = (
            "customer_email",
            "buyer_email",
            "client_email",
            "email",
            "contact_email",
        )
        for key in preferred_keys:
            candidate = value.get(key)
            if isinstance(candidate, str) and "@" in candidate:
                return candidate
        for child in value.values():
            candidate = _walk_payload_for_email(child)
            if candidate:
                return candidate
    elif isinstance(value, list):
        for child in value[:50]:
            candidate = _walk_payload_for_email(child)
            if candidate:
                return candidate
    return ""


def infer_phase2_customer_email(document) -> str:
    buyer_party = getattr(document, "buyer_party", None)
    email = str(getattr(buyer_party, "email", "") or "").strip()
    if email:
        return email
    for payload_name in ("input_payload", "normalized_payload", "computed_snapshot"):
        email = _walk_payload_for_email(getattr(document, payload_name, None) or {})
        if email:
            return str(email).strip()
    return ""


def infer_phase2_customer_name(document) -> str:
    buyer_party = getattr(document, "buyer_party", None)
    name = str(getattr(buyer_party, "name", "") or "").strip()
    if name:
        return name
    payload = getattr(document, "input_payload", None) or {}
    if isinstance(payload, dict):
        for key in ("customer_name", "buyer_name", "client_name", "name"):
            value = payload.get(key)
            if isinstance(value, str) and value.strip():
                return value.strip()
    return ""


def validate_phase2_customer_delivery_allowed(document, *, record=None):
    if get_document_workspace_area(document) != "phase2":
        raise ValidationError({"delivery": "Customer delivery is available only for ZATCA Phase 2 documents."})
    record = record if record is not None else getattr(document, "zatca_record", None)
    state = build_phase2_business_lifecycle(document, record=record)
    if not state.applicable or not state.send_allowed:
        raise ValidationError({
            "delivery": state.blocking_reason or "This document is not ready to be sent to the customer.",
            "business_status": state.business_status,
        })
    if not state.final_pdf_allowed:
        raise ValidationError({
            "delivery": "Customer PDF is not available yet for this document.",
            "business_status": state.business_status,
        })
    return state


def build_phase2_delivery_token(*, document, delivery_id: str, artifact: str) -> str:
    payload = {
        "document_id": str(getattr(document, "pk", "")),
        "business_id": str(getattr(document, "business_id", "") or ""),
        "delivery_id": str(delivery_id),
        "artifact": str(artifact),
        "document_updated_at": getattr(document, "updated_at", None).isoformat() if getattr(document, "updated_at", None) else None,
    }
    return signing.dumps(payload, salt=PHASE2_CUSTOMER_DELIVERY_TOKEN_SALT)


def load_phase2_delivery_token(*, token: str, expected_document_id: str, expected_artifact: str) -> dict[str, Any]:
    try:
        payload = signing.loads(
            token,
            salt=PHASE2_CUSTOMER_DELIVERY_TOKEN_SALT,
            max_age=PHASE2_CUSTOMER_DELIVERY_MAX_AGE_SECONDS,
        )
    except signing.SignatureExpired as exc:
        raise ValidationError({"token": "Customer delivery link has expired. Ask the seller to resend the invoice."}) from exc
    except signing.BadSignature as exc:
        raise ValidationError({"token": "Invalid or expired customer delivery link."}) from exc

    if str(payload.get("document_id")) != str(expected_document_id):
        raise ValidationError({"token": "Customer delivery link is invalid."})
    if str(payload.get("artifact")) != str(expected_artifact):
        raise ValidationError({"token": "Customer delivery link type is invalid."})
    return payload


def build_phase2_delivery_links(*, request, document, delivery_id: str, include_xml: bool = True) -> Phase2DeliveryLinks:
    pdf_token = build_phase2_delivery_token(document=document, delivery_id=delivery_id, artifact="pdf")
    page_token = build_phase2_delivery_token(document=document, delivery_id=delivery_id, artifact="page")
    pdf_url = request.build_absolute_uri(
        f"{reverse('api_v1:document-phase2-customer-delivery-pdf', kwargs={'pk': document.pk})}?token={pdf_token}"
    )
    page_url = request.build_absolute_uri(
        f"{reverse('api_v1:document-phase2-customer-delivery-page', kwargs={'pk': document.pk})}?token={page_token}"
    )

    xml_url = None
    if include_xml:
        state = build_phase2_business_lifecycle(document, record=getattr(document, "zatca_record", None))
        if state.official_xml_allowed:
            xml_token = build_phase2_delivery_token(document=document, delivery_id=delivery_id, artifact="xml")
            xml_url = request.build_absolute_uri(
                f"{reverse('api_v1:document-phase2-customer-delivery-xml', kwargs={'pk': document.pk})}?token={xml_token}"
            )

    return Phase2DeliveryLinks(
        pdf_url=pdf_url,
        xml_url=xml_url,
        page_url=page_url,
        expires_in_seconds=PHASE2_CUSTOMER_DELIVERY_MAX_AGE_SECONDS,
    )


def _document_label(document) -> str:
    number = str(getattr(document, "document_number", "") or "").strip()
    definition = getattr(getattr(document, "definition", None), "name", "") or "Invoice"
    return f"{definition} {number}".strip()


def _build_delivery_email(*, document, recipient: Phase2DeliveryRecipient, links: Phase2DeliveryLinks, note: str = "") -> tuple[str, str, str, dict[str, Any]]:
    seller_name = str(getattr(getattr(document, "business", None), "name", "") or "").strip() or "the seller"
    doc_label = _document_label(document)
    subject = f"{doc_label} from {seller_name}"
    context = _customer_page_context(document=document, links=links, recipient=recipient, note=note)
    greeting = f"Hello {recipient.name}," if recipient.name else "Hello,"
    note_block = f"\n\nMessage from {seller_name}:\n{note.strip()}" if note and note.strip() else ""
    xml_block = f"\nOfficial XML: {links.xml_url}" if links.xml_url else ""
    customer_page = links.page_url or links.pdf_url
    text_body = (
        f"{greeting}\n\n"
        f"{seller_name} has sent you {doc_label}.\n\n"
        f"Open secure download page: {customer_page}\n"
        f"Download PDF directly: {links.pdf_url}"
        f"{xml_block}"
        f"{note_block}\n\n"
        f"These secure links expire in {links.expires_in_label}.\n"
    )
    html_body = render_to_string("zatca/phase2/customer_delivery_email.html", context)
    preview = {
        "subject": subject,
        "text_body": text_body,
        "html_body": html_body,
        "customer_page_url": customer_page,
        "document_label": doc_label,
        "seller_name": seller_name,
        "expires_in_label": links.expires_in_label,
    }
    return subject, text_body, html_body, preview


def render_phase2_customer_delivery_page(*, document, links: Phase2DeliveryLinks, token_data: dict[str, Any] | None = None) -> str:
    context = _customer_page_context(document=document, links=links)
    context["delivery_id"] = (token_data or {}).get("delivery_id", "")
    return render_to_string("zatca/phase2/customer_delivery_page.html", context)


def send_phase2_customer_delivery(*, document, actor, request, recipient_email: str | None = None, recipient_name: str = "", message: str = "", include_xml: bool = True, dry_run: bool = False) -> Phase2DeliveryResult:
    record = getattr(document, "zatca_record", None)
    state = validate_phase2_customer_delivery_allowed(document, record=record)

    email = _normalize_email(recipient_email or infer_phase2_customer_email(document))
    if not email:
        raise ValidationError({"recipient_email": "Customer email is required before sending the invoice."})
    name = str(recipient_name or infer_phase2_customer_name(document) or "").strip()
    recipient = Phase2DeliveryRecipient(email=email, name=name)
    delivery_id = str(uuid4())
    links = build_phase2_delivery_links(
        request=request,
        document=document,
        delivery_id=delivery_id,
        include_xml=bool(include_xml),
    )

    base_payload = {
        "delivery_id": delivery_id,
        "recipient_email": _mask_email(email),
        "recipient_name": name,
        "include_xml": bool(include_xml),
        "dry_run": bool(dry_run),
        "business_status": state.business_status,
        "pdf_link_expires_in_seconds": links.expires_in_seconds,
        "xml_link_included": bool(links.xml_url),
    }
    log_phase2_audit_event(
        actor=actor,
        action=f"{PHASE2_CUSTOMER_DELIVERY_ACTION_PREFIX}.requested",
        document=document,
        record=record,
        payload=base_payload,
        request=request,
    )

    sent_at = timezone.now()
    if dry_run:
        subject, text_body, html_body, preview = _build_delivery_email(
            document=document,
            recipient=recipient,
            links=links,
            note=message,
        )
        result = Phase2DeliveryResult(
            delivery_id=delivery_id,
            status="drafted",
            status_label="Delivery preview created",
            recipient=recipient,
            links=links,
            email_sent=False,
            message="Delivery preview created. No email was sent.",
            sent_at=sent_at,
            preview=preview,
        )
        log_phase2_audit_event(
            actor=actor,
            action=f"{PHASE2_CUSTOMER_DELIVERY_ACTION_PREFIX}.preview_created",
            document=document,
            record=record,
            payload={**base_payload, "status": result.status},
            request=request,
        )
        return result

    subject, text_body, html_body, preview = _build_delivery_email(
        document=document,
        recipient=recipient,
        links=links,
        note=message,
    )
    from_email = getattr(settings, "DEFAULT_FROM_EMAIL", "") or None
    try:
        email_message = EmailMultiAlternatives(subject, text_body, from_email, [email])
        email_message.attach_alternative(html_body, "text/html")
        sent_count = email_message.send(fail_silently=False)
    except Exception as exc:
        log_phase2_audit_event(
            actor=actor,
            action=f"{PHASE2_CUSTOMER_DELIVERY_ACTION_PREFIX}.failed",
            document=document,
            record=record,
            payload=redact_sensitive_payload({**base_payload, "error": str(exc)}),
            request=request,
        )
        raise ValidationError({"delivery": f"Unable to send customer email: {exc}"}) from exc

    status = "sent" if sent_count else "failed"
    status_label = "Sent to customer" if sent_count else "Email backend did not send the message"
    result = Phase2DeliveryResult(
        delivery_id=delivery_id,
        status=status,
        status_label=status_label,
        recipient=recipient,
        links=links,
        email_sent=bool(sent_count),
        message=status_label,
        sent_at=sent_at,
        preview={"subject": preview.get("subject"), "customer_page_url": preview.get("customer_page_url")},
    )
    log_phase2_audit_event(
        actor=actor,
        action=f"{PHASE2_CUSTOMER_DELIVERY_ACTION_PREFIX}.{status}",
        document=document,
        record=record,
        payload={**base_payload, "status": status, "email_sent": bool(sent_count)},
        request=request,
    )
    return result


def _delivery_status_label(status: str) -> str:
    return {
        "requested": "Delivery requested",
        "preview_created": "Preview created",
        "sent": "Sent to customer",
        "failed": "Delivery failed",
        "page_viewed": "Customer opened download page",
        "pdf_downloaded": "Customer downloaded PDF",
        "xml_downloaded": "Customer downloaded XML",
    }.get(status, str(status or "").replace("_", " ").title())


def list_phase2_customer_delivery_events(*, document, limit: int = 50) -> list[dict[str, Any]]:
    try:
        from apps.audits.models import AuditEvent
    except Exception:
        return []

    limit = max(1, min(int(limit or 50), 200))
    rows = []
    events = (
        AuditEvent.objects
        .filter(payload__document_id=str(getattr(document, "id", "")), action__startswith=PHASE2_CUSTOMER_DELIVERY_ACTION_PREFIX)
        .select_related("actor")
        .order_by("-created_at")[:limit]
    )
    for event in events:
        payload = redact_sensitive_payload(event.payload or {})
        actor = getattr(event, "actor", None)
        actor_label = (
            getattr(actor, "get_full_name", lambda: "")()
            or getattr(actor, "email", "")
            or getattr(actor, "username", "")
            or "System"
        )
        rows.append({
            "id": str(event.id),
            "action": event.action,
            "status": str(event.action).split(".")[-1],
            "actor": actor_label,
            "delivery_id": payload.get("delivery_id", ""),
            "recipient_email": payload.get("recipient_email", ""),
            "recipient_name": payload.get("recipient_name", ""),
            "xml_link_included": bool(payload.get("xml_link_included")),
            "created_at": event.created_at.isoformat() if event.created_at else None,
            "resend_allowed": str(event.action).endswith(".sent"),
            "status_label": _delivery_status_label(str(event.action).split(".")[-1]),
            "payload": payload,
        })
    return rows


def build_phase2_delivery_summary(document) -> dict[str, Any] | None:
    if get_document_workspace_area(document) != "phase2":
        return None
    events = list_phase2_customer_delivery_events(document=document, limit=20)
    sent_events = [event for event in events if event.get("status") == "sent"]
    failed_events = [event for event in events if event.get("status") == "failed"]
    latest = events[0] if events else None
    customer_email = ""
    try:
        customer_email = _normalize_email(infer_phase2_customer_email(document))
    except Exception:
        customer_email = infer_phase2_customer_email(document)
    state = build_phase2_business_lifecycle(document, record=getattr(document, "zatca_record", None))
    return {
        "send_allowed": bool(state.send_allowed),
        "customer_email_available": bool(customer_email),
        "default_customer_email": _mask_email(customer_email) if customer_email else "",
        "delivery_count": len(sent_events),
        "failed_count": len(failed_events),
        "latest_delivery": latest,
        "latest_delivery_label": latest.get("status_label") if latest else "Not sent yet",
        "delivery_page_enabled": True,
        "can_preview_delivery": bool(state.send_allowed),
        "link_expiry_seconds": PHASE2_CUSTOMER_DELIVERY_MAX_AGE_SECONDS,
        "link_expiry_label": _format_duration(PHASE2_CUSTOMER_DELIVERY_MAX_AGE_SECONDS),
    }


__all__ = [
    "PHASE2_CUSTOMER_DELIVERY_MAX_AGE_SECONDS",
    "build_phase2_delivery_summary",
    "build_phase2_delivery_token",
    "infer_phase2_customer_email",
    "list_phase2_customer_delivery_events",
    "load_phase2_delivery_token",
    "render_phase2_customer_delivery_page",
    "send_phase2_customer_delivery",
    "validate_phase2_customer_delivery_allowed",
]
