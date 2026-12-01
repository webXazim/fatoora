from django.conf import settings
from django.db import migrations, models
import uuid


def create_default_phase2_runtime(apps, schema_editor):
    RuntimeControl = apps.get_model('zatca', 'ZatcaPhase2RuntimeControl')
    runtime_mode = str(
        getattr(settings, 'ZATCA_PHASE2_RUNTIME_MODE', 'development') or 'development'
    ).strip().lower()
    if runtime_mode not in {'development', 'production'}:
        runtime_mode = 'development'
    phase2_enabled = bool(getattr(settings, 'ZATCA_PHASE2_ENABLED', False))
    allow_live_transport = (
        phase2_enabled
        and runtime_mode == 'production'
        and bool(getattr(settings, 'ZATCA_PHASE2_ALLOW_LIVE_TRANSPORT', False))
    )
    RuntimeControl.objects.create(
        name='Default Phase 2 runtime',
        phase2_enabled=phase2_enabled,
        runtime_mode=runtime_mode,
        allow_live_transport=allow_live_transport,
        require_sdk_validation=bool(getattr(settings, 'ZATCA_PHASE2_REQUIRE_SDK_VALIDATION', False)),
        is_active=True,
        notes='Created by migration from existing ZATCA Phase 2 settings.',
    )


class Migration(migrations.Migration):
    dependencies = [
        ('zatca', '0003_zatcadocumentrecord_business_nullable'),
    ]

    operations = [
        migrations.CreateModel(
            name='ZatcaPhase2RuntimeControl',
            fields=[
                ('created_at', models.DateTimeField(auto_now_add=True)),
                ('updated_at', models.DateTimeField(auto_now=True)),
                ('id', models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ('name', models.CharField(default='Default Phase 2 runtime', max_length=120)),
                ('phase2_enabled', models.BooleanField(default=False)),
                ('runtime_mode', models.CharField(choices=[('development', 'Development'), ('production', 'Production')], default='development', max_length=16)),
                ('allow_live_transport', models.BooleanField(default=False)),
                ('require_sdk_validation', models.BooleanField(default=True)),
                ('is_active', models.BooleanField(default=True)),
                ('active_slot', models.PositiveSmallIntegerField(default=1, editable=False)),
                ('notes', models.TextField(blank=True)),
            ],
            options={
                'verbose_name': 'ZATCA Phase 2 runtime control',
                'verbose_name_plural': 'ZATCA Phase 2 runtime controls',
                'ordering': ['-is_active', '-updated_at', '-created_at'],
            },
        ),
        migrations.AddIndex(
            model_name='zatcaphase2runtimecontrol',
            index=models.Index(fields=['runtime_mode'], name='zatca_zatca_runtime_9f83fc_idx'),
        ),
        migrations.AddIndex(
            model_name='zatcaphase2runtimecontrol',
            index=models.Index(fields=['phase2_enabled'], name='zatca_zatca_phase2__7578e3_idx'),
        ),
        migrations.AddIndex(
            model_name='zatcaphase2runtimecontrol',
            index=models.Index(fields=['is_active'], name='zatca_zatca_is_acti_7bcc63_idx'),
        ),
        migrations.AddConstraint(
            model_name='zatcaphase2runtimecontrol',
            constraint=models.UniqueConstraint(condition=models.Q(('is_active', True)), fields=('active_slot',), name='unique_active_zatca_phase2_runtime_control'),
        ),
        migrations.RunPython(create_default_phase2_runtime, migrations.RunPython.noop),
    ]
