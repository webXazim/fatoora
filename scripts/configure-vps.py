#!/usr/bin/env python3
"""Create or safely complete CS Fatoora's VPS production configuration."""

from __future__ import annotations

import argparse
import base64
from getpass import getpass
import json
import os
from pathlib import Path
import re
import runpy
import secrets
import shutil
import stat
import subprocess
import sys
from tempfile import NamedTemporaryFile
# Release gates also load this script via runpy from outside scripts/.
ensure_auth_mfa_key = runpy.run_path(
    str(Path(__file__).resolve().with_name("auth_env.py"))
)["ensure_auth_mfa_key"]


ROOT = Path(__file__).resolve().parent.parent
DEFAULT_ENV = ROOT / ".env.production"
EXAMPLE_ENV = ROOT / ".env.production.example"
VPS_INPUT_TEMPLATE = ROOT / ".env.vps.example"
DEFAULT_DOMAIN = "fatoora.crescentsphere.com"
TRUE_VALUES = {"1", "true", "yes", "on"}
LEGACY_MODE_KEYS = {"FATOORA_PREVIEW_MODE", "FATOORA_PREVIEW_PHASE2"}
RETIRED_RUNTIME_KEYS = {"CLOUDFLARE_TUNNEL_TOKEN", "STORAGE_BACKEND"}


def load_lines(path: Path) -> list[str]:
    return path.read_text(encoding="utf-8").splitlines()


def parse_assignments(lines: list[str]) -> dict[str, str]:
    values: dict[str, str] = {}
    for raw in lines:
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        values[key.strip()] = value.strip()
    return values


def parse_values(lines: list[str]) -> dict[str, str]:
    return {key: value.strip('"').strip("'") for key, value in parse_assignments(lines).items()}


def legacy_mode(values: dict[str, str]) -> str:
    if values.get("FATOORA_PREVIEW_MODE", "false").lower() not in TRUE_VALUES:
        return "production"
    return "connected-test" if values.get("FATOORA_PREVIEW_PHASE2", "false").lower() in TRUE_VALUES else "preview"


def set_value(lines: list[str], key: str, value: str) -> None:
    pattern = re.compile(rf"^\s*{re.escape(key)}\s*=")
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
    parser.add_argument("--domain", help=f"Public hostname, defaulting to the current deployment or {DEFAULT_DOMAIN}")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--auth-only", action="store_true", help="Initialize only a missing MFA key; preserve existing keys and all other settings.")
    mode.add_argument("--check-auth", action="store_true", help="Validate the existing MFA key without changing the environment file.")
    mode.add_argument("--generate-only", action="store_true", help="Initialize local keys without requiring external deployment inputs.")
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
    if args.cloudflared_version is not None:
        tag = args.cloudflared_version
        if not re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_.-]{0,127}", tag) or tag.lower() == "latest":
            parser.error("--cloudflared-version must be a pinned Docker tag")

    env_path = args.env_file.resolve()
    if args.generate_only and env_path == DEFAULT_ENV and (not env_path.is_file() or not env_path.stat().st_size):
        previous_deploy = ROOT / "releases/deploy-state-latest.json"
        docker = shutil.which("docker")
        existing_db = docker and subprocess.run(
            [docker, "volume", "inspect", "cs-fatoora_postgres_data"],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False,
        ).returncode == 0
        if previous_deploy.is_file() or existing_db:
            parser.error("Restore the original .env.production from backup before initializing this existing deployment.")
    token_path = args.token_file or env_path.parent / "secrets/cloudflare-tunnel-token"
    input_path = env_path.with_name(".env")
    if input_path == env_path:
        parser.error("Use .env for deploy inputs and .env.production for generated runtime configuration.")
    if input_path.is_symlink() or (input_path.exists() and not input_path.is_file()):
        parser.error(".env must be a regular deployment input file.")
    template = load_lines(EXAMPLE_ENV)
    input_lines = []
    if input_path.is_file():
        input_path.chmod(stat.S_IRUSR | stat.S_IWUSR)
        input_lines = load_lines(input_path)
    inputs = parse_values(input_lines)
    is_vps_input = inputs.get("DJANGO_SETTINGS_MODULE", "config.settings.prod") == "config.settings.prod"
    interactive = not (args.non_interactive or args.generate_only) and sys.stdin.isatty() and sys.stderr.isatty()
    if env_path.exists():
        lines = load_lines(env_path)
        # Upgrade-safe merge: carry forward every key introduced by the final
        # production template without overwriting an existing VPS value.
        existing = parse_values(lines)
        example_values = parse_values(load_lines(EXAMPLE_ENV))
        missing = [
            (key, value) for key, value in example_values.items()
            if key not in existing and key != "CLOUDFLARE_TUNNEL_TOKEN"
        ]
        if missing:
            lines.append("")
            lines.append("# Added automatically from the current production template.")
            for key, value in missing:
                lines.append(f"{key}={value}")
    else:
        lines = template.copy()
        if is_vps_input:
            for key, value in parse_values(template).items():
                override = inputs.get(key, "")
                if override != value and not unresolved(override):
                    if key not in {"CLOUDFLARE_TUNNEL_TOKEN", "ZATCA_PHASE2_ALLOW_LIVE_TRANSPORT"}:
                        set_value(lines, key, dotenv_literal(override))

    lines = [line for line in lines if line.partition("=")[0].strip() not in RETIRED_RUNTIME_KEYS]

    current = parse_values(lines)
    mode = inputs.get("FATOORA_MODE", legacy_mode(inputs if LEGACY_MODE_KEYS & inputs.keys() else current)).lower()
    if mode not in {"production", "preview", "connected-test"}:
        parser.error("FATOORA_MODE in .env must be production, preview, or connected-test.")
    preview = mode != "production"
    preview_phase2 = mode == "connected-test"
    was_preview = current.get("FATOORA_PREVIEW_MODE", "false").lower() in TRUE_VALUES
    if preview and current.get("ZATCA_PHASE2_ALLOW_LIVE_TRANSPORT", "false").lower() in TRUE_VALUES:
        parser.error("Preview mode cannot be enabled while live ZATCA transport is configured.")
    deploy_state = env_path.parent / "releases/deploy-state-latest.json"
    if preview and deploy_state.is_file():
        try:
            deployed_preview = json.loads(deploy_state.read_text(encoding="utf-8")).get("preview") is True
        except (OSError, ValueError):
            deployed_preview = False
        if not deployed_preview:
            parser.error("Preview mode is for initial deployment. It cannot downgrade a deployed production environment.")
    current_domain = inputs.get("APP_DOMAIN") or current.get("APP_DOMAIN", "")
    domain = args.domain or (DEFAULT_DOMAIN if unresolved(current_domain) else current_domain)
    domain = domain.strip().lower().rstrip(".")
    if not re.fullmatch(r"[a-z0-9](?:[a-z0-9.-]{0,251}[a-z0-9])?", domain):
        parser.error("--domain must be a hostname without a scheme, port, or path")
    public_url = f"https://{domain}"
    deploy_uid, deploy_gid = deployment_account_ids()
    admin_origin = (
        ",http://localhost:18084"
        if current.get("DOCGEN_SSH_ADMIN_ENABLED", "").lower() in TRUE_VALUES else ""
    )
    known = {
        "FATOORA_PREVIEW_MODE": str(preview).lower(),
        "FATOORA_PREVIEW_PHASE2": str(preview_phase2).lower(),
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
    if preview:
        known.update(
            ZATCA_PHASE2_ENABLED=str(preview_phase2).lower(),
            ZATCA_PHASE2_RUNTIME_MODE="development",
            ZATCA_PHASE2_ALLOW_LIVE_TRANSPORT="false",
            ZATCA_PHASE2_PRODUCTION_BASE_URL="",
            BILLING_PROVIDER_DEFAULT="invoice",
            BILLING_INVOICE_PAYMENT_METHODS="",
            BILLING_TEST_PLAN_ACTIVATION="true",
        )
    elif was_preview:
        known.update(
            ZATCA_PHASE2_ENABLED="true",
            ZATCA_PHASE2_RUNTIME_MODE="production",
            ZATCA_PHASE2_PRODUCTION_BASE_URL=parse_values(template)["ZATCA_PHASE2_PRODUCTION_BASE_URL"],
            BILLING_INVOICE_PAYMENT_METHODS="bank-transfer",
            BILLING_TEST_PLAN_ACTIVATION="false",
        )
    cloudflared_image = current.get("CLOUDFLARED_IMAGE", "").strip()
    _, tag_separator, cloudflared_tag = cloudflared_image.rsplit("/", 1)[-1].rpartition(":")
    if args.cloudflared_version:
        known["CLOUDFLARED_IMAGE"] = f"cloudflare/cloudflared:{args.cloudflared_version}"
    elif unresolved(cloudflared_image) or not tag_separator or cloudflared_tag.lower() in {"", "latest"}:
        known["CLOUDFLARED_IMAGE"] = parse_values(template)["CLOUDFLARED_IMAGE"]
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
    ]
    if not preview:
        external_prompts.append(("BACKUP_AGE_RECIPIENT", "Offline age public recipient beginning with age1", False))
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
    for key, label, secret in external_prompts:
        answer = inputs.get(key, "")
        if unresolved(answer):
            answer = ""
        if not answer and interactive and unresolved(values.get(key, "")):
            answer = prompt_secret(label) if secret else prompt_text(label)
        if answer:
            set_value(lines, key, dotenv_literal(answer))

    if token_path.is_symlink() or (token_path.exists() and not token_path.is_file()):
        parser.error("The Cloudflare tunnel secret must be a regular file.")
    previous_token = token_path.read_text(encoding="utf-8").strip() if token_path.is_file() else ""
    token = inputs.get("CLOUDFLARE_TUNNEL_TOKEN", "")
    if not token and not previous_token and interactive:
        token = prompt_secret("Cloudflare Tunnel token")
    if token and (unresolved(token) or any(character.isspace() for character in token) or "--token" in token):
        parser.error("CLOUDFLARE_TUNNEL_TOKEN must contain only the raw token from Cloudflare.")
    contents = "\n".join(lines) + "\n"
    if not env_path.is_file() or env_path.read_text(encoding="utf-8") != contents:
        write_private(env_path, contents)
    else:
        env_path.chmod(stat.S_IRUSR | stat.S_IWUSR)
    if token and token != previous_token:
        write_private(token_path, token + "\n")
    elif previous_token:
        token_path.chmod(stat.S_IRUSR | stat.S_IWUSR)

    final = parse_values(lines)
    if is_vps_input:
        operator_lines = load_lines(VPS_INPUT_TEMPLATE)
        operator_keys = parse_values(operator_lines).keys()
        old_assignments = parse_assignments(input_lines)
        for key in operator_keys & old_assignments.keys():
            if not unresolved(inputs[key]):
                set_value(operator_lines, key, old_assignments[key])
        set_value(operator_lines, "FATOORA_MODE", mode)
        set_value(operator_lines, "APP_DOMAIN", domain)

        defaults = parse_values(template)
        custom_overrides = {
            key: old_assignments[key] for key in inputs.keys() - operator_keys - LEGACY_MODE_KEYS - RETIRED_RUNTIME_KEYS
            if not unresolved(inputs[key]) and inputs[key] not in {defaults.get(key), final.get(key)}
        }
        if custom_overrides:
            archive = input_path.with_name(".env.vps-overrides")
            if archive.is_symlink() or (archive.exists() and not archive.is_file()):
                parser.error("Expected a regular .env.vps-overrides file for previous custom settings.")
            archived = load_lines(archive) if archive.is_file() else ["# Previous custom settings for manual review."]
            for key in sorted(custom_overrides):
                set_value(archived, key, custom_overrides[key])
            write_private(archive, "\n".join(archived) + "\n")
            print("Saved previous custom settings for review in .env.vps-overrides.")
        if operator_lines != input_lines:
            write_private(input_path, "\n".join(operator_lines) + "\n")
    remaining = [key for key, _, _ in external_prompts if unresolved(final.get(key, ""))]
    missing_jwt_keys = [key for key in jwt_keys if unresolved(final.get(key, ""))]
    remaining.extend(f"{key} (restore the missing half of the existing JWT keypair)" for key in missing_jwt_keys)
    if "CS_MAILER_API_KEY" not in remaining and not final.get("CS_MAILER_API_KEY", "").startswith("cs_live_"):
        remaining.append("CS_MAILER_API_KEY (must begin with cs_live_)")
    if not preview and not final.get("BACKUP_AGE_RECIPIENT", "").startswith("age1"):
        if "BACKUP_AGE_RECIPIENT" not in remaining:
            remaining.append("BACKUP_AGE_RECIPIENT (must begin with age1)")
    if not token and not previous_token:
        remaining.append("CLOUDFLARE_TUNNEL_TOKEN in .env")
    if final.get("ZATCA_PHASE2_ENABLED", "true").strip().lower() in TRUE_VALUES:
        pin_path = env_path.parent / final.get("ZATCA_PKCS11_PIN_HOST_PATH", "./secrets/zatca-pkcs11-pin")
        if not pin_path.exists() and not pin_path.is_symlink() and interactive:
            if getattr(os, "getuid", lambda: 1000)() != 1000:
                print("Run signing PIN setup as the deployment account with UID 1000.")
            else:
                pin = prompt_secret("New ZATCA SoftHSM user PIN to reuse during signing initialization")
                if 8 <= len(pin) <= 255 and all(33 <= ord(character) <= 126 for character in pin):
                    write_private(pin_path, pin + "\n")
                elif pin:
                    print("Signing PIN must have 8–255 printable ASCII characters without spaces.")
        if not pin_path.is_file() or pin_path.is_symlink():
            remaining.append(f"SoftHSM signing PIN (run sh manage deploy interactively to set {pin_path})")

    print(f"Configured known production values for https://{domain}")
    print("Generated application, database, delivery, ZATCA, and RS256 JWT keys where needed.")
    print("No secret values were printed.")
    if preview:
        print("Preview mode. Before production, configure encrypted backups and billing, and complete Phase 2 acceptance.")
    if remaining:
        print("\nStill required before deployment:")
        for item in remaining:
            print(f"  - {item}")
        if args.generate_only and not missing_jwt_keys:
            print("\nLocal secrets are ready. Configure the remaining inputs and run sh manage deploy.")
            return 0
        return 2

    print("All required configuration inputs are present.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
