from django.db import migrations


TEXT_FIELDS = ("subject", "preheader", "heading", "body_text", "action_label", "footer_note")


def _replace_templates(apps, old: str, new: str) -> None:
    for model_name in ("AccountEmailTemplate", "AccountNotificationEmailTemplate"):
        model = apps.get_model("accounts", model_name)
        for template in model.objects.all().iterator():
            changed = []
            for field in TEXT_FIELDS:
                value = getattr(template, field, "")
                updated = value.replace(old, new)
                if updated != value:
                    setattr(template, field, updated)
                    changed.append(field)
            if changed:
                template.save(update_fields=changed)


def forwards(apps, schema_editor):
    _replace_templates(apps, "A2 Docs", "Crescentsphere Notes")


def backwards(apps, schema_editor):
    _replace_templates(apps, "Crescentsphere Notes", "A2 Docs")


class Migration(migrations.Migration):
    dependencies = [("accounts", "0008_rename_accounts_ac_email_0f9c3b_idx_accounts_ac_email_2539c3_idx_and_more")]

    operations = [migrations.RunPython(forwards, backwards)]
