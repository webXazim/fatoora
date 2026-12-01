from __future__ import annotations

from decimal import Decimal
from pathlib import Path

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import MinValueValidator
from django.db import models
from django.db.models import F, Q
from django.utils.text import slugify

from apps.common.models import BaseUUIDModel
from apps.documents.verification import generate_verification_code, normalize_verification_code
from .enums import (
    DocumentMode,
    DocumentRelationType,
    DocumentStatus,
    GenerationRunStatus,
    MoneyDirection,
    MoneyEntryStatus,
    MoneyEntryType,
    OutputFormat,
    PaperLayout,
    VerificationFooterMode,
    PaperSize,
    PaperOrientation,
    LetterheadSelectionMode,
    LetterheadPageMode,
    LetterheadVersionStatus,
)


ZERO = Decimal("0.00")
MONEY_QUANT = Decimal("0.01")


def _normalize_currency(value: str | None, default: str = "SAR") -> str:
    normalized = str(value or default).strip().upper()
    return normalized[:3] if normalized else default


def _normalize_text(value: str | None) -> str:
    return str(value or "").strip()


def _normalize_json_dict(value) -> dict:
    if value in (None, ""):
        return {}
    if not isinstance(value, dict):
        raise ValidationError("Value must be a JSON object.")
    return value


class NormalizedModelMixin:
    """
    Lightweight normalization mixin.

    Purpose:
    - keep field normalization consistent
    - avoid forcing full_clean() on every save
    - make core domain states safer without surprising partial-update code paths
    """

    def normalize_fields(self) -> None:
        return None

    def save(self, *args, **kwargs):
        self.normalize_fields()
        return super().save(*args, **kwargs)


# =========================================================
# BUSINESS / TENANT SCOPE
# =========================================================

class BusinessAccount(NormalizedModelMixin, BaseUUIDModel):
    """
    Business/tenant/workspace model.

    All documents, numbering, money flow, and branding belong
    to a business account rather than only to an authenticated user.
    """

    owner = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="owned_business_accounts",
    )
    name = models.CharField(max_length=255)
    slug = models.SlugField(max_length=100, unique=True)
    legal_name = models.CharField(max_length=255, blank=True)
    vat_number = models.CharField(max_length=100, blank=True)
    commercial_registration_number = models.CharField(
        max_length=100, blank=True)
    default_currency = models.CharField(max_length=3, default="SAR")
    timezone = models.CharField(max_length=100, default="Asia/Riyadh")
    is_active = models.BooleanField(default=True)
    # Monotonic optimistic-concurrency token for the Business Profile surface.
    # Operational Rust writes increment this whenever profile-relevant Business
    # identity/default data changes; the profile endpoint compares the caller's
    # expected revision before committing.
    profile_revision = models.PositiveBigIntegerField(default=1, editable=False)

    metadata = models.JSONField(default=dict, blank=True)

    class Meta:
        ordering = ["name"]
        indexes = [
            models.Index(fields=["owner"]),
            models.Index(fields=["slug"]),
            models.Index(fields=["is_active"]),
        ]

    def normalize_fields(self) -> None:
        self.name = _normalize_text(self.name)
        self.legal_name = _normalize_text(self.legal_name)
        self.vat_number = _normalize_text(self.vat_number)
        self.commercial_registration_number = _normalize_text(
            self.commercial_registration_number
        )
        self.default_currency = _normalize_currency(self.default_currency)
        self.timezone = _normalize_text(self.timezone) or "Asia/Riyadh"
        self.metadata = _normalize_json_dict(self.metadata)

        if not self.slug and self.name:
            self.slug = slugify(self.name)[:100]

    def clean(self):
        if not self.owner_id:
            raise ValidationError({"owner": "Business owner is required."})

        if not self.name:
            raise ValidationError({"name": "Business name is required."})

        if len(self.default_currency or "") != 3:
            raise ValidationError(
                {"default_currency": "Default currency must be a 3-letter code."}
            )

        if not self.slug:
            raise ValidationError({"slug": "Business slug is required."})

    def save(self, *args, **kwargs):
        if not self._state.adding and self.pk:
            previous = type(self).objects.filter(pk=self.pk).values(
                "name", "legal_name", "vat_number", "commercial_registration_number",
                "default_currency", "timezone", "metadata", "profile_revision",
            ).first()
            if previous:
                profile_changed = any([
                    previous["name"] != self.name,
                    previous["legal_name"] != self.legal_name,
                    previous["vat_number"] != self.vat_number,
                    previous["commercial_registration_number"] != self.commercial_registration_number,
                    previous["default_currency"] != self.default_currency,
                    previous["timezone"] != self.timezone,
                    previous["metadata"] != self.metadata,
                ])
                if profile_changed:
                    self.profile_revision = int(previous["profile_revision"] or 1) + 1
                    update_fields = kwargs.get("update_fields")
                    if update_fields is not None:
                        kwargs["update_fields"] = set(update_fields) | {"profile_revision"}
        return super().save(*args, **kwargs)

    def __str__(self) -> str:
        return self.name


# =========================================================
# BUSINESS LETTERHEAD / OUTPUT FOUNDATION
# =========================================================

def letterhead_source_upload_path(instance, filename):
    ext = Path(filename).suffix.lower() or ".bin"
    profile_name = slugify(getattr(instance.profile, "name", "") or "letterhead")[:80] or "letterhead"
    return (
        f"documents/letterheads/{instance.profile.business_id}/{instance.profile_id}/"
        f"v{instance.version}/{profile_name}-source{ext}"
    )


def letterhead_render_upload_path(instance, filename):
    ext = Path(filename).suffix.lower() or ".pdf"
    return (
        f"documents/letterheads/{instance.profile.business_id}/{instance.profile_id}/"
        f"v{instance.version}/render{ext}"
    )


def letterhead_preview_upload_path(instance, filename):
    ext = Path(filename).suffix.lower() or ".png"
    return (
        f"documents/letterheads/{instance.profile.business_id}/{instance.profile_id}/"
        f"v{instance.version}/preview{ext}"
    )


class LetterheadProfile(NormalizedModelMixin, BaseUUIDModel):
    """Business-owned reusable stationery profile.

    The profile is mutable business configuration; its versions are immutable
    rendering inputs once promoted to READY. Historical documents reference a
    concrete version rather than whatever the profile points to later.
    """

    business = models.ForeignKey(
        BusinessAccount,
        on_delete=models.CASCADE,
        related_name="letterhead_profiles",
    )
    name = models.CharField(max_length=255)
    description = models.TextField(blank=True)
    locale = models.CharField(
        max_length=20,
        default="any",
        help_text="Optional language targeting. Use 'any' for a language-neutral profile.",
    )
    is_active = models.BooleanField(default=True, db_index=True)
    archived_at = models.DateTimeField(null=True, blank=True, db_index=True)
    current_version = models.ForeignKey(
        "LetterheadVersion",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="current_for_profiles",
    )
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="created_letterhead_profiles",
        null=True,
        blank=True,
    )
    updated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="updated_letterhead_profiles",
        null=True,
        blank=True,
    )
    metadata = models.JSONField(default=dict, blank=True)

    class Meta:
        ordering = ["name", "-updated_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["business", "name"],
                name="unique_letterhead_profile_name_per_business",
            ),
            models.CheckConstraint(
                condition=Q(archived_at__isnull=True) | Q(is_active=False),
                name="docs_lh_prof_archive_inactive",
            ),
        ]
        indexes = [
            models.Index(fields=["business", "is_active"], name="docs_lh_prof_bus_active_idx"),
            models.Index(fields=["business", "archived_at"], name="docs_lh_prof_bus_arch_idx"),
            models.Index(fields=["locale"], name="docs_lh_prof_locale_idx"),
        ]

    def normalize_fields(self) -> None:
        self.name = _normalize_text(self.name)
        self.description = str(self.description or "").strip()
        self.locale = _normalize_text(self.locale).lower() or "any"
        self.metadata = _normalize_json_dict(self.metadata)

    def clean(self):
        errors = {}
        if not self.business_id:
            errors["business"] = "Business is required."
        if not self.name:
            errors["name"] = "Letterhead name is required."
        if self.current_version_id and self.pk:
            current = getattr(self, "current_version", None)
            if current and current.profile_id != self.pk:
                errors["current_version"] = "Current version must belong to this letterhead profile."
        if self.archived_at and self.is_active:
            errors["is_active"] = "Archived letterheads cannot remain active."
        if errors:
            raise ValidationError(errors)

    def __str__(self) -> str:
        return f"{self.business.name} / {self.name}"


class LetterheadVersion(NormalizedModelMixin, BaseUUIDModel):
    """Versioned source and render-ready assets for a letterhead profile."""

    profile = models.ForeignKey(
        LetterheadProfile,
        on_delete=models.CASCADE,
        related_name="versions",
    )
    version = models.PositiveIntegerField()
    status = models.CharField(
        max_length=24,
        choices=LetterheadVersionStatus.choices,
        default=LetterheadVersionStatus.DRAFT,
        db_index=True,
    )

    source_file = models.FileField(
        upload_to=letterhead_source_upload_path,
        max_length=500,
        blank=True,
    )
    render_file = models.FileField(
        upload_to=letterhead_render_upload_path,
        max_length=500,
        blank=True,
        help_text="Normalized render-ready PDF/image asset. The original source remains private.",
    )
    preview_file = models.FileField(
        upload_to=letterhead_preview_upload_path,
        max_length=500,
        blank=True,
    )
    original_filename = models.CharField(max_length=255, blank=True)
    source_mime_type = models.CharField(max_length=100, blank=True)
    source_size_bytes = models.PositiveBigIntegerField(null=True, blank=True)
    checksum = models.CharField(max_length=128, blank=True)

    paper_size = models.CharField(
        max_length=16,
        choices=PaperSize.choices,
        default=PaperSize.A4,
    )
    orientation = models.CharField(
        max_length=16,
        choices=PaperOrientation.choices,
        default=PaperOrientation.PORTRAIT,
    )
    page_mode = models.CharField(
        max_length=32,
        choices=LetterheadPageMode.choices,
        default=LetterheadPageMode.SINGLE,
    )
    page_count = models.PositiveSmallIntegerField(default=1)
    first_page_index = models.PositiveSmallIntegerField(default=1)
    continuation_page_index = models.PositiveSmallIntegerField(null=True, blank=True)

    first_top_mm = models.DecimalField(max_digits=6, decimal_places=2, default=Decimal("35.00"), validators=[MinValueValidator(0)])
    first_right_mm = models.DecimalField(max_digits=6, decimal_places=2, default=Decimal("12.00"), validators=[MinValueValidator(0)])
    first_bottom_mm = models.DecimalField(max_digits=6, decimal_places=2, default=Decimal("20.00"), validators=[MinValueValidator(0)])
    first_left_mm = models.DecimalField(max_digits=6, decimal_places=2, default=Decimal("12.00"), validators=[MinValueValidator(0)])
    continuation_top_mm = models.DecimalField(max_digits=6, decimal_places=2, default=Decimal("20.00"), validators=[MinValueValidator(0)])
    continuation_right_mm = models.DecimalField(max_digits=6, decimal_places=2, default=Decimal("12.00"), validators=[MinValueValidator(0)])
    continuation_bottom_mm = models.DecimalField(max_digits=6, decimal_places=2, default=Decimal("20.00"), validators=[MinValueValidator(0)])
    continuation_left_mm = models.DecimalField(max_digits=6, decimal_places=2, default=Decimal("12.00"), validators=[MinValueValidator(0)])

    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="letterhead_versions",
        null=True,
        blank=True,
    )
    metadata = models.JSONField(default=dict, blank=True)

    class Meta:
        ordering = ["-version", "-created_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["profile", "version"],
                name="unique_letterhead_version_number",
            ),
            models.CheckConstraint(
                condition=Q(version__gte=1) & Q(page_count__gte=1) & Q(first_page_index__gte=1),
                name="docs_lh_ver_positive_pages",
            ),
            models.CheckConstraint(
                condition=Q(first_page_index__lte=F("page_count")),
                name="docs_lh_ver_first_page_in_range",
            ),
            models.CheckConstraint(
                condition=(
                    Q(page_mode=LetterheadPageMode.SINGLE, continuation_page_index__isnull=True)
                    | (
                        Q(page_mode=LetterheadPageMode.FIRST_CONTINUATION)
                        & Q(page_count__gte=2)
                        & Q(continuation_page_index__isnull=False)
                        & Q(continuation_page_index__gte=1)
                        & Q(continuation_page_index__lte=F("page_count"))
                    )
                ),
                name="docs_lh_ver_page_mode_valid",
            ),
        ]
        indexes = [
            models.Index(fields=["profile", "version"], name="docs_lh_ver_prof_ver_idx"),
            models.Index(fields=["profile", "status"], name="docs_lh_ver_prof_status_idx"),
            models.Index(fields=["status"], name="docs_lh_ver_status_idx"),
            models.Index(fields=["paper_size", "orientation"], name="docs_lh_ver_paper_orient_idx"),
        ]

    def normalize_fields(self) -> None:
        self.original_filename = _normalize_text(self.original_filename)
        self.source_mime_type = _normalize_text(self.source_mime_type).lower()
        self.checksum = _normalize_text(self.checksum)
        self.metadata = _normalize_json_dict(self.metadata)
        if self.source_size_bytes is not None:
            self.source_size_bytes = max(int(self.source_size_bytes), 0)

    def clean(self):
        errors = {}
        if not self.profile_id:
            errors["profile"] = "Letterhead profile is required."
        if self.version is None or self.version < 1:
            errors["version"] = "Version must be at least 1."
        if self.page_count < 1:
            errors["page_count"] = "Page count must be at least 1."
        if self.first_page_index < 1 or self.first_page_index > self.page_count:
            errors["first_page_index"] = "First-page source index must exist in the uploaded asset."
        if self.page_mode == LetterheadPageMode.FIRST_CONTINUATION:
            if self.page_count < 2:
                errors["page_count"] = "First/continuation mode requires at least two source pages."
            if not self.continuation_page_index:
                errors["continuation_page_index"] = "Continuation page index is required."
            elif self.continuation_page_index > self.page_count:
                errors["continuation_page_index"] = "Continuation page index must exist in the uploaded asset."
        elif self.continuation_page_index is not None:
            errors["continuation_page_index"] = "Single-page mode does not use a continuation page index."
        if self.status == LetterheadVersionStatus.READY and not (self.render_file or self.source_file):
            errors["render_file"] = "A ready letterhead version requires a renderable asset."
        if self.pk and self.document_preferences.filter(locked_at__isnull=False).exists():
            original = type(self).objects.filter(pk=self.pk).first()
            if original is not None:
                critical_fields = (
                    "profile_id", "status", "source_file", "render_file", "checksum",
                    "paper_size", "orientation", "page_mode", "page_count",
                    "first_page_index", "continuation_page_index",
                    "first_top_mm", "first_right_mm", "first_bottom_mm", "first_left_mm",
                    "continuation_top_mm", "continuation_right_mm",
                    "continuation_bottom_mm", "continuation_left_mm",
                )
                if any(str(getattr(original, field)) != str(getattr(self, field)) for field in critical_fields):
                    errors["status"] = (
                        "This letterhead version is frozen into an issued document. "
                        "Create a replacement version instead of modifying it."
                    )
        if errors:
            raise ValidationError(errors)

    def __str__(self) -> str:
        return f"{self.profile} v{self.version}"


class LetterheadDefault(NormalizedModelMixin, BaseUUIDModel):
    """Default resolution rule: business-wide when definition is NULL, otherwise per document type."""

    business = models.ForeignKey(
        BusinessAccount,
        on_delete=models.CASCADE,
        related_name="letterhead_defaults",
    )
    definition = models.ForeignKey(
        "DocumentDefinition",
        on_delete=models.PROTECT,
        related_name="letterhead_defaults",
        null=True,
        blank=True,
    )
    profile = models.ForeignKey(
        LetterheadProfile,
        on_delete=models.PROTECT,
        related_name="default_rules",
    )
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="created_letterhead_defaults",
        null=True,
        blank=True,
    )
    updated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="updated_letterhead_defaults",
        null=True,
        blank=True,
    )
    metadata = models.JSONField(default=dict, blank=True)

    class Meta:
        ordering = ["business__name", "definition__code"]
        constraints = [
            models.UniqueConstraint(
                fields=["business"],
                condition=Q(definition__isnull=True),
                name="unique_business_letterhead_default",
            ),
            models.UniqueConstraint(
                fields=["business", "definition"],
                condition=Q(definition__isnull=False),
                name="unique_document_type_letterhead_default",
            ),
        ]
        indexes = [
            models.Index(fields=["business", "definition"], name="docs_lh_def_bus_def_idx"),
            models.Index(fields=["profile"], name="docs_lh_def_profile_idx"),
        ]

    def normalize_fields(self) -> None:
        self.metadata = _normalize_json_dict(self.metadata)

    def clean(self):
        errors = {}
        if not self.business_id:
            errors["business"] = "Business is required."
        if not self.profile_id:
            errors["profile"] = "Letterhead profile is required."
        if self.business_id and self.profile_id and self.profile.business_id != self.business_id:
            errors["profile"] = "Default letterhead must belong to the same business."
        if self.profile_id and (not self.profile.is_active or self.profile.archived_at):
            errors["profile"] = "Archived or inactive letterheads cannot be selected as defaults."
        if errors:
            raise ValidationError(errors)

    def __str__(self) -> str:
        scope = getattr(self.definition, "code", None) or "business-default"
        return f"{self.business} / {scope} -> {self.profile.name}"


# =========================================================
# DOCUMENT TYPE REGISTRY
# =========================================================

class DocumentDefinition(NormalizedModelMixin, BaseUUIDModel):
    """
    Document type metadata consumed by the authoritative Rust business runtime.
    Example: vat_invoice, credit_note, quotation.
    """

    code = models.SlugField(max_length=100, unique=True, db_index=True)
    name = models.CharField(max_length=255)
    description = models.TextField(blank=True)

    # Historical column retained for schema compatibility; values now use rust:// identifiers.
    module_path = models.CharField(max_length=255)

    schema_version = models.CharField(max_length=32, default="1.0.0")
    category = models.CharField(max_length=100, default="general")
    is_enabled = models.BooleanField(default=True)

    capabilities = models.JSONField(default=dict, blank=True)

    class Meta:
        ordering = ["name"]
        indexes = [
            models.Index(fields=["code"]),
            models.Index(fields=["is_enabled"]),
            models.Index(fields=["category"]),
        ]

    def normalize_fields(self) -> None:
        self.code = slugify(_normalize_text(self.code))[:100]
        self.name = _normalize_text(self.name)
        self.description = str(self.description or "").strip()
        self.module_path = _normalize_text(self.module_path)
        self.schema_version = _normalize_text(self.schema_version) or "1.0.0"
        self.category = _normalize_text(self.category) or "general"
        self.capabilities = _normalize_json_dict(self.capabilities)

    def clean(self):
        if not self.code:
            raise ValidationError(
                {"code": "Document definition code is required."})

        if not self.name:
            raise ValidationError(
                {"name": "Document definition name is required."})

        if not self.module_path:
            raise ValidationError({"module_path": "Module path is required."})

    def __str__(self) -> str:
        return self.name


# =========================================================
# DOCUMENT NUMBERING
# =========================================================

class DocumentSequence(NormalizedModelMixin, BaseUUIDModel):
    """
    Numbering rule and counter per business + document type.
    """

    business = models.ForeignKey(
        BusinessAccount,
        on_delete=models.CASCADE,
        related_name="document_sequences",
    )
    definition = models.ForeignKey(
        DocumentDefinition,
        on_delete=models.CASCADE,
        related_name="sequences",
    )

    prefix = models.CharField(max_length=20, blank=True)
    suffix = models.CharField(max_length=20, blank=True)
    separator = models.CharField(max_length=5, default="-")
    padding = models.PositiveSmallIntegerField(default=4)

    reset_yearly = models.BooleanField(default=True)
    current_year = models.PositiveIntegerField(null=True, blank=True)
    last_number = models.PositiveBigIntegerField(default=0)

    is_active = models.BooleanField(default=True)
    metadata = models.JSONField(default=dict, blank=True)

    class Meta:
        ordering = ["definition__name"]
        constraints = [
            models.UniqueConstraint(
                fields=["business", "definition"],
                name="unique_sequence_per_business_definition",
            )
        ]
        indexes = [
            models.Index(fields=["business", "definition"]),
            models.Index(fields=["is_active"]),
        ]

    def normalize_fields(self) -> None:
        self.prefix = _normalize_text(self.prefix)
        self.suffix = _normalize_text(self.suffix)
        self.separator = "" if self.separator is None else str(self.separator)
        self.padding = max(int(self.padding or 1), 1)
        self.last_number = max(int(self.last_number or 0), 0)
        self.metadata = _normalize_json_dict(self.metadata)

    def clean(self):
        if not self.business_id:
            raise ValidationError({"business": "Business is required."})

        if not self.definition_id:
            raise ValidationError({"definition": "Definition is required."})

        if self.padding < 1:
            raise ValidationError({"padding": "Padding must be at least 1."})

        if self.last_number < 0:
            raise ValidationError(
                {"last_number": "Last number cannot be negative."})

    def __str__(self) -> str:
        definition_code = getattr(
            self.definition, "code", None) or self.definition_id
        return f"{self.business_id} - {definition_code}"


# =========================================================
# MAIN BUSINESS DOCUMENT
# =========================================================

class Document(NormalizedModelMixin, BaseUUIDModel):
    """
    Business-owned record for a managed/generated document.

    This is NOT just a render record.
    This is the core business object used for:
    - relationships
    - money flow
    - status
    - reporting
    - compliance
    - auditability
    """

    business = models.ForeignKey(
        BusinessAccount,
        on_delete=models.PROTECT,
        related_name="documents",
        null=True,
        blank=True,
    )

    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="documents",
        db_index=True,
    )

    definition = models.ForeignKey(
        DocumentDefinition,
        on_delete=models.PROTECT,
        related_name="documents",
        db_index=True,
    )

    template_version = models.ForeignKey(
        "templates.TemplateVersion",
        on_delete=models.PROTECT,
        related_name="documents",
        null=True,
        blank=True,
    )

    seller_party = models.ForeignKey(
        "parties.BusinessParty",
        on_delete=models.PROTECT,
        related_name="seller_documents",
        null=True,
        blank=True,
    )

    buyer_party = models.ForeignKey(
        "parties.BusinessParty",
        on_delete=models.PROTECT,
        related_name="buyer_documents",
        null=True,
        blank=True,
    )

    title = models.CharField(max_length=255, blank=True)

    document_number = models.CharField(
        max_length=100, blank=True, db_index=True)

    verification_code = models.CharField(
        max_length=32,
        unique=True,
        default=generate_verification_code,
        editable=False,
    )
    issue_date = models.DateField(null=True, blank=True)
    due_date = models.DateField(null=True, blank=True)
    currency = models.CharField(max_length=3, default="SAR")

    status = models.CharField(
        max_length=32,
        choices=DocumentStatus.choices,
        default=DocumentStatus.DRAFT,
        db_index=True,
    )

    document_mode = models.CharField(
        max_length=32,
        choices=DocumentMode.choices,
        default=DocumentMode.GENERAL,
        db_index=True,
        help_text=(
            "Explicit compliance boundary. General documents stay editable/deletable; "
            "ZATCA Phase 2 sandbox and production documents use isolated lifecycles."
        ),
    )

    is_locked = models.BooleanField(default=False)

    input_payload = models.JSONField(default=dict)
    normalized_payload = models.JSONField(default=dict)
    computed_snapshot = models.JSONField(default=dict, blank=True)
    ui_state = models.JSONField(default=dict, blank=True)

    subtotal_amount = models.DecimalField(
        max_digits=18,
        decimal_places=2,
        default=ZERO,
    )
    discount_amount = models.DecimalField(
        max_digits=18,
        decimal_places=2,
        default=ZERO,
    )
    tax_amount = models.DecimalField(
        max_digits=18,
        decimal_places=2,
        default=ZERO,
    )
    total_amount = models.DecimalField(
        max_digits=18,
        decimal_places=2,
        default=ZERO,
    )

    paid_amount = models.DecimalField(
        max_digits=18,
        decimal_places=2,
        default=ZERO,
    )
    credited_amount = models.DecimalField(
        max_digits=18,
        decimal_places=2,
        default=ZERO,
    )
    debited_amount = models.DecimalField(
        max_digits=18,
        decimal_places=2,
        default=ZERO,
    )
    outstanding_amount = models.DecimalField(
        max_digits=18,
        decimal_places=2,
        default=ZERO,
    )

    issued_at = models.DateTimeField(null=True, blank=True)
    finalized_at = models.DateTimeField(null=True, blank=True)
    cancelled_at = models.DateTimeField(null=True, blank=True)
    voided_at = models.DateTimeField(null=True, blank=True)
    archived_at = models.DateTimeField(null=True, blank=True)

    current_artifact = models.ForeignKey(
        "DocumentArtifact",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
        help_text=(
            "Optional legacy/persisted output reference. "
            "Ephemeral generation remains the default rendering strategy."
        ),
    )

    metadata = models.JSONField(default=dict, blank=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["business", "status"]),
            models.Index(fields=["business", "definition"]),
            models.Index(fields=["business", "document_mode"]),
            models.Index(fields=["created_by", "status"]),
            models.Index(fields=["business", "document_number"]),
            models.Index(fields=["business", "-created_at", "-id"], name="documents_bus_created_cursor"),
            models.Index(fields=["business", "status", "-created_at", "-id"], name="documents_bus_status_cursor"),
            models.Index(fields=["business", "definition", "-created_at", "-id"], name="documents_bus_def_cursor"),
            models.Index(fields=["seller_party"]),
            models.Index(fields=["buyer_party"]),
            models.Index(fields=["issue_date"]),
            models.Index(fields=["due_date"]),
            models.Index(fields=["created_at"]),
        ]
        constraints = [
            models.CheckConstraint(
                condition=Q(due_date__isnull=True)
                | Q(issue_date__isnull=True)
                | Q(due_date__gte=F("issue_date")),
                name="document_due_date_gte_issue_date",
            ),
        ]

    def normalize_fields(self) -> None:
        self.title = _normalize_text(self.title)
        self.document_number = _normalize_text(self.document_number)
        self.verification_code = normalize_verification_code(self.verification_code) or generate_verification_code()
        self.currency = _normalize_currency(self.currency)
        if self.document_mode not in DocumentMode.values:
            self.document_mode = DocumentMode.GENERAL

        self.input_payload = _normalize_json_dict(self.input_payload)
        self.normalized_payload = _normalize_json_dict(self.normalized_payload)
        self.computed_snapshot = _normalize_json_dict(self.computed_snapshot)
        self.ui_state = _normalize_json_dict(self.ui_state)
        self.metadata = _normalize_json_dict(self.metadata)

        for field_name in (
            "subtotal_amount",
            "discount_amount",
            "tax_amount",
            "total_amount",
            "paid_amount",
            "credited_amount",
            "debited_amount",
            "outstanding_amount",
        ):
            value = getattr(self, field_name, ZERO) or ZERO
            setattr(self, field_name, Decimal(
                str(value)).quantize(MONEY_QUANT))

    def clean(self):
        errors = {}

        metadata = self.metadata if isinstance(self.metadata, dict) else {}
        if not self.business_id and metadata.get("workspace_area") == "phase2":
            errors["business"] = "Business is required for Phase 2 documents."

        if not self.created_by_id:
            errors["created_by"] = "Creator is required."

        if not self.definition_id:
            errors["definition"] = "Document definition is required."

        if len(self.currency or "") != 3:
            errors["currency"] = "Currency must be a 3-letter code."

        if self.document_mode not in DocumentMode.values:
            errors["document_mode"] = "Invalid document compliance mode."

        if self.document_mode in {DocumentMode.ZATCA_PHASE2_SANDBOX, DocumentMode.ZATCA_PHASE2_PRODUCTION}:
            metadata = self.metadata if isinstance(self.metadata, dict) else {}
            if not self.business_id:
                errors["business"] = "Business is required for ZATCA Phase 2 documents."
            if metadata.get("workspace_area") and metadata.get("workspace_area") != "phase2":
                errors["metadata"] = "ZATCA Phase 2 documents must remain in the Phase 2 workspace."

        if self.issue_date and self.due_date and self.due_date < self.issue_date:
            errors["due_date"] = "Due date cannot be earlier than issue date."

        if self.template_version_id:
            template = getattr(self.template_version, "template", None)
            if template and template.definition_id != self.definition_id:
                errors["template_version"] = (
                    "Selected template version does not belong to the document definition."
                )

        if self.business_id and self.seller_party_id and self.seller_party and self.seller_party.business_id != self.business_id:
            errors["seller_party"] = "Seller party must belong to the same business."

        if self.business_id and self.buyer_party_id and self.buyer_party and self.buyer_party.business_id != self.business_id:
            errors["buyer_party"] = "Buyer party must belong to the same business."

        if self.current_artifact_id and self.current_artifact:
            if self.pk and self.current_artifact.document_id != self.pk:
                errors["current_artifact"] = "Current artifact must belong to this document."

        if errors:
            raise ValidationError(errors)

    def __str__(self) -> str:
        if self.document_number:
            return f"{self.definition.code} - {self.document_number}"
        return f"{self.definition.code} - {self.id}"

    @property
    def is_zatca_phase2_document(self) -> bool:
        return DocumentMode.is_zatca_phase2(self.document_mode)

    @property
    def is_zatca_production_document(self) -> bool:
        return DocumentMode.is_production(self.document_mode)

    @property
    def is_zatca_sandbox_document(self) -> bool:
        return DocumentMode.is_sandbox(self.document_mode)

    def refresh_outstanding_amount(self, *, save: bool = False) -> Decimal:
        """
        outstanding = total - paid - credited + debited
        """
        self.outstanding_amount = (
            (self.total_amount or ZERO)
            - (self.paid_amount or ZERO)
            - (self.credited_amount or ZERO)
            + (self.debited_amount or ZERO)
        ).quantize(MONEY_QUANT)

        if save:
            self.save(update_fields=["outstanding_amount", "updated_at"])

        return self.outstanding_amount


# =========================================================
# DOCUMENT OUTPUT PREFERENCES
# =========================================================

class DocumentOutputPreference(NormalizedModelMixin, BaseUUIDModel):
    """Typed, durable output configuration for one document.

    Existing builders historically stored `layout` and `footer` in ui_state.
    The migration/backward-compatible resolver preserves those drafts while
    moving renderer-affecting settings into a first-class contract.
    """

    document = models.OneToOneField(
        Document,
        on_delete=models.CASCADE,
        related_name="output_preference",
    )
    paper_layout = models.CharField(
        max_length=16,
        choices=PaperLayout.choices,
        default=PaperLayout.STANDARD,
    )
    letterhead_selection = models.CharField(
        max_length=16,
        choices=LetterheadSelectionMode.choices,
        default=LetterheadSelectionMode.AUTO,
    )
    letterhead_profile = models.ForeignKey(
        LetterheadProfile,
        on_delete=models.PROTECT,
        related_name="document_preferences",
        null=True,
        blank=True,
    )
    letterhead_version = models.ForeignKey(
        LetterheadVersion,
        on_delete=models.PROTECT,
        related_name="document_preferences",
        null=True,
        blank=True,
    )
    verification_footer = models.CharField(
        max_length=16,
        choices=VerificationFooterMode.choices,
        default=VerificationFooterMode.FULL,
    )
    paper_size = models.CharField(
        max_length=16,
        choices=PaperSize.choices,
        default=PaperSize.A4,
    )
    orientation = models.CharField(
        max_length=16,
        choices=PaperOrientation.choices,
        default=PaperOrientation.PORTRAIT,
    )
    locked_at = models.DateTimeField(
        null=True,
        blank=True,
        help_text="When populated, output-critical references are frozen for historical regeneration.",
    )
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="created_document_output_preferences",
        null=True,
        blank=True,
    )
    updated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="updated_document_output_preferences",
        null=True,
        blank=True,
    )
    metadata = models.JSONField(default=dict, blank=True)

    class Meta:
        ordering = ["-updated_at"]
        indexes = [
            models.Index(fields=["paper_layout"], name="docs_out_pref_layout_idx"),
            models.Index(fields=["letterhead_profile"], name="docs_out_pref_profile_idx"),
            models.Index(fields=["letterhead_version"], name="docs_out_pref_version_idx"),
            models.Index(fields=["locked_at"], name="docs_out_pref_locked_idx"),
        ]
        constraints = [
            models.CheckConstraint(
                condition=(
                    ~Q(paper_layout=PaperLayout.STANDARD)
                    | (Q(letterhead_profile__isnull=True) & Q(letterhead_version__isnull=True))
                ),
                name="docs_out_standard_no_letterhead",
            ),
            models.CheckConstraint(
                condition=Q(letterhead_version__isnull=True) | Q(letterhead_profile__isnull=False),
                name="docs_out_version_requires_profile",
            ),
            models.CheckConstraint(
                condition=(
                    ~Q(paper_layout=PaperLayout.LETTERHEAD, letterhead_selection=LetterheadSelectionMode.EXPLICIT)
                    | Q(letterhead_profile__isnull=False)
                ),
                name="docs_out_explicit_requires_profile",
            ),
            models.CheckConstraint(
                condition=(
                    Q(locked_at__isnull=True)
                    | ~Q(paper_layout=PaperLayout.LETTERHEAD)
                    | Q(letterhead_selection=LetterheadSelectionMode.BLANK)
                    | Q(letterhead_version__isnull=False)
                ),
                name="docs_out_locked_letterhead_version",
            ),
            models.CheckConstraint(
                condition=(
                    ~Q(letterhead_selection=LetterheadSelectionMode.BLANK)
                    | Q(paper_layout=PaperLayout.LETTERHEAD, letterhead_profile__isnull=True, letterhead_version__isnull=True)
                ),
                name="docs_out_blank_no_letterhead",
            ),
        ]

    def normalize_fields(self) -> None:
        self.metadata = _normalize_json_dict(self.metadata)

    def clean(self):
        errors = {}
        if not self.document_id:
            errors["document"] = "Document is required."

        if self.paper_layout == PaperLayout.STANDARD:
            if self.letterhead_profile_id or self.letterhead_version_id:
                errors["paper_layout"] = "Standard output cannot pin a letterhead profile or version."
        else:
            if self.letterhead_selection == LetterheadSelectionMode.EXPLICIT and not self.letterhead_profile_id:
                errors["letterhead_profile"] = "Explicit letterhead selection requires a profile."

        if self.letterhead_selection == LetterheadSelectionMode.BLANK:
            if self.paper_layout != PaperLayout.LETTERHEAD or self.letterhead_profile_id or self.letterhead_version_id:
                errors["letterhead_selection"] = "Blank letterhead paper reserves space without an uploaded letterhead."

        if self.letterhead_version_id:
            if not self.letterhead_profile_id:
                errors["letterhead_profile"] = "A pinned letterhead version requires its profile."
            elif self.letterhead_version.profile_id != self.letterhead_profile_id:
                errors["letterhead_version"] = "Pinned version must belong to the selected letterhead profile."

        if self.document_id and self.letterhead_profile_id:
            if not self.document.business_id:
                errors["letterhead_profile"] = "Letterhead output requires a business-owned document."
            elif self.letterhead_profile.business_id != self.document.business_id:
                errors["letterhead_profile"] = "Letterhead profile must belong to the document business."

        if self.locked_at and self.paper_layout == PaperLayout.LETTERHEAD and self.letterhead_selection != LetterheadSelectionMode.BLANK and not self.letterhead_version_id:
            errors["letterhead_version"] = "Locked letterhead output must pin an exact letterhead version."

        if errors:
            raise ValidationError(errors)

    def __str__(self) -> str:
        return f"{self.document_id} / {self.paper_layout} / {self.verification_footer}"


# =========================================================
# DOCUMENT ARTIFACTS
# =========================================================

def document_artifact_upload_path(instance, filename):
    ext = Path(filename).suffix or ".bin"
    number = instance.document.document_number or "draft"
    safe_number = slugify(number).upper() or "DRAFT"
    owner_segment = instance.document.business_id or f"user-{instance.document.created_by_id}"

    safe_name = f"{safe_number}_v{instance.version}{ext}"

    return (
        f"documents/artifacts/"
        f"{owner_segment}/"
        f"{instance.document_id}/"
        f"{safe_name}"
    )


def document_attachment_upload_path(instance, filename):
    ext = Path(filename).suffix or ".bin"
    base_name = slugify(Path(filename).stem)[:80] or "attachment"
    number = instance.document.document_number or "draft"
    safe_number = slugify(number).upper() or "DRAFT"
    owner_segment = instance.document.business_id or f"user-{instance.document.created_by_id}"

    return (
        f"documents/attachments/"
        f"{owner_segment}/"
        f"{instance.document_id}/"
        f"{safe_number}_{base_name}{ext}"
    )


class DocumentAttachment(NormalizedModelMixin, BaseUUIDModel):
    """
    User-uploaded supporting evidence for a business document.

    These records are intentionally separate from generated artifacts so source
    evidence can be displayed on verification pages without confusing it with
    the rendered invoice/note output.
    """

    document = models.ForeignKey(
        Document,
        on_delete=models.CASCADE,
        related_name="attachments",
    )

    file = models.FileField(
        upload_to=document_attachment_upload_path,
        max_length=500,
    )

    original_filename = models.CharField(max_length=255)
    label = models.CharField(max_length=255, blank=True)
    mime_type = models.CharField(max_length=100, blank=True)
    size_bytes = models.PositiveBigIntegerField(null=True, blank=True)
    checksum = models.CharField(max_length=128, blank=True)
    is_public_verification_visible = models.BooleanField(default=True)
    recipient_download_enabled = models.BooleanField(
        default=False,
        db_index=True,
        help_text="Allow the recipient to download this attachment from the public verification page.",
    )

    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="document_attachments",
    )

    metadata = models.JSONField(default=dict, blank=True)

    class Meta:
        ordering = ["created_at", "original_filename"]
        indexes = [
            models.Index(fields=["document", "created_at"]),
            models.Index(fields=["is_public_verification_visible"]),
            models.Index(
                fields=["document", "is_public_verification_visible", "recipient_download_enabled"],
                name="doc_attach_recipient_idx",
            ),
        ]
        constraints = [
            models.CheckConstraint(
                condition=Q(recipient_download_enabled=False) | Q(is_public_verification_visible=True),
                name="doc_attach_recipient_requires_public",
            ),
        ]

    def normalize_fields(self) -> None:
        self.original_filename = _normalize_text(self.original_filename)
        self.label = _normalize_text(self.label)
        self.mime_type = _normalize_text(self.mime_type)
        self.checksum = _normalize_text(self.checksum)
        self.metadata = _normalize_json_dict(self.metadata)

        if self.size_bytes is not None:
            self.size_bytes = max(int(self.size_bytes), 0)

    def clean(self):
        errors = {}

        if not self.document_id:
            errors["document"] = "Document is required."

        if not self.created_by_id:
            errors["created_by"] = "Uploader is required."

        if not self.file:
            errors["file"] = "Attachment file is required."

        if not self.original_filename:
            errors["original_filename"] = "Original filename is required."

        if self.size_bytes is not None and self.size_bytes < 0:
            errors["size_bytes"] = "Attachment size cannot be negative."

        if self.recipient_download_enabled and not self.is_public_verification_visible:
            errors["recipient_download_enabled"] = (
                "Recipient download requires the attachment to be visible on public verification."
            )

        if errors:
            raise ValidationError(errors)

    def __str__(self) -> str:
        return f"{self.document_id} attachment {self.original_filename}"


class DocumentUploadPolicy(NormalizedModelMixin, BaseUUIDModel):
    """
    Runtime-editable upload limits for document attachments.

    Admin tooling can update the active row instead of requiring code
    changes for routine production policy adjustments.
    """

    name = models.CharField(max_length=100, default="Default attachment policy")
    is_active = models.BooleanField(default=True, db_index=True)
    max_files_per_upload = models.PositiveSmallIntegerField(default=3)
    max_file_size_mb = models.PositiveSmallIntegerField(default=10)
    allowed_extensions = models.CharField(
        max_length=255,
        default="pdf,png,jpg,jpeg,docx,xlsx,csv,txt",
        help_text="Comma-separated file extensions without dots.",
    )
    compress_images = models.BooleanField(default=True)
    image_max_dimension_px = models.PositiveIntegerField(default=1600)
    image_jpeg_quality = models.PositiveSmallIntegerField(default=82)
    max_archive_members = models.PositiveIntegerField(default=200)
    max_archive_uncompressed_mb = models.PositiveSmallIntegerField(default=25)
    metadata = models.JSONField(default=dict, blank=True)

    class Meta:
        ordering = ["-is_active", "-updated_at"]
        verbose_name = "document upload policy"
        verbose_name_plural = "document upload policies"

    def normalize_fields(self) -> None:
        self.name = _normalize_text(self.name) or "Default attachment policy"
        parts = [
            part.strip().lower().lstrip(".")
            for part in str(self.allowed_extensions or "").split(",")
            if part.strip()
        ]
        self.allowed_extensions = ",".join(dict.fromkeys(parts))
        self.metadata = _normalize_json_dict(self.metadata)

    def clean(self):
        errors = {}
        if not self.allowed_extensions:
            errors["allowed_extensions"] = "At least one file extension is required."
        if self.max_files_per_upload < 1 or self.max_files_per_upload > 10:
            errors["max_files_per_upload"] = "Allowed range is 1 to 10 files."
        if self.max_file_size_mb < 1 or self.max_file_size_mb > 50:
            errors["max_file_size_mb"] = "Allowed range is 1 to 50 MB."
        if self.image_max_dimension_px < 320 or self.image_max_dimension_px > 6000:
            errors["image_max_dimension_px"] = "Allowed range is 320 to 6000 pixels."
        if self.image_jpeg_quality < 40 or self.image_jpeg_quality > 95:
            errors["image_jpeg_quality"] = "Allowed range is 40 to 95."
        if self.max_archive_members < 1 or self.max_archive_members > 1000:
            errors["max_archive_members"] = "Allowed range is 1 to 1000 files."
        if self.max_archive_uncompressed_mb < 1 or self.max_archive_uncompressed_mb > 200:
            errors["max_archive_uncompressed_mb"] = "Allowed range is 1 to 200 MB."
        if errors:
            raise ValidationError(errors)

    @property
    def allowed_extension_set(self) -> set[str]:
        return {
            part.strip().lower().lstrip(".")
            for part in str(self.allowed_extensions or "").split(",")
            if part.strip()
        }

    def __str__(self) -> str:
        return self.name


class DocumentArtifact(NormalizedModelMixin, BaseUUIDModel):
    """
    Optional persisted output artifact.

    The platform is moving toward ephemeral generation by default,
    but persisted artifacts may still be useful for legacy flows,
    retention policies, or explicit archival features.
    """

    document = models.ForeignKey(
        Document,
        on_delete=models.CASCADE,
        related_name="artifacts",
    )

    kind = models.CharField(
        max_length=20,
        choices=OutputFormat.choices,
    )

    file = models.FileField(
        upload_to=document_artifact_upload_path,
        max_length=500,
    )

    version = models.PositiveIntegerField(default=1)

    checksum = models.CharField(max_length=128, blank=True)
    mime_type = models.CharField(max_length=100, blank=True)
    size_bytes = models.PositiveBigIntegerField(null=True, blank=True)

    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="document_artifacts",
    )

    metadata = models.JSONField(default=dict, blank=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["document", "version"]),
            models.Index(fields=["kind"]),
        ]
        constraints = [
            models.UniqueConstraint(
                fields=["document", "version", "kind"],
                name="unique_document_version_kind",
            )
        ]

    def normalize_fields(self) -> None:
        self.checksum = _normalize_text(self.checksum)
        self.mime_type = _normalize_text(self.mime_type)
        self.metadata = _normalize_json_dict(self.metadata)

        if self.size_bytes is not None:
            self.size_bytes = max(int(self.size_bytes), 0)

        if self.version < 1:
            self.version = 1

    def clean(self):
        errors = {}

        if not self.document_id:
            errors["document"] = "Document is required."

        if not self.created_by_id:
            errors["created_by"] = "Creator is required."

        if self.version < 1:
            errors["version"] = "Artifact version must be at least 1."

        if self.size_bytes is not None and self.size_bytes < 0:
            errors["size_bytes"] = "Artifact size cannot be negative."

        if errors:
            raise ValidationError(errors)

    def __str__(self) -> str:
        return f"{self.document_id} v{self.version} ({self.kind})"


# =========================================================
# DOCUMENT GENERATION RUNS
# =========================================================

class DocumentGenerationRun(NormalizedModelMixin, BaseUUIDModel):
    """
    Operational generation/render execution record.

    Keeps generation pipeline concerns out of the core Document model.
    """

    document = models.ForeignKey(
        Document,
        on_delete=models.CASCADE,
        related_name="generation_runs",
    )

    status = models.CharField(
        max_length=20,
        choices=GenerationRunStatus.choices,
        default=GenerationRunStatus.PENDING,
        db_index=True,
    )

    requested_format = models.CharField(
        max_length=10,
        choices=OutputFormat.choices,
        default=OutputFormat.PDF,
    )

    generator_version = models.CharField(max_length=50, blank=True)
    orchestrator = models.CharField(
        max_length=32,
        default="python",
        db_index=True,
        help_text="Runtime that owns this generation run (python or rust).",
    )
    renderer_contract_version = models.CharField(max_length=32, blank=True)
    engine_job = models.OneToOneField(
        "engine.EngineJob",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="generation_run",
    )
    generation_context = models.JSONField(default=dict, blank=True)

    checksum = models.CharField(max_length=128, blank=True)

    error_code = models.CharField(max_length=128, blank=True)
    error_message = models.TextField(blank=True)

    duration_ms = models.PositiveIntegerField(default=0)

    started_at = models.DateTimeField(null=True, blank=True)
    generated_at = models.DateTimeField(null=True, blank=True)
    finished_at = models.DateTimeField(null=True, blank=True)

    artifact = models.ForeignKey(
        DocumentArtifact,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="generation_runs",
    )

    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="document_generation_runs",
        null=True,
        blank=True,
    )

    metadata = models.JSONField(default=dict, blank=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["document", "requested_format"]),
            models.Index(fields=["document", "status"]),
            models.Index(fields=["status"]),
            models.Index(fields=["generated_at"]),
            models.Index(fields=["finished_at"]),
        ]

    def normalize_fields(self) -> None:
        self.generator_version = _normalize_text(self.generator_version)
        self.orchestrator = _normalize_text(self.orchestrator).lower() or "python"
        self.renderer_contract_version = _normalize_text(self.renderer_contract_version)
        self.checksum = _normalize_text(self.checksum)
        self.error_code = _normalize_text(self.error_code)
        self.error_message = str(self.error_message or "").strip()
        self.duration_ms = max(int(self.duration_ms or 0), 0)
        self.generation_context = _normalize_json_dict(self.generation_context)
        self.metadata = _normalize_json_dict(self.metadata)

    def clean(self):
        errors = {}

        if not self.document_id:
            errors["document"] = "Document is required."

        if self.artifact_id and self.artifact and self.artifact.document_id != self.document_id:
            errors["artifact"] = "Artifact must belong to the same document."

        if self.finished_at and self.started_at and self.finished_at < self.started_at:
            errors["finished_at"] = "Finished time cannot be earlier than started time."

        if self.generated_at and self.started_at and self.generated_at < self.started_at:
            errors["generated_at"] = "Generated time cannot be earlier than started time."

        if errors:
            raise ValidationError(errors)

    def __str__(self) -> str:
        return f"{self.document_id} - {self.requested_format} - {self.status}"


# =========================================================
# DOCUMENT RELATIONSHIPS
# =========================================================

class DocumentRelation(NormalizedModelMixin, BaseUUIDModel):
    """
    Generic document-to-document relationship.

    Examples:
    - quotation -> vat_invoice
    - vat_invoice -> credit_note
    - vat_invoice -> receipt_voucher
    """

    from_document = models.ForeignKey(
        Document,
        on_delete=models.CASCADE,
        related_name="outgoing_relations",
    )

    to_document = models.ForeignKey(
        Document,
        on_delete=models.CASCADE,
        related_name="incoming_relations",
    )

    relation_type = models.CharField(
        max_length=32,
        choices=DocumentRelationType.choices,
        db_index=True,
    )

    notes = models.TextField(blank=True)
    metadata = models.JSONField(default=dict, blank=True)

    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="document_relations",
        null=True,
        blank=True,
    )

    class Meta:
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["from_document", "relation_type"]),
            models.Index(fields=["to_document", "relation_type"]),
            models.Index(fields=["relation_type"]),
        ]
        constraints = [
            models.UniqueConstraint(
                fields=["from_document", "to_document", "relation_type"],
                name="unique_document_relation_type",
            ),
            models.CheckConstraint(
                condition=~Q(from_document=F("to_document")),
                name="document_relation_no_self_reference",
            ),
        ]

    def normalize_fields(self) -> None:
        self.notes = str(self.notes or "").strip()
        self.metadata = _normalize_json_dict(self.metadata)

    def clean(self):
        errors = {}

        if not self.from_document_id:
            errors["from_document"] = "From document is required."

        if not self.to_document_id:
            errors["to_document"] = "To document is required."

        if self.from_document_id and self.to_document_id and self.from_document_id == self.to_document_id:
            errors["to_document"] = "Cannot relate a document to itself."

        if (
            self.from_document_id
            and self.to_document_id
            and self.from_document
            and self.to_document
            and self.from_document.business_id != self.to_document.business_id
        ):
            errors["relation"] = "Related documents must belong to the same business."

        if errors:
            raise ValidationError(errors)

    def __str__(self) -> str:
        return f"{self.from_document_id} {self.relation_type} {self.to_document_id}"


# =========================================================
# MONEY FLOW
# =========================================================

class DocumentMoneyEntry(NormalizedModelMixin, BaseUUIDModel):
    """
    Money flow entry caused by or linked to a document.

    This is the financial truth layer for:
    - receivable creation
    - payable creation
    - payment received
    - payment sent
    - credit applied
    - debit applied
    - refund paid
    """

    business = models.ForeignKey(
        BusinessAccount,
        on_delete=models.CASCADE,
        related_name="money_entries",
    )

    document = models.ForeignKey(
        Document,
        on_delete=models.CASCADE,
        related_name="money_entries",
    )

    related_document = models.ForeignKey(
        Document,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="related_money_entries",
    )

    entry_type = models.CharField(
        max_length=32,
        choices=MoneyEntryType.choices,
        db_index=True,
    )

    direction = models.CharField(
        max_length=8,
        choices=MoneyDirection.choices,
        db_index=True,
    )

    status = models.CharField(
        max_length=20,
        choices=MoneyEntryStatus.choices,
        default=MoneyEntryStatus.POSTED,
        db_index=True,
    )

    amount = models.DecimalField(
        max_digits=18,
        decimal_places=2,
        validators=[MinValueValidator(ZERO)],
    )

    currency = models.CharField(max_length=3, default="SAR")

    entry_date = models.DateField(null=True, blank=True, db_index=True)
    effective_at = models.DateTimeField(null=True, blank=True, db_index=True)

    reference = models.CharField(max_length=100, blank=True)
    payment_method = models.CharField(max_length=50, blank=True)

    notes = models.TextField(blank=True)
    metadata = models.JSONField(default=dict, blank=True)

    posted_at = models.DateTimeField(null=True, blank=True)
    voided_at = models.DateTimeField(null=True, blank=True)

    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="document_money_entries",
        null=True,
        blank=True,
    )

    class Meta:
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["business", "entry_type"]),
            models.Index(fields=["business", "direction"]),
            models.Index(fields=["document", "entry_type"]),
            models.Index(fields=["document", "direction"]),
            models.Index(fields=["entry_date"]),
            models.Index(fields=["effective_at"]),
            models.Index(fields=["status"]),
        ]
        constraints = [
            models.CheckConstraint(
                condition=Q(amount__gte=ZERO),
                name="document_money_entry_amount_gte_zero",
            ),
        ]

    def normalize_fields(self) -> None:
        self.currency = _normalize_currency(self.currency)
        self.reference = _normalize_text(self.reference)
        self.payment_method = _normalize_text(self.payment_method)
        self.notes = str(self.notes or "").strip()
        self.metadata = _normalize_json_dict(self.metadata)
        self.amount = Decimal(str(self.amount or ZERO)).quantize(MONEY_QUANT)

    def clean(self):
        errors = {}

        if not self.business_id:
            errors["business"] = "Business is required."

        if not self.document_id:
            errors["document"] = "Document is required."

        if len(self.currency or "") != 3:
            errors["currency"] = "Currency must be a 3-letter code."

        if self.amount is not None and self.amount < ZERO:
            errors["amount"] = "Amount cannot be negative."

        if self.document_id and self.business_id and self.document and self.document.business_id != self.business_id:
            errors["business"] = "Money entry business must match the document business."

        if (
            self.related_document_id
            and self.business_id
            and self.related_document
            and self.related_document.business_id != self.business_id
        ):
            errors["related_document"] = "Related document must belong to the same business."

        if errors:
            raise ValidationError(errors)

    def __str__(self) -> str:
        return f"{self.document_id} {self.entry_type} {self.amount} {self.currency}"


# =========================================================
# STATUS HISTORY / AUDIT
# =========================================================

class DocumentStatusHistory(NormalizedModelMixin, BaseUUIDModel):
    """
    Tracks document status changes for auditability and workflow history.
    """

    document = models.ForeignKey(
        Document,
        on_delete=models.CASCADE,
        related_name="status_history",
    )

    from_status = models.CharField(
        max_length=32,
        choices=DocumentStatus.choices,
        blank=True,
    )
    to_status = models.CharField(
        max_length=32,
        choices=DocumentStatus.choices,
    )

    changed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="document_status_changes",
        null=True,
        blank=True,
    )

    reason = models.TextField(blank=True)
    metadata = models.JSONField(default=dict, blank=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["document", "to_status"]),
            models.Index(fields=["created_at"]),
        ]

    def normalize_fields(self) -> None:
        self.reason = str(self.reason or "").strip()
        self.metadata = _normalize_json_dict(self.metadata)

    def clean(self):
        errors = {}

        if not self.document_id:
            errors["document"] = "Document is required."

        if not self.to_status:
            errors["to_status"] = "Target status is required."

        if self.from_status and self.to_status and self.from_status == self.to_status:
            errors["to_status"] = "from_status and to_status cannot be the same."

        if errors:
            raise ValidationError(errors)

    def __str__(self) -> str:
        return f"{self.document_id}: {self.from_status} -> {self.to_status}"
