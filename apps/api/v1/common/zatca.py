from __future__ import annotations

from importlib import import_module

from django.conf import settings
from rest_framework.exceptions import ValidationError

from .business import apps_is_installed


def _is_zatca_enabled() -> bool:
    return bool(getattr(settings, "ZATCA_ENABLED", False))


def _is_zatca_phase1_enabled() -> bool:
    return bool(getattr(settings, "ZATCA_PHASE1_ENABLED", False))


def _is_zatca_phase1_sync_on_create() -> bool:
    return bool(getattr(settings, "ZATCA_PHASE1_SYNC_ON_CREATE", False))


def _is_zatca_phase1_sync_on_update() -> bool:
    return bool(getattr(settings, "ZATCA_PHASE1_SYNC_ON_UPDATE", False))


def _zatca_applicable_codes() -> set[str]:
    return {
        str(code).strip().lower()
        for code in getattr(
            settings,
            "ZATCA_APPLICABLE_DOCUMENT_CODES",
            ("vat_invoice", "credit_note", "debit_note"),
        )
        if str(code).strip()
    }


def _is_zatca_applicable_document(*, definition) -> bool:
    if not _is_zatca_enabled():
        return False
    if not _is_zatca_phase1_enabled():
        return False
    return str(definition.code or "").strip().lower() in _zatca_applicable_codes()


def _load_zatca_phase1_sync_callable():
    if not apps_is_installed("apps.zatca") and not apps_is_installed("zatca"):
        return None

    import_paths = (
        "apps.zatca.services",
        "apps.zatca.services.phase1.orchestration",
    )

    for module_path in import_paths:
        try:
            module = import_module(module_path)
            sync_callable = getattr(module, "ensure_phase1_record", None)
            if callable(sync_callable):
                return sync_callable
        except Exception:
            continue

    return None


def _sync_zatca_phase1_record_if_needed(
    *,
    document,
    actor,
    request,
    suppress_validation_errors: bool,
):
    definition = getattr(document, "definition", None)
    if definition is None:
        return None

    if not _is_zatca_applicable_document(definition=definition):
        return None

    sync_callable = _load_zatca_phase1_sync_callable()
    if sync_callable is None:
        return None

    try:
        return sync_callable(
            document=document,
            actor=actor,
            request=request,
            raise_on_invalid=False,
        )
    except ValidationError:
        if suppress_validation_errors:
            return None
        raise
