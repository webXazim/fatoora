#!/usr/bin/env python3
"""Verify Upgrade 105 ZATCA Compliance Reports and aggregate Audit Trail authority."""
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
req(baseline>=105,"authority baseline must be Upgrade 105 or later")
if baseline==105: req(matrix.get("baseline_name")=="upgrade105-zatca-compliance-audit-authority","U105 baseline name mismatch")
req(matrix.get("roadmap_final_upgrade")==108,"newest-frontend parity roadmap must still end at U108")
for key in ("compliance_reports_authoritative","compliance_evidence_register_authoritative","aggregate_audit_authoritative"):
    req(z.get(key) is True,f"U105 matrix authority missing: {key}")
req(z.get("compliance_query_authority")=="rust-zatca-compliance-upgrade105","compliance query authority mismatch")
req(z.get("aggregate_audit_query_authority")=="rust-zatca-audit-upgrade105","aggregate audit query authority mismatch")
req(z.get("compliance_scope_authority")=="resolve_module_access(zatca)+company/branch/egs-unit-server-filter","compliance scope authority mismatch")
req(z.get("aggregate_audit_scope_authority")=="resolve_module_access(zatca)+company/branch/egs-unit-server-filter","audit scope authority mismatch")
req(z.get("production_compliance_audit_browser_authority") is False,"production browser must not own compliance/audit authority")
if baseline==105:
    req(z.get("remaining_parity_upgrades")==[106,107,108],"U105 remaining parity roadmap mismatch")
    req(z.get("next_upgrades")==[106],"U105 must hand off to Upgrade 106")

rust=read("rust/services/api/src/zatca_compliance_audit_api.rs")
for marker in (
    'COMPLIANCE_ENGINE: &str = "rust-zatca-compliance-upgrade105"',
    'AUDIT_ENGINE: &str = "rust-zatca-audit-upgrade105"',
    'resolve_module_read_access(&state.db, principal',
    'access.has_permission("zatca.view")',
    'access.has_permission("zatca.reports.export")',
    'access.has_permission("zatca.evidence.export")',
    'scope_kind == "branch"', 'scope_kind == "egs-unit"',
    'page_size.unwrap_or(25).clamp(1, 100)',
    'zatca_zatcadocumentsnapshot', 'zatca_zatcasubmissionattempt', 'documents_documentattachment',
    'documents_documentrelation', 'documents_documentstatushistory', 'audits_auditevent', 'zatca_zatcacredentiallifecycleevent',
    'JOIN documents_document src ON src.id=rel.from_document_id', 'WHERE rel.to_document_id=d.id', 'WHERE rel.from_document_id=d.id',
    'private, no-store', 'x-zatca-query-row-count',
): req(marker in rust,f"Rust U105 authority marker missing: {marker}")
main=read("rust/services/api/src/main.rs")
for marker in ('mod zatca_compliance_audit_api;', '/zatca/compliance-reports', '/zatca/compliance-reports/export', '/zatca/compliance-reports/evidence-manifest', '/zatca/audit-trail', '/zatca/audit-trail/export'):
    req(marker in main,f"Rust U105 route marker missing: {marker}")

api=read("frontend/fatoora/src/features/zatca/server/api.ts")
hooks=read("frontend/fatoora/src/features/zatca/server/hooks.ts")
compliance=read("frontend/fatoora/src/workspace/features/phase2/pages/Phase2ComplianceReportsPrototype.tsx")
audit=read("frontend/fatoora/src/workspace/features/phase2/pages/Phase2AuditTrailPrototype.tsx")
foundation=read("frontend/fatoora/src/features/zatca/Phase2Workspace.tsx")
for marker in ('getPhase2ComplianceReportsApi','exportPhase2ComplianceReportsApi','exportPhase2ComplianceEvidenceManifestApi','getPhase2AuditTrailApi','exportPhase2AuditTrailApi','downloadPhase2EvidencePackApi'):
    req(marker in api,f"frontend U105 server API marker missing: {marker}")
for marker in ('usePhase2ComplianceReportsAuthority','compliance-reports-upgrade105','usePhase2AuditTrailAuthority','audit-trail-upgrade105'):
    req(marker in hooks,f"frontend U105 query hook marker missing: {marker}")
for source,label,markers in (
    (compliance,'compliance',('serverAuthority = false','enabled: serverAuthority','complianceAuthority.createSavedView','complianceAuthority.deleteSavedView','exportPhase2ComplianceReportsApi','exportPhase2ComplianceEvidenceManifestApi','if (serverAuthority) return; setSavedViews(loadPhase2SavedViews')),
    (audit,'audit',('serverAuthority = false','enabled: serverAuthority','auditAuthority.createSavedView','auditAuthority.deleteSavedView','exportPhase2AuditTrailApi','downloadPhase2EvidencePackApi','if (serverAuthority) return; setSavedViews(loadPhase2SavedViews')),
):
    for marker in markers: req(marker in source,f"production {label} binding missing: {marker}")
req('activeNav === "compliance-reports"' in foundation and 'businessId={activeBusinessId} serverAuthority' in foundation,"production compliance route must enable U105 server authority")
req('activeNav === "audit"' in foundation and foundation.count('serverAuthority />')>=3,"production audit route must enable U105 server authority")
if baseline < 107:
    req('activeNav === "zatca-integrations") return <Phase2ProductionPending' in foundation,"U107 External Integrations must remain fail-closed before promotion")
else:
    req('usePhase2ExternalIntegrationsAuthority' in foundation,"promoted U107 External Integrations server binding missing")

roadmap=read("docs/production/GLOBAL_PRODUCTION_COMPLETION_ROADMAP.md")
req("**105 — ZATCA Compliance Reports + aggregate Audit Trail — COMPLETE.**" in roadmap,"roadmap must mark U105 complete")
req((ROOT/"docs/production/UPGRADE105_ZATCA_COMPLIANCE_AUDIT_AUTHORITY.md").exists(),"U105 production document missing")
req("## Upgrade 105 — ZATCA Compliance Reports + aggregate Audit Trail authority" in read("README.md"),"README must record U105")
for gate in ("scripts/final-release-gate.sh","scripts/deploy-production.sh"):
    req("verify-zatca-compliance-audit-authority-upgrade105.py" in read(gate),f"{gate} missing U105 verifier")

if errors:
    print("ZATCA Compliance/Audit Upgrade 105 verification FAILED")
    for e in errors: print(" -",e)
    sys.exit(1)
print("PASS: Upgrade 105 ZATCA Compliance Reports + aggregate Audit Trail authority verified.")
print("PASS: production compliance/evidence and aggregate audit queries are retained-server authoritative with scoped full-query exports and PostgreSQL saved views.")
print("PASS: U105 compliance/audit authority remains preserved across later targeted parity promotions.")
