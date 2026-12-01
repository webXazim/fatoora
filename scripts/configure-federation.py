#!/usr/bin/env python3
from __future__ import annotations

import argparse
from datetime import datetime, timezone
from getpass import getpass
import os
from pathlib import Path
import shutil
import subprocess
import sys


ROOT = Path(__file__).resolve().parent.parent
DEFAULT_ENV_PATH = ROOT / ".env.production"


def load_lines(path: Path) -> tuple[list[str], dict[str, str]]:
    lines = path.read_text(encoding="utf-8").splitlines()
    values: dict[str, str] = {}
    for raw in lines:
        line = raw.strip()
        if line and not line.startswith("#") and "=" in line:
            key, value = line.split("=", 1)
            values[key.strip()] = value.strip().strip('"').strip("'")
    return lines, values


def write_values(path: Path, lines: list[str], updates: dict[str, str]) -> None:
    remaining = dict(updates)
    output: list[str] = []
    for raw in lines:
        stripped = raw.strip()
        if stripped and not stripped.startswith("#") and "=" in stripped:
            key = stripped.split("=", 1)[0].strip()
            if key in updates:
                output.append(f"{key}={updates[key]}")
                remaining.pop(key, None)
                continue
        output.append(raw)
    if remaining:
        if output and output[-1]:
            output.append("")
        output.append("# Docs <-> Connect cross-account sign-in")
        output.extend(f"{key}={value}" for key, value in remaining.items())
    path.write_text("\n".join(output) + "\n", encoding="utf-8")
    if os.name != "nt":
        path.chmod(0o600)


def generate_rsa_private_key() -> str:
    if shutil.which("openssl") is None:
        raise RuntimeError("openssl is required to generate OIDC_RSA_PRIVATE_KEY")
    result = subprocess.run(
        ["openssl", "genpkey", "-algorithm", "RSA", "-pkeyopt", "rsa_keygen_bits:4096"],
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode != 0 or "BEGIN PRIVATE KEY" not in result.stdout:
        raise RuntimeError("OpenSSL could not generate the 4096-bit federation key")
    return result.stdout.strip().replace("\r", "").replace("\n", "\\n")


def usable_secret(value: str, minimum: int = 1) -> bool:
    normalized = value.strip()
    return len(normalized) >= minimum and "REPLACE" not in normalized.upper()


def main() -> int:
    parser = argparse.ArgumentParser(description="Enable or disable Docs <-> Connect cross-account sign-in.")
    parser.add_argument("--env-file", type=Path, default=DEFAULT_ENV_PATH)
    parser.add_argument("--disable", action="store_true")
    parser.add_argument("--prepare-provider", action="store_true")
    parser.add_argument("--repair-urls", action="store_true", help="Repair production URLs without changing credentials, keys, or enabled state.")
    parser.add_argument("--client-id", default="")
    parser.add_argument("--client-secret", default="")
    parser.add_argument("--credentials-file", type=Path)
    parser.add_argument("--messenger-domain", default="connect.crescentsphere.com")
    args = parser.parse_args()

    env_path = args.env_file.resolve()
    if not env_path.is_file():
        print(f"FAIL: environment file not found: {env_path}", file=sys.stderr)
        return 1
    lines, values = load_lines(env_path)

    credentials: dict[str, str] = {}
    if args.credentials_file:
        credentials_path = args.credentials_file.resolve()
        if not credentials_path.is_file():
            print(f"FAIL: credentials file not found: {credentials_path}", file=sys.stderr)
            return 1
        if os.name != "nt" and credentials_path.stat().st_mode & 0o077:
            print("FAIL: credentials file must have mode 600.", file=sys.stderr)
            return 1
        _, credentials = load_lines(credentials_path)

    timestamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    backup_path = env_path.with_name(f"{env_path.name}.pre-federation-{timestamp}.bak")
    shutil.copy2(env_path, backup_path)
    if os.name != "nt":
        backup_path.chmod(0o600)

    if args.disable:
        write_values(env_path, lines, {"FEDERATION_ENABLED": "False"})
        print("Cross-account sign-in disabled. The button will be hidden after the web service is restarted.")
        print(f"Private backup: {backup_path}")
        return 0

    if args.repair_urls:
        write_values(env_path, lines, {
            "FEDERATION_ISSUER": "https://docs.crescentsphere.com",
            "FEDERATION_PEER_AUTHORIZE_URL": "https://connect.crescentsphere.com/o/authorize/",
            "FEDERATION_PEER_TOKEN_URL": "https://connect.crescentsphere.com/o/token/",
            "FEDERATION_PEER_USERINFO_URL": "https://connect.crescentsphere.com/api/v1/accounts/federation/userinfo/",
            "FEDERATION_CALLBACK_URL": "https://docs.crescentsphere.com/api/v1/auth/federation/callback/",
            "FEDERATION_FRONTEND_CALLBACK_URL": "https://docs.crescentsphere.com/auth/messenger/callback",
        })
        print("Docs federation URLs repaired. Credentials, keys and enabled state were preserved.")
        print(f"Private backup: {backup_path}")
        return 0

    if args.prepare_provider:
        oidc_private_key = values.get("OIDC_RSA_PRIVATE_KEY", "").strip()
        if not usable_secret(oidc_private_key, 64):
            print("Generating a new 4096-bit Docs OIDC provider key...")
            try:
                oidc_private_key = generate_rsa_private_key()
            except RuntimeError as exc:
                print(f"FAIL: {exc}", file=sys.stderr)
                return 1
        write_values(env_path, lines, {
            "FEDERATION_ENABLED": "False",
            "OIDC_RSA_PRIVATE_KEY": oidc_private_key,
        })
        print("Docs provider key is ready; federation remains disabled until peer credentials are installed.")
        print(f"Private backup: {backup_path}")
        return 0

    client_id = args.client_id.strip() or credentials.get("FEDERATION_PEER_CLIENT_ID", "").strip() or values.get("FEDERATION_PEER_CLIENT_ID", "").strip()
    if not usable_secret(client_id):
        client_id = input("Messenger-issued OAuth client ID: ").strip()
    client_secret = args.client_secret.strip() or credentials.get("FEDERATION_PEER_CLIENT_SECRET", "").strip() or values.get("FEDERATION_PEER_CLIENT_SECRET", "").strip()
    if not usable_secret(client_secret, 16):
        client_secret = getpass("Messenger-issued OAuth client secret: ").strip()
    if not usable_secret(client_id) or not usable_secret(client_secret, 16):
        print("FAIL: a valid Messenger-issued client ID and client secret are required.", file=sys.stderr)
        return 1

    app_domain = "docs.crescentsphere.com"
    if not app_domain or "/" in app_domain or ":" in app_domain:
        print("FAIL: APP_DOMAIN must be a hostname such as docs.crescentsphere.com.", file=sys.stderr)
        return 1
    messenger_domain = args.messenger_domain.strip().lower()
    if not messenger_domain or "/" in messenger_domain or ":" in messenger_domain:
        print("FAIL: --messenger-domain must be a hostname.", file=sys.stderr)
        return 1

    oidc_private_key = values.get("OIDC_RSA_PRIVATE_KEY", "").strip()
    generated_key = False
    if not usable_secret(oidc_private_key, 64):
        print("Generating a new 4096-bit Docs OIDC provider key...")
        try:
            oidc_private_key = generate_rsa_private_key()
        except RuntimeError as exc:
            print(f"FAIL: {exc}", file=sys.stderr)
            return 1
        generated_key = True

    updates = {
        "FEDERATION_ENABLED": "True",
        "FEDERATION_ISSUER": f"https://{app_domain}",
        "FEDERATION_PEER_PROVIDER": "messenger",
        "FEDERATION_PEER_AUTHORIZE_URL": f"https://{messenger_domain}/o/authorize/",
        "FEDERATION_PEER_TOKEN_URL": f"https://{messenger_domain}/o/token/",
        "FEDERATION_PEER_USERINFO_URL": f"https://{messenger_domain}/api/v1/accounts/federation/userinfo/",
        "FEDERATION_PEER_CLIENT_ID": client_id,
        "FEDERATION_PEER_CLIENT_SECRET": client_secret,
        "FEDERATION_CALLBACK_URL": f"https://{app_domain}/api/v1/auth/federation/callback/",
        "FEDERATION_FRONTEND_CALLBACK_URL": f"https://{app_domain}/auth/messenger/callback",
        "OIDC_RSA_PRIVATE_KEY": oidc_private_key,
    }
    write_values(env_path, lines, updates)
    print("Docs <-> Connect cross-account sign-in is enabled in .env.production.")
    print("The client secret and private key were not printed.")
    if generated_key:
        print("A new Docs OIDC provider key was generated.")
    print(f"Private backup: {backup_path}")
    print("Restart/redeploy Docs, then verify /api/v1/auth/federation/status/ returns {\"enabled\":true}.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
