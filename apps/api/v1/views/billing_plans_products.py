from __future__ import annotations

from django.core.exceptions import ValidationError as DjangoValidationError
from rest_framework import permissions, status
from rest_framework.decorators import api_view, permission_classes
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.response import Response

from apps.billing.customer_changes import (
    customer_add_product,
    customer_add_storage,
    customer_assign_business,
    customer_cancel_product_removal,
    customer_cancel_scheduled_plan_change,
    customer_change_plan,
    customer_schedule_product_removal,
    customer_unassign_business,
    plans_products_snapshot,
)
from apps.business_access.services import resolve_access_business
from apps.documents.models import BusinessAccount
from apps.billing.trials import recover_missing_signup_trial


def _idempotency_key(request) -> str:
    value = str(request.headers.get("Idempotency-Key") or "").strip()
    if not value:
        raise ValidationError({"idempotency_key": "Idempotency-Key header is required."})
    return value


def _required_revision(request) -> int:
    raw = request.data.get("revision")
    if raw in (None, ""):
        raise ValidationError({"revision": "Current server revision is required."})
    try:
        value = int(raw)
    except (TypeError, ValueError) as exc:
        raise ValidationError({"revision": "Revision must be an integer."}) from exc
    if value < 1:
        raise ValidationError({"revision": "Revision must be at least 1."})
    return value


def _business_owned_by_user(request, business_id: str):
    business = BusinessAccount.objects.filter(pk=business_id, owner=request.user, is_active=True).first()
    if business is None:
        raise ValidationError({"businessId": "Business is unavailable to this Billing account."})
    return business


def _call(operation):
    try:
        return operation()
    except DjangoValidationError as exc:
        if hasattr(exc, "message_dict"):
            raise ValidationError(exc.message_dict) from exc
        raise ValidationError({"detail": exc.messages}) from exc


@api_view(["GET"])
@permission_classes([permissions.IsAuthenticated])
def billing_plans_products(request):
    # Recover accounts registered before automatic trial provisioning shipped.
    recover_missing_signup_trial(request.user)
    # The commercial catalog and its effective prices are read-only account
    # information. A stale/missing workspace selection must not make account-level
    # pricing unavailable. Preserve a valid selected business when one can be
    # resolved, but leave ownership enforcement to the mutation endpoint below.
    try:
        business = resolve_access_business(request)
    except (PermissionDenied, ValidationError):
        business = None
    return Response(plans_products_snapshot(user=request.user, selected_business=business), status=status.HTTP_200_OK)


@api_view(["POST"])
@permission_classes([permissions.IsAuthenticated])
def billing_plans_products_action(request):
    action = str(request.data.get("action") or "").strip().lower()
    revision = _required_revision(request)
    idempotency_key = _idempotency_key(request)

    if action == "change_plan":
        plan_code = str(request.data.get("planCode") or "").strip().lower()
        if not plan_code:
            raise ValidationError({"planCode": "Target plan is required."})
        result = _call(lambda: customer_change_plan(
            user=request.user,
            target_plan_code=plan_code,
            expected_revision=revision,
            idempotency_key=idempotency_key,
        ))
    elif action == "cancel_plan_change":
        result = _call(lambda: customer_cancel_scheduled_plan_change(
            user=request.user,
            expected_revision=revision,
            idempotency_key=idempotency_key,
        ))
    elif action == "add_product":
        product_code = str(request.data.get("productCode") or "").strip().lower()
        if not product_code:
            raise ValidationError({"productCode": "Product is required."})
        result = _call(lambda: customer_add_product(
            user=request.user,
            product_code=product_code,
            expected_revision=revision,
            idempotency_key=idempotency_key,
        ))
    elif action == "add_storage":
        offer_code = str(request.data.get("offerCode") or "").strip().lower()
        if not offer_code:
            raise ValidationError({"offerCode": "Storage capacity offer is required."})
        result = _call(lambda: customer_add_storage(
            user=request.user,
            offer_code=offer_code,
            expected_revision=revision,
            idempotency_key=idempotency_key,
        ))
    elif action == "remove_product":
        product_code = str(request.data.get("productCode") or "").strip().lower()
        if not product_code:
            raise ValidationError({"productCode": "Product is required."})
        result = _call(lambda: customer_schedule_product_removal(
            user=request.user,
            product_code=product_code,
            expected_revision=revision,
            idempotency_key=idempotency_key,
        ))
    elif action == "cancel_product_removal":
        product_code = str(request.data.get("productCode") or "").strip().lower()
        if not product_code:
            raise ValidationError({"productCode": "Product is required."})
        result = _call(lambda: customer_cancel_product_removal(
            user=request.user,
            product_code=product_code,
            expected_revision=revision,
            idempotency_key=idempotency_key,
        ))
    elif action in {"assign_business", "unassign_business"}:
        product_code = str(request.data.get("productCode") or "").strip().lower()
        business_id = str(request.data.get("businessId") or "").strip()
        if not product_code:
            raise ValidationError({"productCode": "Product is required."})
        if not business_id:
            raise ValidationError({"businessId": "Business is required."})
        business = _business_owned_by_user(request, business_id)
        fn = customer_assign_business if action == "assign_business" else customer_unassign_business
        result = _call(lambda: fn(
            user=request.user,
            product_code=product_code,
            business=business,
            expected_revision=revision,
            idempotency_key=idempotency_key,
        ))
    else:
        raise ValidationError({"action": "Unsupported Billing Plans & products action."})

    return Response(result, status=status.HTTP_200_OK)
