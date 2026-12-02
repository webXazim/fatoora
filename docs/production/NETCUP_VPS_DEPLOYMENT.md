# Deploy CS Fatoora on the VPS

CS Fatoora runs in its own Docker Compose project. Cloudflare Tunnel sends
public HTTPS traffic to the frontend over a dedicated Docker network. The app
uses PostgreSQL, NATS JetStream, a Django control plane, and Rust services. The
only host port is the optional Django admin listener on `127.0.0.1:18084`.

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
sudo install -d -o deploy -g "$(id -gn deploy)" -m 750 /srv/apps/cs-fatoora
```

In the deployment account, use a read-only GitHub deploy key if the repository
requires authentication. Clone once or pull in the existing checkout.

```bash
# First clone only
git clone --branch main --single-branch git@github.com:webXazim/fatoora.git /srv/apps/cs-fatoora/current

cd /srv/apps/cs-fatoora/current
git pull --ff-only origin main
git status --short
id -u
docker compose version
docker info --format '{{.ServerVersion}}'
install -d -m 700 ../temp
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
scp E:/crescentsphere/temp/zatca-einvoicing-sdk-Java-238-R3.4.8.zip deploy@VPS:/srv/apps/cs-fatoora/temp/
```

On the VPS, from `/srv/apps/cs-fatoora/current`, verify the staged ZIP.

```bash
printf '%s  %s\n' \
  '91d079b4a6c21c8ed7fb6ec434227409537119cae8b74de34dc150f91793d1f6' \
  '../temp/zatca-einvoicing-sdk-Java-238-R3.4.8.zip' | sha256sum --check -
```

## 3. Generate .env.production and add private inputs

Create a remotely managed Cloudflare Tunnel for the Fatoora hostname and set
its origin service URL to `http://frontend:8080`. Keep the raw tunnel token
ready for the hidden prompt.

On a secure workstation, generate an `age` identity for encrypted backups.
Store the private file securely off the VPS and copy the printed public
`age1...` recipient into the setup prompt.

```bash
umask 077
age-keygen -o cs-fatoora-backup.agekey
age-keygen -y cs-fatoora-backup.agekey
```

On the VPS, run setup and enter your actual Cloudflare hostname when prompted
by the shell command below.

```bash
cd /srv/apps/cs-fatoora/current
read -r -p 'Fatoora hostname (without https://): ' FATOORA_DOMAIN
sh manage setup --domain "$FATOORA_DOMAIN"
sh manage preflight --config-only
```

Setup generates Django, database, MFA, delivery and ZATCA encryption keys and
an RS256 JWT keypair. It writes `.env.production` with mode 600 and prompts for
the following inputs.

- CS Mailer production sending key and a verified From address
- Public `age` backup recipient
- Bank transfer instructions for the default invoice payment workflow
- Raw Cloudflare Tunnel token
- A new ZATCA SoftHSM user PIN that you can re-enter during token initialization

Keep the SoftHSM user PIN in secure custody alongside your recovery materials.
Setup stores it in the private, Git-ignored `secrets/zatca-pkcs11-pin` file.
The tunnel token goes in `secrets/cloudflare-tunnel-token`. If you skip an
input, rerun setup after you have it. Existing keys and token files are reused.
After editing deployment settings in `.env.production`, rerun preflight.

## 4. Deploy and verify

On a fresh deployment with Phase 2 enabled, initialize its signing token once.

```bash
sh manage deploy --initialize-signing
```

The token initializer prompts for a separate security officer PIN and the same
user PIN you supplied in setup. Keep both in secure custody. If you already
initialized the token and are resuming a deployment, run `sh manage deploy`.

Deploy builds the four application images, runs preflight and an isolated
PostgreSQL migration rehearsal against the candidate, promotes the validated
images, then migrates and starts the application. It checks the running image
IDs and public HTTPS readiness.

```bash
sh manage preflight
docker compose --env-file .env.production -f docker-compose.vps.yml ps
curl -fsS "https://${FATOORA_DOMAIN}/readyz"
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

Create an encrypted backup and copy it to secure off-host storage. Keep the
backup-time signing PIN separately for recovery.

```bash
bash scripts/vps-backup.sh
```

Test the archive on an isolated recovery host with the same release images.
After a successful restore rehearsal, install the daily backup and five-minute
health timers on the production VPS.

```bash
sudo DOCGEN_APP_DIR=/srv/apps/cs-fatoora/current bash scripts/install-ops-timers.sh
```

For regular releases, pull and redeploy from the same checkout. The deploy
script backs up an existing deployment before migrations.

```bash
cd /srv/apps/cs-fatoora/current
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
