#!/usr/bin/env python3
"""Create or safely complete CS Fatoora's VPS production configuration."""

from __future__ import annotations

import argparse
import base64
from getpass import getpass
import os
from pathlib import Path
import re
import runpy
import secrets
import stat
import subprocess
from tempfile import NamedTemporaryFile
# Release gates also load this script via runpy from outside scripts/.
ensure_auth_mfa_key = runpy.run_path(
    str(Path(__file__).resolve().with_name("auth_env.py"))
)["ensure_auth_mfa_key"]


ROOT = Path(__file__).resolve().parent.parent
DEFAULT_ENV = ROOT / ".env.production"
EXAMPLE_ENV = ROOT / ".env.production.example"
TRUE_VALUES = {"1", "true", "yes", "on"}


def load_lines(path: Path) -> list[str]:
    return path.read_text(encoding="utf-8").splitlines()


def parse_values(lines: list[str]) -> dict[str, str]:
    values: dict[str, str] = {}
    for raw in lines:
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        values[key.strip()] = value.strip().strip('"').strip("'")
    return values


def set_value(lines: list[str], key: str, value: str) -> None:
    pattern = re.compile(rf"^{re.escape(key)}=")
    matches = [index for index, line in enumerate(lines) if pattern.match(line)]
    if not matches:
        lines.append(f"{key}={value}")
        return
    lines[matches[0]] = f"{key}={value}"
    for index in reversed(matches[1:]):
        del lines[index]


def dotenv_literal(value: str) -> str:
    if "\n" in value or "\r" in value:
        raise ValueError("configuration values cannot contain newlines")
    return "'" + value.replace("\\", "\\\\").replace("'", "\\'") + "'"


def unresolved(value: str) -> bool:
    upper = value.upper()
    return (
        not value
        or "REPLACE" in upper
        or "CHANGE_ME" in upper
        or "YOUR_" in upper
        or "EXAMPLE.COM" in upper
    )


def deployment_account_ids() -> tuple[int, int]:
    """Return the invoking deploy account, including when the script runs via sudo."""
    uid = getattr(os, "getuid", lambda: 1000)()
    gid = getattr(os, "getgid", lambda: 1000)()
    sudo_uid = os.environ.get("SUDO_UID", "").strip()
    sudo_gid = os.environ.get("SUDO_GID", "").strip()
    if uid == 0 and sudo_uid.isdecimal() and sudo_gid.isdecimal():
        return int(sudo_uid), int(sudo_gid)
    return uid, gid


def prompt_text(label: str) -> str:
    return input(f"{label} (leave blank to configure later): ").strip()


def prompt_secret(label: str) -> str:
    return getpass(f"{label} (hidden; leave blank to configure later): ").strip()


def write_private(path: Path, contents: str) -> None:
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as file:
        temp_path = Path(file.name)
        try:
            file.write(contents)
            file.close()
            temp_path.chmod(stat.S_IRUSR | stat.S_IWUSR)
            temp_path.replace(path)
        finally:
            temp_path.unlink(missing_ok=True)


def generate_jwt_keypair() -> tuple[str, str]:
    private = subprocess.run(
        ["openssl", "genpkey", "-algorithm", "RSA", "-pkeyopt", "rsa_keygen_bits:3072"],
        capture_output=True, check=True,
    ).stdout
    public = subprocess.run(
        ["openssl", "pkey", "-pubout"], input=private, capture_output=True, check=True,
    ).stdout
    return base64.b64encode(private).decode("ascii"), base64.b64encode(public).decode("ascii")


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Generate safe local secrets and configure CS Fatoora for its VPS domain."
    )
    parser.add_argument("--domain", help="Public hostname without https:// or a path; required for full configuration")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--auth-only", action="store_true", help="Initialize only a missing MFA key; preserve existing keys and all other settings.")
    mode.add_argument("--check-auth", action="store_true", help="Validate the existing MFA key without changing the environment file.")
    parser.add_argument(
        "--cloudflared-version",
        help="Override the reviewed cloudflared Docker tag",
    )
    parser.add_argument("--env-file", type=Path, default=DEFAULT_ENV)
    parser.add_argument("--token-file", type=Path)
    parser.add_argument(
        "--non-interactive",
        action="store_true",
        help="Generate known values only and report external values still required",
    )
    parser.add_argument(
        "--enable-test-plan-activation",
        action="store_true",
        help="Temporarily activate all plan products without payment for acceptance testing",
    )
    args = parser.parse_args()

    if args.auth_only or args.check_auth:
        env_path = args.env_file.resolve()
        if not env_path.is_file():
            parser.error(f"Missing environment file: {env_path}")
        try:
            return ensure_auth_mfa_key(env_path, check_only=args.check_auth)
        except ValueError as error:
            parser.error(str(error))
    if not args.domain:
        parser.error("--domain is required for full configuration")
    domain = args.domain.strip().lower().rstrip(".")
    if not re.fullmatch(r"[a-z0-9](?:[a-z0-9.-]{0,251}[a-z0-9])?", domain):
        parser.error("--domain must be a hostname without a scheme, port, or path")
    if args.cloudflared_version is not None:
        tag = args.cloudflared_version
        if not re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_.-]{0,127}", tag) or tag.lower() == "latest":
            parser.error("--cloudflared-version must be a pinned Docker tag")

    env_path = args.env_file.resolve()
    token_path = args.token_file or env_path.parent / "secrets/cloudflare-tunnel-token"
    if env_path.exists():
        lines = load_lines(env_path)
        # Upgrade-safe merge: carry forward every key introduced by the final
        # production template without overwriting an existing VPS value.
        existing = parse_values(lines)
        example_values = parse_values(load_lines(EXAMPLE_ENV))
        missing = [(key, value) for key, value in example_values.items() if key not in existing]
        if missing:
            lines.append("")
            lines.append("# Added automatically from the current production template.")
            for key, value in missing:
                lines.append(f"{key}={value}")
    else:
        lines = load_lines(EXAMPLE_ENV)

    current = parse_values(lines)
    public_url = f"https://{domain}"
    deploy_uid, deploy_gid = deployment_account_ids()
    admin_origin = (
        ",http://localhost:18084"
        if current.get("DOCGEN_SSH_ADMIN_ENABLED", "").lower() in TRUE_VALUES else ""
    )
    known = {
        "APP_DOMAIN": domain,
        "ALLOWED_HOSTS": domain,
        "CSRF_TRUSTED_ORIGINS": public_url + admin_origin,
        "CORS_ALLOWED_ORIGINS": public_url,
        "DOCGEN_PUBLIC_BASE_URL": public_url,
        "DOCGEN_FRONTEND_BASE_URL": public_url,
        "DEBUG": "false",
        "DJANGO_SETTINGS_MODULE": "config.settings.prod",
        "JWT_ALGORITHM": "RS256",
        "DOCGEN_HOST_UID": str(deploy_uid),
        "DOCGEN_HOST_GID": str(deploy_gid),
    }
    if args.cloudflared_version:
        known["CLOUDFLARED_IMAGE"] = f"cloudflare/cloudflared:{args.cloudflared_version}"
    elif unresolved(current.get("CLOUDFLARED_IMAGE", "")):
        known["CLOUDFLARED_IMAGE"] = "cloudflare/cloudflared:2026.7.2"
    if args.enable_test_plan_activation:
        known["BILLING_TEST_PLAN_ACTIVATION"] = "true"
        if unresolved(current.get("BILLING_BANK_TRANSFER_INSTRUCTIONS", "")):
            known["BILLING_BANK_TRANSFER_INSTRUCTIONS"] = (
                "Payments are disabled during acceptance testing; select a plan to activate access."
            )
    for key, value in known.items():
        set_value(lines, key, value)

    def urlsafe_key32() -> str:
        return base64.urlsafe_b64encode(secrets.token_bytes(32)).decode("ascii").rstrip("=")

    generated = {
        "AUTH_MFA_ENCRYPTION_KEY": lambda: secrets.token_urlsafe(64),
        "SECRET_KEY": lambda: secrets.token_urlsafe(64),
        "DB_PASSWORD": lambda: secrets.token_urlsafe(48),
        "RUST_DELIVERY_SIGNING_KEY": urlsafe_key32,
        "ZATCA_PHASE2_LOCAL_SECRET_ENCRYPTION_KEY": urlsafe_key32,
        "RUST_ZATCA_JOB_SECRET_KEY": urlsafe_key32,
        "RUST_ZATCA_CHECKPOINT_SECRET_KEY": urlsafe_key32,
        "BILLING_PAYPAL_STATE_SECRET": urlsafe_key32,
    }
    for key, generator in generated.items():
        if unresolved(current.get(key, "")):
            set_value(lines, key, generator())

    jwt_keys = ("JWT_SIGNING_KEY_B64", "JWT_VERIFYING_KEY_B64")
    if all(unresolved(current.get(key, "")) for key in jwt_keys):
        try:
            jwt_pair = generate_jwt_keypair()
        except (OSError, subprocess.CalledProcessError):
            parser.error("OpenSSL could not generate the RS256 keypair. Install OpenSSL and rerun setup.")
        for key, value in zip(jwt_keys, jwt_pair):
            set_value(lines, key, value)

    values = parse_values(lines)
    external_prompts = [
        ("CS_MAILER_API_KEY", "CS Mailer production sending key (cs_live_...)", True),
        ("DEFAULT_FROM_EMAIL", "Verified From address, e.g. CS Fatoora <noreply@yourdomain.com>", False),
        ("BACKUP_AGE_RECIPIENT", "Offline age public recipient beginning with age1", False),
    ]
    methods = {
        method.strip().lower().replace("_", "-")
        for method in values.get("BILLING_INVOICE_PAYMENT_METHODS", "").split(",")
    } if values.get("BILLING_PROVIDER_DEFAULT", "").strip().lower() == "invoice" else set()
    if "bank-transfer" in methods:
        external_prompts.append(
            ("BILLING_BANK_TRANSFER_INSTRUCTIONS", "Customer-visible bank name/IBAN and invoice-reference instructions", False)
        )
    if "paypal" in methods:
        external_prompts.extend([
            ("BILLING_PAYPAL_CLIENT_ID", "PayPal live REST app client ID", True),
            ("BILLING_PAYPAL_CLIENT_SECRET", "PayPal live REST app client secret", True),
        ])
    if not args.non_interactive:
        for key, label, secret in external_prompts:
            if unresolved(values.get(key, "")):
                answer = prompt_secret(label) if secret else prompt_text(label)
                if answer:
                    set_value(lines, key, dotenv_literal(answer))
                    values[key] = answer

    write_private(env_path, "\n".join(lines) + "\n")

    token_configured = token_path.is_file() and bool(token_path.read_text(encoding="utf-8").strip())
    if token_configured:
        token_path.chmod(stat.S_IRUSR | stat.S_IWUSR)
    if not token_configured and not args.non_interactive:
        token = prompt_secret("Cloudflare Tunnel token")
        if token:
            if any(character.isspace() for character in token) or "--token" in token:
                print("Cloudflare token was not saved: paste only the raw token, not the Docker command.")
            else:
                write_private(token_path, token + "\n")
                token_configured = True

    final = parse_values(lines)
    remaining = [key for key, _, _ in external_prompts if unresolved(final.get(key, ""))]
    for key in jwt_keys:
        if unresolved(final.get(key, "")):
            remaining.append(f"{key} (restore the missing half of the existing JWT keypair)")
    if "CS_MAILER_API_KEY" not in remaining and not final.get("CS_MAILER_API_KEY", "").startswith("cs_live_"):
        remaining.append("CS_MAILER_API_KEY (must begin with cs_live_)")
    if not final.get("BACKUP_AGE_RECIPIENT", "").startswith("age1"):
        if "BACKUP_AGE_RECIPIENT" not in remaining:
            remaining.append("BACKUP_AGE_RECIPIENT (must begin with age1)")
    if not token_configured:
        remaining.append(str(token_path))
    if final.get("ZATCA_PHASE2_ENABLED", "true").strip().lower() in TRUE_VALUES:
        pin_path = env_path.parent / final.get("ZATCA_PKCS11_PIN_HOST_PATH", "./secrets/zatca-pkcs11-pin")
        if not pin_path.exists() and not pin_path.is_symlink() and not args.non_interactive:
            if getattr(os, "getuid", lambda: 1000)() != 1000:
                print("Run signing PIN setup as the deployment account with UID 1000.")
            else:
                pin = prompt_secret("New ZATCA SoftHSM user PIN to reuse during signing initialization")
                if 8 <= len(pin) <= 255 and all(33 <= ord(character) <= 126 for character in pin):
                    write_private(pin_path, pin + "\n")
                elif pin:
                    print("Signing PIN must have 8–255 printable ASCII characters without spaces.")
        if not pin_path.is_file() or pin_path.is_symlink():
            remaining.append(str(pin_path))

    print(f"Configured known production values for https://{domain}")
    print("Generated application, database, delivery, ZATCA, and RS256 JWT keys where needed.")
    print("No secret values were printed.")
    if remaining:
        print("\nStill required:")
        for item in remaining:
            print(f"  - {item}")
        return 2

    print("\nAll configuration inputs are present. Run: sh manage preflight --config-only")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
