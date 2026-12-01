import pytest
from django.urls import Resolver404, resolve

from apps.billing.customer_changes import plans_products_snapshot
from apps.documents.models import DocumentDefinition


@pytest.mark.parametrize(
    "path",
    [
        "/api/v1/accounting/setup/",
        "/api/v1/inventory/items/",
        "/api/v1/business-admin/payroll-configuration/",
    ],
)
def test_retired_control_endpoints_are_unrouted(path):
    with pytest.raises(Resolver404):
        resolve(path)


@pytest.mark.django_db
def test_fatoora_catalog_contains_only_invoicing_products(user):
    assert {item["code"] for item in plans_products_snapshot(user=user)["products"]} == {"documents", "zatca"}


@pytest.mark.django_db
def test_fatoora_document_catalog_contains_only_tax_documents():
    enabled = DocumentDefinition.objects.filter(is_enabled=True).values_list("code", flat=True)
    assert set(enabled) == {"vat_invoice", "credit_note", "debit_note"}
