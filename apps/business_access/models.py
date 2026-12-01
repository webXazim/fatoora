from __future__ import annotations

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.utils import timezone

from apps.common.models import BaseUUIDModel
from apps.documents.models import BusinessAccount


class BusinessAccessModule(models.TextChoices):
    DOCUMENTS = "documents", "ZATCA Phase 1"
    ZATCA = "zatca", "ZATCA Phase 2"


class BusinessMembership(BaseUUIDModel):
    class Status(models.TextChoices):
        ACTIVE = "active", "Active"
        INVITED = "invited", "Invited"
        SUSPENDED = "suspended", "Suspended"
        ARCHIVED = "archived", "Archived"

    business = models.ForeignKey(
        BusinessAccount,
        on_delete=models.CASCADE,
        related_name="business_memberships",
    )
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="business_memberships",
    )
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.ACTIVE)
    invited_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="business_memberships_invited",
    )
    invited_at = models.DateTimeField(null=True, blank=True)
    activated_at = models.DateTimeField(null=True, blank=True)
    suspended_at = models.DateTimeField(null=True, blank=True)
    archived_at = models.DateTimeField(null=True, blank=True)
    notes = models.TextField(blank=True)
    revision = models.PositiveBigIntegerField(default=1)

    class Meta:
        ordering = ["business__name", "user__username"]
        permissions = [
            ("platform_tenant_access", "Can access customer tenants as an authorized platform operator"),
        ]
        constraints = [
            models.UniqueConstraint(fields=["business", "user"], name="business_access_unique_membership"),
        ]
        indexes = [
            models.Index(fields=["business", "status"], name="bizacc_member_biz_status_idx"),
            models.Index(fields=["user", "status"], name="bizacc_member_user_status_idx"),
        ]

    def clean(self):
        if self.business_id and self.user_id and self.business.owner_id == self.user_id:
            raise ValidationError({"user": "The business owner is authoritative and cannot also be a member row."})
        if self.invited_by_id and self.business_id:
            inviter_is_owner = self.business.owner_id == self.invited_by_id
            from .services import has_platform_tenant_access

            inviter_is_platform_operator = has_platform_tenant_access(self.invited_by)
            if not inviter_is_owner and not inviter_is_platform_operator:
                raise ValidationError({"invited_by": "Only the business owner or an authorized platform operator can establish membership."})

    def set_status(self, status: str) -> None:
        now = timezone.now()
        self.status = status
        if status == self.Status.INVITED:
            self.invited_at = self.invited_at or now
        elif status == self.Status.ACTIVE:
            self.activated_at = now
            self.suspended_at = None
            self.archived_at = None
        elif status == self.Status.SUSPENDED:
            self.suspended_at = now
        elif status == self.Status.ARCHIVED:
            self.archived_at = now

    def __str__(self) -> str:
        return f"{self.business} / {self.user} ({self.status})"


class BusinessUserMutationReceipt(BaseUUIDModel):
    business = models.ForeignKey(
        BusinessAccount,
        on_delete=models.CASCADE,
        related_name="business_user_mutation_receipts",
    )
    request_id = models.CharField(max_length=160)
    action = models.CharField(max_length=48)
    request_hash = models.CharField(max_length=64)
    target_user_id = models.PositiveBigIntegerField(null=True, blank=True)
    result = models.JSONField(default=dict, blank=True)

    class Meta:
        ordering = ["-created_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["business", "request_id"],
                name="business_access_unique_user_mutation_request",
            ),
        ]
        indexes = [
            models.Index(fields=["business", "action", "-created_at"], name="bizacc_usrmut_biz_action_idx"),
        ]

    def __str__(self) -> str:
        return f"{self.business_id}:{self.request_id}:{self.action}"


class BusinessPermission(BaseUUIDModel):
    module = models.CharField(max_length=24, choices=BusinessAccessModule.choices)
    code = models.CharField(max_length=120, unique=True)
    label = models.CharField(max_length=160)
    description = models.TextField(blank=True)
    sensitive = models.BooleanField(default=False)
    is_system = models.BooleanField(default=True)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["module", "code"]
        indexes = [models.Index(fields=["module", "is_active"], name="bizacc_perm_module_active_idx")]

    def clean(self):
        if self.code and not self.code.startswith(f"{self.module}."):
            raise ValidationError({"code": f"Permission code must start with '{self.module}.'"})

    def __str__(self) -> str:
        return self.code


class BusinessModuleRole(BaseUUIDModel):
    business = models.ForeignKey(
        BusinessAccount,
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="module_roles",
        help_text="Null for immutable system role templates; set for business-owned custom roles.",
    )
    module = models.CharField(max_length=24, choices=BusinessAccessModule.choices)
    code = models.CharField(max_length=100)
    label = models.CharField(max_length=160)
    description = models.TextField(blank=True)
    is_system = models.BooleanField(default=False)
    is_active = models.BooleanField(default=True)
    revision = models.PositiveBigIntegerField(default=1)
    permissions = models.ManyToManyField(BusinessPermission, through="BusinessRolePermission", related_name="roles")

    class Meta:
        ordering = ["module", "label"]
        constraints = [
            models.UniqueConstraint(
                fields=["module", "code"],
                condition=models.Q(business__isnull=True),
                name="business_access_unique_system_role",
            ),
            models.UniqueConstraint(
                fields=["business", "module", "code"],
                condition=models.Q(business__isnull=False),
                name="business_access_unique_custom_role",
            ),
            models.CheckConstraint(
                condition=(models.Q(is_system=True, business__isnull=True) | models.Q(is_system=False, business__isnull=False)),
                name="business_access_role_system_scope",
            ),
        ]
        indexes = [models.Index(fields=["module", "is_active"], name="bizacc_role_module_active_idx")]

    def clean(self):
        if self.is_system and self.business_id:
            raise ValidationError({"business": "System role templates cannot belong to one business."})
        if not self.is_system and not self.business_id:
            raise ValidationError({"business": "Custom roles must belong to a business."})
        if not self.is_system and self.business_id and self.module and self.code:
            shadow = BusinessModuleRole.objects.filter(
                business__isnull=True, module=self.module, code=self.code, is_system=True
            ).exclude(pk=self.pk).exists()
            if shadow:
                raise ValidationError({"code": "Custom role code cannot shadow a system role code."})

    def __str__(self) -> str:
        owner = "system" if self.business_id is None else str(self.business_id)
        return f"{self.module}:{self.code} ({owner})"


class BusinessAccessPolicy(BaseUUIDModel):
    business = models.OneToOneField(
        BusinessAccount,
        on_delete=models.CASCADE,
        related_name="business_access_policy",
    )
    revision = models.PositiveBigIntegerField(default=1)
    require_mfa_for_privileged_users = models.BooleanField(default=True)

    class Meta:
        ordering = ["business__name"]

    def __str__(self) -> str:
        return f"{self.business_id}:r{self.revision}"


class BusinessRoleMutationReceipt(BaseUUIDModel):
    business = models.ForeignKey(
        BusinessAccount,
        on_delete=models.CASCADE,
        related_name="business_role_mutation_receipts",
    )
    request_id = models.CharField(max_length=160)
    action = models.CharField(max_length=48)
    request_hash = models.CharField(max_length=64)
    target_role_id = models.UUIDField(null=True, blank=True)
    result = models.JSONField(default=dict, blank=True)

    class Meta:
        ordering = ["-created_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["business", "request_id"],
                name="business_access_unique_role_mutation_request",
            ),
        ]
        indexes = [
            models.Index(fields=["business", "action", "-created_at"], name="bizacc_rolemut_biz_action_idx"),
        ]

    def __str__(self) -> str:
        return f"{self.business_id}:{self.request_id}:{self.action}"


class BusinessRolePermission(BaseUUIDModel):
    role = models.ForeignKey(BusinessModuleRole, on_delete=models.CASCADE, related_name="role_permissions")
    permission = models.ForeignKey(BusinessPermission, on_delete=models.PROTECT, related_name="role_permissions")

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["role", "permission"], name="business_access_unique_role_permission"),
        ]

    def clean(self):
        if self.role_id and self.permission_id and self.role.module != self.permission.module:
            raise ValidationError({"permission": "Role and permission must belong to the same module."})


class BusinessModuleAssignment(BaseUUIDModel):
    class PermissionMode(models.TextChoices):
        INHERIT = "inherit", "Inherit role"
        CUSTOM = "custom", "Exact custom permissions"

    membership = models.ForeignKey(BusinessMembership, on_delete=models.CASCADE, related_name="module_assignments")
    module = models.CharField(max_length=24, choices=BusinessAccessModule.choices)
    role = models.ForeignKey(BusinessModuleRole, on_delete=models.PROTECT, related_name="assignments")
    permission_mode = models.CharField(max_length=16, choices=PermissionMode.choices, default=PermissionMode.INHERIT)
    custom_permissions = models.ManyToManyField(
        BusinessPermission,
        through="BusinessAssignmentPermission",
        related_name="custom_assignments",
    )
    revision = models.PositiveBigIntegerField(default=1)

    class Meta:
        ordering = ["membership__business__name", "membership__user__username", "module"]
        constraints = [
            models.UniqueConstraint(fields=["membership", "module"], name="business_access_unique_module_assignment"),
        ]
        indexes = [models.Index(fields=["module", "role"], name="bizacc_assign_module_role_idx")]

    def clean(self):
        if not self.role_id or not self.membership_id:
            return
        if self.role.module != self.module:
            raise ValidationError({"role": "Assigned role must belong to the same module."})
        if not self.role.is_active:
            raise ValidationError({"role": "Inactive roles cannot be assigned."})
        if self.role.business_id and self.role.business_id != self.membership.business_id:
            raise ValidationError({"role": "Custom role must belong to the member's business."})
        if self.membership.status == BusinessMembership.Status.ARCHIVED:
            raise ValidationError({"membership": "Archived memberships cannot receive module assignments."})

    def __str__(self) -> str:
        return f"{self.membership} / {self.module}:{self.role.code}"


class BusinessAssignmentMutationReceipt(BaseUUIDModel):
    business = models.ForeignKey(
        BusinessAccount,
        on_delete=models.CASCADE,
        related_name="business_assignment_mutation_receipts",
    )
    request_id = models.CharField(max_length=160)
    action = models.CharField(max_length=64)
    request_hash = models.CharField(max_length=64)
    target_assignment_id = models.UUIDField(null=True, blank=True)
    target_membership_id = models.UUIDField(null=True, blank=True)
    module = models.CharField(max_length=24, choices=BusinessAccessModule.choices)
    result = models.JSONField(default=dict, blank=True)

    class Meta:
        ordering = ["-created_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["business", "request_id"],
                name="business_access_unique_assignment_mutation_request",
            ),
        ]
        indexes = [
            models.Index(fields=["business", "module", "-created_at"], name="bizacc_asnmut_biz_mod_idx"),
        ]

    def __str__(self) -> str:
        return f"{self.business_id}:{self.request_id}:{self.module}:{self.action}"


class BusinessAssignmentPermission(BaseUUIDModel):
    assignment = models.ForeignKey(BusinessModuleAssignment, on_delete=models.CASCADE, related_name="assignment_permissions")
    permission = models.ForeignKey(BusinessPermission, on_delete=models.PROTECT, related_name="assignment_permissions")

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["assignment", "permission"], name="business_access_unique_assignment_permission"),
        ]

    def clean(self):
        if self.assignment_id and self.permission_id and self.assignment.module != self.permission.module:
            raise ValidationError({"permission": "Custom permission must belong to the assignment module."})


class BusinessScopeGrant(BaseUUIDModel):
    class ScopeKind(models.TextChoices):
        COMPANY = "company", "Company"
        WORKSPACE = "workspace", "Workspace"
        BRANCH = "branch", "Branch"
        EGS_UNIT = "egs-unit", "EGS unit"
        DEPARTMENT = "department", "Department"
        PROJECT = "project", "Project"
        LOCATION = "location", "Location"
        COST_CENTER = "cost-center", "Cost center"
        CUSTOM = "custom", "Custom"

    assignment = models.ForeignKey(BusinessModuleAssignment, on_delete=models.CASCADE, related_name="scope_grants")
    scope_kind = models.CharField(max_length=24, choices=ScopeKind.choices)
    scope_target_id = models.CharField(max_length=120, default="*")
    scope_label = models.CharField(max_length=180)

    class Meta:
        ordering = ["assignment", "scope_kind", "scope_label"]
        constraints = [
            models.UniqueConstraint(
                fields=["assignment", "scope_kind", "scope_target_id"],
                name="business_access_unique_scope_grant",
            ),
        ]
        indexes = [models.Index(fields=["scope_kind", "scope_target_id"], name="bizacc_scope_kind_target_idx")]

    def clean(self):
        target = str(self.scope_target_id or "").strip()
        if not target:
            raise ValidationError({"scope_target_id": "Scope target is required; use '*' for all values."})
        if self.scope_kind == self.ScopeKind.COMPANY and target != "*":
            raise ValidationError({"scope_target_id": "Company scope must use '*' as its target."})

    @property
    def is_broad(self) -> bool:
        return self.scope_kind == self.ScopeKind.COMPANY or self.scope_target_id == "*"

    def __str__(self) -> str:
        return f"{self.assignment} / {self.scope_kind}:{self.scope_target_id}"
