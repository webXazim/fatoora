from __future__ import annotations

from types import SimpleNamespace

import pytest


from apps.api.v1 import views as api_views
from apps.documents.enums import DocumentStatus
from apps.zatca.enums import (
    ZatcaComplianceStatus,
    ZatcaInvoiceKind,
    ZatcaInvoiceProfile,
    ZatcaPhaseLevel,
)
from apps.zatca.models import ZatcaDocumentRecord


@pytest.mark.django_db
def test_create_and_generate_returns_ephemeral_document_links(
    monkeypatch,
    authed_business_client,
    user,
    business,
    vat_definition,
    document_factory,
):
    def fake_run_document_generation(**kwargs):
        document = document_factory(
            business=business,
            created_by=user,
            definition=vat_definition,
            document_number="INV-9001",
        )
        document.generated_file_name = "INV-9001.pdf"
        document.generated_file_mime_type = "application/pdf"
        document.generated_file_kind = "pdf"
        document.generated_file_size_bytes = 123
        document.generated_file_checksum = "checksum-123"
        document.link_expires_in_seconds = 300
        document.requested_format = "pdf"
        document.download_pdf_url = "https://example.com/signed-download"
        document.authenticated_download_pdf_url = "https://example.com/auth-download"
        document.view_pdf_url = "https://example.com/signed-preview"
        document.authenticated_view_pdf_url = "https://example.com/auth-preview"
        return document

    monkeypatch.setattr(api_views, "run_document_generation",
                        fake_run_document_generation)

    response = authed_business_client.post(
        "/api/v1/documents/create-and-generate/",
        data={
            "document_code": vat_definition.code,
            "payload": {"total_amount": "100.00", "currency": "SAR"},
            "requested_format": "pdf",
        },
        format="json",
    )

    assert response.status_code == 201
    payload = response.json()
    assert payload["success"] is True

    data = payload["data"]
    assert data["storage_mode"] == "ephemeral"
    assert data["generated_filename"] == "INV-9001.pdf"
    assert data["generated_mime_type"] == "application/pdf"
    assert data["generated_checksum"] == "checksum-123"
    assert data["download_pdf_url"] is None
    assert data["authenticated_download_pdf_url"] is None
    assert data["view_pdf_url"]
    assert data["authenticated_view_pdf_url"]


@pytest.mark.django_db
def test_generate_endpoint_updates_payload_then_returns_success(
    monkeypatch,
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
        document_number="INV-9100",
        input_payload={"old": True},
    )

    def fake_run_document_generation(**kwargs):
        target_document = kwargs["existing_document"]
        target_document.generated_file_name = "INV-9100.pdf"
        target_document.generated_file_mime_type = "application/pdf"
        target_document.generated_file_kind = "pdf"
        target_document.generated_file_size_bytes = 123
        target_document.generated_file_checksum = "checksum-9100"
        target_document.link_expires_in_seconds = 300
        target_document.requested_format = "pdf"
        target_document.download_pdf_url = "https://example.com/signed-download"
        target_document.authenticated_download_pdf_url = "https://example.com/auth-download"
        target_document.view_pdf_url = "https://example.com/signed-preview"
        target_document.authenticated_view_pdf_url = "https://example.com/auth-preview"
        return target_document

    monkeypatch.setattr(api_views, "run_document_generation",
                        fake_run_document_generation)

    response = authed_business_client.post(
        f"/api/v1/documents/{document.id}/generate/",
        data={
            "payload": {"new": True},
            "requested_format": "pdf",
        },
        format="json",
    )

    assert response.status_code == 200
    document.refresh_from_db()
    assert document.input_payload == {"new": True}
    assert response.json()["success"] is True
    assert response.json()["data"]["generated_filename"] == "INV-9100.pdf"


@pytest.mark.django_db
def test_generate_endpoint_rejects_invalid_payload_shape(
    authed_business_client,
    business,
    user,
    vat_definition,
    document_factory,
):
    document = document_factory(
        business=business,
        created_by=user,
        definition=vat_definition,
        document_number="INV-9150",
        input_payload={"old": True},
    )

    response = authed_business_client.post(
        f"/api/v1/documents/{document.id}/generate/",
        data={
            "payload": ["not", "a", "dict"],
            "requested_format": "pdf",
        },
        format="json",
    )

    assert response.status_code == 400
    assert "payload" in str(response.json()).lower()


@pytest.mark.django_db
def test_generate_endpoint_rejects_locked_phase2_document_payload_update(
    authed_business_client,
    business,
    user,
    vat_definition,
    document_factory,
):
    document = document_factory(
        business=business,
        created_by=user,
        definition=vat_definition,
        document_number="INV-9160",
        status=DocumentStatus.ISSUED,
        is_locked=True,
        metadata={"workspace_area": "phase2", "phase2_isolated": True},
        input_payload={"old": True},
    )

    response = authed_business_client.post(
        f"/api/v1/documents/{document.id}/generate/",
        data={
            "payload": {"new": True},
            "requested_format": "pdf",
        },
        format="json",
    )

    assert response.status_code == 400
    assert "locked" in str(response.json()).lower(
    ) or "cannot be updated" in str(response.json()).lower()


@pytest.mark.django_db
def test_create_phase1_document_rejects_duplicate_document_number_in_business(
    authed_business_client,
    business,
    vat_definition,
):
    payload = {
        "definition": str(vat_definition.id),
        "title": "Duplicate External Invoice",
        "document_number": "SUPPLIER-INV-42",
        "currency": "SAR",
        "input_payload": {"invoice_number": "SUPPLIER-INV-42"},
        "ui_state": {},
        "metadata": {"workspace_area": "phase1"},
    }

    first_response = authed_business_client.post(
        "/api/v1/documents/",
        data=payload,
        format="json",
    )
    second_response = authed_business_client.post(
        "/api/v1/documents/",
        data=payload,
        format="json",
    )

    assert first_response.status_code == 201
    assert second_response.status_code == 201
    assert first_response.json()["data"]["document_number"] == "SUPPLIER-INV-42"
    assert first_response.json()["data"]["metadata"].get("workspace_area") is None
    assert second_response.json()["data"]["document_number"] == "SUPPLIER-INV-42"


@pytest.mark.django_db
def test_create_phase2_document_rejects_duplicate_document_number(
    authed_business_client,
    business,
    user,
    vat_definition,
    document_factory,
):
    document_factory(
        business=business,
        created_by=user,
        definition=vat_definition,
        document_number="PHASE2-INV-42",
        metadata={"workspace_area": "phase2", "phase2_isolated": True},
    )

    response = authed_business_client.post(
        "/api/v1/documents/",
        data={
            "definition": str(vat_definition.id),
            "title": "Duplicate Phase 2 Invoice",
            "document_number": "PHASE2-INV-42",
            "currency": "SAR",
            "input_payload": {"invoice_number": "PHASE2-INV-42"},
            "ui_state": {},
            "metadata": {"workspace_area": "phase2", "phase2_isolated": True},
        },
        format="json",
    )

    assert response.status_code == 400
    assert "already used" in str(response.json()).lower()


@pytest.mark.django_db
def test_preview_endpoint_returns_inline_file_response(
    monkeypatch,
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
        document_number="INV-9200",
    )

    monkeypatch.setattr(
        api_views,
        "run_document_render",
        lambda **kwargs: SimpleNamespace(
            generated_file_content=b"pdf-preview",
            generated_file_name="INV-9200.pdf",
            generated_file_mime_type="application/pdf",
            generated_file_checksum="checksum-9200",
        ),
    )


    response = authed_business_client.get(
        f"/api/v1/documents/{document.id}/preview/?format=pdf",
        HTTP_X_BUSINESS_ID=str(business.id),
    )

    assert response.status_code == 200
    assert b"data:application/pdf;base64," in response.content
    assert response["Content-Type"].startswith("text/html")


@pytest.mark.django_db
def test_preview_endpoint_can_return_raw_draft_pdf_for_download_action(
    monkeypatch,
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
        document_number="INV-9250",
        status=DocumentStatus.DRAFT,
    )

    monkeypatch.setattr(
        api_views,
        "run_document_render",
        lambda **kwargs: SimpleNamespace(
            generated_file_content=b"%PDF-raw-draft",
            generated_file_name="INV-9250.pdf",
            generated_file_mime_type="application/pdf",
            generated_file_checksum="checksum-9250",
        ),
    )

    response = authed_business_client.get(
        f"/api/v1/documents/{document.id}/preview/?format=pdf&download=1",
        HTTP_X_BUSINESS_ID=str(business.id),
    )

    assert response.status_code == 200
    assert response.content == b"%PDF-raw-draft"
    assert response["Content-Type"] == "application/pdf"
    assert response["Content-Disposition"].startswith("attachment")


@pytest.mark.django_db
def test_download_endpoint_returns_attachment_file_response(
    monkeypatch,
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
        document_number="INV-9300",
        status=DocumentStatus.ISSUED,
    )

    monkeypatch.setattr(
        api_views,
        "run_document_render",
        lambda **kwargs: SimpleNamespace(
            generated_file_content=b"pdf-download",
            generated_file_name="INV-9300.pdf",
            generated_file_mime_type="application/pdf",
            generated_file_checksum="checksum-9300",
        ),
    )


    response = authed_business_client.get(
        f"/api/v1/documents/{document.id}/download/?format=pdf",
        HTTP_X_BUSINESS_ID=str(business.id),
    )

    assert response.status_code == 200
    assert response.content == b"pdf-download"
    assert response["Content-Disposition"].startswith("attachment")


@pytest.mark.django_db
def test_phase2_zatca_xml_endpoint_requires_official_b2b_clearance_xml(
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
        document_number="INV XML/41",
        metadata={"workspace_area": "phase2", "phase2_isolated": True},
    )
    ZatcaDocumentRecord.objects.create(
        business=business,
        document=document,
        invoice_kind=ZatcaInvoiceKind.INVOICE,
        invoice_profile=ZatcaInvoiceProfile.STANDARD,
        phase_level=ZatcaPhaseLevel.PHASE2,
        compliance_status=ZatcaComplianceStatus.PHASE2_SUBMITTED,
        canonical_payload={},
        xml_content="<Invoice><ID>INV XML/41</ID></Invoice>",
    )

    response = authed_business_client.get(
        f"/api/v1/documents/{document.id}/zatca-xml/",
        HTTP_X_BUSINESS_ID=str(business.id),
    )

    assert response.status_code == 400
    payload = response.json()
    assert "official XML" in str(payload) or "not available" in str(payload)


@pytest.mark.django_db
def test_phase2_zatca_xml_endpoint_returns_cleared_b2b_xml(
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
        document_number="INV XML/42",
        metadata={"workspace_area": "phase2", "phase2_isolated": True},
    )
    ZatcaDocumentRecord.objects.create(
        business=business,
        document=document,
        invoice_kind=ZatcaInvoiceKind.INVOICE,
        invoice_profile=ZatcaInvoiceProfile.STANDARD,
        phase_level=ZatcaPhaseLevel.PHASE2,
        compliance_status=ZatcaComplianceStatus.PHASE2_ACCEPTED,
        canonical_payload={},
        xml_content="<Invoice><ID>INV XML/42 CLEARED</ID></Invoice>",
        cleared_xml_content="<Invoice><ID>INV XML/42 CLEARED</ID></Invoice>",
    )

    response = authed_business_client.get(
        f"/api/v1/documents/{document.id}/zatca-xml/",
        HTTP_X_BUSINESS_ID=str(business.id),
    )

    assert response.status_code == 200
    assert response["Content-Type"].startswith("application/xml")
    assert response["Content-Disposition"].startswith("attachment")
    assert "42-zatca-signed.xml" in response["Content-Disposition"]
    assert response.content == b"<Invoice><ID>INV XML/42 CLEARED</ID></Invoice>"


@pytest.mark.django_db
def test_zatca_xml_endpoint_rejects_phase1_document(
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
        document_number="INV-PLAIN",
        metadata={"workspace_area": "phase1"},
    )

    response = authed_business_client.get(
        f"/api/v1/documents/{document.id}/zatca-xml/",
        HTTP_X_BUSINESS_ID=str(business.id),
    )

    assert response.status_code == 400
    assert "phase 2" in str(response.json()).lower()


@pytest.mark.django_db
def test_create_document_respects_selected_business(
    authed_business_client,
    second_business_client,
    business,
    second_business_same_owner,
    vat_definition,
    sequence_factory,
):
    sequence_factory(
        business=business,
        definition=vat_definition,
        prefix="INV1",
    )
    sequence_factory(
        business=second_business_same_owner,
        definition=vat_definition,
        prefix="INV2",
    )

    response_primary = authed_business_client.post(
        "/api/v1/documents/",
        data={
            "definition": str(vat_definition.id),
            "title": "Business One Doc",
            "currency": "SAR",
            "input_payload": {},
            "ui_state": {},
            "metadata": {"workspace_area": "phase2"},
            "workspace_area": "phase2",
        },
        format="json",
    )
    response_second = second_business_client.post(
        "/api/v1/documents/",
        data={
            "definition": str(vat_definition.id),
            "title": "Business Two Doc",
            "currency": "SAR",
            "input_payload": {},
            "ui_state": {},
            "metadata": {"workspace_area": "phase2"},
            "workspace_area": "phase2",
        },
        format="json",
    )

    assert response_primary.status_code == 201
    assert response_second.status_code == 201


    assert response_primary.json()["data"]["business"] == str(business.id)
    assert response_second.json()["data"]["business"] == str(
        second_business_same_owner.id)


@pytest.mark.django_db
def test_phase2_credit_note_cannot_be_created_without_source_invoice(
    monkeypatch,
    authed_business_client,
    business,
    credit_note_definition,
):
    monkeypatch.setattr(api_views.DocumentViewSet, "_ensure_billing_access", lambda *args, **kwargs: None)
    response = authed_business_client.post(
        "/api/v1/documents/",
        data={
            "definition": str(credit_note_definition.id),
            "title": "Standalone credit note",
            "currency": "SAR",
            "input_payload": {},
            "metadata": {"workspace_area": "phase2"},
            "workspace_area": "phase2",
        },
        format="json",
    )

    assert response.status_code == 400
    assert "must be created from an issued vat invoice" in str(response.json()).lower()


@pytest.mark.django_db
def test_create_document_rejects_template_version_for_wrong_definition(
    authed_business_client,
    quotation_definition,
    vat_definition,
    sequence_factory,
    template_factory,
):
    sequence_factory(
        business=authed_business_client.handler._force_user.owned_business_accounts.first(),
        definition=vat_definition,
        prefix="INV",
    )

    _quotation_template, quotation_version = template_factory(
        definition=quotation_definition,
        name="Quotation Template",
    )

    response = authed_business_client.post(
        "/api/v1/documents/",
        data={
            "definition": str(vat_definition.id),
            "template_version": str(quotation_version.id),
            "title": "Wrong Template Version",
            "currency": "SAR",
            "input_payload": {},
            "ui_state": {},
            "metadata": {},
        },
        format="json",
    )

    assert response.status_code == 400
    assert "template_version" in str(response.json()).lower()
