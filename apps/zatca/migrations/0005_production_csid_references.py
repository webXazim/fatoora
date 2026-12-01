from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):
    dependencies = [
        ('zatca', '0004_phase2_runtime_control'),
    ]

    operations = [
        migrations.AddField(
            model_name='zatcaintegrationprofile',
            name='production_certificate_reference',
            field=models.CharField(blank=True, max_length=255),
        ),
        migrations.AddField(
            model_name='zatcaintegrationprofile',
            name='production_csid_reference',
            field=models.CharField(blank=True, max_length=255),
        ),
        migrations.AddField(
            model_name='zatcaintegrationprofile',
            name='production_secret_reference',
            field=models.CharField(blank=True, max_length=255),
        ),
        migrations.AlterField(
            model_name='zatcasubmissionattempt',
            name='record',
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.CASCADE, related_name='submission_attempts', to='zatca.zatcadocumentrecord'),
        ),
        migrations.AlterField(
            model_name='zatcasubmissionattempt',
            name='action',
            field=models.CharField(choices=[('onboarding', 'Onboarding'), ('compliance_check', 'Compliance Check'), ('production_csid', 'Production CSID'), ('clearance', 'Clearance'), ('reporting', 'Reporting')], max_length=16),
        ),
    ]
