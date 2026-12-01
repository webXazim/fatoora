# Generic Billing & Access domain foundation. Existing General/ZATCA entitlement
# tables remain untouched and authoritative until the staged compatibility cutover.

from decimal import Decimal
import datetime
import uuid

from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion
import django.utils.timezone


GIB = 1024 * 1024 * 1024


PRODUCTS = (
    ("documents", "Documents", "Business documents, general invoicing and PDF workflows.", "instant", 10),
    ("zatca", "ZATCA Phase 2", "Production e-invoicing, clearance, reporting and compliance evidence.", "compliance", 20),
)

PLANS = (
    ("essentials", "Essentials", 1, "1", 1 * GIB, "Standard", 10),
    ("business", "Business", 5, "5", 5 * GIB, "Priority", 20),
    ("scale", "Scale", 20, "20+", 20 * GIB, "Scale", 30),
)

MONTHLY_PRICES = {
    "documents": {"essentials": Decimal("39.00"), "business": Decimal("69.00"), "scale": Decimal("129.00")},
    "zatca": {"essentials": Decimal("89.00"), "business": Decimal("159.00"), "scale": Decimal("289.00")},
}


def seed_generic_catalog(apps, schema_editor):
    BillingProduct = apps.get_model("billing", "BillingProduct")
    BillingOperatingPlan = apps.get_model("billing", "BillingOperatingPlan")
    BillingPlanProduct = apps.get_model("billing", "BillingPlanProduct")
    BillingProductPrice = apps.get_model("billing", "BillingProductPrice")

    products = {}
    for code, name, description, setup_strategy, order in PRODUCTS:
        product, _ = BillingProduct.objects.update_or_create(
            code=code,
            defaults={
                "name": name,
                "description": description,
                "setup_strategy": setup_strategy,
                "is_active": True,
                "is_sellable": True,
                "storage_contribution_enabled": True,
                "display_order": order,
                "metadata": {"seeded_from": "billing_ui_contract"},
            },
        )
        products[code] = product

    plans = {}
    for code, name, business_limit, business_limit_label, storage_bytes, support_level, order in PLANS:
        plan, _ = BillingOperatingPlan.objects.update_or_create(
            code=code,
            defaults={
                "name": name,
                "business_limit": business_limit,
                "business_limit_label": business_limit_label,
                "storage_contribution_bytes": storage_bytes,
                "unlimited_internal_users": True,
                "support_level": support_level,
                "default_currency": "SAR",
                "is_active": True,
                "display_order": order,
                "metadata": {"seeded_from": "billing_ui_contract"},
            },
        )
        plans[code] = plan

    effective_from = datetime.date(2026, 9, 4)
    for product_code, product in products.items():
        for plan_code, plan in plans.items():
            plan_product, _ = BillingPlanProduct.objects.update_or_create(
                plan=plan,
                product=product,
                defaults={
                    "is_available": True,
                    "display_order": product.display_order,
                    "metadata": {"seeded_from": "billing_ui_contract"},
                },
            )
            monthly = MONTHLY_PRICES[product_code][plan_code]
            for interval, amount in (("monthly", monthly), ("yearly", monthly * Decimal("10"))):
                BillingProductPrice.objects.update_or_create(
                    plan_product=plan_product,
                    interval=interval,
                    currency="SAR",
                    effective_from=effective_from,
                    defaults={
                        "amount_ex_vat": amount,
                        "effective_until": None,
                        "is_active": True,
                        "metadata": {
                            "seeded_from": "billing_ui_contract",
                            "annual_policy": "12_months_for_10_billable_months" if interval == "yearly" else "monthly",
                        },
                    },
                )


class Migration(migrations.Migration):
    dependencies = [
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
        ("billing", "0004_rename_billing_bil_family_d4e984_idx_billing_bil_family_d1d87a_idx_and_more"),
    ]

    operations = [
        migrations.CreateModel(
            name="BillingProduct",
            fields=[
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("code", models.SlugField(max_length=64, unique=True)),
                ("name", models.CharField(max_length=160)),
                ("description", models.TextField(blank=True)),
                ("setup_strategy", models.CharField(choices=[("instant", "Instant"), ("automatic", "Automatic"), ("guided", "Guided"), ("compliance", "Compliance onboarding")], default="guided", max_length=20)),
                ("is_active", models.BooleanField(default=True)),
                ("is_sellable", models.BooleanField(default=True)),
                ("storage_contribution_enabled", models.BooleanField(default=True)),
                ("display_order", models.PositiveSmallIntegerField(default=0)),
                ("metadata", models.JSONField(blank=True, default=dict)),
            ],
            options={
                "ordering": ["display_order", "name"],
                "indexes": [models.Index(fields=["is_active", "is_sellable"], name="bill_prod_active_idx")],
            },
        ),
        migrations.CreateModel(
            name="BillingOperatingPlan",
            fields=[
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("code", models.SlugField(max_length=64, unique=True)),
                ("name", models.CharField(max_length=160)),
                ("badge", models.CharField(blank=True, max_length=80)),
                ("description", models.TextField(blank=True)),
                ("business_limit", models.PositiveIntegerField(blank=True, null=True)),
                ("business_limit_label", models.CharField(blank=True, max_length=40)),
                ("storage_contribution_bytes", models.PositiveBigIntegerField(default=0)),
                ("unlimited_internal_users", models.BooleanField(default=True)),
                ("support_level", models.CharField(blank=True, max_length=80)),
                ("default_currency", models.CharField(default="SAR", max_length=3)),
                ("is_active", models.BooleanField(default=True)),
                ("display_order", models.PositiveSmallIntegerField(default=0)),
                ("metadata", models.JSONField(blank=True, default=dict)),
            ],
            options={
                "ordering": ["display_order", "name"],
                "indexes": [models.Index(fields=["is_active", "display_order"], name="bill_plan_active_idx")],
            },
        ),
        migrations.CreateModel(
            name="BillingAccount",
            fields=[
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("status", models.CharField(choices=[("active", "Active"), ("suspended", "Suspended"), ("closed", "Closed")], default="active", max_length=20)),
                ("default_currency", models.CharField(default="SAR", max_length=3)),
                ("timezone", models.CharField(default="Asia/Riyadh", max_length=100)),
                ("metadata", models.JSONField(blank=True, default=dict)),
                ("owner", models.OneToOneField(on_delete=django.db.models.deletion.PROTECT, related_name="billing_account", to=settings.AUTH_USER_MODEL)),
            ],
            options={
                "ordering": ["owner"],
                "indexes": [models.Index(fields=["status", "created_at"], name="bill_acct_active_idx")],
            },
        ),
        migrations.CreateModel(
            name="BillingPlanProduct",
            fields=[
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("is_available", models.BooleanField(default=True)),
                ("display_order", models.PositiveSmallIntegerField(default=0)),
                ("metadata", models.JSONField(blank=True, default=dict)),
                ("plan", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="product_options", to="billing.billingoperatingplan")),
                ("product", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="plan_options", to="billing.billingproduct")),
            ],
            options={
                "ordering": ["display_order", "created_at"],
                "indexes": [models.Index(fields=["product", "is_available"], name="bill_planprod_prod_idx")],
                "constraints": [models.UniqueConstraint(fields=("plan", "product"), name="bill_plan_product_uniq")],
            },
        ),
        migrations.CreateModel(
            name="BillingProductPrice",
            fields=[
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("interval", models.CharField(choices=[("monthly", "Monthly"), ("yearly", "Yearly"), ("five_year", "5-Year")], max_length=20)),
                ("currency", models.CharField(default="SAR", max_length=3)),
                ("amount_ex_vat", models.DecimalField(decimal_places=2, default=Decimal("0.00"), max_digits=12)),
                ("effective_from", models.DateField(default=django.utils.timezone.localdate)),
                ("effective_until", models.DateField(blank=True, null=True)),
                ("is_active", models.BooleanField(default=True)),
                ("metadata", models.JSONField(blank=True, default=dict)),
                ("plan_product", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="prices", to="billing.billingplanproduct")),
            ],
            options={
                "ordering": ["plan_product", "interval", "-effective_from"],
                "indexes": [models.Index(fields=["plan_product", "interval", "currency", "is_active"], name="bill_price_lookup_idx")],
                "constraints": [models.UniqueConstraint(fields=("plan_product", "interval", "currency", "effective_from"), name="bill_price_version_uniq")],
            },
        ),
        migrations.CreateModel(
            name="BillingAccountSubscription",
            fields=[
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("status", models.CharField(choices=[("trialing", "Trialing"), ("active", "Active"), ("payment-pending", "Payment pending"), ("past-due", "Past due"), ("grace", "Grace"), ("restricted", "Restricted"), ("cancel-scheduled", "Cancellation scheduled"), ("cancelled", "Cancelled"), ("expired", "Expired"), ("suspended", "Suspended")], default="active", max_length=24)),
                ("billing_interval", models.CharField(choices=[("monthly", "Monthly"), ("yearly", "Yearly"), ("five_year", "5-Year")], default="monthly", max_length=20)),
                ("current_period_start", models.DateTimeField(default=django.utils.timezone.now)),
                ("current_period_end", models.DateTimeField(blank=True, null=True)),
                ("trial_end", models.DateTimeField(blank=True, null=True)),
                ("grace_until", models.DateTimeField(blank=True, null=True)),
                ("cancel_at_period_end", models.BooleanField(default=False)),
                ("cancellation_effective_at", models.DateTimeField(blank=True, null=True)),
                ("provider", models.SlugField(blank=True, max_length=40)),
                ("provider_subscription_id", models.CharField(blank=True, max_length=160)),
                ("revision", models.PositiveBigIntegerField(default=1)),
                ("metadata", models.JSONField(blank=True, default=dict)),
                ("billing_account", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="subscriptions", to="billing.billingaccount")),
                ("plan", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="subscriptions", to="billing.billingoperatingplan")),
            ],
            options={
                "ordering": ["-updated_at", "-created_at"],
                "indexes": [models.Index(fields=["billing_account", "status"], name="bill_sub_acct_state_idx"), models.Index(fields=["current_period_end"], name="bill_sub_period_end_idx")],
                "constraints": [
                    models.CheckConstraint(condition=models.Q(("revision__gte", 1)), name="bill_sub_revision_gte1"),
                    models.UniqueConstraint(condition=~models.Q(("provider_subscription_id", "")), fields=("provider", "provider_subscription_id"), name="bill_provider_sub_uniq"),
                    models.CheckConstraint(condition=(models.Q(("provider", ""), ("provider_subscription_id", "")) | (~models.Q(("provider", "")) & ~models.Q(("provider_subscription_id", "")))), name="bill_provider_pair_ck"),
                    models.UniqueConstraint(condition=models.Q(("status__in", ("trialing", "active", "payment-pending", "past-due", "grace", "restricted", "cancel-scheduled", "suspended"))), fields=("billing_account",), name="bill_one_open_sub_uniq"),
                ],
            },
        ),
        migrations.RunPython(seed_generic_catalog, migrations.RunPython.noop),
    ]
