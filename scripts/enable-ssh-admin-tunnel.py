#!/usr/bin/env python3
"""Configure an existing CS Fatoora production .env for SSH-only Django admin."""

from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path


DOMAIN = "docs.crescentsphere.com"
TUNNEL_ORIGIN = "http://localhost:18084"


def main() -> None:
    path = Path(sys.argv[1] if len(sys.argv) > 1 else ".env.production")
    lines = path.read_text(encoding="utf-8").splitlines()
    values = {}
    for line in lines:
        if "=" in line and not line.lstrip().startswith("#"):
            key, value = line.split("=", 1)
            if key in values:
                raise SystemExit(f"Duplicate {key} in {path}")
            values[key] = value.strip().strip("\"'")

    if values.get("APP_DOMAIN") != DOMAIN or DOMAIN not in values.get("ALLOWED_HOSTS", "").split(","):
        raise SystemExit(f"This SSH admin listener requires APP_DOMAIN and ALLOWED_HOSTS to use {DOMAIN}")
    if "CSRF_TRUSTED_ORIGINS" not in values:
        raise SystemExit("CSRF_TRUSTED_ORIGINS is missing")

    origins = [item.strip() for item in values["CSRF_TRUSTED_ORIGINS"].split(",") if item.strip()]
    if TUNNEL_ORIGIN not in origins:
        origins.append(TUNNEL_ORIGIN)
    changes = {
        "CSRF_TRUSTED_ORIGINS": ",".join(origins),
        "DOCGEN_SSH_ADMIN_ENABLED": "true",
    }
    output = []
    seen = set()
    for line in lines:
        key = line.split("=", 1)[0] if "=" in line else ""
        if key in changes:
            line = f"{key}={changes[key]}"
            seen.add(key)
        output.append(line)
    for key, value in changes.items():
        if key not in seen:
            output.append(f"{key}={value}")

    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent,
                                     prefix=".env.admin-", delete=False) as temp:
        temp.write("\n".join(output) + "\n")
        temp_path = Path(temp.name)
    os.chmod(temp_path, 0o600)
    os.replace(temp_path, path)
    print("CS Fatoora SSH admin settings updated; no secrets displayed.")


if __name__ == "__main__":
    main()
