from __future__ import annotations

import base64
import re
from decimal import Decimal

from lxml import etree

from apps.zatca.enums import ZatcaInvoiceProfile
from apps.zatca.services.phase2.ubl21 import (
    CAC_NAMESPACE,
    CBC_NAMESPACE,
    EXT_NAMESPACE,
    INVOICE_NAMESPACE,
    SUPPORTED_INVOICE_CHILD_ORDER,
    UBL_VERSION,
    VALID_INVOICE_TYPE_CODES,
    VALID_INVOICE_TYPE_NAMES,
    ZATCA_CUSTOMIZATION_ID,
    ZATCA_PROFILE_ID,
)


NSMAP = {
    'inv': INVOICE_NAMESPACE,
    'cbc': CBC_NAMESPACE,
    'cac': CAC_NAMESPACE,
    'ext': EXT_NAMESPACE,
}

REQUIRED_COMMON_PATHS = [
    ("/inv:Invoice/cbc:UBLVersionID", "Missing UBLVersionID."),
    ("/inv:Invoice/cbc:CustomizationID", "Missing CustomizationID."),
    ("/inv:Invoice/cbc:ProfileID", "Missing ProfileID."),
    ("/inv:Invoice/cbc:ID", "Missing invoice ID/document number."),
    ("/inv:Invoice/cbc:UUID", "Missing invoice UUID."),
    ("/inv:Invoice/cbc:IssueDate", "Missing IssueDate."),
    ("/inv:Invoice/cbc:InvoiceTypeCode", "Missing InvoiceTypeCode."),
    ("/inv:Invoice/cbc:DocumentCurrencyCode", "Missing DocumentCurrencyCode."),
    ("/inv:Invoice/cbc:TaxCurrencyCode", "Missing TaxCurrencyCode."),
    ("/inv:Invoice/cac:AdditionalDocumentReference[cbc:ID='ICV']/cbc:UUID", "Missing ICV additional document reference."),
    ("/inv:Invoice/cac:AdditionalDocumentReference[cbc:ID='PIH']/cac:Attachment/cbc:EmbeddedDocumentBinaryObject", "Missing PIH previous invoice hash reference."),
    ("/inv:Invoice/cac:AccountingSupplierParty/cac:Party/cac:PartyTaxScheme/cbc:CompanyID", "Missing supplier VAT number."),
    ("/inv:Invoice/cac:AccountingSupplierParty/cac:Party/cac:PartyLegalEntity/cbc:RegistrationName", "Missing supplier legal registration name."),
    ("/inv:Invoice/cac:AccountingSupplierParty/cac:Party/cac:PostalAddress/cbc:BuildingNumber", "Missing supplier building number."),
    ("/inv:Invoice/cac:AccountingSupplierParty/cac:Party/cac:PostalAddress/cbc:CitySubdivisionName", "Missing supplier district/city subdivision."),
    ("/inv:Invoice/cac:AccountingSupplierParty/cac:Party/cac:PostalAddress/cbc:CityName", "Missing supplier city."),
    ("/inv:Invoice/cac:AccountingSupplierParty/cac:Party/cac:PostalAddress/cbc:PostalZone", "Missing supplier postal code."),
    ("/inv:Invoice/cac:PaymentMeans/cbc:PaymentMeansCode", "Missing payment means code."),
    ("/inv:Invoice/cac:TaxTotal/cbc:TaxAmount", "Missing tax total."),
    ("/inv:Invoice/cac:LegalMonetaryTotal/cbc:LineExtensionAmount", "Missing line extension total."),
    ("/inv:Invoice/cac:LegalMonetaryTotal/cbc:TaxExclusiveAmount", "Missing tax exclusive total."),
    ("/inv:Invoice/cac:LegalMonetaryTotal/cbc:TaxInclusiveAmount", "Missing tax inclusive total."),
    ("/inv:Invoice/cac:LegalMonetaryTotal/cbc:PayableAmount", "Missing payable amount."),
    ("/inv:Invoice/cbc:LineCountNumeric", "Missing LineCountNumeric."),
    ("/inv:Invoice/cac:InvoiceLine", "Missing invoice lines."),
]

REQUIRED_STANDARD_PATHS = [
    ("/inv:Invoice/cac:AccountingCustomerParty/cac:Party/cac:PartyLegalEntity/cbc:RegistrationName", "Standard tax invoice requires buyer registration name."),
    ("/inv:Invoice/cac:AccountingCustomerParty/cac:Party/cac:PostalAddress/cbc:BuildingNumber", "Standard tax invoice requires buyer building number."),
    ("/inv:Invoice/cac:AccountingCustomerParty/cac:Party/cac:PostalAddress/cbc:CitySubdivisionName", "Standard tax invoice requires buyer district/city subdivision."),
    ("/inv:Invoice/cac:AccountingCustomerParty/cac:Party/cac:PostalAddress/cbc:CityName", "Standard tax invoice requires buyer city."),
    ("/inv:Invoice/cac:AccountingCustomerParty/cac:Party/cac:PostalAddress/cbc:PostalZone", "Standard tax invoice requires buyer postal code."),
]


def _has_text(node) -> bool:
    if node is None:
        return False
    if isinstance(node, str):
        return bool(node.strip())
    return bool(''.join(node.itertext()).strip())


def _text(root, xpath: str) -> str:
    return str(root.xpath(f'string({xpath})', namespaces=NSMAP) or '').strip()


def _decimal_text(root, xpath: str) -> Decimal:
    try:
        return Decimal(_text(root, xpath) or '0').quantize(Decimal('0.01'))
    except Exception:
        return Decimal('0.00')


def _validate_base64(value: str, label: str, errors: list[str]) -> None:
    try:
        base64.b64decode(str(value or '').strip(), validate=True)
    except Exception:
        errors.append(f'{label} must be valid base64 text.')


def _validate_monetary_consistency(root, errors: list[str]) -> None:
    line_sum = Decimal('0.00')
    for node in root.xpath('/inv:Invoice/cac:InvoiceLine/cbc:LineExtensionAmount/text()', namespaces=NSMAP):
        try:
            line_sum += Decimal(str(node)).quantize(Decimal('0.01'))
        except Exception:
            errors.append(f'Invoice line extension amount {node!r} is not a valid decimal.')
    legal_line = _decimal_text(root, '/inv:Invoice/cac:LegalMonetaryTotal/cbc:LineExtensionAmount')
    if line_sum != legal_line:
        errors.append(f'LegalMonetaryTotal LineExtensionAmount {legal_line} does not match sum of InvoiceLine amounts {line_sum}.')

    tax_total = _decimal_text(root, '/inv:Invoice/cac:TaxTotal[last()]/cbc:TaxAmount')
    tax_exclusive = _decimal_text(root, '/inv:Invoice/cac:LegalMonetaryTotal/cbc:TaxExclusiveAmount')
    tax_inclusive = _decimal_text(root, '/inv:Invoice/cac:LegalMonetaryTotal/cbc:TaxInclusiveAmount')
    if tax_exclusive + tax_total != tax_inclusive:
        errors.append(f'TaxInclusiveAmount {tax_inclusive} must equal TaxExclusiveAmount {tax_exclusive} plus TaxAmount {tax_total}.')


def _validate_note_references(root, invoice_type: str, errors: list[str]) -> None:
    if invoice_type not in {'381', '383'}:
        return
    if not _text(root, '/inv:Invoice/cac:BillingReference/cac:InvoiceDocumentReference/cbc:ID'):
        errors.append('Credit/debit note XML must include BillingReference to the original invoice.')
    if not (_text(root, '/inv:Invoice/cbc:Note') or _text(root, '/inv:Invoice/cac:PaymentMeans/cbc:InstructionNote')):
        errors.append('Credit/debit note XML must include a note or payment instruction reason.')


def _local_name(node: etree._Element) -> str:
    return etree.QName(node).localname


def _validate_root_namespaces(root: etree._Element, errors: list[str]) -> None:
    if etree.QName(root).namespace != INVOICE_NAMESPACE:
        errors.append('Root namespace must be UBL Invoice-2.')
    namespace_values = set(root.nsmap.values())
    if CBC_NAMESPACE not in namespace_values:
        errors.append('XML must declare the UBL CommonBasicComponents namespace.')
    if CAC_NAMESPACE not in namespace_values:
        errors.append('XML must declare the UBL CommonAggregateComponents namespace.')


def _validate_supported_ubl_order(root: etree._Element, errors: list[str]) -> None:
    order_map = {name: index for index, name in enumerate(SUPPORTED_INVOICE_CHILD_ORDER)}
    last_index = -1
    for child in root:
        name = _local_name(child)
        if name not in order_map:
            continue
        current = order_map[name]
        if current < last_index:
            errors.append(f'UBL Invoice element {name} is out of sequence for the local ZATCA UBL 2.1 builder.')
            return
        last_index = current


def _validate_invoice_lines(root: etree._Element, errors: list[str]) -> None:
    lines = root.xpath('/inv:Invoice/cac:InvoiceLine', namespaces=NSMAP)
    line_count = _text(root, '/inv:Invoice/cbc:LineCountNumeric')
    if line_count:
        try:
            if int(Decimal(line_count)) != len(lines):
                errors.append(f'LineCountNumeric {line_count} does not match InvoiceLine count {len(lines)}.')
        except Exception:
            errors.append('LineCountNumeric must be an integer.')
    for idx, line in enumerate(lines, start=1):
        if not str(line.xpath('string(cbc:ID)', namespaces=NSMAP)).strip():
            errors.append(f'InvoiceLine {idx} is missing ID.')
        if not str(line.xpath('string(cbc:InvoicedQuantity)', namespaces=NSMAP)).strip():
            errors.append(f'InvoiceLine {idx} is missing InvoicedQuantity.')
        if not str(line.xpath('string(cac:Item/cbc:Name)', namespaces=NSMAP)).strip():
            errors.append(f'InvoiceLine {idx} is missing Item Name.')
        if not str(line.xpath('string(cac:Price/cbc:PriceAmount)', namespaces=NSMAP)).strip():
            errors.append(f'InvoiceLine {idx} is missing PriceAmount.')


def _validate_tax_categories(root, errors: list[str]) -> None:
    valid_categories = {'S', 'Z', 'E', 'O'}
    for idx, line in enumerate(root.xpath('/inv:Invoice/cac:InvoiceLine', namespaces=NSMAP), start=1):
        category = str(line.xpath('string(cac:Item/cac:ClassifiedTaxCategory/cbc:ID)', namespaces=NSMAP)).strip()
        if category not in valid_categories:
            errors.append(f'InvoiceLine {idx} has invalid VAT category {category!r}.')
        percent = str(line.xpath('string(cac:Item/cac:ClassifiedTaxCategory/cbc:Percent)', namespaces=NSMAP)).strip()
        if not percent:
            errors.append(f'InvoiceLine {idx} is missing ClassifiedTaxCategory Percent.')
        if category in {'Z', 'E', 'O'}:
            # The document-level tax subtotal should carry the exemption reason.
            tax_category = root.xpath(f"/inv:Invoice/cac:TaxTotal/cac:TaxSubtotal/cac:TaxCategory[cbc:ID='{category}']", namespaces=NSMAP)
            if tax_category:
                reason = ''.join(tax_category[0].xpath('string(cbc:TaxExemptionReason)', namespaces=NSMAP)).strip()
                reason_code = ''.join(tax_category[0].xpath('string(cbc:TaxExemptionReasonCode)', namespaces=NSMAP)).strip()
                if not reason and not reason_code:
                    errors.append(f'VAT category {category} requires a tax exemption reason or reason code.')


def validate_zatca_xml_structure(xml_content: str, *, invoice_profile: str) -> list[str]:
    """Fast local guardrail for required ZATCA/UBL skeleton fields.

    This is not a replacement for ZATCA SDK validation or sandbox/simulation APIs;
    it prevents clearly incomplete payloads from reaching signing/transport.
    """
    try:
        root = etree.fromstring(str(xml_content or '').encode('utf-8'), parser=etree.XMLParser(remove_blank_text=True))
    except Exception as exc:
        return [f'XML cannot be parsed: {exc}']

    errors: list[str] = []
    if root.tag != f"{{{NSMAP['inv']}}}Invoice":
        errors.append('Root element must be UBL Invoice-2 Invoice.')
    _validate_root_namespaces(root, errors)
    _validate_supported_ubl_order(root, errors)

    required = list(REQUIRED_COMMON_PATHS)
    if str(invoice_profile or '') == ZatcaInvoiceProfile.STANDARD:
        required.extend(REQUIRED_STANDARD_PATHS)

    for xpath, message in required:
        nodes = root.xpath(xpath, namespaces=NSMAP)
        if not nodes:
            errors.append(message)
            continue
        if not any(_has_text(node) for node in nodes):
            errors.append(message)

    ubl_version = _text(root, '/inv:Invoice/cbc:UBLVersionID')
    customization_id = _text(root, '/inv:Invoice/cbc:CustomizationID')
    profile_id = _text(root, '/inv:Invoice/cbc:ProfileID')
    if ubl_version != UBL_VERSION:
        errors.append(f'UBLVersionID must be {UBL_VERSION}.')
    if customization_id != ZATCA_CUSTOMIZATION_ID:
        errors.append('CustomizationID must match the supported ZATCA EN16931 customization profile.')
    if profile_id != ZATCA_PROFILE_ID:
        errors.append(f'ProfileID must be {ZATCA_PROFILE_ID}.')

    invoice_type = _text(root, '/inv:Invoice/cbc:InvoiceTypeCode')
    invoice_type_name = _text(root, '/inv:Invoice/cbc:InvoiceTypeCode/@name')
    if invoice_type not in VALID_INVOICE_TYPE_CODES:
        errors.append('InvoiceTypeCode must be one of 388 invoice, 381 credit note, or 383 debit note.')
    if invoice_profile == ZatcaInvoiceProfile.STANDARD and invoice_type_name != '0100000':
        errors.append("Standard invoice profile requires InvoiceTypeCode name '0100000'.")
    if invoice_profile == ZatcaInvoiceProfile.SIMPLIFIED and invoice_type_name != '0200000':
        errors.append("Simplified invoice profile requires InvoiceTypeCode name '0200000'.")
    if invoice_type_name and invoice_type_name not in VALID_INVOICE_TYPE_NAMES:
        errors.append('InvoiceTypeCode name must be one of the supported ZATCA subtype names.')

    uuid = _text(root, '/inv:Invoice/cbc:UUID')
    if uuid and not re.fullmatch(r'[0-9a-fA-F-]{32,36}', uuid):
        errors.append('Invoice UUID should be a UUID-like value.')
    document_currency = _text(root, '/inv:Invoice/cbc:DocumentCurrencyCode')
    tax_currency = _text(root, '/inv:Invoice/cbc:TaxCurrencyCode')
    if document_currency != 'SAR':
        errors.append('DocumentCurrencyCode must be SAR for the currently supported Saudi VAT scenarios.')
    if tax_currency != 'SAR':
        errors.append('TaxCurrencyCode must be SAR.')

    pih = _text(root, "/inv:Invoice/cac:AdditionalDocumentReference[cbc:ID='PIH']/cac:Attachment/cbc:EmbeddedDocumentBinaryObject")
    if pih:
        _validate_base64(pih, 'PIH EmbeddedDocumentBinaryObject', errors)
    qr = _text(root, "/inv:Invoice/cac:AdditionalDocumentReference[cbc:ID='QR']/cac:Attachment/cbc:EmbeddedDocumentBinaryObject")
    if qr:
        _validate_base64(qr, 'QR EmbeddedDocumentBinaryObject', errors)

    _validate_note_references(root, invoice_type, errors)
    _validate_tax_categories(root, errors)
    _validate_invoice_lines(root, errors)
    _validate_monetary_consistency(root, errors)

    return errors
