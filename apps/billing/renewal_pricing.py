from __future__ import annotations

from datetime import datetime
from decimal import Decimal, ROUND_HALF_UP
from typing import Any

from django.conf import settings
from django.db.models import Q
from django.utils import timezone

from .models import (
    BillingAccount,
    BillingAccountSubscription,
    BillingOperatingPlan,
    BillingProductPrice,
    BillingSubscriptionProduct,
    BillingSubscriptionProductStatus,
)

DEFAULT_VAT_RATE = Decimal(str(getattr(settings, "BILLING_VAT_RATE", "0.15")))


def _money(value: Decimal) -> str:
    return str(value.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


def subscription_product_effective(row: BillingSubscriptionProduct, *, at=None) -> bool:
    now = at or timezone.now()
    if row.status == BillingSubscriptionProductStatus.ACTIVE:
        return True
    return bool(
        row.status == BillingSubscriptionProductStatus.SCHEDULED_REMOVAL
        and row.removal_effective_at
        and row.removal_effective_at > now
    )


def effective_price(*, plan: BillingOperatingPlan, interval: str, product_id, currency: str, effective_date):
    return (
        BillingProductPrice.objects.select_related("plan_product")
        .filter(
            plan_product__plan=plan,
            plan_product__product_id=product_id,
            plan_product__is_available=True,
            interval=interval,
            currency=currency,
            is_active=True,
            effective_from__lte=effective_date,
        )
        .filter(Q(effective_until__isnull=True) | Q(effective_until__gte=effective_date))
        .order_by("-effective_from", "-created_at")
        .first()
    )


def renewal_quote(account: BillingAccount, subscription: BillingAccountSubscription | None) -> tuple[dict[str, Any] | None, str | None]:
    """Return the one authoritative recurring-price snapshot used by UI and provider charging."""
    if subscription is None:
        return None, "subscription_missing"
    renewal_at = subscription.current_period_end or timezone.now()
    metadata = subscription.metadata if isinstance(subscription.metadata, dict) else {}
    scheduled_plan = metadata.get("scheduled_plan_change") if isinstance(metadata.get("scheduled_plan_change"), dict) else {}
    target_plan = subscription.plan
    target_plan_id = str(scheduled_plan.get("targetPlanId") or "").strip()
    effective_at_raw = str(scheduled_plan.get("effectiveAt") or "").strip()
    if target_plan_id and effective_at_raw:
        try:
            effective_at = datetime.fromisoformat(effective_at_raw.replace("Z", "+00:00"))
            if timezone.is_naive(effective_at):
                effective_at = timezone.make_aware(effective_at, timezone.get_current_timezone())
        except (TypeError, ValueError):
            return None, "scheduled_plan_change_invalid"
        if effective_at <= renewal_at:
            target_plan = BillingOperatingPlan.objects.filter(pk=target_plan_id, is_active=True).first()
            if target_plan is None:
                return None, "scheduled_plan_missing"
    currency = str(account.default_currency or target_plan.default_currency or "SAR").upper()
    product_rows = list(
        BillingSubscriptionProduct.objects.filter(subscription=subscription)
        .select_related("product")
        .order_by("product__display_order", "product__name")
    )
    effective_rows = [row for row in product_rows if subscription_product_effective(row, at=renewal_at)]
    subtotal = Decimal("0.00")
    for row in effective_rows:
        price = effective_price(
            plan=target_plan,
            interval=subscription.billing_interval,
            product_id=row.product_id,
            currency=currency,
            effective_date=renewal_at.date(),
        )
        if price is None:
            return None, f"pricing_missing:{row.product.code}"
        subtotal += price.amount_ex_vat
    vat = (subtotal * DEFAULT_VAT_RATE).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    return {
        "currency": currency,
        "amountExVat": _money(subtotal),
        "vatRate": str(DEFAULT_VAT_RATE),
        "vatAmount": _money(vat),
        "amountInclVat": _money(subtotal + vat),
        "productCount": len(effective_rows),
        "planCode": target_plan.code,
        "effectiveAt": renewal_at.isoformat(),
    }, None
