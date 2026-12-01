# Upgrade 66 — Business Roles & Permissions Authority

Upgrade 66 promotes the **Roles & Permissions** section of Business Administration to server authority while preserving the frozen production UI and all completed module contracts.

## Authority

- Canonical permission catalog: `business_access.BusinessPermission`
- Immutable system roles: `business_access.BusinessModuleRole` where `business IS NULL` and `is_system = true`
- Business custom roles: `business_access.BusinessModuleRole` scoped to one business
- Custom-role revision: `BusinessModuleRole.revision`
- Idempotency receipts: `BusinessRoleMutationReceipt`
- Privileged MFA policy: `BusinessAccessPolicy`
- Audit: existing immutable `AuditService`

The platform catalog now covers **all five modules**:

- General Documents — 4 permissions / 3 system roles
- ZATCA Phase 2 — 18 permissions / 4 system roles
- Inventory — 17 permissions / 5 system roles
- Payroll — 26 permissions / 6 system roles
- Accounting — 33 permissions / 10 system roles

Accounting permissions are access-contract authority only in this upgrade. Accounting operational/ledger authority remains explicitly **0/41** until Upgrades 71–89.

## Production rules

1. System roles are immutable.
2. Custom roles belong to exactly one business and one module.
3. Role module/code cannot be changed after creation.
4. Permission grants must come from the authoritative catalog of the same module.
5. Sensitive permissions are identified by the server and custom role mutation is owner/platform-staff controlled in Business Administration.
6. Every custom-role mutation requires `X-Request-ID` and is replay-safe.
7. Every update/archive requires the current role revision.
8. Assigned roles cannot be archived.
9. Payroll/Inventory roles referenced by approval workflows cannot be archived.
10. User role assignment and multi-scope grants remain unchanged and fail-closed in the shared Business Administration editor until Upgrade 67.

## Business Administration progression

Upgrade 66 advances Business Administration to **4/9** server-authoritative sections:

1. Business Profile
2. Organization
3. Users
4. Roles & Permissions

Business Setup, Integrations, Configuration History, Governance Audit and the remaining final cutover stay pending.
