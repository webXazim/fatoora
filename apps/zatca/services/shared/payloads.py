from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal


@dataclass(slots=True)
class CanonicalInvoiceParty:
    role: str
    name: str
    legal_name: str = ""
    vat_number: str = ""
    commercial_registration_number: str = ""
    address: str = ""
    building_number: str = ""
    district: str = ""
    city: str = ""
    country_code: str = "SA"
    postal_code: str = ""
    email: str = ""
    phone: str = ""


@dataclass(slots=True)
class CanonicalInvoiceReference:
    reference_type: str
    value: str


@dataclass(slots=True)
class CanonicalInvoiceLine:
    index: int
    description: str
    quantity: Decimal
    unit_price: Decimal
    net_amount: Decimal
    tax_amount: Decimal
    gross_amount: Decimal
    vat_rate: Decimal = Decimal("15.00")
    vat_category: str = "standard"
    item_code: str = ""


@dataclass(slots=True)
class CanonicalInvoicePayload:
    document_id: str
    document_number: str
    document_code: str
    invoice_kind: str
    invoice_profile: str
    issue_date: str | None
    issue_datetime: str | None
    currency_code: str
    tax_currency_code: str
    seller: CanonicalInvoiceParty
    buyer: CanonicalInvoiceParty | None
    supply_date: str | None = None
    lines: list[CanonicalInvoiceLine] = field(default_factory=list)
    references: list[CanonicalInvoiceReference] = field(default_factory=list)
    subtotal_amount: Decimal = Decimal("0.00")
    discount_amount: Decimal = Decimal("0.00")
    adjustment_amount: Decimal = Decimal("0.00")
    tax_amount: Decimal = Decimal("0.00")
    total_amount: Decimal = Decimal("0.00")
    payable_amount: Decimal = Decimal("0.00")
    previous_invoice_number: str = ""
    note_reason: str = ""
    document_type_code: str = "388"
    document_adjustments: list[dict] = field(default_factory=list)
    prepayment_references: list[dict] = field(default_factory=list)
    charge_total_amount: Decimal = Decimal("0.00")
    adjustment_tax_amount: Decimal = Decimal("0.00")
    prepaid_amount: Decimal = Decimal("0.00")


def canonical_payload_from_dict(data: dict) -> CanonicalInvoicePayload:
    """Hydrate a serialized canonical payload back into dataclass form.

    Phase 2 storage keeps canonical payloads as JSON. Most Phase 2 services can
    tolerate nested dicts, but Phase 1 validation expects dataclass attributes.
    """
    data = dict(data or {})
    seller = data.get('seller')
    if isinstance(seller, dict):
        data['seller'] = CanonicalInvoiceParty(**seller)
    buyer = data.get('buyer')
    if isinstance(buyer, dict):
        data['buyer'] = CanonicalInvoiceParty(**buyer)
    for field_name in (
        'subtotal_amount',
        'discount_amount',
        'adjustment_amount',
        'tax_amount',
        'total_amount',
        'payable_amount',
        'charge_total_amount',
        'adjustment_tax_amount',
        'prepaid_amount',
    ):
        data[field_name] = Decimal(str(data.get(field_name, '0.00') or '0.00'))

    line_decimal_fields = {'quantity', 'unit_price', 'net_amount', 'tax_amount', 'gross_amount', 'vat_rate'}
    lines = data.get('lines') or []
    normalized_lines = []
    for line in lines:
        if isinstance(line, dict):
            line = dict(line)
            for field_name in line_decimal_fields:
                line[field_name] = Decimal(str(line.get(field_name, '0.00') or '0.00'))
            line['index'] = int(line.get('index') or 1)
            normalized_lines.append(CanonicalInvoiceLine(**line))
        else:
            normalized_lines.append(line)
    data['lines'] = normalized_lines
    refs = data.get('references') or []
    data['references'] = [CanonicalInvoiceReference(**ref) if isinstance(ref, dict) else ref for ref in refs]
    for collection_name, numeric_fields in (
        ('document_adjustments', {'amount', 'tax_amount', 'signed_amount', 'signed_tax_amount', 'vat_rate'}),
        ('prepayment_references', {'amount_applied', 'taxable_applied', 'vat_applied', 'vat_rate'}),
    ):
        rows = []
        for raw in data.get(collection_name) or []:
            if isinstance(raw, dict):
                raw = dict(raw)
                for field_name in numeric_fields:
                    if field_name in raw:
                        raw[field_name] = Decimal(str(raw.get(field_name, '0.00') or '0.00'))
            rows.append(raw)
        data[collection_name] = rows
    return CanonicalInvoicePayload(**data)
