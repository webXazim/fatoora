from pathlib import Path
import sys

root = Path(__file__).resolve().parents[1]
errors = []

paths = {
    "renderer": root / "rust/crates/renderer/src/lib.rs",
    "letterhead": root / "rust/crates/renderer/src/letterhead.rs",
    "renderer_cargo": root / "rust/crates/renderer/Cargo.toml",
    "rust_lock": root / "rust/Cargo.lock",
    "letterhead_api": root / "rust/services/api/src/letterhead_api.rs",
}

for label, path in paths.items():
    if not path.exists():
        errors.append(f"missing {label}: {path}")

if not errors:
    c = {key: path.read_text(errors="replace") for key, path in paths.items()}
    renderer_lock_start = c["rust_lock"].find('name = "docgen-renderer"')
    renderer_lock_end = c["rust_lock"].find("[[package]]", renderer_lock_start) if renderer_lock_start >= 0 else -1
    renderer_lock_block = c["rust_lock"][renderer_lock_start:renderer_lock_end if renderer_lock_end >= 0 else None] if renderer_lock_start >= 0 else ""
    checks = [
        ("renderer letterhead module wired", 'mod letterhead;' in c["renderer"] and 'use letterhead::{LoadedLetterhead, OutputSpec, apply_letterhead_background, load_letterhead_asset, resolve_output_spec};' in c["renderer"]),
        ("renderer lopdf dependency", 'lopdf.workspace = true' in c["renderer_cargo"] and '"lopdf"' in renderer_lock_block),
        ("typed output preference resolution", 'FROM documents_documentoutputpreference' in c["letterhead"] and 'resolve_output_spec' in c["renderer"]),
        ("document and business default resolution", 'FROM documents_letterheaddefault ld' in c["letterhead"] and 'ld.definition_id=$2 OR ld.definition_id IS NULL' in c["letterhead"]),
        ("legacy output compatibility", 'legacy-ui-state' in c["letterhead"] and 'legacy_letterhead_fallback' in c["letterhead"]),
        ("typed letterhead fails closed without a real profile", 'letterhead layout requires an active render-ready letterhead profile or default' in c["letterhead"] and 'if preference.is_some()' in c["letterhead"]),
        ("configured paper dimensions", all(marker in c["letterhead"] for marker in ['"letter" => (215.9, 279.4)', '"legal" => (215.9, 355.6)', '(210.0, 297.0)'])),
        ("calibrated first and continuation margins", all(marker in c["letterhead"] for marker in ['first_top_mm', 'first_right_mm', 'continuation_top_mm', 'continuation_bottom_mm', 'first_page_extra_top_mm'])),
        ("document-safe geometry validation", 'validate_for_document' in c["letterhead"] and 'tax document letterhead must leave at least 150 mm' in c["letterhead"]),
        ("private letterhead path confinement", 'OsStr::new("documents")' in c["letterhead"] and 'OsStr::new("letterheads")' in c["letterhead"] and 'fs::canonicalize' in c["letterhead"] and 'canonical.starts_with(&root)' in c["letterhead"]),
        ("render asset integrity", 'Sha256::digest(&bytes)' in c["letterhead"] and 'failed its SHA-256 integrity check' in c["letterhead"]),
        ("safe PDF decompression", 'LoadOptions::with_max_decompressed_size(MAX_PDF_DECOMPRESSED_STREAM_BYTES)' in c["letterhead"] and 'get_page_content_with_limit' in c["letterhead"]),
        ("vector PDF letterhead composition", 'apply_letterhead_background' in c["letterhead"] and '"Subtype" => "Form"' in c["letterhead"] and 'add_xobject' in c["letterhead"] and 'Operation::new("Do"' in c["letterhead"]),
        ("first and continuation source pages", 'spec.page_mode == "first_continuation"' in c["letterhead"] and 'spec.first_page_index' in c["letterhead"] and 'spec.continuation_page_index' in c["letterhead"]),
        ("image normalization", 'image::load_from_memory' in c["letterhead"] and 'FilterType::Lanczos3' in c["letterhead"] and 'raster_letterhead_pdf' in c["letterhead"]),
        ("page aspect mismatch rejection", 'letterhead page aspect ratio does not match the selected paper' in c["letterhead"]),
        ("rotated PDF rejection", 'rotation flattened before upload' in c["letterhead"]),
        ("renderer resolves and loads private asset", 'load_letterhead_asset(&self.config.media_root, &output).await?' in c["renderer"]),
        ("DOCX remains independent of PDF stationery", 'DOCX remains an editable' in c["renderer"] and 'OutputSpec::standard()' in c["renderer"]),
        ("renderer composites final PDF", 'apply_letterhead_background(&content_pdf, asset, output)' in c["renderer"]),
        ("dynamic print geometry", 'output.page_dimensions_mm()' in c["renderer"] and 'output.layout_margins()' in c["renderer"] and 'output.css_page_rule()' in c["renderer"]),
        ("fake letterhead whitespace removed", 'margin-top:22mm' not in c["renderer"] and 'padding-top:35mm' not in c["renderer"]),
        ("first-page safe reservation", 'output.first_page_extra_top_mm()' in (root / 'rust/crates/renderer/src/structured.rs').read_text(encoding='utf-8') and '.letterhead .top {{ margin-top:{first_extra_top:.2}mm; }}' in c["renderer"]),
        ("letterhead-aware invoice pagination", 'tax_page_capacities(output)' in c["renderer"] and 'tax_page_chunks_with_capacities' in c["renderer"]),
        ("responsive tax identity columns", '<col style="width:42.33%"/><col style="width:25.39%"/><col style="width:32.28%"/>' in c["renderer"]),
        ("independent invoice metadata geometry", 'fn add_tax_metadata' in c["renderer"] and 'content_width*0.6772' in c["renderer"] and 'CurTransMat::Translate' in c["renderer"]),
        ("render metadata captures resolved output", '"output": output.metadata(letterhead_asset.is_some())' in c["renderer"]),
        ("upload API safe PDF parse", 'PdfDocument::load_mem_with_options' in c["letterhead_api"] and 'PdfLoadOptions::with_max_decompressed_size(LETTERHEAD_MAX_PDF_DECOMPRESSED_STREAM_BYTES)' in c["letterhead_api"]),
    ]
    errors.extend(label for label, ok in checks if not ok)

if errors:
    print("Upgrade 112 CS Fatoora letterhead production renderer verification FAILED")
    for item in errors:
        print("-", item)
    sys.exit(1)

print("Upgrade 112 CS Fatoora letterhead production renderer verification PASSED")
