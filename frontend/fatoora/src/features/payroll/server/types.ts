export type PayrollServerScope = {
  scope_kind: string;
  scope_target_id: string;
  scope_label?: string;
};

export type PayrollServerAccess = {
  business: { business_id: string; slug: string; name: string; role: string };
  module: "payroll" | string;
  membership_id?: string | null;
  role_id: string;
  permission_mode: string;
  permissions: string[];
  scopes: PayrollServerScope[];
  broad_scope: boolean;
};

export type PayrollRuntimeBlockerView = {
  code: string;
  message: string;
};

export type PayrollRuntimeStatusView = {
  module: "payroll" | string;
  business_id: string;
  cutover_state: string;
  production_ready: boolean;
  final_authority_promoted: boolean;
  runtime_promotion_gate_required: boolean;
  read_queries_enabled: boolean;
  mutations_enabled: boolean;
  internal_domain_authoritative: boolean;
  rental_domain_authoritative: boolean;
  management_domain_authoritative: boolean;
  frontend_server_cutover_authoritative: boolean;
  frontend_state: string;
  blockers: PayrollRuntimeBlockerView[];
};

export type PayrollReportColumn = {
  key: string;
  label: string;
  kind: "text" | "number" | "money" | "date" | "status" | "id" | string;
};

export type PayrollReportView = {
  schemaVersion: string;
  workspace: "internal" | "rental" | string;
  reportId: string;
  title: string;
  sourceAuthority: string;
  periodId: string | null;
  periodLabel: string | null;
  generatedAt: string;
  columns: PayrollReportColumn[];
  rows: Array<Record<string, unknown>>;
  totals: Record<string, unknown>;
  sourceHash: string;
};

export type PayrollManagementCostRow = {
  periodId: string;
  periodLabel: string;
  startDate: string;
  endDate: string;
  internalStatus: string;
  internalEmployees: number;
  internalGross: number;
  internalDeductions: number;
  internalEmployerCost: number;
  internalSnapshotHash: string;
  rentalStatus: string;
  rentalSettlements: number;
  rentalWorkers: number;
  rentalGross: number;
  rentalDeductions: number;
  rentalNet: number;
  rentalSnapshotHash: string;
  comparable: boolean;
  combinedControlledCost: number | null;
};

export type PayrollManagementCostView = {
  schemaVersion: string;
  sourceAuthority: string;
  generatedAt: string;
  rows: PayrollManagementCostRow[];
  sourceHash: string;
};

export type PayrollAuditEntry = {
  id: string;
  requestId: string;
  commandName: string;
  aggregateType: string;
  aggregateId: string;
  expectedRevision: string;
  requestHash: string;
  status: string;
  actorId: number;
  committedAt: string;
  auditAction: string;
  targetType: string;
  targetId: string;
  payload: Record<string, unknown>;
};

export type PayrollAuditPage = {
  results: PayrollAuditEntry[];
  count: number;
  page: number;
  pageSize: number;
  totalPages: number;
};

export type PayrollEmployeeOverviewMetrics = {
  activeEmployees: number;
  branches: number;
  departments: number;
  salaryConfigured: number;
  wpsReady: number;
  knownMonthlyBasic: number;
};

export type PayrollRentalOverviewProject = {
  id: string;
  code: string;
  name: string;
  status: string;
  client: string;
  location: string;
  rentalWorkers: number;
  suppliers: number;
  hours: number;
  grossCost: number;
  netCost: number;
  source: string;
  revision: string;
};

export type PayrollRentalOverviewMetrics = {
  assignedWorkers: number;
  activeProjects: number;
  activeSuppliers: number;
  sourceTimesheetRows: number;
  currentNetCost: number;
  projects: PayrollRentalOverviewProject[];
};

export type PayrollOverviewView = {
  schemaVersion: string;
  workspace: "internal" | "rental" | "management" | string;
  periodLabel: string;
  internal: PayrollEmployeeOverviewMetrics | null;
  rental: PayrollRentalOverviewMetrics | null;
  generatedAt: string;
};

export type PayrollApprovalPolicy = {
  id: string;
  name: string;
  trigger: string;
  description: string;
  steps: number;
};

export type PayrollApprovalException = {
  id: string;
  workspace: "internal" | "rental" | string;
  route: string;
  period: string;
  type: string;
  severity: "Critical" | "Review" | string;
  title: string;
  detail: string;
};

export type PayrollApprovalCenterContext = {
  schemaVersion: string;
  policies: PayrollApprovalPolicy[];
  exceptions: PayrollApprovalException[];
  criticalCount: number;
  reviewCount: number;
  generatedAt: string;
};


export type PayrollEmployeeServerView = {
  id: string;
  employeeId: string;
  name: string;
  position: string;
  department: string;
  departmentId: string | null;
  branchId: string;
  branch: string;
  status: string;
  paymentMethod: string;
  paymentMethodId: string | null;
  wpsStatus: string;
  basicSalary: number | null;
  joiningDate: string | null;
  nationalId: string | null;
  nationality: string | null;
  dateOfBirth: string | null;
  gender: string;
  phone: string | null;
  personalEmail: string | null;
  workEmail: string | null;
  address: string | null;
  bankName: string | null;
  bankAccountNumber: string | null;
  iban: string | null;
  jobTitleId: string | null;
  employeeCategoryId: string | null;
  employeeGroupId: string | null;
  managerEmployeeId: string | null;
  workSchedule: string | null;
  payrollEligible: boolean;
  organizationDimensions: Record<string, string>;
  customFields: Record<string, unknown>;
  employmentTypeId: string | null;
  employmentStatus: string;
  contractKind: string | null;
  contractStartDate: string | null;
  contractEndDate: string | null;
  probationEndDate: string | null;
  noticeEndDate: string | null;
  exitDate: string | null;
  organizationHistory: Array<{
    id: string;
    branchId: string;
    branch: string;
    department: string;
    position: string;
    effective: string;
    reason: string | null;
    dimensionValues: Record<string, string>;
    dimensionLabels: Record<string, string>;
  }>;
  masterHistory: Array<{ id: string; area: string; action: string; actor: string; at: string; note: string }>;
  revision: string;
};

export type PayrollEmployeePage = {
  results: PayrollEmployeeServerView[];
  count: number;
  page: number;
  page_size: number;
  total_pages: number;
};

export type PayrollEmployeeContextMaster = {
  id: string;
  code: string;
  name: string;
  location?: string;
  status: "Active" | "Inactive";
};

export type PayrollEmployeeMasterContext = {
  labels: Record<string, string>;
  organizationDimensions: Array<{
    id: string;
    kind: string;
    label: string;
    pluralLabel?: string;
    enabled: boolean;
    required: boolean;
    useForReporting?: boolean;
    values?: Array<{ id: string; code?: string; label: string; active: boolean }>;
  }>;
  workforceMasters: {
    jobTitles?: Array<{ id: string; code?: string; label: string; active: boolean }>;
    employeeCategories?: Array<{ id: string; code?: string; label: string; active: boolean }>;
    employeeGroups?: Array<{ id: string; code?: string; label: string; active: boolean }>;
  };
  paymentMethods: Array<{ id: string; label: string; kind: string; active: boolean; requiresIban?: boolean }>;
  employmentTypes: Array<{ id: string; code?: string; name: string; status: string; contractKind?: string; defaultProbationDays?: number; defaultNoticeDays?: number; requireContractEndDate?: boolean; payrollEligible?: boolean }>;
  lifecyclePolicy: { requireAllRequiredChecklistItems?: boolean; requireFinalSettlementBeforeExit?: boolean; checklistItems?: Array<Record<string, unknown>>; [key: string]: unknown };
  currency: string;
  customFields: Array<Record<string, unknown>>;
  branches: PayrollEmployeeContextMaster[];
  departments: PayrollEmployeeContextMaster[];
  configurationRevision: number;
  currentPeriod: null | { id: string; stableId: string; label: string; startDate: string; endDate: string; status: string };
};

export type PayrollEmployeePayrollHistory = {
  periodId: string;
  period: string;
  startDate: string;
  endDate: string;
  payrollStatus: string;
  gross: number;
  advanceRecovery: number;
  attendanceDeduction: number;
  employeeStatutory: number;
  otherDeductions: number;
  net: number;
  paymentStatus: string | null;
  paymentReference: string | null;
  paidAt: string | null;
  snapshotHash: string;
};

export type PayrollOrganizationMaster = {
  id: string;
  kind: "branch" | "department";
  code: string;
  name: string;
  location: string | null;
  status: "Active" | "Inactive";
  employeeCount: number;
  counterpartCount: number;
  revision: string;
  history: Array<{ id: string; action: string; note: string; actor: string; at: string; revision: string }>;
};

export type PayrollOrganizationMasterInput = {
  code: string;
  name: string;
  location?: string;
  status: "Active" | "Inactive";
};

export type PayrollEmployeeSalaryStructure = {
  id: string;
  employeeId: string;
  effective: string;
  source: string;
  profileId: string | null;
  profileName: string | null;
  profileVersion: number | null;
  payBasis: string | null;
  salaryTemplateId: string | null;
  salaryTemplateName: string | null;
  otPolicyId: string | null;
  otPolicy: string;
  components: Array<{ componentId: string; name: string; type: string; amount: number }>;
  currency: string;
  structureRevision: number;
  employeeRevision: string;
  configurationRevision: number;
  snapshotHash: string;
};

export type PayrollEmployeeStatutoryAssessment = {
  employeeId: string;
  employeeCode: string;
  employeeName: string;
  calculation: {
    assignmentId: string | null;
    schemeId: string | null;
    schemeName: string;
    eligible: boolean | null;
    wageBasis?: "Salary components" | "Fixed amount" | null;
    contributoryWage: number;
    employeeContribution: number;
    employerContribution: number;
    status: string;
    effectiveFrom?: string | null;
    note: string;
    calculationHash: string;
  };
};

export type PayrollEmployeeAttendance = {
  period: { id: string; label: string; startDate: string; endDate: string; status: string };
  attendanceStatus: string;
  attendanceRevision: string;
  attendancePolicy: Record<string, unknown>;
  calendar: Array<{ day: number; dateIso: string; weekday: string; weekend: boolean }>;
  results: Array<{
    id: string;
    employeeId: string;
    name: string;
    attendance: Record<string, string>;
    days: Array<{ id: string; date: string; day: number; value: string; valueKind: string; attendanceCode: string | null; attendanceCodeSnapshot: Record<string, unknown>; source: string; revision: string }>;
  }>;
};

export type PayrollEmployeeLeavePolicy = { id: string; code: string; name: string; payrollTreatment: string; status: string };
export type PayrollEmployeeLeaveBalancePage = { results: Array<{ employeeId: string; employeeCode: string; employeeName: string; balances: Array<{ employeeId: string; policyId: string; year: number; entitlement: number; openingAndAdjustments: number; accrued: number; approvedUsed: number; pending: number; remaining: number; available: number }> }>; count: number };
export type PayrollEmployeeLeaveRequestPage = { results: Array<{ id: string; employeeId: string; policyId: string; fromDate: string; toDate: string; days: number; status: string; reason: string; note: string; createdAt: string }>; count: number };
export type PayrollEmployeePolicyPage = { results: PayrollEmployeeLeavePolicy[]; count: number };

export type PayrollEmployeeAdjustment = {
  id: string; employeeId: string; periodId: string; period: string; date: string; type: string; kind: string; amount: number; currency: string; status: string; reason: string; reference: string; fundingStatus: string; recoveryPlan: string; installmentAmount: number; revision: string;
};
export type PayrollEmployeeAdvanceBalancePage = { results: Array<{ issueId: string; employeeId: string; liabilityType: string; reference: string; approvedAmount: number; issued: number; recovered: number; pending: number; balance: number; availableToSchedule: number; fundingStatus: string; recoveryPlan: string; installmentAmount: number; recoveryStart: string }>; count: number };

export type PayrollEmployeeDocument = {
  id: string; recordKind: string; number: string; documentType: string; title: string; periodId: string; period: string; status: string; source: string; entityKind: string; entityId: string | null; entity: string; generatedAt: string; issueDate: string; sourceNote: string; note: string; contentHash: string; payload?: Record<string, unknown>;
};
export type PayrollEmployeeDocumentList = { items: PayrollEmployeeDocument[]; total: number; page: number; pageSize: number; totalPages?: number; counts?: { salarySlip:number; salaryCertificate:number; payrollSummary:number; paymentReceipt:number } };
export type PayrollEmployeeComplianceDocument = { id: string; requirementId: string; requirementLabel: string; status: string; expiryDate: string; attachmentName: string; verifiedAt: string | null; revision: string };
export type PayrollEmployeeCompliancePage = { results: PayrollEmployeeComplianceDocument[]; count: number };
export type PayrollEmployeeComplianceReadiness = { ready: boolean; issues: string[]; required: number; records: number };

export type PayrollEmployeeEmploymentEvent = { id: string; status: string; effective: string; reason: string; actor: string; at: string };
export type PayrollLifecycleChecklistItem = { id: string; templateId?: string; label: string; category?: string; required: boolean; completed: boolean; completedAt?: string | null; completedByUserId?: number | null };
export type PayrollLifecycleHistoryItem = { id: string; action: string; actor: string; at: string; note: string };
export type PayrollFinalSettlementView = {
  status: "Draft" | "Review" | "Approved" | "Paid" | string;
  lines?: Array<{ id: string; label: string; kind: "Earning" | "Deduction"; amount: string | number; source?: string; sourceReference?: unknown; systemControlled?: boolean }>;
  note?: string; earnings?: string | number; deductions?: string | number; net?: string | number; currency?: string; fingerprint?: string; approvedFingerprint?: string; snapshotId?: string;
  warnings?: string[]; controlledSourceManifest?: Record<string, unknown>; approvalRequestId?: string | null; submittedAt?: string | null; approvedAt?: string | null; paidAt?: string | null;
  paymentEvidenceId?: string; paymentMethod?: string; paymentReference?: string; paymentNote?: string; paidByUserId?: number;
};
export type PayrollEmployeeLifecycleCase = {
  id: string; employeeId: string; kind: "Onboarding" | "Offboarding" | string; status: "Draft" | "Review" | "Approved" | "Completed" | "Cancelled" | string;
  effectiveDate: string; reason: string; checklist: PayrollLifecycleChecklistItem[]; finalSettlement?: PayrollFinalSettlementView | null; noticeStartDate?: string | null; attendanceCutoffDate?: string | null;
  priorEmploymentStatus?: string | null; priorEmployeeStatus?: string | null; createdAt: string; updatedAt: string; history: PayrollLifecycleHistoryItem[]; revision: string;
};
export type PayrollLifecycleCaseSummary = { id:string; kind:string; status:string; effectiveDate:string; revision:string };
export type PayrollLifecycleEmployeeView = { id:string; employeeId:string; name:string; position:string; branch:string; department:string; status:string; employmentStatus:string; employmentTypeId:string; contractKind:string; contractStartDate:string|null; contractEndDate:string|null; probationEndDate:string|null; exitDate:string|null; joiningDate:string|null; revision:string; activeCase:PayrollLifecycleCaseSummary|null };
export type PayrollLifecycleRegisterView = { results: PayrollLifecycleEmployeeView[]; count:number; page:number; pageSize:number; totalPages:number; preboarding: number; probation: number; suspended: number; notice: number; openCases: number };

export type PayrollSalarySetupComponent = {
  id:string; code:string; name:string; category:"Earning"|"Deduction"|"Employer Cost"; recurrence:"Recurring"|"Variable";
  calculation:string; wpsMap:string; status:"Active"|"Inactive"; requiredBase:boolean; source:string; sourceBacked:boolean;
};
export type PayrollSalarySetupOvertimePolicy = {
  id:string; name:string; baseComponentId:string; baseComponent?:string; divisor:number; multiplier:number; roundingMinutes:number;
  maxHoursPerPeriod:number|null; status:"Active"|"Inactive"; source:string; sourceBacked:boolean;
};
export type PayrollSalarySetupRuleProfile = {
  id:string; code:string; name:string; description:string; status:"Active"|"Inactive"; version:number; effectiveFrom:string; effectiveTo?:string;
  payBasis:"monthly"|"daily"|"hourly"; overtimePolicyId:string|null; scope:{kind:"company"|"dimension";dimensionId?:string;valueIds?:string[]}; priority:number; sourceBacked:boolean;
};
export type PayrollSalarySetupTemplate = {
  id:string; code:string; name:string; description:string; status:"Active"|"Inactive"; effectiveFrom:string; effectiveTo?:string; profileId:string;
  overtimePolicyId:string|null; lines:Array<{componentId:string;defaultAmount:number|null}>; sourceBacked:boolean;
};
export type PayrollSalarySetupContext = {
  schemaVersion:string; currency:string; configurationRevision:number; payComponents:PayrollSalarySetupComponent[];
  overtimePolicies:PayrollSalarySetupOvertimePolicy[]; ruleProfiles:PayrollSalarySetupRuleProfile[]; salaryTemplates:PayrollSalarySetupTemplate[];
};
export type PayrollSalarySetupEmployee = {
  employeeId:string; employeeCode:string; name:string; position:string; department:string; branch:string; status:string; employeeRevision:string;
  currentStructure:PayrollEmployeeSalaryStructure|null;
};
export type PayrollSalarySetupRegister = {
  results:PayrollSalarySetupEmployee[]; count:number; page:number; pageSize:number; totalPages:number; configuredCount:number; needsSetupCount:number; effectiveOn:string;
};

export type PayrollStatutoryContributionServer = {id:string;label:string;side:"Employee"|"Employer";ratePercent:number};
export type PayrollStatutorySchemeServer = {
  id:string;code:string;name:string;description:string;effectiveFrom:string;effectiveTo?:string|null;status:"Active"|"Inactive";
  contributions:PayrollStatutoryContributionServer[];source:string;updatedAt:string;schemeRevision:number;revision:string;snapshotHash:string;
};
export type PayrollStatutoryAssignmentServer = {
  id:string;employeeId:string;schemeId:string|null;eligible:boolean;effectiveFrom:string;effectiveTo?:string|null;status:"Active"|"Inactive";
  wageBasis:"Salary components"|"Fixed amount";componentIds:string[];fixedWage:number;exceptionReason:string;actor:string;updatedAt:string;
  assignmentRevision:number;revision:string;configurationRevision:number;snapshotHash:string;
};
export type PayrollStatutoryAssessmentPage = {results:PayrollEmployeeStatutoryAssessment[];count:number;page:number;pageSize:number;totalPages:number};
export type PayrollStatutoryAssessmentSummary = {
  totalActive:number;configured:number;notApplicable:number;needsSetup:number;schemeInactive:number;employeeContribution:number;employerContribution:number;boundary:string;
};
