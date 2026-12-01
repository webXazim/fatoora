#!/usr/bin/env bash
set -euo pipefail
root="$(cd "$(dirname "$0")/.." && pwd)"; cd "$root"
commit="${1:-}"
if [[ "$commit" == "<commit>" || "$commit" == "<release-commit>" ]]; then
  echo "Do not type angle brackets literally. Pass the real release commit, or omit the argument to use the current Git commit." >&2
  exit 2
fi
if [[ -z "$commit" ]]; then
  command -v git >/dev/null 2>&1 || { echo "git is required when no release commit is supplied." >&2; exit 2; }
  commit="$(git rev-parse --short=12 HEAD 2>/dev/null || true)"
fi
[[ "$commit" =~ ^[0-9a-fA-F]{7,40}$ ]] || { echo "Usage: bash scripts/final-cutover.sh [release-commit]" >&2; exit 2; }
[[ "${DOCGEN_FINAL_CUTOVER:-}" == "I_ACCEPT_FINAL_PRODUCTION_CUTOVER" ]] || {
  echo "Set DOCGEN_FINAL_CUTOVER=I_ACCEPT_FINAL_PRODUCTION_CUTOVER to continue." >&2; exit 2;
}


# U99 requires the recurring health, Billing-maintenance and encrypted-backup
# timers to be installed before image promotion.  This is checked before any
# production mutation so an incomplete operations setup cannot become live.
bash scripts/verify-ops-timers-runtime.sh

# A final production cutover is not accepted without recent restore and restart evidence.
python3 - <<'PY'
import datetime as dt, hashlib, json
from pathlib import Path
for name in ('restore-rehearsal-latest.json','recovery-drill-latest.json'):
    p=Path('releases')/name
    if not p.is_file(): raise SystemExit(f'Missing required recovery evidence: {p}')
    data=json.loads(p.read_text(encoding='utf-8'))
    if not data.get('passed'): raise SystemExit(f'Recovery evidence is not passing: {p}')
    checked=dt.datetime.fromisoformat(data['checked_at_utc'].replace('Z','+00:00'))
    age=(dt.datetime.now(dt.timezone.utc)-checked).total_seconds()/86400
    if age>30: raise SystemExit(f'Recovery evidence is older than 30 days: {p} ({age:.1f} days)')
    if name == 'restore-rehearsal-latest.json':
        proof=Path(data.get('zatca_restore_audit',''))
        if not data.get('zatca_restore_qualified') or not proof.is_file(): raise SystemExit('Missing qualified ZATCA restored-data audit.')
        if hashlib.sha256(proof.read_bytes()).hexdigest()!=data.get('zatca_restore_audit_sha256'): raise SystemExit('ZATCA restore-audit checksum mismatch.')
        if not json.loads(proof.read_text(encoding='utf-8')).get('passed'): raise SystemExit('ZATCA restore audit is not passing.')
    if name == 'recovery-drill-latest.json':
        for key,sha_key in (('pre_report','pre_report_sha256'),('post_report','post_report_sha256')):
            report=Path(data.get(key,'')).resolve()
            if not report.is_file(): raise SystemExit(f'Recovery drill report is missing: {report}')
            actual=hashlib.sha256(report.read_bytes()).hexdigest()
            if actual != data.get(sha_key): raise SystemExit(f'Recovery drill report checksum mismatch: {report}')
            report_data=json.loads(report.read_text(encoding='utf-8'))
            if not report_data.get('passed'): raise SystemExit(f'Recovery drill health report is not passing: {report}')
PY

python3 - <<'PY'
import datetime as dt, json
from pathlib import Path
p=Path('releases/renderer-corpus/manifest.json')
if not p.is_file(): raise SystemExit('Missing renderer corpus manifest; run scripts/renderer-corpus-audit.py and review it.')
data=json.loads(p.read_text(encoding='utf-8'))
if not data.get('visual_review_approved'): raise SystemExit('Renderer corpus has not been visually approved.')
approved=dt.datetime.fromisoformat(data['approved_at_utc'].replace('Z','+00:00'))
if (dt.datetime.now(dt.timezone.utc)-approved).total_seconds()>30*86400: raise SystemExit('Renderer corpus approval is older than 30 days.')
PY

phase2_enabled="$(python3 - <<'PY'
from pathlib import Path
for raw in Path('.env.production').read_text(encoding='utf-8').splitlines():
 line=raw.strip()
 if line.startswith('ZATCA_PHASE2_ENABLED='):
  print('1' if line.split('=',1)[1].strip().strip('"').strip("'").lower() in {'1','true','yes','on'} else '0'); break
else: print('1')
PY
)"
if [[ "$phase2_enabled" -eq 1 ]]; then
  python3 scripts/zatca-regression-audit.py
fi

bash scripts/final-release-gate.sh "$commit"
bash scripts/promote-vps-images.sh "$commit"

env_sha="$(sha256sum .env.production | awk '{print $1}')"
if ! bash scripts/apply-production-runtime.sh "$commit" "$env_sha"; then
  echo "Deployment failed after image promotion." >&2
  echo "Validated previous images remain tagged :previous." >&2
  echo "If schema is compatible: DOCGEN_ROLLBACK_CONFIRM=ROLL_BACK_TO_PREVIOUS_IMAGES bash scripts/rollback-production.sh" >&2
  exit 1
fi

report="releases/post-cutover-${commit}.json"
python3 scripts/production-health-audit.py --output "$report"
domain="$(python3 - <<'PY'
from pathlib import Path
for raw in Path('.env.production').read_text(encoding='utf-8').splitlines():
    line=raw.strip()
    if line.startswith('APP_DOMAIN='):
        print(line.split('=',1)[1].strip().strip('"').strip("'")); break
PY
)"
load_report="releases/post-cutover-load-${commit}.json"
python3 scripts/http-load-smoke.py --url "https://${domain}/readyz" --requests 300 --concurrency 20 --max-p95-ms 1000 --max-error-rate 0.01 --output "$load_report"

python3 - "$commit" "$report" "$load_report" <<'PY'
import datetime as dt, json, sys
from pathlib import Path
commit,report,load_report=sys.argv[1:]
p=Path(f'releases/release-{commit}.json'); data=json.loads(p.read_text(encoding='utf-8'))
data['cutover_passed']=True
data['final_authority_cutover_passed']=True
data['cutover_passed_at_utc']=dt.datetime.now(dt.timezone.utc).isoformat()
data['post_cutover_health_report']=report
data['post_cutover_load_report']=load_report
data['operations_timers_verified']=True
p.write_text(json.dumps(data,indent=2)+'\n',encoding='utf-8')
PY
(
  cd releases
  sha256sum "release-${commit}.json" > "release-${commit}.json.sha256"
)
echo "FINAL CUTOVER PASSED for ${commit}."
