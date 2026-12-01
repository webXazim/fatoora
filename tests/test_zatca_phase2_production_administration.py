from __future__ import annotations

from types import SimpleNamespace

import pytest
from django.contrib.auth import get_user_model
from rest_framework import serializers

from apps.api.v1.views.zatca import _user_can_manage_zatca_cutover, _user_can_manage_zatca_setup
from apps.zatca.api.serializers import ZatcaIntegrationProfileSerializer
from apps.zatca.enums import ZatcaEnvironment, ZatcaTransportMode
from apps.zatca.models import ZatcaIntegrationProfile


@pytest.mark.django_db
def test_zatca_administration_permissions_are_owner_or_explicit_authority(user, other_user, business):
    assert _user_can_manage_zatca_setup(user, business=business) is True
    assert _user_can_manage_zatca_cutover(user, business=business) is True
    assert _user_can_manage_zatca_setup(other_user, business=business) is False
    assert _user_can_manage_zatca_cutover(other_user, business=business) is False


@pytest.mark.django_db
def test_zatca_administration_permissions_do_not_grant_staff_cross_tenant_access(business):
    User = get_user_model()
    staff = User.objects.create_user(
        username="zatca_admin_staff",
        email="zatca-admin-staff@example.com",
        password="testpass123",
        is_staff=True,
    )

    assert _user_can_manage_zatca_setup(staff, business=business) is False
    assert _user_can_manage_zatca_cutover(staff, business=business) is False


@pytest.mark.django_db
def test_profile_serializer_rejects_raw_metadata_writes(business):
    serializer = ZatcaIntegrationProfileSerializer(
        data={
            "environment": ZatcaEnvironment.PRODUCTION,
            "transport_mode": ZatcaTransportMode.DISABLED,
            "solution_name": "CS Fatoora EGS",
            "device_id": "EGS-NEW",
            "phase2_enabled": False,
            "is_active": False,
            "metadata": {"branch_name": "Injected branch"},
        },
        context={"business": business},
    )

    assert serializer.is_valid() is False
    assert "metadata" in serializer.errors


@pytest.mark.django_db
def test_profile_environment_is_immutable(business):
    profile = ZatcaIntegrationProfile.objects.create(
        business=business,
        environment=ZatcaEnvironment.PRODUCTION,
        transport_mode=ZatcaTransportMode.DISABLED,
        solution_name="CS Fatoora EGS",
        device_id="EGS-PROD",
        phase2_enabled=False,
        is_active=False,
    )
    serializer = ZatcaIntegrationProfileSerializer(
        profile,
        data={"environment": ZatcaEnvironment.SANDBOX},
        partial=True,
        context={"business": business},
    )

    assert serializer.is_valid() is False
    assert "environment" in serializer.errors


@pytest.mark.django_db
def test_egs_identity_locks_after_onboarding_starts(business):
    profile = ZatcaIntegrationProfile.objects.create(
        business=business,
        environment=ZatcaEnvironment.PRODUCTION,
        transport_mode=ZatcaTransportMode.DISABLED,
        onboarding_status="in_progress",
        solution_name="CS Fatoora EGS",
        device_id="EGS-PROD",
        phase2_enabled=False,
        is_active=False,
        metadata={"branch_name": "Riyadh"},
    )
    serializer = ZatcaIntegrationProfileSerializer(
        profile,
        data={"device_id": "EGS-REWRITTEN", "branch_name": "Jeddah"},
        partial=True,
        context={"business": business},
    )

    assert serializer.is_valid() is False
    assert "device_id" in serializer.errors
    assert "branch_name" in serializer.errors


@pytest.mark.django_db
def test_replacement_egs_can_be_active_for_onboarding_alongside_existing_egs(business):
    ZatcaIntegrationProfile.objects.create(
        business=business,
        environment=ZatcaEnvironment.PRODUCTION,
        transport_mode=ZatcaTransportMode.DISABLED,
        solution_name="Existing EGS",
        device_id="EGS-ONE",
        phase2_enabled=False,
        is_active=True,
    )
    serializer = ZatcaIntegrationProfileSerializer(
        data={
            "environment": ZatcaEnvironment.PRODUCTION,
            "transport_mode": ZatcaTransportMode.DISABLED,
            "solution_name": "Replacement EGS",
            "device_id": "EGS-TWO",
            "phase2_enabled": False,
            "is_active": True,
        },
        context={"business": business},
    )

    assert serializer.is_valid() is True, serializer.errors
    replacement = serializer.save(business=business)
    assert replacement.is_active is True
