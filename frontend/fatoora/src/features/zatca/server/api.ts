import { apiClient } from "../../../api/client";
import { createRequestId } from "../../../shared/utils/idempotency";
import { getDocumentApi, getDocumentsApi } from "../../documents/api";
import type { Document } from "../../documents/types";
import type { Phase2DocumentRecord, Phase2EGSSequence, Phase2IntegrationProfile, Phase2NotificationCenter, Phase2OperationsCenter, Phase2ProductionDocumentDetail, Phase2ProductionOnboardingReadiness, Phase2ProductionOperationsReadModel, Phase2ProductionSetupReadModel, Phase2ProductionSubmitReview, Phase2SubmissionAttempt, Phase2SubmissionReceiptResponse, Phase2OrchestrationStatusResponse, Phase2ReportingRecoveryResponse, Phase2IntegrationProfileWriteInput, Phase2ProductionCutoverReadiness, Phase2CutoverMutationResponse, Phase2IssuingBranchRecord, Phase2IssuingBranchWriteInput } from "./types";

function unwrapList<T>(payload: unknown): T[] {
  if (Array.isArray(payload)) return payload as T[];
  if (!payload || typeof payload !== "object") return [];
  const record = payload as Record<string, unknown>;
  if (Array.isArray(record.results)) return record.results as T[];
  if (Array.isArray(record.data)) return record.data as T[];
  return [];
}

export async function getPhase2DocumentsApi(): Promise<Document[]> {
  return getDocumentsApi({ workspace: "phase2" });
}

export async function getPhase2IntegrationProfilesApi(): Promise<Phase2IntegrationProfile[]> {
  const response = await apiClient.get("zatca/integration-profiles/");
  return unwrapList<Phase2IntegrationProfile>(response.data);
}

export async function getPhase2IntegrationProfileApi(profileId: string): Promise<Phase2IntegrationProfile> {
  const response = await apiClient.get(`zatca/integration-profiles/${encodeURIComponent(profileId)}/`);
  return response.data as Phase2IntegrationProfile;
}

export async function createPhase2ProductionProfileApi(input: Phase2IntegrationProfileWriteInput): Promise<Phase2IntegrationProfile> {
  const response = await apiClient.post("zatca/integration-profiles/", {
    ...input,
    environment: "production",
  });
  return response.data as Phase2IntegrationProfile;
}

export async function createPhase2SimulationProfileApi(input: Phase2IntegrationProfileWriteInput): Promise<Phase2IntegrationProfile> {
  const response = await apiClient.post("zatca/integration-profiles/", {
    ...input,
    environment: "simulation",
  });
  return response.data as Phase2IntegrationProfile;
}

export async function updatePhase2ProductionProfileApi(profileId: string, input: Partial<Phase2IntegrationProfileWriteInput>): Promise<Phase2IntegrationProfile> {
  const response = await apiClient.patch(`zatca/integration-profiles/${encodeURIComponent(profileId)}/`, input);
  return response.data as Phase2IntegrationProfile;
}

export async function deletePhase2ProductionProfileApi(profileId: string): Promise<void> {
  await apiClient.delete(`zatca/integration-profiles/${encodeURIComponent(profileId)}/`);
}

export async function getPhase2ProductionCutoverApi(profileId: string): Promise<Phase2ProductionCutoverReadiness> {
  const response = await apiClient.get(`zatca/integration-profiles/${encodeURIComponent(profileId)}/production-cutover/`);
  return response.data as Phase2ProductionCutoverReadiness;
}

export async function approvePhase2ProductionCutoverApi(profileId: string, confirmation: string, notes = ""): Promise<Phase2CutoverMutationResponse> {
  const response = await apiClient.post(`zatca/integration-profiles/${encodeURIComponent(profileId)}/approve-production-cutover/`, {
    confirmation,
    notes: notes.trim(),
  });
  return response.data as Phase2CutoverMutationResponse;
}

export async function revokePhase2ProductionCutoverApi(profileId: string, reason: string): Promise<Phase2CutoverMutationResponse> {
  const response = await apiClient.post(`zatca/integration-profiles/${encodeURIComponent(profileId)}/revoke-production-cutover/`, {
    reason: reason.trim(),
  });
  return response.data as Phase2CutoverMutationResponse;
}

export async function getPhase2EGSSequencesApi(): Promise<Phase2EGSSequence[]> {
  const response = await apiClient.get("zatca/egs-sequences/");
  return unwrapList<Phase2EGSSequence>(response.data);
}

function isNotFound(error: unknown): boolean {
  if (!error || typeof error !== "object") return false;
  const response = (error as { response?: { status?: number } }).response;
  return response?.status === 404;
}

export async function getPhase2DocumentRecordApi(documentId: string): Promise<Phase2DocumentRecord | null> {
  try {
    const response = await apiClient.get(`zatca/document-records/by-document/${encodeURIComponent(documentId)}/`);
    return response.data as Phase2DocumentRecord;
  } catch (error) {
    if (isNotFound(error)) return null;
    throw error;
  }
}

export async function getPhase2ProductionDocumentDetailApi(documentId: string): Promise<Phase2ProductionDocumentDetail> {
  const [document, record] = await Promise.all([
    getDocumentApi(documentId),
    getPhase2DocumentRecordApi(documentId),
  ]);
  if (document.workspace_area !== "phase2" && document.phase2_isolated !== true && !String(document.document_mode || "").startsWith("zatca_phase2")) {
    throw new Error("The requested document is not an isolated ZATCA Phase 2 document.");
  }
  return { document, record };
}


export type Phase2CorrectionKind = "credit_note" | "debit_note" | "corrected_invoice";
export type Phase2CorrectionDraftRequest = {
  reason: string;
  notes?: string;
  note_date?: string | null;
};

function unwrapDocument(payload: unknown): Document {
  if (payload && typeof payload === "object") {
    const row = payload as Record<string, unknown>;
    if (row.data && typeof row.data === "object") return row.data as Document;
  }
  return payload as Document;
}

export async function createPhase2CorrectionDraftApi(documentId: string, kind: Phase2CorrectionKind, request: Phase2CorrectionDraftRequest): Promise<Document> {
  const endpoint = kind === "credit_note"
    ? "create-credit-note"
    : kind === "debit_note"
      ? "create-debit-note"
      : "create-corrected-invoice";
  const response = await apiClient.post(`documents/${encodeURIComponent(documentId)}/${endpoint}/`, {
    reason: request.reason.trim(),
    notes: String(request.notes || "").trim(),
    ...(kind === "corrected_invoice" ? {} : { note_date: request.note_date || null }),
  }, { headers: { "Idempotency-Key": createRequestId(`phase2-${kind}`) } });
  const document = unwrapDocument(response.data);
  if (!document?.id) throw new Error("The correction service did not return the new Phase 2 draft.");
  if (document.workspace_area !== "phase2" && document.phase2_isolated !== true && !String(document.document_mode || "").startsWith("zatca_phase2")) {
    throw new Error("The correction service returned a document outside the isolated Phase 2 workspace.");
  }
  return document;
}

export async function getPhase2ProductionSubmitReviewApi(documentId: string, profileId: string): Promise<Phase2ProductionSubmitReview> {
  const response = await apiClient.get(`zatca/document-records/production-submit-review/${encodeURIComponent(documentId)}/`, { params: { profile_id: profileId } });
  return response.data as Phase2ProductionSubmitReview;
}

export async function submitPhase2ProductionDocumentApi(documentId: string, profileId: string, productionConfirmation = ""): Promise<Phase2SubmissionReceiptResponse> {
  const response = await apiClient.post(`zatca/document-records/submit-document/${encodeURIComponent(documentId)}/`, {
    profile_id: profileId,
    production_confirmation: productionConfirmation,
  });
  return response.data as Phase2SubmissionReceiptResponse;
}

export async function getPhase2OrchestrationStatusApi(runId: string): Promise<Phase2OrchestrationStatusResponse> {
  const response = await apiClient.get(`zatca/document-records/orchestration-run/${encodeURIComponent(runId)}/`);
  return response.data as Phase2OrchestrationStatusResponse;
}




export type Phase2LocalValidationReceipt = {
  success: boolean;
  status: string;
  message: string;
  data: { engine_job_id: string; record_id: string; state: string; created: boolean };
};

export async function validatePhase2DocumentApi(documentId: string, profileId: string): Promise<Phase2LocalValidationReceipt> {
  const response = await apiClient.post(`zatca/document-records/validate-document/${encodeURIComponent(documentId)}/`, { profile_id: profileId });
  return response.data as Phase2LocalValidationReceipt;
}

export async function getPhase2ProductionOnboardingReadinessApi(profileId: string): Promise<Phase2ProductionOnboardingReadiness> {
  const response = await apiClient.get(`zatca/integration-profiles/${encodeURIComponent(profileId)}/production-onboarding-readiness/`);
  const data: unknown = response.data;
  if (!data || typeof data !== "object" || Array.isArray(data)
    || ("steps" in data && data.steps !== undefined && (!Array.isArray(data.steps) || data.steps.some(step => !step || typeof step !== "object" || typeof step.key !== "string")))) {
    throw new Error("We couldn’t load your setup progress. Please try again.");
  }
  return response.data as Phase2ProductionOnboardingReadiness;
}

export async function getPhase2ProductionSetupApi(profile: Phase2IntegrationProfile): Promise<Phase2ProductionSetupReadModel> {
  const [freshProfile, readiness] = await Promise.all([
    getPhase2IntegrationProfileApi(profile.id),
    getPhase2ProductionOnboardingReadinessApi(profile.id),
  ]);
  if (!freshProfile || freshProfile.id !== profile.id || freshProfile.business !== profile.business || freshProfile.environment !== profile.environment) {
    throw new Error("The onboarding response does not belong to the selected business, environment and unit. Refresh to continue.");
  }
  return { profile: freshProfile, readiness };
}

export type Phase2ControlJobReceiptResponse = {
  success: boolean;
  status: string;
  message: string;
  data?: {
    engine_job_id?: string;
    submission_attempt_id?: string;
    profile_id?: string;
    record_id?: string;
    state?: string;
    created?: boolean;
    id?: string;
    action?: string;
  };
};

export type Phase2BeginOnboardingInput = {
  otp: string;
  branchName: string;
  locationAddress: string;
  businessCategory: string;
  memberTin?: string;
  invoiceType: "1000" | "0100" | "1100";
};

export async function beginPhase2ProductionOnboardingApi(profileId: string, input: Phase2BeginOnboardingInput): Promise<Phase2ControlJobReceiptResponse> {
  const response = await apiClient.post(`zatca/integration-profiles/${encodeURIComponent(profileId)}/begin-onboarding/`, {
    otp: input.otp,
    metadata: {
      branch_name: input.branchName.trim(),
      csr_location_address: input.locationAddress.trim(),
      csr_industry_business_category: input.businessCategory.trim(),
      csr_invoice_type: input.invoiceType,
      ...(input.memberTin?.trim() ? { csr_organization_unit_name: input.memberTin.trim() } : {}),
    },
  }, { headers: { "Idempotency-Key": createRequestId("phase2-production-onboarding") } });
  return response.data as Phase2ControlJobReceiptResponse;
}


export type Phase2ComplianceSampleScenario = {
  invoice_profile: "standard" | "simplified";
  invoice_kind: "invoice" | "debit_note" | "credit_note";
};

export type Phase2ComplianceSampleResponse = {
  success: boolean;
  created_or_reused?: boolean;
  scenario: Phase2ComplianceSampleScenario;
  snapshot_id: string;
  document: Document;
  runtime_owner?: string;
};

export async function preparePhase2ComplianceSampleApi(profileId: string, scenario: Phase2ComplianceSampleScenario): Promise<Phase2ComplianceSampleResponse> {
  const response = await apiClient.post(`zatca/integration-profiles/${encodeURIComponent(profileId)}/prepare-compliance-sample/`, scenario, {
    headers: { "Idempotency-Key": createRequestId(`phase2-compliance-sample-${scenario.invoice_profile}-${scenario.invoice_kind}`) },
  });
  const payload = response.data as Phase2ComplianceSampleResponse;
  if (!payload?.document?.id || payload.document.metadata?.zatca_compliance_sample !== true) {
    throw new Error("The compliance-sample service did not return an isolated ZATCA test document.");
  }
  return payload;
}

export async function runPhase2OnboardingComplianceCheckApi(documentId: string, profileId: string): Promise<Phase2ControlJobReceiptResponse> {
  const response = await apiClient.post(`zatca/document-records/compliance-check/${encodeURIComponent(documentId)}/`, { profile_id: profileId }, {
    headers: { "Idempotency-Key": createRequestId("phase2-onboarding-compliance-check") },
  });
  return response.data as Phase2ControlJobReceiptResponse;
}

export async function requestPhase2ProductionCsidApi(profileId: string): Promise<Phase2ControlJobReceiptResponse> {
  const response = await apiClient.post(`zatca/integration-profiles/${encodeURIComponent(profileId)}/request-production-csid/`, {}, {
    headers: { "Idempotency-Key": createRequestId("phase2-production-csid") },
  });
  return response.data as Phase2ControlJobReceiptResponse;
}

export type Phase2RenewCredentialInput = { otp: string };
export type Phase2RevokeCredentialInput = { reason: string; portalReference: string; confirmation: string };

export async function renewPhase2ProductionCredentialApi(profileId: string, input: Phase2RenewCredentialInput): Promise<Phase2ControlJobReceiptResponse> {
  const response = await apiClient.post(`zatca/integration-profiles/${encodeURIComponent(profileId)}/renew-credential/`, { otp: input.otp.trim() }, { headers: { "Idempotency-Key": createRequestId("phase2-production-credential-renewal") } });
  return response.data as Phase2ControlJobReceiptResponse;
}

export async function revokePhase2ProductionCredentialApi(profileId: string, input: Phase2RevokeCredentialInput): Promise<Phase2ControlJobReceiptResponse> {
  const response = await apiClient.post(`zatca/integration-profiles/${encodeURIComponent(profileId)}/revoke-credential/`, {
    reason: input.reason.trim(),
    portal_reference: input.portalReference.trim(),
    confirmation: input.confirmation.trim(),
  });
  return response.data as Phase2ControlJobReceiptResponse;
}

export async function getPhase2OperationsCenterApi(profileId: string): Promise<Phase2OperationsCenter> {
  const response = await apiClient.get(`zatca/integration-profiles/${encodeURIComponent(profileId)}/operations-center/`, { params: { window_days: 7, limit: 50 } });
  return response.data as Phase2OperationsCenter;
}

export async function getPhase2NotificationCenterApi(profileId: string): Promise<Phase2NotificationCenter> {
  const response = await apiClient.get(`zatca/integration-profiles/${encodeURIComponent(profileId)}/notification-center/`, { params: { window_days: 7, limit: 50 } });
  return response.data as Phase2NotificationCenter;
}

export async function getPhase2ProductionOperationsApi(profile: Phase2IntegrationProfile): Promise<Phase2ProductionOperationsReadModel> {
  const response = await apiClient.get("zatca/submission-operations/", { params: { profile_id: profile.id, page: 1, page_size: 50 } });
  return response.data as Phase2ProductionOperationsReadModel;
}

export async function acknowledgePhase2OperationalAlertApi(alertId: string, note = ""): Promise<{ alertId: string; acknowledged: boolean; idempotent?: boolean; engine?: string }> {
  const response = await apiClient.post(`zatca/submission-operations/alerts/${encodeURIComponent(alertId)}/acknowledge/`, { note: note.trim() });
  return response.data as { alertId: string; acknowledged: boolean; idempotent?: boolean; engine?: string };
}

export async function getPhase2IssuingBranchesApi(includeRetired = false): Promise<Phase2IssuingBranchRecord[]> {
  const response = await apiClient.get("zatca/issuing-branches/", { params: { include_retired: includeRetired } });
  return unwrapList<Phase2IssuingBranchRecord>(response.data);
}

export async function createPhase2IssuingBranchApi(input: Phase2IssuingBranchWriteInput): Promise<Phase2IssuingBranchRecord> {
  const response = await apiClient.post("zatca/issuing-branches/", input);
  return response.data as Phase2IssuingBranchRecord;
}

export async function updatePhase2IssuingBranchApi(branchId: string, input: Phase2IssuingBranchWriteInput & { revision: number }): Promise<Phase2IssuingBranchRecord> {
  const response = await apiClient.put(`zatca/issuing-branches/${encodeURIComponent(branchId)}/`, input);
  return response.data as Phase2IssuingBranchRecord;
}

export async function transitionPhase2IssuingBranchApi(branchId: string, action: "activate" | "deactivate" | "retire" | "set_default", revision: number): Promise<Phase2IssuingBranchRecord> {
  const response = await apiClient.post(`zatca/issuing-branches/${encodeURIComponent(branchId)}/lifecycle/`, { action, revision });
  return response.data as Phase2IssuingBranchRecord;
}

export async function getPhase2SubmissionAttemptApi(input: { attemptId?: string; documentId?: string }): Promise<Phase2SubmissionAttempt | null> {
  const attemptId = String(input.attemptId || "").trim();
  if (attemptId) {
    try {
      const response = await apiClient.get(`zatca/submission-attempts/${encodeURIComponent(attemptId)}/`);
      return response.data as Phase2SubmissionAttempt;
    } catch (error) {
      if (isNotFound(error)) return null;
      throw error;
    }
  }
  const documentId = String(input.documentId || "").trim();
  if (!documentId) return null;
  const response = await apiClient.get("zatca/submission-attempts/", { params: { document_id: documentId } });
  const rows = unwrapList<Phase2SubmissionAttempt>(response.data);
  return rows[0] ?? null;
}

export async function getPhase2ReportingRecoveryApi(documentId: string): Promise<Phase2ReportingRecoveryResponse> {
  const response = await apiClient.get(`documents/${encodeURIComponent(documentId)}/reporting-recovery/`);
  return response.data as Phase2ReportingRecoveryResponse;
}

export async function retryPhase2ReportingReviewedApi(documentId: string): Promise<Phase2ReportingRecoveryResponse> {
  const response = await apiClient.post(
    `documents/${encodeURIComponent(documentId)}/retry-reporting/`,
    {},
    { headers: { "Idempotency-Key": createRequestId("phase2-reviewed-reporting-retry") } },
  );
  return response.data as Phase2ReportingRecoveryResponse;
}

// Upgrade 104 — server-authoritative Phase 2 register, saved views and full-query export.
export type Phase2RegisterTab = "All" | "Drafts" | "Needs attention" | "Clearance" | "Reporting" | "Activity";
export type Phase2RegisterQuery = {
  tab: Phase2RegisterTab;
  search: string;
  profile: string;
  documentType: string;
  compliance: string;
  sort: string;
  direction: "asc" | "desc";
  page: number;
  pageSize: number;
};

export type Phase2RegisterOperationalStatus = "Draft" | "Ready for clearance" | "Cleared" | "Cleared with warning" | "Reported" | "Reported with warning" | "Rejected" | "Retry available" | "Reporting overdue" | "Reporting pending" | "Needs review" | "Pending";

export type Phase2RegisterRow = {
  id: string;
  displayId: string;
  type: string;
  profile: "Standard" | "Simplified";
  party: string;
  issueDate: string;
  dueDate: string;
  taxable: number;
  total: number;
  vat: number;
  paid: number;
  balance: number;
  documentStatus: "Draft" | "Finalized" | "Issued" | "Needs attention";
  submissionAction: "Clearance" | "Reporting";
  complianceStatus: "Cleared" | "Reported" | "Needs review" | "Pending";
  paymentStatus: "Unpaid" | "Partial" | "Paid" | "Overdue";
  accountingStatus: "Posted" | "Pending" | "Reversed";
  operationalStatus: Phase2RegisterOperationalStatus;
  branchId?: string;
  deviceId?: string;
};

export type Phase2RegisterActivityRow = {
  id: string;
  invoiceId: string;
  action: string;
  status: string;
  occurredAt: string;
  detail: string;
  tone: "success" | "warning" | "danger" | "neutral";
};

export type Phase2RegisterPage = {
  results: Array<Phase2RegisterRow | Phase2RegisterActivityRow>;
  total: number;
  page: number;
  pageSize: number;
  pages: number;
  counts: { all: number; drafts: number; needsAttention: number; clearance: number; reporting: number; activity: number; cleared: number; reported: number; readyForClearance: number; reportingPending: number; reportingOverdue: number };
  summary: { issuedValue: number; vat: number; outstanding: number; collected: number; overdue: number };
  engine: "rust-zatca-scale-upgrade104" | string;
  scope: { mode: "company" | "restricted"; summary: string };
  capabilities: { canExport: boolean; canSaveViews: boolean };
};

export type Phase2ServerSavedView = {
  id: string;
  resource: "e-invoicing" | "compliance-reports" | "submission-queue" | "submission-incidents" | "submission-alerts" | "action-center" | "audit-trail";
  name: string;
  state: Record<string, string | number | boolean>;
  createdAt: string;
  updatedAt: string;
};

function phase2RegisterParams(query: Phase2RegisterQuery) {
  return {
    tab: query.tab,
    search: query.search || undefined,
    profile: query.profile,
    document_type: query.documentType,
    compliance: query.compliance,
    sort: query.sort,
    direction: query.direction,
    page: query.page,
    page_size: query.pageSize,
  };
}

export async function getPhase2RegisterApi(query: Phase2RegisterQuery): Promise<Phase2RegisterPage> {
  const response = await apiClient.get("zatca/phase2-register/", { params: phase2RegisterParams(query) });
  return response.data as Phase2RegisterPage;
}

export async function exportPhase2RegisterApi(query: Phase2RegisterQuery): Promise<{ blob: Blob; filename: string }> {
  const response = await apiClient.get("zatca/phase2-register/export/", { params: phase2RegisterParams(query), responseType: "blob" });
  const disposition = String(response.headers["content-disposition"] || "");
  const match = disposition.match(/filename=(?:"([^"]+)"|([^;]+))/i);
  return { blob: response.data as Blob, filename: (match?.[1] || match?.[2] || "zatca-phase2-register.csv").trim() };
}

export async function getPhase2SavedViewsApi(resource: Phase2ServerSavedView["resource"]): Promise<Phase2ServerSavedView[]> {
  const response = await apiClient.get("zatca/saved-views/", { params: { resource } });
  return unwrapList<Phase2ServerSavedView>(response.data);
}

export async function createPhase2SavedViewApi(resource: Phase2ServerSavedView["resource"], name: string, state: Phase2ServerSavedView["state"]): Promise<Phase2ServerSavedView> {
  const response = await apiClient.post("zatca/saved-views/", { resource, name, state });
  return response.data as Phase2ServerSavedView;
}

export async function deletePhase2SavedViewApi(viewId: string): Promise<void> {
  await apiClient.delete(`zatca/saved-views/${encodeURIComponent(viewId)}/`);
}


// Upgrade 105 — server-authoritative compliance/evidence register and aggregate audit trail.
export type Phase2ComplianceQuery = {
  tab: "Register" | "Exceptions" | "Evidence";
  search: string;
  profile: string;
  documentType: string;
  outcome: string;
  branch: string;
  device: string;
  evidence: string;
  from?: string;
  to?: string;
  sort: string;
  direction: "asc" | "desc";
  page: number;
  pageSize: number;
};

export type Phase2ComplianceServerRow = {
  recordId: string;
  invoice: {
    id: string;
    displayId: string;
    type: string;
    profile: "Standard" | "Simplified";
    party: string;
    issueDate: string;
    currency: string;
    documentStatus: "Draft" | "Issued";
    submissionAction: "Clearance" | "Reporting";
    complianceStatus: "Cleared" | "Reported" | "Needs review" | "Pending";
    adjustmentEvidencePolicy: string;
  };
  operationalStatus: string;
  tone: "success" | "warning" | "danger" | "neutral";
  branchId: string;
  branchName: string;
  deviceId: string;
  deviceName: string;
  attempts: number;
  warningCodes: string[];
  reportingWindow: string;
  reportingState: string;
  signedTaxable: number;
  signedVat: number;
  signedTotal: number;
  businessEvidenceCount: number;
  technicalEvidenceCount: number;
  deliveryEvidenceCount: number;
  evidenceCount: number;
  evidenceState: "Complete" | "Recommended evidence missing" | "Evidence review" | "Draft";
  relationship: string;
  relatedCount: number;
};

export type Phase2ComplianceSummary = {
  documents: number;
  retainedDocuments: number;
  issuedDocuments: number;
  accepted: number;
  exceptions: number;
  warnings: number;
  reportingOverdue: number;
  evidenceComplete: number;
  taxable: number;
  vat: number;
  total: number;
};

export type Phase2CompliancePage = {
  results: Phase2ComplianceServerRow[];
  total: number;
  page: number;
  pageSize: number;
  pages: number;
  summary: Phase2ComplianceSummary;
  workspaceSummary: Phase2ComplianceSummary;
  filterOptions: { branches: string[]; devices: string[] };
  tabCounts: { register: number; exceptions: number; evidence: number };
  scope: { mode: "company" | "restricted"; summary: string };
  engine: "rust-zatca-compliance-upgrade105" | string;
  capabilities: { canExport: boolean; canExportEvidence: boolean; canSaveViews: boolean };
};

function phase2ComplianceParams(query: Phase2ComplianceQuery) {
  return {
    tab: query.tab,
    search: query.search || undefined,
    profile: query.profile,
    document_type: query.documentType,
    outcome: query.outcome,
    branch: query.branch,
    device: query.device,
    evidence: query.evidence,
    from: query.from || undefined,
    to: query.to || undefined,
    sort: query.sort,
    direction: query.direction,
    page: query.page,
    page_size: query.pageSize,
  };
}

function attachmentFilename(disposition: unknown, fallback: string) {
  const match = String(disposition || "").match(/filename=(?:"([^"]+)"|([^;]+))/i);
  return (match?.[1] || match?.[2] || fallback).trim();
}

export async function getPhase2ComplianceReportsApi(query: Phase2ComplianceQuery): Promise<Phase2CompliancePage> {
  const response = await apiClient.get("zatca/compliance-reports/", { params: phase2ComplianceParams(query) });
  return response.data as Phase2CompliancePage;
}

export async function exportPhase2ComplianceReportsApi(query: Phase2ComplianceQuery): Promise<{ blob: Blob; filename: string }> {
  const response = await apiClient.get("zatca/compliance-reports/export/", { params: phase2ComplianceParams(query), responseType: "blob" });
  return { blob: response.data as Blob, filename: attachmentFilename(response.headers["content-disposition"], "zatca-phase2-compliance-register.csv") };
}

export async function exportPhase2ComplianceEvidenceManifestApi(query: Phase2ComplianceQuery): Promise<{ blob: Blob; filename: string }> {
  const response = await apiClient.get("zatca/compliance-reports/evidence-manifest/", { params: phase2ComplianceParams(query), responseType: "blob" });
  return { blob: response.data as Blob, filename: attachmentFilename(response.headers["content-disposition"], "zatca-phase2-compliance-evidence-manifest.json") };
}

export type Phase2AuditQuery = {
  search: string;
  category: string;
  status: string;
  window: string;
  page: number;
  pageSize: number;
};

export type Phase2AuditServerRow = {
  id: string;
  occurredAt: string;
  actor: string;
  category: "Document" | "Validation" | "Submission" | "Delivery" | "Accounting" | "Relationship" | "Evidence" | "Device" | "Credential";
  action: string;
  detail: string;
  target: string;
  status: string;
  tone: "success" | "warning" | "danger" | "neutral";
  targetKind: "invoice" | "attempt" | "device";
  invoiceId?: string | null;
  submissionEventId?: string | null;
  deviceId?: string | null;
  recordId?: string | null;
  evidenceCount: number;
};

export type Phase2AuditPage = {
  results: Phase2AuditServerRow[];
  total: number;
  page: number;
  pageSize: number;
  pages: number;
  summary: { auditEvents: number; submissionCount: number; attentionCount: number; evidenceRecordCount: number };
  scope: { mode: "company" | "restricted"; summary: string };
  engine: "rust-zatca-audit-upgrade105" | string;
  capabilities: { canExport: boolean; canSaveViews: boolean };
};

function phase2AuditParams(query: Phase2AuditQuery) {
  return { search: query.search || undefined, category: query.category, status: query.status, window: query.window, page: query.page, page_size: query.pageSize };
}

export async function getPhase2AuditTrailApi(query: Phase2AuditQuery): Promise<Phase2AuditPage> {
  const response = await apiClient.get("zatca/audit-trail/", { params: phase2AuditParams(query) });
  return response.data as Phase2AuditPage;
}

export async function exportPhase2AuditTrailApi(query: Phase2AuditQuery): Promise<{ blob: Blob; filename: string }> {
  const response = await apiClient.get("zatca/audit-trail/export/", { params: phase2AuditParams(query), responseType: "blob" });
  return { blob: response.data as Blob, filename: attachmentFilename(response.headers["content-disposition"], "zatca-phase2-audit.csv") };
}

export async function downloadPhase2EvidencePackApi(recordId: string): Promise<{ blob: Blob; filename: string }> {
  const response = await apiClient.get(`zatca/document-records/${encodeURIComponent(recordId)}/download-evidence-pack/`, { responseType: "blob" });
  return { blob: response.data as Blob, filename: attachmentFilename(response.headers["content-disposition"], `zatca-evidence-${recordId}.zip`) };
}

// Upgrade 107 — server-authoritative POS/ERP/e-commerce/API client surface.
export type Phase2ExternalIntegrationServer = {
  id: string;
  name: string;
  kind: "POS" | "ERP" | "E-commerce" | "Custom API";
  status: "Active" | "Degraded" | "Paused" | "Draft" | "Revoked";
  sourceSystem: string;
  clientIdMasked: string;
  credentialFingerprint: string;
  authMode: "OAuth 2.0 client credentials" | "Signed API key";
  allowedBranchIds: string[];
  allowedEgsIds: string[];
  idempotencyRequired: true;
  webhookEnabled: boolean;
  webhookDestinationMasked?: string;
  lastInboundAt?: string;
  lastSuccessAt?: string;
  lastFailureAt?: string;
  createdAt: string;
  createdBy: string;
  rotationRequestedAt?: string;
  revision: number;
  autoSubmit: boolean;
};

export type Phase2ExternalIntegrationStateServer = {
  integrations: Phase2ExternalIntegrationServer[];
  deliveries: Array<{ id: string; integrationId: string; direction: "Inbound invoice" | "Outbound webhook"; reference: string; status: "Delivered" | "Retrying" | "Failed"; occurredAt: string; httpStatus?: number; attempts: number; idempotencyKeyMasked: string; detail: string }>;
  auditEvents: Array<{ id: string; integrationId: string; action: "Created" | "Updated" | "Paused" | "Resumed" | "Credential rotation requested" | "Revoked"; detail: string; occurredAt: string; actor: string }>;
  canManage: boolean;
  engine: "rust-zatca-external-integrations-upgrade107" | string;
};

export type Phase2ExternalIntegrationWriteInput = {
  businessId: string;
  name: string;
  kind: Phase2ExternalIntegrationServer["kind"];
  sourceSystem: string;
  authMode: Phase2ExternalIntegrationServer["authMode"];
  allowedBranchId: string;
  allowedEgsId?: string | null;
  webhookEnabled: boolean;
  webhookDestination?: string;
  autoSubmit: boolean;
  revision?: number;
};

export type Phase2IssuedIntegrationCredential = { clientId: string; clientSecret: string; webhookSecret?: string | null };

export async function getPhase2ExternalIntegrationsApi(): Promise<Phase2ExternalIntegrationStateServer> {
  const response = await apiClient.get("zatca/external-integrations/");
  return response.data as Phase2ExternalIntegrationStateServer;
}

export async function createPhase2ExternalIntegrationApi(input: Phase2ExternalIntegrationWriteInput): Promise<{ state?: Phase2ExternalIntegrationStateServer; issuedCredential: Phase2IssuedIntegrationCredential; oneTimeSecret: true }> {
  const response = await apiClient.post("zatca/external-integrations/", input);
  return response.data;
}

export async function updatePhase2ExternalIntegrationApi(integrationId: string, input: Phase2ExternalIntegrationWriteInput): Promise<{ state?: Phase2ExternalIntegrationStateServer; issuedWebhookSecret?: string | null }> {
  const response = await apiClient.put(`zatca/external-integrations/${encodeURIComponent(integrationId)}/`, input);
  return response.data;
}

export async function transitionPhase2ExternalIntegrationApi(integrationId: string, input: { businessId: string; action: "pause" | "resume" | "revoke"; revision: number }): Promise<Phase2ExternalIntegrationStateServer> {
  const response = await apiClient.post(`zatca/external-integrations/${encodeURIComponent(integrationId)}/lifecycle/`, input);
  return response.data;
}

export async function rotatePhase2ExternalIntegrationCredentialApi(integrationId: string, input: { businessId: string; revision: number }): Promise<{ clientSecret: string; credentialFingerprint: string; oneTimeSecret: true }> {
  const response = await apiClient.post(`zatca/external-integrations/${encodeURIComponent(integrationId)}/rotate-credential/`, input);
  return response.data;
}

// Upgrade 108 — permission-gated cross-tenant platform operations surface.
export type Phase2PlatformTenantServer = {
  businessId: string; businessName: string; vatIdentity: string; state: "Healthy" | "Attention" | "Critical" | "Onboarding";
  tone: "success" | "warning" | "danger" | "neutral"; readinessPercent: number; activeEgs: number; productionEgs: number;
  credentialsDue: number; queueDepth: number; reportingOverdue: number; rejectedDocuments: number; openIncidents: number;
  integrationHealth: "Healthy" | "Attention" | "Not configured"; lastZatcaSuccess: string; lastHealthCheckAt: string;
};
export type Phase2PlatformTraceServer = {
  id: string; businessId: string; businessName: string; correlationId: string; documentId: string; operation: string; endpoint: string;
  result: "Accepted" | "Warning" | "Rejected" | "Transport failure"; occurredAt: string; deviceId: string; code: string; httpStatus?: number | null; attempt: number;
};
export type Phase2PlatformSupportActionServer = {
  id: string; businessId: string; businessName: string;
  action: "Viewed tenant context" | "Opened correlation trace" | "Requested safe retry" | "Escalated incident" | "Recorded support note";
  target: string; reason: string; actor: string; occurredAt: string; ticketReference?: string | null; status: "Recorded" | "Requested" | "Escalated";
};
export type Phase2PlatformOperationsServer = {
  engine: string; authority: string; tenants: Phase2PlatformTenantServer[]; traces: Phase2PlatformTraceServer[]; supportActions: Phase2PlatformSupportActionServer[];
  totals: { tenantCount: number; criticalTenants: number; attentionTenants: number; queueDepth: number; reportingOverdue: number };
  pagination: { page: number; pageSize: number; totalCount: number };
  releaseReadiness: { baselineUpgrade: number; finalParity: boolean; liveCutoverStillRequired: boolean };
};

export async function getPhase2PlatformOperationsAccessApi(): Promise<{ allowed: boolean; permission: string; engine: string }> {
  const response = await apiClient.get("platform/operations/access/");
  return response.data;
}
export async function getPhase2PlatformOperationsApi(input: { q?: string; state?: string; page?: number; pageSize?: number; tenantId?: string; correlationId?: string } = {}): Promise<Phase2PlatformOperationsServer> {
  const response = await apiClient.get("platform/operations/overview/", { params: { q: input.q || undefined, state: input.state || undefined, page: input.page || 1, page_size: input.pageSize || 25, tenant_id: input.tenantId || undefined, correlation_id: input.correlationId || undefined } });
  return response.data as Phase2PlatformOperationsServer;
}
export async function createPhase2PlatformSupportActionApi(input: { businessId: string; action: Phase2PlatformSupportActionServer["action"]; target: string; reason: string; ticketReference?: string }): Promise<Phase2PlatformSupportActionServer> {
  const response = await apiClient.post("platform/operations/support-actions/", input);
  return response.data as Phase2PlatformSupportActionServer;
}
