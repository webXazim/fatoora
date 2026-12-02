import { apiClient } from "../../api/client";
import type {
  BusinessAccount,
  BusinessAccountPayload,
  BusinessParty,
  BusinessPartyListParams,
  BusinessPartyPayload,
  CreateAndGeneratePayload,
  DocumentActionAccessResponse,
  DocumentArtifact,
  DocumentCustomerDeliveryHistory,
  DocumentCustomerDeliveryPayload,
  DocumentCustomerDeliveryResult,
  CreateDocumentCorrectionPayload,
  CreateDocumentPayload,
  CreateZatcaPhase2CopyPayload,
  RelatedDocumentActionsResponse,
  RelatedDocumentPrefillResponse,
  Document,
  DocumentDefinition,
  DocumentDefinitionListParams,
  DocumentListParams,
  DocumentSequence,
  DocumentSequenceBootstrapResponse,
  DocumentSequencePayload,
  DocumentSequencePreviewResponse,
  DocumentUploadPolicy,
  DocumentUiSchemaResponse,
  DocumentUiSchemaParams,
  DocumentMoneyEntry,
  PublicDocumentVerificationSummary,
  DocumentWorkflowGuide,
  GeneralDocumentWorkflowState,
  FinanceEntryListParams,
  FinanceSummary,
  FormalRelationshipMatrix,
  GenerateDocumentPayload,
  IssueDocumentPayload,
  Phase2CustomerDeliveryHistory,
  Phase2CustomerDeliveryPayload,
  Phase2CustomerDeliveryResult,
  PreviewDocumentFormat,
  UpdateDocumentPayload,
} from "./types";


function newMutationKey(prefix: string): string {
  const random = typeof crypto !== "undefined" && typeof crypto.randomUUID === "function"
    ? crypto.randomUUID()
    : `${Date.now()}-${Math.random().toString(36).slice(2)}`;
  return `${prefix}:${random}`;
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null;
}

function unwrapResponse<T>(payload: unknown): T {
  if (isRecord(payload)) {
    if ("data" in payload) {
      return payload.data as T;
    }

    if ("results" in payload) {
      return payload.results as T;
    }
  }

  return payload as T;
}

function unwrapFinanceObject(payload: unknown): Record<string, unknown> {
  let current: unknown = payload;

  for (let depth = 0; depth < 3; depth += 1) {
    if (!isRecord(current)) {
      return {};
    }

    if ("summary" in current && isRecord(current.summary)) {
      current = current.summary;
      continue;
    }

    if ("totals" in current && isRecord(current.totals)) {
      current = current.totals;
      continue;
    }

    if ("data" in current && isRecord(current.data)) {
      current = current.data;
      continue;
    }

    return current;
  }

  return isRecord(current) ? current : {};
}

function getStringField(
  payload: Record<string, unknown>,
  keys: string[],
  fallback = "",
): string {
  for (const key of keys) {
    const value = payload[key];
    if (typeof value === "string" && value.trim()) {
      return value.trim();
    }
  }
  return fallback;
}

function getNumberField(
  payload: Record<string, unknown>,
  keys: string[],
  fallback = 0,
): number {
  for (const key of keys) {
    if (!(key in payload)) continue;
    const parsed = Number(payload[key]);
    if (Number.isFinite(parsed)) {
      return parsed;
    }
  }
  return fallback;
}

function normalizeFinanceSummaryPayload(payload: unknown): FinanceSummary {
  const normalizedRaw = unwrapFinanceObject(payload);

  const receivablesCreated = getNumberField(normalizedRaw, [
    "receivables_created",
    "receivables_created_total",
    "receivable_total",
    "total_receivables_created",
    "receivables_total",
    "total_receivable",
  ]);

  const creditsApplied = getNumberField(normalizedRaw, [
    "credits_applied",
    "credited_total",
    "credit_total",
    "credits_total",
    "credits_applied_total",
    "receivable_reduced_total",
    "total_credits",
  ]);

  const debitsApplied = getNumberField(normalizedRaw, [
    "debits_applied",
    "debited_total",
    "debit_total",
    "debits_total",
    "debits_applied_total",
    "receivable_increased_total",
    "total_debits",
  ]);

  const paymentsReceived = getNumberField(normalizedRaw, [
    "payments_received",
    "payments_received_total",
    "received_total",
    "payment_received_total",
    "receipt_total",
    "receipts_total",
    "cash_in_total",
    "total_received",
    "total_receipts",
  ]);

  const sentBase = getNumberField(normalizedRaw, [
    "payments_sent",
    "payments_sent_total",
    "sent_total",
    "payment_sent_total",
    "payment_total",
    "cash_out_total",
    "total_sent",
    "total_payments",
  ]);

  const refundPaidTotal = getNumberField(normalizedRaw, [
    "refund_paid_total",
    "refund_total",
  ]);

  const paymentsSent = ("payments_sent" in normalizedRaw || "payments_sent_total" in normalizedRaw)
    ? sentBase
    : sentBase + refundPaidTotal;

  const outstandingReceivables =
    "outstanding_receivables" in normalizedRaw ||
    "outstanding_receivables_total" in normalizedRaw ||
    "outstanding_total" in normalizedRaw ||
    "total_outstanding" in normalizedRaw ||
    "net_receivable" in normalizedRaw
      ? getNumberField(normalizedRaw, [
          "outstanding_receivables",
          "outstanding_receivables_total",
          "total_outstanding",
          "net_receivable",
          "outstanding_total",
        ])
      : receivablesCreated - creditsApplied + debitsApplied - paymentsReceived;

  const netCashIn =
    "net_cash_in" in normalizedRaw
      ? getNumberField(normalizedRaw, ["net_cash_in"])
      : paymentsReceived - paymentsSent;

  return {
    business_id: getStringField(normalizedRaw, ["business_id", "business"]),
    currency: getStringField(normalizedRaw, ["currency", "default_currency"], "SAR"),
    receivables_created: receivablesCreated,
    credits_applied: creditsApplied,
    debits_applied: debitsApplied,
    payments_received: paymentsReceived,
    payments_sent: paymentsSent,
    outstanding_receivables: outstandingReceivables,
    net_cash_in: netCashIn,
    entry_count: Math.trunc(getNumberField(normalizedRaw, [
      "entry_count",
      "money_entry_count",
      "count",
      "entries_count",
    ])),
    document_count: Math.trunc(
      getNumberField(normalizedRaw, ["document_count", "documents_count"]),
    ),
    raw: normalizedRaw,
  };
}

function buildQueryString(
  params: Record<string, string | number | boolean | null | undefined>,
): string {
  const searchParams = new URLSearchParams();

  for (const [key, value] of Object.entries(params)) {
    if (value === null || value === undefined || value === "") continue;
    searchParams.set(key, String(value));
  }

  const query = searchParams.toString();
  return query ? `?${query}` : "";
}

function joinUrl(baseUrl: string, path: string): string {
  const normalizedBase = baseUrl.endsWith("/") ? baseUrl : `${baseUrl}/`;
  return new URL(path, normalizedBase).toString();
}

function normalizeBrowserFetchUrl(url: string): string {
  const value = String(url || "").trim();
  if (!value || typeof window === "undefined") return value;

  try {
    const parsed = new URL(value, window.location.origin);
    parsed.pathname = parsed.pathname.replace(/(?:\/api\/v1){2,}\//, "/api/v1/");
    if (parsed.host === window.location.host) {
      return `${parsed.pathname}${parsed.search}${parsed.hash}`;
    }
    return parsed.toString();
  } catch {
    return value.replace(/(?:\/api\/v1){2,}\//, "/api/v1/");
  }
}

function parseJsonText(text: string): {
  message?: string;
  detail?: string;
  errors?: unknown;
  stage?: string;
} | null {
  try {
    return JSON.parse(text) as {
      message?: string;
      detail?: string;
      errors?: unknown;
      stage?: string;
    };
  } catch {
    return null;
  }
}

function formatApiErrorPayload(payload: unknown): string {
  if (!isRecord(payload)) {
    return typeof payload === "string" ? payload : "Request failed.";
  }

  if (typeof payload.message === "string" && payload.message.trim()) {
    return payload.message;
  }

  if (
    typeof payload.stage === "string" &&
    typeof payload.detail === "string" &&
    payload.stage.trim() &&
    payload.detail.trim()
  ) {
    return `${payload.stage}: ${payload.detail}`;
  }

  if (typeof payload.detail === "string" && payload.detail.trim()) {
    return payload.detail;
  }

  if ("errors" in payload) {
    return JSON.stringify(payload.errors);
  }

  return JSON.stringify(payload);
}

async function parseBlobError(error: unknown): Promise<never> {
  if (typeof error === "object" && error !== null && "response" in error) {
    const response = (
      error as {
        response?: { data?: unknown; status?: number };
      }
    ).response;

    const data = response?.data;

    if (data instanceof Blob) {
      const text = await data.text();
      const parsed = parseJsonText(text);

      if (parsed) {
        throw new Error(formatApiErrorPayload(parsed));
      }

      throw new Error(text || "Request failed.");
    }

    if (isRecord(data)) {
      throw new Error(formatApiErrorPayload(data));
    }
  }

  throw error;
}

export function getPreferredPreviewUrl(
  document?: Partial<Document> | null,
  format: PreviewDocumentFormat = "pdf",
): string {
  if (!document) return "";

  if (format === "pdf") {
    return (
      document.view_pdf_url ||
      document.download_pdf_url ||
      document.authenticated_view_pdf_url ||
      document.authenticated_download_pdf_url ||
      ""
    );
  }

  return (
    document.download_file_url || document.authenticated_download_file_url || ""
  );
}

export function buildAuthenticatedPreviewEndpoint(
  id: string,
  format: PreviewDocumentFormat = "pdf",
): string {
  const baseUrl = String(apiClient.defaults.baseURL || "/");
  return joinUrl(baseUrl, `documents/${id}/preview/?format=${format}`);
}

export function buildAuthenticatedDownloadEndpoint(
  id: string,
  format: PreviewDocumentFormat = "pdf",
): string {
  const baseUrl = String(apiClient.defaults.baseURL || "/");
  return joinUrl(baseUrl, `documents/${id}/download/?format=${format}`);
}

export const getDocumentDefinitionsApi = async (
  params?: DocumentDefinitionListParams,
): Promise<DocumentDefinition[]> => {
  const query = buildQueryString({
    workspace: params?.workspace,
    workspace_area: params?.workspace,
    phase2_lane: params?.phase2Lane,
  });
  const res = await apiClient.get(`document-definitions/${query}`);
  return unwrapResponse<DocumentDefinition[]>(res.data);
};

export const getDocumentDefinitionApi = async (
  code: string,
): Promise<DocumentDefinition> => {
  const res = await apiClient.get(`document-definitions/${code}/`);
  return unwrapResponse<DocumentDefinition>(res.data);
};

export const getDocumentUiSchemaApi = async (
  code: string,
  params?: DocumentUiSchemaParams,
): Promise<DocumentUiSchemaResponse> => {
  const query = buildQueryString({
    workspace: params?.workspace,
    workspace_area: params?.workspace,
    phase2_lane: params?.phase2Lane,
    invoice_profile: params?.invoiceProfile,
    invoice_experience: params?.invoiceExperience,
  });

  const res = await apiClient.get(`document-definitions/${code}/ui-schema/${query}`);
  return unwrapResponse<DocumentUiSchemaResponse>(res.data);
};

export const getDocumentsApi = async (
  params?: DocumentListParams,
): Promise<Document[]> => {
  const query = buildQueryString({
    status: params?.status,
    definition_code: params?.definitionCode,
    search: params?.search,
    workspace: params?.workspace,
    workspace_area: params?.workspace,
    phase2_lane: params?.phase2Lane,
  });

  const res = await apiClient.get(`documents/${query}`);
  return unwrapResponse<Document[]>(res.data);
};

export const getDocumentApi = async (id: string): Promise<Document> => {
  const res = await apiClient.get(`documents/${id}/`);
  return unwrapResponse<Document>(res.data);
};

export const getDocumentUploadPolicyApi = async (): Promise<DocumentUploadPolicy> => {
  const res = await apiClient.get("documents/upload-policy/");
  return unwrapResponse<DocumentUploadPolicy>(res.data);
};

export const getDocumentArtifactsApi = async (id: string): Promise<DocumentArtifact[]> => {
  const res = await apiClient.get(`documents/${id}/artifacts/`);
  return unwrapResponse<DocumentArtifact[]>(res.data);
};

export const getDocumentRelatedActionsApi = async (
  id: string,
): Promise<RelatedDocumentActionsResponse> => {
  const res = await apiClient.get(`documents/${id}/related-actions/`);
  return unwrapResponse<RelatedDocumentActionsResponse>(res.data);
};

export const getRelatedDocumentPrefillApi = async (
  id: string,
  targetDocumentCode: string,
): Promise<RelatedDocumentPrefillResponse> => {
  const res = await apiClient.post(`documents/${id}/related-prefill/`, {
    target_document_code: targetDocumentCode,
  });
  return unwrapResponse<RelatedDocumentPrefillResponse>(res.data);
};

export const createRelatedDocumentDraftApi = async (
  id: string,
  payload: {
    target_document_code: string;
    title?: string;
    issue_date?: string | null;
    due_date?: string | null;
    voucher_date?: string | null;
    note_date?: string | null;
    amount?: string | number | null;
    payment_method?: string;
    reason?: string;
    notes?: string;
    input_payload_overrides?: Record<string, unknown>;
    metadata_overrides?: Record<string, unknown>;
  },
): Promise<Document> => {
  const res = await apiClient.post(`documents/${id}/create-related-draft/`, payload, { headers: { "Idempotency-Key": newMutationKey("related-draft") } });
  return unwrapResponse<Document>(res.data);
};

export const createDocumentApi = async (
  payload: CreateDocumentPayload,
): Promise<Document> => {
  const res = await apiClient.post("documents/", {
    definition: payload.definition,
    template_version: payload.template_version_id ?? null,
    seller_party: payload.seller_party_id ?? null,
    buyer_party: payload.buyer_party_id ?? null,
    title: payload.title ?? "",
    document_number: payload.document_number ?? "",
    issue_date: payload.issue_date ?? null,
    due_date: payload.due_date ?? null,
    currency: payload.currency ?? "SAR",
    input_payload: payload.payload ?? {},
    ui_state: payload.ui_state ?? {},
    metadata: payload.metadata ?? {},
    output_preference: payload.output_preference ?? undefined,
    workspace_area: payload.workspace_area ?? undefined,
    phase2_lane: payload.phase2_lane ?? undefined,
    zatca_environment: payload.zatca_environment ?? undefined,
    document_mode: payload.document_mode ?? undefined,
    invoice_profile: payload.invoice_profile ?? undefined,
  }, { headers: { "Idempotency-Key": newMutationKey("document-create") } });

  return unwrapResponse<Document>(res.data);
};

export const updateDocumentApi = async (
  id: string,
  payload: UpdateDocumentPayload,
  expectedRevision?: string,
): Promise<Document> => {
  const res = await apiClient.patch(`documents/${id}/`, payload, {
    headers: expectedRevision ? { "If-Match": expectedRevision } : undefined,
  });
  return unwrapResponse<Document>(res.data);
};

export const uploadDocumentAttachmentsApi = async (
  id: string,
  files: File[],
  isPublicVerificationVisible = true,
): Promise<Document> => {
  const formData = new FormData();
  files.forEach((file) => {
    formData.append("files", file);
  });
  formData.append("is_public_verification_visible", isPublicVerificationVisible ? "true" : "false");
  formData.append("recipient_download_enabled", isPublicVerificationVisible ? "true" : "false");
  formData.append("share_with_recipient", isPublicVerificationVisible ? "true" : "false");

  const res = await apiClient.post(`documents/${id}/attachments/`, formData, {
    headers: { "Content-Type": "multipart/form-data", "Idempotency-Key": newMutationKey("attachment-upload") },
  });
  return unwrapResponse<Document>(res.data);
};

export const updateDocumentAttachmentAccessApi = async (
  id: string,
  attachmentId: string,
  shareWithRecipient: boolean,
): Promise<Document> => {
  const res = await apiClient.patch(`documents/${id}/attachments/${attachmentId}/`, {
    is_public_verification_visible: shareWithRecipient,
    recipient_download_enabled: shareWithRecipient,
  });
  return unwrapResponse<Document>(res.data);
};

export const deleteDocumentAttachmentApi = async (
  id: string,
  attachmentId: string,
): Promise<Document> => {
  const res = await apiClient.delete(
    `documents/${id}/attachments/${attachmentId}/`,
  );
  return unwrapResponse<Document>(res.data);
};

export const downloadDocumentAttachmentBlobApi = async (id: string, attachmentId: string): Promise<Blob> => {
  const res = await apiClient.get(`documents/${id}/attachments/${attachmentId}/download/`, { responseType: "blob" });
  return res.data as Blob;
};

export const deleteDocumentApi = async (id: string, expectedRevision?: string, businessId?: string): Promise<void> => {
  await apiClient.delete(`documents/${id}/`, { headers: {
    ...(expectedRevision ? { "If-Match": expectedRevision } : {}),
    ...(businessId ? { "X-Business-ID": businessId } : {}),
  } });
};

export const archiveDocumentApi = async (id: string, expectedRevision?: string): Promise<Document> => {
  const res = await apiClient.post(`documents/${id}/archive/`, undefined, { headers: expectedRevision ? { "If-Match": expectedRevision } : undefined });
  return unwrapResponse<Document>(res.data);
};

export const getGeneralDocumentWorkflowStateApi = async (id: string): Promise<GeneralDocumentWorkflowState> => {
  const res = await apiClient.get(`documents/${id}/workflow-state/`);
  return unwrapResponse<GeneralDocumentWorkflowState>(res.data);
};

export const transitionGeneralDocumentApi = async (
  id: string,
  targetStatus: string,
  expectedRevision?: string,
  reason?: string,
): Promise<Document> => {
  const res = await apiClient.post(`documents/${id}/workflow-transition/`, {
    target_status: targetStatus,
    reason: reason?.trim() || undefined,
  }, { headers: {
    "Idempotency-Key": newMutationKey("document-workflow-transition"),
    ...(expectedRevision ? { "If-Match": expectedRevision } : {}),
  } });
  return unwrapResponse<Document>(res.data);
};

export const generateDocumentApi = async (
  id: string,
  payload?: GenerateDocumentPayload,
): Promise<Document> => {
  const res = await apiClient.post(`documents/${id}/generate/`, {
    requested_format: payload?.requested_format ?? "pdf",
    payload: payload?.payload,
    workspace_area: payload?.workspace_area ?? undefined,
    phase2_lane: payload?.phase2_lane ?? undefined,
    zatca_environment: payload?.zatca_environment ?? undefined,
    document_mode: payload?.document_mode ?? undefined,
    invoice_profile: payload?.invoice_profile ?? undefined,
  }, { headers: { "Idempotency-Key": newMutationKey("document-generate") } });

  return unwrapResponse<Document>(res.data);
};

export const issueDocumentApi = async (
  id: string,
  payload?: IssueDocumentPayload,
  expectedRevision?: string,
): Promise<Document> => {
  const res = await apiClient.post(`documents/${id}/issue/`, {
    requested_format: payload?.requested_format ?? "pdf",
    payload: payload?.payload,
    workspace_area: payload?.workspace_area ?? undefined,
    phase2_lane: payload?.phase2_lane ?? undefined,
    zatca_environment: payload?.zatca_environment ?? undefined,
    document_mode: payload?.document_mode ?? undefined,
    invoice_profile: payload?.invoice_profile ?? undefined,
  }, { headers: {
    "Idempotency-Key": newMutationKey("document-issue"),
    ...(expectedRevision ? { "If-Match": expectedRevision } : {}),
  } });

  return unwrapResponse<Document>(res.data);
};


export const generatePhase2PdfAfterSubmissionApi = async (
  id: string,
): Promise<Document> => {
  const res = await apiClient.post(`documents/${id}/phase2-generate-pdf/`, {
    requested_format: "pdf",
  }, { headers: { "Idempotency-Key": newMutationKey("phase2-pdf") } });
  return unwrapResponse<Document>(res.data);
};

export const createZatcaPhase2CopyApi = async (
  id: string,
  payload: CreateZatcaPhase2CopyPayload,
): Promise<Document> => {
  const res = await apiClient.post(`documents/${id}/create-zatca-phase2-copy/`, {
    profile_id: payload.profile_id,
    phase2_lane: payload.phase2_lane ?? undefined,
    confirm_production_copy: payload.confirm_production_copy ?? false,
  }, { headers: { "Idempotency-Key": newMutationKey("phase2-copy") } });

  return unwrapResponse<Document>(res.data);
};

export const createCreditNoteFromInvoiceApi = async (
  id: string,
  payload?: CreateDocumentCorrectionPayload,
): Promise<Document> => {
  const res = await apiClient.post(`documents/${id}/create-credit-note/`, {
    note_date: payload?.note_date ?? null,
    reason: payload?.reason ?? "",
    notes: payload?.notes ?? "",
  }, { headers: { "Idempotency-Key": newMutationKey("credit-note") } });

  return unwrapResponse<Document>(res.data);
};

export const createDebitNoteFromInvoiceApi = async (
  id: string,
  payload?: CreateDocumentCorrectionPayload,
): Promise<Document> => {
  const res = await apiClient.post(`documents/${id}/create-debit-note/`, {
    note_date: payload?.note_date ?? null,
    reason: payload?.reason ?? "",
    notes: payload?.notes ?? "",
  }, { headers: { "Idempotency-Key": newMutationKey("debit-note") } });

  return unwrapResponse<Document>(res.data);
};

export const reverseInvoiceApi = async (
  id: string,
  payload?: CreateDocumentCorrectionPayload,
): Promise<Document> => {
  const res = await apiClient.post(`documents/${id}/reverse/`, {
    note_date: payload?.note_date ?? null,
    reason: payload?.reason ?? "",
    notes: payload?.notes ?? "",
  }, { headers: { "Idempotency-Key": newMutationKey("reverse-invoice") } });

  return unwrapResponse<Document>(res.data);
};

export const createCorrectedInvoiceApi = async (
  id: string,
  payload?: CreateDocumentCorrectionPayload,
): Promise<Document> => {
  const res = await apiClient.post(`documents/${id}/create-corrected-invoice/`, {
    reason: payload?.reason ?? "",
    notes: payload?.notes ?? "",
  }, { headers: { "Idempotency-Key": newMutationKey("corrected-invoice") } });

  return unwrapResponse<Document>(res.data);
};



export interface RetryPhase2ReportingResponse {
  message?: string;
  attempt_id?: string;
  attempt_status?: string;
  business_lifecycle?: Record<string, unknown>;
  document?: Document;
}

export const retryPhase2ReportingApi = async (
  id: string,
): Promise<RetryPhase2ReportingResponse> => {
  const res = await apiClient.post(`documents/${id}/retry-reporting/`, {});
  return unwrapResponse<RetryPhase2ReportingResponse>(res.data);
};


export const sendPhase2CustomerDeliveryApi = async (
  id: string,
  payload: Phase2CustomerDeliveryPayload,
): Promise<Phase2CustomerDeliveryResult> => {
  const res = await apiClient.post(`documents/${id}/send-to-customer/`, {
    recipient_email: payload.recipient_email ?? "",
    recipient_name: payload.recipient_name ?? "",
    message: payload.message ?? "",
    include_xml: payload.include_xml ?? true,
    dry_run: payload.dry_run ?? false,
  }, { headers: { "Idempotency-Key": newMutationKey("customer-delivery") } });

  return unwrapResponse<Phase2CustomerDeliveryResult>(res.data);
};

export const getPhase2CustomerDeliveryHistoryApi = async (
  id: string,
): Promise<Phase2CustomerDeliveryHistory> => {
  const res = await apiClient.get(`documents/${id}/delivery-history/`);
  return unwrapResponse<Phase2CustomerDeliveryHistory>(res.data);
};

export const sendDocumentCustomerDeliveryApi = async (
  id: string,
  payload: DocumentCustomerDeliveryPayload,
): Promise<DocumentCustomerDeliveryResult> => {
  const res = await apiClient.post(`documents/${id}/send-to-customer/`, {
    recipient_email: payload.recipient_email ?? "",
    recipient_name: payload.recipient_name ?? "",
    message: payload.message ?? "",
    include_xml: payload.include_xml ?? false,
    dry_run: payload.dry_run ?? false,
  }, { headers: { "Idempotency-Key": newMutationKey("document-customer-delivery") } });
  return unwrapResponse<DocumentCustomerDeliveryResult>(res.data);
};

export const getDocumentCustomerDeliveryHistoryApi = async (id: string): Promise<DocumentCustomerDeliveryHistory> => {
  const res = await apiClient.get(`documents/${id}/delivery-history/`);
  return unwrapResponse<DocumentCustomerDeliveryHistory>(res.data);
};

export const createReceiptVoucherFromDocumentApi = async (
  id: string,
): Promise<Document> => {
  const res = await apiClient.post(`documents/${id}/create-receipt-voucher/`, {}, { headers: { "Idempotency-Key": newMutationKey("receipt-voucher") } });
  return unwrapResponse<Document>(res.data);
};

export const createPaymentVoucherFromDocumentApi = async (
  id: string,
): Promise<Document> => {
  const res = await apiClient.post(`documents/${id}/create-payment-voucher/`, {}, { headers: { "Idempotency-Key": newMutationKey("payment-voucher") } });
  return unwrapResponse<Document>(res.data);
};

export const getDocumentActionAccessApi = async (
  documentCode?: string,
  actions: string[] = ["generate_document", "export_pdf"],
  workspace?: "general" | "phase2",
): Promise<DocumentActionAccessResponse> => {
  const res = await apiClient.get("documents/access/", {
    params: {
      document_code: documentCode || undefined,
      actions: actions.join(","),
      workspace: workspace === "phase2" ? "phase2" : undefined,
    },
  });
  return res.data as DocumentActionAccessResponse;
};

export const createAndGenerateDocumentApi = async (
  payload: CreateAndGeneratePayload,
): Promise<Document> => {
  const res = await apiClient.post("documents/create-and-generate/", {
    document_code: payload.document_code,
    payload: payload.payload,
    requested_format: payload.requested_format ?? "pdf",
    template_version_id: payload.template_version_id ?? null,
    seller_party_id: payload.seller_party_id ?? null,
    buyer_party_id: payload.buyer_party_id ?? null,
    issue_date: payload.issue_date ?? null,
    due_date: payload.due_date ?? null,
    currency: payload.currency ?? undefined,
    workspace_area: payload.workspace_area ?? undefined,
    phase2_lane: payload.phase2_lane ?? undefined,
    zatca_environment: payload.zatca_environment ?? undefined,
    document_mode: payload.document_mode ?? undefined,
    invoice_profile: payload.invoice_profile ?? undefined,
  }, { headers: { "Idempotency-Key": newMutationKey("document-create-generate") } });

  return unwrapResponse<Document>(res.data);
};

type RuntimeGenerationReceipt = {
  job_id: string;
  generation_run_id: string;
  state: string;
};

type RuntimeGenerationStatus = {
  job_id: string;
  job_state: string;
  run_status: string;
  artifact_id?: string | null;
  error_code?: string;
  error_message?: string;
};

export type GeneratedDocumentOutput = {
  document: Document;
  artifact_id: string;
  requested_format: PreviewDocumentFormat;
};

export const generateDocumentOutputApi = async (id: string, requestedFormat: PreviewDocumentFormat, revision?: string): Promise<GeneratedDocumentOutput> => {
  const response = await apiClient.post(`documents/${id}/generate/`, { requested_format: requestedFormat }, {
    headers: { "Idempotency-Key": newMutationKey(`document-output-${requestedFormat}`), ...(revision ? { "If-Match": revision } : {}) },
  });
  const payload = response.data;
  const runtimeGeneration = isRecord(payload) && isRecord(payload.runtime_generation) ? payload.runtime_generation : null;
  const jobId = runtimeGeneration && typeof runtimeGeneration.job_id === "string" ? runtimeGeneration.job_id : "";
  if (!jobId) throw new Error("Document generation did not return a durable generation job.");

  const deadline = Date.now() + 120_000;
  let status: RuntimeGenerationStatus | null = null;
  while (Date.now() < deadline) {
    const statusResponse = await apiClient.get(`generation/jobs/${jobId}/?wait_ms=5000`);
    status = unwrapResponse<RuntimeGenerationStatus>(statusResponse.data);
    const jobState = String(status?.job_state || "").toLowerCase();
    const runState = String(status?.run_status || "").toLowerCase();
    if (jobState === "succeeded" || runState === "succeeded") break;
    if (["failed", "cancelled"].includes(jobState) || ["failed", "cancelled"].includes(runState)) {
      throw new Error(status?.error_message || status?.error_code || "Document generation failed.");
    }
  }
  if (!status?.artifact_id) throw new Error(status?.error_message || "Document generation timed out before an artifact was produced.");
  return { document: await getDocumentApi(id), artifact_id: status.artifact_id, requested_format: requestedFormat };
};

export const downloadDocumentArtifactBlobApi = async (id: string, artifactId: string): Promise<Blob> => {
  try {
    const params = new URLSearchParams({ artifact_id: artifactId });
    const res = await apiClient.get(`documents/${id}/download/?${params.toString()}`, { responseType: "blob" });
    return res.data as Blob;
  } catch (error) {
    if (typeof error === "object" && error !== null && "response" in error) return parseBlobError(error);
    throw error;
  }
};

async function renderPreviewArtifactBlob(
  id: string,
  format: PreviewDocumentFormat,
  variant?: string,
  download = false,
): Promise<Blob> {
  const receiptResponse = await apiClient.post(
    "generation/jobs/",
    {
      document_id: id,
      requested_format: format,
      promote_artifact: false,
      preview_only: true,
      pdf_variant: variant || null,
    },
    { headers: { "Idempotency-Key": newMutationKey("document-preview") } },
  );
  const receipt = unwrapResponse<RuntimeGenerationReceipt>(receiptResponse.data);
  if (!receipt?.job_id) {
    throw new Error("Preview render did not return a generation job.");
  }

  const deadline = Date.now() + 120_000;
  let status: RuntimeGenerationStatus | null = null;
  while (Date.now() < deadline) {
    // The Rust API holds this request until the worker completes (or five
    // seconds elapse), avoiding client-side polling backoff after the PDF is ready.
    const statusResponse = await apiClient.get(
      `generation/jobs/${receipt.job_id}/?wait_ms=5000`,
    );
    status = unwrapResponse<RuntimeGenerationStatus>(statusResponse.data);
    const jobState = String(status?.job_state || "").toLowerCase();
    const runState = String(status?.run_status || "").toLowerCase();
    if (jobState === "succeeded" || runState === "succeeded") {
      break;
    }
    if (["failed", "cancelled"].includes(jobState) || ["failed", "cancelled"].includes(runState)) {
      throw new Error(status?.error_message || status?.error_code || "Preview rendering failed.");
    }
  }

  if (!status?.artifact_id) {
    throw new Error(status?.error_message || "Preview rendering timed out before an artifact was produced.");
  }

  const params = new URLSearchParams({ format, artifact_id: status.artifact_id });
  if (download) params.set("download", "1");
  const blobResponse = await apiClient.get(`documents/${id}/preview/?${params.toString()}`, { responseType: "blob" });
  return blobResponse.data as Blob;
}

export const previewDocumentBlobApi = async (
  id: string,
  format: PreviewDocumentFormat = "pdf",
  variant?: string,
  options?: { download?: boolean },
): Promise<Blob> => {
  try {
    try {
      // Active drafts must render their current revision, not a stale stored PDF.
      return await renderPreviewArtifactBlob(id, format, variant, Boolean(options?.download));
    } catch (error) {
      const response = (error as { response?: { status?: number } }).response;
      if (variant || response?.status !== 402) throw error;
      // Commercial expiry denies generation before any job is created. Retained
      // history may still stream a previously generated artifact through its read gate.
      const params = new URLSearchParams({ format });
      if (options?.download) params.set("download", "1");
      const stored = await apiClient.get(`documents/${id}/preview/?${params.toString()}`, { responseType: "blob" });
      return stored.data as Blob;
    }
  } catch (error) {
    if (typeof error === "object" && error !== null && "response" in error) {
      return parseBlobError(error);
    }
    throw error;
  }
};

export const downloadDocumentBlobApi = async (
  id: string,
  format: PreviewDocumentFormat = "pdf",
  variant?: string,
): Promise<Blob> => {
  try {
    if (variant) {
      return await renderPreviewArtifactBlob(id, format, variant, true);
    }
    const params = new URLSearchParams({ format });
    const res = await apiClient.get(`documents/${id}/download/?${params.toString()}`, {
      responseType: "blob",
    });
    return res.data as Blob;
  } catch (error) {
    if (typeof error === "object" && error !== null && "response" in error) {
      return parseBlobError(error);
    }
    throw error;
  }
};

export const fetchDocumentBlobByUrlApi = async (url: string): Promise<Blob> => {
  try {
    const res = await apiClient.get(normalizeBrowserFetchUrl(url), {
      responseType: "blob",
    });

    return res.data as Blob;
  } catch (error) {
    return parseBlobError(error);
  }
};

export const getDocumentSequencesApi = async (): Promise<DocumentSequence[]> => {
  const res = await apiClient.get("document-sequences/");
  return unwrapResponse<DocumentSequence[]>(res.data);
};

export const createDocumentSequenceApi = async (
  payload: DocumentSequencePayload,
): Promise<DocumentSequence> => {
  const res = await apiClient.post("document-sequences/", {
    definition: payload.definition,
    business: payload.business,
    prefix: payload.prefix ?? "",
    suffix: payload.suffix ?? "",
    separator: payload.separator ?? "-",
    padding: payload.padding ?? 4,
    reset_yearly: payload.reset_yearly ?? true,
    current_year: payload.current_year ?? null,
    last_number: payload.last_number ?? 0,
    is_active: payload.is_active ?? true,
    metadata: payload.metadata ?? {},
  });

  return unwrapResponse<DocumentSequence>(res.data);
};

export const updateDocumentSequenceApi = async (
  id: string,
  payload: Partial<DocumentSequencePayload>,
): Promise<DocumentSequence> => {
  const res = await apiClient.patch(`document-sequences/${id}/`, {
    ...(payload.prefix !== undefined ? { prefix: payload.prefix } : {}),
    ...(payload.suffix !== undefined ? { suffix: payload.suffix } : {}),
    ...(payload.separator !== undefined ? { separator: payload.separator } : {}),
    ...(payload.padding !== undefined ? { padding: payload.padding } : {}),
    ...(payload.reset_yearly !== undefined ? { reset_yearly: payload.reset_yearly } : {}),
    ...(payload.current_year !== undefined ? { current_year: payload.current_year } : {}),
    ...(payload.last_number !== undefined ? { last_number: payload.last_number } : {}),
    ...(payload.is_active !== undefined ? { is_active: payload.is_active } : {}),
    ...(payload.metadata !== undefined ? { metadata: payload.metadata } : {}),
  });

  return unwrapResponse<DocumentSequence>(res.data);
};

export const bootstrapDocumentSequencesApi = async (
  definitionCodes?: string[],
): Promise<DocumentSequenceBootstrapResponse> => {
  const res = await apiClient.post("document-sequences/bootstrap/", {
    definition_codes: definitionCodes?.length ? definitionCodes : undefined,
  });
  return unwrapResponse<DocumentSequenceBootstrapResponse>(res.data);
};

export const previewNextDocumentSequenceNumberApi = async (
  id: string,
): Promise<DocumentSequencePreviewResponse> => {
  const res = await apiClient.get(`document-sequences/${id}/preview-next-number/`);
  return unwrapResponse<DocumentSequencePreviewResponse>(res.data);
};

export const getBusinessPartiesApi = async (
  params?: BusinessPartyListParams,
): Promise<BusinessParty[]> => {
  const query = buildQueryString({
    kind: params?.kind,
    is_active: params?.isActive,
    is_default: params?.isDefault,
    search: params?.search,
    ordering: params?.ordering,
  });

  const res = await apiClient.get(`parties/${query}`);
  return unwrapResponse<BusinessParty[]>(res.data);
};

export const getBusinessPartyApi = async (
  id: string,
): Promise<BusinessParty> => {
  const res = await apiClient.get(`parties/${id}/`);
  return unwrapResponse<BusinessParty>(res.data);
};

export const createBusinessPartyApi = async (
  payload: BusinessPartyPayload,
): Promise<BusinessParty> => {
  const res = await apiClient.post("parties/", payload);
  return unwrapResponse<BusinessParty>(res.data);
};

export const updateBusinessPartyApi = async (
  id: string,
  payload: Partial<BusinessPartyPayload>,
): Promise<BusinessParty> => {
  const res = await apiClient.patch(`parties/${id}/`, payload);
  return unwrapResponse<BusinessParty>(res.data);
};

export const deleteBusinessPartyApi = async (id: string): Promise<void> => {
  await apiClient.delete(`parties/${id}/`);
};

export const getBusinessAccountsApi = async (): Promise<BusinessAccount[]> => {
  const res = await apiClient.get("business-accounts/");
  return unwrapResponse<BusinessAccount[]>(res.data);
};

export const getBusinessAccountApi = async (
  id: string,
): Promise<BusinessAccount> => {
  const res = await apiClient.get(`business-accounts/${id}/`);
  return unwrapResponse<BusinessAccount>(res.data);
};

export const createBusinessAccountApi = async (
  payload: BusinessAccountPayload,
): Promise<BusinessAccount> => {
  const res = await apiClient.post("business-accounts/", {
    name: payload.name,
    slug: payload.slug ?? "",
    legal_name: payload.legal_name ?? "",
    vat_number: payload.vat_number ?? "",
    commercial_registration_number: payload.commercial_registration_number ?? "",
    default_currency: payload.default_currency ?? "SAR",
    timezone: payload.timezone ?? "Asia/Riyadh",
    is_active: payload.is_active ?? true,
    metadata: payload.metadata ?? {},
  });

  return unwrapResponse<BusinessAccount>(res.data);
};

export const updateBusinessAccountApi = async (
  id: string,
  payload: Partial<BusinessAccountPayload>,
): Promise<BusinessAccount> => {
  const res = await apiClient.patch(`business-accounts/${id}/`, {
    ...(payload.name !== undefined ? { name: payload.name } : {}),
    ...(payload.slug !== undefined ? { slug: payload.slug } : {}),
    ...(payload.legal_name !== undefined ? { legal_name: payload.legal_name } : {}),
    ...(payload.vat_number !== undefined ? { vat_number: payload.vat_number } : {}),
    ...(payload.commercial_registration_number !== undefined
      ? { commercial_registration_number: payload.commercial_registration_number }
      : {}),
    ...(payload.default_currency !== undefined
      ? { default_currency: payload.default_currency }
      : {}),
    ...(payload.timezone !== undefined ? { timezone: payload.timezone } : {}),
    ...(payload.is_active !== undefined ? { is_active: payload.is_active } : {}),
    ...(payload.metadata !== undefined ? { metadata: payload.metadata } : {}),
  });

  return unwrapResponse<BusinessAccount>(res.data);
};

export const deleteBusinessAccountApi = async (id: string): Promise<void> => {
  await apiClient.delete(`business-accounts/${id}/`);
};


export const getFinanceSummaryApi = async (
  params?: Pick<FinanceEntryListParams, "workspace" | "phase2Lane">,
): Promise<FinanceSummary> => {
  const query = buildQueryString({
    workspace: params?.workspace,
    workspace_area: params?.workspace,
    phase2_lane: params?.phase2Lane,
  });
  const res = await apiClient.get(`finance/summary/${query}`);
  return normalizeFinanceSummaryPayload(res.data);
};

export const getFinanceEntriesApi = async (
  params?: FinanceEntryListParams,
): Promise<DocumentMoneyEntry[]> => {
  const query = buildQueryString({
    entry_type: params?.entryType,
    direction: params?.direction,
    status: params?.status,
    document_id: params?.documentId,
    related_document_id: params?.relatedDocumentId,
    date_from: params?.dateFrom,
    date_to: params?.dateTo,
    workspace: params?.workspace,
    workspace_area: params?.workspace,
    phase2_lane: params?.phase2Lane,
  });

  const res = await apiClient.get(`finance/${query}`);
  const raw = unwrapResponse<unknown>(res.data);

  if (Array.isArray(raw)) {
    return raw as DocumentMoneyEntry[];
  }

  if (isRecord(raw)) {
    if (Array.isArray(raw.entries)) {
      return raw.entries as DocumentMoneyEntry[];
    }

    if (Array.isArray(raw.items)) {
      return raw.items as DocumentMoneyEntry[];
    }

    if (Array.isArray(raw.results)) {
      return raw.results as DocumentMoneyEntry[];
    }
  }

  return [];
};

export const getBusinessFinanceSummaryApi = async (): Promise<FinanceSummary> => {
  const res = await apiClient.get("business-accounts/finance-summary/");
  return normalizeFinanceSummaryPayload(res.data);
};


export const getPublicDocumentVerificationApi = async (
  code: string,
): Promise<PublicDocumentVerificationSummary> => {
  const normalizedCode = code.trim();
  const res = await apiClient.get(`public/document-verifications/${encodeURIComponent(normalizedCode)}/`);

  const payload = isRecord(res.data) && "data" in res.data
    ? (res.data.data as unknown)
    : res.data;

  return payload as PublicDocumentVerificationSummary;
};


export const getDocumentRelationMatrixApi = async (): Promise<FormalRelationshipMatrix> => {
  const res = await apiClient.get("document-definitions/relation-matrix/");
  return unwrapResponse<FormalRelationshipMatrix>(res.data);
};

export const getDocumentWorkflowGuideApi = async (
  code: string,
): Promise<DocumentWorkflowGuide> => {
  const res = await apiClient.get(`document-definitions/${encodeURIComponent(code)}/workflow/`);
  return unwrapResponse<DocumentWorkflowGuide>(res.data);
};

export const getDocumentRelationshipGuideApi = async (
  id: string,
): Promise<DocumentWorkflowGuide> => {
  const res = await apiClient.get(`documents/${id}/relationship-guide/`);
  return unwrapResponse<DocumentWorkflowGuide>(res.data);
};

export type UniversalDocxImportResponse =
  | { kind: "exact"; document: Record<string, unknown>; sha256: string }
  | { kind: "word"; content: Record<string, unknown>; pageSetup?: Record<string, unknown> | null };

export const importUniversalDocxApi = async (file: File): Promise<UniversalDocxImportResponse> => {
  const formData = new FormData();
  formData.append("file", file);
  const response = await apiClient.post("documents/universal-docx-import/", formData, {
    headers: { "Content-Type": "multipart/form-data" },
  });
  return response.data as UniversalDocxImportResponse;
};

export const exportUniversalDocxBlobApi = async (documentId: string): Promise<Blob> => {
  const response = await apiClient.post(`documents/${encodeURIComponent(documentId)}/universal-docx-export/`, undefined, {
    responseType: "blob",
  });
  return response.data as Blob;
};
