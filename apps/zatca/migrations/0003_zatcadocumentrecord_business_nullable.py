from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):
    dependencies = [
        ("zatca", "0002_phase2_support_fields"),
    ]

    operations = [
        migrations.AlterField(
            model_name="zatcadocumentrecord",
            name="business",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.CASCADE,
                related_name="zatca_records",
                to="documents.businessaccount",
            ),
        ),
    ]
