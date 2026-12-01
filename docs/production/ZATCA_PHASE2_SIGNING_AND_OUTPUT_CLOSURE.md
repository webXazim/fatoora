# Phase 2 signing and customer-output closure

Implementation review: 2026-11-02. This supersedes the six engineering findings in `ZATCA_PHASE2_PRODUCTION_GAP_AUDIT.md`; that file remains the historical audit. The recorded qualification ran against the local workspace before commit; Git history identifies the published revision. Deployment, connected simulation acceptance and production onboarding have not occurred.

## Supported scope and boundaries

The current writer supports SAR standard and simplified invoices, credit/debit notes, prepayments and supported transaction flags. Unsupported foreign currency and nominal transactions remain blocked. Standard electronic customer delivery requires the authoritative XML alongside the ordinary PDF; the PDF is not offered as a qualified PDF/A-3 package. Simulation credentials, units, chains, queues, invoices and evidence remain separate from production.

| Audit area | Implemented boundary |
|---|---|
| Signing certificate | Before the official SDK signs, OpenSSL validates the environment-pinned chain, certificate validity, seller VAT identity, secp256k1 key match and fresh authenticated CRLs for the entire issuer chain. Missing/stale evidence blocks signing. The verified leaf/issuer/root chain is included in signature KeyInfo and the completed XML is revalidated by the SDK. |
| Credential races | Final issuance locks and rereads the profile, comparing environment, activation, credential generation, key/certificate references and validity with the signing context. Rotation/revocation/expiry prevents issuance. Signed checkpoints and their EGS reservation are retained for reconciliation; automatic counter rollback/re-signing is blocked. |
| Customer fields | Frozen legal totals, prepaid/payable amounts, advance references and taxable/VAT values, exemption text, self-billed titles, simplified inclusive-of-VAT wording and both summary supply dates feed customer output. |
| Standard XML delivery | Both enqueue and worker execution reject a standard invoice/note delivery that omits XML. The UI marks it required. Ordinary PDF viewing remains available. |
| Simplified summary | Actual named buyer, start/end supply period, valid ordering and non-future Saudi dates are checked on the server and in editor readiness. Dates survive draft mapping, canonical freeze, XML and PDF. A specific simplified-summary scenario is included in the official SDK matrix. |
| Currency and calendar | Authoritative freeze rejects non-SAR source documents before constructing canonical XML. Editor readiness uses Asia/Riyadh regardless of the device timezone and permits an actual supply date earlier than invoice issue. |

The requirements were checked against the [Security Features Implementation Standard](https://zatca.gov.sa/ar/E-Invoicing/SystemsDevelopers/Documents/20230519_ZATCA_Electronic_Invoice_Security_Features_Implementation_Standards_vF.pdf), the [XML Implementation Standard, including BR-KSA-71/72](https://zatca.gov.sa/ar/E-Invoicing/SystemsDevelopers/Documents/20230519_ZATCA_Electronic_Invoice_XML_Implementation_Standard_%20vF.pdf), the [published data dictionary](https://zatca.gov.sa/ar/E-Invoicing/SystemsDevelopers/Documents/20230519_EInvoice_Data_Dictionary%20vF.xlsx) and the [detailed guideline, section 6.6](https://zatca.gov.sa/en/E-Invoicing/Introduction/Guidelines/Documents/E-Invoicing_Detailed__Guideline.pdf).

## Provision trust before connected compliance and issuance

1. Obtain each environment's official CA root, issuer chain and all required CRL distribution URLs through official channels. Independently verify the root identity. No sample, generated, production or test certificate is installed automatically as a trust anchor.
2. Provision `deployment/zatca-trust/<environment>/roots.pem` and `issuers.pem`, or set `ZATCA_TRUST_HOST_PATH` to an operator-managed directory with that layout. These are public CA files; never put private keys there.
3. Set `RUST_ZATCA_<ENVIRONMENT>_TRUST_SHA256` to the SHA-256 of that exact `roots.pem` bundle and `RUST_ZATCA_<ENVIRONMENT>_CRL_URLS` to its comma-separated official URLs. Production and test root pins must differ. CRL URLs accept HTTP because CRL signatures are independently authenticated; redirects are refused. Root/issuer files are never fetched automatically.
4. Rebuild the isolated `zatca-runtime` image. It contains OpenSSL 3, Java 11, the pinned SDK and `docgen-zatca-trust`. The public API/general runtime stays Java-free. Mount the CA store read-only.
5. Run `bash scripts/refresh-zatca-trust.sh simulation`. Review a successful refresh before signing compliance samples. Repeat independently for production after provisioning its trust material.
6. Install the service/timer templates in `deployment/systemd/` and enable `cs-fatoora-zatca-trust-refresh@simulation.timer` for simulation. Enable the production instance separately when production is provisioned. The templates assume `/srv/apps/cs-fatoora/current`; adjust that path for another deployment.
7. Monitor refresh failures and renew credentials before expiry. A failed refresh preserves the previous authenticated cache; it does not extend its lifetime. Signing stops at the earliest CRL `nextUpdate`, seven-day CRL age limit or certificate expiry. The signing decision retains only sanitized fingerprints, environment and validity timestamps in orchestration evidence.

## Connected acceptance, in order

1. Deploy the reviewed code and migrations to the test deployment; complete the supported PostgreSQL 16/container build qualification first.
2. Select **Live simulation**. Create a clean test EGS for the correct taxpayer/branch and invoice capabilities. Verify it has a separate identity and chain from production.
3. Generate its CSR/key in the isolated worker. Enter a fresh OTP from the FATOORA Simulation Portal directly in the onboarding UI. Retain no OTP in documentation or logs.
4. Obtain the compliance CSID. Run every required invoice/credit/debit compliance sample for the EGS capabilities. Inspect official errors and warnings individually.
5. Obtain the post-compliance simulation invoice credentials. Verify the resulting certificate passes the pinned trust and revocation gate. A successful OTP alone does not complete onboarding.
6. Clear a standard simulation invoice and report a simplified simulation invoice. Retain request/response, exact signed/cleared XML, SDK result, UUID/hash/ICV/PIH, QR and reporting timing.
7. Exercise each enabled special scenario: notes linked to the original, prepayment application, applicable VAT categories/exemption reasons, summary named buyer/period, self-billing and third-party/export cases actually used by this business.
8. Download and visually inspect the actual customer PDF against its retained XML and QR. Exercise XML-required standard customer delivery. Test a failed/stale credential decision and verify no customer invoice was issued.
9. Exercise technical rejection/replacement, ambiguous timeout reconciliation, retries without identity changes, controlled credential rotation, outage notification/recovery evidence and backup restoration. Never create a real portal outage notification for a fixture.
10. Export and review the selected-EGS evidence dossier. Resolve warnings, pending jobs, trust errors and manual-review reservations before moving on.
11. Select **Production** and create/onboard an independent production EGS using a fresh production-portal OTP. Run its compliance steps and obtain its production CSID. Simulation credentials or successful simulation tests cannot be promoted into production credentials/evidence.
12. Review the production taxpayer, branch, capabilities, legal content, trust material, delivery, retention/backup and selected-profile release checks. Qualify the deployed signing security-module boundary and non-exportable key controls against security-standard section 2.2.1 item 6; encrypted storage alone does not establish that control. Enable live production transport only through the existing explicit release gates.
13. Issue a legitimate, authorized first production sale. Confirm clearance before sharing a standard invoice, or issuance plus reporting within the original 24-hour deadline for simplified. Review the exact retained government acceptance and customer output.

## Qualification limits

Local synthetic PKI and mocked gateway tests establish application behavior. Offline official-SDK checks establish validation of those scenarios. Neither establishes taxpayer approval or connected acceptance. No live OTP, taxpayer CSID or authenticated live session was supplied for this review. Official trust provisioning, refresh scheduling, deployed PostgreSQL 16/container qualification, a connected simulation dossier and an authorized production invoice remain release requirements.

Some historical Python tests import retired writer/services and fail collection. They are not used to reintroduce an obsolete invoicing authority. The current selected backend/native suites and their exact source hashes are recorded separately in the local qualification evidence manifest.

## Local qualification results

- Full Rust workspace test compilation passed against the locked dependencies; 110 selected ordinary Rust tests passed.
- Pinned official SDK 238-R3.4.8: 24 invoice/note/scenario checks and CSR generation for sandbox, simulation and production passed offline.
- Fourteen synthetic PKI boundary cases passed. Eight additional standard/simplified invoice, credit/debit note and prepayment cases passed the actual signing trust gate, full-chain packaging and official SDK validation without an offline bypass.
- Ninety-four unique selected backend/native cases passed on migrated disposable PostgreSQL 18.6. Three fixture builds initially timed out on a competing Cargo lock; a sequential four-case transport rerun passed, covering all three. Historical retired-service tests are not part of this passing set. The chain-packaging follow-up is covered by its eight real-gate SDK cases and the final Rust compile/tests.
- Frontend production build, freeze verifier, responsive light/dark mocked-onboarding browser tests and four readiness cases under three device timezones passed. Lint: zero errors, 80 existing warnings.
- Prepayment, summary, self-billed and five-page Arabic PDF fixtures were rendered and visually inspected. They are synthetic customer-output fixtures, not live accepted invoices. Both Compose configurations and the refresh shell script passed syntax/configuration checks.
- The synthetic database was stopped and its verified task-specific directory removed. No production state, government submission or taxpayer credential was used.

The checksum-bound local evidence manifest is `zatca-phase2-signing-output-evidence.json` in the task's artifact directory. Container/PostgreSQL 16 qualification remains blocked by Docker Desktop failing to start; no reset was performed.
