from __future__ import annotations

from decimal import Decimal

import pytest

from apps.api.v1 import views as api_views
from apps.documents.enums import DocumentStatus
from apps.documents.models import DocumentMoneyEntry
from apps.zatca.enums import ZatcaComplianceStatus
from apps.zatca.models import ZatcaDocumentRecord


@pytest.mark.django_db
def test_document_create_syncs_phase1_record_non_blocking_when_invalid(
    authed_business_client,
    business,
    vat_definition,
):
    response = authed_business_client.post(
        "/api/v1/documents/",
        data={
            "definition": str(vat_definition.id),
            "title": "VAT Draft",
            "document_number": "GEN-VAT-1",
            "currency": "SAR",
            "input_payload": {
                "document_number": "GEN-VAT-1",
                "issue_date": "2026-03-31",
                "items": [
                    {
                        "description": "Draft line",
                        "quantity": "1",
                        "unit_price": "100.00",
                        "net_amount": "100.00",
                        "tax_amount": "15.00",
                        "gross_amount": "115.00",
                    }
                ],
            },
            "ui_state": {},
            "metadata": {},
        },
        format="json",
    )

    assert response.status_code == 201
    payload = response.json()["data"]
    record = ZatcaDocumentRecord.objects.get(document_id=payload["id"])

    assert record.business_id == business.id
    assert record.compliance_status == ZatcaComplianceStatus.PHASE1_INVALID
    assert record.phase1_synced_at is not None


@pytest.mark.django_db
def test_phase1_record_ignores_phase2_lane_without_phase2_workspace(
    authed_business_client,
    business,
    vat_definition,
):
    response = authed_business_client.post(
        "/api/v1/documents/",
        data={
            "definition": str(vat_definition.id),
            "title": "VAT Phase 1 Draft",
            "document_number": "GEN-VAT-2",
            "currency": "SAR",
            "input_payload": {
                "document_number": "GEN-VAT-2",
                "phase2_lane": "b2b",
                "issue_date": "2026-03-31",
                "items": [
                    {
                        "description": "Draft line",
                        "quantity": "1",
                        "unit_price": "100.00",
                        "net_amount": "100.00",
                        "tax_amount": "15.00",
                        "gross_amount": "115.00",
                    }
                ],
            },
            "ui_state": {},
            "metadata": {"workspace_area": "phase1"},
        },
        format="json",
    )

    assert response.status_code == 201
    document_payload = response.json()["data"]
    record = ZatcaDocumentRecord.objects.get(document_id=document_payload["id"])

    assert document_payload["metadata"].get("workspace_area") is None
    assert record.business_id == business.id


@pytest.mark.django_db
def test_phase1_tax_documents_allow_duplicate_document_numbers(
    authed_business_client,
    vat_definition,
):
    payload = {
        "definition": str(vat_definition.id),
        "title": "VAT Phase 1 Draft",
        "document_number": "DUP-PHASE1-1",
        "currency": "SAR",
        "input_payload": {
            "document_number": "DUP-PHASE1-1",
            "invoice_number": "DUP-PHASE1-1",
            "issue_date": "2026-03-31",
            "items": [{"description": "Phase 1 line"}],
        },
        "metadata": {},
    }

    first_response = authed_business_client.post("/api/v1/documents/", data=payload, format="json")
    second_response = authed_business_client.post("/api/v1/documents/", data=payload, format="json")

    assert first_response.status_code == 201
    assert second_response.status_code == 201


@pytest.mark.django_db
def test_phase2_tax_documents_keep_unique_document_number_guard(
    authed_business_client,
    vat_definition,
):
    payload = {
        "definition": str(vat_definition.id),
        "title": "VAT Phase 2 Draft",
        "document_number": "DUP-PHASE2-1",
        "currency": "SAR",
        "input_payload": {
            "document_number": "DUP-PHASE2-1",
            "invoice_number": "DUP-PHASE2-1",
            "issue_date": "2026-03-31",
            "items": [{"description": "Phase 2 line"}],
        },
        "metadata": {"workspace_area": "phase2", "phase2_isolated": True},
        "workspace_area": "phase2",
        "phase2_lane": "b2b",
        "invoice_profile": "standard",
    }

    first_response = authed_business_client.post("/api/v1/documents/", data=payload, format="json")
    second_response = authed_business_client.post("/api/v1/documents/", data=payload, format="json")

    assert first_response.status_code == 201
    assert second_response.status_code == 400
    assert "document_number" in second_response.json()


@pytest.mark.django_db
def test_phase1_issue_endpoint_generates_without_issue_lock_or_accounting(
    monkeypatch,
    authed_business_client,
    business,
    user,
    vat_definition,
    document_factory,
):
    captured_generation_kwargs = {}

    def fake_run_document_generation(**kwargs):
        captured_generation_kwargs.update(kwargs)
        document = kwargs["existing_document"]
        document.generated_file_name = "INV-PHASE1-GENERATE.pdf"
        document.generated_file_mime_type = "application/pdf"
        document.generated_file_kind = "pdf"
        document.generated_file_size_bytes = 123
        document.generated_file_checksum = "checksum-phase1"
        document.link_expires_in_seconds = 300
        document.requested_format = "pdf"
        document.download_pdf_url = "https://example.com/download"
        document.authenticated_download_pdf_url = "https://example.com/auth-download"
        document.view_pdf_url = "https://example.com/view"
        document.authenticated_view_pdf_url = "https://example.com/auth-view"
        return document

    monkeypatch.setattr(api_views, "run_document_generation", fake_run_document_generation)

    document = document_factory(
        business=business,
        created_by=user,
        definition=vat_definition,
        document_number="INV-PHASE1-GENERATE",
        total_amount=Decimal("115.00"),
        status=DocumentStatus.DRAFT,
        is_locked=False,
        input_payload={
            "document_number": "INV-PHASE1-GENERATE",
            "issue_date": "2026-03-31",
            "items": [{"description": "Phase 1 line"}],
        },
        metadata={},
    )

    response = authed_business_client.post(
        f"/api/v1/documents/{document.id}/issue/",
        data={"requested_format": "pdf"},
        format="json",
    )

    assert response.status_code == 200
    assert response.json()["message"] == "Document generated successfully"
    assert captured_generation_kwargs["side_effects"] is False
    assert captured_generation_kwargs["update_status"] is False
    assert captured_generation_kwargs["sync_money_flow"] is False
    assert captured_generation_kwargs["sync_relations"] is False

    document.refresh_from_db()
    assert document.status == DocumentStatus.DRAFT
    assert document.is_locked is False
    assert document.issued_at is None
    assert DocumentMoneyEntry.objects.count() == 0


@pytest.mark.django_db
def test_document_update_resyncs_existing_phase1_record(
    authed_business_client,
    business,
    user,
    vat_definition,
    document_factory,
    seller_party,
    buyer_party,
):
    seller_party.vat_number = "300123456789003"
    seller_party.save(update_fields=["vat_number", "updated_at"])
    buyer_party.vat_number = "300987654321003"
    buyer_party.save(update_fields=["vat_number", "updated_at"])

    document = document_factory(
        business=business,
        created_by=user,
        definition=vat_definition,
        seller_party=seller_party,
        buyer_party=buyer_party,
        document_number="INV-2026-1001",
        total_amount=Decimal("115.00"),
        input_payload={},
        normalized_payload={},
    )
    document.issue_date = document.created_at.date()
    document.subtotal_amount = Decimal("100.00")
    document.discount_amount = Decimal("0.00")
    document.tax_amount = Decimal("15.00")
    document.total_amount = Decimal("115.00")
    document.outstanding_amount = Decimal("115.00")
    document.input_payload = {
        "issue_date": str(document.issue_date),
        "items": [
            {
                "description": "Valid line",
                "quantity": "1",
                "unit_price": "100.00",
                "net_amount": "100.00",
                "tax_amount": "15.00",
                "gross_amount": "115.00",
            }
        ],
    }
    document.normalized_payload = dict(document.input_payload)
    document.save(
        update_fields=[
            "issue_date",
            "subtotal_amount",
            "discount_amount",
            "tax_amount",
            "total_amount",
            "outstanding_amount",
            "input_payload",
            "normalized_payload",
            "updated_at",
        ]
    )

    response = authed_business_client.patch(
        f"/api/v1/documents/{document.id}/",
        data={"title": "Retitled VAT Draft"},
        format="json",
    )

    assert response.status_code == 200
    record = ZatcaDocumentRecord.objects.get(document=document)
    assert record.compliance_status == ZatcaComplianceStatus.PHASE1_READY
    assert record.validation_errors == {}


@pytest.mark.django_db
def test_phase1_issue_endpoint_stays_generate_only_for_invalid_vat_invoice(
    settings,
    authed_business_client,
    business,
    user,
    vat_definition,
    document_factory,
    seller_party,
    buyer_party,
):
    settings.ZATCA_PHASE1_ENFORCE_ON_GENERATE = True

    document = document_factory(
        business=business,
        created_by=user,
        definition=vat_definition,
        seller_party=seller_party,
        buyer_party=buyer_party,
        document_number="INV-2026-2001",
        total_amount=Decimal("115.00"),
        input_payload={
            "invoice_number": "INV-2026-2001",
            "invoice_date": "2026-03-31",
            "seller": {
                "name": "Seller LLC",
                "vat_number": "",
            },
            "buyer": {
                "name": "Buyer LLC",
                "vat_number": "",
            },
            "items": [
                {
                    "description": "Phase 1 line",
                    "quantity": "1",
                    "unit_price": "100.00",
                    "line_total": "100.00",
                    "vat_rate": "15",
                }
            ],
            "currency": "SAR",
        },
        normalized_payload={},
    )

    response = authed_business_client.post(
        f"/api/v1/documents/{document.id}/issue/",
        data={"requested_format": "pdf"},
        format="json",
    )

    assert response.status_code == 200
    assert response.json()["message"] == "Document generated successfully"
    document.refresh_from_db()
    assert document.status == DocumentStatus.DRAFT
    assert document.is_locked is False
    assert document.issued_at is None
    assert DocumentMoneyEntry.objects.count() == 0
