#!/usr/bin/env bash
set -euo pipefail
# Isolated candidate-image gate; never mount or modify the production volume.
backend="${1:?Pass the backend image}"
runtime="${2:?Pass the Rust runtime image}"
volume="docgen-letterhead-gate-$(date +%s)-$$"
docker volume create "$volume" >/dev/null
trap 'docker volume rm "$volume" >/dev/null' EXIT
docker run --rm --network none --cap-drop ALL \
  --cap-add CHOWN --cap-add FOWNER --cap-add FSETID --cap-add DAC_OVERRIDE --user 0:0 \
  --mount "type=volume,source=$volume,target=/app/media" \
  --entrypoint python "$backend" scripts/prepare-document-media.py
docker run --rm --network none --cap-drop ALL \
  --cap-add CHOWN --cap-add FOWNER --cap-add FSETID --cap-add DAC_OVERRIDE --cap-add SETUID --cap-add SETGID --user 0:0 \
  --mount "type=volume,source=$volume,target=/app/media" \
  --entrypoint python "$backend" tests/test_document_media_storage.py
docker run --rm --network none --cap-drop ALL --group-add 1000 \
  --mount "type=volume,source=$volume,target=/app/media" \
  --entrypoint /usr/local/bin/docgen-runtime-api "$runtime" probe-letterhead-storage
echo "Candidate letterhead storage passed with the non-root runtime identity."
