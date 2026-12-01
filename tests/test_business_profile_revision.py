from __future__ import annotations

import pytest


@pytest.mark.django_db
def test_business_profile_revision_increments_for_profile_relevant_model_edits(business):
    assert business.profile_revision == 1

    business.legal_name = "Updated Legal Name"
    business.save(update_fields={"legal_name", "updated_at"})
    business.refresh_from_db()

    assert business.profile_revision == 2


@pytest.mark.django_db
def test_business_lifecycle_status_does_not_bump_profile_revision(business):
    revision = business.profile_revision

    business.is_active = False
    business.save(update_fields={"is_active", "updated_at"})
    business.refresh_from_db()

    assert business.profile_revision == revision


@pytest.mark.django_db
def test_business_metadata_edit_invalidates_stale_profile_revision(business):
    revision = business.profile_revision
    business.metadata = {**business.metadata, "country": "United Arab Emirates"}
    business.save(update_fields={"metadata", "updated_at"})
    business.refresh_from_db()

    assert business.profile_revision == revision + 1
