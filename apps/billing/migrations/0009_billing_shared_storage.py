from __future__ import annotations

import uuid

from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion
import django.utils.timezone


class Migration(migrations.Migration):
    dependencies = [
        ("billing", "0008_billing_customer_mutation"),
        ("documents", "0020_authoritative_runtime_definitions"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name="BillingStorageAddon",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("capacity_bytes", models.PositiveBigIntegerField()),
                ("status", models.CharField(choices=[("pending-payment", "Pending payment"), ("active", "Active"), ("scheduled-removal", "Scheduled for removal"), ("inactive", "Inactive")], default="pending-payment", max_length=24)),
                ("activated_at", models.DateTimeField(blank=True, null=True)),
                ("removal_effective_at", models.DateTimeField(blank=True, null=True)),
                ("revision", models.PositiveBigIntegerField(default=1)),
                ("provider_reference", models.CharField(blank=True, max_length=160)),
                ("metadata", models.JSONField(blank=True, default=dict)),
                ("subscription", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="storage_addons", to="billing.billingaccountsubscription")),
            ],
            options={"ordering": ["-created_at", "-id"]},
        ),
        migrations.CreateModel(
            name="BillingStorageAdjustment",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("bytes_delta", models.BigIntegerField()),
                ("reason", models.TextField()),
                ("effective_from", models.DateTimeField(default=django.utils.timezone.now)),
                ("effective_until", models.DateTimeField(blank=True, null=True)),
                ("metadata", models.JSONField(blank=True, default=dict)),
                ("billing_account", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="storage_adjustments", to="billing.billingaccount")),
                ("created_by", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name="billing_storage_adjustments", to=settings.AUTH_USER_MODEL)),
            ],
            options={"ordering": ["-effective_from", "-created_at"]},
        ),
        migrations.CreateModel(
            name="BillingStorageEntitlement",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("included_product_bytes", models.PositiveBigIntegerField(default=0)),
                ("addon_bytes", models.PositiveBigIntegerField(default=0)),
                ("adjustment_bytes", models.BigIntegerField(default=0)),
                ("total_bytes", models.PositiveBigIntegerField(default=0)),
                ("calculated_at", models.DateTimeField(default=django.utils.timezone.now)),
                ("revision", models.PositiveBigIntegerField(default=1)),
                ("metadata", models.JSONField(blank=True, default=dict)),
                ("subscription", models.OneToOneField(on_delete=django.db.models.deletion.PROTECT, related_name="storage_entitlement", to="billing.billingaccountsubscription")),
            ],
            options={"ordering": ["-calculated_at"]},
        ),
        migrations.CreateModel(
            name="BillingStorageUsageSnapshot",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("used_bytes", models.PositiveBigIntegerField(default=0)),
                ("measured_at", models.DateTimeField(default=django.utils.timezone.now)),
                ("source", models.CharField(max_length=80)),
                ("is_complete", models.BooleanField(default=True)),
                ("metadata", models.JSONField(blank=True, default=dict)),
                ("billing_account", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="storage_usage_snapshots", to="billing.billingaccount")),
                ("business", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="billing_storage_usage_snapshots", to="documents.businessaccount")),
                ("product", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="storage_usage_snapshots", to="billing.billingproduct")),
            ],
            options={"ordering": ["business__name", "product__display_order", "product__name"]},
        ),
        migrations.AddConstraint(model_name="billingstorageaddon", constraint=models.CheckConstraint(condition=models.Q(("capacity_bytes__gt", 0)), name="bill_storage_addon_bytes_gt0")),
        migrations.AddConstraint(model_name="billingstorageaddon", constraint=models.CheckConstraint(condition=models.Q(("revision__gte", 1)), name="bill_storage_addon_rev_gte1")),
        migrations.AddIndex(model_name="billingstorageaddon", index=models.Index(fields=["subscription", "status"], name="bill_storaddon_sub_idx")),
        migrations.AddConstraint(model_name="billingstorageadjustment", constraint=models.CheckConstraint(condition=~models.Q(("bytes_delta", 0)), name="bill_storage_adj_nonzero")),
        migrations.AddIndex(model_name="billingstorageadjustment", index=models.Index(fields=["billing_account", "effective_from"], name="bill_storadj_acct_idx")),
        migrations.AddConstraint(model_name="billingstorageentitlement", constraint=models.CheckConstraint(condition=models.Q(("revision__gte", 1)), name="bill_storent_rev_gte1")),
        migrations.AddConstraint(model_name="billingstorageusagesnapshot", constraint=models.UniqueConstraint(fields=("billing_account", "business", "product"), name="bill_storage_usage_scope_uniq")),
        migrations.AddIndex(model_name="billingstorageusagesnapshot", index=models.Index(fields=["billing_account", "measured_at"], name="bill_storuse_acct_idx")),
        migrations.AddIndex(model_name="billingstorageusagesnapshot", index=models.Index(fields=["business", "product"], name="bill_storuse_bizprod_idx")),
    ]
