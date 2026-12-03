#!/usr/bin/env python3
"""Rotate one VPS credential under the deployment lock held by manage."""

import argparse
from getpass import getpass
from pathlib import Path
import re
import runpy
import secrets
import subprocess
import sys


ROOT = Path(__file__).resolve().parent.parent
config = runpy.run_path(str(ROOT / "scripts/configure-vps.py"))


def main() -> int:
    parser = argparse.ArgumentParser(description="Rotate a database, JWT, or Cloudflare Tunnel credential.")
    parser.add_argument("credential", choices=("database", "jwt", "tunnel"))
    args = parser.parse_args()
    env = ROOT / ".env.production"
    inputs = ROOT / ".env"
    token_file = ROOT / "secrets/cloudflare-tunnel-token"
    if not env.is_file():
        parser.error("Run sh manage secrets generate and complete initial setup first.")
    for path in (env, inputs, token_file):
        if path.is_symlink() or (path.exists() and not path.is_file()):
            parser.error(f"Expected a regular file at {path.relative_to(ROOT)}.")
    tracked = subprocess.check_output(
        ["git", "ls-files", "--", ".env", ".env.production", "secrets/cloudflare-tunnel-token"],
        cwd=ROOT, text=True,
    )
    if tracked.strip():
        parser.error("Remove credential files from Git before writing new secrets.")

    lines = config["load_lines"](env)
    values = config["parse_values"](lines)
    set_value = config["set_value"]
    write_private = config["write_private"]
    if args.credential == "tunnel":
        if not sys.stdin.isatty() or not sys.stderr.isatty():
            parser.error("Enter the new Cloudflare token from an interactive terminal.")
        domain = values.get("APP_DOMAIN", "")
        if not re.fullmatch(r"[a-z0-9.-]+", domain) or config["unresolved"](domain):
            parser.error("Configure a valid APP_DOMAIN before restarting the connector.")
        compose = ["docker", "compose", "--env-file", str(env), "-f", "docker-compose.vps.yml"]
        subprocess.run([*compose, "config", "--quiet"], cwd=ROOT, check=True)
        token = getpass("New raw token from Cloudflare: ").strip()
        if config["unresolved"](token) or not re.fullmatch(r"[A-Za-z0-9_+/=-]+", token):
            parser.error("Paste only the raw token issued by Cloudflare.")
        input_lines = [
            line for line in (config["load_lines"](inputs) if inputs.is_file() else [])
            if line.partition("=")[0].strip() != "CLOUDFLARE_TUNNEL_TOKEN"
        ]
        set_value(input_lines, "CLOUDFLARE_TUNNEL_TOKEN", token)
        write_private(inputs, "\n".join(input_lines) + "\n")
        write_private(token_file, token + "\n")
        subprocess.run([*compose, "up", "-d", "--no-deps", "--force-recreate", "cloudflared"], cwd=ROOT, check=True)
        status = subprocess.check_output([
            "curl", "--fail", "--silent", "--show-error", "--output", "/dev/null",
            "--write-out", "%{http_code}",
            "--retry", "12", "--retry-all-errors", "--retry-delay", "5", "--max-time", "8",
            "--user-agent", "Docgen-Production-Readiness/1.0", "--header", "Cache-Control: no-cache",
            f"https://{domain}/readyz",
        ], cwd=ROOT, text=True)
        if status != "200":
            print("The token was saved, but public readiness did not return HTTP 200.", file=sys.stderr)
            return 1
        print("Tunnel token updated and public readiness passed. Verify the connector in Cloudflare.")
        return 0

    if args.credential == "database":
        set_value(lines, "DB_PASSWORD", secrets.token_urlsafe(48))
        message = "Database password staged. Run sh manage deploy to back up and apply the PostgreSQL password rotation."
    else:
        private, public = config["generate_jwt_keypair"]()
        set_value(lines, "JWT_SIGNING_KEY_B64", private)
        set_value(lines, "JWT_VERIFYING_KEY_B64", public)
        message = "JWT keypair staged. Run sh manage deploy to apply it. Tokens signed with the previous key will stop working."
    write_private(env, "\n".join(lines) + "\n")
    print(message)
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (OSError, subprocess.CalledProcessError):
        print("Rotation command failed. Check VPS prerequisites and service health before retrying.", file=sys.stderr)
        raise SystemExit(1)
