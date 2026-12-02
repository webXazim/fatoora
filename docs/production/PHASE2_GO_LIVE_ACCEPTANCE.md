# ZATCA Phase 2 Go-Live Acceptance Checklist

Use this checklist before enabling real production invoicing for any business.

## Phase 1 issuance

Verify the seller's registered identity and address using the business's own records. Generate a standard tax invoice, a simplified tax invoice, and an associated credit and debit note. Confirm that each draft preview is labelled as a draft, simplified output has a readable QR code, and the timestamp reflects issuance in Saudi Arabia. Reopen an issued invoice after changing the party master and confirm that the issued seller and buyer details are retained. Verify that issued documents cannot be edited or deleted and that subsequent notes share the same Phase 1 issuance sequence.

For a deployment with existing Phase 1 invoices, the migration protects previously generated final PDFs and DOCX records from editing. Keep their retained originals available for audit. The new sequence begins with documents issued under the new controls.

For Phase 2, run connected simulation with a unit and credential scoped to that environment. Use each production unit's onboarding, compliance coverage and readiness controls before issuing taxpayer documents. The runtime currently supports SAR invoices. Foreign-currency and nominal-supply cases require separate implementation and qualification before they're offered.

## 1. Environment and deployment gate

Run and pass:

```bash
python manage.py check --deploy
pytest
python scripts/phase2_production_release_gate.py --skip-npm-ci
cd frontend/fatoora && npm run lint && npm run build
docker compose -f docker-compose.yml -f docker-compose.prod.yml config
docker compose -f docker-compose.yml -f docker-compose.prod.yml build
```

Production must run with:

```text
DJANGO_SETTINGS_MODULE=config.settings.prod
DEBUG=False
ZATCA_PHASE2_REQUIRE_SDK_VALIDATION=True
```

## 2. Production onboarding acceptance

For each business, confirm:

```text
Business identity is complete
VAT registration is complete
Production profile exists
Production CSID/certificate reference exists
EGS/device reference exists
Production connection is ready
Invoice chain readiness is checked
B2B clearance path is ready
B2C reporting path is ready
Admin cutover approval is complete
```

Normal business users should not see raw CSR, private key, CSID token, PIH, ICV, hash chain, SDK output, or raw API payloads.

## 3. B2B standard tax invoice acceptance

Expected flow:

```text
Draft → Submit for clearance → Cleared → Download/share
```

Acceptance checks:

```text
Draft is editable
Submit button says Submit for clearance
Final PDF is blocked before clearance
Official XML is blocked before cleared XML evidence exists
Rejected invoice is locked
Rejected invoice shows Create corrected invoice
Corrected invoice gets a new lifecycle identity on submit
Cleared invoice can download PDF/XML and send to customer
```

## 4. B2C simplified invoice acceptance

Expected flow:

```text
Draft → Issue invoice → Customer copy available → Background ZATCA reporting
```

Acceptance checks:

```text
Draft is editable
Issue button says Issue invoice
Issued invoice locks normal editing
Customer PDF/print/send is available after issue
Reporting job is created
Reporting retry respects retry policy
Overdue reporting shows action needed without blocking customer copy
```

## 5. Credit/debit note acceptance

Expected flow:

```text
Issued invoice → Create credit/debit note → note follows original lane
```

Acceptance checks:

```text
Original issued invoice is never edited/deleted directly
Credit note is linked to original invoice
Debit note is linked to original invoice
B2B note goes through clearance
B2C note is issued and reported
Nested note actions are not shown for notes
```

## 6. Evidence and audit acceptance

Confirm:

```text
Official XML source is selected by document type
B2B official XML requires cleared XML
B2C official XML uses signed/stamped issued XML
Evidence pack redacts secrets
PDF/A-3 claim is blocked unless validator passes
Artifact integrity summary includes SHA-256 hashes
Audit trail records submit, issue, clearance, reporting, downloads, retries, archive, and blocked unsafe actions
```

## 7. Mutation safety acceptance

Confirm direct API calls cannot bypass lifecycle rules:

```text
Issued Phase 2 document cannot be edited
Rejected Phase 2 document cannot be edited
Phase 2 document with XML/evidence cannot be hard-deleted
Phase 2 document with XML/evidence cannot mutate attachments
Phase 2 evidence record can be archived but not destroyed
General Documents remain independent and editable/deletable under their normal rules
```

## 8. User-facing wording acceptance

Customer UI should use:

```text
Save draft
Preview
Submit for clearance
Issue invoice
Submit note to ZATCA
Download PDF
Download XML
Send to customer
Create credit note
Create debit note
Create corrected invoice
Retry reporting
Archive record
```

Customer UI should not use technical labels for normal operators:

```text
CSR
CSID
PIH
ICV
hash chain
payload
API 200
SDK output
XML signing internals
transport debug
```

## 9. Final go/no-go rule

Do not activate live production for a business unless:

```text
All automated gates are green
Manual B2B test passes
Manual B2C test passes
Credit/debit note test passes
Onboarding readiness says Ready
Production cutover approval is recorded
Support/admin team knows how to review failed reporting jobs
```

## Post-go-live operations check

After production activation, use `/zatca/operations` every business day to verify:

- B2B documents are not waiting for clearance or missing cleared XML evidence.
- B2C reporting jobs are not overdue and are not within the SLA risk window.
- Retryable reporting failures are being retried or reviewed.
- Rejected documents are corrected through corrected invoices or credit/debit notes.
- Recent ZATCA responses show no unresolved transport failures.
