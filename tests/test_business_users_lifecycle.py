from __future__ import annotations

import pytest

from apps.business_access.models import BusinessMembership, BusinessUserMutationReceipt


@pytest.mark.django_db
def test_owner_creates_business_user_with_hashed_password_and_idempotent_receipt(auth_client_factory, business, django_user_model):
    client = auth_client_factory(user=business.owner, business=business)
    payload = {
        "name": "Store Operator",
        "username": "store.operator",
        "email": "store.operator@example.com",
        "phone": "+966500000001",
        "jobTitle": "Storekeeper",
        "status": "active",
        "password": "N3w-Operator!Pass",
        "requirePasswordChange": True,
    }
    response = client.post("/api/v1/business-admin/users/", payload, format="json", HTTP_X_REQUEST_ID="upgrade65-create-1")
    assert response.status_code == 201
    user = django_user_model.objects.get(username="store.operator")
    assert user.password != payload["password"]
    assert user.check_password(payload["password"])
    assert user.password_change_required is True
    membership = BusinessMembership.objects.get(business=business, user=user)
    assert membership.revision == 1

    receipt = BusinessUserMutationReceipt.objects.get(business=business, request_id="upgrade65-create-1")
    assert payload["password"] not in str(receipt.result)
    assert payload["password"] not in receipt.request_hash

    replay = client.post("/api/v1/business-admin/users/", payload, format="json", HTTP_X_REQUEST_ID="upgrade65-create-1")
    assert replay.status_code == 201
    assert replay.json()["id"] == response.json()["id"]
    assert django_user_model.objects.filter(username="store.operator").count() == 1


@pytest.mark.django_db
def test_business_user_update_rejects_stale_revision(auth_client_factory, business, django_user_model):
    user = django_user_model.objects.create_user(username="revision.user", email="revision.user@example.com", password="Old-Pass!123")
    membership = BusinessMembership.objects.create(business=business, user=user, status=BusinessMembership.Status.ACTIVE, invited_by=business.owner)
    client = auth_client_factory(user=business.owner, business=business)

    first = client.patch(
        f"/api/v1/business-admin/users/{user.pk}/",
        {"expectedRevision": membership.revision, "jobTitle": "Supervisor"},
        format="json",
        HTTP_X_REQUEST_ID="upgrade65-update-1",
    )
    assert first.status_code == 200
    assert first.json()["revision"] == membership.revision + 1

    stale = client.patch(
        f"/api/v1/business-admin/users/{user.pk}/",
        {"expectedRevision": membership.revision, "jobTitle": "Old editor overwrite"},
        format="json",
        HTTP_X_REQUEST_ID="upgrade65-update-2",
    )
    assert stale.status_code == 409
    assert stale.json()["code"] == "revision_conflict"


@pytest.mark.django_db
def test_ordinary_active_member_gets_self_only_directory_snapshot(api_client, business, django_user_model):
    first = django_user_model.objects.create_user(username="member.one", email="member.one@example.com", password="Member!Pass123")
    second = django_user_model.objects.create_user(username="member.two", email="member.two@example.com", password="Member!Pass123")
    BusinessMembership.objects.create(business=business, user=first, status=BusinessMembership.Status.ACTIVE, invited_by=business.owner)
    BusinessMembership.objects.create(business=business, user=second, status=BusinessMembership.Status.ACTIVE, invited_by=business.owner)

    api_client.force_authenticate(user=first)
    response = api_client.get("/api/v1/business-admin/users/", HTTP_X_BUSINESS_ID=str(business.id))
    assert response.status_code == 200
    data = response.json()
    assert data["directoryScope"] == "self"
    assert data["canManage"] is False
    assert data["currentUserId"] == str(first.pk)
    assert [row["id"] for row in data["users"]] == [str(first.pk)]


@pytest.mark.django_db
def test_suspending_one_membership_keeps_identity_active_when_other_business_access_exists(auth_client_factory, business, business_factory, django_user_model):
    user = django_user_model.objects.create_user(username="multi.business", email="multi.business@example.com", password="Member!Pass123")
    first_membership = BusinessMembership.objects.create(business=business, user=user, status=BusinessMembership.Status.ACTIVE, invited_by=business.owner)
    second_business = business_factory(owner=business.owner, name="Second Active Company")
    BusinessMembership.objects.create(business=second_business, user=user, status=BusinessMembership.Status.ACTIVE, invited_by=business.owner)
    client = auth_client_factory(user=business.owner, business=business)

    response = client.patch(
        f"/api/v1/business-admin/users/{user.pk}/",
        {"expectedRevision": first_membership.revision, "status": "suspended"},
        format="json",
        HTTP_X_REQUEST_ID="upgrade65-suspend-1",
    )
    assert response.status_code == 200
    user.refresh_from_db()
    assert user.is_active is True
    assert response.json()["status"] == "suspended"
