# Upgrade 62 — Business CRUD cutover

Upgrade 62 promotes the account-level Business portfolio and Business form from visual prototype behavior to the authoritative Rust/PostgreSQL business runtime.

## Authority established

- `GET /api/v1/business-accounts/` is the unscoped account portfolio read. It returns businesses owned by the user plus active businesses where the user has an active business membership.
- Business creation, update, activation, deactivation and safe delete are owned by the Rust business runtime.
- Business mutations remain owner-only. Active membership grants visibility/use of a business but never grants account-level business mutation authority.
- `BusinessAccount.is_active` is a lifecycle flag only. It no longer represents the currently selected workspace and activating one business never deactivates another.
- Current workspace selection remains the explicit `X-Business-ID` context maintained by the frontend client. Switching workspace does not mutate any Business record.
- Owners can see inactive owned businesses in the Businesses portfolio and reactivate them. Members only see active businesses available through membership.
- Business create/update/activate/deactivate/delete writes append immutable `AuditEvent` evidence with the HTTP request identity.

## UI cutover

The frozen Add/Edit Business UI now submits the existing server mutation adapters. The existing fields map as follows:

- `name`, `legal_name`, `vat_number`, `commercial_registration_number`, `default_currency`, `timezone` → first-class Business columns.
- legal entity type, country, city, postal code, building number, registered address and document defaults → structured Business metadata, preserving unrelated metadata keys.
- New businesses are active by default and become the selected workspace after successful creation without deactivating existing businesses.
- Deactivation removes that business from operational workspace switching while keeping it visible to its owner in the portfolio for reactivation.

## Deliberately not promoted yet

Upgrade 62 does not claim any of the nine Company Administration sections as server-authoritative. Business Profile begins in Upgrade 63; organization, users, roles/scopes, configuration/history and the final Company Administration renderer remain on the Upgrade 63–70 path.
