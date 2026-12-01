# Generated manually for ZATCA Phase 2 SDK/sandbox test-run tracking.

from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion
import uuid


class Migration(migrations.Migration):

    dependencies = [
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
        ('documents', '0013_documentuploadpolicy'),
        ('zatca', '0007_phase2_lifecycle_controls'),
    ]

    operations = [
        migrations.CreateModel(
            name='ZatcaPhase2TestRun',
            fields=[
                ('created_at', models.DateTimeField(auto_now_add=True)),
                ('updated_at', models.DateTimeField(auto_now=True)),
                ('id', models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ('scope', models.CharField(db_index=True, max_length=32)),
                ('status', models.CharField(db_index=True, default='pending', max_length=16)),
                ('current_step', models.CharField(blank=True, max_length=64)),
                ('summary', models.TextField(blank=True)),
                ('results', models.JSONField(blank=True, default=list)),
                ('started_at', models.DateTimeField(blank=True, null=True)),
                ('completed_at', models.DateTimeField(blank=True, null=True)),
                ('metadata', models.JSONField(blank=True, default=dict)),
                ('business', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='zatca_phase2_test_runs', to='documents.businessaccount')),
                ('created_by', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name='zatca_phase2_test_runs', to=settings.AUTH_USER_MODEL)),
                ('document', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name='zatca_phase2_test_runs', to='documents.document')),
                ('profile', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='phase2_test_runs', to='zatca.zatcaintegrationprofile')),
                ('record', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name='phase2_test_runs', to='zatca.zatcadocumentrecord')),
            ],
            options={
                'ordering': ['-created_at'],
            },
        ),
        migrations.AddIndex(
            model_name='zatcaphase2testrun',
            index=models.Index(fields=['business', 'scope'], name='zatca_test_bus_scope_idx'),
        ),
        migrations.AddIndex(
            model_name='zatcaphase2testrun',
            index=models.Index(fields=['business', 'status'], name='zatca_test_bus_status_idx'),
        ),
        migrations.AddIndex(
            model_name='zatcaphase2testrun',
            index=models.Index(fields=['profile', 'scope'], name='zatca_test_prof_scope_idx'),
        ),
        migrations.AddIndex(
            model_name='zatcaphase2testrun',
            index=models.Index(fields=['document', 'scope'], name='zatca_test_doc_scope_idx'),
        ),
        migrations.AddIndex(
            model_name='zatcaphase2testrun',
            index=models.Index(fields=['started_at'], name='zatca_test_started_idx'),
        ),
        migrations.AddIndex(
            model_name='zatcaphase2testrun',
            index=models.Index(fields=['completed_at'], name='zatca_test_completed_idx'),
        ),
    ]
