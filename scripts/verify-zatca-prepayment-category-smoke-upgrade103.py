#!/usr/bin/env python3
"""Executable Upgrade 103 smoke for VAT-category-preserving prepayment XML."""
from __future__ import annotations

from decimal import Decimal
from pathlib import Path
import sys
import types

from lxml import etree


ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

# Keep this smoke executable in the lightweight release-verifier environment,
# where Django is intentionally not installed. Only the enum constants and
# models.Model identity used by the pure ZATCA helpers are required here.
django = types.ModuleType("django")
django_db = types.ModuleType("django.db")
django_models = types.ModuleType("django.db.models")
django_models.Model = type("Model", (), {})
django_db.models = django_models
django.db = django_db
sys.modules.setdefault("django", django)
sys.modules.setdefault("django.db", django_db)
sys.modules.setdefault("django.db.models", django_models)

enums = types.ModuleType("apps.zatca.enums")
class ZatcaInvoiceKind:
    INVOICE = "invoice"
    CREDIT_NOTE = "credit_note"
    DEBIT_NOTE = "debit_note"
class ZatcaInvoiceProfile:
    STANDARD = "standard"
    SIMPLIFIED = "simplified"
enums.ZatcaInvoiceKind = ZatcaInvoiceKind
enums.ZatcaInvoiceProfile = ZatcaInvoiceProfile
sys.modules["apps.zatca.enums"] = enums

from apps.zatca.enums import ZatcaInvoiceKind, ZatcaInvoiceProfile
from apps.zatca.services.phase2.data_dictionary import validate_data_dictionary_payload
from apps.zatca.services.phase2.ubl_samples import build_sample_payload
from apps.zatca.services.phase2.xml_builder import build_phase2_xml
from apps.zatca.services.phase2.ubl21 import NSMAP


payload = build_sample_payload(
    invoice_kind=ZatcaInvoiceKind.INVOICE,
    invoice_profile=ZatcaInvoiceProfile.STANDARD,
    document_number="U103-MIXED-PREPAYMENT-FINAL",
)
payload.document_type_code = "388"
payload.prepayment_references = [
    {
        "invoice_id": "11111111-1111-4111-8111-111111111111",
        "document_number": "PRE-E-001",
        "issue_date": "2026-01-01",
        "issue_time": "09:00:00",
        "document_type_code": "386",
        "amount_applied": Decimal("40.00"),
        "taxable_applied": Decimal("40.00"),
        "vat_applied": Decimal("0.00"),
        "vat_category": "exempt",
        "vat_rate": Decimal("0.00"),
    },
    {
        "invoice_id": "22222222-2222-4222-8222-222222222222",
        "document_number": "PRE-S15-001",
        "issue_date": "2026-01-02",
        "issue_time": "10:00:00",
        "document_type_code": "386",
        "amount_applied": Decimal("11.50"),
        "taxable_applied": Decimal("10.00"),
        "vat_applied": Decimal("1.50"),
        "vat_category": "standard",
        "vat_rate": Decimal("15.00"),
    },
    {
        "invoice_id": "33333333-3333-4333-8333-333333333333",
        "document_number": "PRE-S5-001",
        "issue_date": "2020-01-03",
        "issue_time": "11:00:00",
        "document_type_code": "386",
        "amount_applied": Decimal("52.50"),
        "taxable_applied": Decimal("50.00"),
        "vat_applied": Decimal("2.50"),
        "vat_category": "standard",
        "vat_rate": Decimal("5.00"),
    },
]
payload.prepaid_amount = Decimal("104.00")
payload.payable_amount = Decimal("11.00")

errors = validate_data_dictionary_payload(payload)
if errors:
    raise SystemExit(f"U103 mixed-category prepayment dictionary validation failed: {errors}")

xml = build_phase2_xml(payload, invoice_counter_value=103)
root = etree.fromstring(xml.encode("utf-8"))
ns = {"cac": NSMAP["cac"], "cbc": NSMAP["cbc"]}

prepaid = root.xpath("string(./cac:LegalMonetaryTotal/cbc:PrepaidAmount)", namespaces=ns)
payable = root.xpath("string(./cac:LegalMonetaryTotal/cbc:PayableAmount)", namespaces=ns)
refs = root.xpath("./cac:InvoiceLine/cac:DocumentReference[cbc:DocumentTypeCode='386']", namespaces=ns)
subtotals = root.xpath("./cac:InvoiceLine[cac:DocumentReference/cbc:DocumentTypeCode='386']/cac:TaxTotal/cac:TaxSubtotal", namespaces=ns)
observed = {
    (
        subtotal.xpath("string(./cac:TaxCategory/cbc:ID)", namespaces=ns),
        subtotal.xpath("string(./cac:TaxCategory/cbc:Percent)", namespaces=ns),
        subtotal.xpath("string(./cbc:TaxableAmount)", namespaces=ns),
        subtotal.xpath("string(./cbc:TaxAmount)", namespaces=ns),
    )
    for subtotal in subtotals
}
expected = {
    ("E", "0.00", "40.00", "0.00"),
    ("S", "15.00", "10.00", "1.50"),
    ("S", "5.00", "50.00", "2.50"),
}
if prepaid != "104.00" or payable != "11.00":
    raise SystemExit(f"U103 PrepaidAmount/PayableAmount mismatch: {prepaid=} {payable=}")
if len(refs) != 3:
    raise SystemExit(f"U103 expected 3 category-preserving prepayment adjustment lines, found {len(refs)}")
if observed != expected:
    raise SystemExit(f"U103 mixed-category prepayment XML mismatch: {observed!r}")

print("PASS: Upgrade 103 mixed-category prepayment XML smoke verified.")
print("PASS: exempt 0%, standard 15%, and historical standard 5% prepayment VAT categories remain distinct and reconcile to BT-113=104.00.")
