# Final production environment after Upgrades 1–15

Use `.env.production.example` as the canonical template. Existing VPS files do not need to be replaced: `scripts/configure-vps.py` now adds keys that are missing from the current template without overwriting existing values.

## Safe upgrade of an existing VPS environment

Production deployment initializes a missing or blank `AUTH_MFA_ENCRYPTION_KEY`
before Compose validation and the environment fingerprint. The targeted upgrade
preserves every other setting and an existing valid key. It writes the key
atomically with private permissions and never prints its value. Invalid nonempty
or duplicate keys fail without replacement. To initialize only this new setting:

```bash
python3 scripts/configure-vps.py --auth-only
```

Back up `.env.production` with the database and retain this key after enrollment;
changing it makes stored authenticator secrets unreadable. Docs uses its own key,
independent of Connect's key and JWT signing keys.

```bash
cp .env.production ".env.production.before-final-$(date +%Y%m%d-%H%M%S)"
python3 scripts/configure-vps.py --domain YOUR_DOMAIN --env-file .env.production
chmod 600 .env.production
python3 scripts/vps_preflight.py
```

The configurator generates missing `SECRET_KEY`, `DB_PASSWORD`, `RUST_DELIVERY_SIGNING_KEY`, `ZATCA_PHASE2_LOCAL_SECRET_ENCRYPTION_KEY`, `RUST_ZATCA_JOB_SECRET_KEY`, and `RUST_ZATCA_CHECKPOINT_SECRET_KEY`. It never replaces a valid existing value.

RS256 keys are deliberately separate. If the final environment does not already contain them:

```bash
./scripts/generate-jwt-rs256-keypair.sh
```

Then merge `secrets/jwt-rs256/env.fragment` into `.env.production`. The generator is idempotent for an existing matching private/public pair: it reconstructs a missing fragment without rotating the keys. Never delete/regenerate a production JWT keypair merely because you upgraded code; deliberate rotation changes the authentication boundary.

## Values that require external/manual configuration

- `APP_DOMAIN`, `ALLOWED_HOSTS`, `CSRF_TRUSTED_ORIGINS`, `CORS_ALLOWED_ORIGINS`, `DOCGEN_PUBLIC_BASE_URL`, `DOCGEN_FRONTEND_BASE_URL`
- `CLOUDFLARED_IMAGE` pinned to a reviewed version and `secrets/cloudflare-tunnel-token`
- `EMAIL_HOST`, `EMAIL_HOST_USER`, `EMAIL_HOST_PASSWORD`, `DEFAULT_FROM_EMAIL`
- `BACKUP_AGE_RECIPIENT` (public `age1...` recipient; keep the private age key off the server)
- `BILLING_BANK_TRANSFER_INSTRUCTIONS` plus live PayPal REST app credentials for invoice-first settlement
- `JWT_SIGNING_KEY_B64`, `JWT_VERIFYING_KEY_B64`, `JWT_ISSUER`, `JWT_AUDIENCE`
- `PAYROLL_PRODUCTION_AUTHORITY=true` for the final production-authority image build
- `ZATCA_PHASE2_PRODUCTION_BASE_URL` before enabling live production transport
- optional federation/OIDC values only when cross-login is enabled

## Final Rust runtime keys

These must be different 32-byte URL-safe base64 values:

```env
RUST_DELIVERY_SIGNING_KEY=
ZATCA_PHASE2_LOCAL_SECRET_ENCRYPTION_KEY=
RUST_ZATCA_JOB_SECRET_KEY=
RUST_ZATCA_CHECKPOINT_SECRET_KEY=
```

`configure-vps.py` generates them independently when missing.

## ZATCA safety defaults

```env
ZATCA_ENABLED=true
ZATCA_PHASE1_ENABLED=true
ZATCA_PHASE2_ENABLED=true
ZATCA_PHASE2_RUNTIME_MODE=development
ZATCA_PHASE2_ALLOW_LIVE_TRANSPORT=false
ZATCA_PHASE2_REQUIRE_PER_INVOICE_PRODUCTION_CONFIRMATION=true
ZATCA_PHASE2_REQUIRE_SDK_VALIDATION=true
ZATCA_PHASE2_VERIFY_SSL=true
```

Keep live transport false until sandbox/simulation evidence and the production FATOORA cutover have passed. When production is deliberately enabled, set the approved production gateway base, change the runtime/admin control to production, and run `scripts/vps_preflight.py` plus the ZATCA regression/release gates.

## Tuning variables

The NATS, SQLx, renderer, delivery and ZATCA worker concurrency/lease variables in `.env.production.example` have production-safe defaults. They do not need to be copied one-by-one merely because the application was upgraded. `configure-vps.py` will add any missing template keys, and the final preflight validates pool/lease relationships.

Do not re-add removed migration variables such as `RUST_DOCUMENT_RUNTIME_ENABLED`, `RUST_GENERATION_ENABLED`, `RUST_DELIVERY_ENABLED`, `RUST_ZATCA_TRANSPORT_ENABLED`, or `RUST_ZATCA_ORCHESTRATION_ENABLED`; the final runtime is Rust-only and preflight rejects obsolete fallback switches.

## Billing settlement — invoice first (production default)

The normal commercial flow is order → immutable invoice → bank transfer or PayPal/card payment → operator verification → product activation. A customer action never marks its own invoice paid and never activates an entitlement. Configure:

```env
BILLING_PROVIDER_DEFAULT=invoice
BILLING_INVOICE_PAYMENT_METHODS=bank-transfer
BILLING_BANK_TRANSFER_INSTRUCTIONS=Transfer to BANK / IBAN and use the invoice number as the reference.
BILLING_PAYPAL_API_BASE_URL=https://api-m.paypal.com
BILLING_PAYPAL_CLIENT_ID=<live REST app client ID>
BILLING_PAYPAL_CLIENT_SECRET=<live REST app secret>
BILLING_PAYPAL_STATE_SECRET=<independent random secret, at least 32 characters>
BILLING_PAYPAL_EXPECT_LIVE=true

Keep the PayPal credential values blank while verifying the rest of the platform. After installing the live REST app credentials, change `BILLING_INVOICE_PAYMENT_METHODS` to `bank-transfer,paypal`; preflight will then require and validate the PayPal settings.
BILLING_INVOICE_DUE_DAYS=7
```

The bank instructions and PayPal URL are customer-visible. Do not put bank login credentials, PayPal API secrets, or card data in these values. A platform superuser confirms a payment only after checking the bank/PayPal transaction evidence; the confirmation records an immutable payment against the invoice and applies the retained order in one transaction.

After independently verifying the incoming payment, confirm it with:

```bash
docker compose --env-file .env.production -f docker-compose.vps.yml exec web python manage.py billing_confirm_invoice_payment CHECKOUT_UUID --method bank-transfer --reference BANK_REFERENCE --reason "Matched bank transaction to invoice" --actor-email ADMIN_EMAIL
```

Use `--method paypal` for a verified PayPal transaction. A reused payment reference is rejected.

`PAYROLL_PRODUCTION_AUTHORITY=true` is a separate final-release control and remains required when promoting the complete production image; it is unrelated to the Billing provider.

## Optional direct card provider — Moyasar (Upgrade 95)

The direct Moyasar adapter remains available when a deployment deliberately selects `BILLING_PROVIDER_DEFAULT=moyasar`. The backend never receives or stores PAN/CVC: checkout uses Moyasar's browser-side payment form, and payment-method setup sends tokenization fields from the browser directly to the Moyasar token API. Only provider payment/token references, masked card metadata, immutable normalized events and financial evidence enter Docgen.

Configure the live account manually on the VPS:

```env
BILLING_PROVIDER_DEFAULT=moyasar
BILLING_MOYASAR_API_BASE_URL=https://api.moyasar.com/v1
BILLING_MOYASAR_PUBLISHABLE_KEY=
BILLING_MOYASAR_SECRET_KEY=
BILLING_MOYASAR_WEBHOOK_SECRET=
BILLING_MOYASAR_EXPECT_LIVE=true
BILLING_MOYASAR_TIMEOUT_SECONDS=15
BILLING_MOYASAR_FORM_JS_URL=https://cdn.moyasar.com/mpf/1.15.0/moyasar.js
BILLING_MOYASAR_FORM_CSS_URL=https://cdn.moyasar.com/mpf/1.15.0/moyasar.css
BILLING_PAYMENT_CHECKOUT_TTL_MINUTES=30
BILLING_PAYMENT_PENDING_HOURS=6
BILLING_PAYMENT_PAST_DUE_HOURS=24
BILLING_PAYMENT_GRACE_DAYS=7
```

Register the production webhook URL as:

`https://APP_DOMAIN/api/v1/billing/payment-billing/provider/moyasar/webhook/`

The webhook receiver compares Moyasar's body `secret_token` in constant time, rejects live/test-mode mismatch, removes the secret before retention, records SHA-256 evidence and returns HTTP 202 before applying commercial effects. The one-minute Billing maintenance worker processes retained events, automatic token renewals and pending refund reconciliation. Renewal charge retries reuse one deterministic provider `given_id` per subscription period.

Checkout and payment-method handoffs are signed and short-lived. The return endpoints always re-fetch the payment/token with the secret API key and verify Billing account, checkout, amount, currency and metadata before retaining an event. User-controlled `return_url` parameters are never trusted.

Moyasar live keys and webhook secret are deployment secrets: do not commit them. `scripts/vps_preflight.py` requires them only when `BILLING_PROVIDER_DEFAULT=moyasar`.

The older normalized gateway variables remain supported for compatibility/testing and are not required by invoice mode:

```env
BILLING_PROVIDER_WEBHOOK_SECRETS_JSON={}
BILLING_PROVIDER_CHECKOUT_URLS_JSON={}
BILLING_PROVIDER_PAYMENT_METHOD_URLS_JSON={}
BILLING_PROVIDER_WEBHOOK_TOLERANCE_SECONDS=300
BILLING_PROVIDER_WEBHOOK_MAX_ATTEMPTS=8
BILLING_PROVIDER_WEBHOOK_RETRY_BASE_SECONDS=60
```

### Alternate normalized-gateway compatibility

The retained provider-neutral compatibility receiver still supports non-Moyasar test/alternate gateways. Those gateways sign the exact raw body with HMAC-SHA256 and send `X-Billing-Timestamp` plus `X-Billing-Signature: sha256=<hex>`. This compatibility contract does not replace invoice-first settlement or the optional U95 Moyasar `secret_token` verifier.
