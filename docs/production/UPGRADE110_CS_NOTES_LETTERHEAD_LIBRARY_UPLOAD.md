# Upgrade 110 — CS Notes Letterhead Library & Secure Upload

This upgrade implements milestone 2 of the CS Notes letterhead program. It deliberately stops before calibration and PDF composition; those remain the next milestones.

## Production scope

- Business Administration → **Business Profile** now includes the **Branding & Letterheads** library without adding a new top-level administration section.
- A business owner (or platform superuser) can create, rename, replace, archive, restore, preview, and choose a business-default letterhead.
- Uploads accept PDF, PNG, JPG/JPEG and WebP. Files are streamed to private runtime media storage, validated from their bytes, checksummed, and recorded as immutable `LetterheadVersion` rows.
- PDF stationery is limited to one or two pages. The two-page option is reserved for first-page + continuation-page stationery.
- Image uploads are decoded and constrained by maximum edge and pixel count. A private PNG preview is generated for image sources.
- Replacing stationery creates a new numbered version and promotes it to `current_version`; previous versions and files remain retained for historical document references.
- Archive removes any default rules that point to the profile but retains the profile and all versions.
- Asset reads are business-scoped, authenticated, path-confined to the configured media root, checksum-verified for originals, and returned with private/no-store and nosniff headers.
- Every mutation writes an audit event. Replacement uploads support request-id idempotency.

## Explicit boundaries

- This upgrade does **not** yet place uploaded stationery behind generated documents.
- Safe-area calibration and first/continuation margin editing are Upgrade 3.
- Renderer composition and vector-quality PDF background use are Upgrade 4.
- Builder Output Preferences selection is Upgrade 5.
- Finalized-document artifact/version freezing is Upgrade 6.

Keeping these boundaries prevents a new upload surface from silently changing existing invoice rendering.

## Deployment

Apply the existing Upgrade 109 database migration before using the library:

```bash
python manage.py migrate
```

Build the Rust API and frontend through the normal production deployment path. The Rust workspace now exposes `image`, `lopdf`, and `rust_decimal` directly to `docgen-runtime-api`; `Cargo.lock` is kept in sync for locked production builds.

No public object-storage route is required for letterheads. The runtime stores source and preview assets below the configured private media root and exposes only authenticated API reads.

## Upload policy

- Maximum letterhead source size: 15 MiB, additionally constrained by the configured API attachment request limit with multipart headroom.
- PDF: 1–2 pages, parsed before acceptance; common active-content/encryption markers are rejected.
- Images: PNG/JPEG/WebP only; maximum 12,000 px per edge and 80 million pixels.
- Extension, declared MIME type and detected content must agree.
- SVG and office document formats are intentionally not accepted in this milestone.

## Operational verification

Run:

```bash
python scripts/verify-letterhead-foundation-upgrade109.py
python scripts/verify-letterhead-library-upgrade110.py
```

Then exercise the production API with a business owner account:

1. Upload a one-page PDF and an image letterhead.
2. Upload a two-page PDF with first/continuation mode.
3. Preview the assets and verify no public media URL is exposed.
4. Set one profile as business default.
5. Replace it and confirm the old version remains in history.
6. Archive it and confirm its default rule is cleared; restore it and confirm it is not silently re-defaulted.
7. Attempt a mismatched extension/MIME upload and an oversized/malformed source; both must fail closed.
