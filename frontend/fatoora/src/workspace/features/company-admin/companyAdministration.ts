import type {
  AccessScopeGrant,
  BusinessConfiguration,
  CompanyUser,
  ManagedModuleId,
  ModuleAccessAssignment,
  PermissionGroup,
  PlatformAccessModuleId,
  RoleTemplate,
} from "./types";

const BUSINESS_CONFIGURATION_STORAGE_KEY = "a2docs.prototype.businessConfiguration.v1";

function businessConfigurationStorageKey(businessId: string) {
  return `${BUSINESS_CONFIGURATION_STORAGE_KEY}.${businessId || "a2tdev"}`;
}
const COMPANY_USERS_STORAGE_KEY = "a2docs.prototype.companyUsers.v1";
function companyUsersStorageKey(businessId: string) {
  return `${COMPANY_USERS_STORAGE_KEY}.${businessId || "a2tdev"}`;
}
const ACTIVE_COMPANY_USER_STORAGE_KEY = "a2docs.prototype.activeCompanyUser.v1";
const CUSTOM_ROLE_TEMPLATES_STORAGE_KEY = "a2docs.prototype.customRoleTemplates.v1";


export type PlatformRoleTemplate = {
  id: string;
  label: string;
  description: string;
  permissions: string[];
};

export const platformRoleTemplates: Record<PlatformAccessModuleId, PlatformRoleTemplate[]> = {
  documents: [
    { id: "documents-manager", label: "Document Manager", description: "Create, edit, export and administer General Documents.", permissions: ["documents.view", "documents.edit", "documents.export", "documents.manage"] },
    { id: "documents-editor", label: "Document Editor", description: "Create and edit business documents without company administration.", permissions: ["documents.view", "documents.edit", "documents.export"] },
    { id: "documents-viewer", label: "Document Viewer", description: "Read and export permitted General Documents.", permissions: ["documents.view", "documents.export"] },
  ],
  zatca: [
    { id: "zatca-owner", label: "ZATCA Owner", description: "Final authority for Phase 2 access, issuing units, production policy and compliance evidence.", permissions: ["zatca.view", "zatca.document.prepare", "zatca.standard.issue", "zatca.simplified.issue", "zatca.adjustment.create", "zatca.submission.retry", "zatca.queue.manage", "zatca.setup.manage", "zatca.units.manage", "zatca.policy.manage", "zatca.evidence.export", "zatca.evidence.manage", "zatca.delivery.manage", "zatca.alerts.acknowledge", "zatca.reports.export", "zatca.integrations.view", "zatca.integrations.manage", "zatca.access.manage"] },
    { id: "zatca-manager", label: "ZATCA Manager", description: "Issue compliant documents, manage submission operations and review compliance evidence within assigned scopes.", permissions: ["zatca.view", "zatca.document.prepare", "zatca.standard.issue", "zatca.simplified.issue", "zatca.adjustment.create", "zatca.submission.retry", "zatca.queue.manage", "zatca.evidence.export", "zatca.evidence.manage", "zatca.delivery.manage", "zatca.alerts.acknowledge", "zatca.reports.export", "zatca.integrations.view"] },
    { id: "zatca-operator", label: "ZATCA Operator", description: "Prepare documents and perform permitted operational submissions within assigned scopes.", permissions: ["zatca.view", "zatca.document.prepare", "zatca.standard.issue", "zatca.simplified.issue", "zatca.submission.retry", "zatca.delivery.manage"] },
    { id: "zatca-viewer", label: "ZATCA Viewer", description: "Read Phase 2 documents, status and retained evidence within assigned scopes.", permissions: ["zatca.view"] },
  ],
  accounting: [
    { id: "accounting-owner", label: "Accounting Owner", description: "Final authority for company books, controls, access, close, VAT and audit evidence.", permissions: ["accounting.view", "accounting.receivables.view", "accounting.payables.view", "accounting.expenses.view", "accounting.banking.view", "accounting.journals.view", "accounting.chart.view", "accounting.fixed-assets.view", "accounting.dimensions.view", "accounting.periods.view", "accounting.vat.view", "accounting.reports.view", "accounting.approvals.view", "accounting.integrations.view", "accounting.setup.view", "accounting.controls.view", "accounting.audit.view", "accounting.parties.manage", "accounting.sales.post", "accounting.purchases.post", "accounting.expenses.post", "accounting.money.manage", "accounting.reconcile", "accounting.journals.post", "accounting.periods.close", "accounting.periods.reopen", "accounting.vat.review", "accounting.vat.finalize", "accounting.approvals.decide", "accounting.controls.manage", "accounting.reports.export", "accounting.audit.export", "accounting.access.manage"] },
    { id: "accounting-finance-manager", label: "Finance Manager", description: "Cross-company accounting operations, approvals, close, reporting and audit review within assigned scopes.", permissions: ["accounting.view", "accounting.receivables.view", "accounting.payables.view", "accounting.expenses.view", "accounting.banking.view", "accounting.journals.view", "accounting.chart.view", "accounting.fixed-assets.view", "accounting.dimensions.view", "accounting.periods.view", "accounting.vat.view", "accounting.reports.view", "accounting.approvals.view", "accounting.integrations.view", "accounting.setup.view", "accounting.controls.view", "accounting.audit.view", "accounting.parties.manage", "accounting.sales.post", "accounting.purchases.post", "accounting.expenses.post", "accounting.money.manage", "accounting.reconcile", "accounting.journals.post", "accounting.periods.close", "accounting.vat.review", "accounting.approvals.decide", "accounting.reports.export", "accounting.audit.export"] },
    { id: "accounting-accountant", label: "Accountant", description: "Day-to-day accounting preparation, posting, reconciliation, VAT review and financial reporting.", permissions: ["accounting.view", "accounting.receivables.view", "accounting.payables.view", "accounting.expenses.view", "accounting.banking.view", "accounting.journals.view", "accounting.chart.view", "accounting.fixed-assets.view", "accounting.dimensions.view", "accounting.periods.view", "accounting.vat.view", "accounting.reports.view", "accounting.approvals.view", "accounting.integrations.view", "accounting.audit.view", "accounting.parties.manage", "accounting.sales.post", "accounting.purchases.post", "accounting.expenses.post", "accounting.money.manage", "accounting.reconcile", "accounting.journals.post", "accounting.vat.review"] },
    { id: "accounting-receivables-officer", label: "Receivables Officer", description: "Customer balances, invoice accounting and customer collections without access to unrelated AP or control configuration.", permissions: ["accounting.view", "accounting.receivables.view", "accounting.reports.view", "accounting.parties.manage", "accounting.sales.post", "accounting.money.manage"] },
    { id: "accounting-payables-officer", label: "Payables Officer", description: "Supplier bills, supplier balances and controlled disbursement preparation within assigned scopes.", permissions: ["accounting.view", "accounting.payables.view", "accounting.expenses.view", "accounting.reports.view", "accounting.parties.manage", "accounting.purchases.post", "accounting.expenses.post", "accounting.money.manage"] },
    { id: "accounting-treasury", label: "Treasury / Banking", description: "Bank and cash operations, transfers and bank reconciliation without ledger-configuration authority.", permissions: ["accounting.view", "accounting.banking.view", "accounting.reports.view", "accounting.money.manage", "accounting.reconcile"] },
    { id: "accounting-payroll", label: "Payroll Accountant", description: "Payroll financial handoff, Journal review, dimensions and reporting without unrelated operational access.", permissions: ["accounting.view", "accounting.journals.view", "accounting.dimensions.view", "accounting.reports.view", "accounting.integrations.view", "accounting.audit.view"] },
    { id: "accounting-inventory", label: "Inventory Accountant", description: "Inventory financial handoff, valuation-related Journal review, dimensions and reporting.", permissions: ["accounting.view", "accounting.journals.view", "accounting.dimensions.view", "accounting.reports.view", "accounting.integrations.view", "accounting.audit.view"] },
    { id: "accounting-auditor", label: "Read-only Auditor", description: "Read company books, reports, approvals and immutable audit evidence without operational write authority.", permissions: ["accounting.view", "accounting.receivables.view", "accounting.payables.view", "accounting.expenses.view", "accounting.banking.view", "accounting.journals.view", "accounting.chart.view", "accounting.fixed-assets.view", "accounting.dimensions.view", "accounting.periods.view", "accounting.vat.view", "accounting.reports.view", "accounting.approvals.view", "accounting.integrations.view", "accounting.setup.view", "accounting.controls.view", "accounting.audit.view", "accounting.reports.export", "accounting.audit.export"] },
    { id: "accounting-viewer", label: "Accounting Viewer", description: "Read-only operational accounting visibility without control, approval or audit administration.", permissions: ["accounting.view", "accounting.receivables.view", "accounting.payables.view", "accounting.expenses.view", "accounting.banking.view", "accounting.journals.view", "accounting.chart.view", "accounting.fixed-assets.view", "accounting.dimensions.view", "accounting.periods.view", "accounting.vat.view", "accounting.reports.view"] },
  ],
};

export function getPlatformRoleTemplate(module: PlatformAccessModuleId, roleId: string) {
  return platformRoleTemplates[module].find((role) => role.id === roleId) ?? { id: roleId, label: "Unavailable role", description: "This platform role no longer exists. Access should remain fail-closed in production.", permissions: [] };
}

export function userHasPlatformAccess(user: CompanyUser | undefined, module: PlatformAccessModuleId) {
  if (!user || user.status !== "active") return false;
  const assignment = user.platformAccess?.find((item) => item.module === module);
  return Boolean(assignment && platformRoleTemplates[module].some((role) => role.id === assignment.roleId));
}

export function platformAssignment(user: CompanyUser | undefined, module: PlatformAccessModuleId) {
  return user?.platformAccess?.find((item) => item.module === module);
}

export function platformPermissions(user: CompanyUser | undefined, module: PlatformAccessModuleId) {
  const assignment = platformAssignment(user, module);
  if (!user || user.status !== "active" || !assignment) return [];
  return getPlatformRoleTemplate(module, assignment.roleId).permissions;
}

export function userCanPlatform(user: CompanyUser | undefined, module: PlatformAccessModuleId, permission: string) {
  return platformPermissions(user, module).includes(permission);
}

export function platformAccessScopes(user: CompanyUser | undefined, module: PlatformAccessModuleId): AccessScopeGrant[] {
  const assignment = platformAssignment(user, module);
  if (!assignment) return [];
  const scopes = assignment.scopes?.filter((scope) => scope.scopeLabel.trim()) ?? [];
  return scopes.length ? scopes : [{ id: `platform-${module}-company`, scopeKind: "company", scopeLabel: "Entire business", scopeTargetId: "*" }];
}

export function platformScopeSummary(user: CompanyUser | undefined, module: PlatformAccessModuleId) {
  const scopes = platformAccessScopes(user, module);
  if (!scopes.length) return "No access";
  if (scopes.some((scope) => scope.scopeKind === "company")) return "Entire business";
  if (scopes.length === 1) return scopes[0].scopeLabel;
  return `${scopes[0].scopeLabel} +${scopes.length - 1}`;
}

export function platformScopeAllows(user: CompanyUser | undefined, module: PlatformAccessModuleId, scopeKind: AccessScopeGrant["scopeKind"], targetId?: string) {
  if (!userHasPlatformAccess(user, module)) return false;
  const scopes = platformAccessScopes(user, module);
  if (scopes.some((scope) => scope.scopeKind === "company")) return true;
  if (!targetId) return false;
  return scopes.some((scope) => scope.scopeKind === scopeKind && (scope.scopeTargetId === "*" || scope.scopeTargetId === targetId));
}

export const payrollPermissionGroups: PermissionGroup[] = [
  { id: "people", label: "People & organization", permissions: [
    { id: "payroll.people.view", label: "View people", description: "View employee and rental worker records." },
    { id: "payroll.people.create", label: "Create people", description: "Create employee and worker master records." },
    { id: "payroll.people.edit", label: "Edit people", description: "Update people and organization assignments." },
    { id: "payroll.people.archive", label: "Archive people", description: "Archive people under controlled lifecycle rules." },
    { id: "payroll.lifecycle.view", label: "View employee lifecycle", description: "View employment contracts, onboarding, probation and offboarding records." },
    { id: "payroll.lifecycle.manage", label: "Manage employee lifecycle", description: "Create and update onboarding, contract and offboarding cases." },
    { id: "payroll.lifecycle.approve", label: "Approve employee lifecycle", description: "Approve controlled onboarding and offboarding lifecycle requests.", sensitive: true },
  ] },
  { id: "time", label: "Time & attendance", permissions: [
    { id: "payroll.time.view", label: "View attendance", description: "View attendance, overtime and timesheets." },
    { id: "payroll.time.edit", label: "Edit attendance", description: "Prepare and correct attendance records." },
    { id: "payroll.time.approve", label: "Approve attendance", description: "Approve and lock controlled time records.", sensitive: true },
  ] },
  { id: "payroll", label: "Payroll & settlements", permissions: [
    { id: "payroll.runs.view", label: "View payroll", description: "View payroll runs and rental settlements." },
    { id: "payroll.runs.prepare", label: "Prepare payroll", description: "Calculate and recalculate payroll or settlements." },
    { id: "payroll.runs.approve", label: "Approve payroll", description: "Approve payroll runs and supplier settlements.", sensitive: true },
    { id: "payroll.runs.finalize", label: "Finalize payroll", description: "Finalize controlled payroll periods.", sensitive: true },
  ] },
  { id: "payments", label: "Payments & banking", permissions: [
    { id: "payroll.payments.view", label: "View payments", description: "View payment batches and reconciliations." },
    { id: "payroll.payments.prepare", label: "Prepare payments", description: "Prepare salary and supplier payment batches." },
    { id: "payroll.payments.export", label: "Export bank / WPS", description: "Generate bank and WPS payment files.", sensitive: true },
    { id: "payroll.payments.mark-paid", label: "Mark paid", description: "Reconcile and mark controlled payments as paid.", sensitive: true },
  ] },
  { id: "administration", label: "Administration", permissions: [
    { id: "payroll.reports.view", label: "View reports", description: "View payroll and management reports." },
    { id: "payroll.audit.view", label: "View audit trail", description: "View cross-workspace audit history." },
    { id: "payroll.configuration.manage", label: "Manage payroll configuration", description: "Change payroll capabilities and terminology.", sensitive: true },
    { id: "payroll.rules.manage", label: "Manage payroll rules", description: "Manage pay components, attendance, overtime, calendars and payment methods.", sensitive: true },
    { id: "payroll.lifecycle.configure", label: "Configure employment policies", description: "Manage employment types, lifecycle checklists and exit-control policy.", sensitive: true },
    { id: "payroll.users.manage", label: "Manage users & access", description: "Create users and grant payroll permissions.", sensitive: true },
    { id: "payroll.fields.manage", label: "Manage custom fields", description: "Create controlled payroll business fields and form metadata.", sensitive: true },
    { id: "payroll.workflows.manage", label: "Manage approval workflows", description: "Configure payroll approval routes and thresholds.", sensitive: true },
  ] },
];

export const inventoryPermissionGroups: PermissionGroup[] = [
  { id: "stock", label: "Stock operations", permissions: [
    { id: "inventory.stock.view", label: "View stock", description: "View inventory balances and movement history." },
    { id: "inventory.stock.add", label: "Receive stock", description: "Create inbound stock movements." },
    { id: "inventory.stock.use", label: "Issue stock", description: "Create outbound stock usage movements." },
    { id: "inventory.stock.adjust", label: "Adjust stock", description: "Create controlled stock adjustments.", sensitive: true },
    { id: "inventory.stock.reverse", label: "Reverse movements", description: "Reverse eligible stock movements.", sensitive: true },
  ] },
  { id: "master", label: "Master data", permissions: [
    { id: "inventory.master.view", label: "View master data", description: "View projects, suppliers and units." },
    { id: "inventory.master.manage", label: "Manage master data", description: "Create and maintain inventory master data." },
  ] },
  { id: "control", label: "Controls & data", permissions: [
    { id: "inventory.imports.manage", label: "Manage imports", description: "Upload and confirm inventory imports.", sensitive: true },
    { id: "inventory.archive.manage", label: "Manage archive", description: "Archive and reactivate eligible records." },
    { id: "inventory.trash.manage", label: "Manage trash", description: "Restore or permanently delete eligible records.", sensitive: true },
  ] },
  { id: "accounting", label: "Accounting & administration", permissions: [
    { id: "inventory.accounting.view", label: "View inventory accounting", description: "View inventory valuation and accounting effects." },
    { id: "inventory.accounting.manage", label: "Manage accounting integration", description: "Change inventory accounting integration settings.", sensitive: true },
    { id: "inventory.audit.view", label: "View audit trail", description: "View inventory audit history." },
    { id: "inventory.configuration.manage", label: "Manage inventory configuration", description: "Change inventory policies and terminology.", sensitive: true },
    { id: "inventory.users.manage", label: "Manage users & access", description: "Create users and grant inventory permissions.", sensitive: true },
    { id: "inventory.fields.manage", label: "Manage custom fields", description: "Create controlled inventory business fields and form metadata.", sensitive: true },
    { id: "inventory.workflows.manage", label: "Manage approval workflows", description: "Configure inventory approval routes and thresholds.", sensitive: true },
  ] },
];

function allPermissions(groups: PermissionGroup[]) {
  return groups.flatMap((group) => group.permissions.map((permission) => permission.id));
}

const payrollAll = allPermissions(payrollPermissionGroups);
const inventoryAll = allPermissions(inventoryPermissionGroups);

export const roleTemplates: RoleTemplate[] = [
  { id: "payroll-owner", module: "payroll", label: "Company Owner", description: "Full payroll visibility, administration and final authority.", permissions: payrollAll, system: true },
  { id: "payroll-finance-manager", module: "payroll", label: "Finance Manager", description: "Cross-workspace payroll, approvals, payments and reporting.", permissions: payrollAll.filter((id) => !id.endsWith("users.manage") && !id.endsWith("configuration.manage") && !id.endsWith("rules.manage") && !id.endsWith("lifecycle.configure") && !id.endsWith("fields.manage") && !id.endsWith("workflows.manage")), system: true },
  { id: "payroll-internal-officer", module: "payroll", label: "Internal Payroll Officer", description: "Employee, attendance and payroll preparation without final approval or payment authority.", permissions: ["payroll.people.view", "payroll.people.create", "payroll.people.edit", "payroll.lifecycle.view", "payroll.lifecycle.manage", "payroll.time.view", "payroll.time.edit", "payroll.runs.view", "payroll.runs.prepare", "payroll.payments.view", "payroll.reports.view"], system: true },
  { id: "payroll-rental-officer", module: "payroll", label: "Rental Manpower Officer", description: "Rental workforce, assignments, timesheets and settlement preparation.", permissions: ["payroll.people.view", "payroll.people.create", "payroll.people.edit", "payroll.time.view", "payroll.time.edit", "payroll.runs.view", "payroll.runs.prepare", "payroll.payments.view", "payroll.reports.view"], system: true },
  { id: "payroll-reviewer", module: "payroll", label: "Finance Reviewer", description: "Read across payroll and approve controlled records without master-data administration.", permissions: ["payroll.people.view", "payroll.lifecycle.view", "payroll.lifecycle.approve", "payroll.time.view", "payroll.time.approve", "payroll.runs.view", "payroll.runs.approve", "payroll.payments.view", "payroll.reports.view", "payroll.audit.view"], system: true },
  { id: "payroll-auditor", module: "payroll", label: "Read-only Auditor", description: "Reports, controlled payroll visibility and audit history only.", permissions: ["payroll.people.view", "payroll.lifecycle.view", "payroll.time.view", "payroll.runs.view", "payroll.payments.view", "payroll.reports.view", "payroll.audit.view"], system: true },
  { id: "inventory-admin", module: "inventory", label: "Inventory Administrator", description: "Full inventory operations, administration, accounting and access control.", permissions: inventoryAll, system: true },
  { id: "inventory-manager", module: "inventory", label: "Inventory Manager", description: "Operational inventory control, master data, adjustments and reporting.", permissions: inventoryAll.filter((id) => !["inventory.users.manage", "inventory.configuration.manage", "inventory.fields.manage", "inventory.workflows.manage", "inventory.trash.manage"].includes(id)), system: true },
  { id: "inventory-storekeeper", module: "inventory", label: "Storekeeper", description: "Daily receiving, issuing and inventory visibility without sensitive administration.", permissions: ["inventory.stock.view", "inventory.stock.add", "inventory.stock.use", "inventory.master.view", "inventory.archive.manage", "inventory.accounting.view"], system: true },
  { id: "inventory-approver", module: "inventory", label: "Inventory Approver", description: "Read inventory and approve sensitive corrections and reversals.", permissions: ["inventory.stock.view", "inventory.stock.adjust", "inventory.stock.reverse", "inventory.master.view", "inventory.accounting.view", "inventory.audit.view"], system: true },
  { id: "inventory-auditor", module: "inventory", label: "Inventory Auditor", description: "Read inventory, accounting and audit records without operational changes.", permissions: ["inventory.stock.view", "inventory.master.view", "inventory.accounting.view", "inventory.audit.view"], system: true },
];

export function getPermissionGroups(module: ManagedModuleId) {
  return module === "payroll" ? payrollPermissionGroups : inventoryPermissionGroups;
}

export function loadCustomRoleTemplates(): RoleTemplate[] {
  if (typeof window === "undefined") return [];
  try {
    const raw = window.localStorage.getItem(CUSTOM_ROLE_TEMPLATES_STORAGE_KEY);
    if (!raw) return [];
    const parsed = JSON.parse(raw) as RoleTemplate[];
    if (!Array.isArray(parsed)) return [];
    return parsed.filter((role) => role && !role.system && (role.module === "payroll" || role.module === "inventory") && Array.isArray(role.permissions));
  } catch {
    return [];
  }
}

export function persistCustomRoleTemplates(roles: RoleTemplate[]) {
  if (typeof window === "undefined") return;
  const custom = roles.filter((role) => !role.system);
  window.localStorage.setItem(CUSTOM_ROLE_TEMPLATES_STORAGE_KEY, JSON.stringify(custom));
}

export function getRoleTemplates(module: ManagedModuleId) {
  const custom = loadCustomRoleTemplates().filter((role) => role.module === module);
  return [...roleTemplates.filter((role) => role.module === module), ...custom];
}

export function getRoleTemplate(module: ManagedModuleId, roleId: string): RoleTemplate {
  return getRoleTemplates(module).find((role) => role.id === roleId) ?? {
    id: roleId,
    module,
    label: "Unavailable role",
    description: "This assigned role no longer exists. Access stays fail-closed until an administrator assigns a valid role.",
    permissions: [],
    system: false,
  };
}

export function roleTemplateById(roleId: string) {
  return ([...getRoleTemplates("payroll"), ...getRoleTemplates("inventory")]).find((role) => role.id === roleId);
}

function legacyScopeTarget(assignment: ModuleAccessAssignment) {
  if (assignment.scopeTargetId) return assignment.scopeTargetId;
  const normalized = assignment.scopeLabel.trim().toLocaleLowerCase();
  if (/^all /i.test(assignment.scopeLabel) || normalized.includes("entire company")) return "*";
  if (assignment.scopeKind === "workspace") {
    if (normalized.includes("rental")) return "rental";
    if (normalized.includes("internal")) return "internal";
  }
  return undefined;
}

export function assignmentScopes(assignment: ModuleAccessAssignment | undefined): AccessScopeGrant[] {
  if (!assignment) return [];
  if (Array.isArray(assignment.scopes) && assignment.scopes.length) {
    return assignment.scopes.filter((scope) => Boolean(scope?.id && scope.scopeKind && scope.scopeLabel));
  }
  return [{
    id: `legacy-${assignment.module}-${assignment.scopeKind}`,
    scopeKind: assignment.scopeKind,
    scopeLabel: assignment.scopeLabel,
    ...(legacyScopeTarget(assignment) ? { scopeTargetId: legacyScopeTarget(assignment) } : {}),
  }];
}

export function assignmentHasBroadScope(assignment: ModuleAccessAssignment | undefined) {
  return assignmentScopes(assignment).some((scope) => scope.scopeKind === "company");
}

export function assignmentScopeSummary(assignment: ModuleAccessAssignment | undefined) {
  const scopes = assignmentScopes(assignment);
  if (!scopes.length) return "No scope";
  if (scopes.some((scope) => scope.scopeKind === "company")) return "Entire company";
  if (scopes.length === 1) return scopes[0].scopeLabel;
  const labels = scopes.map((scope) => scope.scopeLabel);
  return labels.length <= 2 ? labels.join(" + ") : `${labels.slice(0, 2).join(" + ")} +${labels.length - 2}`;
}

export function effectivePermissions(user: CompanyUser, module: ManagedModuleId) {
  const assignment = user.assignments.find((item) => item.module === module);
  if (!assignment) return [];
  return assignment.customPermissions ?? getRoleTemplate(module, assignment.roleId).permissions;
}

export function moduleAssignment(user: CompanyUser | undefined, module: ManagedModuleId) {
  return user?.assignments.find((item) => item.module === module);
}

export function userHasModuleAccess(user: CompanyUser | undefined, module: ManagedModuleId) {
  return Boolean(user && user.status === "active" && moduleAssignment(user, module));
}

export function userCan(user: CompanyUser | undefined, module: ManagedModuleId, permission: string) {
  return Boolean(userHasModuleAccess(user, module) && user && effectivePermissions(user, module).includes(permission));
}

export function userHasAnyPermission(user: CompanyUser | undefined, module: ManagedModuleId, permissions: string[]) {
  if (!userHasModuleAccess(user, module) || !user) return false;
  const granted = new Set(effectivePermissions(user, module));
  return permissions.some((permission) => granted.has(permission));
}

export function userCanManageCompany(user: CompanyUser | undefined) {
  return userHasAnyPermission(user, "payroll", ["payroll.users.manage", "payroll.configuration.manage", "payroll.fields.manage", "payroll.workflows.manage"])
    || userHasAnyPermission(user, "inventory", ["inventory.users.manage", "inventory.configuration.manage", "inventory.fields.manage", "inventory.workflows.manage"])
    || userCanPlatform(user, "zatca", "zatca.access.manage")
    || userCanPlatform(user, "accounting", "accounting.access.manage");
}

export function activeModuleRoleLabel(user: CompanyUser | undefined, module: ManagedModuleId) {
  const assignment = moduleAssignment(user, module);
  return assignment ? getRoleTemplate(module, assignment.roleId)?.label ?? "Unknown role" : "No access";
}

export function loadActiveCompanyUserId(users: CompanyUser[]) {
  const fallback = users.find((user) => user.id === "user-owner" && user.status === "active") ?? users.find((user) => user.status === "active") ?? users[0];
  if (typeof window === "undefined") return fallback?.id ?? "";
  const stored = window.localStorage.getItem(ACTIVE_COMPANY_USER_STORAGE_KEY);
  return users.some((user) => user.id === stored && user.status === "active") ? stored! : fallback?.id ?? "";
}

export function persistActiveCompanyUserId(userId: string) {
  if (typeof window === "undefined") return;
  window.localStorage.setItem(ACTIVE_COMPANY_USER_STORAGE_KEY, userId);
}

export function createDefaultBusinessConfiguration(): BusinessConfiguration {
  return {
    presetId: "contracting-manpower",
    presetLabel: "Contracting + Manpower",
    payrollPresetId: "contracting-manpower",
    payrollPresetLabel: "Contracting & Manpower",
    inventoryPresetId: "project-based",
    inventoryPresetLabel: "Project-Based Inventory",
    revision: 1,
    payroll: {
      internalWorkforceEnabled: true,
      rentalWorkforceEnabled: true,
      bankExportEnabled: true,
      wpsEnabled: true,
      currency: "SAR",
      timezone: "Asia/Riyadh",
      payrollFrequency: "monthly",
      rules: {
        ruleProfiles: [
          { id: "monthly-salaried", code: "MONTHLY", name: "Monthly Salaried", description: "Default internal-company payroll profile for fixed monthly salary structures.", status: "Active", version: 1, effectiveFrom: "2026-01-01", payBasis: "monthly", overtimePolicyId: "workbook-ot-15", scope: { kind: "company" }, priority: 100, sourceBacked: true },
        ],
        salaryTemplates: [
          { id: "monthly-standard-template", code: "MONTHLY-STD", name: "Monthly Salaried · Standard", description: "Reusable monthly salary structure template. The required salary base is entered per employee while optional recurring components start at zero.", status: "Active", effectiveFrom: "2026-01-01", profileId: "monthly-salaried", overtimePolicyId: "workbook-ot-15", sourceBacked: true, lines: [
            { componentId: "basic-salary", defaultAmount: null },
            { componentId: "house-allowance", defaultAmount: 0 },
            { componentId: "mobile-bill", defaultAmount: 0 },
            { componentId: "food-allowance", defaultAmount: 0 },
            { componentId: "car-installment", defaultAmount: 0 },
          ] },
        ],
        payComponents: [
          { id: "basic-salary", code: "BASIC", name: "Basic Salary", category: "Earning", recurrence: "Recurring", calculation: "Fixed Amount", wpsMap: "Basic Salary", status: "Active", requiredBase: true, source: "Salary workbooks + WPS CSV", sourceBacked: true },
          { id: "house-allowance", code: "HOUSE", name: "House Allowance", category: "Earning", recurrence: "Recurring", calculation: "Fixed Amount", wpsMap: "Housing Allowance", status: "Active", requiredBase: false, source: "January/May salary workbook", sourceBacked: true },
          { id: "mobile-bill", code: "MOBILE", name: "Mobile Bill", category: "Earning", recurrence: "Recurring", calculation: "Fixed Amount", wpsMap: "Other Earnings", status: "Active", requiredBase: false, source: "January/May salary workbook", sourceBacked: true },
          { id: "food-allowance", code: "FOOD", name: "Food Allowance", category: "Earning", recurrence: "Recurring", calculation: "Fixed Amount", wpsMap: "Other Earnings", status: "Active", requiredBase: false, source: "January/May salary workbook", sourceBacked: true },
          { id: "overtime", code: "OT", name: "Overtime", category: "Earning", recurrence: "Variable", calculation: "Formula", wpsMap: "Other Earnings", status: "Active", requiredBase: false, source: "May overtime workbook", sourceBacked: true },
          { id: "other-earnings", code: "OTHER-E", name: "Other Earnings", category: "Earning", recurrence: "Variable", calculation: "Manual Amount", wpsMap: "Other Earnings", status: "Active", requiredBase: false, source: "Salary workbooks + WPS CSV", sourceBacked: true },
          { id: "car-installment", code: "CAR-INS", name: "Car Installment", category: "Deduction", recurrence: "Recurring", calculation: "Fixed Amount", wpsMap: "Deductions", status: "Active", requiredBase: false, source: "January/May salary workbook", sourceBacked: true },
          { id: "advance-salary", code: "ADV", name: "Advance Salary", category: "Deduction", recurrence: "Variable", calculation: "Balance Recovery", wpsMap: "Deductions", status: "Active", requiredBase: false, source: "January/May salary workbook", sourceBacked: true },
          { id: "fine", code: "FINE", name: "Fine", category: "Deduction", recurrence: "Variable", calculation: "Manual Amount", wpsMap: "Deductions", status: "Active", requiredBase: false, source: "January/May salary workbook", sourceBacked: true },
          { id: "other-deductions", code: "OTHER-D", name: "Other Deductions", category: "Deduction", recurrence: "Variable", calculation: "Manual Amount", wpsMap: "Deductions", status: "Active", requiredBase: false, source: "Salary workbooks + WPS CSV", sourceBacked: true },
          { id: "employer-benefit-cost", code: "EMP-COST", name: "Employer Benefit Cost", category: "Employer Cost", recurrence: "Recurring", calculation: "Fixed Amount", wpsMap: "Not mapped", status: "Active", requiredBase: false, source: "Company payroll configuration", sourceBacked: false },
        ],
        overtimePolicies: [
          { id: "workbook-ot-15", name: "Workbook OT — 1.5x", baseComponentId: "basic-salary", divisor: 300, multiplier: 1.5, roundingMinutes: 0, maxHoursPerPeriod: null, status: "Active", source: "May 2026 overtime workbook", sourceBacked: true },
        ],
        attendance: {
          standardHoursPerDay: 10,
          weekendDays: ["Friday"],
          overtimeAfterHours: 10,
          requireApprovedAttendanceForPayroll: true,
          weekendStatusCode: "OFF",
          autoDeductMonthlyAbsence: false,
          monthlyAbsenceDivisor: 30,
          statusCodes: [
            { id: "attendance-absent", code: "A", label: "Absent", meaning: "absence", active: true, paidDay: false, deductFromMonthlySalary: true, countsAsException: true, tone: "absent" },
            { id: "attendance-leave", code: "L", label: "Paid Leave", meaning: "paid-leave", active: true, paidDay: true, deductFromMonthlySalary: false, countsAsException: true, tone: "leave" },
            { id: "attendance-sick", code: "S", label: "Sick Leave", meaning: "sick", active: true, paidDay: true, deductFromMonthlySalary: false, countsAsException: true, tone: "sick" },
            { id: "attendance-unpaid-leave", code: "UL", label: "Unpaid Leave", meaning: "custom", active: true, paidDay: false, deductFromMonthlySalary: true, countsAsException: true, tone: "absent" },
            { id: "attendance-holiday", code: "H", label: "Holiday", meaning: "holiday", active: true, paidDay: true, deductFromMonthlySalary: false, countsAsException: false, tone: "holiday" },
            { id: "attendance-off", code: "OFF", label: "Off Day", meaning: "off", active: true, paidDay: false, deductFromMonthlySalary: false, countsAsException: false, tone: "off" },
          ],
        },
        calendar: { frequency: "monthly", scheduleMode: "day-of-month", attendanceCutoffDay: 25, reviewTargetDay: 27, paymentTargetDay: 28, attendanceCutoffOffsetDays: 0, reviewOffsetDays: 2, paymentOffsetDays: 3, allowOffCycleRuns: false },
        paymentMethods: [
          { id: "bank-wps", label: "Bank / WPS", kind: "wps", active: true, requiresIban: true, exportEnabled: true },
          { id: "bank-transfer", label: "Bank Transfer", kind: "bank", active: true, requiresIban: true, exportEnabled: true },
          { id: "manual-payment", label: "Manual Payment", kind: "manual", active: true, requiresIban: false, exportEnabled: false },
        ],
      },
      lifecycle: {
        employmentTypes: [
          { id: "employment-permanent", code: "PERM", name: "Permanent Employee", description: "Open-ended internal employment with the company's standard probation and notice defaults.", status: "Active", contractKind: "Permanent", defaultProbationDays: 90, defaultNoticeDays: 30, requireContractEndDate: false, payrollEligible: true, sourceBacked: true },
          { id: "employment-fixed-term", code: "FIXED", name: "Fixed-term Employee", description: "Internal employment governed by a defined contract end date.", status: "Active", contractKind: "Fixed-term", defaultProbationDays: 90, defaultNoticeDays: 30, requireContractEndDate: true, payrollEligible: true, sourceBacked: false },
          { id: "employment-temporary", code: "TEMP", name: "Temporary / Project Staff", description: "Short-duration internal employment for temporary assignments or project support.", status: "Active", contractKind: "Temporary", defaultProbationDays: 0, defaultNoticeDays: 7, requireContractEndDate: true, payrollEligible: true, sourceBacked: false },
        ],
        checklistItems: [
          { id: "onboard-identity", stage: "Onboarding", label: "Identity / Iqama details verified", category: "Identity", required: true, active: true, sortOrder: 10 },
          { id: "onboard-contract", stage: "Onboarding", label: "Employment contract recorded", category: "Employment", required: true, active: true, sortOrder: 20 },
          { id: "onboard-payroll", stage: "Onboarding", label: "Salary structure and payment method configured", category: "Payroll", required: true, active: true, sortOrder: 30 },
          { id: "onboard-access", stage: "Onboarding", label: "Required business access requested", category: "Access", required: false, active: true, sortOrder: 40 },
          { id: "offboard-handover", stage: "Offboarding", label: "Operational handover completed", category: "Employment", required: true, active: true, sortOrder: 10 },
          { id: "offboard-assets", stage: "Offboarding", label: "Company assets returned / cleared", category: "Assets", required: true, active: true, sortOrder: 20 },
          { id: "offboard-access", stage: "Offboarding", label: "Business access revocation confirmed", category: "Access", required: true, active: true, sortOrder: 30 },
          { id: "offboard-payroll", stage: "Offboarding", label: "Final payroll obligations reviewed", category: "Payroll", required: true, active: true, sortOrder: 40 },
        ],
        requireAllRequiredChecklistItems: true,
        requireFinalSettlementBeforeExit: true,
        probationReminderDays: 14,
      },
      organizationDimensions: [
        { id: "payroll-branch", kind: "branch", label: "Branch & Office", pluralLabel: "Branches & Offices", enabled: true, required: true, hierarchical: false, useForReporting: true, useForAccessScope: true, system: true },
        { id: "payroll-department", kind: "department", label: "Department", pluralLabel: "Departments", enabled: true, required: true, hierarchical: false, useForReporting: true, useForAccessScope: true, system: true },
        { id: "payroll-cost-center", kind: "cost-center", label: "Cost Center", pluralLabel: "Cost Centers", enabled: false, required: false, hierarchical: false, useForReporting: true, useForAccessScope: true, system: true, values: [{ id: "payroll-cc-operations", code: "CC-OPS", label: "Operations", active: true }, { id: "payroll-cc-admin", code: "CC-ADM", label: "Administration", active: true }] },
        { id: "payroll-location", kind: "location", label: "Work Location", pluralLabel: "Work Locations", enabled: false, required: false, hierarchical: true, useForReporting: true, useForAccessScope: true, system: true, values: [{ id: "payroll-location-hq", code: "HQ", label: "Head Office", active: true }, { id: "payroll-location-site", code: "SITE", label: "Field / Site", active: true }] },
        { id: "payroll-project", kind: "project", label: "Project", pluralLabel: "Projects", enabled: false, required: false, hierarchical: false, useForReporting: true, useForAccessScope: true, system: true, values: [{ id: "payroll-project-shared-services", code: "CORP", label: "Corporate / Shared Services", active: true }] },
      ],
      workforceMasters: {
        jobTitles: [
          { id: "job-payroll-manager", code: "PAY-MGR", label: "Payroll Manager", active: true },
          { id: "job-accountant", code: "ACC", label: "Accountant", active: true },
          { id: "job-project-engineer", code: "PRJ-ENG", label: "Project Engineer", active: true },
          { id: "job-supervisor", code: "SUP", label: "Supervisor", active: true },
        ],
        employeeCategories: [
          { id: "category-office", code: "OFFICE", label: "Office", active: true },
          { id: "category-site", code: "SITE", label: "Site", active: true },
          { id: "category-management", code: "MGMT", label: "Management", active: true },
        ],
        employeeGroups: [
          { id: "group-standard", code: "STANDARD", label: "Standard Payroll", active: true },
          { id: "group-leadership", code: "LEAD", label: "Leadership", active: true },
        ],
      },
      customFields: [
        { id: "payroll-field-employee-category", module: "payroll", entity: "payroll.employee", code: "employee_category", label: "Employee Category", type: "select", helpText: "Company-defined workforce classification used for filtering and exports.", required: false, active: true, searchable: true, filterable: true, exportable: true, sensitive: false, options: ["Office", "Site", "Management"], sortOrder: 10 },
        { id: "payroll-field-emergency-contact", module: "payroll", entity: "payroll.employee", code: "emergency_contact", label: "Emergency Contact", type: "text", helpText: "Optional business contact field. Keep sensitive access restricted where required.", required: false, active: true, searchable: false, filterable: false, exportable: false, sensitive: true, sortOrder: 20 },
      ],
      approvalWorkflows: [
        { id: "payroll-workflow-finalization", module: "payroll", name: "Monthly payroll finalization", description: "Review the calculated payroll before a period can be finalized.", trigger: "payroll.payroll-finalization", enabled: true, condition: { mode: "always", operator: "gte", currency: "SAR" }, steps: [{ id: "payroll-final-step-finance", label: "Finance review", approverRoleId: "payroll-finance-manager", requireDifferentUser: true }, { id: "payroll-final-step-owner", label: "Final authorization", approverRoleId: "payroll-owner", requireDifferentUser: true }], updatedAt: "2026-08-20" },
        { id: "payroll-workflow-adjustments", module: "payroll", name: "High-value payroll adjustment", description: "Escalate large one-time employee adjustments before they enter payroll.", trigger: "payroll.adjustment-approval", enabled: true, condition: { mode: "amount-threshold", operator: "gte", value: 5000, currency: "SAR" }, steps: [{ id: "payroll-adjust-step-finance", label: "Finance approval", approverRoleId: "payroll-finance-manager", requireDifferentUser: true }], updatedAt: "2026-08-20" },
        { id: "payroll-workflow-onboarding", module: "payroll", name: "Employee onboarding approval", description: "Approve a new internal employee before onboarding can be completed and payroll eligibility activated.", trigger: "payroll.employee-onboarding-approval", enabled: true, condition: { mode: "always", operator: "gte", currency: "SAR" }, steps: [{ id: "payroll-onboard-step-finance", label: "Employment authorization", approverRoleId: "payroll-finance-manager", requireDifferentUser: true }], updatedAt: "2026-08-21" },
        { id: "payroll-workflow-offboarding", module: "payroll", name: "Employee offboarding approval", description: "Approve the controlled employee exit before final settlement and completion.", trigger: "payroll.employee-offboarding-approval", enabled: true, condition: { mode: "always", operator: "gte", currency: "SAR" }, steps: [{ id: "payroll-offboard-step-finance", label: "Exit authorization", approverRoleId: "payroll-finance-manager", requireDifferentUser: true }], updatedAt: "2026-08-21" },
        { id: "payroll-workflow-final-settlement", module: "payroll", name: "Final settlement authorization", description: "Finance review and final authorization of the captured employee exit settlement.", trigger: "payroll.final-settlement-approval", enabled: true, condition: { mode: "always", operator: "gte", currency: "SAR" }, steps: [{ id: "payroll-settlement-step-finance", label: "Finance review", approverRoleId: "payroll-finance-manager", requireDifferentUser: true }, { id: "payroll-settlement-step-owner", label: "Final authorization", approverRoleId: "payroll-owner", requireDifferentUser: false }], updatedAt: "2026-08-21" },
      ],
      labels: {
        internalWorkspace: "Internal Company",
        rentalWorkspace: "Rental Manpower",
        employee: "Employee",
        employeePlural: "Employees",
        rentalWorker: "Rental Worker",
        rentalWorkerPlural: "Rental Workers",
        branch: "Branch & Office",
        branchPlural: "Branches & Offices",
        department: "Department",
        departmentPlural: "Departments",
        project: "Project",
        projectPlural: "Projects",
        supplier: "Manpower Supplier",
        supplierPlural: "Manpower Suppliers",
      },
    },
    inventory: {
      itemMasterEnabled: true,
      locationTrackingEnabled: true,
      locationRequired: true,
      projectDimensionEnabled: true,
      legacyProjectCompatibilityMode: true,
      dimensions: [
        { id: "inventory-project", kind: "project", label: "Project", pluralLabel: "Projects", enabled: true, required: true, hierarchical: false, useForReporting: true, useForAccessScope: true, system: true },
        { id: "inventory-cost-center", kind: "cost-center", label: "Cost Center", pluralLabel: "Cost Centers", enabled: false, required: false, hierarchical: false, useForReporting: true, useForAccessScope: true, system: true, values: [{ id: "inventory-cc-site-ops", code: "CC-SITE", label: "Site Operations", active: true }, { id: "inventory-cc-office", code: "CC-OFF", label: "Office Operations", active: true }] },
      ],
      projectRequired: true,
      supplierRequired: true,
      negativeStockAllowed: false,
      requireRecipientOnIssue: true,
      requireReasonOnAdjustment: true,
      reorder: { enabled: true, thresholdMode: "stock-record", companyDefaultMinimum: 0 },
      costing: { operationalIssueCost: "latest-receipt", requireUnitPriceOnReceipt: false, allowZeroCostOpeningStock: true, currency: "SAR" },
      tracking: { batchTrackingEnabled: true, serialTrackingEnabled: true, expiryTrackingEnabled: true, requireExpiryForBatch: false },
      stockMatchingPolicy: "project-material-supplier-phone",
      customFields: [
        { id: "inventory-field-manufacturer", module: "inventory", entity: "inventory.item", code: "manufacturer", label: "Manufacturer", type: "text", helpText: "Optional manufacturer or brand reference for the item master.", required: false, active: true, searchable: true, filterable: true, exportable: true, sensitive: false, sortOrder: 10 },
        { id: "inventory-field-part-number", module: "inventory", entity: "inventory.item", code: "part_number", label: "Part Number", type: "text", helpText: "Optional manufacturer or internal part reference.", required: false, active: true, searchable: true, filterable: false, exportable: true, sensitive: false, sortOrder: 20 },
      ],
      approvalWorkflows: [
        { id: "inventory-workflow-adjustment", module: "inventory", name: "Stock adjustment approval", description: "Require a controlled review before sensitive quantity corrections are finalized.", trigger: "inventory.stock-adjustment", enabled: true, condition: { mode: "always", operator: "gte", currency: "SAR" }, steps: [{ id: "inventory-adjust-step-manager", label: "Inventory manager review", approverRoleId: "inventory-manager", requireDifferentUser: true }], updatedAt: "2026-08-20" },
        { id: "inventory-workflow-high-value-issue", module: "inventory", name: "High-value stock issue", description: "Escalate large stock issues to inventory and finance control roles.", trigger: "inventory.stock-issue", enabled: true, condition: { mode: "amount-threshold", operator: "gte", value: 25000, currency: "SAR" }, steps: [{ id: "inventory-issue-step-manager", label: "Inventory manager review", approverRoleId: "inventory-manager", requireDifferentUser: true }, { id: "inventory-issue-step-admin", label: "Final authorization", approverRoleId: "inventory-admin", requireDifferentUser: true }], updatedAt: "2026-08-20" },
      ],
      labels: {
        inventory: "Inventory",
        item: "Item",
        itemPlural: "Items",
        location: "Inventory Location",
        locationPlural: "Inventory Locations",
        material: "Material",
        materialPlural: "Materials",
        project: "Project",
        projectPlural: "Projects",
        supplier: "Supplier",
        supplierPlural: "Suppliers",
        unit: "Unit",
        unitPlural: "Units",
        storekeeper: "Storekeeper",
      },
    },
  };
}

export function createDefaultCompanyUsers(): CompanyUser[] {
  return [
    { id: "user-owner", name: "Abdul Azeem", username: "azeem", email: "azeem@a2tdev.com", jobTitle: "Company Owner", status: "active", mfaEnabled: true, lastActive: "Now", credentialState: "ready", platformAccess: [{ module: "documents", roleId: "documents-manager" }, { module: "zatca", roleId: "zatca-owner", scopes: [{ id: "scope-zatca-owner-company", scopeKind: "company", scopeLabel: "Entire business", scopeTargetId: "*" }] }, { module: "accounting", roleId: "accounting-owner", scopes: [{ id: "scope-accounting-owner-company", scopeKind: "company", scopeLabel: "Entire business", scopeTargetId: "*" }] }], assignments: [
      { module: "payroll", roleId: "payroll-owner", scopeKind: "company", scopeLabel: "Entire company" },
      { module: "inventory", roleId: "inventory-admin", scopeKind: "company", scopeLabel: "Entire company" },
    ] },
    { id: "user-finance", name: "Fahad Al-Qahtani", username: "fahad", email: "fahad@example.sa", jobTitle: "Finance Manager", status: "active", mfaEnabled: true, lastActive: "18 min ago", credentialState: "ready", platformAccess: [{ module: "documents", roleId: "documents-viewer" }, { module: "zatca", roleId: "zatca-manager", scopes: [{ id: "scope-zatca-finance-ruh", scopeKind: "branch", scopeLabel: "Riyadh Head Office", scopeTargetId: "branch-a2-ruh" }] }, { module: "accounting", roleId: "accounting-finance-manager", scopes: [{ id: "scope-accounting-finance-ruh", scopeKind: "branch", scopeLabel: "Riyadh Head Office", scopeTargetId: "branch-a2-ruh" }] }], assignments: [
      { module: "payroll", roleId: "payroll-finance-manager", scopeKind: "company", scopeLabel: "Entire company" },
      { module: "inventory", roleId: "inventory-auditor", scopeKind: "company", scopeLabel: "Entire company" },
    ] },
    { id: "user-payroll", name: "Mariam Hassan", username: "mariam", email: "mariam@example.sa", jobTitle: "Payroll Officer", status: "active", mfaEnabled: true, lastActive: "1 hr ago", credentialState: "ready", platformAccess: [{ module: "documents", roleId: "documents-viewer" }], assignments: [
      { module: "payroll", roleId: "payroll-internal-officer", scopeKind: "workspace", scopeLabel: "Internal Company", scopeTargetId: "internal" },
    ] },
    { id: "user-store", name: "Omar Rahman", username: "omar", email: "omar@example.sa", jobTitle: "Storekeeper", status: "active", mfaEnabled: false, lastActive: "7 min ago", credentialState: "ready", platformAccess: [{ module: "documents", roleId: "documents-viewer" }], assignments: [
      { module: "inventory", roleId: "inventory-storekeeper", scopeKind: "project", scopeLabel: "All active projects", scopeTargetId: "*" },
    ] },
    { id: "user-inventory-manager", name: "Noura Al-Harbi", username: "noura", email: "noura@example.sa", jobTitle: "Inventory Manager", status: "active", mfaEnabled: true, lastActive: "24 min ago", credentialState: "ready", platformAccess: [{ module: "documents", roleId: "documents-viewer" }, { module: "accounting", roleId: "accounting-viewer" }], assignments: [
      { module: "inventory", roleId: "inventory-manager", scopeKind: "company", scopeLabel: "Entire company" },
    ] },
    { id: "user-rental", name: "Saad Nasser", username: "saad", email: "saad@example.sa", jobTitle: "Manpower Coordinator", status: "invited", mfaEnabled: false, lastActive: "Invitation pending", invitedAt: "20 Aug 2026", credentialState: "password-change-required", platformAccess: [{ module: "documents", roleId: "documents-viewer" }], assignments: [
      { module: "payroll", roleId: "payroll-rental-officer", scopeKind: "workspace", scopeLabel: "Rental Manpower", scopeTargetId: "rental" },
    ] },
  ];
}


function mergeDimensionDefaults<T extends { id: string }>(fallback: T[], stored?: T[]) {
  if (!stored?.length) return fallback;
  const byId = new Map(stored.map((item) => [item.id, item]));
  const merged = fallback.map((item) => ({ ...item, ...(byId.get(item.id) ?? {}) }));
  for (const item of stored) if (!fallback.some((fallbackItem) => fallbackItem.id === item.id)) merged.push(item);
  return merged;
}

function storedListOrFallback<T>(fallback: T[], stored: T[] | undefined) {
  return Array.isArray(stored) ? stored : fallback;
}

export function loadBusinessConfiguration(businessId = "a2tdev"): BusinessConfiguration {
  const fallback = createDefaultBusinessConfiguration();
  if (typeof window === "undefined") return fallback;
  try {
    const scopedKey = businessConfigurationStorageKey(businessId);
    const raw = window.localStorage.getItem(scopedKey) ?? (businessId === "a2tdev" ? window.localStorage.getItem(BUSINESS_CONFIGURATION_STORAGE_KEY) : null);
    if (!raw) return fallback;
    const parsed = JSON.parse(raw) as Partial<BusinessConfiguration>;
    const merged: BusinessConfiguration = {
      ...fallback,
      ...parsed,
      payroll: {
        ...fallback.payroll,
        ...parsed.payroll,
        rules: {
          ...fallback.payroll.rules,
          ...parsed.payroll?.rules,
          ruleProfiles: storedListOrFallback(fallback.payroll.rules.ruleProfiles, parsed.payroll?.rules?.ruleProfiles),
          salaryTemplates: storedListOrFallback(fallback.payroll.rules.salaryTemplates, parsed.payroll?.rules?.salaryTemplates),
          payComponents: mergeDimensionDefaults(fallback.payroll.rules.payComponents, parsed.payroll?.rules?.payComponents),
          overtimePolicies: storedListOrFallback(fallback.payroll.rules.overtimePolicies, parsed.payroll?.rules?.overtimePolicies),
          paymentMethods: storedListOrFallback(fallback.payroll.rules.paymentMethods, parsed.payroll?.rules?.paymentMethods),
          attendance: {
            ...fallback.payroll.rules.attendance,
            ...parsed.payroll?.rules?.attendance,
            statusCodes: mergeDimensionDefaults(fallback.payroll.rules.attendance.statusCodes, parsed.payroll?.rules?.attendance?.statusCodes),
          },
          calendar: { ...fallback.payroll.rules.calendar, ...parsed.payroll?.rules?.calendar },
        },
        lifecycle: {
          ...fallback.payroll.lifecycle,
          ...parsed.payroll?.lifecycle,
          employmentTypes: storedListOrFallback(fallback.payroll.lifecycle.employmentTypes, parsed.payroll?.lifecycle?.employmentTypes),
          checklistItems: storedListOrFallback(fallback.payroll.lifecycle.checklistItems, parsed.payroll?.lifecycle?.checklistItems),
        },
        organizationDimensions: mergeDimensionDefaults(fallback.payroll.organizationDimensions, parsed.payroll?.organizationDimensions),
        workforceMasters: {
          ...fallback.payroll.workforceMasters,
          ...parsed.payroll?.workforceMasters,
          jobTitles: storedListOrFallback(fallback.payroll.workforceMasters.jobTitles, parsed.payroll?.workforceMasters?.jobTitles),
          employeeCategories: storedListOrFallback(fallback.payroll.workforceMasters.employeeCategories, parsed.payroll?.workforceMasters?.employeeCategories),
          employeeGroups: storedListOrFallback(fallback.payroll.workforceMasters.employeeGroups, parsed.payroll?.workforceMasters?.employeeGroups),
        },
        customFields: storedListOrFallback(fallback.payroll.customFields, parsed.payroll?.customFields),
        approvalWorkflows: storedListOrFallback(fallback.payroll.approvalWorkflows, parsed.payroll?.approvalWorkflows),
        labels: { ...fallback.payroll.labels, ...parsed.payroll?.labels },
      },
      inventory: {
        ...fallback.inventory,
        ...parsed.inventory,
        dimensions: mergeDimensionDefaults(fallback.inventory.dimensions, parsed.inventory?.dimensions),
        reorder: { ...fallback.inventory.reorder, ...parsed.inventory?.reorder },
        costing: { ...fallback.inventory.costing, ...parsed.inventory?.costing },
        tracking: { ...fallback.inventory.tracking, ...parsed.inventory?.tracking },
        customFields: storedListOrFallback(fallback.inventory.customFields, parsed.inventory?.customFields),
        approvalWorkflows: storedListOrFallback(fallback.inventory.approvalWorkflows, parsed.inventory?.approvalWorkflows),
        labels: { ...fallback.inventory.labels, ...parsed.inventory?.labels },
      },
    };
    merged.payroll.payrollFrequency = merged.payroll.rules.calendar.frequency;
    // Compatibility normalization: the default Contracting preset remains authoritative when enabled.
    // Generalized mode derives Project requirements from the published dimension registry.
    if (merged.inventory.legacyProjectCompatibilityMode) {
      merged.inventory.projectDimensionEnabled = true;
      merged.inventory.projectRequired = true;
      merged.inventory.stockMatchingPolicy = "project-material-supplier-phone";
      merged.inventory.dimensions = merged.inventory.dimensions.map((dimension) => dimension.kind === "project"
        ? { ...dimension, enabled: true, required: true }
        : dimension);
    } else {
      const project = merged.inventory.dimensions.find((dimension) => dimension.kind === "project");
      merged.inventory.projectDimensionEnabled = Boolean(project?.enabled);
      merged.inventory.projectRequired = Boolean(project?.enabled && project.required);
      if (!merged.inventory.projectDimensionEnabled && merged.inventory.stockMatchingPolicy !== "sku-location") {
        merged.inventory.stockMatchingPolicy = "sku-location";
      }
    }
    return merged;
  } catch {
    return fallback;
  }
}

export function persistBusinessConfiguration(configuration: BusinessConfiguration, businessId = "a2tdev") {
  if (typeof window === "undefined") return;
  const serialized = JSON.stringify(configuration);
  window.localStorage.setItem(businessConfigurationStorageKey(businessId), serialized);
  // Keep the original A2TDEV key synchronized so earlier prototype builds can still read the primary business.
  if (businessId === "a2tdev") window.localStorage.setItem(BUSINESS_CONFIGURATION_STORAGE_KEY, serialized);
}

export function loadCompanyUsers(businessId = "a2tdev"): CompanyUser[] {
  if (typeof window === "undefined") return createDefaultCompanyUsers();
  try {
    const raw = window.localStorage.getItem(companyUsersStorageKey(businessId)) ?? (businessId === "a2tdev" ? window.localStorage.getItem(COMPANY_USERS_STORAGE_KEY) : null);
    if (!raw) return createDefaultCompanyUsers();
    const parsed = JSON.parse(raw) as CompanyUser[];
    if (!Array.isArray(parsed) || !parsed.length) return createDefaultCompanyUsers();
    const defaultsById = new Map(createDefaultCompanyUsers().map((user) => [user.id, user]));
    return parsed.map((user) => {
      const defaultUser = defaultsById.get(user.id);
      return {
      ...user,
      username: user.username?.trim() || defaultUser?.username || user.email.split("@")[0].toLocaleLowerCase().replace(/[^a-z0-9._-]/g, "-") || `user-${user.id}`,
      credentialState: user.credentialState ?? (user.status === "invited" ? "password-change-required" : "ready"),
      platformAccess: (Array.isArray(user.platformAccess) ? user.platformAccess : defaultUser?.platformAccess ?? []).map((assignment) => {
        const defaultAssignment = defaultUser?.platformAccess?.find((item) => item.module === assignment.module);
        const migratedRoleId = user.id === "user-owner" && assignment.module === "zatca" && assignment.roleId === "zatca-manager"
          ? "zatca-owner"
          : user.id === "user-owner" && assignment.module === "accounting" && assignment.roleId === "accounting-finance-manager"
            ? "accounting-owner"
            : user.id === "user-finance" && assignment.module === "zatca" && assignment.roleId === "zatca-viewer"
              ? "zatca-manager"
              : assignment.roleId;
        const scopes = assignment.scopes?.length
          ? assignment.scopes
          : defaultAssignment?.scopes?.length
            ? defaultAssignment.scopes
            : [{ id: `platform-${assignment.module}-company`, scopeKind: "company" as const, scopeLabel: "Entire business", scopeTargetId: "*" }];
        return { ...assignment, roleId: migratedRoleId, scopes };
      }),
      assignments: user.assignments.map((assignment) => {
        const target = legacyScopeTarget(assignment);
        const normalized = target && !assignment.scopeTargetId ? { ...assignment, scopeTargetId: target } : assignment;
        const scopes = assignmentScopes(normalized);
        return { ...normalized, scopes };
      }),
    };
    });
  } catch {
    return createDefaultCompanyUsers();
  }
}

export function persistCompanyUsers(users: CompanyUser[], businessId = "a2tdev") {
  if (typeof window === "undefined") return;
  const serialized = JSON.stringify(users);
  window.localStorage.setItem(companyUsersStorageKey(businessId), serialized);
  if (businessId === "a2tdev") window.localStorage.setItem(COMPANY_USERS_STORAGE_KEY, serialized);
}
