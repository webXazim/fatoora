from __future__ import annotations

import hashlib
import json
import re
import uuid

from django.db import transaction
from django.db.models import Count, Q
from rest_framework import permissions, status
from rest_framework.decorators import api_view, permission_classes
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.response import Response

from apps.business_access.services import has_platform_tenant_access
from apps.audits.services import AuditService
from apps.common.product_scope import FATOORA_PRODUCTS
from apps.business_access.models import (
    BusinessAccessModule,
    BusinessAccessPolicy,
    BusinessMembership,
    BusinessModuleRole,
    BusinessPermission,
    BusinessRoleMutationReceipt,
    BusinessRolePermission,
)
from apps.business_access.services import resolve_access_business
from apps.documents.models import BusinessAccount

_MUTATION_ID_MAX = 160
_MODULE_LABELS = {
    BusinessAccessModule.DOCUMENTS: "General Documents",
    BusinessAccessModule.ZATCA: "ZATCA Phase 2",
}


def _can_manage(*, request, business: BusinessAccount) -> bool:
    return bool(has_platform_tenant_access(request.user) or business.owner_id == request.user.pk)


def _require_read(*, request, business: BusinessAccount) -> None:
    if _can_manage(request=request, business=business):
        return
    if BusinessMembership.objects.filter(business=business, user=request.user, status=BusinessMembership.Status.ACTIVE).exists():
        return
    raise PermissionDenied("Business role library access is not available for this account.")


def _require_manage(*, request, business: BusinessAccount) -> None:
    if not _can_manage(request=request, business=business):
        raise PermissionDenied("Only the business owner or an authorized platform operator can manage shared business roles and permissions.")


def _request_id(request) -> str:
    value = str(request.headers.get("X-Request-ID") or "").strip()[:_MUTATION_ID_MAX]
    if not value:
        raise ValidationError({"request_id": "X-Request-ID is required for business role mutations."})
    return value


def _fingerprint(action: str, payload) -> str:
    material = json.dumps({"action": action, "payload": payload or {}}, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(material.encode("utf-8")).hexdigest()


def _replay_receipt(*, business, request_id, action, request_hash):
    receipt = BusinessRoleMutationReceipt.objects.filter(business=business, request_id=request_id).first()
    if receipt is None:
        return None
    if receipt.action != action or receipt.request_hash != request_hash:
        return Response(
            {"detail": "X-Request-ID was already used for a different business role mutation.", "code": "idempotency_conflict"},
            status=status.HTTP_409_CONFLICT,
        )
    result = receipt.result or {}
    return Response(result.get("payload"), status=int(result.get("status") or status.HTTP_200_OK))


def _store_receipt(*, business, request_id, action, request_hash, role, payload, status_code):
    BusinessRoleMutationReceipt.objects.create(
        business=business,
        request_id=request_id,
        action=action,
        request_hash=request_hash,
        target_role_id=getattr(role, "id", None),
        result={"status": int(status_code), "payload": payload},
    )


def _permission_payload(permission: BusinessPermission) -> dict:
    return {
        "id": str(permission.id),
        "code": permission.code,
        "label": permission.label,
        "description": permission.description,
        "sensitive": bool(permission.sensitive),
    }


def _role_payload(role: BusinessModuleRole) -> dict:
    permission_rows = list(role.permissions.filter(is_active=True).order_by("code"))
    assignment_count = getattr(role, "assignment_count", None)
    if assignment_count is None:
        assignment_count = role.assignments.count()
    return {
        "id": str(role.id),
        "module": role.module,
        "code": role.code,
        "label": role.label,
        "description": role.description,
        "system": bool(role.is_system),
        "active": bool(role.is_active),
        "revision": int(role.revision),
        "permissions": [permission.code for permission in permission_rows],
        "sensitivePermissionCount": sum(1 for permission in permission_rows if permission.sensitive),
        "assignedUsers": int(assignment_count),
    }


def _library_payload(*, business, request) -> dict:
    policy, _ = BusinessAccessPolicy.objects.get_or_create(business=business)
    modules = []
    for module in FATOORA_PRODUCTS:
        permissions_qs = BusinessPermission.objects.filter(module=module, is_active=True, is_system=True).order_by("code")
        roles_qs = (
            BusinessModuleRole.objects.filter(module=module, is_active=True)
            .filter(Q(business__isnull=True, is_system=True) | Q(business=business, is_system=False))
            .annotate(assignment_count=Count("assignments"))
            .prefetch_related("permissions")
            .order_by("is_system", "label", "code")
        )
        modules.append(
            {
                "id": module,
                "label": _MODULE_LABELS[module],
                "permissions": [_permission_payload(permission) for permission in permissions_qs],
                "roles": [_role_payload(role) for role in roles_qs],
            }
        )
    return {
        "business": {"id": str(business.id), "name": business.name, "slug": business.slug},
        "canManage": _can_manage(request=request, business=business),
        "policy": {
            "revision": int(policy.revision),
            "requireMfaForPrivilegedUsers": bool(policy.require_mfa_for_privileged_users),
        },
        "mutationPolicy": {
            "systemRolesImmutable": True,
            "customRoleModuleImmutable": True,
            "sensitivePermissionWritesOwnerOnly": True,
            "assignedRolesCannotArchive": True,
            "assignmentScopesManagedSeparately": True,
        },
        "modules": modules,
    }


def _normalize_module(value) -> str:
    module = str(value or "").strip().lower()
    if module not in FATOORA_PRODUCTS:
        raise ValidationError({"module": "Unsupported business access module."})
    return module


def _permission_rows(*, module: str, codes) -> list[BusinessPermission]:
    if not isinstance(codes, list) or not codes:
        raise ValidationError({"permissions": "Select at least one permission for a custom role."})
    normalized = list(dict.fromkeys(str(code or "").strip() for code in codes if str(code or "").strip()))
    rows = list(BusinessPermission.objects.filter(module=module, code__in=normalized, is_active=True, is_system=True).order_by("code"))
    found = {row.code for row in rows}
    missing = sorted(set(normalized) - found)
    if missing:
        raise ValidationError({"permissions": f"Unknown or cross-module permissions: {', '.join(missing)}"})
    return rows


def _new_role_code(module: str, label: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", str(label or "").strip().lower()).strip("-")[:44] or "role"
    return f"custom-{module}-{slug}-{uuid.uuid4().hex[:8]}"


def _role_for_update(*, business, role_id):
    role = (
        BusinessModuleRole.objects.select_for_update()
        .prefetch_related("permissions")
        .filter(pk=role_id, business=business, is_system=False, is_active=True, module__in=FATOORA_PRODUCTS)
        .first()
    )
    if role is None:
        if BusinessModuleRole.objects.filter(pk=role_id, business__isnull=True, is_system=True).exists():
            raise PermissionDenied("System role templates are immutable. Duplicate the role into a custom business role instead.")
        return None
    return role


def _expected_revision(data, role) -> None:
    raw = data.get("expectedRevision")
    if raw is None:
        raise ValidationError({"expectedRevision": "The current role revision is required."})
    try:
        expected = int(raw)
    except (TypeError, ValueError) as exc:
        raise ValidationError({"expectedRevision": "Revision must be an integer."}) from exc
    if expected != role.revision:
        raise ValidationError({"detail": "This role changed after the editor was opened.", "code": "revision_conflict", "currentRevision": role.revision})


def _assert_role_can_archive(*, role):
    if role.assignments.exists():
        raise PermissionDenied("Assigned roles cannot be archived; reassign users first.")
@api_view(["PATCH"])
@permission_classes([permissions.IsAuthenticated])
def business_role_policy(request):
    business = resolve_access_business(request)
    _require_manage(request=request, business=business)
    request_id = _request_id(request)
    action = "business-role-policy.update"
    request_hash = _fingerprint(action, request.data)
    with transaction.atomic():
        business = BusinessAccount.objects.select_for_update().get(pk=business.pk)
        replay = _replay_receipt(business=business, request_id=request_id, action=action, request_hash=request_hash)
        if replay is not None:
            return replay
        policy, _ = BusinessAccessPolicy.objects.select_for_update().get_or_create(business=business)
        raw_revision = request.data.get("expectedRevision")
        try:
            expected_revision = int(raw_revision)
        except (TypeError, ValueError):
            raise ValidationError({"expectedRevision": "The current integer access-policy revision is required."})
        if expected_revision != policy.revision:
            return Response({"detail": "The access policy changed after this page loaded.", "code": "revision_conflict", "currentRevision": policy.revision}, status=status.HTTP_409_CONFLICT)
        if "requireMfaForPrivilegedUsers" not in request.data:
            raise ValidationError({"requireMfaForPrivilegedUsers": "Provide the privileged-user MFA policy value."})
        policy.require_mfa_for_privileged_users = bool(request.data.get("requireMfaForPrivilegedUsers"))
        policy.revision += 1
        policy.save(update_fields=["require_mfa_for_privileged_users", "revision", "updated_at"])
        payload = {"revision": int(policy.revision), "requireMfaForPrivilegedUsers": bool(policy.require_mfa_for_privileged_users)}
        AuditService.log(
            actor=request.user,
            action="business.access-policy.updated",
            target_type="BusinessAccessPolicy",
            target_id=policy.id,
            payload={"business_id": str(business.id), **payload},
            request=request,
        )
        _store_receipt(business=business, request_id=request_id, action=action, request_hash=request_hash, role=None, payload=payload, status_code=status.HTTP_200_OK)
        return Response(payload)


@api_view(["GET", "POST"])
@permission_classes([permissions.IsAuthenticated])
def business_roles(request):
    business = resolve_access_business(request)
    if request.method == "GET":
        _require_read(request=request, business=business)
        return Response(_library_payload(business=business, request=request))

    _require_manage(request=request, business=business)
    request_id = _request_id(request)
    action = "business-role.create"
    request_hash = _fingerprint(action, request.data)
    with transaction.atomic():
        business = BusinessAccount.objects.select_for_update().get(pk=business.pk)
        replay = _replay_receipt(business=business, request_id=request_id, action=action, request_hash=request_hash)
        if replay is not None:
            return replay
        module = _normalize_module(request.data.get("module"))
        label = str(request.data.get("label") or "").strip()
        if not label:
            raise ValidationError({"label": "Role name is required."})
        description = str(request.data.get("description") or "").strip()
        permission_rows = _permission_rows(module=module, codes=request.data.get("permissions"))
        role = BusinessModuleRole(
            business=business,
            module=module,
            code=_new_role_code(module, label),
            label=label,
            description=description,
            is_system=False,
            is_active=True,
            revision=1,
        )
        role.full_clean()
        role.save()
        for permission in permission_rows:
            BusinessRolePermission.objects.create(role=role, permission=permission)
        role = BusinessModuleRole.objects.prefetch_related("permissions").get(pk=role.pk)
        payload = _role_payload(role)
        AuditService.log(
            actor=request.user,
            action="business.role.created",
            target_type="BusinessModuleRole",
            target_id=role.id,
            payload={"business_id": str(business.id), "module": role.module, "code": role.code, "sensitive_permissions": [p.code for p in permission_rows if p.sensitive]},
            request=request,
        )
        _store_receipt(business=business, request_id=request_id, action=action, request_hash=request_hash, role=role, payload=payload, status_code=status.HTTP_201_CREATED)
        return Response(payload, status=status.HTTP_201_CREATED)


@api_view(["PATCH"])
@permission_classes([permissions.IsAuthenticated])
def business_role_detail(request, role_id: uuid.UUID):
    business = resolve_access_business(request)
    _require_manage(request=request, business=business)
    request_id = _request_id(request)
    action = "business-role.update"
    request_hash = _fingerprint(action, {**dict(request.data), "role_id": str(role_id)})
    with transaction.atomic():
        business = BusinessAccount.objects.select_for_update().get(pk=business.pk)
        replay = _replay_receipt(business=business, request_id=request_id, action=action, request_hash=request_hash)
        if replay is not None:
            return replay
        role = _role_for_update(business=business, role_id=role_id)
        if role is None:
            return Response({"detail": "Custom role not found."}, status=status.HTTP_404_NOT_FOUND)
        raw_revision = request.data.get("expectedRevision")
        try:
            expected_revision = int(raw_revision)
        except (TypeError, ValueError):
            raise ValidationError({"expectedRevision": "The current integer role revision is required."})
        if expected_revision != role.revision:
            return Response({"detail": "This role changed after the editor was opened.", "code": "revision_conflict", "currentRevision": role.revision}, status=status.HTTP_409_CONFLICT)
        permission_rows = _permission_rows(module=role.module, codes=request.data.get("permissions", list(role.permissions.values_list("code", flat=True))))
        label = str(request.data.get("label", role.label) or "").strip()
        if not label:
            raise ValidationError({"label": "Role name is required."})
        role.label = label
        role.description = str(request.data.get("description", role.description) or "").strip()
        role.revision += 1
        role.full_clean()
        role.save(update_fields=["label", "description", "revision", "updated_at"])
        BusinessRolePermission.objects.filter(role=role).exclude(permission__in=permission_rows).delete()
        existing = set(BusinessRolePermission.objects.filter(role=role).values_list("permission_id", flat=True))
        for permission in permission_rows:
            if permission.id not in existing:
                BusinessRolePermission.objects.create(role=role, permission=permission)
        role = BusinessModuleRole.objects.prefetch_related("permissions").get(pk=role.pk)
        payload = _role_payload(role)
        AuditService.log(
            actor=request.user,
            action="business.role.updated",
            target_type="BusinessModuleRole",
            target_id=role.id,
            payload={"business_id": str(business.id), "module": role.module, "code": role.code, "revision": role.revision, "sensitive_permissions": [p.code for p in permission_rows if p.sensitive]},
            request=request,
        )
        _store_receipt(business=business, request_id=request_id, action=action, request_hash=request_hash, role=role, payload=payload, status_code=status.HTTP_200_OK)
        return Response(payload)


@api_view(["POST"])
@permission_classes([permissions.IsAuthenticated])
def business_role_archive(request, role_id: uuid.UUID):
    business = resolve_access_business(request)
    _require_manage(request=request, business=business)
    request_id = _request_id(request)
    action = "business-role.archive"
    request_hash = _fingerprint(action, {**dict(request.data), "role_id": str(role_id)})
    with transaction.atomic():
        business = BusinessAccount.objects.select_for_update().get(pk=business.pk)
        replay = _replay_receipt(business=business, request_id=request_id, action=action, request_hash=request_hash)
        if replay is not None:
            return replay
        role = _role_for_update(business=business, role_id=role_id)
        if role is None:
            return Response({"detail": "Custom role not found."}, status=status.HTTP_404_NOT_FOUND)
        raw_revision = request.data.get("expectedRevision")
        try:
            expected_revision = int(raw_revision)
        except (TypeError, ValueError):
            raise ValidationError({"expectedRevision": "The current integer role revision is required."})
        if expected_revision != role.revision:
            return Response({"detail": "This role changed after the editor was opened.", "code": "revision_conflict", "currentRevision": role.revision}, status=status.HTTP_409_CONFLICT)
        _assert_role_can_archive(role=role)
        role.is_active = False
        role.revision += 1
        role.save(update_fields=["is_active", "revision", "updated_at"])
        payload = {"archived": True, "roleId": str(role.id), "code": role.code, "revision": role.revision}
        AuditService.log(
            actor=request.user,
            action="business.role.archived",
            target_type="BusinessModuleRole",
            target_id=role.id,
            payload={"business_id": str(business.id), "module": role.module, "code": role.code, "revision": role.revision},
            request=request,
        )
        _store_receipt(business=business, request_id=request_id, action=action, request_hash=request_hash, role=role, payload=payload, status_code=status.HTTP_200_OK)
        return Response(payload)
