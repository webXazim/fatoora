# Upgrade 113 — CS Notes Builder Output Preferences

## Purpose

Upgrade 113 connects the visible CS Notes document-builder output controls to the typed output-preference model and the production letterhead renderer introduced in Upgrades 109–112. Standard/Letterhead, the selected business letterhead, and Full/Minimal verification footer are now persisted as document data instead of being only editor UI state.

The objective is one output decision for every PDF path: the builder saves the preference first, and Preview/Download/rendering read that same persisted preference.

## Builder contract

General document builders now use `useBuilderOutputPreferences` and the shared `OutputPreferences` control. The controller resolves:

- Standard or Letterhead layout.
- Automatic document/business default or an explicit ready letterhead profile.
- Full or Minimal verification footer.
- Paper size and orientation from the selected render-ready letterhead version.
- Existing typed preferences when reopening a document.
- Legacy `ui_state.layout` / `ui_state.footer` only as a migration fallback when no typed preference exists.
- Frozen state when `output_preference.locked_at` is present.

The selector lists only active, non-archived profiles whose current version is render-ready. Document-type defaults take priority over the business-wide default. If no default exists and there is exactly one ready profile, choosing Letterhead selects that profile explicitly. If multiple profiles exist and no default is configured, the builder requires the user to choose one instead of guessing.

## Typed Rust write authority

The authoritative Rust create/update document contracts now accept `output_preference`.

On every write the server independently validates the output request. It does not trust the browser to prove that a letterhead belongs to the business or is render-ready. The server validates enumerated values, business ownership, active/archive state, selected/default profile, current/pinned version readiness, and the paper geometry owned by the resolved version.

For Standard output, letterhead references are cleared. For Letterhead output, a valid automatic default or explicit business-owned profile is required. Draft explicit selections intentionally follow the profile's current ready version; Upgrade 114 will freeze the exact version when the document becomes finalized/issued.

Changing only the output preference invalidates `current_artifact_id` and advances the document revision. This prevents a previously generated PDF from being reused after a user changes Standard/Letterhead, letterhead profile, or footer mode.

## Read contract

Document detail responses now include `output_preference`, including:

- `paper_layout`
- `letterhead_selection`
- selected profile ID/name when explicit
- pinned version ID/version number when one is frozen
- `verification_footer`
- `paper_size`
- `orientation`
- `locked_at`

The frontend hydrates from this typed object first. A compact legacy mirror is still retained in `ui_state` during the staged migration so older code does not lose the user's visible setting.

## General builders covered

Upgrade 113 wires the typed preference contract into all nine routed General Document builder experiences (the adjustment builder covers both note definitions):

- VAT Invoice
- Credit Note
- Debit Note
- Quotation
- Proforma Invoice
- Purchase Order
- Delivery Note
- Receipt Voucher
- Payment Voucher
- Service Agreement

Their save, preview, and download paths persist the same preference before calling the renderer. A letterhead validation problem is shown as a normal builder warning and blocks generating an output that could otherwise be misleading or malformed.

## Phase 2 presentation integration

The production Phase 2 invoice editor also uses the same typed output controller. The visual preference is saved on the authoritative document through the Rust Phase 2 draft workspace. The legacy UI mirror is retained with the draft, but `output_preference` is the renderer authority.

This does **not** move letterhead data into the ZATCA compliance payload. Output preferences remain presentation-only and do not change InvoiceTypeCode, XML, UUID/hash/ICV, QR payload, signing material, tax calculation, clearance, reporting, source billing references, or other Phase 2 compliance data. PDF preview remains governed by the existing ZATCA lifecycle boundary.

## Preview / download parity

General PDF Preview and Download both save the document before rendering. Because the saved document now contains the typed output preference and Upgrade 112's renderer reads that preference first, both paths resolve the same layout/profile/footer combination.

A renderer artifact cannot stay current after an output-only preference change because the Rust update authority explicitly invalidates the current artifact on such a change.

## Historical boundary

Upgrade 113 does not yet freeze mutable draft stationery. A draft using automatic/default selection can therefore follow a newer configured default, and an explicit draft selection follows the selected profile's current ready version. That is intentional until Upgrade 114.

Upgrade 114 must pin the exact letterhead version and lock the output preference when a document reaches the appropriate final/issued boundary, preserving historical regeneration even when business branding later changes.

## Deployment checks

1. Apply the Upgrade 109 foundation migration if it is not already deployed.
2. Deploy Upgrades 110–112 before or together with this upgrade.
3. Build the Rust workspace in CI/production and run its tests.
4. Build the frontend with the project's locked npm dependencies.
5. Run `scripts/verify-letterhead-builder-output-upgrade113.py` and the Upgrade 109–112 verification scripts.
6. Test each general builder in Standard + Full, Standard + Minimal, Letterhead default, and explicit-letterhead modes.
7. Change only the letterhead/footer on a previously rendered draft and verify the next Preview/Download creates an updated artifact.
8. Verify a Phase 2 draft can retain the visual preference while its XML/compliance payload is unchanged.
