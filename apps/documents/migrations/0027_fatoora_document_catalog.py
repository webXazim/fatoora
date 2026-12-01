from django.db import migrations


def retire_general_document_types(apps, schema_editor):
    definition = apps.get_model("documents", "DocumentDefinition")
    definition.objects.using(schema_editor.connection.alias).exclude(
        code__in=("vat_invoice", "credit_note", "debit_note")
    ).update(is_enabled=False)


class Migration(migrations.Migration):
    dependencies = [("documents", "0026_blank_letterhead_paper")]
    operations = [migrations.RunPython(retire_general_document_types, migrations.RunPython.noop)]
