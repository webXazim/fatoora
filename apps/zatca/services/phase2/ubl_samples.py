from __future__ import annotations

from decimal import Decimal
from uuid import uuid4

from apps.zatca.enums import ZatcaInvoiceKind, ZatcaInvoiceProfile
from apps.zatca.services.shared.payloads import CanonicalInvoiceLine, CanonicalInvoiceParty, CanonicalInvoicePayload


def _party(*, role: str, name: str, vat_number: str = '', crn: str = '', city: str = 'Riyadh') -> CanonicalInvoiceParty:
    return CanonicalInvoiceParty(
        role=role,
        name=name,
        legal_name=name,
        vat_number=vat_number,
        commercial_registration_number=crn,
        address='King Fahd Road',
        building_number='1234',
        district='Al Olaya',
        city=city,
        country_code='SA',
        postal_code='12211',
        email='finance@example.test',
        phone='+966500000000',
    )


def _line(index: int = 1, *, description: str = 'Consulting service') -> CanonicalInvoiceLine:
    return CanonicalInvoiceLine(
        index=index,
        description=description,
        quantity=Decimal('1.00'),
        unit_price=Decimal('100.00'),
        net_amount=Decimal('100.00'),
        tax_amount=Decimal('15.00'),
        gross_amount=Decimal('115.00'),
        vat_rate=Decimal('15.00'),
        vat_category='standard',
        item_code=f'SVC-{index:03d}',
    )


def build_sample_payload(*, invoice_kind: str, invoice_profile: str, document_number: str) -> CanonicalInvoicePayload:
    is_note = invoice_kind in {ZatcaInvoiceKind.CREDIT_NOTE, ZatcaInvoiceKind.DEBIT_NOTE}
    seller = _party(role='seller', name='CS Fatoora Demo Seller LLC', vat_number='300000000010003', crn='1010010000')
    buyer = None
    if invoice_profile == ZatcaInvoiceProfile.STANDARD:
        buyer = _party(role='buyer', name='CS Fatoora Demo Buyer LLC', vat_number='300000000110003', crn='1010099999', city='Dammam')

    return CanonicalInvoicePayload(
        document_id=str(uuid4()),
        document_number=document_number,
        document_code='zatca_demo',
        invoice_kind=invoice_kind,
        invoice_profile=invoice_profile,
        issue_date='2026-01-15',
        issue_datetime='2026-01-15T10:30:00Z',
        currency_code='SAR',
        tax_currency_code='SAR',
        seller=seller,
        buyer=buyer,
        supply_date='2026-01-15',
        lines=[_line()],
        subtotal_amount=Decimal('100.00'),
        discount_amount=Decimal('0.00'),
        adjustment_amount=Decimal('0.00'),
        tax_amount=Decimal('15.00'),
        total_amount=Decimal('115.00'),
        payable_amount=Decimal('115.00'),
        previous_invoice_number='INV-DEMO-0001' if is_note else '',
        note_reason='Price adjustment for original invoice' if is_note else '',
    )


def build_all_sample_payloads() -> list[tuple[str, CanonicalInvoicePayload]]:
    scenarios = [
        ('standard_invoice', ZatcaInvoiceKind.INVOICE, ZatcaInvoiceProfile.STANDARD),
        ('simplified_invoice', ZatcaInvoiceKind.INVOICE, ZatcaInvoiceProfile.SIMPLIFIED),
        ('standard_credit_note', ZatcaInvoiceKind.CREDIT_NOTE, ZatcaInvoiceProfile.STANDARD),
        ('standard_debit_note', ZatcaInvoiceKind.DEBIT_NOTE, ZatcaInvoiceProfile.STANDARD),
        ('simplified_credit_note', ZatcaInvoiceKind.CREDIT_NOTE, ZatcaInvoiceProfile.SIMPLIFIED),
        ('simplified_debit_note', ZatcaInvoiceKind.DEBIT_NOTE, ZatcaInvoiceProfile.SIMPLIFIED),
    ]
    payloads: list[tuple[str, CanonicalInvoicePayload]] = []
    for index, (key, kind, profile) in enumerate(scenarios, start=1):
        payloads.append((key, build_sample_payload(
            invoice_kind=kind,
            invoice_profile=profile,
            document_number=f'UBL-DEMO-{index:04d}',
        )))
    return payloads
