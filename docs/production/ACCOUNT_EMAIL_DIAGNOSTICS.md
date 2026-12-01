# Docs account email diagnostics

Docs submits account mail to `CS_MAILER_API_URL` using its own `CS_MAILER_API_KEY`. A successful KeyLang email verifies that service's route and credentials; it does not establish that Docs' container can authenticate or submit its sender. The earlier shared Stalwart blob-storage failure is a separate delivery stage.

After deploying this change, run from `/srv/apps/docs` (or the actual Docs checkout):

```sh
docker compose --env-file .env.production -f docker-compose.vps.yml \
  exec -T web python manage.py check_account_email
```

This command sends an empty-recipient validation request. It checks configuration, network/TLS connectivity, the sending key and workspace access without queuing an email. An authenticated HTTP 400 `invalid_recipients` is the expected successful probe. It does not check sender-domain admission, quota or final delivery. It never prints the API key.

For a real verification attempt, inspect:

```sh
docker compose --env-file .env.production -f docker-compose.vps.yml \
  logs --no-color --since 30m --tail 100 web account-email-worker
```

OTP submission logs now include `status` and `code`, while keeping the public response generic. They omit the OTP, full recipient address, provider response text and sending credential. Match the cause before changing settings:

| Result | Check or repair |
| --- | --- |
| `invalid_api_key` | Use an active `cs_live_` key with `emails:send` in Docs' own workspace. Check revocation and expiry. |
| `production_access_required` / `sender_domain_unverified` | Verify the configured sender domain in the workspace owning that key. |
| `workspace_sending_paused` | Inspect the Mailer sending controls and affected keys before resuming the workspace. |
| Quota or rate-limit code | Inspect the matching workspace limit and retry window in Mailer. |
| `mailer_dns_error` | Check DNS resolution from the Docs web container. |
| `mailer_tls_error` | Check certificate trust and system time inside the container. |
| `mailer_timeout` / `mailer_unreachable` | Check container connectivity to the configured HTTPS endpoint. |
| `ImproperlyConfigured` / `ValueError` | Check `EMAIL_BACKEND`, the HTTPS `/api/v1/emails` URL, production-key prefix, and root-domain `DEFAULT_FROM_EMAIL`. |

Changing a host env file alone does not update existing containers. Recreate the affected application services through the normal deployment workflow after correcting their configuration. Do not copy KeyLang's private key or change the shared Stalwart configuration to work around a Docs API rejection.

Once Docs receives a queued receipt, follow that message in Mailer to distinguish acceptance from delivery. Verify the actual inbox outcome separately. Production sending is not established by mocked tests or this connection probe.

## Confirmed production probe, 15 October 2026

The Docs web container reported `config.mailer_email_backend.MailerEmailBackend`, sender `docs@crescentsphere.com`, endpoint `https://mailer.crescentsphere.com/api/v1/emails`, and HTTP 401 `invalid_api_key`. This establishes that the container reaches Mailer, which rejects its sending credential before message admission. The result does not distinguish a wrong secret, a revoked or expired key, or a key lacking `emails:send`.

Create a dedicated production key for Docs in Mailer, in the workspace with the verified `crescentsphere.com` sender domain. Copy its complete secret when shown and replace only `CS_MAILER_API_KEY` in the private server `.env.production`; do not put the secret into source control or diagnostic output. Creating a new key avoids invalidating another application's key through rotation.

Recreate the Docs auth processes and the document delivery worker to load the replacement credential:

```sh
docker compose --env-file .env.production -f docker-compose.vps.yml \
  up -d --no-deps --force-recreate web account-email-worker rust-worker-delivery
```

Repeat the empty-recipient probe. HTTP 400 `invalid_recipients` confirms key/workspace access; then request a new code through Docs and inspect its Mailer delivery outcome. A plain container restart retains the old container environment.
