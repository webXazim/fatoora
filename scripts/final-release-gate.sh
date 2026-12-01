#!/usr/bin/env bash
set -euo pipefail

root="$(cd "$(dirname "$0")/.." && pwd)"
cd "$root"
commit="${1:-}"
if [[ "$commit" == "<commit>" || "$commit" == "<release-commit>" ]]; then
  echo "Do not type angle brackets literally. Pass the real release commit, or omit the argument to use the current Git commit." >&2
  exit 2
fi
if [[ -z "$commit" ]]; then
  command -v git >/dev/null 2>&1 || { echo "git is required when no release commit is supplied." >&2; exit 2; }
  commit="$(git rev-parse --short=12 HEAD 2>/dev/null || true)"
fi
[[ "$commit" =~ ^[0-9a-fA-F]{7,40}$ ]] || { echo "Usage: bash scripts/final-release-gate.sh [release-commit]" >&2; exit 2; }

manifest="releases/release-${commit}.json"
[[ -f "$manifest" && -f "${manifest}.sha256" ]] || { echo "Missing candidate release manifest/checksum: ${manifest}" >&2; exit 1; }
(
  cd releases
  sha256sum -c "$(basename "${manifest}.sha256")"
)

backend="cs-fatoora-backend:release-${commit}"
frontend="cs-fatoora-frontend:release-${commit}"
rust_runtime="cs-fatoora-rust-runtime:release-${commit}"
rust_zatca="cs-fatoora-rust-zatca:release-${commit}"
for image in "$backend" "$frontend" "$rust_runtime" "$rust_zatca"; do
  docker image inspect "$image" >/dev/null || { echo "Candidate image missing: $image" >&2; exit 1; }
done

echo "==> VPS production preflight against candidate images"
DOCGEN_PREFLIGHT_IMAGE_TAG="release-${commit}" python3 scripts/vps_preflight.py

echo "==> Compose resolution"
docker compose --env-file .env.production -f docker-compose.vps.yml config -q
echo "==> Candidate migration rehearsal on isolated PostgreSQL"
bash scripts/vps-migration-rehearsal.sh "$backend"

echo "==> Candidate Rust executables"
docker run --rm --network none --entrypoint /bin/sh "$rust_runtime" -ec '
  test -x /usr/local/bin/docgen-runtime-api
  test -x /usr/local/bin/docgen-runtime-dispatcher
  test -x /usr/local/bin/docgen-runtime-worker
  /usr/local/bin/docgen-runtime-api probe-build
'
docker run --rm --network none --entrypoint /bin/sh "$rust_zatca" -ec '
  test -x /usr/local/bin/docgen-runtime-worker
  test -x /opt/java/openjdk/bin/java
  test -s /app/vendor/zatca_sdk/zatca-einvoicing-sdk-Java-238-R3.4.8/Apps/zatca-einvoicing-sdk-238-R3.4.8.jar
  test -s /app/zatca-pkcs11/CsZatcaPkcs11.class
  test -s /app/zatca-pkcs11/softhsm2.conf
  test -x /usr/local/bin/docs-zatca-init-token
  test "$(sha256sum /usr/lib/softhsm/libsofthsm2.so | cut -d " " -f 1)" = "$(cat /app/zatca-pkcs11/module.sha256)"
  /opt/java/openjdk/bin/java --list-modules | grep -q "^jdk.crypto.cryptoki@"
  ! find /app/vendor/zatca_sdk/zatca-einvoicing-sdk-Java-238-R3.4.8 -type f \( -name "*.key" -o -name "*priv-key*.pem" \) -print -quit | grep -q .
'

echo "==> Candidate private letterhead storage (isolated volume)"
bash scripts/check-letterhead-storage-images.sh "$backend" "$rust_runtime"

echo "==> Candidate frontend Nginx"
docker run --rm --network none --entrypoint nginx "$frontend" -t

echo "==> Candidate Django control plane"
tmp="$(mktemp -d)"
trap 'rm -rf "$tmp"' EXIT
docker compose --env-file .env.production -f docker-compose.vps.yml config --format json > "$tmp/compose.json"
python3 - "$tmp/compose.json" "$tmp/web.env" <<'PY'
import json, sys
cfg=json.load(open(sys.argv[1], encoding='utf-8'))
env=(cfg.get('services',{}).get('web',{}).get('environment') or {})
with open(sys.argv[2], 'w', encoding='utf-8') as fh:
    for key,value in sorted(env.items()):
        if value is not None:
            text=str(value).replace('\n','\\n')
            fh.write(f'{key}={text}\n')
PY
chmod 600 "$tmp/web.env"
docker run --rm --network none --env-file "$tmp/web.env" --entrypoint python "$backend" manage.py check --deploy
docker run --rm --network none --env-file "$tmp/web.env" --entrypoint python "$backend" manage.py makemigrations --check --dry-run

python3 - "$manifest" <<'PY'
import datetime as dt, json, sys
from pathlib import Path
p=Path(sys.argv[1]); data=json.loads(p.read_text(encoding='utf-8'))
migration=Path('releases/migration-rehearsal-latest.json')
if not migration.is_file():
    raise SystemExit('Missing U99 migration rehearsal evidence after candidate rehearsal.')
migration_data=json.loads(migration.read_text(encoding='utf-8'))
if not migration_data.get('passed') or migration_data.get('production_database_modified') is not False:
    raise SystemExit('U99 migration rehearsal evidence is not safe/passing.')
data['release_gate_passed']=True
data['final_authority_release_gate_passed']=True
data['release_gate_passed_at_utc']=dt.datetime.now(dt.timezone.utc).isoformat()
data['migration_rehearsal_evidence']=str(migration)
data['migration_rehearsal_candidate_backend_image_id']=migration_data.get('candidate_backend_image_id','')
p.write_text(json.dumps(data, indent=2)+'\n', encoding='utf-8')
PY
(
  cd "$(dirname "$manifest")"
  sha256sum "$(basename "$manifest")" > "$(basename "${manifest}.sha256")"
)

echo
echo "Candidate release ${commit} passed the non-destructive final release gate."
echo "It is eligible for production-tag promotion."
