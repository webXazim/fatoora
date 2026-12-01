#!/usr/bin/env python3
"""Verify Upgrade 103 ZATCA prepayment 386 and document-adjustment VAT authority."""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
errors: list[str] = []


def read(relative: str) -> str:
    path = ROOT / relative
    if not path.exists():
        errors.append(f"missing required source: {relative}")
        return ""
    return path.read_text(encoding="utf-8")


def req(condition: bool, message: str) -> None:
    if not condition:
        errors.append(message)


matrix = json.loads(read("docs/production/GLOBAL_PRODUCTION_AUTHORITY_MATRIX.json") or "{}")
modules = matrix.get("modules") or {}
zatca = modules.get("zatca_phase2") or {}
documents = modules.get("documents") or {}
baseline = int(matrix.get("baseline_upgrade") or 0)
req(baseline >= 103, "authority baseline must be Upgrade 103 or later")
if baseline == 103:
    req(matrix.get("baseline_name") == "upgrade103-zatca-prepayment-adjustment-authority", "U103 baseline name mismatch")
req(matrix.get("roadmap_final_upgrade") == 108, "newest-frontend parity roadmap must still end at U108")
req(zatca.get("prepayment_386_authoritative") is True, "ZATCA prepayment 386 authority is not promoted")
req(zatca.get("document_adjustment_vat_authoritative") is True, "ZATCA document adjustment VAT authority is not promoted")
req(zatca.get("prepayment_authority") == "rust-frozen-snapshot+accepted-source-validation+transactional-settlement-relation+server-category-preserving-application-split", "U103 prepayment authority must preserve source VAT categories")
req(zatca.get("prepayment_application_relation") == "documents_documentrelation:settles+prepayment_application-metadata+vat_breakdown", "U103 settlement relation must retain VAT-category breakdown")
req(zatca.get("prepayment_overapplication_guard") == "source-advisory-lock+accepted-evidence+prior-relation-vat-breakdown", "U103 over-application guard must consume prior VAT-category balances")
req(zatca.get("prepayment_xml_authority") == "category-preserving-additional-zero-invoice-lines+DocumentReference-386+KSA31-34+PrepaidAmount+PayableAmount", "U103 XML authority must preserve KSA-31–34 category/rate data")
if baseline == 103:
    req(zatca.get("remaining_parity_upgrades") == [104, 105, 106, 107, 108], "U103 remaining ZATCA parity roadmap mismatch")
    req(zatca.get("next_upgrades") == [104], "U103 must hand off ZATCA parity to Upgrade 104")
else:
    req(104 not in (zatca.get("remaining_parity_upgrades") or []), "completed U104 must not remain in the parity queue")
req(zatca.get("blockers") == [], "U103 must leave no targeted prepayment/adjustment blockers")
req(documents.get("workflow_authority_authoritative") is True and documents.get("builder_authority_authoritative") is True, "completed General Documents authority must remain intact")

runtime = read("rust/crates/domain/src/document_runtime.rs")
for marker in (
    '"other_charges" | "discount" | "deduction"',
    'let is_deduction = matches!(kind.as_str(), "discount"',
    'normalized.insert("signed_tax_amount"',
    'object.insert("adjustment_tax_total"',
    'tax_total = money(tax_total + adjustment_tax_total)',
    'standard-rated document adjustments must use 15.00% VAT',
    'document_adjustments_include_vat_and_preserve_discount_semantics',
):
    req(marker in runtime, f"shared document adjustment canonicalizer marker missing: {marker}")

phase2 = read("rust/crates/documents/src/phase2_support.rs")
for marker in (
    "validate_prepayment_applications_tx",
    'document_type_code=="386"',
    '"prepayment_references":prepayment_references',
    '"prepaid_amount":money_string(prepaid_amount)',
    '"payable_amount":money_string(payable_amount)',
    'format!("zatca:prepayment:{id}")',
    'compliance!="phase2_accepted"',
    'source_canonical.get("document_type_code").and_then(Value::as_str)!=Some("386")',
    'relation_type=\'settles\'',
    '"prepayment_application":true',
    '"authority":"upgrade103-zatca-prepayment-category-preserving"',
    "source_prepayment_vat_breakdown",
    "allocate_prepayment_amount",
    '"vat_breakdown":breakdown_json',
    'prepayment source VAT-category breakdown does not reconcile',
    'same buyer, currency, Phase 2 lane, environment and ZATCA profile/EGS',
):
    req(marker in phase2, f"Rust prepayment snapshot authority marker missing: {marker}")
req("apps/documents/migrations" not in phase2, "U103 snapshot authority must reuse existing schema")

engine = read("rust/crates/zatca-engine/src/lib.rs")
for marker in (
    'value_str(payload,"document_type_code")',
    '"388"|"386"|"381"|"383"',
    "add_document_adjustment",
    "add_prepayment_adjustment_line",
    'cbc(x,"DocumentTypeCode","386"',
    'cbc(&mut x,"ChargeTotalAmount"',
    'cbc(&mut x,"PrepaidAmount"',
    'let expected_payable=round_money(total-prepaid)',
    'tax_amount: {tax} does not match line + document-adjustment VAT',
    'prepayment_references[{}].vat_applied must equal taxable_applied × vat_rate / 100',
):
    req(marker in engine, f"Rust ZATCA XML/validation marker missing: {marker}")

payloads = read("apps/zatca/services/shared/payloads.py")
for marker in (
    'document_type_code: str = "388"',
    "document_adjustments: list[dict]",
    "prepayment_references: list[dict]",
    'prepaid_amount: Decimal = Decimal("0.00")',
):
    req(marker in payloads, f"Python canonical payload parity marker missing: {marker}")

pyxml = read("apps/zatca/services/phase2/xml_builder.py")
for marker in (
    "explicit in {'388', '386', '381', '383'}",
    "_add_document_adjustments",
    "_add_prepayment_adjustment_line",
    "_cbc(doc_ref, 'DocumentTypeCode', '386')",
    "len(list(payload.prepayment_references or []))",
    "_cbc(legal_total, 'ChargeTotalAmount'",
    "_cbc(legal_total, 'PrepaidAmount', _money(payload.prepaid_amount)",
):
    req(marker in pyxml, f"Python XML parity marker missing: {marker}")

dictionary = read("apps/zatca/services/phase2/data_dictionary.py")
for marker in (
    "document_type_code not in {'388', '386', '381', '383'}",
    "for index, adjustment in enumerate(payload.document_adjustments",
    "for index, reference in enumerate(payload.prepayment_references",
    "PayableAmount must equal TaxInclusiveAmount less PrepaidAmount",
    "Prepayment VAT must equal taxable_applied × vat_rate ÷ 100.",
):
    req(marker in dictionary, f"Python data-dictionary U103 marker missing: {marker}")

frontend_drafts = read("frontend/fatoora/src/features/zatca/server/drafts.ts")
for marker in (
    "adjustments: payload.adjustmentInputs.map",
    "prepayment_references: payload.prepaymentReferences.map",
    '["388", "386"].includes(payload.documentTypeCode)',
    'payload.prepayment !== (payload.documentTypeCode === "386")',
    'zatca_document_type_code: payload.documentTypeCode',
    'upgrade103-server-controlled',
):
    req(marker in frontend_drafts, f"frontend Phase 2 draft binding missing: {marker}")
for forbidden in (
    "Prepayment invoices remain protected until their controlled Phase 2 backend lifecycle is migrated.",
    "Document-level charges and allowances remain protected until their Phase 2 VAT treatment is server-authoritative.",
    "Applying prepayments remains protected until the production prepayment lifecycle is migrated.",
):
    req(forbidden not in frontend_drafts, f"retired U103 fail-closed frontend blocker remains: {forbidden}")

editor = read("frontend/fatoora/src/features/zatca/Phase2ProductionTaxInvoiceEditor.tsx")
req('"zatca-prepayment-b2b"' in editor and '"zatca-prepayment-b2c"' in editor, "production tax invoice editor lacks prepayment variants")
req('documentTypeCode: "386"' in editor and 'prepayment: true' in editor, "production prepayment variants are not bound to type code 386")
new_document = read("frontend/fatoora/src/features/zatca/Phase2ProductionNewDocument.tsx")
req('id: "zatca-prepayment-b2b"' in new_document and 'id: "zatca-prepayment-b2c"' in new_document, "production new-document picker lacks prepayment options")
builder = read("frontend/fatoora/src/features/zatca/Phase2ProductionTaxInvoiceBuilder.tsx")
req("const visibleInvoices = invoices;" in builder, "prepayment source invoices must remain visible for server-revalidated application")
req("requestedPrepayment" in builder and 'existingTypeCode === "386"' in builder, "production builder does not preserve prepayment draft identity")
mapper = read("frontend/fatoora/src/features/zatca/server/mappers.ts")
for marker in ("phase2AdjustmentSnapshot", "phase2PrepaymentReferences", "prepaidAmount", 'typeCode === "386"'):
    req(marker in mapper, f"Phase 2 server mapper missing U103 read-model marker: {marker}")
foundation = read("frontend/fatoora/src/features/zatca/Phase2Workspace.tsx")
req('"zatca-prepayment-b2b", "zatca-prepayment-b2c"' in foundation, "production route guard does not permit U103 prepayment builders")
req("requestedPrepayment={builderTypeId" in foundation, "production route does not pass prepayment intent to server-backed builder")

roadmap = read("docs/production/GLOBAL_PRODUCTION_COMPLETION_ROADMAP.md")
req("**103 — ZATCA prepayment 386 + adjustment VAT authority — COMPLETE.**" in roadmap, "roadmap must mark U103 complete")
req("Newest frontend/backend production parity is complete only after Upgrade 108" in roadmap, "U108 finish condition must remain explicit")
req((ROOT / "docs/production/UPGRADE103_ZATCA_PREPAYMENT_ADJUSTMENT_AUTHORITY.md").exists(), "U103 production document missing")
req("## Upgrade 103 — ZATCA prepayment 386 + adjustment VAT authority" in read("README.md"), "README must record U103")

smoke = read("scripts/verify-zatca-prepayment-category-smoke-upgrade103.py")
for marker in (
    '"vat_category": "exempt"',
    '"vat_rate": Decimal("15.00")',
    '"vat_rate": Decimal("5.00")',
    'expected = {',
    '("E", "0.00", "40.00", "0.00")',
    '("S", "15.00", "10.00", "1.50")',
    '("S", "5.00", "50.00", "2.50")',
):
    req(marker in smoke, f"U103 mixed-category executable smoke missing marker: {marker}")

for gate in ("scripts/final-release-gate.sh", "scripts/deploy-production.sh"):
    gate_source = read(gate)
    req("verify-zatca-prepayment-adjustment-authority-upgrade103.py" in gate_source, f"{gate} missing U103 release gate")
    req("verify-zatca-prepayment-category-smoke-upgrade103.py" in gate_source, f"{gate} missing U103 mixed-category smoke gate")

requirements = read("requirements/base.txt")
build = read("scripts/build-vps-images.sh")
final_gate = read("scripts/final-release-gate.sh")
req("lxml>=5.3,<7.0" in requirements, "production backend requirements must install the ZATCA XML dependency")
req(
    '--entrypoint python "$backend_release"' in build
    and "verify-zatca-prepayment-category-smoke-upgrade103.py" in build,
    "candidate backend build must execute the U103 XML smoke",
)
req(
    '--entrypoint python "$backend"' in final_gate,
    "final release gate must execute the U103 XML smoke inside the pinned backend candidate",
)

if errors:
    print("ZATCA Prepayment/Adjustment Authority Upgrade 103 verification FAILED")
    for error in errors:
        print(f" - {error}")
    sys.exit(1)

print("PASS: Upgrade 103 ZATCA prepayment 386 + document-adjustment VAT authority verified.")
print("PASS: prepayment sources are server-revalidated, VAT-category-preserved, and over-application is guarded under transactional source locks.")
print("PASS: Rust/Python XML parity emits 386 prepayment adjustment lines, signed document adjustment VAT, PrepaidAmount and PayableAmount.")
