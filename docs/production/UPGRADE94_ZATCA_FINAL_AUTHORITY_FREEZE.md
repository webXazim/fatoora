# Upgrade 94 — ZATCA Phase 2 final end-to-end authority freeze

## Scope

Upgrade 94 does not create a second ZATCA engine. It freezes the already-built production authorities into one release contract from EGS onboarding through document issuance/submission, ZATCA response handling, correction, retained evidence, safe reporting recovery, customer delivery and the Upgrade 93 credential lifecycle. Inventory remains frozen at 35/35, Accounting at 41/41 and Payroll at 41/41 / 90 commands.

## Production routing correction

The final freeze found a real proxy drift: Rust owned `renew-credential` and `revoke-credential`, but the production Nginx ZATCA allowlist had not been advanced with Upgrade 93. The frontend VPS topology was also missing `validate-document` and `prepare-compliance-sample`. Upgrade 94 makes both production Nginx configurations route the complete Rust-owned ZATCA command set to Axum while leaving Django-owned administration/readiness routes on Django. The U94 verifier compares this ownership boundary with the Rust route table so future route additions cannot silently fall through to the wrong backend.

## Frozen lifecycle contract

- **Onboarding / compliance / Production CSID:** Rust control jobs, protected by business scope + setup permission, with Django/PostgreSQL retained profile/evidence state.
- **Draft / snapshot / validation:** only the isolated Phase 2 document workspace may enter the live lane; the frozen snapshot is authoritative and local XML/signing validation is Rust-owned.
- **Issue / submit:** Rust orchestration chooses Clearance for standard (B2B) and Reporting for simplified (B2C), enforces production cutover/readiness and queues idempotent durable jobs.
- **Response:** Rust transport retains request/response hashes and attempt evidence. Production B2B success is incomplete until official cleared XML is retained; simplified reporting retains the durable 24-hour queue/SLA evidence.
- **Correction:** rejected/failed locked documents are not edited. Credit/debit notes and corrected invoices are new controlled Phase 2 documents with new UUID/hash/ICV/timestamp requirements and source linkage.
- **Evidence / retention:** frozen snapshot, signed/submitted/cleared XML, attempts, hashes, artifact integrity and audit evidence remain retained. Phase 2 history prevents destructive delete.
- **Retry / recovery:** the Rust recovery state blocks retransmission after an ambiguous remote result, requires correction after rejection, and only re-arms the same immutable reporting job after explicit retryable failure with idempotency + manual retry limits.
- **Customer delivery:** B2B customer sharing remains blocked until clearance evidence exists; B2C issued copy may remain available while reporting recovery is managed.
- **Credentials:** U93 renewal/revocation/replacement/expiry rules remain part of the same frozen transport boundary.

The machine-readable contract is `docs/production/ZATCA_PHASE2_FINAL_AUTHORITY_CONTRACT.json`.

## Release proof

Run:

```bash
node frontend/fatoora/scripts/verify-zatca-production-final-freeze.mjs
python3 scripts/verify-global-authority-baseline.py
```

The Phase 2 production release gate also includes corrections, customer delivery, delete/archive retention, operations/recovery, production administration, SDK/chain, onboarding, reporting queue, evidence and safety QA tests. Full Django/Cargo/frontend builds remain mandatory in the production-equivalent candidate image gate.
