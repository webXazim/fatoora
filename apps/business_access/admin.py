from django.contrib import admin

from .models import (
    BusinessAssignmentMutationReceipt,
    BusinessAssignmentPermission,
    BusinessMembership,
    BusinessModuleAssignment,
    BusinessModuleRole,
    BusinessPermission,
    BusinessRolePermission,
    BusinessScopeGrant,
)


class RolePermissionInline(admin.TabularInline):
    model = BusinessRolePermission
    extra = 0
    raw_id_fields = ("permission",)


class ScopeGrantInline(admin.TabularInline):
    model = BusinessScopeGrant
    extra = 0


class AssignmentPermissionInline(admin.TabularInline):
    model = BusinessAssignmentPermission
    extra = 0
    raw_id_fields = ("permission",)


@admin.register(BusinessMembership)
class BusinessMembershipAdmin(admin.ModelAdmin):
    list_display = ("business", "user", "status", "activated_at", "updated_at")
    list_filter = ("status",)
    search_fields = ("business__name", "user__username", "user__email")
    raw_id_fields = ("business", "user", "invited_by")
    readonly_fields = ("id", "created_at", "updated_at")

    def has_delete_permission(self, request, obj=None):
        # Preserve membership history; archive instead.
        return False


@admin.register(BusinessPermission)
class BusinessPermissionAdmin(admin.ModelAdmin):
    list_display = ("code", "module", "sensitive", "is_system", "is_active")
    list_filter = ("module", "sensitive", "is_system", "is_active")
    search_fields = ("code", "label", "description")
    readonly_fields = ("id", "created_at", "updated_at")

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        if obj and obj.is_system:
            return False
        return super().has_change_permission(request, obj)

    def has_delete_permission(self, request, obj=None):
        return bool(obj and not obj.is_system and super().has_delete_permission(request, obj))


@admin.register(BusinessModuleRole)
class BusinessModuleRoleAdmin(admin.ModelAdmin):
    list_display = ("code", "module", "business", "is_system", "is_active")
    list_filter = ("module", "is_system", "is_active")
    search_fields = ("code", "label", "business__name")
    raw_id_fields = ("business",)
    readonly_fields = ("id", "is_system", "created_at", "updated_at")
    inlines = (RolePermissionInline,)

    def has_change_permission(self, request, obj=None):
        if obj and obj.is_system:
            return False
        return super().has_change_permission(request, obj)

    def has_delete_permission(self, request, obj=None):
        return bool(obj and not obj.is_system and super().has_delete_permission(request, obj))


@admin.register(BusinessModuleAssignment)
class BusinessModuleAssignmentAdmin(admin.ModelAdmin):
    list_display = ("membership", "module", "role", "permission_mode", "updated_at")
    list_filter = ("module", "permission_mode")
    search_fields = ("membership__business__name", "membership__user__username", "role__code")
    raw_id_fields = ("membership", "role")
    readonly_fields = ("id", "created_at", "updated_at")
    inlines = (ScopeGrantInline, AssignmentPermissionInline)


@admin.register(BusinessScopeGrant)
class BusinessScopeGrantAdmin(admin.ModelAdmin):
    list_display = ("assignment", "scope_kind", "scope_target_id", "scope_label")
    list_filter = ("scope_kind",)
    search_fields = ("scope_target_id", "scope_label", "assignment__membership__business__name")
    raw_id_fields = ("assignment",)


@admin.register(BusinessAssignmentMutationReceipt)
class BusinessAssignmentMutationReceiptAdmin(admin.ModelAdmin):
    list_display = ("business", "module", "action", "request_id", "target_membership_id", "created_at")
    list_filter = ("module", "action")
    search_fields = ("business__name", "request_id")
    raw_id_fields = ("business",)
    readonly_fields = ("id", "business", "request_id", "action", "request_hash", "target_assignment_id", "target_membership_id", "module", "result", "created_at", "updated_at")

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False
