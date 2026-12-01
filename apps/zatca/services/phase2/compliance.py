from __future__ import annotations

from decimal import Decimal
import re

from apps.zatca.enums import ZatcaInvoiceKind, ZatcaInvoiceProfile
from apps.zatca.services.shared.helpers import money, normalize_text
from apps.zatca.services.phase2.data_dictionary import validate_data_dictionary_payload
from apps.zatca.services.shared.payloads import CanonicalInvoicePayload


def validate_phase2_payload(payload: CanonicalInvoicePayload) -> dict:
    errors: dict[str, list[str]] = {}

    def add(field: str, message: str):
        errors.setdefault(field, []).append(message)

    def get_value(item, field: str, default=''):
        if item is None:
            return default
        if isinstance(item, dict):
            return item.get(field, default)
        return getattr(item, field, default)

    if not normalize_text(payload.document_id):
        add('document_id', 'Document UUID is required for Phase 2.')
    if not normalize_text(payload.document_number):
        add('document_number', 'Document number is required for Phase 2.')
    if not normalize_text(payload.issue_date):
        add('issue_date', 'Issue date is required for Phase 2.')
    if not normalize_text(payload.issue_datetime):
        add('issue_datetime', 'Issue datetime is required for Phase 2.')
    if not payload.lines:
        add('lines', 'At least one invoice line is required.')

    seller = payload.seller
    if not normalize_text(get_value(seller, 'name')) and not normalize_text(get_value(seller, 'legal_name')):
        add('seller.name', 'Seller name is required.')
    if not normalize_text(get_value(seller, 'vat_number')):
        add('seller.vat_number', 'Seller VAT number is required.')
    if not normalize_text(get_value(seller, 'address')):
        add('seller.address', 'Seller address is required.')
    if not normalize_text(get_value(seller, 'building_number')):
        add('seller.building_number', 'Seller building number is required for ZATCA Phase 2.')
    elif not re.fullmatch(r'\d{4}', normalize_text(get_value(seller, 'building_number'))):
        add('seller.building_number', 'Seller building number must be 4 digits.')
    if not normalize_text(get_value(seller, 'district')):
        add('seller.district', 'Seller district is required for ZATCA Phase 2.')
    if not normalize_text(get_value(seller, 'city')):
        add('seller.city', 'Seller city is required.')
    if not normalize_text(get_value(seller, 'postal_code')):
        add('seller.postal_code', 'Seller postal code is required for ZATCA Phase 2.')
    elif not re.fullmatch(r'\d{5}', normalize_text(get_value(seller, 'postal_code'))):
        add('seller.postal_code', 'Seller postal code must be 5 digits.')
    if not normalize_text(get_value(seller, 'country_code')):
        add('seller.country_code', 'Seller country code is required.')

    buyer = payload.buyer
    if payload.invoice_profile == ZatcaInvoiceProfile.STANDARD:
        if payload.invoice_kind == ZatcaInvoiceKind.INVOICE and not normalize_text(payload.supply_date):
            add('supply_date', 'Supply date is required for standard tax invoices.')
        if buyer is None:
            add('buyer', 'Buyer is required for standard tax invoices and notes.')
        else:
            if not normalize_text(get_value(buyer, 'name')) and not normalize_text(get_value(buyer, 'legal_name')):
                add('buyer.name', 'Buyer name is required for standard tax invoices and notes.')
            if not normalize_text(get_value(buyer, 'address')):
                add('buyer.address', 'Buyer address is required for standard tax invoices and notes.')
            if not normalize_text(get_value(buyer, 'building_number')):
                add('buyer.building_number', 'Buyer building number is required for standard tax invoices and notes.')
            elif not re.fullmatch(r'\d{4}', normalize_text(get_value(buyer, 'building_number'))):
                add('buyer.building_number', 'Buyer building number must be 4 digits.')
            if not normalize_text(get_value(buyer, 'district')):
                add('buyer.district', 'Buyer district is required for standard tax invoices and notes.')
            if not normalize_text(get_value(buyer, 'city')):
                add('buyer.city', 'Buyer city is required for standard tax invoices and notes.')
            if not normalize_text(get_value(buyer, 'postal_code')):
                add('buyer.postal_code', 'Buyer postal code is required for standard tax invoices and notes.')
            elif not re.fullmatch(r'\d{5}', normalize_text(get_value(buyer, 'postal_code'))):
                add('buyer.postal_code', 'Buyer postal code must be 5 digits.')
            if not normalize_text(get_value(buyer, 'country_code')):
                add('buyer.country_code', 'Buyer country code is required for standard tax invoices and notes.')

    subtotal = money(payload.subtotal_amount)
    tax = money(payload.tax_amount)
    total = money(payload.total_amount)
    payable = money(payload.payable_amount)
    discount = money(payload.discount_amount)

    line_net_sum = sum((money(get_value(line, 'net_amount')) for line in payload.lines), Decimal('0.00'))
    line_tax_sum = sum((money(get_value(line, 'tax_amount')) for line in payload.lines), Decimal('0.00'))
    line_gross_sum = sum((money(get_value(line, 'gross_amount')) for line in payload.lines), Decimal('0.00'))

    if subtotal != line_net_sum:
        add('subtotal_amount', f'Subtotal amount {subtotal} does not match line net amount sum {line_net_sum}.')
    if tax != line_tax_sum:
        add('tax_amount', f'Tax amount {tax} does not match line tax amount sum {line_tax_sum}.')
    if total != subtotal + tax - discount:
        add('total_amount', f'Total amount {total} does not match subtotal + tax - discount ({subtotal + tax - discount}).')
    if payable != total:
        add('payable_amount', f'Payable amount {payable} does not match total amount {total}.')
    if line_gross_sum != subtotal + tax:
        add('lines.gross_amount', f'Line gross amount sum {line_gross_sum} does not match subtotal + tax ({subtotal + tax}).')

    for idx, line in enumerate(payload.lines, start=1):
        if not normalize_text(get_value(line, 'description')):
            add(f'lines[{idx}].description', 'Line description is required.')
        if money(get_value(line, 'quantity')) <= Decimal('0.00'):
            add(f'lines[{idx}].quantity', 'Line quantity must be greater than zero.')
        if money(get_value(line, 'unit_price')) < Decimal('0.00'):
            add(f'lines[{idx}].unit_price', 'Line unit price cannot be negative.')
        if money(get_value(line, 'net_amount')) < Decimal('0.00'):
            add(f'lines[{idx}].net_amount', 'Line net amount cannot be negative.')
        if money(get_value(line, 'tax_amount')) < Decimal('0.00'):
            add(f'lines[{idx}].tax_amount', 'Line tax amount cannot be negative.')
        if money(get_value(line, 'gross_amount')) != money(get_value(line, 'net_amount')) + money(get_value(line, 'tax_amount')):
            add(f'lines[{idx}].gross_amount', 'Line gross amount must equal net amount + tax amount.')
        if money(get_value(line, 'vat_rate')) < Decimal('0.00'):
            add(f'lines[{idx}].vat_rate', 'VAT rate cannot be negative.')


    data_dictionary_errors = validate_data_dictionary_payload(payload)
    for field, messages in data_dictionary_errors.items():
        for message in messages:
            add(field, message)

    return errors
