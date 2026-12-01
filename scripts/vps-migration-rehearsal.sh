#!/usr/bin/env bash
set -euo pipefail

root="$(cd "$(dirname "$0")/.." && pwd)"
cd "$root"
backend_image="${1:-cs-fatoora-backend:production}"
env_file=.env.production
[[ -f "$env_file" ]] || { echo "Missing ${env_file}." >&2; exit 1; }
command -v docker >/dev/null 2>&1 || { echo "Docker is required." >&2; exit 1; }
docker image inspect "$backend_image" >/dev/null 2>&1 || { echo "Candidate backend image is missing: $backend_image" >&2; exit 1; }

compose=(docker compose --env-file "$env_file" -f docker-compose.vps.yml)
read_env(){ python3 - "$env_file" "$1" <<'PY'
from pathlib import Path
import sys
key=sys.argv[2]
for raw in Path(sys.argv[1]).read_text(encoding='utf-8').splitlines():
    line=raw.strip()
    if line and not line.startswith('#') and '=' in line:
        k,v=line.split('=',1)
        if k.strip()==key:
            print(v.strip().strip('"').strip("'")); break
PY
}
source_db="$(read_env DB_NAME)"
source_user="$(read_env DB_USER)"
[[ -n "$source_db" && -n "$source_user" ]] || { echo "DB_NAME/DB_USER are required." >&2; exit 1; }

tmp="$(mktemp -d)"
chmod 700 "$tmp"
stamp="$(date -u +%Y%m%dT%H%M%SZ)"
suffix="${stamp//[^0-9A-Za-z]/}_$$"
network="docgen-migration-rehearsal-${suffix,,}"
pg_name="docgen-migration-pg-${suffix,,}"
rehearsal_db="docgen_rehearsal"
rehearsal_user="docgen_rehearsal"
rehearsal_password="$(python3 - <<'PY'
import secrets
print(secrets.token_urlsafe(32))
PY
)"
cleanup(){
  docker rm -f "$pg_name" >/dev/null 2>&1 || true
  docker network rm "$network" >/dev/null 2>&1 || true
  rm -rf "$tmp"
}
trap cleanup EXIT

# Keep the candidate Django environment identical to the VPS web service except
# for the isolated PostgreSQL connection below.  This also preserves the U98
# secret allowlist instead of passing the complete worker environment.
"${compose[@]}" config --format json > "$tmp/compose.json"
python3 - "$tmp/compose.json" "$tmp/web.env" <<'PY'
import json,sys
cfg=json.load(open(sys.argv[1], encoding='utf-8'))
env=(cfg.get('services',{}).get('web',{}).get('environment') or {})
with open(sys.argv[2], 'w', encoding='utf-8') as fh:
    for key,value in sorted(env.items()):
        if value is not None:
            text=str(value).replace('\n','\\n')
            fh.write(f'{key}={text}\n')
PY
chmod 600 "$tmp/web.env"

source_mode="bootstrap-empty"
source_container="$("${compose[@]}" ps -q db 2>/dev/null || true)"
if [[ -n "$source_container" && "$(docker inspect -f '{{.State.Running}}' "$source_container" 2>/dev/null || true)" == "true" ]]; then
  source_mode="production-snapshot"
  echo "Creating a transaction-consistent migration rehearsal snapshot from ${source_db}..."
  "${compose[@]}" exec -T db pg_dump -U "$source_user" -d "$source_db" --format custom --no-owner --no-acl > "$tmp/source.dump"
  test -s "$tmp/source.dump"
  "${compose[@]}" exec -T db pg_restore --list < "$tmp/source.dump" >/dev/null
else
  echo "No running production DB was found; rehearsing candidate migrations against an empty PostgreSQL 16 database."
fi

docker network create "$network" >/dev/null
docker run -d --rm --name "$pg_name" --network "$network" \
  -e POSTGRES_DB="$rehearsal_db" -e POSTGRES_USER="$rehearsal_user" -e POSTGRES_PASSWORD="$rehearsal_password" \
  postgres:16-alpine >/dev/null
for _ in $(seq 1 60); do
  if docker exec "$pg_name" pg_isready -U "$rehearsal_user" -d "$rehearsal_db" >/dev/null 2>&1; then break; fi
  sleep 1
done
docker exec "$pg_name" pg_isready -U "$rehearsal_user" -d "$rehearsal_db" >/dev/null

if [[ "$source_mode" == "production-snapshot" ]]; then
  docker exec -i "$pg_name" pg_restore -U "$rehearsal_user" -d "$rehearsal_db" --no-owner --no-acl --exit-on-error < "$tmp/source.dump"
fi

migration_table_present="$(docker exec "$pg_name" psql -U "$rehearsal_user" -d "$rehearsal_db" -Atc "SELECT to_regclass('public.django_migrations') IS NOT NULL")"
pre_migrations=0
if [[ "$migration_table_present" == "t" ]]; then
  pre_migrations="$(docker exec "$pg_name" psql -U "$rehearsal_user" -d "$rehearsal_db" -Atc "SELECT count(*) FROM django_migrations")"
fi
backend_id="$(docker image inspect -f '{{.Id}}' "$backend_image")"
run_candidate(){
  docker run --rm --network "$network" --env-file "$tmp/web.env" \
    -e DB_HOST="$pg_name" -e DB_PORT=5432 -e DB_NAME="$rehearsal_db" \
    -e DB_USER="$rehearsal_user" -e DB_PASSWORD="$rehearsal_password" \
    --entrypoint python "$backend_image" "$@"
}

echo "Applying candidate migrations in the isolated PostgreSQL container..."
run_candidate manage.py migrate --noinput
run_candidate manage.py migrate --check
run_candidate manage.py makemigrations --check --dry-run
run_candidate manage.py check --deploy
run_candidate manage.py audit_document_output_integrity --strict --issue-limit 100
post_migrations="$(docker exec "$pg_name" psql -U "$rehearsal_user" -d "$rehearsal_db" -Atc "SELECT count(*) FROM django_migrations")"
[[ "$post_migrations" -ge "$pre_migrations" && "$post_migrations" -gt 0 ]] || {
  echo "Migration rehearsal produced an invalid migration history: before=${pre_migrations} after=${post_migrations}" >&2; exit 1;
}

mkdir -p releases
python3 - "releases/migration-rehearsal-latest.json" "$backend_image" "$backend_id" "$source_mode" "$pre_migrations" "$post_migrations" <<'PY'
import datetime as dt,json,sys
from pathlib import Path
out,image,image_id,source_mode,pre,post=sys.argv[1:]
Path(out).write_text(json.dumps({
  'schema_version':1,
  'passed':True,
  'checked_at_utc':dt.datetime.now(dt.timezone.utc).isoformat(),
  'candidate_backend_image':image,
  'candidate_backend_image_id':image_id,
  'source_mode':source_mode,
  'pre_migration_count':int(pre),
  'post_migration_count':int(post),
  'production_database_modified':False,
}, indent=2)+'\n', encoding='utf-8')
PY

echo "Migration rehearsal PASSED: ${source_mode}, migrations ${pre_migrations} -> ${post_migrations}."
echo "Evidence: releases/migration-rehearsal-latest.json"
