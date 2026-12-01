from __future__ import annotations
from importlib import import_module
from apps.templates.models import Template, TemplateVersion
from apps.parties.models import BusinessParty, PartyKind
from apps.documents.models import (
    BusinessAccount,
    Document,
    DocumentDefinition,
    DocumentSequence,
)
from apps.documents.enums import DocumentStatus
from apps.billing.models import BillingPlan, BillingPlanFamily, BillingSubscription
from rest_framework.test import APIClient
from django.core.files.uploadedfile import SimpleUploadedFile
from django.contrib.auth import get_user_model
from django.apps import apps as django_apps
import pytest

import os
from decimal import Decimal
from types import SimpleNamespace
from uuid import uuid4

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings.test")


# =========================================================
# GLOBAL TEST ENVIRONMENT
# =========================================================

@pytest.fixture
def generic_billing_catalog(db):
    """Seed the frozen Generic Billing catalog for migration-free focused tests."""

    migration = import_module("apps.billing.migrations.0005_generic_billing_domain_foundation")
    migration.seed_generic_catalog(django_apps, None)


@pytest.fixture(autouse=True)
def isolated_media_root(settings, tmp_path):
    """
    Keep all file-based tests isolated from the real media folder.
    """
    media_root = tmp_path / "test_media"
    media_root.mkdir(parents=True, exist_ok=True)
    settings.MEDIA_ROOT = str(media_root)
    return media_root


# =========================================================
# USERS / CLIENTS
# =========================================================

@pytest.fixture
def user(db):
    User = get_user_model()
    return User.objects.create_user(
        username=f"user_{uuid4().hex[:8]}",
        email=f"{uuid4().hex[:8]}@example.com",
        password="testpass123",
        full_name="Test User",
    )


@pytest.fixture
def other_user(db):
    User = get_user_model()
    return User.objects.create_user(
        username=f"other_{uuid4().hex[:8]}",
        email=f"{uuid4().hex[:8]}@example.com",
        password="testpass123",
        full_name="Other User",
    )


@pytest.fixture
def api_client():
    return APIClient()


@pytest.fixture
def authed_client(api_client, user):
    api_client.force_authenticate(user=user)
    return api_client


@pytest.fixture
def auth_client_factory(db):
    def make(*, user, business=None):
        if business is not None:
            general, _ = BillingPlan.objects.get_or_create(
                slug="test-general-access",
                defaults={"family": BillingPlanFamily.GENERAL, "name": "Test General Access"},
            )
            zatca, _ = BillingPlan.objects.get_or_create(
                slug="test-zatca-access",
                defaults={"family": BillingPlanFamily.ZATCA, "name": "Test ZATCA Access"},
            )
            BillingSubscription.objects.get_or_create(
                user=user,
                business=business,
                defaults={"general_plan": general, "zatca_plan": zatca, "selected_by": user},
            )
        client = APIClient()
        client.force_authenticate(user=user)
        if business is not None:
            client.defaults["HTTP_X_BUSINESS_ID"] = str(business.id)
        return client

    return make


# =========================================================
# BUSINESSES
# =========================================================

@pytest.fixture
def business_factory(db):
    def make(*, owner, name: str | None = None, is_active: bool = True):
        suffix = uuid4().hex[:8]
        business_name = name or f"Business {suffix}"
        return BusinessAccount.objects.create(
            owner=owner,
            name=business_name,
            slug=f"business-{suffix}",
            legal_name=business_name,
            default_currency="SAR",
            timezone="Asia/Riyadh",
            is_active=is_active,
            metadata={},
        )

    return make


@pytest.fixture
def business(user, business_factory):
    return business_factory(owner=user, name="Primary Business")


@pytest.fixture
def second_business_same_owner(user, business_factory):
    return business_factory(owner=user, name="Second Business")


@pytest.fixture
def foreign_business(other_user, business_factory):
    return business_factory(owner=other_user, name="Foreign Business")


@pytest.fixture
def business_headers(business):
    return {"HTTP_X_BUSINESS_ID": str(business.id)}


@pytest.fixture
def second_business_headers(second_business_same_owner):
    return {"HTTP_X_BUSINESS_ID": str(second_business_same_owner.id)}


@pytest.fixture
def billing_enabled_business(user, business):
    general, _ = BillingPlan.objects.get_or_create(
        slug="test-general-access",
        defaults={"family": BillingPlanFamily.GENERAL, "name": "Test General Access"},
    )
    zatca, _ = BillingPlan.objects.get_or_create(
        slug="test-zatca-access",
        defaults={"family": BillingPlanFamily.ZATCA, "name": "Test ZATCA Access"},
    )
    BillingSubscription.objects.get_or_create(
        user=user,
        business=business,
        defaults={
            "general_plan": general,
            "zatca_plan": zatca,
            "general_access_active": True,
            "zatca_access_active": True,
            "selected_by": user,
        },
    )
    return business


@pytest.fixture
def authed_business_client(auth_client_factory, user, business, billing_enabled_business):
    return auth_client_factory(user=user, business=business)


@pytest.fixture
def second_business_client(auth_client_factory, user, second_business_same_owner):
    return auth_client_factory(user=user, business=second_business_same_owner)


# =========================================================
# DOCUMENT DEFINITIONS / SEQUENCES
# =========================================================

@pytest.fixture
def definition_factory(db):
    def make(
        *,
        code: str = "vat_invoice",
        name: str | None = None,
        capabilities: dict | None = None,
        is_enabled: bool = True,
    ):
        definition, _ = DocumentDefinition.objects.update_or_create(
            code=code,
            defaults=dict(
            name=name or code.replace("_", " ").title(),
            description="Test definition",
            module_path=f"rust://documents/{code}",
            schema_version="1.0.0",
            category="general",
            is_enabled=is_enabled,
            capabilities=capabilities or {
                "allowed_output_formats": ["pdf", "docx"]},
            ),
        )
        return definition

    return make


@pytest.fixture
def vat_definition(definition_factory):
    return definition_factory(code="vat_invoice", name="VAT Invoice")


@pytest.fixture
def quotation_definition(definition_factory):
    return definition_factory(code="quotation", name="Quotation")


@pytest.fixture
def receipt_definition(definition_factory):
    return definition_factory(code="receipt_voucher", name="Receipt Voucher")


@pytest.fixture
def credit_note_definition(definition_factory):
    return definition_factory(code="credit_note", name="Credit Note")


@pytest.fixture
def sequence_factory(db):
    def make(
        *,
        business,
        definition,
        prefix: str = "INV",
        reset_yearly: bool = False,
        is_active: bool = True,
    ):
        return DocumentSequence.objects.create(
            business=business,
            definition=definition,
            prefix=prefix,
            separator="-",
            padding=4,
            reset_yearly=reset_yearly,
            is_active=is_active,
            metadata={},
        )

    return make


@pytest.fixture
def vat_sequence(business, vat_definition, sequence_factory):
    return sequence_factory(
        business=business,
        definition=vat_definition,
        prefix="INV",
    )


@pytest.fixture
def quotation_sequence(business, quotation_definition, sequence_factory):
    return sequence_factory(
        business=business,
        definition=quotation_definition,
        prefix="QUO",
    )


@pytest.fixture
def receipt_sequence(business, receipt_definition, sequence_factory):
    return sequence_factory(
        business=business,
        definition=receipt_definition,
        prefix="RCV",
    )


@pytest.fixture
def credit_note_sequence(business, credit_note_definition, sequence_factory):
    return sequence_factory(
        business=business,
        definition=credit_note_definition,
        prefix="CRN",
    )


# =========================================================
# TEMPLATES
# =========================================================

@pytest.fixture
def template_file():
    return SimpleUploadedFile(
        "template.docx",
        b"fake-docx-template",
        content_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    )


@pytest.fixture
def template_factory(db, user, template_file):
    def make(
        *,
        definition,
        name: str = "Default Template",
        locale: str = "en",
        version: int = 1,
        is_active: bool = True,
        is_published: bool = True,
        created_by=None,
    ):
        template = Template.objects.create(
            definition=definition,
            name=name,
            locale=locale,
            renderer="docx",
            description="Test template",
            is_active=is_active,
        )

        template_version = TemplateVersion.objects.create(
            template=template,
            version=version,
            file=template_file,
            variables_manifest={},
            schema_version="1.0.0",
            changelog="Initial test version",
            is_published=is_published,
            created_by=created_by or user,
        )
        return template, template_version

    return make


@pytest.fixture
def vat_template_version(vat_definition, template_factory):
    _template, version = template_factory(
        definition=vat_definition,
        name="VAT Template",
    )
    return version


# =========================================================
# PARTIES
# =========================================================

@pytest.fixture
def party_factory(db):
    def make(
        *,
        business,
        created_by,
        kind,
        code: str | None = None,
        name: str | None = None,
        is_active: bool = True,
        is_default: bool = False,
    ):
        suffix = uuid4().hex[:6]
        return BusinessParty.objects.create(
            business=business,
            created_by=created_by,
            kind=kind,
            accounting_customer=kind == PartyKind.BUYER,
            accounting_supplier=kind != PartyKind.BUYER,
            code=code or f"{kind.lower()}-{suffix}",
            name=name or f"{kind.title()} Party {suffix}",
            email=f"{suffix}@example.com",
            is_active=is_active,
            is_default=is_default,
            metadata={},
        )

    return make


@pytest.fixture
def seller_party(business, user, party_factory):
    return party_factory(
        business=business,
        created_by=user,
        kind=PartyKind.SELLER,
        code=f"seller-{uuid4().hex[:6]}",
        name="Seller Party",
    )


@pytest.fixture
def buyer_party(business, user, party_factory):
    return party_factory(
        business=business,
        created_by=user,
        kind=PartyKind.BUYER,
        code=f"buyer-{uuid4().hex[:6]}",
        name="Buyer Party",
    )


@pytest.fixture
def foreign_party(foreign_business, other_user, party_factory):
    return party_factory(
        business=foreign_business,
        created_by=other_user,
        kind=PartyKind.BUYER,
        code=f"foreign-{uuid4().hex[:6]}",
        name="Foreign Party",
    )


# =========================================================
# DOCUMENTS
# =========================================================

@pytest.fixture
def document_factory(db):
    def make(
        *,
        business,
        created_by,
        definition,
        template_version=None,
        seller_party=None,
        buyer_party=None,
        title: str | None = None,
        document_number: str = "",
        status: str = DocumentStatus.DRAFT,
        currency: str = "SAR",
        total_amount: Decimal | str = Decimal("100.00"),
        paid_amount: Decimal | str = Decimal("0.00"),
        credited_amount: Decimal | str = Decimal("0.00"),
        debited_amount: Decimal | str = Decimal("0.00"),
        input_payload: dict | None = None,
        normalized_payload: dict | None = None,
        computed_snapshot: dict | None = None,
        ui_state: dict | None = None,
        metadata: dict | None = None,
        is_locked: bool = False,
        issue_date=None,
        due_date=None,
    ):
        total_amount = Decimal(str(total_amount))
        paid_amount = Decimal(str(paid_amount))
        credited_amount = Decimal(str(credited_amount))
        debited_amount = Decimal(str(debited_amount))

        doc = Document.objects.create(
            business=business,
            created_by=created_by,
            definition=definition,
            template_version=template_version,
            seller_party=seller_party,
            buyer_party=buyer_party,
            title=title or definition.name,
            document_number=document_number,
            status=status,
            is_locked=is_locked,
            issue_date=issue_date,
            due_date=due_date,
            currency=currency,
            input_payload=input_payload or {},
            normalized_payload=normalized_payload or {},
            computed_snapshot=computed_snapshot or {},
            ui_state=ui_state or {},
            subtotal_amount=total_amount,
            discount_amount=Decimal("0.00"),
            tax_amount=Decimal("0.00"),
            total_amount=total_amount,
            paid_amount=paid_amount,
            credited_amount=credited_amount,
            debited_amount=debited_amount,
            outstanding_amount=total_amount - paid_amount - credited_amount + debited_amount,
            metadata=metadata or {},
        )
        return doc

    return make


@pytest.fixture
def vat_document(
    business,
    user,
    vat_definition,
    vat_template_version,
    seller_party,
    buyer_party,
    document_factory,
):
    return document_factory(
        business=business,
        created_by=user,
        definition=vat_definition,
        template_version=vat_template_version,
        seller_party=seller_party,
        buyer_party=buyer_party,
        document_number="INV-0001",
        total_amount=Decimal("100.00"),
        input_payload={"customer": "Test Customer"},
        normalized_payload={"customer": "Test Customer"},
    )


# =========================================================
# GENERATION HELPERS
# =========================================================

@pytest.fixture
def fake_generator_result():
    return SimpleNamespace(
        content=b"%PDF-1.4 fake-pdf",
        filename="generated.pdf",
        mime_type="application/pdf",
        kind="pdf",
        metadata={"source": "test"},
    )
