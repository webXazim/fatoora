from django.db import migrations, models
import django.db.models.deletion
import django.utils.timezone
import uuid


class Migration(migrations.Migration):
    dependencies = [
        ('engine', '0001_initial'),
        ('zatca', '0017_egs_reservation_leases'),
    ]

    operations = [
        migrations.AddField(
            model_name='zatcasubmissionattempt',
            name='engine_job',
            field=models.OneToOneField(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name='zatca_submission_attempt', to='engine.enginejob'),
        ),
        migrations.AddField(
            model_name='zatcasubmissionattempt',
            name='transport_contract_version',
            field=models.PositiveSmallIntegerField(default=1),
        ),
        migrations.AddField(
            model_name='zatcasubmissionattempt',
            name='transport_executor',
            field=models.CharField(db_index=True, default='python', max_length=16),
        ),
        migrations.AddIndex(
            model_name='zatcasubmissionattempt',
            index=models.Index(fields=['transport_executor', 'status'], name='zatca_zatca_transp_8249ff_idx'),
        ),
        migrations.CreateModel(
            name='ZatcaTransportExchange',
            fields=[
                ('id', models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ('created_at', models.DateTimeField(auto_now_add=True)),
                ('updated_at', models.DateTimeField(auto_now=True)),
                ('engine_attempt_number', models.PositiveIntegerField()),
                ('state', models.CharField(db_index=True, default='sending', max_length=20)),
                ('action', models.CharField(choices=[('onboarding', 'Onboarding'), ('compliance_check', 'Compliance Check'), ('production_csid', 'Production CSID'), ('clearance', 'Clearance'), ('reporting', 'Reporting')], max_length=16)),
                ('environment', models.CharField(choices=[('sandbox', 'Sandbox'), ('simulation', 'Simulation'), ('production', 'Production')], max_length=16)),
                ('request_hash', models.CharField(blank=True, max_length=128)),
                ('started_at', models.DateTimeField(db_index=True, default=django.utils.timezone.now)),
                ('completed_at', models.DateTimeField(blank=True, db_index=True, null=True)),
                ('http_status_code', models.PositiveIntegerField(blank=True, null=True)),
                ('response_payload', models.JSONField(blank=True, default=dict)),
                ('response_hash', models.CharField(blank=True, max_length=128)),
                ('external_reference', models.CharField(blank=True, max_length=255)),
                ('remote_status', models.CharField(blank=True, db_index=True, max_length=64)),
                ('remote_message', models.TextField(blank=True)),
                ('remote_error_code', models.CharField(blank=True, db_index=True, max_length=120)),
                ('remote_severity', models.CharField(blank=True, max_length=16)),
                ('retryable', models.BooleanField(db_index=True, default=False)),
                ('retry_after_seconds', models.PositiveIntegerField(blank=True, null=True)),
                ('error_kind', models.CharField(blank=True, db_index=True, max_length=64)),
                ('error_message', models.TextField(blank=True)),
                ('metadata', models.JSONField(blank=True, default=dict)),
                ('engine_job', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='zatca_transport_exchanges', to='engine.enginejob')),
                ('submission_attempt', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='transport_exchanges', to='zatca.zatcasubmissionattempt')),
            ],
            options={'ordering': ['-started_at', '-created_at']},
        ),
        migrations.AddConstraint(
            model_name='zatcatransportexchange',
            constraint=models.UniqueConstraint(fields=('engine_job', 'engine_attempt_number'), name='unique_zatca_transport_engine_attempt'),
        ),
        migrations.AddIndex(
            model_name='zatcatransportexchange',
            index=models.Index(fields=['submission_attempt', 'started_at'], name='zatca_xchg_attempt_idx'),
        ),
        migrations.AddIndex(
            model_name='zatcatransportexchange',
            index=models.Index(fields=['state', 'started_at'], name='zatca_xchg_state_idx'),
        ),
        migrations.AddIndex(
            model_name='zatcatransportexchange',
            index=models.Index(fields=['environment', 'action', 'started_at'], name='zatca_xchg_lane_idx'),
        ),
    ]
