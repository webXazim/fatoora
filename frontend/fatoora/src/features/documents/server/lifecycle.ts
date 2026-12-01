import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { createBackendQuery, backendQueryKey } from "../../../app/backend/query";
import { useBackendRuntime } from "../../../app/backend/runtime.helpers";
import { normalizeBackendError, type BackendRequestError } from "../../../app/backend/errors";
import {
  archiveDocumentApi,
  createRelatedDocumentDraftApi,
  deleteDocumentApi,
  issueDocumentApi,
  transitionGeneralDocumentApi,
} from "../api";
import type { Document, GeneralDocumentWorkflowState, RelatedDocumentActionsResponse } from "../types";
import { useGeneralDocumentDetail } from "./hooks";

const UUID_RE = /^[0-9a-f]{8}-[0-9a-f]{4}-[1-5][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/i;
const GENERATION_ONLY_GENERAL_CODES = new Set(["vat_invoice", "credit_note", "debit_note"]);

export type GeneralDocumentRelation = {
  id: string;
  from_document: string;
  from_document_number: string;
  to_document: string;
  to_document_number: string;
  relation_type: string;
  notes?: string;
  created_at?: string;
};

export function generalDefinitionToBuilderId(code: string): string {
  const normalized = code.trim().toLowerCase();
  const map: Record<string, string> = {
    vat_invoice: "vat-invoice",
    quotation: "quotation",
    proforma_invoice: "proforma",
    purchase_order: "purchase-order",
    delivery_note: "delivery-note",
    receipt_voucher: "receipt-voucher",
    payment_voucher: "payment-voucher",
    credit_note: "credit-note",
    debit_note: "debit-note",
    service_agreement: "service-agreement",
    universal_document: "universal",
  };
  return map[normalized] ?? normalized.replaceAll("_", "-");
}

export function generalBuilderToDefinitionCode(builderId: string): string {
  const normalized = builderId.trim().toLowerCase();
  const map: Record<string, string> = {
    "vat-invoice": "vat_invoice",
    quotation: "quotation",
    proforma: "proforma_invoice",
    "purchase-order": "purchase_order",
    "delivery-note": "delivery_note",
    "receipt-voucher": "receipt_voucher",
    "payment-voucher": "payment_voucher",
    "credit-note": "credit_note",
    "debit-note": "debit_note",
    "service-agreement": "service_agreement",
    universal: "universal_document",
  };
  return map[normalized] ?? normalized.replaceAll("-", "_");
}

export function useGeneralDocumentLifecycle(documentId?: string) {
  const runtime = useBackendRuntime();
  const queryClient = useQueryClient();
  const enabled = runtime.mode === "server" && Boolean(runtime.businessId && UUID_RE.test(runtime.businessId)) && Boolean(documentId);
  const detailQuery = useGeneralDocumentDetail(documentId);
  const document = detailQuery.data as Document | undefined;
  const safeId = documentId?.trim() || "missing-document";

  const actionsDescriptor = createBackendQuery({
    domain: "documents",
    businessId: runtime.businessId,
    name: "documents.related-actions",
    path: `documents/${encodeURIComponent(safeId)}/related-actions/`,
  });
  const relationsDescriptor = createBackendQuery({
    domain: "documents",
    businessId: runtime.businessId,
    name: "documents.relations",
    path: `documents/${encodeURIComponent(safeId)}/relations/`,
  });

  const workflowStateDescriptor = createBackendQuery({
    domain: "documents",
    businessId: runtime.businessId,
    name: "documents.workflow-state",
    path: `documents/${encodeURIComponent(safeId)}/workflow-state/`,
  });

  const actionsQuery = useQuery<RelatedDocumentActionsResponse, BackendRequestError>({
    queryKey: backendQueryKey(actionsDescriptor),
    enabled,
    queryFn: async ({ signal }) => {
      try { return await runtime.query<RelatedDocumentActionsResponse>(actionsDescriptor, signal); }
      catch (error) { throw normalizeBackendError(error); }
    },
  });
  const relationsQuery = useQuery<GeneralDocumentRelation[], BackendRequestError>({
    queryKey: backendQueryKey(relationsDescriptor),
    enabled,
    queryFn: async ({ signal }) => {
      try { return await runtime.query<GeneralDocumentRelation[]>(relationsDescriptor, signal); }
      catch (error) { throw normalizeBackendError(error); }
    },
  });

  const workflowStateQuery = useQuery<GeneralDocumentWorkflowState, BackendRequestError>({
    queryKey: backendQueryKey(workflowStateDescriptor),
    enabled,
    queryFn: async ({ signal }) => {
      try { return await runtime.query<GeneralDocumentWorkflowState>(workflowStateDescriptor, signal); }
      catch (error) { throw normalizeBackendError(error); }
    },
  });

  const invalidate = async () => {
    if (!runtime.businessId) return;
    await Promise.all([
      queryClient.invalidateQueries({ queryKey: ["backend", runtime.businessId, "documents"] }),
      queryClient.invalidateQueries({ queryKey: ["documents"] }),
      queryClient.invalidateQueries({ queryKey: ["document"] }),
    ]);
  };

  const issueMutation = useMutation<Document, BackendRequestError>({
    mutationFn: async () => {
      if (!document) throw normalizeBackendError(new Error("Document details are not loaded."));
      try { return await issueDocumentApi(document.id, { requested_format: "pdf" }, document.updated_at); }
      catch (error) { throw normalizeBackendError(error); }
    },
    onSuccess: async () => { await invalidate(); },
  });
  const archiveMutation = useMutation<Document, BackendRequestError>({
    mutationFn: async () => {
      if (!document) throw normalizeBackendError(new Error("Document details are not loaded."));
      try { return await archiveDocumentApi(document.id, document.updated_at); }
      catch (error) { throw normalizeBackendError(error); }
    },
    onSuccess: async () => { await invalidate(); },
  });
  const deleteMutation = useMutation<void, BackendRequestError>({
    mutationFn: async () => {
      if (!document) throw normalizeBackendError(new Error("Document details are not loaded."));
      try { return await deleteDocumentApi(document.id, document.updated_at); }
      catch (error) { throw normalizeBackendError(error); }
    },
    onSuccess: async () => { await invalidate(); },
  });
  const relatedMutation = useMutation<Document, BackendRequestError, string>({
    mutationFn: async (targetDocumentCode) => {
      if (!document) throw normalizeBackendError(new Error("Document details are not loaded."));
      try {
        return await createRelatedDocumentDraftApi(document.id, { target_document_code: targetDocumentCode });
      } catch (error) { throw normalizeBackendError(error); }
    },
    onSuccess: async () => { await invalidate(); },
  });

  const transitionMutation = useMutation<Document, BackendRequestError, { targetStatus: string; reason?: string }>({
    mutationFn: async ({ targetStatus, reason }) => {
      if (!document) throw normalizeBackendError(new Error("Document details are not loaded."));
      try { return await transitionGeneralDocumentApi(document.id, targetStatus, document.updated_at, reason); }
      catch (error) { throw normalizeBackendError(error); }
    },
    onSuccess: async () => { await invalidate(); },
  });

  const normalizedStatus = String(document?.status ?? "").toLowerCase();
  const editable = ["draft", "pending_approval", "approved", "rejected"].includes(normalizedStatus) && !document?.is_locked;
  const archived = normalizedStatus === "archived";
  const definitionCode = String(document?.definition_code ?? "").toLowerCase();
  const generationOnly = GENERATION_ONLY_GENERAL_CODES.has(definitionCode);
  const builderIntegrated = true;
  const canEdit = Boolean(document && editable && builderIntegrated);
  const canIssue = Boolean(document && editable && !generationOnly && builderIntegrated);
  const canDelete = Boolean(document && editable);
  const canArchive = Boolean(document && !editable && !archived);

  return {
    enabled,
    document,
    detailQuery,
    actions: actionsQuery.data?.actions ?? [],
    actionsQuery,
    relations: relationsQuery.data ?? [],
    relationsQuery,
    workflowState: workflowStateQuery.data,
    workflowStateQuery,
    allowedTransitions: workflowStateQuery.data?.allowed_transitions ?? [],
    editable,
    archived,
    generationOnly,
    canEdit,
    canIssue,
    canDelete,
    canArchive,
    issue: () => issueMutation.mutateAsync(),
    archive: () => archiveMutation.mutateAsync(),
    deleteDraft: () => deleteMutation.mutateAsync(),
    createRelated: (targetCode: string) => relatedMutation.mutateAsync(targetCode),
    transition: (targetStatus: string, reason?: string) => transitionMutation.mutateAsync({ targetStatus, reason }),
    issuing: issueMutation.isPending,
    archiving: archiveMutation.isPending,
    deleting: deleteMutation.isPending,
    creatingRelated: relatedMutation.isPending,
    transitioning: transitionMutation.isPending,
    error: detailQuery.error ?? actionsQuery.error ?? relationsQuery.error ?? workflowStateQuery.error ?? issueMutation.error ?? archiveMutation.error ?? deleteMutation.error ?? relatedMutation.error ?? transitionMutation.error ?? null,
    refetch: async () => {
      issueMutation.reset(); archiveMutation.reset(); deleteMutation.reset(); relatedMutation.reset(); transitionMutation.reset();
      await Promise.all([detailQuery.refetch(), actionsQuery.refetch(), relationsQuery.refetch(), workflowStateQuery.refetch()]);
    },
  };
}
