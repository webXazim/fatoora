# Upgrade 107 — ZATCA External Integrations authority

Upgrade 107 promotes the newest routed **External Integrations** UI from prototype/localStorage behavior to retained production authority without creating a second invoicing or ZATCA submission engine.

## Authority promoted

- `ZatcaExternalIntegration` is the PostgreSQL client registry. Each integration belongs to exactly one business and one active issuing branch, with an optional exact production EGS binding, optimistic revision, lifecycle state and immutable configuration audit evidence.
- Rust/Axum generates the client id/secrets. Raw client secrets, webhook destinations and webhook signing secrets are encrypted in the existing ZATCA secret store; PostgreSQL keeps only opaque references/fingerprints. Secrets are returned only on initial issuance or rotation.
- Management requires `zatca.integrations.view` / `zatca.integrations.manage` and rechecks the operator's branch/EGS access scope server-side.
- Public invoice ingress accepts either HMAC-signed API-key requests or short-lived client-credentials bearer tokens. Tenant, issuing branch and EGS are derived from the authenticated integration record and cannot be supplied or overridden by invoice JSON.
- `Idempotency-Key` is mandatory. Its SHA-256 digest is retained in a unique integration/direction delivery record and the Documents runtime receives a stable derived create key, so retries cannot create a second invoice.
- External invoices are ordinary authoritative Phase 2 Documents. Ingress freezes the immutable Phase 2 snapshot. Operators run official SDK validation on that snapshot before using the existing ZATCA orchestration. Auto-submit is disabled until a durable SDK-validation-to-submission workflow exists; U107 does not create a separate clearance/reporting implementation.
- Terminal transport results enqueue retained outbound webhook deliveries. The general Rust worker signs payloads, requires HTTPS, rejects local/private destinations, disables redirects, retains immutable attempt hashes/status and uses the existing durable EngineJob/outbox retry mechanism.
- Production External Integrations reads/mutates only the server contract. Prototype `localStorage` remains isolated to non-production mode.

## Security boundaries

ZATCA private keys, Production CSIDs and ZATCA API secrets are never exposed to an external integration. External SaaS credentials are separate. Revocation is terminal; credential rotation increments generation and revokes issued bearer tokens. Changing auth mode also revokes outstanding tokens. Webhook configuration preserves masked values and never round-trips decrypted destinations into normal UI state.

## Verification

Run `python3 scripts/verify-zatca-external-integrations-authority-upgrade107.py`, the U106→U100 compatibility chain, `python3 scripts/verify-global-authority-baseline.py`, the U103 mixed-category XML smoke and the frontend production-freeze suite. Upgrade 108 remains the only newest-frontend parity upgrade after this promotion.
