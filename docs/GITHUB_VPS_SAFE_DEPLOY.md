# GitHub → VPS safe deployment

This source snapshot is intentionally **source-only**. It does not contain `.git`, live `.env` values, databases, media/uploads, ZATCA/private secrets, backups, build outputs, `node_modules`, Rust `target`, or transfer ZIPs.

## Local Git workflow

1. Back up your current working tree if needed.
2. Extract this package **into a clean clone or your existing Git working tree**, not directly over the live VPS release.
3. Keep your existing `.git/` directory when using an existing clone.
4. Run `bash scripts/github-vps-preflight.sh`.
5. Review `git status` and `git diff` carefully.
6. Commit and push the reviewed source changes.

Do not add a real `.env`, media, databases, generated artifacts, private keys, ZATCA credentials, backups, or `frontend/fatoora.zip` to Git.

## VPS workflow

Use the existing VPS checkout/release process. Preserve VPS-local `.env`, secrets, media/object storage, generated artifacts, PostgreSQL data, and any separately provisioned vendor/runtime assets. Pull the reviewed Git commit, then run your existing build/migration/release gates rather than copying this ZIP directly over the running service.

At minimum verify login, business selection, existing General Documents, Parties, Numbering, draft save/reload, PDF/DOCX generation, attachments, delivery, Reports/Audit, and existing ZATCA behavior before promoting the release.

### Django Admin static assets
The VPS frontend Nginx is also the public reverse proxy. It mounts the shared
`staticfiles` volume read-only and must serve `/static/` from `/app/staticfiles/`.
After deployment verify:

```bash
curl -I https://docs.crescentsphere.com/static/admin/css/base.css
```

Expected: `200` with `content-type: text/css`. If Cloudflare cached an earlier
404, purge that URL or test the origin/frontend container directly first.
