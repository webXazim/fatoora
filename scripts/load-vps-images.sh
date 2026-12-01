#!/usr/bin/env bash
set -euo pipefail

archive="${1:-}"
[[ -n "$archive" && -f "$archive" ]] || {
  echo "Usage: bash scripts/load-vps-images.sh /path/to/cs-fatoora-images-release-<commit>.tar" >&2
  exit 2
}
checksum="${archive}.sha256"
manifest="${archive%.tar}.manifest.json"
manifest_checksum="${manifest}.sha256"
for file in "$checksum" "$manifest" "$manifest_checksum"; do [[ -f "$file" ]] || { echo "Missing release sidecar: $file" >&2; exit 1; }; done
(
  cd "$(dirname "$archive")"
  sha256sum -c "$(basename "$checksum")"
  sha256sum -c "$(basename "$manifest_checksum")"
)

commit="$(python3 - "$manifest" <<'PY'
import json,sys
value=str(json.load(open(sys.argv[1],encoding='utf-8')).get('commit','')).strip()
if not value: raise SystemExit('Release manifest has no commit')
print(value)
PY
)"

docker load --input "$archive"

python3 - "$manifest" <<'PY'
import json, subprocess, sys
m=json.load(open(sys.argv[1],encoding='utf-8'))
for item in m.get('images',[]):
    tag=item.get('tag','')
    if ':release-' not in tag:
        raise SystemExit(f'Offline release contains a non-candidate tag: {tag}')
    actual=json.loads(subprocess.check_output(['docker','image','inspect',tag],text=True))[0]['Id']
    if actual != item.get('id'):
        raise SystemExit(f'Loaded image ID does not match manifest: {tag}')
PY

mkdir -p releases
install -m 600 "$manifest" "releases/release-${commit}.json"
(
  cd releases
  sha256sum "release-${commit}.json" > "release-${commit}.json.sha256"
)

echo "Candidate Docgen release ${commit} loaded and verified."
echo "Production tags were not modified. Next run:"
echo "  bash scripts/final-release-gate.sh ${commit}"
echo "  bash scripts/promote-vps-images.sh ${commit}"
