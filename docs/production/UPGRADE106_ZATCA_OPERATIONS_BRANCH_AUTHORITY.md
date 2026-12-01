# Upgrade 106 — ZATCA Submission Operations + branch lifecycle authority

Upgrade 106 promotes the remaining Phase 2 operational surfaces without creating a second submission engine. The Rust API reads retained reporting jobs and submission attempts under the existing `resolve_module_access(zatca)` company/branch/EGS scopes, derives incidents and SLA/credential alerts, and records acknowledgement idempotently as immutable audit evidence when the caller has `zatca.alerts.acknowledge`. Reviewed B2C recovery continues to re-arm the existing immutable reporting job; rejected clearance evidence is never force-retried.

Issuing branches are now first-class PostgreSQL identities with stable UUIDs, unique business codes, address/seller context, revision control, active/inactive/retired lifecycle and one active default per business. `ZatcaIntegrationProfile.issuing_branch_id` is the stable EGS→branch binding. The historical one-active-profile-per-business/environment constraint is removed so multiple EGS units can operate concurrently. Branch/EGS legal identity locks after onboarding, credentials, sequence or Phase 2 document history exists; replacement records preserve history rather than mutating it. U104/U105 scoped register/compliance/audit paths prefer these stable branch/profile identities while keeping retained legacy metadata fallback.

## Production boundaries

- No second clearance/reporting transport is introduced.
- Browser state is not submission/incident/alert/branch authority in production.
- Branch lifecycle changes require company-wide `zatca.units.manage`; alert acknowledgement requires `zatca.alerts.acknowledge`.
- A branch cannot deactivate/retire while active EGS profiles remain attached.
- The first active branch becomes default automatically; default changes are revision/audit protected.
- Production EGS creation requires an active authoritative branch UUID.
- External Integrations remain fail-closed until Upgrade 107.

## Verification

Run `python3 scripts/verify-zatca-operations-branch-authority-upgrade106.py`, `python3 scripts/verify-global-authority-baseline.py`, the U105→U100 compatibility gates, the U103 mixed-category XML smoke, and the frontend production-freeze suite.
