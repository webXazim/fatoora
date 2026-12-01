#!/usr/bin/env bash
set -euo pipefail

root="$(cd "$(dirname "$0")/.." && pwd)"
cd "$root"

command -v git >/dev/null 2>&1 || { echo "git is required." >&2; exit 1; }
command -v docker >/dev/null 2>&1 || { echo "Docker is required." >&2; exit 1; }

# A release host may receive the pinned official archive separately from Git.
# Install it into the ignored build context before any expensive compilation.
sdk_archive="$root/temp/zatca-einvoicing-sdk-Java-238-R3.4.8.zip"
if [[ ! -f "$sdk_archive" ]]; then
  sdk_archive="$(dirname "$root")/temp/zatca-einvoicing-sdk-Java-238-R3.4.8.zip"
fi
sdk_dir="$root/vendor/zatca_sdk/zatca-einvoicing-sdk-Java-238-R3.4.8"
sdk_manifest="$sdk_dir/source-manifest.json"
if [[ ! -f "$sdk_manifest" && -f "$sdk_archive" ]]; then
  if [[ -L "$sdk_dir" ]]; then
    echo "Refusing to replace a symlinked ZATCA SDK directory." >&2
    exit 1
  fi
  if [[ -e "$sdk_dir" ]]; then
    sdk_staging_dir="$(dirname "$sdk_archive")"
    install -d -m 700 "$sdk_staging_dir"
    sdk_backup="$(mktemp -d "$sdk_staging_dir/zatca-sdk-incomplete.XXXXXXXX")"
    mv -- "$sdk_dir" "$sdk_backup/"
    echo "Preserved incomplete ZATCA SDK directory at $sdk_backup/"
  fi
  echo "Installing pinned ZATCA SDK archive from $sdk_archive"
  python3 scripts/install_zatca_sdk.py "$sdk_archive"
fi
bash scripts/verify-zatca-sdk-source.sh

if [[ -n "$(git status --porcelain)" ]]; then
  echo "Refusing to build a dirty production checkout." >&2
  exit 1
fi

release_commit="$(git rev-parse --short=12 HEAD)"
backend_release="cs-fatoora-backend:release-${release_commit}"
frontend_release="cs-fatoora-frontend:release-${release_commit}"
rust_release="cs-fatoora-rust-runtime:release-${release_commit}"
zatca_rust_release="cs-fatoora-rust-zatca:release-${release_commit}"

echo "Building candidate backend image ${backend_release}..."
docker build --file Dockerfile.production --tag "$backend_release" .

echo "Verifying ZATCA mixed-category XML in ${backend_release}..."
docker run --rm --network none --entrypoint python "$backend_release" \
  scripts/verify-zatca-prepayment-category-smoke-upgrade103.py

echo "Building candidate frontend image ${frontend_release}..."
docker build \
  --file frontend/fatoora/Dockerfile.vps \
  --tag "$frontend_release" \
  frontend/fatoora

echo "Building candidate Rust runtime image ${rust_release}..."
docker build \
  --file rust/Dockerfile \
  --build-arg "DOCGEN_RUST_BUILD_SHA=${release_commit}" \
  --target runtime \
  --tag "$rust_release" \
  .

echo "Building candidate Rust ZATCA runtime image ${zatca_rust_release}..."
docker build \
  --file rust/Dockerfile \
  --target zatca-runtime \
  --build-arg "DOCGEN_RUST_BUILD_SHA=${release_commit}" \
  --tag "$zatca_rust_release" \
  .

docker image inspect "$backend_release" "$frontend_release" "$rust_release" "$zatca_rust_release" >/dev/null

mkdir -p releases
manifest="releases/release-${release_commit}.json"
python3 - "$release_commit" "$manifest" "$backend_release" "$frontend_release" "$rust_release" "$zatca_rust_release" <<'PY'
from __future__ import annotations
import datetime as dt
import json
import subprocess
import sys
from pathlib import Path

commit, output, *images = sys.argv[1:]
records = []
for image in images:
    payload = json.loads(subprocess.check_output(["docker", "image", "inspect", image], text=True))[0]
    records.append({
        "tag": image,
        "id": payload.get("Id", ""),
        "created": payload.get("Created", ""),
        "size_bytes": payload.get("Size", 0),
        "repo_digests": payload.get("RepoDigests") or [],
    })
manifest = {
    "schema_version": 1,
    "commit": commit,
    "created_at_utc": dt.datetime.now(dt.timezone.utc).isoformat(),
    "images": records,
    "promoted": False,
}
Path(output).write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
PY
(
  cd "$(dirname "$manifest")"
  sha256sum "$(basename "$manifest")" > "$(basename "${manifest}.sha256")"
)

echo
echo "Candidate release images built successfully for commit ${release_commit}."
echo "Release manifest: ${manifest}"
echo "Production tags were NOT changed. Run the final release gate, then:"
echo "  bash scripts/promote-vps-images.sh ${release_commit}"
