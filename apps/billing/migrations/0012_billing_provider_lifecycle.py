from __future__ import annotations

import uuid

from django.db import migrations, models
import django.db.models.deletion
import django.utils.timezone


class Migration(migrations.Migration):
    dependencies = [
        ("billing", "0011_billing_financial_records"),
    ]

    operations = [
        migrations.CreateModel(
            name="BillingPaymentCheckout",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("operation", models.CharField(max_length=80)),
                ("expected_subscription_revision", models.PositiveBigIntegerField()),
                ("amount_ex_vat", models.DecimalField(decimal_places=2, max_digits=14)),
                ("vat_rate", models.DecimalField(decimal_places=4, default="15.0000", max_digits=6)),
                ("vat_amount", models.DecimalField(decimal_places=2, max_digits=14)),
                ("total", models.DecimalField(decimal_places=2, max_digits=14)),
                ("currency", models.CharField(default="SAR", max_length=3)),
                ("provider", models.SlugField(blank=True, max_length=40)),
                ("provider_checkout_id", models.CharField(blank=True, max_length=200)),
                ("status", models.CharField(choices=[("created", "Created"), ("awaiting-payment", "Awaiting payment"), ("payment-confirmed", "Payment confirmed"), ("applied", "Applied"), ("review-required", "Review required"), ("failed", "Failed"), ("expired", "Expired"), ("cancelled", "Cancelled")], default="created", max_length=24)),
                ("expires_at", models.DateTimeField()),
                ("paid_at", models.DateTimeField(blank=True, null=True)),
                ("applied_at", models.DateTimeField(blank=True, null=True)),
                ("failed_at", models.DateTimeField(blank=True, null=True)),
                ("failure_code", models.CharField(blank=True, max_length=120)),
                ("failure_message", models.CharField(blank=True, max_length=500)),
                ("revision", models.PositiveBigIntegerField(default=1)),
                ("metadata", models.JSONField(blank=True, default=dict)),
                ("billing_account", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="payment_checkouts", to="billing.billingaccount")),
                ("customer_mutation", models.OneToOneField(on_delete=django.db.models.deletion.PROTECT, related_name="payment_checkout", to="billing.billingcustomermutation")),
                ("subscription", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="payment_checkouts", to="billing.billingaccountsubscription")),
            ],
            options={"ordering": ["-created_at"]},
        ),
        migrations.CreateModel(
            name="BillingProviderWebhookEvent",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("provider", models.SlugField(max_length=40)),
                ("provider_event_id", models.CharField(max_length=200)),
                ("event_type", models.CharField(max_length=100)),
                ("occurred_at", models.DateTimeField()),
                ("received_at", models.DateTimeField(default=django.utils.timezone.now)),
                ("status", models.CharField(choices=[("received", "Received"), ("processing", "Processing"), ("processed", "Processed"), ("ignored", "Ignored"), ("retry", "Retry scheduled"), ("dead-letter", "Dead letter")], default="received", max_length=20)),
                ("attempt_count", models.PositiveIntegerField(default=0)),
                ("next_attempt_at", models.DateTimeField(blank=True, null=True)),
                ("processed_at", models.DateTimeField(blank=True, null=True)),
                ("payload_sha256", models.CharField(max_length=64)),
                ("signature_sha256", models.CharField(max_length=64)),
                ("payload", models.JSONField(blank=True, default=dict)),
                ("last_error", models.TextField(blank=True)),
                ("metadata", models.JSONField(blank=True, default=dict)),
            ],
            options={"ordering": ["-received_at"]},
        ),
        migrations.AddConstraint(model_name="billingpaymentcheckout", constraint=models.CheckConstraint(condition=models.Q(expected_subscription_revision__gte=1), name="bill_checkout_subrev_gte1")),
        migrations.AddConstraint(model_name="billingpaymentcheckout", constraint=models.CheckConstraint(condition=models.Q(revision__gte=1), name="bill_checkout_rev_gte1")),
        migrations.AddConstraint(model_name="billingpaymentcheckout", constraint=models.CheckConstraint(condition=models.Q(amount_ex_vat__gte=0), name="bill_checkout_subtotal_gte0")),
        migrations.AddConstraint(model_name="billingpaymentcheckout", constraint=models.CheckConstraint(condition=models.Q(vat_amount__gte=0), name="bill_checkout_vat_gte0")),
        migrations.AddConstraint(model_name="billingpaymentcheckout", constraint=models.CheckConstraint(condition=models.Q(total__gte=0), name="bill_checkout_total_gte0")),
        migrations.AddConstraint(model_name="billingpaymentcheckout", constraint=models.UniqueConstraint(condition=~models.Q(provider_checkout_id=""), fields=("provider", "provider_checkout_id"), name="bill_provider_checkout_uniq")),
        migrations.AddIndex(model_name="billingpaymentcheckout", index=models.Index(fields=["billing_account", "status"], name="bill_checkout_acct_state_idx")),
        migrations.AddIndex(model_name="billingpaymentcheckout", index=models.Index(fields=["provider", "status"], name="bill_checkout_provider_idx")),
        migrations.AddIndex(model_name="billingpaymentcheckout", index=models.Index(fields=["expires_at", "status"], name="bill_checkout_expiry_idx")),
        migrations.AddConstraint(model_name="billingproviderwebhookevent", constraint=models.UniqueConstraint(fields=("provider", "provider_event_id"), name="bill_webhook_provider_evt_uniq")),
        migrations.AddIndex(model_name="billingproviderwebhookevent", index=models.Index(fields=["provider", "status", "received_at"], name="bill_webhook_provider_idx")),
        migrations.AddIndex(model_name="billingproviderwebhookevent", index=models.Index(fields=["status", "next_attempt_at"], name="bill_webhook_retry_idx")),
        migrations.AddIndex(model_name="billingproviderwebhookevent", index=models.Index(fields=["event_type", "occurred_at"], name="bill_webhook_type_idx")),
    ]
