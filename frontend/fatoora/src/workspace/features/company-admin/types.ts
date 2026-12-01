export type ManagedModuleId = "payroll" | "inventory";
export type BusinessPresetId = "contracting-manpower" | "general-office" | "retail" | "manufacturing" | "custom";
export type PayrollPresetId = "contracting-manpower" | "standard-payroll" | "project-workforce" | "multi-branch-payroll" | "office-professional" | "custom";
export type InventoryPresetId = "project-based" | "general-stock" | "retail" | "warehouse-distribution" | "manufacturing-materials" | "asset-equipment" | "custom";
export type CompanyUserStatus = "active" | "invited" | "suspended" | "archived";
export type CompanyCredentialState = "ready" | "password-change-required" | "reset-required";
export type PlatformAccessModuleId = "documents" | "zatca" | "accounting";
export type PlatformAccessAssignment = {
  assignmentId?: string;
  revision?: number;
  permissionMode?: "inherit" | "custom";
  module: PlatformAccessModuleId;
  roleId: string;
  /** Platform areas can be restricted to the same stable business scopes used by operational modules. */
  scopes?: AccessScopeGrant[];
  customPermissions?: string[];
};
export type AccessScopeKind = "company" | "workspace" | "branch" | "egs-unit" | "department" | "project" | "location" | "cost-center" | "custom";
export type AccessScopeCatalog = Partial<Record<AccessScopeKind, Array<{ id: string; label: string }>>>;

export type AccessScopeGrant = {
  id: string;
  scopeKind: AccessScopeKind;
  scopeLabel: string;
  /** Stable selected business-scope identifier. "*" means every value inside this scope kind. */
  scopeTargetId?: string;
};

export type BusinessDimensionKind = "branch" | "department" | "project" | "location" | "cost-center" | "custom";

export type CustomFieldType = "text" | "number" | "date" | "boolean" | "select" | "multi-select";
export type CustomFieldValue = string | number | boolean | string[];
export type CustomFieldEntity =
  | "payroll.employee"
  | "payroll.rental-worker"
  | "payroll.manpower-supplier"
  | "payroll.project"
  | "inventory.item"
  | "inventory.location"
  | "inventory.supplier"
  | "inventory.project"
  | "inventory.stock-movement";

export type CustomFieldDefinition = {
  id: string;
  module: ManagedModuleId;
  entity: CustomFieldEntity;
  code: string;
  label: string;
  type: CustomFieldType;
  helpText?: string;
  required: boolean;
  active: boolean;
  searchable: boolean;
  filterable: boolean;
  exportable: boolean;
  sensitive: boolean;
  options?: string[];
  sortOrder: number;
};

export type ApprovalWorkflowTrigger =
  | "payroll.attendance-approval"
  | "payroll.adjustment-approval"
  | "payroll.payroll-finalization"
  | "payroll.rental-settlement-approval"
  | "payroll.payment-authorization"
  | "payroll.employee-onboarding-approval"
  | "payroll.employee-offboarding-approval"
  | "payroll.final-settlement-approval"
  | "inventory.stock-adjustment"
  | "inventory.movement-reversal"
  | "inventory.stock-issue"
  | "inventory.stock-receipt"
  | "inventory.import-confirmation";

export type ApprovalWorkflowCondition = {
  mode: "always" | "amount-threshold" | "quantity-threshold";
  operator: "gte" | "gt";
  value?: number;
  currency?: string;
};

export type ApprovalWorkflowStep = {
  id: string;
  label: string;
  approverRoleId: string;
  requireDifferentUser: boolean;
};

export type ApprovalWorkflowDefinition = {
  id: string;
  module: ManagedModuleId;
  name: string;
  description: string;
  trigger: ApprovalWorkflowTrigger;
  enabled: boolean;
  condition: ApprovalWorkflowCondition;
  steps: ApprovalWorkflowStep[];
  updatedAt: string;
};

export type BusinessApprovalRequestStatus = "Pending" | "Approved" | "Rejected" | "Executed" | "Execution failed" | "Cancelled";

export type BusinessApprovalDecision = {
  stepId: string;
  stepLabel: string;
  approverRoleId: string;
  requireDifferentUser: boolean;
  status: "Pending" | "Approved" | "Rejected";
  actorUserId?: string;
  actorName?: string;
  actedAt?: string;
  note?: string;
};

export type BusinessApprovalSnapshot = {
  kind: ApprovalWorkflowTrigger;
  sourceId: string;
  title: string;
  detail: string;
  amount?: number;
  quantity?: number;
  currency?: string;
  payload: Record<string, unknown>;
};

export type BusinessApprovalRequest = {
  id: string;
  module: ManagedModuleId;
  workflowId: string;
  workflowName: string;
  trigger: ApprovalWorkflowTrigger;
  status: BusinessApprovalRequestStatus;
  requestedByUserId: string;
  requestedByName: string;
  requestedByRoleId: string;
  requestedAt: string;
  currentStepIndex: number;
  decisions: BusinessApprovalDecision[];
  snapshot: BusinessApprovalSnapshot;
  approvedAt?: string;
  rejectedAt?: string;
  cancelledAt?: string;
  cancellationReason?: string;
  executedAt?: string;
  executionAttemptedAt?: string;
  executionError?: string;
};


export type BusinessDimensionValue = {
  id: string;
  code?: string;
  label: string;
  active: boolean;
};

export type BusinessDimensionDefinition = {
  id: string;
  kind: BusinessDimensionKind;
  label: string;
  pluralLabel: string;
  enabled: boolean;
  required: boolean;
  hierarchical: boolean;
  useForReporting: boolean;
  useForAccessScope: boolean;
  system: boolean;
  /** Config-managed values for dimensions without a dedicated master-data page. */
  values?: BusinessDimensionValue[];
};

export type ModuleAccessAssignment = {
  assignmentId?: string;
  revision?: number;
  permissionMode?: "inherit" | "custom";
  module: ManagedModuleId;
  roleId: string;
  /** Legacy primary scope kept for migration/backward compatibility with earlier prototype data. */
  scopeKind: AccessScopeKind;
  scopeLabel: string;
  scopeTargetId?: string;
  /** Additive access grants. Entire-company or wildcard grants dominate narrower grants. */
  scopes?: AccessScopeGrant[];
  /** Undefined means inherit the selected role template. When present, these are the user's exact permissions. */
  customPermissions?: string[];
};

export type CompanyUser = {
  id: string;
  membershipId?: string;
  revision?: number;
  isOwner?: boolean;
  isSelf?: boolean;
  canDelete?: boolean;
  name: string;
  /** Business-owned sign-in name. Unique inside the business tenant. */
  username?: string;
  email: string;
  phone?: string;
  jobTitle?: string;
  status: CompanyUserStatus;
  mfaEnabled: boolean;
  lastActive: string;
  invitedAt?: string;
  /** Prototype stores credential lifecycle only; raw passwords are never persisted. */
  credentialState?: CompanyCredentialState;
  passwordUpdatedAt?: string;
  assignments: ModuleAccessAssignment[];
  /** Company-level access for platform areas that do not use Payroll/Inventory scoped permission contracts. */
  platformAccess?: PlatformAccessAssignment[];
};

export type PermissionDefinition = {
  id: string;
  label: string;
  description: string;
  sensitive?: boolean;
};

export type PermissionGroup = {
  id: string;
  label: string;
  permissions: PermissionDefinition[];
};

export type RoleTemplate = {
  id: string;
  module: ManagedModuleId;
  label: string;
  description: string;
  permissions: string[];
  system: boolean;
};


export type PayrollRuleStatus = "Active" | "Inactive";
export type PayrollPayComponentDefinition = {
  id: string;
  code: string;
  name: string;
  category: "Earning" | "Deduction" | "Employer Cost";
  recurrence: "Recurring" | "Variable";
  calculation: "Fixed Amount" | "Formula" | "Manual Amount" | "Balance Recovery";
  wpsMap: "Basic Salary" | "Housing Allowance" | "Other Earnings" | "Deductions" | "Not mapped";
  status: PayrollRuleStatus;
  requiredBase: boolean;
  source: string;
  sourceBacked: boolean;
};

export type PayrollOvertimeRuleDefinition = {
  id: string;
  name: string;
  baseComponentId: string;
  divisor: number;
  multiplier: number;
  roundingMinutes: number;
  maxHoursPerPeriod: number | null;
  status: PayrollRuleStatus;
  source: string;
  sourceBacked: boolean;
};

export type PayrollAttendanceCodeDefinition = {
  id: string;
  code: string;
  label: string;
  meaning: "absence" | "paid-leave" | "sick" | "holiday" | "off" | "custom";
  active: boolean;
  paidDay: boolean;
  deductFromMonthlySalary: boolean;
  countsAsException: boolean;
  tone: "absent" | "leave" | "sick" | "holiday" | "off" | "neutral";
};

export type PayrollAttendanceRulePolicy = {
  standardHoursPerDay: number;
  weekendDays: string[];
  overtimeAfterHours: number;
  requireApprovedAttendanceForPayroll: boolean;
  statusCodes: PayrollAttendanceCodeDefinition[];
  weekendStatusCode: string;
  autoDeductMonthlyAbsence: boolean;
  monthlyAbsenceDivisor: number;
};

export type PayrollCalendarPolicy = {
  frequency: "monthly" | "weekly" | "biweekly" | "custom";
  scheduleMode: "day-of-month" | "relative-to-period-end";
  attendanceCutoffDay: number;
  reviewTargetDay: number;
  paymentTargetDay: number;
  attendanceCutoffOffsetDays: number;
  reviewOffsetDays: number;
  paymentOffsetDays: number;
  allowOffCycleRuns: boolean;
};

export type PayrollPaymentMethodDefinition = {
  id: string;
  label: string;
  kind: "bank" | "wps" | "cash" | "manual";
  active: boolean;
  requiresIban: boolean;
  exportEnabled: boolean;
};

export type PayrollPayBasis = "monthly" | "daily" | "hourly";

export type PayrollRuleProfileDefinition = {
  id: string;
  code: string;
  name: string;
  description: string;
  status: PayrollRuleStatus;
  version: number;
  effectiveFrom: string;
  effectiveTo?: string;
  payBasis: PayrollPayBasis;
  overtimePolicyId: string | null;
  scope: {
    kind: "company" | "dimension";
    dimensionId?: string;
    valueIds?: string[];
  };
  priority: number;
  sourceBacked: boolean;
};

export type PayrollSalaryTemplateLineDefinition = {
  componentId: string;
  defaultAmount: number | null;
};

export type PayrollSalaryTemplateDefinition = {
  id: string;
  code: string;
  name: string;
  description: string;
  status: PayrollRuleStatus;
  effectiveFrom: string;
  effectiveTo?: string;
  profileId: string;
  overtimePolicyId: string | null;
  lines: PayrollSalaryTemplateLineDefinition[];
  sourceBacked: boolean;
};

export type PayrollEmploymentContractKind = "Permanent" | "Fixed-term" | "Temporary" | "Internship";

export type PayrollEmploymentTypeDefinition = {
  id: string;
  code: string;
  name: string;
  description: string;
  status: PayrollRuleStatus;
  contractKind: PayrollEmploymentContractKind;
  defaultProbationDays: number;
  defaultNoticeDays: number;
  requireContractEndDate: boolean;
  payrollEligible: boolean;
  sourceBacked: boolean;
};

export type PayrollLifecycleChecklistStage = "Onboarding" | "Offboarding";
export type PayrollLifecycleChecklistCategory = "Identity" | "Employment" | "Payroll" | "Assets" | "Access" | "Other";

export type PayrollLifecycleChecklistDefinition = {
  id: string;
  stage: PayrollLifecycleChecklistStage;
  label: string;
  category: PayrollLifecycleChecklistCategory;
  required: boolean;
  active: boolean;
  sortOrder: number;
};

export type PayrollLifecycleConfiguration = {
  employmentTypes: PayrollEmploymentTypeDefinition[];
  checklistItems: PayrollLifecycleChecklistDefinition[];
  requireAllRequiredChecklistItems: boolean;
  requireFinalSettlementBeforeExit: boolean;
  probationReminderDays: number;
};

export type PayrollRulesConfiguration = {
  ruleProfiles: PayrollRuleProfileDefinition[];
  salaryTemplates: PayrollSalaryTemplateDefinition[];
  payComponents: PayrollPayComponentDefinition[];
  overtimePolicies: PayrollOvertimeRuleDefinition[];
  attendance: PayrollAttendanceRulePolicy;
  calendar: PayrollCalendarPolicy;
  paymentMethods: PayrollPaymentMethodDefinition[];
};

export type PayrollWorkforceMasters = {
  /** Reusable position catalog. Employee assignment starts consuming this in the employee-master lifecycle. */
  jobTitles: BusinessDimensionValue[];
  /** Reporting/classification catalog; intentionally separate from contractual employment types. */
  employeeCategories: BusinessDimensionValue[];
  /** Optional company grouping for payroll operations, reporting and future scoped rules. */
  employeeGroups: BusinessDimensionValue[];
};

export type PayrollConfiguration = {
  internalWorkforceEnabled: boolean;
  rentalWorkforceEnabled: boolean;
  bankExportEnabled: boolean;
  wpsEnabled: boolean;
  currency: string;
  timezone: string;
  payrollFrequency: "monthly" | "weekly" | "biweekly" | "custom";
  rules: PayrollRulesConfiguration;
  lifecycle: PayrollLifecycleConfiguration;
  organizationDimensions: BusinessDimensionDefinition[];
  workforceMasters: PayrollWorkforceMasters;
  customFields: CustomFieldDefinition[];
  approvalWorkflows: ApprovalWorkflowDefinition[];
  labels: {
    internalWorkspace: string;
    rentalWorkspace: string;
    employee: string;
    employeePlural: string;
    rentalWorker: string;
    rentalWorkerPlural: string;
    branch: string;
    branchPlural: string;
    department: string;
    departmentPlural: string;
    project: string;
    projectPlural: string;
    supplier: string;
    supplierPlural: string;
  };
};

export type InventoryReorderPolicy = {
  enabled: boolean;
  thresholdMode: "stock-record" | "item-master" | "higher-of-both";
  companyDefaultMinimum: number;
};

export type InventoryCostingPolicy = {
  operationalIssueCost: "latest-receipt" | "moving-weighted-average";
  requireUnitPriceOnReceipt: boolean;
  allowZeroCostOpeningStock: boolean;
  currency: string;
};

export type InventoryTrackingPolicy = {
  batchTrackingEnabled: boolean;
  serialTrackingEnabled: boolean;
  expiryTrackingEnabled: boolean;
  requireExpiryForBatch: boolean;
};

export type InventoryConfiguration = {
  /** Item and location masters can be enabled independently of optional business dimensions. */
  itemMasterEnabled: boolean;
  locationTrackingEnabled: boolean;
  locationRequired: boolean;
  /** Current contracting edition keeps project-scoped stock compatibility enabled while operations migrate to the generalized model. */
  projectDimensionEnabled: boolean;
  legacyProjectCompatibilityMode: boolean;
  dimensions: BusinessDimensionDefinition[];
  projectRequired: boolean;
  supplierRequired: boolean;
  negativeStockAllowed: boolean;
  requireRecipientOnIssue: boolean;
  requireReasonOnAdjustment: boolean;
  reorder: InventoryReorderPolicy;
  costing: InventoryCostingPolicy;
  tracking: InventoryTrackingPolicy;
  stockMatchingPolicy: "project-material-supplier-phone" | "project-material-supplier" | "sku-location";
  customFields: CustomFieldDefinition[];
  approvalWorkflows: ApprovalWorkflowDefinition[];
  labels: {
    inventory: string;
    item: string;
    itemPlural: string;
    location: string;
    locationPlural: string;
    material: string;
    materialPlural: string;
    project: string;
    projectPlural: string;
    supplier: string;
    supplierPlural: string;
    unit: string;
    unitPlural: string;
    storekeeper: string;
  };
};

export type BusinessConfiguration = {
  /** Legacy combined preset metadata retained for backward-compatible prototype data. */
  presetId: BusinessPresetId;
  presetLabel: string;
  /** Module presets are intentionally independent. */
  payrollPresetId: PayrollPresetId;
  payrollPresetLabel: string;
  inventoryPresetId: InventoryPresetId;
  inventoryPresetLabel: string;
  revision: number;
  payroll: PayrollConfiguration;
  inventory: InventoryConfiguration;
};
