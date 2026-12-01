# Notes and Messenger account federation

The production architecture and rollout instructions are maintained alongside
Messenger in `docs/NOTES_MESSENGER_FEDERATION.md`. The same security invariants
apply here: Notes retains its own auth and data, linking uses immutable provider
subjects rather than email, and the feature stays disabled until both independent
RSA keys and both confidential OAuth clients are configured.

For this Notes stack, use:

```bash
docker compose --env-file .env.production -f docker-compose.yml -f docker-compose.vps.yml exec -T web python manage.py migrate
docker compose --env-file .env.production -f docker-compose.yml -f docker-compose.vps.yml up -d --build web worker frontend
```

The Notes provider client redirect for Messenger is:

```text
https://connect.crescentsphere.com/api/v1/accounts/federation/callback/
```

The Messenger provider client redirect for Notes is:

```text
https://docs.crescentsphere.com/api/v1/auth/federation/callback/
```

Never enable federation before the production settings check passes.
