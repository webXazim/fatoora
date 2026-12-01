from __future__ import annotations

import pytest
from django.contrib.auth import get_user_model

from apps.zatca.services.phase2.ui_access import build_phase2_ui_access_policy


@pytest.mark.django_db
def test_phase2_business_operator_policy_hides_technical_details(user):
    policy = build_phase2_ui_access_policy(user).as_dict()

    assert policy["role"] == "business_operator"
    assert policy["can_view_business_lifecycle"] is True
    assert policy["can_manage_onboarding"] is True
    assert policy["can_view_technical_details"] is False
    assert policy["can_view_sdk_tools"] is False
    assert policy["can_view_submission_attempts"] is False
    assert policy["customer_ui_mode"] == "business"


@pytest.mark.django_db
def test_phase2_staff_policy_enables_admin_diagnostics(db):
    User = get_user_model()
    staff = User.objects.create_user(
        username="phase2_staff",
        email="phase2-staff@example.com",
        password="testpass123",
        is_staff=True,
    )

    policy = build_phase2_ui_access_policy(staff).as_dict()

    assert policy["role"] == "technical_admin"
    assert policy["can_view_technical_details"] is True
    assert policy["can_view_sdk_tools"] is True
    assert policy["can_view_advanced_readiness"] is True
    assert policy["can_view_submission_attempts"] is True
    assert policy["customer_ui_mode"] == "admin_diagnostics"


@pytest.mark.django_db
def test_phase2_business_operator_cannot_read_submission_attempt_diagnostics(user):
    from rest_framework.exceptions import PermissionDenied
    from apps.api.v1.views.zatca import _assert_phase2_submission_attempt_access

    with pytest.raises(PermissionDenied):
        _assert_phase2_submission_attempt_access(user)


@pytest.mark.django_db
def test_phase2_staff_can_read_submission_attempt_diagnostics(db):
    from apps.api.v1.views.zatca import _assert_phase2_submission_attempt_access

    User = get_user_model()
    staff = User.objects.create_user(
        username="phase2_attempt_staff",
        email="phase2-attempt-staff@example.com",
        password="testpass123",
        is_staff=True,
    )

    policy = _assert_phase2_submission_attempt_access(staff)
    assert policy.can_view_submission_attempts is True
