from __future__ import annotations

from dataclasses import dataclass, asdict
from typing import Any

from apps.business_access.services import has_platform_tenant_access


@dataclass(frozen=True)
class Phase2UiAccessPolicy:
    """Customer/admin UI policy for ZATCA Phase 2 screens.

    The product should default to business wording. Technical fields are useful
    for implementation support and audit review, but they should not leak into
    the daily invoice UI for normal operators.
    """

    role: str
    label: str
    can_view_business_lifecycle: bool = True
    can_use_invoice_actions: bool = True
    can_manage_onboarding: bool = True
    can_manage_cutover: bool = True
    can_view_evidence_summary: bool = True
    can_download_evidence_pack: bool = True
    can_view_technical_details: bool = False
    can_view_sdk_tools: bool = False
    can_view_raw_transport: bool = False
    can_view_advanced_readiness: bool = False
    can_view_submission_attempts: bool = False
    customer_ui_mode: str = "business"

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


def build_phase2_ui_access_policy(user) -> Phase2UiAccessPolicy:
    """Return the UI access policy for the signed-in user.

    The current project has business ownership but not a full team-role model.
    Until workspace roles are added, business owners/operators can run business
    onboarding and invoice actions, while authorized platform operators/superusers get technical
    diagnostics. This keeps production screens professional for customers while
    still leaving support/admin tools available.
    """

    is_platform_operator = has_platform_tenant_access(user)
    if is_platform_operator:
        return Phase2UiAccessPolicy(
            role="technical_admin",
            label="Technical admin",
            can_view_technical_details=True,
            can_view_sdk_tools=True,
            can_view_raw_transport=True,
            can_view_advanced_readiness=True,
            can_view_submission_attempts=True,
            customer_ui_mode="admin_diagnostics",
        )

    return Phase2UiAccessPolicy(
        role="business_operator",
        label="Business operator",
        customer_ui_mode="business",
    )
