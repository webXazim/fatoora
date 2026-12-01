# ZATCA Control Plane

ZATCA execution is Rust-owned. This Django package contains database models, admin/configuration APIs, migrations, readiness/evidence selectors and operator reports only.

Rust owns:

- Phase 1 canonical record + TLV QR synchronization;
- Phase 2 immutable snapshots and EGS ICV/PIH chain state;
- UBL XML construction and official SDK signing/validation;
- onboarding, CSR, Compliance CSID and Production CSID issuance;
- encrypted credential storage/decryption;
- clearance/reporting HTTP transport and retry/ambiguous-outcome handling;
- ZATCA artifact writes and customer-facing operational flows.

Django deliberately does **not** receive the ZATCA credential encryption/checkpoint keys in production. Credential fields exposed through the control-plane APIs are masked/opaque references only. Readiness code may verify that a `local:` reference and encrypted artifact envelope exist, but it never opens the secret.

## Environments

Profiles may target sandbox, simulation or production. Runtime submission uses the Rust workers for every environment. There is no manual/local-simulation Python transport fallback.

Production invoice clearance/reporting remains separately protected by the production runtime/cutover controls. Production onboarding and Production CSID issuance can be completed before enabling live invoice submission.

## Operator checks

Useful control-plane commands include:

```bash
python manage.py check_rust_zatca_transport_readiness --strict
python manage.py check_rust_zatca_orchestration_readiness --strict
python manage.py check_zatca_final_readiness
python manage.py check_zatca_official_testing_plan
python manage.py check_zatca_production_cutover
python manage.py check_zatca_transport_health
```

These commands inspect PostgreSQL state, opaque credential references, file permissions/evidence and lifecycle state. They do not submit invoices or decrypt credentials.
