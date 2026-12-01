from __future__ import annotations

import pytest
from django.core.exceptions import ValidationError

from apps.zatca.models import ZatcaPhase2RuntimeControl
from apps.zatca.services.phase2.config import get_phase2_runtime_config


@pytest.mark.django_db
def test_production_runtime_cannot_disable_sdk_validation():
    control, _ = ZatcaPhase2RuntimeControl.objects.update_or_create(
        active_slot=1,
        defaults={
            "phase2_enabled": True,
            "runtime_mode": "production",
            "allow_live_transport": False,
            "require_sdk_validation": False,
            "is_active": True,
        },
    )
    with pytest.raises(ValidationError, match="SDK validation is required"):
        control.full_clean()
    # A legacy row that bypassed model validation must still read as required.
    assert get_phase2_runtime_config().require_sdk_validation is True
