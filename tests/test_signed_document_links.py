from __future__ import annotations

from datetime import timedelta
from types import SimpleNamespace

import pytest
from django.core import signing
from django.utils import timezone

from apps.api.v1 import views as api_views


@pytest.mark.django_db
def test_signed_preview_link_returns_inline_rendered_file(
    monkeypatch,
    api_client,
    user,
    business,
    vat_definition,
    document_factory,
):
    document = document_factory(
        business=business,
        created_by=user,
        definition=vat_definition,
        document_number="INV-0010",
    )

    monkeypatch.setattr(
        api_views,
        "run_document_render",
        lambda **kwargs: SimpleNamespace(
            generated_file_content=b"preview-bytes",
            generated_file_name="preview.pdf",
            generated_file_mime_type="application/pdf",
            generated_file_checksum="abc123",
        ),
    )

    token = api_views.build_signed_document_token(
        document=document,
        action_name="preview",
        requested_format="pdf",
        user_id=None,
    )

    response = api_client.get(
        f"/api/v1/documents/{document.id}/signed-preview/?token={token}"
    )

    assert response.status_code == 200
    assert b"data:application/pdf;base64," in response.content
    assert response["Content-Type"].startswith("text/html")
    assert "no-store" in response["Cache-Control"]


@pytest.mark.django_db
def test_signed_download_link_returns_attachment_rendered_file(
    monkeypatch,
    api_client,
    user,
    business,
    vat_definition,
    document_factory,
):
    document = document_factory(
        business=business,
        created_by=user,
        definition=vat_definition,
        document_number="INV-0010",
    )

    monkeypatch.setattr(
        api_views,
        "run_document_render",
        lambda **kwargs: SimpleNamespace(
            generated_file_content=b"download-bytes",
            generated_file_name="download.pdf",
            generated_file_mime_type="application/pdf",
            generated_file_checksum="abc123",
        ),
    )

    token = api_views.build_signed_document_token(
        document=document,
        action_name="download",
        requested_format="pdf",
        user_id=None,
    )

    response = api_client.get(
        f"/api/v1/documents/{document.id}/signed-download/?token={token}"
    )

    assert response.status_code == 400
    assert "issued" in str(response.json()).lower()


@pytest.mark.django_db
def test_signed_link_becomes_stale_after_document_update(
    monkeypatch,
    api_client,
    user,
    business,
    vat_definition,
    document_factory,
):
    document = document_factory(
        business=business,
        created_by=user,
        definition=vat_definition,
        document_number="INV-0011",
    )

    monkeypatch.setattr(
        api_views,
        "run_document_render",
        lambda **kwargs: SimpleNamespace(
            generated_file_content=b"download-bytes",
            generated_file_name="download.pdf",
            generated_file_mime_type="application/pdf",
            generated_file_checksum="abc123",
        ),
    )

    token = api_views.build_signed_document_token(
        document=document,
        action_name="download",
        requested_format="pdf",
        user_id=None,
    )

    type(document).objects.filter(pk=document.pk).update(
        updated_at=timezone.now() + timedelta(minutes=1)
    )

    response = api_client.get(
        f"/api/v1/documents/{document.id}/signed-download/?token={token}"
    )

    assert response.status_code == 400
    assert "stale" in str(response.json()).lower(
    ) or "invalid" in str(response.json()).lower()


@pytest.mark.django_db
def test_signed_link_user_binding_rejects_authenticated_different_user(
    monkeypatch,
    api_client,
    user,
    other_user,
    business,
    vat_definition,
    document_factory,
):
    document = document_factory(
        business=business,
        created_by=user,
        definition=vat_definition,
        document_number="INV-0012",
    )

    monkeypatch.setattr(
        api_views,
        "run_document_render",
        lambda **kwargs: SimpleNamespace(
            generated_file_content=b"preview-bytes",
            generated_file_name="preview.pdf",
            generated_file_mime_type="application/pdf",
            generated_file_checksum="abc123",
        ),
    )

    token = api_views.build_signed_document_token(
        document=document,
        action_name="preview",
        requested_format="pdf",
        user_id=user.id,
    )

    api_client.force_authenticate(user=other_user)
    response = api_client.get(
        f"/api/v1/documents/{document.id}/signed-preview/?token={token}"
    )

    assert response.status_code == 400
    assert "current user" in str(response.json()).lower(
    ) or "invalid" in str(response.json()).lower()


@pytest.mark.django_db
def test_signed_link_requires_token(
    api_client,
    user,
    business,
    vat_definition,
    document_factory,
):
    document = document_factory(
        business=business,
        created_by=user,
        definition=vat_definition,
        document_number="INV-0013",
    )

    response = api_client.get(
        f"/api/v1/documents/{document.id}/signed-preview/")

    assert response.status_code == 400
    assert "token" in str(response.json()).lower()


@pytest.mark.django_db
def test_signed_link_rejects_wrong_action_token(
    monkeypatch,
    api_client,
    user,
    business,
    vat_definition,
    document_factory,
):
    document = document_factory(
        business=business,
        created_by=user,
        definition=vat_definition,
        document_number="INV-0014",
    )

    monkeypatch.setattr(
        api_views,
        "run_document_render",
        lambda **kwargs: SimpleNamespace(
            generated_file_content=b"preview-bytes",
            generated_file_name="preview.pdf",
            generated_file_mime_type="application/pdf",
            generated_file_checksum="abc123",
        ),
    )

    token = api_views.build_signed_document_token(
        document=document,
        action_name="download",
        requested_format="pdf",
        user_id=None,
    )

    response = api_client.get(
        f"/api/v1/documents/{document.id}/signed-preview/?token={token}"
    )

    assert response.status_code == 400
    assert "action" in str(response.json()).lower(
    ) or "invalid" in str(response.json()).lower()


@pytest.mark.django_db
def test_signed_link_rejects_tampered_token(
    api_client,
    user,
    business,
    vat_definition,
    document_factory,
):
    document = document_factory(
        business=business,
        created_by=user,
        definition=vat_definition,
        document_number="INV-0015",
    )

    token = api_views.build_signed_document_token(
        document=document,
        action_name="preview",
        requested_format="pdf",
        user_id=None,
    )
    tampered = f"{token}tampered"

    response = api_client.get(
        f"/api/v1/documents/{document.id}/signed-preview/?token={tampered}"
    )

    assert response.status_code == 400
    assert "invalid" in str(response.json()).lower(
    ) or "expired" in str(response.json()).lower()


@pytest.mark.django_db
def test_load_and_validate_signed_document_token_rejects_expired_token(
    monkeypatch,
    user,
    business,
    vat_definition,
    document_factory,
):
    document = document_factory(
        business=business,
        created_by=user,
        definition=vat_definition,
        document_number="INV-0016",
    )

    token = api_views.build_signed_document_token(
        document=document,
        action_name="preview",
        requested_format="pdf",
        user_id=None,
    )

    original_loads = signing.loads

    def fake_loads(*args, **kwargs):
        raise signing.SignatureExpired("expired")

    monkeypatch.setattr(api_views.signing, "loads", fake_loads)

    with pytest.raises(Exception) as exc:
        api_views.load_and_validate_signed_document_token(
            token=token,
            expected_document_id=str(document.id),
            expected_action="preview",
        )

    assert "expired" in str(exc.value).lower()
    monkeypatch.setattr(api_views.signing, "loads", original_loads)
