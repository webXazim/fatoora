from datetime import timedelta

from django.db import migrations


def bound_signup_trials(apps, schema_editor):
    """Correct recovery-created free trials without changing paid subscriptions."""
    subscription_model = apps.get_model("billing", "BillingAccountSubscription")
    subscriptions = subscription_model.objects.using(schema_editor.connection.alias).filter(
        status="trialing", metadata__source="signup_trial",
    ).select_related("billing_account__owner")
    for subscription in subscriptions.iterator(chunk_size=500):
        started_at = subscription.billing_account.owner.date_joined
        deadline = started_at + timedelta(days=14)
        subscription_model.objects.using(schema_editor.connection.alias).filter(
            pk=subscription.pk, status="trialing", metadata__source="signup_trial",
        ).update(
            current_period_start=started_at,
            current_period_end=min(subscription.current_period_end or deadline, deadline),
            trial_end=min(subscription.trial_end or deadline, deadline),
        )


class Migration(migrations.Migration):
    dependencies = [("billing", "0014_alter_billingcredit_created_at_and_more")]

    operations = [migrations.RunPython(bound_signup_trials, migrations.RunPython.noop)]
