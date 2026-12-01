from __future__ import annotations

from dataclasses import dataclass, asdict
from typing import Any

from apps.documents.models import DocumentDefinition
from apps.zatca.constants import SUPPORTED_TAX_DOCUMENT_CODES
from apps.zatca.services.phase2.config import is_phase2_enabled

PHASE2_LANE_BLUEPRINTS = {
    "b2b": {
        "label": "B2B Clearance",
        "codes": ("vat_invoice", "credit_note", "debit_note"),
    },
    "b2c": {
        "label": "B2C Reporting",
        "codes": ("vat_invoice", "credit_note", "debit_note"),
    },
}


@dataclass(frozen=True)
class Phase2LaneSetupCheck:
    code: str
    label: str
    status: str
    detail: str
    remediation: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def build_phase2_lane_setup_report() -> dict[str, Any]:
    """Return a lightweight local report for the ZATCA B2B/B2C lane setup.

    This does not contact ZATCA. It only verifies that the local application can
    render the B2B/B2C creation cards safely and that the protected tax document
    definitions are seeded/enabled for Phase 2 lanes.
    """

    definitions = {
        item.code: item
        for item in DocumentDefinition.objects.filter(code__in=SUPPORTED_TAX_DOCUMENT_CODES)
    }

    checks: list[Phase2LaneSetupCheck] = []
    phase2_enabled = is_phase2_enabled()
    checks.append(
        Phase2LaneSetupCheck(
            code="PHASE2_ENABLED",
            label="Phase 2 feature flag",
            status="pass" if phase2_enabled else "blocked",
            detail="ZATCA Phase 2 local feature flag is enabled." if phase2_enabled else "ZATCA Phase 2 is disabled for this deployment.",
            remediation="Enable the Phase 2 setting before using the B2B/B2C workspaces." if not phase2_enabled else "",
        )
    )

    for code in sorted(SUPPORTED_TAX_DOCUMENT_CODES):
        definition = definitions.get(code)
        if definition is None:
            checks.append(
                Phase2LaneSetupCheck(
                    code=f"DEFINITION_{code.upper()}_MISSING",
                    label=f"{code} definition",
                    status="blocked",
                    detail=f"DocumentDefinition '{code}' is missing.",
                    remediation="Apply current database migrations; authoritative definitions are migration-managed by Rust runtime metadata",
                )
            )
        elif not getattr(definition, "is_enabled", False):
            checks.append(
                Phase2LaneSetupCheck(
                    code=f"DEFINITION_{code.upper()}_DISABLED",
                    label=f"{code} definition",
                    status="blocked",
                    detail=f"DocumentDefinition '{code}' exists but is disabled.",
                    remediation="Enable the definition in admin or run the seed command to resync manifests.",
                )
            )
        else:
            checks.append(
                Phase2LaneSetupCheck(
                    code=f"DEFINITION_{code.upper()}_READY",
                    label=f"{code} definition",
                    status="pass",
                    detail=f"DocumentDefinition '{code}' is present and enabled.",
                )
            )

    blockers = [item.to_dict() for item in checks if item.status == "blocked"]
    warnings = [item.to_dict() for item in checks if item.status == "warning"]

    return {
        "status": "ready" if not blockers else "blocked",
        "ready": not blockers,
        "blocker_count": len(blockers),
        "warning_count": len(warnings),
        "lanes": PHASE2_LANE_BLUEPRINTS,
        "supported_codes": sorted(SUPPORTED_TAX_DOCUMENT_CODES),
        "checks": [item.to_dict() for item in checks],
        "blockers": blockers,
        "warnings": warnings,
        "next_action": "Open B2B/B2C lanes." if not blockers else "Fix local Phase 2 lane setup before creating compliance documents.",
    }
