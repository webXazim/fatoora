from decimal import Decimal
import uuid

import apps.documents.models
import django.core.validators
import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


def backfill_legacy_output_preferences(apps, schema_editor):
    Document = apps.get_model("documents", "Document")
    DocumentOutputPreference = apps.get_model("documents", "DocumentOutputPreference")

    pending = []
    for document in Document.objects.only("id", "ui_state").iterator(chunk_size=1000):
        ui_state = document.ui_state if isinstance(document.ui_state, dict) else {}
        if "layout" not in ui_state and "footer" not in ui_state:
            continue
        layout = "letterhead" if str(ui_state.get("layout", "")).strip().lower() == "letterhead" else "standard"
        footer = "minimal" if str(ui_state.get("footer", "")).strip().lower() == "minimal" else "full"
        pending.append(
            DocumentOutputPreference(
                document_id=document.id,
                paper_layout=layout,
                letterhead_selection="auto",
                verification_footer=footer,
                paper_size="a4",
                orientation="portrait",
                metadata={"migrated_from_ui_state": True},
            )
        )
        if len(pending) >= 1000:
            DocumentOutputPreference.objects.bulk_create(pending, ignore_conflicts=True)
            pending.clear()
    if pending:
        DocumentOutputPreference.objects.bulk_create(pending, ignore_conflicts=True)


def reverse_backfill(apps, schema_editor):
    DocumentOutputPreference = apps.get_model("documents", "DocumentOutputPreference")
    ids = []
    for preference in DocumentOutputPreference.objects.only("id", "metadata").iterator(chunk_size=1000):
        metadata = preference.metadata if isinstance(preference.metadata, dict) else {}
        if metadata.get("migrated_from_ui_state") is True:
            ids.append(preference.id)
        if len(ids) >= 1000:
            DocumentOutputPreference.objects.filter(id__in=ids).delete()
            ids.clear()
    if ids:
        DocumentOutputPreference.objects.filter(id__in=ids).delete()


class Migration(migrations.Migration):
    dependencies = [
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
        ("documents", "0021_businessaccount_profile_revision"),
    ]

    operations = [
        migrations.CreateModel(
            name="LetterheadProfile",
            fields=[
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("name", models.CharField(max_length=255)),
                ("description", models.TextField(blank=True)),
                ("locale", models.CharField(default="any", help_text="Optional language targeting. Use 'any' for a language-neutral profile.", max_length=20)),
                ("is_active", models.BooleanField(db_index=True, default=True)),
                ("archived_at", models.DateTimeField(blank=True, db_index=True, null=True)),
                ("metadata", models.JSONField(blank=True, default=dict)),
                ("business", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="letterhead_profiles", to="documents.businessaccount")),
                ("created_by", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name="created_letterhead_profiles", to=settings.AUTH_USER_MODEL)),
                ("updated_by", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name="updated_letterhead_profiles", to=settings.AUTH_USER_MODEL)),
            ],
            options={
                "ordering": ["name", "-updated_at"],
                "indexes": [
                    models.Index(fields=["business", "is_active"], name="docs_lh_prof_bus_active_idx"),
                    models.Index(fields=["business", "archived_at"], name="docs_lh_prof_bus_arch_idx"),
                    models.Index(fields=["locale"], name="docs_lh_prof_locale_idx"),
                ],
                "constraints": [
                    models.UniqueConstraint(fields=("business", "name"), name="unique_letterhead_profile_name_per_business"),
                ],
            },
        ),
        migrations.CreateModel(
            name="LetterheadVersion",
            fields=[
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("version", models.PositiveIntegerField()),
                ("status", models.CharField(choices=[("draft", "Draft"), ("processing", "Processing"), ("ready", "Ready"), ("failed", "Failed")], db_index=True, default="draft", max_length=24)),
                ("source_file", models.FileField(blank=True, max_length=500, upload_to=apps.documents.models.letterhead_source_upload_path)),
                ("render_file", models.FileField(blank=True, help_text="Normalized render-ready PDF/image asset. The original source remains private.", max_length=500, upload_to=apps.documents.models.letterhead_render_upload_path)),
                ("preview_file", models.FileField(blank=True, max_length=500, upload_to=apps.documents.models.letterhead_preview_upload_path)),
                ("original_filename", models.CharField(blank=True, max_length=255)),
                ("source_mime_type", models.CharField(blank=True, max_length=100)),
                ("source_size_bytes", models.PositiveBigIntegerField(blank=True, null=True)),
                ("checksum", models.CharField(blank=True, max_length=128)),
                ("paper_size", models.CharField(choices=[("a4", "A4"), ("letter", "US Letter"), ("legal", "US Legal")], default="a4", max_length=16)),
                ("orientation", models.CharField(choices=[("portrait", "Portrait"), ("landscape", "Landscape")], default="portrait", max_length=16)),
                ("page_mode", models.CharField(choices=[("single", "Same stationery on every page"), ("first_continuation", "First page and continuation page")], default="single", max_length=32)),
                ("page_count", models.PositiveSmallIntegerField(default=1)),
                ("first_page_index", models.PositiveSmallIntegerField(default=1)),
                ("continuation_page_index", models.PositiveSmallIntegerField(blank=True, null=True)),
                ("first_top_mm", models.DecimalField(decimal_places=2, default=Decimal("35.00"), max_digits=6, validators=[django.core.validators.MinValueValidator(0)])),
                ("first_right_mm", models.DecimalField(decimal_places=2, default=Decimal("12.00"), max_digits=6, validators=[django.core.validators.MinValueValidator(0)])),
                ("first_bottom_mm", models.DecimalField(decimal_places=2, default=Decimal("20.00"), max_digits=6, validators=[django.core.validators.MinValueValidator(0)])),
                ("first_left_mm", models.DecimalField(decimal_places=2, default=Decimal("12.00"), max_digits=6, validators=[django.core.validators.MinValueValidator(0)])),
                ("continuation_top_mm", models.DecimalField(decimal_places=2, default=Decimal("20.00"), max_digits=6, validators=[django.core.validators.MinValueValidator(0)])),
                ("continuation_right_mm", models.DecimalField(decimal_places=2, default=Decimal("12.00"), max_digits=6, validators=[django.core.validators.MinValueValidator(0)])),
                ("continuation_bottom_mm", models.DecimalField(decimal_places=2, default=Decimal("20.00"), max_digits=6, validators=[django.core.validators.MinValueValidator(0)])),
                ("continuation_left_mm", models.DecimalField(decimal_places=2, default=Decimal("12.00"), max_digits=6, validators=[django.core.validators.MinValueValidator(0)])),
                ("metadata", models.JSONField(blank=True, default=dict)),
                ("created_by", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name="letterhead_versions", to=settings.AUTH_USER_MODEL)),
                ("profile", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="versions", to="documents.letterheadprofile")),
            ],
            options={
                "ordering": ["-version", "-created_at"],
                "indexes": [
                    models.Index(fields=["profile", "version"], name="docs_lh_ver_prof_ver_idx"),
                    models.Index(fields=["profile", "status"], name="docs_lh_ver_prof_status_idx"),
                    models.Index(fields=["status"], name="docs_lh_ver_status_idx"),
                    models.Index(fields=["paper_size", "orientation"], name="docs_lh_ver_paper_orient_idx"),
                ],
                "constraints": [
                    models.UniqueConstraint(fields=("profile", "version"), name="unique_letterhead_version_number"),
                ],
            },
        ),
        migrations.AddField(
            model_name="letterheadprofile",
            name="current_version",
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name="current_for_profiles", to="documents.letterheadversion"),
        ),
        migrations.CreateModel(
            name="LetterheadDefault",
            fields=[
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("metadata", models.JSONField(blank=True, default=dict)),
                ("business", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="letterhead_defaults", to="documents.businessaccount")),
                ("created_by", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name="created_letterhead_defaults", to=settings.AUTH_USER_MODEL)),
                ("definition", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name="letterhead_defaults", to="documents.documentdefinition")),
                ("profile", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="default_rules", to="documents.letterheadprofile")),
                ("updated_by", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name="updated_letterhead_defaults", to=settings.AUTH_USER_MODEL)),
            ],
            options={
                "ordering": ["business__name", "definition__code"],
                "indexes": [
                    models.Index(fields=["business", "definition"], name="docs_lh_def_bus_def_idx"),
                    models.Index(fields=["profile"], name="docs_lh_def_profile_idx"),
                ],
                "constraints": [
                    models.UniqueConstraint(condition=models.Q(("definition__isnull", True)), fields=("business",), name="unique_business_letterhead_default"),
                    models.UniqueConstraint(condition=models.Q(("definition__isnull", False)), fields=("business", "definition"), name="unique_document_type_letterhead_default"),
                ],
            },
        ),
        migrations.CreateModel(
            name="DocumentOutputPreference",
            fields=[
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("paper_layout", models.CharField(choices=[("standard", "Standard"), ("letterhead", "Letterhead")], default="standard", max_length=16)),
                ("letterhead_selection", models.CharField(choices=[("auto", "Use business/document default"), ("explicit", "Explicit letterhead")], default="auto", max_length=16)),
                ("verification_footer", models.CharField(choices=[("full", "Full"), ("minimal", "Minimal")], default="full", max_length=16)),
                ("paper_size", models.CharField(choices=[("a4", "A4"), ("letter", "US Letter"), ("legal", "US Legal")], default="a4", max_length=16)),
                ("orientation", models.CharField(choices=[("portrait", "Portrait"), ("landscape", "Landscape")], default="portrait", max_length=16)),
                ("locked_at", models.DateTimeField(blank=True, help_text="When populated, output-critical references are frozen for historical regeneration.", null=True)),
                ("metadata", models.JSONField(blank=True, default=dict)),
                ("created_by", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name="created_document_output_preferences", to=settings.AUTH_USER_MODEL)),
                ("document", models.OneToOneField(on_delete=django.db.models.deletion.CASCADE, related_name="output_preference", to="documents.document")),
                ("letterhead_profile", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name="document_preferences", to="documents.letterheadprofile")),
                ("letterhead_version", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name="document_preferences", to="documents.letterheadversion")),
                ("updated_by", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name="updated_document_output_preferences", to=settings.AUTH_USER_MODEL)),
            ],
            options={
                "ordering": ["-updated_at"],
                "indexes": [
                    models.Index(fields=["paper_layout"], name="docs_out_pref_layout_idx"),
                    models.Index(fields=["letterhead_profile"], name="docs_out_pref_profile_idx"),
                    models.Index(fields=["letterhead_version"], name="docs_out_pref_version_idx"),
                    models.Index(fields=["locked_at"], name="docs_out_pref_locked_idx"),
                ],
            },
        ),
        migrations.RunPython(backfill_legacy_output_preferences, reverse_backfill),
    ]
