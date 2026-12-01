#!/usr/bin/env python3
"""Run the ZATCA Phase 2 production release gate.

This script intentionally groups the checks that must pass before a Phase 2
build is promoted to business production use. It is safe to run locally, in
Docker, or in CI. Docker image builds are optional because they can be slow.
"""
from __future__ import annotations

import argparse
import base64
import os
import subprocess
import sys
from pathlib import Path

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa

ROOT = Path(__file__).resolve().parents[1]
FRONTEND_DIR = ROOT / "frontend" / "fatoora"

PHASE2_TESTS = [
    "tests/test_account_code_delivery.py",
    "tests/test_account_email_worker_probe.py",
    "tests/test_zatca_clearance_disabled.py",
    "tests/test_zatca_native_output_boundaries.py",
    "tests/test_zatca_restore_audit.py",
    "tests/test_zatca_native_signing_intent.py",
    "tests/test_zatca_non_exportable_key_gate.py",
    "tests/test_zatca_signing_activation_preflight.py",
    "tests/test_zatca_native_outage_handlers.py",
    "tests/test_zatca_native_invoice_time.py",
    "tests/test_zatca_native_replacement_recovery.py",
    "tests/test_zatca_rust_acceptance_evidence.py",
    "tests/test_zatca_phase2_business_lifecycle.py",
    "tests/test_zatca_phase2_reporting_queue.py",
    "tests/test_zatca_phase2_production_onboarding.py",
    "tests/test_zatca_phase2_evidence_audit.py",
    "tests/test_zatca_phase2_production_release_gate.py",
    "tests/test_zatca_production_safety_qa.py",
    "tests/test_zatca_phase2_notification_center.py",
    "tests/test_zatca_phase2_operations_center.py",
    "tests/test_zatca_phase2_production_administration.py",
    "tests/test_zatca_phase2_cutover_egs_isolation.py",
    "tests/test_zatca_production_runtime_sdk_guard.py",
    "tests/test_zatca_sdk_install.py",
    "tests/test_final_hardening_contracts.py",
]


def _default_env() -> dict[str, str]:
    env = os.environ.copy()
    env.setdefault("PYTHONUNBUFFERED", "1")
    env.setdefault("DJANGO_SETTINGS_MODULE", "config.settings.test")

    # Used only for the production settings import/deploy check. Real releases
    # must pass their real values from the deployment environment.
    env.setdefault("SECRET_KEY", "release-gate-strong-secret-key-000000000000000000000000000000000000")
    env.setdefault("AUTH_MFA_ENCRYPTION_KEY", "release-gate-test-only-mfa-key-000000000000000000000000000000000000")
    if not env.get("JWT_SIGNING_KEY_B64") or not env.get("JWT_VERIFYING_KEY_B64"):
        key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        private_pem = key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        )
        public_pem = key.public_key().public_bytes(
            serialization.Encoding.PEM,
            serialization.PublicFormat.SubjectPublicKeyInfo,
        )
        env["JWT_SIGNING_KEY_B64"] = base64.b64encode(private_pem).decode("ascii")
        env["JWT_VERIFYING_KEY_B64"] = base64.b64encode(public_pem).decode("ascii")
    env["JWT_ALGORITHM"] = "RS256"
    env.setdefault("JWT_ISSUER", "docgen")
    env.setdefault("JWT_AUDIENCE", "docgen-web")
    env.setdefault("ALLOWED_HOSTS", "app.example.com")
    env.setdefault("CSRF_TRUSTED_ORIGINS", "https://app.example.com")
    env.setdefault("CORS_ALLOWED_ORIGINS", "https://app.example.com")
    env.setdefault("DB_ENGINE", "django.db.backends.postgresql")
    env.setdefault("DB_NAME", "docgen")
    env.setdefault("DB_USER", "postgres")
    env.setdefault("DB_PASSWORD", "release-gate-db-password")
    env.setdefault("DB_HOST", "127.0.0.1")
    env.setdefault("DB_PORT", "5432")
    env.setdefault("DOCGEN_PUBLIC_BASE_URL", "https://app.example.com")
    env.setdefault("DOCGEN_FRONTEND_BASE_URL", "https://app.example.com")
    env.setdefault("ZATCA_PHASE2_ENABLED", "true")
    env.setdefault("ZATCA_PHASE2_REQUIRE_SDK_VALIDATION", "true")
    env.setdefault("DOCGEN_SECURITY_HEADERS_ENABLED", "true")
    env.setdefault("ACCOUNT_EMAIL_VERIFICATION", "mandatory")
    return env


def run(name: str, command: list[str], *, cwd: Path = ROOT, env: dict[str, str]) -> None:
    print(f"\n==> {name}")
    print("$", " ".join(command))
    subprocess.run(command, cwd=str(cwd), env=env, check=True)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run production release gates for ZATCA Phase 2.")
    parser.add_argument("--full", action="store_true", help="Run the full backend pytest suite instead of only Phase 2 production tests.")
    parser.add_argument("--skip-frontend", action="store_true", help="Skip npm lint/build checks.")
    parser.add_argument("--skip-django-deploy-check", action="store_true", help="Skip manage.py check --deploy using production settings.")
    parser.add_argument("--skip-pytest", action="store_true", help="Skip pytest.")
    parser.add_argument("--with-docker", action="store_true", help="Also validate/build Docker Compose services.")
    parser.add_argument("--skip-npm-ci", action="store_true", help="Use existing node_modules instead of running npm ci.")
    parser.add_argument("--reuse-test-db", action="store_true", help="Reuse an existing disposable PostgreSQL test database for local reruns.")
    parser.add_argument("--sdk-archive", default=os.getenv("ZATCA_SDK_ARCHIVE", ""), help="Checksum-pinned official SDK ZIP for native regression.")
    parser.add_argument("--sdk-java", default=os.getenv("ZATCA_PHASE2_SDK_JAVA_BIN", "/opt/java/openjdk/bin/java"))
    parser.add_argument("--sdk-docker", action="store_true", help="Run native SDK regression in an isolated Java 11 container.")
    parser.add_argument("--pkcs11-test-module", default="/usr/lib/softhsm/libsofthsm2.so", help="SoftHSM library for a new disposable qualification token.")
    parser.add_argument("--pkcs11-test-util", default="softhsm2-util")
    parser.add_argument("--pkcs11-bridge-root", default="", help="Precompiled adapter from the candidate signing image.")
    parser.add_argument("--control-plane-only", action="store_true", help="Run an incomplete control-plane check; does not pass the native Phase 2 release gate.")
    args = parser.parse_args(argv)
    if not args.control_plane_only and not args.sdk_archive:
        parser.error("--sdk-archive (or ZATCA_SDK_ARCHIVE) is required for the native Phase 2 release gate")

    env = _default_env()
    if not args.control_plane_only and not args.sdk_docker:
        env['ZATCA_TRUST_RUN_SDK'] = '1'
        env['ZATCA_PHASE2_SDK_JAVA_BIN'] = args.sdk_java
        env['ZATCA_PHASE2_SDK_ROOT'] = str(ROOT / 'vendor/zatca_sdk/zatca-einvoicing-sdk-Java-238-R3.4.8')
    if not args.control_plane_only:
        run("Rust Phase 2 runtime tests", ["cargo", "test", "--locked", "-p", "docgen-zatca-engine", "-p", "docgen-zatca-control",
            "-p", "docgen-zatca-orchestration", "-p", "docgen-zatca-transport", "-p", "docgen-documents", "-p", "docgen-zatca-evidence", "-p", "docgen-generation", "-p", "docgen-renderer", "-p", "docgen-document-delivery"], cwd=ROOT / "rust", env=env)
        command = [sys.executable, "scripts/test_zatca_native_sdk.py", args.sdk_archive, "--java", args.sdk_java]
        if args.sdk_docker:
            command.append("--docker")
        run("Native invoice and CSR real SDK regression", command, env=env)
        if not args.sdk_docker:
            token_command = [sys.executable, "scripts/test_zatca_pkcs11.py", "--java", args.sdk_java,
                "--module", args.pkcs11_test_module, "--softhsm-util", args.pkcs11_test_util]
            if args.pkcs11_bridge_root:
                token_command.extend(["--bridge-root", args.pkcs11_bridge_root])
            run("Non-exportable token and actual SDK signing qualification", token_command, env=env)
        run("Connected evidence negative cases", [sys.executable, "scripts/test_zatca_regression_evidence.py"], env=env)

    run("Release gate false-success regression checks", [sys.executable, "scripts/test_phase2_release_gate.py"], env=env)
    run("Python syntax compile", [sys.executable, "-m", "compileall", "-q", "apps", "config", "tests"], env=env)
    run("Django migration drift check", [sys.executable, "manage.py", "makemigrations", "--check", "--dry-run"], env=env)

    if not args.skip_django_deploy_check:
        deploy_env = env.copy()
        deploy_env["DJANGO_SETTINGS_MODULE"] = "config.settings.prod"
        # Never let values from a developer .env weaken or break this gate.
        deploy_env["DEBUG"] = "false"
        deploy_env["DOCGEN_EXPOSE_DEBUG_OTP_CODES"] = "false"
        deploy_env["SOCIALACCOUNT_LOGIN_ON_GET"] = "false"
        deploy_env["EMAIL_BACKEND"] = "django.core.mail.backends.smtp.EmailBackend"
        deploy_env["EMAIL_HOST"] = "smtp.example.com"
        deploy_env["EMAIL_HOST_USER"] = "release-gate"
        deploy_env["EMAIL_HOST_PASSWORD"] = "release-gate-password"
        deploy_env["EMAIL_USE_TLS"] = "true"
        deploy_env["EMAIL_USE_SSL"] = "false"
        deploy_env["DEFAULT_FROM_EMAIL"] = "noreply@example.com"
        run("Django production deploy check", [sys.executable, "manage.py", "check", "--deploy"], env=deploy_env)

    if not args.skip_pytest:
        pytest_target = ["tests"] if args.full else PHASE2_TESTS
        pytest_command = [sys.executable, "-m", "pytest", "-p", "scripts.phase2_pytest_gate", *pytest_target]
        if args.reuse_test_db:
            pytest_command.append("--reuse-db")
        run("Pytest production Phase 2 suite" if not args.full else "Pytest full suite", pytest_command, env=env)

    if not args.skip_frontend:
        if not args.skip_npm_ci:
            run("Frontend clean install", ["npm", "ci"], cwd=FRONTEND_DIR, env=env)
        run("Frontend route tests", ["npm", "run", "test:routes"], cwd=FRONTEND_DIR, env=env)
        run("Frontend production build", ["npm", "run", "build"], cwd=FRONTEND_DIR, env=env)

    if args.with_docker:
        run("Docker Compose config validation", ["docker", "compose", "-f", "docker-compose.yml", "-f", "docker-compose.prod.yml", "config"], env=env)
        run("Docker Compose production build", ["docker", "compose", "-f", "docker-compose.yml", "-f", "docker-compose.prod.yml", "build"], env=env)

    skipped = [name for name, enabled in (
        ("native SDK", args.control_plane_only),
        ("native signing trust, protected-key module and SDK/database handoff", args.sdk_docker),
        ("frontend lint/build", args.skip_frontend),
        ("Django deploy check", args.skip_django_deploy_check),
        ("backend pytest", args.skip_pytest),
    ) if enabled]
    if skipped:
        print("\nSelected checks passed; the complete local Phase 2 release gate was NOT run. Skipped: " + ", ".join(skipped))
        return 2
    else:
        print("\nLocal Phase 2 release checks passed. Connected EGS and production acceptance must be verified separately.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
