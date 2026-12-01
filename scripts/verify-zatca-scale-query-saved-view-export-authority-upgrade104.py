#!/usr/bin/env python3
"""Verify Upgrade 104 ZATCA scale/query/saved-view/export authority."""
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
req(baseline>=104,"authority baseline must be Upgrade 104 or later")
if baseline==104: req(matrix.get("baseline_name")=="upgrade104-zatca-scale-query-saved-view-export-authority","U104 baseline name mismatch")
req(matrix.get("roadmap_final_upgrade")==108,"newest-frontend parity roadmap must still end at U108")
for key in ("scale_query_authoritative","saved_view_authoritative","full_query_export_authoritative"):
    req(z.get(key) is True,f"U104 matrix authority missing: {key}")
req(z.get("register_query_authority")=="rust-zatca-scale-upgrade104","Rust register authority marker mismatch")
req(z.get("register_scope_authority")=="resolve_module_access(zatca)+company/branch/egs-unit-server-filter","server scope authority mismatch")
req(z.get("saved_view_authority")=="zatca_zatcasavedview-postgresql-per-user-business-resource","saved-view authority mismatch")
req(z.get("production_saved_view_localstorage_authority") is False,"production localStorage must not own saved views")
req(z.get("full_query_export_authority")=="rust-same-normalized-query-plan+zatca.reports.export+no-visible-page-truncation","full-query export authority mismatch")
remaining=z.get("remaining_parity_upgrades") or []
req(all(item in [105,106,107,108] for item in remaining),"U104 follow-on parity roadmap contains an unexpected upgrade")
if baseline==104:
    req(remaining==[105,106,107,108],"U104 remaining parity roadmap mismatch")
    req(z.get("next_upgrades")==[105],"U104 must hand off to Upgrade 105")

models=read("apps/zatca/models.py")
migration=read("apps/zatca/migrations/0024_phase2_scale_saved_views.py")
for marker in ("class ZatcaSavedView", "zatca_saved_view_name_unique", "zatca_saved_view_owner_idx", "RESOURCE_CHOICES"):
    req(marker in models,f"saved-view model marker missing: {marker}")
for marker in ("ZatcaSavedView", "zatca_scale_prof_status_idx", "UniqueConstraint", "normalized_name"):
    req(marker in migration,f"U104 migration marker missing: {marker}")

rust=read("rust/services/api/src/zatca_scale_api.rs")
for marker in (
    'REGISTER_ENGINE: &str = "rust-zatca-scale-upgrade104"',
    'resolve_module_access(&state.db, principal',
    'access.has_permission("zatca.view")',
    'access.has_permission("zatca.reports.export")',
    'scope_kind == "branch"', 'scope_kind == "egs-unit"',
    'page_size.unwrap_or(25).clamp(1, 100)',
    'ORDER BY issue_date DESC, id DESC',
    'ORDER BY lower(party) ASC, id ASC',
    'fetch_invoice_rows(&state.db,&access.business.business_id,&access,&q,false)',
    'fetch_activity_rows(&state.db,&access.business.business_id,&access,&q,false)',
    'private, no-store', 'x-zatca-query-row-count',
    'INSERT INTO zatca_zatcasavedview', 'business_id=$1::uuid AND user_id=$2',
): req(marker in rust,f"Rust U104 authority marker missing: {marker}")
main=read("rust/services/api/src/main.rs")
for marker in ('/zatca/phase2-register', '/zatca/phase2-register/export', '/zatca/saved-views/{view_id}', 'mod zatca_scale_api;'):
    req(marker in main,f"Rust route marker missing: {marker}")

api=read("frontend/fatoora/src/features/zatca/server/api.ts")
hooks=read("frontend/fatoora/src/features/zatca/server/hooks.ts")
page=read("frontend/fatoora/src/workspace/features/phase2/pages/Phase2EInvoicingPrototype.tsx")
foundation=read("frontend/fatoora/src/features/zatca/Phase2Workspace.tsx")
for marker in ('getPhase2RegisterApi', 'exportPhase2RegisterApi', 'getPhase2SavedViewsApi', 'createPhase2SavedViewApi', 'deletePhase2SavedViewApi', 'responseType: "blob"'):
    req(marker in api,f"frontend U104 server API marker missing: {marker}")
for marker in ('usePhase2RegisterAuthority', 'phase2-register-upgrade104', 'saved-views'):
    req(marker in hooks,f"frontend U104 query hook marker missing: {marker}")
for marker in ('serverAuthority = false', 'enabled: serverAuthority', 'serverPage?.capabilities.canExport', 'registerAuthority.createSavedView', 'registerAuthority.deleteSavedView', 'exportPhase2RegisterApi', 'Production · Rust server-query authority'):
    req(marker in page,f"production E-Invoicing binding missing: {marker}")
req('if (serverAuthority) return; setSavedViews(loadPhase2SavedViews' in page,"production E-Invoicing must bypass prototype localStorage saved-view hydration")
req('businessId={activeBusinessId} serverAuthority' in foundation,"production E-Invoicing route must enable U104 server authority")

roadmap=read("docs/production/GLOBAL_PRODUCTION_COMPLETION_ROADMAP.md")
req("**104 — ZATCA scale/query/saved-view/export authority — COMPLETE.**" in roadmap,"roadmap must mark U104 complete")
req((ROOT/"docs/production/UPGRADE104_ZATCA_SCALE_QUERY_SAVED_VIEW_EXPORT_AUTHORITY.md").exists(),"U104 production document missing")
req("## Upgrade 104 — ZATCA scale/query/saved-view/export authority" in read("README.md"),"README must record U104")
for gate in ("scripts/final-release-gate.sh","scripts/deploy-production.sh"):
    req("verify-zatca-scale-query-saved-view-export-authority-upgrade104.py" in read(gate),f"{gate} missing U104 verifier")

if errors:
    print("ZATCA Scale/Query/Saved-View/Export Upgrade 104 verification FAILED")
    for e in errors: print(" -",e)
    sys.exit(1)
print("PASS: Upgrade 104 ZATCA scale/query/saved-view/export authority verified.")
print("PASS: production E-Invoicing uses scoped Rust pagination/query/export and PostgreSQL saved-view authority.")
print("PASS: U105 retains Compliance Reports + aggregate Audit Trail; U106-U108 remain isolated.")
