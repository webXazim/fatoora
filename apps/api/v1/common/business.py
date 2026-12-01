from __future__ import annotations

from django.apps import apps as django_apps
from django.conf import settings
from rest_framework.exceptions import ValidationError

from apps.documents.models import BusinessAccount

CURRENT_BUSINESS_HEADER = "X-Business-ID"
CURRENT_BUSINESS_QUERY_PARAM = "business_id"


def _get_query_param(request, key: str, default=None):
    query_params = getattr(request, "query_params", None)
    if query_params is not None:
        return query_params.get(key, default)

    get_data = getattr(request, "GET", None)
    if get_data is not None:
        return get_data.get(key, default)

    return default


def _resolve_request_user(request):
    user = getattr(request, "user", None)
    if user and user.is_authenticated:
        return user
    return None


def apps_is_installed(app_label: str) -> bool:
    installed_apps = getattr(settings, "INSTALLED_APPS", []) or []
    return app_label in installed_apps or django_apps.is_installed(app_label)


def get_current_business(request):
    """
    Enterprise-grade business resolver.

    Rules:
    - if the user has no active business => validation error
    - if the user has one active business => use it automatically
    - if the user has multiple active businesses => require X-Business-ID
      (query param `business_id` is accepted as a fallback for browsable API/debugging)
    """
    cached = getattr(request, "_cached_current_business", None)
    if cached is not None:
        return cached

    user = _resolve_request_user(request)
    if user is None:
        return None

    queryset = (
        BusinessAccount.objects
        .filter(owner=user, is_active=True)
        .order_by("name", "created_at", "pk")
    )

    business_id = (
        request.headers.get(CURRENT_BUSINESS_HEADER)
        or _get_query_param(request, CURRENT_BUSINESS_QUERY_PARAM)
    )
    if business_id:
        business = queryset.filter(pk=business_id).first()
        if business is None:
            raise ValidationError(
                {
                    "business_id": (
                        "Invalid business selection. "
                        "The selected business was not found or does not belong to you."
                    )
                }
            )
        request._cached_current_business = business
        return business

    active_count = queryset.count()
    if active_count == 0:
        raise ValidationError(
            {
                "business": (
                    "No active business account found for this user. "
                    "Create or activate a BusinessAccount first."
                )
            }
        )

    if active_count == 1:
        business = queryset.first()
        request._cached_current_business = business
        return business

    raise ValidationError(
        {
            "business_id": (
                f"Multiple active businesses found. "
                f"Send the {CURRENT_BUSINESS_HEADER} header to select the target business."
            )
        }
    )


def validate_party_belongs_to_business(*, party, business, field_name: str):
    if party and party.business_id != business.id:
        raise ValidationError(
            {field_name: f"Selected {field_name} must belong to the current business."}
        )
