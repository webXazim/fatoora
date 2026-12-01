from __future__ import annotations

from dataclasses import dataclass, replace

from django.db.models import Q
from rest_framework.exceptions import PermissionDenied, ValidationError

from apps.documents.models import BusinessAccount

from .models import (
    BusinessMembership,
    BusinessModuleAssignment,
    BusinessPermission,
    BusinessScopeGrant,
)

CURRENT_BUSINESS_HEADER = "X-Business-ID"

PLATFORM_TENANT_ACCESS_PERMISSION = "business_access.platform_tenant_access"


def has_platform_tenant_access(user) -> bool:
    """Return whether a platform identity may deliberately cross customer-tenant boundaries.

    Superusers retain break-glass authority. Ordinary Django staff do *not* gain
    tenant visibility merely from ``is_staff``; they must also hold the explicit
    Business Access permission created by Upgrade 98.
    """
    if not getattr(user, "is_authenticated", False):
        return False
    if getattr(user, "is_superuser", False):
        return True
    return bool(
        getattr(user, "is_staff", False)
        and user.has_perm(PLATFORM_TENANT_ACCESS_PERMISSION)
    )


def _natural_businesses_for_user(user):
    if not getattr(user, "is_authenticated", False):
        return BusinessAccount.objects.none()
    return (
        BusinessAccount.objects.filter(
            Q(owner=user)
            | Q(
                business_memberships__user=user,
                business_memberships__status=BusinessMembership.Status.ACTIVE,
            ),
            is_active=True,
        )
        .distinct()
        .order_by("name", "created_at", "pk")
    )


def _audit_platform_tenant_access(*, request, business: BusinessAccount) -> None:
    user = getattr(request, "user", None)
    if not user or not has_platform_tenant_access(user):
        return
    if _natural_businesses_for_user(user).filter(pk=business.pk).exists():
        return
    from apps.audits.services import AuditService

    AuditService.log(
        actor=user,
        action="security.platform_tenant_access",
        target_type="BusinessAccount",
        target_id=business.pk,
        payload={
            "business_id": str(business.pk),
            "source": "business_access.resolve_access_business",
            "explicit_header": bool(str(request.headers.get(CURRENT_BUSINESS_HEADER) or "").strip()),
        },
        request=request,
    )


@dataclass(frozen=True)
class ModuleAccessSnapshot:
    business: BusinessAccount
    module: str
    role_code: str
    permissions: tuple[str, ...]
    scopes: tuple[dict[str, str], ...]
    membership_id: str | None = None

    @property
    def broad_scope(self) -> bool:
        return any(scope["scope_kind"] == "company" for scope in self.scopes)

    def can(self, permission: str) -> bool:
        return permission in self.permissions


def accessible_businesses_for_user(user):
    if not getattr(user, "is_authenticated", False):
        return BusinessAccount.objects.none()
    if has_platform_tenant_access(user):
        return BusinessAccount.objects.filter(is_active=True).order_by("name", "created_at", "pk")
    return _natural_businesses_for_user(user)


def resolve_access_business(request) -> BusinessAccount:
    user = getattr(request, "user", None)
    if not user or not user.is_authenticated:
        raise PermissionDenied("Authentication is required.")

    queryset = accessible_businesses_for_user(user)
    selected = str(request.headers.get(CURRENT_BUSINESS_HEADER) or request.query_params.get("business_id") or "").strip()
    if selected:
        business = queryset.filter(pk=selected).first()
        if business is None:
            raise PermissionDenied("The selected business is unavailable to this account.")
        _audit_platform_tenant_access(request=request, business=business)
        return business

    count = queryset.count()
    if count == 0:
        raise ValidationError({"business": "No active business is available to this account."})
    if count > 1:
        raise ValidationError({"business_id": f"Multiple active businesses are available. Send {CURRENT_BUSINESS_HEADER}."})
    business = queryset.first()
    _audit_platform_tenant_access(request=request, business=business)
    return business


def _assignment_permission_codes(assignment: BusinessModuleAssignment) -> tuple[str, ...]:
    if assignment.permission_mode == BusinessModuleAssignment.PermissionMode.CUSTOM:
        queryset = BusinessPermission.objects.filter(
            assignment_permissions__assignment=assignment,
            module=assignment.module,
            is_active=True,
        )
    else:
        queryset = BusinessPermission.objects.filter(
            role_permissions__role=assignment.role,
            module=assignment.module,
            is_active=True,
        )
    return tuple(queryset.order_by("code").values_list("code", flat=True))


def module_authorization_snapshot(*, user, business: BusinessAccount, module: str) -> ModuleAccessSnapshot | None:
    if has_platform_tenant_access(user) or business.owner_id == getattr(user, "pk", None):
        permissions = tuple(
            BusinessPermission.objects.filter(module=module, is_active=True).order_by("code").values_list("code", flat=True)
        )
        return ModuleAccessSnapshot(
            business=business,
            module=module,
            role_code=f"{module}-owner",
            permissions=permissions,
            scopes=({"scope_kind": "company", "scope_target_id": "*", "scope_label": "Entire company"},),
        )

    assignment = (
        BusinessModuleAssignment.objects.select_related("membership", "role")
        .filter(
            membership__business=business,
            membership__user=user,
            membership__status=BusinessMembership.Status.ACTIVE,
            module=module,
            role__is_active=True,
        )
        .first()
    )
    if assignment is None:
        return None

    scopes = tuple(
        {
            "scope_kind": grant.scope_kind,
            "scope_target_id": grant.scope_target_id,
            "scope_label": grant.scope_label,
        }
        for grant in assignment.scope_grants.all().order_by("scope_kind", "scope_label")
    )
    if not scopes:
        return None

    return ModuleAccessSnapshot(
        business=business,
        module=module,
        role_code=assignment.role.code,
        permissions=_assignment_permission_codes(assignment),
        scopes=scopes,
        membership_id=str(assignment.membership_id),
    )


BILLING_GATED_MODULES = frozenset({"documents", "zatca"})


def module_commercially_entitled(*, user, business: BusinessAccount, module: str) -> bool:
    """Return the Billing-side product/business entitlement for a module.

    Business Access owns identity, role, permissions and scopes. Billing owns whether
    the selected business may commercially use a paid module. Keeping the two checks
    separate prevents owner/staff authority from becoming an accidental subscription
    bypass while also avoiding a circular dependency in Billing's read projection.
    """
    code = str(module or "").strip().lower()
    if code not in BILLING_GATED_MODULES:
        return True
    from apps.billing.entitlements import assignment_product_access_snapshot

    commercial = assignment_product_access_snapshot(user=user, business=business, product_code=code)
    return bool(commercial.commercially_active and commercial.business_assigned)


def module_access_snapshot(*, user, business: BusinessAccount, module: str, read_only: bool = False) -> ModuleAccessSnapshot | None:
    """Return effective module access only when authorization *and* Billing allow it."""
    authorization = module_authorization_snapshot(user=user, business=business, module=module)
    if authorization is None:
        return None
    if not module_commercially_entitled(user=user, business=business, module=module):
        from apps.billing.entitlements import retained_product_read_access
        if not read_only or not retained_product_read_access(user=user, business=business, product_code=module):
            return None
        return replace(authorization, permissions=tuple(code for code in authorization.permissions if code.endswith(".view")))
    return authorization


def require_module_permission(*, user, business: BusinessAccount, module: str, permission: str, read_only: bool = False) -> ModuleAccessSnapshot:
    snapshot = module_access_snapshot(user=user, business=business, module=module, read_only=read_only)
    if snapshot is None or not snapshot.can(permission):
        raise PermissionDenied(f"{permission} is required for this business.")
    return snapshot


def require_business_owner_or_staff(*, user, business: BusinessAccount) -> None:
    if has_platform_tenant_access(user) or business.owner_id == getattr(user, "pk", None):
        return
    raise PermissionDenied("Only the business owner or an authorized platform operator can perform this action.")


def validate_scope_grants(*, assignment: BusinessModuleAssignment, scopes: list[dict]) -> None:
    if not scopes:
        raise ValidationError({"scopes": "At least one access scope is required."})
    seen = set()
    valid_kinds = {value for value, _ in BusinessScopeGrant.ScopeKind.choices}
    for scope in scopes:
        kind = str(scope.get("scope_kind") or "").strip()
        target = str(scope.get("scope_target_id") or "").strip()
        label = str(scope.get("scope_label") or "").strip()
        if kind not in valid_kinds:
            raise ValidationError({"scopes": f"Unsupported scope kind: {kind or '(blank)'}"})
        if not target:
            raise ValidationError({"scopes": "Every scope requires a stable target id; use '*' for all values."})
        if kind == BusinessScopeGrant.ScopeKind.COMPANY and target != "*":
            raise ValidationError({"scopes": "Company scope must target '*'."})
        if not label:
            raise ValidationError({"scopes": "Every scope requires a display label."})
        key = (kind, target)
        if key in seen:
            raise ValidationError({"scopes": f"Duplicate scope grant: {kind}:{target}"})
        seen.add(key)
