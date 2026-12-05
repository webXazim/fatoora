from __future__ import annotations

import pytest
from django.core.exceptions import ValidationError
from django.core.management import call_command
from django.core.management.base import CommandError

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


@pytest.mark.django_db
def test_prepare_runtime_moves_connected_testing_to_production_without_live_transport(settings):
    settings.ZATCA_PHASE2_ENABLED = True
    settings.ZATCA_PHASE2_REQUIRE_SDK_VALIDATION = True
    settings.ZATCA_PHASE2_ALLOW_LIVE_TRANSPORT = False
    settings.ZATCA_PHASE2_RUNTIME_MODE = "development"
    call_command("prepare_zatca_runtime")
    control = ZatcaPhase2RuntimeControl.objects.get(is_active=True)
    assert control.phase2_enabled and control.require_sdk_validation
    assert control.runtime_mode == "development" and not control.allow_live_transport

    settings.ZATCA_PHASE2_RUNTIME_MODE = "production"
    call_command("prepare_zatca_runtime")
    control.refresh_from_db()
    assert control.runtime_mode == "production" and not control.allow_live_transport

    control.allow_live_transport = True
    control.save()
    settings.ZATCA_PHASE2_RUNTIME_MODE = "development"
    with pytest.raises(CommandError, match="Disable live transport explicitly"):
        call_command("prepare_zatca_runtime")
    control.refresh_from_db()
    assert control.runtime_mode == "production" and control.allow_live_transport
