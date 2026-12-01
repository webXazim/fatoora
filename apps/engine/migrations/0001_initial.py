# Generated for Upgrade 04: Rust durable runtime jobs + transactional outbox.
from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion
import uuid


class Migration(migrations.Migration):
    initial = True

    dependencies = [
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
        ("documents", "0015_rename_documents_d_busines_66c2a4_idx_documents_d_busines_e7de11_idx"),
    ]

    operations = [
        migrations.CreateModel(
            name="EngineJob",
            fields=[
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("job_type", models.CharField(db_index=True, max_length=120)),
                ("subject", models.CharField(max_length=200)),
                ("schema_version", models.PositiveSmallIntegerField(default=1)),
                ("idempotency_key", models.CharField(max_length=200)),
                ("priority", models.SmallIntegerField(db_index=True, default=0)),
                ("aggregate_type", models.CharField(blank=True, max_length=80)),
                ("aggregate_id", models.CharField(blank=True, max_length=100)),
                ("payload", models.JSONField(blank=True, default=dict)),
                ("result", models.JSONField(blank=True, default=dict)),
                ("state", models.CharField(choices=[("pending", "Pending"), ("running", "Running"), ("succeeded", "Succeeded"), ("failed", "Failed"), ("cancelled", "Cancelled")], db_index=True, default="pending", max_length=20)),
                ("available_at", models.DateTimeField(db_index=True)),
                ("attempt_count", models.PositiveIntegerField(default=0)),
                ("max_attempts", models.PositiveSmallIntegerField(default=8)),
                ("lease_owner", models.CharField(blank=True, max_length=160)),
                ("lease_expires_at", models.DateTimeField(blank=True, db_index=True, null=True)),
                ("heartbeat_at", models.DateTimeField(blank=True, null=True)),
                ("dispatch_count", models.PositiveIntegerField(default=0)),
                ("last_dispatched_at", models.DateTimeField(blank=True, db_index=True, null=True)),
                ("started_at", models.DateTimeField(blank=True, null=True)),
                ("finished_at", models.DateTimeField(blank=True, null=True)),
                ("last_error_code", models.CharField(blank=True, max_length=128)),
                ("last_error_message", models.TextField(blank=True)),
                ("metadata", models.JSONField(blank=True, default=dict)),
                ("actor", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name="engine_jobs", to=settings.AUTH_USER_MODEL)),
                ("business", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.CASCADE, related_name="engine_jobs", to="documents.businessaccount")),
            ],
            options={"ordering": ["-created_at"]},
        ),
        migrations.CreateModel(
            name="EngineJobAttempt",
            fields=[
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("attempt_number", models.PositiveIntegerField()),
                ("worker_id", models.CharField(max_length=160)),
                ("started_at", models.DateTimeField()),
                ("finished_at", models.DateTimeField(blank=True, null=True)),
                ("outcome", models.CharField(blank=True, max_length=32)),
                ("error_code", models.CharField(blank=True, max_length=128)),
                ("error_message", models.TextField(blank=True)),
                ("metadata", models.JSONField(blank=True, default=dict)),
                ("job", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="attempts", to="engine.enginejob")),
            ],
            options={"ordering": ["-started_at"]},
        ),
        migrations.CreateModel(
            name="OutboxEvent",
            fields=[
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("event_type", models.CharField(db_index=True, max_length=120)),
                ("subject", models.CharField(db_index=True, max_length=200)),
                ("schema_version", models.PositiveSmallIntegerField(default=1)),
                ("aggregate_type", models.CharField(blank=True, max_length=80)),
                ("aggregate_id", models.CharField(blank=True, max_length=100)),
                ("payload", models.JSONField(blank=True, default=dict)),
                ("headers", models.JSONField(blank=True, default=dict)),
                ("priority", models.SmallIntegerField(db_index=True, default=0)),
                ("state", models.CharField(choices=[("pending", "Pending"), ("publishing", "Publishing"), ("published", "Published"), ("failed", "Failed")], db_index=True, default="pending", max_length=20)),
                ("available_at", models.DateTimeField(db_index=True)),
                ("publish_attempts", models.PositiveIntegerField(default=0)),
                ("max_publish_attempts", models.PositiveSmallIntegerField(default=50)),
                ("locked_by", models.CharField(blank=True, max_length=160)),
                ("locked_until", models.DateTimeField(blank=True, db_index=True, null=True)),
                ("published_at", models.DateTimeField(blank=True, db_index=True, null=True)),
                ("last_error", models.TextField(blank=True)),
                ("job", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.CASCADE, related_name="outbox_events", to="engine.enginejob")),
            ],
            options={"ordering": ["created_at"]},
        ),
        migrations.AddConstraint(model_name="enginejob", constraint=models.UniqueConstraint(fields=("job_type", "idempotency_key"), name="unique_engine_job_idempotency")),
        migrations.AddConstraint(model_name="enginejob", constraint=models.CheckConstraint(condition=models.Q(max_attempts__gte=1), name="engine_job_max_attempts_gte_1")),
        migrations.AddIndex(model_name="enginejob", index=models.Index(fields=["state", "available_at", "priority"], name="engine_job_ready_idx")),
        migrations.AddIndex(model_name="enginejob", index=models.Index(fields=["business", "state", "created_at"], name="engine_job_business_idx")),
        migrations.AddIndex(model_name="enginejob", index=models.Index(fields=["job_type", "state", "created_at"], name="engine_job_type_idx")),
        migrations.AddConstraint(model_name="enginejobattempt", constraint=models.UniqueConstraint(fields=("job", "attempt_number"), name="unique_engine_job_attempt_number")),
        migrations.AddIndex(model_name="enginejobattempt", index=models.Index(fields=["job", "started_at"], name="engine_attempt_job_idx")),
        migrations.AddIndex(model_name="enginejobattempt", index=models.Index(fields=["worker_id", "started_at"], name="engine_attempt_worker_idx")),
        migrations.AddConstraint(model_name="outboxevent", constraint=models.CheckConstraint(condition=models.Q(max_publish_attempts__gte=1), name="outbox_max_publish_attempts_gte_1")),
        migrations.AddIndex(model_name="outboxevent", index=models.Index(fields=["state", "available_at", "priority"], name="outbox_ready_idx")),
        migrations.AddIndex(model_name="outboxevent", index=models.Index(fields=["job", "state", "created_at"], name="outbox_job_state_idx")),
    ]
