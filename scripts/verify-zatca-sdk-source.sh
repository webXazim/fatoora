#!/usr/bin/env bash
set -euo pipefail
root="$(cd "$(dirname "$0")/.." && pwd)"
sdk="$root/vendor/zatca_sdk/zatca-einvoicing-sdk-Java-238-R3.4.8"
required=(
  "$sdk/Apps/zatca-einvoicing-sdk-238-R3.4.8.jar"
  "$sdk/Apps/global.json"
  "$sdk/Configuration/config.json"
  "$sdk/Data/Schemas/xsds/UBL2.1/xsd/maindoc/UBL-Invoice-2.1.xsd"
  "$sdk/Data/Rules/Schematrons/CEN-EN16931-UBL.xsl"
  "$sdk/Data/Rules/Schematrons/20210819_ZATCA_E-invoice_Validation_Rules.xsl"
  "$sdk/LICENSE.txt"
  "$sdk/source-manifest.json"
)
missing=0
for path in "${required[@]}"; do
  if [[ ! -s "$path" ]]; then
    echo "Missing required ZATCA SDK source file: ${path#$root/}" >&2
    missing=1
  fi
done
if [[ "$missing" -ne 0 ]]; then
  cat >&2 <<'EOF'
The Rust ZATCA image cannot be built without the official SDK runtime files.
Restore the SDK under:
  vendor/zatca_sdk/zatca-einvoicing-sdk-Java-238-R3.4.8/
Download the official ZIP through ZATCA's SDK page, then run:
  python3 scripts/install_zatca_sdk.py /path/to/zatca-einvoicing-sdk-Java-238-R3.4.8.zip
For a VPS build, securely transfer the official ZIP to either:
  temp/zatca-einvoicing-sdk-Java-238-R3.4.8.zip
  ../temp/zatca-einvoicing-sdk-Java-238-R3.4.8.zip
The build script installs that staged archive after checking its pinned SHA-256.
Then rerun scripts/build-vps-images.sh.
EOF
  exit 1
fi
if find "$sdk" -type f \( -name '*.key' -o -name '*priv-key*.pem' \) -print -quit | grep -q .; then
  echo "Refusing ZATCA SDK source tree containing private-key material." >&2
  exit 1
fi
python3 - "$sdk" <<'PY'
import hashlib, json, sys
from pathlib import Path
root = Path(sys.argv[1])
global_json = json.loads((root / 'Apps/global.json').read_text(encoding='utf-8'))
manifest = json.loads((root / 'source-manifest.json').read_text(encoding='utf-8'))
if global_json.get('version') != '238-R3.4.8' or manifest.get('sdk') != 'zatca-einvoicing-sdk-Java-238-R3.4.8':
    raise SystemExit('ZATCA SDK bundle version does not match the pinned 238-R3.4.8 runtime')
if manifest.get('archive_sha256') != '91d079b4a6c21c8ed7fb6ec434227409537119cae8b74de34dc150f91793d1f6':
    raise SystemExit('ZATCA SDK source manifest does not match the pinned official archive SHA-256')
digests = manifest.get('runtime_sha256')
if not isinstance(digests, dict) or len(digests) != manifest.get('runtime_file_count'):
    raise SystemExit('ZATCA SDK source manifest has an incomplete runtime file inventory')
actual_files = {str(path.relative_to(root)).replace('\\', '/') for path in root.rglob('*') if path.is_file()}
if actual_files != set(digests) | {'source-manifest.json'}:
    raise SystemExit('ZATCA SDK source tree contains missing or untracked runtime files')
for relative, expected in digests.items():
    path = (root / relative).resolve()
    if not path.is_relative_to(root.resolve()) or not path.is_file():
        raise SystemExit(f'ZATCA SDK runtime file is missing or unsafe: {relative}')
    if hashlib.sha256(path.read_bytes()).hexdigest() != expected:
        raise SystemExit(f'ZATCA SDK runtime file hash mismatch: {relative}')
print('ZATCA SDK source ready: bundle 238 / Java R3.4.8')
PY
