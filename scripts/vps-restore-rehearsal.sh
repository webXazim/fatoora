#!/usr/bin/env bash
set -euo pipefail

root="$(cd "$(dirname "$0")/.." && pwd)"; cd "$root"
archive="${1:-}"; identity="${2:-}"
[[ -f "$archive" && -f "${archive}.sha256" && -f "$identity" ]] || {
  echo "Usage: bash scripts/vps-restore-rehearsal.sh <cs-fatoora-system-*.tar.gz.age> <age-identity-file>" >&2; exit 2;
}
command -v age >/dev/null || { echo "age is required." >&2; exit 1; }
(
  cd "$(dirname "$archive")"; sha256sum -c "$(basename "${archive}.sha256")"
)

env_file=.env.production
compose=(docker compose --env-file "$env_file" -f docker-compose.vps.yml)
read_env(){ python3 - "$env_file" "$1" <<'PY'
from pathlib import Path
import sys
key=sys.argv[2]
for raw in Path(sys.argv[1]).read_text(encoding='utf-8').splitlines():
    line=raw.strip()
    if line and not line.startswith('#') and '=' in line:
        k,v=line.split('=',1)
        if k.strip()==key: print(v.strip().strip('"').strip("'")); break
PY
}
db_user="$(read_env DB_USER)"; db_name="$(read_env DB_NAME)"
[[ -n "$db_user" && -n "$db_name" ]] || { echo "DB settings missing." >&2; exit 1; }

tmp="$(mktemp -d)"; chmod 700 "$tmp"
rehearsal_db="docgen_restore_rehearsal_$(date -u +%Y%m%d%H%M%S)_$$"
cleanup(){
  "${compose[@]}" exec -T db psql -U "$db_user" -d postgres -v ON_ERROR_STOP=1 -c "DROP DATABASE IF EXISTS \"${rehearsal_db}\" WITH (FORCE);" >/dev/null 2>&1 || true
  rm -rf "$tmp"
}
trap cleanup EXIT

age --decrypt --identity "$identity" --output "$tmp/bundle.tar.gz" "$archive"
tar -C "$tmp" -xzf "$tmp/bundle.tar.gz"
(
  cd "$tmp"; sha256sum -c SHA256SUMS
)
test -s "$tmp/postgres.dump"; test -s "$tmp/private-media.tar.gz"
"${compose[@]}" exec -T db pg_restore --list < "$tmp/postgres.dump" >/dev/null

echo "Creating isolated rehearsal database ${rehearsal_db}..."
"${compose[@]}" exec -T db psql -U "$db_user" -d postgres -v ON_ERROR_STOP=1 -c "CREATE DATABASE \"${rehearsal_db}\";" >/dev/null
"${compose[@]}" exec -T db pg_restore -U "$db_user" -d "$rehearsal_db" --no-owner --no-acl --exit-on-error < "$tmp/postgres.dump"

migration_count="$("${compose[@]}" exec -T db psql -U "$db_user" -d "$rehearsal_db" -Atc "SELECT count(*) FROM django_migrations")"
document_count="$("${compose[@]}" exec -T db psql -U "$db_user" -d "$rehearsal_db" -Atc "SELECT count(*) FROM documents_document")"
engine_schema_present="$("${compose[@]}" exec -T db psql -U "$db_user" -d "$rehearsal_db" -Atc "SELECT to_regclass('public.engine_enginejob') IS NOT NULL")"
job_count=0
if [[ "$engine_schema_present" == "t" ]]; then
  job_count="$("${compose[@]}" exec -T db psql -U "$db_user" -d "$rehearsal_db" -Atc "SELECT count(*) FROM engine_enginejob")"
fi
[[ "$migration_count" -gt 0 ]] || { echo "Restored DB has no migration history." >&2; exit 1; }

mkdir -p "$tmp/media-check"; tar -C "$tmp/media-check" -xzf "$tmp/private-media.tar.gz"
media_files="$(find "$tmp/media-check" -type f | wc -l | tr -d ' ')"

# The read-only auditor uses the restored media and backup-time encryption keys,
# on the internal database network only. It never runs a worker or dispatches jobs.
mkdir -p releases
python3 - .env.production "$tmp/environment.env" "$tmp/auditor.env" <<'PYENV'
from pathlib import Path
import sys
def read(path):
    result={}
    for line in Path(path).read_text(encoding='utf-8').splitlines():
        if line.strip() and not line.lstrip().startswith('#') and '=' in line:
            k,v=line.split('=',1); result[k.strip()]=v.strip().strip('"').strip("'")
    return result
current,backup=read(sys.argv[1]),read(sys.argv[2])
values={k:current.get(k,'') for k in ('DB_USER','DB_PASSWORD')}
values.update({k:backup.get(k,'') for k in ('ZATCA_PHASE2_LOCAL_SECRET_ENCRYPTION_KEY','RUST_ZATCA_JOB_SECRET_KEY','RUST_ZATCA_CHECKPOINT_SECRET_KEY')})
values.update(DB_HOST='db',DB_PORT='5432',RUNTIME_MEDIA_ROOT='/restore/media',ZATCA_PHASE2_ARTIFACT_ROOT='/restore/media/zatca/xml')
Path(sys.argv[3]).write_text(''.join(f'{k}={v}\n' for k,v in values.items()),encoding='utf-8')
PYENV
chmod 600 "$tmp/auditor.env"

token_backup=false
audit_mounts=(--tmpfs /run/zatca-private:size=128m,mode=0700,uid=1000,gid=1000,noexec,nosuid,nodev)
if [[ -f "$tmp/signing-module-backup.json" ]]; then
  token_backup=true
  test -s "$tmp/pkcs11-token-store.tar.gz"
  mkdir -p "$tmp/token-check/tokens"
  chmod 700 "$tmp/token-check" "$tmp/token-check/tokens"
  tar -C "$tmp/token-check/tokens" -xzf "$tmp/pkcs11-token-store.tar.gz"
  printf 'directories.tokendir = /restore-token/tokens\nobjectstore.backend = file\nobjectstore.umask = 0077\nlog.level = ERROR\n' > "$tmp/token-check/softhsm2.conf"
  if [[ "$EUID" -eq 0 ]]; then
    chown -R 1000:1000 "$tmp/token-check"
  elif [[ "$EUID" -ne 1000 ]]; then
    echo "Run the restore rehearsal as the service owner (UID 1000) or root." >&2; exit 1
  fi
  pin_file="${ZATCA_RESTORE_PKCS11_PIN_FILE:-$(read_env ZATCA_PKCS11_PIN_HOST_PATH)}"
  pin_file="${pin_file:-./secrets/zatca-pkcs11-pin}"
  [[ -f "$pin_file" ]] || { echo "Provide the backup-time activation file through ZATCA_RESTORE_PKCS11_PIN_FILE." >&2; exit 1; }
  pin_file="$(readlink -f "$pin_file")"
  python3 - "$tmp/signing-module-backup.json" "$tmp/auditor.env" <<'PYTOKEN'
import json,sys
from pathlib import Path
data=json.loads(Path(sys.argv[1]).read_text(encoding='utf-8'))
if data.get('backend')!='pkcs11' or data.get('module')!='softhsm2' or data.get('activation_secret_included') is not False:
    raise SystemExit('Unsupported signing-module backup descriptor.')
label=data.get('token_label','')
if not isinstance(label,str) or not label or any(c in label for c in '\r\n'):
    raise SystemExit('Invalid restored token label.')
with Path(sys.argv[2]).open('a',encoding='utf-8') as out:
    out.write('RUST_ZATCA_SIGNER_BACKEND=pkcs11\nRUST_ZATCA_PRIVATE_WORK_ROOT=/run/zatca-private\nRUST_ZATCA_PKCS11_BRIDGE_ROOT=/app/zatca-pkcs11\n')
    out.write('RUST_ZATCA_PKCS11_LIBRARY=/usr/lib/softhsm/libsofthsm2.so\nRUST_ZATCA_PKCS11_PIN_FILE=/run/secrets/restore_pkcs11_pin\n')
    out.write('SOFTHSM2_CONF=/restore-token/softhsm2.conf\nRUST_ZATCA_PKCS11_TOKEN_LABEL='+label+'\n')
PYTOKEN
  audit_mounts+=(--mount "type=bind,src=$tmp/token-check,dst=/restore-token" --mount "type=bind,src=$pin_file,dst=/run/secrets/restore_pkcs11_pin,readonly")
fi
db_container="$("${compose[@]}" ps -q db)"
data_network="$(docker inspect "$db_container" --format '{{range $name,$network := .NetworkSettings.Networks}}{{$name}}{{end}}')"
auditor_service=rust-api
if [[ "$token_backup" == true ]]; then auditor_service=rust-worker-zatca-orchestrator; fi
auditor_image="${DOCGEN_RESTORE_AUDITOR_IMAGE:-$("${compose[@]}" images -q "$auditor_service")}"
[[ -n "$data_network" && -n "$auditor_image" ]] || { echo "Restore auditor image/internal network unavailable." >&2; exit 1; }
docker run --rm --network "$data_network" --read-only --cap-drop ALL --security-opt no-new-privileges:true \
  --user 1000:1000 "${audit_mounts[@]}" --env-file "$tmp/auditor.env" --mount "type=bind,src=$tmp/media-check/media,dst=/restore/media,readonly" \
  --entrypoint /usr/local/bin/docgen-zatca-restore-audit "$auditor_image" --database "$rehearsal_db" \
  > releases/zatca-restore-audit-latest.json
archive_sha="$(sha256sum "$archive" | awk '{print $1}')"
python3 - "releases/restore-rehearsal-latest.json" "$archive_sha" "$migration_count" "$document_count" "$job_count" "$media_files" "$engine_schema_present" "$token_backup" <<'PY'
import datetime as dt, json, sys
from pathlib import Path
out,sha,migrations,documents,jobs,media,engine_schema,token_backup=sys.argv[1:]
import hashlib
zatca=Path('releases/zatca-restore-audit-latest.json')
qualification=json.loads(zatca.read_text(encoding='utf-8'))
if not qualification.get('passed'): raise SystemExit('ZATCA restored-data qualification failed.')
Path(out).write_text(json.dumps({
  'schema_version':2,'passed':True,'checked_at_utc':dt.datetime.now(dt.timezone.utc).isoformat(),
  'backup_sha256':sha,'migration_count':int(migrations),'document_count':int(documents),
  'engine_schema_present':engine_schema.lower() in {'t','true','1'},
  'engine_job_count':int(jobs),'media_file_count':int(media),
  'zatca_restore_audit':str(zatca),'zatca_restore_audit_sha256':hashlib.sha256(zatca.read_bytes()).hexdigest(),
  'zatca_restore_qualified':True,
  'token_backup_present':token_backup=='true',
  'token_keys_checked':qualification.get('token_keys_checked',0),
}, indent=2)+'\n', encoding='utf-8')
PY
cat <<EOF
Restore rehearsal PASSED.
  source_db: ${db_name}
  rehearsal_db: ${rehearsal_db}
  migrations: ${migration_count}
  documents: ${document_count}
  engine_jobs: ${job_count}
  media_files: ${media_files}
Evidence: releases/restore-rehearsal-latest.json
The rehearsal database will now be dropped; production data was not modified.
EOF
