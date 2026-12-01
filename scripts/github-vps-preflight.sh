#!/usr/bin/env bash
set -euo pipefail
root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$root"

bad=0
for path in .env test_db.sqlite3 db.sqlite3 frontend/fatoora.zip media secrets backups staticfiles .deployment-state; do
  if [[ -e "$path" ]]; then
    echo "ERROR: runtime/private path present: $path" >&2
    bad=1
  fi
done

if find . -type f \( -name '*.pem' -o -name '*.p12' -o -name '*.pfx' \) -not -path './tests/*' -print -quit | grep -q .; then
  echo "ERROR: private certificate/key-like file present outside tests." >&2
  bad=1
fi

if [[ -d .git ]]; then
  tracked_bad="$(git ls-files | grep -E '(^|/)(\.env$|media/|secrets/|backups/|staticfiles/|\.deployment-state/|.*\.sqlite3$|frontend/fatoora\.zip$)' || true)"
  if [[ -n "$tracked_bad" ]]; then
    echo "ERROR: private/runtime files are tracked by Git:" >&2
    echo "$tracked_bad" >&2
    bad=1
  fi
fi

if [[ "$bad" -ne 0 ]]; then
  exit 1
fi

echo "GitHub/VPS source preflight: OK"
