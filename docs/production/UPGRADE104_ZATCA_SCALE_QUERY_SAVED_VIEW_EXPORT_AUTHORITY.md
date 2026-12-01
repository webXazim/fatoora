# Upgrade 104 — ZATCA scale/query/saved-view/export authority

Upgrade 104 closes the Phase 2 register scale gap found by the post-U100 newest-frontend parity audit. It does not reopen the ZATCA signing, submission, evidence, correction, prepayment, Payroll, Inventory, Accounting, Billing, or General Documents engines.

## Production authority promoted

- The routed production **E-Invoicing** register now queries a dedicated Rust/Axum Phase 2 register endpoint instead of filtering the generic first document page in the browser.
- Query state is normalized server-side. Pagination is bounded to 100 rows per page, filtering uses a whitelist, and sorting always has an immutable document/attempt ID tie-breaker.
- Company, branch and EGS-unit grants are re-resolved with `resolve_module_access(..., "zatca")` for every register request. Restricted users cannot expand scope with query parameters.
- Register counters and financial rollups are computed across the authoritative scoped dataset, not the visible page.
- Activity uses the authoritative submission-attempt table and the same business/scope boundary.
- Saved views are persisted in `ZatcaSavedView` in PostgreSQL per user, business and resource. Production E-Invoicing does not read or write browser localStorage for saved-view authority; prototype mode retains its isolated local helper.
- Full-query CSV export repeats the same normalized query and scope plan, deliberately omits page truncation, requires `zatca.reports.export`, and returns `Cache-Control: private, no-store`.
- The saved-view resource model is generic so U105/U106 can bind Compliance Reports, aggregate Audit Trail and Submission Operations without adding another storage authority.

## Scope protection

Upgrade 104 exposes only the production E-Invoicing scale surface. Compliance Reports and aggregate Audit Trail remain owned by Upgrade 105; Submission Operations/branch lifecycle remain owned by Upgrade 106; external integrations remain U107; platform operations and final parity freeze remain U108.

## Verification

Run `python3 scripts/verify-zatca-scale-query-saved-view-export-authority-upgrade104.py`, the U103/U102/U101/U100 compatibility gates, `python3 scripts/verify-global-authority-baseline.py`, and the frontend production-freeze suite. A release is still not live-production-complete until the existing migration rehearsal, candidate-image release gate and live cutover evidence pass.
