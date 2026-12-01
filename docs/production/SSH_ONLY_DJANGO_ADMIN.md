# CS Notes Django admin over SSH

The public `docs.crescentsphere.com/admin/` route returns 404. The VPS publishes
the separate Django admin listener on `127.0.0.1:18084` only. The Notes customer
app and its business administration screens continue to use the public site.

The existing VPS `.env.production` needs the localhost CSRF origin before the
new frontend and web containers are promoted:

```bash
cd /srv/apps/cs-fatoora/current
python3 scripts/enable-ssh-admin-tunnel.py .env.production
docker compose --env-file .env.production -f docker-compose.vps.yml config --quiet
sudo ss -lntp '( sport = :18084 )'
docker compose --env-file .env.production -f docker-compose.vps.yml run --rm --no-deps \
  -v ./frontend/fatoora/nginx.vps.conf:/etc/nginx/conf.d/default.conf:ro \
  --entrypoint nginx frontend -t
```

The `ss` check should show no listener before deployment. The one-off container
tests the new Nginx configuration on the existing private Docker networks
without publishing an admin port. Deploy through the
normal reviewed release flow so the frontend image is rebuilt from this source.
Do not edit only the running container. After deployment, the frontend service
should publish `127.0.0.1:18084->8082/tcp` and the web service should have
`DOCGEN_SSH_ADMIN_ENABLED=true`.

From Windows PowerShell:

```powershell
ssh -N -L 127.0.0.1:18084:127.0.0.1:18084 deploy@YOUR_VPS_PUBLIC_IP
```

With that window open, use Chrome or Firefox to visit
`http://localhost:18084/admin/` and sign in with a Django staff account.
Secure cookies work on localhost in these browsers. The local HTTP connection
and the VPS loopback connection stay on their respective machines; SSH encrypts
the traffic between them.

Check from the VPS after deployment:

```bash
curl --noproxy '*' -sS -o /dev/null -w 'private admin: %{http_code}\n' http://127.0.0.1:18084/admin/login/
curl --noproxy '*' -sS -o /dev/null -w 'public admin: %{http_code}\n' https://docs.crescentsphere.com/admin/login/
```

Expected: private admin `200`, public admin `404`. The normal Notes application
and readiness endpoint must still load. No public admin DNS record or firewall
port is needed.
