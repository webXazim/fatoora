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
# Release gates also load this script via runpy from outside scripts/.
ensure_auth_mfa_key = runpy.run_path(
    str(Path(__file__).resolve().with_name("auth_env.py"))
)["ensure_auth_mfa_key"]


ROOT = Path(__file__).resolve().parent.parent
DEFAULT_ENV = ROOT / ".env.production"
EXAMPLE_ENV = ROOT / ".env.production.example"
DEFAULT_TOKEN = ROOT / "secrets" / "cloudflare-tunnel-token"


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
        default="2026.7.2",
        help="Reviewed cloudflared Docker tag",
    )
    parser.add_argument("--env-file", type=Path, default=DEFAULT_ENV)
    parser.add_argument("--token-file", type=Path, default=DEFAULT_TOKEN)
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
    if args.cloudflared_version.strip().lower() == "latest":
        parser.error("--cloudflared-version cannot be latest")

    env_path = args.env_file.resolve()
    token_path = args.token_file.resolve()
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
    known = {
        "APP_DOMAIN": domain,
        "CLOUDFLARED_IMAGE": f"cloudflare/cloudflared:{args.cloudflared_version}",
        "ALLOWED_HOSTS": domain,
        "CSRF_TRUSTED_ORIGINS": f"{public_url},http://localhost:18084",
        "DOCGEN_SSH_ADMIN_ENABLED": "true",
        "CORS_ALLOWED_ORIGINS": public_url,
        "DOCGEN_PUBLIC_BASE_URL": public_url,
        "DOCGEN_FRONTEND_BASE_URL": public_url,
        "DEBUG": "false",
        "DJANGO_SETTINGS_MODULE": "config.settings.prod",
        "JWT_ALGORITHM": "RS256",
        "BILLING_PROVIDER_DEFAULT": "invoice",
        "BILLING_INVOICE_PAYMENT_METHODS": "bank-transfer",
        "BILLING_PAYPAL_API_BASE_URL": "https://api-m.paypal.com",
        "BILLING_PAYPAL_EXPECT_LIVE": "true",
        "DOCGEN_HOST_UID": str(deploy_uid),
        "DOCGEN_HOST_GID": str(deploy_gid),
    }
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
        "AUTH_MFA_ENCRYPTION_KEY": (32, lambda: secrets.token_urlsafe(64)),
        "SECRET_KEY": (64, lambda: secrets.token_urlsafe(64)),
        "DB_PASSWORD": (32, lambda: secrets.token_urlsafe(48)),
        "RUST_DELIVERY_SIGNING_KEY": (40, urlsafe_key32),
        "ZATCA_PHASE2_LOCAL_SECRET_ENCRYPTION_KEY": (40, urlsafe_key32),
        "RUST_ZATCA_JOB_SECRET_KEY": (40, urlsafe_key32),
        "RUST_ZATCA_CHECKPOINT_SECRET_KEY": (40, urlsafe_key32),
        "BILLING_PAYPAL_STATE_SECRET": (32, urlsafe_key32),
    }
    for key, (minimum, generator) in generated.items():
        value = current.get(key, "")
        if unresolved(value) or len(value) < minimum:
            set_value(lines, key, generator())

    values = parse_values(lines)
    external_prompts = [
        ("EMAIL_HOST", "SMTP hostname", False),
        ("EMAIL_HOST_USER", "SMTP username", False),
        ("EMAIL_HOST_PASSWORD", "SMTP password", True),
        ("DEFAULT_FROM_EMAIL", "Verified From address, e.g. CS Fatoora <noreply@yourdomain.com>", False),
        ("BACKUP_AGE_RECIPIENT", "Offline age public recipient beginning with age1", False),
        ("BILLING_BANK_TRANSFER_INSTRUCTIONS", "Customer-visible bank name/IBAN and invoice-reference instructions", False),
    ]
    if "paypal" in {method.strip().lower() for method in values.get("BILLING_INVOICE_PAYMENT_METHODS", "").split(",")}:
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

    env_path.parent.mkdir(parents=True, exist_ok=True)
    env_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    env_path.chmod(stat.S_IRUSR | stat.S_IWUSR)

    token_path.parent.mkdir(parents=True, exist_ok=True)
    token_configured = token_path.is_file() and bool(token_path.read_text(encoding="utf-8").strip())
    if token_configured:
        token_path.chmod(stat.S_IRUSR | stat.S_IWUSR)
    if not token_configured and not args.non_interactive:
        token = prompt_secret("Cloudflare Tunnel token")
        if token:
            if any(character.isspace() for character in token) or "--token" in token:
                print("Cloudflare token was not saved: paste only the raw token, not the Docker command.")
            else:
                token_path.write_text(token + "\n", encoding="utf-8")
                token_path.chmod(stat.S_IRUSR | stat.S_IWUSR)
                token_configured = True

    final = parse_values(lines)
    remaining = [key for key, _, _ in external_prompts if unresolved(final.get(key, ""))]
    for key in ("JWT_SIGNING_KEY_B64", "JWT_VERIFYING_KEY_B64"):
        if unresolved(final.get(key, "")):
            remaining.append(f"{key} (run ./scripts/generate-jwt-rs256-keypair.sh)")
    if not final.get("BACKUP_AGE_RECIPIENT", "").startswith("age1"):
        if "BACKUP_AGE_RECIPIENT" not in remaining:
            remaining.append("BACKUP_AGE_RECIPIENT (must begin with age1)")
    if not token_configured:
        remaining.append("secrets/cloudflare-tunnel-token")

    print(f"Configured known production values for https://{domain}")
    print("Generated independent application/database, delivery, and ZATCA envelope keys where needed; JWT uses the separate RS256 keypair generator.")
    print("No secret values were printed.")
    if remaining:
        print("\nStill required:")
        for item in remaining:
            print(f"  - {item}")
        return 2

    print("\nAll configuration inputs are present. Run: python3 scripts/vps_preflight.py")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
