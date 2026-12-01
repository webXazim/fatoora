"""One free, non-renewing trial per newly registered CS Fatoora account."""
from datetime import timedelta

from django.db import transaction
from django.utils import timezone

from apps.accounts.services import ensure_default_business_for_user
from apps.common.product_scope import FATOORA_PRODUCTS
from .domain import activate_subscription_product, assign_subscription_product_to_business, ensure_billing_account
from .models import BillingAccount, BillingAccountSubscription, BillingOperatingPlan, BillingPlanProduct, BillingSubscriptionState

TRIAL_DAYS = 14
TRIAL_SOURCE = "signup_trial"


def recover_missing_signup_trial(user):
    """Repair recent pre-rollout accounts without replacing any billing history."""
    if not user or not user.is_authenticated:
        return None
    recent = user.date_joined >= timezone.now() - timedelta(days=TRIAL_DAYS)
    if not recent:
        return None
    return start_signup_trial(user)


@transaction.atomic
def start_signup_trial(user):
    """Called only by registration flows; retries cannot restart or extend a trial."""
    account = ensure_billing_account(owner=user)
    account = BillingAccount.objects.select_for_update().get(pk=account.pk)
    if account.subscriptions.exists() or account.metadata.get("signup_trial_started_at"):
        return account.subscriptions.filter(metadata__source=TRIAL_SOURCE).first()
    # Recovery and registration share the same clock. Visiting Billing or signing
    # in later must never move the original account's free-trial deadline.
    started_at = user.date_joined
    deadline = started_at + timedelta(days=TRIAL_DAYS)
    if deadline <= timezone.now():
        return None
    plan = BillingOperatingPlan.objects.get(code="scale", is_active=True)
    subscription = BillingAccountSubscription.objects.create(
        billing_account=account, plan=plan, status=BillingSubscriptionState.TRIALING,
        current_period_start=started_at, current_period_end=deadline,
        trial_end=deadline,
        metadata={"source": TRIAL_SOURCE, "free_trial": True},
    )
    ensure_default_business_for_user(user)
    for option in BillingPlanProduct.objects.select_related("product").filter(
        plan=plan, is_available=True, product__is_active=True, product__code__in=FATOORA_PRODUCTS,
    ):
        product = activate_subscription_product(
            subscription=subscription, product_code=option.product.code,
            metadata={"source": TRIAL_SOURCE},
        )
        for business in user.owned_business_accounts.filter(is_active=True):
            assign_subscription_product_to_business(subscription_product=product, business=business)
    account.metadata = {**account.metadata, "signup_trial_started_at": started_at.isoformat()}
    account.save(update_fields=["metadata", "updated_at"])
    return subscription
