#!/usr/bin/env bash
set -euo pipefail
python3 - <<'PY'
import base64, secrets
print('RUST_DELIVERY_SIGNING_KEY=' + base64.urlsafe_b64encode(secrets.token_bytes(32)).decode().rstrip('='))
PY
