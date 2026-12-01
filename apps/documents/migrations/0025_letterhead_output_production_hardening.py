from django.db import migrations, models
from django.db.models import F, Q


def repair_preconstraint_states(apps, schema_editor):
    """Repair only states that have a deterministic, fail-closed interpretation.

    Upgrade 116 deliberately does not guess a business default or historical
    letterhead for ambiguous issued documents. Unexpected locked letterhead
    rows without an exact version are unlocked and marked for operator review.
    """

    Profile = apps.get_model("documents", "LetterheadProfile")
    Version = apps.get_model("documents", "LetterheadVersion")
    Preference = apps.get_model("documents", "DocumentOutputPreference")
    Attachment = apps.get_model("documents", "DocumentAttachment")

    Profile.objects.filter(archived_at__isnull=False, is_active=True).update(is_active=False)

    Attachment.objects.filter(
        recipient_download_enabled=True,
        is_public_verification_visible=False,
    ).update(recipient_download_enabled=False)

    for version in Version.objects.all().iterator(chunk_size=500):
        changed = []
        if int(version.version or 0) < 1:
            highest = (
                Version.objects.filter(profile_id=version.profile_id)
                .exclude(id=version.id)
                .order_by("-version")
                .values_list("version", flat=True)
                .first()
                or 0
            )
            version.version = max(int(highest), 0) + 1
            changed.append("version")
        if int(version.page_count or 0) < 1:
            version.page_count = 1
            changed.append("page_count")
        page_count = max(int(version.page_count or 1), 1)
        first = int(version.first_page_index or 1)
        clamped_first = min(max(first, 1), page_count)
        if clamped_first != first:
            version.first_page_index = clamped_first
            changed.append("first_page_index")

        if version.page_mode == "single":
            if version.continuation_page_index is not None:
                version.continuation_page_index = None
                changed.append("continuation_page_index")
        elif version.page_mode == "first_continuation":
            if page_count < 2:
                version.page_count = 2
                page_count = 2
                changed.append("page_count")
            continuation = int(version.continuation_page_index or 2)
            clamped_continuation = min(max(continuation, 1), page_count)
            if version.continuation_page_index != clamped_continuation:
                version.continuation_page_index = clamped_continuation
                changed.append("continuation_page_index")
        else:
            # Legacy/unknown values are safest as a one-page stationery asset.
            version.page_mode = "single"
            version.continuation_page_index = None
            changed.extend(["page_mode", "continuation_page_index"])

        if changed:
            version.save(update_fields=sorted(set(changed + ["updated_at"])))

    for preference in Preference.objects.select_related("letterhead_version").all().iterator(chunk_size=500):
        changed = []
        metadata = dict(preference.metadata or {})

        if preference.paper_layout == "standard":
            if preference.letterhead_profile_id is not None:
                preference.letterhead_profile_id = None
                changed.append("letterhead_profile")
            if preference.letterhead_version_id is not None:
                preference.letterhead_version_id = None
                changed.append("letterhead_version")
            if preference.letterhead_selection != "auto":
                preference.letterhead_selection = "auto"
                changed.append("letterhead_selection")
        else:
            version = preference.letterhead_version
            if version is not None and preference.letterhead_profile_id is None:
                preference.letterhead_profile_id = version.profile_id
                changed.append("letterhead_profile")
            if preference.letterhead_selection == "explicit" and preference.letterhead_profile_id is None:
                # No profile can be inferred. Return to automatic resolution rather
                # than inventing a profile. Issuance will still fail closed unless a
                # valid default exists.
                preference.letterhead_selection = "auto"
                changed.append("letterhead_selection")
            if preference.locked_at is not None and preference.letterhead_version_id is None:
                preference.locked_at = None
                metadata["output_freeze_backfill_required"] = True
                metadata["upgrade116_unlocked_invalid_freeze"] = True
                changed.extend(["locked_at", "metadata"])

        if changed:
            preference.metadata = metadata
            preference.save(update_fields=sorted(set(changed + ["updated_at"])))


def reverse_repair(apps, schema_editor):
    # Data repairs are intentionally not reversed. Reintroducing an invalid
    # recipient permission or an invalid output freeze would be unsafe.
    return None


class Migration(migrations.Migration):
    dependencies = [("documents", "0024_attachment_recipient_access")]

    operations = [
        migrations.RunPython(repair_preconstraint_states, reverse_repair),
        migrations.AddConstraint(
            model_name="letterheadprofile",
            constraint=models.CheckConstraint(
                condition=Q(archived_at__isnull=True) | Q(is_active=False),
                name="docs_lh_prof_archive_inactive",
            ),
        ),
        migrations.AddConstraint(
            model_name="letterheadversion",
            constraint=models.CheckConstraint(
                condition=Q(version__gte=1) & Q(page_count__gte=1) & Q(first_page_index__gte=1),
                name="docs_lh_ver_positive_pages",
            ),
        ),
        migrations.AddConstraint(
            model_name="letterheadversion",
            constraint=models.CheckConstraint(
                condition=Q(first_page_index__lte=F("page_count")),
                name="docs_lh_ver_first_page_in_range",
            ),
        ),
        migrations.AddConstraint(
            model_name="letterheadversion",
            constraint=models.CheckConstraint(
                condition=(
                    Q(page_mode="single", continuation_page_index__isnull=True)
                    | (
                        Q(page_mode="first_continuation")
                        & Q(page_count__gte=2)
                        & Q(continuation_page_index__isnull=False)
                        & Q(continuation_page_index__gte=1)
                        & Q(continuation_page_index__lte=F("page_count"))
                    )
                ),
                name="docs_lh_ver_page_mode_valid",
            ),
        ),
        migrations.AddConstraint(
            model_name="documentoutputpreference",
            constraint=models.CheckConstraint(
                condition=(
                    ~Q(paper_layout="standard")
                    | (Q(letterhead_profile__isnull=True) & Q(letterhead_version__isnull=True))
                ),
                name="docs_out_standard_no_letterhead",
            ),
        ),
        migrations.AddConstraint(
            model_name="documentoutputpreference",
            constraint=models.CheckConstraint(
                condition=Q(letterhead_version__isnull=True) | Q(letterhead_profile__isnull=False),
                name="docs_out_version_requires_profile",
            ),
        ),
        migrations.AddConstraint(
            model_name="documentoutputpreference",
            constraint=models.CheckConstraint(
                condition=(
                    ~Q(paper_layout="letterhead", letterhead_selection="explicit")
                    | Q(letterhead_profile__isnull=False)
                ),
                name="docs_out_explicit_requires_profile",
            ),
        ),
        migrations.AddConstraint(
            model_name="documentoutputpreference",
            constraint=models.CheckConstraint(
                condition=(
                    Q(locked_at__isnull=True)
                    | ~Q(paper_layout="letterhead")
                    | Q(letterhead_version__isnull=False)
                ),
                name="docs_out_locked_letterhead_version",
            ),
        ),
        migrations.AddConstraint(
            model_name="documentattachment",
            constraint=models.CheckConstraint(
                condition=Q(recipient_download_enabled=False) | Q(is_public_verification_visible=True),
                name="doc_attach_recipient_requires_public",
            ),
        ),
    ]
