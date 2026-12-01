from __future__ import annotations

import pytest

from apps.business_access.models import (
    BusinessAssignmentMutationReceipt,
    BusinessMembership,
    BusinessModuleAssignment,
)


def _company_scope():
    return [{"scopeKind": "company", "scopeTargetId": "*", "scopeLabel": "Entire business"}]


@pytest.mark.django_db
def test_owner_replaces_assignments_idempotently_with_revision_guards(auth_client_factory, business, django_user_model):
    user = django_user_model.objects.create_user(username="scope.operator", email="scope.operator@example.com", password="Member!Pass123")
    membership = BusinessMembership.objects.create(business=business, user=user, status=BusinessMembership.Status.ACTIVE, invited_by=business.owner)
    client = auth_client_factory(user=business.owner, business=business)
    payload = {
        "expectedMembershipRevision": membership.revision,
        "assignments": [{
            "module": "documents",
            "roleId": "documents-viewer",
            "expectedRevision": 0,
            "permissionMode": "custom",
            "customPermissions": ["documents.view"],
            "scopes": _company_scope(),
        }],
        "removedAssignmentRevisions": {},
    }
    response = client.put(
        f"/api/v1/business-admin/users/{user.pk}/assignments/",
        payload,
        format="json",
        HTTP_X_REQUEST_ID="upgrade67-assign-1",
    )
    assert response.status_code == 200
    assert response.json()["changedModules"] == ["documents"]
    membership.refresh_from_db()
    assert membership.revision == 2
    assignment = BusinessModuleAssignment.objects.get(membership=membership, module="documents")
    assert assignment.revision == 1
    assert assignment.permission_mode == "custom"
    assert list(assignment.custom_permissions.values_list("code", flat=True)) == ["documents.view"]
    assert BusinessAssignmentMutationReceipt.objects.filter(business=business, request_id="upgrade67-assign-1").exists()

    replay = client.put(
        f"/api/v1/business-admin/users/{user.pk}/assignments/",
        payload,
        format="json",
        HTTP_X_REQUEST_ID="upgrade67-assign-1",
    )
    assert replay.status_code == 200
    assert BusinessModuleAssignment.objects.filter(membership=membership, module="documents").count() == 1
    membership.refresh_from_db()
    assert membership.revision == 2


@pytest.mark.django_db
def test_assignment_update_and_removal_reject_stale_revisions(auth_client_factory, business, django_user_model):
    user = django_user_model.objects.create_user(username="revision.scope", email="revision.scope@example.com", password="Member!Pass123")
    membership = BusinessMembership.objects.create(business=business, user=user, status=BusinessMembership.Status.ACTIVE, invited_by=business.owner)
    client = auth_client_factory(user=business.owner, business=business)
    first = client.put(
        f"/api/v1/business-admin/users/{user.pk}/assignments/",
        {"expectedMembershipRevision": 1, "assignments": [{"module": "documents", "roleId": "documents-viewer", "expectedRevision": 0, "scopes": _company_scope()}], "removedAssignmentRevisions": {}},
        format="json",
        HTTP_X_REQUEST_ID="upgrade67-revision-create",
    )
    assert first.status_code == 200

    stale_membership = client.put(
        f"/api/v1/business-admin/users/{user.pk}/assignments/",
        {"expectedMembershipRevision": 1, "assignments": [{"module": "documents", "roleId": "documents-manager", "expectedRevision": 1, "scopes": _company_scope()}], "removedAssignmentRevisions": {}},
        format="json",
        HTTP_X_REQUEST_ID="upgrade67-stale-membership",
    )
    assert stale_membership.status_code == 409
    assert stale_membership.json()["code"] == "membership_revision_conflict"

    stale_assignment = client.put(
        f"/api/v1/business-admin/users/{user.pk}/assignments/",
        {"expectedMembershipRevision": 2, "assignments": [{"module": "documents", "roleId": "documents-manager", "expectedRevision": 0, "scopes": _company_scope()}], "removedAssignmentRevisions": {}},
        format="json",
        HTTP_X_REQUEST_ID="upgrade67-stale-assignment",
    )
    assert stale_assignment.status_code == 409
    assert stale_assignment.json()["code"] == "assignment_revision_conflict"

    missing_remove_revision = client.put(
        f"/api/v1/business-admin/users/{user.pk}/assignments/",
        {"expectedMembershipRevision": 2, "assignments": [], "removedAssignmentRevisions": {}},
        format="json",
        HTTP_X_REQUEST_ID="upgrade67-remove-missing-revision",
    )
    assert missing_remove_revision.status_code == 400


@pytest.mark.django_db
def test_platform_scope_contract_fails_closed(auth_client_factory, business, django_user_model):
    user = django_user_model.objects.create_user(username="bad.scope", email="bad.scope@example.com", password="Member!Pass123")
    BusinessMembership.objects.create(business=business, user=user, status=BusinessMembership.Status.ACTIVE, invited_by=business.owner)
    client = auth_client_factory(user=business.owner, business=business)

    narrowed_documents = client.put(
        f"/api/v1/business-admin/users/{user.pk}/assignments/",
        {"expectedMembershipRevision": 1, "assignments": [{"module": "documents", "roleId": "documents-viewer", "expectedRevision": 0, "scopes": [{"scopeKind": "branch", "scopeTargetId": "branch-1", "scopeLabel": "Branch 1"}]}], "removedAssignmentRevisions": {}},
        format="json",
        HTTP_X_REQUEST_ID="upgrade67-docs-scope-denied",
    )
    assert narrowed_documents.status_code == 400

    mixed_company = client.put(
        f"/api/v1/business-admin/users/{user.pk}/assignments/",
        {"expectedMembershipRevision": 1, "assignments": [{"module": "zatca", "roleId": "zatca-viewer", "expectedRevision": 0, "scopes": _company_scope() + [{"scopeKind": "branch", "scopeTargetId": "*", "scopeLabel": "All branches"}]}], "removedAssignmentRevisions": {}},
        format="json",
        HTTP_X_REQUEST_ID="upgrade67-mixed-scope-denied",
    )
    assert mixed_company.status_code == 400


@pytest.mark.django_db
def test_owner_assignment_is_implicit_and_regular_member_cannot_manage(api_client, auth_client_factory, business, django_user_model):
    owner_client = auth_client_factory(user=business.owner, business=business)
    denied_owner = owner_client.put(
        f"/api/v1/business-admin/users/{business.owner_id}/assignments/",
        {"expectedMembershipRevision": 1, "assignments": [], "removedAssignmentRevisions": {}},
        format="json",
        HTTP_X_REQUEST_ID="upgrade67-owner-implicit",
    )
    assert denied_owner.status_code == 403

    member = django_user_model.objects.create_user(username="ordinary.member", email="ordinary.member@example.com", password="Member!Pass123")
    BusinessMembership.objects.create(business=business, user=member, status=BusinessMembership.Status.ACTIVE, invited_by=business.owner)
    api_client.force_authenticate(user=member)
    assert api_client.get("/api/v1/business-admin/assignments/", HTTP_X_BUSINESS_ID=str(business.id)).status_code == 403
