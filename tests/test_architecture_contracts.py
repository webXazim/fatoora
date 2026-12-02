from pathlib import Path
import yaml

ROOT = Path(__file__).resolve().parents[1]


def read(path: str) -> str:
    return (ROOT / path).read_text(encoding="utf-8")


def test_django_api_is_control_plane_only():
    urls = read("apps/api/v1/urls.py")
    # Retired document/runtime endpoints must not reappear at the API root.
    # Namespaced control-plane routes such as ``accounting/parties/`` are valid
    # and have been server-authoritative since Accounting Upgrade 74.
    for retired in ("business-accounts", "parties", "documents", "finance", "document-definitions", "templates"):
        assert f'path("{retired}/' not in urls
        assert f'router.register(r"{retired}"' not in urls
        assert f"router.register(r'{retired}'" not in urls
    assert "ZatcaIntegrationProfileViewSet" in urls
    assert "auth/token/" in urls
    # Billing is intentionally a Django control plane: catalog/pricing/subscription, storage,
    # identity, financial evidence and provider webhooks are not document execution paths.
    assert "billing/plans-products/" in urls
    assert "billing/usage-storage/" in urls
    assert "billing/payment-billing/" in urls
    assert "billing/history/" in urls
    views_init = read("apps/api/v1/views/__init__.py")
    assert "DocumentViewSet" not in views_init
    assert not (ROOT / "config/document_file_views.py").exists()


def test_no_python_business_execution_packages():
    for path in (
        "apps/generation", "apps/documents/services", "document_modules",
        "apps/zatca/services/phase1", "apps/zatca/services/phase2/signing_material.py",
        "apps/engine/services.py",
    ):
        assert not (ROOT / path).exists(), path
    snapshot = read("apps/zatca/services/phase2/snapshot.py")
    assert "freeze_zatca_document_snapshot" not in snapshot
    storage = read("apps/zatca/services/phase2/storage.py")
    assert "AESGCM" not in storage
    assert "persist_secret_artifact" not in storage
    assert "read_local_secret_reference" not in storage


def test_runtime_has_no_migration_enable_switches():
    active = "\n".join(read(path) for path in (
        "config/settings/base.py", "scripts/vps_preflight.py", "docker-compose.yml", "docker-compose.vps.yml",
        "rust/crates/runtime-config/src/lib.rs", "rust/services/api/src/main.rs",
    ))
    for key in ("RUST_AUTH_ENABLED", "RUST_DOCUMENT_RUNTIME_ENABLED", "RUST_GENERATION_ENABLED", "RUST_GENERATION_PROMOTION_ENABLED", "RUST_DELIVERY_ENABLED"):
        assert key not in active


def test_rs256_is_the_only_auth_contract():
    base = read("config/settings/base.py")
    auth = read("rust/crates/auth/src/lib.rs")
    preflight = read("scripts/vps_preflight.py")
    assert 'JWT_ALGORITHM = "RS256"' in base
    assert "JWT_VERIFYING_KEY_B64 is required" in auth
    assert 'JWT_VERIFYING_KEY")' not in auth
    assert "JWT_ALGORITHM must be RS256" in preflight
    assert "HS256" not in preflight


def test_django_image_is_control_plane_only():
    prod = read("Dockerfile.production")
    assert "eclipse-temurin" not in prod
    assert "mysql" not in prod.lower()
    assert "mariadb" not in prod.lower()
    assert "fonts-" not in prod
    assert "requirements/prod.txt" in prod
    assert "--uid 1000" in prod and "--gid 1000" in prod
    assert not (ROOT / "requirements.txt").exists()


def test_django_compose_does_not_receive_worker_secrets():
    compose = yaml.safe_load(read("docker-compose.vps.yml"))
    common = compose["x-backend-common"]
    assert "env_file" not in common
    web_env = common.get("environment", {})
    for key in (
        "ZATCA_PHASE2_LOCAL_SECRET_ENCRYPTION_KEY",
        "RUST_ZATCA_JOB_SECRET_KEY",
        "RUST_ZATCA_CHECKPOINT_SECRET_KEY",
        "RUST_DELIVERY_SIGNING_KEY",
    ):
        assert key not in web_env
    services = compose["services"]
    assert "ZATCA_PHASE2_LOCAL_SECRET_ENCRYPTION_KEY" in services["rust-worker-zatca"]["environment"]
    assert "RUST_ZATCA_CHECKPOINT_SECRET_KEY" in services["rust-worker-zatca-orchestrator"]["environment"]
    assert "RUST_DELIVERY_SIGNING_KEY" in services["rust-api"]["environment"]


def test_native_rust_phase1_and_renderer_exist():
    phase1 = read("rust/crates/documents/src/phase1.rs")
    writes = read("rust/crates/documents/src/write.rs")
    renderer = read("rust/crates/renderer/src/lib.rs")
    assert "phase1_qr" in phase1
    assert "zatca_zatcadocumentrecord" in phase1
    assert "status='issued', is_locked=TRUE" in writes
    assert "sync_phase1_record(&mut tx" in writes
    assert "phase1_frozen" in read("rust/crates/generation/src/lib.rs")
    assert "printpdf" in read("rust/crates/renderer/Cargo.toml")
    assert "docx" in renderer.lower()


def test_nginx_has_final_ownership_model():
    for path in ("nginx/fatoora.conf", "frontend/fatoora/nginx.vps.conf"):
        nginx = read(path)
        assert "location /api/v1/" in nginx
        assert "location ^~ /api/v1/auth/" in nginx
        assert "location /api/v1/zatca/" in nginx
        assert "rust-generation" not in nginx
        assert "/api/v1/runtime/" not in nginx
        fallback = nginx.index("location /api/v1/ {")
        for route in ("plans-products", "usage-storage", "history", "payment-billing"):
            assert 0 <= nginx.index(f"location ^~ /api/v1/billing/{route}/") < fallback


def test_legacy_python_dependencies_removed():
    requirements = read("requirements/base.txt") + read("requirements/prod.txt")
    for name in ("django-filter", "pydantic", "num2words", "reportlab", "python-docx", "celery", "redis", "uvicorn"):
        assert name not in requirements.lower()
