# Generated manually for ZATCA Phase 2 lifecycle hardening.

import django.db.models.deletion
import uuid
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('zatca', '0006_alter_zatcadocumentrecord_compliance_status_and_more'),
    ]

    operations = [
        migrations.AddField(
            model_name='zatcadocumentrecord',
            name='integration_profile',
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name='document_records', to='zatca.zatcaintegrationprofile'),
        ),
        migrations.AddField(
            model_name='zatcadocumentrecord',
            name='signed_xml_artifact_path',
            field=models.CharField(blank=True, max_length=500),
        ),
        migrations.AddField(
            model_name='zatcadocumentrecord',
            name='submitted_xml_artifact_path',
            field=models.CharField(blank=True, max_length=500),
        ),
        migrations.AddField(
            model_name='zatcadocumentrecord',
            name='cleared_xml_content',
            field=models.TextField(blank=True),
        ),
        migrations.AddField(
            model_name='zatcadocumentrecord',
            name='cleared_xml_artifact_path',
            field=models.CharField(blank=True, max_length=500),
        ),
        migrations.AddField(
            model_name='zatcadocumentrecord',
            name='official_xml_hash',
            field=models.CharField(blank=True, max_length=128),
        ),
        migrations.AddField(
            model_name='zatcadocumentrecord',
            name='is_immutable',
            field=models.BooleanField(default=False),
        ),
        migrations.AddField(
            model_name='zatcadocumentrecord',
            name='locked_at',
            field=models.DateTimeField(blank=True, null=True),
        ),
        migrations.CreateModel(
            name='ZatcaEGSSequence',
            fields=[
                ('created_at', models.DateTimeField(auto_now_add=True)),
                ('updated_at', models.DateTimeField(auto_now=True)),
                ('id', models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ('latest_invoice_counter_value', models.PositiveIntegerField(default=0)),
                ('latest_invoice_hash', models.CharField(blank=True, max_length=128)),
                ('latest_generated_at', models.DateTimeField(blank=True, null=True)),
                ('is_active', models.BooleanField(default=True)),
                ('metadata', models.JSONField(blank=True, default=dict)),
                ('business', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='zatca_egs_sequences', to='documents.businessaccount')),
                ('latest_record', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='latest_for_egs_sequences', to='zatca.zatcadocumentrecord')),
                ('profile', models.OneToOneField(on_delete=django.db.models.deletion.PROTECT, related_name='egs_sequence', to='zatca.zatcaintegrationprofile')),
            ],
            options={
                'verbose_name': 'ZATCA EGS sequence',
                'verbose_name_plural': 'ZATCA EGS sequences',
                'ordering': ['business_id', 'profile_id'],
            },
        ),
        migrations.CreateModel(
            name='ZatcaReportingJob',
            fields=[
                ('created_at', models.DateTimeField(auto_now_add=True)),
                ('updated_at', models.DateTimeField(auto_now=True)),
                ('id', models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ('status', models.CharField(choices=[('pending', 'Pending'), ('processing', 'Processing'), ('succeeded', 'Succeeded'), ('failed', 'Failed'), ('rejected', 'Rejected'), ('skipped', 'Skipped')], db_index=True, default='pending', max_length=16)),
                ('first_due_at', models.DateTimeField(blank=True, null=True)),
                ('next_attempt_at', models.DateTimeField(blank=True, null=True)),
                ('attempt_count', models.PositiveIntegerField(default=0)),
                ('last_error', models.TextField(blank=True)),
                ('metadata', models.JSONField(blank=True, default=dict)),
                ('business', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='zatca_reporting_jobs', to='documents.businessaccount')),
                ('last_attempt', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='reporting_jobs', to='zatca.zatcasubmissionattempt')),
                ('record', models.OneToOneField(on_delete=django.db.models.deletion.PROTECT, related_name='reporting_job', to='zatca.zatcadocumentrecord')),
            ],
            options={
                'ordering': ['first_due_at', '-created_at'],
            },
        ),
        migrations.AddIndex(
            model_name='zatcadocumentrecord',
            index=models.Index(fields=['business', 'integration_profile'], name='zatca_rec_bus_prof_idx'),
        ),
        migrations.AddIndex(
            model_name='zatcadocumentrecord',
            index=models.Index(fields=['business', 'is_immutable'], name='zatca_rec_bus_immut_idx'),
        ),
        migrations.AddIndex(
            model_name='zatcadocumentrecord',
            index=models.Index(fields=['business', 'invoice_counter_value'], name='zatca_rec_bus_icv_idx'),
        ),
        migrations.AddIndex(
            model_name='zatcaegssequence',
            index=models.Index(fields=['business', 'profile'], name='zatca_egs_bus_prof_idx'),
        ),
        migrations.AddIndex(
            model_name='zatcaegssequence',
            index=models.Index(fields=['business', 'is_active'], name='zatca_egs_bus_active_idx'),
        ),
        migrations.AddIndex(
            model_name='zatcaegssequence',
            index=models.Index(fields=['latest_invoice_counter_value'], name='zatca_egs_latest_icv_idx'),
        ),
        migrations.AddIndex(
            model_name='zatcareportingjob',
            index=models.Index(fields=['business', 'status'], name='zatca_rjob_bus_status_idx'),
        ),
        migrations.AddIndex(
            model_name='zatcareportingjob',
            index=models.Index(fields=['first_due_at'], name='zatca_rjob_due_idx'),
        ),
        migrations.AddIndex(
            model_name='zatcareportingjob',
            index=models.Index(fields=['next_attempt_at'], name='zatca_rjob_next_idx'),
        ),
    ]
