# Upgrade 63 — Business Profile backend

Upgrade 63 promotes the **Business Profile** section of Company Administration to authoritative Rust/PostgreSQL persistence while preserving the frozen UI. It advances Company Administration from **0/9 to 1/9** server-authoritative sections.

## Canonical storage

Business identity that already exists on `documents_businessaccount` remains first-class rather than being duplicated: display name, legal name, commercial registration, VAT number, default currency and timezone. Business contact/regional preferences that do not justify separate columns are retained under the existing JSON metadata object in the `business_profile` namespace. The top-level metadata `country` value remains synchronized for workspace summaries.

`profile_revision` is an additive monotonic column. Profile writes require the exact revision loaded by the caller. Generic Business edits also increment the revision because they may modify the same identity/default fields. Django model saves increment the token for profile-relevant control-plane changes as well.

## Runtime contract

Rust owns:

- `GET /api/v1/business-accounts/{business_id}/profile/`
- `PATCH|PUT /api/v1/business-accounts/{business_id}/profile/`

Active business members may read the profile. Writes are owner-only until the later shared RBAC upgrades deliberately promote business-admin write permissions. Writes validate required identity, email, Saudi VAT number, currency and PostgreSQL timezone; stale revisions fail with HTTP 409 rather than overwriting newer state.

Every successful write appends `business.profile.updated` audit evidence including previous/new revision and the HTTP request identity.

## Frontend cutover

The production shell injects a React Query Business Profile authority into the existing `CompanyAdministrationPrototype` visual component. Production mode loads/saves through the server adapter and invalidates the Business portfolio after save so shell identity/defaults refresh immediately.

The browser-local Business Profile helpers remain solely for `/ui-prototype`. When server authority is injected, draft persistence and discard operations explicitly bypass localStorage. Server errors/conflicts are shown through the shared backend error surface with a reload/review-latest action.

## Deliberately not promoted

The remaining Company Administration sections—Overview aggregation, Business Setup, Organization, Users, Roles & Permissions, Integrations, Configuration History and Governance Audit—continue on Upgrades 64–70. Upgrade 63 does not claim those areas as server-authoritative.
