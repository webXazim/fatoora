from rest_framework import permissions


class TemplateWritePermission(permissions.BasePermission):
    """
    Read access: any authenticated user.
    Write access: staff/superuser or explicit permission.
    """

    message = "You do not have permission to manage templates."

    def has_permission(self, request, view):
        if request.method in permissions.SAFE_METHODS:
            return bool(request.user and request.user.is_authenticated)

        user = request.user
        if not user or not user.is_authenticated:
            return False

        if user.is_superuser or user.is_staff:
            return True

        return bool(
            user.has_perm("templates.add_template")
            or user.has_perm("templates.change_template")
            or user.has_perm("templates.delete_template")
            or user.has_perm("templates.manage_templates")
        )

    def has_object_permission(self, request, view, obj):
        return self.has_permission(request, view)
