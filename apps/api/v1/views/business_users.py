from __future__ import annotations

import hashlib
import hmac
import json
import re

from django.conf import settings
from django.contrib.auth import get_user_model, password_validation
from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import IntegrityError, transaction
from django.db.models.deletion import ProtectedError
from django.utils import timezone
from rest_framework import permissions, status
from rest_framework.decorators import api_view, permission_classes
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.response import Response

from apps.business_access.services import has_platform_tenant_access
from apps.audits.services import AuditService
from apps.business_access.models import (
    BusinessMembership,
    BusinessModuleAssignment,
    BusinessUserMutationReceipt,
)
from apps.business_access.services import module_access_snapshot, resolve_access_business
from apps.documents.models import BusinessAccount

User = get_user_model()
_USERNAME_RE = re.compile(r"^[a-z0-9][a-z0-9._-]{2,31}$")
_MUTATION_ID_MAX = 160


def _can_manage(*, request, business: BusinessAccount) -> bool:
    return bool(
        has_platform_tenant_access(request.user)
        or business.owner_id == request.user.pk
    )


def _directory_scope(*, request, business: BusinessAccount) -> str:
    if _can_manage(request=request, business=business):
        return "full"
    for module in ("payroll", "inventory"):
        snapshot = module_access_snapshot(user=request.user, business=business, module=module)
        if snapshot and snapshot.can(f"{module}.users.manage"):
            return "full"
    if BusinessMembership.objects.filter(
        business=business, user=request.user, status=BusinessMembership.Status.ACTIVE
    ).exists():
        return "self"
    raise PermissionDenied("Business user directory access is not available for this account.")


def _require_manage(*, request, business: BusinessAccount) -> None:
    if not _can_manage(request=request, business=business):
        raise PermissionDenied("Only the business owner or an authorized platform operator can manage business identities and credentials.")


def _request_id(request) -> str:
    value = str(request.headers.get("X-Request-ID") or "").strip()[:_MUTATION_ID_MAX]
    if not value:
        raise ValidationError({"request_id": "X-Request-ID is required for business user mutations."})
    return value


def _fingerprint(action: str, payload) -> str:
    raw = dict(payload or {})
    raw.pop("confirmPassword", None)
    raw.pop("confirm_password", None)
    password = raw.pop("password", None)
    if password is not None:
        digest = hmac.new(
            str(settings.SECRET_KEY).encode("utf-8"),
            str(password).encode("utf-8"),
            hashlib.sha256,
        ).hexdigest()
        raw["password_hmac"] = digest
    material = json.dumps({"action": action, "payload": raw}, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(material.encode("utf-8")).hexdigest()


def _replay_receipt(*, business: BusinessAccount, request_id: str, action: str, request_hash: str):
    receipt = BusinessUserMutationReceipt.objects.filter(business=business, request_id=request_id).first()
    if receipt is None:
        return None
    if receipt.action != action or receipt.request_hash != request_hash:
        return Response(
            {"detail": "X-Request-ID was already used for a different business user mutation.", "code": "idempotency_conflict"},
            status=status.HTTP_409_CONFLICT,
        )
    result = receipt.result or {}
    return Response(result.get("payload"), status=int(result.get("status") or status.HTTP_200_OK))


def _store_receipt(*, business, request_id, action, request_hash, target_user_id, payload, status_code):
    BusinessUserMutationReceipt.objects.create(
        business=business,
        request_id=request_id,
        action=action,
        request_hash=request_hash,
        target_user_id=target_user_id,
        result={"status": int(status_code), "payload": payload},
    )


def _scope_payload(grant):
    return {
        "id": str(grant.id),
        "scopeKind": grant.scope_kind,
        "scopeTargetId": grant.scope_target_id,
        "scopeLabel": grant.scope_label,
    }


def _assignment_payload(assignment: BusinessModuleAssignment):
    scopes = [_scope_payload(grant) for grant in assignment.scope_grants.all().order_by("scope_kind", "scope_label")]
    primary = next((scope for scope in scopes if scope["scopeKind"] == "company"), scopes[0] if scopes else None)
    if assignment.permission_mode == BusinessModuleAssignment.PermissionMode.CUSTOM:
        custom_permissions = list(assignment.custom_permissions.filter(is_active=True).order_by("code").values_list("code", flat=True))
    else:
        custom_permissions = None
    return {
        "assignmentId": str(assignment.id),
        "revision": int(getattr(assignment, "revision", 1)),
        "module": assignment.module,
        "roleId": assignment.role.code,
        "permissionMode": assignment.permission_mode,
        "scopeKind": (primary or {}).get("scopeKind", "company"),
        "scopeLabel": (primary or {}).get("scopeLabel", "Entire business"),
        "scopeTargetId": (primary or {}).get("scopeTargetId", "*"),
        "scopes": scopes,
        **({"customPermissions": custom_permissions} if custom_permissions is not None else {}),
    }


def _platform_assignment_payload(assignment: BusinessModuleAssignment):
    custom_permissions = None
    if assignment.permission_mode == BusinessModuleAssignment.PermissionMode.CUSTOM:
        custom_permissions = list(assignment.custom_permissions.filter(is_active=True).order_by("code").values_list("code", flat=True))
    return {
        "assignmentId": str(assignment.id),
        "revision": int(getattr(assignment, "revision", 1)),
        "module": assignment.module,
        "roleId": assignment.role.code,
        "permissionMode": assignment.permission_mode,
        "scopes": [_scope_payload(grant) for grant in assignment.scope_grants.all().order_by("scope_kind", "scope_label")],
        **({"customPermissions": custom_permissions} if custom_permissions is not None else {}),
    }


def _owner_payload(*, business: BusinessAccount, request) -> dict:
    user = business.owner
    company_scope = [{"id": "owner-company", "scopeKind": "company", "scopeTargetId": "*", "scopeLabel": "Entire business"}]
    return {
        "id": str(user.pk),
        "name": user.full_name or user.get_full_name() or user.get_username(),
        "username": user.get_username(),
        "email": user.email,
        "phone": user.phone_number or "",
        "jobTitle": user.job_title or "Business Owner",
        "status": "active",
        "mfaEnabled": bool(user.two_factor_enabled),
        "lastActive": user.last_login.isoformat() if user.last_login else "Not signed in yet",
        "credentialState": "password-change-required" if user.password_change_required else ("reset-required" if not user.has_usable_password() else "ready"),
        "passwordUpdatedAt": user.last_password_change_at.isoformat() if user.last_password_change_at else None,
        "revision": 0,
        "isOwner": True,
        "isSelf": request.user.pk == user.pk,
        "canDelete": False,
        "assignments": [
        ],
        "platformAccess": [
            {"module": "documents", "roleId": "documents-manager", "scopes": company_scope},
            {"module": "zatca", "roleId": "zatca-owner", "scopes": company_scope},
        ],
    }


def _membership_can_delete(membership: BusinessMembership) -> bool:
    user = membership.user
    if user.last_login is not None:
        return False
    if membership.module_assignments.exists():
        return False
    if BusinessMembership.objects.filter(user=user).exclude(pk=membership.pk).exists():
        return False
    if BusinessAccount.objects.filter(owner=user).exists():
        return False
    return True


def _membership_payload(membership: BusinessMembership, *, request) -> dict:
    user = membership.user
    assignments = list(
        membership.module_assignments.select_related("role")
        .prefetch_related("scope_grants", "custom_permissions", "role__permissions")
        .order_by("module")
    )
    managed = []
    platform = [_platform_assignment_payload(row) for row in assignments if row.module in {"documents", "zatca"}]
    return {
        "id": str(user.pk),
        "membershipId": str(membership.pk),
        "name": user.full_name or user.get_full_name() or user.get_username(),
        "username": user.get_username(),
        "email": user.email,
        "phone": user.phone_number or "",
        "jobTitle": user.job_title or "",
        "status": membership.status,
        "mfaEnabled": bool(user.two_factor_enabled),
        "lastActive": user.last_login.isoformat() if user.last_login else ("Invitation pending" if membership.status == BusinessMembership.Status.INVITED else "Not signed in yet"),
        "invitedAt": membership.invited_at.isoformat() if membership.invited_at else None,
        "credentialState": "password-change-required" if user.password_change_required else ("reset-required" if not user.has_usable_password() else "ready"),
        "passwordUpdatedAt": user.last_password_change_at.isoformat() if user.last_password_change_at else None,
        "revision": int(membership.revision),
        "isOwner": False,
        "isSelf": request.user.pk == user.pk,
        "canDelete": _membership_can_delete(membership),
        "assignments": managed,
        "platformAccess": platform,
    }


def _directory_payload(*, business: BusinessAccount, request, directory_scope: str = "full") -> dict:
    membership_qs = BusinessMembership.objects.filter(business=business).exclude(user_id=business.owner_id)
    if directory_scope == "self":
        membership_qs = membership_qs.filter(user=request.user)
    memberships = list(
        membership_qs
        .select_related("user", "business")
        .prefetch_related(
            "module_assignments__role",
            "module_assignments__scope_grants",
            "module_assignments__custom_permissions",
            "module_assignments__role__permissions",
        )
        .order_by("user__username")
    )
    users = [_owner_payload(business=business, request=request)] if directory_scope == "full" else []
    users.extend(_membership_payload(membership, request=request) for membership in memberships)
    return {
        "business": {"id": str(business.id), "name": business.name, "slug": business.slug},
        "currentUserId": str(request.user.pk),
        "canManage": _can_manage(request=request, business=business),
        "directoryScope": directory_scope,
        "credentialPolicy": {
            "ownerCanSetPassword": True,
            "ownerCanForcePasswordChange": True,
            "mfaEnrollmentIsUserControlled": True,
            "rawPasswordsReadable": False,
        },
        "users": users,
    }


def _normalize_identity(data, *, user=None) -> dict:
    username = str(data.get("username") if "username" in data else getattr(user, "username", "") or "").strip().lower()
    email = str(data.get("email") if "email" in data else getattr(user, "email", "") or "").strip().lower()
    name = str(data.get("name") if "name" in data else getattr(user, "full_name", "") or "").strip()
    if not name:
        raise ValidationError({"name": "Name is required."})
    if not _USERNAME_RE.fullmatch(username):
        raise ValidationError({"username": "Username must be 3-32 characters using letters, numbers, dot, underscore or hyphen."})
    if not email or "@" not in email:
        raise ValidationError({"email": "Enter a valid email address."})
    qs = User.objects.all()
    if user is not None:
        qs = qs.exclude(pk=user.pk)
    if qs.filter(username__iexact=username).exists():
        raise ValidationError({"username": "This sign-in username is already used by another account."})
    if qs.filter(email__iexact=email).exists():
        raise ValidationError({"email": "This email is already used by another account."})
    return {"username": username, "email": email, "name": name}


def _validate_password(password: str, *, user) -> None:
    if not password:
        raise ValidationError({"password": "Set an initial password for this business user."})
    try:
        password_validation.validate_password(password, user=user)
    except DjangoValidationError as exc:
        raise ValidationError({"password": list(exc.messages)}) from exc


def _status_from(data, fallback: str) -> str:
    value = str(data.get("status") if "status" in data else fallback).strip().lower()
    if value not in BusinessMembership.Status.values:
        raise ValidationError({"status": "Unsupported business user status."})
    return value


def _update_global_active_state(user, *, membership: BusinessMembership, next_status: str) -> None:
    if next_status == BusinessMembership.Status.ACTIVE:
        user.is_active = True
        return
    other_access = BusinessMembership.objects.filter(
        user=user,
        status=BusinessMembership.Status.ACTIVE,
        business__is_active=True,
    ).exclude(pk=membership.pk).exists()
    owns_business = BusinessAccount.objects.filter(owner=user, is_active=True).exists()
    if not other_access and not owns_business:
        user.is_active = False


@api_view(["GET", "POST"])
@permission_classes([permissions.IsAuthenticated])
def business_users(request):
    business = resolve_access_business(request)
    if request.method == "GET":
        directory_scope = _directory_scope(request=request, business=business)
        return Response(_directory_payload(business=business, request=request, directory_scope=directory_scope))

    _require_manage(request=request, business=business)
    request_id = _request_id(request)
    action = "business-user.create"
    request_hash = _fingerprint(action, request.data)

    with transaction.atomic():
        business = BusinessAccount.objects.select_for_update().select_related("owner").get(pk=business.pk)
        replay = _replay_receipt(business=business, request_id=request_id, action=action, request_hash=request_hash)
        if replay is not None:
            return replay

        identity = _normalize_identity(request.data)
        membership_status = _status_from(request.data, BusinessMembership.Status.ACTIVE)
        user = User(
            username=identity["username"],
            email=identity["email"],
            full_name=identity["name"],
            phone_number=str(request.data.get("phone") or "").strip(),
            job_title=str(request.data.get("jobTitle") or "").strip(),
            password_change_required=bool(request.data.get("requirePasswordChange", True)),
            is_active=membership_status == BusinessMembership.Status.ACTIVE,
        )
        password = str(request.data.get("password") or "")
        _validate_password(password, user=user)
        user.set_password(password)
        user.last_password_change_at = timezone.now()
        user.full_clean()
        try:
            with transaction.atomic():
                user.save()
        except IntegrityError as exc:
            raise ValidationError({"user": "The username or email was claimed by another account while this user was being created. Reload and try again."}) from exc

        membership = BusinessMembership(business=business, user=user, invited_by=request.user, revision=1)
        membership.set_status(membership_status)
        membership.full_clean()
        membership.save()
        payload = _membership_payload(membership, request=request)
        AuditService.log(
            actor=request.user,
            action="business.user.created",
            target_type="BusinessMembership",
            target_id=membership.id,
            payload={"business_id": str(business.id), "user_id": user.pk, "status": membership.status, "credential_change_required": user.password_change_required},
            request=request,
        )
        _store_receipt(
            business=business,
            request_id=request_id,
            action=action,
            request_hash=request_hash,
            target_user_id=user.pk,
            payload=payload,
            status_code=status.HTTP_201_CREATED,
        )
        return Response(payload, status=status.HTTP_201_CREATED)


@api_view(["PATCH"])
@permission_classes([permissions.IsAuthenticated])
def business_user_detail(request, user_id: int):
    business = resolve_access_business(request)
    _require_manage(request=request, business=business)
    if business.owner_id == user_id:
        raise ValidationError({"user": "The Business Owner identity is managed through account/profile security workflows."})
    request_id = _request_id(request)
    action = "business-user.update"
    request_hash = _fingerprint(action, {**dict(request.data), "target_user_id": user_id})

    with transaction.atomic():
        business = BusinessAccount.objects.select_for_update().get(pk=business.pk)
        replay = _replay_receipt(business=business, request_id=request_id, action=action, request_hash=request_hash)
        if replay is not None:
            return replay
        membership = (
            BusinessMembership.objects.select_for_update().select_related("user")
            .filter(business=business, user_id=user_id)
            .first()
        )
        if membership is None:
            return Response({"detail": "Business user not found."}, status=status.HTTP_404_NOT_FOUND)
        expected_revision = request.data.get("expectedRevision")
        if expected_revision is None:
            raise ValidationError({"expectedRevision": "The current business-user revision is required."})
        try:
            expected_revision = int(expected_revision)
        except (TypeError, ValueError) as exc:
            raise ValidationError({"expectedRevision": "Revision must be an integer."}) from exc
        if expected_revision != membership.revision:
            return Response(
                {"detail": "This business user changed after the editor was opened.", "code": "revision_conflict", "currentRevision": membership.revision},
                status=status.HTTP_409_CONFLICT,
            )

        user = membership.user
        if request.user.pk == user.pk and str(request.data.get("status") or membership.status) in {BusinessMembership.Status.SUSPENDED, BusinessMembership.Status.ARCHIVED}:
            raise ValidationError({"status": "You cannot suspend or archive your own current business access."})
        if BusinessMembership.objects.filter(user=user).exclude(pk=membership.pk).exists() or BusinessAccount.objects.filter(owner=user).exists():
            username_change = "username" in request.data and str(request.data.get("username") or "").strip().lower() != str(user.username or "").strip().lower()
            email_change = "email" in request.data and str(request.data.get("email") or "").strip().lower() != str(user.email or "").strip().lower()
            if username_change or email_change:
                raise ValidationError({"user": "This legacy identity participates in another business. Change sign-in identity from the account security workflow instead."})

        identity = _normalize_identity(request.data, user=user)
        member_status = _status_from(request.data, membership.status)
        user.username = identity["username"]
        user.email = identity["email"]
        user.full_name = identity["name"]
        user.phone_number = str(request.data.get("phone", user.phone_number) or "").strip()
        user.job_title = str(request.data.get("jobTitle", user.job_title) or "").strip()

        password = request.data.get("password")
        password_changed = password is not None and str(password) != ""
        if password_changed:
            password = str(password)
            _validate_password(password, user=user)
            user.set_password(password)
            user.last_password_change_at = timezone.now()
            user.password_change_required = bool(request.data.get("requirePasswordChange", True))
        elif "requirePasswordChange" in request.data:
            user.password_change_required = bool(request.data.get("requirePasswordChange"))

        if "mfaEnabled" in request.data and bool(request.data.get("mfaEnabled")) != bool(user.two_factor_enabled):
            raise ValidationError({"mfaEnabled": "MFA enrollment belongs to the user's security workflow and cannot be toggled by a business owner."})

        if member_status != membership.status:
            membership.set_status(member_status)
        _update_global_active_state(user, membership=membership, next_status=member_status)
        user.full_clean()
        try:
            with transaction.atomic():
                user.save()
        except IntegrityError as exc:
            raise ValidationError({"user": "The username or email was claimed by another account while this user was being updated. Reload and try again."}) from exc
        membership.revision += 1
        membership.full_clean()
        membership.save()
        payload = _membership_payload(membership, request=request)
        AuditService.log(
            actor=request.user,
            action="business.user.updated",
            target_type="BusinessMembership",
            target_id=membership.id,
            payload={"business_id": str(business.id), "user_id": user.pk, "status": membership.status, "revision": membership.revision, "password_changed": password_changed},
            request=request,
        )
        _store_receipt(
            business=business,
            request_id=request_id,
            action=action,
            request_hash=request_hash,
            target_user_id=user.pk,
            payload=payload,
            status_code=status.HTTP_200_OK,
        )
        return Response(payload)


@api_view(["POST"])
@permission_classes([permissions.IsAuthenticated])
def business_user_delete_unused(request, user_id: int):
    business = resolve_access_business(request)
    _require_manage(request=request, business=business)
    if business.owner_id == user_id or request.user.pk == user_id:
        raise ValidationError({"user": "The owner or current signed-in identity cannot be deleted here."})
    request_id = _request_id(request)
    action = "business-user.delete-unused"
    request_hash = _fingerprint(action, {**dict(request.data), "target_user_id": user_id})

    with transaction.atomic():
        business = BusinessAccount.objects.select_for_update().get(pk=business.pk)
        replay = _replay_receipt(business=business, request_id=request_id, action=action, request_hash=request_hash)
        if replay is not None:
            return replay
        membership = BusinessMembership.objects.select_for_update().select_related("user").filter(business=business, user_id=user_id).first()
        if membership is None:
            return Response({"detail": "Business user not found."}, status=status.HTTP_404_NOT_FOUND)
        expected_revision = request.data.get("expectedRevision")
        try:
            expected_revision = int(expected_revision)
        except (TypeError, ValueError) as exc:
            raise ValidationError({"expectedRevision": "The current business-user revision is required."}) from exc
        if expected_revision != membership.revision:
            return Response({"detail": "This business user changed after the editor was opened.", "code": "revision_conflict", "currentRevision": membership.revision}, status=status.HTTP_409_CONFLICT)
        if not _membership_can_delete(membership):
            return Response(
                {"detail": "This identity has access or activity that must be retained. Archive the user instead.", "code": "archive_required"},
                status=status.HTTP_409_CONFLICT,
            )

        user = membership.user
        target_name = user.full_name or user.get_username()
        membership_id = membership.id
        try:
            with transaction.atomic():
                membership.delete()
                user.delete()
        except ProtectedError:
            return Response(
                {"detail": "Historical records reference this identity. Archive the user instead of deleting it.", "code": "archive_required"},
                status=status.HTTP_409_CONFLICT,
            )
        payload = {"deleted": True, "userId": str(user_id)}
        AuditService.log(
            actor=request.user,
            action="business.user.deleted-unused",
            target_type="BusinessMembership",
            target_id=membership_id,
            payload={"business_id": str(business.id), "user_id": user_id, "name": target_name, "unused_identity": True},
            request=request,
        )
        _store_receipt(
            business=business,
            request_id=request_id,
            action=action,
            request_hash=request_hash,
            target_user_id=user_id,
            payload=payload,
            status_code=status.HTTP_200_OK,
        )
        return Response(payload)
