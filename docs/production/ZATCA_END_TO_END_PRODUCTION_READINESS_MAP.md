# ZATCA end-to-end production readiness map

Audit date: 2026-11-01. Source revision: `399ca379fd7642d4b8f6d90794f77de7691ddaa7`.

**Historical baseline:** the findings and counts below describe the initial audit, before the local upgrades. For current implementation status, passing local checks and newly found gaps, read the [2026-11-02 second-pass audit](ZATCA_PHASE2_SECOND_PASS_AUDIT.md). HTTP 303 and queue/credential fixes now exist locally; this does not establish live acceptance or production readiness.

**Decision: production readiness is not established.** The implementation has substantial environment and submission controls, but live taxpayer onboarding and invoice exchange remain unverified, the frontend release lint gate fails, and a documented clearance-disabled transition is missing. This document is an audit and implementation map, not a compliance certificate or permission to enable production transport.

The operator confirmed that no simulation unit has been onboarded. Start with a new simulation EGS; do not import or relabel production credentials. No taxpayer unit, CSID, invoice or production control was created or changed during this audit.

## 1. Can simulation and production use the same UX?

Yes: use the same business-details → issuing unit → OTP connection → compliance checks → credential sequence. ZATCA onboards the environments independently, with separate portal OTPs and certificates. Simulation requires `PREZATCA-Code-Signing`; production requires `ZATCA-Code-Signing`. Portal OTPs expire after one hour. Simulation is for functional testing, not load testing. See the [official FATOORA portal manual, pages 17–24 and 30–31](https://zatca.gov.sa/en/E-Invoicing/Introduction/Guidelines/Documents/Fatoora_Portal_User_Manual_English.pdf).

Keep the visual structure consistent inside Docs, with environment-specific copy and server contracts. This requires no code sharing with the other five services. Product account verification and the taxpayer's FATOORA onboarding OTP are separate flows; CS Fatoora must not suggest that it sends the latter by email.

| Workspace | Gateway path prefix | User-facing purpose | Credential meaning |
| --- | --- | --- | --- |
| Integration sandbox | `/e-invoicing/developer-portal` | Developer API integration tests | Test credentials only |
| Live simulation | `/e-invoicing/simulation` | Taxpayer onboarding and invoice rehearsal | Simulation credential only, including the API's simulated “Production CSID” |
| Production | `/e-invoicing/core` | Real taxpayer onboarding and invoicing | Independently issued production credential |

The simulation and production paths above are listed in the [official portal manual](https://zatca.gov.sa/en/E-Invoicing/Introduction/Guidelines/Documents/Fatoora_Portal_User_Manual_English.pdf). Sandbox routing is also implemented independently in the current runtime. “Live simulation” means a real request to ZATCA's test service; it does not enable real invoicing.

## 2. Evidence obtained in this audit

| Check | Actual result | What it does not establish |
| --- | --- | --- |
| Live website, fresh browser | `/zatca/simulation` redirected to `/login?next=…` | No signed-in business, branch, profile or deployment configuration was inspected |
| Live source-confirmed profile API | Unauthenticated GET `/api/v1/zatca/integration-profiles/` returned 401 | No tenant readiness or gateway acceptance |
| Signed-in browser connection | Both available browser runtimes failed to initialize | Screenshot state cannot be independently confirmed |
| Frontend onboarding tests | 5 passed | No government connection |
| Frontend environment/progress tests | 5 passed | No deployed database or worker proof |
| Browser environment scenarios | Passed: workspace switch, expired OTP/retry, six sample/check flows, credential gating, selected-unit invoice actions and styled desktop/tablet/mobile layouts in system light/dark modes | APIs were mocked; these are UX tests |
| Rust document/control/engine/orchestration/transport tests | 20 passed; 2 explicitly ignored | Real SDK matrix and PostgreSQL integration tests are not included in those 20 |
| Installed SDK provenance | Pinned manifest, file inventory and all runtime SHA-256 checks passed | Installed version is not claimed to be the newest available release |
| Official SDK offline samples | All six standard/simplified invoice, credit-note and debit-note samples signed and validated | Public sample credentials; no taxpayer or native-runtime invoice acceptance |
| Official SDK offline CSR smoke | Sandbox and simulation CSR generation passed | No Compliance CSID or Production CSID was requested |
| Connected-evidence classifier negatives | 3 passed | No connected evidence was supplied |
| Authority and credential lifecycle source checks | Both passed (`python -X utf8`) | Static source checks do not exercise deployed jobs |
| Backend control-plane suite, isolated in-memory SQLite without migrations | 81 passed, 1 failed on PostgreSQL-specific `::` SQL | This fallback cannot pass the PostgreSQL release gate; the real-schema connected-audit test must be rerun on PostgreSQL |
| Eight-check PostgreSQL register isolation test | Not completed: required image unavailable and registry pull stalled; the pull was stopped | Production register/totals/export SQL isolation is source-reviewed, not freshly proven on PostgreSQL |
| Full frontend ESLint | **299 errors, 95 warnings, 79 files with errors** | Release gate fails; rules were not relaxed |
| Live FATOORA simulation / production | **Not executed** | No fresh simulation OTP or authenticated operator session available |

Raw logs are saved under the current Codex artifact directory with prefix `zatca-20261101-`. Prior audit results in `ZATCA_PHASE2_VALIDATION_AUDIT.md` remain historical; they must not replace the current failed or unexecuted checks.

The installed SDK is Java bundle 238 / R3.4.8, archive SHA-256 `91d079b4a6c21c8ed7fb6ec434227409537119cae8b74de34dc150f91793d1f6`. Confirm the approved SDK/rules version at release time through the [official download page](https://www.zatca.gov.sa/en/E-Invoicing/SystemsDevelopers/ComplianceEnablementToolbox/Pages/DownloadSDK.aspx). ZATCA explicitly distinguishes an SDK validation pass from authority approval.

### Test correction made during this audit

Visual inspection found that `frontend/fatoora/scripts/check-zatca-environments-ui.mjs` omitted the Lunar Graphite stylesheet loaded by production `index.html`. Its existing interaction tests passed on an unstyled shell. The harness now loads that stylesheet, asserts the application font and light tokens, and checks the rendered dark background and overflow at 1440, 768 and 390 pixels under the system preference. The corrected journey passed. Application runtime behavior and production controls were not changed.

## 3. Existing controls worth retaining

| Boundary | Reviewed implementation |
| --- | --- |
| Profile environment | `apps/zatca/api/serializers.py` rejects changing a profile's environment; replacement lineage must stay in the same business and environment |
| CSR environment | `rust/crates/zatca-engine/src/lib.rs` selects `-nonprod` for sandbox, `-sim` for simulation and the default for production |
| Gateway destinations | `zatca-control` and `zatca-transport` select explicit paths and require the official HTTPS gateway; HTTP redirect following is disabled |
| Credentials | Secrets are server-managed, queued OTPs are sealed, credential responses are sanitized, and recovery checkpoints bind the returned credential to its generated key |
| Compliance coverage | Production-CSID request checks selected-profile gateway/SDK evidence for each enabled invoice/note scenario |
| Invoice proof | Frozen snapshots, official SDK validation and XML/hash/UUID binding precede transmission |
| Production activation | Profile approval, actor permission, runtime-control mode and live-transport controls are checked server-side |
| Recovery | Stored successful responses are reclassified; interrupted transmissions and conflicts require reconciliation rather than blind replay |
| UI workspace | Production and simulation read models, profile selection, draft URLs and progress calculations are environment-scoped |
| Registers | Production register/activity/compliance queries exclude test profiles, samples and mismatched document modes; PostgreSQL execution remains to be rerun |

These observations apply to source. Deployment values, key-store access, certificate suitability, running image revision and actual data still need operator evidence.

## 4. Eight completion work packages

These packages include improving existing features, proving existing controls and implementing the confirmed gap. They are not eight claims that entire features are absent. Every package needs reviewable evidence before closure.

| # | Package | Concrete change or verification | Acceptance criteria |
| --- | --- | --- | --- |
| 1 | Consistent guided onboarding | Give simulation and production one five-stage visual pattern: details/unit, OTP, checks, credential, review/next action. Keep future stages visible as locked. Persist selected unit and progress from server state. | A new business sees the complete journey; no jump from step 1 to step 5; keyboard, mobile, reload and browser-history flows work. Production adds a distinct activation checkpoint. |
| 2 | Preflight, OTP and operation state | Show business/branch/identity blockers before requesting OTP. Explain portal selection and one-hour validity. Bind in-flight work and feedback to business, environment and EGS. Show queued/processing/reconciling/error states. | Invalid/expired/wrong-environment OTP and invalid VAT/member TIN have actionable errors; duplicate clicks do not create duplicate operations; unit/environment changes cannot retain OTPs or show another unit's response. |
| 3 | Guided compliance runner | Keep the existing server-authoritative samples and checks, but replace repeated technical prepare/check clicks with a resumable guided operation. Preserve separate states for preparation, SDK validation, gateway result and warnings. | `1000` requires three standard scenarios; `0100` requires three simplified scenarios; `1100` requires all six. CSID request stays blocked until selected-unit evidence satisfies every required scenario. Failed or ambiguous operations follow a deliberate recovery path. |
| 4 | Environment and authority isolation proof | Run PostgreSQL tests plus authenticated API/worker negatives for cross-business, cross-branch and cross-environment reads, writes, jobs, secrets and artifacts. Inspect invoice numbering, ICV/PIH, exports, accounting and customer downloads. | Changing a workspace never reassigns an EGS, reuses its credential or resets its chain. Simulation records cannot satisfy production readiness or contaminate production registers/receivables/totals. Authorization is checked at the server and worker. |
| 5 | Representative invoice qualification | Exercise native-generated documents, then run the same shapes through real simulation: standard/simplified invoices and linked credit/debit notes. Cover actual business taxes, discounts, charges, rounding, buyer identity and advances. Inspect Arabic/bilingual output and archived XML/QR. | Store payload/version, SDK results, exact artifact hashes, unit/environment, gateway response and final disposition. Verify buyer delivery is gated correctly. Unsupported currency/transaction shapes remain explicitly blocked. |
| 6 | Clearance-disabled and failure recovery | Implement and qualify the missing HTTP 303 clearance-disabled transition. Preserve the original exchange, then use an explicit, auditable standard-document reporting operation bound to the same document and unit. Do not enable arbitrary redirects or treat every failure as reporting permission. | Verified 303 fixture reaches reporting and becomes Reported only after authoritative acceptance. 400/401/403/409/429/5xx, timeout, crash and duplicate-job cases have distinct outcomes. Reconciliation handles unknown outcomes; chain state and submitted bytes are not silently rewritten. |
| 7 | Production activation and operating lifecycle | Onboard a distinct production EGS, validate its own compliance evidence/credential, and make the production-controls approval understandable. Verify renewal, revocation, replacement, key backup/restore, expiry alerts, queue SLA, archive integrity and incident procedures. | Simulation completion never activates production. Onboarding/compliance calls are distinguished from invoice transmission. No real invoice transmission until deployment and database gates, selected-unit approval and authorized actor checks pass. The first production invoice is a legitimate business transaction. |
| 8 | Enforced release and evidence dossier | Resolve current lint failures, including the two ZATCA render-time ref diagnostics; run full release checks on the exact image to deploy; collect live simulation and operational recovery evidence. | Clean lint/type/build and supported PostgreSQL/native SDK checks; selected-EGS live audit passes; image/SDK identity and restore evidence recorded; outstanding limitations are explicit. No skip flag, mocked gateway or historical result can produce a complete pass. |

### Confirmed clearance-disabled gap

The [official detailed technical guideline, pages 50 and 70](https://zatca.gov.sa/en/E-Invoicing/Introduction/Guidelines/Documents/E-invoicing-Detailed-Technical-Guideline.pdf) describes HTTP 303 when clearance is disabled and directs standard documents to reporting. The current Rust orchestrator always chooses clearance for a standard invoice. `classify_response` in `rust/crates/zatca-transport/src/lib.rs` treats non-success HTTP responses as failures and only retries its explicit transient-status set; no dedicated 303 transition was found. Thus this documented path is not implemented end to end.

Do not fix this with general redirect following or a client-only “retry as reporting” button. Package 6 must cover orchestration, transport, record state, evidence, queue/SLA, customer delivery and readiness/audit classifiers together. Existing delivery/audit paths requiring cleared XML also need a deliberate representation for an authority-permitted reported standard document.

The current ZATCA-specific lint errors are render-time `tableKey.current` access in `Phase2ProductionTaxInvoiceEditor.tsx:514` and render-time `saveScopeRef.current` assignment in `server/drafts.ts:198`. Changing them needs tests for editor reset behavior and asynchronous save results when the business/environment changes.

## 5. Clean live simulation rehearsal

Perform in this order with the authorized operator. Never paste the portal password, OTP, private key or CSID secret into an audit report or chat.

1. Record deployed frontend/API/worker image revisions, approved SDK manifest, worker health and active runtime-control settings. Require SDK validation and keep production invoice transport disabled. Record actual configuration; defaults do not prove deployed state.
2. In Simulation Testing, confirm the intended business, legal/VAT identity, address and active issuing branch. For a VAT group, use the actual member identity required by the CSR. Confirm management and invoice-preparation permissions.
3. Create a **new simulation profile** using a unique test device ID and the selected branch. Confirm the server returns environment `simulation`, transport `live`, correct tenant/branch and no production credential reuse. Keep the profile ID for the audit.
4. In FATOORA, switch explicitly to its Simulation Portal and obtain a current onboarding OTP. Enter it only in the simulation connection form. Observe CSR job → Compliance CSID result. A queued response alone is not Connected.
5. Prepare and validate the three scenarios for each enabled lane; submit their compliance checks and inspect retained results. Review warnings; errors or incomplete evidence block the next stage.
6. Request the **simulation** invoice credential. Despite the API naming it a “Production CSID”, it remains a test credential. Check certificate identity, expiry and lifecycle state.
7. Create a representative test invoice for each enabled lane. Save/freeze, validate/sign with the official SDK, submit, and inspect the exchange and downloads. Normal standard flow must be Cleared with retained official XML; simplified flow must be Reported. Exercise linked notes separately. ZATCA distinguishes these exchange duties in its [technical guideline](https://zatca.gov.sa/en/E-Invoicing/Introduction/Guidelines/Documents/E-invoicing-Detailed-Technical-Guideline.pdf).
8. Rehearse refresh/history, unit switching, duplicate submission, expired credential, retryable errors and reconciliation in controlled fixtures; rehearse a worker restart against disposable test data. Run load/chaos tests against local fixtures, never the FATOORA simulation service.
9. Run `python3 scripts/zatca-regression-audit.py --profile-id <simulation-profile-uuid> --environment simulation` on the deployed host. Retain its JSON with current image/SDK versions and warning review. This read-only audit does not itself transmit an invoice.
10. Confirm production registers, accounting, dashboards and exports exclude all simulation records. Record failed checks and stop promotion until resolved. An independently passing simulation audit is a prerequisite in this release plan, not a production credential.

## 6. Production onboarding and first real invoice

```mermaid
flowchart TD
    A[Fresh simulation unit] --> B[Simulation OTP and Compliance CSID]
    B --> C[Required compliance scenarios]
    C --> D[Simulation invoice credential]
    D --> E[Representative invoice exchange and retained evidence]
    E --> F[Release checks and rehearsal reviewed]
    F --> G[Separate production unit and fresh production OTP]
    G --> H[Production compliance scenarios and credential]
    H --> I[Selected-unit cutover approval and transport gates]
    I --> J[First authorized real invoice]
    J --> K[Archive, delivery, reporting SLA and monitoring]
```

1. Close the pre-production criteria in packages 1–6 and 8, and prepare package 7's operational controls for the supported business scope. Reconcile the simulation dossier and deployment health; use the existing [live cutover runbook](ZATCA_PHASE2_LIVE_CUTOVER_RUNBOOK.md) for deployment commands and controls. Complete the production-specific evidence in packages 7 and 8 during the following steps.
2. Create the separate production EGS. Generate a production-portal OTP, run production onboarding/compliance and obtain its own credential. These are real production control calls even while invoice transport remains disabled; make their destination explicit in the UI.
3. Verify live certificate identity/expiry, credential generation, branch, permissions, chain state, backup/restore and queue monitoring. Obtain the application's existing selected-unit cutover approval. Enable invoice transport only after all server checks pass; a workspace dropdown does not activate it.
4. Issue the first **actual** business invoice through the correct unit/lane. Review the retained authority outcome, exact XML, QR, totals, customer output and accounting event. Avoid dummy production sales.
5. Monitor reporting deadlines, rejected/ambiguous attempts and certificate expiry. Simplified reporting has a 24-hour requirement; standard customer delivery normally follows clearance. Preserve immutable records; use the supported correction process rather than deleting issued evidence. See the [technical guideline, reporting and clearance sections](https://zatca.gov.sa/en/E-Invoicing/Introduction/Guidelines/Documents/E-invoicing-Detailed-Technical-Guideline.pdf).

## 7. Release dossier and stop conditions

Collect: image/source and SDK identities; synthetic local test logs; PostgreSQL integration results; selected simulation EGS evidence; reviewed warnings and supported invoice shapes; production readiness/credential metadata; actor approvals; restore drill; delivery/archive verification; and the first authorized production result. Keep private keys, OTPs and raw credential secrets outside this dossier.

Stop promotion for a failing release gate, missing/mixed-environment evidence, unsuitable/expired/revoked credential, failed SDK checks, stale snapshots, unresolved ambiguous transmissions, unproven restore, or missing production approval. Resolve the 303 path before calling the supported flow complete.

The current supported-scope limitations still apply: SAR document currency, blocked nominal supplies, official supported unit codes and consistent exemption reasons. Qualify the business's actual combinations; passing six samples does not establish every tax treatment. Validate legal retention, archival access and applicable taxpayer obligations against the [current implementation rules](https://zatca.gov.sa/en/RulesRegulations/Taxes/Pages/ConReqTech.aspx), [XML/data dictionary specifications](https://zatca.gov.sa/en/E-Invoicing/SystemsDevelopers/Pages/E-Invoice-specifications.aspx), and [security requirements](https://zatca.gov.sa/en/E-Invoicing/SystemsDevelopers/Pages/Security-Requirements.aspx).
