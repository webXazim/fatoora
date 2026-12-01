#!/usr/bin/env bash
set -euo pipefail
python3 - <<'PY'
import base64, secrets
print('RUST_ZATCA_JOB_SECRET_KEY=' + base64.urlsafe_b64encode(secrets.token_bytes(32)).decode().rstrip('='))
print('RUST_ZATCA_CHECKPOINT_SECRET_KEY=' + base64.urlsafe_b64encode(secrets.token_bytes(32)).decode().rstrip('='))
PY
