# Upgrade 67 — Business Module Assignments & Scopes

Upgrade 67 promotes the shared Business Administration access editor to server authority without changing the frozen product UI.

## Authority

- `BusinessMembership.revision` guards the user-level access snapshot.
- `BusinessModuleAssignment.revision` guards each module assignment.
- `BusinessAssignmentMutationReceipt` makes complete-replacement mutations request-idempotent.
- The Business Owner has implicit module authority and cannot be narrowed by assignment rows.
- A complete user access replacement is atomic inside one database transaction.
- General Documents is company-scoped in the current contract.
- ZATCA scopes resolve against active issuing branches and EGS units.
- Payroll scopes resolve against the published Payroll scope catalog.
- Inventory scopes resolve against the published Inventory organization.
- Accounting access can be company/branch scoped using the canonical Payroll-owned branch master while Accounting operations remain 0/41 until Upgrades 71–89.

## Production UI

The Business Users drawer can now add/remove product access and choose server roles. Payroll and Inventory advanced access editors now persist reusable roles, exact per-user permission overrides, and additive published scopes through the shared authority. Production no longer delegates these edits to prototype/local state.

## Safety

- `X-Business-ID` tenant context is explicit.
- `X-Request-ID` is mandatory for writes.
- Stale membership or assignment revisions return `409`.
- Company scope cannot be combined with narrower grants.
- Unknown/inactive scope targets fail closed.
- Custom roles must belong to the selected business; cross-module permissions are rejected.
- Assignment changes emit immutable audit evidence.

Business Administration remains **4/9** server-authoritative sections: Upgrade 67 completes the access capability inside the already-promoted Users/Roles sections rather than inventing a fifth section.
