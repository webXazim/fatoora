# Generated for ZATCA Phase 2 production-safe evidence retention.
import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ('zatca', '0010_transport_response_hardening'),
        ('documents', '0014_document_mode'),
    ]

    operations = [
        migrations.AlterField(
            model_name='zatcadocumentrecord',
            name='business',
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name='zatca_records',
                to='documents.businessaccount',
            ),
        ),
        migrations.AlterField(
            model_name='zatcadocumentrecord',
            name='document',
            field=models.OneToOneField(
                on_delete=django.db.models.deletion.PROTECT,
                related_name='zatca_record',
                to='documents.document',
            ),
        ),
    ]
