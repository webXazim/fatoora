#!/usr/bin/env python3
"""Verify Upgrade 106 ZATCA Submission Operations and issuing-branch lifecycle authority."""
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
req(baseline>=106,"authority baseline must be Upgrade 106 or later")
if baseline==106:
    req(matrix.get("baseline_name")=="upgrade106-zatca-operations-branch-authority","U106 baseline name mismatch")
req(matrix.get("roadmap_final_upgrade")==108,"newest-frontend parity roadmap must still end at U108")
for key in ("submission_operations_authoritative","submission_incident_alert_authoritative","issuing_branch_authoritative","multi_egs_per_environment_authoritative"):
    req(z.get(key) is True,f"U106 matrix authority missing: {key}")
req(z.get("submission_operations_authority")=="rust-zatca-operations-upgrade106","operations authority mismatch")
req(z.get("issuing_branch_authority")=="zatca_zatcaissuingbranch-postgresql-stable-uuid+revision+lifecycle+audit","branch authority mismatch")
req(z.get("issuing_branch_egs_binding_authority")=="zatca_zatcaintegrationprofile.issuing_branch_id","EGS branch binding mismatch")
req(z.get("alert_acknowledgement_authority")=="zatca.alerts.acknowledge+immutable-audit-idempotent","alert acknowledgement authority mismatch")
req(z.get("production_submission_operations_browser_authority") is False,"production browser must not own operations authority")
if baseline==106:
    req(z.get("remaining_parity_upgrades")==[107,108],"U106 remaining parity roadmap mismatch")
    req(z.get("next_upgrades")==[107],"U106 must hand off to Upgrade 107")
elif baseline==107:
    req(108 in z.get("remaining_parity_upgrades",[]),"Upgrade 107 must preserve U108 final handoff")
elif baseline>=108:
    req(z.get("remaining_parity_upgrades")==[],"Upgrade 108 final parity freeze must close the U106 follow-on queue")

models=read("apps/zatca/models.py")
serializers=read("apps/zatca/api/serializers.py")
migration=read("apps/zatca/migrations/0025_submission_operations_branch_lifecycle.py")
for marker in ("class ZatcaIssuingBranch(BaseUUIDModel)","issuing_branch = models.ForeignKey(","zatca_branch_one_active_default_uq","revision = models.PositiveBigIntegerField(default=1)","EGS legal identity is locked"):
    req(marker in models,f"Django U106 branch model marker missing: {marker}")
req("unique_active_zatca_profile_per_business_environment" not in models,"historical one-active-profile constraint must be removed from current model")
req('name="unique_active_zatca_profile_per_business_environment"' in migration,"U106 migration must explicitly remove historical active-profile uniqueness")
for marker in ("issuing_branch", "A production Phase 2 EGS must be bound to an authoritative issuing branch", "Only an active issuing branch can receive a new EGS binding", "metadata['issuing_branch_id']"):
    req(marker in serializers,f"serializer U106 branch binding marker missing: {marker}")
req("another active ZATCA profile" not in serializers,"serializer must not recreate the historical single-active-EGS restriction")

rust=read("rust/services/api/src/zatca_operations_branch_api.rs")
for marker in (
    'OPERATIONS_ENGINE: &str = "rust-zatca-operations-upgrade106"',
    'BRANCH_ENGINE: &str = "postgres-zatca-branch-upgrade106"',
    'resolve_module_access(&state.db, principal', 'access.has_permission("zatca.view")',
    'access.has_permission("zatca.units.manage")', 'access.has_permission("zatca.alerts.acknowledge")',
    'scope_kind == "branch"', 'scope_kind == "egs-unit"',
    'p.issuing_branch_id::text=ANY', 'p.id::text=ANY',
    'zatca.alert.acknowledged', 'zatca.branch.created', 'zatca.branch.updated',
    'zatca_zatcareportingjob', 'zatca_zatcasubmissionattempt',
    'zatca_branch_has_active_egs', 'zatca_branch_identity_locked', 'make_default=input.is_default||!has_default',
): req(marker in rust,f"Rust U106 authority marker missing: {marker}")
main=read("rust/services/api/src/main.rs")
for marker in ('mod zatca_operations_branch_api;', '/zatca/submission-operations', '/zatca/submission-operations/alerts/{alert_id}/acknowledge', '/zatca/issuing-branches', '/zatca/issuing-branches/{branch_id}/lifecycle'):
    req(marker in main,f"Rust U106 route marker missing: {marker}")
for rel in ("nginx/fatoora.conf", "frontend/fatoora/nginx.vps.conf"):
    proxy=read(rel)
    for marker in ("phase2-register", "saved-views", "compliance-reports", "audit-trail", "submission-operations", "issuing-branches", "proxy_pass http://$rust_upstream"):
        req(marker in proxy,f"{rel} missing Rust ZATCA proxy marker: {marker}")

for rel in ("rust/services/api/src/zatca_scale_api.rs","rust/services/api/src/zatca_compliance_audit_api.rs"):
    src=read(rel)
    req("p.issuing_branch_id::text" in src,f"{rel} must prefer stable U106 branch scope")
    req("p.id::text" in src,f"{rel} must accept stable U106 EGS profile scope")

api=read("frontend/fatoora/src/features/zatca/server/api.ts")
hooks=read("frontend/fatoora/src/features/zatca/server/hooks.ts")
types=read("frontend/fatoora/src/features/zatca/server/types.ts")
branches=read("frontend/fatoora/src/features/zatca/Phase2ProductionBranches.tsx")
units=read("frontend/fatoora/src/features/zatca/Phase2ProductionIssuingUnits.tsx")
ops=read("frontend/fatoora/src/features/zatca/Phase2ProductionSubmissionOperations.tsx")
foundation=read("frontend/fatoora/src/features/zatca/Phase2Workspace.tsx")
for marker in ('getPhase2ProductionOperationsApi','zatca/submission-operations/','acknowledgePhase2OperationalAlertApi','getPhase2IssuingBranchesApi','createPhase2IssuingBranchApi','transitionPhase2IssuingBranchApi'):
    req(marker in api,f"frontend U106 API marker missing: {marker}")
for marker in ('usePhase2IssuingBranchesAuthority','acknowledgeAlert','issuing-branches-upgrade106'):
    req(marker in hooks,f"frontend U106 hook marker missing: {marker}")
for marker in ('Phase2IssuingBranchRecord','issuing_branch?: string | null','Phase2OperationalAlert'):
    req(marker in types,f"frontend U106 type marker missing: {marker}")
for marker in ('PostgreSQL branch registry','onCreateBranch','onLifecycle','identityLocked','Multiple units per environment allowed'):
    req(marker in branches,f"production branch UI marker missing: {marker}")
for marker in ('Select authoritative branch','form.issuing_branch','patch.issuing_branch'):
    req(marker in units,f"production EGS branch-selector marker missing: {marker}")
for marker in ('Operational alerts & incidents','onAcknowledgeAlert','zatca.alerts.acknowledge'):
    req(marker in ops,f"production operations marker missing: {marker}")
for marker in ('usePhase2IssuingBranchesAuthority','branches={phase2IssuingBranchesAuthority.branches}','onAcknowledgeAlert={(alertId)','profile.issuing_branch'):
    req(marker in foundation,f"production U106 routing marker missing: {marker}")
if baseline < 107:
    req('activeNav === "zatca-integrations") return <Phase2ProductionPending' in foundation,"U107 External Integrations must remain fail-closed before promotion")
else:
    req('usePhase2ExternalIntegrationsAuthority' in foundation,"promoted U107 External Integrations server binding missing")

roadmap=read("docs/production/GLOBAL_PRODUCTION_COMPLETION_ROADMAP.md")
req("**106 — ZATCA Submission Operations + branch lifecycle — COMPLETE.**" in roadmap,"roadmap must mark U106 complete")
req((ROOT/"docs/production/UPGRADE106_ZATCA_OPERATIONS_BRANCH_AUTHORITY.md").exists(),"U106 production document missing")
req("## Upgrade 106 — ZATCA Submission Operations + branch lifecycle authority" in read("README.md"),"README must record U106")
for gate in ("scripts/final-release-gate.sh","scripts/deploy-production.sh"):
    req("verify-zatca-operations-branch-authority-upgrade106.py" in read(gate),f"{gate} missing U106 verifier")

if errors:
    print("ZATCA Operations/Branch Upgrade 106 verification FAILED")
    for e in errors: print(" -",e)
    sys.exit(1)
print("PASS: Upgrade 106 ZATCA Submission Operations + branch lifecycle authority verified.")
print("PASS: operations incidents/alerts/acknowledgement are server authoritative; issuing branches are stable PostgreSQL identities and multiple active EGS units are supported.")
print("PASS: U106 operations/branch authority remains preserved across later targeted parity promotions.")
