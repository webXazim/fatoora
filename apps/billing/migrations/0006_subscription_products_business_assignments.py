# Billing subscription products and business-product assignments.
# This adds the commercial assignment layer only; legacy General/ZATCA
# entitlement remains authoritative until the later compatibility cutover.

import uuid

from django.db import migrations, models
import django.db.models.deletion
import django.utils.timezone


class Migration(migrations.Migration):
    dependencies = [
        ("billing", "0005_generic_billing_domain_foundation"),
    ]

    operations = [
        migrations.CreateModel(
            name="BillingSubscriptionProduct",
            fields=[
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("status", models.CharField(choices=[("active", "Active"), ("scheduled-removal", "Scheduled for removal"), ("suspended", "Suspended"), ("inactive", "Inactive")], default="active", max_length=24)),
                ("activated_at", models.DateTimeField(default=django.utils.timezone.now)),
                ("removal_effective_at", models.DateTimeField(blank=True, null=True)),
                ("storage_contribution_bytes", models.PositiveBigIntegerField(default=0)),
                ("revision", models.PositiveBigIntegerField(default=1)),
                ("metadata", models.JSONField(blank=True, default=dict)),
                ("product", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="subscription_products", to="billing.billingproduct")),
                ("subscription", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="subscription_products", to="billing.billingaccountsubscription")),
            ],
            options={
                "ordering": ["product__display_order", "product__name"],
                "indexes": [
                    models.Index(fields=["subscription", "status"], name="bill_subprod_state_idx"),
                    models.Index(fields=["product", "status"], name="bill_subprod_prod_idx"),
                ],
                "constraints": [
                    models.UniqueConstraint(fields=("subscription", "product"), name="bill_subprod_uniq"),
                    models.CheckConstraint(condition=models.Q(("revision__gte", 1)), name="bill_subprod_rev_gte1"),
                ],
            },
        ),
        migrations.CreateModel(
            name="BillingBusinessProductAssignment",
            fields=[
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("status", models.CharField(choices=[("active", "Active"), ("scheduled-removal", "Scheduled for removal"), ("inactive", "Inactive")], default="active", max_length=24)),
                ("assigned_at", models.DateTimeField(default=django.utils.timezone.now)),
                ("removal_effective_at", models.DateTimeField(blank=True, null=True)),
                ("revision", models.PositiveBigIntegerField(default=1)),
                ("metadata", models.JSONField(blank=True, default=dict)),
                ("business", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="billing_product_assignments", to="documents.businessaccount")),
                ("subscription_product", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="business_assignments", to="billing.billingsubscriptionproduct")),
            ],
            options={
                "ordering": ["business__name", "subscription_product__product__display_order"],
                "indexes": [
                    models.Index(fields=["business", "status"], name="bill_bizprod_biz_idx"),
                    models.Index(fields=["subscription_product", "status"], name="bill_bizprod_sub_idx"),
                ],
                "constraints": [
                    models.UniqueConstraint(fields=("subscription_product", "business"), name="bill_bizprod_uniq"),
                    models.CheckConstraint(condition=models.Q(("revision__gte", 1)), name="bill_bizprod_rev_gte1"),
                ],
            },
        ),
    ]
