# ZATCA Phase 2 completion review

Follow-up implementation: [signing and customer-output closure](ZATCA_PHASE2_SIGNING_AND_OUTPUT_CLOSURE.md). Deployment and connected acceptance remain required.

**Current status:** a subsequent [production gap audit](ZATCA_PHASE2_PRODUCTION_GAP_AUDIT.md) identified six additional engineering areas and lists the remaining deployed/live acceptance gates. The implementation and test evidence below describes the completed earlier packages; it is not a declaration of overall production compliance.

Reviewed 2026-11-02 in the local Docs workspace, based on revision `399ca379fd7642d4b8f6d90794f77de7691ddaa7`. Changes are uncommitted and have not been deployed.

The five implementation packages identified in the [second-pass audit](ZATCA_PHASE2_SECOND_PASS_AUDIT.md) are implemented. Local qualification is separate from connected simulation acceptance and production cutover. This review does not certify a taxpayer or authorize sending a production invoice.

## Implemented packages

| Package | Result and safeguards |
|---|---|
| Generation time and reporting deadline | Fresh invoices use the server's Saudi generation instant. Old/future issue dates are blocked; transaction completion and supply date are separate inputs. Rejected B2C technical replacements retain their original transaction date and reporting origin while obtaining a new generation timestamp. Replacements are linked to a rejected original from the same EGS, and a second replacement cannot freeze against that same original. Accepted replacements reconcile the original reporting obligation once, retaining its rejection and audit evidence. B2B replacements use the current Saudi date. |
| Frozen customer PDF and Arabic | Required parties, addresses, invoice lines, totals, dates and QR come from the locked snapshot and retained XML. Later master/editor changes cannot override those legal values. Arabic or bilingual taxpayer content is required before ordinary customer invoices freeze; the app does not invent translations. The PDF includes the buyer address, registration details and issue time. Test-environment PDFs have a visible test-copy label. |
| Customer-output evidence | A single Docs Rust evidence boundary protects PDF generation/persistence, authenticated downloads, customer links and email dispatch. Ordinary B2B requires a matching successful exchange and cleared XML matching the retained response. Exceptional standard reporting requires the exact retained HTTP 303 instruction and accepted reporting of the same bytes. Wrong environment, hash, gateway errors, missing cleared XML and unbound legacy PDFs are blocked. B2C issuance can precede reporting acceptance under its issued-document policy. |
| XML filename | Authenticated and customer XML exports use frozen seller VAT, invoice date/time and sanitized invoice number. The name cannot escape its directory. The download/delivery checksum is the actual official XML byte hash. |
| Outage and recovery | Environment/EGS-scoped handlers and UI record failure, manual portal notification, restoration, manual resolution notification and transaction-ledger reconciliation. Immutable audit events, permission/scope checks, revision checks and stable idempotency protect the history. Unresolved invoice/reporting backlog blocks completion. Test references use `TEST-`; recording an internal event never sends a notification to ZATCA. Both production Nginx topologies forward this endpoint to Rust. |

## Additional issues closed during qualification

- Preserve original signed XML when clearance returns authority XML; use the QR from the selected authoritative XML for customer output.
- Recognize each test environment's post-compliance invoice credential while preventing reference reuse across environments. The API name “Production CSID” does not make a simulation credential a production credential.
- Scope production operations totals, overdue counts and alert acknowledgements to production and the operator's branch/EGS access. Totals are independent of the current queue page.
- Add a read-only restored-data auditor to the Rust image and restore rehearsal. It checks encrypted credential/job/checkpoint readability, retained artifact checksums, sequence continuity/head and missing sequence state, and ambiguous exchanges. It emits sanitized evidence and never authorizes job replay. Final cutover requires its passing, checksum-bound report.
- Keep new frontend state scoped to the selected business, environment and unit. Notification errors reset on navigation; recovery requests retain server error details.

## Qualification evidence

Evidence logs and `zatca-phase2-completion-evidence.json` are under the Codex task artifact directory. The manifest binds the reviewed source files to SHA-256 hashes; it is local qualification evidence, not a deployed release receipt.

| Check | Result |
|---|---|
| Affected Rust crates, including API and renderer | 112 ordinary tests passed; SDK/PostgreSQL/visual entry points are invoked separately (`zatca-round6-rust.log`) |
| Pinned official SDK 3.4.8, Java 11 | 23 invoice/note/tax/time scenarios, three environment CSR templates and tamper/key negative cases passed (`zatca-round4-native-sdk.log`) |
| Actual native API and snapshot-time handlers on isolated PostgreSQL 18 | 10 passed, including tenant authorization, all outage stages, backlog block, replay/conflict, production isolation, old/future dates, rejected B2C date/SLA retention and duplicate replacement prevention (`zatca-round6-api-time.log`) |
| Remaining selected backend Phase 2 release cases on isolated PostgreSQL 18 | 140 passed (`zatca-round7-backend-remaining.log`). Together with the separate 10-case native API/time run, all 150 selected release cases passed. This includes 33 output-evidence cases, eight restore cases, and 12 accepted-replacement recovery cases. |
| Browser onboarding/recovery fixture | Passed desktop/tablet/mobile system light/dark, expired OTP/retry, six required scenarios, selected-unit actions, all five outage stages, error/retry and unit isolation (`zatca-round7-browser.log`); gateway replies are mocked |
| Frontend production freeze and build | Passed (`zatca-round6-freeze.log`, `zatca-round5-build.log`); existing bundling warnings remain |
| Whole frontend lint | Zero errors, 80 existing warnings; lint rules remain enabled (`zatca-round5-lint.json`) |
| Native Arabic PDF fixture | Rendered and visually reviewed; Arabic text, legal values, line totals, QR position and test-copy labels are legible on one page. Its sample QR is for layout qualification; real Phase 2 cryptographic/SDK validation is the separate SDK matrix. |
| Authority/credential/evidence checks and migration drift | Passed; no model migration drift (`zatca-round5-controls.log`); final source verification additionally checks both outage proxy paths |
| Restore/cutover scripts | Bash syntax and nine embedded Python blocks passed. Native restore tests use synthetic encrypted artifacts and never replay jobs. |

Docker Desktop currently reports that it cannot start. The current Rust image build, full container restore rehearsal and PostgreSQL 16 rerun were therefore not established. The earlier PostgreSQL 16 baseline is historical evidence only; these new database cases use isolated PostgreSQL 18. No Docker reset or unrelated container/image removal was performed.

The temporary PostgreSQL 18 qualification server was stopped and its exact task-specific data directory removed after the successful runs. Browser fixtures close their local servers after testing.

This is the selected Phase 2 release suite, not a passing claim for every repository test. Older tests that import retired Python writers or target routes now owned by Rust remain outside that claim.

## Deployment and connected acceptance still required

1. Build and deploy the reviewed application, migrations, Rust image and both proxy configurations. Run the deployment readiness, clock, access, storage and recovery checks against that deployment. A local settings check cannot establish their deployed state.
2. Start with a clean simulation EGS and the authorized operator's fresh Simulation Portal OTP. Complete compliance onboarding, required accepted scenarios and the simulation invoice credential, then representative invoices and linked notes. Retain selected-EGS gateway/XML/PDF/QR evidence with `scripts/zatca-regression-audit.py`.
3. Execute the isolated restore/recovery rehearsal on the real backup and encryption-key set, with sending disabled. Review pending jobs and any ambiguous outcome before enabling workers. Synthetic restore tests do not establish the hosting/storage retention policy or actual backup recoverability.
4. Separately onboard production and review selected-unit cutover evidence. Keep production invoice sending disabled until the authorized review passes; the first production invoice must represent a real authorized transaction.

No OTP, live credential, government submission or deployed production-control change was made in these local rounds.

## Official references

- [Detailed technical guideline](https://zatca.gov.sa/en/E-Invoicing/Introduction/Guidelines/Documents/E-invoicing-Detailed-Technical-Guideline.pdf), including rejected-document recovery and clearance-disabled reporting.
- [XML Implementation Standard](https://zatca.gov.sa/ar/E-Invoicing/SystemsDevelopers/Documents/20230519_ZATCA_Electronic_Invoice_XML_Implementation_Standard_%20vF.pdf), including date/time and filename conventions.
- [Arabic content guidance](https://zatca.gov.sa/en/E-Invoicing/Introduction/FAQ/Pages/default.aspx?page=FAQ_041).
- [Failure notification service](https://zatca.gov.sa/en/E-Invoicing/FailureNotifications/Pages/VerifyTaxpayer.aspx) and [Arabic service information](https://zatca.gov.sa/ar/E-Invoicing/FailureNotifications/Pages/VerifyTaxpayer.aspx).

Continue with the [live cutover runbook](ZATCA_PHASE2_LIVE_CUTOVER_RUNBOOK.md).
