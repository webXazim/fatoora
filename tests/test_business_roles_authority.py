from __future__ import annotations

import pytest

from apps.business_access.models import (
    BusinessAccessPolicy,
    BusinessMembership,
    BusinessModuleAssignment,
    BusinessModuleRole,
    BusinessRoleMutationReceipt,
)


@pytest.mark.django_db
def test_owner_reads_exact_five_module_role_catalog(auth_client_factory, business):
    client = auth_client_factory(user=business.owner, business=business)
    response = client.get("/api/v1/business-admin/roles/")
    assert response.status_code == 200
    payload = response.json()
    modules = {row["id"]: row for row in payload["modules"]}
    assert set(modules) == {"documents", "zatca"}
    assert len(modules["documents"]["permissions"]) == 4
    assert len(modules["documents"]["roles"]) == 3
    assert len(modules["zatca"]["permissions"]) == 18
    assert len(modules["zatca"]["roles"]) == 4


@pytest.mark.django_db
def test_custom_role_create_is_idempotent_and_revision_protected(auth_client_factory, business):
    client = auth_client_factory(user=business.owner, business=business)
    payload = {
        "module": "documents",
        "label": "Document Reviewer",
        "description": "Review and export documents.",
        "permissions": ["documents.view", "documents.export"],
    }
    created = client.post("/api/v1/business-admin/roles/", payload, format="json", HTTP_X_REQUEST_ID="upgrade66-role-create-1")
    assert created.status_code == 201
    role = created.json()
    assert role["revision"] == 1
    assert role["system"] is False
    assert BusinessRoleMutationReceipt.objects.filter(business=business, request_id="upgrade66-role-create-1").exists()

    replay = client.post("/api/v1/business-admin/roles/", payload, format="json", HTTP_X_REQUEST_ID="upgrade66-role-create-1")
    assert replay.status_code == 201
    assert replay.json()["id"] == role["id"]
    assert BusinessModuleRole.objects.filter(business=business, module="documents", label="Document Reviewer").count() == 1

    updated = client.patch(
        f'/api/v1/business-admin/roles/{role["id"]}/',
        {"expectedRevision": 1, "label": "Senior Document Reviewer", "permissions": ["documents.view", "documents.export"]},
        format="json",
        HTTP_X_REQUEST_ID="upgrade66-role-update-1",
    )
    assert updated.status_code == 200
    assert updated.json()["revision"] == 2

    stale = client.patch(
        f'/api/v1/business-admin/roles/{role["id"]}/',
        {"expectedRevision": 1, "label": "Stale overwrite"},
        format="json",
        HTTP_X_REQUEST_ID="upgrade66-role-update-2",
    )
    assert stale.status_code == 409
    assert stale.json()["code"] == "revision_conflict"


@pytest.mark.django_db
def test_active_member_can_read_roles_but_cannot_manage(api_client, business, django_user_model):
    member = django_user_model.objects.create_user(username="role.member", email="role.member@example.com", password="Member!Pass123")
    BusinessMembership.objects.create(business=business, user=member, status=BusinessMembership.Status.ACTIVE, invited_by=business.owner)
    api_client.force_authenticate(user=member)
    headers = {"HTTP_X_BUSINESS_ID": str(business.id)}
    assert api_client.get("/api/v1/business-admin/roles/", **headers).status_code == 200
    denied = api_client.post(
        "/api/v1/business-admin/roles/",
        {"module": "documents", "label": "Nope", "permissions": ["documents.view"]},
        format="json",
        HTTP_X_REQUEST_ID="upgrade66-member-create",
        **headers,
    )
    assert denied.status_code == 403


@pytest.mark.django_db
def test_system_role_is_immutable_and_assigned_custom_role_cannot_archive(auth_client_factory, business, django_user_model):
    client = auth_client_factory(user=business.owner, business=business)
    snapshot = client.get("/api/v1/business-admin/roles/").json()
    documents = next(row for row in snapshot["modules"] if row["id"] == "documents")
    system_role = next(row for row in documents["roles"] if row["system"])
    denied = client.patch(
        f'/api/v1/business-admin/roles/{system_role["id"]}/',
        {"expectedRevision": system_role["revision"], "label": "Changed"},
        format="json",
        HTTP_X_REQUEST_ID="upgrade66-system-edit",
    )
    assert denied.status_code == 403

    created = client.post(
        "/api/v1/business-admin/roles/",
        {"module": "documents", "label": "Assigned Reviewer", "permissions": ["documents.view"]},
        format="json",
        HTTP_X_REQUEST_ID="upgrade66-assigned-create",
    ).json()
    role = BusinessModuleRole.objects.get(pk=created["id"])
    user = django_user_model.objects.create_user(username="assigned.role", email="assigned.role@example.com", password="Member!Pass123")
    membership = BusinessMembership.objects.create(business=business, user=user, status=BusinessMembership.Status.ACTIVE, invited_by=business.owner)
    BusinessModuleAssignment.objects.create(membership=membership, module="documents", role=role)
    blocked = client.post(
        f'/api/v1/business-admin/roles/{created["id"]}/archive/',
        {"expectedRevision": created["revision"]},
        format="json",
        HTTP_X_REQUEST_ID="upgrade66-assigned-archive",
    )
    assert blocked.status_code == 403


@pytest.mark.django_db
def test_privileged_mfa_policy_is_revision_protected(auth_client_factory, business):
    client = auth_client_factory(user=business.owner, business=business)
    snapshot = client.get("/api/v1/business-admin/roles/").json()
    revision = snapshot["policy"]["revision"]
    response = client.patch(
        "/api/v1/business-admin/roles/policy/",
        {"expectedRevision": revision, "requireMfaForPrivilegedUsers": False},
        format="json",
        HTTP_X_REQUEST_ID="upgrade66-policy-1",
    )
    assert response.status_code == 200
    assert response.json()["revision"] == revision + 1
    policy = BusinessAccessPolicy.objects.get(business=business)
    assert policy.require_mfa_for_privileged_users is False

    stale = client.patch(
        "/api/v1/business-admin/roles/policy/",
        {"expectedRevision": revision, "requireMfaForPrivilegedUsers": True},
        format="json",
        HTTP_X_REQUEST_ID="upgrade66-policy-2",
    )
    assert stale.status_code == 409
    assert stale.json()["code"] == "revision_conflict"
