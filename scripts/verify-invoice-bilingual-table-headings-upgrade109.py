#!/usr/bin/env python3
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parents[1]
TABLE = ROOT / "frontend/fatoora/src/workspace/components/PreservedInvoiceItemTable.tsx"
VAT = ROOT / "frontend/fatoora/src/workspace/pages/builders/TaxInvoiceBuilderPrototype.tsx"
ADJUST = ROOT / "frontend/fatoora/src/workspace/pages/builders/AdjustmentBuilderPrototype.tsx"
PHASE2_EDITOR = ROOT / "frontend/fatoora/src/features/zatca/Phase2ProductionTaxInvoiceEditor.tsx"
PHASE2_DRAFTS = ROOT / "frontend/fatoora/src/features/zatca/server/drafts.ts"
RENDERER = ROOT / "rust/crates/renderer/src/lib.rs"
RICH_TEXT_EDITOR = ROOT / "frontend/fatoora/src/shared/components/RichTextEditor.tsx"

EXPECTED = {
    "Qty": "الكمية", "Unit": "الوحدة", "Each": "الوحدة", "Piece": "قطعة", "Set": "طقم",
    "Pair": "زوج", "Pack": "عبوة", "Box": "صندوق", "Carton": "كرتون", "Bundle": "حزمة",
    "Roll": "لفة", "Lot": "دفعة", "Job": "عمل", "Service": "خدمة", "Hour": "ساعة",
    "Day": "يوم", "Week": "أسبوع", "Month": "شهر", "Year": "سنة", "Shift": "وردية",
    "Visit": "زيارة", "Trip": "رحلة", "Meter": "متر", "Centimeter": "سنتيمتر",
    "Millimeter": "مليمتر", "Kilometer": "كيلومتر", "Square Meter": "متر مربع",
    "Square Foot": "قدم مربع", "Cubic Meter": "متر مكعب", "Foot": "قدم", "Inch": "بوصة",
    "Yard": "ياردة", "Kg": "كجم", "Gram": "غرام", "Ton": "طن", "Pound": "رطل",
    "Liter": "لتر", "Milliliter": "مليلتر", "Gallon": "جالون", "Barrel": "برميل",
    "Bag": "كيس", "Sheet": "لوح", "Panel": "لوحة", "Tile": "بلاطة", "Block": "بلوك",
    "Brick": "طوبة", "Drum": "برميل معدني", "Can": "علبة", "Bucket": "دلو",
    "Cylinder": "أسطوانة", "Pallet": "منصة نقالة", "Load": "حمولة", "Delivery": "توصيل",
    "Shipment": "شحنة", "Container": "حاوية", "Vehicle": "مركبة",
    "Kilometer Trip": "رحلة بالكيلومتر",
}


def need(text: str, needle: str, label: str) -> None:
    if needle not in text:
        raise SystemExit(f"FAIL: {label}: missing {needle!r}")


def main() -> None:
    table = TABLE.read_text()
    vat = VAT.read_text()
    adjust = ADJUST.read_text()
    phase2_editor = PHASE2_EDITOR.read_text()
    phase2_drafts = PHASE2_DRAFTS.read_text()
    renderer = RENDERER.read_text()
    rich_text_editor = RICH_TEXT_EDITOR.read_text()

    groups_match = re.search(r"const UOM_OPTION_GROUPS:.*?= \[(.*?)\n\];", table, re.S)
    if not groups_match:
        raise SystemExit("FAIL: could not locate UOM_OPTION_GROUPS")
    ui_options = set()
    for options_block in re.findall(r"options:\s*\[(.*?)\]", groups_match.group(1), re.S):
        ui_options.update(re.findall(r'"([^"]+)"', options_block))
    missing_ui = set(EXPECTED) - ui_options
    extra_ui = ui_options - set(EXPECTED)
    if missing_ui or extra_ui:
        raise SystemExit(f"FAIL: UOM contract drift; missing={sorted(missing_ui)} extra={sorted(extra_ui)}")

    need(table, "initialTableSettings?: Partial<InvoiceTableSettings>", "table component")
    need(table, "onTableSettingsChange?: (settings: InvoiceTableSettings) => void", "table component")
    need(table, "onTableSettingsChange?.({ quantityLabel: unitLabel, priceLabel });", "table component")
    need(table, "Custom...", "custom UOM")

    for source, name in [(vat, "VAT builder"), (adjust, "credit/debit builder")]:
        need(source, "table_settings", name)
        need(source, "quantity_label", name)
        need(source, "price_label", name)
        need(source, "initialTableSettings={tableSettings}", name)
        need(source, "onTableSettingsChange={setTableSettings}", name)

    need(phase2_editor, "initialTableSettings={tableSettings}", "Phase 2 editor")
    need(phase2_editor, "onTableSettingsChange={setTableSettings}", "Phase 2 editor")
    need(phase2_drafts, "table_settings:", "Phase 2 persistence")

    need(renderer, "let first_item_unit=", "legacy PDF fallback")
    need(renderer, "fn tax_quantity_pdf_label", "PDF UOM English mapping")
    need(renderer, "fn tax_quantity_label_ar", "PDF UOM Arabic mapping")
    need(renderer, '"وحدة قياس مخصصة"', "custom UOM Arabic fallback")
    need(renderer, '"unit price"|"unit_price"=>"سعر الوحدة"', "Unit Price Arabic")
    need(renderer, '"rate"=>"سعر الوحدة"', "Rate Arabic")
    need(renderer, 'VAT&nbsp;({})', "VAT bilingual header")
    need(renderer, 'ar_html("ضريبة القيمة المضافة")', "VAT Arabic header")
    need(renderer, 'ar_html("المبلغ الخاضع للضريبة")', "taxable amount Arabic header")
    need(renderer, 'ar_html("المبلغ الصافي")', "net amount Arabic header")
    need(renderer, 'ar_html("الشروط والأحكام")', "terms Arabic heading")
    tax_html = renderer.split("fn render_tax_document_html", 1)[1].split("fn tax_item_tables", 1)[0]
    need(tax_html, "Additional Notes:</h3>", "clean tax notes heading")
    need(renderer, 'fn rich_text_plain', "rich-text line-break preservation")
    need(renderer, "value.split('\\n')", "PDF explicit line-break rendering")
    need(renderer, 'contenteditable commonly serializes an Enter', "browser contenteditable block-boundary normalization")
    need(renderer, 'contenteditable_div_lines_survive_pdf_normalization', "contenteditable div-line regression")
    need(renderer, 'contenteditable_bank_lines_survive_pdf_normalization', "contenteditable bank-line regression")
    need(rich_text_editor, 'const ensureLineBreak = () =>', "editor structured-line boundary normalization")
    need(rich_text_editor, 'Treat the opening block as a boundary too', "editor contenteditable line-count regression")
    need(renderer, 'height:6mm; padding:.65mm 1.5mm; vertical-align:middle', "summary vertical centering")
    need(renderer, 'wrap_table_text(&value,width,metrics,7.15,false)', "description width utilization")
    need(renderer, 'TaxTextMetrics::new', "PDF font-based width measurement")
    need(renderer, 'tax_allocate_column_widths(desired)', "content-driven PDF column allocation")
    need(renderer, 'TAX_MINIMUM_WIDTHS', "readable PDF column floors")
    need(renderer, 'fn tax_cell_html', "safe wrapping when PDF page width is exhausted")
    need(tax_html, "Amount In Words:</strong>", "clean amount-in-words heading")
    tax_parties = renderer.split("fn tax_seller_html", 1)[1].split("fn inline_text", 1)[0]
    for source, redundant_label in [
        (tax_html, 'ar_html("المبلغ كتابةً")'),
        (tax_html, 'ar_html("ملاحظات إضافية")'),
        (tax_parties, 'ar_html("الرقم الضريبي")'),
    ]:
        if redundant_label in source:
            raise SystemExit(f"FAIL: redundant tax PDF label returned: {redundant_label}")

    # Every builder option must have both a canonical English arm and the expected Arabic label.
    for english, arabic in EXPECTED.items():
        normalized = english.lower()
        need(renderer, f'"{normalized}"', f"English PDF mapping for {english}")
        need(renderer, f'=>"{arabic}"', f"Arabic PDF mapping for {english}")

    print(f"PASS: {len(EXPECTED)} builder UOM headings plus tax PDF terms/notes line breaks and summary alignment are verified")


if __name__ == "__main__":
    main()
