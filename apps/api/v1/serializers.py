from __future__ import annotations

from decimal import Decimal
from typing import Any

from django.apps import apps as django_apps
from django.conf import settings

from .common.phase2_workspace import (
    PHASE2_LANE_B2B,
    PHASE2_LANE_B2C,
    get_document_phase2_lane,
    get_document_workspace_area,
    is_phase2_enabled,
    is_phase2_supported_code,
)
from django.contrib.auth import get_user_model
from django.urls import NoReverseMatch, reverse
from rest_framework import serializers

from .common.file_responses import document_can_be_downloaded
from apps.documents.models import (
    BusinessAccount,
    Document,
    DocumentArtifact,
    DocumentAttachment,
    DocumentDefinition,
    DocumentGenerationRun,
    DocumentMoneyEntry,
    DocumentRelation,
    DocumentSequence,
    DocumentStatusHistory,
)
from apps.documents.verification import build_document_verification_api_url, build_document_verification_url
from apps.documents.services import list_available_related_actions
from apps.documents.services.builder_payload import (
    build_builder_summary,
    build_lifecycle_state,
    build_money_flow_impact,
    build_validation_checklist,
    normalize_builder_payload,
)
from apps.parties.models import BusinessParty
from apps.templates.models import Template, TemplateVersion
from apps.zatca.services.phase2.business_lifecycle import build_phase2_business_lifecycle_dict, document_official_xml_allowed
from apps.zatca.services.phase2.evidence_policy import build_evidence_security_summary
from apps.zatca.services.phase2.document_action_policy import build_phase2_document_action_policy
from apps.zatca.services.phase2.delivery import build_phase2_delivery_summary

User = get_user_model()


# =========================================================
# SHARED HELPERS
# =========================================================

DOCUMENT_IMMUTABLE_STATUSES = {
    "issued",
    "finalized",
    "cancelled",
    "void",
}


def validate_json_object(value, *, field_name: str) -> dict:
    if value in (None, ""):
        return {}
    if not isinstance(value, dict):
        raise serializers.ValidationError(
            f"{field_name} must be a JSON object.")
    return value


def build_absolute_url(
    request,
    *,
    route_names: list[str],
    kwargs: dict | None = None,
    fallback_path: str | None = None,
):
    if not request:
        return None

    for route_name in route_names:
        try:
            return request.build_absolute_uri(reverse(route_name, kwargs=kwargs or {}))
        except NoReverseMatch:
            continue

    if fallback_path:
        return request.build_absolute_uri(fallback_path)

    return None


def apps_is_installed(app_label: str) -> bool:
    installed_apps = getattr(settings, "INSTALLED_APPS", []) or []
    return app_label in installed_apps or django_apps.is_installed(app_label)


def is_zatca_enabled() -> bool:
    return bool(getattr(settings, "ZATCA_ENABLED", False))


def zatca_applicable_codes() -> set[str]:
    return {
        str(code).strip().lower()
        for code in getattr(
            settings,
            "ZATCA_APPLICABLE_DOCUMENT_CODES",
            ("vat_invoice", "credit_note", "debit_note"),
        )
        if str(code).strip()
    }


def is_zatca_applicable_document(definition_code: str | None) -> bool:
    if not is_zatca_enabled():
        return False
    return str(definition_code or "").strip().lower() in zatca_applicable_codes()


def is_phase2_document(document: Document | None) -> bool:
    if document is None:
        return False
    return get_document_workspace_area(document) == "phase2"


def load_zatca_record_model():
    if not is_zatca_enabled():
        return None

    if not apps_is_installed("apps.zatca") and not apps_is_installed("zatca"):
        return None

    try:
        return django_apps.get_model("zatca", "ZatcaDocumentRecord")
    except LookupError:
        return None


class BusinessScopedValidationMixin:
    def get_request(self):
        return self.context.get("request")

    def get_business(self):
        return self.context.get("business")

    def get_instance(self):
        return getattr(self, "instance", None)

    def validate_party_belongs_to_business(self, *, party, field_name: str):
        business = self.get_business()
        if party and business and party.business_id != business.id:
            raise serializers.ValidationError(
                {field_name: f"Selected {field_name} must belong to the current business."}
            )

    def validate_document_mutable(self, instance: Document):
        if not instance:
            return

        if not is_phase2_document(instance):
            return

        if getattr(instance, "is_locked", False):
            raise serializers.ValidationError(
                {"document": "This document is locked and cannot be modified."}
            )

        status_value = str(getattr(instance, "status", "")
                           or "").strip().lower()
        if status_value in DOCUMENT_IMMUTABLE_STATUSES:
            raise serializers.ValidationError(
                {
                    "document": (
                        f"Documents with status '{status_value}' cannot be modified."
                    )
                }
            )


# =========================================================
# BUSINESS ACCOUNT
# =========================================================

class BusinessAccountSerializer(serializers.ModelSerializer):
    owner_username = serializers.CharField(
        source="owner.username", read_only=True)

    class Meta:
        model = BusinessAccount
        fields = (
            "id",
            "owner",
            "owner_username",
            "name",
            "slug",
            "legal_name",
            "vat_number",
            "commercial_registration_number",
            "default_currency",
            "timezone",
            "is_active",
            "profile_revision",
            "metadata",
            "created_at",
            "updated_at",
        )
        read_only_fields = (
            "id",
            "owner",
            "owner_username",
            "profile_revision",
            "created_at",
            "updated_at",
        )

    def validate_metadata(self, value):
        return validate_json_object(value, field_name="metadata")

    def validate_default_currency(self, value):
        value = str(value or "SAR").strip().upper()
        if len(value) != 3:
            raise serializers.ValidationError(
                "Default currency must be a 3-letter code.")
        return value


# =========================================================
# DOCUMENT DEFINITIONS
# =========================================================

class DocumentDefinitionSerializer(serializers.ModelSerializer):
    description = serializers.SerializerMethodField()
    capabilities = serializers.SerializerMethodField()
    supported_formats = serializers.SerializerMethodField()
    ui_schema_url = serializers.SerializerMethodField()
    phase2_supported = serializers.SerializerMethodField()
    phase2_lanes = serializers.SerializerMethodField()

    class Meta:
        model = DocumentDefinition
        fields = (
            "id",
            "code",
            "name",
            "description",
            "module_path",
            "schema_version",
            "category",
            "is_enabled",
            "capabilities",
            "supported_formats",
            "ui_schema_url",
            "phase2_supported",
            "phase2_lanes",
        )
        read_only_fields = fields

    def get_description(self, obj) -> str:
        description = str(getattr(obj, "description", "") or "")
        if is_phase2_enabled():
            return description
        if "phase 2" not in description.lower():
            return description
        if str(getattr(obj, "code", "") or "").strip().lower() == "vat_invoice":
            return (
                "Create Saudi VAT invoices with bilingual PDF output, VAT "
                "totals, and ZATCA-ready QR data."
            )
        return description

    def get_capabilities(self, obj) -> dict[str, Any]:
        capabilities = dict(obj.capabilities or {})
        if is_phase2_enabled():
            return capabilities

        frontend_experiences = capabilities.get("frontend_experiences")
        if isinstance(frontend_experiences, dict):
            capabilities["frontend_experiences"] = {
                key: value
                for key, value in frontend_experiences.items()
                if not str(key).lower().startswith("phase2")
            }
        capabilities.pop("phase2_profiles", None)
        capabilities.pop("phase2_isolated", None)
        return capabilities

    def get_supported_formats(self, obj) -> list[str]:
        capabilities = self.get_capabilities(obj)
        formats = (
            capabilities.get("allowed_output_formats")
            or capabilities.get("formats")
            or []
        )
        return formats if isinstance(formats, list) else []

    def get_ui_schema_url(self, obj) -> str | None:
        request = self.context.get("request")
        return build_absolute_url(
            request,
            route_names=[
                "api_v1:documentdefinition-ui-schema",
                "api_v1:document-definition-ui-schema",
            ],
            kwargs={"code": obj.code},
            fallback_path=f"/api/v1/document-definitions/{obj.code}/ui-schema/",
        )

    def get_phase2_supported(self, obj) -> bool:
        if not is_phase2_enabled():
            return False
        return is_phase2_supported_code(getattr(obj, "code", None))

    def get_phase2_lanes(self, obj) -> list[str]:
        if not is_phase2_enabled():
            return []
        if not is_phase2_supported_code(getattr(obj, "code", None)):
            return []
        return [PHASE2_LANE_B2B, PHASE2_LANE_B2C]


# =========================================================
# TEMPLATES
# =========================================================

class TemplateSerializer(serializers.ModelSerializer):
    definition_code = serializers.CharField(
        source="definition.code", read_only=True)
    definition_name = serializers.CharField(
        source="definition.name", read_only=True)

    class Meta:
        model = Template
        fields = (
            "id",
            "definition",
            "definition_code",
            "definition_name",
            "name",
            "locale",
            "renderer",
            "description",
            "is_active",
            "created_at",
            "updated_at",
        )
        read_only_fields = ("created_at", "updated_at")

    def validate_definition(self, value):
        if not value.is_enabled:
            raise serializers.ValidationError(
                "Templates cannot target a disabled document definition."
            )
        return value

    def validate_name(self, value):
        value = str(value).strip()
        if not value:
            raise serializers.ValidationError("Template name is required.")
        return value

    def validate_locale(self, value):
        return str(value).strip()


class TemplateVersionSerializer(serializers.ModelSerializer):
    template_name = serializers.CharField(
        source="template.name", read_only=True)
    definition_code = serializers.CharField(
        source="template.definition.code",
        read_only=True,
    )
    created_by_username = serializers.CharField(
        source="created_by.username",
        read_only=True,
    )

    class Meta:
        model = TemplateVersion
        fields = (
            "id",
            "template",
            "template_name",
            "definition_code",
            "version",
            "file",
            "checksum",
            "variables_manifest",
            "schema_version",
            "changelog",
            "is_published",
            "created_by",
            "created_by_username",
            "created_at",
        )
        read_only_fields = (
            "checksum",
            "created_by",
            "created_by_username",
            "created_at",
        )

    def validate_variables_manifest(self, value):
        return validate_json_object(value, field_name="variables_manifest")


# =========================================================
# DOCUMENT GENERATE REQUEST
# =========================================================

class DocumentGenerateSerializer(BusinessScopedValidationMixin, serializers.Serializer):
    document_code = serializers.SlugField(max_length=100)
    payload = serializers.JSONField()
    requested_format = serializers.ChoiceField(
        choices=["docx", "pdf"], default="pdf")
    template_version_id = serializers.UUIDField(
        required=False, allow_null=True)
    workspace_area = serializers.ChoiceField(
        choices=[("phase1", "Documents"), ("phase2", "Phase 2")],
        required=False,
        allow_null=True,
    )
    phase2_lane = serializers.ChoiceField(
        choices=[("b2b", "B2B"), ("b2c", "B2C")],
        required=False,
        allow_null=True,
    )
    invoice_profile = serializers.ChoiceField(
        choices=[("standard", "Standard"), ("simplified", "Simplified")],
        required=False,
        allow_null=True,
    )
    invoice_experience = serializers.ChoiceField(
        choices=[("phase1_classic", "VAT Invoice"), ("phase2_b2b", "Phase 2 B2B"), ("phase2_b2c", "Phase 2 B2C")],
        required=False,
        allow_null=True,
    )

    def validate_document_code(self, value):
        try:
            definition = DocumentDefinition.objects.get(
                code=value, is_enabled=True)
        except DocumentDefinition.DoesNotExist as exc:
            raise serializers.ValidationError(
                f"Document '{value}' not found or disabled."
            ) from exc

        self.context["definition"] = definition
        return value

    def validate_payload(self, value):
        payload = validate_json_object(value, field_name="payload")
        definition = self.context.get("definition")
        return normalize_builder_payload(
            definition_code=getattr(definition, "code", None),
            payload=payload,
        )

    def validate(self, attrs):
        definition = self.context.get("definition")
        requested_format = attrs.get("requested_format")
        template_version_id = attrs.get("template_version_id")
        payload = attrs.get("payload") if isinstance(attrs.get("payload"), dict) else {}
        phase2_requested = (
            attrs.get("workspace_area") == "phase2"
            or attrs.get("phase2_lane") in {"b2b", "b2c"}
            or str(attrs.get("invoice_experience") or "").startswith("phase2")
            or str(payload.get("workspace_area") or "").strip().lower() == "phase2"
            or str(payload.get("phase2_lane") or "").strip().lower() in {"b2b", "b2c"}
            or str(payload.get("invoice_experience") or "").strip().lower().startswith("phase2")
        )

        if phase2_requested and not is_phase2_enabled():
            raise serializers.ValidationError(
                {"workspace_area": "ZATCA Phase 2 is disabled for this deployment."}
            )

        if definition:
            capabilities = definition.capabilities or {}
            supported_formats = (
                capabilities.get("allowed_output_formats")
                or capabilities.get("formats")
                or []
            )

            if supported_formats and requested_format not in supported_formats:
                raise serializers.ValidationError(
                    {
                        "requested_format": (
                            f"Format '{requested_format}' is not supported "
                            f"for document '{definition.code}'."
                        )
                    }
                )

        if template_version_id:
            try:
                template_version = (
                    TemplateVersion.objects
                    .select_related("template", "template__definition")
                    .get(id=template_version_id)
                )
            except TemplateVersion.DoesNotExist as exc:
                raise serializers.ValidationError(
                    {"template_version_id": "Selected template version was not found."}
                ) from exc

            if definition and template_version.template.definition_id != definition.id:
                raise serializers.ValidationError(
                    {
                        "template_version_id": (
                            "Selected template version does not belong to the selected document definition."
                        )
                    }
                )

        return attrs


# =========================================================
# DOCUMENT ARTIFACT
# =========================================================

class DocumentArtifactSerializer(serializers.ModelSerializer):
    download_url = serializers.SerializerMethodField()
    has_file = serializers.SerializerMethodField()
    storage_mode = serializers.SerializerMethodField()

    class Meta:
        model = DocumentArtifact
        fields = (
            "id",
            "document",
            "kind",
            "file",
            "download_url",
            "has_file",
            "storage_mode",
            "version",
            "checksum",
            "mime_type",
            "size_bytes",
            "metadata",
            "created_by",
            "created_at",
            "updated_at",
        )
        read_only_fields = fields

    def get_download_url(self, obj) -> str | None:
        request = self.context.get("request")
        file_field = getattr(obj, "file", None)
        if not file_field:
            return None

        try:
            file_url = file_field.url
        except Exception:
            return None

        if request:
            return request.build_absolute_uri(file_url)
        return file_url

    def get_has_file(self, obj) -> bool:
        file_field = getattr(obj, "file", None)
        return bool(file_field)

    def get_storage_mode(self, obj) -> str:
        metadata = getattr(obj, "metadata", {}) or {}
        if isinstance(metadata, dict) and metadata.get("storage_mode"):
            return metadata["storage_mode"]
        return "persisted"


class DocumentAttachmentSerializer(serializers.ModelSerializer):
    file_url = serializers.SerializerMethodField()
    display_name = serializers.SerializerMethodField()

    class Meta:
        model = DocumentAttachment
        fields = (
            "id",
            "document",
            "file_url",
            "display_name",
            "original_filename",
            "label",
            "mime_type",
            "size_bytes",
            "checksum",
            "is_public_verification_visible",
            "recipient_download_enabled",
            "metadata",
            "created_by",
            "created_at",
            "updated_at",
        )
        read_only_fields = fields

    def get_file_url(self, obj) -> str | None:
        # Never expose the underlying media/R2 URL. Authenticated callers use
        # the controlled attachment download endpoint instead.
        document_id = getattr(obj, "document_id", None)
        attachment_id = getattr(obj, "id", None)
        if not document_id or not attachment_id:
            return None
        return f"/api/v1/documents/{document_id}/attachments/{attachment_id}/download/"

    def get_display_name(self, obj) -> str:
        return str(obj.label or obj.original_filename or "Attachment").strip()


# =========================================================
# DOCUMENT GENERATION RUN
# =========================================================

class DocumentGenerationRunSerializer(serializers.ModelSerializer):
    artifact = DocumentArtifactSerializer(read_only=True)
    created_by_username = serializers.CharField(
        source="created_by.username",
        read_only=True,
    )
    storage_mode = serializers.SerializerMethodField()

    class Meta:
        model = DocumentGenerationRun
        fields = (
            "id",
            "document",
            "status",
            "requested_format",
            "generator_version",
            "generation_context",
            "checksum",
            "error_code",
            "error_message",
            "duration_ms",
            "started_at",
            "generated_at",
            "finished_at",
            "artifact",
            "storage_mode",
            "created_by",
            "created_by_username",
            "metadata",
            "created_at",
            "updated_at",
        )
        read_only_fields = fields

    def get_storage_mode(self, obj) -> str:
        metadata = getattr(obj, "metadata", {}) or {}
        if isinstance(metadata, dict) and metadata.get("storage_mode"):
            return metadata["storage_mode"]
        return "persisted" if getattr(obj, "artifact_id", None) else "ephemeral"


# =========================================================
# DOCUMENT RELATION
# =========================================================

class DocumentRelationSerializer(serializers.ModelSerializer):
    from_document_number = serializers.CharField(
        source="from_document.document_number",
        read_only=True,
    )
    to_document_number = serializers.CharField(
        source="to_document.document_number",
        read_only=True,
    )

    class Meta:
        model = DocumentRelation
        fields = (
            "id",
            "from_document",
            "from_document_number",
            "to_document",
            "to_document_number",
            "relation_type",
            "notes",
            "metadata",
            "created_by",
            "created_at",
            "updated_at",
        )
        read_only_fields = (
            "id",
            "created_by",
            "created_at",
            "updated_at",
        )

    def validate_metadata(self, value):
        return validate_json_object(value, field_name="metadata")


# =========================================================
# MONEY ENTRY
# =========================================================

class DocumentMoneyEntrySerializer(serializers.ModelSerializer):
    document_number = serializers.CharField(
        source="document.document_number",
        read_only=True,
    )
    related_document_number = serializers.CharField(
        source="related_document.document_number",
        read_only=True,
        allow_null=True,
    )
    entry_type_label = serializers.CharField(source="get_entry_type_display", read_only=True)
    direction_label = serializers.CharField(source="get_direction_display", read_only=True)
    status_label = serializers.CharField(source="get_status_display", read_only=True)

    class Meta:
        model = DocumentMoneyEntry
        fields = (
            "id",
            "business",
            "document",
            "document_number",
            "related_document",
            "related_document_number",
            "entry_type",
            "entry_type_label",
            "direction",
            "direction_label",
            "status",
            "status_label",
            "amount",
            "currency",
            "entry_date",
            "effective_at",
            "reference",
            "payment_method",
            "notes",
            "metadata",
            "posted_at",
            "voided_at",
            "created_by",
            "created_at",
            "updated_at",
        )
        read_only_fields = (
            "id",
            "business",
            "document_number",
            "related_document_number",
            "posted_at",
            "voided_at",
            "created_by",
            "created_at",
            "updated_at",
        )

    def validate_currency(self, value):
        value = str(value or "").strip().upper()
        if len(value) != 3:
            raise serializers.ValidationError(
                "Currency must be a 3-letter code.")
        return value

    def validate_metadata(self, value):
        return validate_json_object(value, field_name="metadata")


class BusinessMoneySummarySerializer(serializers.Serializer):
    business_id = serializers.CharField()
    currency = serializers.CharField()
    document_count = serializers.IntegerField()
    documents_count = serializers.IntegerField(required=False)
    money_entry_count = serializers.IntegerField()
    entry_count = serializers.IntegerField(required=False)
    receivable_total = serializers.DecimalField(max_digits=18, decimal_places=2)
    receivables_created = serializers.DecimalField(max_digits=18, decimal_places=2, required=False)
    receivables_created_total = serializers.DecimalField(max_digits=18, decimal_places=2, required=False)
    payable_total = serializers.DecimalField(max_digits=18, decimal_places=2)
    payables_created = serializers.DecimalField(max_digits=18, decimal_places=2, required=False)
    payables_created_total = serializers.DecimalField(max_digits=18, decimal_places=2, required=False)
    received_total = serializers.DecimalField(max_digits=18, decimal_places=2)
    payments_received = serializers.DecimalField(max_digits=18, decimal_places=2, required=False)
    payments_received_total = serializers.DecimalField(max_digits=18, decimal_places=2, required=False)
    cash_in_total = serializers.DecimalField(max_digits=18, decimal_places=2, required=False)
    sent_total = serializers.DecimalField(max_digits=18, decimal_places=2)
    payments_sent = serializers.DecimalField(max_digits=18, decimal_places=2, required=False)
    payments_sent_total = serializers.DecimalField(max_digits=18, decimal_places=2, required=False)
    cash_out_total = serializers.DecimalField(max_digits=18, decimal_places=2, required=False)
    refund_paid_total = serializers.DecimalField(max_digits=18, decimal_places=2)
    refunds_paid = serializers.DecimalField(max_digits=18, decimal_places=2, required=False)
    refunds_paid_total = serializers.DecimalField(max_digits=18, decimal_places=2, required=False)
    credit_total = serializers.DecimalField(max_digits=18, decimal_places=2)
    credited_total = serializers.DecimalField(max_digits=18, decimal_places=2, required=False)
    credits_applied = serializers.DecimalField(max_digits=18, decimal_places=2, required=False)
    credits_applied_total = serializers.DecimalField(max_digits=18, decimal_places=2, required=False)
    debit_total = serializers.DecimalField(max_digits=18, decimal_places=2)
    debited_total = serializers.DecimalField(max_digits=18, decimal_places=2, required=False)
    debits_applied = serializers.DecimalField(max_digits=18, decimal_places=2, required=False)
    debits_applied_total = serializers.DecimalField(max_digits=18, decimal_places=2, required=False)
    adjustment_total = serializers.DecimalField(max_digits=18, decimal_places=2)
    adjustments_total = serializers.DecimalField(max_digits=18, decimal_places=2, required=False)
    write_off_total = serializers.DecimalField(max_digits=18, decimal_places=2)
    writeoffs_total = serializers.DecimalField(max_digits=18, decimal_places=2, required=False)
    net_receivable = serializers.DecimalField(max_digits=18, decimal_places=2)
    net_receivables = serializers.DecimalField(max_digits=18, decimal_places=2, required=False)
    net_payable = serializers.DecimalField(max_digits=18, decimal_places=2)
    net_payables = serializers.DecimalField(max_digits=18, decimal_places=2, required=False)
    total_outstanding = serializers.DecimalField(max_digits=18, decimal_places=2)
    outstanding_receivables = serializers.DecimalField(max_digits=18, decimal_places=2, required=False)
    overdue_outstanding = serializers.DecimalField(max_digits=18, decimal_places=2)
    overdue_receivables = serializers.DecimalField(max_digits=18, decimal_places=2, required=False)
    receivable_count = serializers.IntegerField(required=False)
    payable_count = serializers.IntegerField(required=False)
    received_count = serializers.IntegerField(required=False)
    sent_count = serializers.IntegerField(required=False)
    refund_paid_count = serializers.IntegerField(required=False)
    credit_count = serializers.IntegerField(required=False)
    debit_count = serializers.IntegerField(required=False)
    adjustment_count = serializers.IntegerField(required=False)
    write_off_count = serializers.IntegerField(required=False)


class DocumentMoneySummarySerializer(serializers.Serializer):
    document_id = serializers.CharField()
    business_id = serializers.CharField()
    document_number = serializers.CharField(allow_blank=True)
    currency = serializers.CharField()
    total_amount = serializers.DecimalField(max_digits=18, decimal_places=2)
    paid_amount = serializers.DecimalField(max_digits=18, decimal_places=2)
    credited_amount = serializers.DecimalField(max_digits=18, decimal_places=2)
    debited_amount = serializers.DecimalField(max_digits=18, decimal_places=2)
    outstanding_amount = serializers.DecimalField(max_digits=18, decimal_places=2)
    money_entry_count = serializers.IntegerField()
    posted_money_entry_count = serializers.IntegerField()


# =========================================================
# STATUS HISTORY
# =========================================================

class DocumentStatusHistorySerializer(serializers.ModelSerializer):
    changed_by_username = serializers.CharField(
        source="changed_by.username",
        read_only=True,
    )

    class Meta:
        model = DocumentStatusHistory
        fields = (
            "id",
            "document",
            "from_status",
            "to_status",
            "changed_by",
            "changed_by_username",
            "reason",
            "metadata",
            "created_at",
            "updated_at",
        )
        read_only_fields = (
            "id",
            "changed_by_username",
            "created_at",
            "updated_at",
        )

    def validate_metadata(self, value):
        return validate_json_object(value, field_name="metadata")


# =========================================================
# DOCUMENT SEQUENCE
# =========================================================

class DocumentSequenceSerializer(serializers.ModelSerializer):
    definition_code = serializers.CharField(
        source="definition.code", read_only=True)
    business_name = serializers.CharField(
        source="business.name", read_only=True)

    class Meta:
        model = DocumentSequence
        fields = (
            "id",
            "business",
            "business_name",
            "definition",
            "definition_code",
            "prefix",
            "suffix",
            "separator",
            "padding",
            "reset_yearly",
            "current_year",
            "last_number",
            "is_active",
            "profile_revision",
            "metadata",
            "created_at",
            "updated_at",
        )
        read_only_fields = (
            "id",
            "business_name",
            "definition_code",
            "created_at",
            "updated_at",
        )

    def validate_metadata(self, value):
        return validate_json_object(value, field_name="metadata")


# =========================================================
# DOCUMENT
# =========================================================

class Phase2CustomerDeliverySerializer(serializers.Serializer):
    recipient_email = serializers.EmailField(required=False, allow_blank=True)
    recipient_name = serializers.CharField(required=False, allow_blank=True, max_length=255)
    message = serializers.CharField(required=False, allow_blank=True, max_length=2000)
    include_xml = serializers.BooleanField(required=False, default=True)
    dry_run = serializers.BooleanField(required=False, default=False)


class DocumentSerializer(BusinessScopedValidationMixin, serializers.ModelSerializer):
    definition_code = serializers.CharField(
        source="definition.code", read_only=True)
    definition_name = serializers.CharField(
        source="definition.name", read_only=True)

    business_name = serializers.CharField(
        source="business.name", read_only=True)
    created_by_username = serializers.CharField(
        source="created_by.username",
        read_only=True,
    )

    seller_party_name = serializers.CharField(
        source="seller_party.name", read_only=True)
    buyer_party_name = serializers.CharField(
        source="buyer_party.name", read_only=True)

    template_version_number = serializers.IntegerField(
        source="template_version.version",
        read_only=True,
    )

    current_artifact = DocumentArtifactSerializer(read_only=True)
    attachments = DocumentAttachmentSerializer(many=True, read_only=True)
    download_url = serializers.SerializerMethodField()
    has_artifact = serializers.SerializerMethodField()
    status_display = serializers.SerializerMethodField()
    document_mode_display = serializers.SerializerMethodField()
    document_mode_is_zatca = serializers.SerializerMethodField()
    document_mode_is_production = serializers.SerializerMethodField()

    storage_mode = serializers.SerializerMethodField()
    generated_filename = serializers.SerializerMethodField()
    generated_mime_type = serializers.SerializerMethodField()
    generated_checksum = serializers.SerializerMethodField()
    generated_size_bytes = serializers.SerializerMethodField()
    generated_kind = serializers.SerializerMethodField()

    link_expires_in_seconds = serializers.SerializerMethodField()
    requested_format = serializers.SerializerMethodField()
    view_pdf_url = serializers.SerializerMethodField()
    download_pdf_url = serializers.SerializerMethodField()
    authenticated_view_pdf_url = serializers.SerializerMethodField()
    authenticated_download_pdf_url = serializers.SerializerMethodField()
    authenticated_zatca_xml_url = serializers.SerializerMethodField()
    download_file_url = serializers.SerializerMethodField()
    authenticated_download_file_url = serializers.SerializerMethodField()
    verification_code = serializers.CharField(read_only=True)
    verification_url = serializers.SerializerMethodField()
    verification_api_url = serializers.SerializerMethodField()
    available_related_actions = serializers.SerializerMethodField()
    builder_summary = serializers.SerializerMethodField()
    validation_checklist = serializers.SerializerMethodField()
    money_flow_impact = serializers.SerializerMethodField()
    lifecycle_state = serializers.SerializerMethodField()
    zatca_business_lifecycle = serializers.SerializerMethodField()
    zatca_business_status = serializers.SerializerMethodField()
    zatca_allowed_actions = serializers.SerializerMethodField()
    zatca_allowed_action_keys = serializers.SerializerMethodField()
    zatca_customer_copy_allowed = serializers.SerializerMethodField()
    zatca_final_pdf_allowed = serializers.SerializerMethodField()
    zatca_official_xml_allowed = serializers.SerializerMethodField()
    zatca_evidence_security = serializers.SerializerMethodField()
    zatca_action_policy = serializers.SerializerMethodField()
    zatca_delivery_summary = serializers.SerializerMethodField()

    zatca_applicable = serializers.SerializerMethodField()
    zatca_phase = serializers.SerializerMethodField()
    zatca_status = serializers.SerializerMethodField()
    zatca_environment = serializers.SerializerMethodField()
    zatca_submission_mode = serializers.SerializerMethodField()
    zatca_onboarding_status = serializers.SerializerMethodField()
    zatca_clearance_status = serializers.SerializerMethodField()
    zatca_reporting_status = serializers.SerializerMethodField()
    zatca_submission_reference = serializers.SerializerMethodField()
    zatca_last_validated_at = serializers.SerializerMethodField()
    zatca_last_submission_at = serializers.SerializerMethodField()
    zatca_live_enabled = serializers.SerializerMethodField()
    zatca_validation_errors = serializers.SerializerMethodField()
    workspace_area = serializers.SerializerMethodField()
    phase2_isolated = serializers.SerializerMethodField()
    phase2_lane = serializers.SerializerMethodField()
    source_document_id = serializers.SerializerMethodField()
    source_document_number = serializers.SerializerMethodField()
    source_document_title = serializers.SerializerMethodField()
    source_document_mode = serializers.SerializerMethodField()
    zatca_snapshot_frozen = serializers.SerializerMethodField()
    zatca_snapshot_hash = serializers.SerializerMethodField()
    zatca_snapshot_frozen_at = serializers.SerializerMethodField()
    zatca_snapshot_document_number = serializers.SerializerMethodField()
    zatca_snapshot_payload_hash = serializers.SerializerMethodField()

    class Meta:
        model = Document
        fields = (
            "id",
            "business",
            "business_name",
            "definition",
            "definition_code",
            "definition_name",
            "created_by",
            "created_by_username",
            "template_version",
            "template_version_number",
            "seller_party",
            "seller_party_name",
            "buyer_party",
            "buyer_party_name",
            "title",
            "document_number",
            "issue_date",
            "due_date",
            "currency",
            "status",
            "status_display",
            "document_mode",
            "document_mode_display",
            "document_mode_is_zatca",
            "document_mode_is_production",
            "is_locked",
            "input_payload",
            "normalized_payload",
            "computed_snapshot",
            "ui_state",
            "subtotal_amount",
            "discount_amount",
            "tax_amount",
            "total_amount",
            "paid_amount",
            "credited_amount",
            "debited_amount",
            "outstanding_amount",
            "issued_at",
            "finalized_at",
            "cancelled_at",
            "voided_at",
            "archived_at",
            "metadata",
            "current_artifact",
            "attachments",
            "download_url",
            "has_artifact",
            "storage_mode",
            "generated_filename",
            "generated_mime_type",
            "generated_checksum",
            "generated_size_bytes",
            "generated_kind",
            "link_expires_in_seconds",
            "requested_format",
            "view_pdf_url",
            "download_pdf_url",
            "authenticated_view_pdf_url",
            "authenticated_download_pdf_url",
            "authenticated_zatca_xml_url",
            "download_file_url",
            "authenticated_download_file_url",
            "verification_code",
            "verification_url",
            "verification_api_url",
            "available_related_actions",
            "builder_summary",
            "validation_checklist",
            "money_flow_impact",
            "lifecycle_state",
            "zatca_business_lifecycle",
            "zatca_business_status",
            "zatca_allowed_actions",
            "zatca_allowed_action_keys",
            "zatca_customer_copy_allowed",
            "zatca_final_pdf_allowed",
            "zatca_official_xml_allowed",
            "zatca_evidence_security",
            "zatca_action_policy",
            "zatca_delivery_summary",
            "zatca_applicable",
            "zatca_phase",
            "zatca_status",
            "zatca_environment",
            "zatca_submission_mode",
            "zatca_onboarding_status",
            "zatca_clearance_status",
            "zatca_reporting_status",
            "zatca_submission_reference",
            "zatca_last_validated_at",
            "zatca_last_submission_at",
            "zatca_live_enabled",
            "zatca_validation_errors",
            "created_at",
            "updated_at",
            "workspace_area",
            "phase2_isolated",
            "phase2_lane",
            "source_document_id",
            "source_document_number",
            "source_document_title",
            "source_document_mode",
            "zatca_snapshot_frozen",
            "zatca_snapshot_hash",
            "zatca_snapshot_frozen_at",
            "zatca_snapshot_document_number",
            "zatca_snapshot_payload_hash",
        )
        read_only_fields = (
            "id",
            "business",
            "business_name",
            "created_by",
            "created_by_username",
            "definition_code",
            "definition_name",
            "template_version_number",
            "seller_party_name",
            "buyer_party_name",
            "normalized_payload",
            "computed_snapshot",
            "subtotal_amount",
            "discount_amount",
            "tax_amount",
            "total_amount",
            "paid_amount",
            "credited_amount",
            "debited_amount",
            "outstanding_amount",
            "issued_at",
            "finalized_at",
            "cancelled_at",
            "voided_at",
            "archived_at",
            "current_artifact",
            "attachments",
            "download_url",
            "has_artifact",
            "storage_mode",
            "generated_filename",
            "generated_mime_type",
            "generated_checksum",
            "generated_size_bytes",
            "generated_kind",
            "link_expires_in_seconds",
            "requested_format",
            "view_pdf_url",
            "download_pdf_url",
            "authenticated_view_pdf_url",
            "authenticated_download_pdf_url",
            "authenticated_zatca_xml_url",
            "download_file_url",
            "authenticated_download_file_url",
            "verification_code",
            "verification_url",
            "verification_api_url",
            "available_related_actions",
            "builder_summary",
            "validation_checklist",
            "money_flow_impact",
            "lifecycle_state",
            "zatca_business_lifecycle",
            "zatca_business_status",
            "zatca_allowed_actions",
            "zatca_allowed_action_keys",
            "zatca_customer_copy_allowed",
            "zatca_final_pdf_allowed",
            "zatca_official_xml_allowed",
            "zatca_evidence_security",
            "zatca_action_policy",
            "zatca_delivery_summary",
            "zatca_applicable",
            "zatca_phase",
            "zatca_status",
            "zatca_environment",
            "zatca_submission_mode",
            "zatca_onboarding_status",
            "zatca_clearance_status",
            "zatca_reporting_status",
            "zatca_submission_reference",
            "zatca_last_validated_at",
            "zatca_last_submission_at",
            "zatca_live_enabled",
            "zatca_validation_errors",
            "workspace_area",
            "phase2_isolated",
            "phase2_lane",
            "source_document_id",
            "source_document_number",
            "source_document_title",
            "source_document_mode",
            "zatca_snapshot_frozen",
            "zatca_snapshot_hash",
            "zatca_snapshot_frozen_at",
            "zatca_snapshot_document_number",
            "zatca_snapshot_payload_hash",
            "status_display",
            "document_mode",
            "document_mode_display",
            "document_mode_is_zatca",
            "document_mode_is_production",
            "created_at",
            "updated_at",
        )
        extra_kwargs = {
            "status": {"read_only": True},
            "document_number": {"required": False, "allow_blank": True},
            "input_payload": {"required": False},
            "ui_state": {"required": False},
            "metadata": {"required": False},
            "title": {"required": False, "allow_blank": True},
            "issue_date": {"required": False, "allow_null": True},
            "due_date": {"required": False, "allow_null": True},
            "currency": {"required": False},
            "seller_party": {"required": False, "allow_null": True},
            "buyer_party": {"required": False, "allow_null": True},
            "template_version": {"required": False, "allow_null": True},
        }

    def _get_context_value(self, name: str):
        return self.context.get(name)

    def _get_generated_attr(self, obj, name: str):
        return getattr(obj, name, None)

    def _load_zatca_record_cache(self):
        cache = self.context.get("_zatca_record_cache")
        if cache is not None:
            return cache

        cache = {}
        model = load_zatca_record_model()
        if model is None:
            self.context["_zatca_record_cache"] = cache
            return cache

        document_ids: list[str] = []

        parent_instance = getattr(self.parent, "instance", None)
        if parent_instance is not None and not isinstance(parent_instance, Document):
            try:
                document_ids = [
                    obj.pk for obj in parent_instance if getattr(obj, "pk", None)]
            except TypeError:
                document_ids = []
        elif getattr(self.instance, "pk", None):
            document_ids = [self.instance.pk]

        if not document_ids:
            self.context["_zatca_record_cache"] = cache
            return cache

        records = (
            model.objects
            .filter(document_id__in=document_ids)
            .order_by("document_id", "-created_at", "-pk")
        )

        for record in records:
            doc_id = str(record.document_id)
            cache.setdefault(doc_id, record)

        self.context["_zatca_record_cache"] = cache
        return cache

    def _get_zatca_record(self, obj):
        if not getattr(obj, "pk", None):
            return None

        cache = self._load_zatca_record_cache()
        doc_id = str(obj.pk)

        if doc_id in cache:
            return cache[doc_id]

        model = load_zatca_record_model()
        if model is None:
            cache[doc_id] = None
            return None

        record = (
            model.objects
            .filter(document_id=obj.pk)
            .order_by("-created_at", "-pk")
            .first()
        )
        cache[doc_id] = record
        return record


    def _get_metadata_value(self, obj, key: str) -> str | None:
        metadata = getattr(obj, "metadata", {}) or {}
        if not isinstance(metadata, dict):
            return None
        value = metadata.get(key)
        if value is None:
            return None
        value = str(value).strip()
        return value or None

    def get_source_document_id(self, obj) -> str | None:
        return self._get_metadata_value(obj, "source_document_id")

    def get_source_document_number(self, obj) -> str | None:
        return self._get_metadata_value(obj, "source_document_number")

    def get_source_document_title(self, obj) -> str | None:
        return self._get_metadata_value(obj, "source_document_title")

    def get_source_document_mode(self, obj) -> str | None:
        return self._get_metadata_value(obj, "source_document_mode")

    def _get_zatca_snapshot(self, obj):
        try:
            return obj.zatca_snapshot
        except Exception:
            return None

    def get_zatca_snapshot_frozen(self, obj) -> bool:
        snapshot = self._get_zatca_snapshot(obj)
        return bool(snapshot and getattr(snapshot, "is_locked", False))

    def get_zatca_snapshot_hash(self, obj) -> str | None:
        snapshot = self._get_zatca_snapshot(obj)
        value = getattr(snapshot, "snapshot_hash", "") if snapshot else ""
        return value or self._get_metadata_value(obj, "zatca_snapshot_hash")

    def get_zatca_snapshot_frozen_at(self, obj) -> str | None:
        snapshot = self._get_zatca_snapshot(obj)
        value = getattr(snapshot, "frozen_at", None) if snapshot else None
        return value.isoformat() if value else self._get_metadata_value(obj, "zatca_snapshot_frozen_at")

    def get_zatca_snapshot_document_number(self, obj) -> str | None:
        snapshot = self._get_zatca_snapshot(obj)
        value = getattr(snapshot, "frozen_document_number", "") if snapshot else ""
        return value or self._get_metadata_value(obj, "zatca_frozen_document_number")

    def get_zatca_snapshot_payload_hash(self, obj) -> str | None:
        snapshot = self._get_zatca_snapshot(obj)
        value = getattr(snapshot, "canonical_payload_hash", "") if snapshot else ""
        return value or self._get_metadata_value(obj, "zatca_source_payload_hash")

    def get_document_mode_display(self, obj) -> str:
        return obj.get_document_mode_display() if hasattr(obj, "get_document_mode_display") else str(getattr(obj, "document_mode", "general") or "general")

    def get_document_mode_is_zatca(self, obj) -> bool:
        from apps.documents.enums import DocumentMode
        return DocumentMode.is_zatca_phase2(getattr(obj, "document_mode", None))

    def get_document_mode_is_production(self, obj) -> bool:
        from apps.documents.enums import DocumentMode
        return DocumentMode.is_production(getattr(obj, "document_mode", None))

    def get_download_url(self, obj) -> str | None:
        artifact = getattr(obj, "current_artifact", None)
        if not artifact:
            return None

        file_field = getattr(artifact, "file", None)
        if not file_field:
            return None

        try:
            file_url = file_field.url
        except Exception:
            return None

        request = self.context.get("request")
        if request:
            return request.build_absolute_uri(file_url)
        return file_url

    def get_has_artifact(self, obj) -> bool:
        artifact = getattr(obj, "current_artifact", None)
        return bool(artifact and getattr(artifact, "file", None))

    def get_status_display(self, obj) -> str | None:
        return obj.get_status_display() if obj.status else None

    def get_storage_mode(self, obj) -> str:
        if self._get_generated_attr(obj, "generated_file_name"):
            return "ephemeral"
        artifact = getattr(obj, "current_artifact", None)
        if artifact and getattr(artifact, "file", None):
            return "persisted"
        return "ephemeral"

    def get_generated_filename(self, obj) -> str | None:
        return self._get_generated_attr(obj, "generated_file_name")

    def get_generated_mime_type(self, obj) -> str | None:
        return self._get_generated_attr(obj, "generated_file_mime_type")

    def get_generated_checksum(self, obj) -> str | None:
        return self._get_generated_attr(obj, "generated_file_checksum")

    def get_generated_size_bytes(self, obj) -> int | None:
        return self._get_generated_attr(obj, "generated_file_size_bytes")

    def get_generated_kind(self, obj) -> str | None:
        return self._get_generated_attr(obj, "generated_file_kind")

    def get_link_expires_in_seconds(self, obj) -> int | None:
        return self._get_context_value("link_expires_in_seconds") or getattr(
            obj,
            "link_expires_in_seconds",
            None,
        )

    def get_requested_format(self, obj) -> str | None:
        return self._get_context_value("requested_format") or getattr(
            obj,
            "requested_format",
            None,
        )

    def get_view_pdf_url(self, obj) -> str | None:
        return self._get_context_value("view_pdf_url") or getattr(obj, "view_pdf_url", None)

    def get_download_pdf_url(self, obj) -> str | None:
        if not document_can_be_downloaded(obj):
            return None
        return self._get_context_value("download_pdf_url") or getattr(obj, "download_pdf_url", None)

    def get_authenticated_view_pdf_url(self, obj) -> str | None:
        return self._get_context_value("authenticated_view_pdf_url") or getattr(
            obj,
            "authenticated_view_pdf_url",
            None,
        )

    def get_authenticated_download_pdf_url(self, obj) -> str | None:
        if not document_can_be_downloaded(obj):
            return None
        return self._get_context_value("authenticated_download_pdf_url") or getattr(
            obj,
            "authenticated_download_pdf_url",
            None,
        )

    def get_authenticated_zatca_xml_url(self, obj) -> str | None:
        if get_document_workspace_area(obj) != "phase2":
            return None
        record = self._get_zatca_record(obj)
        if record is None or not document_official_xml_allowed(obj, record=record):
            return None
        context_url = self._get_context_value("authenticated_zatca_xml_url") or getattr(
            obj,
            "authenticated_zatca_xml_url",
            None,
        )
        if context_url:
            return context_url
        request = self.context.get("request") if hasattr(self, "context") else None
        if request is None:
            return None
        return request.build_absolute_uri(f"/api/v1/documents/{obj.pk}/zatca-xml/")

    def get_download_file_url(self, obj) -> str | None:
        if not document_can_be_downloaded(obj):
            return None
        return self._get_context_value("download_file_url") or getattr(
            obj,
            "download_file_url",
            None,
        )

    def get_authenticated_download_file_url(self, obj) -> str | None:
        if not document_can_be_downloaded(obj):
            return None
        return self._get_context_value("authenticated_download_file_url") or getattr(
            obj,
            "authenticated_download_file_url",
            None,
        )

    def get_verification_url(self, obj) -> str | None:
        request = self.context.get("request") if hasattr(self, "context") else None
        return build_document_verification_url(obj, request=request)

    def get_verification_api_url(self, obj) -> str | None:
        request = self.context.get("request") if hasattr(self, "context") else None
        return build_document_verification_api_url(obj, request=request)

    def get_available_related_actions(self, obj) -> list[dict[str, Any]]:
        request = self.context.get("request")
        actions = list_available_related_actions(source_document=obj)
        if not request:
            return actions

        base_path = f"/api/v1/documents/{obj.pk}"
        for action in actions:
            target_code = action.get("target_document_code")
            action["prefill_url"] = request.build_absolute_uri(f"{base_path}/related-prefill/")
            action["create_url"] = request.build_absolute_uri(f"{base_path}/create-related-draft/")
            action["target_document_path"] = f"/documents/new/{target_code}" if target_code else None
        return actions

    def get_builder_summary(self, obj) -> dict[str, Any]:
        return build_builder_summary(obj)

    def get_validation_checklist(self, obj) -> list[dict[str, Any]]:
        return build_validation_checklist(obj)

    def get_money_flow_impact(self, obj) -> dict[str, Any]:
        return build_money_flow_impact(obj)

    def get_lifecycle_state(self, obj) -> dict[str, Any]:
        return build_lifecycle_state(obj)

    def get_zatca_business_lifecycle(self, obj) -> dict[str, Any]:
        record = self._get_zatca_record(obj)
        return build_phase2_business_lifecycle_dict(obj, record=record)

    def get_zatca_business_status(self, obj) -> str | None:
        state = self.get_zatca_business_lifecycle(obj)
        return state.get("business_status") if state.get("applicable") else None

    def get_zatca_allowed_actions(self, obj) -> list[dict[str, Any]]:
        state = self.get_zatca_business_lifecycle(obj)
        return state.get("allowed_actions") or []

    def get_zatca_allowed_action_keys(self, obj) -> list[str]:
        state = self.get_zatca_business_lifecycle(obj)
        return state.get("allowed_action_keys") or []

    def get_zatca_customer_copy_allowed(self, obj) -> bool | None:
        state = self.get_zatca_business_lifecycle(obj)
        return bool(state.get("customer_copy_allowed")) if state.get("applicable") else None

    def get_zatca_final_pdf_allowed(self, obj) -> bool | None:
        state = self.get_zatca_business_lifecycle(obj)
        return bool(state.get("final_pdf_allowed")) if state.get("applicable") else None

    def get_zatca_official_xml_allowed(self, obj) -> bool | None:
        state = self.get_zatca_business_lifecycle(obj)
        return bool(state.get("official_xml_allowed")) if state.get("applicable") else None

    def get_zatca_evidence_security(self, obj) -> dict[str, Any] | None:
        if get_document_workspace_area(obj) != "phase2":
            return None
        return build_evidence_security_summary(self._get_zatca_record(obj))

    def get_zatca_action_policy(self, obj) -> dict[str, Any] | None:
        if get_document_workspace_area(obj) != "phase2":
            return None
        return build_phase2_document_action_policy(obj, record=self._get_zatca_record(obj)).as_dict()

    def get_zatca_delivery_summary(self, obj) -> dict[str, Any] | None:
        if get_document_workspace_area(obj) != "phase2":
            return None
        return build_phase2_delivery_summary(obj)

    def get_zatca_applicable(self, obj) -> bool:
        return is_zatca_applicable_document(getattr(obj.definition, "code", None))

    def get_zatca_phase(self, obj) -> str | None:
        record = self._get_zatca_record(obj)
        if record is None:
            return None
        return (
            getattr(record, "phase_level", None)
            or getattr(record, "phase", None)
        )

    def get_zatca_status(self, obj) -> str | None:
        record = self._get_zatca_record(obj)
        if record is None:
            return None
        return (
            getattr(record, "compliance_status", None)
            or getattr(record, "status", None)
        )

    def _get_latest_zatca_attempt(self, obj, *, action: str | None = None):
        record = self._get_zatca_record(obj)
        if record is None:
            return None
        try:
            queryset = record.submission_attempts.all().order_by("-submitted_at", "-created_at")
            if action:
                queryset = queryset.filter(action=action)
            return queryset.first()
        except Exception:
            return None

    def _get_zatca_profile(self, obj):
        record = self._get_zatca_record(obj)
        if record is not None and getattr(record, "integration_profile", None) is not None:
            return record.integration_profile
        return None

    def get_zatca_environment(self, obj) -> str | None:
        profile = self._get_zatca_profile(obj)
        if profile is not None:
            return getattr(profile, "environment", None)
        metadata = getattr(obj, "metadata", None) or {}
        if isinstance(metadata, dict):
            value = metadata.get("zatca_environment") or metadata.get("environment")
            if value:
                return str(value)
        mode = str(getattr(obj, "document_mode", "") or "").lower()
        if "production" in mode:
            return "production"
        if "sandbox" in mode:
            return "sandbox"
        return None

    def get_zatca_submission_mode(self, obj) -> str | None:
        profile = self._get_zatca_profile(obj)
        return getattr(profile, "transport_mode", None) if profile is not None else None

    def get_zatca_onboarding_status(self, obj) -> str | None:
        profile = self._get_zatca_profile(obj)
        return getattr(profile, "onboarding_status", None) if profile is not None else None

    def _attempt_status_label(self, attempt) -> str | None:
        if attempt is None:
            return None
        return (
            getattr(attempt, "remote_status", None)
            or getattr(attempt, "status", None)
        )

    def get_zatca_clearance_status(self, obj) -> str | None:
        return self._attempt_status_label(self._get_latest_zatca_attempt(obj, action="clearance"))

    def get_zatca_reporting_status(self, obj) -> str | None:
        return self._attempt_status_label(self._get_latest_zatca_attempt(obj, action="reporting"))

    def get_zatca_submission_reference(self, obj) -> str | None:
        record = self._get_zatca_record(obj)
        if record is not None and getattr(record, "last_submission_reference", None):
            return record.last_submission_reference
        attempt = self._get_latest_zatca_attempt(obj)
        return getattr(attempt, "external_reference", None) if attempt is not None else None

    def get_zatca_last_submission_at(self, obj) -> Any:
        record = self._get_zatca_record(obj)
        if record is not None and getattr(record, "phase2_synced_at", None):
            return record.phase2_synced_at
        attempt = self._get_latest_zatca_attempt(obj)
        if attempt is None:
            return None
        return getattr(attempt, "submitted_at", None) or getattr(attempt, "completed_at", None)

    def get_zatca_live_enabled(self, obj) -> bool | None:
        profile = self._get_zatca_profile(obj)
        if profile is None:
            return None
        return str(getattr(profile, "transport_mode", "") or "") == "live"

    def get_zatca_last_validated_at(self, obj) -> Any:
        record = self._get_zatca_record(obj)
        if record is None:
            return None
        return (
            getattr(record, "validated_at", None)
            or getattr(record, "last_validated_at", None)
        )

    def get_zatca_validation_errors(self, obj) -> dict[str, Any] | list[Any]:
        record = self._get_zatca_record(obj)
        if record is None:
            return []

        errors = (
            getattr(record, "validation_errors", None)
            or getattr(record, "errors", None)
        )
        if isinstance(errors, (dict, list)):
            return errors
        return []

    def get_workspace_area(self, obj) -> str:
        return get_document_workspace_area(obj)

    def get_phase2_isolated(self, obj) -> bool:
        return get_document_workspace_area(obj) == "phase2"

    def get_phase2_lane(self, obj) -> str:
        return get_document_phase2_lane(obj)

    def validate_definition(self, value):
        if not value.is_enabled:
            raise serializers.ValidationError(
                "Selected document definition is disabled.")
        return value

    def validate_document_number(self, value):
        return str(value or "").strip()

    def validate_currency(self, value):
        if not value:
            return "SAR"
        value = str(value).upper().strip()
        if len(value) != 3:
            raise serializers.ValidationError(
                "Currency must be a 3-letter code.")
        return value

    def validate_input_payload(self, value):
        return validate_json_object(value, field_name="input_payload")

    def validate_ui_state(self, value):
        return validate_json_object(value, field_name="ui_state")

    def validate_metadata(self, value):
        return validate_json_object(value, field_name="metadata")

    def validate(self, attrs):
        request = self.get_request()
        business = self.get_business()
        instance = self.get_instance()

        if request and request.user and request.user.is_authenticated and instance is not None:
            self.validate_document_mutable(instance)

        definition = attrs.get("definition", getattr(
            instance, "definition", None))
        if instance is not None and "definition" in attrs and definition and definition.id != instance.definition_id:
            raise serializers.ValidationError(
                {"definition": "Document definition cannot be changed after creation."}
            )

        if "input_payload" in attrs:
            attrs["input_payload"] = normalize_builder_payload(
                definition_code=getattr(definition, "code", None),
                payload=attrs.get("input_payload") or {},
            )

        for field_name in ("seller_party", "buyer_party"):
            party = attrs.get(field_name, getattr(
                instance, field_name, None) if instance else None)
            if party and business and party.business_id != business.id:
                raise serializers.ValidationError(
                    {field_name: f"Selected {field_name} must belong to the current business."}
                )

        template_version = attrs.get("template_version", getattr(
            instance, "template_version", None))
        if template_version and definition:
            if template_version.template.definition_id != definition.id:
                raise serializers.ValidationError(
                    {
                        "template_version": (
                            "Selected template version does not belong to the selected document definition."
                        )
                    }
                )

        issue_date = attrs.get("issue_date", getattr(
            instance, "issue_date", None))
        due_date = attrs.get("due_date", getattr(instance, "due_date", None))
        if issue_date and due_date and due_date < issue_date:
            raise serializers.ValidationError(
                {"due_date": "Due date cannot be earlier than issue date."}
            )

        return attrs


# =========================================================
# BUSINESS PARTY
# =========================================================

class BusinessPartySerializer(BusinessScopedValidationMixin, serializers.ModelSerializer):
    business_name = serializers.CharField(
        source="business.name", read_only=True)
    created_by_username = serializers.CharField(
        source="created_by.username",
        read_only=True,
    )

    class Meta:
        model = BusinessParty
        fields = (
            "id",
            "business",
            "business_name",
            "created_by",
            "created_by_username",
            "kind",
            "code",
            "name",
            "name_ar",
            "legal_name",
            "legal_name_ar",
            "vat_number",
            "commercial_registration_number",
            "email",
            "phone",
            "address",
            "city",
            "country",
            "postal_code",
            "bank_name",
            "account_number",
            "iban",
            "accounting_customer",
            "accounting_supplier",
            "is_active",
            "is_default",
            "revision",
            "updated_by",
            "archived_at",
            "archived_by",
            "metadata",
            "created_at",
            "updated_at",
        )
        read_only_fields = (
            "id",
            "business",
            "business_name",
            "created_by",
            "created_by_username",
            "revision",
            "updated_by",
            "archived_at",
            "archived_by",
            "created_at",
            "updated_at",
        )
        extra_kwargs = {
            "metadata": {"required": False},
            "name_ar": {"required": False, "allow_blank": True},
            "legal_name": {"required": False, "allow_blank": True},
            "legal_name_ar": {"required": False, "allow_blank": True},
            "vat_number": {"required": False, "allow_blank": True},
            "commercial_registration_number": {"required": False, "allow_blank": True},
            "email": {"required": False, "allow_blank": True},
            "phone": {"required": False, "allow_blank": True},
            "address": {"required": False, "allow_blank": True},
            "city": {"required": False, "allow_blank": True},
            "country": {"required": False, "allow_blank": True},
            "postal_code": {"required": False, "allow_blank": True},
            "bank_name": {"required": False, "allow_blank": True},
            "account_number": {"required": False, "allow_blank": True},
            "iban": {"required": False, "allow_blank": True},
        }

    def validate_metadata(self, value):
        return validate_json_object(value, field_name="metadata")

    def validate_code(self, value):
        value = str(value or "").strip()
        if not value:
            raise serializers.ValidationError("Party code is required.")
        return value

    def validate(self, attrs):
        request = self.get_request()
        business = self.get_business()
        instance = self.get_instance()

        accounting_customer = attrs.get("accounting_customer", getattr(instance, "accounting_customer", False))
        accounting_supplier = attrs.get("accounting_supplier", getattr(instance, "accounting_supplier", False))
        if bool(accounting_customer) == bool(accounting_supplier):
            raise serializers.ValidationError({"accounting_customer": "Select exactly one party type: Customer or Supplier."})

        # One canonical Arabic legal name is exposed in production. Keep the
        # legacy display-name column synchronized for render/search compatibility.
        arabic_name = str(attrs.get("legal_name_ar", attrs.get("name_ar", getattr(instance, "legal_name_ar", ""))) or "").strip()
        attrs["legal_name_ar"] = arabic_name
        attrs["name_ar"] = arabic_name

        if not request or not request.user.is_authenticated or not business:
            return attrs

        code = attrs.get("code", getattr(instance, "code", None))
        kind = attrs.get("kind", getattr(instance, "kind", None))
        is_default = attrs.get("is_default", getattr(
            instance, "is_default", False))

        if code:
            qs = BusinessParty.objects.filter(
                business=business,
                code__iexact=code,
            )
            if instance is not None:
                qs = qs.exclude(pk=instance.pk)
            if qs.exists():
                raise serializers.ValidationError(
                    {"code": "A party with this code already exists in this business."}
                )

        if is_default and kind:
            qs = BusinessParty.objects.filter(
                business=business,
                kind=kind,
                is_default=True,
            )
            if instance is not None:
                qs = qs.exclude(pk=instance.pk)
            if qs.exists():
                raise serializers.ValidationError(
                    {
                        "is_default": (
                            f"A default party already exists for kind '{kind}' in this business."
                        )
                    }
                )

        vat_number = str(attrs.get("vat_number", getattr(instance, "vat_number", "")) or "").replace(" ", "").replace("-", "")
        registration = str(attrs.get("commercial_registration_number", getattr(instance, "commercial_registration_number", "")) or "").strip().upper()
        country = str(attrs.get("country", getattr(instance, "country", "")) or "").strip().casefold()
        if vat_number and country in {"saudi arabia", "sa", "ksa"} and (not vat_number.isdigit() or len(vat_number) != 15):
            raise serializers.ValidationError({"vat_number": "Saudi VAT numbers must contain exactly 15 digits."})
        if vat_number:
            qs = BusinessParty.objects.filter(business=business, vat_number__iexact=vat_number)
            if instance is not None:
                qs = qs.exclude(pk=instance.pk)
            if qs.exists():
                raise serializers.ValidationError({"vat_number": "This VAT number already belongs to another party in this business."})
            attrs["vat_number"] = vat_number
        if registration:
            qs = BusinessParty.objects.filter(business=business, commercial_registration_number__iexact=registration)
            if instance is not None:
                qs = qs.exclude(pk=instance.pk)
            if qs.exists():
                raise serializers.ValidationError({"commercial_registration_number": "This registration number already belongs to another party in this business."})
            attrs["commercial_registration_number"] = registration

        return attrs


# =========================================================
# RELATED DOCUMENT AUTOMATION REQUESTS
# =========================================================


class RelatedDocumentPrefillSerializer(serializers.Serializer):
    target_document_code = serializers.CharField(max_length=100)


class CreateRelatedDocumentDraftSerializer(serializers.Serializer):
    target_document_code = serializers.CharField(max_length=100)
    title = serializers.CharField(required=False, allow_blank=True, max_length=255)
    issue_date = serializers.DateField(required=False, allow_null=True)
    due_date = serializers.DateField(required=False, allow_null=True)
    voucher_date = serializers.DateField(required=False, allow_null=True)
    note_date = serializers.DateField(required=False, allow_null=True)
    amount = serializers.DecimalField(required=False, allow_null=True, max_digits=18, decimal_places=2, min_value=Decimal("0.01"))
    payment_method = serializers.CharField(required=False, allow_blank=True, max_length=50)
    reason = serializers.CharField(required=False, allow_blank=True, max_length=1000)
    notes = serializers.CharField(required=False, allow_blank=True, max_length=5000)
    input_payload_overrides = serializers.JSONField(required=False)
    metadata_overrides = serializers.JSONField(required=False)

    def validate_input_payload_overrides(self, value):
        return validate_json_object(value, field_name="input_payload_overrides")

    def validate_metadata_overrides(self, value):
        return validate_json_object(value, field_name="metadata_overrides")


# =========================================================
# CORRECTION AUTOMATION REQUESTS
# =========================================================



class CreateReceiptVoucherFromInvoiceSerializer(serializers.Serializer):
    voucher_date = serializers.DateField(required=False, allow_null=True)
    amount = serializers.DecimalField(required=False, allow_null=True, max_digits=18, decimal_places=2, min_value=Decimal("0.01"))
    payment_method = serializers.CharField(required=False, allow_blank=True, max_length=50)
    notes = serializers.CharField(required=False, allow_blank=True, max_length=5000)


class CreatePaymentVoucherFromDocumentSerializer(serializers.Serializer):
    voucher_date = serializers.DateField(required=False, allow_null=True)
    amount = serializers.DecimalField(required=False, allow_null=True, max_digits=18, decimal_places=2, min_value=Decimal("0.01"))
    payment_method = serializers.CharField(required=False, allow_blank=True, max_length=50)
    notes = serializers.CharField(required=False, allow_blank=True, max_length=5000)

class CreateCreditNoteFromInvoiceSerializer(serializers.Serializer):
    note_date = serializers.DateField(required=False, allow_null=True)
    reason = serializers.CharField(required=False, allow_blank=True, max_length=1000)
    notes = serializers.CharField(required=False, allow_blank=True, max_length=5000)


class CreateDebitNoteFromInvoiceSerializer(serializers.Serializer):
    note_date = serializers.DateField(required=False, allow_null=True)
    reason = serializers.CharField(required=False, allow_blank=True, max_length=1000)
    notes = serializers.CharField(required=False, allow_blank=True, max_length=5000)


class ReverseInvoiceSerializer(serializers.Serializer):
    note_date = serializers.DateField(required=False, allow_null=True)
    reason = serializers.CharField(required=False, allow_blank=True, max_length=1000)
    notes = serializers.CharField(required=False, allow_blank=True, max_length=5000)
