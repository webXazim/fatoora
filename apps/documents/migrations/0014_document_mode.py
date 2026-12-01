# Generated for ZATCA Phase 2 production safety boundary.
from django.db import migrations, models


GENERAL = "general"
SANDBOX = "zatca_phase2_sandbox"
PRODUCTION = "zatca_phase2_production"


def infer_document_modes(apps, schema_editor):
    Document = apps.get_model("documents", "Document")
    ZatcaDocumentRecord = apps.get_model("zatca", "ZatcaDocumentRecord")

    Document.objects.filter(document_mode__isnull=True).update(document_mode=GENERAL)
    Document.objects.filter(document_mode="").update(document_mode=GENERAL)

    phase2_ids = []
    production_ids = []

    for document in Document.objects.only("id", "metadata", "document_mode").iterator():
        metadata = document.metadata if isinstance(document.metadata, dict) else {}
        if metadata.get("workspace_area") == "phase2" or metadata.get("phase2_isolated") is True:
            phase2_ids.append(document.id)

    if phase2_ids:
        Document.objects.filter(id__in=phase2_ids, document_mode=GENERAL).update(document_mode=SANDBOX)

    for record in ZatcaDocumentRecord.objects.select_related("integration_profile").filter(integration_profile__isnull=False).iterator():
        profile = getattr(record, "integration_profile", None)
        if str(getattr(profile, "environment", "") or "").lower() == "production":
            production_ids.append(record.document_id)

    if production_ids:
        Document.objects.filter(id__in=production_ids).update(document_mode=PRODUCTION)


def reverse_infer_document_modes(apps, schema_editor):
    # Preserve data on reverse; the field removal handles schema rollback.
    pass


class Migration(migrations.Migration):
    dependencies = [
        ("documents", "0013_documentuploadpolicy"),
        ("zatca", "0010_transport_response_hardening"),
    ]

    operations = [
        migrations.AddField(
            model_name="document",
            name="document_mode",
            field=models.CharField(
                choices=[
                    ("general", "General Document"),
                    ("zatca_phase2_sandbox", "ZATCA Phase 2 Sandbox"),
                    ("zatca_phase2_production", "ZATCA Phase 2 Production"),
                ],
                db_index=True,
                default="general",
                help_text=(
                    "Explicit compliance boundary. General documents stay editable/deletable; "
                    "ZATCA Phase 2 sandbox and production documents use isolated lifecycles."
                ),
                max_length=32,
            ),
        ),
        migrations.AddIndex(
            model_name="document",
            index=models.Index(fields=["business", "document_mode"], name="documents_d_busines_66c2a4_idx"),
        ),
        migrations.RunPython(infer_document_modes, reverse_infer_document_modes),
    ]
