#!/usr/bin/env bash
set -euo pipefail
[[ $EUID -eq 0 ]] || { echo "Run as root: sudo bash scripts/install-ops-timers.sh" >&2; exit 1; }
app_dir="${DOCGEN_APP_DIR:-$(cd "$(dirname "$0")/.." && pwd)}"
[[ -d "$app_dir" ]] || { echo "Application directory not found: $app_dir" >&2; exit 1; }
cat >/etc/systemd/system/cs-fatoora-health-audit.service <<EOF
[Unit]
Description=Docgen production health audit
After=docker.service
Requires=docker.service

[Service]
Type=oneshot
WorkingDirectory=${app_dir}
ExecStart=/usr/bin/python3 ${app_dir}/scripts/production-health-audit.py --output ${app_dir}/releases/health-latest.json
User=$(stat -c %U "$app_dir")
Group=$(stat -c %G "$app_dir")
EOF
cat >/etc/systemd/system/cs-fatoora-health-audit.timer <<'EOF'
[Unit]
Description=Run Docgen production health audit every 5 minutes
[Timer]
OnBootSec=2min
OnUnitActiveSec=5min
AccuracySec=30s
Persistent=true
[Install]
WantedBy=timers.target
EOF
cat >/etc/systemd/system/cs-fatoora-billing-provider-maintenance.service <<EOF
[Unit]
Description=Docgen Billing provider retry and lifecycle maintenance
After=docker.service
Requires=docker.service

[Service]
Type=oneshot
WorkingDirectory=${app_dir}
ExecStart=/usr/bin/docker compose --env-file ${app_dir}/.env.production -f ${app_dir}/docker-compose.vps.yml exec -T web python manage.py billing_provider_maintenance --webhook-limit 200 --subscription-limit 1000 --renewal-limit 200 --refund-limit 200
User=$(stat -c %U "$app_dir")
Group=$(stat -c %G "$app_dir")
EOF
cat >/etc/systemd/system/cs-fatoora-billing-provider-maintenance.timer <<'EOF'
[Unit]
Description=Run Billing provider webhook, renewal and refund maintenance every minute
[Timer]
OnBootSec=2min
OnUnitActiveSec=1min
AccuracySec=30s
Persistent=true
[Install]
WantedBy=timers.target
EOF
cat >/etc/systemd/system/cs-fatoora-backup.service <<EOF
[Unit]
Description=Docgen encrypted backup
After=docker.service
Requires=docker.service
[Service]
Type=oneshot
WorkingDirectory=${app_dir}
ExecStart=/usr/bin/bash ${app_dir}/scripts/vps-backup.sh
User=$(stat -c %U "$app_dir")
Group=$(stat -c %G "$app_dir")
EOF
cat >/etc/systemd/system/cs-fatoora-backup.timer <<'EOF'
[Unit]
Description=Run Docgen encrypted backup daily
[Timer]
OnCalendar=*-*-* 02:30:00
RandomizedDelaySec=15min
Persistent=true
[Install]
WantedBy=timers.target
EOF
systemctl daemon-reload
systemctl enable --now cs-fatoora-health-audit.timer cs-fatoora-billing-provider-maintenance.timer cs-fatoora-backup.timer
systemctl list-timers 'cs-fatoora-*'
