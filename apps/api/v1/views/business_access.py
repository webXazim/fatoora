from __future__ import annotations

from django.db import transaction
from django.db.models import Q
from rest_framework import permissions, status, viewsets
from rest_framework.decorators import api_view, permission_classes
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.response import Response

from apps.audits.services import AuditService
from apps.common.product_scope import FATOORA_PRODUCTS
from apps.business_access.models import BusinessMembership, BusinessModuleAssignment, BusinessModuleRole, BusinessPermission
from apps.business_access.services import (
    has_platform_tenant_access,
    module_access_snapshot,
    require_business_owner_or_staff,
    require_module_permission,
    resolve_access_business,
)

from ..serializers_business_access import (
    BusinessMembershipSerializer,
    BusinessModuleAssignmentSerializer,
    BusinessModuleRoleSerializer,
    BusinessPermissionSerializer,
)


def _module_from_request(request, default="zatca"):
    module = str(request.query_params.get("module") or request.data.get("module") or default).strip().lower()
    if module not in FATOORA_PRODUCTS:
        raise ValidationError({"module": "Choose a CS Fatoora access module."})
    return module


def _require_module_access_manager(request, business, module):
    if has_platform_tenant_access(request.user) or business.owner_id == request.user.pk:
        return
    require_module_permission(
        user=request.user,
        business=business,
        module=module,
        permission=f"{module}.users.manage",
     read_only=request.method in ("GET", "HEAD", "OPTIONS"))


class SelectedBusinessMixin:
    permission_classes = [permissions.IsAuthenticated]

    def get_business(self):
        if not hasattr(self, "_selected_business"):
            self._selected_business = resolve_access_business(self.request)
        return self._selected_business

    def get_serializer_context(self):
        context = super().get_serializer_context()
        context["business"] = self.get_business()
        return context


class BusinessMembershipViewSet(SelectedBusinessMixin, viewsets.ModelViewSet):
    queryset = BusinessMembership.objects.none()
    serializer_class = BusinessMembershipSerializer
    http_method_names = ["get", "post", "patch", "head", "options"]

    def get_queryset(self):
        business = self.get_business()
        require_business_owner_or_staff(user=self.request.user, business=business)
        return BusinessMembership.objects.filter(business=business).select_related("user", "business").order_by("user__username")

    def perform_create(self, serializer):
        business = self.get_business()
        require_business_owner_or_staff(user=self.request.user, business=business)
        membership = serializer.save()
        AuditService.log(actor=self.request.user, action="business.membership.created", target_type="BusinessMembership", target_id=membership.id, payload={"business_id": str(business.id), "user_id": membership.user_id, "status": membership.status}, request=self.request)

    def perform_update(self, serializer):
        business = self.get_business()
        require_business_owner_or_staff(user=self.request.user, business=business)
        membership = serializer.save()
        AuditService.log(actor=self.request.user, action="business.membership.updated", target_type="BusinessMembership", target_id=membership.id, payload={"business_id": str(business.id), "user_id": membership.user_id, "status": membership.status}, request=self.request)


class BusinessPermissionViewSet(SelectedBusinessMixin, viewsets.ReadOnlyModelViewSet):
    serializer_class = BusinessPermissionSerializer

    def get_queryset(self):
        business = self.get_business()
        module = _module_from_request(self.request)
        _require_module_access_manager(self.request, business, module)
        return BusinessPermission.objects.filter(module=module, is_active=True).order_by("code")


class BusinessModuleRoleViewSet(SelectedBusinessMixin, viewsets.ModelViewSet):
    serializer_class = BusinessModuleRoleSerializer
    http_method_names = ["get", "post", "patch", "delete", "head", "options"]

    def get_queryset(self):
        business = self.get_business()
        module = _module_from_request(self.request)
        _require_module_access_manager(self.request, business, module)
        return BusinessModuleRole.objects.filter(module=module, is_active=True).filter(Q(business__isnull=True) | Q(business=business)).order_by("is_system", "label")

    def perform_create(self, serializer):
        business = self.get_business()
        module = str(serializer.validated_data.get("module") or "zatca")
        _require_module_access_manager(self.request, business, module)
        role = serializer.save()
        AuditService.log(actor=self.request.user, action="business.module-role.created", target_type="BusinessModuleRole", target_id=role.id, payload={"business_id": str(business.id), "module": role.module, "code": role.code}, request=self.request)

    def perform_update(self, serializer):
        role = self.get_object()
        if role.is_system:
            raise PermissionDenied("System role templates are immutable.")
        business = self.get_business()
        _require_module_access_manager(self.request, business, role.module)
        role = serializer.save()
        AuditService.log(actor=self.request.user, action="business.module-role.updated", target_type="BusinessModuleRole", target_id=role.id, payload={"business_id": str(business.id), "module": role.module, "code": role.code}, request=self.request)

    def perform_destroy(self, instance):
        if instance.is_system:
            raise PermissionDenied("System role templates are immutable.")
        business = self.get_business()
        _require_module_access_manager(self.request, business, instance.module)
        if instance.assignments.exists():
            raise PermissionDenied("Assigned roles cannot be deleted; reassign users first.")
        role_id = instance.id
        module = instance.module
        code = instance.code
        instance.is_active = False
        instance.revision += 1
        instance.save(update_fields=["is_active", "revision", "updated_at"])
        AuditService.log(actor=self.request.user, action="business.module-role.archived", target_type="BusinessModuleRole", target_id=role_id, payload={"business_id": str(business.id), "module": module, "code": code, "revision": instance.revision}, request=self.request)


class BusinessModuleAssignmentViewSet(SelectedBusinessMixin, viewsets.ModelViewSet):
    serializer_class = BusinessModuleAssignmentSerializer
    http_method_names = ["get", "post", "patch", "delete", "head", "options"]

    def get_queryset(self):
        business = self.get_business()
        module = _module_from_request(self.request)
        _require_module_access_manager(self.request, business, module)
        return (
            BusinessModuleAssignment.objects.filter(membership__business=business, module=module)
            .select_related("membership", "membership__user", "role")
            .prefetch_related("scope_grants", "custom_permissions", "role__permissions")
            .order_by("membership__user__username")
        )

    @transaction.atomic
    def perform_create(self, serializer):
        business = self.get_business()
        module = str(serializer.validated_data.get("module") or "zatca")
        _require_module_access_manager(self.request, business, module)
        assignment = serializer.save()
        AuditService.log(actor=self.request.user, action="business.module-assignment.created", target_type="BusinessModuleAssignment", target_id=assignment.id, payload={"business_id": str(business.id), "membership_id": str(assignment.membership_id), "module": assignment.module, "role": assignment.role.code}, request=self.request)

    @transaction.atomic
    def perform_update(self, serializer):
        assignment = self.get_object()
        business = self.get_business()
        _require_module_access_manager(self.request, business, assignment.module)
        assignment = serializer.save()
        AuditService.log(actor=self.request.user, action="business.module-assignment.updated", target_type="BusinessModuleAssignment", target_id=assignment.id, payload={"business_id": str(business.id), "membership_id": str(assignment.membership_id), "module": assignment.module, "role": assignment.role.code}, request=self.request)

    @transaction.atomic
    def perform_destroy(self, instance):
        business = self.get_business()
        _require_module_access_manager(self.request, business, instance.module)
        assignment_id = instance.id
        module = instance.module
        membership_id = instance.membership_id
        instance.delete()
        AuditService.log(actor=self.request.user, action="business.module-assignment.removed", target_type="BusinessModuleAssignment", target_id=assignment_id, payload={"business_id": str(business.id), "membership_id": str(membership_id), "module": module}, request=self.request)


@api_view(["GET"])
@permission_classes([permissions.IsAuthenticated])
def current_module_access(request):
    business = resolve_access_business(request)
    module = _module_from_request(request)
    snapshot = module_access_snapshot(user=request.user, business=business, module=module, read_only=request.method in ("GET", "HEAD", "OPTIONS"))
    if snapshot is None:
        return Response({"detail": f"No active {module} assignment exists for this business.", "code": "module_access_denied"}, status=status.HTTP_403_FORBIDDEN)
    return Response(
        {
            "business": {"id": str(business.id), "name": business.name, "slug": business.slug},
            "module": module,
            "membership_id": snapshot.membership_id,
            "role_id": snapshot.role_code,
            "permissions": list(snapshot.permissions),
            "scopes": list(snapshot.scopes),
            "broad_scope": snapshot.broad_scope,
        }
    )
