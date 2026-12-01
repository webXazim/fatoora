# ZATCA Phase 2 production gap audit

Follow-up implementation: [signing and customer-output closure](ZATCA_PHASE2_SIGNING_AND_OUTPUT_CLOSURE.md). Deployment and connected acceptance remain required.

Reviewed 2026-11-02 against the uncommitted Docs workspace based on `399ca379fd7642d4b8f6d90794f77de7691ddaa7`.

**Decision: production readiness is not established. Six engineering areas below need closure or an explicit supported-scope restriction, followed by deployed and connected acceptance.** The previous five implementation packages remain implemented, but their passing local tests did not cover all the field-visibility and special-scenario requirements examined here.

This was an audit. No product implementation was changed, no government request was made and no production setting was enabled. A temporary renderer diagnostic was removed and the original file restored byte-for-byte; the critical product sources still match the previous completion evidence manifest.

## Engineering findings

### 1. P1 — Enforce certificate validity and revocation status at signing

`rust/crates/zatca-engine/src/lib.rs:276` reads the referenced certificate/key and invokes SDK signing/validation. `rust/crates/zatca-orchestration/src/lib.rs:767` checks profile activation and queued contract identity, but its context does not contain certificate validity dates or the current credential lifecycle state/generation. The explicit expiry/state check is in the later transport stage (`rust/crates/zatca-transport/src/lib.rs:901`). Simplified documents become issued during orchestration finalization, before that transport check.

No application CRL/OCSP implementation or retained freshness/verification evidence was found in the Rust/Django ZATCA paths. This is not a claim that every internal SDK certificate check is absent; any delegated revocation coverage must be demonstrated. Manual portal revocation already deactivates the profile, which is useful protection, but does not establish current CA revocation status.

**Required result:** verify certificate validity, environment/trust identity, credential generation/key match and current revocation evidence before signing/issuance. Recheck the relevant credential/profile state before committing issuance if it changed during signing. Test expiry after enqueue, revoked/stale/unavailable revocation evidence, a future validity start, renewal races and CA-driven revocation. Retain sanitized evidence of the decision.

The [Security Features Implementation Standard, section 2.2.1 item 14](https://zatca.gov.sa/ar/E-Invoicing/SystemsDevelopers/Documents/20230519_ZATCA_Electronic_Invoice_Security_Features_Implementation_Standards_vF.pdf) requires certificate validity checking through CRL/OCSP before stamping.

### 2. P1 — Complete mandatory customer-visible fields for supported scenarios

The frozen projection is present, but `rust/crates/renderer/src/phase2.rs:5` and `rust/crates/renderer/src/lib.rs:581` do not carry all the scenario-specific fields into the rendered customer copy.

A native diagnostic through the actual projection/model/HTML functions reproduced:

| Scenario | Frozen data | Observed customer output |
|---|---|---|
| Applied prepayment | Total SAR 115, prepaid SAR 23, payable SAR 92 | Total SAR 115; prepaid/payable amounts and the advance reference were absent |
| Exempt standard invoice | Explicit exemption reason retained in the canonical line | Reason absent from the output |
| Self-billing | `selfBilled=true` in canonical and frozen presentation data | Generic VAT Invoice title; self-billed wording absent |
| Simplified invoice | Simplified profile | Line amounts lack the required inclusive-of-VAT statement |

ZATCA's [published data dictionary](https://zatca.gov.sa/ar/E-Invoicing/SystemsDevelopers/Documents/20230519_EInvoice_Data_Dictionary%20vF.xlsx), sheet `Data dictionary`, specifies the conditional visibility in V87:W92, prepayment tax details in V132:W135, standard-invoice exemption text in V100, self-billed title wording in V10 and simplified line wording in W130. These conditions must be applied when the corresponding business data/scenario exists; they do not make every conditional field mandatory on every invoice.

**Required result:** map those visible fields from the same immutable canonical data used by XML. Include applicable prepayment taxable/VAT amounts, use the correct invoice title and bilingual wording, and qualify discounts/charges/mixed VAT, credit/debit notes, prepayments and multi-page output against the dictionary. Compare the final PDF and QR with the actual retained XML. The previous single-page visual fixture and SDK-only scenario matrix do not establish this complete correspondence.

### 3. P1 — Prevent a PDF-only B2B electronic delivery

`rust/crates/document-delivery/src/lib.rs:446` uses `request.include_xml && xml_delivery_allowed(...)`. The customer-delivery UI exposes an optional XML checkbox in `frontend/fatoora/src/features/zatca/Phase2ProductionOutputs.tsx`. The current PDF is an ordinary human-readable PDF, not a qualified PDF/A-3 container with embedded XML. Therefore the built-in delivery flow can omit the structured official invoice.

**Required result:** standard invoice/note delivery must include the authoritative XML, unless a separately implemented and validated PDF/A-3 package with embedded XML is selected. Ordinary PDF viewing/download can remain a customer copy. Full PDF/A-3 generation is not necessary if the XML delivery route is enforced. Test an explicit `include_xml=false` request at the actual API/worker boundary, not just the checkbox default.

The [detailed guideline, section 6.6](https://zatca.gov.sa/en/E-Invoicing/Introduction/Guidelines/Documents/E-Invoicing_Detailed__Guideline.pdf) distinguishes standard-invoice electronic exchange from simplified human-readable delivery.

### 4. P1 — Complete or disable simplified summary invoices

The editor exposes Summary invoice. The readiness function permits simplified summary with no buyer, and the XML builder accepts the summary flag. `rust/crates/zatca-engine/src/lib.rs:561` emits only `ActualDeliveryDate`; no `LatestDeliveryDate` emission or supply-end-date mapping was found. The snapshot mapping also lacks that field. The existing `third-party-summary` SDK fixture uses the standard profile, so it does not qualify the simplified-summary requirement.

**Required result:** require the actual named buyer and a valid supply period, preserve both dates through draft/snapshot/XML/PDF, and validate their ordering. Alternatively disable simplified summary in the UI and server until supported. Run a specific simplified-summary SDK and connected scenario.

These are the conditional simplified-summary requirements in [XML Implementation Standard rules BR-KSA-71/72](https://zatca.gov.sa/ar/E-Invoicing/SystemsDevelopers/Documents/20230519_ZATCA_Electronic_Invoice_XML_Implementation_Standard_%20vF.pdf).

### 5. P1 — Enforce the SAR-only scope on the authoritative server

The browser readiness function already blocks non-SAR issuance. However, the editor can store a USD draft, general authoritative document writes accept a three-letter currency, and `rust/crates/documents/src/phase2_support.rs:548` hardcodes canonical document/tax currency to SAR without a source-document-currency guard or conversion. The downstream engine's SAR-only check validates that generated canonical value; it cannot detect that the source document was USD.

This is a source-verified server guard gap, not a claim that ordinary browser issuance currently accepts USD, and no live USD invoice was attempted.

**Required result:** fail closed for a non-SAR source document before snapshot/signing, even through a direct API call. Keep the UI scope consistent. If foreign-currency invoicing is needed, implement and qualify document currency, SAR tax totals, exchange-rate handling and identical customer/XML representation together. Do not relabel unconverted amounts.

### 6. P2 — Align browser date readiness with the server policy

`frontend/fatoora/src/prototype/features/phase2/phase2InvoiceReadiness.ts:149` still uses the operator's local calendar. At `:152`, it also requires standard-invoice supply date to be on/after issue date. The server now uses Saudi generation dates and separately supports earlier transaction/supply dates.

A probe of the actual transpiled readiness function reproduced a date rejection for a prior-day supply and, with a UTC operator at Saudi midnight, a false future-issue-date warning. The same probe found no buyer/date/transaction issue for simplified summary without a named buyer or supply period, supporting finding 4.

**Required result:** use Saudi calendar semantics consistently and distinguish generation date from transaction/supply date. Permit valid earlier supply under the applicable issuance policy. Test UTC/other operator time zones, Saudi midnight, delayed transactions, notes and summary periods through the real readiness function and editor.

## Deployment and business acceptance still open

1. **Candidate release:** commit/review the complete change set, build the current images, run production-equivalent migrations and PostgreSQL 16 checks, and deploy the API/workers/proxies together. Docker Desktop was unable to start at the last check; current database qualification used PostgreSQL 18. No current container build or deployment is established by the local tests.
2. **Connected simulation:** use a clean simulation EGS and a fresh portal OTP, then obtain Compliance CSID, the required accepted compliance scenarios and the simulation invoice credential. Exercise actual standard/simplified invoices and linked notes, supported special scenarios, warnings, rejection/correction, 303 recovery, duplicate/timeout ambiguity and restart recovery. Retain selected-EGS gateway and exact XML/PDF/QR evidence. Fixture replies and SDK passes are separate evidence.
3. **Deployed operations:** demonstrate clock synchronization, permission/branch isolation, private-key protection, usable SLA/expiry/failure notifications, certificate renewal/revocation behavior and failure/recovery procedures on that deployment.
4. **Real archive/recovery:** run the reviewed isolated restore auditor on an actual encrypted backup/key set. Establish the taxpayer's applicable retention, archive accessibility and hosting/storage controls. A backup rotation setting and synthetic restore tests do not prove these obligations. Review pending/ambiguous jobs before recovery replay.
5. **Production activation:** independently onboard each production EGS, review its production credential and cutover controls, then issue the first authorized real transaction. Simulation credentials/evidence cannot activate production automatically.

Unsupported foreign currencies and nominal supplies do not have to be enabled for every taxpayer. A restricted launch can remain SAR-only and exclude those transactions, provided the server enforces that scope. Special cases offered as supported need their complete data/output and acceptance evidence.

## Evidence and limits

- Official specifications/security pages were checked again on 2026-11-02; they currently link the May 2023 standards/dictionary.
- Read-only dictionary extraction: `zatca-official-data-dictionary.xlsx` and `zatca-data-dictionary-extracted.json` in the task artifact directory.
- Native renderer probe: `zatca-production-third-audit-probe.log`; four cases, no gateway calls, original source restored byte-for-byte.
- Actual browser-readiness-function probe: `zatca-production-third-audit-readiness.json`.
- Audit manifest: `zatca-production-third-audit-evidence.json`.
- Currency/signing/delivery/summary findings include source tracing; they are not falsely labeled as full connected reproductions. No live credentials, OTP or government-facing submission was used.

The earlier 150 selected backend cases, 112 Rust tests and 23 SDK scenarios remain useful local evidence. They do not cover all findings above or constitute production compliance approval. Close these findings, expand the regression cases, and repeat connected/deployed acceptance before enabling production use.
