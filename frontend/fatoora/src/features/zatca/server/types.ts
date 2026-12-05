import type { Document, ZatcaBusinessLifecycle, ZatcaEvidenceSecurity } from "../../documents/types";
import type { Phase2AccountingPrototypeData } from "../../../workspace/features/phase2/types";
import type { Phase2DevicePrototypeData } from "../../../workspace/features/phase2/phase2DeviceLifecycle";
import type { Phase2IssuingStructureData } from "../../../workspace/features/phase2/phase2IssuingStructure";

export type Phase2ReadinessSummary = Record<string, unknown> & {
  ready?: boolean;
  is_ready?: boolean;
  status?: string;
  blocking_reasons?: unknown[];
  warnings?: unknown[];
};

export type Phase2IntegrationProfile = {
  id: string;
  name?: string;
  business?: string;
  display_name?: string;
  environment?: string;
  transport_mode?: string;
  onboarding_status?: string;
  solution_name?: string;
  device_id?: string;
  branch_name?: string;
  issuing_branch?: string | null;
  business_vat_number?: string;
  business_commercial_registration_number?: string;
  business_legal_name?: string;
  csid_reference_masked?: string;
  secret_reference_masked?: string;
  production_csid_reference_masked?: string;
  production_secret_reference_masked?: string;
  production_certificate_reference_masked?: string;
  certificate_reference_masked?: string;
  private_key_reference_masked?: string;
  private_key_password_reference_masked?: string;
  csr_reference_masked?: string;
  certificate_serial_number?: string;
  certificate_issued_at?: string | null;
  certificate_expires_at?: string | null;
  production_credential_status?: "not_issued" | "active" | "renewal_due" | "expired" | "revocation_pending" | "revoked";
  credential_generation?: number;
  credential_rotated_at?: string | null;
  credential_revoked_at?: string | null;
  replaces_profile?: string | null;
  phase2_enabled?: boolean;
  is_active?: boolean;
  metadata?: Record<string, unknown>;
  last_error?: string;
  onboarded_at?: string | null;
  created_at?: string;
  updated_at?: string;
  readiness_summary?: Phase2ReadinessSummary;
};


export type Phase2EGSSequence = {
  id: string;
  business?: string;
  profile: string;
  latest_invoice_counter_value?: number;
  latest_record?: string | null;
  latest_generated_at?: string | null;
  is_active?: boolean;
  created_at?: string;
  updated_at?: string;
};

export type Phase2ProductionIssuingReadModel = {
  profiles: Phase2IntegrationProfile[];
  sequences: Phase2EGSSequence[];
};

export type Phase2ProductionReadModel = {
  documents: Document[];
  profiles: Phase2IntegrationProfile[];
  accountingData: Phase2AccountingPrototypeData;
  deviceData: Phase2DevicePrototypeData;
  issuingStructure: Phase2IssuingStructureData;
};

export type Phase2DocumentRecord = {
  id: string;
  business?: string | null;
  document: string;
  integration_profile?: string | null;
  invoice_kind?: string;
  invoice_profile?: string;
  phase_level?: string;
  compliance_status?: string;
  validation_errors?: Record<string, unknown> | unknown[];
  sdk_validation_status?: string;
  sdk_validation_message?: string;
  sdk_validated_at?: string | null;
  last_compliance_message?: string;
  validated_at?: string | null;
  phase2_synced_at?: string | null;
  last_submission_reference?: string;
  is_immutable?: boolean;
  locked_at?: string | null;
  invoice_counter_value?: number;
  document_mode?: string;
  document_mode_display?: string;
  profile_environment?: string;
  business_lifecycle?: ZatcaBusinessLifecycle | null;
  evidence_security?: ZatcaEvidenceSecurity | null;
  readiness_summary?: Phase2ReadinessSummary | null;
  created_at?: string;
  updated_at?: string;
};

export type Phase2ProductionDocumentDetail = {
  document: Document;
  record: Phase2DocumentRecord | null;
};

export type Phase2ProductionSubmitReviewCheck = {
  key?: string;
  label?: string;
  status?: string;
  message?: string;
  blocking?: boolean;
  data?: Record<string, unknown>;
};

export type Phase2ProductionSubmitReview = {
  ready?: boolean;
  can_submit?: boolean;
  status?: string;
  summary?: string;
  confirmation_required?: boolean;
  required_confirmation?: string;
  queue_name?: string;
  blocking_failures?: number;
  checks?: Phase2ProductionSubmitReviewCheck[];
  reviewed_at?: string;
  review_hash?: string;
};

export type Phase2SubmissionReceipt = {
  orchestration_run_id: string;
  engine_job_id: string;
  record_id: string;
  state: string;
  contract_version: number;
  created: boolean;
};

export type Phase2SubmissionReceiptResponse = {
  success: boolean;
  message?: string;
  data: Phase2SubmissionReceipt;
};

export type Phase2OrchestrationStatus = {
  orchestration_run_id: string;
  record_id: string;
  engine_job_id: string;
  state: string;
  contract_version: number;
  invoice_counter_value?: number | null;
  last_error_code?: string;
  last_error_message?: string;
  transport_attempt_id?: string | null;
  transport_status?: string | null;
  updated_at?: string;
};

export type Phase2OrchestrationStatusResponse = {
  success: boolean;
  data: Phase2OrchestrationStatus;
};



export type Phase2ReportingRecoveryState = {
  state: "reported" | "rejected_correction_required" | "reconciliation_required" | "automatic_retry_active" | "manual_retry_available" | "retained_success_recovery" | "manual_review" | string;
  message?: string;
  record_id?: string;
  reporting_job_id?: string;
  submission_attempt_id?: string;
  engine_job_id?: string;
  job_status?: string;
  attempt_status?: string;
  remote_status?: string;
  remote_error_code?: string;
  next_attempt_at?: string | null;
  reporting_attempt_count?: number;
  engine_state?: string;
  engine_attempt_count?: number;
  engine_max_attempts?: number;
  is_retryable?: boolean;
  automatic_retry_managed?: boolean;
  can_manual_retry?: boolean;
  reconciliation_required?: boolean;
  retained_success_recovery?: boolean;
  correction_required?: boolean;
  manual_retry_count?: number;
  manual_retry_limit?: number;
};

export type Phase2ReportingRecoveryResponse = {
  success: boolean;
  created?: boolean;
  idempotent?: boolean;
  message?: string;
  data: Phase2ReportingRecoveryState;
};

export type Phase2OperationsProfileSummary = {
  id?: string;
  environment?: string;
  transport_mode?: string;
  display_name?: string;
  is_production?: boolean;
};

export type Phase2OperationsActionItem = {
  key: string;
  label?: string;
  message?: string;
  severity?: "danger" | "warning" | "info" | "success" | string;
  count?: number;
  action_label?: string;
  action_url?: string;
  document_id?: string;
  record_id?: string;
  reporting_job_id?: string;
  due_at?: string | null;
};

export type Phase2OperationsAttemptSummary = {
  id: string;
  record_id?: string;
  document_id?: string;
  document_number?: string;
  action?: string;
  status?: string;
  queue_name?: string;
  remote_status?: string;
  remote_error_code?: string;
  remote_severity?: string;
  remote_message?: string;
  http_status_code?: number | null;
  is_retryable?: boolean;
  next_retry_at?: string | null;
  created_at?: string;
  completed_at?: string | null;
};

export type Phase2ReportingQueueSummary = {
  id: string;
  record_id?: string;
  document_id?: string;
  document_number?: string;
  status?: string;
  queue_state?: Record<string, unknown>;
  first_due_at?: string | null;
  next_attempt_at?: string | null;
  attempt_count?: number;
  last_error?: string;
  action_url?: string;
};

export type Phase2OperationalIncident = {
  id: string;
  kind?: string;
  severity?: string;
  documentId?: string | null;
  attemptId?: string;
  title?: string;
  message?: string;
  occurredAt?: string;
  retryable?: boolean;
};

export type Phase2OperationalAlert = {
  id: string;
  kind?: string;
  severity?: string;
  title?: string;
  message?: string;
  documentId?: string | null;
  deviceId?: string | null;
  dueAt?: string | null;
  acknowledged?: boolean;
};

export type Phase2IssuingBranchRecord = {
  id: string;
  code: string;
  name: string;
  addressLine1?: string;
  addressLine2?: string;
  buildingNumber?: string;
  district?: string;
  city?: string;
  postalCode?: string;
  countryCode?: string;
  sellerIdType?: string;
  sellerId?: string;
  status: "active" | "inactive" | "retired" | string;
  isDefault?: boolean;
  revision: number;
  linkedProfiles?: number;
  activeProfiles?: number;
  identityLocked?: boolean;
  createdAt?: string;
  updatedAt?: string;
  retiredAt?: string | null;
};

export type Phase2IssuingBranchWriteInput = {
  code: string;
  name: string;
  addressLine1?: string;
  addressLine2?: string;
  buildingNumber?: string;
  district?: string;
  city?: string;
  postalCode?: string;
  countryCode?: string;
  sellerIdType?: string;
  sellerId?: string;
  isDefault?: boolean;
  revision?: number;
};

export type Phase2OperationsCenter = {
  status?: string;
  summary?: string;
  checked_at?: string;
  window_days?: number;
  profile?: Phase2OperationsProfileSummary | null;
  kpis?: Record<string, number>;
  action_items?: Phase2OperationsActionItem[];
  reporting_queue?: Phase2ReportingQueueSummary[];
  latest_attempts?: Phase2OperationsAttemptSummary[];
  transport_health?: Record<string, unknown>;
  business_rules?: Record<string, string>;
  incidents?: Phase2OperationalIncident[];
  alerts?: Phase2OperationalAlert[];
  engine?: string;
  page?: number;
  pageSize?: number;
  capabilities?: Record<string, boolean>;
};

export type Phase2NotificationItem = {
  key: string;
  title?: string;
  message?: string;
  severity?: "danger" | "warning" | "info" | "success" | string;
  category?: string;
  source?: string;
  action_label?: string;
  action_url?: string;
  count?: number;
  document_id?: string;
  record_id?: string;
  reporting_job_id?: string;
  delivery_id?: string;
  due_at?: string | null;
  created_at?: string | null;
  computed?: boolean;
  dismissible?: boolean;
};

export type Phase2NotificationSection = {
  key: string;
  title?: string;
  description?: string;
  count?: number;
  items?: Phase2NotificationItem[];
};

export type Phase2NotificationCenter = {
  status?: string;
  summary?: string;
  checked_at?: string;
  window_days?: number;
  profile?: Phase2OperationsProfileSummary | null;
  counts?: Record<string, number>;
  items?: Phase2NotificationItem[];
  sections?: Phase2NotificationSection[];
  operator_policy?: Record<string, unknown>;
  next_actions?: Record<string, string>;
};

export type Phase2SubmissionAttempt = {
  id: string;
  business?: string;
  record?: string;
  action?: string;
  status?: string;
  external_reference?: string;
  error_message?: string;
  remote_status?: string;
  remote_message?: string;
  remote_error_code?: string;
  remote_severity?: string;
  is_retryable?: boolean;
  next_retry_at?: string | null;
  http_status_code?: number | null;
  retry_count?: number;
  queue_name?: string;
  submitted_at?: string | null;
  completed_at?: string | null;
  transport_executor?: string;
  transport_contract_version?: string;
  engine_job?: string | null;
  created_at?: string;
  updated_at?: string;
  metadata?: Record<string, unknown>;
  // The API serializer can contain raw request/response payloads. Production UI code
  // intentionally does not type or render those fields outside dedicated admin tooling.
};

export type Phase2ProductionOperationsReadModel = {
  profile: Phase2IntegrationProfile;
  operations: Phase2OperationsCenter;
  notifications: Phase2NotificationCenter;
};


export type Phase2ProductionOnboardingStep = {
  key: string;
  label?: string;
  status?: string;
  message?: string;
  blocking?: boolean;
  action_label?: string;
  action_key?: string;
  data?: Record<string, unknown>;
};

export type Phase2ProductionOnboardingReadiness = {
  status?: string;
  summary?: string;
  checked_at?: string;
  profile?: {
    id?: string;
    name?: string;
    environment?: string;
    transport_mode?: string;
    onboarding_status?: string;
    phase2_enabled?: boolean;
    is_active?: boolean;
    device_id?: string;
    solution_name?: string;
  } | null;
  business?: {
    id?: string;
    name?: string;
    legal_name?: string;
    vat_number_present?: boolean;
    commercial_registration_number_present?: boolean;
  };
  progress?: {
    completed?: number;
    total?: number;
    blocking?: number;
    attention?: number;
  };
  next_action?: { label?: string; key?: string } | null;
  steps?: Phase2ProductionOnboardingStep[];
  runtime?: {
    phase2_enabled?: boolean;
    runtime_mode?: string;
    allow_live_transport?: boolean;
    require_sdk_validation?: boolean;
    source?: string;
    control_id?: string;
  };
  customer_ui_policy?: Record<string, unknown>;
  operator_ui_policy?: Record<string, unknown>;
};

export type Phase2ProductionSetupReadModel = {
  profile: Phase2IntegrationProfile;
  readiness: Phase2ProductionOnboardingReadiness;
};


export type Phase2IntegrationProfileWriteInput = {
  solution_name: string;
  device_id: string;
  issuing_branch?: string | null;
  branch_name: string;
  environment?: "production" | "simulation" | "sandbox";
  transport_mode: "disabled" | "live";
  phase2_enabled: boolean;
  is_active: boolean;
  replaces_profile?: string | null;
};

export type Phase2CutoverCheck = {
  key: string;
  label?: string;
  status?: string;
  blocking?: boolean;
  message?: string;
  data?: Record<string, unknown>;
};

export type Phase2ProductionCutoverReadiness = {
  ready?: boolean;
  approved?: boolean;
  production_submission_allowed?: boolean;
  status?: string;
  summary?: string;
  required_confirmation?: string;
  test_max_age_days?: number;
  checked_at?: string;
  runtime?: {
    phase2_enabled?: boolean;
    runtime_mode?: string;
    allow_live_transport?: boolean;
    require_sdk_validation?: boolean;
    source?: string;
    control_id?: string | null;
  };
  profile?: {
    id?: string;
    environment?: string;
    transport_mode?: string;
    onboarding_status?: string;
    phase2_enabled?: boolean;
    is_active?: boolean;
  } | null;
  checks?: Phase2CutoverCheck[];
  active_approval?: {
    id?: string;
    approval_code?: string;
    approved_at?: string | null;
    approved_by_id?: string | null;
    notes?: string;
  } | null;
  blocking_failures?: number;
};

export type Phase2CutoverMutationResponse = {
  success: boolean;
  message?: string;
  data: Phase2ProductionCutoverReadiness;
  approval?: Record<string, unknown> | null;
  readiness_at_approval?: Phase2ProductionCutoverReadiness;
};
