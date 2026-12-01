from __future__ import annotations

from datetime import timedelta

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone

from apps.billing.models import (
    BillingInterval,
    BillingPlan,
    BillingPlanFamily,
    BillingSubscription,
    SubscriptionStatus,
)
from apps.documents.models import BusinessAccount
from apps.zatca.enums import ZatcaEnvironment, ZatcaOnboardingStatus, ZatcaTransportMode
from apps.zatca.models import ZatcaIntegrationProfile
from apps.zatca.services.phase2.config import is_phase2_production_runtime


DEFAULT_WORKSPACE_NAME = "ZATCA Testing Workspace"
DEFAULT_WORKSPACE_SLUG = "zatca-testing-workspace"
DEFAULT_VAT_NUMBER = "300000000010003"
DEFAULT_CR_NUMBER = "1010010000"


def _block_production_runtime_unless_allowed(*, allow_production_runtime: bool) -> None:
    if is_phase2_production_runtime() and not allow_production_runtime:
        raise CommandError(
            "Refusing to create or refresh ZATCA testing profiles while Phase 2 runtime is production. "
            "Use --allow-production-runtime only in a disposable/non-customer environment."
        )


def _resolve_owner(*, owner_email: str):
    User = get_user_model()
    owner_email = str(owner_email or "").strip()
    if owner_email:
        owner = User.objects.filter(email__iexact=owner_email).order_by("id").first()
        if owner is None:
            raise CommandError(f"No user found for owner email '{owner_email}'.")
        return owner
    owner = User.objects.exclude(email__icontains="example.test").order_by("id").first()
    if owner is None:
        owner = User.objects.order_by("id").first()
    if owner is None:
        raise CommandError("No users exist. Create a user before setting up a testing workspace.")
    return owner


def _ensure_business(*, owner, name: str, slug: str) -> BusinessAccount:
    business, _ = BusinessAccount.objects.update_or_create(
        slug=slug,
        defaults={
            "owner": owner,
            "name": name,
            "legal_name": "ZATCA Testing Workspace LLC",
            "vat_number": DEFAULT_VAT_NUMBER,
            "commercial_registration_number": DEFAULT_CR_NUMBER,
            "default_currency": "SAR",
            "timezone": "Asia/Riyadh",
            "is_active": True,
            "metadata": {
                "workspace_purpose": "zatca_testing",
                "testing_only": True,
                "credential_mode": "rust_onboarding_required",
                "note": "Use this workspace for Rust SDK, sandbox, and simulation rehearsals. Complete real Rust onboarding before API calls.",
            },
        },
    )
    return business


def _ensure_plan(*, family: str, slug: str, name: str) -> BillingPlan:
    grants_general = family == BillingPlanFamily.GENERAL
    grants_zatca = family == BillingPlanFamily.ZATCA
    plan, _ = BillingPlan.objects.update_or_create(
        slug=slug,
        defaults={
            "family": family,
            "name": name,
            "description": "Testing access plan created by setup_zatca_testing_workspace.",
            "users_label": "Testing",
            "workspaces_label": "Testing",
            "documents_label": "Unlimited test documents",
            "cta_label": "Testing",
            "is_active": False,
            "display_order": 999,
            "grants_general_documents": grants_general,
            "grants_zatca_compliance": grants_zatca,
            "unlimited_documents": True,
            "metadata": {"testing_only": True},
        },
    )
    return plan


def _ensure_subscription(*, owner, business) -> BillingSubscription:
    general_plan = _ensure_plan(
        family=BillingPlanFamily.GENERAL,
        slug="testing-general-documents",
        name="Testing General Documents",
    )
    zatca_plan = _ensure_plan(
        family=BillingPlanFamily.ZATCA,
        slug="testing-zatca-compliance",
        name="Testing ZATCA Compliance",
    )
    subscription, _ = BillingSubscription.objects.update_or_create(
        user=owner,
        business=business,
        defaults={
            "general_plan": general_plan,
            "zatca_plan": zatca_plan,
            "status": SubscriptionStatus.ACTIVE,
            "billing_interval": BillingInterval.MONTHLY,
            "general_access_active": True,
            "zatca_access_active": True,
            "activated_for_testing": True,
            "selected_by": owner,
            "started_at": timezone.now(),
            "current_period_end": timezone.now() + timedelta(days=365),
            "cancelled_at": None,
            "metadata": {"testing_workspace": True},
        },
    )
    return subscription


def _ensure_profile(*, business, environment: str) -> ZatcaIntegrationProfile:
    profile, _ = ZatcaIntegrationProfile.objects.update_or_create(
        business=business,
        environment=environment,
        defaults={
            "transport_mode": ZatcaTransportMode.LIVE,
            "onboarding_status": ZatcaOnboardingStatus.NOT_STARTED,
            "solution_name": "CS Fatoora ZATCA Testing EGS",
            "device_id": f"A2DOCS-TEST-{environment.upper()}-001",
            "phase2_enabled": True,
            "is_active": True,
            "metadata": {
                "profile_purpose": "zatca_testing",
                "credential_mode": "rust_onboarding_required",
                "testing_only": True,
                "environment": environment,
            },
            "last_error": "",
        },
    )
    profile.refresh_from_db()
    return profile


class Command(BaseCommand):
    help = "Create an isolated ZATCA testing workspace and sandbox/simulation profiles; Rust onboarding issues all credentials."

    def add_arguments(self, parser):
        parser.add_argument("--owner-email", default="", help="Existing user email that should own the testing workspace.")
        parser.add_argument("--workspace-name", default=DEFAULT_WORKSPACE_NAME)
        parser.add_argument("--workspace-slug", default=DEFAULT_WORKSPACE_SLUG)
        parser.add_argument("--allow-production-runtime", action="store_true", help="Dangerous override for disposable environments only.")

    @transaction.atomic
    def handle(self, *args, **options):
        _block_production_runtime_unless_allowed(allow_production_runtime=bool(options["allow_production_runtime"]))
        owner = _resolve_owner(owner_email=options["owner_email"])
        business = _ensure_business(owner=owner, name=options["workspace_name"], slug=options["workspace_slug"])
        subscription = _ensure_subscription(owner=owner, business=business)
        sandbox_profile = _ensure_profile(business=business, environment=ZatcaEnvironment.SANDBOX)
        simulation_profile = _ensure_profile(business=business, environment=ZatcaEnvironment.SIMULATION)

        self.stdout.write(self.style.SUCCESS("ZATCA testing workspace is ready."))
        self.stdout.write(f"Owner: {owner.email or owner.username}")
        self.stdout.write(f"Business: {business.name} ({business.id})")
        self.stdout.write(f"Subscription: {subscription.id}")
        self.stdout.write(f"Sandbox profile: {sandbox_profile.id} / {sandbox_profile.environment} / {sandbox_profile.transport_mode} / {sandbox_profile.onboarding_status}")
        self.stdout.write(f"Simulation profile: {simulation_profile.id} / {simulation_profile.environment} / {simulation_profile.transport_mode} / {simulation_profile.onboarding_status}")
        self.stdout.write("Credential references:")
        for label, profile in (("sandbox", sandbox_profile), ("simulation", simulation_profile)):
            self.stdout.write(
                f"- {label}: csid={bool(profile.csid_reference)} secret={bool(profile.secret_reference)} "
                f"certificate={bool(profile.certificate_reference)} private_key={bool(profile.private_key_reference)} csr={bool(profile.csr_reference)}"
            )
