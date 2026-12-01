from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ('zatca', '0001_initial'),
    ]

    operations = [
        migrations.AddField(
            model_name='zatcadocumentrecord',
            name='invoice_counter_value',
            field=models.PositiveIntegerField(default=0),
        ),
        migrations.AddField(
            model_name='zatcadocumentrecord',
            name='previous_invoice_hash',
            field=models.CharField(blank=True, max_length=128),
        ),
        migrations.AddField(
            model_name='zatcadocumentrecord',
            name='sdk_validated_at',
            field=models.DateTimeField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name='zatcadocumentrecord',
            name='sdk_validation_message',
            field=models.TextField(blank=True),
        ),
        migrations.AddField(
            model_name='zatcadocumentrecord',
            name='sdk_validation_status',
            field=models.CharField(blank=True, max_length=32),
        ),
        migrations.AddField(
            model_name='zatcadocumentrecord',
            name='xml_artifact_path',
            field=models.CharField(blank=True, max_length=500),
        ),
        migrations.AddField(
            model_name='zatcaintegrationprofile',
            name='certificate_expires_at',
            field=models.DateTimeField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name='zatcaintegrationprofile',
            name='certificate_issued_at',
            field=models.DateTimeField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name='zatcaintegrationprofile',
            name='certificate_serial_number',
            field=models.CharField(blank=True, max_length=255),
        ),
        migrations.AddField(
            model_name='zatcaintegrationprofile',
            name='csr_reference',
            field=models.CharField(blank=True, max_length=255),
        ),
        migrations.AddField(
            model_name='zatcaintegrationprofile',
            name='private_key_password_reference',
            field=models.CharField(blank=True, max_length=255),
        ),
        migrations.AddField(
            model_name='zatcaintegrationprofile',
            name='private_key_reference',
            field=models.CharField(blank=True, max_length=255),
        ),
    ]
