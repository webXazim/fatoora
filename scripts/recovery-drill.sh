#!/usr/bin/env bash
set -euo pipefail
root="$(cd "$(dirname "$0")/.." && pwd)"; cd "$root"

if [[ "${DOCGEN_RECOVERY_DRILL:-}" != "YES_I_AM_USING_STAGING" && "${DOCGEN_RECOVERY_DRILL_ALLOW_PRODUCTION:-}" != "I_ACCEPT_PRODUCTION_DISRUPTION" ]]; then
  echo "Refusing destructive recovery drill." >&2
  echo "Use DOCGEN_RECOVERY_DRILL=YES_I_AM_USING_STAGING on staging." >&2
  echo "Production requires DOCGEN_RECOVERY_DRILL_ALLOW_PRODUCTION=I_ACCEPT_PRODUCTION_DISRUPTION." >&2
  exit 2
fi

env_file=.env.production
compose=(docker compose --env-file "$env_file" -f docker-compose.vps.yml)
wait_healthy(){
  local service="$1"
  for _ in $(seq 1 60); do
    cid="$("${compose[@]}" ps -q "$service")"
    if [[ -n "$cid" ]]; then
      state="$(docker inspect --format '{{if .State.Health}}{{.State.Health.Status}}{{else}}{{.State.Status}}{{end}}' "$cid" 2>/dev/null || true)"
      [[ "$state" == healthy || "$state" == running ]] && return 0
    fi
    sleep 2
  done
  echo "Service failed recovery: $service" >&2; return 1
}

mkdir -p releases
stamp="$(date -u +%Y%m%dT%H%M%SZ)"
pre_report="releases/recovery-drill-${stamp}-pre.json"
post_report="releases/recovery-drill-${stamp}-post.json"
python3 scripts/production-health-audit.py --allow-pre-migration-schema --output "$pre_report" >/dev/null

workers=(rust-worker rust-worker-delivery rust-worker-renderer rust-dispatcher)
if "${compose[@]}" ps --services --status running | grep -qx rust-worker-zatca; then workers+=(rust-worker-zatca rust-worker-zatca-orchestrator); fi
for service in "${workers[@]}"; do
  echo "Restarting ${service}..."
  "${compose[@]}" restart "$service"
  wait_healthy "$service"
done

echo "Restarting JetStream..."
"${compose[@]}" restart nats
wait_healthy nats
for service in rust-dispatcher rust-worker rust-worker-delivery rust-worker-renderer; do wait_healthy "$service"; done

echo "Restarting PostgreSQL..."
"${compose[@]}" restart db
wait_healthy db
# Clients must reconnect without manual intervention.
for service in web account-email-worker rust-api rust-dispatcher rust-worker rust-worker-delivery rust-worker-renderer; do wait_healthy "$service"; done

python3 scripts/production-health-audit.py --allow-pre-migration-schema --output "$post_report" >/dev/null
python3 - "$pre_report" "$post_report" <<'PY'
import datetime as dt, hashlib, json, sys
from pathlib import Path
pre,post=map(Path,sys.argv[1:])
for p in (pre,post):
    data=json.loads(p.read_text(encoding='utf-8'))
    if not data.get('passed'):
        raise SystemExit(f'health evidence is not passing: {p}')
def sha(p): return hashlib.sha256(p.read_bytes()).hexdigest()
Path('releases/recovery-drill-latest.json').write_text(json.dumps({
  'schema_version':2,'passed':True,'checked_at_utc':dt.datetime.now(dt.timezone.utc).isoformat(),
  'scope':'workers+nats+postgres','pre_report':str(pre),'post_report':str(post),
  'pre_report_sha256':sha(pre),'post_report_sha256':sha(post),
}, indent=2)+'\n', encoding='utf-8')
PY
echo "Recovery drill PASSED. Reports: ${pre_report} ${post_report}"
echo "Evidence: releases/recovery-drill-latest.json"
