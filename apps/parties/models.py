from django.conf import settings
from django.db import models
from django.db.models import Q

from apps.common.models import BaseUUIDModel


class PartyKind(models.TextChoices):
    SELLER = "seller", "Seller"
    BUYER = "buyer", "Buyer"
    DIRECTORY = "directory", "Directory only"


class BusinessParty(BaseUUIDModel):
    """
    Reusable business party record scoped to a BusinessAccount.

    Represents one customer or supplier classification while retaining a
    separate Documents/ZATCA seller/buyer context.
    """

    business = models.ForeignKey(
        "documents.BusinessAccount",
        on_delete=models.CASCADE,
        related_name="parties",
        null=True,
        blank=True,
    )

    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="business_parties",
        null=True,
        blank=True,
    )

    kind = models.CharField(
        max_length=16,
        choices=PartyKind.choices,
        default=PartyKind.BUYER,
        db_index=True,
    )

    code = models.SlugField(max_length=100)
    name = models.CharField(max_length=255)
    name_ar = models.CharField(max_length=255, blank=True)

    legal_name = models.CharField(max_length=255, blank=True)
    legal_name_ar = models.CharField(max_length=255, blank=True)

    vat_number = models.CharField(max_length=50, blank=True)
    commercial_registration_number = models.CharField(
        max_length=100, blank=True)

    email = models.EmailField(blank=True)
    phone = models.CharField(max_length=50, blank=True)

    address = models.TextField(blank=True)
    city = models.CharField(max_length=100, blank=True)
    country = models.CharField(
        max_length=100, blank=True, default="Saudi Arabia")
    postal_code = models.CharField(max_length=32, blank=True)

    bank_name = models.CharField(max_length=255, blank=True)
    account_number = models.CharField(max_length=100, blank=True)
    iban = models.CharField(max_length=100, blank=True)

    # Accounting classification is deliberately separate from `kind`, which is
    # also consumed by Documents/ZATCA seller/buyer context. Exactly one of
    # these flags must be true; the database constraint below enforces it.
    accounting_customer = models.BooleanField(default=False, db_index=True)
    accounting_supplier = models.BooleanField(default=False, db_index=True)

    is_active = models.BooleanField(default=True)
    is_default = models.BooleanField(default=False)
    revision = models.PositiveBigIntegerField(default=1)

    updated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        related_name="updated_business_parties",
        null=True,
        blank=True,
    )
    archived_at = models.DateTimeField(null=True, blank=True)
    archived_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        related_name="archived_business_parties",
        null=True,
        blank=True,
    )

    metadata = models.JSONField(default=dict, blank=True)

    class Meta:
        ordering = ["name"]
        constraints = [
            models.UniqueConstraint(
                fields=["business", "code"],
                name="unique_party_code_per_business",
            ),
            models.UniqueConstraint(
                fields=["business", "kind"],
                condition=Q(is_default=True),
                name="unique_default_party_per_business_kind",
            ),
        ]
        indexes = [
            models.Index(fields=["business", "kind", "is_active"]),
            models.Index(fields=["business", "name"]),
            models.Index(fields=["business", "vat_number"]),
            models.Index(fields=["business", "accounting_customer", "is_active"], name="party_acct_customer_idx"),
            models.Index(fields=["business", "accounting_supplier", "is_active"], name="party_acct_supplier_idx"),
        ]
        constraints += [
            models.CheckConstraint(condition=models.Q(revision__gte=1), name="party_revision_positive"),
            models.CheckConstraint(
                condition=(
                    models.Q(accounting_customer=True, accounting_supplier=False)
                    | models.Q(accounting_customer=False, accounting_supplier=True)
                ),
                name="party_exactly_one_accounting_role",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.name} ({self.kind})"
