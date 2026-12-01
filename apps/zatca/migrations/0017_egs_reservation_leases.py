# Generated for Upgrade 1: explicit, recoverable ZATCA EGS reservation leases.

import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("zatca", "0016_alter_zatcadocumentrecord_document_and_more"),
    ]

    operations = [
        migrations.AddField(
            model_name="zatcaegssequence",
            name="reservation_id",
            field=models.UUIDField(blank=True, db_index=True, null=True),
        ),
        migrations.AddField(
            model_name="zatcaegssequence",
            name="reservation_invoice_counter_value",
            field=models.PositiveIntegerField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name="zatcaegssequence",
            name="reservation_previous_invoice_hash",
            field=models.CharField(blank=True, max_length=128),
        ),
        migrations.AddField(
            model_name="zatcaegssequence",
            name="reservation_previous_counter_value",
            field=models.PositiveIntegerField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name="zatcaegssequence",
            name="reservation_started_at",
            field=models.DateTimeField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name="zatcaegssequence",
            name="reservation_expires_at",
            field=models.DateTimeField(blank=True, db_index=True, null=True),
        ),
        migrations.AddField(
            model_name="zatcaegssequence",
            name="reservation_heartbeat_at",
            field=models.DateTimeField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name="zatcaegssequence",
            name="reservation_owner",
            field=models.CharField(blank=True, max_length=160),
        ),
        migrations.AddField(
            model_name="zatcaegssequence",
            name="reservation_previous_record",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="egs_sequence_previous_reservations",
                to="zatca.zatcadocumentrecord",
            ),
        ),
        migrations.AddField(
            model_name="zatcaegssequence",
            name="reservation_record",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="egs_sequence_reservations",
                to="zatca.zatcadocumentrecord",
            ),
        ),
    ]
