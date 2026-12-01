from django.db import migrations


TEXT_FIELDS = ("subject", "preheader", "heading", "body_text", "action_label", "footer_note")


def rebrand(apps, old, new):
    for model_name in ("AccountEmailTemplate", "AccountNotificationEmailTemplate"):
        model = apps.get_model("accounts", model_name)
        for template in model.objects.all().iterator():
            changed = []
            for field in TEXT_FIELDS:
                value = getattr(template, field, "") or ""
                updated = value.replace(old, new)
                if updated != value:
                    setattr(template, field, updated)
                    changed.append(field)
            if changed:
                template.save(update_fields=changed)


def forwards(apps, schema_editor):
    rebrand(apps, "CS Notes", "CS Docs")


def backwards(apps, schema_editor):
    rebrand(apps, "CS Docs", "CS Notes")


class Migration(migrations.Migration):
    dependencies = [("accounts", "0013_rebrand_cs_notes")]

    operations = [migrations.RunPython(forwards, backwards)]
