from __future__ import annotations

from django import forms
from django.contrib.admin.helpers import ActionForm

from .models import (
    BillingAccountSubscription,
    BillingBusinessProductAssignment,
    BillingOperatingPlan,
    BillingPlanProduct,
    BillingProfile,
    BillingProduct,
    BillingProductPrice,
    BillingSubscriptionProduct,
    BillingStorageAddonOffer,
)


class BillingAdminActionForm(ActionForm):
    reason = forms.CharField(
        required=False,
        max_length=500,
        label="Reason",
        widget=forms.TextInput(attrs={"size": 42, "placeholder": "Required for Billing lifecycle actions"}),
    )


class _ReasonedAdminModelForm(forms.ModelForm):
    admin_reason = forms.CharField(
        required=True,
        max_length=1000,
        label="Change reason",
        widget=forms.Textarea(attrs={"rows": 2, "placeholder": "Required immutable audit reason"}),
    )

    def clean_admin_reason(self):
        value = str(self.cleaned_data.get("admin_reason") or "").strip()
        if not value:
            raise forms.ValidationError("A reason is required for Billing administration changes.")
        return value


class BillingProductAdminForm(_ReasonedAdminModelForm):
    class Meta:
        model = BillingProduct
        fields = "__all__"


class BillingOperatingPlanAdminForm(_ReasonedAdminModelForm):
    class Meta:
        model = BillingOperatingPlan
        fields = "__all__"


class BillingPlanProductAdminForm(_ReasonedAdminModelForm):
    class Meta:
        model = BillingPlanProduct
        fields = "__all__"


class BillingProductPriceAdminForm(_ReasonedAdminModelForm):
    class Meta:
        model = BillingProductPrice
        fields = "__all__"


class BillingAccountSubscriptionCreateAdminForm(_ReasonedAdminModelForm):
    class Meta:
        model = BillingAccountSubscription
        fields = (
            "billing_account",
            "plan",
            "billing_interval",
            "current_period_start",
            "current_period_end",
        )


class BillingSubscriptionProductCreateAdminForm(_ReasonedAdminModelForm):
    class Meta:
        model = BillingSubscriptionProduct
        fields = ("subscription", "product")


class BillingBusinessProductAssignmentCreateAdminForm(_ReasonedAdminModelForm):
    class Meta:
        model = BillingBusinessProductAssignment
        fields = ("subscription_product", "business")


class BillingProfileAdminForm(_ReasonedAdminModelForm):
    class Meta:
        model = BillingProfile
        fields = (
            "billing_account",
            "legal_name",
            "vat_number",
            "billing_email",
            "country",
            "address",
            "city",
            "postal_code",
        )


class BillingStorageAddonOfferAdminForm(_ReasonedAdminModelForm):
    class Meta:
        model = BillingStorageAddonOffer
        fields = "__all__"
