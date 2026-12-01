from unittest.mock import patch

from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.utils import timezone
import pytest

from apps.documents.models import DocumentOutputPreference, LetterheadProfile
from apps.documents.output_integrity import audit_document_output_integrity
from apps.documents.output_preferences import freeze_document_output, resolve_document_output


@pytest.mark.django_db
@pytest.mark.parametrize("legacy", [False, True])
def test_blank_paper_survives_save_issue_and_regeneration_without_a_profile(
    business, user, vat_definition, document_factory, legacy,
):
    document = document_factory(
        business=business, created_by=user, definition=vat_definition,
        ui_state={"layout": "letterhead", "letterhead_selection": "blank"} if legacy else {},
    )
    if not legacy:
        preference = DocumentOutputPreference(document=document, paper_layout="letterhead", letterhead_selection="blank")
        preference.full_clean()
        preference.save()

    with patch("apps.documents.output_preferences._resolve_default_profile", side_effect=AssertionError("Blank paper must never use business stationery")):
        draft = resolve_document_output(document)
        assert draft.first_margins_mm.top == "45"
        frozen = freeze_document_output(document, actor=user)
        assert frozen.locked_at
        assert frozen.letterhead_selection == "blank"
        assert frozen.letterhead_profile_id is None
        assert frozen.letterhead_version_id is None
        document.refresh_from_db()
        output = resolve_document_output(document)
        assert output.first_margins_mm.top == "45"
        assert output.continuation_margins_mm.top == "20"
        assert freeze_document_output(document, actor=user).locked_at == frozen.locked_at
    assert audit_document_output_integrity(business_id=str(business.id)).critical_count == 0


@pytest.mark.django_db
def test_uploaded_letterhead_still_requires_a_ready_version_to_issue(business, user, vat_definition, document_factory):
    document = document_factory(business=business, created_by=user, definition=vat_definition)
    DocumentOutputPreference.objects.create(document=document, paper_layout="letterhead", letterhead_selection="auto")
    with pytest.raises(ValidationError, match="render-ready"):
        freeze_document_output(document, actor=user)
    with pytest.raises(IntegrityError), transaction.atomic():
        DocumentOutputPreference.objects.filter(document=document).update(locked_at=timezone.now())


@pytest.mark.django_db
def test_blank_paper_cannot_be_stored_as_standard(business, user, vat_definition, document_factory):
    document = document_factory(business=business, created_by=user, definition=vat_definition)
    preference = DocumentOutputPreference(document=document, paper_layout="standard", letterhead_selection="blank")
    with pytest.raises(ValidationError):
        preference.full_clean()
    with pytest.raises(IntegrityError), transaction.atomic():
        preference.save()


@pytest.mark.django_db
def test_blank_paper_cannot_reference_uploaded_stationery(business, user, vat_definition, document_factory):
    document = document_factory(business=business, created_by=user, definition=vat_definition)
    profile = LetterheadProfile.objects.create(business=business, name="Business stationery")
    preference = DocumentOutputPreference(document=document, paper_layout="letterhead", letterhead_selection="blank", letterhead_profile=profile)
    with pytest.raises(ValidationError):
        preference.full_clean()
    with pytest.raises(IntegrityError), transaction.atomic():
        preference.save()
