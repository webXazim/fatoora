# Upgrade 65 — Business Users Lifecycle

Upgrade 65 promotes the Business Administration **Users** section to production server authority without prematurely promoting the shared Roles & Permissions or multi-module scope editor planned for Upgrades 66–67.

## Authority boundary

Django/PostgreSQL is authoritative for business user identities, credentials and membership lifecycle:

- owner-created business users with name, username, email, phone and job title;
- password hashing through Django's password framework and configured password validators;
- password-change-required lifecycle metadata; raw passwords are never returned or persisted in mutation receipts;
- active, invited, suspended and archived business membership states;
- optimistic membership revision protection;
- request-id idempotency receipts and immutable audit events;
- safe delete of genuinely unused identities, otherwise archive is required;
- self-suspension/archive protection and immutable Business Owner identity;
- active/inactive state remains business-membership scoped unless an identity has no other active business authority.

The Business Users read model includes existing authoritative Payroll/Inventory module assignments. Shared role/permission and scope editing is deliberately read-only in the Company Administration Users drawer until Upgrades 66–67. Module-specific Payroll and Inventory access pages remain authoritative meanwhile.

## Tenant and privacy behavior

Every frontend request sends the selected business explicitly in `X-Business-ID`. Owners/platform staff and users with module user-management permission can read the full directory. Ordinary active members receive only their own server identity/access snapshot so the production shell can resolve their real module access without exposing the employee directory.

Changing business clears the previous business user snapshot before the new server result arrives. Production does not load or persist `a2docs.prototype.companyUsers.v1`; that browser store remains available only under `/ui-prototype`.

## Schema changes

- `accounts_user.password_change_required`
- `business_access_businessmembership.revision`
- `business_access_businessusermutationreceipt`

The receipt stores only a keyed HMAC of submitted password material for idempotency comparison; it never stores the password.

## Production APIs

- `GET /api/v1/business-admin/users/`
- `POST /api/v1/business-admin/users/`
- `PATCH /api/v1/business-admin/users/{user_id}/`
- `POST /api/v1/business-admin/users/{user_id}/delete-unused/`

Mutations require `X-Request-ID`. Update/delete also require `expectedRevision`.

## Upgrade gate

Run:

```bash
python3 scripts/verify-business-users-upgrade65.py
python3 scripts/verify-global-authority-baseline.py
```

After this upgrade, Business Administration is **3/9** production-authoritative: Profile, Organization and Users.
