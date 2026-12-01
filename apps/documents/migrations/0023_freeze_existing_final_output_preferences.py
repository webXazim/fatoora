from django.db import migrations
from django.utils import timezone

LOCKED_STATUSES = {
    "issued", "sent", "accepted", "partially_fulfilled", "fulfilled",
    "partially_paid", "paid", "applied", "cancelled", "void", "expired", "archived",
}


def _ui_value(document, key, allowed, default):
    state = document.ui_state if isinstance(document.ui_state, dict) else {}
    value = str(state.get(key, "")).strip().lower()
    return value if value in allowed else default


def freeze_existing_final_outputs(apps, schema_editor):
    Document = apps.get_model("documents", "Document")
    Preference = apps.get_model("documents", "DocumentOutputPreference")
    Default = apps.get_model("documents", "LetterheadDefault")
    now = timezone.now()

    documents = Document.objects.filter(status__in=LOCKED_STATUSES).iterator(chunk_size=500)
    for document in documents:
        preference = Preference.objects.filter(document_id=document.id).first()
        if preference and preference.locked_at:
            continue

        if preference is None:
            layout = _ui_value(document, "layout", {"standard", "letterhead"}, "standard")
            footer = _ui_value(document, "footer", {"full", "minimal"}, "full")
            preference = Preference(
                document_id=document.id,
                paper_layout=layout,
                letterhead_selection="auto",
                verification_footer=footer,
                paper_size="a4",
                orientation="portrait",
                metadata={"upgrade114_backfill": True, "legacy_output_source": True},
            )

        metadata = dict(preference.metadata or {})
        metadata["upgrade114_backfill"] = True

        if preference.paper_layout == "letterhead":
            profile = None
            version = None
            if preference.letterhead_version_id:
                version = apps.get_model("documents", "LetterheadVersion").objects.filter(
                    id=preference.letterhead_version_id,
                    status="ready",
                ).first()
                if version:
                    profile = apps.get_model("documents", "LetterheadProfile").objects.filter(id=version.profile_id).first()
            elif preference.letterhead_profile_id:
                profile = apps.get_model("documents", "LetterheadProfile").objects.filter(
                    id=preference.letterhead_profile_id,
                    business_id=document.business_id,
                ).first()
                if profile and profile.current_version_id:
                    version = apps.get_model("documents", "LetterheadVersion").objects.filter(
                        id=profile.current_version_id,
                        status="ready",
                    ).first()
            elif document.business_id:
                defaults = Default.objects.filter(business_id=document.business_id)
                default = None
                if document.definition_id:
                    default = defaults.filter(definition_id=document.definition_id).first()
                default = default or defaults.filter(definition_id__isnull=True).first()
                if default:
                    profile = apps.get_model("documents", "LetterheadProfile").objects.filter(
                        id=default.profile_id,
                        business_id=document.business_id,
                    ).first()
                    if profile and profile.current_version_id:
                        version = apps.get_model("documents", "LetterheadVersion").objects.filter(
                            id=profile.current_version_id,
                            status="ready",
                        ).first()

            if not profile or not version:
                metadata["output_freeze_backfill_required"] = True
                preference.metadata = metadata
                preference.save()
                continue

            preference.letterhead_profile_id = profile.id
            preference.letterhead_version_id = version.id
            preference.paper_size = version.paper_size
            preference.orientation = version.orientation
            metadata["frozen_letterhead_profile_id"] = str(profile.id)
            metadata["frozen_letterhead_version_id"] = str(version.id)

        metadata["output_freeze_authority"] = "upgrade114-backfill"
        metadata["frozen_for_issue"] = True
        preference.metadata = metadata
        preference.locked_at = now
        preference.save()


def unfreeze_upgrade114_backfill(apps, schema_editor):
    Preference = apps.get_model("documents", "DocumentOutputPreference")
    for preference in Preference.objects.exclude(locked_at__isnull=True).iterator(chunk_size=500):
        metadata = dict(preference.metadata or {})
        if not metadata.get("upgrade114_backfill"):
            continue
        preference.locked_at = None
        for key in (
            "upgrade114_backfill",
            "output_freeze_authority",
            "frozen_for_issue",
            "frozen_letterhead_profile_id",
            "frozen_letterhead_version_id",
            "output_freeze_backfill_required",
        ):
            metadata.pop(key, None)
        preference.metadata = metadata
        preference.save(update_fields=["locked_at", "metadata", "updated_at"])


class Migration(migrations.Migration):
    dependencies = [("documents", "0022_letterhead_output_foundation")]
    operations = [migrations.RunPython(freeze_existing_final_outputs, unfreeze_upgrade114_backfill)]
