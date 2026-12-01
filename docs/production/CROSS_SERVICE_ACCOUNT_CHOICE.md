# CrescentSphere account choice

## User promise

At each service, a person can create a separate account or continue with an
existing account from another CrescentSphere service. Continuing creates a
local account for the destination service on first use; it does not copy a
password. A person with an existing local destination account signs in to it
once to link the two identities. The choice is explicit on login and signup.

## Current implementation

| Destination | CS Connect source | CS Fatoora source | CS Mail source | CS Mailer source |
| --- | --- | --- | --- | --- |
| CS Connect | Local account | OAuth federation | OAuth federation | OAuth federation |
| CS Fatoora | OAuth federation | Local account | Through Connect | Through Connect |
| CS Mail | OAuth federation | Through Connect | Local account | Through Connect |
| CS Mailer | OAuth federation | Through Connect | Through Connect | Local account |

CS Fatoora and CS Connect already exchange an authorization code with PKCE,
retrieve a verified user profile, and bind the provider's stable subject to a
local identity. A matching email alone never links existing accounts.

CS Mail and CS Mailer now implement both the OAuth provider and consumer
flows. Production still requires matching confidential-client credentials,
the new migrations, and deployment. MFA-enabled Mail and Mailer destination
accounts currently require local sign-in.

## Repair a retired hostname

Run `python3 scripts/configure-federation.py --repair-urls` in each of the
Docs and Connect repositories, then recreate their web containers using
their production Compose files. This repairs canonical URLs while preserving
client IDs, secrets, signing keys and enabled state. A disabled Connect
provider still needs complete credential setup before it can be enabled.

## Completion requirements

1. Choose a common federation authority and a stable account identifier that
   does not change when a user edits their email. Existing service accounts
   must be able to authenticate to that authority without creating a second
   password account manually.
2. Add an authorization-code flow with PKCE and a short-lived, single-use
   callback state for CS Mail and CS Mailer. Validate the issuer, audience,
   client, redirect URI, verified email and provider subject server-side.
3. Link an existing destination account only after the user authenticates to
   that destination. Never infer ownership solely from equal email addresses.
4. Preserve product authorization separately: federation can establish an
   identity, but it must not grant a mailbox, business membership, sending
   privilege, support-agent role, or paid entitlement.
5. Register clients and callback URLs for each production origin. Store client
   secrets only in private environment files, then test first-use provision,
   returning sign-in, existing-account linking, sign-out and denied-account
   cases across all four products.

Run `python3 scripts/check-cross-login-production.py` for the existing
Docs/Connect public readiness check. It does not prove an interactive user
can complete the flow; use two browser sessions for that final check.
