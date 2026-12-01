from __future__ import annotations

from decimal import Decimal
from uuid import UUID

from django.contrib import admin, messages
from django.core.exceptions import ValidationError
from django.db import transaction

from .payment_billing import update_billing_profile_admin

from .admin_control import (
    admin_activate_subscription_product,
    admin_assign_product_to_business,
    admin_remove_business_assignment,
    append_billing_audit_event,
    cancel_scheduled_subscription_product_removal,
    cancel_scheduled_subscription_cancellation,
    create_account_subscription,
    reactivate_account_subscription,
    schedule_account_subscription_cancellation,
    schedule_subscription_product_removal,
    suspend_account_subscription,
)
from .admin_forms import (
    BillingAccountSubscriptionCreateAdminForm,
    BillingAdminActionForm,
    BillingBusinessProductAssignmentCreateAdminForm,
    BillingOperatingPlanAdminForm,
    BillingPlanProductAdminForm,
    BillingProfileAdminForm,
    BillingProductAdminForm,
    BillingProductPriceAdminForm,
    BillingSubscriptionProductCreateAdminForm,
    BillingStorageAddonOfferAdminForm,
)
from .models import (
    BillingAccount,
    BillingAccountSubscription,
    BillingAuditEvent,
    BillingBusinessProductAssignment,
    BillingCredit,
    BillingInvoice,
    BillingInvoiceLine,
    BillingIntervalOption,
    BillingModeCard,
    BillingOperatingPlan,
    BillingPageContent,
    BillingPlan,
    BillingPlanFeature,
    BillingPlanPrice,
    BillingPlanProduct,
    BillingPayment,
    BillingPaymentCheckout,
    BillingPaymentMethodReference,
    BillingProfile,
    BillingRefund,
    BillingProviderCustomer,
    BillingProviderWebhookEvent,
    BillingPolicyNote,
    BillingProduct,
    BillingProductPrice,
    BillingSection,
    BillingSubscription,
    BillingSubscriptionProduct,
    BillingStorageAddon,
    BillingStorageAddonOffer,
    BillingStorageAdjustment,
    BillingStorageEntitlement,
    BillingStorageUsageSnapshot,
)


def _request_id(request) -> str:
    return str(request.headers.get("X-Request-ID") or request.META.get("HTTP_X_REQUEST_ID") or "").strip()[:160]


def _validation_text(exc: ValidationError) -> str:
    if hasattr(exc, "message_dict"):
        parts = []
        for field, values in exc.message_dict.items():
            parts.append(f"{field}: {'; '.join(str(value) for value in values)}")
        return " | ".join(parts)
    return "; ".join(str(message) for message in exc.messages)


def _jsonable(value):
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, UUID):
        return str(value)
    if isinstance(value, dict):
        return {str(key): _jsonable(item) for key, item in value.items()}
    if isinstance(value, (list, tuple, set)):
        return [_jsonable(item) for item in value]
    if hasattr(value, "isoformat"):
        return value.isoformat()
    return str(value)


def _snapshot(obj, fields) -> dict:
    data = {}
    for name in fields:
        field = obj._meta.get_field(name)
        value = getattr(obj, field.attname if field.is_relation else name)
        data[name] = _jsonable(value)
    return data


class BillingIntervalOptionInline(admin.TabularInline):
    model = BillingIntervalOption
    extra = 0
    fields = ("key", "label", "detail", "display_order", "is_active")


class BillingModeCardInline(admin.TabularInline):
    model = BillingModeCard
    extra = 0
    fields = ("family", "title", "description", "display_order", "is_active")


class BillingSectionInline(admin.TabularInline):
    model = BillingSection
    extra = 0
    fields = ("family", "title", "subtitle", "display_order", "is_active")


class BillingPolicyNoteInline(admin.TabularInline):
    model = BillingPolicyNote
    extra = 0
    fields = ("family", "title", "description", "display_order", "is_active")


@admin.register(BillingPageContent)
class BillingPageContentAdmin(admin.ModelAdmin):
    """Presentation copy only; this CMS never grants product access."""

    list_display = ("site_key", "title", "is_active", "updated_at")
    list_filter = ("is_active",)
    search_fields = ("site_key", "title", "subtitle")
    fieldsets = (
        ("Hero", {"fields": ("site_key", "is_active", "hero_badge", "title", "subtitle")}),
        ("Advanced", {"fields": ("metadata",), "classes": ("collapse",)}),
    )
    inlines = [BillingIntervalOptionInline, BillingModeCardInline, BillingSectionInline, BillingPolicyNoteInline]


class _LegacyReadOnlyAdmin(admin.ModelAdmin):
    """Retained bridge records are evidence, not a second writable commercial authority."""

    actions = None

    def get_readonly_fields(self, request, obj=None):
        return tuple(field.name for field in self.model._meta.fields)

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(BillingPlan)
class BillingPlanAdmin(_LegacyReadOnlyAdmin):
    list_display = (
        "name",
        "family",
        "is_active",
        "grants_general_documents",
        "grants_zatca_compliance",
        "max_workspaces",
        "updated_at",
    )
    list_filter = ("family", "is_active", "grants_general_documents", "grants_zatca_compliance")
    search_fields = ("name", "slug", "description")


@admin.register(BillingSubscription)
class BillingSubscriptionAdmin(_LegacyReadOnlyAdmin):
    list_display = (
        "user",
        "business",
        "general_plan",
        "zatca_plan",
        "status",
        "general_access_active",
        "zatca_access_active",
        "billing_interval",
        "current_period_end",
        "updated_at",
    )
    list_filter = ("status", "billing_interval", "general_access_active", "zatca_access_active")
    search_fields = ("user__username", "user__email", "business__name", "business__slug")


class _ReasonedCatalogAdminMixin:
    """Global catalog changes are audited and retained rather than raw-deleted."""

    audit_action_prefix = "catalog.updated"
    audit_fields: tuple[str, ...] = ()

    def has_delete_permission(self, request, obj=None):
        return False

    def save_model(self, request, obj, form, change):
        reason = str(form.cleaned_data.get("admin_reason") or "").strip()
        with transaction.atomic():
            old_state = {}
            if change:
                previous = self.model.objects.select_for_update().get(pk=obj.pk)
                old_state = _snapshot(previous, self.audit_fields)
            super().save_model(request, obj, form, change)
            product = None
            if isinstance(obj, BillingProduct):
                product = obj
            elif isinstance(obj, BillingPlanProduct):
                product = obj.product
            elif isinstance(obj, BillingProductPrice):
                product = obj.plan_product.product
            append_billing_audit_event(
                billing_account=None,
                actor=request.user,
                action=f"{self.audit_action_prefix}.{'updated' if change else 'created'}",
                reason=reason,
                old_state=old_state,
                new_state=_snapshot(obj, self.audit_fields),
                product=product,
                request_id=_request_id(request),
                metadata={"admin_model": obj._meta.label_lower},
            )


@admin.register(BillingProduct)
class BillingProductAdmin(_ReasonedCatalogAdminMixin, admin.ModelAdmin):
    form = BillingProductAdminForm
    audit_action_prefix = "catalog.product"
    audit_fields = (
        "code",
        "name",
        "description",
        "setup_strategy",
        "is_active",
        "is_sellable",
        "storage_contribution_enabled",
        "display_order",
        "metadata",
    )
    list_display = ("name", "code", "setup_strategy", "is_active", "is_sellable", "display_order")
    list_filter = ("setup_strategy", "is_active", "is_sellable", "storage_contribution_enabled")
    search_fields = ("name", "code", "description")
    prepopulated_fields = {"code": ("name",)}
    ordering = ("display_order", "name")
    fieldsets = (
        ("Product", {"fields": ("name", "code", "description", "setup_strategy", "display_order")}),
        ("Availability", {"fields": ("is_active", "is_sellable", "storage_contribution_enabled")}),
        ("Audit", {"fields": ("admin_reason",)}),
        ("Advanced", {"fields": ("metadata",), "classes": ("collapse",)}),
    )


@admin.register(BillingOperatingPlan)
class BillingOperatingPlanAdmin(_ReasonedCatalogAdminMixin, admin.ModelAdmin):
    form = BillingOperatingPlanAdminForm
    audit_action_prefix = "catalog.plan"
    audit_fields = (
        "code",
        "name",
        "badge",
        "description",
        "business_limit",
        "business_limit_label",
        "storage_contribution_bytes",
        "unlimited_internal_users",
        "support_level",
        "default_currency",
        "display_order",
        "is_active",
        "metadata",
    )
    list_display = (
        "name",
        "code",
        "business_limit_label",
        "storage_contribution_bytes",
        "unlimited_internal_users",
        "is_active",
        "display_order",
    )
    list_filter = ("is_active", "unlimited_internal_users")
    search_fields = ("name", "code", "description", "badge", "support_level")
    prepopulated_fields = {"code": ("name",)}
    ordering = ("display_order", "name")
    fieldsets = (
        ("Plan", {"fields": ("name", "code", "badge", "description", "display_order", "is_active")}),
        ("Capacity", {"fields": ("business_limit", "business_limit_label", "storage_contribution_bytes", "unlimited_internal_users", "support_level")}),
        ("Commercial defaults", {"fields": ("default_currency",)}),
        ("Audit", {"fields": ("admin_reason",)}),
        ("Advanced", {"fields": ("metadata",), "classes": ("collapse",)}),
    )


@admin.register(BillingPlanProduct)
class BillingPlanProductAdmin(_ReasonedCatalogAdminMixin, admin.ModelAdmin):
    form = BillingPlanProductAdminForm
    audit_action_prefix = "catalog.plan_product"
    audit_fields = ("plan", "product", "is_available", "display_order", "metadata")
    list_display = ("plan", "product", "is_available", "display_order", "updated_at")
    list_filter = ("plan", "product", "is_available")
    search_fields = ("plan__name", "plan__code", "product__name", "product__code")
    autocomplete_fields = ("plan", "product")
    readonly_fields = ("created_at", "updated_at")
    fieldsets = (
        ("Availability", {"fields": ("plan", "product", "is_available", "display_order")}),
        ("Audit", {"fields": ("admin_reason",)}),
        ("Advanced", {"fields": ("metadata", "created_at", "updated_at"), "classes": ("collapse",)}),
    )


@admin.register(BillingProductPrice)
class BillingProductPriceAdmin(_ReasonedCatalogAdminMixin, admin.ModelAdmin):
    form = BillingProductPriceAdminForm
    audit_action_prefix = "catalog.price"
    audit_fields = (
        "plan_product",
        "interval",
        "currency",
        "amount_ex_vat",
        "effective_from",
        "effective_until",
        "is_active",
        "metadata",
    )
    list_display = ("plan_product", "interval", "currency", "amount_ex_vat", "effective_from", "effective_until", "is_active")
    list_filter = ("interval", "currency", "is_active", "plan_product__plan", "plan_product__product")
    search_fields = ("plan_product__plan__name", "plan_product__product__name", "plan_product__product__code")
    autocomplete_fields = ("plan_product",)
    date_hierarchy = "effective_from"
    readonly_fields = ("created_at", "updated_at")
    fieldsets = (
        ("Price", {"fields": ("plan_product", "interval", "currency", "amount_ex_vat", "effective_from", "effective_until", "is_active")}),
        ("Audit", {"fields": ("admin_reason",)}),
        ("Advanced", {"fields": ("metadata", "created_at", "updated_at"), "classes": ("collapse",)}),
    )


@admin.register(BillingAccount)
class BillingAccountAdmin(admin.ModelAdmin):
    """Commercial account shell; lifecycle status is never raw-edited from Admin."""

    list_display = ("owner", "status", "default_currency", "timezone", "updated_at")
    list_filter = ("status", "default_currency")
    search_fields = ("owner__username", "owner__email")
    readonly_fields = ("owner", "status", "default_currency", "timezone", "metadata", "created_at", "updated_at")
    fields = ("owner", "status", "default_currency", "timezone", "metadata", "created_at", "updated_at")
    actions = None

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


class _ReasonedLifecycleAdminMixin:
    action_form = BillingAdminActionForm

    def has_delete_permission(self, request, obj=None):
        return False

    def _reason(self, request) -> str | None:
        reason = str(request.POST.get("reason") or "").strip()
        if not reason:
            self.message_user(request, "A reason is required for Billing lifecycle actions.", level=messages.ERROR)
            return None
        return reason

    def _run_action(self, request, queryset, callback, success_label: str):
        reason = self._reason(request)
        if reason is None:
            return
        try:
            with transaction.atomic():
                count = 0
                for row in queryset.select_for_update().order_by("pk"):
                    callback(row, reason)
                    count += 1
        except ValidationError as exc:
            self.message_user(request, _validation_text(exc), level=messages.ERROR)
            return
        self.message_user(request, f"{success_label}: {count}", level=messages.SUCCESS)


@admin.register(BillingAccountSubscription)
class BillingAccountSubscriptionAdmin(_ReasonedLifecycleAdminMixin, admin.ModelAdmin):
    """Controlled subscription lifecycle; status/revision fields are evidence, never raw inputs."""

    list_display = ("billing_account", "plan", "status", "billing_interval", "current_period_end", "revision", "updated_at")
    list_filter = ("status", "billing_interval", "plan", "provider")
    search_fields = ("billing_account__owner__username", "billing_account__owner__email", "provider_subscription_id")
    autocomplete_fields = ("billing_account", "plan")
    actions = (
        "suspend_selected",
        "reactivate_selected",
        "schedule_cancellation_selected",
        "cancel_scheduled_cancellation_selected",
    )

    def get_form(self, request, obj=None, **kwargs):
        if obj is None:
            kwargs["form"] = BillingAccountSubscriptionCreateAdminForm
        return super().get_form(request, obj, **kwargs)

    def get_fieldsets(self, request, obj=None):
        if obj is None:
            return (
                ("Subscription", {"fields": ("billing_account", "plan", "billing_interval")}),
                ("Period", {"fields": ("current_period_start", "current_period_end")}),
                ("Audit", {"fields": ("admin_reason",)}),
            )
        return (
            ("Subscription", {"fields": ("billing_account", "plan", "status", "billing_interval", "revision")}),
            ("Period", {"fields": ("current_period_start", "current_period_end", "trial_end", "grace_until")}),
            ("Cancellation", {"fields": ("cancel_at_period_end", "cancellation_effective_at")}),
            ("Provider", {"fields": ("provider", "provider_subscription_id")}),
            ("Evidence", {"fields": ("metadata", "created_at", "updated_at"), "classes": ("collapse",)}),
        )

    def get_readonly_fields(self, request, obj=None):
        if obj is None:
            return ()
        return (
            "billing_account",
            "plan",
            "status",
            "billing_interval",
            "current_period_start",
            "current_period_end",
            "trial_end",
            "grace_until",
            "cancel_at_period_end",
            "cancellation_effective_at",
            "provider",
            "provider_subscription_id",
            "revision",
            "metadata",
            "created_at",
            "updated_at",
        )

    def save_model(self, request, obj, form, change):
        if change:
            raise ValidationError("Subscription fields are read-only; use controlled Billing actions.")
        created = create_account_subscription(
            billing_account=form.cleaned_data["billing_account"],
            plan=form.cleaned_data["plan"],
            billing_interval=form.cleaned_data["billing_interval"],
            current_period_start=form.cleaned_data["current_period_start"],
            current_period_end=form.cleaned_data.get("current_period_end"),
            actor=request.user,
            reason=form.cleaned_data["admin_reason"],
            request_id=_request_id(request),
        )
        obj.__dict__.update(created.__dict__)
        obj._state = created._state

    @admin.action(description="Suspend selected subscriptions")
    def suspend_selected(self, request, queryset):
        self._run_action(
            request,
            queryset,
            lambda row, reason: suspend_account_subscription(
                subscription=row,
                actor=request.user,
                reason=reason,
                request_id=_request_id(request),
            ),
            "Subscriptions suspended",
        )

    @admin.action(description="Reactivate selected suspended subscriptions")
    def reactivate_selected(self, request, queryset):
        self._run_action(
            request,
            queryset,
            lambda row, reason: reactivate_account_subscription(
                subscription=row,
                actor=request.user,
                reason=reason,
                request_id=_request_id(request),
            ),
            "Subscriptions reactivated",
        )

    @admin.action(description="Schedule cancellation at current period end")
    def schedule_cancellation_selected(self, request, queryset):
        self._run_action(
            request,
            queryset,
            lambda row, reason: schedule_account_subscription_cancellation(
                subscription=row,
                actor=request.user,
                reason=reason,
                request_id=_request_id(request),
            ),
            "Cancellations scheduled",
        )

    @admin.action(description="Cancel selected scheduled cancellations")
    def cancel_scheduled_cancellation_selected(self, request, queryset):
        self._run_action(
            request,
            queryset,
            lambda row, reason: cancel_scheduled_subscription_cancellation(
                subscription=row,
                actor=request.user,
                reason=reason,
                request_id=_request_id(request),
            ),
            "Scheduled cancellations removed",
        )


@admin.register(BillingSubscriptionProduct)
class BillingSubscriptionProductAdmin(_ReasonedLifecycleAdminMixin, admin.ModelAdmin):
    """Products are added/reactivated/removed only through locked domain services."""

    list_display = ("subscription", "product", "status", "storage_contribution_bytes", "revision", "removal_effective_at", "updated_at")
    list_filter = ("status", "product", "subscription__plan")
    search_fields = (
        "subscription__billing_account__owner__username",
        "subscription__billing_account__owner__email",
        "product__name",
        "product__code",
    )
    autocomplete_fields = ("subscription", "product")
    actions = ("schedule_removal_selected", "cancel_scheduled_removal_selected", "reactivate_selected")

    def get_form(self, request, obj=None, **kwargs):
        if obj is None:
            kwargs["form"] = BillingSubscriptionProductCreateAdminForm
        return super().get_form(request, obj, **kwargs)

    def get_fieldsets(self, request, obj=None):
        if obj is None:
            return (
                ("Product subscription", {"fields": ("subscription", "product")}),
                ("Audit", {"fields": ("admin_reason",)}),
            )
        return (
            ("Product subscription", {"fields": ("subscription", "product", "status", "revision")}),
            ("Lifecycle", {"fields": ("activated_at", "removal_effective_at", "storage_contribution_bytes")}),
            ("Evidence", {"fields": ("metadata", "created_at", "updated_at"), "classes": ("collapse",)}),
        )

    def get_readonly_fields(self, request, obj=None):
        if obj is None:
            return ()
        return (
            "subscription",
            "product",
            "status",
            "activated_at",
            "removal_effective_at",
            "storage_contribution_bytes",
            "revision",
            "metadata",
            "created_at",
            "updated_at",
        )

    def save_model(self, request, obj, form, change):
        if change:
            raise ValidationError("Subscription-product fields are read-only; use controlled Billing actions.")
        created = admin_activate_subscription_product(
            subscription=form.cleaned_data["subscription"],
            product=form.cleaned_data["product"],
            actor=request.user,
            reason=form.cleaned_data["admin_reason"],
            request_id=_request_id(request),
        )
        obj.__dict__.update(created.__dict__)
        obj._state = created._state

    @admin.action(description="Schedule selected products for removal at period end")
    def schedule_removal_selected(self, request, queryset):
        self._run_action(
            request,
            queryset,
            lambda row, reason: schedule_subscription_product_removal(
                row=row,
                actor=request.user,
                reason=reason,
                request_id=_request_id(request),
            ),
            "Product removals scheduled",
        )

    @admin.action(description="Cancel selected scheduled product removals")
    def cancel_scheduled_removal_selected(self, request, queryset):
        self._run_action(
            request,
            queryset,
            lambda row, reason: cancel_scheduled_subscription_product_removal(
                row=row,
                actor=request.user,
                reason=reason,
                request_id=_request_id(request),
            ),
            "Scheduled product removals cancelled",
        )

    @admin.action(description="Reactivate selected inactive/suspended products")
    def reactivate_selected(self, request, queryset):
        self._run_action(
            request,
            queryset,
            lambda row, reason: admin_activate_subscription_product(
                subscription=row.subscription,
                product=row.product,
                actor=request.user,
                reason=reason,
                request_id=_request_id(request),
            ),
            "Products reactivated",
        )


@admin.register(BillingBusinessProductAssignment)
class BillingBusinessProductAssignmentAdmin(_ReasonedLifecycleAdminMixin, admin.ModelAdmin):
    """Business assignments are capacity-checked by the domain service; raw editing is disabled."""

    list_display = ("business", "subscription_product", "status", "revision", "assigned_at", "updated_at")
    list_filter = ("status", "subscription_product__product", "subscription_product__subscription__plan")
    search_fields = (
        "business__name",
        "business__slug",
        "subscription_product__product__name",
        "subscription_product__subscription__billing_account__owner__email",
    )
    autocomplete_fields = ("business", "subscription_product")
    actions = ("remove_selected", "reactivate_selected")

    def get_form(self, request, obj=None, **kwargs):
        if obj is None:
            kwargs["form"] = BillingBusinessProductAssignmentCreateAdminForm
        return super().get_form(request, obj, **kwargs)

    def get_fieldsets(self, request, obj=None):
        if obj is None:
            return (
                ("Business assignment", {"fields": ("subscription_product", "business")}),
                ("Audit", {"fields": ("admin_reason",)}),
            )
        return (
            ("Business assignment", {"fields": ("subscription_product", "business", "status", "revision")}),
            ("Lifecycle", {"fields": ("assigned_at", "removal_effective_at")}),
            ("Evidence", {"fields": ("metadata", "created_at", "updated_at"), "classes": ("collapse",)}),
        )

    def get_readonly_fields(self, request, obj=None):
        if obj is None:
            return ()
        return (
            "subscription_product",
            "business",
            "status",
            "assigned_at",
            "removal_effective_at",
            "revision",
            "metadata",
            "created_at",
            "updated_at",
        )

    def save_model(self, request, obj, form, change):
        if change:
            raise ValidationError("Business-assignment fields are read-only; use controlled Billing actions.")
        created = admin_assign_product_to_business(
            subscription_product=form.cleaned_data["subscription_product"],
            business=form.cleaned_data["business"],
            actor=request.user,
            reason=form.cleaned_data["admin_reason"],
            request_id=_request_id(request),
        )
        obj.__dict__.update(created.__dict__)
        obj._state = created._state

    @admin.action(description="Remove selected business assignments now")
    def remove_selected(self, request, queryset):
        self._run_action(
            request,
            queryset,
            lambda row, reason: admin_remove_business_assignment(
                assignment=row,
                actor=request.user,
                reason=reason,
                request_id=_request_id(request),
            ),
            "Business assignments removed",
        )

    @admin.action(description="Reactivate selected inactive business assignments")
    def reactivate_selected(self, request, queryset):
        self._run_action(
            request,
            queryset,
            lambda row, reason: admin_assign_product_to_business(
                subscription_product=row.subscription_product,
                business=row.business,
                actor=request.user,
                reason=reason,
                request_id=_request_id(request),
            ),
            "Business assignments reactivated",
        )


@admin.register(BillingAuditEvent)
class BillingAuditEventAdmin(admin.ModelAdmin):
    """Immutable control-plane evidence; Django Admin is inspection-only."""

    list_display = ("created_at", "action", "billing_account", "business", "product", "actor", "source", "request_id")
    list_filter = ("source", "action", "product", "created_at")
    search_fields = (
        "action",
        "reason",
        "request_id",
        "billing_account__owner__email",
        "business__name",
        "product__name",
        "product__code",
        "actor__email",
    )
    date_hierarchy = "created_at"
    readonly_fields = tuple(field.name for field in BillingAuditEvent._meta.fields)
    fields = readonly_fields
    actions = None

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(BillingProfile)
class BillingProfileAdmin(admin.ModelAdmin):
    """Legal invoice identity can be corrected, but only through an audited domain service."""

    form = BillingProfileAdminForm
    list_display = ("billing_account", "legal_name", "vat_number", "billing_email", "country", "revision", "updated_at")
    search_fields = ("billing_account__owner__email", "legal_name", "vat_number", "billing_email")
    list_filter = ("country",)

    def has_delete_permission(self, request, obj=None):
        return False

    def get_readonly_fields(self, request, obj=None):
        if obj is None:
            return ()
        return ("billing_account", "revision", "metadata", "created_at", "updated_at")

    def get_fieldsets(self, request, obj=None):
        base = (
            ("Billing identity", {"fields": ("billing_account", "legal_name", "vat_number", "billing_email", "country", "address", "city", "postal_code")}),
            ("Audit", {"fields": ("admin_reason",)}),
        )
        if obj is None:
            return base
        return base + (("Evidence", {"fields": ("revision", "metadata", "created_at", "updated_at"), "classes": ("collapse",)}),)

    def save_model(self, request, obj, form, change):
        expected_revision = 0
        if change:
            expected_revision = int(BillingProfile.objects.only("revision").get(pk=obj.pk).revision)
        data = {
            "legal_name": form.cleaned_data["legal_name"],
            "vat_number": form.cleaned_data.get("vat_number", ""),
            "billing_email": form.cleaned_data["billing_email"],
            "country": form.cleaned_data["country"],
            "address": form.cleaned_data["address"],
            "city": form.cleaned_data["city"],
            "postal_code": form.cleaned_data.get("postal_code", ""),
        }
        saved = update_billing_profile_admin(
            billing_account=form.cleaned_data["billing_account"] if not change else obj.billing_account,
            actor=request.user,
            data=data,
            expected_revision=expected_revision,
            reason=form.cleaned_data["admin_reason"],
            request_id=_request_id(request),
        )
        obj.__dict__.update(saved.__dict__)
        obj._state = saved._state


class _ProviderPaymentEvidenceAdmin(admin.ModelAdmin):
    """Provider identities/method references are populated by provider lifecycle services only."""

    actions = None

    def get_readonly_fields(self, request, obj=None):
        return tuple(field.name for field in self.model._meta.fields)

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(BillingProviderCustomer)
class BillingProviderCustomerAdmin(_ProviderPaymentEvidenceAdmin):
    list_display = ("billing_account", "provider", "provider_customer_id", "status", "updated_at")
    list_filter = ("provider", "status")
    search_fields = ("billing_account__owner__email", "provider_customer_id")


@admin.register(BillingPaymentMethodReference)
class BillingPaymentMethodReferenceAdmin(_ProviderPaymentEvidenceAdmin):
    list_display = ("provider_customer", "method_type", "brand", "last_four", "status", "is_default", "updated_at")
    list_filter = ("method_type", "status", "brand", "is_default")
    search_fields = ("provider_customer__billing_account__owner__email", "provider_method_id", "last_four", "display_label")


@admin.register(BillingStorageAddonOffer)
class BillingStorageAddonOfferAdmin(_ReasonedCatalogAdminMixin, admin.ModelAdmin):
    form = BillingStorageAddonOfferAdminForm
    audit_action_prefix = "catalog.storage_addon_offer"
    audit_fields = ("code", "name", "capacity_bytes", "amount_ex_vat", "vat_rate", "currency", "is_active", "display_order", "metadata")
    list_display = ("name", "code", "capacity_bytes", "amount_ex_vat", "vat_rate", "currency", "is_active", "display_order")
    list_filter = ("is_active", "currency")
    search_fields = ("name", "code")
    prepopulated_fields = {"code": ("name",)}
    fieldsets = (
        ("Storage offer", {"fields": ("name", "code", "capacity_bytes", "amount_ex_vat", "vat_rate", "currency", "display_order", "is_active")}),
        ("Audit", {"fields": ("admin_reason",)}),
        ("Advanced", {"fields": ("metadata",), "classes": ("collapse",)}),
    )


class _StorageEvidenceAdmin(admin.ModelAdmin):
    """Storage entitlement/usage records are produced by controlled services, never raw Admin edits."""

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return bool(request.user.is_active and request.user.is_staff)

    def has_delete_permission(self, request, obj=None):
        return False

    def get_readonly_fields(self, request, obj=None):
        return tuple(field.name for field in self.model._meta.fields)


@admin.register(BillingStorageEntitlement)
class BillingStorageEntitlementAdmin(_StorageEvidenceAdmin):
    list_display = ("subscription", "total_bytes", "included_product_bytes", "addon_bytes", "adjustment_bytes", "calculated_at", "revision")
    search_fields = ("subscription__billing_account__owner__email", "subscription__billing_account__owner__username")


@admin.register(BillingStorageUsageSnapshot)
class BillingStorageUsageSnapshotAdmin(_StorageEvidenceAdmin):
    list_display = ("business", "product", "used_bytes", "is_complete", "source", "measured_at")
    list_filter = ("product", "is_complete", "source")
    search_fields = ("business__name", "billing_account__owner__email", "product__name")


@admin.register(BillingStorageAddon)
class BillingStorageAddonAdmin(_StorageEvidenceAdmin):
    list_display = ("subscription", "capacity_bytes", "status", "activated_at", "removal_effective_at", "revision")
    list_filter = ("status",)
    search_fields = ("subscription__billing_account__owner__email", "provider_reference")


@admin.register(BillingStorageAdjustment)
class BillingStorageAdjustmentAdmin(_StorageEvidenceAdmin):
    list_display = ("billing_account", "bytes_delta", "reason", "effective_from", "effective_until", "created_by")
    search_fields = ("billing_account__owner__email", "reason")


class BillingInvoiceLineInline(admin.TabularInline):
    model = BillingInvoiceLine
    extra = 0
    can_delete = False
    fields = ("sequence", "product_code", "product_name", "description", "quantity", "unit_amount_ex_vat", "subtotal", "vat_rate", "vat_amount", "total")
    readonly_fields = fields

    def has_add_permission(self, request, obj=None):
        return False

    def has_change_permission(self, request, obj=None):
        return False


class _BillingFinancialEvidenceAdmin(admin.ModelAdmin):
    """Issued billing evidence is lifecycle-managed by Billing services/provider events, not raw Admin edits."""
    actions = None

    def get_readonly_fields(self, request, obj=None):
        return tuple(field.name for field in self.model._meta.fields)

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(BillingInvoice)
class BillingInvoiceAdmin(_BillingFinancialEvidenceAdmin):
    list_display = ("invoice_number", "billing_account", "plan_name", "total", "currency", "status", "issued_at", "paid_at")
    list_filter = ("status", "currency", "issued_at")
    search_fields = ("invoice_number", "billing_account__owner__email", "provider_reference", "plan_name", "products_summary")
    date_hierarchy = "issued_at"
    inlines = (BillingInvoiceLineInline,)


@admin.register(BillingPayment)
class BillingPaymentAdmin(_BillingFinancialEvidenceAdmin):
    list_display = ("reference", "billing_account", "invoice", "amount", "currency", "status", "provider", "paid_at", "created_at")
    list_filter = ("status", "provider", "currency")
    search_fields = ("reference", "provider_payment_id", "billing_account__owner__email", "invoice__invoice_number")


@admin.register(BillingCredit)
class BillingCreditAdmin(_BillingFinancialEvidenceAdmin):
    list_display = ("reference", "billing_account", "invoice", "total", "currency", "status", "issued_at")
    list_filter = ("status", "currency", "issued_at")
    search_fields = ("reference", "billing_account__owner__email", "invoice__invoice_number", "reason")


@admin.register(BillingRefund)
class BillingRefundAdmin(_BillingFinancialEvidenceAdmin):
    list_display = ("reference", "billing_account", "payment", "total", "currency", "status", "provider", "refunded_at", "created_at")
    list_filter = ("status", "provider", "currency")
    search_fields = ("reference", "provider_refund_id", "billing_account__owner__email", "payment__reference", "reason")


@admin.register(BillingPaymentCheckout)
class BillingPaymentCheckoutAdmin(_BillingFinancialEvidenceAdmin):
    list_display = ("id", "billing_account", "operation", "total", "currency", "provider", "status", "expires_at", "paid_at", "applied_at")
    list_filter = ("status", "provider", "currency")
    search_fields = ("billing_account__owner__email", "provider_checkout_id", "customer_mutation__idempotency_key")
    date_hierarchy = "created_at"


@admin.register(BillingProviderWebhookEvent)
class BillingProviderWebhookEventAdmin(_BillingFinancialEvidenceAdmin):
    list_display = ("received_at", "provider", "event_type", "provider_event_id", "status", "attempt_count", "next_attempt_at")
    list_filter = ("provider", "event_type", "status")
    search_fields = ("provider_event_id", "payload_sha256", "last_error")
    date_hierarchy = "received_at"
