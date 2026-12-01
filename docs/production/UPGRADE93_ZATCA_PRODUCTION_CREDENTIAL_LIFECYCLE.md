# Upgrade 93 — ZATCA Production Credential Lifecycle authority

## Scope

Upgrade 93 closes the production Production-CSID lifecycle gap without changing the frozen Inventory, Accounting or Payroll contracts. Existing first-time onboarding/compliance/Production-CSID issuance remains authoritative. This upgrade adds generation-aware renewal, portal-confirmed revocation, replacement lineage, expiry enforcement and immutable audit evidence for each EGS profile.

## Renewal authority

Production renewal is a dedicated Rust orchestration job. A setup-authorized business user submits a fresh one-time FATOORA OTP. The worker generates a fresh private key and CSR through the existing official SDK engine, stages only encrypted secret-store references in the durable job checkpoint, then sends the Production-CSID renewal request using the current Production CSID/secret for Basic authentication plus the OTP and CSR.

The live profile is **not** switched to the staged key before ZATCA accepts the renewal. On success, the response is durably checkpointed and the new Production CSID, secret, certificate, private-key reference and CSR reference are swapped together in one PostgreSQL transaction. The credential generation increments exactly once, certificate serial/validity/fingerprint evidence is retained, and an immutable `renew` lifecycle event links the previous and new credential fingerprints. Ambiguous in-flight remote submissions are never automatically duplicated.

## Revocation and replacement

Upgrade 93 does not invent a remote revocation API. The taxpayer first completes Production-CSID revocation in the FATOORA portal, then records the portal confirmation reference, reason and exact destructive confirmation phrase through the protected server command. PostgreSQL records an immutable `revoke` event, marks the credential terminally revoked, disables Phase 2/live transport and prevents later reactivation of that profile.

Replacement uses a new EGS profile with a protected `replaces_profile` link to the prior profile. Creation records immutable replacement evidence while keeping predecessor credential/device history intact. Deletion is blocked once credential lifecycle or replacement history exists.

## Expiry, runtime and secrets

X.509 certificate metadata is parsed from the Production CSID and retained as serial, issued-at and expires-at evidence. Production runtime accepts only `active`/`renewal_due` credential states and blocks an expired certificate independently of browser state. Business readiness uses the same retained state/expiry evidence. Raw OTPs, Production secrets and private keys are never returned by profile APIs; only masked secret-store references/metadata are exposed, and terminal worker failures redact the sealed OTP from the retained job payload.

## Immutable evidence

`ZatcaCredentialLifecycleEvent` is append-only at both Django and PostgreSQL boundaries. A deferred PostgreSQL profile guard enforces monotonic generation changes, requires a new generation whenever Production credential references rotate, and makes revoked state terminal. Existing Production-CSID profiles are backfilled to generation 1 with retained issue evidence.

## Frontend production cutover

Production Invoicing Units now exposes dedicated Renew CSID, Record revocation and Prepare replacement actions. Renewal accepts only an OTP; revocation requires the FATOORA portal reference, reason and exact `REVOKE PRODUCTION CSID` confirmation. The production UI never edits Production CSID/secret/private-key fields through profile PATCH.

## Explicit non-scope

Upgrade 94 owns the final end-to-end ZATCA authority/freeze proof across onboarding, issuance, submission, response, correction/evidence/retry and the credential lifecycle. Billing provider launch remains Upgrades 95–97. Inventory remains frozen at 35/35, Accounting at 41/41, and Payroll at 41/41 / 90 controlled commands.

## Release proof

Run:

```bash
node frontend/fatoora/scripts/verify-zatca-production-final-freeze.mjs
python3 scripts/verify-global-authority-baseline.py
```

Then run the frozen Inventory, Accounting, Payroll, Business Administration, Billing, migration/index and architecture/final-hardening gates before packaging.
