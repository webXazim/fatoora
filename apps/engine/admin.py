from django.contrib import admin

from .models import EngineJob, EngineJobAttempt, OutboxEvent


@admin.register(EngineJob)
class EngineJobAdmin(admin.ModelAdmin):
    list_display = ("id", "job_type", "state", "priority", "attempt_count", "created_at", "finished_at")
    list_filter = ("state", "job_type")
    search_fields = ("id", "idempotency_key", "aggregate_id", "last_error_code", "last_error_message")
    readonly_fields = (
        "id", "created_at", "updated_at", "attempt_count", "lease_owner", "lease_expires_at",
        "heartbeat_at", "dispatch_count", "last_dispatched_at", "started_at", "finished_at",
        "last_error_code", "last_error_message", "result",
    )


@admin.register(EngineJobAttempt)
class EngineJobAttemptAdmin(admin.ModelAdmin):
    list_display = ("job", "attempt_number", "worker_id", "outcome", "started_at", "finished_at")
    list_filter = ("outcome",)
    search_fields = ("job__id", "worker_id", "error_code", "error_message")
    readonly_fields = tuple(field.name for field in EngineJobAttempt._meta.fields)


@admin.register(OutboxEvent)
class OutboxEventAdmin(admin.ModelAdmin):
    list_display = ("id", "event_type", "state", "publish_attempts", "available_at", "published_at")
    list_filter = ("state", "event_type")
    search_fields = ("id", "job__id", "aggregate_id", "last_error")
    readonly_fields = tuple(field.name for field in OutboxEvent._meta.fields)
