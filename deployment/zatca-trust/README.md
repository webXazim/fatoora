Provision official CA material here for each configured environment:

```
sandbox/roots.pem       sandbox/issuers.pem
simulation/roots.pem    simulation/issuers.pem
production/roots.pem    production/issuers.pem
```

Obtain the roots, complete issuer chain and CRL distribution URLs through ZATCA's official CA channels. Independently verify the root fingerprint, then set the SHA-256 of each environment's exact `roots.pem` bundle in `.env.production`. Production and test root pins must differ. Do not copy an SDK sample certificate into this trust store. No private keys belong here.

The signing worker mounts this directory read-only. Run `scripts/refresh-zatca-trust.sh simulation` (and separately `production` when provisioned). The worker authenticates downloaded CRLs, rejects stale/future/expired lists and atomically updates the cache under private media. Before each stamp it checks the complete certificate path, every issuer's revocation status, taxpayer VAT identity, secp256k1 key match and current validity. Missing issuer CRLs block stamping.

Install the environment-specific daily systemd timer from `deployment/systemd/` on the deployment host. Monitor failed refresh jobs. A failed refresh retains the last authenticated cache; issuance stops when its earliest `nextUpdate`, seven-day maximum age or certificate expiry is reached. Refresh immediately after a CA/issuer rollover. Never disable the signing gate to bypass a deployment error.
