from django.contrib import admin

from apps.common.admin import RuntimeEvidenceAdminMixin

from .models import (
    ZatcaDocumentRecord,
    ZatcaCredentialLifecycleEvent,
    ZatcaEGSSequence,
    ZatcaIntegrationProfile,
    ZatcaIssuingBranch,
    ZatcaOrchestrationRun,
    ZatcaPhase2RuntimeControl,
    ZatcaProductionCutoverApproval,
    ZatcaReportingJob,
    ZatcaSubmissionAttempt,
    ZatcaTransportExchange,
)


@admin.action(description="Activate selected ZATCA profiles")
def activate_profiles(modeladmin, request, queryset):
    queryset.update(is_active=True)


@admin.action(description="Deactivate selected ZATCA profiles")
def deactivate_profiles(modeladmin, request, queryset):
    queryset.update(is_active=False)


@admin.action(description="Enable Phase 2")
def enable_phase2(modeladmin, request, queryset):
    queryset.update(phase2_enabled=True)


@admin.action(description="Disable Phase 2")
def disable_phase2(modeladmin, request, queryset):
    queryset.update(phase2_enabled=False, allow_live_transport=False)


@admin.action(description="Switch selected runtime to development")
def switch_runtime_to_development(modeladmin, request, queryset):
    queryset.update(runtime_mode="development", allow_live_transport=False)


@admin.action(description="Switch selected runtime to production")
def switch_runtime_to_production(modeladmin, request, queryset):
    queryset.update(runtime_mode="production")


@admin.action(description="Allow production live transport")
def allow_production_live_transport(modeladmin, request, queryset):
    queryset.filter(phase2_enabled=True, runtime_mode="production").update(allow_live_transport=True)


@admin.action(description="Switch to production live runtime")
def switch_to_production_live_runtime(modeladmin, request, queryset):
    queryset.update(
        phase2_enabled=True,
        runtime_mode="production",
        allow_live_transport=True,
        require_sdk_validation=True,
    )


@admin.register(ZatcaDocumentRecord)
class ZatcaDocumentRecordAdmin(RuntimeEvidenceAdminMixin, admin.ModelAdmin):
    list_display = (
        "document",
        "business",
        "invoice_kind",
        "invoice_profile",
        "phase_level",
        "compliance_status",
        "invoice_counter_value",
        "is_immutable",
        "validated_at",
        "updated_at",
    )
    list_filter = ("invoice_kind", "invoice_profile", "phase_level", "compliance_status", "is_immutable", "validated_at", "created_at")
    search_fields = (
        "document__document_number",
        "document__title",
        "business__name",
        "payload_hash",
        "xml_hash",
        "last_submission_reference",
        "last_compliance_message",
    )
    raw_id_fields = ("business", "document")
    readonly_fields = ("id", "created_at", "updated_at", "locked_at")
    ordering = ("-updated_at", "-created_at")




@admin.register(ZatcaIssuingBranch)
class ZatcaIssuingBranchAdmin(admin.ModelAdmin):
    list_display = ("business", "code", "name", "status", "is_default", "revision", "updated_at")
    list_filter = ("status", "is_default", "country_code")
    search_fields = ("business__name", "code", "name", "city", "seller_id")
    raw_id_fields = ("business",)
    readonly_fields = ("id", "revision", "retired_at", "created_at", "updated_at")
    ordering = ("business", "-is_default", "name")

@admin.register(ZatcaIntegrationProfile)
class ZatcaIntegrationProfileAdmin(admin.ModelAdmin):
    list_display = (
        "business",
        "environment",
        "transport_mode",
        "onboarding_status",
        "phase2_enabled",
        "is_active",
        "certificate_expires_at",
        "updated_at",
    )
    list_filter = ("environment", "transport_mode", "onboarding_status", "phase2_enabled", "is_active", "created_at")
    search_fields = (
        "business__name",
        "solution_name",
        "device_id",
        "csid_reference",
        "production_csid_reference",
        "certificate_serial_number",
        "last_error",
    )
    raw_id_fields = ("business", "issuing_branch")
    readonly_fields = ("id", "created_at", "updated_at")
    ordering = ("-is_active", "-updated_at")
    actions = (activate_profiles, deactivate_profiles)


@admin.register(ZatcaCredentialLifecycleEvent)
class ZatcaCredentialLifecycleEventAdmin(admin.ModelAdmin):
    list_display = ("business", "profile", "action", "generation", "status", "device_id_snapshot", "certificate_expires_at", "created_at")
    list_filter = ("action", "status", "created_at")
    search_fields = ("business__name", "profile__device_id", "request_reference", "credential_fingerprint", "certificate_serial_number")
    raw_id_fields = ("business", "profile", "actor")
    readonly_fields = tuple(field.name for field in ZatcaCredentialLifecycleEvent._meta.fields)
    ordering = ("-created_at",)

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(ZatcaPhase2RuntimeControl)
class ZatcaPhase2RuntimeControlAdmin(admin.ModelAdmin):
    list_display = (
        "name",
        "phase2_enabled",
        "runtime_mode",
        "allow_live_transport",
        "require_sdk_validation",
        "is_active",
        "updated_at",
    )
    list_filter = ("phase2_enabled", "runtime_mode", "allow_live_transport", "require_sdk_validation", "is_active")
    search_fields = ("name", "notes")
    readonly_fields = ("id", "active_slot", "created_at", "updated_at")
    ordering = ("-is_active", "-updated_at")
    actions = (
        enable_phase2,
        disable_phase2,
        switch_runtime_to_development,
        switch_runtime_to_production,
        allow_production_live_transport,
        switch_to_production_live_runtime,
    )
    fieldsets = (
        (None, {
            "fields": ("name", "is_active", "phase2_enabled", "runtime_mode", "notes"),
        }),
        ("Production controls", {
            "fields": ("allow_live_transport", "require_sdk_validation"),
            "description": (
                "Production live transport should only be enabled after real taxpayer "
                "onboarding, production CSID/certificate/private-key references, and SDK "
                "validation are complete."
            ),
        }),
        ("Audit", {
            "fields": ("id", "active_slot", "created_at", "updated_at"),
        }),
    )


@admin.register(ZatcaSubmissionAttempt)
class ZatcaSubmissionAttemptAdmin(RuntimeEvidenceAdminMixin, admin.ModelAdmin):
    list_display = ("record", "business", "action", "status", "transport_executor", "http_status_code", "retry_count", "submitted_at", "completed_at")
    list_filter = ("action", "status", "http_status_code", "submitted_at", "completed_at", "created_at")
    search_fields = (
        "record__document__document_number",
        "business__name",
        "external_reference",
        "request_hash",
        "response_hash",
        "error_message",
        "created_by__username",
        "created_by__email",
    )
    raw_id_fields = ("business", "record", "created_by")
    readonly_fields = ("id", "created_at", "updated_at")
    ordering = ("-created_at",)


@admin.register(ZatcaEGSSequence)
class ZatcaEGSSequenceAdmin(RuntimeEvidenceAdminMixin, admin.ModelAdmin):
    list_display = (
        "business", "profile", "latest_invoice_counter_value",
        "reservation_record", "reservation_expires_at",
        "latest_generated_at", "is_active", "updated_at",
    )
    list_filter = ("is_active", "reservation_expires_at", "latest_generated_at", "created_at")
    search_fields = ("business__name", "profile__device_id", "latest_invoice_hash", "reservation_owner")
    raw_id_fields = ("business", "profile", "latest_record", "reservation_record", "reservation_previous_record")
    readonly_fields = (
        "id", "reservation_id", "reservation_started_at", "reservation_expires_at",
        "reservation_heartbeat_at", "created_at", "updated_at",
    )
    ordering = ("business", "profile")


@admin.register(ZatcaReportingJob)
class ZatcaReportingJobAdmin(RuntimeEvidenceAdminMixin, admin.ModelAdmin):
    list_display = ("record", "business", "status", "first_due_at", "next_attempt_at", "attempt_count", "updated_at")
    list_filter = ("status", "first_due_at", "next_attempt_at", "created_at")
    search_fields = ("record__document__document_number", "business__name", "last_error")
    raw_id_fields = ("business", "record", "last_attempt")
    readonly_fields = ("id", "created_at", "updated_at")
    ordering = ("first_due_at", "-created_at")


@admin.register(ZatcaProductionCutoverApproval)
class ZatcaProductionCutoverApprovalAdmin(RuntimeEvidenceAdminMixin, admin.ModelAdmin):
    list_display = (
        "business",
        "profile",
        "status",
        "approval_code",
        "approved_at",
        "revoked_at",
        "updated_at",
    )
    list_filter = ("status", "approved_at", "revoked_at", "created_at")
    search_fields = (
        "business__name",
        "profile__device_id",
        "profile__solution_name",
        "approval_code",
        "notes",
        "revocation_reason",
    )
    raw_id_fields = ("business", "profile", "approved_by", "revoked_by")
    readonly_fields = ("id", "active_slot", "created_at", "updated_at")
    ordering = ("-approved_at", "-created_at")


@admin.register(ZatcaTransportExchange)
class ZatcaTransportExchangeAdmin(RuntimeEvidenceAdminMixin, admin.ModelAdmin):
    list_display = ("submission_attempt", "engine_attempt_number", "environment", "action", "state", "http_status_code", "retryable", "started_at", "completed_at")
    list_filter = ("environment", "action", "state", "retryable", "remote_severity")
    search_fields = ("submission_attempt__id", "engine_job__id", "external_reference", "remote_status", "remote_error_code", "remote_message")
    raw_id_fields = ("submission_attempt", "engine_job")
    readonly_fields = ("id", "created_at", "updated_at")
    ordering = ("-started_at", "-created_at")


@admin.register(ZatcaOrchestrationRun)
class ZatcaOrchestrationRunAdmin(RuntimeEvidenceAdminMixin, admin.ModelAdmin):
    list_display = (
        "record", "business", "profile", "state", "reserved_invoice_counter_value",
        "transport_attempt", "started_at", "completed_at", "updated_at",
    )
    list_filter = ("state", "started_at", "completed_at", "created_at")
    search_fields = (
        "record__document__document_number", "business__name", "profile__device_id",
        "engine_job__id", "reservation_id", "last_error_code", "last_error_message",
    )
    raw_id_fields = ("business", "record", "profile", "snapshot", "engine_job", "transport_attempt")
    readonly_fields = (
        "id", "reservation_id", "reserved_invoice_counter_value",
        "reserved_previous_invoice_hash", "created_at", "updated_at",
    )
    ordering = ("-created_at",)
