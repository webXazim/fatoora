# ZATCA Phase 2 second-pass audit

**Historical findings:** the five packages below have since been implemented locally. See the [completion review](ZATCA_PHASE2_COMPLETION_REVIEW.md) for current implementation, qualification and deployment status. The findings and evidence below describe the earlier review point.

Reviewed 2026-11-02 against the current uncommitted Docs workspace, based on revision `399ca379fd7642d4b8f6d90794f77de7691ddaa7`.

**Decision: proceed with controlled local qualification; production readiness is not established.** Five follow-up packages remain below. This review did not create a live EGS, use an OTP, obtain a credential, submit an invoice or change deployed production controls. Local test passes are not government acceptance.

## Additional findings

| Priority | Package | Verified finding and required result |
|---|---|---|
| P1 | Authoritative invoice time and reporting deadline | `rust/crates/documents/src/phase2_support.rs:500–501` combines the editable issue date with the current UTC time. The engine validates timestamp syntax but does not establish generation-time provenance. Orchestration starts the reporting deadline from `document.issued_at`/finalization, which can differ from the XML timestamp. Use a server-owned generation instant, a defined KSA/UTC date policy, and explicit controlled correction/outage rules. Distinguish transaction/supply date from generation time; do not fabricate midnight/day combinations. Test old/future dates, KSA midnight, delayed signing, rejected B2B replacement and B2C correction. |
| P1 | Frozen customer output and Arabic qualification | `rust/crates/renderer/src/lib.rs:358–409` loads current business/seller/buyer masters without joining the immutable ZATCA snapshot. The model also takes its timestamp from document creation (`:638`). A later master edit can change a regenerated customer copy while the XML stays frozen. Render legal invoice data from the frozen canonical/party snapshot, bind the PDF to its hash/version and exact QR, and prove regeneration after master edits preserves it. Arabic names/descriptions are available in parts of the renderer but a complete Arabic/bilingual customer output has not been qualified. Qualify mandatory visible content, shaping, amounts and QR on representative PDFs. |
| P1 | Evidence-complete output eligibility | `rust/crates/documents/src/support.rs:1543–1554` allows accepted standard records to fall back to signed XML without distinguishing an ordinary clearance from the retained-303 reporting exception. `document-delivery/src/lib.rs:542–545` and `generation/src/lib.rs:266–278` also rely on lifecycle labels at this boundary. Normal transport already verifies returned XML identity; strengthen these consumers to require the matching successful exchange and cleared XML for ordinary B2B, or matching retained 303 plus accepted reporting for the exception. Test stale success labels, wrong environment/hash, missing cleared XML and the valid exception through the actual Rust output routes. |
| P2 | Prescribed XML export filename | `rust/crates/documents/src/support.rs:1822` currently emits `<number>-zatca-signed.xml`. Implement the prescribed seller VAT, issue date/time and sanitized invoice number filename using immutable invoice data. Exercise authenticated download and customer XML delivery, including non-ASCII invoice numbers. |
| P2 | Outage notification and recovery procedure | Existing operations pages show incidents/acknowledgements, but no FATOORA failure-notification link or explicit notification/resolution procedure was found in the ZATCA flow/runbook. Add operator guidance, record the external notification reference through an audited workflow, retain downtime transactions and reconcile the backlog. An internal acknowledgement must not imply notification to ZATCA. |

The time, filename and invoice-content criteria should be checked against the [XML Implementation Standard, sections 7.3 and 14](https://zatca.gov.sa/ar/E-Invoicing/SystemsDevelopers/Documents/20230519_ZATCA_Electronic_Invoice_XML_Implementation_Standard_%20vF.pdf), [security requirements](https://zatca.gov.sa/en/E-Invoicing/SystemsDevelopers/Pages/Security-Requirements.aspx) and [Arabic invoice-content guidance](https://zatca.gov.sa/en/E-Invoicing/Introduction/FAQ/Pages/default.aspx?page=FAQ_041). Clearance, rejection/correction and exceptional reporting are described in the [detailed technical guideline](https://zatca.gov.sa/en/E-Invoicing/Introduction/Guidelines/Documents/E-invoicing-Detailed-Technical-Guideline.pdf). The official [failure-notification service](https://zatca.gov.sa/en/E-Invoicing/FailureNotifications/Pages/VerifyTaxpayer.aspx) covers incidents preventing invoice generation; its [Arabic page](https://zatca.gov.sa/ar/E-Invoicing/FailureNotifications/Pages/VerifyTaxpayer.aspx) also calls for notification after resolution and electronic issuance for downtime transactions.

These are source findings and qualification requirements, not a claim that a live taxpayer invoice has already failed. In particular, actual cleared XML is verified by transport before ordinary successful clearance; the output finding concerns consistent protection of retained/legacy data and the new exception across every consumer.

## Upgrades already implemented locally

- Exact sandbox/simulation/production queue identity; simulation no longer falls into the sandbox evidence bucket.
- Invoice transport uses the selected environment's post-compliance invoice credential, independently of the Compliance CSID. Credential-state/expiry checks also apply to live test environments.
- Five visible onboarding stages, legal/branch preflight, environment-specific OTP explanation, scenario preparation plus queueing, selected-unit state isolation and credential gating.
- HTTP 303 clearance-disabled transition retains the original exchange and idempotently queues reporting of the same signed document, without following arbitrary redirects, resigning or reserving another ICV. Python lifecycle/evidence policy and register labels recognize this exception. The additional Rust output-consumer qualification above remains open.
- Draft-save serialization and stale-result protection across unit/business/environment changes; production controls remain separate.
- Frontend release lint debt resolved without disabling rules; non-component exports moved into local helper modules and static verifiers updated to follow them. This is Docs-only code, not shared between services.

## Local evidence

Evidence files are in the task artifact directory. Counts below are separate suites and must not be added into a claim of full-system certification.

| Check | Result |
|---|---|
| Selected backend Phase 2 release suite on disposable PostgreSQL 16 | 86 passed (`zatca-upgrade-backend-final.log`) |
| Actual Rust 303 transition through PostgreSQL | Included in the backend suite; three environments, idempotency, exact signed bytes, unchanged chain and rejected mixed-environment proof |
| Official pinned SDK with native Rust engine | 21 invoice/note/tax scenarios, 3 environment CSR templates and negative tamper/key cases passed (`zatca-upgrade-native-sdk.log`) |
| Environment/register SQL | Eight actual SQL isolation checks passed on PostgreSQL 16 |
| Browser onboarding/environment fixtures | Passed at desktop/tablet/mobile sizes in system light and dark modes (`zatca-upgrade-ui-final.log`); gateway responses are mocked |
| Draft queue state tests | 4 passed |
| General document autosave / structured builders | 11 / 39 passed |
| Rust Phase 2/document crates | 21 ordinary tests passed; SDK and PostgreSQL integration tests run separately (`zatca-upgrade-rust-release.log`) |
| Rust delivery crate | 2 passed; these existing tests do not establish the new output-proof package above |
| Frontend production freeze / production build | Passed (`zatca-upgrade-freeze-final.log`, `zatca-upgrade-build-final.log`) |
| Whole frontend ESLint | 0 errors, 80 warnings; rules unchanged (`zatca-upgrade-lint-release.json`) |
| Migration drift / authority / credential lifecycle / evidence negative cases | Passed (`zatca-upgrade-controls-final.log`) |

The full backend suite was not established as passing. Older Python PDF/storage and deletion tests import retired services; older Python customer-delivery tests target routes now owned by Rust. Port their coverage to the current authority rather than restoring obsolete Python transport/writers or suppressing the failures.

## Remaining deployment and live evidence

1. Close the P1 source packages before calling the production invoice/output flow complete. Local fixture testing can continue while they are addressed; do not promote the present workspace as production-complete.
2. Use the authorized operator's fresh Simulation Portal OTP in the website with a clean, separately scoped EGS. Obtain its Compliance CSID, all required accepted compliance checks and its simulation invoice credential. Run representative standard/simplified invoices and linked notes; retain real gateway responses and exact XML/PDF/QR evidence. Use the selected-EGS regression audit, not only the browser's status badges.
3. On the actual deployment, prove certificate expiry/renewal/revocation/replacement behavior, ambiguous transport recovery, reporting SLA alerts, immutable logs, access control, clock synchronization and archive access/retention. First-time onboarding is already protected against repeating on a profile with credentials; no repeat-onboarding gap was confirmed.
4. Strengthen/execute restore qualification. The current rehearsal checks database restore, manifest checksums and counts, but does not prove restored CSID secrets decrypt, every retained artifact matches its expected hash, or EGS sequence heads and outstanding jobs reconcile safely. Restore into an isolated environment with sending disabled and test these properties. Verify hosting/storage and retention obligations for the taxpayer; the 14-day backup rotation is not the invoice-retention policy.
5. Only after reviewed simulation and release evidence: separately onboard production, review selected-unit cutover controls, then issue the first authorized real transaction. No dummy sales or simulation credentials in production.

See the [initial readiness map](ZATCA_END_TO_END_PRODUCTION_READINESS_MAP.md) and [live cutover runbook](ZATCA_PHASE2_LIVE_CUTOVER_RUNBOOK.md) for the operator sequence. All changes remain local and uncommitted at the time of this review; no deployment is implied.

Temporary PostgreSQL 16 Docker and PostgreSQL 18 WSL qualification servers were stopped after verification; the task-specific WSL data directory was removed.
