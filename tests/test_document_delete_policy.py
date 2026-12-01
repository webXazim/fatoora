from __future__ import annotations

from decimal import Decimal

import pytest

from apps.documents.enums import DocumentStatus
from apps.documents.models import Document


@pytest.mark.django_db
def test_delete_draft_document_succeeds(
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
        status=DocumentStatus.DRAFT,
        document_number="INV-DRAFT-DELETE-001",
        total_amount=Decimal("115.00"),
    )

    response = authed_business_client.delete(
        f"/api/v1/documents/{document.id}/",
    )

    assert response.status_code == 204
    assert Document.objects.filter(pk=document.pk).exists() is False


@pytest.mark.django_db
def test_delete_issued_phase1_document_succeeds(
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
        status=DocumentStatus.ISSUED,
        is_locked=True,
        document_number="INV-ISSUED-DELETE-001",
        total_amount=Decimal("115.00"),
    )

    response = authed_business_client.delete(
        f"/api/v1/documents/{document.id}/",
    )

    assert response.status_code == 204
    assert Document.objects.filter(pk=document.pk).exists() is False


@pytest.mark.django_db
def test_delete_issued_phase2_document_is_blocked(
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
        status=DocumentStatus.ISSUED,
        is_locked=True,
        document_number="INV-PHASE2-DELETE-001",
        total_amount=Decimal("115.00"),
        metadata={"workspace_area": "phase2", "phase2_isolated": True},
    )

    response = authed_business_client.delete(
        f"/api/v1/documents/{document.id}/",
    )

    assert response.status_code == 400
    assert Document.objects.filter(pk=document.pk).exists() is True

    body = str(response.json()).lower()
    assert "locked" in body or "cannot be deleted" in body or "cannot be modified" in body


@pytest.mark.django_db
def test_delete_document_outside_selected_business_returns_404(
    authed_business_client,
    second_business_same_owner,
    user,
    vat_definition,
    document_factory,
):
    foreign_document = document_factory(
        business=second_business_same_owner,
        created_by=user,
        definition=vat_definition,
        status=DocumentStatus.DRAFT,
        document_number="INV-OTHER-BUSINESS-001",
        total_amount=Decimal("115.00"),
        metadata={"workspace_area": "phase2", "phase2_isolated": True},
    )

    response = authed_business_client.delete(
        f"/api/v1/documents/{foreign_document.id}/",
    )

    assert response.status_code == 404
    assert Document.objects.filter(pk=foreign_document.pk).exists() is True
