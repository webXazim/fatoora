# Phase 2 validation audit — 10 October 2026

## Result and limits

The supported native invoice paths passed local custom validation and the pinned official Java SDK. This audit does **not** establish live sandbox/simulation acceptance, issue a Production CSID, certify compliance, or approve production transmission. The provided website screenshot has no active EGS or credential. No live tenant credentials, OTP, deployed workers, or gateway connection were available in this workspace, so no live invoice or onboarding request was sent.

The verified SDK is **Java 238 R3.4.8**, archive SHA-256 `91d079b4a6c21c8ed7fb6ec434227409537119cae8b74de34dc150f91793d1f6`. The release runner verifies the archive and every installed runtime file against its source manifest. Tests used the archive's public demo certificate/key in a disposable Java 11 container with networking disabled. This is the repository's pinned SDK; its status as the latest portal release was not established.

## Corrections

- Preserve website-selected payment means, supply date, units, transaction flags, exemption reasons, buyer identification and references in frozen canonical data and XML. Reopening retains units and percentage discounts. Missing payment means uses code `1` (unspecified), rather than claiming cash. Issue time is frozen server-side against the selected invoice date instead of the earlier draft creation timestamp.
- Validate ordinary 15-digit Saudi VAT numbers across API, control plane and native workers without incorrectly requiring the VAT-group indicator. VAT-group CSR onboarding requires the actual member's 10-digit TIN; no derived or placeholder identity is accepted. The invoice seller VAT must match the taxpayer bound to the selected EGS, and CSR taxpayer overrides cannot substitute another business's VAT. Party country codes use actual metadata rather than truncated country names.
- Require custom arithmetic/identity checks and background SDK evidence before enqueueing, then signed-XML SDK validation after reserving the final EGS ICV/PIH. Transport verifies the queued XML hash, UUID and signed-data digest before transmission. Failed signing/CSR work removes plaintext temporary credentials.
- Require explicit gateway validation and the matching clearance/reporting disposition. Empty/HTML/unknown HTTP-success bodies cannot mean accepted. Standard clearance also requires official XML matching the submitted identity/digest. Incomplete responses, HTTP 409 and interrupted sends enter reconciliation paths instead of automatic duplicate transmission.
- Require SDK and gateway proof for the selected EGS and environment in readiness, onboarding coverage and connected audits. Pending UI labels cannot become Cleared or Reported through substring matching. Redirects and insecure/nonofficial live endpoints are blocked in all environments.

## Executed checks

| Check | Result |
| --- | --- |
| Native Rust document, compliance, control, orchestration and transport crates | 19 unit tests passed; SDK integration test run explicitly below |
| Real SDK CSR generation | Sandbox, simulation and production CSR formats generated locally; no CSID requested |
| Real SDK signed invoice scenarios | 21 passed |
| SDK/native negative checks | Tampered simplified XML rejected by SDK; changed standard UUID rejected by native identity check; invalid signing key rejected and plaintext work removed |
| Phase 2 control-plane release tests on disposable PostgreSQL 16 | 82 passed, including real-schema connected-audit and ordinary-taxpayer VAT checks |
| Django migration drift / production settings checks | No migration changes; deploy check exited successfully with 212 schema-generation warnings. Configuration used test values, not deployed production secrets. |
| Frontend builder/payload/status tests | 39 passed |
| Frontend TypeScript/Vite/PWA production build | Passed; existing large-chunk warning remains |
| Full frontend ESLint check | Failed: 271 errors and 93 warnings across the existing project. Comparing the changed files with HEAD found no additional diagnostics, excluding shifted line numbers and rendered code excerpts. |
| Deployment source guards | 77/77 passed; static checks are not live operational proof |
| Connected-evidence classifier negatives | 3 passed |

The 21 SDK scenarios cover standard and simplified invoices (`388`), credit notes (`381`), debit notes (`383`) and advances (`386`); fractional quantities/price precision and line discount; document charge/allowance; zero-rated, exempt and outside-scope VAT with actual reason codes; standard and zero-rated prepayment application; website bank-transfer/unit/supply-date values; third-party plus summary; self-billing; export; and an education exemption requiring buyer National ID. ICV/PIH, signed/submitted byte equality and artifact SHA-256 were checked throughout.

The SDK does not verify a standard supplier signature in the same way as a simplified signature. The independent artifact/UUID/digest gates therefore remain necessary. Passing these finite scenarios does not prove every taxpayer, tax treatment, future SDK rule or live response.

The complete release gate is **not passed**. Its component checks were executed separately; the full frontend lint failure remains a release blocker alongside the unverified connected checks. The lint rules were not disabled or relaxed. Explicit skip options report an incomplete gate rather than a complete pass.

## Supported-scope blockers

- The runtime supports **SAR document currency**. A UI exchange rate cannot enable another currency.
- **Nominal supplies** are blocked until their special allowance/payable treatment is implemented and tested.
- Recognized unit labels map to UN/ECE codes. Unsupported custom labels must be replaced with actual official codes; the SDK validates the resulting XML.
- Conflicting exemption reasons within the same VAT category/rate are blocked rather than replaced with a fabricated default.
- Export/self-billing combinations and simplified export/self-billing are rejected. Export buyers must use their actual foreign country and omit buyer VAT registration.
- Live worker recovery, website-to-gateway exchange, selected EGS certificate suitability and production acceptance remain unverified here.

## Reproduce and finish the connected checks

On Linux with Rust, Java 11/Docker and the installed pinned runtime:

```bash
python3 scripts/test_zatca_native_sdk.py /secure/sdk/zatca-einvoicing-sdk-Java-238-R3.4.8.zip --docker
python3 scripts/phase2_production_release_gate.py --sdk-archive /secure/sdk/zatca-einvoicing-sdk-Java-238-R3.4.8.zip --sdk-docker
python3 scripts/zatca-regression-audit.py --profile-id <test-egs-profile-uuid> --environment simulation
```

On Windows, compile the five Rust crates in WSL first, then pass the fresh Linux engine test executable to `test_zatca_native_sdk.py --docker --prebuilt-test-binary <path>`. Do not substitute mocks or disable SDK validation to satisfy the gate.

Follow [the live cutover runbook](ZATCA_PHASE2_LIVE_CUTOVER_RUNBOOK.md): enter OTP through the website; configure an active branch and separate test EGS; complete its own CSR/CSID and required compliance scenarios; validate and submit representative standard/simplified **test** invoices; inspect retained responses and XML; run the selected-EGS audit. Then onboard a distinct production EGS, verify credential expiry and chain state, collect current recovery/backup evidence and obtain the existing cutover approval. Enable both production transport gates only for authorized real invoices. No secrets belong in Git, reports or chat.

## Primary references

- [ZATCA XML implementation specifications](https://www.zatca.gov.sa/en/E-Invoicing/SystemsDevelopers/Pages/E-Invoice-specifications.aspx)
- [ZATCA security implementation requirements](https://zatca.gov.sa/en/E-Invoicing/SystemsDevelopers/Pages/Security-Requirements.aspx)
- [Official SDK guidance](https://www.zatca.gov.sa/en/E-Invoicing/SystemsDevelopers/ComplianceEnablementToolbox/Pages/DownloadSDK.aspx): an SDK pass does not imply ZATCA approval.
- [Developer portal manual](https://www.zatca.gov.sa/en/E-Invoicing/SystemsDevelopers/ComplianceEnablementToolbox/Documents/Developer%20Portal%20User%20Manual.pdf)
- [Detailed technical guideline](https://www.zatca.gov.sa/en/E-Invoicing/Introduction/Guidelines/Documents/E-invoicing-Detailed-Technical-Guideline.pdf)
