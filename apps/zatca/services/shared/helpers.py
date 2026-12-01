from __future__ import annotations

import base64
import hashlib
from dataclasses import asdict, is_dataclass
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from typing import Any
from uuid import UUID

from django.db import models

from apps.zatca.constants import DEFAULT_CURRENCY_CODE, DEFAULT_TAX_CURRENCY_CODE


ZERO = Decimal("0.00")
MONEY_QUANT = Decimal("0.01")


def money(value, default: str = "0.00") -> Decimal:
    if value in (None, ""):
        return Decimal(default).quantize(MONEY_QUANT)
    try:
        return Decimal(str(value)).quantize(MONEY_QUANT)
    except (InvalidOperation, ValueError, TypeError):
        return Decimal(default).quantize(MONEY_QUANT)


def normalize_text(value: Any) -> str:
    return str(value or "").strip()


def normalize_code(value: Any) -> str:
    return normalize_text(value).lower().replace("-", "_")


def ensure_dict(value) -> dict:
    if value in (None, ""):
        return {}
    if isinstance(value, dict):
        return value
    return {}


def coalesce(*values):
    for value in values:
        if value not in (None, ""):
            return value
    return None


def safe_getattr(obj, *names, default=None):
    for name in names:
        value = getattr(obj, name, None)
        if value not in (None, ""):
            return value
    return default


def iso_date(value) -> str | None:
    if value in (None, ""):
        return None
    if isinstance(value, datetime):
        return value.date().isoformat()
    if isinstance(value, date):
        return value.isoformat()
    value_str = normalize_text(value)
    return value_str[:10] if value_str else None


def iso_datetime(value) -> str | None:
    if value in (None, ""):
        return None
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, date):
        return datetime.combine(value, datetime.min.time()).isoformat()
    value_str = normalize_text(value)
    return value_str or None


def serialize_json_safe(value: Any):
    if is_dataclass(value):
        return {k: serialize_json_safe(v) for k, v in asdict(value).items()}

    if isinstance(value, models.Model):
        return str(value.pk)

    if isinstance(value, UUID):
        return str(value)

    if isinstance(value, Decimal):
        return str(value)

    if isinstance(value, datetime):
        return value.isoformat()

    if isinstance(value, date):
        return value.isoformat()

    if isinstance(value, dict):
        return {str(k): serialize_json_safe(v) for k, v in value.items()}

    if isinstance(value, list):
        return [serialize_json_safe(v) for v in value]

    if isinstance(value, tuple):
        return [serialize_json_safe(v) for v in value]

    if isinstance(value, set):
        return [serialize_json_safe(v) for v in value]

    return value


def sha256_hex(value: Any) -> str:
    if isinstance(value, bytes):
        raw = value
    else:
        raw = str(value).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def sha256_base64(value: Any) -> str:
    if isinstance(value, bytes):
        raw = value
    else:
        raw = str(value).encode("utf-8")
    return base64.b64encode(hashlib.sha256(raw).digest()).decode("ascii")


def default_currency_for_document(document) -> str:
    return normalize_text(
        getattr(document, "currency", None)
        or safe_getattr(getattr(document, "business", None), "default_currency")
        or DEFAULT_CURRENCY_CODE
    ).upper()[:3] or DEFAULT_CURRENCY_CODE


def default_tax_currency() -> str:
    return DEFAULT_TAX_CURRENCY_CODE
