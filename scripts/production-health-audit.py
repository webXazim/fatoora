#!/usr/bin/env python3
"""Read-only production health/performance audit for the final Rust runtime.

Runs entirely through Docker Compose so the database and NATS monitoring ports
remain private.  The script is safe on production: it performs SELECT/EXPLAIN
ANALYZE reads only and writes a JSON report locally when requested.
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
import time
import shutil
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
ENV = ROOT / ".env.production"
COMPOSE = ["docker", "compose", "--env-file", str(ENV), "-f", str(ROOT / "docker-compose.vps.yml")]
BASE_SERVICES = (
    "db", "nats", "web", "account-email-worker", "rust-api", "rust-dispatcher", "rust-worker",
    "rust-worker-delivery", "rust-worker-renderer", "frontend", "cloudflared",
)


def load_env() -> dict[str, str]:
    values: dict[str, str] = {}
    for raw in ENV.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if line and not line.startswith("#") and "=" in line:
            key, value = line.split("=", 1)
            values[key.strip()] = value.strip().strip('"').strip("'")
    return values


def run(args: list[str], *, timeout: int = 30) -> str:
    return subprocess.check_output(args, cwd=ROOT, text=True, timeout=timeout).strip()


def psql(sql: str, env: dict[str, str], *, timeout: int = 30) -> str:
    return run(COMPOSE + ["exec", "-T", "db", "psql", "-X", "-v", "ON_ERROR_STOP=1", "-U", env["DB_USER"], "-d", env["DB_NAME"], "-At", "-c", sql], timeout=timeout)


def scalar(sql: str, env: dict[str, str], cast=int) -> Any:
    value = psql(sql, env)
    return cast(value) if value else cast()


def inspect_service(service: str) -> dict[str, Any]:
    cid = run(COMPOSE + ["ps", "-q", service])
    if not cid:
        return {"service": service, "running": False, "health": "missing"}
    payload = json.loads(run(["docker", "inspect", cid]))[0]
    state = payload.get("State") or {}
    return {
        "service": service,
        "running": bool(state.get("Running")),
        "health": (state.get("Health") or {}).get("Status", "none"),
        "restart_count": payload.get("RestartCount", 0),
        "started_at": state.get("StartedAt", ""),
    }


def explain(sql: str, env: dict[str, str]) -> dict[str, Any]:
    raw = psql(f"EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON) {sql}", env, timeout=60)
    parsed = json.loads(raw)
    root = parsed[0]
    plan = root.get("Plan") or {}
    return {
        "planning_ms": root.get("Planning Time", 0.0),
        "execution_ms": root.get("Execution Time", 0.0),
        "plan": plan,
    }


def plan_nodes(node: dict[str, Any]):
    yield node
    for child in node.get("Plans") or []:
        yield from plan_nodes(child)


def nats_jsz() -> dict[str, Any]:
    raw = run(COMPOSE + ["exec", "-T", "nats", "wget", "-q", "-O", "-", "http://127.0.0.1:8222/jsz?streams=true&consumers=true"], timeout=20)
    return json.loads(raw)


def collect_consumers(value: Any, output: list[dict[str, Any]]) -> None:
    if isinstance(value, dict):
        if "num_ack_pending" in value or "num_pending" in value or "num_redelivered" in value:
            output.append(value)
        for item in value.values():
            collect_consumers(item, output)
    elif isinstance(value, list):
        for item in value:
            collect_consumers(item, output)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", default="", help="Optional JSON report path")
    parser.add_argument("--max-oldest-job-seconds", type=int, default=300)
    parser.add_argument("--max-oldest-outbox-seconds", type=int, default=120)
    parser.add_argument("--max-sql-ms", type=float, default=150.0)
    parser.add_argument("--max-consumer-pending", type=int, default=1000)
    parser.add_argument(
        "--allow-pre-migration-schema",
        action="store_true",
        help="Allow recovery drills against the currently deployed schema before candidate migrations run",
    )
    args = parser.parse_args()

    env = load_env()
    failures: list[str] = []
    warnings: list[str] = []
    report: dict[str, Any] = {"schema_version": 2, "checked_at_epoch": time.time()}

    disk = shutil.disk_usage(ROOT)
    free_percent = (disk.free / disk.total * 100.0) if disk.total else 0.0
    report["host_disk"] = {
        "total_bytes": disk.total,
        "used_bytes": disk.used,
        "free_bytes": disk.free,
        "free_percent": round(free_percent, 2),
    }
    if free_percent < 5.0:
        failures.append(f"host filesystem free space below 5% ({free_percent:.1f}%)")
    elif free_percent < 15.0:
        warnings.append(f"host filesystem free space below 15% ({free_percent:.1f}%)")

    phase2_enabled = env.get("ZATCA_PHASE2_ENABLED", "true").strip().lower() in {"1","true","yes","on"}
    expected_services = list(BASE_SERVICES)
    if phase2_enabled:
        expected_services.extend(["rust-worker-zatca-orchestrator", "rust-worker-zatca"])
    services = [inspect_service(name) for name in expected_services]
    report["services"] = services
    for item in services:
        if not item["running"]:
            failures.append(f"service not running: {item['service']}")
        if item["health"] not in {"healthy", "none"}:
            failures.append(f"service unhealthy: {item['service']} ({item['health']})")
        if int(item.get("restart_count") or 0) > 3:
            warnings.append(f"service restart count >3: {item['service']} ({item['restart_count']})")

    db = {
        "connections": scalar("SELECT count(*) FROM pg_stat_activity WHERE datname=current_database()", env),
        "max_connections": scalar("SHOW max_connections", env),
        "long_active": scalar("SELECT count(*) FROM pg_stat_activity WHERE datname=current_database() AND state='active' AND query_start < now()-interval '30 seconds' AND pid<>pg_backend_pid()", env),
        "idle_in_tx": scalar("SELECT count(*) FROM pg_stat_activity WHERE datname=current_database() AND state='idle in transaction' AND state_change < now()-interval '60 seconds'", env),
    }
    engine_schema_present = psql(
        "SELECT to_regclass('public.engine_enginejob') IS NOT NULL "
        "AND to_regclass('public.engine_outboxevent') IS NOT NULL",
        env,
    ).strip().lower() in {"t", "true", "1"}
    db["engine_schema_present"] = engine_schema_present
    if engine_schema_present:
        db.update({
            "pending_jobs": scalar("SELECT count(*) FROM engine_enginejob WHERE state='pending' AND available_at<=now()", env),
            "oldest_pending_job_seconds": scalar("SELECT COALESCE(EXTRACT(EPOCH FROM now()-min(available_at))::bigint,0) FROM engine_enginejob WHERE state='pending' AND available_at<=now()", env),
            "expired_running_leases": scalar("SELECT count(*) FROM engine_enginejob WHERE state='running' AND lease_expires_at IS NOT NULL AND lease_expires_at<now()", env),
            "failed_jobs_24h": scalar("SELECT count(*) FROM engine_enginejob WHERE state='failed' AND updated_at>=now()-interval '24 hours'", env),
            "pending_outbox": scalar("SELECT count(*) FROM engine_outboxevent WHERE state IN ('pending','publishing') AND available_at<=now()", env),
            "oldest_outbox_seconds": scalar("SELECT COALESCE(EXTRACT(EPOCH FROM now()-min(available_at))::bigint,0) FROM engine_outboxevent WHERE state IN ('pending','publishing') AND available_at<=now()", env),
            "failed_outbox": scalar("SELECT count(*) FROM engine_outboxevent WHERE state='failed'", env),
        })
    else:
        db.update({
            "pending_jobs": 0,
            "oldest_pending_job_seconds": 0,
            "expired_running_leases": 0,
            "failed_jobs_24h": 0,
            "pending_outbox": 0,
            "oldest_outbox_seconds": 0,
            "failed_outbox": 0,
        })
        message = "candidate engine job/outbox schema has not been migrated yet"
        if args.allow_pre_migration_schema:
            warnings.append(message)
        else:
            failures.append(message)
    required_indexes = (
        "documents_bus_created_cursor",
        "documents_bus_status_cursor",
        "parties_business_name_runtime_idx",
        "parties_business_updated_runtime_idx",
        "parties_business_search_trgm_idx",
        "engine_job_lease_recovery_idx",
        "engine_job_pending_prio_idx",
        "outbox_lease_recovery_idx",
        "outbox_pending_priority_idx",
    )
    index_state = {}
    for index in required_indexes:
        present = psql(f"SELECT to_regclass('public.{index}') IS NOT NULL", env).strip().lower() in {"t","true","1"}
        index_state[index] = present
        if not present and args.allow_pre_migration_schema:
            warnings.append(f"candidate runtime index is not present before migration: {index}")
        elif not present:
            failures.append(f"required runtime index is missing: {index}")
    db["required_indexes"] = index_state
    report["postgres"] = db
    if db["long_active"]:
        warnings.append(f"{db['long_active']} PostgreSQL queries active >30s")
    if db["idle_in_tx"]:
        failures.append(f"{db['idle_in_tx']} PostgreSQL sessions idle in transaction >60s")
    if db["expired_running_leases"]:
        failures.append(f"{db['expired_running_leases']} running jobs have expired leases")
    if db["oldest_pending_job_seconds"] > args.max_oldest_job_seconds:
        failures.append(f"oldest runnable job is {db['oldest_pending_job_seconds']}s old")
    if db["oldest_outbox_seconds"] > args.max_oldest_outbox_seconds:
        failures.append(f"oldest publishable outbox event is {db['oldest_outbox_seconds']}s old")
    if db["failed_outbox"]:
        failures.append(f"{db['failed_outbox']} terminal failed outbox event(s) exist")
    if db["failed_jobs_24h"]:
        warnings.append(f"{db['failed_jobs_24h']} engine job(s) failed in the last 24 hours; review error codes before cutover")
    if db["connections"] >= max(1, int(db["max_connections"] * 0.8)):
        warnings.append(f"PostgreSQL connections at >=80% ({db['connections']}/{db['max_connections']})")

    business_id = psql("SELECT business_id::text FROM documents_document GROUP BY business_id ORDER BY count(*) DESC LIMIT 1", env)
    plans: dict[str, Any] = {}
    if business_id:
        doc_plan = explain(f"SELECT id,created_at,status,definition_id,total_amount FROM documents_document WHERE business_id='{business_id}'::uuid ORDER BY created_at DESC,id DESC LIMIT 50", env)
        plans["document_list"] = doc_plan
        if float(doc_plan["execution_ms"]) > args.max_sql_ms:
            failures.append(f"representative document-list query took {doc_plan['execution_ms']:.1f}ms")
        for node in plan_nodes(doc_plan["plan"]):
            if node.get("Node Type") == "Seq Scan" and node.get("Relation Name") == "documents_document" and int(node.get("Plan Rows") or 0) > 1000:
                warnings.append("representative document-list plan uses a large sequential scan")
        party_plan = explain(f"SELECT id,code,name,email,updated_at FROM parties_businessparty WHERE business_id='{business_id}'::uuid ORDER BY updated_at DESC LIMIT 50", env)
        plans["party_list"] = party_plan
        if float(party_plan["execution_ms"]) > args.max_sql_ms:
            failures.append(f"representative party-list query took {party_plan['execution_ms']:.1f}ms")
        sample_party = psql(f"SELECT left(name,8) FROM parties_businessparty WHERE business_id='{business_id}'::uuid AND name<>'' ORDER BY updated_at DESC LIMIT 1", env).strip()
        if sample_party:
            term = sample_party.replace("'", "''")
            search_plan = explain(
                f"SELECT id,code,name,email FROM parties_businessparty WHERE business_id='{business_id}'::uuid "
                f"AND (COALESCE(name,'') || ' ' || COALESCE(name_ar,'') || ' ' || COALESCE(code,'') || ' ' || COALESCE(vat_number,'') || ' ' || COALESCE(email,'')) ILIKE '%{term}%' LIMIT 50", env
            )
            plans["party_search"] = search_plan
            if float(search_plan["execution_ms"]) > args.max_sql_ms:
                failures.append(f"representative party-search query took {search_plan['execution_ms']:.1f}ms")
    if engine_schema_present:
        queue_plan = explain("SELECT id FROM engine_enginejob WHERE state='pending' AND available_at<=NOW() ORDER BY priority DESC, created_at ASC LIMIT 50", env)
        plans["engine_ready_jobs"] = queue_plan
        if float(queue_plan["execution_ms"]) > args.max_sql_ms:
            failures.append(f"representative engine ready-job query took {queue_plan['execution_ms']:.1f}ms")
        outbox_plan = explain("SELECT id FROM engine_outboxevent WHERE state='pending' AND available_at<=NOW() AND publish_attempts<max_publish_attempts ORDER BY priority DESC, created_at ASC LIMIT 50", env)
        plans["outbox_ready_events"] = outbox_plan
        if float(outbox_plan["execution_ms"]) > args.max_sql_ms:
            failures.append(f"representative outbox ready-event query took {outbox_plan['execution_ms']:.1f}ms")
    report["sql_plans"] = plans

    try:
        jsz = nats_jsz()
        consumers: list[dict[str, Any]] = []
        collect_consumers(jsz, consumers)
        nats_summary = {
            "memory": jsz.get("memory", 0),
            "storage": jsz.get("storage", 0),
            "streams": jsz.get("streams", jsz.get("streams_count", 0)),
            "consumers": len(consumers),
            "pending": sum(int(c.get("num_pending") or 0) for c in consumers),
            "ack_pending": sum(int(c.get("num_ack_pending") or 0) for c in consumers),
            "redelivered": sum(int(c.get("num_redelivered") or 0) for c in consumers),
        }
        report["jetstream"] = nats_summary
        if nats_summary["pending"] > args.max_consumer_pending:
            failures.append(f"JetStream consumer pending backlog is {nats_summary['pending']}")
        if nats_summary["ack_pending"] > args.max_consumer_pending:
            warnings.append(f"JetStream ack-pending count is {nats_summary['ack_pending']}")
        if nats_summary["redelivered"]:
            warnings.append(f"JetStream reports {nats_summary['redelivered']} redelivered message(s); inspect worker/job retry reasons")
    except (subprocess.SubprocessError, json.JSONDecodeError, OSError) as exc:
        failures.append(f"JetStream monitoring failed: {exc}")

    report["failures"] = failures
    report["warnings"] = warnings
    report["passed"] = not failures
    if args.output:
        output = Path(args.output)
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(json.dumps(report, indent=2, default=str) + "\n", encoding="utf-8")
    print(json.dumps(report, indent=2, default=str))
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
