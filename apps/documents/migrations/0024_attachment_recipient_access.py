from django.db import migrations, models


def backfill_explicit_recipient_access(apps, schema_editor):
    Attachment = apps.get_model("documents", "DocumentAttachment")
    # Safety rule: only attachments that were explicitly marked by the previous
    # recipient_download_enabled metadata flag become downloadable. Historical
    # public-metadata attachments remain metadata-only.
    for attachment in Attachment.objects.filter(is_public_verification_visible=True).iterator(chunk_size=500):
        metadata = attachment.metadata if isinstance(attachment.metadata, dict) else {}
        explicit = metadata.get("recipient_download_enabled") is True
        if explicit:
            attachment.recipient_download_enabled = True
            attachment.save(update_fields=["recipient_download_enabled"])


class Migration(migrations.Migration):
    dependencies = [("documents", "0023_freeze_existing_final_output_preferences")]

    operations = [
        migrations.AddField(
            model_name="documentattachment",
            name="recipient_download_enabled",
            field=models.BooleanField(
                default=False,
                db_index=True,
                help_text="Allow the recipient to download this attachment from the public verification page.",
            ),
        ),
        migrations.RunPython(backfill_explicit_recipient_access, migrations.RunPython.noop),
        migrations.AddIndex(
            model_name="documentattachment",
            index=models.Index(
                fields=["document", "is_public_verification_visible", "recipient_download_enabled"],
                name="doc_attach_recipient_idx",
            ),
        ),
    ]
