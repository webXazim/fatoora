import type {
  ApprovalWorkflowTrigger,
  BusinessConfiguration,
  CustomFieldDefinition,
  CustomFieldEntity,
  CustomFieldValue,
  ManagedModuleId,
} from "./types";

export const payrollFieldEntities: Array<{ value: CustomFieldEntity; label: string }> = [
  { value: "payroll.employee", label: "Employee" },
  { value: "payroll.rental-worker", label: "Rental worker" },
  { value: "payroll.manpower-supplier", label: "Manpower supplier" },
  { value: "payroll.project", label: "Rental project" },
];

export const inventoryFieldEntities: Array<{ value: CustomFieldEntity; label: string }> = [
  { value: "inventory.item", label: "Item master" },
  { value: "inventory.location", label: "Inventory location" },
  { value: "inventory.supplier", label: "Supplier / vendor" },
  { value: "inventory.project", label: "Project / site" },
  { value: "inventory.stock-movement", label: "Stock movement" },
];

export const payrollWorkflowTriggers: Array<{ value: ApprovalWorkflowTrigger; label: string; description: string }> = [
  { value: "payroll.attendance-approval", label: "Attendance approval", description: "Before monthly attendance/timesheets become approved or locked." },
  { value: "payroll.adjustment-approval", label: "Payroll adjustment approval", description: "Before an employee adjustment can enter payable payroll." },
  { value: "payroll.payroll-finalization", label: "Payroll finalization", description: "Before a calculated payroll period becomes final." },
  { value: "payroll.rental-settlement-approval", label: "Rental settlement approval", description: "Before a supplier settlement is approved for payment." },
  { value: "payroll.payment-authorization", label: "Payment authorization", description: "Before a salary or supplier payment batch is authorized." },
  { value: "payroll.employee-onboarding-approval", label: "Employee onboarding approval", description: "Before a new internal employee can complete onboarding and become payroll-eligible." },
  { value: "payroll.employee-offboarding-approval", label: "Employee offboarding approval", description: "Before a controlled employee exit can progress to final settlement and completion." },
  { value: "payroll.final-settlement-approval", label: "Final settlement authorization", description: "Before the captured exit settlement can be finalized and the employee exit completed." },
];

export const inventoryWorkflowTriggers: Array<{ value: ApprovalWorkflowTrigger; label: string; description: string }> = [
  { value: "inventory.stock-adjustment", label: "Stock adjustment", description: "Before a controlled quantity correction is finalized." },
  { value: "inventory.movement-reversal", label: "Movement reversal", description: "Before an eligible stock movement is reversed." },
  { value: "inventory.stock-issue", label: "Stock issue", description: "Before stock leaves an inventory location." },
  { value: "inventory.stock-receipt", label: "Stock receipt", description: "Before a receipt is committed to stock." },
  { value: "inventory.import-confirmation", label: "Import confirmation", description: "Before validated workbook rows are posted into stock." },
];

export function fieldEntitiesFor(module: ManagedModuleId) {
  return module === "payroll" ? payrollFieldEntities : inventoryFieldEntities;
}

export function workflowTriggersFor(module: ManagedModuleId) {
  return module === "payroll" ? payrollWorkflowTriggers : inventoryWorkflowTriggers;
}

export function customFieldsFor(configuration: BusinessConfiguration, module: ManagedModuleId) {
  return module === "payroll" ? configuration.payroll.customFields : configuration.inventory.customFields;
}

export function workflowsFor(configuration: BusinessConfiguration, module: ManagedModuleId) {
  return module === "payroll" ? configuration.payroll.approvalWorkflows : configuration.inventory.approvalWorkflows;
}

export function activeCustomFields(configuration: BusinessConfiguration, entity: CustomFieldEntity) {
  const module: ManagedModuleId = entity.startsWith("payroll.") ? "payroll" : "inventory";
  return customFieldsFor(configuration, module)
    .filter((field) => field.entity === entity && field.active)
    .sort((a, b) => a.sortOrder - b.sortOrder || a.label.localeCompare(b.label));
}

export function customFieldDisplayValue(field: CustomFieldDefinition, value: CustomFieldValue | undefined) {
  if (value == null || value === "" || (Array.isArray(value) && value.length === 0)) return "Not supplied";
  if (field.type === "boolean") return value === true || value === "true" ? "Yes" : "No";
  if (Array.isArray(value)) return value.join(", ");
  return String(value);
}

export function slugFieldCode(value: string) {
  return value.trim().toLocaleLowerCase().replace(/[^a-z0-9]+/g, "_").replace(/^_+|_+$/g, "").slice(0, 48);
}
