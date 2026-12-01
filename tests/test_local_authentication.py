import pytest
from django.contrib.auth import get_user_model
from rest_framework.test import APIClient


pytestmark = pytest.mark.django_db


def test_local_signup_creates_user_business_and_tokens():
    response = APIClient().post(
        "/api/v1/auth/signup/",
        {
            "email": "member@example.com",
            "password": "strong-password-123",
            "full_name": "Member Example",
        },
        format="json",
    )

    assert response.status_code == 201
    assert response.data["access"]
    assert response.data["refresh"]
    assert response.data["user"]["email"] == "member@example.com"

    user = get_user_model().objects.get(email="member@example.com")
    business = user.owned_business_accounts.get()
    assert business.name == "Member Example Workspace"
    assert business.is_active is True
    assert business.metadata["source"] == "default_onboarding"


def test_local_login_returns_tokens_for_existing_user():
    user = get_user_model().objects.create_user(
        username="member",
        email="member@example.com",
        password="strong-password-123",
        full_name="Member Example",
    )

    response = APIClient().post(
        "/api/v1/auth/token/",
        {"email": "member@example.com", "password": "strong-password-123"},
        format="json",
    )

    assert response.status_code == 200
    assert response.data["access"]
    assert response.data["refresh"]
    assert response.data["user"]["id"] == str(user.id)
