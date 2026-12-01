from django.db import migrations


class Migration(migrations.Migration):
    dependencies = [
        ("documents", "0009_document_verification_code"),
    ]

    operations = [
        migrations.RemoveConstraint(
            model_name="document",
            name="unique_document_number_per_business",
        ),
    ]
