from django import forms
from django.contrib import admin

from .models import BusinessParty


class BusinessPartyAdminForm(forms.ModelForm):
    party_type = forms.ChoiceField(
        choices=(("customer", "Customer"), ("supplier", "Supplier")),
        widget=forms.RadioSelect,
        label="Party type",
    )

    class Meta:
        model = BusinessParty
        exclude = ("accounting_customer", "accounting_supplier", "name_ar")

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["party_type"].initial = (
            "supplier" if self.instance.pk and self.instance.accounting_supplier else "customer"
        )

    def clean(self):
        cleaned = super().clean()
        party_type = cleaned.get("party_type")
        self.instance.accounting_customer = party_type == "customer"
        self.instance.accounting_supplier = party_type == "supplier"
        self.instance.name_ar = str(cleaned.get("legal_name_ar") or "").strip()
        return cleaned


@admin.action(description="Activate selected parties")
def activate_parties(modeladmin, request, queryset):
    queryset.update(is_active=True)


@admin.action(description="Deactivate selected parties")
def deactivate_parties(modeladmin, request, queryset):
    queryset.update(is_active=False)


@admin.register(BusinessParty)
class BusinessPartyAdmin(admin.ModelAdmin):
    form = BusinessPartyAdminForm
    list_display = ("name", "party_type", "kind", "business", "code", "vat_number", "is_default", "is_active", "updated_at")
    list_filter = ("kind", "is_default", "is_active", "country", "created_at")
    search_fields = (
        "name",
        "name_ar",
        "legal_name",
        "legal_name_ar",
        "code",
        "vat_number",
        "commercial_registration_number",
        "email",
        "phone",
        "business__name",
        "created_by__username",
        "created_by__email",
    )
    raw_id_fields = ("business", "created_by")
    readonly_fields = ("id", "created_at", "updated_at")
    ordering = ("name",)
    actions = (activate_parties, deactivate_parties)

    @admin.display(description="Party type", ordering="accounting_customer")
    def party_type(self, obj):
        return "Customer" if obj.accounting_customer else "Supplier"
