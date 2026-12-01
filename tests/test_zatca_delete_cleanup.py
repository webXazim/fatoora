from __future__ import annotations

from decimal import Decimal

import pytest

from apps.documents.enums import DocumentStatus
from apps.zatca.enums import (
    ZatcaComplianceStatus,
    ZatcaInvoiceKind,
    ZatcaInvoiceProfile,
    ZatcaSubmissionAction,
    ZatcaSubmissionStatus,
)
from apps.zatca.models import (
    ZatcaDocumentRecord,
    ZatcaIntegrationProfile,
    ZatcaSubmissionAttempt,
)


@pytest.mark.django_db
def test_deleting_draft_vat_document_cascades_to_zatca_record(
    authed_business_client,
    business,
    user,
    vat_definition,
    document_factory,
    seller_party,
    buyer_party,
):
    document = document_factory(
        business=business,
        created_by=user,
        definition=vat_definition,
        seller_party=seller_party,
        buyer_party=buyer_party,
        status=DocumentStatus.DRAFT,
        document_number="INV-ZATCA-DRAFT-001",
        total_amount=Decimal("115.00"),
        input_payload={"issue_date": "2026-03-31"},
        normalized_payload={"issue_date": "2026-03-31"},
    )

    record = ZatcaDocumentRecord.objects.create(
        business=business,
        document=document,
        invoice_kind=ZatcaInvoiceKind.INVOICE,
        invoice_profile=ZatcaInvoiceProfile.STANDARD,
        compliance_status=ZatcaComplianceStatus.PHASE1_READY,
        canonical_payload={"invoice_number": document.document_number},
        validation_errors={},
    )

    response = authed_business_client.delete(
        f"/api/v1/documents/{document.id}/",
    )

    assert response.status_code == 204
    assert ZatcaDocumentRecord.objects.filter(pk=record.pk).exists() is False


@pytest.mark.django_db
def test_deleting_zatca_record_cascades_to_submission_attempts(
    business,
    user,
    vat_definition,
    document_factory,
    seller_party,
    buyer_party,
):
    document = document_factory(
        business=business,
        created_by=user,
        definition=vat_definition,
        seller_party=seller_party,
        buyer_party=buyer_party,
        status=DocumentStatus.DRAFT,
        document_number="INV-ZATCA-RECORD-001",
        total_amount=Decimal("115.00"),
    )

    record = ZatcaDocumentRecord.objects.create(
        business=business,
        document=document,
        invoice_kind=ZatcaInvoiceKind.INVOICE,
        invoice_profile=ZatcaInvoiceProfile.STANDARD,
        compliance_status=ZatcaComplianceStatus.DRAFT,
        canonical_payload={"invoice_number": document.document_number},
        validation_errors={},
    )

    attempt = ZatcaSubmissionAttempt.objects.create(
        business=business,
        record=record,
        action=ZatcaSubmissionAction.REPORTING,
        status=ZatcaSubmissionStatus.PENDING,
        request_payload={"invoice_number": document.document_number},
        response_payload={},
        created_by=user,
        metadata={},
    )

    record.delete()

    assert ZatcaDocumentRecord.objects.filter(pk=record.pk).exists() is False
    assert ZatcaSubmissionAttempt.objects.filter(
        pk=attempt.pk).exists() is False


@pytest.mark.django_db
def test_deleting_document_does_not_delete_integration_profile(
    authed_business_client,
    business,
    user,
    vat_definition,
    document_factory,
    seller_party,
    buyer_party,
):
    profile = ZatcaIntegrationProfile.objects.create(
        business=business,
        solution_name="Primary Sandbox Profile",
        metadata={},
    )

    document = document_factory(
        business=business,
        created_by=user,
        definition=vat_definition,
        seller_party=seller_party,
        buyer_party=buyer_party,
        status=DocumentStatus.DRAFT,
        document_number="INV-ZATCA-PROFILE-001",
        total_amount=Decimal("115.00"),
    )

    ZatcaDocumentRecord.objects.create(
        business=business,
        document=document,
        invoice_kind=ZatcaInvoiceKind.INVOICE,
        invoice_profile=ZatcaInvoiceProfile.STANDARD,
        compliance_status=ZatcaComplianceStatus.DRAFT,
        canonical_payload={"invoice_number": document.document_number},
        validation_errors={},
    )

    response = authed_business_client.delete(
        f"/api/v1/documents/{document.id}/",
    )

    assert response.status_code == 204
    assert ZatcaIntegrationProfile.objects.filter(
        pk=profile.pk).exists() is True
