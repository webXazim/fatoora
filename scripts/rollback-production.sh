#!/usr/bin/env bash
set -euo pipefail
root="$(cd "$(dirname "$0")/.." && pwd)"; cd "$root"
[[ "${DOCGEN_ROLLBACK_CONFIRM:-}" == "ROLL_BACK_TO_PREVIOUS_IMAGES" ]] || {
  echo "Set DOCGEN_ROLLBACK_CONFIRM=ROLL_BACK_TO_PREVIOUS_IMAGES to confirm image rollback." >&2; exit 2;
}
images=(backend frontend rust-runtime rust-zatca)
for name in "${images[@]}"; do
  docker image inspect "docgen-${name}:previous" >/dev/null 2>&1 || { echo "Missing rollback image docgen-${name}:previous" >&2; exit 1; }
done
stamp="$(date -u +%Y%m%dT%H%M%SZ)"
for name in "${images[@]}"; do
  if docker image inspect "docgen-${name}:production" >/dev/null 2>&1; then docker tag "docgen-${name}:production" "docgen-${name}:failed-${stamp}"; fi
  docker tag "docgen-${name}:previous" "docgen-${name}:production"
done

echo "Previous image set restored to production tags."
echo "Database migrations are NOT reversed automatically. If the failed release used an incompatible schema, restore the encrypted pre-deployment backup before bringing the old application back."
bash scripts/apply-production-runtime.sh
