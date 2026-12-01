from __future__ import annotations

import decimal
import uuid

from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):
    dependencies = [
        ("billing", "0012_billing_provider_lifecycle"),
    ]

    operations = [
        migrations.CreateModel(
            name="BillingStorageAddonOffer",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("code", models.SlugField(max_length=64, unique=True)),
                ("name", models.CharField(max_length=160)),
                ("capacity_bytes", models.PositiveBigIntegerField()),
                ("amount_ex_vat", models.DecimalField(decimal_places=2, max_digits=14)),
                ("vat_rate", models.DecimalField(decimal_places=3, default=decimal.Decimal("0.150"), max_digits=6)),
                ("currency", models.CharField(default="SAR", max_length=3)),
                ("is_active", models.BooleanField(default=True)),
                ("display_order", models.PositiveIntegerField(default=0)),
                ("metadata", models.JSONField(blank=True, default=dict)),
            ],
            options={"ordering": ["display_order", "capacity_bytes", "name"]},
        ),
        migrations.AddField(
            model_name="billingstorageaddon",
            name="offer",
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name="purchased_addons", to="billing.billingstorageaddonoffer"),
        ),
        migrations.AddConstraint(
            model_name="billingstorageaddonoffer",
            constraint=models.CheckConstraint(condition=models.Q(("capacity_bytes__gt", 0)), name="bill_storoffer_bytes_gt0"),
        ),
        migrations.AddConstraint(
            model_name="billingstorageaddonoffer",
            constraint=models.CheckConstraint(condition=models.Q(("amount_ex_vat__gt", 0)), name="bill_storoffer_price_gt0"),
        ),
        migrations.AddConstraint(
            model_name="billingstorageaddonoffer",
            constraint=models.CheckConstraint(condition=models.Q(("vat_rate__gte", 0), ("vat_rate__lte", 1)), name="bill_storoffer_vat_range"),
        ),
    ]
