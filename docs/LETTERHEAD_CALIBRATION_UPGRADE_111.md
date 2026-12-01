# CS Notes Letterhead Calibration — Upgrade 111

Upgrade 111 adds controlled safe-area calibration to the business letterhead library introduced by Upgrades 109–110.

## What is now implemented

- Owner/admin-only calibration for the current active letterhead version.
- Separate first-page and following-page content margins in millimetres.
- A4, US Letter and US Legal geometry with portrait/landscape handling.
- Server-side validation that rejects invalid margins or a content area smaller than 80 × 90 mm.
- Optimistic `calibrationRevision` conflict detection so two sessions cannot silently overwrite each other.
- Audit events for every saved calibration revision.
- Live paper preview with a safe-area overlay and sample document content.
- Page switching between first and continuation/following pages.
- Two-page PDF previews select the configured continuation page in the browser PDF viewer.
- Image aspect-ratio warnings when the uploaded stationery does not closely match the selected paper geometry.
- A one-click action to copy first-page margins to following pages.

## Immutability boundary

The uploaded source file and source checksum remain unchanged. Calibration is a separately audited configuration revision on the current version. Upgrade 6 will freeze the exact output/calibration snapshot when a document is issued, so later business-branding changes cannot alter historical output.

## Renderer boundary

Upgrade 111 deliberately does not composite the source letterhead into generated PDFs. It prepares and validates the geometry consumed by Upgrade 4, where the production renderer will use these first/following-page safe areas for pagination and stationery composition.

## Verification

Run:

```bash
python scripts/verify-letterhead-calibration-upgrade111.py
```
