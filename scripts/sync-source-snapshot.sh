#!/usr/bin/env bash
set -euo pipefail

if [[ $# -ne 2 ]]; then
  echo "Usage: $0 <snapshot-dir> <existing-git-clone>" >&2
  exit 2
fi

SRC="$(cd "$1" && pwd)"
DST="$(cd "$2" && pwd)"

if [[ ! -d "$DST/.git" ]]; then
  echo "Destination must be an existing Git clone containing .git" >&2
  exit 2
fi

if ! command -v rsync >/dev/null 2>&1; then
  echo "rsync is required" >&2
  exit 2
fi

rsync -a --delete \
  --exclude='.git/' \
  --exclude='.env' \
  --exclude='.env.local' \
  --exclude='.env.production' \
  --exclude='.env.development' \
  --exclude='.env.test' \
  --exclude='media/' \
  --exclude='uploads/' \
  --exclude='backups/' \
  --exclude='secrets/' \
  --exclude='staticfiles/' \
  --exclude='vendor/' \
  --exclude='.deployment-state/' \
  --exclude='releases/' \
  --exclude='node_modules/' \
  --exclude='target/' \
  --exclude='dist/' \
  "$SRC/" "$DST/"

echo "Source synchronized. Review with:"
echo "  cd '$DST' && git status && git diff"
