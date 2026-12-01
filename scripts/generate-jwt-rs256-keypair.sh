#!/usr/bin/env bash
set -euo pipefail

output_dir="${1:-secrets/jwt-rs256}"
mkdir -p "$output_dir"
umask 077

private_key="$output_dir/private.pem"
public_key="$output_dir/public.pem"
env_fragment="$output_dir/env.fragment"

command -v openssl >/dev/null 2>&1 || {
  echo "openssl is required to generate or verify the RS256 keypair" >&2
  exit 1
}

if [[ -e "$private_key" && ! -e "$public_key" ]] || [[ ! -e "$private_key" && -e "$public_key" ]]; then
  echo "Incomplete JWT keypair in $output_dir; preserve/remove it deliberately before continuing." >&2
  exit 1
fi

if [[ ! -e "$private_key" && ! -e "$public_key" ]]; then
  openssl genpkey -algorithm RSA -pkeyopt rsa_keygen_bits:3072 -out "$private_key" >/dev/null 2>&1
  openssl pkey -in "$private_key" -pubout -out "$public_key" >/dev/null 2>&1
else
  expected_public="$(mktemp)"
  trap 'rm -f "$expected_public"' EXIT
  openssl pkey -in "$private_key" -pubout -out "$expected_public" >/dev/null 2>&1
  cmp -s "$expected_public" "$public_key" || {
    echo "Existing JWT private/public keys do not match in $output_dir" >&2
    exit 1
  }
fi

python3 - "$private_key" "$public_key" "$env_fragment" <<'PY'
import base64
from pathlib import Path
import sys

private_path, public_path, fragment_path = map(Path, sys.argv[1:])
private_b64 = base64.b64encode(private_path.read_bytes()).decode("ascii")
public_b64 = base64.b64encode(public_path.read_bytes()).decode("ascii")
Path(fragment_path).write_text(
    "JWT_ALGORITHM=RS256\n"
    f"JWT_SIGNING_KEY_B64={private_b64}\n"
    f"JWT_VERIFYING_KEY_B64={public_b64}\n"
    "RUST_AUTH_REQUIRE_ACTIVE_SESSION=true\n",
    encoding="utf-8",
)
PY

chmod 600 "$private_key" "$public_key" "$env_fragment"
echo "RS256 keypair ready in $output_dir"
echo "Merge $env_fragment into .env.production only when scheduling the auth cutover."
echo "The private key is never passed to rust-api; only JWT_VERIFYING_KEY_B64 is."
