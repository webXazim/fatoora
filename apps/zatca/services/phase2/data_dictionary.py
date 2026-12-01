from __future__ import annotations

import re
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any

from apps.zatca.enums import ZatcaInvoiceKind, ZatcaInvoiceProfile
from apps.zatca.services.shared.helpers import normalize_text
from apps.zatca.services.shared.payloads import CanonicalInvoicePayload


SAUDI_VAT_RE = re.compile(r'^3[0-9]{13}3$')
SAUDI_BUILDING_RE = re.compile(r'^\d{4}$')
SAUDI_POSTAL_RE = re.compile(r'^\d{5}$')
VAT_CATEGORIES = {'standard', 'standard_rated', 'standard-rated', 'zero_rated', 'zero-rated', 'zero', 'exempt', 'out_of_scope', 'out-of-scope', 'outside_scope'}


@dataclass(frozen=True, slots=True)
class ZatcaScenario:
    key: str
    label: str
    invoice_kind: str
    invoice_profile: str
    required_for_testing: bool = True
    description: str = ''
    required_payload_fields: tuple[str, ...] = field(default_factory=tuple)

    def as_dict(self) -> dict[str, Any]:
        return {
            'key': self.key,
            'label': self.label,
            'invoice_kind': self.invoice_kind,
            'invoice_profile': self.invoice_profile,
            'required_for_testing': self.required_for_testing,
            'description': self.description,
            'required_payload_fields': list(self.required_payload_fields),
        }


PHASE2_SCENARIOS: tuple[ZatcaScenario, ...] = (
    ZatcaScenario(
        key='standard_tax_invoice_clearance',
        label='Standard tax invoice / B2B clearance',
        invoice_kind=ZatcaInvoiceKind.INVOICE,
        invoice_profile=ZatcaInvoiceProfile.STANDARD,
        description='B2B standard tax invoice that must be cleared before sharing with buyer.',
        required_payload_fields=('buyer', 'seller.vat_number', 'supply_date'),
    ),
    ZatcaScenario(
        key='simplified_tax_invoice_reporting',
        label='Simplified tax invoice / B2C reporting',
        invoice_kind=ZatcaInvoiceKind.INVOICE,
        invoice_profile=ZatcaInvoiceProfile.SIMPLIFIED,
        description='B2C simplified tax invoice that must be reported within the configured SLA window.',
        required_payload_fields=('seller.vat_number', 'qr'),
    ),
    ZatcaScenario(
        key='standard_credit_note_clearance',
        label='Standard credit note / B2B clearance',
        invoice_kind=ZatcaInvoiceKind.CREDIT_NOTE,
        invoice_profile=ZatcaInvoiceProfile.STANDARD,
        description='Credit note referencing a previous standard tax invoice.',
        required_payload_fields=('previous_invoice_number', 'note_reason', 'buyer'),
    ),
    ZatcaScenario(
        key='standard_debit_note_clearance',
        label='Standard debit note / B2B clearance',
        invoice_kind=ZatcaInvoiceKind.DEBIT_NOTE,
        invoice_profile=ZatcaInvoiceProfile.STANDARD,
        description='Debit note referencing a previous standard tax invoice.',
        required_payload_fields=('previous_invoice_number', 'note_reason', 'buyer'),
    ),
    ZatcaScenario(
        key='simplified_credit_note_reporting',
        label='Simplified credit note / B2C reporting',
        invoice_kind=ZatcaInvoiceKind.CREDIT_NOTE,
        invoice_profile=ZatcaInvoiceProfile.SIMPLIFIED,
        description='Credit note referencing a previous simplified tax invoice.',
        required_payload_fields=('previous_invoice_number', 'note_reason', 'qr'),
    ),
    ZatcaScenario(
        key='simplified_debit_note_reporting',
        label='Simplified debit note / B2C reporting',
        invoice_kind=ZatcaInvoiceKind.DEBIT_NOTE,
        invoice_profile=ZatcaInvoiceProfile.SIMPLIFIED,
        description='Debit note referencing a previous simplified tax invoice.',
        required_payload_fields=('previous_invoice_number', 'note_reason', 'qr'),
    ),
)


def _add(errors: dict[str, list[str]], field: str, message: str) -> None:
    errors.setdefault(field, []).append(message)


def _get(item, field_name: str, default=''):
    if item is None:
        return default
    if isinstance(item, dict):
        return item.get(field_name, default)
    return getattr(item, field_name, default)


def _money(value) -> Decimal:
    try:
        return Decimal(str(value if value not in (None, '') else '0')).quantize(Decimal('0.01'))
    except Exception:
        return Decimal('0.00')


def _normalized_vat(value: Any) -> str:
    return re.sub(r'\D+', '', str(value or ''))


def validate_saudi_party_address(errors: dict[str, list[str]], prefix: str, party, *, standard_required: bool = True) -> None:
    if party is None:
        if standard_required:
            _add(errors, prefix, 'Party is required.')
        return
    name = normalize_text(_get(party, 'legal_name')) or normalize_text(_get(party, 'name'))
    if standard_required and not name:
        _add(errors, f'{prefix}.name', 'Legal/registration name is required.')

    country = normalize_text(_get(party, 'country_code', 'SA')).upper()
    if not country:
        _add(errors, f'{prefix}.country_code', 'Country code is required.')
    if country == 'SA':
        building = normalize_text(_get(party, 'building_number'))
        postal = normalize_text(_get(party, 'postal_code'))
        if standard_required and not building:
            _add(errors, f'{prefix}.building_number', 'Saudi National Address building number is required.')
        elif building and not SAUDI_BUILDING_RE.fullmatch(building):
            _add(errors, f'{prefix}.building_number', 'Saudi building number must be exactly 4 digits.')
        if standard_required and not postal:
            _add(errors, f'{prefix}.postal_code', 'Saudi National Address postal code is required.')
        elif postal and not SAUDI_POSTAL_RE.fullmatch(postal):
            _add(errors, f'{prefix}.postal_code', 'Saudi postal code must be exactly 5 digits.')
        if standard_required and not normalize_text(_get(party, 'district')):
            _add(errors, f'{prefix}.district', 'District/city subdivision is required for Saudi address.')
        if standard_required and not normalize_text(_get(party, 'city')):
            _add(errors, f'{prefix}.city', 'City is required for Saudi address.')
        if standard_required and not normalize_text(_get(party, 'address')):
            _add(errors, f'{prefix}.address', 'Street/address is required for Saudi address.')


def validate_data_dictionary_payload(payload: CanonicalInvoicePayload) -> dict[str, list[str]]:
    """Project guardrails that mirror the ZATCA XML/Data Dictionary areas most likely to fail SDK/sandbox.

    It intentionally does not claim to be a replacement for the official ZATCA SDK. It blocks
    common data issues early so the SDK and simulation tests start from a stronger XML payload.
    """
    errors: dict[str, list[str]] = {}

    if payload.invoice_kind not in {ZatcaInvoiceKind.INVOICE, ZatcaInvoiceKind.CREDIT_NOTE, ZatcaInvoiceKind.DEBIT_NOTE}:
        _add(errors, 'invoice_kind', 'Unsupported ZATCA document kind. Use invoice, credit_note, or debit_note.')
    if payload.invoice_profile not in {ZatcaInvoiceProfile.STANDARD, ZatcaInvoiceProfile.SIMPLIFIED}:
        _add(errors, 'invoice_profile', 'Unsupported ZATCA invoice profile. Use standard or simplified.')

    document_type_code = normalize_text(getattr(payload, 'document_type_code', '')) or ('381' if payload.invoice_kind == ZatcaInvoiceKind.CREDIT_NOTE else '383' if payload.invoice_kind == ZatcaInvoiceKind.DEBIT_NOTE else '388')
    if document_type_code not in {'388', '386', '381', '383'}:
        _add(errors, 'document_type_code', 'Unsupported ZATCA InvoiceTypeCode. Use 388, 386, 381, or 383.')
    if document_type_code == '386' and payload.invoice_kind != ZatcaInvoiceKind.INVOICE:
        _add(errors, 'document_type_code', 'Type code 386 is reserved for prepayment tax invoices.')

    if normalize_text(payload.currency_code).upper() != 'SAR':
        _add(errors, 'currency_code', 'ZATCA Phase 2 Saudi invoices should use SAR as the document currency unless a validated foreign-currency scenario is implemented.')
    if normalize_text(payload.tax_currency_code).upper() != 'SAR':
        _add(errors, 'tax_currency_code', 'TaxCurrencyCode must be SAR for Saudi VAT invoices.')

    seller_vat = _normalized_vat(_get(payload.seller, 'vat_number'))
    if not seller_vat:
        _add(errors, 'seller.vat_number', 'Seller VAT number is required.')
    elif not SAUDI_VAT_RE.fullmatch(seller_vat):
        _add(errors, 'seller.vat_number', 'Seller VAT number must contain 15 digits, start with 3 and end with 3.')
    validate_saudi_party_address(errors, 'seller', payload.seller, standard_required=True)

    if payload.invoice_profile == ZatcaInvoiceProfile.STANDARD:
        buyer = payload.buyer
        if buyer is None:
            _add(errors, 'buyer', 'Buyer is required for standard B2B tax invoices and notes.')
        else:
            validate_saudi_party_address(errors, 'buyer', buyer, standard_required=True)
            buyer_vat = _normalized_vat(_get(buyer, 'vat_number'))
            # Buyer VAT may be absent for some allowed cases, but if supplied it must be valid.
            if buyer_vat and not SAUDI_VAT_RE.fullmatch(buyer_vat):
                _add(errors, 'buyer.vat_number', 'Buyer VAT number format is invalid.')

    if payload.invoice_kind in {ZatcaInvoiceKind.CREDIT_NOTE, ZatcaInvoiceKind.DEBIT_NOTE}:
        if not normalize_text(payload.previous_invoice_number):
            _add(errors, 'previous_invoice_number', 'Credit/debit notes must reference the original invoice number.')
        if not normalize_text(payload.note_reason):
            _add(errors, 'note_reason', 'Credit/debit notes must include an adjustment reason/instruction note.')

    if payload.invoice_profile == ZatcaInvoiceProfile.STANDARD and payload.invoice_kind == ZatcaInvoiceKind.INVOICE and not normalize_text(payload.supply_date):
        _add(errors, 'supply_date', 'Supply/delivery date is required for standard tax invoice clearance scenarios.')

    for index, adjustment in enumerate(payload.document_adjustments or [], start=1):
        amount = _money(_get(adjustment, 'amount', '0'))
        vat = _money(_get(adjustment, 'tax_amount', '0'))
        category = str(_get(adjustment, 'vat_category', 'standard') or '').strip().lower()
        rate = _money(_get(adjustment, 'vat_rate', '0'))
        if amount <= Decimal('0.00'):
            _add(errors, f'document_adjustments[{index}].amount', 'Document allowance/charge amount must be positive.')
        if category not in VAT_CATEGORIES:
            _add(errors, f'document_adjustments[{index}].vat_category', 'Unsupported VAT category.')
        if category in {'standard', 'standard_rated', 'standard-rated'} and rate != Decimal('15.00'):
            _add(errors, f'document_adjustments[{index}].vat_rate', 'Standard-rated document adjustments must use 15.00% VAT.')
        expected_vat = (amount * rate / Decimal('100')).quantize(Decimal('0.01'))
        if vat != expected_vat:
            _add(errors, f'document_adjustments[{index}].tax_amount', 'Adjustment VAT must equal amount × VAT rate.')

    reference_total = Decimal('0.00')
    for index, reference in enumerate(payload.prepayment_references or [], start=1):
        amount = _money(_get(reference, 'amount_applied', '0'))
        taxable = _money(_get(reference, 'taxable_applied', '0'))
        vat = _money(_get(reference, 'vat_applied', '0'))
        if normalize_text(_get(reference, 'document_type_code')) != '386':
            _add(errors, f'prepayment_references[{index}].document_type_code', 'Applied prepayment reference must use document type code 386.')
        if not normalize_text(_get(reference, 'document_number')):
            _add(errors, f'prepayment_references[{index}].document_number', 'Applied prepayment source document number is required.')
        if amount <= Decimal('0.00') or taxable + vat != amount:
            _add(errors, f'prepayment_references[{index}].amount_applied', 'Applied amount must be positive and equal taxable_applied + vat_applied.')
        category = str(_get(reference, 'vat_category', 'standard') or '').strip().lower()
        rate = _money(_get(reference, 'vat_rate', '0'))
        if category not in VAT_CATEGORIES:
            _add(errors, f'prepayment_references[{index}].vat_category', 'Unsupported prepayment VAT category.')
        standard = category in {'standard', 'standard_rated', 'standard-rated'}
        if not standard and rate != Decimal('0.00'):
            _add(errors, f'prepayment_references[{index}].vat_rate', 'Zero-rated, exempt and out-of-scope prepayment VAT categories must use 0%.')
        if standard and rate <= Decimal('0.00'):
            _add(errors, f'prepayment_references[{index}].vat_rate', 'Standard-rated prepayment VAT must use a positive rate.')
        if vat != (taxable * rate / Decimal('100')).quantize(Decimal('0.01')):
            _add(errors, f'prepayment_references[{index}].vat_applied', 'Prepayment VAT must equal taxable_applied × vat_rate ÷ 100.')
        reference_total += amount
    reference_total = reference_total.quantize(Decimal('0.01'))
    if document_type_code == '386' and payload.prepayment_references:
        _add(errors, 'prepayment_references', 'A type-code 386 prepayment invoice cannot apply another prepayment.')
    if _money(payload.prepaid_amount) != reference_total:
        _add(errors, 'prepaid_amount', 'PrepaidAmount must equal the sum of applied prepayment references.')
    if _money(payload.payable_amount) != (_money(payload.total_amount) - _money(payload.prepaid_amount)).quantize(Decimal('0.01')):
        _add(errors, 'payable_amount', 'PayableAmount must equal TaxInclusiveAmount less PrepaidAmount.')

    for index, line in enumerate(payload.lines or [], start=1):
        category = str(_get(line, 'vat_category', 'standard') or '').strip().lower()
        if category not in VAT_CATEGORIES:
            _add(errors, f'lines[{index}].vat_category', f'Unsupported VAT category {category!r}.')
        rate = _money(_get(line, 'vat_rate', '0'))
        if category in {'standard', 'standard_rated', 'standard-rated'} and rate != Decimal('15.00'):
            _add(errors, f'lines[{index}].vat_rate', 'Standard Saudi VAT category should use 15.00%.')
        if category in {'zero_rated', 'zero-rated', 'zero', 'exempt', 'out_of_scope', 'out-of-scope', 'outside_scope'} and rate < Decimal('0.00'):
            _add(errors, f'lines[{index}].vat_rate', 'VAT rate cannot be negative.')
        quantity = _money(_get(line, 'quantity', '0'))
        unit_price = _money(_get(line, 'unit_price', '0'))
        net_amount = _money(_get(line, 'net_amount', '0'))
        if quantity <= Decimal('0.00'):
            _add(errors, f'lines[{index}].quantity', 'Quantity must be greater than zero.')
        if unit_price < Decimal('0.00') or net_amount < Decimal('0.00'):
            _add(errors, f'lines[{index}].amounts', 'Line prices and net amounts cannot be negative.')
        if not normalize_text(_get(line, 'description')):
            _add(errors, f'lines[{index}].description', 'Item description/name is required.')

    return errors


def list_phase2_test_scenarios() -> list[dict[str, Any]]:
    return [scenario.as_dict() for scenario in PHASE2_SCENARIOS]


def identify_payload_scenario(payload: CanonicalInvoicePayload) -> str:
    for scenario in PHASE2_SCENARIOS:
        if payload.invoice_kind == scenario.invoice_kind and payload.invoice_profile == scenario.invoice_profile:
            return scenario.key
    return 'custom'
