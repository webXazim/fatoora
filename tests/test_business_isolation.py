from __future__ import annotations

import pytest


@pytest.mark.django_db
def test_multiple_owned_businesses_can_remain_active(
    business,
    second_business_same_owner,
):
    business.refresh_from_db()
    second_business_same_owner.refresh_from_db()
    assert business.is_active is True
    assert second_business_same_owner.is_active is True


@pytest.mark.django_db
def test_business_lifecycle_status_does_not_select_or_deactivate_other_workspaces(
    business,
    second_business_same_owner,
):
    second_business_same_owner.is_active = False
    second_business_same_owner.save(update_fields={"is_active", "updated_at"})

    business.refresh_from_db()
    second_business_same_owner.refresh_from_db()
    assert business.is_active is True
    assert second_business_same_owner.is_active is False


@pytest.mark.django_db
def test_general_documents_list_requires_business_header_when_user_has_multiple_businesses(
    authed_client,
    user,
    business,
    second_business_same_owner,
    vat_definition,
    document_factory,
):
    document_factory(
        business=business,
        created_by=user,
        definition=vat_definition,
        document_number="INV-A",
    )
    response = authed_client.get("/api/v1/documents/")

    assert response.status_code == 400
    assert "business" in str(response.json()).lower()


@pytest.mark.django_db
def test_documents_list_is_scoped_to_selected_business(
    authed_business_client,
    user,
    business,
    second_business_same_owner,
    vat_definition,
    document_factory,
):
    own_doc = document_factory(
        business=business,
        created_by=user,
        definition=vat_definition,
        document_number="INV-A",
    )
    document_factory(
        business=second_business_same_owner,
        created_by=user,
        definition=vat_definition,
        document_number="INV-B",
    )

    response = authed_business_client.get("/api/v1/documents/")

    assert response.status_code == 200
    data = response.json()
    ids = {item["id"] for item in data}
    assert str(own_doc.id) in ids
    assert len(ids) == 1


@pytest.mark.django_db
def test_phase2_document_retrieve_is_denied_for_document_outside_selected_business(
    authed_business_client,
    user,
    business,
    second_business_same_owner,
    vat_definition,
    document_factory,
):
    foreign_in_context_doc = document_factory(
        business=second_business_same_owner,
        created_by=user,
        definition=vat_definition,
        document_number="INV-B",
        metadata={"workspace_area": "phase2", "phase2_isolated": True},
    )

    response = authed_business_client.get(
        f"/api/v1/documents/{foreign_in_context_doc.id}/"
    )

    assert response.status_code == 404


@pytest.mark.django_db
def test_parties_list_is_scoped_to_selected_business(
    authed_business_client,
    second_business_same_owner,
    user,
    other_user,
    seller_party,
    party_factory,
):
    second_business_party = party_factory(
        business=second_business_same_owner,
        created_by=user,
        kind=seller_party.kind,
        code="seller-other-biz",
        name="Second Business Seller",
    )
    foreign_owner_party = party_factory(
        business=second_business_same_owner,
        created_by=other_user,
        kind=seller_party.kind,
        code="seller-foreign-owner",
        name="Other Owner Party",
    )

    response = authed_business_client.get("/api/v1/parties/")

    assert response.status_code == 200
    data = response.json()
    ids = {item["id"] for item in data}

    assert str(seller_party.id) in ids
    assert str(second_business_party.id) not in ids
    assert str(foreign_owner_party.id) not in ids


@pytest.mark.django_db
def test_document_create_rejects_party_from_another_business(
    authed_business_client,
    business,
    vat_definition,
    vat_sequence,
    foreign_party,
):
    response = authed_business_client.post(
        "/api/v1/documents/",
        data={
            "definition": str(vat_definition.id),
            "seller_party": str(foreign_party.id),
            "title": "Cross Business Test",
            "currency": "SAR",
            "input_payload": {},
            "ui_state": {},
            "metadata": {},
        },
        format="json",
    )

    assert response.status_code == 400
    payload = response.json()
    assert "seller_party" in str(payload)


@pytest.mark.django_db
def test_general_document_create_accepts_owned_business_parties(
    authed_business_client,
    vat_definition,
    seller_party,
    buyer_party,
):
    response = authed_business_client.post(
        "/api/v1/documents/",
        data={
            "definition": str(vat_definition.id),
            "seller_party": str(seller_party.id),
            "buyer_party": str(buyer_party.id),
            "title": "General VAT Draft",
            "document_number": "GEN-PARTY-1",
            "currency": "SAR",
            "input_payload": {
                "document_number": "GEN-PARTY-1",
                "items": [{"description": "Professional service"}],
            },
            "ui_state": {},
            "metadata": {},
        },
        format="json",
    )

    assert response.status_code == 201
    payload = response.json()["data"]
    assert payload["business"] == str(seller_party.business_id)
    assert payload["seller_party"] == str(seller_party.id)
    assert payload["buyer_party"] == str(buyer_party.id)


@pytest.mark.django_db
def test_documents_list_search_matches_selected_business_parties(
    authed_business_client,
    user,
    business,
    vat_definition,
    buyer_party,
    document_factory,
):
    matching_document = document_factory(
        business=business,
        created_by=user,
        definition=vat_definition,
        buyer_party=buyer_party,
        document_number="INV-PARTY-SEARCH",
        title="Party searchable document",
    )
    document_factory(
        business=business,
        created_by=user,
        definition=vat_definition,
        document_number="INV-OTHER",
        title="Other document",
    )

    response = authed_business_client.get(
        f"/api/v1/documents/?search={buyer_party.name}"
    )

    assert response.status_code == 200
    ids = {item["id"] for item in response.json()}
    assert str(matching_document.id) in ids
    assert len(ids) == 1


@pytest.mark.django_db
def test_document_create_uses_selected_business_not_first_business(
    auth_client_factory,
    user,
    business,
    second_business_same_owner,
    vat_definition,
    sequence_factory,
):
    sequence_factory(
        business=second_business_same_owner,
        definition=vat_definition,
        prefix="INV2",
    )
    selected_business_client = auth_client_factory(
        user=user,
        business=second_business_same_owner,
    )

    response = selected_business_client.post(
        "/api/v1/documents/",
        data={
            "definition": str(vat_definition.id),
            "title": "Selected Business Document",
            "currency": "SAR",
            "input_payload": {},
            "ui_state": {},
            "metadata": {"workspace_area": "phase2"},
            "workspace_area": "phase2",
        },
        format="json",
    )

    assert response.status_code == 201
    payload = response.json()
    assert payload["data"]["business"] == str(second_business_same_owner.id)


@pytest.mark.django_db
def test_parties_update_is_denied_across_business_boundary(
    authed_business_client,
    second_business_same_owner,
    user,
    party_factory,
):
    second_business_party = party_factory(
        business=second_business_same_owner,
        created_by=user,
        kind="buyer",
        code="buyer-other-biz",
        name="Buyer Other Biz",
    )

    response = authed_business_client.patch(
        f"/api/v1/parties/{second_business_party.id}/",
        data={"name": "Updated Name"},
        format="json",
    )

    assert response.status_code == 404
