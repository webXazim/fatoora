# Final production cutover

Upgrades 99–100 do not introduce another runtime owner. Upgrade 99 freezes the operational proof; Upgrade 100 performs the final authority promotion.

## Non-negotiable acceptance evidence

Before `scripts/final-cutover.sh` can promote images, the VPS must have all three U99 operations timers enabled/active and recent evidence (<=30 days) for:

1. **Encrypted restore rehearsal** — `scripts/vps-restore-rehearsal.sh` restored a real encrypted backup into an isolated temporary PostgreSQL database, verified media and checksums, and dropped the rehearsal DB without modifying production.
2. **Restart/recovery drill** — `scripts/recovery-drill.sh` proved the worker fleet, JetStream and PostgreSQL recover from restarts and the post-drill health audit passes. Run on staging by default; production requires an explicit disruption acknowledgement.
3. **Renderer corpus review** — `scripts/renderer-corpus-audit.py` generated non-promoted standard PDF, letterhead PDF and DOCX outputs for representative production-shaped documents, and a human approved the corpus with `scripts/approve-renderer-corpus.py`.
4. **ZATCA regression** — when Phase 2 is enabled, `scripts/zatca-regression-audit.py` requires recent successful Rust sandbox/simulation compliance-check, clearance and reporting evidence, with no ambiguous/manual-review regression in the configured window.
5. **Candidate migration rehearsal** — the final release gate automatically restores the current database snapshot into ephemeral PostgreSQL 16 and proves the exact candidate Django migrations there before production migration. The release manifest records the rehearsal evidence and candidate backend image ID.

The ZATCA audit now requires one explicitly selected test EGS. Export `ZATCA_REGRESSION_PROFILE_ID=<test-egs-profile-uuid>` and `ZATCA_REGRESSION_ENVIRONMENT=simulation` (or `sandbox`) before running the final gate. It requires all enabled compliance scenarios and actual lane-specific invoice exchange proof, including SDK and gateway evidence bound to that EGS. Missing proof blocks promotion rather than accepting mixed historical success labels. Run the [native SDK release gate](PHASE2_RELEASE_GATE.md) separately; connected test acceptance and production cutover approval remain distinct requirements.

## Candidate build and promotion

Production tags are intentionally not changed by the build script.

```bash
bash scripts/build-vps-images.sh
bash scripts/final-release-gate.sh <commit>
bash scripts/promote-vps-images.sh <commit>
```

`build-vps-images.sh` creates four immutable candidate tags and a release manifest containing their local image IDs. The final release gate verifies the candidate images and marks that exact manifest as passing. Promotion refuses an un-gated manifest or candidate whose image ID changed after validation.

The prior production set is preserved under `:previous` only at promotion time.

## Renderer acceptance

Run against staging/candidate runtime using representative documents from every family used in production:

```bash
python3 scripts/renderer-corpus-audit.py \
  --base-url https://staging.example.com/api/v1 \
  --token "$TOKEN" \
  --business-id "$BUSINESS_ID" \
  --document-id "$VAT_INVOICE_ID" \
  --document-id "$CREDIT_NOTE_ID" \
  --document-id "$PURCHASE_ORDER_ID"

python3 scripts/approve-renderer-corpus.py \
  --reviewer "Release reviewer" \
  --confirm I_REVIEWED_PDF_AND_DOCX_VISUALLY
```

Review Arabic/RTL, multipage tables, totals, signatures/acceptance blocks, ZATCA QR placement, standard/letterhead variants and DOCX opening/editability. The corpus uses non-promoted artifacts and cannot replace the current official artifact.

## Recovery evidence

Create an encrypted backup, copy it off-host, then rehearse restoration with the offline age identity:

```bash
bash scripts/vps-backup.sh
bash scripts/vps-restore-rehearsal.sh backups/cs-fatoora-system-<stamp>.tar.gz.age /secure/offline-age-key.txt
```

Run the disruptive recovery drill on staging:

```bash
DOCGEN_RECOVERY_DRILL=YES_I_AM_USING_STAGING bash scripts/recovery-drill.sh
```

The drill cycles general, delivery, renderer, dispatcher and enabled ZATCA workers, then JetStream, then PostgreSQL, and requires a clean post-restart health audit.

## Final cutover

After candidate images, recovery evidence, renderer approval and ZATCA regression are ready:

```bash
export DOCGEN_FINAL_CUTOVER=I_ACCEPT_FINAL_PRODUCTION_CUTOVER
bash scripts/final-cutover.sh <commit>
```

The cutover performs the candidate release gate again, promotes the exact validated image IDs, runs the normal deployment (which creates another encrypted pre-deploy backup), runs a deep production health audit, and sends a concurrent public `/readyz` smoke load. Both reports are retained under `releases/`. The release manifest is marked `cutover_passed` only after every check succeeds and records the post-cutover health/load report paths.

## Rollback

Image rollback is deliberately explicit:

```bash
DOCGEN_ROLLBACK_CONFIRM=ROLL_BACK_TO_PREVIOUS_IMAGES \
  bash scripts/rollback-production.sh
```

The rollback script never reverses database migrations automatically. If a failed release introduced a schema incompatible with the previous images, restore the encrypted pre-deployment database/media backup first under the documented maintenance procedure. Upgrade 15 migrations are additive/index-only, but future releases must preserve this rule explicitly.

## Definition of complete

The migration is accepted only when:

- candidate Rust images actually compile through their Docker build gates;
- Django control-plane deploy checks and migration-drift checks pass;
- frontend image/Nginx build passes;
- production container, PostgreSQL and JetStream audits pass;
- restore and restart recovery evidence exists;
- renderer visual corpus is approved;
- Phase 2 regression evidence passes when enabled;
- public readiness smoke remains within the configured latency/error threshold;
- the release manifest records both `release_gate_passed` and `cutover_passed`.
