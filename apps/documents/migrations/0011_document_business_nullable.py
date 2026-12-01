from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):
    dependencies = [
        ("documents", "0010_remove_unique_document_number_per_business"),
    ]

    operations = [
        migrations.AlterField(
            model_name="document",
            name="business",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="documents",
                to="documents.businessaccount",
            ),
        ),
    ]
