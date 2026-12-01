from __future__ import annotations

from typing import Any

from django.conf import settings
from django.core import signing
from django.http import Http404
from django.urls import reverse
from rest_framework.exceptions import ValidationError

from apps.documents.models import Document

from .business import _resolve_request_user
from .documents import validate_requested_format

SIGNED_DOCUMENT_LINK_SALT = "api.v1.documents.browser-link"
SIGNED_DOCUMENT_LINK_MAX_AGE_SECONDS = getattr(
    settings,
    "SIGNED_DOCUMENT_LINK_MAX_AGE_SECONDS",
    300,
)


def build_signed_document_token(
    *,
    document: Document,
    action_name: str,
    requested_format: str,
    user_id: int | None,
) -> str:
    payload = {
        "document_id": str(document.pk),
        "business_id": str(document.business_id) if document.business_id else None,
        "action": action_name,
        "format": requested_format,
        "user_id": user_id,
        "document_updated_at": (
            document.updated_at.isoformat()
            if getattr(document, "updated_at", None)
            else None
        ),
    }
    return signing.dumps(payload, salt=SIGNED_DOCUMENT_LINK_SALT)


def load_and_validate_signed_document_token(
    *,
    token: str,
    expected_document_id: str,
    expected_action: str,
):
    try:
        payload = signing.loads(
            token,
            salt=SIGNED_DOCUMENT_LINK_SALT,
            max_age=SIGNED_DOCUMENT_LINK_MAX_AGE_SECONDS,
        )
    except signing.SignatureExpired as exc:
        raise ValidationError({"token": "Document link has expired."}) from exc
    except signing.BadSignature as exc:
        raise ValidationError(
            {"token": "Invalid or expired document link."}
        ) from exc

    if str(payload.get("document_id")) != str(expected_document_id):
        raise ValidationError({"token": "Document link is invalid."})

    if payload.get("action") != expected_action:
        raise ValidationError({"token": "Document link action is invalid."})

    requested_format = validate_requested_format(payload.get("format", "pdf"))

    return {
        "document_id": str(payload["document_id"]),
        "business_id": payload.get("business_id"),
        "action": payload["action"],
        "format": requested_format,
        "user_id": payload.get("user_id"),
        "document_updated_at": payload.get("document_updated_at"),
    }


def get_signed_document(pk):
    try:
        return (
            Document.objects
            .select_related(
                "business",
                "business__owner",
                "definition",
                "created_by",
                "template_version",
                "seller_party",
                "buyer_party",
                "current_artifact",
            )
            .get(pk=pk)
        )
    except Document.DoesNotExist as exc:
        raise Http404("Document not found.") from exc


def validate_signed_document_access(*, request, token_data: dict[str, Any], document: Document):
    request_user = _resolve_request_user(request)
    token_user_id = token_data.get("user_id")
    if token_user_id and request_user is None:
        raise ValidationError(
            {"token": "Authentication is required to use this signed document link."}
        )

    if token_user_id and str(token_user_id) != str(request_user.id):
        raise ValidationError(
            {"token": "This signed document link does not belong to the current user."}
        )

    if str(token_data.get("document_id")) != str(document.pk):
        raise ValidationError({"token": "Document link is invalid."})

    token_business_id = token_data.get("business_id")
    if token_business_id and str(token_business_id) != str(document.business_id):
        raise ValidationError({"token": "Document link is invalid."})

    token_updated_at = token_data.get("document_updated_at")
    current_updated_at = (
        document.updated_at.isoformat()
        if getattr(document, "updated_at", None)
        else None
    )
    if token_updated_at and current_updated_at and token_updated_at != current_updated_at:
        raise ValidationError(
            {"token": "Document link is stale. Generate a new document link."}
        )


def build_signed_document_url(
    request,
    *,
    document: Document,
    action_name: str,
    requested_format: str,
) -> str:
    token = build_signed_document_token(
        document=document,
        action_name=action_name,
        requested_format=requested_format,
        user_id=(
            getattr(request.user, "id", None)
            if getattr(request, "user", None) and request.user.is_authenticated
            else None
        ),
    )

    url_name = f"api_v1:document-signed-{action_name}"
    base_url = request.build_absolute_uri(
        reverse(url_name, kwargs={"pk": document.pk})
    )
    base_url = base_url.replace("/api/v1/api/v1/", "/api/v1/")
    separator = "&" if "?" in base_url else "?"
    return f"{base_url}{separator}token={token}"
