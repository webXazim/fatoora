#!/usr/bin/env bash
set -euo pipefail

notes_root="$(cd "$(dirname "$0")/.." && pwd)"
messenger_root="${MESSENGER_ROOT:-/srv/apps/connect}"
rotate=false
if [[ "${1:-}" == "--rotate" ]]; then
  rotate=true
elif [[ -n "${1:-}" ]]; then
  echo "Usage: $0 [--rotate]" >&2
  exit 2
fi

for command in docker python3 openssl mktemp curl; do
  command -v "$command" >/dev/null 2>&1 || { echo "FAIL: required command is missing: $command" >&2; exit 1; }
done
[[ -f "$notes_root/.env.production" ]] || { echo "FAIL: $notes_root/.env.production is missing" >&2; exit 1; }
[[ -f "$messenger_root/.env" ]] || { echo "FAIL: $messenger_root/.env is missing" >&2; exit 1; }

notes_compose=(docker compose --env-file "$notes_root/.env.production" -f "$notes_root/docker-compose.vps.yml")
messenger_compose=(docker compose --env-file "$messenger_root/.env" -f "$messenger_root/docker-compose.yml" -f "$messenger_root/docker-compose.production.yml")

umask 077
temp_dir="$(mktemp -d /tmp/crescentsphere-federation.XXXXXX)"
cleanup() {
  case "$temp_dir" in
    /tmp/crescentsphere-federation.*) rm -rf -- "$temp_dir" ;;
  esac
}
trap cleanup EXIT HUP INT TERM
notes_client_credentials="$temp_dir/notes-client.env"
messenger_client_credentials="$temp_dir/messenger-client.env"

echo "Preparing independent provider signing keys while cross-login remains disabled..."
python3 "$notes_root/scripts/configure-federation.py" --prepare-provider
python3 "$messenger_root/scripts/configure-federation.py" --prepare-provider

echo "Restarting providers with their signing keys..."
"${notes_compose[@]}" up -d --force-recreate web
"${messenger_compose[@]}" up -d --force-recreate web

for attempt in $(seq 1 30); do
  if "${notes_compose[@]}" exec -T web python manage.py check >/dev/null 2>&1 \
    && "${messenger_compose[@]}" exec -T web python manage.py check >/dev/null 2>&1; then
    break
  fi
  if [[ "$attempt" == "30" ]]; then
    echo "FAIL: provider services did not become ready." >&2
    exit 1
  fi
  sleep 2
done

rotate_args=()
if $rotate; then rotate_args=(--rotate); fi

echo "Provisioning the Docs client inside Connect..."
"${messenger_compose[@]}" exec -T web python manage.py provision_federation_client \
  --name "CS Fatoora" \
  --redirect-uri "https://docs.crescentsphere.com/api/v1/auth/federation/callback/" \
  --allowed-origin "https://docs.crescentsphere.com" \
  "${rotate_args[@]}" >"$messenger_client_credentials"
chmod 600 "$messenger_client_credentials"

echo "Provisioning the Messenger client inside Notes..."
"${notes_compose[@]}" exec -T web python manage.py provision_federation_client \
  --name "Crescentsphere Messenger" \
  --redirect-uri "https://connect.crescentsphere.com/api/v1/accounts/federation/callback/" \
  --allowed-origin "https://connect.crescentsphere.com" \
  "${rotate_args[@]}" >"$notes_client_credentials"
chmod 600 "$notes_client_credentials"

echo "Installing each one-time credential into its peer environment..."
python3 "$notes_root/scripts/configure-federation.py" --credentials-file "$messenger_client_credentials"
python3 "$messenger_root/scripts/configure-federation.py" --credentials-file "$notes_client_credentials"

echo "Restarting both providers with federation enabled..."
"${notes_compose[@]}" up -d --force-recreate web
"${messenger_compose[@]}" up -d --force-recreate web

for attempt in $(seq 1 30); do
  notes_status="$(curl -fsS --max-time 5 https://docs.crescentsphere.com/api/v1/auth/federation/status/ 2>/dev/null || true)"
  messenger_status="$(curl -fsS --max-time 5 https://connect.crescentsphere.com/api/v1/accounts/federation/status/ 2>/dev/null || true)"
  if [[ "$notes_status" == *'"enabled":true'* && "$messenger_status" == *'"enabled":true'* ]]; then
    echo "Cross-account sign-in is enabled and ready in both products."
    exit 0
  fi
  sleep 2
done

echo "FAIL: configuration was installed, but one or both public readiness endpoints are not ready." >&2
exit 1
