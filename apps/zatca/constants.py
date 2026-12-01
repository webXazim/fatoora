from __future__ import annotations

DEFAULT_COUNTRY_CODE = "SA"
DEFAULT_CURRENCY_CODE = "SAR"
DEFAULT_TAX_CURRENCY_CODE = "SAR"

SUPPORTED_TAX_DOCUMENT_CODES = {
    "vat_invoice",
    "credit_note",
    "debit_note",
}

STANDARD_PROFILE_HINTS = {"standard", "tax", "b2b"}
SIMPLIFIED_PROFILE_HINTS = {"simplified", "b2c"}

PHASE1_SUPPORTED_OUTPUTS = {"pdf", "docx"}
PHASE2_SUPPORTED_OUTPUTS = {"xml", "pdf_a3"}

ALLOWED_VAT_CATEGORIES = {
    "standard",
    "zero_rated",
    "exempt",
    "outside_scope",
}

PREVIOUS_INVOICE_REFERENCE_KEYS = (
    "previous_invoice_number",
    "previous_invoice_id",
    "reference_invoice_number",
    "reference_invoice_id",
    "reference_document_number",
    "reference_document_id",
    "invoice_number",
)

SUPPLIER_REFERENCE_KEYS = (
    "seller_party_id",
    "seller",
)

CUSTOMER_REFERENCE_KEYS = (
    "buyer_party_id",
    "buyer",
)
