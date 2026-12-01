from __future__ import annotations

from decimal import Decimal

import pytest

from apps.documents.enums import DocumentStatus, MoneyEntryType
from apps.documents.models import DocumentMoneyEntry


@pytest.mark.django_db
def test_finance_summary_creates_missing_money_entry_for_issued_invoice(
    authed_business_client,
    business,
    user,
    vat_definition,
    document_factory,
):
    invoice = document_factory(
        business=business,
        created_by=user,
        definition=vat_definition,
        document_number="INV-FIN-001",
        total_amount=Decimal("125.00"),
        status=DocumentStatus.ISSUED,
        metadata={"workspace_area": "phase2", "phase2_isolated": True},
    )

    assert DocumentMoneyEntry.objects.count() == 0

    response = authed_business_client.get("/api/v1/finance/summary/?workspace=phase2")

    assert response.status_code == 200
    assert DocumentMoneyEntry.objects.filter(
        business=business,
        document=invoice,
        entry_type=MoneyEntryType.RECEIVABLE_CREATED,
        amount=Decimal("125.00"),
    ).exists()
    assert Decimal(response.json()["receivables_created"]) == Decimal("125.00")


@pytest.mark.django_db
def test_finance_summary_repairs_legacy_unscoped_issued_invoice(
    authed_business_client,
    business,
    user,
    vat_definition,
    document_factory,
):
    invoice = document_factory(
        business=None,
        created_by=user,
        definition=vat_definition,
        document_number="INV-LEGACY-001",
        total_amount=Decimal("200.00"),
        status=DocumentStatus.ISSUED,
        normalized_payload={"business_id": str(business.id)},
        metadata={"workspace_area": "phase2", "phase2_isolated": True},
    )

    response = authed_business_client.get("/api/v1/finance/summary/?workspace=phase2")

    invoice.refresh_from_db()

    assert response.status_code == 200
    assert invoice.business_id == business.id
    assert DocumentMoneyEntry.objects.filter(
        business=business,
        document=invoice,
        entry_type=MoneyEntryType.RECEIVABLE_CREATED,
        amount=Decimal("200.00"),
    ).exists()
