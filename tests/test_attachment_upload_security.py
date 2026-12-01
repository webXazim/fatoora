from __future__ import annotations

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile


@pytest.mark.django_db
def test_attachment_upload_accepts_allowed_pdf(
    authed_business_client,
    user,
    business,
    vat_definition,
    document_factory,
):
    document = document_factory(
        business=business,
        created_by=user,
        definition=vat_definition,
        document_number="INV-UP-1",
    )
    upload = SimpleUploadedFile(
        "proof.pdf",
        b"%PDF-1.4\n%test\n",
        content_type="application/pdf",
    )

    response = authed_business_client.post(
        f"/api/v1/documents/{document.id}/attachments/",
        data={"files": [upload]},
        format="multipart",
        HTTP_X_BUSINESS_ID=str(business.id),
    )

    assert response.status_code == 201
    document.refresh_from_db()
    attachment = document.attachments.get()
    assert attachment.original_filename == "proof.pdf"
    assert attachment.mime_type == "application/pdf"
    assert attachment.metadata["security_checked"] is True


@pytest.mark.django_db
def test_attachment_upload_rejects_dangerous_extension(
    authed_business_client,
    user,
    business,
    vat_definition,
    document_factory,
):
    document = document_factory(
        business=business,
        created_by=user,
        definition=vat_definition,
        document_number="INV-UP-2",
    )
    upload = SimpleUploadedFile(
        "proof.pdf.exe",
        b"MZ executable",
        content_type="application/pdf",
    )

    response = authed_business_client.post(
        f"/api/v1/documents/{document.id}/attachments/",
        data={"files": [upload]},
        format="multipart",
        HTTP_X_BUSINESS_ID=str(business.id),
    )

    assert response.status_code == 400
    assert "blocked" in str(response.json()).lower()
    assert document.attachments.count() == 0


@pytest.mark.django_db
def test_attachment_upload_rejects_spoofed_pdf(
    authed_business_client,
    user,
    business,
    vat_definition,
    document_factory,
):
    document = document_factory(
        business=business,
        created_by=user,
        definition=vat_definition,
        document_number="INV-UP-3",
    )
    upload = SimpleUploadedFile(
        "proof.pdf",
        b"not actually a pdf",
        content_type="application/pdf",
    )

    response = authed_business_client.post(
        f"/api/v1/documents/{document.id}/attachments/",
        data={"files": [upload]},
        format="multipart",
        HTTP_X_BUSINESS_ID=str(business.id),
    )

    assert response.status_code == 400
    assert "signature" in str(response.json()).lower()
    assert document.attachments.count() == 0


@pytest.mark.django_db
def test_attachment_upload_rejects_batch_without_partial_save(
    authed_business_client,
    user,
    business,
    vat_definition,
    document_factory,
):
    document = document_factory(
        business=business,
        created_by=user,
        definition=vat_definition,
        document_number="INV-UP-4",
    )
    good_upload = SimpleUploadedFile(
        "proof.pdf",
        b"%PDF-1.4\n%test\n",
        content_type="application/pdf",
    )
    bad_upload = SimpleUploadedFile(
        "runme.exe",
        b"MZ executable",
        content_type="application/octet-stream",
    )

    response = authed_business_client.post(
        f"/api/v1/documents/{document.id}/attachments/",
        data={"files": [good_upload, bad_upload]},
        format="multipart",
        HTTP_X_BUSINESS_ID=str(business.id),
    )

    assert response.status_code == 400
    assert document.attachments.count() == 0


@pytest.mark.django_db
def test_attachment_upload_rejects_more_than_three_files(
    authed_business_client,
    user,
    business,
    vat_definition,
    document_factory,
):
    document = document_factory(
        business=business,
        created_by=user,
        definition=vat_definition,
        document_number="INV-UP-5",
    )
    uploads = [
        SimpleUploadedFile(
            f"proof-{index}.pdf",
            b"%PDF-1.4\n%test\n",
            content_type="application/pdf",
        )
        for index in range(4)
    ]

    response = authed_business_client.post(
        f"/api/v1/documents/{document.id}/attachments/",
        data={"files": uploads},
        format="multipart",
        HTTP_X_BUSINESS_ID=str(business.id),
    )

    assert response.status_code == 400
    assert "up to 3" in str(response.json()).lower()
    assert document.attachments.count() == 0
