from django.contrib import admin
from django.utils import timezone

from .models import (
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
    DocumentUploadPolicy,
    DocumentOutputPreference,
    LetterheadDefault,
    LetterheadProfile,
    LetterheadVersion,
)


class UUIDAdminMixin:
    readonly_fields = ("id", "created_at", "updated_at")
    ordering = ("-created_at",)




class LetterheadVersionInline(admin.TabularInline):
    model = LetterheadVersion
    extra = 0
    raw_id_fields = ("created_by",)
    readonly_fields = ("id", "created_at", "updated_at")
    fields = ("version", "status", "paper_size", "orientation", "page_mode", "source_file", "render_file", "created_by", "created_at")
    show_change_link = True


@admin.register(LetterheadProfile)
class LetterheadProfileAdmin(UUIDAdminMixin, admin.ModelAdmin):
    list_display = ("name", "business", "locale", "is_active", "current_version", "archived_at", "updated_at")
    list_filter = ("is_active", "locale", "archived_at", "created_at")
    search_fields = ("name", "description", "business__name", "business__slug")
    raw_id_fields = ("business", "current_version", "created_by", "updated_by")
    inlines = (LetterheadVersionInline,)


@admin.register(LetterheadVersion)
class LetterheadVersionAdmin(UUIDAdminMixin, admin.ModelAdmin):
    list_display = ("profile", "version", "status", "paper_size", "orientation", "page_mode", "page_count", "created_at")
    list_filter = ("status", "paper_size", "orientation", "page_mode", "created_at")
    search_fields = ("profile__name", "profile__business__name", "original_filename", "checksum")
    raw_id_fields = ("profile", "created_by")


@admin.register(LetterheadDefault)
class LetterheadDefaultAdmin(UUIDAdminMixin, admin.ModelAdmin):
    list_display = ("business", "definition", "profile", "updated_at")
    list_filter = ("definition", "created_at")
    search_fields = ("business__name", "business__slug", "definition__code", "definition__name", "profile__name")
    raw_id_fields = ("business", "definition", "profile", "created_by", "updated_by")


@admin.register(DocumentOutputPreference)
class DocumentOutputPreferenceAdmin(UUIDAdminMixin, admin.ModelAdmin):
    list_display = ("document", "paper_layout", "letterhead_selection", "letterhead_profile", "letterhead_version", "verification_footer", "paper_size", "orientation", "locked_at")
    list_filter = ("paper_layout", "letterhead_selection", "verification_footer", "paper_size", "orientation", "locked_at")
    search_fields = ("document__document_number", "document__title", "letterhead_profile__name")
    raw_id_fields = ("document", "letterhead_profile", "letterhead_version", "created_by", "updated_by")

class DocumentSequenceInline(admin.TabularInline):
    model = DocumentSequence
    extra = 0
    raw_id_fields = ("definition",)
    readonly_fields = ("id", "created_at", "updated_at")
    show_change_link = True


class DocumentAttachmentInline(admin.TabularInline):
    model = DocumentAttachment
    extra = 0
    raw_id_fields = ("created_by",)
    readonly_fields = ("id", "created_at", "updated_at")
    show_change_link = True


class DocumentArtifactInline(admin.TabularInline):
    model = DocumentArtifact
    extra = 0
    raw_id_fields = ("created_by",)
    readonly_fields = ("id", "created_at", "updated_at")
    show_change_link = True


class DocumentStatusHistoryInline(admin.TabularInline):
    model = DocumentStatusHistory
    extra = 0
    raw_id_fields = ("changed_by",)
    readonly_fields = ("id", "created_at", "updated_at")
    show_change_link = True


@admin.action(description="Activate selected businesses")
def activate_businesses(modeladmin, request, queryset):
    queryset.update(is_active=True)


@admin.action(description="Deactivate selected businesses")
def deactivate_businesses(modeladmin, request, queryset):
    queryset.update(is_active=False)


@admin.register(BusinessAccount)
class BusinessAccountAdmin(UUIDAdminMixin, admin.ModelAdmin):
    list_display = ("name", "slug", "owner", "default_currency", "timezone", "is_active", "updated_at")
    list_filter = ("is_active", "default_currency", "timezone", "created_at")
    search_fields = ("name", "slug", "legal_name", "vat_number", "commercial_registration_number", "owner__username", "owner__email")
    raw_id_fields = ("owner",)
    inlines = (DocumentSequenceInline,)
    ordering = ("name",)
    actions = (activate_businesses, deactivate_businesses)


@admin.action(description="Enable selected document definitions")
def enable_definitions(modeladmin, request, queryset):
    queryset.update(is_enabled=True)


@admin.action(description="Disable selected document definitions")
def disable_definitions(modeladmin, request, queryset):
    queryset.update(is_enabled=False)


@admin.register(DocumentDefinition)
class DocumentDefinitionAdmin(UUIDAdminMixin, admin.ModelAdmin):
    list_display = ("code", "name", "category", "schema_version", "module_path", "is_enabled")
    list_filter = ("is_enabled", "category", "schema_version", "created_at")
    search_fields = ("code", "name", "description", "module_path", "category")
    ordering = ("name",)
    actions = (enable_definitions, disable_definitions)


@admin.action(description="Activate selected sequences")
def activate_sequences(modeladmin, request, queryset):
    queryset.update(is_active=True)


@admin.action(description="Deactivate selected sequences")
def deactivate_sequences(modeladmin, request, queryset):
    queryset.update(is_active=False)


@admin.register(DocumentSequence)
class DocumentSequenceAdmin(UUIDAdminMixin, admin.ModelAdmin):
    list_display = ("business", "definition", "prefix", "last_number", "current_year", "reset_yearly", "is_active")
    list_filter = ("reset_yearly", "is_active", "current_year", "created_at")
    search_fields = ("business__name", "business__slug", "definition__code", "definition__name", "prefix", "suffix")
    raw_id_fields = ("business", "definition")
    ordering = ("business__name", "definition__name")
    actions = (activate_sequences, deactivate_sequences)


@admin.action(description="Lock selected documents")
def lock_documents(modeladmin, request, queryset):
    queryset.update(is_locked=True)


@admin.action(description="Unlock selected documents")
def unlock_documents(modeladmin, request, queryset):
    queryset.update(is_locked=False)


@admin.action(description="Archive selected documents")
def archive_documents(modeladmin, request, queryset):
    queryset.filter(archived_at__isnull=True).update(archived_at=timezone.now())


@admin.register(Document)
class DocumentAdmin(UUIDAdminMixin, admin.ModelAdmin):
    list_display = (
        "document_number",
        "title",
        "definition",
        "business",
        "created_by",
        "status",
        "document_mode",
        "currency",
        "total_amount",
        "outstanding_amount",
        "is_locked",
        "created_at",
    )
    list_filter = ("status", "document_mode", "definition", "currency", "is_locked", "issue_date", "due_date", "created_at")
    search_fields = (
        "document_number",
        "verification_code",
        "title",
        "business__name",
        "business__slug",
        "created_by__username",
        "created_by__email",
        "definition__code",
        "seller_party__name",
        "buyer_party__name",
    )
    raw_id_fields = (
        "business",
        "created_by",
        "definition",
        "template_version",
        "seller_party",
        "buyer_party",
        "current_artifact",
    )
    readonly_fields = UUIDAdminMixin.readonly_fields + (
        "verification_code",
        "issued_at",
        "finalized_at",
        "cancelled_at",
        "voided_at",
        "archived_at",
    )
    inlines = (DocumentAttachmentInline, DocumentArtifactInline, DocumentStatusHistoryInline)
    actions = (lock_documents, unlock_documents, archive_documents)
    date_hierarchy = "created_at"


@admin.register(DocumentAttachment)
class DocumentAttachmentAdmin(UUIDAdminMixin, admin.ModelAdmin):
    list_display = ("original_filename", "document", "label", "mime_type", "size_bytes", "is_public_verification_visible", "recipient_download_enabled", "created_at")
    list_filter = ("mime_type", "is_public_verification_visible", "recipient_download_enabled", "created_at")
    search_fields = ("original_filename", "label", "mime_type", "checksum", "document__document_number", "created_by__username", "created_by__email")
    raw_id_fields = ("document", "created_by")


@admin.register(DocumentUploadPolicy)
class DocumentUploadPolicyAdmin(UUIDAdminMixin, admin.ModelAdmin):
    list_display = ("name", "is_active", "max_files_per_upload", "max_file_size_mb", "compress_images", "updated_at")
    list_filter = ("is_active", "compress_images", "created_at")
    search_fields = ("name", "allowed_extensions")
    ordering = ("-is_active", "-updated_at")


@admin.register(DocumentArtifact)
class DocumentArtifactAdmin(UUIDAdminMixin, admin.ModelAdmin):
    list_display = ("document", "kind", "version", "mime_type", "size_bytes", "created_by", "created_at")
    list_filter = ("kind", "mime_type", "created_at")
    search_fields = ("document__document_number", "document__title", "checksum", "mime_type", "created_by__username", "created_by__email")
    raw_id_fields = ("document", "created_by")


@admin.register(DocumentGenerationRun)
class DocumentGenerationRunAdmin(UUIDAdminMixin, admin.ModelAdmin):
    list_display = ("document", "requested_format", "status", "orchestrator", "generator_version", "duration_ms", "started_at", "finished_at")
    list_filter = ("status", "requested_format", "orchestrator", "renderer_contract_version", "generator_version", "started_at", "finished_at", "created_at")
    search_fields = ("document__document_number", "document__title", "generator_version", "orchestrator", "renderer_contract_version", "engine_job__id", "checksum", "error_code", "error_message")
    raw_id_fields = ("document", "artifact", "engine_job", "created_by")
    readonly_fields = UUIDAdminMixin.readonly_fields + ("started_at", "generated_at", "finished_at")


@admin.register(DocumentRelation)
class DocumentRelationAdmin(UUIDAdminMixin, admin.ModelAdmin):
    list_display = ("from_document", "relation_type", "to_document", "created_by", "created_at")
    list_filter = ("relation_type", "created_at")
    search_fields = ("from_document__document_number", "to_document__document_number", "notes", "created_by__username", "created_by__email")
    raw_id_fields = ("from_document", "to_document", "created_by")


@admin.register(DocumentMoneyEntry)
class DocumentMoneyEntryAdmin(UUIDAdminMixin, admin.ModelAdmin):
    list_display = ("document", "business", "entry_type", "direction", "status", "amount", "currency", "entry_date", "posted_at")
    list_filter = ("entry_type", "direction", "status", "currency", "entry_date", "posted_at", "voided_at", "created_at")
    search_fields = ("document__document_number", "business__name", "reference", "payment_method", "notes", "created_by__username", "created_by__email")
    raw_id_fields = ("business", "document", "related_document", "created_by")
    date_hierarchy = "created_at"


@admin.register(DocumentStatusHistory)
class DocumentStatusHistoryAdmin(UUIDAdminMixin, admin.ModelAdmin):
    list_display = ("document", "from_status", "to_status", "changed_by", "created_at")
    list_filter = ("from_status", "to_status", "created_at")
    search_fields = ("document__document_number", "document__title", "changed_by__username", "changed_by__email", "reason")
    raw_id_fields = ("document", "changed_by")
    date_hierarchy = "created_at"
