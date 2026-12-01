from __future__ import annotations

import hashlib
import json
import re

from django.db import transaction
from django.db.models import Q
from rest_framework import permissions, status
from rest_framework.decorators import api_view, permission_classes
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.response import Response

from apps.business_access.services import has_platform_tenant_access
from apps.audits.services import AuditService
from apps.common.product_scope import FATOORA_PRODUCTS
from apps.business_access.models import (
    BusinessAccessModule,
    BusinessAssignmentMutationReceipt,
    BusinessMembership,
    BusinessModuleAssignment,
    BusinessModuleRole,
)
from apps.business_access.services import resolve_access_business
from apps.documents.models import BusinessAccount

from ..serializers_business_access import BusinessModuleAssignmentSerializer

_MUTATION_ID_MAX = 160
_MODULE_LABELS = {
    BusinessAccessModule.DOCUMENTS: "General Documents",
    BusinessAccessModule.ZATCA: "ZATCA Phase 2",
}


def _can_manage(*, request, business: BusinessAccount) -> bool:
    return bool(has_platform_tenant_access(request.user) or business.owner_id == request.user.pk)


def _require_manage(*, request, business: BusinessAccount) -> None:
    if not _can_manage(request=request, business=business):
        raise PermissionDenied("Only the business owner or an authorized platform operator can manage shared module assignments and scopes.")


def _request_id(request) -> str:
    value = str(request.headers.get("X-Request-ID") or "").strip()[:_MUTATION_ID_MAX]
    if not value:
        raise ValidationError({"request_id": "X-Request-ID is required for business assignment mutations."})
    return value


def _fingerprint(action: str, payload) -> str:
    material = json.dumps({"action": action, "payload": payload or {}}, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(material.encode("utf-8")).hexdigest()


def _replay_receipt(*, business, request_id, action, request_hash):
    receipt = BusinessAssignmentMutationReceipt.objects.filter(business=business, request_id=request_id).first()
    if receipt is None:
        return None
    if receipt.action != action or receipt.request_hash != request_hash:
        return Response(
            {"detail": "X-Request-ID was already used for a different business assignment mutation.", "code": "idempotency_conflict"},
            status=status.HTTP_409_CONFLICT,
        )
    result = receipt.result or {}
    return Response(result.get("payload"), status=int(result.get("status") or status.HTTP_200_OK))


def _store_receipt(*, business, request_id, action, request_hash, membership, module, assignment, payload, status_code):
    BusinessAssignmentMutationReceipt.objects.create(
        business=business,
        request_id=request_id,
        action=action,
        request_hash=request_hash,
        target_assignment_id=getattr(assignment, "id", None),
        target_membership_id=getattr(membership, "id", None),
        module=module,
        result={"status": int(status_code), "payload": payload},
    )


def _slug(value: str) -> str:
    normalized = re.sub(r"[^a-z0-9]+", "-", str(value or "").strip().lower()).strip("-")
    return normalized or "unassigned"


def _target(target_id, label, *, code="") -> dict:
    return {"id": str(target_id), "label": str(label or target_id), **({"code": str(code)} if code else {})}






def _zatca_catalog(*, business) -> tuple[dict, list[dict]]:
    from apps.zatca.models import ZatcaIntegrationProfile

    profiles = list(
        ZatcaIntegrationProfile.objects.filter(business=business, is_active=True)
        .order_by("environment", "solution_name", "device_id", "id")
    )
    branches: dict[str, dict] = {}
    egs_units: list[dict] = []
    for profile in profiles:
        metadata = profile.metadata or {}
        branch_name = str(metadata.get("branch_name") or metadata.get("branch") or metadata.get("location_name") or "Primary issuing location").strip()
        branch_id = str(metadata.get("branch_id") or metadata.get("issuing_branch_id") or f"branch-{_slug(branch_name)}").strip()
        branches.setdefault(branch_id, _target(branch_id, branch_name, code=str(metadata.get("branch_code") or metadata.get("code") or "")))
        egs_id = str(profile.device_id or profile.id)
        egs_label = str(profile.solution_name or profile.device_id or profile.id)
        if branch_name and branch_name not in egs_label:
            egs_label = f"{egs_label} · {branch_name}"
        egs_units.append(_target(egs_id, egs_label))
    return {"branch": list(branches.values()), "egs-unit": egs_units}, [
        {"value": "branch", "label": "Issuing branches"},
        {"value": "egs-unit", "label": "Invoicing units"},
    ]




def _authority_payload(*, business, request) -> dict:
    zatca_catalog, zatca_options = _zatca_catalog(business=business)
    return {
        "business": {"id": str(business.id), "name": business.name, "slug": business.slug},
        "canManage": _can_manage(request=request, business=business),
        "mutationPolicy": {
            "ownerAssignmentsImplicit": True,
            "membershipRevisionRequired": True,
            "assignmentRevisionRequired": True,
            "requestIdRequired": True,
            "completeReplacementPerUser": True,
            "companyScopeCannotMix": True,
            "unknownScopeTargetsFailClosed": True,
        },
        "modules": [
            {"id": "documents", "label": _MODULE_LABELS["documents"], "scopeOptions": [], "scopeCatalog": {}},
            {"id": "zatca", "label": _MODULE_LABELS["zatca"], "scopeOptions": zatca_options, "scopeCatalog": zatca_catalog},
        ],
    }


def _expected_int(data, key: str) -> int:
    raw = data.get(key)
    try:
        return int(raw)
    except (TypeError, ValueError) as exc:
        raise ValidationError({key: f"{key} must be an integer."}) from exc


def _role_for_code(*, business, module: str, role_code: str) -> BusinessModuleRole:
    role = (
        BusinessModuleRole.objects.filter(module=module, code=role_code, is_active=True)
        .filter(Q(business__isnull=True, is_system=True) | Q(business=business, is_system=False))
        .first()
    )
    if role is None:
        raise ValidationError({"roleId": f"The selected {module} role is unavailable for this business."})
    return role


def _scope_rows(raw_scopes) -> list[dict]:
    if not isinstance(raw_scopes, list) or not raw_scopes:
        raise ValidationError({"scopes": "At least one access scope is required."})
    rows = []
    for row in raw_scopes:
        if not isinstance(row, dict):
            raise ValidationError({"scopes": "Every access scope must be an object."})
        rows.append({
            "scope_kind": str(row.get("scopeKind") or row.get("scope_kind") or "").strip(),
            "scope_target_id": str(row.get("scopeTargetId") or row.get("scope_target_id") or "*").strip(),
            "scope_label": str(row.get("scopeLabel") or row.get("scope_label") or "").strip(),
        })
    if any(row["scope_kind"] == "company" for row in rows) and len(rows) != 1:
        raise ValidationError({"scopes": "Entire company cannot be combined with narrower scope grants."})
    return rows


def _validate_platform_scopes(*, business, module: str, rows: list[dict]) -> None:
    if module == "documents":
        if len(rows) != 1 or rows[0]["scope_kind"] != "company" or rows[0]["scope_target_id"] != "*":
            raise ValidationError({"scopes": "General Documents access is business-wide in the current production contract."})
        return

    if module == "zatca":
        catalog, _ = _zatca_catalog(business=business)
        allowed = {"company", "branch", "egs-unit"}
    else:
        return

    for row in rows:
        kind = row["scope_kind"]
        target = row["scope_target_id"]
        label = row["scope_label"]
        if kind not in allowed:
            raise ValidationError({"scopes": f"{kind or '(blank)'} is not an allowed {module} access scope."})
        if kind == "company":
            if target != "*":
                raise ValidationError({"scopes": "Company scope must target '*'."})
            continue
        if target == "*":
            continue
        value = next((candidate for candidate in catalog.get(kind, []) if candidate["id"] == target), None)
        if value is None:
            raise ValidationError({"scopes": f"Unknown or inactive {module} {kind} scope target: {target}"})
        if label != value["label"]:
            raise ValidationError({"scopes": f"Scope label for {kind}:{target} must match the authoritative value label."})


def _serializer_payload(*, business, membership, spec: dict, existing: BusinessModuleAssignment | None) -> dict:
    module = str(spec.get("module") or "").strip().lower()
    if module not in FATOORA_PRODUCTS:
        raise ValidationError({"module": f"Unsupported business access module: {module or '(blank)'}"})
    role_code = str(spec.get("roleId") or spec.get("roleCode") or "").strip()
    role = _role_for_code(business=business, module=module, role_code=role_code)
    mode = str(spec.get("permissionMode") or ("custom" if spec.get("customPermissions") is not None else "inherit")).strip().lower()
    if mode not in BusinessModuleAssignment.PermissionMode.values:
        raise ValidationError({"permissionMode": "Permission mode must be 'inherit' or 'custom'."})
    scopes = _scope_rows(spec.get("scopes"))
    _validate_platform_scopes(business=business, module=module, rows=scopes)
    payload = {
        "membership_id": str(membership.id),
        "module": module,
        "role_id": str(role.id),
        "permission_mode": mode,
        "scopes": scopes,
    }
    if mode == BusinessModuleAssignment.PermissionMode.CUSTOM:
        payload["custom_permission_codes"] = spec.get("customPermissions") or []
    return payload


def _assignment_revision_conflict(*, spec: dict, existing: BusinessModuleAssignment | None):
    expected = _expected_int(spec, "expectedRevision")
    current = int(existing.revision) if existing is not None else 0
    if expected != current:
        return Response(
            {
                "detail": "This module assignment changed after the editor was opened.",
                "code": "assignment_revision_conflict",
                "module": str(spec.get("module") or ""),
                "currentRevision": current,
            },
            status=status.HTTP_409_CONFLICT,
        )
    return None


def _target_user_payload(*, membership, request):
    # Reuse the authoritative Business Users representation so assignment writes
    # cannot drift from the directory payload used by the production shell.
    from .business_users import _membership_payload

    membership = (
        BusinessMembership.objects.select_related("user", "business")
        .prefetch_related(
            "module_assignments__role",
            "module_assignments__scope_grants",
            "module_assignments__custom_permissions",
            "module_assignments__role__permissions",
        )
        .get(pk=membership.pk)
    )
    return _membership_payload(membership, request=request)


@api_view(["GET"])
@permission_classes([permissions.IsAuthenticated])
def business_assignments(request):
    business = resolve_access_business(request)
    _require_manage(request=request, business=business)
    return Response(_authority_payload(business=business, request=request))


@api_view(["PUT"])
@permission_classes([permissions.IsAuthenticated])
def business_user_assignments(request, user_id: int):
    business = resolve_access_business(request)
    _require_manage(request=request, business=business)
    if business.owner_id == user_id:
        raise PermissionDenied("Business Owner access is implicit and cannot be replaced by module assignment rows.")

    request_id = _request_id(request)
    action = "business-user-assignments.replace"
    request_hash = _fingerprint(action, {**dict(request.data), "user_id": user_id})
    with transaction.atomic():
        business = BusinessAccount.objects.select_for_update().get(pk=business.pk)
        replay = _replay_receipt(business=business, request_id=request_id, action=action, request_hash=request_hash)
        if replay is not None:
            return replay

        membership = (
            BusinessMembership.objects.select_for_update()
            .select_related("user", "business")
            .filter(business=business, user_id=user_id)
            .first()
        )
        if membership is None:
            return Response({"detail": "Business user not found."}, status=status.HTTP_404_NOT_FOUND)
        if membership.status == BusinessMembership.Status.ARCHIVED:
            raise ValidationError({"status": "Archived business users cannot receive module assignments. Reactivate the membership first."})

        expected_membership_revision = _expected_int(request.data, "expectedMembershipRevision")
        if expected_membership_revision != membership.revision:
            return Response(
                {
                    "detail": "This business user changed after the assignment editor was opened.",
                    "code": "membership_revision_conflict",
                    "currentRevision": int(membership.revision),
                },
                status=status.HTTP_409_CONFLICT,
            )

        raw_specs = request.data.get("assignments")
        if not isinstance(raw_specs, list):
            raise ValidationError({"assignments": "Provide the complete desired module assignment list for this business user."})
        desired: dict[str, dict] = {}
        for spec in raw_specs:
            if not isinstance(spec, dict):
                raise ValidationError({"assignments": "Every module assignment must be an object."})
            module = str(spec.get("module") or "").strip().lower()
            if module not in FATOORA_PRODUCTS:
                raise ValidationError({"assignments": f"Unsupported business access module: {module or '(blank)'}"})
            if module in desired:
                raise ValidationError({"assignments": f"Duplicate module assignment: {module}"})
            desired[module] = spec

        existing = {
            row.module: row
            for row in BusinessModuleAssignment.objects.select_for_update()
            .filter(membership=membership, module__in=FATOORA_PRODUCTS)
            .select_related("membership", "role")
            .prefetch_related("scope_grants", "custom_permissions", "role__permissions")
        }

        # Check every optimistic assignment revision before writing anything.
        for module, spec in desired.items():
            conflict = _assignment_revision_conflict(spec=spec, existing=existing.get(module))
            if conflict is not None:
                return conflict
        removal_revisions = request.data.get("removedAssignmentRevisions") or {}
        if not isinstance(removal_revisions, dict):
            raise ValidationError({"removedAssignmentRevisions": "Removed assignment revisions must be an object keyed by module."})
        for module, assignment in existing.items():
            if module in desired:
                continue
            raw_expected = removal_revisions.get(module)
            try:
                expected = int(raw_expected)
            except (TypeError, ValueError):
                raise ValidationError({"removedAssignmentRevisions": f"Current revision is required before removing {module} access."})
            if expected != assignment.revision:
                return Response(
                    {
                        "detail": "This module assignment changed after the editor was opened.",
                        "code": "assignment_revision_conflict",
                        "module": module,
                        "currentRevision": int(assignment.revision),
                    },
                    status=status.HTTP_409_CONFLICT,
                )

        changed_modules: list[str] = []
        removed_modules: list[str] = []
        last_assignment = None
        for module, spec in desired.items():
            assignment = existing.get(module)
            serializer_payload = _serializer_payload(business=business, membership=membership, spec=spec, existing=assignment)
            serializer = BusinessModuleAssignmentSerializer(
                assignment,
                data=serializer_payload,
                partial=assignment is not None,
                context={"business": business, "request": request},
            )
            serializer.is_valid(raise_exception=True)
            last_assignment = serializer.save()
            changed_modules.append(module)

        for module, assignment in existing.items():
            if module in desired:
                continue
            assignment.delete()
            removed_modules.append(module)

        membership.revision += 1
        membership.full_clean()
        membership.save(update_fields=["revision", "updated_at"])
        payload = {
            "user": _target_user_payload(membership=membership, request=request),
            "changedModules": sorted(changed_modules),
            "removedModules": sorted(removed_modules),
        }
        AuditService.log(
            actor=request.user,
            action="business.user-assignments.replaced",
            target_type="BusinessMembership",
            target_id=membership.id,
            payload={
                "business_id": str(business.id),
                "user_id": membership.user_id,
                "membership_revision": membership.revision,
                "changed_modules": sorted(changed_modules),
                "removed_modules": sorted(removed_modules),
            },
            request=request,
        )
        _store_receipt(
            business=business,
            request_id=request_id,
            action=action,
            request_hash=request_hash,
            membership=membership,
            module="documents" if not changed_modules and not removed_modules else (changed_modules + removed_modules)[0],
            assignment=last_assignment,
            payload=payload,
            status_code=status.HTTP_200_OK,
        )
        return Response(payload)
