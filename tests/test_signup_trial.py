from datetime import timedelta
from unittest.mock import patch

import pytest
from django.utils import timezone

from apps.accounts.services import ensure_default_business_for_user
from apps.billing.entitlements import assignment_entitlement_snapshot
from apps.billing.models import BillingAccountSubscription, BillingOperatingPlan, BillingSubscriptionState
from apps.billing.trials import start_signup_trial
from apps.documents.models import BusinessAccount

pytestmark = pytest.mark.django_db
PRODUCTS = {"documents", "zatca"}


def test_billing_recovers_yesterdays_account_and_enables_test_activation(user, generic_billing_catalog, settings):
    from rest_framework.test import APIRequestFactory, force_authenticate
    from apps.api.v1.views.billing_plans_products import billing_plans_products
    from apps.billing.customer_changes import customer_change_plan
    settings.BILLING_TEST_PLAN_ACTIVATION = True
    user.date_joined = timezone.now() - timedelta(days=1)
    user.save(update_fields=["date_joined"])
    request = APIRequestFactory().get("/api/v1/billing/plans-products/")
    force_authenticate(request, user=user)
    response = billing_plans_products(request)
    assert response.status_code == 200
    assert response.data["writesEnabled"] is True
    trial = BillingAccountSubscription.objects.get(billing_account__owner=user)
    assert trial.current_period_start == user.date_joined
    assert trial.trial_end == user.date_joined + timedelta(days=14)
    result = customer_change_plan(user=user, target_plan_code="business", expected_revision=trial.revision, idempotency_key="recovered-test-plan")
    trial.refresh_from_db()
    assert trial.plan.code == "business"
    assert assignment_entitlement_snapshot(user=user).product_codes == PRODUCTS


def test_recovery_does_not_grant_old_accounts_a_trial_without_testing(user, generic_billing_catalog, settings):
    from apps.billing.trials import recover_missing_signup_trial
    settings.BILLING_TEST_PLAN_ACTIVATION = False
    user.date_joined = timezone.now() - timedelta(days=30)
    assert recover_missing_signup_trial(user) is None
    assert not BillingAccountSubscription.objects.exists()


def test_local_registration_starts_trial(generic_billing_catalog, settings):
    from django.contrib.auth import get_user_model
    from rest_framework.test import APIClient
    settings.EMAIL_BACKEND = "django.core.mail.backends.locmem.EmailBackend"
    response = APIClient().post("/api/v1/auth/signup/", {
        "email": "trial@example.com", "password": "Str0ng!Passw0rd123", "full_name": "Trial",
    }, format="json")
    assert response.status_code == 201
    user = get_user_model().objects.get(email="trial@example.com")
    assert assignment_entitlement_snapshot(business=user.owned_business_accounts.get()).product_codes == PRODUCTS


def test_social_registration_starts_trial(user, generic_billing_catalog, settings):
    from allauth.account.signals import user_signed_up
    settings.EMAIL_BACKEND = "django.core.mail.backends.locmem.EmailBackend"
    user_signed_up.send(sender=type(user), request=None, user=user)
    assert assignment_entitlement_snapshot(business=user.owned_business_accounts.get()).product_codes == PRODUCTS


def test_failed_signup_rolls_back_trial(generic_billing_catalog, monkeypatch):
    from django.contrib.auth import get_user_model
    from rest_framework.response import Response
    from rest_framework.test import APIClient
    from apps.api.v1.views import auth
    monkeypatch.setattr(auth, "_create_otp_or_429", lambda **kwargs: Response({}, status=503))
    response = APIClient().post("/api/v1/auth/signup/", {
        "email": "failed-trial@example.com", "password": "Str0ng!Passw0rd123",
    }, format="json")
    assert response.status_code == 503
    assert not get_user_model().objects.filter(email="failed-trial@example.com").exists()
    assert not BillingAccountSubscription.objects.exists()


def test_federated_registration_starts_trial(generic_billing_catalog, monkeypatch, settings):
    settings.CROSS_SERVICE_LOGIN_ENABLED = True
    from django.contrib.auth import get_user_model
    from rest_framework.test import APIClient
    from apps.api.v1.views import auth
    monkeypatch.setattr(auth, "get_ticket", lambda ticket: {
        "provider": "connect", "profile": {"sub": "new-subject", "email": "federated-trial@example.com", "name": "Trial"},
    })
    monkeypatch.setattr(auth, "consume_ticket", lambda ticket: None)
    response = APIClient().post("/api/v1/auth/federation/complete/", {"ticket": "test"}, format="json")
    assert response.status_code == 200
    user = get_user_model().objects.get(email="federated-trial@example.com")
    assert assignment_entitlement_snapshot(business=user.owned_business_accounts.get()).product_codes == PRODUCTS


def test_trial_unlocks_every_product_and_expires_without_renewing(user, generic_billing_catalog):
    trial = start_signup_trial(user)
    business = ensure_default_business_for_user(user)
    assert trial.status == BillingSubscriptionState.TRIALING
    assert trial.plan.code == "scale"
    assert trial.trial_end - trial.current_period_start == timedelta(days=14)
    assert trial.current_period_start == user.date_joined
    assert trial.current_period_end == trial.trial_end
    deadline = trial.trial_end
    assert not trial.provider_subscription_id
    assert assignment_entitlement_snapshot(business=business).product_codes == PRODUCTS
    with patch("apps.billing.entitlements.timezone.now", return_value=trial.trial_end):
        assert not assignment_entitlement_snapshot(business=business).product_codes
    with patch("apps.billing.trials.timezone.now", return_value=deadline + timedelta(days=1)):
        assert start_signup_trial(user).pk == trial.pk
    trial.refresh_from_db()
    assert trial.trial_end == deadline
    assert trial.current_period_start == user.date_joined
    assert BillingAccountSubscription.objects.count() == 1


def test_new_business_shares_trial_without_extending_it(user, generic_billing_catalog):
    trial = start_signup_trial(user)
    business = BusinessAccount.objects.create(owner=user, name="Second", slug="second")
    snapshot = assignment_entitlement_snapshot(business=business)
    assert snapshot.product_codes == PRODUCTS
    assert snapshot.subscription_id == str(trial.pk)
    trial.refresh_from_db()
    assert trial.trial_end - trial.current_period_start == timedelta(days=14)


def test_trial_never_replaces_a_paid_subscription(user, generic_billing_catalog):
    from apps.billing.domain import ensure_billing_account
    account = ensure_billing_account(owner=user)
    paid = BillingAccountSubscription.objects.create(
        billing_account=account, plan=BillingOperatingPlan.objects.get(code="business"),
    )
    assert start_signup_trial(user) is None
    paid.refresh_from_db()
    assert paid.status == BillingSubscriptionState.ACTIVE
    assert account.subscriptions.count() == 1


def test_recovery_preserves_only_the_original_remaining_trial_time(user, generic_billing_catalog):
    from apps.billing.trials import recover_missing_signup_trial
    user.date_joined = timezone.now() - timedelta(days=13)
    user.save(update_fields=["date_joined"])
    trial = recover_missing_signup_trial(user)
    assert trial.trial_end == user.date_joined + timedelta(days=14)
    assert timedelta(0) < trial.trial_end - timezone.now() <= timedelta(days=1)


@pytest.mark.parametrize("test_activation", [False, True])
def test_expired_account_cannot_get_a_fresh_trial_even_in_test_billing(user, generic_billing_catalog, settings, test_activation):
    from apps.billing.trials import recover_missing_signup_trial
    settings.BILLING_TEST_PLAN_ACTIVATION = test_activation
    user.date_joined = timezone.now() - timedelta(days=14)
    user.save(update_fields=["date_joined"])
    assert recover_missing_signup_trial(user) is None
    assert start_signup_trial(user) is None
    assert not BillingAccountSubscription.objects.exists()


def test_verified_profile_bootstraps_missing_workspace_and_original_trial(user, generic_billing_catalog):
    from rest_framework.test import APIClient
    user.date_joined = timezone.now() - timedelta(days=2)
    user.is_email_verified = True
    user.save(update_fields=["date_joined", "is_email_verified"])
    client = APIClient()
    client.force_authenticate(user)
    assert client.get("/api/v1/users/me/").status_code == 200
    assert client.get("/api/v1/users/me/").status_code == 200
    business = user.owned_business_accounts.get()
    trial = BillingAccountSubscription.objects.get(billing_account__owner=user)
    assert trial.trial_end == user.date_joined + timedelta(days=14)
    assert assignment_entitlement_snapshot(business=business).product_codes == PRODUCTS


def test_registration_verification_unlocks_workspace_and_billing_with_real_jwt(generic_billing_catalog, settings):
    from django.contrib.auth import get_user_model
    from rest_framework.test import APIClient
    settings.DOCGEN_REQUIRE_EMAIL_VERIFICATION = True
    settings.DEBUG = True
    settings.DOCGEN_EXPOSE_DEBUG_OTP_CODES = True
    settings.EMAIL_BACKEND = "django.core.mail.backends.locmem.EmailBackend"
    client = APIClient()
    response = client.post("/api/v1/auth/signup/", {
        "email": "onboarding@example.com", "password": "Str0ng!Passw0rd123", "full_name": "Onboarding",
    }, format="json")
    assert response.status_code == 201
    user = get_user_model().objects.get(email="onboarding@example.com")
    trial = BillingAccountSubscription.objects.get(billing_account__owner=user)
    deadline = user.date_joined + timedelta(days=14)
    assert trial.trial_end == deadline
    client.credentials(HTTP_AUTHORIZATION=f"Bearer {response.data['access']}")
    assert client.get("/api/v1/users/me/").data["is_email_verified"] is False
    assert client.get("/api/v1/billing/plans-products/").status_code == 403
    verified = client.post("/api/v1/auth/otp/verify/", {
        "email": user.email, "purpose": "email_verification", "code": response.data["debug_code"],
    }, format="json")
    assert verified.status_code == 200
    assert client.get("/api/v1/users/me/").data["is_email_verified"] is True
    business = user.owned_business_accounts.get()
    assert business.is_active
    client.credentials(HTTP_AUTHORIZATION=f"Bearer {response.data['access']}", HTTP_X_BUSINESS_ID=str(business.pk))
    assert client.get("/api/v1/billing/plans-products/").status_code == 200
    assert assignment_entitlement_snapshot(business=business).product_codes == PRODUCTS
    assert client.post("/api/v1/auth/token/", {"email": user.email, "password": "Str0ng!Passw0rd123"}, format="json").status_code == 200
    trial.refresh_from_db()
    assert trial.trial_end == deadline
    assert BillingAccountSubscription.objects.filter(billing_account__owner=user).count() == 1


def test_trial_repair_caps_extended_trials_without_touching_paid_or_shorter_access(user, other_user, generic_billing_catalog):
    from importlib import import_module
    from django.db import connection
    from django.db.migrations.loader import MigrationLoader
    from django.test import override_settings
    from types import SimpleNamespace
    trial = start_signup_trial(user)
    original_deadline = trial.trial_end
    BillingAccountSubscription.objects.filter(pk=trial.pk).update(trial_end=original_deadline + timedelta(days=7), current_period_end=original_deadline + timedelta(days=7))
    paid = start_signup_trial(other_user)
    paid_deadline = paid.trial_end + timedelta(days=20)
    BillingAccountSubscription.objects.filter(pk=paid.pk).update(status=BillingSubscriptionState.ACTIVE, current_period_end=paid_deadline)
    # Focused suites may disable migration execution; still exercise the actual
    # historical model state used when this data repair runs during deployment.
    with override_settings(MIGRATION_MODULES={}):
        apps = MigrationLoader(None).project_state([("billing", "0015_bound_signup_trials_to_registration")]).apps
    repair = import_module("apps.billing.migrations.0015_bound_signup_trials_to_registration").bound_signup_trials
    repair(apps, SimpleNamespace(connection=connection))
    trial.refresh_from_db()
    paid.refresh_from_db()
    assert trial.trial_end == trial.current_period_end == original_deadline
    assert trial.current_period_start == user.date_joined
    assert paid.status == BillingSubscriptionState.ACTIVE
    assert paid.current_period_end == paid_deadline
    shorter_deadline = original_deadline - timedelta(days=1)
    BillingAccountSubscription.objects.filter(pk=trial.pk).update(trial_end=shorter_deadline, current_period_end=shorter_deadline)
    repair(apps, SimpleNamespace(connection=connection))
    trial.refresh_from_db()
    assert trial.trial_end == trial.current_period_end == shorter_deadline


@pytest.mark.django_db(transaction=True)
def test_concurrent_first_workspace_requests_create_one_default_business(user):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier
    from django.db import close_old_connections
    barrier = Barrier(2)

    def bootstrap():
        close_old_connections()
        try:
            barrier.wait(timeout=10)
            return ensure_default_business_for_user(user).pk
        finally:
            close_old_connections()

    with ThreadPoolExecutor(max_workers=2) as workers:
        first, second = list(workers.map(lambda _: bootstrap(), range(2)))
    assert first == second
    assert user.owned_business_accounts.count() == 1
