# ZATCA Phase 2 screen and control audit

Audit date: 2026-10-16. Scope: the deployed-product code paths under `/zatca`,
their server commands, environment boundaries, and the screens needed by a
business operator. This is a code and local regression audit, not evidence that
this tenant has completed live onboarding or that ZATCA accepted its invoices.

## Result

The main onboarding and invoice lifecycle screens exist. **Full A–Z parity in
the simulation workspace is not complete:** renewal/revocation and a dedicated
simulation operations dashboard remain gaps. The new header switch provides
**Live simulation** and **Live production** immediately after Search.

The switch opens the corresponding workspace. It does not edit a profile's
environment, move invoices, copy credentials, enable live transport, or approve
production. Production setup can be reviewed before testing is complete;
transmission still requires the server's own permissions, credentials,
compliance evidence, runtime controls, cutover approval, and submission review.
While editing a draft, the switch is disabled; return from the editor first.

ZATCA documents FATOORA simulation as an end-to-end testing environment with
independent device onboarding, OTPs and credentials. Its portal also supports
renewal and revocation. The developer Integration Sandbox is a separate tool.
See the official [FATOORA Portal User Manual, version 3, sections 2–3](https://zatca.gov.sa/en/E-Invoicing/Introduction/Guidelines/Documents/Fatoora_Portal_User_Manual_English.pdf)
and [sandbox access FAQ](https://zatca.gov.sa/en/E-Invoicing/Introduction/FAQ/Pages/default.aspx?page=FAQ_022).

## Screens and actions

“Present” below means a screen and corresponding server path were inspected.
It does not mean an official live exchange was executed during this audit.

| Workflow | Screen/control | Coverage and limits |
| --- | --- | --- |
| Business identity | Business Administration → Business details | Present: seller legal identity, VAT, CR and business profile; shared between environments. |
| Location | Issuing branches | Present: create/edit, activate/deactivate, retire and default branch controls; branches are shared business configuration. |
| EGS registration | Invoicing Units; Simulation Testing → Test unit | Production management and separate simulation unit creation/selection are present. The simulation builder now retains the selected unit in its URL. |
| OTP and CSR | Setup & Readiness; Simulation Testing → Connect with OTP | Present in both environments. Server generates CSR/key material and queues onboarding. Simulation errors now show field-specific server details; submitted OTPs are cleared from the input. |
| Compliance CSID | Same onboarding screens | Present: asynchronous issuance and status refresh. Test OTPs belong to the Simulation Portal. |
| Required invoice/note scenarios | Setup & Readiness; Simulation Testing → Run ZATCA checks | Present: standard/simplified invoice, credit note and debit note scenarios, according to CSR capability. Fixed a server restriction that incorrectly rejected test-environment sample generation. |
| Operational CSID | Request Production CSID; Get test credential | Present and gated on the selected profile's compliance coverage. The simulation credential stays attached to its test profile. |
| Invoice preparation | Phase 2 invoice builder | Present: standard/simplified invoices and prepayments, parties, items, tax treatments, adjustments and source references; server validates the supported invoice shapes. This is not a claim that every possible VAT business case is supported. |
| Freeze, SDK validation, signing | Builder → Validate XML & signing; document detail | Present: frozen snapshot, background validation, bound profile and EGS chain; submission checks remain server owned. |
| Clearance/reporting | Document detail → Transmission | Present: standard clearance and simplified reporting, with simulation/production gateway paths selected from the server-bound profile. |
| Review failures/warnings | Document detail; submission attempts; Action Center | Present: retained response, validation issues, diagnostics and production remediation. Simulation documents use their own detail page; broad simulation operations parity remains open. |
| Retry/recovery | Document detail; Submission Operations | Present for server-authorized recovery. Ambiguous transmissions and business rejections must follow reconciliation/correction policy; changing environments does not bypass it. |
| Credit/debit/corrected invoice | Source document → Correction lifecycle | Present where the source lifecycle and permissions allow it. Corrected drafts retain their source environment and profile even before the document list refreshes. |
| PDF/XML/QR/evidence | Document detail → Outputs and evidence | Present, subject to the document's authoritative lifecycle and evidence permissions. Test acceptance is not production evidence. |
| Delivery and retained records | Document detail → delivery/output history | Present under server policy; not exercised against real customers during this audit. Use controlled test parties and destinations during acceptance testing. |
| Credential expiry/renewal | Production Invoicing Units | Production renewal with OTP exists. Simulation renewal is not exposed and the Rust renewal command is production-only. Unknown/expired/revoked test credentials are not shown as ready by the test checklist. |
| Revoke/replace unit | Production Invoicing Units; FATOORA portal | Production portal-confirmed revocation and replacement lineage exist. Equivalent in-product simulation controls are missing. Create a separate new test unit to restart testing; do not reuse production credentials. |
| Production activation | Production Controls | Present: server readiness, explicit approval phrase, permission check and approval revocation. The environment switch performs no activation. |
| Invoice register and statistics | E-Invoicing; Overview | Production views now exclude simulation/sandbox profiles and records, including compliance samples. Test invoices remain on the simulation page. |
| Compliance reports/export | Compliance Reports | Production query/export boundaries now exclude test records and compliance-only samples. |
| Audit | Audit Trail | Shared, read-only history intentionally includes production and test environments; the screen now states this explicitly. |
| External integrations | Integrations | Production authority and credential controls exist. A matching simulation integration-management experience is not present. |
| Access and runtime administration | Business Access; Production Controls; platform administration | Existing business, branch, EGS and action permissions remain authoritative. Runtime/worker/SDK deployment readiness must be checked on the actual host. |

## Changes made in this audit

- Added the responsive, native environment selector after Search without changing
  other business areas. It opens the existing real-service workspaces.
- Preserved simulation URLs through document details, attempts, new drafts and
  selected-unit launches. Fixed simulation correction drafts falling back to
  production while waiting for their first list refresh.
- Separated production read models, operations-profile selection, register rows,
  activity, totals, compliance reports and exports from test records.
- Allowed supported active sandbox/simulation profiles to generate isolated
  compliance samples; retained disabled-profile and environment validation.
- Added unit-scoped test progress: required compliance checks and accepted
  standard/simplified invoice tests. Another business/unit, compliance sample,
  production record or missing submission reference cannot complete it. This
  checklist is informational and does not authorize production cutover.
- Added simulation loading/retry errors, accurate OTP errors, credential-health
  checks and a clear path to review production setup.

## Remaining screen work

1. **Simulation credential lifecycle:** add renewal OTP, certificate history,
   portal-confirmed revocation and replacement controls backed by environment-
   aware server commands. Current renewal/revocation commands reject simulation.
2. **Simulation operations:** add a dedicated environment-scoped submission queue,
   incident/alert dashboard and integration controls. Individual simulation
   document transmission/review remains available today.
3. **Optional developer sandbox UI:** the runtime understands `sandbox`, but the
   operator selector intentionally exposes FATOORA simulation and production.
   A third option needs its own onboarding and document paths; relabelling
   simulation as the developer sandbox would be incorrect.
4. **Cutover backlog isolation:** the Django production-readiness check currently
   counts overdue reporting jobs across the business without an environment
   predicate (`apps/zatca/services/phase2/cutover.py`). A test backlog can therefore
   block readiness. Scope this check to production and add a regression before
   claiming that environment activation is fully independent.

These gaps must be resolved before describing the product as a complete mirror
of every FATOORA simulation lifecycle action.

## Local verification

- `npm run test:zatca-environments`: five checks covering business/environment/
  unit isolation, credential health, capability coverage, URL round trips and
  production operations selection.
- `npm run test:zatca-onboarding`: five existing production progress checks.
- `npm run test:zatca-environments-ui`: actual shell, selector and simulation
  component with mocked APIs; expired OTP/retry, six prepare/check flows,
  credential gating, selected-unit invoice callbacks and 390/768/1440px layouts.
- `python scripts/test-zatca-environment-register.py`: eight checks against a
  temporary PostgreSQL 16 instance using the actual register/activity SQL and
  compliance boundary, including branch scopes, totals and export source rows.
- Rust document runtime tests: three Phase 2 tests pass on the cached Linux
  Rust 1.99.0 toolchain, including supported/disabled sample-profile boundaries.
- `cargo check -p docgen-runtime-api --locked` passes on Linux Rust 1.99.0.
- `npm run build` passes, including TypeScript, Vite, PWA and PDF asset checks.
- Relevant deployment authority gates pass for U93–U94 and U101–U107, with the
  cross-module/final-authority and Rust lock synchronization checks.

## Required live acceptance

No real OTP, gateway request, credential issuance, invoice transmission or
production activation was performed in this audit. After deployment:

1. Select Live simulation, confirm business/branch/seller data and create a
   distinct test EGS. Generate its OTP in FATOORA's Simulation Portal and enter
   it directly in CS Fatoora.
2. Prepare/run all required scenarios and request the test credential. Validate
   and submit a standard and/or simplified invoice for every enabled CSR lane.
3. Inspect exact-snapshot SDK evidence, retained ZATCA responses and outputs;
   rehearse notes, warnings, rejection/correction and recoverable failures for
   the business's supported invoice shapes. Run the strict server evidence
   audit described in [the live cutover runbook](ZATCA_PHASE2_LIVE_CUTOVER_RUNBOOK.md).
4. Open Live production, onboard its separate EGS with its own OTP and complete
   its own compliance requirements. Review Production Controls and approve only
   after the deployment and evidence checks pass. Keep the independent runtime
   transport controls and submission confirmation requirements in force.

Pushing this change does not deploy it or complete these live acceptance steps.
