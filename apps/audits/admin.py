from django.contrib import admin

from .models import AuditEvent


@admin.register(AuditEvent)
class AuditEventAdmin(admin.ModelAdmin):
    list_display = ("action", "target_type", "target_id", "actor", "ip_address", "request_id", "created_at")
    list_filter = ("action", "target_type", "created_at")
    search_fields = ("action", "target_type", "target_id", "request_id", "actor__username", "actor__email", "user_agent")
    raw_id_fields = ("actor",)
    readonly_fields = ("id", "actor", "action", "target_type", "target_id", "payload", "request_id", "ip_address", "user_agent", "created_at", "updated_at")
    ordering = ("-created_at",)
    date_hierarchy = "created_at"

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return request.method in {"GET", "HEAD", "OPTIONS"}

    def has_delete_permission(self, request, obj=None):
        return False
