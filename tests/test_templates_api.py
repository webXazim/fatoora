from __future__ import annotations

from uuid import uuid4

import pytest
from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile


def _extract_list_payload(response_json):
    if isinstance(response_json, list):
        return response_json
    if isinstance(response_json, dict) and "results" in response_json:
        return response_json["results"]
    return []


@pytest.fixture
def staff_user(db):
    User = get_user_model()
    return User.objects.create_user(
        username=f"staff_{uuid4().hex[:8]}",
        email=f"staff_{uuid4().hex[:8]}@example.com",
        password="testpass123",
        full_name="Staff User",
        is_staff=True,
    )


@pytest.fixture
def staff_client(auth_client_factory, staff_user):
    return auth_client_factory(user=staff_user)


@pytest.mark.django_db
def test_templates_list_is_available_to_authenticated_user(
    authed_client,
    vat_definition,
    quotation_definition,
    template_factory,
):
    template_factory(definition=vat_definition, name="VAT Template")
    template_factory(definition=quotation_definition, name="Quotation Template")

    response = authed_client.get("/api/v1/templates/")

    assert response.status_code == 200
    items = _extract_list_payload(response.json())
    assert len(items) >= 2
    assert {item["definition_code"] for item in items} >= {vat_definition.code, quotation_definition.code}


@pytest.mark.django_db
def test_templates_list_supports_definition_code_filter(
    authed_client,
    vat_definition,
    quotation_definition,
    template_factory,
):
    template_factory(definition=vat_definition, name="VAT Template")
    template_factory(definition=quotation_definition, name="Quotation Template")

    response = authed_client.get(f"/api/v1/templates/?definition_code={vat_definition.code}")

    assert response.status_code == 200
    items = _extract_list_payload(response.json())
    assert items
    assert {item["definition_code"] for item in items} == {vat_definition.code}


@pytest.mark.django_db
def test_regular_user_cannot_create_template(authed_client, vat_definition):
    response = authed_client.post(
        "/api/v1/templates/",
        data={
            "definition": str(vat_definition.id),
            "name": "API Created Template",
            "locale": "en",
            "renderer": "docx",
            "description": "Created from API",
            "is_active": True,
        },
        format="json",
    )

    assert response.status_code == 403


@pytest.mark.django_db
def test_staff_user_can_create_template(staff_client, vat_definition):
    response = staff_client.post(
        "/api/v1/templates/",
        data={
            "definition": str(vat_definition.id),
            "name": "API Created Template",
            "locale": "en",
            "renderer": "docx",
            "description": "Created from API",
            "is_active": True,
        },
        format="json",
    )

    assert response.status_code == 201
    payload = response.json()
    assert payload["definition_code"] == vat_definition.code
    assert payload["name"] == "API Created Template"


@pytest.mark.django_db
def test_regular_user_cannot_create_template_version(authed_client, vat_definition, template_factory):
    template, _ = template_factory(definition=vat_definition, name="Versioned Template")
    test_file = SimpleUploadedFile(
        "template.docx",
        b"fake-docx-content",
        content_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    )

    response = authed_client.post(
        "/api/v1/template-versions/",
        data={
            "template": str(template.id),
            "version": 2,
            "file": test_file,
            "variables_manifest": "{}",
            "schema_version": "1.0.0",
            "changelog": "Second version",
            "is_published": True,
        },
        format="multipart",
    )

    assert response.status_code == 403


@pytest.mark.django_db
def test_staff_user_can_create_template_version(staff_client, staff_user, vat_definition, template_factory):
    template, _ = template_factory(definition=vat_definition, name="Versioned Template", created_by=staff_user)
    test_file = SimpleUploadedFile(
        "template-v2.docx",
        b"fake-docx-content-v2",
        content_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    )

    response = staff_client.post(
        "/api/v1/template-versions/",
        data={
            "template": str(template.id),
            "version": 2,
            "file": test_file,
            "variables_manifest": "{}",
            "schema_version": "1.0.0",
            "changelog": "Second version",
            "is_published": False,
        },
        format="multipart",
    )

    assert response.status_code == 201
    payload = response.json()
    assert payload["template"] == str(template.id)
    assert payload["version"] == 2
