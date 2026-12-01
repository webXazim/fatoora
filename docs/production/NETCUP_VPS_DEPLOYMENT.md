# CS Fatoora on the shared Netcup VPS

This deployment runs CS Fatoora beside Crescentsphere without sharing containers,
networks, volumes, credentials, or public host ports. Cloudflare Tunnel is the
only ingress path to CS Fatoora. Crescentsphere keeps its existing ports 80 and 443.

## Runtime boundary

- `frontend` serves the compiled React app and routes the authoritative business hot path to Axum.
- `rust-api`, `rust-dispatcher`, and isolated Rust workers own document jobs and ZATCA runtime execution.
- `web` is the Django control plane for admin/auth/configuration only. PDF/DOCX rendering runs natively inside `rust-worker-renderer`; there is no Python renderer service.
- `db` and `nats` exist only on the internal data network; Redis/Celery are not part of the runtime.
- `cloudflared` connects outbound and is the only service that shares the edge
  network with `frontend`.
- No CS Fatoora service publishes a host port.
- `/media/` is never served directly by Nginx. Documents and attachments remain behind
  authenticated/signed Axum download endpoints with storage-path containment checks.

The final production baseline is a 4 GB-class VPS. `vps_preflight.py` refuses
to deploy below the configured `DOCGEN_MIN_RAM_MB` (default 3500 MiB), fewer
than two CPUs, or less than 8 GiB free on the deployment filesystem. It also
validates the combined SQLx/Django PostgreSQL connection budget before startup.
Recheck `docker stats --no-stream` and the production health audit after launch.

## 1. Prepare a committed release locally

Production packaging intentionally refuses a dirty Git working tree. Review and
commit the intended release, then run from PowerShell:

```powershell
cd E:\crescentsphere\fatoora
powershell -ExecutionPolicy Bypass -File .\scripts\package-vps-images.ps1
```

The command builds the Django control-plane, frontend, Rust application runtime,
and isolated Rust ZATCA runtime images locally and writes a candidate archive
under `dist/`. The archive contains **release tags only**; loading it cannot
overwrite current production images. A manifest records the exact image IDs.

Transfer all four release files:

```powershell
scp .\dist\cs-fatoora-images-release-<commit>.tar deploy@VPS:/srv/apps/cs-fatoora/releases/
scp .\dist\cs-fatoora-images-release-<commit>.tar.sha256 deploy@VPS:/srv/apps/cs-fatoora/releases/
scp .\dist\cs-fatoora-images-release-<commit>.manifest.json deploy@VPS:/srv/apps/cs-fatoora/releases/
scp .\dist\cs-fatoora-images-release-<commit>.manifest.json.sha256 deploy@VPS:/srv/apps/cs-fatoora/releases/
```

No application build runs on the production VPS.

### Alternative: build and deploy directly on the VPS

Building away from production is preferred, but a low-traffic deployment can
build directly on this VPS. For the normal VPS workflow, use the single guarded
entrypoint:

```bash
cd /srv/apps/cs-fatoora/current
git status --short
bash scripts/deploy-production.sh
```

The script requires a clean Git checkout, but `.env.production` is intentionally
gitignored and may be changed before the command. It validates the environment,
builds `release-<commit>` candidate images, runs the final release gate, promotes
those exact IDs, backs up/migrates, recreates application containers with the
current environment, verifies running image IDs, and performs deep/public health
checks. A normal `.env.production` edit is consumed by this same command. If `DB_PASSWORD` changed, the script backs up the existing release first, rotates the PostgreSQL role password in place, verifies the new credential, and continues automatically. `DB_NAME` and `DB_USER` remain explicit database-migration operations and are not renamed by an ordinary deploy. Do not run concurrent builds on the 4 GB-class server.

The lower-level build/gate/promote scripts remain available for offline-image and
final-cutover workflows, but they are not required for an ordinary direct VPS
deployment.

## 2. Prepare the isolated VPS directory

Clone the repository using a dedicated read-only GitHub deploy key:

```bash
sudo install -d -o deploy -g deploy -m 750 /srv/apps/cs-fatoora
export FATOORA_REPOSITORY_URL=git@github.com:OWNER/REPOSITORY.git
git clone --branch main --single-branch "$FATOORA_REPOSITORY_URL" /srv/apps/cs-fatoora/current
mkdir -p /srv/apps/cs-fatoora/current/secrets /srv/apps/cs-fatoora/current/backups /srv/apps/cs-fatoora/releases
chmod 700 /srv/apps/cs-fatoora/current/secrets /srv/apps/cs-fatoora/current/backups
```

Install the backup dependency:

```bash
sudo apt update
sudo apt install -y age
```

Do not open another firewall port. CS Fatoora does not use ports 80, 443, 8081, or
8087 on the host.

## 3. Create the Cloudflare tunnel

In Cloudflare, create a remotely managed tunnel named `cs-fatoora-production`.
Create one public hostname for the CS Fatoora domain and set its service URL to:

```text
http://frontend:8080
```

Copy only the tunnel token into:

```text
/srv/apps/cs-fatoora/current/secrets/cloudflare-tunnel-token
```

Then protect it:

```bash
chmod 600 /srv/apps/cs-fatoora/current/secrets/cloudflare-tunnel-token
```

The token is a credential. Never commit it, paste it into logs, or place it on
the command line. Rotate it in Cloudflare after suspected disclosure.

## 4. Configure production secrets

```bash
cd /srv/apps/cs-fatoora/current
python3 scripts/configure-vps.py --domain fatoora.example.com
```

The setup script derives hostname/HTTPS values, pins Cloudflared, generates the
application/database secrets, sets mode 600, and privately prompts for SMTP, the
verified sender, backup public recipient, and Cloudflare tunnel token. It also
records the deploy account UID/GID so the non-root Cloudflared process can read
its private file-backed token. Generate the mandatory RS256 JWT pair separately
with `./scripts/generate-jwt-rs256-keypair.sh` and merge its `env.fragment` into
`.env.production`. Press Enter for an external value you do not have yet; the
setup script prints the exact remaining checklist and is safe to rerun.
Application image names are fixed and do not belong in this file.

Create an `age` identity on an offline workstation, keep its private key off the
VPS, and put only its public `age1...` recipient in `BACKUP_AGE_RECIPIENT`.

Real ZATCA Phase 2 transport remains disabled by default. Do not set
`ZATCA_PHASE2_ALLOW_LIVE_TRANSPORT=true` until the project release gate and the
business-specific production acceptance checklist have passed.

## 5. Load, qualify, and deploy

For a direct VPS build and deployment, the normal command is:

```bash
cd /srv/apps/cs-fatoora/current
bash scripts/deploy-production.sh
```

This path builds, gates, promotes, applies `.env.production`, migrates and health-checks in one guarded operation.

For an archive built elsewhere (advanced/manual release path):

```bash
cd /srv/apps/cs-fatoora/current
bash scripts/load-vps-images.sh /srv/apps/cs-fatoora/releases/cs-fatoora-images-release-<commit>.tar
bash scripts/final-release-gate.sh <commit>
```

Neither path changes production tags yet.

Before the first final cutover, create and restore a real encrypted backup,
perform the guarded recovery drill on staging, generate/review the native
renderer corpus, and (when Phase 2 is enabled) pass the recent Rust ZATCA
sandbox/simulation regression audit. See `FINAL_CUTOVER.md`.

Then perform the explicit final cutover:

```bash
export DOCGEN_FINAL_CUTOVER=I_ACCEPT_FINAL_PRODUCTION_CUTOVER
bash scripts/final-cutover.sh <commit>
```

The cutover re-runs the candidate gate, promotes the exact validated image IDs,
preserves the previous four-image set as `:previous`, runs the normal deployment
(which creates another encrypted pre-deploy backup), then requires the deep
PostgreSQL/JetStream audit and public latency smoke to pass before the release
manifest is marked complete.

## 6. Verify and operate

```bash
docker compose --env-file .env.production -f docker-compose.vps.yml ps
docker compose --env-file .env.production -f docker-compose.vps.yml logs --tail=100 web rust-api rust-worker rust-worker-renderer cloudflared
docker stats --no-stream
curl -fsS https://YOUR_DOCGEN_DOMAIN/readyz
```

Create and copy an encrypted backup off the VPS:

```bash
bash scripts/vps-backup.sh
```

Rehearse the encrypted restore before enabling scheduled backups:

```bash
bash scripts/vps-restore-rehearsal.sh backups/cs-fatoora-system-<stamp>.tar.gz.age /secure/offline-age-key.txt
sudo DOCGEN_APP_DIR=/srv/apps/cs-fatoora/current bash scripts/install-ops-timers.sh
```

The `.age` file is unusable without the offline private key. The health timer
runs the deep runtime audit every five minutes; the backup timer runs daily.

## Updates and rollback

For every later release, preserve the same candidate/gate/promote model. Never
load or build an archive that embeds `:production` tags.

If a promoted release fails and the schema remains compatible:

```bash
DOCGEN_ROLLBACK_CONFIRM=ROLL_BACK_TO_PREVIOUS_IMAGES \
  bash scripts/rollback-production.sh
```

The script restores all four `:previous` images together. It deliberately does
not reverse migrations. If schema compatibility is uncertain, restore the
encrypted pre-deployment PostgreSQL/media backup under maintenance instead of
attempting a partial image rollback.
