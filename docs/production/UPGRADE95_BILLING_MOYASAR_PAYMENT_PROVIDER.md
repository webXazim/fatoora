# Upgrade 95 — Billing Moyasar payment-provider authority

## Scope

Upgrade 95 closes the real payment-processor launch gap without creating a second Billing ledger or entitlement store. The existing Billing account/subscription/checkout/payment/refund/credit/event models remain authoritative. `apps/billing/moyasar.py` is an adapter that verifies Moyasar evidence and translates it into the retained provider-neutral event contract.

## Payment-data boundary

- Docgen does **not** accept PAN, CVC/CVV, PIN or track data.
- Paid-change checkout is a signed, expiring internal handoff that renders Moyasar's browser-side form; the provider receives card fields directly.
- Payment-method setup posts tokenization fields browser → `https://api.moyasar.com/v1/tokens`; the server receives only a token id claim, then fetches/validates the token with the secret key after verification.
- Stored method evidence is provider token id, brand, last four and expiry metadata only.
- Return URLs are server-owned; query `return_url` is not trusted.

## Provider verification and idempotency

Moyasar webhooks are verified by constant-time comparison of the body `secret_token` and by exact live/test-mode match. The secret is removed before payload retention. Raw-body and verification digests are retained, then the receiver returns 202; commercial effects are processed asynchronously by the Billing maintenance worker.

Checkout/provider returns never trust browser status. The backend fetches the payment/token with the Moyasar secret key and checks Billing metadata, amount, currency and retained identity before a normalized event can apply. Duplicate provider event IDs are idempotent and conflicting payload reuse remains rejected by the existing immutable event model.

## Recurring renewal

The Billing UI and automatic processor share `renewal_pricing.renewal_quote`; there is no second renewal-price calculation. A due active subscription with a default Moyasar token is charged with `source[type]=token`. The request uses a deterministic UUID `given_id` derived from subscription + current period boundary, making ambiguous retries provider-idempotent. A successful provider payment records immutable payment evidence and only then advances the subscription period. Failures flow through the existing past-due/grace/restriction lifecycle.

## Refunds and credits

Moyasar refund webhooks are cumulative, so Billing computes only the unrecorded delta and ignores already-accounted cumulative values. Successful refund evidence updates the immutable payment/refund records and, when an invoice exists, issues one deterministic Billing credit linked to that refund. The operator `billing_moyasar_refund` command creates pending evidence before the provider request; ambiguous provider outcomes remain pending and are reconciled by GET rather than blindly replaying a refund POST.

## Production gate

Production requires `BILLING_PROVIDER_DEFAULT=moyasar`, publishable key, secret key, webhook secret and live-mode expectation. The VPS preflight fails closed if these are absent. The maintenance timer runs every minute for retained webhooks, renewals, refunds and subscription lifecycle transitions.

Upgrade 95 leaves only Upgrade 96 — Billing → Entitlement → Module authority — in the Billing/Access phase.
