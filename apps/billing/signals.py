from django.db.models.signals import post_save
from django.dispatch import receiver

from apps.documents.models import BusinessAccount
from .domain import assign_subscription_product_to_business
from .entitlements import _subscription_is_effective
from .models import BillingAccountSubscription, BillingSubscriptionState
from .trials import TRIAL_SOURCE


@receiver(post_save, sender=BusinessAccount)
def assign_new_trial_business(sender, instance, created, raw=False, **kwargs):
    if raw or not created or not instance.is_active:
        return
    subscription = BillingAccountSubscription.objects.filter(
        billing_account__owner_id=instance.owner_id,
        billing_account__status="active", status=BillingSubscriptionState.TRIALING,
        metadata__source=TRIAL_SOURCE,
    ).first()
    if subscription is None or not _subscription_is_effective(subscription):
        return
    for product in subscription.subscription_products.filter(status="active"):
        assign_subscription_product_to_business(subscription_product=product, business=instance)
