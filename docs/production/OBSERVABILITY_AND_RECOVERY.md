# Observability, performance and recovery

## Read-only production audit

Run:

```bash
python3 scripts/production-health-audit.py --output releases/health-latest.json
```

The audit checks:

- every required container is running/healthy and flags repeated restarts;
- host filesystem free-space headroom plus PostgreSQL connection saturation, >30s active queries, idle-in-transaction sessions and failed/stale durable jobs;
- expired job leases, outbox backlog age and terminal outbox failures;
- representative `EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON)` plans for document, party, EngineJob and Outbox hot paths;
- required runtime indexes, including worker/outbox lease-recovery and pending-priority indexes;
- NATS JetStream `/jsz` consumer backlog, ack-pending counts and redelivery statistics.

NATS monitoring port 8222 stays on the private Docker network only. Never publish it through Nginx, Cloudflare Tunnel or a host `ports:` mapping.

## Database baseline

The final 4 GB-class VPS baseline uses bounded SQLx pools and a PostgreSQL connection budget. `vps_preflight.py` sums the configured Rust pool maxima plus the Django control-plane budget and refuses configurations that leave fewer than five connections for migrations/administration.

The production PostgreSQL process enables:

- `log_min_duration_statement` (default 1000 ms);
- `log_lock_waits=on`;
- `deadlock_timeout=1s`;
- `track_io_timing=on`;
- `checkpoint_completion_target=0.9`.

Do not reduce query thresholds or increase pool sizes blindly. Capture a health-audit report during representative load, inspect the included plans, then adjust `POSTGRES_*`, SQLx pool and worker-concurrency variables together.

Party search now uses one trigram-indexable normalized search expression and concurrent runtime indexes for business/name and business/update ordering.

## HTTP load smoke

A small dependency-free smoke harness is included:

```bash
python3 scripts/http-load-smoke.py \
  --url https://example.com/readyz \
  --requests 300 \
  --concurrency 20 \
  --max-p95-ms 1000 \
  --max-error-rate 0.01
```

For authenticated API testing, pass `--token` and `--business-id` and use a read-only list endpoint. Do not use this tool to load-test mutating production endpoints.

## Scheduled operations

Install the systemd timers after deployment:

```bash
sudo DOCGEN_APP_DIR=/srv/apps/cs-fatoora/current bash scripts/install-ops-timers.sh
```

This installs:

- `cs-fatoora-health-audit.timer` — every five minutes;
- `cs-fatoora-billing-provider-maintenance.timer` — every minute using `.env.production` + `docker-compose.vps.yml`;
- `cs-fatoora-backup.timer` — daily at 02:30 with a randomized delay.

Final cutover runs `scripts/verify-ops-timers-runtime.sh` before image promotion, so all three timers must be enabled and active.

Inspect with:

```bash
systemctl list-timers 'cs-fatoora-*'
journalctl -u cs-fatoora-health-audit.service
journalctl -u cs-fatoora-backup.service
```

A failing health audit returns non-zero, so it is visible directly in systemd/journal monitoring.

## Backups

`vps-backup.sh` creates an age-encrypted bundle containing:

- PostgreSQL custom-format dump;
- private media archive;
- the production environment file;
- Cloudflare tunnel token;
- SHA-256 manifest.

Only the encrypted bundle/checksum leave the temporary work area. Local encrypted backups matching the Docgen backup naming convention are pruned after `BACKUP_RETENTION_DAYS`; unrelated files are never deleted.

JetStream storage is intentionally not part of the backup because PostgreSQL jobs/outbox are authoritative. JetStream is a delivery/backpressure layer and can be reconstructed from durable database state after recovery.

## Recovery rehearsal

`vps-restore-rehearsal.sh` decrypts a real backup into a private temporary directory, verifies its checksum manifest, restores PostgreSQL into a newly created rehearsal database, verifies migration/document/job tables, extracts media, records evidence, then drops the rehearsal database.

It never points application services at the rehearsal DB and never overwrites production media.

## Recovery drill

`recovery-drill.sh` is destructive and refuses to run without a staging confirmation or explicit production-disruption acknowledgement. It verifies automatic reconnection/recovery after worker, JetStream and PostgreSQL restarts.

Use staging for routine release qualification. A production drill should be scheduled as a maintenance exercise, not run casually during normal traffic.


## Candidate migration rehearsal

Upgrade 99 adds a non-destructive migration rehearsal to the final release gate:

```bash
bash scripts/vps-migration-rehearsal.sh cs-fatoora-backend:release-<commit>
```

When a production PostgreSQL container is running, the script takes a transaction-consistent custom-format dump and restores it into an ephemeral PostgreSQL 16 container on an isolated Docker network. The candidate backend image then runs `migrate`, `migrate --check`, `makemigrations --check --dry-run` and `check --deploy` against only that ephemeral database. Bootstrap releases use an empty ephemeral PostgreSQL 16 database. The rehearsal container/network are destroyed and `releases/migration-rehearsal-latest.json` records the candidate image ID, before/after migration counts and `production_database_modified=false`.

The release gate refuses candidate promotion if this rehearsal fails.

## Retained load and recovery evidence

`http-load-smoke.py` accepts `--output` and final cutover stores the readiness-load report alongside the post-cutover health report. Recovery drills retain both pre/post health JSON files under `releases/` plus SHA-256 values in `recovery-drill-latest.json`; final cutover verifies those hashes before promotion.
