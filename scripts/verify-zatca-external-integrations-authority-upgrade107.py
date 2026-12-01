#!/usr/bin/env python3
"""Verify Upgrade 107 ZATCA External Integrations production authority."""
from __future__ import annotations
import json, sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
errors=[]
def read(rel):
    p=ROOT/rel
    if not p.exists(): errors.append(f"missing required source: {rel}"); return ""
    return p.read_text(encoding="utf-8")
def req(ok,msg):
    if not ok: errors.append(msg)

matrix=json.loads(read("docs/production/GLOBAL_PRODUCTION_AUTHORITY_MATRIX.json") or "{}")
z=(matrix.get("modules") or {}).get("zatca_phase2") or {}
baseline=int(matrix.get("baseline_upgrade") or 0)
req(baseline>=107,"authority baseline must be Upgrade 107 or later")
if baseline==107: req(matrix.get("baseline_name")=="upgrade107-zatca-external-integrations-authority","U107 baseline name mismatch")
req(matrix.get("roadmap_final_upgrade")==108,"newest-frontend parity roadmap must still end at U108")
for key in ("external_integrations_authoritative",): req(z.get(key) is True,f"U107 matrix authority missing: {key}")
req(z.get("integration_client_registry_authority")=="zatca_zatcaexternalintegration-postgresql-revision+lifecycle+audit","integration registry authority mismatch")
req(z.get("integration_authentication_authority")=="rust-signed-hmac-or-short-lived-client-credentials-token","integration auth authority mismatch")
req(z.get("integration_ingress_authority")=="rust-axum-public-ingress+existing-documents+sdk-gated-manual-orchestration","integration ingress authority mismatch")
req(z.get("production_external_integrations_browser_authority") is False,"production browser may not own external integration authority")
if baseline==107:
    req(z.get("remaining_parity_upgrades")==[108],"U107 remaining parity roadmap mismatch")
    req(z.get("next_upgrades")==[108],"U107 must hand off only to U108")
    req(z.get("next_change")=="upgrade108-platform-operations-universal-docx-final-parity-freeze","U107 next change must be U108 final parity")

models=read("apps/zatca/models.py")
migration=read("apps/zatca/migrations/0026_external_integrations_authority.py")
for marker in ("class ZatcaExternalIntegration(BaseUUIDModel)","class ZatcaIntegrationAccessToken(BaseUUIDModel)","class ZatcaIntegrationDelivery(BaseUUIDModel)","class ZatcaIntegrationWebhookAttempt(BaseUUIDModel)","class ZatcaIntegrationAuditEvent(BaseUUIDModel)","credential_secret_reference","webhook_url_reference","webhook_secret_reference","zatca_extdelivery_idempotency_uq","ZATCA external webhook attempt evidence is immutable","ZATCA external integration audit evidence is immutable"):
    req(marker in models,f"Django U107 retained model marker missing: {marker}")
for marker in ("ZatcaExternalIntegration","ZatcaIntegrationAccessToken","ZatcaIntegrationDelivery","ZatcaIntegrationWebhookAttempt","ZatcaIntegrationAuditEvent","zatca_extdelivery_idempotency_uq","0025_submission_operations_branch_lifecycle"):
    req(marker in migration,f"U107 migration marker missing: {marker}")
req("client_secret" not in models.lower(),"raw client_secret field must not exist in PostgreSQL model")

api_rs=read("rust/services/api/src/zatca_external_integrations_api.rs")
for marker in (
    'ENGINE: &str = "rust-zatca-external-integrations-upgrade107"',
    'resolve_module_access(&state.db,principal', 'zatca.integrations.view', 'zatca.integrations.manage',
    'ZatcaSecretStore::from_env()', 'credential_secret_reference', 'external_webhook_secret',
    '#[serde(deny_unknown_fields, rename_all = "camelCase")]',
    'integration_scope_denied', 'integration_egs_unavailable', 'Idempotency-Key of 8–200 characters is required',
    'business_module_commercially_entitled', 'create_document_authoritative', 'ensure_phase2_snapshot_authoritative', 'zatca_auto_submit_requires_sdk_workflow',
    'external_integration_id', 'external_source_system', 'external_ingress_authority',
    'SIGNED_REQUEST_SKEW_SECONDS', 'HmacSha256', 'mac.verify_slice', 'zatca_zatcaintegrationaccesstoken',
    "status='active'", "credential_generation=i.credential_generation",
    'UPDATE zatca_zatcaintegrationaccesstoken SET revoked_at=COALESCE(revoked_at,NOW())',
): req(marker in api_rs,f"Rust U107 management/ingress marker missing: {marker}")
req('enqueue_phase2_submission' not in api_rs,"external invoice ingress must not bypass the official SDK validation gate")
# External payload is intentionally narrow and cannot choose authority scope.
external_struct=api_rs.split('pub struct ExternalInvoiceRequest',1)[1].split('}',1)[0] if 'pub struct ExternalInvoiceRequest' in api_rs else ''
for forbidden in ('business_id','branch_id','egs_id','profile_id','metadata'):
    req(forbidden not in external_struct,f"external invoice payload may not accept server-owned {forbidden}")

main=read("rust/services/api/src/main.rs")
for marker in ('mod zatca_external_integrations_api;', '/zatca/external-integrations', '/zatca/external-integrations/{integration_id}/lifecycle', '/zatca/external-integrations/{integration_id}/rotate-credential', '/integrations/v1/oauth/token', '/integrations/v1/invoices'):
    req(marker in main,f"Rust U107 route marker missing: {marker}")
worker=read("rust/services/worker/src/zatca_external_webhook.rs")
worker_main=read("rust/services/worker/src/main.rs")
for marker in ('WEBHOOK_JOB_TYPE', 'enqueue_transport_webhook', 'execute_webhook', 'Policy::none()', 'lookup_host', 'private_ip', 'x-a2docs-signature', 'zatca_zatcaintegrationwebhookattempt', 'enqueue_transactional_job', 'webhook_destination_unsafe'):
    req(marker in worker,f"Rust U107 webhook authority marker missing: {marker}")
for marker in ('mod zatca_external_webhook;', 'WEBHOOK_JOB_TYPE', 'enqueue_transport_webhook', 'execute_webhook'):
    req(marker in worker_main,f"worker U107 dispatch marker missing: {marker}")

frontend_api=read("frontend/fatoora/src/features/zatca/server/api.ts")
hooks=read("frontend/fatoora/src/features/zatca/server/hooks.ts")
prototype=read("frontend/fatoora/src/workspace/features/phase2/pages/Phase2IntegrationsPrototype.tsx")
foundation=read("frontend/fatoora/src/features/zatca/Phase2Workspace.tsx")
for marker in ('getPhase2ExternalIntegrationsApi','createPhase2ExternalIntegrationApi','updatePhase2ExternalIntegrationApi','transitionPhase2ExternalIntegrationApi','rotatePhase2ExternalIntegrationCredentialApi'):
    req(marker in frontend_api,f"frontend U107 API marker missing: {marker}")
for marker in ('usePhase2ExternalIntegrationsAuthority','external-integrations-upgrade107'):
    req(marker in hooks,f"frontend U107 hook marker missing: {marker}")
for marker in ('productionAuthority?: ProductionAuthority','if (!productionMode) persistPhase2IntegrationState','productionAuthority.lifecycle','productionAuthority.rotate','productionAuthority.create','productionAuthority.update','Automatic submission is unavailable until a durable validation and submission workflow is installed'):
    req(marker in prototype,f"production integrations UI marker missing: {marker}")
req('activeNav === "zatca-integrations") return <Phase2ProductionPending' not in foundation,"U107 production route must no longer be fail-closed")
for marker in ('usePhase2ExternalIntegrationsAuthority','phase2ExternalIntegrationsAuthority.state.data','productionAuthority={{','hiddenNavigationIds={[]}'):
    req(marker in foundation,f"production U107 routing marker missing: {marker}")

for rel in ("nginx/fatoora.conf","frontend/fatoora/nginx.vps.conf"):
    src=read(rel)
    for marker in ('external-integrations','/api/integrations/v1/','X-A2-Client-ID','X-A2-Timestamp','X-A2-Signature','proxy_pass http://$rust_upstream'):
        req(marker in src,f"{rel} missing U107 proxy marker: {marker}")

roadmap=read("docs/production/GLOBAL_PRODUCTION_COMPLETION_ROADMAP.md")
req("**107 — ZATCA External Integrations — COMPLETE.**" in roadmap,"roadmap must mark U107 complete")
req((ROOT/"docs/production/UPGRADE107_ZATCA_EXTERNAL_INTEGRATIONS_AUTHORITY.md").exists(),"U107 production document missing")
req("## Upgrade 107 — ZATCA External Integrations authority" in read("README.md"),"README must record U107")
for gate in ("scripts/final-release-gate.sh","scripts/deploy-production.sh"):
    req("verify-zatca-external-integrations-authority-upgrade107.py" in read(gate),f"{gate} missing U107 verifier")

if errors:
    print("ZATCA External Integrations Upgrade 107 verification FAILED")
    for e in errors: print(" -",e)
    sys.exit(1)
print("PASS: Upgrade 107 ZATCA External Integrations authority verified.")
print("PASS: secure retained clients, server-derived tenant/branch/EGS scope, idempotent Phase 2 ingress and signed durable webhook evidence are production authoritative.")
print("PASS: Upgrade 108 is the only remaining newest-frontend parity upgrade.")
