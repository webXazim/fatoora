import {
  getPlatformRoleTemplate,
  platformAccessScopes,
  platformPermissions,
  platformScopeSummary,
  type PlatformRoleTemplate,
} from "../company-admin/companyAdministration";
import type { AccessScopeGrant, CompanyUser } from "../company-admin/types";
import type { Phase2AccountingRole } from "./types";

export const PHASE2_ACCOUNTING_ROLE_KEY = "crescentsphere.prototype.phase2AccountingRole.v1";

/** Kept for accounting-policy selectors; access is now derived from the signed-in business user. */
export const phase2AccountingRoles: Phase2AccountingRole[] = ["Accountant", "Finance Manager", "Workspace Owner"];

const roleRank: Record<Phase2AccountingRole, number> = {
  Accountant: 1,
  "Finance Manager": 2,
  "Workspace Owner": 3,
};

export type Phase2AccessContext = {
  userId: string;
  userName: string;
  role: Phase2AccountingRole;
  zatcaRole: Phase2AccountingRole;
  accountingRole: Phase2AccountingRole;
  zatcaRoleId?: string;
  zatcaRoleLabel: string;
  accountingRoleId?: string;
  accountingRoleLabel: string;
  zatcaPermissions: string[];
  accountingPermissions: string[];
  zatcaScopes: AccessScopeGrant[];
  accountingScopes: AccessScopeGrant[];
  zatcaScopeLabel: string;
  accountingScopeLabel: string;
  canUseZatca: boolean;
  canUseAccounting: boolean;
  zatcaReadOnly: boolean;
  accountingReadOnly: boolean;
};

function roleFromTemplate(template?: PlatformRoleTemplate): Phase2AccountingRole {
  const id = template?.id ?? "";
  if (id.endsWith("-owner")) return "Workspace Owner";
  if (id === "zatca-manager" || id === "accounting-finance-manager") return "Finance Manager";
  return "Accountant";
}

function roleFromTemplates(zatca?: PlatformRoleTemplate, accounting?: PlatformRoleTemplate): Phase2AccountingRole {
  const roles = [roleFromTemplate(zatca), roleFromTemplate(accounting)];
  return roles.sort((a, b) => roleRank[b] - roleRank[a])[0];
}

export function resolvePhase2Access(user: CompanyUser | undefined): Phase2AccessContext {
  const zatcaAssignment = user?.platformAccess?.find((item) => item.module === "zatca");
  const accountingAssignment = user?.platformAccess?.find((item) => item.module === "accounting");
  const zatca = zatcaAssignment ? getPlatformRoleTemplate("zatca", zatcaAssignment.roleId) : undefined;
  const accounting = accountingAssignment ? getPlatformRoleTemplate("accounting", accountingAssignment.roleId) : undefined;
  const zatcaPermissions = platformPermissions(user, "zatca");
  const accountingPermissions = platformPermissions(user, "accounting");
  return {
    userId: user?.id ?? "",
    userName: user?.name ?? "Unknown user",
    role: roleFromTemplates(zatca, accounting),
    zatcaRole: roleFromTemplate(zatca),
    accountingRole: roleFromTemplate(accounting),
    zatcaRoleId: zatcaAssignment?.roleId,
    zatcaRoleLabel: zatca?.label ?? "No ZATCA access",
    accountingRoleId: accountingAssignment?.roleId,
    accountingRoleLabel: accounting?.label ?? "No accounting access",
    zatcaPermissions,
    accountingPermissions,
    zatcaScopes: platformAccessScopes(user, "zatca"),
    accountingScopes: platformAccessScopes(user, "accounting"),
    zatcaScopeLabel: platformScopeSummary(user, "zatca"),
    accountingScopeLabel: platformScopeSummary(user, "accounting"),
    canUseZatca: zatcaPermissions.includes("zatca.view"),
    canUseAccounting: accountingPermissions.includes("accounting.view"),
    zatcaReadOnly: zatcaPermissions.length > 0 && !zatcaPermissions.some((permission) => permission !== "zatca.view"),
    accountingReadOnly: accountingPermissions.length > 0 && !accountingPermissions.some((permission) => permission !== "accounting.view"),
  };
}

export function canPhase2AccessPermission(access: Phase2AccessContext, permission: string) {
  return access.zatcaPermissions.includes(permission) || access.accountingPermissions.includes(permission);
}

function scopeAllows(scopes: AccessScopeGrant[], kind: "branch" | "egs-unit", targetId?: string) {
  if (scopes.some((scope) => scope.scopeKind === "company")) return true;
  if (!targetId) return false;
  return scopes.some((scope) => scope.scopeKind === kind && (scope.scopeTargetId === "*" || scope.scopeTargetId === targetId));
}

export function phase2BranchAllowed(access: Phase2AccessContext, branchId?: string, module: "zatca" | "accounting" = "zatca") {
  const scopes = module === "zatca" ? access.zatcaScopes : access.accountingScopes;
  return scopeAllows(scopes, "branch", branchId);
}

export function phase2EgsAllowed(access: Phase2AccessContext, egsUnitId?: string, branchId?: string) {
  const scopes = access.zatcaScopes;
  if (scopes.some((scope) => scope.scopeKind === "company")) return true;
  if (egsUnitId && scopeAllows(scopes, "egs-unit", egsUnitId)) return true;
  return branchId ? scopeAllows(scopes, "branch", branchId) : false;
}

export function loadPhase2AccountingRole(): Phase2AccountingRole {
  if (typeof window === "undefined") return "Workspace Owner";
  const stored = window.localStorage.getItem(PHASE2_ACCOUNTING_ROLE_KEY) as Phase2AccountingRole | null;
  return stored && phase2AccountingRoles.includes(stored) ? stored : "Workspace Owner";
}

export function persistPhase2AccountingRole(role: Phase2AccountingRole) {
  if (typeof window === "undefined") return;
  window.localStorage.setItem(PHASE2_ACCOUNTING_ROLE_KEY, role);
}

export function canPhase2RoleApprove(role: Phase2AccountingRole, requiredRole: Exclude<Phase2AccountingRole, "Accountant">) {
  return roleRank[role] >= roleRank[requiredRole];
}

export function phase2ActorLabel(role: Phase2AccountingRole) {
  return role;
}

export function phase2RoleDescription(role: Phase2AccountingRole) {
  if (role === "Accountant") return "Prepares controlled transactions and sends higher-authority actions for approval.";
  if (role === "Finance Manager") return "Can approve finance-manager controls and prepare owner-level requests.";
  return "Retains final business authority for owner-controlled finance and compliance actions.";
}
