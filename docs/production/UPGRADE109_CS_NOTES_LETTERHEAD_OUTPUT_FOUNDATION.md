# Upgrade 109 — CS Notes Letterhead & Output Foundation

This upgrade establishes the durable data contract for business letterheads before the upload library, calibration UI, renderer composition, and builder selection are introduced.

## Added

- `LetterheadProfile`: business-owned reusable stationery configuration with archive state, locale targeting, ownership/audit actors, and a pointer to the current version.
- `LetterheadVersion`: versioned private source/render/preview assets, page geometry, first/continuation-page mapping, paper size/orientation, checksums, and processing state.
- `LetterheadDefault`: one business-wide default plus optional per-document-type defaults.
- `DocumentOutputPreference`: typed output state for Standard/Letterhead, Full/Minimal verification footer, page size/orientation, explicit/automatic letterhead selection, exact version pinning, and future finalization lock.
- Backward-compatible resolver in `apps.documents.output_preferences`.
- Migration `0022_letterhead_output_foundation` that backfills only documents which already contain legacy `ui_state.layout` or `ui_state.footer`; it does not create unnecessary preference rows for every historical document.

## Compatibility

Current builders can continue writing `ui_state.layout` and `ui_state.footer` until the dedicated builder/API integration upgrade. Typed preferences take precedence once present. Legacy drafts remain renderable during the staged rollout.

## Default resolution

When a typed preference requests Letterhead with automatic selection, resolution is:

1. document-type default for the active business;
2. business-wide default;
3. no profile if neither exists.

Only an active, non-archived profile with a READY current version is returned for automatic rendering.

## Historical safety

A document can pin an exact `LetterheadVersion`. A locked output preference that uses Letterhead is invalid unless an exact version is pinned. This provides the foundation for the later finalized-document freeze without allowing a future branding replacement to silently change historical output.

## Not included yet

This upgrade intentionally does **not** expose end-user upload UI or render uploaded stationery into PDFs. Those are the next milestones: secure Letterhead Library/upload, calibration, renderer composition, and builder integration.
