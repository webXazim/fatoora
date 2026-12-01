from __future__ import annotations

from django.db import migrations, models

import apps.documents.verification as verification_utils


def populate_document_verification_codes(apps, schema_editor):
    Document = apps.get_model("documents", "Document")
    seen: set[str] = set()

    for document in Document.objects.all().only("id", "verification_code"):
        current = verification_utils.normalize_verification_code(document.verification_code)
        if current and current not in seen:
            seen.add(current)
            if current != document.verification_code:
                document.verification_code = current
                document.save(update_fields=["verification_code"])
            continue

        code = verification_utils.generate_verification_code()
        while code in seen:
            code = verification_utils.generate_verification_code()
        seen.add(code)
        document.verification_code = code
        document.save(update_fields=["verification_code"])


class Migration(migrations.Migration):
    dependencies = [
        ("documents", "0008_alter_document_business_and_more"),
    ]

    operations = [
        migrations.AddField(
            model_name="document",
            name="verification_code",
            field=models.CharField(blank=True, max_length=32, null=True),
        ),
        migrations.RunPython(populate_document_verification_codes, migrations.RunPython.noop),
        migrations.AlterField(
            model_name="document",
            name="verification_code",
            field=models.CharField(
                default=verification_utils.generate_verification_code,
                editable=False,
                max_length=32,
                unique=True,
            ),
        ),
    ]
