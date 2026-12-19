# Deploy CS Fatoora on the VPS

CS Fatoora runs in its own Docker Compose project at `/srv/apps/fatoora`. The
Cloudflare connector shares the frontend container's network namespace and
reaches it at `127.0.0.1:8088` inside that namespace. Django admin is available
through SSH forwarding to the VPS loopback on `127.0.0.1:18084`.

## 1. Prepare the host and checkout

Use a Linux VPS with Docker Engine and the Docker Compose plugin. Use a
deployment account with UID 1000 and Docker access. The signing container runs
as UID 1000 and needs to read a private PIN file with the same owner. Run the
setup and deployment commands as that account.

Preflight requires at least 3500 MiB RAM, two CPUs, and 8 GiB of free disk by
default. Leave additional disk space for build cache and release images. Run
one deployment at a time.

On Debian or Ubuntu, install the supporting tools and create the deployment
directory. Replace `deploy` with the UID 1000 account on your VPS.

```bash
sudo apt-get update
sudo apt-get install -y git python3 openssl age curl
sudo install -d -o deploy -g "$(id -gn deploy)" -m 750 /srv/apps/fatoora
```

In the deployment account, use a read-only GitHub deploy key if the repository
requires authentication. Clone once or pull in the existing checkout.

```bash
# First clone only
git clone --branch main --single-branch git@github.com:webXazim/fatoora.git /srv/apps/fatoora

cd /srv/apps/fatoora
git pull --ff-only origin main
git status --short
id -u
docker compose version
docker info --format '{{.ServerVersion}}'
install -d -m 700 temp
```

The production deployment requires a clean Git checkout. The private
configuration, secrets, SDK files and release artifacts are Git-ignored.

## 2. Stage the ZATCA SDK

Get the official Java SDK ZIP **238 / R3.4.8** and accept the download terms.
The production image build verifies the archive and extracts the approved SDK
files into its local build context. [FATOORA Developer Portal](https://sandbox.zatca.gov.sa/downloadSDK)

From the Windows development machine, substitute your VPS hostname and deploy
account in the `scp` destination. Adjust the ZIP path if yours is stored elsewhere.

```powershell
scp E:/crescentsphere/temp/zatca-einvoicing-sdk-Java-238-R3.4.8.zip deploy@VPS:/srv/apps/fatoora/temp/
```

On the VPS, from `/srv/apps/fatoora`, verify the staged ZIP.

```bash
printf '%s  %s\n' \
  '91d079b4a6c21c8ed7fb6ec434227409537119cae8b74de34dc150f91793d1f6' \
  'temp/zatca-einvoicing-sdk-Java-238-R3.4.8.zip' | sha256sum --check -
```

## 3. Save the Cloudflare route and tunnel token

Add the published application route to your Cloudflare Tunnel. Set the
subdomain to `fatoora`, choose `crescentsphere.com`, leave Path empty, and set
the service URL to `http://localhost:8088`. Save the route and copy the raw
token for that tunnel. [Cloudflare routes](https://developers.cloudflare.com/cloudflare-one/networks/routes/add-routes/)

On the VPS, initialize local secrets first. This creates the short `.env`
from `.env.vps.example` and generates private runtime keys in
`.env.production`. It lists remaining inputs without starting services.
Run it from the deploy account with OpenSSL installed.

For an older VPS, the same command compacts the existing `.env`, converts
the preview flags to `FATOORA_MODE`, and keeps existing runtime keys. If an
older `.env` contains differing custom settings that were never applied to
the generated runtime, review them in the private `.env.vps-overrides` file.

```bash
cd /srv/apps/fatoora
sh manage secrets generate
nano .env
```

```dotenv
CLOUDFLARE_TUNNEL_TOKEN=PASTE_RAW_TUNNEL_TOKEN_HERE
```

`CLOUDFLARED_IMAGE` identifies the versioned Docker image for the connector.
The production template pins it. `CLOUDFLARE_TUNNEL_TOKEN` is the separate
credential Cloudflare issues to connect this VPS to your tunnel.

On a secure workstation, generate an `age` identity for encrypted backups.
Store the private file securely off the VPS and copy the printed public
`age1...` recipient into the setup prompt.

```bash
umask 077
age-keygen -o cs-fatoora-backup.agekey
age-keygen -y cs-fatoora-backup.agekey
```

## 4. Deploy and verify

For initial testing with mail and a configured Cloudflare tunnel, set
`FATOORA_MODE=preview` in `.env` and run the deploy command below. Use
test data. Preview enables test plan activation, disables payment methods,
and skips encrypted pre-deployment backups. PostgreSQL credential reconciliation
still works against the existing preview database. The staged SDK ZIP is required
by the release image build.

For connected Phase 2 tests, set `FATOORA_MODE=connected-test` in `.env`.
Deploy initializes the signing token and prepares the active runtime in
development mode with the production gateway disabled. Provision the selected
environment's signing trust and CRLs, then choose **Integration Sandbox** or
**FATOORA Simulation** in the Phase 2 testing workspace. Use that environment's
OTP. After the test EGS has cleared a standard invoice and reported a simplified
invoice for the enabled lanes, run the evidence audit for its profile and
environment. [Connected testing and trust setup](ZATCA_PHASE2_LIVE_CUTOVER_RUNBOOK.md)

Keep `FATOORA_MODE=connected-test` for as many rehearsals as you need. Use an
active test unit to submit additional test invoices. To rehearse OTP onboarding
and compliance again, use **Add test unit** and an OTP for the selected test
environment. Redeploys reuse the signing token and keep existing test evidence.

Before production, set `FATOORA_MODE=production` in `.env`, configure the backup recipient and
payment information, and run deploy. Deploy prepares the runtime for production
onboarding with taxpayer invoice transport disabled. Onboard a separate
production EGS with its own OTP and complete the production acceptance checks
before enabling both live transport controls.
[Go-live acceptance](PHASE2_GO_LIVE_ACCEPTANCE.md)

Run the same command on first deployment and each update.

```bash
sh manage deploy
```

The first run generates Django, database, MFA, delivery and ZATCA encryption
keys and an RS256 JWT keypair. It writes `.env.production` with mode 600 and
prompts for missing inputs.

- CS Mailer production sending key and a verified From address
- Public `age` backup recipient
- Bank transfer instructions for the default invoice payment workflow
- A new ZATCA SoftHSM user PIN that you can re-enter during token initialization

You can also provide `CS_MAILER_API_KEY`, `DEFAULT_FROM_EMAIL`,
`BACKUP_AGE_RECIPIENT`, and `BILLING_BANK_TRANSFER_INSTRUCTIONS` in `.env`.
Deploy applies these inputs when provided. Set advanced settings, including
trusted ZATCA roots and CRL pins, in `.env.production`. The first signing
initialization prompts for a separate security
officer PIN and the same user PIN. Keep both in secure custody. Later deploys
verify the existing signing token and preserve the application keys.

Deploy builds the four application images, runs preflight and an isolated
PostgreSQL migration rehearsal against the candidate, promotes the validated
images, then migrates and starts the application. It checks the running image
IDs and public HTTPS readiness.

```bash
docker compose --env-file .env.production -f docker-compose.vps.yml ps
docker compose --env-file .env.production -f docker-compose.vps.yml exec -T frontend \
  wget -qO- --header='Host: fatoora.crescentsphere.com' http://127.0.0.1:8088/readyz
curl -fsS https://fatoora.crescentsphere.com/readyz
```

If a service needs investigation, inspect the specific service logs.

```bash
docker compose --env-file .env.production -f docker-compose.vps.yml \
  logs --tail=100 web rust-api rust-worker-renderer rust-worker-zatca-orchestrator cloudflared
```

The production template leaves live ZATCA transport disabled. Before enabling
it, complete connected testing and the per-business production acceptance
checks. Configure the target environment's trust material, validate the enabled
invoice lanes, and verify the applicable clearance and reporting flows.
[Phase 2 live cutover](ZATCA_PHASE2_LIVE_CUTOVER_RUNBOOK.md) ·
[Go-live acceptance](PHASE2_GO_LIVE_ACCEPTANCE.md)

## 5. Backups and updates

For a tunnel token rotation, refresh the token in Cloudflare and enter the
new raw value at the hidden prompt. The command updates `.env` and the
mounted secret, restarts only `cloudflared`, and checks public readiness.
After a suspected exposure, also force-disconnect existing tunnel connections
in Cloudflare before reconnecting the connector.
[Cloudflare token rotation](https://developers.cloudflare.com/cloudflare-one/networks/connectors/cloudflare-tunnel/configure-tunnels/remote-tunnel-permissions/)

```bash
sh manage secrets rotate tunnel
```

Rotate the database password or JWT pair during a maintenance window. Run
the applicable rotation command, then deploy to apply it. JWT rotation
invalidates previously signed tokens.

```bash
sh manage secrets rotate database
sh manage deploy
```

```bash
sh manage secrets rotate jwt
sh manage deploy
```

Keep the MFA and ZATCA encryption keys with the matching encrypted data and
recovery material. Rotating those keys requires migrating the data they
protect. ZATCA signing key and certificate changes follow the per-unit
[Phase 2 runbook](ZATCA_PHASE2_LIVE_CUTOVER_RUNBOOK.md).

Create an encrypted backup and copy it to secure off-host storage. Keep the
backup-time signing PIN separately for recovery.

```bash
bash scripts/vps-backup.sh
```

Test the archive on an isolated recovery host with the same release images.
After a successful restore rehearsal, install the daily backup and five-minute
health timers on the production VPS.

```bash
sudo DOCGEN_APP_DIR=/srv/apps/fatoora bash scripts/install-ops-timers.sh
```

For regular releases, pull and redeploy from the same checkout. The deploy
script backs up an existing deployment before migrations.

```bash
cd /srv/apps/fatoora
git pull --ff-only origin main
sh manage deploy
```

For offline image packaging, recovery rehearsal, and coordinated maintenance
cutover, see [Final cutover](FINAL_CUTOVER.md). If the previous images remain
compatible with the current database schema, restore the previous image set
with the rollback command.

```bash
DOCGEN_ROLLBACK_CONFIRM=ROLL_BACK_TO_PREVIOUS_IMAGES \
  bash scripts/rollback-production.sh
```

Use the encrypted pre-deployment backup for recovery when the database schema
is incompatible with the previous release.
