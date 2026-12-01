# Owner self-service Billing mutation idempotency receipts.

import uuid

from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):
    dependencies = [
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
        ("billing", "0007_billing_audit_event"),
    ]

    operations = [
        migrations.CreateModel(
            name="BillingCustomerMutation",
            fields=[
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("idempotency_key", models.CharField(max_length=160)),
                ("operation", models.CharField(max_length=80)),
                ("request_fingerprint", models.CharField(max_length=64)),
                ("status", models.CharField(choices=[("processing", "Processing"), ("applied", "Applied"), ("blocked", "Blocked")], default="processing", max_length=20)),
                ("response", models.JSONField(blank=True, default=dict)),
                ("actor", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="billing_customer_mutations", to=settings.AUTH_USER_MODEL)),
                ("billing_account", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="customer_mutations", to="billing.billingaccount")),
            ],
            options={
                "ordering": ["-created_at", "-id"],
                "indexes": [
                    models.Index(fields=["billing_account", "created_at"], name="bill_custmut_acct_idx"),
                    models.Index(fields=["operation", "created_at"], name="bill_custmut_op_idx"),
                ],
                "constraints": [
                    models.UniqueConstraint(fields=("billing_account", "idempotency_key"), name="bill_customer_idem_uniq"),
                ],
            },
        ),
    ]
