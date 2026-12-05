# ZATCA Phase 2 live cutover

Current pretest status: [protected signing and ordered onboarding qualification](ZATCA_PHASE2_PROTECTED_SIGNING_AND_PREONBOARDING.md), extending the [identity and recovery review](ZATCA_PHASE2_RECOVERY_AND_IDENTITY_AUDIT.md). Complete its deployment, security and connected acceptance requirements before production promotion.

This runbook is for an authorized operator using the production tenant and the
production-equivalent deployment. Code checks alone do not issue a Production
CSID or prove acceptance by ZATCA.

For the current audit, missing clearance-disabled transition, release blockers and
ordered qualification work, see the [end-to-end readiness map](ZATCA_END_TO_END_PRODUCTION_READINESS_MAP.md).

## Environments and validation

The same FATOORA gateway host serves separate API paths and credential chains.
Select **sandbox**, **simulation**, or **production** on each EGS profile; changing
an environment variable does not convert a test credential into a production
credential. Use distinct profiles, OTPs, CSIDs, secrets, and invoice identities.
For connected sandbox or simulation testing, enable Phase 2 in the deployment,
keep `ZATCA_PHASE2_RUNTIME_MODE=development` and
`ZATCA_PHASE2_ALLOW_LIVE_TRANSPORT=false`, and create a **live transport** EGS
profile in the selected test environment. Run its own onboarding, compliance
scenarios, clearance, and reporting against that environment before production
onboarding. Use the official SDK in all lanes.

In the product, open **ZATCA Phase 2 → Simulation** and choose **Integration
Sandbox** or **FATOORA Simulation**. Create a test EGS for an active issuing
branch. Enter the OTP for that environment in the product. The server generates
the test key and CSR inside the protected module, requests the Compliance CSID,
then runs the required isolated standard and simplified invoice and note
compliance samples. After all required checks pass, request the test credential.
Create one standard and one simplified
test invoice, select **Validate XML & signing**, wait for the background SDK
job to pass, then submit each document. Confirm ZATCA clearance for the
standard invoice and reporting for the simplified invoice in the document
evidence, including the retained response and submission state. A failed SDK
check, stale snapshot, or missing validation job blocks submission server-side.
The active runtime-control row must have `phase2_enabled=true` and
`require_sdk_validation=true`; production transport remains disabled.

For a VAT group (11th VAT-number digit `1`), enter the actual member's 10-digit TIN in the onboarding form. The server does not derive that identity from the group VAT number. For an ordinary taxpayer, the CSR organization unit remains the actual branch name.

After the connected tests, run the read-only evidence audit on the VPS:

```bash
python3 scripts/zatca-regression-audit.py --profile-id <test-egs-profile-uuid> --environment simulation
```

Use `--environment sandbox` for an Integration Sandbox EGS. The audit accepts evidence from exactly that profile and environment. It requires all three compliance scenarios for each enabled CSR lane, plus standard invoice clearance and/or simplified invoice reporting. A success label, HTTP 200 alone, or evidence from another unit cannot satisfy it. Invoice exchange proof also requires SDK validation, a frozen record, the matching orchestration artifact hash, explicit gateway validation/disposition, and retained official XML for clearance. Incomplete responses, conflicts and interrupted transmissions require reconciliation before retrying.

For automated final-release checks, set `ZATCA_REGRESSION_PROFILE_ID` and `ZATCA_REGRESSION_ENVIRONMENT` to this verified **test** EGS. They do not select the production EGS or authorize production transmission.

The supported runtime currently uses SAR document currency. Nominal supplies, unrecognized custom unit labels, and conflicting exemption reasons within one VAT category/rate are blocked with explicit errors. Export, third-party, summary and self-billed transaction flags retain their selected XML bits and must satisfy their profile restrictions. Rehearse the actual tax treatments and invoice shapes used by the business, including warnings, before cutover.

| Lane | API path prefix | Purpose |
| --- | --- | --- |
| Integration Sandbox | `/e-invoicing/developer-portal/` | Connected API integration tests |
| Simulation | `/e-invoicing/simulation/` | Production-like onboarding and invoice rehearsal |
| Production | `/e-invoicing/core/` | Real onboarding and regulated invoice exchange |

The protected module generates and signs the EGS PKCS#10 CSR. The official SDK validates/signs invoice XML locally through the token key interface.
Use it for sandbox/simulation rehearsals **and** every production invoice.
An SDK pass does not constitute ZATCA acceptance: also inspect FATOORA
compliance, clearance, and reporting responses for the same EGS and document.
Unsigned XML pre-validation is optional; signed XML validation and the
production pre-submit validation gate remain required.

For a production deployment preparing onboarding, set `.env.production` to
`ZATCA_PHASE2_ENABLED=true`, `ZATCA_PHASE2_RUNTIME_MODE=production`,
`ZATCA_PHASE2_REQUIRE_SDK_VALIDATION=true`, `ZATCA_PHASE2_VERIFY_SSL=true`,
`ZATCA_PHASE2_PRODUCTION_BASE_URL=https://gw-fatoora.zatca.gov.sa`, and
`ZATCA_PHASE2_ALLOW_LIVE_TRANSPORT=false`. The last switch blocks **invoice**
transport; it does not block real production onboarding or compliance calls.
Sandbox and simulation profile jobs use their selected endpoints independently.

The active `ZatcaPhase2RuntimeControl` database row is a separate control.
For an existing installation, update that row in Django admin to enable
Phase 2, set `runtime_mode=production`, require SDK validation, and keep
`allow_live_transport=false`. `.env.production` changes alone do not update an
already seeded row. Deploy automatically prepares the row when switching from
VPS preview to production onboarding. Confirm the active row in **Production Controls** and the
overview before attempting production onboarding. Do not enable both live
transport gates until the selected EGS passes the cutover check and receives
approval. After approval, set `ZATCA_PHASE2_ALLOW_LIVE_TRANSPORT=true` in the
deployment and `allow_live_transport=true` in the active database row.

The Rust ZATCA image requires the official SDK files at
`vendor/zatca_sdk/zatca-einvoicing-sdk-Java-238-R3.4.8/` in the build context.
Download Java bundle **238 / R3.4.8** from the [FATOORA Developer Portal](https://sandbox.zatca.gov.sa/downloadSDK)
after accepting its terms. Its expected SHA-256 is
`91d079b4a6c21c8ed7fb6ec434227409537119cae8b74de34dc150f91793d1f6`.
Run `python3 scripts/install_zatca_sdk.py <downloaded-zip>` and
`bash scripts/verify-zatca-sdk-source.sh` on the image build host. The installer
keeps the CLI, schemas, validation rules, and license; it excludes the SDK's
sample private key. It records the archive SHA-256 in a local source manifest.
The vendor tree is excluded from Git, so build the isolated ZATCA image on the
host with the installed SDK and transfer the validated image to the VPS through
the documented release-image flow. If building directly on the VPS, install
the official ZIP on that host first. Do not put production private keys or OTPs
in the source or build context.

For a VPS source build, transfer the pinned official archive separately from
Git. From the Windows build machine, after confirming the local ZIP hash:

```powershell
(Get-FileHash -Algorithm SHA256 ..\temp\zatca-einvoicing-sdk-Java-238-R3.4.8.zip).Hash.ToLowerInvariant()
ssh deploy@VPS 'install -d -m 700 /srv/apps/fatoora/temp'
scp ..\temp\zatca-einvoicing-sdk-Java-238-R3.4.8.zip deploy@VPS:/srv/apps/fatoora/temp/
```

The hash must be
`91d079b4a6c21c8ed7fb6ec434227409537119cae8b74de34dc150f91793d1f6`.
Use the actual deploy account and host in place of `deploy@VPS`. On the VPS,
after pulling the code containing `scripts/install_zatca_sdk.py`:

```bash
cd /srv/apps/fatoora
sha256sum temp/zatca-einvoicing-sdk-Java-238-R3.4.8.zip
bash scripts/build-vps-images.sh
```

The build script installs the staged ZIP into the ignored `vendor/` tree,
checks every extracted runtime file against its manifest, and then builds the
candidate images. It stops if the ZIP hash or any runtime file differs from
the pinned SDK. If an incomplete SDK directory already exists without a source
manifest, the build script preserves it under a private `temp/zatca-sdk-incomplete.*`
directory before installing the verified archive. Keep the ZIP and extracted SDK out of Git; never transfer test
or production private keys with them. A checksum-verified release image bundle
is another option when compiling on the Windows host instead of the VPS.
For an offline SDK check, run `python3 scripts/smoke_zatca_sdk.py <downloaded-zip>
--java <java-11-executable>`. This extracts the archive's demonstration key only
into a temporary directory, tests CSR and signs/validates all six standard and
simplified invoice/note samples, then removes that directory.
The demonstration certificate is never a taxpayer credential.
For a real integration-sandbox gateway rehearsal, supply a valid developer
portal test OTP in `ZATCA_SANDBOX_TEST_OTP` and run
`python3 scripts/smoke_zatca_connected_sandbox.py` with Java 11 available as
`ZATCA_SDK_JAVA`. The script uses the official SDK demonstration invoices,
creates disposable test credentials, checks all six compliance document types,
requests a sandbox test Production CSID, then clears a standard invoice and
reports a simplified invoice using that CSID. It requires clean ZATCA
validation and accepted clearance/reporting dispositions. It deletes all local
credentials at exit. A dummy OTP may be rejected by the current gateway;
require a valid OTP from the portal before treating the connected rehearsal as
passed. This disposable gateway probe does not replace tenant UI, job queue,
artifact, and recovery checks against a real sandbox or simulation EGS profile.

For a disposable **simulation** gateway rehearsal, use a fresh Simulation
Portal OTP with `ZATCA_SIMULATION_TEST_OTP`, `ZATCA_SIMULATION_VAT`, and
`ZATCA_SIMULATION_ORGANIZATION`, then run
`python3 scripts/smoke_zatca_connected_sandbox.py --environment simulation`.
To check the SDK CSR without contacting ZATCA, omit the OTP and add
`--sdk-only`. The connected probe uses disposable credentials and does not
replace the product workflow above. Keep test credentials separate from the
later production EGS and keep both production transport gates disabled until
the documented cutover review is complete.

## Before onboarding

1. Confirm the business legal name, 15-digit Saudi VAT number, commercial
   registration, and active issuing branch in the tenant. Assign an operator
   with ZATCA setup permission and a separate cutover approver.
2. Deploy PostgreSQL, the Rust API, the ZATCA orchestrator and transport workers,
   the official ZATCA SDK image, encrypted artifact storage, and durable queue.
   Use distinct production encryption, checkpoint, and job secret keys. Verify
   backups and restoration of the encrypted artifacts and database together.
3. Set the production API base URL and production runtime control. Keep live
   invoice submission disabled until the cutover checks pass. Do not reuse
   sandbox/simulation CSIDs or secret references.
4. Run `python manage.py check` and the strict Rust ZATCA transport and
   orchestration readiness commands from `apps/zatca/README.md` in the
   deployed environment. Investigate any failed or zero-profile result in
   the context of the stage being tested.

## Onboard each EGS unit

The **Integrations** screen first shows the FATOORA connection path while no
Production CSID exists. Complete **Setup & Readiness** before creating an ERP,
POS, or API connector. An external connector credential is separate from a
ZATCA Compliance or Production CSID.

1. Create an authoritative issuing branch, then an active production EGS
   profile bound to that branch. A replacement can be active for onboarding
   while its predecessor remains in service; the replacement needs a new
   device ID and its own credential chain.
2. Generate the EGS OTP in FATOORA and enter it once in **Setup & Readiness**.
   Wait for the Rust onboarding job to finish and confirm Compliance CSID
   references were stored. Never copy CSIDs, secrets, private keys, or OTPs
   into profile fields or support messages.
3. Prepare isolated compliance samples and pass every standard/simplified
   invoice and note scenario required by the CSR invoice type. Confirm that
   SDK and ZATCA compliance evidence belongs to this exact EGS profile.
4. Request the Production CSID from the same setup screen. Confirm the
   Production CSID, certificate expiry, credential state, and immutable
   lifecycle evidence on **Invoicing Units**.
5. Run `python manage.py check_zatca_production_cutover --business-id <uuid>
   --profile-id <uuid> --show-checks`. The selected EGS must have its own
   recent successful SDK/compliance evidence, a valid active Production CSID,
   no overdue reporting jobs, and all other blocking checks ready.
6. Have the authorized approver complete **Production Controls** only after
   reviewing those checks. Verify a standard invoice clears before sharing
   its customer copy and a simplified invoice is issued with a durable
   reporting job due within 24 hours. Retain the XML, response, hash, and
   audit evidence. Exercise correction and recovery with safe test cases.

## External Integrations 503 release check

The Rust integrations read must join `accounts_user`, the configured Django
user table. Earlier images joined `auth_user` and returned 503 even if the
integration tables existed. Rebuild and deploy the Rust API image together
with this fix. The production deploy now runs
`python manage.py check_zatca_external_integrations_schema` after migrations
and before activating application services. This validates migration 0026,
all connector tables and columns, and both identity joins against PostgreSQL.
If an authenticated request still returns 503, inspect the Rust API log entry
`ZATCA external integrations query failed` and the database migration status;
do not treat a successful page reload as evidence that onboarding or invoice
submission has passed.

## Ongoing operation

The [completion review](ZATCA_PHASE2_COMPLETION_REVIEW.md) records the locally implemented timestamp, customer-output, recovery and restored-data safeguards. Deploy these changes before following their UI steps.

- Supply Arabic or bilingual legal party/address and item content before freezing a customer invoice. Fresh issue dates use the Saudi calendar; use the separate transaction-completion/supply-date inputs for delayed transactions. A rejected simplified technical replacement preserves its original reporting deadline. Review customer communication rather than recording another sale for the same transaction.
- If invoice generation or storage is prevented, open **Submission Operations → Outage and recovery** for the affected EGS. Record the start, make the actual ZATCA portal notification and retain its reference, record restoration and the separate resolution notification, then reconcile every downtime transaction to the ledger before completing the incident. Internal evidence does not notify ZATCA. In simulation use only `TEST-` references and do not notify real outages for fixtures.
- Run `scripts/vps-restore-rehearsal.sh` with the encrypted backup and identity file. The reviewed Rust image must contain `docgen-zatca-restore-audit`. Inspect its checksum-bound report, resolve any credential/artifact/sequence/ambiguity finding, and review pending jobs before any recovery replay. The auditor is read-only and does not enable sending.

- Monitor queue age, failed or ambiguous submissions, certificate expiry,
  SDK failures, and artifact integrity. Reconcile every ambiguous response
  before retransmission; preserve the signed invoice identity and history.
- Renew a Production CSID with a fresh FATOORA OTP before expiry. If revoked
  in FATOORA, record the portal reference and onboard a replacement EGS.
- Repeat the selected-profile cutover check after credential, branch, runtime,
  or deployment changes. Keep live submission blocked on a failed check.

## Source requirements

- [ZATCA Detailed Guidelines for E-Invoicing, version 2](https://zatca.gov.sa/en/e-invoicing/introduction/guidelines/documents/e-invoicing_detailed__guideline.pdf): standard tax invoices are cleared before sharing; simplified tax invoices and notes are reported within 24 hours; issued invoices are retained rather than edited or deleted.
- [ZATCA E-Invoice specifications](https://zatca.gov.sa/en/E-Invoicing/SystemsDevelopers/Pages/E-Invoice-specifications.aspx): XML implementation standard and data dictionary.
- [ZATCA educational library](https://zatca.gov.sa/en/E-Invoicing/Introduction/Guidelines/Pages/default.aspx): current technical guidance and FATOORA onboarding manuals.
- [ZATCA SDK download and terms](https://zatca.gov.sa/en/E-Invoicing/SystemsDevelopers/ComplianceEnablementToolbox/Pages/DownloadSDK.aspx): passing SDK checks alone does not mean ZATCA approval.
- [FATOORA Portal user manual](https://zatca.gov.sa/en/E-Invoicing/Introduction/Guidelines/Documents/Fatoora_Portal_User_Manual_English.pdf): production and simulation onboarding paths and portal steps.

## Signing trust and latest acceptance steps

Follow the [signing/output closure and ordered connected acceptance](ZATCA_PHASE2_SIGNING_AND_OUTPUT_CLOSURE.md) before onboarding or issuing with this revision. Provision pinned official roots/issuers independently per environment, refresh authenticated CRLs and install the daily refresh timer. Missing or stale trust evidence blocks stamping.
