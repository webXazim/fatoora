from pathlib import Path
import re
import runpy
import stat
import subprocess
import sys
import yaml

ROOT=Path(__file__).resolve().parents[1]
def read(path): return (ROOT/path).read_text(encoding='utf-8')


def test_deploy_check_accepts_only_the_configured_ssh_admin_csrf_exception(settings):
    from apps.common.checks import production_security_checks

    public_origin = "https://fatoora.crescentsphere.com"
    admin_origin = "http://localhost:18084"
    cases = [
        (True, [public_origin, admin_origin], False),
        (False, [public_origin], False),
        (False, [public_origin, admin_origin], True),
        (True, [public_origin], True),
        (True, [admin_origin], True),
        (True, [public_origin, admin_origin, "http://localhost:8088"], True),
        (True, ["https://*.crescentsphere.com", admin_origin], True),
    ]
    for enabled, origins, rejected in cases:
        settings.DOCGEN_SSH_ADMIN_ENABLED = enabled
        settings.CSRF_TRUSTED_ORIGINS = origins
        assert ("docgen.E004" in {message.id for message in production_security_checks(None)}) == rejected


def test_candidate_build_does_not_promote_production_tags():
    build=read('scripts/build-vps-images.sh')
    assert 'Production tags were NOT changed' in build
    assert 'docker tag "$backend_release" cs-fatoora-backend:production' not in build
    promote=read('scripts/promote-vps-images.sh')
    assert "release_gate_passed" in promote
    assert ':previous' in promote

def test_final_cutover_requires_recovery_and_renderer_evidence():
    cutover=read('scripts/final-cutover.sh')
    for marker in ('restore-rehearsal-latest.json','recovery-drill-latest.json','renderer-corpus/manifest.json','zatca-regression-audit.py','production-health-audit.py','http-load-smoke.py'):
        assert marker in cutover

def test_backup_retention_and_restore_rehearsal_exist():
    backup=read('scripts/vps-backup.sh')
    assert 'BACKUP_RETENTION_DAYS' in backup and "cs-fatoora-system-*.tar.gz.age" in backup
    restore=read('scripts/vps-restore-rehearsal.sh')
    assert 'CREATE DATABASE' in restore and 'DROP DATABASE IF EXISTS' in restore
    assert 'production data was not modified' in restore

def test_nats_monitoring_stays_private_and_is_audited():
    compose=yaml.safe_load(read('docker-compose.vps.yml'))
    nats=compose['services']['nats']
    assert 'ports' not in nats
    assert '8222' in [str(v) for v in nats.get('expose',[])]
    audit=read('scripts/production-health-audit.py')
    assert '/jsz?streams=true&consumers=true' in audit

def test_database_connection_budget_and_slow_query_observability():
    compose=read('docker-compose.vps.yml')
    preflight=read('scripts/vps_preflight.py')
    assert 'POSTGRES_MAX_CONNECTIONS' in compose
    assert 'log_min_duration_statement' in compose
    assert 'track_io_timing=on' in compose
    assert 'rust_pool_budget' in preflight and 'reserved_admin_connections' in preflight

def test_final_resource_floor_is_enforced():
    preflight=read('scripts/vps_preflight.py')
    assert 'DOCGEN_MIN_RAM_MB' in preflight
    assert 'DOCGEN_MIN_CPU_COUNT' in preflight
    assert 'DOCGEN_MIN_FREE_DISK_MB' in preflight

def test_recovery_drill_is_destructive_opt_in_only():
    drill=read('scripts/recovery-drill.sh')
    assert 'YES_I_AM_USING_STAGING' in drill
    assert 'I_ACCEPT_PRODUCTION_DISRUPTION' in drill
    assert 'restart nats' in drill and 'restart db' in drill
    assert drill.count('--allow-pre-migration-schema') == 2


def test_pre_cutover_recovery_is_schema_aware_but_deploy_audit_remains_strict():
    audit = read('scripts/production-health-audit.py')
    restore = read('scripts/vps-restore-rehearsal.sh')
    deploy = read('scripts/deploy-production.sh')
    assert '--allow-pre-migration-schema' in audit
    assert "to_regclass('public.engine_enginejob')" in audit
    assert "to_regclass('public.engine_enginejob')" in restore
    assert '--allow-pre-migration-schema' not in deploy


def test_deploy_repairs_persistent_static_volume_before_collectstatic():
    runtime = read("scripts/apply-production-runtime.sh")
    ownership = runtime.index("--cap-add CHOWN")
    collectstatic = runtime.index("manage.py collectstatic")
    assert ownership < collectstatic
    assert "--user 0:0" in runtime
    assert "web -R 1000:1000 /app/staticfiles" in runtime



def test_deploy_production_is_the_single_safe_release_entrypoint():
    deploy = read("scripts/deploy-production.sh")
    runtime = read("scripts/apply-production-runtime.sh")
    rollback = read("scripts/rollback-production.sh")
    for marker in (
        "build-vps-images.sh",
        "final-release-gate.sh",
        "promote-vps-images.sh",
        "apply-production-runtime.sh",
        "DOCGEN_RUNTIME_VALIDATE_ONLY=1",
        "Promotion verification failed",
    ):
        assert marker in deploy
    assert 'sha256sum "$env_file"' in deploy
    assert '--force-recreate "${application_services[@]}"' in runtime
    assert "verify_running_image frontend cs-fatoora-frontend:production" in runtime
    assert "Public HTTPS readiness passed" in runtime
    assert "DB_PASSWORD change detected; deploy-production.sh will rotate" in runtime
    assert "Rotating PostgreSQL role password to match .env.production" in runtime
    assert "PostgreSQL role password reconciliation verified" in runtime
    assert runtime.index("bash scripts/vps-backup.sh") < runtime.index("Rotating PostgreSQL role password")
    assert "bash scripts/apply-production-runtime.sh" in rollback
    assert "bash scripts/deploy-production.sh" not in rollback


def test_deploy_reads_existing_postgres_identity_without_extra_lines():
    script = read("scripts/apply-production-runtime.sh")
    parser = script.split('old_db_identity_text="$(')[1].split("python3 -c '", 1)[1].split("\n')", 1)[0]
    result = subprocess.run(
        [sys.executable, "-c", parser],
        input="POSTGRES_PASSWORD=fixture=credential\r\nPOSTGRES_USER=fatoora\r\nPOSTGRES_DB=invoice_db\r\n",
        text=True,
        capture_output=True,
        check=True,
    )
    assert result.stdout.splitlines() == ["invoice_db", "fatoora", "fixture=credential"]
    assert "--host db" in script


def test_final_cutover_is_explicit_opt_in():
    cutover=read('scripts/final-cutover.sh')
    assert 'I_ACCEPT_FINAL_PRODUCTION_CUTOVER' in cutover
    assert 'final-release-gate.sh' in cutover
    assert 'promote-vps-images.sh' in cutover

def test_worker_only_monitoring_and_secret_boundary_remains():
    compose=yaml.safe_load(read('docker-compose.vps.yml'))
    web=compose['x-backend-common']['environment']
    for secret in ('ZATCA_PHASE2_LOCAL_SECRET_ENCRYPTION_KEY','RUST_ZATCA_CHECKPOINT_SECRET_KEY','RUST_DELIVERY_SIGNING_KEY'):
        assert secret not in web

def test_offline_image_archive_cannot_overwrite_production_before_gate():
    pack = read('scripts/package-vps-images.ps1')
    load = read('scripts/load-vps-images.sh')
    assert 'release-' in pack
    assert 'manifest.json' in pack
    assert ':production' not in '\n'.join(line for line in pack.splitlines() if 'docker save' in line.lower())
    assert "release-" in load
    assert 'docker load' in load
    assert 'cs-fatoora-backend:production' not in load
    assert 'promote-vps-images.sh' in load


def test_party_search_has_final_runtime_indexes():
    migration = read('apps/parties/migrations/0004_rust_party_search_indexes.py')
    runtime = read('rust/crates/business-runtime/src/lib.rs')
    audit = read('scripts/production-health-audit.py')
    for name in (
        'parties_business_name_runtime_idx',
        'parties_business_updated_runtime_idx',
        'parties_business_search_trgm_idx',
    ):
        assert name in migration
        assert name in audit
    assert 'gin_trgm_ops' in migration
    assert "COALESCE(p.name,'') || ' ' || COALESCE(p.name_ar,'')" in runtime
    assert "ILIKE '%%'||$5||'%%'" in runtime


def test_vps_setup_generates_independent_internal_runtime_keys():
    setup = read('scripts/configure-vps.py')
    for key in (
        'RUST_DELIVERY_SIGNING_KEY',
        'ZATCA_PHASE2_LOCAL_SECRET_ENCRYPTION_KEY',
        'RUST_ZATCA_JOB_SECRET_KEY',
        'RUST_ZATCA_CHECKPOINT_SECRET_KEY',
    ):
        assert key in setup
    assert 'secrets.token_bytes(32)' in setup


def test_zatca_setup_transport_mode_is_strictly_typed_and_refresh_is_current():
    setup = read('frontend/fatoora/src/features/zatca/Phase2ProductionSetup.tsx')
    detail = read('frontend/fatoora/src/features/zatca/Phase2ProductionDocumentDetail.tsx')
    types = read('frontend/fatoora/src/features/zatca/server/types.ts')
    assert 'transport_mode: "disabled" | "live";' in types
    assert 'titleCase(profile.transport_mode)' in setup
    assert 'submission.review.refetch()' in detail
    assert 'attemptsQuery.refetch()' not in detail


def test_final_cutover_accepts_current_git_commit_without_literal_placeholder():
    for path in ('scripts/final-cutover.sh','scripts/final-release-gate.sh','scripts/promote-vps-images.sh'):
        script = read(path)
        assert 'git rev-parse --short=12 HEAD' in script
        assert 'Do not type angle brackets literally.' in script


def test_configure_vps_merges_new_template_keys_without_overwriting_existing_values():
    setup = read('scripts/configure-vps.py')
    assert 'Upgrade-safe merge' in setup
    assert 'if key not in existing' in setup
    assert 'example_values = parse_values(load_lines(EXAMPLE_ENV))' in setup
    for placeholder in ('"CHANGE_ME"', '"YOUR_"', '"EXAMPLE.COM"'):
        assert placeholder in setup


def test_configure_vps_replaces_duplicate_environment_keys_with_one_current_value():
    namespace = runpy.run_path(str(ROOT / 'scripts/configure-vps.py'))
    lines = [
        'DOCGEN_HOST_UID=1000',
        '# retained comment',
        'DOCGEN_HOST_UID=1001',
        'DOCGEN_HOST_GID=1000',
    ]
    namespace['set_value'](lines, 'DOCGEN_HOST_UID', '2000')
    assert [line for line in lines if line.startswith('DOCGEN_HOST_UID=')] == ['DOCGEN_HOST_UID=2000']
    assert namespace['parse_values'](lines)['DOCGEN_HOST_UID'] == '2000'


def test_vps_generate_only_initializes_without_external_inputs(tmp_path, monkeypatch, capsys):
    setup = runpy.run_path(str(ROOT / "scripts/configure-vps.py"))["main"]
    monkeypatch.setitem(setup.__globals__, "generate_jwt_keypair", lambda: ("test-private", "test-public"))
    runtime = tmp_path / ".env.production"
    monkeypatch.setattr(sys, "argv", ["configure-vps", "--generate-only", "--env-file", str(runtime)])
    assert setup() == 0
    initial = runtime.read_bytes()
    assert b"JWT_SIGNING_KEY_B64=test-private" in initial
    assert b"CHANGE_ME_DJANGO_SECRET_KEY" not in initial
    assert (tmp_path / ".env").is_file()
    assert "CLOUDFLARE_TUNNEL_TOKEN in .env" in capsys.readouterr().out
    assert setup() == 0 and runtime.read_bytes() == initial
    runtime.write_bytes(initial.replace(b"JWT_VERIFYING_KEY_B64=test-public", b"JWT_VERIFYING_KEY_B64="))
    assert setup() == 2
    assert b"JWT_SIGNING_KEY_B64=test-private" in runtime.read_bytes()


def test_vps_preview_requires_mail_but_defers_billing_backup_and_phase2(tmp_path, monkeypatch):
    setup = runpy.run_path(str(ROOT / "scripts/configure-vps.py"))["main"]
    monkeypatch.setitem(setup.__globals__, "generate_jwt_keypair", lambda: ("test-private", "test-public"))
    runtime = tmp_path / ".env.production"
    inputs = tmp_path / ".env"
    seed = (
        "CS_MAILER_API_KEY=cs_live_synthetic\nDEFAULT_FROM_EMAIL=mailer@fatoora.invalid\n"
        "CLOUDFLARE_TUNNEL_TOKEN=syntheticTunnelToken\n"
    )
    inputs.write_text(seed + "FATOORA_PREVIEW_MODE=true\n", encoding="utf-8")
    monkeypatch.setattr(sys, "argv", ["configure-vps", "--non-interactive", "--env-file", str(runtime)])
    assert setup() == 0
    parse = setup.__globals__["parse_values"]
    preview = parse(runtime.read_text(encoding="utf-8").splitlines())
    assert parse(inputs.read_text(encoding="utf-8").splitlines())["FATOORA_MODE"] == "preview"
    assert preview["ZATCA_PHASE2_ENABLED"] == "false"
    assert preview["ZATCA_PHASE2_ALLOW_LIVE_TRANSPORT"] == "false"
    assert preview["BILLING_TEST_PLAN_ACTIVATION"] == "true"
    assert preview["BILLING_INVOICE_PAYMENT_METHODS"] == ""
    pin = tmp_path / "secrets/zatca-pkcs11-pin"
    pin.write_text("syntheticPin\n", encoding="utf-8")
    inputs.write_text(seed + "FATOORA_MODE=connected-test\n", encoding="utf-8")
    assert setup() == 0
    connected = parse(runtime.read_text(encoding="utf-8").splitlines())
    assert connected["ZATCA_PHASE2_ENABLED"] == "true"
    assert connected["ZATCA_PHASE2_RUNTIME_MODE"] == "development"
    assert connected["ZATCA_PHASE2_ALLOW_LIVE_TRANSPORT"] == "false"
    assert connected["ZATCA_PHASE2_PRODUCTION_BASE_URL"] == ""
    assert connected["ZATCA_PHASE2_SANDBOX_BASE_URL"] == "https://gw-fatoora.zatca.gov.sa"
    assert connected["ZATCA_PHASE2_SIMULATION_BASE_URL"] == "https://gw-fatoora.zatca.gov.sa"
    assert setup() == 0
    assert parse(runtime.read_text(encoding="utf-8").splitlines()) == connected
    pin.unlink()
    inputs.write_text(seed + "FATOORA_MODE=production\n", encoding="utf-8")
    assert setup() == 2
    production = parse(runtime.read_text(encoding="utf-8").splitlines())
    assert production["ZATCA_PHASE2_ENABLED"] == "true"
    assert production["ZATCA_PHASE2_RUNTIME_MODE"] == "production"
    assert production["ZATCA_PHASE2_PRODUCTION_BASE_URL"] == "https://gw-fatoora.zatca.gov.sa"
    assert production["ZATCA_PHASE2_ALLOW_LIVE_TRANSPORT"] == "false"
    assert production["BILLING_TEST_PLAN_ACTIVATION"] == "false"
    assert production["BILLING_INVOICE_PAYMENT_METHODS"] == "bank-transfer"
    assert preview["DB_PASSWORD"] == production["DB_PASSWORD"]


def test_vps_bootstrap_imports_and_rotates_tunnel_token_without_regenerating_keys(tmp_path, monkeypatch, capsys):
    setup = runpy.run_path(str(ROOT / "scripts/configure-vps.py"))["main"]
    monkeypatch.setitem(setup.__globals__, "generate_jwt_keypair", lambda: ("test-private", "test-public"))
    env_path = tmp_path / ".env.production"
    input_path = tmp_path / ".env"
    token_path = tmp_path / "secrets" / "cloudflare-tunnel-token"
    token_path.parent.mkdir()
    (token_path.parent / "zatca-pkcs11-pin").write_text("fixturePIN\n", encoding="utf-8")
    monkeypatch.setattr(sys, "argv", ["configure-vps", "--non-interactive", "--env-file", str(env_path)])
    inputs = (
        "CS_MAILER_API_KEY=cs_live_synthetic\n"
        "DEFAULT_FROM_EMAIL='CS Fatoora <deploy@fatoora.invalid>'\n"
        "BACKUP_AGE_RECIPIENT=age1synthetic\n"
        "BILLING_BANK_TRANSFER_INSTRUCTIONS=Test bank instructions\n"
        "BILLING_INVOICE_DUE_DAYS=8\n"
        "ZATCA_PHASE2_ALLOW_LIVE_TRANSPORT=true\n"
    )
    input_path.write_text(inputs + "CLOUDFLARE_TUNNEL_TOKEN=fixtureOriginalToken\n", encoding="utf-8")
    assert setup() == 0
    generated = env_path.read_bytes()
    assert b"APP_DOMAIN=fatoora.crescentsphere.com" in generated
    assert b"BILLING_INVOICE_DUE_DAYS='8'" in generated
    assert b"ZATCA_PHASE2_ALLOW_LIVE_TRANSPORT=false" in generated
    assert b"CLOUDFLARE_TUNNEL_TOKEN" not in generated
    assert b"fixtureOriginalToken" not in generated
    assert token_path.read_text(encoding="utf-8") == "fixtureOriginalToken\n"
    read_values = setup.__globals__["parse_values"]
    template = read_values(read(".env.vps.example").splitlines())
    compact = read_values(input_path.read_text(encoding="utf-8").splitlines())
    assert template.keys() == compact.keys()
    assert "BILLING_INVOICE_DUE_DAYS" not in compact
    assert "ZATCA_PHASE2_ALLOW_LIVE_TRANSPORT=true" in (tmp_path / ".env.vps-overrides").read_text(encoding="utf-8")

    pinned_image = read_values(read(".env.production.example").splitlines())["CLOUDFLARED_IMAGE"]
    assert f"CLOUDFLARED_IMAGE={pinned_image}".encode() in generated
    env_path.write_bytes(generated.replace(pinned_image.encode(), b"cloudflare/cloudflared:latest"))
    input_path.write_text(inputs + "CLOUDFLARE_TUNNEL_TOKEN='fixtureRotatedToken'\n", encoding="utf-8")
    assert setup() == 0
    assert env_path.read_bytes() == generated
    assert token_path.read_text(encoding="utf-8") == "fixtureRotatedToken\n"
    assert "fixtureRotatedToken" not in capsys.readouterr().out

    if sys.platform != "win32":
        for secret_file in (input_path, env_path, token_path):
            assert stat.S_IMODE(secret_file.stat().st_mode) == 0o600

    input_path.write_text("", encoding="utf-8")
    assert setup() == 0
    assert token_path.read_text(encoding="utf-8") == "fixtureRotatedToken\n"
    assert env_path.read_bytes() == generated
    assert input_path.read_text(encoding="utf-8") == read(".env.vps.example")


def test_vps_tunnel_origin_is_loopback_only_and_admin_keeps_its_own_listener():
    compose = yaml.safe_load(read("docker-compose.vps.yml"))["services"]
    assert compose["frontend"]["ports"] == ["127.0.0.1:18084:8082"]
    assert {name for name, service in compose.items() if service.get("ports")} == {"frontend"}
    assert compose["cloudflared"]["network_mode"] == "service:frontend"
    assert all(service.get("network_mode") != "host" for service in compose.values())
    assert "listen 127.0.0.1:8088;" in read("frontend/fatoora/nginx.vps.conf")
    assert "listen [::1]:8088;" in read("frontend/fatoora/nginx.vps.conf")
    assert "127.0.0.1:0" in compose["cloudflared"]["command"]
    validate = runpy.run_path(str(ROOT / "scripts/vps_preflight.py"))["valid_frontend_ports"]
    local = {"host_ip": "127.0.0.1", "published": "8088", "target": 8080}
    admin = {"host_ip": "127.0.0.1", "published": "18084", "target": 8082}
    assert validate([])
    assert validate([admin])
    assert not validate([local, admin])
    assert not validate([local])
    assert not validate([{**admin, "target": 8080}])
    assert not validate([{**admin, "host_ip": "0.0.0.0"}])


def test_vps_secret_rotation_updates_only_the_selected_credential(tmp_path, monkeypatch, capsys):
    rotate = runpy.run_path(str(ROOT / "scripts/rotate-vps-secret.py"))["main"]
    monkeypatch.setitem(rotate.__globals__, "ROOT", tmp_path)
    monkeypatch.setattr("subprocess.check_output", lambda *args, **kwargs: "")
    monkeypatch.setattr("secrets.token_urlsafe", lambda size: "synthetic-new-db-password")
    config = rotate.__globals__["config"]
    monkeypatch.setitem(config, "generate_jwt_keypair", lambda: ("new-private", "new-public"))
    runtime = tmp_path / ".env.production"
    runtime.write_text(
        "DB_PASSWORD=old\n DB_PASSWORD = duplicate\nJWT_SIGNING_KEY_B64=old-private\n"
        "JWT_VERIFYING_KEY_B64=old-public\nSECRET_KEY=keep\n", encoding="utf-8",
    )
    monkeypatch.setattr(sys, "argv", ["rotate-vps-secret", "database"])
    assert rotate() == 0
    assert runtime.read_text(encoding="utf-8").count("DB_PASSWORD=") == 1
    monkeypatch.setattr(sys, "argv", ["rotate-vps-secret", "jwt"])
    assert rotate() == 0
    assert config["parse_values"](config["load_lines"](runtime)) == {
        "DB_PASSWORD": "synthetic-new-db-password",
        "JWT_SIGNING_KEY_B64": "new-private",
        "JWT_VERIFYING_KEY_B64": "new-public",
        "SECRET_KEY": "keep",
    }
    output = capsys.readouterr().out
    assert "synthetic-new-db-password" not in output and "new-private" not in output


def test_vps_tunnel_rotation_recreates_only_connector_and_keeps_token_out_of_commands(tmp_path, monkeypatch):
    rotate = runpy.run_path(str(ROOT / "scripts/rotate-vps-secret.py"))["main"]
    monkeypatch.setitem(rotate.__globals__, "ROOT", tmp_path)
    monkeypatch.setitem(rotate.__globals__, "getpass", lambda _: "syntheticTokenabc123=")
    monkeypatch.setattr(sys, "stdin", type("Terminal", (), {"isatty": lambda self: True})())
    with monkeypatch.context() as terminal:
        terminal.setattr(sys.stderr, "isatty", lambda: True)
        calls = []
        terminal.setattr("subprocess.run", lambda command, **_: calls.append(command))
        terminal.setattr("subprocess.check_output", lambda command, **_: calls.append(command) or ("200" if command[0] == "curl" else ""))
        runtime = tmp_path / ".env.production"
        runtime.write_text("APP_DOMAIN=fatoora.crescentsphere.com\n", encoding="utf-8")
        inputs = tmp_path / ".env"
        inputs.write_text("CLOUDFLARE_TUNNEL_TOKEN=previous\nOTHER_SETTING=keep\n", encoding="utf-8")
        terminal.setattr(sys, "argv", ["rotate-vps-secret", "tunnel"])
        assert rotate() == 0
    assert (tmp_path / "secrets/cloudflare-tunnel-token").read_text(encoding="utf-8") == "syntheticTokenabc123=\n"
    assert inputs.read_text(encoding="utf-8") == "OTHER_SETTING=keep\nCLOUDFLARE_TUNNEL_TOKEN=syntheticTokenabc123=\n"
    assert calls[-2][-5:] == ["up", "-d", "--no-deps", "--force-recreate", "cloudflared"]
    assert all("syntheticTokenabc123=" not in arg for call in calls for arg in call)


def test_vps_identity_uses_original_deploy_account_when_invoked_through_sudo(monkeypatch):
    monkeypatch.setattr('os.getuid', lambda: 0, raising=False)
    monkeypatch.setattr('os.getgid', lambda: 0, raising=False)
    monkeypatch.setenv('SUDO_UID', '1007')
    monkeypatch.setenv('SUDO_GID', '1008')
    for relative in ('scripts/configure-vps.py', 'scripts/vps_preflight.py'):
        namespace = runpy.run_path(str(ROOT / relative))
        assert namespace['deployment_account_ids']() == (1007, 1008)


def test_production_env_template_is_unique_complete_and_invoice_first():
    template = read('.env.production.example')
    compose = read('docker-compose.vps.yml')
    keys = re.findall(r'^([A-Z][A-Z0-9_]*)=', template, re.MULTILINE)
    assert len(keys) == len(set(keys)), 'production environment template contains duplicate keys'
    compose_keys = set(re.findall(r'(?<!\$)\$\{([A-Z][A-Z0-9_]*)', compose))
    assert compose_keys <= set(keys), f'production template misses Compose keys: {sorted(compose_keys - set(keys))}'
    for marker in (
        'BILLING_PROVIDER_DEFAULT=invoice',
        'BILLING_INVOICE_PAYMENT_METHODS=bank-transfer',
        'BILLING_PAYPAL_API_BASE_URL=https://api-m.paypal.com',
        'DOCGEN_SECURITY_HEADERS_ENABLED=true',
        'RUST_DISPATCHER_CONCURRENCY=4',
    ):
        assert marker in template


def test_sqlx_from_row_macros_are_enabled_workspace_wide():
    cargo = read("rust/Cargo.toml")
    assert 'sqlx = { version = "0.8.6"' in cargo
    sqlx_line = next(line for line in cargo.splitlines() if line.startswith("sqlx = "))
    assert '"macros"' in sqlx_line
    assert 'derive(Debug, Clone, FromRow)' in read("rust/crates/renderer/src/lib.rs")


def test_zatca_orchestration_never_binds_mutable_json_value_directly():
    source = read("rust/crates/zatca-orchestration/src/lib.rs")
    assert ".bind(metadata)" not in source
    assert ".bind(&*metadata)" in source


def test_financial_parity_does_not_borrow_definition_after_move():
    src = read("rust/crates/documents/src/lib.rs")
    assert "let money_impacting = is_money_impacting_document(&row.definition_code);" in src
    assert "money_impacting: is_money_impacting_document(&row.definition_code)" not in src


def test_create_and_generate_sets_phase2_correction_flag_explicitly():
    source = read("rust/services/api/src/main.rs")
    marker = "async fn document_create_and_generate("
    start = source.index(marker)
    end = source.index("async fn document_archive(", start)
    block = source[start:end]
    assert "allow_phase2_correction:false" in block
    assert "phase2_create_and_generate_disabled" in block


def test_all_create_document_request_initializers_include_phase2_correction_field():
    import re
    root = ROOT / "rust"
    offenders = []
    for path in root.rglob("*.rs"):
        text = path.read_text(encoding="utf-8")
        for match in re.finditer(r"CreateDocumentRequest\s*\{", text):
            # Struct definition is not an initializer.
            prefix = text[max(0, match.start()-40):match.start()]
            if "struct " in prefix:
                continue
            # Find the matching closing brace with a simple brace counter.
            i = match.end() - 1
            depth = 0
            in_string = False
            escaped = False
            while i < len(text):
                ch = text[i]
                if in_string:
                    if escaped:
                        escaped = False
                    elif ch == "\\":
                        escaped = True
                    elif ch == '"':
                        in_string = False
                else:
                    if ch == '"':
                        in_string = True
                    elif ch == '{':
                        depth += 1
                    elif ch == '}':
                        depth -= 1
                        if depth == 0:
                            break
                i += 1
            block = text[match.start():i+1]
            if "allow_phase2_correction" not in block:
                offenders.append(f"{path.relative_to(ROOT)}:{text.count(chr(10),0,match.start())+1}")
    assert offenders == [], offenders


def test_rust_include_macros_are_self_contained_inside_rust_build_context():
    import re
    rust_root = (ROOT / "rust").resolve()
    offenders = []
    missing = []
    for path in rust_root.rglob("*.rs"):
        text = path.read_text(encoding="utf-8")
        for match in re.finditer(r'include_(?:str|bytes)!\(\s*"([^"]+)"\s*\)', text, re.S):
            target = (path.parent / match.group(1)).resolve()
            if not target.exists():
                missing.append(f"{path.relative_to(ROOT)} -> {target}")
            if rust_root not in target.parents and target != rust_root:
                offenders.append(f"{path.relative_to(ROOT)} -> {target}")
    assert missing == [], missing
    assert offenders == [], offenders


def test_domain_financial_parity_fixture_is_crate_local_for_docker_build():
    source = read("rust/crates/domain/src/lib.rs")
    fixture = ROOT / "rust/crates/domain/tests/fixtures/rust_financial_parity.json"
    assert '../tests/fixtures/rust_financial_parity.json' in source
    assert '../../../../tests/fixtures/rust_financial_parity.json' not in source
    assert fixture.exists()


def test_candidate_build_fails_fast_when_zatca_sdk_source_is_missing():
    build = read("scripts/build-vps-images.sh")
    verify = read("scripts/verify-zatca-sdk-source.sh")
    assert "bash scripts/verify-zatca-sdk-source.sh" in build
    assert "zatca-einvoicing-sdk-238-R3.4.8.jar" in verify
    assert "UBL-Invoice-2.1.xsd" in verify
    assert "20210819_ZATCA_E-invoice_Validation_Rules.xsl" in verify
    assert "private-key material" in verify


def test_release_gate_preflights_candidate_images_before_promotion():
    gate = read("scripts/final-release-gate.sh")
    preflight = read("scripts/vps_preflight.py")
    assert 'DOCGEN_PREFLIGHT_IMAGE_TAG="release-${commit}"' in gate
    assert 'os.environ.get("DOCGEN_PREFLIGHT_IMAGE_TAG", "production")' in preflight
    assert 'f"cs-fatoora-rust-runtime:{image_tag}"' in preflight
    assert 'f"cs-fatoora-rust-zatca:{image_tag}"' in preflight


def test_release_gate_uses_offline_build_probe_not_live_socket_probe():
    gate = read("scripts/final-release-gate.sh")
    api = read("rust/services/api/src/main.rs")
    assert "/usr/local/bin/docgen-runtime-api probe-build" in gate
    assert "/usr/local/bin/docgen-runtime-api probe-live" not in gate
    assert 'Some("probe-build") => return probe_build()' in api
    assert 'BUILD_SHA == "unknown"' in api


def test_zatca_candidate_gate_uses_the_configured_absolute_java_runtime():
    gate = read("scripts/final-release-gate.sh")
    compose = read("docker-compose.vps.yml")
    assert "test -x /opt/java/openjdk/bin/java" in gate
    assert "command -v java" not in gate
    assert "ZATCA_PHASE2_SDK_JAVA_BIN: /opt/java/openjdk/bin/java" in compose


def test_zatca_transport_index_name_matches_committed_migration_state():
    models = read("apps/zatca/models.py")
    migration = read("apps/zatca/migrations/0018_rust_transport_contract.py")
    name = "zatca_zatca_transp_8249ff_idx"
    assert name in models
    assert name in migration


def test_generation_processing_update_qualifies_joined_lifecycle_columns():
    generation = read("rust/crates/generation/src/lib.rs")
    assert "started_at = COALESCE(run.started_at, NOW())" in generation
    assert "started_at = COALESCE(started_at, NOW())" not in generation


def test_jwt_key_generator_recovers_missing_fragment_without_rotating_pair():
    script = read("scripts/generate-jwt-rs256-keypair.sh")
    assert 'Incomplete JWT keypair' in script
    assert 'cmp -s "$expected_public" "$public_key"' in script
    assert 'RS256 keypair ready' in script
    assert 'Refusing to overwrite an existing JWT keypair' not in script
