from __future__ import annotations

import uuid

from django.db import migrations


DEFINITIONS = (
    ("vat_invoice", "VAT Invoice", "Saudi VAT invoice with ZATCA-compatible lifecycle metadata.", "2.1.0", "finance", ("pdf",)),
    ("credit_note", "Credit Note", "Credit note with original-document references and tax-aware totals.", "2.0.0", "finance", ("pdf", "docx")),
    ("debit_note", "Debit Note", "Debit note with original-document references and tax-aware totals.", "2.0.0", "finance", ("pdf", "docx")),
    ("quotation", "Quotation", "Commercial quotation for pricing, scope, and terms.", "4.5.0", "sales", ("pdf",)),
    ("proforma_invoice", "Proforma Invoice", "Pre-billing commercial invoice document.", "4.5.0", "sales", ("pdf", "docx")),
    ("purchase_order", "Purchase Order", "Procurement purchase order with supplier acceptance metadata.", "4.5.0", "procurement", ("pdf", "docx")),
    ("delivery_note", "Delivery Note", "Logistics delivery note with receiving evidence.", "4.5.0", "logistics", ("pdf", "docx")),
    ("receipt_voucher", "Receipt Voucher", "Incoming-payment receipt voucher.", "4.5.0", "finance", ("pdf", "docx")),
    ("payment_voucher", "Payment Voucher", "Outgoing-payment voucher.", "4.5.0", "finance", ("pdf", "docx")),
    ("service_agreement", "Service Agreement", "Service agreement with acceptance and signature metadata.", "4.5.0", "legal", ("pdf", "docx")),
    ("universal_document", "Universal Document", "General-purpose letters, reports, proposals, memos, certificates, and custom documents.", "1.0.0", "general", ("pdf", "docx")),
)

PREFIXES = {
    "vat_invoice": "INV",
    "credit_note": "CN",
    "debit_note": "DN",
    "quotation": "QUO",
    "proforma_invoice": "PI",
    "purchase_order": "PO",
    "delivery_note": "DLV",
    "receipt_voucher": "RV",
    "payment_voucher": "PV",
    "service_agreement": "SA",
    "universal_document": "DOC",
}


def seed_authoritative_runtime(apps, schema_editor):
    Definition = apps.get_model("documents", "DocumentDefinition")
    Business = apps.get_model("documents", "BusinessAccount")
    Sequence = apps.get_model("documents", "DocumentSequence")

    definitions = []
    for code, name, description, schema_version, category, formats in DEFINITIONS:
        definition, _ = Definition.objects.update_or_create(
            code=code,
            defaults={
                "name": name,
                "description": description,
                "module_path": f"rust://documents/{code}",
                "schema_version": schema_version,
                "category": category,
                "is_enabled": True,
                "capabilities": {
                    "allowed_output_formats": list(formats),
                    "formats": list(formats),
                    "runtime_owner": "rust",
                    "renderer": "rust_native_renderer_v2",
                    "supports_preview": True,
                    "supports_versioning": True,
                },
            },
        )
        definitions.append((definition, code))

    for business_id in Business.objects.filter(is_active=True).values_list("id", flat=True).iterator():
        for definition, code in definitions:
            Sequence.objects.get_or_create(
                business_id=business_id,
                definition_id=definition.id,
                defaults={
                    "id": uuid.uuid4(),
                    "prefix": PREFIXES[code],
                    "suffix": "",
                    "separator": "-",
                    "padding": 4,
                    "reset_yearly": True,
                    "current_year": None,
                    "last_number": 0,
                    "is_active": True,
                    "metadata": {"runtime_owner": "rust", "bootstrap": "migration_0020"},
                },
            )


class Migration(migrations.Migration):
    dependencies = [("documents", "0019_rust_attachment_idempotency_index")]
    operations = [migrations.RunPython(seed_authoritative_runtime, migrations.RunPython.noop)]
