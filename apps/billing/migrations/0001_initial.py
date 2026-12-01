# Generated for A2 Docs billing/admin CMS.
from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion
import django.utils.timezone
import uuid


class Migration(migrations.Migration):

    initial = True

    dependencies = [
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
        ("documents", "0013_documentuploadpolicy"),
    ]

    operations = [
        migrations.CreateModel(
            name="BillingPageContent",
            fields=[
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("site_key", models.SlugField(default="default", max_length=80, unique=True)),
                ("hero_badge", models.CharField(default="All plans include all features", max_length=160)),
                ("title", models.CharField(default="Affordable pricing for documents and ZATCA compliance", max_length=255)),
                ("subtitle", models.TextField(default="Choose a plan based on your team size and compliance workflow. Every plan includes unlimited documents and the full feature set.")),
                ("is_active", models.BooleanField(default=True)),
                ("metadata", models.JSONField(blank=True, default=dict)),
            ],
            options={
                "verbose_name": "Pricing page CMS",
                "verbose_name_plural": "Pricing page CMS",
                "ordering": ["site_key"],
            },
        ),
        migrations.CreateModel(
            name="BillingPlan",
            fields=[
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("slug", models.SlugField(max_length=80, unique=True)),
                ("family", models.CharField(choices=[("general", "General Documents"), ("zatca", "ZATCA Compliance")], max_length=20)),
                ("name", models.CharField(max_length=160)),
                ("badge", models.CharField(blank=True, max_length=80)),
                ("description", models.TextField(blank=True)),
                ("users_label", models.CharField(blank=True, max_length=80)),
                ("workspaces_label", models.CharField(blank=True, max_length=80)),
                ("documents_label", models.CharField(default="Unlimited documents", max_length=120)),
                ("cta_label", models.CharField(default="Choose Plan", max_length=80)),
                ("highlighted", models.BooleanField(default=False)),
                ("is_active", models.BooleanField(default=True)),
                ("display_order", models.PositiveSmallIntegerField(default=0)),
                ("grants_general_documents", models.BooleanField(default=False)),
                ("grants_zatca_compliance", models.BooleanField(default=False)),
                ("max_users", models.PositiveIntegerField(blank=True, null=True)),
                ("max_workspaces", models.PositiveIntegerField(blank=True, null=True)),
                ("unlimited_documents", models.BooleanField(default=True)),
                ("metadata", models.JSONField(blank=True, default=dict)),
            ],
            options={
                "ordering": ["family", "display_order", "name"],
            },
        ),
        migrations.CreateModel(
            name="BillingIntervalOption",
            fields=[
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("key", models.CharField(choices=[("monthly", "Monthly"), ("yearly", "Yearly"), ("five_year", "5-Year")], max_length=20)),
                ("label", models.CharField(max_length=100)),
                ("detail", models.CharField(blank=True, max_length=160)),
                ("display_order", models.PositiveSmallIntegerField(default=0)),
                ("is_active", models.BooleanField(default=True)),
                ("page", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="interval_options", to="billing.billingpagecontent")),
            ],
            options={"ordering": ["display_order", "key"]},
        ),
        migrations.CreateModel(
            name="BillingModeCard",
            fields=[
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("family", models.CharField(choices=[("general", "General Documents"), ("zatca", "ZATCA Compliance")], max_length=20)),
                ("title", models.CharField(max_length=180)),
                ("description", models.TextField(blank=True)),
                ("display_order", models.PositiveSmallIntegerField(default=0)),
                ("is_active", models.BooleanField(default=True)),
                ("page", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="mode_cards", to="billing.billingpagecontent")),
            ],
            options={"ordering": ["display_order", "family"]},
        ),
        migrations.CreateModel(
            name="BillingPlanFeature",
            fields=[
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("text", models.CharField(max_length=220)),
                ("display_order", models.PositiveSmallIntegerField(default=0)),
                ("is_active", models.BooleanField(default=True)),
                ("plan", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="features", to="billing.billingplan")),
            ],
            options={"ordering": ["display_order", "text"]},
        ),
        migrations.CreateModel(
            name="BillingPlanPrice",
            fields=[
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("interval", models.CharField(choices=[("monthly", "Monthly"), ("yearly", "Yearly"), ("five_year", "5-Year")], max_length=20)),
                ("amount_sar", models.DecimalField(decimal_places=2, default="0.00", max_digits=10)),
                ("suffix", models.CharField(default="/ month", max_length=50)),
                ("note", models.CharField(blank=True, max_length=160)),
                ("display_order", models.PositiveSmallIntegerField(default=0)),
                ("is_active", models.BooleanField(default=True)),
                ("plan", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="prices", to="billing.billingplan")),
            ],
            options={"ordering": ["display_order", "interval"]},
        ),
        migrations.CreateModel(
            name="BillingPolicyNote",
            fields=[
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("family", models.CharField(choices=[("general", "General Documents"), ("zatca", "ZATCA Compliance")], max_length=20)),
                ("title", models.CharField(max_length=220)),
                ("description", models.TextField(blank=True)),
                ("display_order", models.PositiveSmallIntegerField(default=0)),
                ("is_active", models.BooleanField(default=True)),
                ("page", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="policy_notes", to="billing.billingpagecontent")),
            ],
            options={"ordering": ["display_order", "family"]},
        ),
        migrations.CreateModel(
            name="BillingSection",
            fields=[
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("family", models.CharField(choices=[("general", "General Documents"), ("zatca", "ZATCA Compliance")], max_length=20)),
                ("title", models.CharField(max_length=180)),
                ("subtitle", models.TextField(blank=True)),
                ("display_order", models.PositiveSmallIntegerField(default=0)),
                ("is_active", models.BooleanField(default=True)),
                ("page", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="sections", to="billing.billingpagecontent")),
            ],
            options={"ordering": ["display_order", "family"]},
        ),
        migrations.CreateModel(
            name="BillingSubscription",
            fields=[
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("status", models.CharField(choices=[("active", "Active"), ("trialing", "Trialing"), ("past_due", "Past due"), ("cancelled", "Cancelled"), ("expired", "Expired")], default="active", max_length=20)),
                ("activated_for_testing", models.BooleanField(default=True)),
                ("started_at", models.DateTimeField(default=django.utils.timezone.now)),
                ("current_period_end", models.DateTimeField(blank=True, null=True)),
                ("cancelled_at", models.DateTimeField(blank=True, null=True)),
                ("metadata", models.JSONField(blank=True, default=dict)),
                ("business", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.CASCADE, related_name="billing_subscriptions", to="documents.businessaccount")),
                ("general_plan", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name="general_subscriptions", to="billing.billingplan")),
                ("selected_by", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name="selected_billing_subscriptions", to=settings.AUTH_USER_MODEL)),
                ("user", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="billing_subscriptions", to=settings.AUTH_USER_MODEL)),
                ("zatca_plan", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name="zatca_subscriptions", to="billing.billingplan")),
            ],
            options={"ordering": ["-updated_at", "-created_at"]},
        ),
        migrations.AddIndex(model_name="billingplan", index=models.Index(fields=["family", "is_active"], name="billing_bil_family_d4e984_idx")),
        migrations.AddIndex(model_name="billingplan", index=models.Index(fields=["display_order"], name="billing_bil_display_7db33f_idx")),
        migrations.AddIndex(model_name="billingsubscription", index=models.Index(fields=["user", "status"], name="billing_bil_user_id_50828a_idx")),
        migrations.AddIndex(model_name="billingsubscription", index=models.Index(fields=["business", "status"], name="billing_bil_busines_21cb42_idx")),
        migrations.AddConstraint(model_name="billingintervaloption", constraint=models.UniqueConstraint(fields=("page", "key"), name="unique_billing_interval_option_per_page")),
        migrations.AddConstraint(model_name="billingmodecard", constraint=models.UniqueConstraint(fields=("page", "family"), name="unique_billing_mode_card_per_page_family")),
        migrations.AddConstraint(model_name="billingplanprice", constraint=models.UniqueConstraint(fields=("plan", "interval"), name="unique_price_per_plan_interval")),
        migrations.AddConstraint(model_name="billingpolicynote", constraint=models.UniqueConstraint(fields=("page", "family"), name="unique_billing_policy_note_per_page_family")),
        migrations.AddConstraint(model_name="billingsection", constraint=models.UniqueConstraint(fields=("page", "family"), name="unique_billing_section_per_page_family")),
    ]
