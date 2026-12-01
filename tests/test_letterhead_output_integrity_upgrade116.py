from __future__ import annotations

from django.core.files.uploadedfile import SimpleUploadedFile
from django.utils import timezone
import pytest

from apps.documents.enums import DocumentStatus, OutputFormat
from apps.documents.models import DocumentArtifact, DocumentOutputPreference
from apps.documents.output_integrity import audit_document_output_integrity


@pytest.mark.django_db
def test_issued_standard_document_has_clean_frozen_output(
    business,
    user,
    vat_definition,
    document_factory,
):
    document = document_factory(
        business=business,
        created_by=user,
        definition=vat_definition,
        document_number="INV-U116-1",
        status=DocumentStatus.ISSUED,
        is_locked=True,
    )
    DocumentOutputPreference.objects.create(
        document=document,
        paper_layout="standard",
        letterhead_selection="auto",
        verification_footer="full",
        paper_size="a4",
        orientation="portrait",
        locked_at=timezone.now(),
        created_by=user,
        updated_by=user,
        metadata={"output_freeze_authority": "upgrade114", "frozen_for_issue": True},
    )

    report = audit_document_output_integrity(business_id=str(business.id))

    assert report.critical_count == 0
    assert not [issue for issue in report.issues if issue.object_id == str(document.id)]


@pytest.mark.django_db
def test_legacy_ambiguous_letterhead_freeze_is_warning_not_release_blocker(
    business,
    user,
    vat_definition,
    document_factory,
):
    document = document_factory(
        business=business,
        created_by=user,
        definition=vat_definition,
        document_number="INV-U116-2",
        status=DocumentStatus.ISSUED,
        is_locked=True,
    )
    DocumentOutputPreference.objects.create(
        document=document,
        paper_layout="letterhead",
        letterhead_selection="auto",
        verification_footer="full",
        paper_size="a4",
        orientation="portrait",
        locked_at=None,
        created_by=user,
        updated_by=user,
        metadata={"output_freeze_backfill_required": True},
    )

    report = audit_document_output_integrity(business_id=str(business.id))
    matching = [issue for issue in report.issues if issue.object_id == str(document.id)]

    assert report.critical_count == 0
    assert any(issue.code == "legacy_output_freeze_requires_review" and issue.severity == "warning" for issue in matching)


@pytest.mark.django_db
def test_current_stale_pdf_is_reported_as_critical(
    business,
    user,
    vat_definition,
    document_factory,
):
    document = document_factory(
        business=business,
        created_by=user,
        definition=vat_definition,
        document_number="INV-U116-3",
    )
    artifact = DocumentArtifact.objects.create(
        document=document,
        kind=OutputFormat.PDF,
        file=SimpleUploadedFile("invoice.pdf", b"%PDF-1.4\n%u116\n", content_type="application/pdf"),
        version=1,
        checksum="test",
        mime_type="application/pdf",
        size_bytes=20,
        created_by=user,
        metadata={"recipient_attachment_state_stale": True},
    )
    document.current_artifact = artifact
    document.save(update_fields=["current_artifact", "updated_at"])

    report = audit_document_output_integrity(business_id=str(business.id))

    assert any(
        issue.code == "current_pdf_artifact_marked_stale"
        and issue.object_id == str(artifact.id)
        and issue.severity == "critical"
        for issue in report.issues
    )


@pytest.mark.django_db
def test_historical_artifact_requires_frozen_output_snapshot(
    business,
    user,
    vat_definition,
    document_factory,
):
    document = document_factory(
        business=business,
        created_by=user,
        definition=vat_definition,
        document_number="INV-U116-4",
    )
    artifact = DocumentArtifact.objects.create(
        document=document,
        kind=OutputFormat.PDF,
        file=SimpleUploadedFile("invoice-history.pdf", b"%PDF-1.4\n%history\n", content_type="application/pdf"),
        version=1,
        checksum="test",
        mime_type="application/pdf",
        size_bytes=24,
        created_by=user,
        metadata={"historical_artifact": True, "output_snapshot": {}},
    )
    document.current_artifact = artifact
    document.save(update_fields=["current_artifact", "updated_at"])

    report = audit_document_output_integrity(business_id=str(business.id))

    assert any(
        issue.code == "historical_artifact_missing_output_snapshot"
        and issue.object_id == str(artifact.id)
        for issue in report.issues
    )
