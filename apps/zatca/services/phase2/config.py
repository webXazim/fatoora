from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from django.conf import settings
from django.db import DatabaseError, OperationalError, ProgrammingError

from apps.zatca.enums import ZatcaEnvironment, ZatcaPhase2RuntimeMode


@dataclass(frozen=True, slots=True)
class Phase2RuntimeConfig:
    phase2_enabled: bool
    runtime_mode: str
    allow_live_transport: bool
    require_sdk_validation: bool
    source: str
    control_id: str

    @property
    def is_production(self) -> bool:
        return self.runtime_mode == ZatcaPhase2RuntimeMode.PRODUCTION


def _settings_runtime_config() -> Phase2RuntimeConfig:
    runtime_mode = str(
        getattr(settings, "ZATCA_PHASE2_RUNTIME_MODE", ZatcaPhase2RuntimeMode.DEVELOPMENT)
    ).strip().lower()
    if runtime_mode not in {ZatcaPhase2RuntimeMode.DEVELOPMENT, ZatcaPhase2RuntimeMode.PRODUCTION}:
        runtime_mode = ZatcaPhase2RuntimeMode.DEVELOPMENT
    enabled = bool(getattr(settings, "ZATCA_PHASE2_ENABLED", False))
    return Phase2RuntimeConfig(
        phase2_enabled=enabled,
        runtime_mode=runtime_mode,
        allow_live_transport=(
            enabled
            and runtime_mode == ZatcaPhase2RuntimeMode.PRODUCTION
            and bool(getattr(settings, "ZATCA_PHASE2_ALLOW_LIVE_TRANSPORT", False))
        ),
        require_sdk_validation=bool(getattr(settings, "ZATCA_PHASE2_REQUIRE_SDK_VALIDATION", True)),
        source="settings",
        control_id="",
    )


def get_phase2_runtime_config() -> Phase2RuntimeConfig:
    fallback = _settings_runtime_config()
    try:
        from apps.zatca.models import ZatcaPhase2RuntimeControl
        control = ZatcaPhase2RuntimeControl.objects.filter(is_active=True).order_by("-updated_at", "-created_at").first()
        if control is None:
            control = ZatcaPhase2RuntimeControl.objects.order_by("-updated_at", "-created_at").first()
    except (DatabaseError, OperationalError, ProgrammingError):
        return fallback
    if control is None:
        return fallback
    runtime_mode = str(control.runtime_mode or ZatcaPhase2RuntimeMode.DEVELOPMENT).strip().lower()
    enabled = bool(control.phase2_enabled and control.is_active)
    return Phase2RuntimeConfig(
        phase2_enabled=enabled,
        runtime_mode=runtime_mode,
        allow_live_transport=(
            enabled
            and runtime_mode == ZatcaPhase2RuntimeMode.PRODUCTION
            and bool(control.allow_live_transport)
        ),
        require_sdk_validation=(
            runtime_mode == ZatcaPhase2RuntimeMode.PRODUCTION
            or bool(control.require_sdk_validation)
        ),
        source="admin" if control.is_active else "admin_inactive",
        control_id=str(control.id),
    )


def is_phase2_production_runtime() -> bool:
    return get_phase2_runtime_config().is_production


def is_phase2_enabled() -> bool:
    return get_phase2_runtime_config().phase2_enabled


def is_live_transport_allowed() -> bool:
    return get_phase2_runtime_config().allow_live_transport


def is_sdk_validation_required() -> bool:
    return get_phase2_runtime_config().require_sdk_validation


def get_artifact_root() -> Path:
    root = str(getattr(settings, "ZATCA_PHASE2_ARTIFACT_ROOT", "")).strip()
    return Path(root) if root else Path(settings.MEDIA_ROOT) / "zatca" / "xml"


def get_environment_base_url(environment: str) -> str:
    mapping = {
        ZatcaEnvironment.SANDBOX: str(getattr(settings, "ZATCA_PHASE2_SANDBOX_BASE_URL", "")).strip(),
        ZatcaEnvironment.SIMULATION: str(getattr(settings, "ZATCA_PHASE2_SIMULATION_BASE_URL", "")).strip(),
        ZatcaEnvironment.PRODUCTION: str(getattr(settings, "ZATCA_PHASE2_PRODUCTION_BASE_URL", "")).strip(),
    }
    return mapping.get(str(environment or "").strip().lower(), "")
