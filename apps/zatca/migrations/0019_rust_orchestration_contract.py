from django.db import migrations, models
import django.db.models.deletion
import uuid


class Migration(migrations.Migration):
    dependencies = [
        ('engine', '0001_initial'),
        ('zatca', '0018_rust_transport_contract'),
    ]

    operations = [
        migrations.CreateModel(
            name='ZatcaOrchestrationRun',
            fields=[
                ('id', models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ('created_at', models.DateTimeField(auto_now_add=True)),
                ('updated_at', models.DateTimeField(auto_now=True)),
                ('state', models.CharField(db_index=True, default='queued', max_length=32)),
                ('contract_version', models.PositiveSmallIntegerField(default=1)),
                ('expected_snapshot_hash', models.CharField(max_length=128)),
                ('expected_record_updated_at', models.DateTimeField()),
                ('reservation_id', models.UUIDField(blank=True, db_index=True, null=True)),
                ('reserved_invoice_counter_value', models.PositiveIntegerField(blank=True, null=True)),
                ('reserved_previous_invoice_hash', models.CharField(blank=True, max_length=128)),
                ('processor_artifact_path', models.CharField(blank=True, max_length=500)),
                ('processor_artifact_hash', models.CharField(blank=True, max_length=128)),
                ('processor_result', models.JSONField(blank=True, default=dict)),
                ('last_error_code', models.CharField(blank=True, max_length=128)),
                ('last_error_message', models.TextField(blank=True)),
                ('started_at', models.DateTimeField(blank=True, null=True)),
                ('completed_at', models.DateTimeField(blank=True, null=True)),
                ('metadata', models.JSONField(blank=True, default=dict)),
                ('business', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='zatca_orchestration_runs', to='documents.businessaccount')),
                ('engine_job', models.OneToOneField(on_delete=django.db.models.deletion.PROTECT, related_name='zatca_orchestration_run', to='engine.enginejob')),
                ('profile', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='orchestration_runs', to='zatca.zatcaintegrationprofile')),
                ('record', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='orchestration_runs', to='zatca.zatcadocumentrecord')),
                ('snapshot', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='orchestration_runs', to='zatca.zatcadocumentsnapshot')),
                ('transport_attempt', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name='orchestration_runs', to='zatca.zatcasubmissionattempt')),
            ],
            options={'ordering': ['-created_at']},
        ),
        migrations.AddConstraint(
            model_name='zatcaorchestrationrun',
            constraint=models.UniqueConstraint(
                condition=models.Q(state__in=['queued', 'reserving', 'processing', 'payload_ready', 'finalizing', 'transport_queued']),
                fields=('record',),
                name='unique_active_zatca_orchestration_per_record',
            ),
        ),
        migrations.AddIndex(
            model_name='zatcaorchestrationrun',
            index=models.Index(fields=['business', 'state', 'created_at'], name='zatca_orch_business_idx'),
        ),
        migrations.AddIndex(
            model_name='zatcaorchestrationrun',
            index=models.Index(fields=['profile', 'state', 'created_at'], name='zatca_orch_profile_idx'),
        ),
        migrations.AddIndex(
            model_name='zatcaorchestrationrun',
            index=models.Index(fields=['state', 'updated_at'], name='zatca_orch_state_idx'),
        ),
    ]
