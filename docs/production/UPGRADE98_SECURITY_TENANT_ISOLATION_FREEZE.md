# Upgrade 98 — Security & tenant-isolation freeze

## Scope

Upgrade 98 freezes the shared security boundary after the module and cross-module authorities are complete. It does not add a business feature or create a second authorization store. It makes tenant selection, support access, sessions/tokens, private evidence, edge throttling and audit behavior explicit and machine-verifiable across Django, Rust and Nginx.

## Tenant authority

A user's **natural businesses** are only businesses they own or active businesses in which they hold an active membership. Django `is_staff` by itself does not add customer tenants. Deliberate platform support access requires `business_access.platform_tenant_access`; superusers retain break-glass access. `resolve_access_business()` records `security.platform_tenant_access` whenever either authority enters a business outside the user's natural set.

Rust resolves the same Django permission from direct/group permission tables before it can use the platform-operator branch of module access. The Upgrade 96 commercial product assignment remains a separate mandatory condition, so platform authority does not manufacture a paid module entitlement.

## Object and background isolation

Existing module APIs keep business-scoped lookups and cross-business negative tests. Upgrade 97 Accounting background jobs retain the source `business_id`, resolve source records within that business and recheck Upgrade 96 Accounting commercial entitlement before posting. Cross-business object IDs therefore cannot become a background bypass.

## Private files and uploads

Public `/media/` serving remains disabled in both production Nginx topologies. Documents, ZATCA and Inventory retain their existing private evidence stores. New Accounting payable, expense, bank-statement and VAT-filing evidence uses `accounting/<category>/<business-id>/<random>_<basename>` paths. Sensitive Accounting downloads are business-authorized, audited and returned with `Cache-Control: private, no-store`, `Pragma: no-cache`, `X-Content-Type-Options: nosniff` and `Referrer-Policy: no-referrer`.

Existing retained Accounting file paths are not destructively rewritten; authorization remains database/business scoped for historical files.

## Production authentication and edge controls

- Production hosts and CSRF/CORS origins must be explicit HTTPS values: wildcard, leading-dot and localhost forms are rejected.
- Session/CSRF SameSite must be `Lax` or `Strict`; cookies stay secure and session cookies HTTP-only.
- JWT remains RS256 with issuer, required audience and explicit signing/verifying material.
- Production Rust authentication requires a currently active Django session.
- Nginx applies per-real-client request and connection limits to Rust-owned APIs, with a stricter auth limit. Cloudflare's client IP is used when present, otherwise the socket client address is used.
- Existing provider/ZATCA secrets remain server-side; ZATCA credential material remains in its encrypted private secret store with traversal-safe paths and restrictive filesystem modes.

## Verification

`tests/test_security_tenant_isolation_upgrade98.py` protects the ordinary-staff denial, explicit support permission, break-glass audit and business-randomized Accounting evidence path. Existing module IDOR tests remain part of the frozen suite.

Run:

```bash
python3 scripts/verify-security-tenant-isolation-upgrade98.py
python3 scripts/verify-global-authority-baseline.py
python3 scripts/verify-django-index-names.py
python3 scripts/verify-migration-sql-percent-escaping.py
```

Then run all frozen Business Administration, Accounting, Inventory, Payroll, ZATCA, Billing, cross-module and final architecture gates before packaging.
