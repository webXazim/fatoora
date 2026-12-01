from django.db import migrations


TEXT_FIELDS = ("subject", "preheader", "heading", "body_text", "action_label", "footer_note")
OLD_BRANDS = ("Crescentsphere Notes", "CrescentSphere Notes")
NEW_BRAND = "CS Notes"


def _replace_templates(apps, replacements: tuple[tuple[str, str], ...]) -> None:
    for model_name in ("AccountEmailTemplate", "AccountNotificationEmailTemplate"):
        model = apps.get_model("accounts", model_name)
        for template in model.objects.all().iterator():
            changed = []
            for field in TEXT_FIELDS:
                value = getattr(template, field, "") or ""
                updated = value
                for old, new in replacements:
                    updated = updated.replace(old, new)
                if updated != value:
                    setattr(template, field, updated)
                    changed.append(field)
            if changed:
                template.save(update_fields=changed)


def forwards(apps, schema_editor):
    _replace_templates(apps, tuple((old, NEW_BRAND) for old in OLD_BRANDS))


def backwards(apps, schema_editor):
    _replace_templates(apps, ((NEW_BRAND, "Crescentsphere Notes"),))


class Migration(migrations.Migration):
    dependencies = [("accounts", "0012_user_password_change_required")]

    operations = [migrations.RunPython(forwards, backwards)]
