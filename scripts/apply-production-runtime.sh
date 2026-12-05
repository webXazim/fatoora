#!/usr/bin/env bash
set -euo pipefail

# Internal runtime application stage. Normal production deployments MUST enter
# through scripts/deploy-production.sh, which builds, gates and promotes the
# current Git release before calling this script. Rollback/final-cutover may
# call this stage only after they intentionally prepared :production tags.

root="$(cd "$(dirname "$0")/.." && pwd)"
cd "$root"

env_file=".env.production"
[[ -f "$env_file" ]] || { echo "Missing $env_file." >&2; exit 1; }
expected_commit="${1:-}"
expected_env_sha="${2:-}"
if [[ -n "$expected_commit" ]]; then
  [[ "$expected_commit" =~ ^[0-9a-fA-F]{7,40}$ ]] || { echo "Invalid expected release commit: $expected_commit" >&2; exit 2; }
fi
if [[ -n "$expected_env_sha" ]]; then
  actual_env_sha="$(sha256sum "$env_file" | awk '{print $1}')"
  [[ "$actual_env_sha" == "$expected_env_sha" ]] || {
    echo ".env.production changed after the release gate; refusing a split-brain deployment." >&2
    exit 1
  }
fi

python3 scripts/configure-vps.py --env-file "$env_file" --check-auth
compose=(docker compose --env-file "$env_file" -f docker-compose.vps.yml)
"${compose[@]}" config -q

# When a release commit is supplied, prove that promotion really happened
# before migrations or service recreation. This blocks the stale :production
# tag failure mode that previously allowed a fresh container to serve old code.
if [[ -n "$expected_commit" ]]; then
  python3 - "$expected_commit" <<'PY_RELEASE'
import json
import subprocess
import sys
commit=sys.argv[1]
for name in ("backend", "frontend", "rust-runtime", "rust-zatca"):
    release=f"cs-fatoora-{name}:release-{commit}"
    production=f"cs-fatoora-{name}:production"
    rid=json.loads(subprocess.check_output(["docker","image","inspect",release], text=True))[0]["Id"]
    pid=json.loads(subprocess.check_output(["docker","image","inspect",production], text=True))[0]["Id"]
    if rid != pid:
        raise SystemExit(f"Refusing runtime deployment: {production} is not validated {release}")
PY_RELEASE
fi

python3 scripts/vps_preflight.py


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

is_true() {
  case "${1,,}" in 1|true|yes|on) return 0 ;; *) return 1 ;; esac
}

domain="$(read_env APP_DOMAIN)"
phase2_enabled=0
if is_true "$(read_env ZATCA_PHASE2_ENABLED)"; then phase2_enabled=1; fi
preview=0
if is_true "$(read_env FATOORA_PREVIEW_MODE)"; then preview=1; fi

# POSTGRES_DB / POSTGRES_USER are persistent identity settings for an existing
# postgres_data volume. They cannot be migrated safely by an ordinary deploy.
# DB_PASSWORD is different: deploy-production.sh owns a controlled in-place
# credential rotation so ordinary .env.production password changes still remain
# single-command deployments.
db_container="$("${compose[@]}" ps -a -q db 2>/dev/null || true)"
new_db_name="$(read_env DB_NAME)"
new_db_user="$(read_env DB_USER)"
new_db_password="$(read_env DB_PASSWORD)"
old_db_name=""
old_db_user=""
old_db_password=""
db_password_change=0

verify_db_password() {
  local container="$1" db_name="$2" db_user="$3" password="$4"
  PGPASSWORD="$password" docker exec --user postgres \
    --env PGPASSWORD "$container" \
    psql --no-psqlrc --host 127.0.0.1 --username "$db_user" --dbname "$db_name" \
    --tuples-only --no-align --command 'select 1' 2>/dev/null | grep -qx '1'
}

verify_local_db_admin() {
  local container="$1" db_name="$2" db_user="$3"
  docker exec --user postgres "$container" \
    psql --no-psqlrc --username "$db_user" --dbname "$db_name" \
    --tuples-only --no-align --command 'select 1' 2>/dev/null | grep -qx '1'
}

rotate_db_password() {
  local container="$1" db_name="$2" db_user="$3" password="$4"
  DOCGEN_NEW_DB_PASSWORD="$password" docker exec -i --user postgres \
    --env DOCGEN_NEW_DB_PASSWORD "$container" \
    psql --no-psqlrc --set ON_ERROR_STOP=1 --username "$db_user" --dbname "$db_name" <<'SQL_ROTATE'
\getenv new_password DOCGEN_NEW_DB_PASSWORD
SELECT format('ALTER ROLE %I PASSWORD %L', current_user, :'new_password') \gexec
SQL_ROTATE
}

wait_for_db_container() {
  local container="$1"
  for _ in $(seq 1 30); do
    status="$(docker inspect -f '{{.State.Status}}' "$container" 2>/dev/null || true)"
    health="$(docker inspect -f '{{if .State.Health}}{{.State.Health.Status}}{{else}}none{{end}}' "$container" 2>/dev/null || true)"
    if [[ "$status" == "running" && ( "$health" == "healthy" || "$health" == "none" ) ]]; then
      return 0
    fi
    sleep 2
  done
  echo "Existing PostgreSQL container did not become ready for credential reconciliation." >&2
  return 1
}

if [[ -n "$db_container" ]]; then
  mapfile -t old_db_identity < <(docker inspect "$db_container" --format '{{range .Config.Env}}{{println .}}{{end}}' | python3 -c '
import sys
wanted={"POSTGRES_DB":"", "POSTGRES_USER":"", "POSTGRES_PASSWORD":""}
for raw in sys.stdin:
    line=raw.rstrip("\\n")
    if "=" not in line: continue
    k,v=line.split("=",1)
    if k in wanted: wanted[k]=v
print(wanted["POSTGRES_DB"])
print(wanted["POSTGRES_USER"])
print(wanted["POSTGRES_PASSWORD"])
')
  old_db_name="${old_db_identity[0]:-}"
  old_db_user="${old_db_identity[1]:-}"
  old_db_password="${old_db_identity[2]:-}"
  if [[ -n "$old_db_name" && "$old_db_name" != "$new_db_name" ]]; then
    echo "DB_NAME changed for an existing PostgreSQL volume. Use a controlled database migration; ordinary deploy is blocked." >&2
    exit 1
  fi
  if [[ -n "$old_db_user" && "$old_db_user" != "$new_db_user" ]]; then
    echo "DB_USER changed for an existing PostgreSQL volume. Use a controlled database-role migration; ordinary deploy is blocked." >&2
    exit 1
  fi
  if [[ -n "$old_db_password" && "$old_db_password" != "$new_db_password" ]]; then
    db_password_change=1
    if [[ "${DOCGEN_RUNTIME_VALIDATE_ONLY:-0}" == "1" ]]; then
      echo "DB_PASSWORD change detected; deploy-production.sh will rotate the existing PostgreSQL role automatically after the release backup."
    fi
  fi
fi

if [[ "${DOCGEN_RUNTIME_VALIDATE_ONLY:-0}" == "1" ]]; then
  echo "Production runtime environment/stateful compatibility check passed."
  exit 0
fi

# A stopped existing DB is started with its current container configuration so
# we can back it up and reconcile credentials before Compose applies new env.
if [[ -n "$db_container" ]] && [[ "$(docker inspect -f '{{.State.Running}}' "$db_container" 2>/dev/null || true)" != "true" ]]; then
  echo "Starting existing PostgreSQL container for pre-deployment backup/credential reconciliation..."
  docker start "$db_container" >/dev/null
  wait_for_db_container "$db_container"
fi

if "${compose[@]}" ps --status running --services 2>/dev/null | grep -qx db; then
  if [[ "$preview" -eq 1 ]]; then
    if [[ "$db_password_change" -eq 1 ]]; then
      echo "Configure production backups before rotating the database password." >&2
      exit 1
    fi
    echo "Preview mode is running without encrypted pre-deployment backups. Use test data only."
  else
    echo "Creating encrypted pre-deployment backup..."
    bash scripts/vps-backup.sh
  fi
fi

password_rotation_performed=0
password_rotation_committed=0
old_password_verified=0
rollback_rotated_password() {
  rc=$?
  trap - ERR
  set +e
  if [[ "$rc" -ne 0 && "$password_rotation_performed" -eq 1 && "$password_rotation_committed" -eq 0 && "$old_password_verified" -eq 1 ]]; then
    echo "Deployment failed before application recreation; restoring the previous PostgreSQL role password..." >&2
    if rotate_db_password "$db_container" "$new_db_name" "$new_db_user" "$old_db_password" && verify_db_password "$db_container" "$new_db_name" "$new_db_user" "$old_db_password"; then
      echo "Previous PostgreSQL role password restored." >&2
    else
      echo "WARNING: automatic PostgreSQL password rollback failed; manual recovery is required." >&2
    fi
  fi
  exit "$rc"
}
trap rollback_rotated_password ERR

if [[ -n "$db_container" ]]; then
  if verify_db_password "$db_container" "$new_db_name" "$new_db_user" "$new_db_password"; then
    if [[ "$db_password_change" -eq 1 ]]; then
      echo "PostgreSQL role already accepts the new DB_PASSWORD; no rotation is necessary."
    fi
  else
    verify_local_db_admin "$db_container" "$new_db_name" "$new_db_user" || {
      echo "Cannot obtain local PostgreSQL administrator access required for automatic DB_PASSWORD reconciliation." >&2
      exit 1
    }
    if [[ -n "$old_db_password" ]] && verify_db_password "$db_container" "$new_db_name" "$new_db_user" "$old_db_password"; then
      old_password_verified=1
    fi
    if [[ "$db_password_change" -eq 1 ]]; then
      echo "Rotating PostgreSQL role password to match .env.production..."
    else
      echo "PostgreSQL credential drift detected; reconciling the role password with .env.production..."
    fi
    rotate_db_password "$db_container" "$new_db_name" "$new_db_user" "$new_db_password"
    password_rotation_performed=1
    verify_db_password "$db_container" "$new_db_name" "$new_db_user" "$new_db_password" || {
      echo "PostgreSQL password reconciliation completed but TCP verification with the desired password failed." >&2
      false
    }
    echo "PostgreSQL role password reconciliation verified."
  fi
fi

echo "Refreshing infrastructure images..."
"${compose[@]}" pull db nats cloudflared

echo "Starting PostgreSQL and JetStream..."
"${compose[@]}" up -d db nats

echo "Running Django control-plane checks and migrations..."
"${compose[@]}" run --rm --no-deps web python manage.py check --deploy
"${compose[@]}" run --rm --no-deps web python manage.py migrate --noinput
echo "Running CS Fatoora document-output integrity gate after migrations..."
"${compose[@]}" run --rm --no-deps web python manage.py audit_document_output_integrity --strict --issue-limit 100
"${compose[@]}" run --rm --no-deps web python manage.py check_zatca_external_integrations_schema
if [[ "$phase2_enabled" -eq 1 ]]; then
  previous_preview="$(python3 -c 'import json; from pathlib import Path; p = Path("releases/deploy-state-latest.json"); print("yes" if p.is_file() and json.loads(p.read_text()).get("preview") is True else "no")')"
  if [[ "$preview" -eq 1 || "$previous_preview" == yes ]]; then
    "${compose[@]}" run --rm --no-deps web python manage.py prepare_zatca_runtime
  fi
  "${compose[@]}" run --rm --no-deps web python manage.py check_rust_zatca_transport_readiness --strict
  "${compose[@]}" run --rm --no-deps web python manage.py check_rust_zatca_orchestration_readiness --strict
fi

# Existing volumes predate letterhead upload and may contain root/Django-owned
# 0755 directories. Repair only document roots and the private letterhead tree.
# Normal services remain non-root; private ZATCA secrets are never touched.
echo "Preparing private document storage and checking upload/renderer access..."
"${compose[@]}" run --rm --no-deps \
  --user 0:0 --cap-add CHOWN --cap-add FOWNER --cap-add FSETID --cap-add DAC_OVERRIDE \
  web python scripts/prepare-document-media.py
for service in rust-api rust-worker-renderer; do
  "${compose[@]}" run --rm --no-deps "$service" \
    /usr/local/bin/docgen-runtime-api probe-letterhead-storage
done

echo "Running complete Rust API runtime/database readiness gate before application activation..."
"${compose[@]}" run --rm --no-deps rust-api \
  /usr/local/bin/docgen-runtime-api probe-runtime-readiness

# Named volumes retain ownership from older images. Repair the non-sensitive
# static volume before collectstatic so the unprivileged Django UID can replace
# stale files after an upgrade. The normal web service remains rootless and
# capability-free; this narrowly scoped one-shot container gets CHOWN only.
"${compose[@]}" run --rm --no-deps \
  --user 0:0 --cap-add CHOWN \
  --entrypoint /bin/chown \
  web -R 1000:1000 /app/staticfiles
"${compose[@]}" run --rm --no-deps web python manage.py collectstatic --noinput

if [[ "$phase2_enabled" -eq 0 ]]; then
  "${compose[@]}" stop rust-worker-zatca rust-worker-zatca-orchestrator >/dev/null 2>&1 || true
  "${compose[@]}" rm -f rust-worker-zatca rust-worker-zatca-orchestrator >/dev/null 2>&1 || true
fi

application_services=(
  web
  account-email-worker
  rust-api
  rust-dispatcher
  rust-worker
  rust-worker-delivery
  rust-worker-renderer
  frontend
)
if [[ "$phase2_enabled" -eq 1 ]]; then
  application_services+=(rust-worker-zatca rust-worker-zatca-orchestrator)
fi

echo "Starting Rust runtime and Django control plane..."
password_rotation_committed=1
"${compose[@]}" up -d --force-recreate "${application_services[@]}"

for service in rust-api rust-worker-renderer; do
  "${compose[@]}" exec -T "$service" /usr/local/bin/docgen-runtime-api probe-letterhead-storage
done

"${compose[@]}" up -d --force-recreate cloudflared
"${compose[@]}" exec -T frontend nginx -t

verify_running_image() {
  local service="$1" expected_tag="$2" cid running_id expected_id
  cid="$("${compose[@]}" ps -q "$service")"
  [[ -n "$cid" ]] || { echo "Expected running service is missing: $service" >&2; return 1; }
  running_id="$(docker inspect -f '{{.Image}}' "$cid")"
  expected_id="$(docker image inspect -f '{{.Id}}' "$expected_tag")"
  [[ "$running_id" == "$expected_id" ]] || {
    echo "Stale image detected for $service: running=$running_id expected=$expected_id ($expected_tag)" >&2
    return 1
  }
}

verify_running_image web cs-fatoora-backend:production
verify_running_image account-email-worker cs-fatoora-backend:production
verify_running_image frontend cs-fatoora-frontend:production
for service in rust-api rust-dispatcher rust-worker rust-worker-delivery rust-worker-renderer; do
  verify_running_image "$service" cs-fatoora-rust-runtime:production
done
if [[ "$phase2_enabled" -eq 1 ]]; then
  verify_running_image rust-worker-zatca cs-fatoora-rust-runtime:production
  verify_running_image rust-worker-zatca-orchestrator cs-fatoora-rust-zatca:production
fi

for _ in $(seq 1 30); do
  control_ok=0; auth_email_ok=0; rust_ok=0; dispatcher_ok=0; general_ok=0; delivery_ok=0; renderer_ok=0
  zatca_transport_ok=1; zatca_orchestrator_ok=1

  if "${compose[@]}" exec -T web python - <<'PY' >/dev/null 2>&1
import os, urllib.request
host=os.environ['ALLOWED_HOSTS'].split(',')[0].strip()
request=urllib.request.Request('http://127.0.0.1:8000/_control/healthz/', headers={'Host':host,'X-Forwarded-Proto':'https'})
assert urllib.request.urlopen(request, timeout=5).status == 200
PY
  then control_ok=1; fi
  if "${compose[@]}" exec -T account-email-worker python manage.py deliver_account_codes --check >/dev/null 2>&1; then auth_email_ok=1; fi

  if "${compose[@]}" exec -T frontend wget -q -O - --header="Host: ${domain}" http://127.0.0.1:8080/readyz | grep -q '"status":"ok"'; then rust_ok=1; fi
  if "${compose[@]}" exec -T rust-dispatcher /usr/local/bin/docgen-runtime-dispatcher probe-ready >/dev/null 2>&1; then dispatcher_ok=1; fi
  if "${compose[@]}" exec -T rust-worker /usr/local/bin/docgen-runtime-worker probe-ready >/dev/null 2>&1; then general_ok=1; fi
  if "${compose[@]}" exec -T rust-worker-delivery /usr/local/bin/docgen-runtime-worker probe-ready >/dev/null 2>&1; then delivery_ok=1; fi
  if "${compose[@]}" exec -T rust-worker-renderer /usr/local/bin/docgen-runtime-worker probe-ready >/dev/null 2>&1; then renderer_ok=1; fi

  if [[ "$phase2_enabled" -eq 1 ]]; then
    zatca_transport_ok=0; zatca_orchestrator_ok=0
    if "${compose[@]}" exec -T rust-worker-zatca /usr/local/bin/docgen-runtime-worker probe-ready >/dev/null 2>&1; then zatca_transport_ok=1; fi
    if "${compose[@]}" exec -T rust-worker-zatca-orchestrator /usr/local/bin/docgen-runtime-worker probe-ready >/dev/null 2>&1; then zatca_orchestrator_ok=1; fi
  fi

  if [[ "$control_ok" -eq 1 && "$auth_email_ok" -eq 1 && "$rust_ok" -eq 1 && "$dispatcher_ok" -eq 1 && "$general_ok" -eq 1 && "$delivery_ok" -eq 1 && "$renderer_ok" -eq 1 && "$zatca_transport_ok" -eq 1 && "$zatca_orchestrator_ok" -eq 1 ]]; then
    mkdir -p releases
    health_report="releases/deploy-health-$(date -u +%Y%m%dT%H%M%SZ).json"
    if ! python3 scripts/production-health-audit.py --output "$health_report"; then
      echo "Runtime probes passed but the deep production health audit failed: $health_report" >&2
      "${compose[@]}" ps >&2
      exit 1
    fi
    python3 - "$domain" <<'PY_PUBLIC'
import json, sys, time, urllib.request
host=sys.argv[1]
local_req=urllib.request.Request("http://127.0.0.1:8088/readyz", headers={"Host":host})
try:
    local=urllib.request.build_opener(urllib.request.ProxyHandler({}))
    with local.open(local_req, timeout=8) as res:
        if res.status != 200 or json.load(res).get("status") != "ok":
            raise ValueError("unexpected readiness response")
except (OSError, ValueError) as exc:
    raise SystemExit(f"Cloudflare origin readiness failed on localhost:8088: {exc}") from exc
print("Cloudflare origin readiness passed on localhost:8088")
url=f"https://{host}/readyz?deploy={int(time.time())}"
last=None
for _ in range(12):
    try:
        # Cloudflare's bot protection correctly rejects Python's default
        # ``Python-urllib/*`` user agent. Identify this trusted deployment probe
        # explicitly without weakening the public edge policy.
        req=urllib.request.Request(url, headers={
            "Accept":"application/json",
            "Cache-Control":"no-cache",
            "Pragma":"no-cache",
            "User-Agent":"Docgen-Production-Readiness/1.0",
        })
        with urllib.request.urlopen(req, timeout=8) as res:
            body=res.read(4096).decode("utf-8", "replace")
            try:
                payload=json.loads(body)
            except json.JSONDecodeError:
                payload={}
            if res.status == 200 and payload.get("status") == "ok":
                print(f"Public HTTPS readiness passed: {url}")
                break
    except Exception as exc:
        last=exc
    time.sleep(5)
else:
    raise SystemExit(f"Public HTTPS readiness failed for {host}: {last}. Check the Cloudflare route points to http://localhost:8088 and uses the tunnel token in .env.")
PY_PUBLIC
    "${compose[@]}" ps
    deployment_env_sha="$(sha256sum "$env_file" | awk '{print $1}')"
    python3 - "${expected_commit:-runtime-only}" "$deployment_env_sha" "$health_report" "$preview" <<'PY_STATE'
import datetime as dt
import json
import subprocess
import sys
from pathlib import Path
commit, env_sha, health_report, preview = sys.argv[1:]
images={}
for name in ("backend", "frontend", "rust-runtime", "rust-zatca"):
    tag=f"cs-fatoora-{name}:production"
    payload=json.loads(subprocess.check_output(["docker","image","inspect",tag], text=True))[0]
    images[name]={"tag":tag,"id":payload.get("Id", ""),"created":payload.get("Created", "")}
data={
    "schema_version":1,
    "release_commit":commit,
    "environment_sha256":env_sha,
    "health_report":health_report,
    "preview":preview == "1",
    "completed_at_utc":dt.datetime.now(dt.timezone.utc).isoformat(),
    "production_images":images,
}
Path("releases/deploy-state-latest.json").write_text(json.dumps(data, indent=2)+"\n", encoding="utf-8")
PY_STATE
    echo "Deployment completed for https://${domain}"
    echo "Release: ${expected_commit:-runtime-only}"
    echo "Environment fingerprint: ${deployment_env_sha}"
    echo "Health audit: ${health_report}"
    trap - ERR
    exit 0
  fi
  sleep 2
done

echo "Docgen did not become healthy within 60 seconds." >&2
"${compose[@]}" ps >&2
log_services=(web account-email-worker rust-api rust-dispatcher rust-worker rust-worker-delivery rust-worker-renderer nats frontend cloudflared)
if [[ "$phase2_enabled" -eq 1 ]]; then log_services+=(rust-worker-zatca rust-worker-zatca-orchestrator); fi
"${compose[@]}" logs --tail=100 "${log_services[@]}" >&2
exit 1
