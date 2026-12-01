# ZATCA Phase 2 Production Release Gate

See the [12 November 2026 validation recheck](ZATCA_PHASE2_VALIDATION_RECHECK_20261112.md) for fresh SDK, protected-token and backend qualification results and the remaining deployment/connected checks.

The production release gate validates the final Rust-authoritative ZATCA architecture. Django participates only as the admin/readiness/evidence control plane; it does not build XML, sign invoices, open ZATCA credentials, submit invoices, or render documents.

Run:

```bash
python scripts/phase2_production_release_gate.py --sdk-archive /secure/sdk/zatca-einvoicing-sdk-Java-238-R3.4.8.zip --sdk-docker
```

Optional switches:

```bash
export ZATCA_SDK_ARCHIVE=/secure/sdk/zatca-einvoicing-sdk-Java-238-R3.4.8.zip
python scripts/phase2_production_release_gate.py --sdk-docker --full
python scripts/phase2_production_release_gate.py --sdk-docker --with-docker
python scripts/phase2_production_release_gate.py --sdk-docker --skip-frontend
```

Run the complete gate on Linux with Rust and Docker available, or omit `--sdk-docker` and supply a Java 11 executable with `--sdk-java`. The gate now runs native Rust tests and the real SDK invoice/CSR regression before checking Python/control-plane syntax and migrations, Django production security configuration, retained Phase 2 readiness/evidence/policy tests, frontend lint/build, and optionally the production Docker topology. Set the database variables to a disposable PostgreSQL test database.

The SDK archive and installed runtime are checksum pinned; the runner uses public demo keys only and never sends invoices. `--control-plane-only` is explicitly incomplete. A local release-gate pass proves neither connected gateway acceptance nor production readiness. See [the validation audit](ZATCA_PHASE2_VALIDATION_AUDIT.md) for tested scenarios and current limitations.

Exit code `0` means all required local checks ran and passed. Partial runs return `2`, including `--sdk-docker`, which currently omits protected-token qualification and native SDK/database handoff. Required pytest skips fail the release run; ordinary developer pytest runs retain their normal skip behavior. Reusing dependencies (`--skip-npm-ci`) or a disposable test database (`--reuse-test-db`) still runs the checks and does not make the gate incomplete.

The SDK and signing harnesses also verify that the exact named native qualification test exists. Rust's successful "0 tests" result cannot satisfy these checks with an incorrect prebuilt binary. Run `python scripts/test_phase2_release_gate.py` to verify these failure boundaries without a database or SDK.

## Mandatory architecture assumptions

- RS256 is the only JWT algorithm.
- The private JWT signing key belongs to Django control plane; Rust receives the public verification key only.
- Phase 2 execution is Rust-only: UBL/QR/signing state, ICV/PIH, official SDK work, onboarding/CSID issuance and clearance/reporting transport.
- Django never decrypts ZATCA credential artifacts. Credential references are opaque `local:` references and the isolated Rust workers own the encryption keys.
- PDF/DOCX rendering is Rust-native.
- PostgreSQL + NATS JetStream are the durable state/event backbone; Redis/Celery are not part of the runtime.
- Production invoice transport stays locked until the explicit production runtime/cutover gates and evidence are ready.

## Required production environment

At minimum the release environment must provide real values for:

```env
SECRET_KEY=...
JWT_ALGORITHM=RS256
JWT_SIGNING_KEY_B64=...
JWT_VERIFYING_KEY_B64=...
JWT_ISSUER=docgen
JWT_AUDIENCE=docgen-web

DB_NAME=...
DB_USER=...
DB_PASSWORD=...

ZATCA_PHASE2_ENABLED=true
ZATCA_PHASE2_REQUIRE_SDK_VALIDATION=true
ZATCA_PHASE2_ALLOW_LIVE_TRANSPORT=false

ZATCA_PHASE2_LOCAL_SECRET_ENCRYPTION_KEY=...
RUST_ZATCA_JOB_SECRET_KEY=...
RUST_ZATCA_CHECKPOINT_SECRET_KEY=...
```

The three ZATCA encryption/envelope keys must be independent. They are validated by VPS preflight and injected only into the Rust services that require them; Django does not receive them.

`ZATCA_PHASE2_ALLOW_LIVE_TRANSPORT` should remain `false` while onboarding, official testing, evidence collection and cutover approval are being completed. Enabling it is a separate production-submission decision.

## Final evidence before cutover

Before allowing production clearance/reporting, review a fresh official testing dossier and confirm successful Rust sandbox/simulation compliance, clearance and reporting evidence, no ambiguous/manual-review transport state, valid credential lifecycle metadata, healthy EGS chain state, and current backup/restore readiness.
