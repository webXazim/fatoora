from __future__ import annotations

from django.conf import settings
from django.db import models

from apps.common.models import BaseUUIDModel


class EngineJobState(models.TextChoices):
    PENDING = "pending", "Pending"
    RUNNING = "running", "Running"
    SUCCEEDED = "succeeded", "Succeeded"
    FAILED = "failed", "Failed"
    CANCELLED = "cancelled", "Cancelled"


class OutboxState(models.TextChoices):
    PENDING = "pending", "Pending"
    PUBLISHING = "publishing", "Publishing"
    PUBLISHED = "published", "Published"
    FAILED = "failed", "Failed"


class EngineJob(BaseUUIDModel):
    """Authoritative durable job state shared by Django and the Rust runtime.

    JetStream distributes work, but this row is the source of truth for claim,
    retry, lease, result, and terminal state.  At-least-once broker delivery is
    therefore safe as long as handlers preserve the job's idempotency contract.
    """

    job_type = models.CharField(max_length=120, db_index=True)
    subject = models.CharField(max_length=200)
    schema_version = models.PositiveSmallIntegerField(default=1)
    idempotency_key = models.CharField(max_length=200)
    priority = models.SmallIntegerField(default=0, db_index=True)

    business = models.ForeignKey(
        "documents.BusinessAccount",
        on_delete=models.CASCADE,
        related_name="engine_jobs",
        null=True,
        blank=True,
    )
    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        related_name="engine_jobs",
        null=True,
        blank=True,
    )
    aggregate_type = models.CharField(max_length=80, blank=True)
    aggregate_id = models.CharField(max_length=100, blank=True)

    payload = models.JSONField(default=dict, blank=True)
    result = models.JSONField(default=dict, blank=True)
    state = models.CharField(
        max_length=20,
        choices=EngineJobState.choices,
        default=EngineJobState.PENDING,
        db_index=True,
    )
    available_at = models.DateTimeField(db_index=True)
    attempt_count = models.PositiveIntegerField(default=0)
    max_attempts = models.PositiveSmallIntegerField(default=8)

    lease_owner = models.CharField(max_length=160, blank=True)
    lease_expires_at = models.DateTimeField(null=True, blank=True, db_index=True)
    heartbeat_at = models.DateTimeField(null=True, blank=True)

    dispatch_count = models.PositiveIntegerField(default=0)
    last_dispatched_at = models.DateTimeField(null=True, blank=True, db_index=True)
    started_at = models.DateTimeField(null=True, blank=True)
    finished_at = models.DateTimeField(null=True, blank=True)
    last_error_code = models.CharField(max_length=128, blank=True)
    last_error_message = models.TextField(blank=True)
    metadata = models.JSONField(default=dict, blank=True)

    class Meta:
        ordering = ["-created_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["job_type", "idempotency_key"],
                name="unique_engine_job_idempotency",
            ),
            models.CheckConstraint(
                condition=models.Q(max_attempts__gte=1),
                name="engine_job_max_attempts_gte_1",
            ),
        ]
        indexes = [
            models.Index(fields=["state", "available_at", "priority"], name="engine_job_ready_idx"),
            models.Index(fields=["business", "state", "created_at"], name="engine_job_business_idx"),
            models.Index(fields=["job_type", "state", "created_at"], name="engine_job_type_idx"),
            models.Index(fields=["lease_expires_at"], name="engine_job_lease_recovery_idx", condition=models.Q(state="running", lease_expires_at__isnull=False)),
            models.Index(fields=["-priority", "created_at"], name="engine_job_pending_prio_idx", condition=models.Q(state="pending")),
        ]

    def __str__(self) -> str:
        return f"{self.job_type} / {self.id} / {self.state}"


class EngineJobAttempt(BaseUUIDModel):
    job = models.ForeignKey(EngineJob, on_delete=models.CASCADE, related_name="attempts")
    attempt_number = models.PositiveIntegerField()
    worker_id = models.CharField(max_length=160)
    started_at = models.DateTimeField()
    finished_at = models.DateTimeField(null=True, blank=True)
    outcome = models.CharField(max_length=32, blank=True)
    error_code = models.CharField(max_length=128, blank=True)
    error_message = models.TextField(blank=True)
    metadata = models.JSONField(default=dict, blank=True)

    class Meta:
        ordering = ["-started_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["job", "attempt_number"],
                name="unique_engine_job_attempt_number",
            )
        ]
        indexes = [
            models.Index(fields=["job", "started_at"], name="engine_attempt_job_idx"),
            models.Index(fields=["worker_id", "started_at"], name="engine_attempt_worker_idx"),
        ]

    def __str__(self) -> str:
        return f"{self.job_id} attempt {self.attempt_number}"


class OutboxEvent(BaseUUIDModel):
    """Transactional-outbox row published by the Rust dispatcher.

    A producer inserts the job and outbox event in the same PostgreSQL
    transaction.  The dispatcher leases rows before publishing so multiple
    dispatcher replicas can run safely with SKIP LOCKED semantics.
    """

    job = models.ForeignKey(
        EngineJob,
        on_delete=models.CASCADE,
        related_name="outbox_events",
        null=True,
        blank=True,
    )
    event_type = models.CharField(max_length=120, db_index=True)
    subject = models.CharField(max_length=200, db_index=True)
    schema_version = models.PositiveSmallIntegerField(default=1)
    aggregate_type = models.CharField(max_length=80, blank=True)
    aggregate_id = models.CharField(max_length=100, blank=True)
    payload = models.JSONField(default=dict, blank=True)
    headers = models.JSONField(default=dict, blank=True)
    priority = models.SmallIntegerField(default=0, db_index=True)

    state = models.CharField(
        max_length=20,
        choices=OutboxState.choices,
        default=OutboxState.PENDING,
        db_index=True,
    )
    available_at = models.DateTimeField(db_index=True)
    publish_attempts = models.PositiveIntegerField(default=0)
    max_publish_attempts = models.PositiveSmallIntegerField(default=50)
    locked_by = models.CharField(max_length=160, blank=True)
    locked_until = models.DateTimeField(null=True, blank=True, db_index=True)
    published_at = models.DateTimeField(null=True, blank=True, db_index=True)
    last_error = models.TextField(blank=True)

    class Meta:
        ordering = ["created_at"]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(max_publish_attempts__gte=1),
                name="outbox_max_publish_attempts_gte_1",
            )
        ]
        indexes = [
            models.Index(fields=["state", "available_at", "priority"], name="outbox_ready_idx"),
            models.Index(fields=["job", "state", "created_at"], name="outbox_job_state_idx"),
            models.Index(fields=["locked_until"], name="outbox_lease_recovery_idx", condition=models.Q(state="publishing", locked_until__isnull=False)),
            models.Index(fields=["-priority", "created_at"], name="outbox_pending_priority_idx", condition=models.Q(state="pending")),
        ]

    def __str__(self) -> str:
        return f"{self.event_type} / {self.id} / {self.state}"
