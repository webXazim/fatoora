from __future__ import annotations

from django.contrib.auth import get_user_model
from django.db import transaction
from drf_spectacular.utils import extend_schema_field
from rest_framework import serializers

from apps.common.product_scope import FATOORA_PRODUCTS

from apps.business_access.models import (
    BusinessAssignmentPermission,
    BusinessMembership,
    BusinessModuleAssignment,
    BusinessModuleRole,
    BusinessPermission,
    BusinessRolePermission,
    BusinessScopeGrant,
)
from apps.business_access.services import validate_scope_grants

User = get_user_model()


class BusinessUserSummarySerializer(serializers.ModelSerializer):
    name = serializers.CharField(source="full_name", read_only=True)
    phone = serializers.CharField(source="phone_number", read_only=True)
    mfa_enabled = serializers.BooleanField(source="two_factor_enabled", read_only=True)

    class Meta:
        model = User
        fields = ("id", "name", "username", "email", "phone", "job_title", "mfa_enabled", "is_active")
        read_only_fields = fields


class BusinessMembershipSerializer(serializers.ModelSerializer):
    user = BusinessUserSummarySerializer(read_only=True)
    user_id = serializers.PrimaryKeyRelatedField(source="user", queryset=User.objects.all(), write_only=True)
    business_id = serializers.UUIDField(source="business.id", read_only=True)

    class Meta:
        model = BusinessMembership
        fields = (
            "id",
            "business_id",
            "user",
            "user_id",
            "status",
            "notes",
            "revision",
            "invited_at",
            "activated_at",
            "suspended_at",
            "archived_at",
            "created_at",
            "updated_at",
        )
        read_only_fields = (
            "id",
            "business_id",
            "user",
            "revision",
            "invited_at",
            "activated_at",
            "suspended_at",
            "archived_at",
            "created_at",
            "updated_at",
        )

    def validate_user_id(self, user):
        business = self.context["business"]
        if business.owner_id == user.pk:
            raise serializers.ValidationError("The business owner does not require a membership row.")
        if self.instance is not None and self.instance.user_id != user.pk:
            raise serializers.ValidationError("Membership identity is immutable; archive the old membership and create a new one.")
        return user

    def create(self, validated_data):
        business = self.context["business"]
        actor = self.context["request"].user
        status = validated_data.get("status", BusinessMembership.Status.ACTIVE)
        membership = BusinessMembership(
            business=business,
            user=validated_data["user"],
            notes=validated_data.get("notes", ""),
            invited_by=actor,
        )
        membership.set_status(status)
        membership.full_clean()
        membership.save()
        return membership

    def update(self, instance, validated_data):
        status = validated_data.get("status", instance.status)
        instance.notes = validated_data.get("notes", instance.notes)
        if status != instance.status:
            instance.set_status(status)
        instance.revision += 1
        instance.full_clean()
        instance.save()
        return instance


class BusinessPermissionSerializer(serializers.ModelSerializer):
    class Meta:
        model = BusinessPermission
        fields = ("id", "module", "code", "label", "description", "sensitive", "is_system", "is_active")
        read_only_fields = fields


class BusinessModuleRoleSerializer(serializers.ModelSerializer):
    permission_codes = serializers.ListField(child=serializers.CharField(max_length=120), write_only=True, required=False)
    permissions = serializers.SerializerMethodField()

    class Meta:
        model = BusinessModuleRole
        fields = (
            "id",
            "business",
            "module",
            "code",
            "label",
            "description",
            "is_system",
            "is_active",
            "permission_codes",
            "permissions",
            "created_at",
            "revision",
            "updated_at",
        )
        read_only_fields = ("id", "business", "is_system", "permissions", "revision", "created_at", "updated_at")

    def get_permissions(self, obj: BusinessModuleRole) -> list[str]:
        return list(obj.permissions.filter(is_active=True).order_by("code").values_list("code", flat=True))

    def validate(self, attrs):
        business = self.context["business"]
        module = attrs.get("module", getattr(self.instance, "module", None))
        if module not in FATOORA_PRODUCTS:
            raise serializers.ValidationError({"module": "Choose a CS Fatoora access module."})
        codes = attrs.get("permission_codes")
        if self.instance and self.instance.is_system:
            raise serializers.ValidationError("System role templates are immutable through the business API.")
        if self.instance and module != self.instance.module:
            raise serializers.ValidationError({"module": "Role module is immutable."})
        code = attrs.get("code", getattr(self.instance, "code", ""))
        if self.instance and code != self.instance.code:
            raise serializers.ValidationError({"code": "Role code is immutable; change its label instead."})
        if self.instance is None and BusinessModuleRole.objects.filter(module=module, code=code, business__isnull=True).exists():
            raise serializers.ValidationError({"code": "Custom role code cannot shadow a system role code."})
        if codes is not None:
            available = set(BusinessPermission.objects.filter(module=module, code__in=codes, is_active=True).values_list("code", flat=True))
            missing = sorted(set(codes) - available)
            if missing:
                raise serializers.ValidationError({"permission_codes": f"Unknown or cross-module permissions: {', '.join(missing)}"})
        attrs["business"] = business
        attrs["is_system"] = False
        return attrs

    def _sync_permissions(self, role, codes):
        if codes is None:
            return
        permission_map = {p.code: p for p in BusinessPermission.objects.filter(module=role.module, code__in=codes, is_active=True)}
        BusinessRolePermission.objects.filter(role=role).exclude(permission__code__in=codes).delete()
        for code in codes:
            BusinessRolePermission.objects.get_or_create(role=role, permission=permission_map[code])

    @transaction.atomic
    def create(self, validated_data):
        codes = validated_data.pop("permission_codes", [])
        role = super().create(validated_data)
        self._sync_permissions(role, codes)
        return role

    @transaction.atomic
    def update(self, instance, validated_data):
        codes = validated_data.pop("permission_codes", None)
        role = super().update(instance, validated_data)
        role.revision += 1
        role.save(update_fields=["revision", "updated_at"])
        self._sync_permissions(role, codes)
        return role


class ScopeGrantInputSerializer(serializers.Serializer):
    scope_kind = serializers.ChoiceField(choices=BusinessScopeGrant.ScopeKind.choices)
    scope_target_id = serializers.CharField(max_length=120)
    scope_label = serializers.CharField(max_length=180)


class ScopeGrantSerializer(ScopeGrantInputSerializer):
    id = serializers.UUIDField(read_only=True)


class BusinessModuleAssignmentSerializer(serializers.ModelSerializer):
    membership_id = serializers.PrimaryKeyRelatedField(source="membership", queryset=BusinessMembership.objects.all())
    role_id = serializers.PrimaryKeyRelatedField(source="role", queryset=BusinessModuleRole.objects.all())
    role_code = serializers.CharField(source="role.code", read_only=True)
    custom_permission_codes = serializers.ListField(child=serializers.CharField(max_length=120), write_only=True, required=False)
    permissions = serializers.SerializerMethodField()
    scopes = ScopeGrantInputSerializer(many=True, write_only=True, required=False)
    scope_grants = serializers.SerializerMethodField()

    class Meta:
        model = BusinessModuleAssignment
        fields = (
            "id",
            "membership_id",
            "module",
            "role_id",
            "role_code",
            "permission_mode",
            "custom_permission_codes",
            "permissions",
            "scopes",
            "scope_grants",
            "revision",
            "created_at",
            "updated_at",
        )
        read_only_fields = ("id", "role_code", "permissions", "scope_grants", "revision", "created_at", "updated_at")

    def get_permissions(self, obj: BusinessModuleAssignment) -> list[str]:
        if obj.permission_mode == BusinessModuleAssignment.PermissionMode.CUSTOM:
            queryset = obj.custom_permissions.filter(is_active=True)
        else:
            queryset = obj.role.permissions.filter(is_active=True)
        return list(queryset.order_by("code").values_list("code", flat=True))

    @extend_schema_field(ScopeGrantSerializer(many=True))
    def get_scope_grants(self, obj):
        return [
            {"id": str(grant.id), "scope_kind": grant.scope_kind, "scope_target_id": grant.scope_target_id, "scope_label": grant.scope_label}
            for grant in obj.scope_grants.all().order_by("scope_kind", "scope_label")
        ]

    def validate(self, attrs):
        business = self.context["business"]
        membership = attrs.get("membership", getattr(self.instance, "membership", None))
        module = attrs.get("module", getattr(self.instance, "module", None))
        if module not in FATOORA_PRODUCTS:
            raise serializers.ValidationError({"module": "Choose a CS Fatoora access module."})
        role = attrs.get("role", getattr(self.instance, "role", None))
        mode = attrs.get("permission_mode", getattr(self.instance, "permission_mode", BusinessModuleAssignment.PermissionMode.INHERIT))
        codes = attrs.get("custom_permission_codes")
        scopes = attrs.get("scopes")

        if membership is None or membership.business_id != business.id:
            raise serializers.ValidationError({"membership_id": "Membership must belong to the selected business."})
        if self.instance and membership.id != self.instance.membership_id:
            raise serializers.ValidationError({"membership_id": "Assignment membership is immutable."})
        if self.instance and module != self.instance.module:
            raise serializers.ValidationError({"module": "Assignment module is immutable."})
        if membership.status == BusinessMembership.Status.ARCHIVED:
            raise serializers.ValidationError({"membership_id": "Archived memberships cannot receive module assignments."})
        if role is None or role.module != module:
            raise serializers.ValidationError({"role_id": "Role must belong to the assignment module."})
        if role.business_id and role.business_id != business.id:
            raise serializers.ValidationError({"role_id": "Custom role belongs to another business."})
        if mode == BusinessModuleAssignment.PermissionMode.CUSTOM and codes is None and self.instance is None:
            raise serializers.ValidationError({"custom_permission_codes": "Exact custom permissions are required in custom mode."})
        if codes is not None:
            available = set(BusinessPermission.objects.filter(module=module, code__in=codes, is_active=True).values_list("code", flat=True))
            missing = sorted(set(codes) - available)
            if missing:
                raise serializers.ValidationError({"custom_permission_codes": f"Unknown or cross-module permissions: {', '.join(missing)}"})
        if scopes is not None:
            validate_scope_grants(assignment=self.instance or BusinessModuleAssignment(membership=membership, module=module, role=role), scopes=scopes)
        elif self.instance is None:
            raise serializers.ValidationError({"scopes": "At least one access scope is required."})
        return attrs

    def _sync_permissions(self, assignment, codes):
        if codes is None:
            return
        permissions = {p.code: p for p in BusinessPermission.objects.filter(module=assignment.module, code__in=codes, is_active=True)}
        BusinessAssignmentPermission.objects.filter(assignment=assignment).exclude(permission__code__in=codes).delete()
        for code in codes:
            BusinessAssignmentPermission.objects.get_or_create(assignment=assignment, permission=permissions[code])

    def _sync_scopes(self, assignment, scopes):
        if scopes is None:
            return
        wanted = {(scope["scope_kind"], scope["scope_target_id"]): scope for scope in scopes}
        assignment.scope_grants.exclude(
            id__in=[
                grant.id for grant in assignment.scope_grants.all()
                if (grant.scope_kind, grant.scope_target_id) in wanted
            ]
        ).delete()
        existing = {(grant.scope_kind, grant.scope_target_id): grant for grant in assignment.scope_grants.all()}
        for key, scope in wanted.items():
            grant = existing.get(key)
            if grant:
                if grant.scope_label != scope["scope_label"]:
                    grant.scope_label = scope["scope_label"]
                    grant.full_clean()
                    grant.save(update_fields=["scope_label", "updated_at"])
            else:
                grant = BusinessScopeGrant(assignment=assignment, **scope)
                grant.full_clean()
                grant.save()

    @transaction.atomic
    def create(self, validated_data):
        codes = validated_data.pop("custom_permission_codes", [])
        scopes = validated_data.pop("scopes")
        assignment = BusinessModuleAssignment(**validated_data)
        assignment.full_clean()
        assignment.save()
        self._sync_permissions(assignment, codes)
        self._sync_scopes(assignment, scopes)
        return assignment

    @transaction.atomic
    def update(self, instance, validated_data):
        codes = validated_data.pop("custom_permission_codes", None)
        scopes = validated_data.pop("scopes", None)
        for attr, value in validated_data.items():
            setattr(instance, attr, value)
        instance.revision += 1
        instance.full_clean()
        instance.save()
        self._sync_permissions(instance, codes)
        self._sync_scopes(instance, scopes)
        if instance.permission_mode == BusinessModuleAssignment.PermissionMode.INHERIT:
            instance.assignment_permissions.all().delete()
        return instance
