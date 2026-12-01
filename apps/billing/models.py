from __future__ import annotations

from decimal import Decimal

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.utils import timezone
from django.utils.text import slugify

from apps.common.models import BaseUUIDModel


class BillingPlanFamily(models.TextChoices):
    GENERAL = "general", "General Documents"
    ZATCA = "zatca", "ZATCA Compliance"


class BillingInterval(models.TextChoices):
    MONTHLY = "monthly", "Monthly"
    YEARLY = "yearly", "Yearly"
    FIVE_YEAR = "five_year", "5-Year"


class SubscriptionStatus(models.TextChoices):
    ACTIVE = "active", "Active"
    TRIALING = "trialing", "Trialing"
    PAST_DUE = "past_due", "Past due"
    CANCELLED = "cancelled", "Cancelled"
    EXPIRED = "expired", "Expired"


class BillingPageContent(BaseUUIDModel):
    """Admin-editable CMS content for the pricing page."""

    site_key = models.SlugField(max_length=80, unique=True, default="default")
    hero_badge = models.CharField(max_length=160, default="All plans include all features")
    title = models.CharField(max_length=255, default="Affordable pricing for documents and ZATCA compliance")
    subtitle = models.TextField(
        default="Choose a plan based on your team size and compliance workflow. Every plan includes unlimited documents and the full feature set."
    )
    is_active = models.BooleanField(default=True)
    metadata = models.JSONField(default=dict, blank=True)

    class Meta:
        verbose_name = "Pricing page CMS"
        verbose_name_plural = "Pricing page CMS"
        ordering = ["site_key"]

    def clean(self):
        if not str(self.site_key or "").strip():
            raise ValidationError({"site_key": "Site key is required."})
        if not str(self.title or "").strip():
            raise ValidationError({"title": "Pricing page title is required."})

    def save(self, *args, **kwargs):
        self.site_key = slugify(str(self.site_key or "default"))[:80] or "default"
        self.hero_badge = str(self.hero_badge or "").strip()
        self.title = str(self.title or "").strip()
        self.subtitle = str(self.subtitle or "").strip()
        if not isinstance(self.metadata, dict):
            self.metadata = {}
        return super().save(*args, **kwargs)

    def __str__(self) -> str:
        return self.title or self.site_key


class BillingIntervalOption(BaseUUIDModel):
    page = models.ForeignKey(BillingPageContent, on_delete=models.CASCADE, related_name="interval_options")
    key = models.CharField(max_length=20, choices=BillingInterval.choices)
    label = models.CharField(max_length=100)
    detail = models.CharField(max_length=160, blank=True)
    display_order = models.PositiveSmallIntegerField(default=0)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["display_order", "key"]
        constraints = [
            models.UniqueConstraint(fields=["page", "key"], name="unique_billing_interval_option_per_page"),
        ]

    def __str__(self) -> str:
        return self.label


class BillingModeCard(BaseUUIDModel):
    page = models.ForeignKey(BillingPageContent, on_delete=models.CASCADE, related_name="mode_cards")
    family = models.CharField(max_length=20, choices=BillingPlanFamily.choices)
    title = models.CharField(max_length=180)
    description = models.TextField(blank=True)
    display_order = models.PositiveSmallIntegerField(default=0)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["display_order", "family"]
        constraints = [
            models.UniqueConstraint(fields=["page", "family"], name="unique_billing_mode_card_per_page_family"),
        ]

    def __str__(self) -> str:
        return self.title


class BillingSection(BaseUUIDModel):
    page = models.ForeignKey(BillingPageContent, on_delete=models.CASCADE, related_name="sections")
    family = models.CharField(max_length=20, choices=BillingPlanFamily.choices)
    title = models.CharField(max_length=180)
    subtitle = models.TextField(blank=True)
    display_order = models.PositiveSmallIntegerField(default=0)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["display_order", "family"]
        constraints = [
            models.UniqueConstraint(fields=["page", "family"], name="unique_billing_section_per_page_family"),
        ]

    def __str__(self) -> str:
        return self.title


class BillingPolicyNote(BaseUUIDModel):
    page = models.ForeignKey(BillingPageContent, on_delete=models.CASCADE, related_name="policy_notes")
    family = models.CharField(max_length=20, choices=BillingPlanFamily.choices)
    title = models.CharField(max_length=220)
    description = models.TextField(blank=True)
    display_order = models.PositiveSmallIntegerField(default=0)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["display_order", "family"]
        constraints = [
            models.UniqueConstraint(fields=["page", "family"], name="unique_billing_policy_note_per_page_family"),
        ]

    def __str__(self) -> str:
        return self.title


class BillingPlan(BaseUUIDModel):
    slug = models.SlugField(max_length=80, unique=True)
    family = models.CharField(max_length=20, choices=BillingPlanFamily.choices)
    name = models.CharField(max_length=160)
    badge = models.CharField(max_length=80, blank=True)
    description = models.TextField(blank=True)
    users_label = models.CharField(max_length=80, blank=True)
    workspaces_label = models.CharField(max_length=80, blank=True)
    documents_label = models.CharField(max_length=120, default="Unlimited documents")
    cta_label = models.CharField(max_length=80, default="Choose Plan")
    highlighted = models.BooleanField(default=False)
    is_active = models.BooleanField(default=True)
    display_order = models.PositiveSmallIntegerField(default=0)

    grants_general_documents = models.BooleanField(default=False)
    grants_zatca_compliance = models.BooleanField(default=False)
    max_users = models.PositiveIntegerField(null=True, blank=True)
    max_workspaces = models.PositiveIntegerField(null=True, blank=True)
    unlimited_documents = models.BooleanField(default=True)

    metadata = models.JSONField(default=dict, blank=True)

    class Meta:
        ordering = ["family", "display_order", "name"]
        indexes = [
            models.Index(fields=["family", "is_active"]),
            models.Index(fields=["display_order"]),
        ]

    def clean(self):
        if not str(self.name or "").strip():
            raise ValidationError({"name": "Plan name is required."})

    def save(self, *args, **kwargs):
        self.name = str(self.name or "").strip()
        self.slug = slugify(str(self.slug or self.name))[:80]
        if self.family == BillingPlanFamily.GENERAL:
            self.grants_general_documents = True
        if self.family == BillingPlanFamily.ZATCA:
            self.grants_zatca_compliance = True
        if not isinstance(self.metadata, dict):
            self.metadata = {}
        return super().save(*args, **kwargs)

    def __str__(self) -> str:
        return self.name


class BillingPlanPrice(BaseUUIDModel):
    plan = models.ForeignKey(BillingPlan, on_delete=models.CASCADE, related_name="prices")
    interval = models.CharField(max_length=20, choices=BillingInterval.choices)
    amount_sar = models.DecimalField(max_digits=10, decimal_places=2, default=Decimal("0.00"))
    suffix = models.CharField(max_length=50, default="/ month")
    note = models.CharField(max_length=160, blank=True)
    display_order = models.PositiveSmallIntegerField(default=0)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["display_order", "interval"]
        constraints = [
            models.UniqueConstraint(fields=["plan", "interval"], name="unique_price_per_plan_interval"),
        ]

    def clean(self):
        if self.amount_sar < 0:
            raise ValidationError({"amount_sar": "Price cannot be negative."})

    def __str__(self) -> str:
        return f"{self.plan} — {self.get_interval_display()}"


class BillingPlanFeature(BaseUUIDModel):
    plan = models.ForeignKey(BillingPlan, on_delete=models.CASCADE, related_name="features")
    text = models.CharField(max_length=220)
    display_order = models.PositiveSmallIntegerField(default=0)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["display_order", "text"]

    def save(self, *args, **kwargs):
        self.text = str(self.text or "").strip()
        return super().save(*args, **kwargs)

    def __str__(self) -> str:
        return self.text


class BillingProductSetupStrategy(models.TextChoices):
    INSTANT = "instant", "Instant"
    AUTOMATIC = "automatic", "Automatic"
    GUIDED = "guided", "Guided"
    COMPLIANCE = "compliance", "Compliance onboarding"


class BillingAccountStatus(models.TextChoices):
    ACTIVE = "active", "Active"
    SUSPENDED = "suspended", "Suspended"
    CLOSED = "closed", "Closed"


class BillingSubscriptionProductStatus(models.TextChoices):
    ACTIVE = "active", "Active"
    SCHEDULED_REMOVAL = "scheduled-removal", "Scheduled for removal"
    SUSPENDED = "suspended", "Suspended"
    INACTIVE = "inactive", "Inactive"


class BillingBusinessAssignmentStatus(models.TextChoices):
    ACTIVE = "active", "Active"
    SCHEDULED_REMOVAL = "scheduled-removal", "Scheduled for removal"
    INACTIVE = "inactive", "Inactive"


BILLING_CAPACITY_ASSIGNMENT_STATES = (
    BillingBusinessAssignmentStatus.ACTIVE.value,
    BillingBusinessAssignmentStatus.SCHEDULED_REMOVAL.value,
)


class BillingSubscriptionState(models.TextChoices):
    """Account-level commercial lifecycle used by the production Billing UI contract."""

    TRIALING = "trialing", "Trialing"
    ACTIVE = "active", "Active"
    PAYMENT_PENDING = "payment-pending", "Payment pending"
    PAST_DUE = "past-due", "Past due"
    GRACE = "grace", "Grace"
    RESTRICTED = "restricted", "Restricted"
    CANCEL_SCHEDULED = "cancel-scheduled", "Cancellation scheduled"
    CANCELLED = "cancelled", "Cancelled"
    EXPIRED = "expired", "Expired"
    SUSPENDED = "suspended", "Suspended"


BILLING_OPEN_SUBSCRIPTION_STATES = (
    BillingSubscriptionState.TRIALING.value,
    BillingSubscriptionState.ACTIVE.value,
    BillingSubscriptionState.PAYMENT_PENDING.value,
    BillingSubscriptionState.PAST_DUE.value,
    BillingSubscriptionState.GRACE.value,
    BillingSubscriptionState.RESTRICTED.value,
    BillingSubscriptionState.CANCEL_SCHEDULED.value,
    BillingSubscriptionState.SUSPENDED.value,
)


class BillingProduct(BaseUUIDModel):
    """Sellable product catalog independent from plan tier and runtime readiness."""

    code = models.SlugField(max_length=64, unique=True)
    name = models.CharField(max_length=160)
    description = models.TextField(blank=True)
    setup_strategy = models.CharField(
        max_length=20,
        choices=BillingProductSetupStrategy.choices,
        default=BillingProductSetupStrategy.GUIDED,
    )
    is_active = models.BooleanField(default=True)
    is_sellable = models.BooleanField(default=True)
    storage_contribution_enabled = models.BooleanField(default=True)
    display_order = models.PositiveSmallIntegerField(default=0)
    metadata = models.JSONField(default=dict, blank=True)

    class Meta:
        ordering = ["display_order", "name"]
        indexes = [
            models.Index(fields=["is_active", "is_sellable"], name="bill_prod_active_idx"),
        ]

    def clean(self):
        if not str(self.name or "").strip():
            raise ValidationError({"name": "Product name is required."})
        if not slugify(str(self.code or "").strip()):
            raise ValidationError({"code": "Product code is required."})

    def save(self, *args, **kwargs):
        self.code = slugify(str(self.code or self.name))[:64]
        self.name = str(self.name or "").strip()
        self.description = str(self.description or "").strip()
        if not isinstance(self.metadata, dict):
            self.metadata = {}
        return super().save(*args, **kwargs)

    def __str__(self) -> str:
        return self.name


class BillingOperatingPlan(BaseUUIDModel):
    """Commercial tier (Essentials/Business/Scale), separate from products."""

    code = models.SlugField(max_length=64, unique=True)
    name = models.CharField(max_length=160)
    badge = models.CharField(max_length=80, blank=True)
    description = models.TextField(blank=True)
    business_limit = models.PositiveIntegerField(null=True, blank=True)
    business_limit_label = models.CharField(max_length=40, blank=True)
    storage_contribution_bytes = models.PositiveBigIntegerField(default=0)
    unlimited_internal_users = models.BooleanField(default=True)
    support_level = models.CharField(max_length=80, blank=True)
    default_currency = models.CharField(max_length=3, default="SAR")
    is_active = models.BooleanField(default=True)
    display_order = models.PositiveSmallIntegerField(default=0)
    metadata = models.JSONField(default=dict, blank=True)

    class Meta:
        ordering = ["display_order", "name"]
        indexes = [
            models.Index(fields=["is_active", "display_order"], name="bill_plan_active_idx"),
        ]

    def clean(self):
        if not str(self.name or "").strip():
            raise ValidationError({"name": "Plan name is required."})
        if self.business_limit is not None and self.business_limit < 1:
            raise ValidationError({"business_limit": "Business limit must be at least 1 when set."})
        currency = str(self.default_currency or "").strip().upper()
        if len(currency) != 3:
            raise ValidationError({"default_currency": "Currency must be a 3-letter code."})

    def save(self, *args, **kwargs):
        self.code = slugify(str(self.code or self.name))[:64]
        self.name = str(self.name or "").strip()
        self.badge = str(self.badge or "").strip()
        self.description = str(self.description or "").strip()
        self.business_limit_label = str(self.business_limit_label or "").strip()
        self.support_level = str(self.support_level or "").strip()
        self.default_currency = str(self.default_currency or "SAR").strip().upper()
        if not isinstance(self.metadata, dict):
            self.metadata = {}
        return super().save(*args, **kwargs)

    def __str__(self) -> str:
        return self.name


class BillingPlanProduct(BaseUUIDModel):
    """Availability of a product on an operating plan."""

    plan = models.ForeignKey(BillingOperatingPlan, on_delete=models.CASCADE, related_name="product_options")
    product = models.ForeignKey(BillingProduct, on_delete=models.PROTECT, related_name="plan_options")
    is_available = models.BooleanField(default=True)
    display_order = models.PositiveSmallIntegerField(default=0)
    metadata = models.JSONField(default=dict, blank=True)

    class Meta:
        ordering = ["display_order", "created_at"]
        constraints = [
            models.UniqueConstraint(fields=["plan", "product"], name="bill_plan_product_uniq"),
        ]
        indexes = [
            models.Index(fields=["product", "is_available"], name="bill_planprod_prod_idx"),
        ]

    def save(self, *args, **kwargs):
        if not isinstance(self.metadata, dict):
            self.metadata = {}
        return super().save(*args, **kwargs)

    def __str__(self) -> str:
        return f"{self.plan} — {self.product}"


class BillingProductPrice(BaseUUIDModel):
    """Versioned price for one product on one operating plan."""

    plan_product = models.ForeignKey(BillingPlanProduct, on_delete=models.CASCADE, related_name="prices")
    interval = models.CharField(max_length=20, choices=BillingInterval.choices)
    currency = models.CharField(max_length=3, default="SAR")
    amount_ex_vat = models.DecimalField(max_digits=12, decimal_places=2, default=Decimal("0.00"))
    effective_from = models.DateField(default=timezone.localdate)
    effective_until = models.DateField(null=True, blank=True)
    is_active = models.BooleanField(default=True)
    metadata = models.JSONField(default=dict, blank=True)

    class Meta:
        ordering = ["plan_product", "interval", "-effective_from"]
        constraints = [
            models.UniqueConstraint(
                fields=["plan_product", "interval", "currency", "effective_from"],
                name="bill_price_version_uniq",
            ),
        ]
        indexes = [
            models.Index(
                fields=["plan_product", "interval", "currency", "is_active"],
                name="bill_price_lookup_idx",
            ),
        ]

    def clean(self):
        if self.amount_ex_vat < 0:
            raise ValidationError({"amount_ex_vat": "Price cannot be negative."})
        currency = str(self.currency or "").strip().upper()
        if len(currency) != 3:
            raise ValidationError({"currency": "Currency must be a 3-letter code."})
        if self.effective_until is not None and self.effective_until < self.effective_from:
            raise ValidationError({"effective_until": "Effective-until date cannot be before effective-from."})

    def save(self, *args, **kwargs):
        self.currency = str(self.currency or "SAR").strip().upper()
        if not isinstance(self.metadata, dict):
            self.metadata = {}
        return super().save(*args, **kwargs)

    def __str__(self) -> str:
        return f"{self.plan_product} — {self.interval} — {self.currency} {self.amount_ex_vat}"


class BillingAccount(BaseUUIDModel):
    """Account-level commercial owner for subscriptions and business-product assignments."""

    owner = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="billing_account",
    )
    status = models.CharField(max_length=20, choices=BillingAccountStatus.choices, default=BillingAccountStatus.ACTIVE)
    default_currency = models.CharField(max_length=3, default="SAR")
    timezone = models.CharField(max_length=100, default="Asia/Riyadh")
    metadata = models.JSONField(default=dict, blank=True)

    class Meta:
        ordering = ["owner"]
        indexes = [
            models.Index(fields=["status", "created_at"], name="bill_acct_active_idx"),
        ]

    def clean(self):
        currency = str(self.default_currency or "").strip().upper()
        if len(currency) != 3:
            raise ValidationError({"default_currency": "Currency must be a 3-letter code."})
        if not str(self.timezone or "").strip():
            raise ValidationError({"timezone": "Timezone is required."})

    def save(self, *args, **kwargs):
        self.default_currency = str(self.default_currency or "SAR").strip().upper()
        self.timezone = str(self.timezone or "Asia/Riyadh").strip() or "Asia/Riyadh"
        if not isinstance(self.metadata, dict):
            self.metadata = {}
        return super().save(*args, **kwargs)

    def __str__(self) -> str:
        return f"Billing account — {self.owner}"


class BillingAccountSubscription(BaseUUIDModel):
    """Generic account-level subscription; live only for accounts parity-promoted to assignment authority."""

    OPEN_STATES = BILLING_OPEN_SUBSCRIPTION_STATES

    billing_account = models.ForeignKey(BillingAccount, on_delete=models.PROTECT, related_name="subscriptions")
    plan = models.ForeignKey(BillingOperatingPlan, on_delete=models.PROTECT, related_name="subscriptions")
    status = models.CharField(max_length=24, choices=BillingSubscriptionState.choices, default=BillingSubscriptionState.ACTIVE)
    billing_interval = models.CharField(max_length=20, choices=BillingInterval.choices, default=BillingInterval.MONTHLY)
    current_period_start = models.DateTimeField(default=timezone.now)
    current_period_end = models.DateTimeField(null=True, blank=True)
    trial_end = models.DateTimeField(null=True, blank=True)
    grace_until = models.DateTimeField(null=True, blank=True)
    cancel_at_period_end = models.BooleanField(default=False)
    cancellation_effective_at = models.DateTimeField(null=True, blank=True)
    provider = models.SlugField(max_length=40, blank=True)
    provider_subscription_id = models.CharField(max_length=160, blank=True)
    revision = models.PositiveBigIntegerField(default=1)
    metadata = models.JSONField(default=dict, blank=True)

    class Meta:
        ordering = ["-updated_at", "-created_at"]
        constraints = [
            models.CheckConstraint(condition=models.Q(revision__gte=1), name="bill_sub_revision_gte1"),
            models.UniqueConstraint(
                fields=["provider", "provider_subscription_id"],
                condition=~models.Q(provider_subscription_id=""),
                name="bill_provider_sub_uniq",
            ),
            models.CheckConstraint(
                condition=(
                    (models.Q(provider="") & models.Q(provider_subscription_id=""))
                    | (~models.Q(provider="") & ~models.Q(provider_subscription_id=""))
                ),
                name="bill_provider_pair_ck",
            ),
            models.UniqueConstraint(
                fields=["billing_account"],
                condition=models.Q(status__in=BILLING_OPEN_SUBSCRIPTION_STATES),
                name="bill_one_open_sub_uniq",
            ),
        ]
        indexes = [
            models.Index(fields=["billing_account", "status"], name="bill_sub_acct_state_idx"),
            models.Index(fields=["current_period_end"], name="bill_sub_period_end_idx"),
        ]

    def clean(self):
        if self.current_period_end is not None and self.current_period_end < self.current_period_start:
            raise ValidationError({"current_period_end": "Period end cannot be before period start."})
        if self.trial_end is not None and self.trial_end < self.current_period_start:
            raise ValidationError({"trial_end": "Trial end cannot be before period start."})
        if self.revision < 1:
            raise ValidationError({"revision": "Revision must be at least 1."})
        if bool(self.provider) != bool(self.provider_subscription_id):
            raise ValidationError({"provider_subscription_id": "Provider and provider subscription id must be set together."})

    @property
    def is_open(self) -> bool:
        return self.status in self.OPEN_STATES

    def save(self, *args, **kwargs):
        self.provider = slugify(str(self.provider or ""))[:40]
        self.provider_subscription_id = str(self.provider_subscription_id or "").strip()
        if not isinstance(self.metadata, dict):
            self.metadata = {}
        return super().save(*args, **kwargs)

    def __str__(self) -> str:
        return f"{self.billing_account} — {self.plan} — {self.get_status_display()}"


class BillingSubscriptionProduct(BaseUUIDModel):
    """Commercial product attached to one account subscription.

    This is deliberately separate from product readiness and user authorization.
    It becomes commercial entitlement authority only after the owning billing account passes
    the compatibility parity gate and is explicitly promoted.
    """

    subscription = models.ForeignKey(
        BillingAccountSubscription,
        on_delete=models.PROTECT,
        related_name="subscription_products",
    )
    product = models.ForeignKey(
        BillingProduct,
        on_delete=models.PROTECT,
        related_name="subscription_products",
    )
    status = models.CharField(
        max_length=24,
        choices=BillingSubscriptionProductStatus.choices,
        default=BillingSubscriptionProductStatus.ACTIVE,
    )
    activated_at = models.DateTimeField(default=timezone.now)
    removal_effective_at = models.DateTimeField(null=True, blank=True)
    storage_contribution_bytes = models.PositiveBigIntegerField(default=0)
    revision = models.PositiveBigIntegerField(default=1)
    metadata = models.JSONField(default=dict, blank=True)

    class Meta:
        ordering = ["product__display_order", "product__name"]
        constraints = [
            models.UniqueConstraint(
                fields=["subscription", "product"],
                name="bill_subprod_uniq",
            ),
            models.CheckConstraint(
                condition=models.Q(revision__gte=1),
                name="bill_subprod_rev_gte1",
            ),
        ]
        indexes = [
            models.Index(fields=["subscription", "status"], name="bill_subprod_state_idx"),
            models.Index(fields=["product", "status"], name="bill_subprod_prod_idx"),
        ]

    def clean(self):
        if self.revision < 1:
            raise ValidationError({"revision": "Revision must be at least 1."})
        if self.status == BillingSubscriptionProductStatus.SCHEDULED_REMOVAL and self.removal_effective_at is None:
            raise ValidationError({"removal_effective_at": "Scheduled product removal requires an effective date."})
        if self.status != BillingSubscriptionProductStatus.SCHEDULED_REMOVAL and self.removal_effective_at is not None:
            raise ValidationError({"removal_effective_at": "Removal effective date is only valid for scheduled removal."})
        if self.subscription_id and self.product_id:
            available = BillingPlanProduct.objects.filter(
                plan_id=self.subscription.plan_id,
                product_id=self.product_id,
                is_available=True,
            ).exists()
            if not available:
                raise ValidationError({"product": "This product is not available on the subscription plan."})

    def save(self, *args, **kwargs):
        if not isinstance(self.metadata, dict):
            self.metadata = {}
        return super().save(*args, **kwargs)

    def __str__(self) -> str:
        return f"{self.subscription} — {self.product} — {self.get_status_display()}"


class BillingBusinessProductAssignment(BaseUUIDModel):
    """Assign one subscribed product to one business without conflating user access/readiness."""

    subscription_product = models.ForeignKey(
        BillingSubscriptionProduct,
        on_delete=models.PROTECT,
        related_name="business_assignments",
    )
    business = models.ForeignKey(
        "documents.BusinessAccount",
        on_delete=models.PROTECT,
        related_name="billing_product_assignments",
    )
    status = models.CharField(
        max_length=24,
        choices=BillingBusinessAssignmentStatus.choices,
        default=BillingBusinessAssignmentStatus.ACTIVE,
    )
    assigned_at = models.DateTimeField(default=timezone.now)
    removal_effective_at = models.DateTimeField(null=True, blank=True)
    revision = models.PositiveBigIntegerField(default=1)
    metadata = models.JSONField(default=dict, blank=True)

    class Meta:
        ordering = ["business__name", "subscription_product__product__display_order"]
        constraints = [
            models.UniqueConstraint(
                fields=["subscription_product", "business"],
                name="bill_bizprod_uniq",
            ),
            models.CheckConstraint(
                condition=models.Q(revision__gte=1),
                name="bill_bizprod_rev_gte1",
            ),
        ]
        indexes = [
            models.Index(fields=["business", "status"], name="bill_bizprod_biz_idx"),
            models.Index(fields=["subscription_product", "status"], name="bill_bizprod_sub_idx"),
        ]

    def clean(self):
        if self.revision < 1:
            raise ValidationError({"revision": "Revision must be at least 1."})
        if self.status == BillingBusinessAssignmentStatus.SCHEDULED_REMOVAL and self.removal_effective_at is None:
            raise ValidationError({"removal_effective_at": "Scheduled assignment removal requires an effective date."})
        if self.status != BillingBusinessAssignmentStatus.SCHEDULED_REMOVAL and self.removal_effective_at is not None:
            raise ValidationError({"removal_effective_at": "Removal effective date is only valid for scheduled removal."})
        if self.subscription_product_id and self.business_id:
            owner_id = self.subscription_product.subscription.billing_account.owner_id
            if self.business.owner_id != owner_id:
                raise ValidationError({"business": "Business must belong to the billing account owner."})

    def save(self, *args, **kwargs):
        if not isinstance(self.metadata, dict):
            self.metadata = {}
        return super().save(*args, **kwargs)

    def __str__(self) -> str:
        return f"{self.business} — {self.subscription_product.product} — {self.get_status_display()}"


class BillingAuditSource(models.TextChoices):
    DJANGO_ADMIN = "django_admin", "Django Admin"
    SYSTEM = "system", "System"
    API = "api", "API"
    PROVIDER = "provider", "Payment provider"


class BillingAuditEvent(BaseUUIDModel):
    """Append-only evidence for commercial control-plane mutations.

    This model is introduced with the Django Admin control center so customer-facing
    commercial changes never depend only on Django's mutable LogEntry history. Provider
    and payment events can reuse the same evidence stream in later Billing slices.
    """

    billing_account = models.ForeignKey(
        BillingAccount,
        on_delete=models.PROTECT,
        related_name="audit_events",
        null=True,
        blank=True,
    )
    business = models.ForeignKey(
        "documents.BusinessAccount",
        on_delete=models.PROTECT,
        related_name="billing_audit_events",
        null=True,
        blank=True,
    )
    product = models.ForeignKey(
        BillingProduct,
        on_delete=models.PROTECT,
        related_name="audit_events",
        null=True,
        blank=True,
    )
    subscription = models.ForeignKey(
        BillingAccountSubscription,
        on_delete=models.PROTECT,
        related_name="audit_events",
        null=True,
        blank=True,
    )
    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="billing_audit_events",
        null=True,
        blank=True,
    )
    action = models.CharField(max_length=120)
    old_state = models.JSONField(default=dict, blank=True)
    new_state = models.JSONField(default=dict, blank=True)
    reason = models.TextField()
    request_id = models.CharField(max_length=160, blank=True)
    source = models.CharField(
        max_length=32,
        choices=BillingAuditSource.choices,
        default=BillingAuditSource.SYSTEM,
    )
    metadata = models.JSONField(default=dict, blank=True)

    class Meta:
        ordering = ["-created_at", "-id"]
        indexes = [
            models.Index(fields=["billing_account", "created_at"], name="bill_audit_acct_idx"),
            models.Index(fields=["action", "created_at"], name="bill_audit_action_idx"),
            models.Index(fields=["business", "created_at"], name="bill_audit_biz_idx"),
        ]

    def clean(self):
        self.action = str(self.action or "").strip()
        self.reason = str(self.reason or "").strip()
        self.request_id = str(self.request_id or "").strip()
        if not self.action:
            raise ValidationError({"action": "Audit action is required."})
        if not self.reason:
            raise ValidationError({"reason": "Audit reason is required."})
        if not isinstance(self.old_state, dict):
            raise ValidationError({"old_state": "Old state must be an object."})
        if not isinstance(self.new_state, dict):
            raise ValidationError({"new_state": "New state must be an object."})
        if not isinstance(self.metadata, dict):
            raise ValidationError({"metadata": "Metadata must be an object."})

    def save(self, *args, **kwargs):
        if not self._state.adding:
            raise ValidationError("Billing audit events are immutable.")
        self.full_clean()
        return super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValidationError("Billing audit events are immutable and cannot be deleted.")

    def __str__(self) -> str:
        return f"{self.action} — {self.billing_account or 'global catalog'} — {self.created_at}"


class BillingCustomerMutationStatus(models.TextChoices):
    PROCESSING = "processing", "Processing"
    APPLIED = "applied", "Applied"
    BLOCKED = "blocked", "Blocked"


class BillingCustomerMutation(BaseUUIDModel):
    """Idempotency receipt for owner-initiated Billing commercial mutations.

    One idempotency key is unique per Billing account. Replays return the retained
    response only when the operation and request fingerprint match exactly. The
    receipt is append-only from the customer API perspective and is not a second
    entitlement authority.
    """

    billing_account = models.ForeignKey(
        BillingAccount,
        on_delete=models.PROTECT,
        related_name="customer_mutations",
    )
    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="billing_customer_mutations",
    )
    idempotency_key = models.CharField(max_length=160)
    operation = models.CharField(max_length=80)
    request_fingerprint = models.CharField(max_length=64)
    status = models.CharField(
        max_length=20,
        choices=BillingCustomerMutationStatus.choices,
        default=BillingCustomerMutationStatus.PROCESSING,
    )
    response = models.JSONField(default=dict, blank=True)

    class Meta:
        ordering = ["-created_at", "-id"]
        constraints = [
            models.UniqueConstraint(
                fields=["billing_account", "idempotency_key"],
                name="bill_customer_idem_uniq",
            ),
        ]
        indexes = [
            models.Index(fields=["billing_account", "created_at"], name="bill_custmut_acct_idx"),
            models.Index(fields=["operation", "created_at"], name="bill_custmut_op_idx"),
        ]

    def clean(self):
        self.idempotency_key = str(self.idempotency_key or "").strip()
        self.operation = str(self.operation or "").strip()
        self.request_fingerprint = str(self.request_fingerprint or "").strip().lower()
        if not self.idempotency_key:
            raise ValidationError({"idempotency_key": "Idempotency key is required."})
        if not self.operation:
            raise ValidationError({"operation": "Mutation operation is required."})
        if len(self.request_fingerprint) != 64:
            raise ValidationError({"request_fingerprint": "Request fingerprint must be a SHA-256 hex digest."})
        if not isinstance(self.response, dict):
            raise ValidationError({"response": "Mutation response must be an object."})

    def save(self, *args, **kwargs):
        self.idempotency_key = str(self.idempotency_key or "").strip()[:160]
        self.operation = str(self.operation or "").strip()[:80]
        self.request_fingerprint = str(self.request_fingerprint or "").strip().lower()[:64]
        if not isinstance(self.response, dict):
            self.response = {}
        return super().save(*args, **kwargs)

    def __str__(self) -> str:
        return f"{self.billing_account} — {self.operation} — {self.status}"


class BillingStorageAddonStatus(models.TextChoices):
    PENDING_PAYMENT = "pending-payment", "Pending payment"
    ACTIVE = "active", "Active"
    SCHEDULED_REMOVAL = "scheduled-removal", "Scheduled for removal"
    INACTIVE = "inactive", "Inactive"


class BillingStorageAddonOffer(BaseUUIDModel):
    """Admin-priced one-time pooled-storage capacity pack offered to customers."""

    code = models.SlugField(max_length=64, unique=True)
    name = models.CharField(max_length=160)
    capacity_bytes = models.PositiveBigIntegerField()
    amount_ex_vat = models.DecimalField(max_digits=14, decimal_places=2)
    vat_rate = models.DecimalField(max_digits=6, decimal_places=3, default=Decimal("0.150"))
    currency = models.CharField(max_length=3, default="SAR")
    is_active = models.BooleanField(default=True)
    display_order = models.PositiveIntegerField(default=0)
    metadata = models.JSONField(default=dict, blank=True)

    class Meta:
        ordering = ["display_order", "capacity_bytes", "name"]
        constraints = [
            models.CheckConstraint(condition=models.Q(capacity_bytes__gt=0), name="bill_storoffer_bytes_gt0"),
            models.CheckConstraint(condition=models.Q(amount_ex_vat__gt=0), name="bill_storoffer_price_gt0"),
            models.CheckConstraint(condition=models.Q(vat_rate__gte=0, vat_rate__lte=1), name="bill_storoffer_vat_range"),
        ]

    def clean(self):
        self.currency = str(self.currency or "SAR").strip().upper()
        if len(self.currency) != 3:
            raise ValidationError({"currency": "Currency must be a 3-letter code."})
        if self.capacity_bytes < 1:
            raise ValidationError({"capacity_bytes": "Storage offer capacity must be greater than zero."})
        if self.amount_ex_vat <= 0:
            raise ValidationError({"amount_ex_vat": "Storage offer price must be greater than zero."})
        if self.vat_rate < 0 or self.vat_rate > 1:
            raise ValidationError({"vat_rate": "VAT rate must be a fraction between 0 and 1."})

    def save(self, *args, **kwargs):
        self.currency = str(self.currency or "SAR").strip().upper()
        if not isinstance(self.metadata, dict):
            self.metadata = {}
        return super().save(*args, **kwargs)

    def __str__(self) -> str:
        return f"{self.name} — {self.capacity_bytes} bytes — {self.currency} {self.amount_ex_vat}"


class BillingStorageAddon(BaseUUIDModel):
    """Additional pooled storage attached to one generic subscription.

    Customer purchases are created only after a verified provider checkout succeeds.
    Historical/manual add-ons may retain a null offer reference.
    """

    subscription = models.ForeignKey(
        BillingAccountSubscription,
        on_delete=models.PROTECT,
        related_name="storage_addons",
    )
    offer = models.ForeignKey(
        BillingStorageAddonOffer,
        on_delete=models.PROTECT,
        related_name="purchased_addons",
        null=True,
        blank=True,
    )
    capacity_bytes = models.PositiveBigIntegerField()
    status = models.CharField(
        max_length=24,
        choices=BillingStorageAddonStatus.choices,
        default=BillingStorageAddonStatus.PENDING_PAYMENT,
    )
    activated_at = models.DateTimeField(null=True, blank=True)
    removal_effective_at = models.DateTimeField(null=True, blank=True)
    revision = models.PositiveBigIntegerField(default=1)
    provider_reference = models.CharField(max_length=160, blank=True)
    metadata = models.JSONField(default=dict, blank=True)

    class Meta:
        ordering = ["-created_at", "-id"]
        constraints = [
            models.CheckConstraint(condition=models.Q(capacity_bytes__gt=0), name="bill_storage_addon_bytes_gt0"),
            models.CheckConstraint(condition=models.Q(revision__gte=1), name="bill_storage_addon_rev_gte1"),
        ]
        indexes = [
            models.Index(fields=["subscription", "status"], name="bill_storaddon_sub_idx"),
        ]

    def clean(self):
        if self.capacity_bytes < 1:
            raise ValidationError({"capacity_bytes": "Storage add-on capacity must be greater than zero."})
        if self.revision < 1:
            raise ValidationError({"revision": "Revision must be at least 1."})
        if self.status in {BillingStorageAddonStatus.ACTIVE, BillingStorageAddonStatus.SCHEDULED_REMOVAL} and self.activated_at is None:
            raise ValidationError({"activated_at": "Activated or scheduled-removal storage add-ons require an activation timestamp."})
        if self.status == BillingStorageAddonStatus.SCHEDULED_REMOVAL and self.removal_effective_at is None:
            raise ValidationError({"removal_effective_at": "Scheduled removal requires an effective timestamp."})
        if self.status != BillingStorageAddonStatus.SCHEDULED_REMOVAL and self.removal_effective_at is not None:
            raise ValidationError({"removal_effective_at": "Removal effective timestamp is only valid for scheduled removal."})

    def save(self, *args, **kwargs):
        self.provider_reference = str(self.provider_reference or "").strip()
        if not isinstance(self.metadata, dict):
            self.metadata = {}
        return super().save(*args, **kwargs)

    def __str__(self) -> str:
        return f"{self.subscription} — {self.capacity_bytes} bytes — {self.get_status_display()}"


class BillingStorageAdjustment(BaseUUIDModel):
    """Auditable non-product pooled-storage entitlement adjustment.

    Positive values grant capacity; negative values reduce it. This is a retained
    control-plane record, not a usage counter and not a payment record.
    """

    billing_account = models.ForeignKey(
        BillingAccount,
        on_delete=models.PROTECT,
        related_name="storage_adjustments",
    )
    bytes_delta = models.BigIntegerField()
    reason = models.TextField()
    effective_from = models.DateTimeField(default=timezone.now)
    effective_until = models.DateTimeField(null=True, blank=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="billing_storage_adjustments",
        null=True,
        blank=True,
    )
    metadata = models.JSONField(default=dict, blank=True)

    class Meta:
        ordering = ["-effective_from", "-created_at"]
        constraints = [
            models.CheckConstraint(condition=~models.Q(bytes_delta=0), name="bill_storage_adj_nonzero"),
        ]
        indexes = [
            models.Index(fields=["billing_account", "effective_from"], name="bill_storadj_acct_idx"),
        ]

    def clean(self):
        self.reason = str(self.reason or "").strip()
        if not self.reason:
            raise ValidationError({"reason": "Storage adjustment reason is required."})
        if int(self.bytes_delta or 0) == 0:
            raise ValidationError({"bytes_delta": "Storage adjustment cannot be zero."})
        if self.effective_until is not None and self.effective_until <= self.effective_from:
            raise ValidationError({"effective_until": "Effective-until must be after effective-from."})
        if not isinstance(self.metadata, dict):
            raise ValidationError({"metadata": "Metadata must be an object."})

    def save(self, *args, **kwargs):
        if self.pk and type(self).objects.filter(pk=self.pk).exists():
            raise ValidationError("Storage adjustments are immutable; create a compensating adjustment instead.")
        if not isinstance(self.metadata, dict):
            self.metadata = {}
        return super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValidationError("Storage adjustments are retained evidence and cannot be deleted.")

    def __str__(self) -> str:
        return f"{self.billing_account} — {self.bytes_delta:+d} bytes"


class BillingStorageEntitlement(BaseUUIDModel):
    """Materialized current pooled-storage entitlement for one subscription."""

    subscription = models.OneToOneField(
        BillingAccountSubscription,
        on_delete=models.PROTECT,
        related_name="storage_entitlement",
    )
    included_product_bytes = models.PositiveBigIntegerField(default=0)
    addon_bytes = models.PositiveBigIntegerField(default=0)
    adjustment_bytes = models.BigIntegerField(default=0)
    total_bytes = models.PositiveBigIntegerField(default=0)
    calculated_at = models.DateTimeField(default=timezone.now)
    revision = models.PositiveBigIntegerField(default=1)
    metadata = models.JSONField(default=dict, blank=True)

    class Meta:
        ordering = ["-calculated_at"]
        constraints = [
            models.CheckConstraint(condition=models.Q(revision__gte=1), name="bill_storent_rev_gte1"),
        ]

    def clean(self):
        expected = max(int(self.included_product_bytes) + int(self.addon_bytes) + int(self.adjustment_bytes), 0)
        if int(self.total_bytes) != expected:
            raise ValidationError({"total_bytes": "Storage entitlement total must equal product + add-on + adjustment capacity, floored at zero."})
        if self.revision < 1:
            raise ValidationError({"revision": "Revision must be at least 1."})
        if not isinstance(self.metadata, dict):
            raise ValidationError({"metadata": "Metadata must be an object."})

    def save(self, *args, **kwargs):
        self.total_bytes = max(int(self.included_product_bytes) + int(self.addon_bytes) + int(self.adjustment_bytes), 0)
        if not isinstance(self.metadata, dict):
            self.metadata = {}
        return super().save(*args, **kwargs)

    def __str__(self) -> str:
        return f"{self.subscription} — {self.total_bytes} bytes"


class BillingStorageUsageSnapshot(BaseUUIDModel):
    """Latest measured billable file usage for one business/product pair."""

    billing_account = models.ForeignKey(
        BillingAccount,
        on_delete=models.PROTECT,
        related_name="storage_usage_snapshots",
    )
    business = models.ForeignKey(
        "documents.BusinessAccount",
        on_delete=models.PROTECT,
        related_name="billing_storage_usage_snapshots",
    )
    product = models.ForeignKey(
        BillingProduct,
        on_delete=models.PROTECT,
        related_name="storage_usage_snapshots",
    )
    used_bytes = models.PositiveBigIntegerField(default=0)
    measured_at = models.DateTimeField(default=timezone.now)
    source = models.CharField(max_length=80)
    is_complete = models.BooleanField(default=True)
    metadata = models.JSONField(default=dict, blank=True)

    class Meta:
        ordering = ["business__name", "product__display_order", "product__name"]
        constraints = [
            models.UniqueConstraint(fields=["billing_account", "business", "product"], name="bill_storage_usage_scope_uniq"),
        ]
        indexes = [
            models.Index(fields=["billing_account", "measured_at"], name="bill_storuse_acct_idx"),
            models.Index(fields=["business", "product"], name="bill_storuse_bizprod_idx"),
        ]

    def clean(self):
        self.source = str(self.source or "").strip()
        if not self.source:
            raise ValidationError({"source": "Usage measurement source is required."})
        if self.business_id and self.billing_account_id and self.business.owner_id != self.billing_account.owner_id:
            raise ValidationError({"business": "Usage business must belong to the Billing account owner."})
        if not isinstance(self.metadata, dict):
            raise ValidationError({"metadata": "Metadata must be an object."})

    def save(self, *args, **kwargs):
        self.source = str(self.source or "").strip()[:80]
        if not isinstance(self.metadata, dict):
            self.metadata = {}
        return super().save(*args, **kwargs)

    def __str__(self) -> str:
        return f"{self.business} — {self.product} — {self.used_bytes} bytes"


class BillingProviderCustomerStatus(models.TextChoices):
    ACTIVE = "active", "Active"
    INACTIVE = "inactive", "Inactive"


class BillingPaymentMethodStatus(models.TextChoices):
    PENDING = "pending", "Pending"
    ACTIVE = "active", "Active"
    INACTIVE = "inactive", "Inactive"


class BillingPaymentMethodType(models.TextChoices):
    CARD = "card", "Card"
    BANK = "bank", "Bank"
    OTHER = "other", "Other"


_SENSITIVE_PAYMENT_METADATA_KEYS = {
    "card_number",
    "cardnumber",
    "pan",
    "cvv",
    "cvc",
    "security_code",
    "card_security_code",
    "track_data",
    "magnetic_stripe",
    "pin",
}


def _assert_safe_payment_metadata(value, *, path="metadata"):
    if value is None:
        return
    if isinstance(value, dict):
        for key, item in value.items():
            normalized = str(key or "").strip().lower().replace("-", "_").replace(" ", "_")
            if normalized in _SENSITIVE_PAYMENT_METADATA_KEYS:
                raise ValidationError({"metadata": f"Raw payment credential field '{path}.{key}' is prohibited."})
            _assert_safe_payment_metadata(item, path=f"{path}.{key}")
    elif isinstance(value, (list, tuple)):
        for index, item in enumerate(value):
            _assert_safe_payment_metadata(item, path=f"{path}[{index}]")


class BillingProfile(BaseUUIDModel):
    """Legal billing identity, separate from business profile and user authorization."""

    billing_account = models.OneToOneField(
        BillingAccount,
        on_delete=models.PROTECT,
        related_name="billing_profile",
    )
    legal_name = models.CharField(max_length=255)
    vat_number = models.CharField(max_length=64, blank=True)
    country = models.CharField(max_length=100)
    address = models.CharField(max_length=500)
    city = models.CharField(max_length=160)
    postal_code = models.CharField(max_length=40, blank=True)
    billing_email = models.EmailField(max_length=254)
    revision = models.PositiveBigIntegerField(default=1)
    metadata = models.JSONField(default=dict, blank=True)

    class Meta:
        ordering = ["billing_account"]
        constraints = [
            models.CheckConstraint(condition=models.Q(revision__gte=1), name="bill_profile_rev_gte1"),
        ]
        indexes = [
            models.Index(fields=["billing_email"], name="bill_profile_email_idx"),
        ]

    def clean(self):
        self.legal_name = str(self.legal_name or "").strip()
        self.vat_number = str(self.vat_number or "").strip()
        self.country = str(self.country or "").strip()
        self.address = str(self.address or "").strip()
        self.city = str(self.city or "").strip()
        self.postal_code = str(self.postal_code or "").strip()
        self.billing_email = str(self.billing_email or "").strip().lower()
        if not self.legal_name:
            raise ValidationError({"legal_name": "Legal billing name is required."})
        if not self.country:
            raise ValidationError({"country": "Billing country is required."})
        if not self.address:
            raise ValidationError({"address": "Billing address is required."})
        if not self.city:
            raise ValidationError({"city": "Billing city is required."})
        if not self.billing_email:
            raise ValidationError({"billing_email": "Billing email is required."})
        if self.revision < 1:
            raise ValidationError({"revision": "Revision must be at least 1."})
        if not isinstance(self.metadata, dict):
            raise ValidationError({"metadata": "Metadata must be an object."})

    def save(self, *args, **kwargs):
        self.legal_name = str(self.legal_name or "").strip()
        self.vat_number = str(self.vat_number or "").strip()
        self.country = str(self.country or "").strip()
        self.address = str(self.address or "").strip()
        self.city = str(self.city or "").strip()
        self.postal_code = str(self.postal_code or "").strip()
        self.billing_email = str(self.billing_email or "").strip().lower()
        if not isinstance(self.metadata, dict):
            self.metadata = {}
        return super().save(*args, **kwargs)

    def __str__(self) -> str:
        return f"{self.billing_account} — {self.legal_name}"


class BillingProviderCustomer(BaseUUIDModel):
    """Non-secret payment-provider customer reference. Raw credentials never belong here."""

    billing_account = models.ForeignKey(
        BillingAccount,
        on_delete=models.PROTECT,
        related_name="provider_customers",
    )
    provider = models.SlugField(max_length=40)
    provider_customer_id = models.CharField(max_length=200)
    status = models.CharField(
        max_length=20,
        choices=BillingProviderCustomerStatus.choices,
        default=BillingProviderCustomerStatus.ACTIVE,
    )
    metadata = models.JSONField(default=dict, blank=True)

    class Meta:
        ordering = ["billing_account", "provider"]
        constraints = [
            models.UniqueConstraint(fields=["billing_account", "provider"], name="bill_provcust_acct_uniq"),
            models.UniqueConstraint(fields=["provider", "provider_customer_id"], name="bill_provcust_ref_uniq"),
        ]
        indexes = [
            models.Index(fields=["provider", "status"], name="bill_provcust_state_idx"),
        ]

    def clean(self):
        self.provider = slugify(str(self.provider or ""))[:40]
        self.provider_customer_id = str(self.provider_customer_id or "").strip()
        if not self.provider:
            raise ValidationError({"provider": "Payment provider is required."})
        if not self.provider_customer_id:
            raise ValidationError({"provider_customer_id": "Provider customer reference is required."})
        if not isinstance(self.metadata, dict):
            raise ValidationError({"metadata": "Metadata must be an object."})
        _assert_safe_payment_metadata(self.metadata)

    def save(self, *args, **kwargs):
        self.provider = slugify(str(self.provider or ""))[:40]
        self.provider_customer_id = str(self.provider_customer_id or "").strip()
        if not isinstance(self.metadata, dict):
            self.metadata = {}
        _assert_safe_payment_metadata(self.metadata)
        return super().save(*args, **kwargs)

    def __str__(self) -> str:
        return f"{self.billing_account} — {self.provider} customer"


class BillingPaymentMethodReference(BaseUUIDModel):
    """Provider-managed payment method metadata; never stores PAN/CVV or other raw credentials."""

    provider_customer = models.ForeignKey(
        BillingProviderCustomer,
        on_delete=models.PROTECT,
        related_name="payment_methods",
    )
    provider_method_id = models.CharField(max_length=200)
    method_type = models.CharField(max_length=20, choices=BillingPaymentMethodType.choices, default=BillingPaymentMethodType.CARD)
    status = models.CharField(max_length=20, choices=BillingPaymentMethodStatus.choices, default=BillingPaymentMethodStatus.PENDING)
    brand = models.CharField(max_length=80, blank=True)
    last_four = models.CharField(max_length=4, blank=True)
    expiry_month = models.PositiveSmallIntegerField(null=True, blank=True)
    expiry_year = models.PositiveSmallIntegerField(null=True, blank=True)
    display_label = models.CharField(max_length=160, blank=True)
    is_default = models.BooleanField(default=False)
    metadata = models.JSONField(default=dict, blank=True)

    class Meta:
        ordering = ["-is_default", "-updated_at", "-created_at"]
        constraints = [
            models.UniqueConstraint(fields=["provider_customer", "provider_method_id"], name="bill_paymethod_ref_uniq"),
            models.UniqueConstraint(
                fields=["provider_customer"],
                condition=models.Q(is_default=True, status=BillingPaymentMethodStatus.ACTIVE),
                name="bill_default_paymethod_uniq",
            ),
        ]
        indexes = [
            models.Index(fields=["provider_customer", "status"], name="bill_paymethod_state_idx"),
        ]

    def clean(self):
        self.provider_method_id = str(self.provider_method_id or "").strip()
        self.brand = str(self.brand or "").strip()
        self.last_four = str(self.last_four or "").strip()
        self.display_label = str(self.display_label or "").strip()
        if not self.provider_method_id:
            raise ValidationError({"provider_method_id": "Provider payment-method reference is required."})
        if self.last_four and (len(self.last_four) != 4 or not self.last_four.isdigit()):
            raise ValidationError({"last_four": "Last four must contain exactly four digits."})
        if self.expiry_month is not None and not (1 <= int(self.expiry_month) <= 12):
            raise ValidationError({"expiry_month": "Expiry month must be between 1 and 12."})
        if self.expiry_year is not None and int(self.expiry_year) < 2000:
            raise ValidationError({"expiry_year": "Expiry year is invalid."})
        if self.is_default and self.status != BillingPaymentMethodStatus.ACTIVE:
            raise ValidationError({"is_default": "Only an active payment method can be default."})
        if not isinstance(self.metadata, dict):
            raise ValidationError({"metadata": "Metadata must be an object."})
        _assert_safe_payment_metadata(self.metadata)

    def save(self, *args, **kwargs):
        self.provider_method_id = str(self.provider_method_id or "").strip()
        self.brand = str(self.brand or "").strip()
        self.last_four = str(self.last_four or "").strip()
        self.display_label = str(self.display_label or "").strip()
        if not isinstance(self.metadata, dict):
            self.metadata = {}
        _assert_safe_payment_metadata(self.metadata)
        return super().save(*args, **kwargs)

    def __str__(self) -> str:
        label = self.display_label or self.brand or self.get_method_type_display()
        suffix = f" ···· {self.last_four}" if self.last_four else ""
        return f"{label}{suffix}"


class BillingInvoiceStatus(models.TextChoices):
    PENDING = "pending", "Pending"
    PAID = "paid", "Paid"
    FAILED = "failed", "Failed"


class BillingPaymentStatus(models.TextChoices):
    PENDING = "pending", "Pending"
    SUCCEEDED = "succeeded", "Succeeded"
    FAILED = "failed", "Failed"
    PARTIALLY_REFUNDED = "partially_refunded", "Partially refunded"
    REFUNDED = "refunded", "Refunded"


class BillingRefundStatus(models.TextChoices):
    PENDING = "pending", "Pending"
    SUCCEEDED = "succeeded", "Succeeded"
    FAILED = "failed", "Failed"


class BillingCreditStatus(models.TextChoices):
    ISSUED = "issued", "Issued"
    APPLIED = "applied", "Applied"


_MONEY_IMMUTABLE_FIELDS = (
    "currency",
    "subtotal",
    "vat_rate",
    "vat_amount",
    "total",
)


def _validate_money_breakdown(instance, *, validate_currency=True):
    for field_name in ("subtotal", "vat_rate", "vat_amount", "total"):
        value = getattr(instance, field_name)
        if value is None or value < Decimal("0"):
            raise ValidationError({field_name: f"{field_name.replace('_', ' ').title()} cannot be negative."})
    if instance.total != instance.subtotal + instance.vat_amount:
        raise ValidationError({"total": "Total must equal subtotal plus VAT amount."})
    if validate_currency:
        currency = str(instance.currency or "").strip().upper()
        if len(currency) != 3:
            raise ValidationError({"currency": "Currency must be a 3-letter code."})


def _prevent_financial_delete():
    raise ValidationError("Billing financial evidence is immutable and cannot be deleted.")


class BillingInvoice(BaseUUIDModel):
    """Immutable issued invoice amounts/snapshots with controlled payment-state transitions."""

    billing_account = models.ForeignKey(BillingAccount, on_delete=models.PROTECT, related_name="invoices")
    subscription = models.ForeignKey(BillingAccountSubscription, on_delete=models.PROTECT, related_name="invoices", null=True, blank=True)
    invoice_number = models.CharField(max_length=80, unique=True)
    period_start = models.DateTimeField()
    period_end = models.DateTimeField()
    plan_name = models.CharField(max_length=180)
    products_summary = models.CharField(max_length=300)
    subtotal = models.DecimalField(max_digits=14, decimal_places=2)
    vat_rate = models.DecimalField(max_digits=6, decimal_places=4, default=Decimal("15.0000"))
    vat_amount = models.DecimalField(max_digits=14, decimal_places=2)
    total = models.DecimalField(max_digits=14, decimal_places=2)
    currency = models.CharField(max_length=3, default="SAR")
    status = models.CharField(max_length=20, choices=BillingInvoiceStatus.choices, default=BillingInvoiceStatus.PENDING)
    issued_at = models.DateTimeField(default=timezone.now)
    due_at = models.DateTimeField(null=True, blank=True)
    paid_at = models.DateTimeField(null=True, blank=True)
    provider_reference = models.CharField(max_length=200, blank=True)
    billing_profile_snapshot = models.JSONField(default=dict, blank=True)
    evidence_file = models.FileField(upload_to="billing/invoices/%Y/%m/", blank=True)
    evidence_sha256 = models.CharField(max_length=64, blank=True)
    metadata = models.JSONField(default=dict, blank=True)

    IMMUTABLE_FIELDS = (
        "billing_account_id", "subscription_id", "invoice_number", "period_start", "period_end",
        "plan_name", "products_summary", *_MONEY_IMMUTABLE_FIELDS, "issued_at", "due_at",
        "billing_profile_snapshot", "evidence_file", "evidence_sha256",
    )

    class Meta:
        ordering = ["-issued_at", "-created_at"]
        constraints = [
            models.CheckConstraint(condition=models.Q(subtotal__gte=0), name="bill_inv_subtotal_gte0"),
            models.CheckConstraint(condition=models.Q(vat_amount__gte=0), name="bill_inv_vat_gte0"),
            models.CheckConstraint(condition=models.Q(total__gte=0), name="bill_inv_total_gte0"),
        ]
        indexes = [
            models.Index(fields=["billing_account", "issued_at"], name="bill_inv_acct_date_idx"),
            models.Index(fields=["billing_account", "status"], name="bill_inv_acct_state_idx"),
        ]

    def clean(self):
        self.invoice_number = str(self.invoice_number or "").strip()
        self.plan_name = str(self.plan_name or "").strip()
        self.products_summary = str(self.products_summary or "").strip()
        self.provider_reference = str(self.provider_reference or "").strip()
        self.currency = str(self.currency or "SAR").strip().upper()
        self.evidence_sha256 = str(self.evidence_sha256 or "").strip().lower()
        if not self.invoice_number:
            raise ValidationError({"invoice_number": "Invoice number is required."})
        if not self.plan_name:
            raise ValidationError({"plan_name": "Plan snapshot is required."})
        if self.period_end < self.period_start:
            raise ValidationError({"period_end": "Invoice period end cannot be before period start."})
        if self.paid_at is not None and self.status != BillingInvoiceStatus.PAID:
            raise ValidationError({"paid_at": "Paid timestamp requires paid invoice status."})
        if not isinstance(self.billing_profile_snapshot, dict):
            raise ValidationError({"billing_profile_snapshot": "Billing profile snapshot must be an object."})
        if not isinstance(self.metadata, dict):
            raise ValidationError({"metadata": "Metadata must be an object."})
        _validate_money_breakdown(self)

    def save(self, *args, **kwargs):
        self.invoice_number = str(self.invoice_number or "").strip()
        self.plan_name = str(self.plan_name or "").strip()
        self.products_summary = str(self.products_summary or "").strip()
        self.provider_reference = str(self.provider_reference or "").strip()
        self.currency = str(self.currency or "SAR").strip().upper()
        self.evidence_sha256 = str(self.evidence_sha256 or "").strip().lower()
        if not isinstance(self.billing_profile_snapshot, dict):
            self.billing_profile_snapshot = {}
        if not isinstance(self.metadata, dict):
            self.metadata = {}
        if self.pk:
            previous = type(self).objects.filter(pk=self.pk).first()
            if previous is not None:
                changed = [name for name in self.IMMUTABLE_FIELDS if getattr(previous, name) != getattr(self, name)]
                if changed:
                    raise ValidationError({"invoice": f"Issued invoice evidence is immutable ({', '.join(changed)})."})
        self.full_clean()
        return super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        _prevent_financial_delete()

    def __str__(self):
        return self.invoice_number


class BillingInvoiceLine(BaseUUIDModel):
    invoice = models.ForeignKey(BillingInvoice, on_delete=models.PROTECT, related_name="lines")
    sequence = models.PositiveIntegerField()
    product = models.ForeignKey(BillingProduct, on_delete=models.PROTECT, related_name="invoice_lines", null=True, blank=True)
    product_code = models.CharField(max_length=80, blank=True)
    product_name = models.CharField(max_length=180, blank=True)
    description = models.CharField(max_length=500)
    quantity = models.DecimalField(max_digits=12, decimal_places=3, default=Decimal("1.000"))
    unit_amount_ex_vat = models.DecimalField(max_digits=14, decimal_places=2)
    subtotal = models.DecimalField(max_digits=14, decimal_places=2)
    vat_rate = models.DecimalField(max_digits=6, decimal_places=4, default=Decimal("15.0000"))
    vat_amount = models.DecimalField(max_digits=14, decimal_places=2)
    total = models.DecimalField(max_digits=14, decimal_places=2)
    metadata = models.JSONField(default=dict, blank=True)

    class Meta:
        ordering = ["invoice", "sequence"]
        constraints = [
            models.UniqueConstraint(fields=["invoice", "sequence"], name="bill_invline_seq_uniq"),
            models.CheckConstraint(condition=models.Q(quantity__gt=0), name="bill_invline_qty_gt0"),
            models.CheckConstraint(condition=models.Q(unit_amount_ex_vat__gte=0), name="bill_invline_unit_gte0"),
            models.CheckConstraint(condition=models.Q(subtotal__gte=0), name="bill_invline_sub_gte0"),
            models.CheckConstraint(condition=models.Q(vat_amount__gte=0), name="bill_invline_vat_gte0"),
            models.CheckConstraint(condition=models.Q(total__gte=0), name="bill_invline_total_gte0"),
        ]
        indexes = [models.Index(fields=["invoice", "sequence"], name="bill_invline_order_idx")]

    def clean(self):
        self.product_code = str(self.product_code or "").strip().lower()
        self.product_name = str(self.product_name or "").strip()
        self.description = str(self.description or "").strip()
        if self.quantity <= 0:
            raise ValidationError({"quantity": "Invoice-line quantity must be positive."})
        if self.unit_amount_ex_vat < 0:
            raise ValidationError({"unit_amount_ex_vat": "Unit amount cannot be negative."})
        if not self.description:
            raise ValidationError({"description": "Invoice-line description is required."})
        if not isinstance(self.metadata, dict):
            raise ValidationError({"metadata": "Metadata must be an object."})
        _validate_money_breakdown(self, validate_currency=False)

    def save(self, *args, **kwargs):
        if self.pk and type(self).objects.filter(pk=self.pk).exists():
            raise ValidationError("Issued invoice lines are immutable.")
        self.product_code = str(self.product_code or "").strip().lower()
        self.product_name = str(self.product_name or "").strip()
        self.description = str(self.description or "").strip()
        if not isinstance(self.metadata, dict):
            self.metadata = {}
        self.full_clean()
        return super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        _prevent_financial_delete()

    def __str__(self):
        return f"{self.invoice.invoice_number} · {self.sequence}"


class BillingPayment(BaseUUIDModel):
    billing_account = models.ForeignKey(BillingAccount, on_delete=models.PROTECT, related_name="payments")
    invoice = models.ForeignKey(BillingInvoice, on_delete=models.PROTECT, related_name="payments", null=True, blank=True)
    payment_method = models.ForeignKey(BillingPaymentMethodReference, on_delete=models.PROTECT, related_name="payments", null=True, blank=True)
    reference = models.CharField(max_length=100, unique=True)
    provider = models.SlugField(max_length=40, blank=True)
    provider_payment_id = models.CharField(max_length=200, blank=True)
    amount = models.DecimalField(max_digits=14, decimal_places=2)
    currency = models.CharField(max_length=3, default="SAR")
    status = models.CharField(max_length=24, choices=BillingPaymentStatus.choices, default=BillingPaymentStatus.PENDING)
    paid_at = models.DateTimeField(null=True, blank=True)
    failed_at = models.DateTimeField(null=True, blank=True)
    failure_code = models.CharField(max_length=120, blank=True)
    failure_message = models.CharField(max_length=500, blank=True)
    metadata = models.JSONField(default=dict, blank=True)

    class Meta:
        ordering = ["-created_at"]
        constraints = [
            models.UniqueConstraint(fields=["provider", "provider_payment_id"], condition=~models.Q(provider_payment_id=""), name="bill_provider_pay_uniq"),
            models.CheckConstraint(condition=models.Q(amount__gt=0), name="bill_pay_amount_gt0"),
            models.CheckConstraint(condition=((models.Q(provider="") & models.Q(provider_payment_id="")) | (~models.Q(provider="") & ~models.Q(provider_payment_id=""))), name="bill_pay_provider_pair_ck"),
        ]
        indexes = [
            models.Index(fields=["billing_account", "created_at"], name="bill_pay_acct_date_idx"),
            models.Index(fields=["invoice", "status"], name="bill_pay_inv_state_idx"),
        ]

    def clean(self):
        self.reference = str(self.reference or "").strip()
        self.provider = slugify(str(self.provider or ""))[:40]
        self.provider_payment_id = str(self.provider_payment_id or "").strip()
        self.currency = str(self.currency or "SAR").strip().upper()
        self.failure_code = str(self.failure_code or "").strip()
        self.failure_message = str(self.failure_message or "").strip()
        if not self.reference:
            raise ValidationError({"reference": "Payment reference is required."})
        if self.amount <= 0:
            raise ValidationError({"amount": "Payment amount must be positive."})
        if len(self.currency) != 3:
            raise ValidationError({"currency": "Currency must be a 3-letter code."})
        if bool(self.provider) != bool(self.provider_payment_id):
            raise ValidationError({"provider_payment_id": "Provider and provider payment id must be set together."})
        if self.status in {BillingPaymentStatus.SUCCEEDED, BillingPaymentStatus.PARTIALLY_REFUNDED, BillingPaymentStatus.REFUNDED} and self.paid_at is None:
            raise ValidationError({"paid_at": "Successful payment evidence requires a paid timestamp."})
        if self.status == BillingPaymentStatus.FAILED and self.failed_at is None:
            raise ValidationError({"failed_at": "Failed payment evidence requires a failure timestamp."})
        if not isinstance(self.metadata, dict):
            raise ValidationError({"metadata": "Metadata must be an object."})
        _assert_safe_payment_metadata(self.metadata)

    def save(self, *args, **kwargs):
        self.reference = str(self.reference or "").strip()
        self.provider = slugify(str(self.provider or ""))[:40]
        self.provider_payment_id = str(self.provider_payment_id or "").strip()
        self.currency = str(self.currency or "SAR").strip().upper()
        self.failure_code = str(self.failure_code or "").strip()
        self.failure_message = str(self.failure_message or "").strip()
        if not isinstance(self.metadata, dict):
            self.metadata = {}
        _assert_safe_payment_metadata(self.metadata)
        if self.pk:
            previous = type(self).objects.filter(pk=self.pk).first()
            if previous is not None:
                immutable = ("billing_account_id", "invoice_id", "payment_method_id", "reference", "provider", "provider_payment_id", "amount", "currency")
                changed = [name for name in immutable if getattr(previous, name) != getattr(self, name)]
                if changed:
                    raise ValidationError({"payment": f"Payment identity/amount evidence is immutable ({', '.join(changed)})."})
        self.full_clean()
        return super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        _prevent_financial_delete()

    def __str__(self):
        return self.reference


class BillingCredit(BaseUUIDModel):
    billing_account = models.ForeignKey(BillingAccount, on_delete=models.PROTECT, related_name="credits")
    invoice = models.ForeignKey(BillingInvoice, on_delete=models.PROTECT, related_name="credits", null=True, blank=True)
    reference = models.CharField(max_length=100, unique=True)
    reason = models.CharField(max_length=500)
    subtotal = models.DecimalField(max_digits=14, decimal_places=2)
    vat_rate = models.DecimalField(max_digits=6, decimal_places=4, default=Decimal("15.0000"))
    vat_amount = models.DecimalField(max_digits=14, decimal_places=2)
    total = models.DecimalField(max_digits=14, decimal_places=2)
    currency = models.CharField(max_length=3, default="SAR")
    status = models.CharField(max_length=20, choices=BillingCreditStatus.choices, default=BillingCreditStatus.ISSUED)
    issued_at = models.DateTimeField(default=timezone.now)
    evidence_file = models.FileField(upload_to="billing/credits/%Y/%m/", blank=True)
    evidence_sha256 = models.CharField(max_length=64, blank=True)
    metadata = models.JSONField(default=dict, blank=True)

    class Meta:
        ordering = ["-issued_at", "-created_at"]
        constraints = [
            models.CheckConstraint(condition=models.Q(subtotal__gte=0), name="bill_credit_sub_gte0"),
            models.CheckConstraint(condition=models.Q(vat_amount__gte=0), name="bill_credit_vat_gte0"),
            models.CheckConstraint(condition=models.Q(total__gte=0), name="bill_credit_total_gte0"),
        ]
        indexes = [models.Index(fields=["billing_account", "issued_at"], name="bill_credit_acct_idx")]

    def clean(self):
        self.reference = str(self.reference or "").strip()
        self.reason = str(self.reason or "").strip()
        self.currency = str(self.currency or "SAR").strip().upper()
        self.evidence_sha256 = str(self.evidence_sha256 or "").strip().lower()
        if not self.reference:
            raise ValidationError({"reference": "Credit reference is required."})
        if not self.reason:
            raise ValidationError({"reason": "Credit reason is required."})
        if not isinstance(self.metadata, dict):
            raise ValidationError({"metadata": "Metadata must be an object."})
        _validate_money_breakdown(self)

    def save(self, *args, **kwargs):
        if self.pk:
            previous = type(self).objects.filter(pk=self.pk).first()
            if previous is not None:
                immutable = ("billing_account_id", "invoice_id", "reference", "reason", *_MONEY_IMMUTABLE_FIELDS, "issued_at", "evidence_file", "evidence_sha256")
                changed = [name for name in immutable if getattr(previous, name) != getattr(self, name)]
                if changed:
                    raise ValidationError({"credit": f"Credit identity/amount evidence is immutable ({', '.join(changed)})."})
        self.reference = str(self.reference or "").strip()
        self.reason = str(self.reason or "").strip()
        self.currency = str(self.currency or "SAR").strip().upper()
        self.evidence_sha256 = str(self.evidence_sha256 or "").strip().lower()
        if not isinstance(self.metadata, dict):
            self.metadata = {}
        self.full_clean()
        return super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        _prevent_financial_delete()

    def __str__(self):
        return self.reference


class BillingRefund(BaseUUIDModel):
    billing_account = models.ForeignKey(BillingAccount, on_delete=models.PROTECT, related_name="refunds")
    payment = models.ForeignKey(BillingPayment, on_delete=models.PROTECT, related_name="refunds")
    invoice = models.ForeignKey(BillingInvoice, on_delete=models.PROTECT, related_name="refunds", null=True, blank=True)
    reference = models.CharField(max_length=100, unique=True)
    provider = models.SlugField(max_length=40, blank=True)
    provider_refund_id = models.CharField(max_length=200, blank=True)
    reason = models.CharField(max_length=500)
    subtotal = models.DecimalField(max_digits=14, decimal_places=2)
    vat_rate = models.DecimalField(max_digits=6, decimal_places=4, default=Decimal("15.0000"))
    vat_amount = models.DecimalField(max_digits=14, decimal_places=2)
    total = models.DecimalField(max_digits=14, decimal_places=2)
    currency = models.CharField(max_length=3, default="SAR")
    status = models.CharField(max_length=20, choices=BillingRefundStatus.choices, default=BillingRefundStatus.PENDING)
    refunded_at = models.DateTimeField(null=True, blank=True)
    evidence_file = models.FileField(upload_to="billing/refunds/%Y/%m/", blank=True)
    evidence_sha256 = models.CharField(max_length=64, blank=True)
    metadata = models.JSONField(default=dict, blank=True)

    class Meta:
        ordering = ["-created_at"]
        constraints = [
            models.UniqueConstraint(fields=["provider", "provider_refund_id"], condition=~models.Q(provider_refund_id=""), name="bill_provider_refund_uniq"),
            models.CheckConstraint(condition=models.Q(subtotal__gte=0), name="bill_refund_sub_gte0"),
            models.CheckConstraint(condition=models.Q(vat_amount__gte=0), name="bill_refund_vat_gte0"),
            models.CheckConstraint(condition=models.Q(total__gte=0), name="bill_refund_total_gte0"),
            models.CheckConstraint(condition=((models.Q(provider="") & models.Q(provider_refund_id="")) | (~models.Q(provider="") & ~models.Q(provider_refund_id=""))), name="bill_ref_provider_pair_ck"),
        ]
        indexes = [models.Index(fields=["billing_account", "created_at"], name="bill_refund_acct_idx")]

    def clean(self):
        self.reference = str(self.reference or "").strip()
        self.provider = slugify(str(self.provider or ""))[:40]
        self.provider_refund_id = str(self.provider_refund_id or "").strip()
        self.reason = str(self.reason or "").strip()
        self.currency = str(self.currency or "SAR").strip().upper()
        self.evidence_sha256 = str(self.evidence_sha256 or "").strip().lower()
        if not self.reference:
            raise ValidationError({"reference": "Refund reference is required."})
        if not self.reason:
            raise ValidationError({"reason": "Refund reason is required."})
        if bool(self.provider) != bool(self.provider_refund_id):
            raise ValidationError({"provider_refund_id": "Provider and provider refund id must be set together."})
        if self.invoice_id and self.payment_id and self.payment.invoice_id and self.payment.invoice_id != self.invoice_id:
            raise ValidationError({"invoice": "Refund invoice must match the payment invoice."})
        if self.status == BillingRefundStatus.SUCCEEDED and self.refunded_at is None:
            raise ValidationError({"refunded_at": "Successful refund evidence requires a refunded timestamp."})
        if not isinstance(self.metadata, dict):
            raise ValidationError({"metadata": "Metadata must be an object."})
        _assert_safe_payment_metadata(self.metadata)
        _validate_money_breakdown(self)

    def save(self, *args, **kwargs):
        self.reference = str(self.reference or "").strip()
        self.provider = slugify(str(self.provider or ""))[:40]
        self.provider_refund_id = str(self.provider_refund_id or "").strip()
        self.reason = str(self.reason or "").strip()
        self.currency = str(self.currency or "SAR").strip().upper()
        self.evidence_sha256 = str(self.evidence_sha256 or "").strip().lower()
        if not isinstance(self.metadata, dict):
            self.metadata = {}
        _assert_safe_payment_metadata(self.metadata)
        if self.pk:
            previous = type(self).objects.filter(pk=self.pk).first()
            if previous is not None:
                immutable = ("billing_account_id", "payment_id", "invoice_id", "reference", "provider", "provider_refund_id", "reason", *_MONEY_IMMUTABLE_FIELDS, "evidence_file", "evidence_sha256")
                changed = [name for name in immutable if getattr(previous, name) != getattr(self, name)]
                if changed:
                    raise ValidationError({"refund": f"Refund identity/amount evidence is immutable ({', '.join(changed)})."})
        self.full_clean()
        return super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        _prevent_financial_delete()

    def __str__(self):
        return self.reference


class BillingCheckoutStatus(models.TextChoices):
    CREATED = "created", "Created"
    AWAITING_PAYMENT = "awaiting-payment", "Awaiting payment"
    PAYMENT_CONFIRMED = "payment-confirmed", "Payment confirmed"
    APPLIED = "applied", "Applied"
    REVIEW_REQUIRED = "review-required", "Review required"
    FAILED = "failed", "Failed"
    EXPIRED = "expired", "Expired"
    CANCELLED = "cancelled", "Cancelled"


class BillingProviderWebhookStatus(models.TextChoices):
    RECEIVED = "received", "Received"
    PROCESSING = "processing", "Processing"
    PROCESSED = "processed", "Processed"
    IGNORED = "ignored", "Ignored"
    RETRY = "retry", "Retry scheduled"
    DEAD_LETTER = "dead-letter", "Dead letter"


class BillingPaymentCheckout(BaseUUIDModel):
    """Provider-neutral paid-change handoff retained until applied or explicitly closed.

    The checkout stores the authoritative server quote and the subscription revision it was
    priced against. Provider webhooks may confirm payment, but they may never overwrite
    the quote or silently apply a commercial change after a conflicting subscription edit.
    """

    billing_account = models.ForeignKey(BillingAccount, on_delete=models.PROTECT, related_name="payment_checkouts")
    subscription = models.ForeignKey(BillingAccountSubscription, on_delete=models.PROTECT, related_name="payment_checkouts")
    customer_mutation = models.OneToOneField(BillingCustomerMutation, on_delete=models.PROTECT, related_name="payment_checkout")
    operation = models.CharField(max_length=80)
    expected_subscription_revision = models.PositiveBigIntegerField()
    amount_ex_vat = models.DecimalField(max_digits=14, decimal_places=2)
    vat_rate = models.DecimalField(max_digits=6, decimal_places=4, default=Decimal("15.0000"))
    vat_amount = models.DecimalField(max_digits=14, decimal_places=2)
    total = models.DecimalField(max_digits=14, decimal_places=2)
    currency = models.CharField(max_length=3, default="SAR")
    provider = models.SlugField(max_length=40, blank=True)
    provider_checkout_id = models.CharField(max_length=200, blank=True)
    status = models.CharField(max_length=24, choices=BillingCheckoutStatus.choices, default=BillingCheckoutStatus.CREATED)
    expires_at = models.DateTimeField()
    paid_at = models.DateTimeField(null=True, blank=True)
    applied_at = models.DateTimeField(null=True, blank=True)
    failed_at = models.DateTimeField(null=True, blank=True)
    failure_code = models.CharField(max_length=120, blank=True)
    failure_message = models.CharField(max_length=500, blank=True)
    revision = models.PositiveBigIntegerField(default=1)
    metadata = models.JSONField(default=dict, blank=True)

    class Meta:
        ordering = ["-created_at"]
        constraints = [
            models.CheckConstraint(condition=models.Q(expected_subscription_revision__gte=1), name="bill_checkout_subrev_gte1"),
            models.CheckConstraint(condition=models.Q(revision__gte=1), name="bill_checkout_rev_gte1"),
            models.CheckConstraint(condition=models.Q(amount_ex_vat__gte=0), name="bill_checkout_subtotal_gte0"),
            models.CheckConstraint(condition=models.Q(vat_amount__gte=0), name="bill_checkout_vat_gte0"),
            models.CheckConstraint(condition=models.Q(total__gte=0), name="bill_checkout_total_gte0"),
            models.UniqueConstraint(
                fields=["provider", "provider_checkout_id"],
                condition=~models.Q(provider_checkout_id=""),
                name="bill_provider_checkout_uniq",
            ),
        ]
        indexes = [
            models.Index(fields=["billing_account", "status"], name="bill_checkout_acct_state_idx"),
            models.Index(fields=["provider", "status"], name="bill_checkout_provider_idx"),
            models.Index(fields=["expires_at", "status"], name="bill_checkout_expiry_idx"),
        ]

    IMMUTABLE_FIELDS = (
        "billing_account_id",
        "subscription_id",
        "customer_mutation_id",
        "operation",
        "expected_subscription_revision",
        "amount_ex_vat",
        "vat_rate",
        "vat_amount",
        "total",
        "currency",
    )

    def clean(self):
        self.operation = str(self.operation or "").strip()
        self.provider = slugify(str(self.provider or ""))[:40]
        self.provider_checkout_id = str(self.provider_checkout_id or "").strip()
        self.currency = str(self.currency or "SAR").strip().upper()
        self.failure_code = str(self.failure_code or "").strip()
        self.failure_message = str(self.failure_message or "").strip()
        if not self.operation:
            raise ValidationError({"operation": "Checkout operation is required."})
        if self.expected_subscription_revision < 1 or self.revision < 1:
            raise ValidationError({"revision": "Checkout revisions must be at least 1."})
        if self.total != self.amount_ex_vat + self.vat_amount:
            raise ValidationError({"total": "Checkout total must equal amount excluding VAT plus VAT."})
        if len(self.currency) != 3:
            raise ValidationError({"currency": "Currency must be a 3-letter code."})
        if self.customer_mutation_id and self.customer_mutation.billing_account_id != self.billing_account_id:
            raise ValidationError({"customer_mutation": "Checkout mutation must belong to the Billing account."})
        if self.subscription_id and self.subscription.billing_account_id != self.billing_account_id:
            raise ValidationError({"subscription": "Checkout subscription must belong to the Billing account."})
        if not isinstance(self.metadata, dict):
            raise ValidationError({"metadata": "Metadata must be an object."})
        _assert_safe_payment_metadata(self.metadata)

    def save(self, *args, **kwargs):
        self.operation = str(self.operation or "").strip()[:80]
        self.provider = slugify(str(self.provider or ""))[:40]
        self.provider_checkout_id = str(self.provider_checkout_id or "").strip()[:200]
        self.currency = str(self.currency or "SAR").strip().upper()
        self.failure_code = str(self.failure_code or "").strip()[:120]
        self.failure_message = str(self.failure_message or "").strip()[:500]
        if not isinstance(self.metadata, dict):
            self.metadata = {}
        _assert_safe_payment_metadata(self.metadata)
        if self.pk:
            previous = type(self).objects.filter(pk=self.pk).first()
            if previous is not None:
                changed = [name for name in self.IMMUTABLE_FIELDS if getattr(previous, name) != getattr(self, name)]
                if changed:
                    raise ValidationError({"checkout": f"Authoritative checkout quote is immutable ({', '.join(changed)})."})
        self.full_clean()
        return super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValidationError("Billing payment checkout evidence is retained and cannot be deleted.")

    def __str__(self):
        return f"{self.billing_account} — {self.operation} — {self.status}"


class BillingProviderWebhookEvent(BaseUUIDModel):
    """Verified normalized provider event with retained idempotency/retry evidence."""

    provider = models.SlugField(max_length=40)
    provider_event_id = models.CharField(max_length=200)
    event_type = models.CharField(max_length=100)
    occurred_at = models.DateTimeField()
    received_at = models.DateTimeField(default=timezone.now)
    status = models.CharField(max_length=20, choices=BillingProviderWebhookStatus.choices, default=BillingProviderWebhookStatus.RECEIVED)
    attempt_count = models.PositiveIntegerField(default=0)
    next_attempt_at = models.DateTimeField(null=True, blank=True)
    processed_at = models.DateTimeField(null=True, blank=True)
    payload_sha256 = models.CharField(max_length=64)
    signature_sha256 = models.CharField(max_length=64)
    payload = models.JSONField(default=dict, blank=True)
    last_error = models.TextField(blank=True)
    metadata = models.JSONField(default=dict, blank=True)

    class Meta:
        ordering = ["-received_at"]
        constraints = [
            models.UniqueConstraint(fields=["provider", "provider_event_id"], name="bill_webhook_provider_evt_uniq"),
        ]
        indexes = [
            models.Index(fields=["provider", "status", "received_at"], name="bill_webhook_provider_idx"),
            models.Index(fields=["status", "next_attempt_at"], name="bill_webhook_retry_idx"),
            models.Index(fields=["event_type", "occurred_at"], name="bill_webhook_type_idx"),
        ]

    IMMUTABLE_FIELDS = (
        "provider",
        "provider_event_id",
        "event_type",
        "occurred_at",
        "received_at",
        "payload_sha256",
        "signature_sha256",
        "payload",
    )

    def clean(self):
        self.provider = slugify(str(self.provider or ""))[:40]
        self.provider_event_id = str(self.provider_event_id or "").strip()
        self.event_type = str(self.event_type or "").strip().lower()
        self.payload_sha256 = str(self.payload_sha256 or "").strip().lower()
        self.signature_sha256 = str(self.signature_sha256 or "").strip().lower()
        self.last_error = str(self.last_error or "")
        if not self.provider or not self.provider_event_id or not self.event_type:
            raise ValidationError({"provider_event": "Provider, event id and event type are required."})
        if len(self.payload_sha256) != 64 or len(self.signature_sha256) != 64:
            raise ValidationError({"payload_sha256": "Webhook payload/signature digests must be SHA-256 hex values."})
        if not isinstance(self.payload, dict) or not isinstance(self.metadata, dict):
            raise ValidationError({"payload": "Webhook payload and metadata must be objects."})

    def save(self, *args, **kwargs):
        self.provider = slugify(str(self.provider or ""))[:40]
        self.provider_event_id = str(self.provider_event_id or "").strip()[:200]
        self.event_type = str(self.event_type or "").strip().lower()[:100]
        self.payload_sha256 = str(self.payload_sha256 or "").strip().lower()[:64]
        self.signature_sha256 = str(self.signature_sha256 or "").strip().lower()[:64]
        if not isinstance(self.payload, dict):
            self.payload = {}
        if not isinstance(self.metadata, dict):
            self.metadata = {}
        if self.pk:
            previous = type(self).objects.filter(pk=self.pk).first()
            if previous is not None:
                changed = [name for name in self.IMMUTABLE_FIELDS if getattr(previous, name) != getattr(self, name)]
                if changed:
                    raise ValidationError({"webhook": f"Verified webhook identity/payload is immutable ({', '.join(changed)})."})
        self.full_clean()
        return super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValidationError("Billing provider webhook evidence is retained and cannot be deleted.")

    def __str__(self):
        return f"{self.provider} — {self.event_type} — {self.provider_event_id}"


class BillingSubscription(BaseUUIDModel):
    """Legacy General/ZATCA compatibility subscription.

    This remains the live entitlement path during the staged billing migration. New
    generic account-level subscriptions are modeled by BillingAccountSubscription and
    are not consulted by existing Documents/ZATCA access checks in this foundation slice.
    """

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="billing_subscriptions")
    business = models.ForeignKey(
        "documents.BusinessAccount",
        on_delete=models.CASCADE,
        related_name="billing_subscriptions",
        null=True,
        blank=True,
    )
    general_plan = models.ForeignKey(
        BillingPlan,
        on_delete=models.PROTECT,
        related_name="general_subscriptions",
        null=True,
        blank=True,
    )
    zatca_plan = models.ForeignKey(
        BillingPlan,
        on_delete=models.PROTECT,
        related_name="zatca_subscriptions",
        null=True,
        blank=True,
    )
    status = models.CharField(max_length=20, choices=SubscriptionStatus.choices, default=SubscriptionStatus.ACTIVE)
    billing_interval = models.CharField(max_length=20, choices=BillingInterval.choices, default=BillingInterval.MONTHLY)
    general_access_active = models.BooleanField(default=True)
    zatca_access_active = models.BooleanField(default=True)
    activated_for_testing = models.BooleanField(default=True)
    selected_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        related_name="selected_billing_subscriptions",
        null=True,
        blank=True,
    )
    started_at = models.DateTimeField(default=timezone.now)
    current_period_end = models.DateTimeField(null=True, blank=True)
    cancelled_at = models.DateTimeField(null=True, blank=True)
    metadata = models.JSONField(default=dict, blank=True)

    class Meta:
        ordering = ["-updated_at", "-created_at"]
        indexes = [
            models.Index(fields=["user", "status"]),
            models.Index(fields=["business", "status"]),
        ]

    @property
    def is_current_period_valid(self) -> bool:
        return self.current_period_end is None or self.current_period_end > timezone.now()

    @property
    def has_general_access(self) -> bool:
        return self.status in {SubscriptionStatus.ACTIVE, SubscriptionStatus.TRIALING} and self.is_current_period_valid and bool(
            self.general_access_active and self.general_plan_id and self.general_plan and self.general_plan.is_active and self.general_plan.grants_general_documents
        )

    @property
    def has_zatca_access(self) -> bool:
        return self.status in {SubscriptionStatus.ACTIVE, SubscriptionStatus.TRIALING} and self.is_current_period_valid and bool(
            self.zatca_access_active and self.zatca_plan_id and self.zatca_plan and self.zatca_plan.is_active and self.zatca_plan.grants_zatca_compliance
        )

    @property
    def can_reactivate_general(self) -> bool:
        return self.status in {SubscriptionStatus.ACTIVE, SubscriptionStatus.TRIALING} and self.is_current_period_valid and bool(
            self.general_plan_id and self.general_plan and self.general_plan.is_active and not self.general_access_active
        )

    @property
    def can_reactivate_zatca(self) -> bool:
        return self.status in {SubscriptionStatus.ACTIVE, SubscriptionStatus.TRIALING} and self.is_current_period_valid and bool(
            self.zatca_plan_id and self.zatca_plan and self.zatca_plan.is_active and not self.zatca_access_active
        )

    def save(self, *args, **kwargs):
        if not isinstance(self.metadata, dict):
            self.metadata = {}
        return super().save(*args, **kwargs)

    def __str__(self) -> str:
        parts = [getattr(self.general_plan, "name", None), getattr(self.zatca_plan, "name", None)]
        selected = " + ".join([part for part in parts if part]) or "No active plan"
        return f"{self.user} — {selected}"
