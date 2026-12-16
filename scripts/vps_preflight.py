#!/usr/bin/env python3
from __future__ import annotations

import argparse
import base64
import binascii
import json
import os
from pathlib import Path
import re
import runpy
import shutil
import stat
import subprocess
import sys
# Release gates also load this script via runpy from outside scripts/.
ensure_auth_mfa_key = runpy.run_path(
    str(Path(__file__).resolve().with_name("auth_env.py"))
)["ensure_auth_mfa_key"]


ROOT = Path(__file__).resolve().parent.parent
ENV_PATH = ROOT / ".env.production"
TOKEN_PATH = ROOT / "secrets" / "cloudflare-tunnel-token"
COMPOSE_PATH = ROOT / "docker-compose.vps.yml"


def load_env(path: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    for raw_line in path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        values[key.strip()] = value.strip().strip('"').strip("'")
    return values


def file_is_private(path: Path) -> bool:
    if os.name == "nt":
        return True
    return not bool(stat.S_IMODE(path.stat().st_mode) & 0o077)


def signing_activation_failures(env: dict[str, str], root: Path = ROOT) -> list[str]:
    """Validate the mounted activation boundary without returning secret contents."""
    failures: list[str] = []
    if env.get('RUST_ZATCA_SIGNER_BACKEND', 'pkcs11').strip() != 'pkcs11':
        failures.append('Phase 2 deployment requires the non-exportable pkcs11 signing backend')
    path = Path(env.get('ZATCA_PKCS11_PIN_HOST_PATH', './secrets/zatca-pkcs11-pin'))
    if not path.is_absolute():
        path = root / path
    try:
        if path.is_symlink() or not path.is_file() or path.stat().st_size > 1024:
            raise ValueError
        info = path.stat()
        if os.name != 'nt' and (stat.S_IMODE(info.st_mode) not in {0o400, 0o600} or info.st_uid != 1000):
            raise ValueError
        activation = path.read_bytes().strip()
        if not 8 <= len(activation) <= 255 or any(byte < 33 or byte > 126 for byte in activation):
            raise ValueError
    except (OSError, ValueError):
        failures.append('Signing activation file must be a regular private file owned by UID 1000 (mode 0400/0600), with 8–255 printable ASCII characters')
    return failures


def host_memory_mb() -> int:
    try:
        for raw in Path('/proc/meminfo').read_text(encoding='utf-8').splitlines():
            if raw.startswith('MemTotal:'):
                return int(raw.split()[1]) // 1024
    except (OSError, ValueError, IndexError):
        pass
    return 0


def deployment_account_ids() -> tuple[int, int]:
    """Return the invoking deploy account, including when preflight runs via sudo."""
    uid = getattr(os, "getuid", lambda: 1000)()
    gid = getattr(os, "getgid", lambda: 1000)()
    sudo_uid = os.environ.get("SUDO_UID", "").strip()
    sudo_gid = os.environ.get("SUDO_GID", "").strip()
    if uid == 0 and sudo_uid.isdecimal() and sudo_gid.isdecimal():
        return int(sudo_uid), int(sudo_gid)
    return uid, gid


def parse_positive_int(env: dict[str, str], key: str, default: int, failures: list[str]) -> int:
    raw = env.get(key, str(default)).strip()
    try:
        value = int(raw)
    except ValueError:
        failures.append(f'{key} must be an integer')
        return default
    if value <= 0:
        failures.append(f'{key} must be greater than zero')
        return default
    return value


FRONTEND_ORIGIN_PORT = ("8088", "8080")
FRONTEND_ADMIN_PORT = ("18084", "8082")


def valid_frontend_ports(ports: list[dict[str, object]]) -> bool:
    bindings = set()
    for port in ports:
        if not isinstance(port, dict) or port.get("host_ip") != "127.0.0.1" or port.get("protocol", "tcp") != "tcp":
            return False
        bindings.add((str(port.get("published")), str(port.get("target"))))
    return bindings in ({FRONTEND_ORIGIN_PORT}, {FRONTEND_ORIGIN_PORT, FRONTEND_ADMIN_PORT}) and len(bindings) == len(ports)


def main() -> int:
    parser = argparse.ArgumentParser(description="Check the CS Fatoora VPS configuration and release images.")
    parser.add_argument("--config-only", action="store_true", help="Check the host and Compose configuration before application images are built.")
    args = parser.parse_args()
    failures: list[str] = []
    warnings: list[str] = []

    if not ENV_PATH.is_file():
        failures.append(".env.production is missing")
        env: dict[str, str] = {}
    else:
        env = load_env(ENV_PATH)
        try:
            ensure_auth_mfa_key(ENV_PATH, check_only=True)
        except ValueError as error:
            failures.append(str(error))
        if not file_is_private(ENV_PATH):
            failures.append(".env.production must have mode 600")

    raw_preview = env.get("FATOORA_PREVIEW_MODE", "false").lower()
    preview = raw_preview in {"1", "true", "yes", "on"}
    if not preview and raw_preview not in {"0", "false", "no", "off"}:
        failures.append("FATOORA_PREVIEW_MODE must be a boolean")
    required = (
        "COMPOSE_PROJECT_NAME",
        "APP_DOMAIN",
        "DOCGEN_HOST_UID",
        "DOCGEN_HOST_GID",
        "CLOUDFLARED_IMAGE",
        "SECRET_KEY",
        "AUTH_MFA_ENCRYPTION_KEY",
        "ALLOWED_HOSTS",
        "CSRF_TRUSTED_ORIGINS",
        "DOCGEN_PUBLIC_BASE_URL",
        "DOCGEN_FRONTEND_BASE_URL",
        "DB_NAME",
        "DB_USER",
        "DB_PASSWORD",
        "CS_MAILER_API_URL",
        "CS_MAILER_API_KEY",
        "DEFAULT_FROM_EMAIL",
    )
    if not preview:
        required += ("BACKUP_AGE_RECIPIENT",)
    for key in required:
        value = env.get(key, "").strip()
        if not value:
            failures.append(f"{key} is missing")
        elif "REPLACE" in value.upper() or "EXAMPLE.COM" in value.upper():
            failures.append(f"{key} still contains a placeholder")

    min_ram_mb = parse_positive_int(env, "DOCGEN_MIN_RAM_MB", 3500, failures)
    min_cpu_count = parse_positive_int(env, "DOCGEN_MIN_CPU_COUNT", 2, failures)
    min_free_disk_mb = parse_positive_int(env, "DOCGEN_MIN_FREE_DISK_MB", 8192, failures)
    ram_mb = host_memory_mb()
    if ram_mb and ram_mb < min_ram_mb:
        failures.append(f"Host RAM is {ram_mb} MiB; final production baseline requires at least {min_ram_mb} MiB")
    cpu_count = os.cpu_count() or 0
    if cpu_count and cpu_count < min_cpu_count:
        failures.append(f"Host has {cpu_count} CPU(s); final production baseline requires at least {min_cpu_count}")
    try:
        free_disk_mb = shutil.disk_usage(ROOT).free // (1024 * 1024)
        if free_disk_mb < min_free_disk_mb:
            failures.append(f"Only {free_disk_mb} MiB free on deployment filesystem; require at least {min_free_disk_mb} MiB")
    except OSError as exc:
        warnings.append(f"Could not inspect deployment filesystem free space: {exc}")

    domain = env.get("APP_DOMAIN", "").strip().lower()
    if domain and not re.fullmatch(r"[a-z0-9](?:[a-z0-9.-]{0,251}[a-z0-9])?", domain):
        failures.append("APP_DOMAIN must be a hostname without a scheme or path")
    expected_url = f"https://{domain}" if domain else ""
    for key in ("DOCGEN_PUBLIC_BASE_URL", "DOCGEN_FRONTEND_BASE_URL"):
        if expected_url and env.get(key, "").rstrip("/") != expected_url:
            failures.append(f"{key} must equal {expected_url}")
    if domain and env.get("ALLOWED_HOSTS", "").strip() != domain:
        failures.append("ALLOWED_HOSTS must contain only APP_DOMAIN")
    ssh_admin_enabled = env.get("DOCGEN_SSH_ADMIN_ENABLED", "").strip().lower() in {"true", "1", "yes", "on"}
    expected_csrf_origins = expected_url + (",http://localhost:18084" if ssh_admin_enabled else "")
    if domain and env.get("CSRF_TRUSTED_ORIGINS", "").strip() != expected_csrf_origins:
        failures.append("CSRF_TRUSTED_ORIGINS must equal the APP_DOMAIN HTTPS origin plus the enabled localhost SSH admin origin")

    if env.get("DEBUG", "").lower() not in {"false", "0", "no", "off"}:
        failures.append("DEBUG must be false")
    if env.get("DJANGO_SETTINGS_MODULE") != "config.settings.prod":
        failures.append("DJANGO_SETTINGS_MODULE must be config.settings.prod")
    if os.name != "nt":
        deploy_uid, deploy_gid = deployment_account_ids()
        if env.get("DOCGEN_HOST_UID") != str(deploy_uid):
            failures.append("DOCGEN_HOST_UID must equal the deploy account UID from id -u")
        if env.get("DOCGEN_HOST_GID") != str(deploy_gid):
            failures.append("DOCGEN_HOST_GID must equal the deploy account GID from id -g")
    if len(env.get("SECRET_KEY", "")) < 64:
        failures.append("SECRET_KEY must contain at least 64 characters")
    jwt_algorithm = env.get("JWT_ALGORITHM", "RS256").strip().upper()
    if jwt_algorithm != "RS256":
        failures.append("JWT_ALGORITHM must be RS256")
    private_b64 = env.get("JWT_SIGNING_KEY_B64", "").strip()
    public_b64 = env.get("JWT_VERIFYING_KEY_B64", "").strip()
    if not private_b64:
        failures.append("JWT_SIGNING_KEY_B64 is required")
    if not public_b64:
        failures.append("JWT_VERIFYING_KEY_B64 is required")
    for key, value, marker in (
        ("JWT_SIGNING_KEY_B64", private_b64, b"PRIVATE KEY"),
        ("JWT_VERIFYING_KEY_B64", public_b64, b"PUBLIC KEY"),
    ):
        if not value:
            continue
        try:
            decoded = base64.b64decode(value, validate=True)
            if b"-----BEGIN " not in decoded or marker not in decoded:
                failures.append(f"{key} must decode to PEM key material")
        except (ValueError, binascii.Error):
            failures.append(f"{key} must contain valid standard base64")
    if not env.get("JWT_ISSUER", "").strip():
        failures.append("JWT_ISSUER is required")
    if not env.get("JWT_AUDIENCE", "").strip():
        failures.append("JWT_AUDIENCE is required")
    if len(env.get("DB_PASSWORD", "")) < 32:
        failures.append("DB_PASSWORD must contain at least 32 characters")

    # Billing may use invoice-first settlement or the direct Moyasar adapter.
    billing_provider = env.get("BILLING_PROVIDER_DEFAULT", "").strip().lower()
    if billing_provider not in {"invoice", "moyasar"}:
        failures.append("BILLING_PROVIDER_DEFAULT must be invoice or moyasar")
    if billing_provider == "invoice":
        methods = {value.strip().lower().replace("_", "-") for value in env.get("BILLING_INVOICE_PAYMENT_METHODS", "").split(",") if value.strip()}
        unsupported = methods - {"bank-transfer", "paypal"}
        if not methods and not preview:
            failures.append("BILLING_INVOICE_PAYMENT_METHODS must enable bank-transfer and/or paypal")
        if unsupported:
            failures.append(f"BILLING_INVOICE_PAYMENT_METHODS contains unsupported methods: {', '.join(sorted(unsupported))}")
        bank_instructions = env.get("BILLING_BANK_TRANSFER_INSTRUCTIONS", "").strip()
        if "bank-transfer" in methods and not bank_instructions:
            failures.append("BILLING_BANK_TRANSFER_INSTRUCTIONS is required when bank-transfer is enabled")
        elif "bank-transfer" in methods and any(marker in bank_instructions.upper() for marker in ("REPLACE", "YOUR_BANK", "YOUR_IBAN")):
            failures.append("BILLING_BANK_TRANSFER_INSTRUCTIONS still contains a placeholder")
        if "paypal" in methods:
            for key in ("BILLING_PAYPAL_CLIENT_ID", "BILLING_PAYPAL_CLIENT_SECRET", "BILLING_PAYPAL_STATE_SECRET"):
                value = env.get(key, "").strip()
                if not value:
                    failures.append(f"{key} is required when paypal is enabled")
                elif any(marker in value.upper() for marker in ("CHANGE_ME", "REPLACE", "YOUR_")):
                    failures.append(f"{key} still contains a placeholder")
            if len(env.get("BILLING_PAYPAL_STATE_SECRET", "")) < 32:
                failures.append("BILLING_PAYPAL_STATE_SECRET must contain at least 32 characters")
            if env.get("BILLING_PAYPAL_API_BASE_URL", "").rstrip("/") != "https://api-m.paypal.com":
                failures.append("BILLING_PAYPAL_API_BASE_URL must use the live PayPal API in production")
            if env.get("BILLING_PAYPAL_EXPECT_LIVE", "true").strip().lower() not in {"1", "true", "yes", "on"}:
                failures.append("BILLING_PAYPAL_EXPECT_LIVE must be true in production")
            parse_positive_int(env, "BILLING_PAYPAL_TIMEOUT_SECONDS", 15, failures)
        parse_positive_int(env, "BILLING_INVOICE_DUE_DAYS", 7, failures)
    elif billing_provider == "moyasar":
        moyasar_publishable = env.get("BILLING_MOYASAR_PUBLISHABLE_KEY", "").strip()
        moyasar_secret = env.get("BILLING_MOYASAR_SECRET_KEY", "").strip()
        moyasar_webhook = env.get("BILLING_MOYASAR_WEBHOOK_SECRET", "").strip()
        for key, value in (("BILLING_MOYASAR_PUBLISHABLE_KEY", moyasar_publishable), ("BILLING_MOYASAR_SECRET_KEY", moyasar_secret), ("BILLING_MOYASAR_WEBHOOK_SECRET", moyasar_webhook)):
            if not value:
                failures.append(f"{key} is required for the production Moyasar cutover")
            elif "REPLACE" in value.upper():
                failures.append(f"{key} still contains a placeholder")
        if moyasar_publishable and moyasar_secret and moyasar_publishable == moyasar_secret:
            failures.append("Moyasar publishable and secret API keys must be different")
        raw_moyasar_live = env.get("BILLING_MOYASAR_EXPECT_LIVE", "true").strip().lower()
        if raw_moyasar_live not in {"1", "true", "yes", "on"}:
            failures.append("BILLING_MOYASAR_EXPECT_LIVE must be true in production")

    pg_max_connections = parse_positive_int(env, "POSTGRES_MAX_CONNECTIONS", 40, failures)
    pool_defaults = {
        "RUST_DB_MAX_CONNECTIONS": 4,
        "RUST_DISPATCHER_DB_MAX_CONNECTIONS": 2,
        "RUST_WORKER_DB_MAX_CONNECTIONS": 4,
        "RUST_DELIVERY_WORKER_DB_MAX_CONNECTIONS": 2,
        "RUST_RENDERER_WORKER_DB_MAX_CONNECTIONS": 2,
        "RUST_ZATCA_WORKER_DB_MAX_CONNECTIONS": 2,
        "RUST_ZATCA_ORCHESTRATOR_WORKER_DB_MAX_CONNECTIONS": 2,
    }
    rust_pool_budget = sum(parse_positive_int(env, key, default, failures) for key, default in pool_defaults.items())
    django_budget = parse_positive_int(env, "DJANGO_DB_CONNECTION_BUDGET", 6, failures)
    reserved_admin_connections = 5
    if rust_pool_budget + django_budget > pg_max_connections - reserved_admin_connections:
        failures.append(
            f"Configured application DB pool budget ({rust_pool_budget + django_budget}) leaves fewer than "
            f"{reserved_admin_connections} PostgreSQL connections for migrations/admin; raise POSTGRES_MAX_CONNECTIONS or lower pools"
        )

    raw_require_session = env.get("RUST_AUTH_REQUIRE_ACTIVE_SESSION", "true").strip().lower()
    if raw_require_session not in {"1", "true", "yes", "on", "0", "false", "no", "off"}:
        failures.append("RUST_AUTH_REQUIRE_ACTIVE_SESSION must be a boolean")
    elif raw_require_session not in {"1", "true", "yes", "on"}:
        failures.append("RUST_AUTH_REQUIRE_ACTIVE_SESSION must be true in production")

    delivery_key = env.get("RUST_DELIVERY_SIGNING_KEY", "").strip()
    if not delivery_key:
        failures.append("RUST_DELIVERY_SIGNING_KEY is required")
    else:
        try:
            decoded = base64.urlsafe_b64decode(delivery_key + "=" * (-len(delivery_key) % 4))
            if len(decoded) != 32:
                failures.append("RUST_DELIVERY_SIGNING_KEY must decode to exactly 32 bytes")
        except (ValueError, binascii.Error):
            failures.append("RUST_DELIVERY_SIGNING_KEY must be URL-safe base64")
    if delivery_key and delivery_key in {env.get("RUST_ZATCA_JOB_SECRET_KEY", "").strip(), env.get("RUST_ZATCA_CHECKPOINT_SECRET_KEY", "").strip(), env.get("ZATCA_PHASE2_LOCAL_SECRET_ENCRYPTION_KEY", "").strip()}:
        failures.append("RUST_DELIVERY_SIGNING_KEY must be independent from all ZATCA encryption keys")
    email_tls = env.get("EMAIL_USE_TLS", "true").strip().lower()
    email_ssl = env.get("EMAIL_USE_SSL", "false").strip().lower()
    if email_tls not in {"1", "true", "yes", "on", "0", "false", "no", "off"}: failures.append("EMAIL_USE_TLS must be a boolean")
    if email_ssl not in {"1", "true", "yes", "on", "0", "false", "no", "off"}: failures.append("EMAIL_USE_SSL must be a boolean")
    if env.get("EMAIL_BACKEND") != "config.mailer_email_backend.MailerEmailBackend":
        failures.append("EMAIL_BACKEND must use the Mailer API backend")
    if env.get("CS_MAILER_API_URL") != "https://mailer.crescentsphere.com/api/v1/emails":
        failures.append("CS_MAILER_API_URL must use the public Mailer HTTPS endpoint")
    if not env.get("CS_MAILER_API_KEY", "").startswith("cs_live_"):
        failures.append("CS_MAILER_API_KEY must be a production sending key")
    if email_ssl in {"1", "true", "yes", "on"}: failures.append("EMAIL_USE_SSL must be false")

    bool_values = {"1", "true", "yes", "on", "0", "false", "no", "off"}
    true_values = {"1", "true", "yes", "on"}

    raw_phase2 = env.get("ZATCA_PHASE2_ENABLED", "true").strip().lower()
    if raw_phase2 not in bool_values:
        failures.append("ZATCA_PHASE2_ENABLED must be a boolean")
    phase2_enabled = raw_phase2 in true_values
    if phase2_enabled:
        failures.extend(signing_activation_failures(env, ROOT))

    runtime_mode = env.get("ZATCA_PHASE2_RUNTIME_MODE", "").strip().lower()
    if runtime_mode not in {"development", "production"}:
        failures.append("ZATCA_PHASE2_RUNTIME_MODE must be development or production")

    raw_live_zatca = env.get("ZATCA_PHASE2_ALLOW_LIVE_TRANSPORT", "false").strip().lower()
    if raw_live_zatca not in bool_values:
        failures.append("ZATCA_PHASE2_ALLOW_LIVE_TRANSPORT must be a boolean")
    live_zatca = raw_live_zatca in true_values
    preview_phase2 = env.get("FATOORA_PREVIEW_PHASE2", "false").lower()
    if preview_phase2 not in bool_values or (preview_phase2 in true_values and not preview):
        failures.append("FATOORA_PREVIEW_PHASE2 must be boolean and can only be enabled in preview mode")
    if preview:
        if live_zatca or phase2_enabled != (preview_phase2 in true_values) or (phase2_enabled and runtime_mode != "development"):
            failures.append("Connected Phase 2 preview requires development mode and production transport disabled")
        if env.get("ZATCA_PHASE2_PRODUCTION_BASE_URL", "").strip():
            failures.append("Preview mode requires the production ZATCA gateway URL to be empty")
        if billing_provider != "invoice" or env.get("BILLING_INVOICE_PAYMENT_METHODS", "").strip() or env.get("BILLING_TEST_PLAN_ACTIVATION", "").lower() not in true_values:
            failures.append("Preview mode requires test activation with payment methods disabled")

    if live_zatca and runtime_mode != "production":
        failures.append("ZATCA_PHASE2_ALLOW_LIVE_TRANSPORT requires production runtime mode")
    if phase2_enabled:
        if env.get("ZATCA_PHASE2_REQUIRE_SDK_VALIDATION", "").strip().lower() not in true_values:
            failures.append("ZATCA_PHASE2_REQUIRE_SDK_VALIDATION must be true for Phase 2 on the VPS")
        if env.get("ZATCA_PHASE2_VERIFY_SSL", "").strip().lower() not in true_values:
            failures.append("ZATCA_PHASE2_VERIFY_SSL must be true for Phase 2 on the VPS")
    if phase2_enabled and runtime_mode == "production":
        if env.get("ZATCA_PHASE2_PRODUCTION_BASE_URL", "").strip().rstrip("/") != "https://gw-fatoora.zatca.gov.sa":
            failures.append("ZATCA_PHASE2_PRODUCTION_BASE_URL must be the official HTTPS FATOORA gateway")

    # Reject retired migration switches so an old environment cannot imply a
    # fallback runtime that no longer exists.
    obsolete_zatca_keys = (
        "RUST_ZATCA_TRANSPORT_ENABLED",
        "RUST_ZATCA_TRANSPORT_ALLOW_PRODUCTION",
        "RUST_ZATCA_ORCHESTRATION_ENABLED",
        "RUST_ZATCA_ORCHESTRATION_ALLOW_PRODUCTION",
        "RUNTIME_ZATCA_PROCESSOR_TOKEN",
        "RUNTIME_ZATCA_PROCESSOR_REQUEST_MAX_BYTES",
        "RUNTIME_ZATCA_PROCESSOR_TIMEOUT_SECONDS",
        "RUNTIME_ZATCA_PROCESSOR_MAX_BYTES",
    )
    for key in obsolete_zatca_keys:
        if env.get(key, "").strip():
            failures.append(f"{key} is obsolete; ZATCA runtime is Rust-only")

    if live_zatca and not phase2_enabled:
        failures.append("ZATCA_PHASE2_ALLOW_LIVE_TRANSPORT requires ZATCA_PHASE2_ENABLED=true")
    if live_zatca and not env.get("ZATCA_PHASE2_PRODUCTION_BASE_URL", "").strip():
        failures.append("ZATCA_PHASE2_PRODUCTION_BASE_URL is required when production ZATCA transport is allowed")

    raw_sdk_validate_unsigned = env.get("RUST_ZATCA_SDK_VALIDATE_UNSIGNED", "false").strip().lower()
    if raw_sdk_validate_unsigned not in bool_values:
        failures.append("RUST_ZATCA_SDK_VALIDATE_UNSIGNED must be a boolean")

    zatca_secret_key = env.get("ZATCA_PHASE2_LOCAL_SECRET_ENCRYPTION_KEY", "").strip()
    if phase2_enabled and not zatca_secret_key:
        failures.append("ZATCA_PHASE2_LOCAL_SECRET_ENCRYPTION_KEY is required when ZATCA Phase 2 is enabled")
    if zatca_secret_key:
        try:
            padded = zatca_secret_key + ("=" * (-len(zatca_secret_key) % 4))
            decoded_zatca_key = base64.urlsafe_b64decode(padded.encode("ascii"))
            if len(decoded_zatca_key) != 32:
                failures.append("ZATCA_PHASE2_LOCAL_SECRET_ENCRYPTION_KEY must decode to exactly 32 bytes")
        except (ValueError, UnicodeEncodeError, binascii.Error):
            failures.append("ZATCA_PHASE2_LOCAL_SECRET_ENCRYPTION_KEY must be URL-safe base64")

    zatca_job_secret_key = env.get("RUST_ZATCA_JOB_SECRET_KEY", "").strip()
    if phase2_enabled and not zatca_job_secret_key:
        failures.append("RUST_ZATCA_JOB_SECRET_KEY is required when ZATCA Phase 2 is enabled")
    if zatca_job_secret_key:
        try:
            padded = zatca_job_secret_key + ("=" * (-len(zatca_job_secret_key) % 4))
            decoded_job_key = base64.urlsafe_b64decode(padded.encode("ascii"))
            if len(decoded_job_key) != 32:
                failures.append("RUST_ZATCA_JOB_SECRET_KEY must decode to exactly 32 bytes")
        except (ValueError, UnicodeEncodeError, binascii.Error):
            failures.append("RUST_ZATCA_JOB_SECRET_KEY must be URL-safe base64")

    zatca_checkpoint_key = env.get("RUST_ZATCA_CHECKPOINT_SECRET_KEY", "").strip()
    if phase2_enabled and not zatca_checkpoint_key:
        failures.append("RUST_ZATCA_CHECKPOINT_SECRET_KEY is required when ZATCA Phase 2 is enabled")
    if zatca_checkpoint_key:
        try:
            padded = zatca_checkpoint_key + ("=" * (-len(zatca_checkpoint_key) % 4))
            decoded_checkpoint_key = base64.urlsafe_b64decode(padded.encode("ascii"))
            if len(decoded_checkpoint_key) != 32:
                failures.append("RUST_ZATCA_CHECKPOINT_SECRET_KEY must decode to exactly 32 bytes")
        except (ValueError, UnicodeEncodeError, binascii.Error):
            failures.append("RUST_ZATCA_CHECKPOINT_SECRET_KEY must be URL-safe base64")

    zatca_runtime_keys = [
        ("ZATCA_PHASE2_LOCAL_SECRET_ENCRYPTION_KEY", zatca_secret_key),
        ("RUST_ZATCA_JOB_SECRET_KEY", zatca_job_secret_key),
        ("RUST_ZATCA_CHECKPOINT_SECRET_KEY", zatca_checkpoint_key),
    ]
    nonempty_runtime_keys = [(name, value) for name, value in zatca_runtime_keys if value]
    for index, (left_name, left_value) in enumerate(nonempty_runtime_keys):
        for right_name, right_value in nonempty_runtime_keys[index + 1:]:
            if left_value == right_value:
                failures.append(f"{left_name} and {right_name} must use different keys")

    integer_limits = {
        "RUST_DB_MAX_CONNECTIONS": (1, 32),
        "RUST_DB_MIN_CONNECTIONS": (0, 32),
        "RUST_DB_ACQUIRE_TIMEOUT_SECONDS": (1, 60),
        "RUST_DB_IDLE_TIMEOUT_SECONDS": (30, 3600),
        "RUST_REQUEST_TIMEOUT_SECONDS": (1, 300),
        "RUST_GRACEFUL_SHUTDOWN_SECONDS": (1, 120),
        "RUST_DOCUMENT_MAX_PAGE_SIZE": (1, 500),
        "RUST_ATTACHMENT_REQUEST_MAX_BYTES": (1048576, 268435456),
        "RUST_DELIVERY_LINK_MAX_AGE_SECONDS": (300, 604800),
        "RUST_DELIVERY_JOB_BATCH_SIZE": (1, 64),
        "RUST_DELIVERY_JOB_LEASE_SECONDS": (30, 3600),
        "RUST_DELIVERY_JOB_ACK_WAIT_SECONDS": (45, 7200),
        "RUST_DELIVERY_JOB_MAX_ACK_PENDING": (1, 256),
        "RUST_DELIVERY_CONCURRENCY": (1, 16),
        "RUST_DELIVERY_WORKER_DB_MAX_CONNECTIONS": (1, 8),
        "EMAIL_PORT": (1, 65535),
        "EMAIL_TIMEOUT": (1, 120),
        "RUST_RENDERER_MAX_BYTES": (1048576, 209715200),
        "RUST_RENDERER_JOB_BATCH_SIZE": (1, 32),
        "RUST_RENDERER_JOB_LEASE_SECONDS": (30, 3600),
        "RUST_RENDERER_JOB_ACK_WAIT_SECONDS": (45, 7200),
        "RUST_RENDERER_JOB_MAX_ACK_PENDING": (1, 64),
        "RUST_RENDERER_CONCURRENCY": (1, 8),
        "RUST_RENDERER_WORKER_DB_MAX_CONNECTIONS": (1, 8),
        "RUST_ZATCA_JOB_BATCH_SIZE": (1, 32),
        "RUST_ZATCA_JOB_LEASE_SECONDS": (30, 3600),
        "RUST_ZATCA_JOB_ACK_WAIT_SECONDS": (45, 7200),
        "RUST_ZATCA_JOB_MAX_ACK_PENDING": (1, 64),
        "RUST_ZATCA_CONCURRENCY": (1, 8),
        "RUST_ZATCA_WORKER_DB_MAX_CONNECTIONS": (1, 8),
        "RUST_ZATCA_COMPLIANCE_MAX_BYTES": (1048576, 52428800),
        "ZATCA_PHASE2_SDK_TIMEOUT_SECONDS": (30, 600),
        "RUST_ZATCA_ORCHESTRATION_CHAIN_LEASE_SECONDS": (60, 7200),
        "RUST_ZATCA_ORCHESTRATOR_JOB_BATCH_SIZE": (1, 8),
        "RUST_ZATCA_ORCHESTRATOR_JOB_LEASE_SECONDS": (60, 7200),
        "RUST_ZATCA_ORCHESTRATOR_JOB_ACK_WAIT_SECONDS": (90, 10800),
        "RUST_ZATCA_ORCHESTRATOR_JOB_MAX_ACK_PENDING": (1, 8),
        "RUST_ZATCA_ORCHESTRATOR_CONCURRENCY": (1, 4),
        "RUST_ZATCA_ORCHESTRATOR_WORKER_DB_MAX_CONNECTIONS": (1, 8),
        "ZATCA_PHASE2_HTTP_CONNECT_TIMEOUT_SECONDS": (1, 120),
        "ZATCA_PHASE2_HTTP_READ_TIMEOUT_SECONDS": (1, 300),
        "RUST_JOB_BATCH_SIZE": (1, 256),
        "RUST_JOB_POLL_INTERVAL_MS": (50, 10000),
        "RUST_JOB_LEASE_SECONDS": (15, 3600),
        "RUST_JOB_ACK_WAIT_SECONDS": (20, 7200),
        "RUST_JOB_MAX_ACK_PENDING": (1, 4096),
        "RUST_JOB_CONCURRENCY": (1, 64),
        "RUST_DISPATCHER_CONCURRENCY": (1, 16),
        "RUST_DISPATCHER_DB_MAX_CONNECTIONS": (1, 16),
        "RUST_WORKER_DB_MAX_CONNECTIONS": (1, 32),
        "NATS_JETSTREAM_MAX_MESSAGES": (1000, 100000000),
        "NATS_JETSTREAM_MAX_BYTES": (67108864, 107374182400),
        "NATS_JETSTREAM_MAX_AGE_SECONDS": (3600, 31536000),
        "NATS_JETSTREAM_DUPLICATE_WINDOW_SECONDS": (30, 3600),
    }
    parsed_limits: dict[str, int] = {}
    for key, (minimum, maximum) in integer_limits.items():
        raw = env.get(key, "").strip()
        if not raw:
            continue
        try:
            value = int(raw)
            parsed_limits[key] = value
            if not minimum <= value <= maximum:
                failures.append(f"{key} must be between {minimum} and {maximum}")
        except ValueError:
            failures.append(f"{key} must be an integer")
    if parsed_limits.get("RUST_DB_MIN_CONNECTIONS", 0) > parsed_limits.get("RUST_DB_MAX_CONNECTIONS", 4):
        failures.append("RUST_DB_MIN_CONNECTIONS must not exceed RUST_DB_MAX_CONNECTIONS")
    job_lease = parsed_limits.get("RUST_JOB_LEASE_SECONDS", 90)
    ack_wait = parsed_limits.get("RUST_JOB_ACK_WAIT_SECONDS", 120)
    if ack_wait <= job_lease:
        failures.append("RUST_JOB_ACK_WAIT_SECONDS must be greater than RUST_JOB_LEASE_SECONDS")
    delivery_lease = parsed_limits.get("RUST_DELIVERY_JOB_LEASE_SECONDS", 90)
    delivery_ack = parsed_limits.get("RUST_DELIVERY_JOB_ACK_WAIT_SECONDS", 120)
    if delivery_ack <= delivery_lease:
        failures.append("RUST_DELIVERY_JOB_ACK_WAIT_SECONDS must be greater than RUST_DELIVERY_JOB_LEASE_SECONDS")
    renderer_lease = parsed_limits.get("RUST_RENDERER_JOB_LEASE_SECONDS", 120)
    renderer_ack = parsed_limits.get("RUST_RENDERER_JOB_ACK_WAIT_SECONDS", 180)
    if renderer_ack <= renderer_lease:
        failures.append("RUST_RENDERER_JOB_ACK_WAIT_SECONDS must be greater than RUST_RENDERER_JOB_LEASE_SECONDS")
    zatca_lease = parsed_limits.get("RUST_ZATCA_JOB_LEASE_SECONDS", 120)
    zatca_ack = parsed_limits.get("RUST_ZATCA_JOB_ACK_WAIT_SECONDS", 180)
    if zatca_ack <= zatca_lease:
        failures.append("RUST_ZATCA_JOB_ACK_WAIT_SECONDS must be greater than RUST_ZATCA_JOB_LEASE_SECONDS")
    orchestrator_job_lease = parsed_limits.get("RUST_ZATCA_ORCHESTRATOR_JOB_LEASE_SECONDS", 420)
    orchestrator_ack = parsed_limits.get("RUST_ZATCA_ORCHESTRATOR_JOB_ACK_WAIT_SECONDS", 480)
    sdk_timeout = parsed_limits.get("ZATCA_PHASE2_SDK_TIMEOUT_SECONDS", 120)
    chain_lease = parsed_limits.get("RUST_ZATCA_ORCHESTRATION_CHAIN_LEASE_SECONDS", 900)
    if orchestrator_ack <= orchestrator_job_lease:
        failures.append("RUST_ZATCA_ORCHESTRATOR_JOB_ACK_WAIT_SECONDS must be greater than RUST_ZATCA_ORCHESTRATOR_JOB_LEASE_SECONDS")
    if orchestrator_job_lease <= sdk_timeout:
        failures.append("RUST_ZATCA_ORCHESTRATOR_JOB_LEASE_SECONDS must be greater than ZATCA_PHASE2_SDK_TIMEOUT_SECONDS")
    if chain_lease <= sdk_timeout:
        failures.append("RUST_ZATCA_ORCHESTRATION_CHAIN_LEASE_SECONDS must be greater than ZATCA_PHASE2_SDK_TIMEOUT_SECONDS")
    stream_name = env.get("NATS_JETSTREAM_NAME", "DOCGEN_JOBS").strip()
    if not stream_name or any(ch in stream_name for ch in ".*>"):
        failures.append("NATS_JETSTREAM_NAME must be non-empty and contain no dots/wildcards")
    subject_prefix = env.get("NATS_JOB_SUBJECT_PREFIX", "docgen.jobs").strip()
    if not subject_prefix or "*" in subject_prefix or ">" in subject_prefix:
        failures.append("NATS_JOB_SUBJECT_PREFIX must be a concrete subject prefix without wildcards")
    if env.get("RUST_LOG_FORMAT", "json").strip().lower() not in {"json", "pretty", "text"}:
        failures.append("RUST_LOG_FORMAT must be json or pretty")

    cloudflared_image = env.get("CLOUDFLARED_IMAGE", "").strip().lower()
    _, tag_separator, cloudflared_tag = cloudflared_image.rsplit("/", 1)[-1].rpartition(":")
    if not tag_separator or cloudflared_tag in {"", "latest"}:
        failures.append("CLOUDFLARED_IMAGE must use an explicit reviewed version, never latest")

    if not preview and not env.get("BACKUP_AGE_RECIPIENT", "").startswith("age1"):
        failures.append("BACKUP_AGE_RECIPIENT must be an age public recipient")

    if not TOKEN_PATH.is_file() or not TOKEN_PATH.read_text(encoding="utf-8").strip():
        failures.append("secrets/cloudflare-tunnel-token is missing or empty")
    elif not file_is_private(TOKEN_PATH):
        failures.append("the Cloudflare tunnel token must have mode 600")

    if (ROOT / ".git").exists():
        tracked = subprocess.run(
            ["git", "-C", str(ROOT), "ls-files", "--", ".env", ".env.production"],
            capture_output=True,
            text=True,
            check=False,
        )
        if tracked.stdout.strip():
            failures.append("A production environment file is tracked by Git. Untrack it and rotate any exposed credentials.")

    image_tag = os.environ.get("DOCGEN_PREFLIGHT_IMAGE_TAG", "production").strip()
    if not args.config_only:
        if not re.fullmatch(r"(?:production|release-[0-9a-fA-F]{7,40})", image_tag):
            failures.append("DOCGEN_PREFLIGHT_IMAGE_TAG must be production or release-<git-sha>")
            image_tag = "production"
        required_images = [
            f"cs-fatoora-backend:{image_tag}",
            f"cs-fatoora-frontend:{image_tag}",
            f"cs-fatoora-rust-runtime:{image_tag}",
        ]
        if phase2_enabled:
            required_images.append(f"cs-fatoora-rust-zatca:{image_tag}")
        for image in required_images:
            inspected = subprocess.run(
                ["docker", "image", "inspect", image],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                check=False,
            )
            if inspected.returncode != 0:
                failures.append(f"required application image is not loaded: {image}")

    if phase2_enabled and not failures and not args.config_only:
        backend_uid = subprocess.run(
            ["docker", "run", "--rm", "--entrypoint", "id", f"cs-fatoora-backend:{image_tag}", "-u", "appuser"],
            capture_output=True,
            text=True,
            check=False,
        )
        backend_gid = subprocess.run(
            ["docker", "run", "--rm", "--entrypoint", "id", f"cs-fatoora-backend:{image_tag}", "-g", "appuser"],
            capture_output=True,
            text=True,
            check=False,
        )
        if backend_uid.returncode != 0 or backend_uid.stdout.strip() != "1000":
            failures.append(
                "Authoritative Rust ZATCA workers expect Django appuser UID 1000 so encrypted local credential artifacts remain mode-600"
            )
        if backend_gid.returncode != 0 or backend_gid.stdout.strip() != "1000":
            failures.append(
                "Authoritative Rust ZATCA engine expects Django appuser GID 1000 for the private Phase 2 artifact boundary"
            )

    compose_command = [
        "docker",
        "compose",
        "--env-file",
        str(ENV_PATH),
        "-f",
        str(COMPOSE_PATH),
    ]
    compose_command.extend(["config", "--format", "json"])
    if not failures:
        result = subprocess.run(compose_command, capture_output=True, text=True, check=False)
        if result.returncode != 0:
            failures.append(f"Docker Compose validation failed: {result.stderr.strip()}")
        else:
            try:
                config = json.loads(result.stdout)
                services = config.get("services", {})
                if preview:
                    for name in ("web", "rust-api", "rust-worker-zatca", "rust-worker-zatca-orchestrator"):
                        service_env = services.get(name, {}).get("environment", {})
                        if service_env.get("ZATCA_PHASE2_PRODUCTION_BASE_URL") or str(service_env.get("ZATCA_PHASE2_ALLOW_LIVE_TRANSPORT", "")).lower() in true_values:
                            failures.append(f"Resolved {name} configuration must keep production ZATCA disabled in preview")
                public_services = [name for name, service in services.items() if name != "frontend" and service.get("ports")]
                if public_services:
                    failures.append(
                        "VPS services must not publish host ports: " + ", ".join(sorted(public_services))
                    )
                if not valid_frontend_ports(services.get("frontend", {}).get("ports", [])):
                    failures.append("Frontend must bind 8088 to 8080 on IPv4 loopback, with only the optional SSH admin port in addition")
                host_network_services = {name for name, service in services.items() if service.get("network_mode") == "host"}
                if host_network_services != {"cloudflared"}:
                    failures.append("Only cloudflared must use the VPS host network for the localhost tunnel origin")
                for required_service in ("nats", "rust-api", "rust-dispatcher", "rust-worker", "rust-worker-delivery", "rust-worker-renderer"):
                    if required_service not in services:
                        failures.append(f"Docker Compose is missing required runtime service: {required_service}")
                if "renderer" in services:
                    failures.append("Legacy Python renderer service must not exist")
                if services.get("rust-worker-renderer", {}).get("ports"):
                    failures.append("Rust renderer worker must not publish host ports")
                if services.get("rust-worker-delivery", {}).get("ports"):
                    failures.append("Rust delivery worker must not publish host ports")
                if phase2_enabled:
                    for required_service in ("rust-worker-zatca", "rust-worker-zatca-orchestrator"):
                        if required_service not in services:
                            failures.append(f"Docker Compose is missing authoritative Rust ZATCA service: {required_service}")
                        elif services.get(required_service, {}).get("ports"):
                            failures.append(f"Rust ZATCA service must not publish host ports: {required_service}")
                    if "zatca-processor" in services:
                        failures.append("Legacy Python zatca-processor service must not exist")
                    orchestrator_image = str(services.get("rust-worker-zatca-orchestrator", {}).get("image", ""))
                    if orchestrator_image != "cs-fatoora-rust-zatca:production":
                        failures.append("rust-worker-zatca-orchestrator must use cs-fatoora-rust-zatca:production")
                nats_image = str(services.get("nats", {}).get("image", ""))
                if not nats_image.startswith("nats:2.14.4"):
                    failures.append("NATS must remain pinned to the reviewed 2.14.4 image")
            except json.JSONDecodeError:
                failures.append("Docker Compose returned invalid JSON")

    for warning in warnings:
        print(f"WARNING: {warning}", file=sys.stderr)
    if failures:
        for failure in failures:
            print(f"FAIL: {failure}", file=sys.stderr)
        return 1

    print("CS Fatoora VPS production preflight passed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
