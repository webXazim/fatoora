from importlib import import_module

from django.db import migrations

rebrand = import_module("apps.accounts.migrations.0014_rebrand_cs_docs").rebrand


def forwards(apps, schema_editor):
    rebrand(apps, "CS Docs", "CS Fatoora")


class Migration(migrations.Migration):
    dependencies = [("accounts", "0018_user_creation_provenance")]
    operations = [migrations.RunPython(forwards, migrations.RunPython.noop)]
