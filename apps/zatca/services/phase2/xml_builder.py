from __future__ import annotations

import base64
import re
from collections import OrderedDict
from decimal import Decimal, ROUND_HALF_UP
from typing import Any

from lxml import etree

from apps.zatca.enums import ZatcaInvoiceKind, ZatcaInvoiceProfile
from apps.zatca.services.shared.payloads import CanonicalInvoicePayload
from apps.zatca.services.phase2.ubl21 import (
    NSMAP,
    UBL_VERSION,
    ZATCA_CUSTOMIZATION_ID,
    ZATCA_PROFILE_ID,
)
DEFAULT_PREVIOUS_INVOICE_HASH = base64.b64encode(
    b'5feceb66ffc86f38d952786c6d696c79c2dbc239dd4e91b46729d73a27fb57e9'
).decode('ascii')

VAT_CATEGORY_META = {
    'S': {'rate_required': True, 'reason_code': '', 'reason': ''},
    'Z': {'rate_required': True, 'reason_code': 'VATEX-SA-32', 'reason': 'Zero rated goods or services'},
    'E': {'rate_required': True, 'reason_code': 'VATEX-SA-29', 'reason': 'Financial services mentioned in Article 29 of the VAT Regulations'},
    'O': {'rate_required': True, 'reason_code': 'VATEX-SA-OOS', 'reason': 'Outside scope of VAT'},
}


def _cbc(parent, tag: str, value, **attrs) -> etree._Element:
    el = etree.SubElement(
        parent,
        etree.QName(NSMAP['cbc'], tag),
        **{k: str(v) for k, v in attrs.items() if v not in (None, '')},
    )
    el.text = '' if value in (None, '') else str(value)
    return el


def _cac(parent, tag: str) -> etree._Element:
    return etree.SubElement(parent, etree.QName(NSMAP['cac'], tag))


def _as_decimal(value) -> Decimal:
    try:
        return Decimal(str(value if value not in (None, '') else '0'))
    except Exception:
        return Decimal('0')


def _money(value) -> str:
    return str(_as_decimal(value).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP))


def _positive_money(value) -> bool:
    return _as_decimal(value) > Decimal('0.00')


def _party_get(payload_party, key: str, default=''):
    if payload_party is None:
        return default
    if isinstance(payload_party, dict):
        return payload_party.get(key, default)
    return getattr(payload_party, key, default)


def _line_get(line, key: str, default=None):
    if isinstance(line, dict):
        return line.get(key, default)
    return getattr(line, key, default)


def _metadata_get(payload: CanonicalInvoicePayload, key: str, default: Any = '') -> Any:
    metadata = getattr(payload, 'metadata', None)
    if isinstance(metadata, dict):
        return metadata.get(key, default)
    for ref in getattr(payload, 'references', []) or []:
        ref_type = _line_get(ref, 'reference_type', '')
        if str(ref_type or '').strip().lower() == key:
            return _line_get(ref, 'value', default)
    return default


def _category_id(value) -> str:
    normalized = str(value or 'standard').strip().lower()
    return {
        'standard': 'S',
        'standard_rated': 'S',
        'standard-rated': 'S',
        's': 'S',
        'zero_rated': 'Z',
        'zero-rated': 'Z',
        'zero': 'Z',
        'z': 'Z',
        'exempt': 'E',
        'exemption': 'E',
        'e': 'E',
        'out_of_scope': 'O',
        'out-of-scope': 'O',
        'outside_scope': 'O',
        'o': 'O',
    }.get(normalized, 'S')


def _invoice_type_name(payload: CanonicalInvoicePayload) -> str:
    return '0200000' if payload.invoice_profile == ZatcaInvoiceProfile.SIMPLIFIED else '0100000'


def _normalize_currency(value: str | None) -> str:
    return str(value or 'SAR').strip().upper() or 'SAR'


def _line_count(payload: CanonicalInvoicePayload) -> int:
    return len(list(payload.lines or [])) + len(list(payload.prepayment_references or []))


def _invoice_type_code(payload: CanonicalInvoicePayload) -> str:
    explicit = str(getattr(payload, 'document_type_code', '') or '').strip()
    if explicit in {'388', '386', '381', '383'}:
        return explicit
    if payload.invoice_kind == ZatcaInvoiceKind.CREDIT_NOTE:
        return '381'
    if payload.invoice_kind == ZatcaInvoiceKind.DEBIT_NOTE:
        return '383'
    return '388'


def _document_ns(_payload: CanonicalInvoicePayload):
    # ZATCA SDK samples use the UBL Invoice document for invoices and tax notes,
    # differentiating credit/debit note behavior through InvoiceTypeCode.
    return 'Invoice', NSMAP


def _tax_scheme(parent):
    scheme = _cac(parent, 'TaxScheme')
    _cbc(scheme, 'ID', 'VAT')
    return scheme


def _doc_ref(parent, ref_id: str, uuid_value: str = ''):
    ref = _cac(parent, 'AdditionalDocumentReference')
    _cbc(ref, 'ID', ref_id)
    if uuid_value:
        _cbc(ref, 'UUID', uuid_value)
    return ref


def _add_address(parent, *, payload_party):
    postal = _cac(parent, 'PostalAddress')
    _cbc(postal, 'StreetName', _party_get(payload_party, 'address'))
    building_number = _party_get(payload_party, 'building_number')
    if building_number:
        _cbc(postal, 'BuildingNumber', building_number)
    district = _party_get(payload_party, 'district')
    if district:
        _cbc(postal, 'CitySubdivisionName', district)
    _cbc(postal, 'CityName', _party_get(payload_party, 'city'))
    _cbc(postal, 'PostalZone', _party_get(payload_party, 'postal_code'))
    country = _cac(postal, 'Country')
    _cbc(country, 'IdentificationCode', _party_get(payload_party, 'country_code', 'SA') or 'SA')
    return postal


def _add_party(parent, *, payload_party, require_tax_scheme: bool = True):
    party_agg = _cac(parent, 'Party')
    vat_number = _party_get(payload_party, 'vat_number')
    crn = _party_get(payload_party, 'commercial_registration_number')
    name = _party_get(payload_party, 'name')
    legal_name = _party_get(payload_party, 'legal_name') or name

    if crn:
        identification = _cac(party_agg, 'PartyIdentification')
        _cbc(identification, 'ID', crn, schemeID='CRN')

    _add_address(party_agg, payload_party=payload_party)

    if require_tax_scheme or vat_number:
        tax_scheme = _cac(party_agg, 'PartyTaxScheme')
        if vat_number:
            _cbc(tax_scheme, 'CompanyID', vat_number)
        _tax_scheme(tax_scheme)

    legal_entity = _cac(party_agg, 'PartyLegalEntity')
    _cbc(legal_entity, 'RegistrationName', legal_name)


def _add_simplified_customer_party(parent):
    party_agg = _cac(parent, 'Party')
    _add_address(party_agg, payload_party={'country_code': 'SA'})
    legal_entity = _cac(party_agg, 'PartyLegalEntity')
    _cbc(legal_entity, 'RegistrationName', 'B2C Customer')


def _pih_value(previous_invoice_hash: str) -> str:
    normalized = str(previous_invoice_hash or '').strip()
    if not normalized:
        return DEFAULT_PREVIOUS_INVOICE_HASH
    if re.fullmatch(r'[0-9a-fA-F]{64}', normalized):
        return base64.b64encode(bytes.fromhex(normalized)).decode('ascii')
    try:
        base64.b64decode(normalized, validate=True)
        return normalized
    except Exception:
        return base64.b64encode(normalized.encode('ascii', errors='ignore')).decode('ascii')


def _issue_time(value: str) -> str:
    raw = str(value or '').strip()
    if not raw:
        return ''
    if 'T' in raw:
        raw = raw.split('T', 1)[1]
    raw = re.sub(r'([+-]\d{2}:\d{2})$', 'Z', raw)
    raw = raw.rstrip('Z')
    raw = raw.split('.', 1)[0]
    if re.fullmatch(r'\d{2}:\d{2}:\d{2}', raw):
        return f'{raw}Z'
    return ''


def _group_tax_subtotals(payload: CanonicalInvoicePayload):
    grouped = OrderedDict()
    for line in payload.lines or []:
        category = _category_id(_line_get(line, 'vat_category', 'standard'))
        rate = _money(_line_get(line, 'vat_rate', Decimal('15.00')))
        key = (category, rate)
        if key not in grouped:
            grouped[key] = {'taxable_amount': Decimal('0.00'), 'tax_amount': Decimal('0.00')}
        grouped[key]['taxable_amount'] += _as_decimal(_line_get(line, 'net_amount', 0))
        grouped[key]['tax_amount'] += _as_decimal(_line_get(line, 'tax_amount', 0))
    for adjustment in payload.document_adjustments or []:
        category = _category_id(_line_get(adjustment, 'vat_category', 'standard'))
        rate = _money(_line_get(adjustment, 'vat_rate', Decimal('15.00')))
        key = (category, rate)
        if key not in grouped:
            grouped[key] = {'taxable_amount': Decimal('0.00'), 'tax_amount': Decimal('0.00')}
        sign = Decimal('1') if bool(_line_get(adjustment, 'is_charge', True)) else Decimal('-1')
        grouped[key]['taxable_amount'] += sign * _as_decimal(_line_get(adjustment, 'amount', 0))
        grouped[key]['tax_amount'] += sign * _as_decimal(_line_get(adjustment, 'tax_amount', 0))
    return grouped

def _add_tax_category(parent, *, category_id: str, percent: str):
    tax_category = _cac(parent, 'TaxCategory')
    _cbc(tax_category, 'ID', category_id)
    _cbc(tax_category, 'Percent', percent)
    meta = VAT_CATEGORY_META.get(category_id) or {}
    if meta.get('reason_code'):
        _cbc(tax_category, 'TaxExemptionReasonCode', meta['reason_code'])
    if meta.get('reason'):
        _cbc(tax_category, 'TaxExemptionReason', meta['reason'])
    _tax_scheme(tax_category)
    return tax_category


def _add_document_adjustments(root, *, payload: CanonicalInvoicePayload):
    currency = _normalize_currency(payload.currency_code)
    for row in payload.document_adjustments or []:
        adjustment = _cac(root, 'AllowanceCharge')
        is_charge = bool(_line_get(row, 'is_charge', True))
        _cbc(adjustment, 'ChargeIndicator', 'true' if is_charge else 'false')
        reason_code = str(_line_get(row, 'reason_code', '') or _line_get(row, 'allowance_charge_reason_code', '') or '').strip()
        if reason_code:
            _cbc(adjustment, 'AllowanceChargeReasonCode', reason_code)
        _cbc(adjustment, 'AllowanceChargeReason', _line_get(row, 'label', '') or _line_get(row, 'reason', '') or ('Document level charge' if is_charge else 'Document level allowance'))
        if str(_line_get(row, 'amount_type', '') or '') == '%':
            percentage = _line_get(row, 'value', _line_get(row, 'percentage', ''))
            if percentage != '':
                _cbc(adjustment, 'MultiplierFactorNumeric', percentage)
            base_amount = _line_get(row, 'base_amount', '')
            if base_amount != '':
                _cbc(adjustment, 'BaseAmount', _money(base_amount), currencyID=currency)
        _cbc(adjustment, 'Amount', _money(_line_get(row, 'amount', 0)), currencyID=currency)
        category = _cac(adjustment, 'TaxCategory')
        _cbc(category, 'ID', _category_id(_line_get(row, 'vat_category', 'standard')))
        _cbc(category, 'Percent', _money(_line_get(row, 'vat_rate', Decimal('15.00'))))
        _tax_scheme(category)


def _add_prepayment_adjustment_line(root, *, reference, index: int, currency: str):
    line_el = _cac(root, 'InvoiceLine')
    _cbc(line_el, 'ID', index)
    _cbc(line_el, 'InvoicedQuantity', '0.00', unitCode='PCE')
    _cbc(line_el, 'LineExtensionAmount', '0.00', currencyID=currency)
    doc_ref = _cac(line_el, 'DocumentReference')
    _cbc(doc_ref, 'ID', _line_get(reference, 'document_number', ''))
    issue_date = str(_line_get(reference, 'issue_date', '') or '').strip()
    if issue_date:
        _cbc(doc_ref, 'IssueDate', issue_date)
    issue_time = _issue_time(str(_line_get(reference, 'issue_time', '') or ''))
    if issue_time:
        _cbc(doc_ref, 'IssueTime', issue_time)
    _cbc(doc_ref, 'DocumentTypeCode', '386')
    tax_total = _cac(line_el, 'TaxTotal')
    _cbc(tax_total, 'TaxAmount', '0.00', currencyID=currency)
    _cbc(tax_total, 'RoundingAmount', '0.00', currencyID=currency)
    subtotal = _cac(tax_total, 'TaxSubtotal')
    _cbc(subtotal, 'TaxableAmount', _money(_line_get(reference, 'taxable_applied', 0)), currencyID=currency)
    _cbc(subtotal, 'TaxAmount', _money(_line_get(reference, 'vat_applied', 0)), currencyID=currency)
    category_id = _category_id(_line_get(reference, 'vat_category', 'standard'))
    _add_tax_category(subtotal, category_id=category_id, percent=_money(_line_get(reference, 'vat_rate', Decimal('15.00'))))
    item = _cac(line_el, 'Item')
    _cbc(item, 'Name', 'Prepayment adjustment')
    classified = _cac(item, 'ClassifiedTaxCategory')
    _cbc(classified, 'ID', category_id)
    _cbc(classified, 'Percent', _money(_line_get(reference, 'vat_rate', Decimal('15.00'))))
    _tax_scheme(classified)
    price = _cac(line_el, 'Price')
    _cbc(price, 'PriceAmount', '0.00', currencyID=currency)

def _add_payment_means(root, *, payload: CanonicalInvoicePayload):
    # ZATCA examples commonly use payment means 10 for cash/other. Credit/debit notes
    # need an instruction note/reason that explains the adjustment.
    payment = _cac(root, 'PaymentMeans')
    _cbc(payment, 'PaymentMeansCode', _metadata_get(payload, 'payment_means_code', '10'))
    if payload.invoice_kind in {ZatcaInvoiceKind.CREDIT_NOTE, ZatcaInvoiceKind.DEBIT_NOTE} and payload.note_reason:
        _cbc(payment, 'InstructionNote', payload.note_reason)


def _add_billing_reference(root, *, payload: CanonicalInvoicePayload):
    previous_number = str(payload.previous_invoice_number or '').strip()
    if not previous_number:
        return
    billing_ref = _cac(root, 'BillingReference')
    inv_ref = _cac(billing_ref, 'InvoiceDocumentReference')
    _cbc(inv_ref, 'ID', previous_number)


def build_phase2_xml(
    payload: CanonicalInvoicePayload,
    *,
    previous_invoice_hash: str = '',
    invoice_counter_value: int = 0,
    qr_base64: str = '',
) -> str:
    root_name, nsmap = _document_ns(payload)
    root_ns = nsmap[None]
    root = etree.Element(etree.QName(root_ns, root_name), nsmap=nsmap)

    currency = _normalize_currency(payload.currency_code)
    tax_currency = _normalize_currency(payload.tax_currency_code)

    _cbc(root, 'UBLVersionID', UBL_VERSION)
    _cbc(root, 'CustomizationID', ZATCA_CUSTOMIZATION_ID)
    _cbc(root, 'ProfileID', ZATCA_PROFILE_ID)
    _cbc(root, 'ID', payload.document_number)
    _cbc(root, 'UUID', payload.document_id)
    _cbc(root, 'IssueDate', payload.issue_date)
    issue_time = _issue_time(payload.issue_datetime)
    if issue_time:
        _cbc(root, 'IssueTime', issue_time)
    _cbc(root, 'InvoiceTypeCode', _invoice_type_code(payload), name=_invoice_type_name(payload))
    if payload.note_reason and payload.invoice_kind in {ZatcaInvoiceKind.CREDIT_NOTE, ZatcaInvoiceKind.DEBIT_NOTE}:
        _cbc(root, 'Note', payload.note_reason)
    _cbc(root, 'DocumentCurrencyCode', currency)
    _cbc(root, 'TaxCurrencyCode', tax_currency)
    _cbc(root, 'LineCountNumeric', _line_count(payload))

    buyer_reference = _metadata_get(payload, 'buyer_reference')
    if buyer_reference:
        _cbc(root, 'BuyerReference', buyer_reference)
    order_reference = _metadata_get(payload, 'order_reference')
    if order_reference:
        order_ref = _cac(root, 'OrderReference')
        _cbc(order_ref, 'ID', order_reference)

    _add_billing_reference(root, payload=payload)

    _doc_ref(root, 'ICV', uuid_value=str(int(invoice_counter_value or 0)))
    pih_ref = _cac(root, 'AdditionalDocumentReference')
    _cbc(pih_ref, 'ID', 'PIH')
    pih_attachment = _cac(pih_ref, 'Attachment')
    pih_embedded = etree.SubElement(
        pih_attachment,
        etree.QName(NSMAP['cbc'], 'EmbeddedDocumentBinaryObject'),
        mimeCode='text/plain',
    )
    pih_embedded.text = _pih_value(previous_invoice_hash)
    if qr_base64:
        qr_ref = _cac(root, 'AdditionalDocumentReference')
        _cbc(qr_ref, 'ID', 'QR')
        attachment = _cac(qr_ref, 'Attachment')
        embedded = etree.SubElement(attachment, etree.QName(NSMAP['cbc'], 'EmbeddedDocumentBinaryObject'), mimeCode='text/plain')
        embedded.text = qr_base64

    supplier = _cac(root, 'AccountingSupplierParty')
    _add_party(supplier, payload_party=payload.seller, require_tax_scheme=True)
    if payload.buyer is not None:
        customer = _cac(root, 'AccountingCustomerParty')
        _add_party(customer, payload_party=payload.buyer, require_tax_scheme=payload.invoice_profile == ZatcaInvoiceProfile.STANDARD)
    elif payload.invoice_profile == ZatcaInvoiceProfile.SIMPLIFIED:
        customer = _cac(root, 'AccountingCustomerParty')
        _add_simplified_customer_party(customer)

    if payload.supply_date:
        delivery = _cac(root, 'Delivery')
        _cbc(delivery, 'ActualDeliveryDate', payload.supply_date)

    _add_payment_means(root, payload=payload)
    _add_document_adjustments(root, payload=payload)

    if payload.tax_currency_code:
        tax_currency_total = _cac(root, 'TaxTotal')
        _cbc(tax_currency_total, 'TaxAmount', _money(payload.tax_amount), currencyID=tax_currency)

    tax_total = _cac(root, 'TaxTotal')
    _cbc(tax_total, 'TaxAmount', _money(payload.tax_amount), currencyID=currency)
    for (category_id, rate), values in _group_tax_subtotals(payload).items():
        tax_subtotal = _cac(tax_total, 'TaxSubtotal')
        _cbc(tax_subtotal, 'TaxableAmount', _money(values['taxable_amount']), currencyID=currency)
        _cbc(tax_subtotal, 'TaxAmount', _money(values['tax_amount']), currencyID=currency)
        _add_tax_category(tax_subtotal, category_id=category_id, percent=rate)

    legal_total = _cac(root, 'LegalMonetaryTotal')
    _cbc(legal_total, 'LineExtensionAmount', _money(payload.subtotal_amount), currencyID=currency)
    _cbc(legal_total, 'TaxExclusiveAmount', _money(_as_decimal(payload.subtotal_amount) + _as_decimal(payload.charge_total_amount) - _as_decimal(payload.discount_amount)), currencyID=currency)
    _cbc(legal_total, 'TaxInclusiveAmount', _money(payload.total_amount), currencyID=currency)
    _cbc(legal_total, 'AllowanceTotalAmount', _money(payload.discount_amount), currencyID=currency)
    if _positive_money(payload.charge_total_amount):
        _cbc(legal_total, 'ChargeTotalAmount', _money(payload.charge_total_amount), currencyID=currency)
    _cbc(legal_total, 'PrepaidAmount', _money(payload.prepaid_amount), currencyID=currency)
    _cbc(legal_total, 'PayableAmount', _money(payload.payable_amount), currencyID=currency)

    for line in payload.lines:
        line_el = _cac(root, 'InvoiceLine')
        _cbc(line_el, 'ID', _line_get(line, 'index', 1))
        unit_code = str(_line_get(line, 'unit_code', '') or 'EA').strip() or 'EA'
        _cbc(line_el, 'InvoicedQuantity', _line_get(line, 'quantity', 1), unitCode=unit_code)
        _cbc(line_el, 'LineExtensionAmount', _money(_line_get(line, 'net_amount', 0)), currencyID=currency)

        line_tax_total = _cac(line_el, 'TaxTotal')
        _cbc(line_tax_total, 'TaxAmount', _money(_line_get(line, 'tax_amount', 0)), currencyID=currency)
        _cbc(line_tax_total, 'RoundingAmount', _money(_line_get(line, 'gross_amount', 0)), currencyID=currency)

        item = _cac(line_el, 'Item')
        _cbc(item, 'Name', _line_get(line, 'description', ''))
        item_code = str(_line_get(line, 'item_code', '') or '').strip()
        if item_code:
            seller_item = _cac(item, 'SellersItemIdentification')
            _cbc(seller_item, 'ID', item_code)
        category_id = _category_id(_line_get(line, 'vat_category', 'standard'))
        classified = _cac(item, 'ClassifiedTaxCategory')
        _cbc(classified, 'ID', category_id)
        _cbc(classified, 'Percent', _money(_line_get(line, 'vat_rate', Decimal('15.00'))))
        _tax_scheme(classified)

        price = _cac(line_el, 'Price')
        _cbc(price, 'PriceAmount', _money(_line_get(line, 'unit_price', 0)), currencyID=currency)
        _cbc(price, 'BaseQuantity', '1.00', unitCode=unit_code)
        line_discount = _line_get(line, 'discount_amount', 0)
        if _positive_money(line_discount):
            allowance = _cac(price, 'AllowanceCharge')
            _cbc(allowance, 'ChargeIndicator', 'false')
            _cbc(allowance, 'AllowanceChargeReason', _line_get(line, 'discount_reason', 'Line discount'))
            _cbc(allowance, 'Amount', _money(line_discount), currencyID=currency)

    for offset, reference in enumerate(payload.prepayment_references or [], start=1):
        _add_prepayment_adjustment_line(root, reference=reference, index=len(payload.lines or []) + offset, currency=currency)

    return etree.tostring(root, encoding='utf-8', xml_declaration=True, pretty_print=True).decode('utf-8')


def replace_qr_document_reference(xml_content: str, qr_base64: str) -> str:
    root = etree.fromstring(xml_content.encode('utf-8'), parser=etree.XMLParser(remove_blank_text=True))
    qr_refs = root.xpath("./*[local-name()='AdditionalDocumentReference'][*[local-name()='ID' and normalize-space(text())='QR']]")
    for ref in qr_refs:
        parent = ref.getparent()
        if parent is not None:
            parent.remove(ref)

    if not qr_base64:
        return etree.tostring(root, encoding='utf-8', xml_declaration=True, pretty_print=True).decode('utf-8')

    qr_ref = etree.Element(etree.QName(NSMAP['cac'], 'AdditionalDocumentReference'))
    _cbc(qr_ref, 'ID', 'QR')
    attachment = _cac(qr_ref, 'Attachment')
    embedded = etree.SubElement(attachment, etree.QName(NSMAP['cbc'], 'EmbeddedDocumentBinaryObject'), mimeCode='text/plain')
    embedded.text = qr_base64

    insert_before = root.xpath(
        "./*[local-name()='Signature' or local-name()='AccountingSupplierParty' or "
        "local-name()='AccountingCustomerParty' or local-name()='Delivery' or "
        "local-name()='PaymentMeans' or local-name()='AllowanceCharge' or "
        "local-name()='TaxTotal' or local-name()='LegalMonetaryTotal' or local-name()='InvoiceLine']"
    )
    if insert_before:
        root.insert(root.index(insert_before[0]), qr_ref)
    else:
        root.append(qr_ref)
    return etree.tostring(root, encoding='utf-8', xml_declaration=True, pretty_print=True).decode('utf-8')
