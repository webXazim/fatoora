from __future__ import annotations

from types import SimpleNamespace

import pytest
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from rest_framework.exceptions import PermissionDenied

from apps.audits.models import AuditEvent
from apps.business_access.services import (
    PLATFORM_TENANT_ACCESS_PERMISSION,
    accessible_businesses_for_user,
    has_platform_tenant_access,
    resolve_access_business,
)


def _request_for(user, business_id: str):
    return SimpleNamespace(
        user=user,
        headers={"X-Business-ID": business_id},
        query_params={},
        META={"REMOTE_ADDR": "127.0.0.1", "HTTP_USER_AGENT": "u98-pytest"},
        request_id="u98-tenant-isolation-test",
    )


@pytest.mark.django_db
def test_ordinary_staff_does_not_gain_cross_tenant_visibility(foreign_business):
    User = get_user_model()
    staff = User.objects.create_user(
        username="u98_staff",
        email="u98_staff@example.com",
        password="testpass123",
        is_staff=True,
    )

    assert has_platform_tenant_access(staff) is False
    assert not accessible_businesses_for_user(staff).filter(pk=foreign_business.pk).exists()
    with pytest.raises(PermissionDenied):
        resolve_access_business(_request_for(staff, str(foreign_business.pk)))


@pytest.mark.django_db
def test_explicit_platform_tenant_permission_is_required_and_audited(foreign_business):
    User = get_user_model()
    operator = User.objects.create_user(
        username="u98_operator",
        email="u98_operator@example.com",
        password="testpass123",
        is_staff=True,
    )
    permission = Permission.objects.get(
        content_type__app_label="business_access",
        codename="platform_tenant_access",
    )
    operator.user_permissions.add(permission)
    operator = User.objects.get(pk=operator.pk)  # clear permission caches

    assert PLATFORM_TENANT_ACCESS_PERMISSION == "business_access.platform_tenant_access"
    assert has_platform_tenant_access(operator) is True

    resolved = resolve_access_business(_request_for(operator, str(foreign_business.pk)))
    assert resolved.pk == foreign_business.pk
    assert AuditEvent.objects.filter(
        actor=operator,
        action="security.platform_tenant_access",
        target_type="BusinessAccount",
        target_id=str(foreign_business.pk),
    ).exists()


@pytest.mark.django_db
def test_superuser_break_glass_cross_tenant_access_is_audited(foreign_business):
    User = get_user_model()
    superuser = User.objects.create_superuser(
        username="u98_superuser",
        email="u98_superuser@example.com",
        password="testpass123",
    )

    assert has_platform_tenant_access(superuser) is True
    resolved = resolve_access_business(_request_for(superuser, str(foreign_business.pk)))
    assert resolved.pk == foreign_business.pk
    assert AuditEvent.objects.filter(
        actor=superuser,
        action="security.platform_tenant_access",
        target_id=str(foreign_business.pk),
    ).exists()
