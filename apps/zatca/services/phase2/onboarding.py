"""Read-only profile eligibility helpers for the Django control plane.

Onboarding, credential issuance, secret decryption, CSR/signing operations and
certificate material handling are exclusively owned by the Rust ZATCA runtime.
"""
from __future__ import annotations

from rest_framework.exceptions import ValidationError

from apps.zatca.enums import ZatcaOnboardingStatus, ZatcaTransportMode
from apps.zatca.selectors import get_or_none_active_profile
from apps.zatca.services.phase2.config import is_phase2_enabled


def ensure_active_phase2_profile(*, business):
    if not is_phase2_enabled():
        raise ValidationError({"zatca": "Phase 2 integration is disabled by system configuration."})
    profile = get_or_none_active_profile(business=business)
    if profile is None:
        raise ValidationError({"zatca": "No active ZATCA integration profile was found for this business."})
    if not profile.phase2_enabled:
        raise ValidationError({"zatca": "Phase 2 is not enabled for this business."})
    if profile.onboarding_status != ZatcaOnboardingStatus.ENABLED:
        raise ValidationError({"zatca": "Phase 2 onboarding is not completed for this business."})
    if profile.transport_mode == ZatcaTransportMode.DISABLED:
        raise ValidationError({"zatca": "ZATCA transport is disabled for this business."})
    return profile
