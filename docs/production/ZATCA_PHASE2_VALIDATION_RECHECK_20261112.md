# Phase 2 validation recheck — 12 November 2026

This recheck uses base revision `4ff3d2a0` plus the release-validation fixes in this working tree. It supersedes earlier local test counts, not the outstanding deployment and connected-acceptance requirements.

**Result: the complete local Phase 2 release gate passed with exit code `0`.** No required qualification was skipped. The run reused installed frontend dependencies and the disposable test database after its fresh migration qualification; both options still execute the checks. Docker image qualification and connected gateway acceptance are separate, outstanding work.

## Validation fixes

- Partial release runs now return exit code `2`. Previously they printed an incomplete message but returned success, allowing a CI job to treat omitted checks as a pass.
- The release runner explicitly loads a pytest plugin that rejects skipped required tests, including skips during collection or when terminal output is disabled. Ordinary developer pytest runs keep their normal behavior.
- The real SDK and signing harnesses verify that their exact native qualification test exists before executing it. Rust otherwise returns success when a filter matches zero tests, allowing an incorrect prebuilt binary to produce a false pass.
- Eight standalone regression tests cover these boundaries and run as part of the release gate.

## SDK provenance

The Java SDK linked by the [current Developer Portal configuration](https://sandbox.zatca.gov.sa/env-config.js) was downloaded and its checksum matched the repository pin:

```text
SDK: Java 238 / R3.4.8
SHA-256: 91d079b4a6c21c8ed7fb6ec434227409537119cae8b74de34dc150f91793d1f6
```

The archive is retained locally at `temp/zatca-einvoicing-sdk-Java-238-R3.4.8.zip`; its 27 runtime files are installed under the ignored `vendor/zatca_sdk/` directory and checked against the source manifest. Neither location is committed.

The SharePoint download linked by the [general SDK information page](https://zatca.gov.sa/en/E-Invoicing/SystemsDevelopers/ComplianceEnablementToolbox/Pages/DownloadSDK.aspx) instead supplied SDK 203 / 3.0.8, SHA-256 `1a7df6d91fd34968ad59a97087f637f56504fdf92c42050916b838be20fc5ae3`. The installer correctly rejected that archive. No SDK pin was changed or downgraded. Use the Developer Portal's Java download and verify the checksum rather than assuming both pages link the same release.

## Executed checks

| Check | Result |
| --- | --- |
| Ordinary tests across the nine release-gated Rust crates | 113 passed; explicit SDK/SQL qualification cases run separately |
| Real official SDK invoice/scenario matrix | 24 passed, including standard/simplified invoices, notes, advances, tax categories, adjustments, summaries, export and self-billing |
| SDK CSR generation | Sandbox, simulation and production passed |
| Negative SDK/identity/key checks | Tampered simplified XML, incorrect document identity and invalid signing key rejected |
| Synthetic certificate/revocation boundaries | 19 passed; leaf/issuer/root packaging checked |
| Actual SDK with trust gate and full certificate chain | Eight invoice/note cases passed |
| Disposable PKCS#11 token with actual SDK | Eight invoice/note cases passed |
| Token CSR comparison with official SDK references | All three environments matched DER fields, extensions and signature structure |
| Token restore and activation boundaries | Copied-token certificate/key match passed; wrong PIN, public PIN file, unapproved module and missing token rejected |
| Selected backend release suite, including native SQL and both real SDK/database handoff lanes | 204 passed, no skips |
| False-success gate regression tests | Eight passed |
| Connected-evidence classifier negatives | Four passed |
| Focused frontend ZATCA onboarding, scope, environment, timestamp and issuance tests | 20 passed; final-freeze verifier passed |
| Frontend lint | Passed with zero errors and 79 warnings |
| Frontend production build | Passed, including TypeScript, PWA and local PDF.js asset checks; chunk-size/dynamic-import warnings remain |
| Migration drift | No changes detected |
| Django production-settings deployment check | Passed with 230 schema-generation warnings |

The initial backend run had two SDK-dependent skips and one missing offline Cargo dependency. The matching SDK/tooling and locked API dependencies were then provisioned; the complete selected backend rerun passed all 204 cases. These earlier incomplete results are not counted as qualification passes.

## Environment and limits

The complete log and a checksum-bound evidence manifest are retained locally in the ignored `releases/zatca-phase2-validation-20261112/` directory.

Tests used Linux/WSL, Python 3.14.7, Django 5.2.19, a newly initialized disposable PostgreSQL 18.6 database with the full migration history applied, Rust 1.99.1, checksum-verified Temurin JDK 11.0.33+10 and SoftHSM 2.6.1. SoftHSM packages and the JDK were extracted into temporary tooling directories; no deployment token was initialized. Only disposable/sample credentials were used.

This is local source qualification. It does not qualify the production PostgreSQL 16/container deployment or the repository-pinned Rust 1.97.1 toolchain. Docker is unavailable in this WSL environment, so candidate images, deployment topology and the actual encrypted deployment backup/restore drill remain unverified. The copied disposable token-store check is narrower than that operational drill.

This is the selected Rust-authoritative release suite, not the entire historical Python test repository. A separate collection probe of `tests/test_zatca_phase2_sdk_chain.py` still fails on its retired Python SDK import (`_find_sdk_jar`). That legacy path was not restored or counted as current runtime validation.

The supported scope remains SAR invoices/notes/prepayments and the supported transaction flags. Foreign currency and nominal supplies remain blocked. No government onboarding/submission request, customer delivery, production transport activation or live-server change was performed.

## Connected work still required

Follow [the protected-signing and pre-onboarding checklist](ZATCA_PHASE2_PROTECTED_SIGNING_AND_PREONBOARDING.md) and [live cutover runbook](ZATCA_PHASE2_LIVE_CUTOVER_RUNBOOK.md): qualify/deploy the candidate, provision actual protected storage/token activation and official trust/CRLs, onboard a separate simulation EGS with the taxpayer's portal OTP, pass all enabled compliance types, and retain real clearance/reporting evidence. Verify recovery and the actual backup/restore drill before independent production onboarding and cutover.

Passing the SDK does not imply ZATCA approval, as stated on the [official SDK page](https://zatca.gov.sa/en/E-Invoicing/SystemsDevelopers/ComplianceEnablementToolbox/Pages/DownloadSDK.aspx). Production transport remains a separate controlled decision.
