from __future__ import annotations

import pytest


def _party_payload(party) -> dict:
    return {
        "id": str(party.id),
        "code": party.code,
        "name": party.name,
        "legal_name": party.name,
        "vat_number": party.vat_number or "",
        "email": party.email or "",
        "city": party.city or "",
        "country": party.country or "Saudi Arabia",
    }


def _base_item(*, quotation: bool) -> dict:
    return {
        "sku": "SKU-001",
        "description": "Implementation services",
        "unit": "EA",
        "unit_type": "EA",
        "quantity": 1,
        "unit_price": 100,
        "tax_rate": 15,
        "vat_rate": 15,
        "discount_value": 0,
        "discount_type": "#" if quotation else "amount",
        "line_total": 115,
        "taxable_amount": 100,
        "tax_amount": 15,
        "net_amount": 115,
        "remarks": "",
    }


@pytest.mark.django_db
@pytest.mark.parametrize(
    ("code", "number_key", "date_key", "number", "is_quotation"),
    [
        ("quotation", "quotation_number", "quotation_date", "QUO-100", True),
        ("proforma_invoice", "proforma_number", "proforma_date", "PF-100", False),
    ],
)
def test_sales_document_preview_renders_pdf(
    authed_business_client,
    definition_factory,
    template_factory,
    seller_party,
    buyer_party,
    code,
    number_key,
    date_key,
    number,
    is_quotation,
):
    definition = definition_factory(
        code=code,
        name="Quotation" if is_quotation else "Proforma Invoice",
        capabilities={"allowed_output_formats": ["pdf"]},
    )
    template_factory(definition=definition, name=f"{definition.name} Template")

    payload = {
        "seller_party_id": str(seller_party.id),
        "buyer_party_id": str(buyer_party.id),
        "seller": _party_payload(seller_party),
        "buyer": _party_payload(buyer_party),
        number_key: number,
        date_key: "2026-05-01",
        "document_number": number,
        "issue_date": "2026-05-01",
        "valid_until": "2026-05-31",
        "currency": "SAR",
        "vat_rate": 15,
        "commercial_terms_text": "<p>Payment due before delivery.</p>",
        "intro_note": "<p>Payment due before delivery.</p>" if is_quotation else None,
        "payment_terms": "<p>Payment due before delivery.</p>" if not is_quotation else None,
        "notes": "<p>Payment due before delivery.</p>",
        "bank_details": {"bank_name": "", "account_number": "", "iban": ""},
        "items": [_base_item(quotation=is_quotation)],
        "subtotal": 100,
        "discount_total": 0,
        "vat_amount": 15,
        "tax_total": 15,
        "grand_total": 115,
        "total": 115,
    }

    create_response = authed_business_client.post(
        "/api/v1/documents/",
        data={
            "definition": str(definition.id),
            "title": number,
            "document_number": number,
            "issue_date": "2026-05-01",
            "due_date": "2026-05-31",
            "currency": "SAR",
            "seller_party": str(seller_party.id),
            "buyer_party": str(buyer_party.id),
            "input_payload": payload,
            "ui_state": {},
            "metadata": {},
        },
        format="json",
    )

    assert create_response.status_code == 201, create_response.content

    document_id = create_response.json()["data"]["id"]
    preview_response = authed_business_client.get(
        f"/api/v1/documents/{document_id}/preview/?format=pdf"
    )

    assert preview_response.status_code == 200, preview_response.content
    assert preview_response["Content-Type"].startswith("text/html")
    assert b"data:application/pdf;base64," in preview_response.content

    signed_preview_url = create_response.json()["data"]["view_pdf_url"]
    signed_response = authed_business_client.get(signed_preview_url)

    assert signed_response.status_code == 200, signed_response.content
    assert signed_response["Content-Type"].startswith("text/html")


@pytest.mark.django_db
def test_sales_document_preview_returns_json_validation_error_for_bad_payload(
    authed_business_client,
    definition_factory,
    template_factory,
    seller_party,
    buyer_party,
):
    definition = definition_factory(
        code="proforma_invoice",
        name="Proforma Invoice",
        capabilities={"allowed_output_formats": ["pdf"]},
    )
    template_factory(definition=definition, name="Proforma Invoice Template")

    payload = {
        "seller_party_id": str(seller_party.id),
        "buyer_party_id": str(buyer_party.id),
        "seller": _party_payload(seller_party),
        "buyer": _party_payload(buyer_party),
        "proforma_number": "PF-BAD",
        "proforma_date": "2026-05-01",
        "document_number": "PF-BAD",
        "issue_date": "2026-05-01",
        "currency": "SAR",
        "items": [
            {
                "description": "Implementation services",
                "quantity": "",
                "unit_price": 100,
            }
        ],
    }

    create_response = authed_business_client.post(
        "/api/v1/documents/",
        data={
            "definition": str(definition.id),
            "title": "PF-BAD",
            "document_number": "PF-BAD",
            "issue_date": "2026-05-01",
            "currency": "SAR",
            "seller_party": str(seller_party.id),
            "buyer_party": str(buyer_party.id),
            "input_payload": payload,
            "ui_state": {},
            "metadata": {},
        },
        format="json",
    )

    assert create_response.status_code == 201, create_response.content

    document_id = create_response.json()["data"]["id"]
    preview_response = authed_business_client.get(
        f"/api/v1/documents/{document_id}/preview/?format=pdf"
    )

    assert preview_response.status_code == 400
    assert preview_response["Content-Type"] == "application/json"
    assert "payload" in preview_response.json()
