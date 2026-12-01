# Upgrade 112 — CS Notes Letterhead Production Renderer

## Purpose

Upgrade 112 makes the letterhead configuration introduced in Upgrades 109–111 affect the real CS Notes PDF renderer. Letterhead output is no longer simulated with extra whitespace. The renderer resolves the document's typed output preference, loads the business's private render asset, lays document content out inside the calibrated safe area, and composes the stationery underneath the generated PDF.

This upgrade deliberately does not replace the builder controls. Upgrade 113 will finish the document-builder selection/editing experience and write typed output preferences directly from the builder. Upgrade 112 provides the production rendering contract those controls will use.

## Resolved output contract

For every render request the Rust renderer now resolves:

- Standard or Letterhead paper layout.
- Full or Minimal verification footer.
- A4, Letter, or Legal page geometry and portrait/landscape orientation.
- Automatic or explicit letterhead selection.
- Document-type default first, then business-wide default.
- An explicitly pinned letterhead version when one exists.
- First-page and continuation-page calibrated safe areas.
- First-page and continuation-page source-page indexes.
- The calibration revision used for the render.

Typed `DocumentOutputPreference` rows are authoritative. Existing documents that still store `layout`/`footer` in `ui_state` remain compatible during the staged migration. A legacy document that requests letterhead and has a configured default will use that default. If no profile exists yet, CS Notes preserves the legacy reserved-space behavior instead of inventing or exposing an asset. A typed Letterhead preference, however, fails closed unless it resolves to an active render-ready profile/version; production output must never silently claim to be letterhead output without actual stationery.

## PDF and image stationery

### PDF source

PDF stationery is composed as a PDF Form XObject beneath the generated document content. This keeps PDF letterhead graphics/vector content as PDF content instead of rasterizing the stationery into a screenshot.

A single-page profile uses its configured first page on every generated page. A `first_continuation` profile uses the configured first source page on output page 1 and the configured continuation source page on pages 2 and later.

The renderer validates page geometry before composition. A materially different source/output aspect ratio is rejected instead of silently stretching corporate stationery. PDF pages that still use a `/Rotate` transform are also rejected with an actionable error; users should export/flatten that rotation before upload.

### PNG/JPG/WebP source

Raster stationery is decoded server-side, fitted proportionally onto a print-size page canvas, centered without distortion, normalized to a high-resolution PNG, and then converted into the background PDF used by the same compositor. The image is never stretched independently in the X and Y directions.

## Calibrated content regions

The renderer consumes the margins calibrated in Business Administration → Branding & Letterheads.

The HTML/PDF engine currently has one page-margin envelope for flowing content, so the renderer uses the safest left/right/bottom envelope across the first and continuation page settings. It uses the continuation top margin for normal flowing pages and inserts the additional first-page top reservation only before the first document content block. This prevents an oversized first-page header from wasting the same vertical space on every continuation page.

For VAT invoices, credit notes, and debit notes, stricter usable-area validation is applied before rendering. The renderer fails closed when stationery leaves too little room for mandatory invoice content rather than producing a visibly broken PDF.

## Multi-page invoice behavior

Tax invoice pagination now derives first-page and continuation-page item capacity from the effective calibrated page height. Continuation pages repeat the table header through the existing tax-table page construction. The tax identity area also uses proportional columns rather than hard-coded millimetre widths, allowing calibrated side margins and supported paper sizes to work more reliably.

Generic documents continue to use the PDF engine's normal flow pagination, with the calibrated safe page envelope applied to each page.

## Private storage and integrity

Letterhead assets remain private media. The renderer accepts only relative assets inside `documents/letterheads/...`, canonicalizes the media root and candidate path, prevents path traversal/escape, enforces a render-asset size limit, and verifies the stored SHA-256 checksum before composition.

PDF parsing uses lopdf decompression limits for both stationery and generated page content. The upload service was also changed to parse uploaded PDFs with an explicit decompression ceiling rather than an unbounded PDF parse.

No R2/storage URL is added to the generated invoice.

## Preview/download consistency

The native PDF renderer now owns the output resolution and letterhead composition path. Any PDF preview/download/email path that invokes this renderer receives the same Standard/Letterhead rendering behavior and output metadata. DOCX remains an editable content export and intentionally does not depend on PDF stationery availability or calibration. Upgrade 113 will wire the document builder's visible output controls directly to the typed preference API so the user's selection is persisted consistently before those renderer calls.

The render metadata records the resolved paper layout, footer mode, paper geometry, preference source, selected profile/version, calibration revision, whether a background was actually composited, and whether a legacy fallback was used.

## ZATCA boundary

Letterhead composition is presentation-only. It does not modify the normalized invoice payload, tax calculations, invoice identifiers, ZATCA QR payload, XML, hashes, signing material, or clearance/reporting workflow. Those remain governed by their existing compliance pipeline.

## Operational limitations

- Supported configured page sizes: A4, Letter, and Legal.
- Rotated PDF pages must have rotation flattened before upload.
- PDF source and generated page geometry must be compatible; the renderer does not stretch a mismatched stationery page to fit.
- Ready assets are capped at 20 MiB in the renderer and PDF decompression is bounded.
- Today `render_file` is the uploaded source asset. If a future normalization pipeline produces a different binary render asset, it should persist a checksum specifically for that render artifact before that path is enabled.

## Deployment checks

Before production rollout:

1. Apply the existing Upgrade 109–111 migrations/code first.
2. Build the Rust workspace in the production/CI environment with the pinned Cargo lockfile.
3. Run `scripts/verify-letterhead-renderer-upgrade112.py` plus the Upgrade 109–111 verification scripts.
4. Exercise one Standard document, one one-page PDF letterhead, one two-page first/continuation PDF, and one image letterhead through preview and download.
5. Confirm a long VAT invoice paginates without covering the stationery header/footer and that its ZATCA data is unchanged.
