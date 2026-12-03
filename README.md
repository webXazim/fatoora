# CS Fatoora

CS Fatoora is a Saudi e-invoicing workspace for ZATCA Phase 1 and Phase 2.

- Phase 1 includes standard and simplified tax invoices, credit and debit notes, customer and supplier records, bilingual PDF output, QR codes, and public invoice verification. Issuance locks the document and records its seller, buyer and sequence evidence. Draft PDFs are marked as previews.
- Phase 2 includes a separate invoice register, simulation, invoicing unit and branch onboarding, compliance checks, production credential and cutover controls, standard clearance, simplified reporting, corrections, customer delivery, and audit evidence.

## Run locally

Use Docker Compose from the repository root. Copy .env.example to .env and supply the key values described there. The scripts for RS256 keys, delivery links, and ZATCA jobs print the environment values to configure.

1. Install the official ZATCA SDK archive with python scripts/install_zatca_sdk.py PATH_TO_ARCHIVE. The installer verifies the archive and extracts the build inputs under vendor/zatca_sdk. Keep the original official archive under temp/ beside the checkout when packaging a VPS release.
2. Create the PIN file at ZATCA_PKCS11_PIN_HOST_PATH and keep it private. Run docker compose run --rm --no-deps --entrypoint /usr/local/bin/docs-zatca-init-token rust-worker-zatca-orchestrator to initialize the local signing token.
3. Run docker compose up --build -d. Open http://localhost:8081, or the port set by DOCGEN_PORT. The web container runs Django migrations before it serves requests.
4. Use /phase-1 for invoice issuance and /zatca for Phase 2. Complete the seller's legal name, Saudi VAT number and registered address in Business Profile for Phase 1. Use Simulation Testing to exercise the Phase 2 onboarding and submission workflow before production onboarding.

Live ZATCA transport is disabled in the development defaults. Test environments and production use separate profiles, credentials, and sequence state.

## Source layout

| Path | Responsibility |
| --- | --- |
| frontend/fatoora | React workspace and PWA |
| rust/services | API, dispatcher, and workers |
| rust/crates | Invoicing, PDFs, delivery, and ZATCA execution |
| apps/accounts, apps/business_access, apps/billing | Identity, business permissions, and Fatoora access |
| apps/documents, apps/parties, apps/zatca | Invoice and ZATCA schema and Django control endpoints |
| nginx/fatoora.conf | Local routing between React, Django, and Rust |

Django owns authentication and database migrations. Rust owns invoice mutations, Phase 1 QR generation, Phase 2 XML and submissions, rendering, and delivery. PostgreSQL holds authoritative records and NATS carries durable jobs.

## Validate

- Run python manage.py check and python manage.py makemigrations --check --dry-run with the configured Django settings and database.
- Run cargo test --locked --workspace from rust.
- Run npm ci, npm run test:routes, and npm run build from frontend/fatoora.
- Run python scripts/phase2_production_release_gate.py for the deployment qualification. See [the release gate](docs/production/PHASE2_RELEASE_GATE.md) for the SDK, signing, and database requirements.

## Deploy to a new VPS

Install CS Fatoora with a fresh PostgreSQL database. The VPS stack uses the cs-fatoora Compose project and its own images and volumes.

On the VPS, stage the official ZATCA SDK and create `.env` from `.env.production.example` if `.env` is missing or empty. Fill in `CLOUDFLARE_TUNNEL_TOKEN` and run `sh manage deploy` to generate runtime configuration, set up signing on first use, and deploy the current commit. The Cloudflare route for `fatoora.crescentsphere.com` uses `http://localhost:8088`. Use the same deploy command for later releases or tunnel token updates. [VPS installation](docs/production/NETCUP_VPS_DEPLOYMENT.md) · [Phase 2 go-live acceptance](docs/production/PHASE2_GO_LIVE_ACCEPTANCE.md) · [Production cutover](docs/production/ZATCA_PHASE2_LIVE_CUTOVER_RUNBOOK.md)
