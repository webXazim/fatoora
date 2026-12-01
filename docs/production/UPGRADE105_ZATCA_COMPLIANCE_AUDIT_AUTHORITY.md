# Upgrade 105 — ZATCA Compliance Reports + aggregate Audit Trail authority

Upgrade 105 promotes the two remaining Phase 2 compliance-history pages from prototype/browser-derived state to retained server evidence. It does not alter document issuance, submission orchestration, credential mutation, or the Upgrade 104 register/query contract.

## Production authority promoted

- `GET /zatca/compliance-reports` provides server pagination, deterministic sorting/filtering, scoped aggregates, branch/EGS filter options and Register/Exceptions/Evidence counts.
- Compliance rows are derived from retained Phase 2 document records, locked snapshots, XML/clearance artifacts, submission attempts, document attachments, delivery audit events and document relationships.
- `GET /zatca/compliance-reports/export` executes the same normalized full query and requires `zatca.reports.export`; it never truncates to the visible page.
- `GET /zatca/compliance-reports/evidence-manifest` produces a no-store retained-evidence index for the full scoped query and requires `zatca.evidence.export`. Immutable per-document evidence packs remain owned by the existing ZATCA evidence-pack endpoint.
- `GET /zatca/audit-trail` aggregates document status history, submission attempts, relationships, attachments, retained audit events and credential lifecycle events under the same business/branch/EGS scope rules.
- `GET /zatca/audit-trail/export` exports the full normalized audit query and requires `zatca.evidence.export`.
- Existing PostgreSQL `ZatcaSavedView` authority is reused for `compliance-reports` and `audit-trail`; production does not hydrate either page from browser `localStorage`.
- Production routing enables only Compliance Reports and Audit Trail. External Integrations remains fail-closed for Upgrade 107.

## Scope protection

Upgrade 105 is migration-free because the required evidence is already retained in authoritative tables. It does not create a duplicate compliance/audit store. Payroll, Inventory, Accounting, Billing, General Documents, ZATCA prepayment/adjustment, and the Upgrade 104 E-Invoicing query surface remain frozen.

## Verification

Run `python3 scripts/verify-zatca-compliance-audit-authority-upgrade105.py`, the U104–U100 compatibility gates, `python3 scripts/verify-global-authority-baseline.py`, and the frontend production-freeze suite. Upgrade 106 owns Submission Operations + branch lifecycle completion.
