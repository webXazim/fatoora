from __future__ import annotations

import time
from decimal import Decimal
from types import SimpleNamespace

import pytest
from django.core.exceptions import ValidationError

from apps.billing.paypal import _state, _validated_capture, verify_return_state


def _capture_payload(*, checkout_id="checkout-1", invoice_number="INV-1", value="115.00", currency="SAR"):
    return {
        "purchase_units": [{
            "custom_id": checkout_id,
            "reference_id": checkout_id,
            "invoice_id": invoice_number,
            "payments": {"captures": [{
                "id": "CAPTURE-1",
                "status": "COMPLETED",
                "amount": {"currency_code": currency, "value": value},
                "create_time": "2026-09-12T09:30:00Z",
            }]},
        }],
    }


def test_paypal_capture_must_match_retained_invoice_identity_amount_and_currency():
    checkout = SimpleNamespace(pk="checkout-1")
    invoice = SimpleNamespace(invoice_number="INV-1", total=Decimal("115.00"), currency="SAR")

    capture_id, captured_at = _validated_capture(_capture_payload(), checkout, invoice)
    assert capture_id == "CAPTURE-1"
    assert captured_at.isoformat() == "2026-09-12T09:30:00+00:00"

    with pytest.raises(ValidationError, match="amount or currency"):
        _validated_capture(_capture_payload(value="114.99"), checkout, invoice)
    with pytest.raises(ValidationError, match="identity"):
        _validated_capture(_capture_payload(invoice_number="OTHER"), checkout, invoice)


def test_paypal_return_state_is_signed_and_expires(settings):
    settings.BILLING_PAYPAL_STATE_SECRET = "p" * 40
    expires = int(time.time()) + 60
    signature = _state("checkout-1", expires)

    verify_return_state(checkout_id="checkout-1", expires=str(expires), signature=signature)
    with pytest.raises(ValidationError, match="invalid or expired"):
        verify_return_state(checkout_id="checkout-2", expires=str(expires), signature=signature)
    with pytest.raises(ValidationError, match="invalid or expired"):
        verify_return_state(checkout_id="checkout-1", expires=str(int(time.time()) - 1), signature=_state("checkout-1", int(time.time()) - 1))
