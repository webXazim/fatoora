import type { ProfileResponse, ZatcaPhase2UiPolicy } from "../../auth/api";
import type { Phase2AccessContext } from "../../../workspace/features/phase2/phase2Access";
import type { Phase2AccountingRole } from "../../../workspace/features/phase2/types";

function legacyRole(policy?: ZatcaPhase2UiPolicy): Phase2AccountingRole {
  if (policy?.role === "technical_admin") return "Workspace Owner";
  return "Finance Manager";
}

function serverPermissions(policy?: ZatcaPhase2UiPolicy): string[] {
  if (!policy?.can_view_business_lifecycle) return [];
  const permissions = new Set<string>(["zatca.view"]);
  if (policy.can_use_invoice_actions) {
    permissions.add("zatca.document.prepare");
    permissions.add("zatca.standard.issue");
    permissions.add("zatca.simplified.issue");
    permissions.add("zatca.adjustment.create");
    permissions.add("zatca.submission.retry");
    permissions.add("zatca.delivery.manage");
  }
  if (policy.can_manage_onboarding) {
    permissions.add("zatca.setup.manage");
    permissions.add("zatca.units.manage");
    permissions.add("zatca.integrations.manage");
  }
  if (policy.can_manage_cutover) permissions.add("zatca.policy.manage");
  if (policy.can_view_evidence_summary) permissions.add("zatca.evidence.view");
  if (policy.can_download_evidence_pack) permissions.add("zatca.evidence.export");
  if (policy.can_view_submission_attempts) permissions.add("zatca.submissions.view");
  if (policy.can_view_technical_details) permissions.add("zatca.technical.view");
  if (policy.can_view_advanced_readiness) permissions.add("zatca.readiness.advanced");
  if (policy.can_view_sdk_tools) permissions.add("zatca.sdk.view");
  if (policy.can_view_raw_transport) permissions.add("zatca.transport.view");
  return [...permissions];
}

export function mapServerPhase2Access(profile?: ProfileResponse | null): Phase2AccessContext {
  const policy = profile?.zatca_phase2_ui_policy;
  const permissions = serverPermissions(policy);
  const canView = permissions.includes("zatca.view");
  const role = legacyRole(policy);
  return {
    userId: profile?.id || "",
    userName: profile?.display_name || profile?.full_name || profile?.username || "Signed-in user",
    role,
    zatcaRole: role,
    accountingRole: "Accountant",
    zatcaRoleId: policy?.role,
    zatcaRoleLabel: policy?.label || "ZATCA access unavailable",
    accountingRoleLabel: "No accounting access",
    zatcaPermissions: permissions,
    accountingPermissions: [],
    zatcaScopes: canView ? [{ id: "server-business-scope", scopeKind: "company", scopeLabel: "Entire business", scopeTargetId: "*" }] : [],
    accountingScopes: [],
    zatcaScopeLabel: canView ? "Entire business" : "No ZATCA access",
    accountingScopeLabel: "No accounting access",
    canUseZatca: canView,
    canUseAccounting: false,
    zatcaReadOnly: !policy?.can_use_invoice_actions,
    accountingReadOnly: true,
  };
}
