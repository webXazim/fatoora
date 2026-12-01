from django.contrib import admin

from .models import Template, TemplateVersion


class TemplateVersionInline(admin.TabularInline):
    model = TemplateVersion
    extra = 0
    raw_id_fields = ("created_by",)
    readonly_fields = ("id", "created_at", "updated_at")
    show_change_link = True


@admin.action(description="Activate selected templates")
def activate_templates(modeladmin, request, queryset):
    queryset.update(is_active=True)


@admin.action(description="Deactivate selected templates")
def deactivate_templates(modeladmin, request, queryset):
    queryset.update(is_active=False)


@admin.register(Template)
class TemplateAdmin(admin.ModelAdmin):
    list_display = ("name", "definition", "locale", "renderer", "is_active", "updated_at")
    list_filter = ("renderer", "locale", "is_active", "created_at")
    search_fields = ("name", "description", "definition__code", "definition__name")
    raw_id_fields = ("definition",)
    readonly_fields = ("id", "created_at", "updated_at")
    inlines = (TemplateVersionInline,)
    ordering = ("definition__code", "locale", "name")
    actions = (activate_templates, deactivate_templates)


@admin.action(description="Publish selected template versions")
def publish_template_versions(modeladmin, request, queryset):
    for version in queryset.select_related("template"):
        TemplateVersion.objects.filter(template=version.template).exclude(pk=version.pk).update(is_published=False)
        version.is_published = True
        version.save(update_fields=("is_published", "updated_at"))


@admin.action(description="Unpublish selected template versions")
def unpublish_template_versions(modeladmin, request, queryset):
    queryset.update(is_published=False)


@admin.register(TemplateVersion)
class TemplateVersionAdmin(admin.ModelAdmin):
    list_display = ("template", "version", "schema_version", "is_published", "created_by", "created_at")
    list_filter = ("is_published", "schema_version", "created_at")
    search_fields = ("template__name", "template__definition__code", "checksum", "changelog")
    raw_id_fields = ("template", "created_by")
    readonly_fields = ("id", "created_at", "updated_at")
    ordering = ("-created_at",)
    actions = (publish_template_versions, unpublish_template_versions)
