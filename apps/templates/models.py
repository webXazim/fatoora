from __future__ import annotations

from pathlib import Path

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import Q
from django.utils.text import slugify

from apps.common.models import BaseUUIDModel


def _normalize_text(value: str | None) -> str:
    return str(value or "").strip()


def _normalize_json_dict(value) -> dict:
    if value in (None, ""):
        return {}
    if not isinstance(value, dict):
        raise ValidationError("Value must be a JSON object.")
    return value


def template_version_upload_path(instance, filename):
    ext = Path(filename).suffix or ".bin"

    definition_code = slugify(getattr(instance.template.definition, "code", "") or "document") or "document"
    locale = slugify(instance.template.locale or "default") or "default"
    template_name = slugify(instance.template.name or "template") or "template"
    version = instance.version or "draft"

    return (
        f"templates/"
        f"{definition_code}/"
        f"{locale}/"
        f"{template_name}/"
        f"v{version}{ext}"
    )


class TemplateRenderer(models.TextChoices):
    DOCX = "docx", "DOCX"
    PDF = "pdf", "PDF"
    HTML = "html", "HTML"


class Template(BaseUUIDModel):
    """
    Global template definition for a document type.

    These are platform-level template records, not per-generated-document output.
    """

    definition = models.ForeignKey(
        "documents.DocumentDefinition",
        on_delete=models.PROTECT,
        related_name="templates",
    )
    name = models.CharField(max_length=255)
    locale = models.CharField(max_length=20, default="en")
    renderer = models.CharField(
        max_length=50,
        choices=TemplateRenderer.choices,
        default=TemplateRenderer.DOCX,
    )
    description = models.TextField(blank=True)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["definition__code", "locale", "name"]
        constraints = [
            models.UniqueConstraint(
                fields=["definition", "name", "locale"],
                name="unique_template_per_definition_name_locale",
            ),
        ]
        indexes = [
            models.Index(fields=["definition", "is_active"]),
            models.Index(fields=["locale"]),
            models.Index(fields=["renderer"]),
            models.Index(fields=["is_active"]),
        ]

    def clean(self):
        errors = {}

        if not self.definition_id:
            errors["definition"] = "Document definition is required."

        if self.definition_id and self.definition and not self.definition.is_enabled:
            errors["definition"] = "Templates cannot target a disabled document definition."

        if not self.name:
            errors["name"] = "Template name is required."

        if not self.locale:
            errors["locale"] = "Template locale is required."

        if not self.renderer:
            errors["renderer"] = "Template renderer is required."

        if errors:
            raise ValidationError(errors)

    def save(self, *args, **kwargs):
        self.name = _normalize_text(self.name)
        self.locale = _normalize_text(self.locale).lower() or "en"
        self.renderer = _normalize_text(self.renderer).lower() or TemplateRenderer.DOCX
        self.description = str(self.description or "").strip()
        return super().save(*args, **kwargs)

    def __str__(self) -> str:
        return f"{self.definition.code} / {self.name} / {self.locale}"


class TemplateVersion(BaseUUIDModel):
    """
    Versioned template file for a Template.

    Production rules:
    - version is unique per template
    - only one published version per template
    - published versions should have an uploaded file
    """

    template = models.ForeignKey(
        Template,
        on_delete=models.CASCADE,
        related_name="versions",
    )
    version = models.PositiveIntegerField()
    file = models.FileField(
        upload_to=template_version_upload_path,
        blank=True,
        max_length=500,
    )
    checksum = models.CharField(max_length=128, blank=True)
    variables_manifest = models.JSONField(default=dict, blank=True)
    schema_version = models.CharField(max_length=32, default="1.0.0")
    changelog = models.TextField(blank=True)
    is_published = models.BooleanField(default=False)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="template_versions",
        null=True,
        blank=True,
    )

    class Meta:
        ordering = ["-version", "-created_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["template", "version"],
                name="unique_template_version_number",
            ),
            models.UniqueConstraint(
                fields=["template"],
                condition=Q(is_published=True),
                name="unique_published_template_version_per_template",
            ),
        ]
        indexes = [
            models.Index(fields=["template", "version"]),
            models.Index(fields=["template", "is_published"]),
            models.Index(fields=["is_published"]),
            models.Index(fields=["schema_version"]),
        ]

    def clean(self):
        errors = {}

        if not self.template_id:
            errors["template"] = "Template is required."

        if self.version is None or self.version < 1:
            errors["version"] = "Version must be at least 1."

        if self.is_published and not self.file:
            errors["file"] = "Published template versions must include a template file."

        if self.template_id and self.template and not self.template.is_active and self.is_published:
            errors["is_published"] = "Cannot publish a version for an inactive template."

        if errors:
            raise ValidationError(errors)

    def save(self, *args, **kwargs):
        self.checksum = _normalize_text(self.checksum)
        self.variables_manifest = _normalize_json_dict(self.variables_manifest)
        self.schema_version = _normalize_text(self.schema_version) or "1.0.0"
        self.changelog = str(self.changelog or "").strip()
        return super().save(*args, **kwargs)

    def __str__(self) -> str:
        return f"{self.template} v{self.version}"