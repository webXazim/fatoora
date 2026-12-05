#!/usr/bin/env bash
set -euo pipefail

root="$(cd "$(dirname "$0")/.." && pwd)"
cd "$root"

env_file=".env.production"
compose=(docker compose --env-file "$env_file" -f docker-compose.vps.yml)

read_env() {
  python3 - "$env_file" "$1" <<'PY'
from pathlib import Path
import sys
key = sys.argv[2]
for raw in Path(sys.argv[1]).read_text(encoding="utf-8").splitlines():
    line = raw.strip()
    if line and not line.startswith("#") and "=" in line:
        name, value = line.split("=", 1)
        if name.strip() == key:
            print(value.strip().strip('"').strip("'"))
            break
PY
}

command -v age >/dev/null 2>&1 || {
  echo "age is required for encrypted backups: sudo apt install age" >&2
  exit 1
}

recipient="$(read_env BACKUP_AGE_RECIPIENT)"
db_user="$(read_env DB_USER)"
db_name="$(read_env DB_NAME)"
retention_days="$(read_env BACKUP_RETENTION_DAYS)"
retention_days="${retention_days:-14}"
[[ "$retention_days" =~ ^[0-9]+$ ]] && [[ "$retention_days" -ge 1 ]] || { echo "BACKUP_RETENTION_DAYS must be a positive integer." >&2; exit 1; }
[[ "$recipient" == age1* ]] || { echo "Invalid BACKUP_AGE_RECIPIENT." >&2; exit 1; }
[[ -n "$db_user" && -n "$db_name" ]] || { echo "Database backup settings are incomplete." >&2; exit 1; }

mkdir -p backups
chmod 700 backups
stamp="$(date -u +%Y%m%dT%H%M%SZ)"
work="$(mktemp -d "backups/.docgen-${stamp}.XXXXXX")"
bundle="backups/cs-fatoora-system-${stamp}.tar.gz"
encrypted="${bundle}.age"

cleanup() {
  rm -rf -- "$work"
  rm -f -- "$bundle"
}
trap cleanup EXIT

"${compose[@]}" exec -T db pg_dump \
  --username "$db_user" --dbname "$db_name" \
  --format custom --no-owner --no-acl > "$work/postgres.dump"
test -s "$work/postgres.dump"
"${compose[@]}" exec -T db pg_restore --list < "$work/postgres.dump" >/dev/null

"${compose[@]}" exec -T web tar -C /app -czf - media > "$work/private-media.tar.gz"
tar -tzf "$work/private-media.tar.gz" >/dev/null

files=(postgres.dump private-media.tar.gz environment.env cloudflare-tunnel-token)
signer_backend=""
running_phase2="$("${compose[@]}" exec -T web sh -c 'printf "%s" "${ZATCA_PHASE2_ENABLED:-true}"')"
case "${running_phase2,,}" in
  1|true|yes|on)
    signer_backend="$("${compose[@]}" exec -T rust-worker-zatca-orchestrator sh -c 'printf "%s" "${RUST_ZATCA_SIGNER_BACKEND:-legacy}"')"
    ;;
esac
if [[ "$signer_backend" == "pkcs11" ]]; then
  module="$("${compose[@]}" exec -T rust-worker-zatca-orchestrator sh -c 'printf "%s" "$RUST_ZATCA_PKCS11_LIBRARY"')"
  [[ "$module" == */libsofthsm2.so ]] || { echo "Configure a qualified provider-specific backup for this hardware token before publishing a system backup." >&2; exit 1; }
  "${compose[@]}" exec -T rust-worker-zatca-orchestrator tar -C /var/lib/zatca-token -czf - . > "$work/pkcs11-token-store.tar.gz"
  tar -tzf "$work/pkcs11-token-store.tar.gz" >/dev/null
  token_label="$("${compose[@]}" exec -T rust-worker-zatca-orchestrator sh -c 'printf "%s" "$RUST_ZATCA_PKCS11_TOKEN_LABEL"')"
  python3 - "$work/signing-module-backup.json" "$token_label" <<'PYTOKEN'
import json,sys
from pathlib import Path
Path(sys.argv[1]).write_text(json.dumps({'backend':'pkcs11','module':'softhsm2','token_label':sys.argv[2],
    'store_archive':'pkcs11-token-store.tar.gz','activation_secret_included':False},indent=2)+'\n',encoding='utf-8')
PYTOKEN
  files+=(pkcs11-token-store.tar.gz signing-module-backup.json)
fi

install -m 600 .env.production "$work/environment.env"
install -m 600 secrets/cloudflare-tunnel-token "$work/cloudflare-tunnel-token"
(
  cd "$work"
  sha256sum "${files[@]}" > SHA256SUMS
)

tar -C "$work" -czf "$bundle" .
age --recipient "$recipient" --output "$encrypted" "$bundle"
(
  cd backups
  sha256sum "$(basename "$encrypted")" > "$(basename "${encrypted}.sha256")"
)
chmod 600 "$encrypted" "${encrypted}.sha256"

# Retention applies only to Docgen encrypted backup bundles/checksums created by
# this script.  Never delete arbitrary files from the backup directory.
find backups -maxdepth 1 -type f -name 'cs-fatoora-system-*.tar.gz.age' -mtime "+${retention_days}" -print -delete || true
find backups -maxdepth 1 -type f -name 'cs-fatoora-system-*.tar.gz.age.sha256' -mtime "+${retention_days}" -print -delete || true

echo "Encrypted Docgen backup created: $encrypted"
echo "Local encrypted backup retention: ${retention_days} days"
echo "Copy it off this VPS. Recovery requires the offline age private key."
echo "For token-backed signing, retain the backup-time activation PIN separately; it is never included in this archive."
