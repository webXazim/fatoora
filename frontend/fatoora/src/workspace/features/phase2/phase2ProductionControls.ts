import type { Phase2AccountingRole } from "./types";

export type Phase2ComplianceAction =
  | "Finalize standard document"
  | "Issue simplified document"
  | "Retry technical submission"
  | "Create adjustment note"
  | "Manage submission queue"
  | "Manage invoicing units"
  | "Change Phase 2 policy"
  | "Export compliance evidence"
  | "Manage compliance evidence"
  | "Deliver customer document"
  | "Acknowledge operational alert";

export type Phase2NotificationPolicy = {
  inApp: boolean;
  email: boolean;
  clearanceRejection: boolean;
  reportingFailure: boolean;
  reportingDeadline: boolean;
  credentialRenewal: boolean;
  transportOutage: boolean;
  reportingReminderHours: number;
  credentialReminderDays: number;
  transportOutageMinutes: number;
  dailyDigest: boolean;
};

export type Phase2SensitiveActionPolicy = {
  requireMfa: boolean;
  requireReason: boolean;
  typedConfirmation: boolean;
  makerCheckerAccounting: boolean;
};

export type Phase2ProductionControlsState = {
  environment: "Production";
  environmentLocked: true;
  retentionYears: number;
  protectEvidenceFromDeletion: true;
  rolePolicy: Record<Phase2ComplianceAction, Phase2AccountingRole>;
  notifications: Phase2NotificationPolicy;
  sensitiveActions: Phase2SensitiveActionPolicy;
  updatedAt: string;
  updatedBy: string;
};

export const phase2ComplianceActions: Phase2ComplianceAction[] = [
  "Finalize standard document",
  "Issue simplified document",
  "Retry technical submission",
  "Create adjustment note",
  "Manage submission queue",
  "Manage invoicing units",
  "Change Phase 2 policy",
  "Export compliance evidence",
  "Manage compliance evidence",
  "Deliver customer document",
  "Acknowledge operational alert",
];

export const phase2CompliancePermission: Record<Phase2ComplianceAction, string> = {
  "Finalize standard document": "zatca.standard.issue",
  "Issue simplified document": "zatca.simplified.issue",
  "Retry technical submission": "zatca.submission.retry",
  "Create adjustment note": "zatca.adjustment.create",
  "Manage submission queue": "zatca.queue.manage",
  "Manage invoicing units": "zatca.units.manage",
  "Change Phase 2 policy": "zatca.policy.manage",
  "Export compliance evidence": "zatca.evidence.export",
  "Manage compliance evidence": "zatca.evidence.manage",
  "Deliver customer document": "zatca.delivery.manage",
  "Acknowledge operational alert": "zatca.alerts.acknowledge",
};

const roleRank: Record<Phase2AccountingRole, number> = {
  Accountant: 1,
  "Finance Manager": 2,
  "Workspace Owner": 3,
};

export function createPhase2ProductionControlsState(): Phase2ProductionControlsState {
  return {
    environment: "Production",
    environmentLocked: true,
    retentionYears: 6,
    protectEvidenceFromDeletion: true,
    rolePolicy: {
      "Finalize standard document": "Finance Manager",
      "Issue simplified document": "Finance Manager",
      "Retry technical submission": "Accountant",
      "Create adjustment note": "Finance Manager",
      "Manage submission queue": "Finance Manager",
      "Manage invoicing units": "Workspace Owner",
      "Change Phase 2 policy": "Workspace Owner",
      "Export compliance evidence": "Finance Manager",
      "Manage compliance evidence": "Finance Manager",
      "Deliver customer document": "Accountant",
      "Acknowledge operational alert": "Finance Manager",
    },
    notifications: {
      inApp: true,
      email: true,
      clearanceRejection: true,
      reportingFailure: true,
      reportingDeadline: true,
      credentialRenewal: true,
      transportOutage: true,
      reportingReminderHours: 6,
      credentialReminderDays: 30,
      transportOutageMinutes: 15,
      dailyDigest: false,
    },
    sensitiveActions: {
      requireMfa: true,
      requireReason: true,
      typedConfirmation: true,
      makerCheckerAccounting: true,
    },
    updatedAt: "Not changed",
    updatedBy: "System default",
  };
}

export function canPhase2ComplianceAction(
  role: Phase2AccountingRole,
  controls: Phase2ProductionControlsState,
  action: Phase2ComplianceAction,
  grantedPermissions?: string[],
) {
  const roleAllowed = roleRank[role] >= roleRank[controls.rolePolicy[action]];
  if (!roleAllowed) return false;
  return grantedPermissions ? grantedPermissions.includes(phase2CompliancePermission[action]) : true;
}

export function phase2RequiredRole(controls: Phase2ProductionControlsState, action: Phase2ComplianceAction) {
  return controls.rolePolicy[action];
}

export function updatePhase2ProductionControls(
  current: Phase2ProductionControlsState,
  patch: Partial<Omit<Phase2ProductionControlsState, "environment" | "environmentLocked" | "protectEvidenceFromDeletion">>,
  actor: string,
): Phase2ProductionControlsState {
  return {
    ...current,
    ...patch,
    environment: "Production",
    environmentLocked: true,
    protectEvidenceFromDeletion: true,
    updatedAt: "Just now",
    updatedBy: actor,
  };
}

export function updatePhase2RolePolicy(
  current: Phase2ProductionControlsState,
  action: Phase2ComplianceAction,
  role: Phase2AccountingRole,
  actor: string,
) {
  if (action === "Change Phase 2 policy") return current;
  return updatePhase2ProductionControls(current, { rolePolicy: { ...current.rolePolicy, [action]: role, "Change Phase 2 policy": "Workspace Owner" } }, actor);
}

export function updatePhase2NotificationPolicy(
  current: Phase2ProductionControlsState,
  patch: Partial<Phase2NotificationPolicy>,
  actor: string,
) {
  return updatePhase2ProductionControls(current, { notifications: { ...current.notifications, ...patch } }, actor);
}

export const PHASE2_PRODUCTION_CONTROLS_KEY = "crescentsphere.prototype.phase2ProductionControls.v1";

export function loadPhase2ProductionControlsState(): Phase2ProductionControlsState {
  const fallback = createPhase2ProductionControlsState();
  if (typeof window === "undefined") return fallback;
  try {
    const raw = window.localStorage.getItem(PHASE2_PRODUCTION_CONTROLS_KEY);
    if (!raw) return fallback;
    const parsed = JSON.parse(raw) as Partial<Phase2ProductionControlsState>;
    return {
      ...fallback,
      ...parsed,
      environment: "Production",
      environmentLocked: true,
      protectEvidenceFromDeletion: true,
      retentionYears: [6, 11, 15].includes(Number(parsed.retentionYears)) ? Number(parsed.retentionYears) : fallback.retentionYears,
      rolePolicy: { ...fallback.rolePolicy, ...(parsed.rolePolicy ?? {}), "Change Phase 2 policy": "Workspace Owner" },
      notifications: { ...fallback.notifications, ...(parsed.notifications ?? {}) },
      sensitiveActions: { ...fallback.sensitiveActions, ...(parsed.sensitiveActions ?? {}) },
    };
  } catch {
    return fallback;
  }
}

export function persistPhase2ProductionControlsState(state: Phase2ProductionControlsState) {
  if (typeof window === "undefined") return;
  window.localStorage.setItem(PHASE2_PRODUCTION_CONTROLS_KEY, JSON.stringify(state));
}
