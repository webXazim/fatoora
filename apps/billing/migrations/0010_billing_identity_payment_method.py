# Billing identity and provider-managed payment-method references.
# No raw card credentials are stored by this migration.

import uuid

from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion
import django.utils.timezone


class Migration(migrations.Migration):
    dependencies = [
        ("billing", "0009_billing_shared_storage"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name="BillingProfile",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("created_at", models.DateTimeField(default=django.utils.timezone.now, editable=False)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("legal_name", models.CharField(max_length=255)),
                ("vat_number", models.CharField(blank=True, max_length=64)),
                ("country", models.CharField(max_length=100)),
                ("address", models.CharField(max_length=500)),
                ("city", models.CharField(max_length=160)),
                ("postal_code", models.CharField(blank=True, max_length=40)),
                ("billing_email", models.EmailField(max_length=254)),
                ("revision", models.PositiveBigIntegerField(default=1)),
                ("metadata", models.JSONField(blank=True, default=dict)),
                ("billing_account", models.OneToOneField(on_delete=django.db.models.deletion.PROTECT, related_name="billing_profile", to="billing.billingaccount")),
            ],
            options={"ordering": ["billing_account"]},
        ),
        migrations.CreateModel(
            name="BillingProviderCustomer",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("created_at", models.DateTimeField(default=django.utils.timezone.now, editable=False)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("provider", models.SlugField(max_length=40)),
                ("provider_customer_id", models.CharField(max_length=200)),
                ("status", models.CharField(choices=[("active", "Active"), ("inactive", "Inactive")], default="active", max_length=20)),
                ("metadata", models.JSONField(blank=True, default=dict)),
                ("billing_account", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="provider_customers", to="billing.billingaccount")),
            ],
            options={"ordering": ["billing_account", "provider"]},
        ),
        migrations.CreateModel(
            name="BillingPaymentMethodReference",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("created_at", models.DateTimeField(default=django.utils.timezone.now, editable=False)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("provider_method_id", models.CharField(max_length=200)),
                ("method_type", models.CharField(choices=[("card", "Card"), ("bank", "Bank"), ("other", "Other")], default="card", max_length=20)),
                ("status", models.CharField(choices=[("pending", "Pending"), ("active", "Active"), ("inactive", "Inactive")], default="pending", max_length=20)),
                ("brand", models.CharField(blank=True, max_length=80)),
                ("last_four", models.CharField(blank=True, max_length=4)),
                ("expiry_month", models.PositiveSmallIntegerField(blank=True, null=True)),
                ("expiry_year", models.PositiveSmallIntegerField(blank=True, null=True)),
                ("display_label", models.CharField(blank=True, max_length=160)),
                ("is_default", models.BooleanField(default=False)),
                ("metadata", models.JSONField(blank=True, default=dict)),
                ("provider_customer", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="payment_methods", to="billing.billingprovidercustomer")),
            ],
            options={"ordering": ["-is_default", "-updated_at", "-created_at"]},
        ),
        migrations.AddConstraint(
            model_name="billingprofile",
            constraint=models.CheckConstraint(condition=models.Q(("revision__gte", 1)), name="bill_profile_rev_gte1"),
        ),
        migrations.AddIndex(
            model_name="billingprofile",
            index=models.Index(fields=["billing_email"], name="bill_profile_email_idx"),
        ),
        migrations.AddConstraint(
            model_name="billingprovidercustomer",
            constraint=models.UniqueConstraint(fields=("billing_account", "provider"), name="bill_provcust_acct_uniq"),
        ),
        migrations.AddConstraint(
            model_name="billingprovidercustomer",
            constraint=models.UniqueConstraint(fields=("provider", "provider_customer_id"), name="bill_provcust_ref_uniq"),
        ),
        migrations.AddIndex(
            model_name="billingprovidercustomer",
            index=models.Index(fields=["provider", "status"], name="bill_provcust_state_idx"),
        ),
        migrations.AddConstraint(
            model_name="billingpaymentmethodreference",
            constraint=models.UniqueConstraint(fields=("provider_customer", "provider_method_id"), name="bill_paymethod_ref_uniq"),
        ),
        migrations.AddConstraint(
            model_name="billingpaymentmethodreference",
            constraint=models.UniqueConstraint(condition=models.Q(("is_default", True), ("status", "active")), fields=("provider_customer",), name="bill_default_paymethod_uniq"),
        ),
        migrations.AddIndex(
            model_name="billingpaymentmethodreference",
            index=models.Index(fields=["provider_customer", "status"], name="bill_paymethod_state_idx"),
        ),
    ]
