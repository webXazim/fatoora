from django.db import migrations, models
from django.db.models import Q


JOB_LEASE = models.Index(
    fields=["lease_expires_at"],
    name="engine_job_lease_recovery_idx",
    condition=Q(state="running", lease_expires_at__isnull=False),
)
JOB_PRIORITY = models.Index(
    fields=["-priority", "created_at"],
    name="engine_job_pending_prio_idx",
    condition=Q(state="pending"),
)
OUTBOX_LEASE = models.Index(
    fields=["locked_until"],
    name="outbox_lease_recovery_idx",
    condition=Q(state="publishing", locked_until__isnull=False),
)
OUTBOX_PRIORITY = models.Index(
    fields=["-priority", "created_at"],
    name="outbox_pending_priority_idx",
    condition=Q(state="pending"),
)


def create_indexes(apps, schema_editor):
    if schema_editor.connection.vendor != "postgresql":
        EngineJob = apps.get_model("engine", "EngineJob")
        OutboxEvent = apps.get_model("engine", "OutboxEvent")
        for model, index in (
            (EngineJob, JOB_LEASE),
            (EngineJob, JOB_PRIORITY),
            (OutboxEvent, OUTBOX_LEASE),
            (OutboxEvent, OUTBOX_PRIORITY),
        ):
            schema_editor.add_index(model, index)
        return
    schema_editor.execute(
        "CREATE INDEX CONCURRENTLY IF NOT EXISTS engine_job_lease_recovery_idx "
        "ON engine_enginejob (lease_expires_at) "
        "WHERE state='running' AND lease_expires_at IS NOT NULL"
    )
    schema_editor.execute(
        "CREATE INDEX CONCURRENTLY IF NOT EXISTS engine_job_pending_prio_idx "
        "ON engine_enginejob (priority DESC, created_at ASC) WHERE state='pending'"
    )
    schema_editor.execute(
        "CREATE INDEX CONCURRENTLY IF NOT EXISTS outbox_lease_recovery_idx "
        "ON engine_outboxevent (locked_until) "
        "WHERE state='publishing' AND locked_until IS NOT NULL"
    )
    schema_editor.execute(
        "CREATE INDEX CONCURRENTLY IF NOT EXISTS outbox_pending_priority_idx "
        "ON engine_outboxevent (priority DESC, created_at ASC) WHERE state='pending'"
    )


def drop_indexes(apps, schema_editor):
    if schema_editor.connection.vendor != "postgresql":
        EngineJob = apps.get_model("engine", "EngineJob")
        OutboxEvent = apps.get_model("engine", "OutboxEvent")
        for model, index in (
            (OutboxEvent, OUTBOX_PRIORITY),
            (OutboxEvent, OUTBOX_LEASE),
            (EngineJob, JOB_PRIORITY),
            (EngineJob, JOB_LEASE),
        ):
            schema_editor.remove_index(model, index)
        return
    for name in (
        "outbox_pending_priority_idx",
        "outbox_lease_recovery_idx",
        "engine_job_pending_prio_idx",
        "engine_job_lease_recovery_idx",
    ):
        schema_editor.execute(f'DROP INDEX CONCURRENTLY IF EXISTS "{name}"')


class Migration(migrations.Migration):
    atomic = False
    dependencies = [("engine", "0002_drop_legacy_generation_request")]
    operations = [
        migrations.SeparateDatabaseAndState(
            database_operations=[migrations.RunPython(create_indexes, reverse_code=drop_indexes)],
            state_operations=[
                migrations.AddIndex(model_name="enginejob", index=JOB_LEASE),
                migrations.AddIndex(model_name="enginejob", index=JOB_PRIORITY),
                migrations.AddIndex(model_name="outboxevent", index=OUTBOX_LEASE),
                migrations.AddIndex(model_name="outboxevent", index=OUTBOX_PRIORITY),
            ],
        )
    ]
