#!/usr/bin/env bash
set -euo pipefail

root="$(cd "$(dirname "$0")/.." && pwd)"
cd "$root"

usage="Usage: sh manage deploy [current-commit]"
requested_commit=""
initialize_signing=0
while [[ $# -gt 0 ]]; do
  case "$1" in
    --help|-h)
      echo "$usage"
      exit 0
      ;;
    --initialize-signing)
      initialize_signing=1
      ;;
    -*)
      echo "Unknown option: $1" >&2
      echo "$usage" >&2
      exit 2
      ;;
    *)
      if [[ -n "$requested_commit" ]]; then
        echo "Only one release commit may be supplied." >&2
        exit 2
      fi
      requested_commit="$1"
      ;;
  esac
  shift
done
if [[ "$requested_commit" == "<commit>" || "$requested_commit" == "<release-commit>" ]]; then
  echo "Do not type angle brackets literally. Pass the current release commit, or omit the argument." >&2
  exit 2
fi

command -v git >/dev/null 2>&1 || { echo "git is required." >&2; exit 1; }
command -v docker >/dev/null 2>&1 || { echo "Docker is required." >&2; exit 1; }
command -v python3 >/dev/null 2>&1 || { echo "python3 is required." >&2; exit 1; }

env_file=".env.production"

current_commit="$(git rev-parse --short=12 HEAD 2>/dev/null || true)"
[[ "$current_commit" =~ ^[0-9a-fA-F]{12}$ ]] || { echo "Unable to resolve the current Git commit." >&2; exit 1; }

if [[ -n "$requested_commit" ]]; then
  [[ "$requested_commit" =~ ^[0-9a-fA-F]{7,40}$ ]] || { echo "$usage" >&2; exit 2; }
  requested_full="$(git rev-parse "$requested_commit^{commit}" 2>/dev/null || true)"
  head_full="$(git rev-parse HEAD)"
  [[ -n "$requested_full" && "$requested_full" == "$head_full" ]] || {
    echo "deploy-production.sh only deploys the current checkout. Requested $requested_commit but HEAD is $current_commit." >&2
    exit 2
  }
fi

# Serialize production deployments so two shells/automation jobs cannot race image
# promotion, migrations, or service recreation. releases/ is intentionally ignored.
mkdir -p releases
if command -v flock >/dev/null 2>&1; then
  exec 9>releases/deploy-production.lock
  flock -n 9 || { echo "Another production deployment is already running." >&2; exit 1; }
fi

# The build script also enforces this, but fail here with a cheap/clear message.
if [[ -n "$(git status --porcelain)" ]]; then
  echo "Refusing to deploy a dirty production checkout. Commit/stash source changes first." >&2
  echo ".env and .env.production are Git-ignored and may be changed independently." >&2
  exit 1
fi

release_commit="$current_commit"
if [[ -n "$(git ls-files -- .env .env.production)" ]]; then
  echo "Remove .env and .env.production from Git and rotate any exposed credentials before deploying." >&2
  exit 1
fi
docker info --format '{{.ServerVersion}}' >/dev/null
if [[ ! -f "$env_file" ]] && docker volume inspect cs-fatoora_postgres_data >/dev/null 2>&1; then
  echo "The existing PostgreSQL volume needs its original $env_file. Restore it from the encrypted backup before deploying." >&2
  exit 1
fi
# Set up or refresh the runtime configuration before Compose reads it.
python3 scripts/configure-vps.py --env-file "$env_file"
ensure_signing="$(PYTHONPATH=scripts python3 - "$env_file" <<'PY'
from pathlib import Path
import sys

from vps_preflight import load_env

env = load_env(Path(sys.argv[1]))
phase2 = env.get("ZATCA_PHASE2_ENABLED", "true").lower() in {"1", "true", "yes", "on"}
software = Path(env.get("RUST_ZATCA_PKCS11_LIBRARY", "libsofthsm2.so")).name == "libsofthsm2.so"
print("yes" if phase2 and software else "no")
PY
)"
if [[ "$initialize_signing" -eq 1 && "$ensure_signing" != yes ]]; then
  echo "Signing initialization requires Phase 2 with the SoftHSM module." >&2
  exit 2
fi
initial_env_sha="$(sha256sum "$env_file" | awk '{print $1}')"

echo "==> Production release ${release_commit}"
echo "==> Environment fingerprint ${initial_env_sha}"
existing_production=1
for image in cs-fatoora-backend:production cs-fatoora-frontend:production cs-fatoora-rust-runtime:production cs-fatoora-rust-zatca:production; do
  if ! docker image inspect "$image" >/dev/null 2>&1; then existing_production=0; break; fi
done
if [[ "$existing_production" -eq 1 ]]; then
  DOCGEN_RUNTIME_VALIDATE_ONLY=1 bash scripts/apply-production-runtime.sh
else
  echo "No complete existing production image set; treating this as a bootstrap release and deferring image-aware preflight to the candidate gate."
  python3 scripts/vps_preflight.py --config-only
fi

echo "==> 1/4 Build fresh VPS release images from the current checkout"
bash scripts/build-vps-images.sh

env_sha="$(sha256sum "$env_file" | awk '{print $1}')"
echo "==> 2/4 Run the non-destructive final release gate against those exact images/environment"
bash scripts/final-release-gate.sh "$release_commit"
post_gate_env_sha="$(sha256sum "$env_file" | awk '{print $1}')"
[[ "$post_gate_env_sha" == "$env_sha" ]] || {
  echo ".env.production changed while the final release gate was running; refusing promotion. Rerun deployment." >&2
  exit 1
}

echo "==> 3/4 Promote the validated release images to :production"
bash scripts/promote-vps-images.sh "$release_commit"

# Never enter the mutable runtime phase unless every :production tag is exactly
# the candidate image that passed the gate. This is the stale-image invariant.
python3 - "$release_commit" <<'PY'
import json
import subprocess
import sys

commit = sys.argv[1]
pairs = [
    (f"cs-fatoora-backend:release-{commit}", "cs-fatoora-backend:production"),
    (f"cs-fatoora-frontend:release-{commit}", "cs-fatoora-frontend:production"),
    (f"cs-fatoora-rust-runtime:release-{commit}", "cs-fatoora-rust-runtime:production"),
    (f"cs-fatoora-rust-zatca:release-{commit}", "cs-fatoora-rust-zatca:production"),
]
for release, production in pairs:
    release_id = json.loads(subprocess.check_output(["docker", "image", "inspect", release], text=True))[0]["Id"]
    production_id = json.loads(subprocess.check_output(["docker", "image", "inspect", production], text=True))[0]["Id"]
    if release_id != production_id:
        raise SystemExit(f"Promotion verification failed: {production} != {release}")
    print(f"promotion verified: {production} -> {production_id}")
PY

if [[ "$ensure_signing" == yes ]]; then
  echo "==> Verify or initialize the ZATCA signing token"
  tty_args=()
  if [[ ! -t 0 || ! -t 1 ]]; then tty_args=(-T); fi
  docker compose --env-file "$env_file" -f docker-compose.vps.yml run --rm --no-deps "${tty_args[@]}" \
    --entrypoint /usr/local/bin/docs-zatca-init-token rust-worker-zatca-orchestrator
fi

echo "==> 4/4 Apply .env.production, migrations/static files, recreate services, and deep-health audit"
bash scripts/apply-production-runtime.sh "$release_commit" "$env_sha"
