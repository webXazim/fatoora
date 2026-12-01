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
[[ "$commit" =~ ^[0-9a-fA-F]{7,40}$ ]] || { echo "Usage: bash scripts/promote-vps-images.sh [release-commit]" >&2; exit 2; }
command -v docker >/dev/null 2>&1 || { echo "Docker is required." >&2; exit 1; }

manifest="releases/release-${commit}.json"
[[ -f "$manifest" && -f "${manifest}.sha256" ]] || { echo "Missing release manifest/checksum for ${commit}." >&2; exit 1; }
(
  cd releases
  sha256sum -c "$(basename "${manifest}.sha256")"
)

candidates=(
  "cs-fatoora-backend:release-${commit}"
  "cs-fatoora-frontend:release-${commit}"
  "cs-fatoora-rust-runtime:release-${commit}"
  "cs-fatoora-rust-zatca:release-${commit}"
)
production=(
  "cs-fatoora-backend:production"
  "cs-fatoora-frontend:production"
  "cs-fatoora-rust-runtime:production"
  "cs-fatoora-rust-zatca:production"
)
previous=(
  "cs-fatoora-backend:previous"
  "cs-fatoora-frontend:previous"
  "cs-fatoora-rust-runtime:previous"
  "cs-fatoora-rust-zatca:previous"
)

for image in "${candidates[@]}"; do
  docker image inspect "$image" >/dev/null || { echo "Candidate image missing: $image" >&2; exit 1; }
done

# Verify the manifest still points at the exact local candidate image IDs before promotion.
python3 - "$manifest" <<'PY'
import json, subprocess, sys
manifest=json.load(open(sys.argv[1], encoding='utf-8'))
if not manifest.get('release_gate_passed'):
    raise SystemExit('Release manifest has not passed scripts/final-release-gate.sh')
for item in manifest.get('images', []):
    actual=json.loads(subprocess.check_output(['docker','image','inspect',item['tag']], text=True))[0]['Id']
    if actual != item.get('id'):
        raise SystemExit(f"Candidate image changed after validation: {item['tag']}")
PY

for i in "${!production[@]}"; do
  if docker image inspect "${production[$i]}" >/dev/null 2>&1; then
    docker tag "${production[$i]}" "${previous[$i]}"
  fi
  docker tag "${candidates[$i]}" "${production[$i]}"
done

python3 - "$manifest" <<'PY'
import datetime as dt, json, sys
from pathlib import Path
p=Path(sys.argv[1]); data=json.loads(p.read_text(encoding='utf-8'))
data['promoted']=True
data['promoted_at_utc']=dt.datetime.now(dt.timezone.utc).isoformat()
p.write_text(json.dumps(data, indent=2)+'\n', encoding='utf-8')
PY
(
  cd "$(dirname "$manifest")"
  sha256sum "$(basename "$manifest")" > "$(basename "${manifest}.sha256")"
)

echo "Promoted validated release ${commit} to production tags."
echo "Previous production images remain available as :previous."
