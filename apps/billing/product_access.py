from __future__ import annotations

from dataclasses import dataclass

from apps.business_access.services import has_platform_tenant_access, module_authorization_snapshot
from apps.common.product_scope import FATOORA_PRODUCTS
from apps.zatca.enums import ZatcaEnvironment
from apps.zatca.models import ZatcaIntegrationProfile
from apps.zatca.services.phase2.production_onboarding import build_production_onboarding_readiness

from .entitlements import assignment_product_access_snapshot, retained_product_read_access


PRODUCT_CODES = FATOORA_PRODUCTS


@dataclass(frozen=True)
class ProductAccessSnapshot:
    product: str
    commercial_access: str
    business_assignment: str
    readiness: str
    user_authorized: bool
    effective_access: str
    action: str
    reason_code: str

    def as_dict(self) -> dict[str, str | bool]:
        return {
            "product": self.product,
            "commercial_access": self.commercial_access,
            "business_assignment": self.business_assignment,
            "readiness": self.readiness,
            "user_authorized": self.user_authorized,
            "effective_access": self.effective_access,
            "action": self.action,
            "reason_code": self.reason_code,
        }


def _commercial_access(*, user, business, product_code: str) -> tuple[bool, bool, str]:
    assignment = assignment_product_access_snapshot(
        user=user, business=business, product_code=product_code
    )
    # assignment_product_access_snapshot is authoritative even when the account is
    # missing/inactive, in which case it deliberately returns no commercial access.
    return assignment.commercially_active, assignment.business_assigned, "subscription_assignments"


def _user_authorized(*, user, business, product_code: str) -> bool:
    if business.owner_id == getattr(user, "pk", None) or has_platform_tenant_access(user):
        return True
    return module_authorization_snapshot(user=user, business=business, module=product_code) is not None


def _documents_readiness(*, business) -> tuple[str, str, str]:
    if not business.is_active:
        return "blocked", "none", "business_inactive"
    return "ready", "open", "ready"


def _zatca_readiness(*, business) -> tuple[str, str, str]:
    profile = (
        ZatcaIntegrationProfile.objects
        .filter(business=business, environment=ZatcaEnvironment.PRODUCTION, is_active=True)
        .order_by("-updated_at", "-created_at")
        .first()
    )
    if profile is None:
        return "setup_required", "complete_setup", "zatca_onboarding_required"

    try:
        board = build_production_onboarding_readiness(business=business, profile=profile)
    except Exception:
        # Billing is a projection of module-owned readiness. If the owning module
        # cannot currently produce readiness, do not guess or grant operational use.
        return "error", "review_setup", "zatca_readiness_unavailable"

    status = str(board.get("status") or "").strip().lower()
    if status == "ready_for_business_use":
        return "ready", "open", "ready"
    if status == "ready_to_complete_onboarding":
        return "onboarding", "complete_setup", "zatca_onboarding_final_review"
    if status == "attention_needed":
        return "blocked", "review_setup", "zatca_readiness_attention"
    if status == "not_started":
        return "setup_required", "complete_setup", "zatca_onboarding_required"
    if status == "blocked":
        return "blocked", "review_setup", "zatca_onboarding_blocked"
    if not status:
        return "error", "review_setup", "zatca_readiness_unavailable"
    return "onboarding", "complete_setup", "zatca_onboarding_incomplete"


def _module_readiness(*, business, product_code: str) -> tuple[str, str, str]:
    if product_code == "documents":
        return _documents_readiness(business=business)
    if product_code == "zatca":
        return _zatca_readiness(business=business)
    return "error", "none", "unknown_product"


def get_product_access_snapshot(*, user, business, product_code: str) -> ProductAccessSnapshot:
    code = str(product_code or "").strip().lower()
    if code not in PRODUCT_CODES:
        return ProductAccessSnapshot(code, "inactive", "inactive", "error", False, "none", "none", "unknown_product")

    commercially_active, business_assigned, _authority = _commercial_access(
        user=user, business=business, product_code=code
    )
    user_authorized = _user_authorized(user=user, business=business, product_code=code)

    if not commercially_active and user_authorized and retained_product_read_access(user=user, business=business, product_code=code):
        return ProductAccessSnapshot(code, "inactive", "active", "ready", True, "read_only", "manage_subscription", "subscription_read_only")

    if not commercially_active:
        return ProductAccessSnapshot(
            product=code,
            commercial_access="inactive",
            business_assignment="inactive",
            readiness="blocked",
            user_authorized=user_authorized,
            effective_access="none",
            action="manage_subscription",
            reason_code="product_not_subscribed",
        )

    readiness, readiness_action, readiness_reason = _module_readiness(business=business, product_code=code)
    if not business_assigned:
        return ProductAccessSnapshot(
            product=code,
            commercial_access="active",
            business_assignment="inactive",
            readiness=readiness,
            user_authorized=user_authorized,
            effective_access="none",
            action="manage_assignment",
            reason_code="business_not_assigned",
        )
    if not user_authorized:
        return ProductAccessSnapshot(
            product=code,
            commercial_access="active",
            business_assignment="active",
            readiness=readiness,
            user_authorized=False,
            effective_access="none",
            action="request_access",
            reason_code="user_not_authorized",
        )

    if readiness == "ready":
        effective_access = "full"
    elif readiness in {"setup_required", "onboarding"}:
        effective_access = "setup_only"
    else:
        effective_access = "blocked"

    return ProductAccessSnapshot(
        product=code,
        commercial_access="active",
        business_assignment="active",
        readiness=readiness,
        user_authorized=True,
        effective_access=effective_access,
        action=readiness_action,
        reason_code=readiness_reason,
    )


def get_business_product_access(*, user, business) -> tuple[ProductAccessSnapshot, ...]:
    return tuple(
        get_product_access_snapshot(user=user, business=business, product_code=product_code)
        for product_code in PRODUCT_CODES
    )
