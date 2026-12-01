#!/usr/bin/env bash
# Run from the deployment repository daily, and after every CA rollover.
set -euo pipefail
if [ "$#" -lt 1 ]; then
  echo "Usage: scripts/refresh-zatca-trust.sh sandbox|simulation|production [...]" >&2
  exit 2
fi
for environment in "$@"; do
  case "$environment" in sandbox|simulation|production) ;; *) exit 2 ;; esac
  docker compose --env-file .env.production -f docker-compose.vps.yml exec -T \
    rust-worker-zatca-orchestrator /usr/local/bin/docgen-zatca-trust refresh --environment "$environment"
done
