#!/usr/bin/env bash
set -euo pipefail
command -v systemctl >/dev/null 2>&1 || { echo "systemctl is required on the production VPS." >&2; exit 1; }
for unit in cs-fatoora-health-audit.timer cs-fatoora-billing-provider-maintenance.timer cs-fatoora-backup.timer; do
  systemctl is-enabled --quiet "$unit" || { echo "Required operations timer is not enabled: $unit" >&2; exit 1; }
  systemctl is-active --quiet "$unit" || { echo "Required operations timer is not active: $unit" >&2; exit 1; }
  echo "operations timer active: $unit"
done
