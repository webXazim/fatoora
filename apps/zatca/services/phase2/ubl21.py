from __future__ import annotations

from dataclasses import dataclass


UBL_VERSION = '2.1'
ZATCA_PROFILE_ID = 'reporting:1.0'
ZATCA_CUSTOMIZATION_ID = 'urn:cen.eu:en16931:2017#compliant#urn:zatca:taxinvoice:1.0'

INVOICE_NAMESPACE = 'urn:oasis:names:specification:ubl:schema:xsd:Invoice-2'
CBC_NAMESPACE = 'urn:oasis:names:specification:ubl:schema:xsd:CommonBasicComponents-2'
CAC_NAMESPACE = 'urn:oasis:names:specification:ubl:schema:xsd:CommonAggregateComponents-2'
EXT_NAMESPACE = 'urn:oasis:names:specification:ubl:schema:xsd:CommonExtensionComponents-2'
DS_NAMESPACE = 'http://www.w3.org/2000/09/xmldsig#'

NSMAP = {
    None: INVOICE_NAMESPACE,
    'cac': CAC_NAMESPACE,
    'cbc': CBC_NAMESPACE,
    'ext': EXT_NAMESPACE,
    'ds': DS_NAMESPACE,
}

VALID_INVOICE_TYPE_CODES = {'388', '381', '383'}
VALID_INVOICE_TYPE_NAMES = {'0100000', '0200000'}
VALID_VAT_CATEGORY_IDS = {'S', 'Z', 'E', 'O'}

# Root-level UBL Invoice element sequence used by the local validator.
# It is intentionally focused on elements emitted by this application, so it
# catches ordering mistakes before SDK/XSD checks without pretending to be a full
# replacement for the official ZATCA SDK.
SUPPORTED_INVOICE_CHILD_ORDER = (
    'UBLExtensions',
    'UBLVersionID',
    'CustomizationID',
    'ProfileID',
    'ID',
    'UUID',
    'IssueDate',
    'IssueTime',
    'DueDate',
    'InvoiceTypeCode',
    'Note',
    'TaxPointDate',
    'DocumentCurrencyCode',
    'TaxCurrencyCode',
    'LineCountNumeric',
    'BuyerReference',
    'OrderReference',
    'BillingReference',
    'DespatchDocumentReference',
    'ReceiptDocumentReference',
    'ContractDocumentReference',
    'AdditionalDocumentReference',
    'Signature',
    'AccountingSupplierParty',
    'AccountingCustomerParty',
    'Delivery',
    'PaymentMeans',
    'PaymentTerms',
    'AllowanceCharge',
    'TaxTotal',
    'LegalMonetaryTotal',
    'InvoiceLine',
)


@dataclass(frozen=True, slots=True)
class Ubl21Profile:
    version: str = UBL_VERSION
    customization_id: str = ZATCA_CUSTOMIZATION_ID
    profile_id: str = ZATCA_PROFILE_ID
    invoice_namespace: str = INVOICE_NAMESPACE


def ubl_profile_payload() -> dict[str, str]:
    return {
        'ubl_version': UBL_VERSION,
        'customization_id': ZATCA_CUSTOMIZATION_ID,
        'profile_id': ZATCA_PROFILE_ID,
        'invoice_namespace': INVOICE_NAMESPACE,
        'standard_invoice_type_name': '0100000',
        'simplified_invoice_type_name': '0200000',
    }
