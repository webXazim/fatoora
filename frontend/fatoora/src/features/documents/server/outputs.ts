import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { normalizeBackendError, type BackendRequestError } from "../../../app/backend/errors";
import { useBackendRuntime } from "../../../app/backend/runtime.helpers";
import {
  deleteDocumentAttachmentApi,
  downloadDocumentArtifactBlobApi,
  downloadDocumentAttachmentBlobApi,
  generateDocumentOutputApi,
  getDocumentArtifactsApi,
  getDocumentCustomerDeliveryHistoryApi,
  getDocumentUploadPolicyApi,
  sendDocumentCustomerDeliveryApi,
  uploadDocumentAttachmentsApi,
  updateDocumentAttachmentAccessApi,
} from "../api";
import type {
  Document,
  DocumentArtifact,
  DocumentAttachment,
  DocumentCustomerDeliveryHistory,
  DocumentCustomerDeliveryPayload,
  DocumentCustomerDeliveryResult,
  DocumentUploadPolicy,
  PreviewDocumentFormat,
} from "../types";

const UUID_RE = /^[0-9a-f]{8}-[0-9a-f]{4}-[1-5][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/i;

function artifactHasRecipientAttachmentStaleness(artifact: DocumentArtifact): boolean {
  const value = artifact.metadata?.recipient_attachment_state_stale;
  return value === true || value === 1 || value === "1" || value === "true";
}

function newestByKind(artifacts: DocumentArtifact[], kind: PreviewDocumentFormat): DocumentArtifact | null {
  const matching = artifacts.filter((artifact) => {
    if (String(artifact.kind || "").toLowerCase() !== kind) return false;
    if (kind === "pdf" && artifactHasRecipientAttachmentStaleness(artifact)) return false;
    return true;
  });
  return matching.sort((a, b) => Number(b.version || 0) - Number(a.version || 0))[0] ?? null;
}

function normalizeMutationError(error: unknown): BackendRequestError {
  return normalizeBackendError(error);
}

export type GeneralDocumentDeliveryEvent = {
  id?: string;
  status?: string;
  status_label?: string;
  recipient_email?: string;
  recipient_name?: string;
  created_at?: string;
  delivery_id?: string;
};

export function useGeneralDocumentOutputs(document?: Document) {
  const runtime = useBackendRuntime();
  const queryClient = useQueryClient();
  const documentId = document?.id ?? "";
  const enabled = runtime.mode === "server" && Boolean(runtime.businessId && UUID_RE.test(runtime.businessId)) && Boolean(documentId);

  const artifactsQuery = useQuery<DocumentArtifact[], BackendRequestError>({
    queryKey: ["documents-output-artifacts", runtime.businessId, documentId],
    enabled,
    refetchInterval: enabled ? 30_000 : false,
    refetchOnWindowFocus: true,
    queryFn: async () => {
      try { return await getDocumentArtifactsApi(documentId); }
      catch (error) { throw normalizeMutationError(error); }
    },
  });

  const uploadPolicyQuery = useQuery<DocumentUploadPolicy, BackendRequestError>({
    queryKey: ["documents-upload-policy", runtime.businessId],
    enabled,
    staleTime: 5 * 60 * 1000,
    queryFn: async () => {
      try { return await getDocumentUploadPolicyApi(); }
      catch (error) { throw normalizeMutationError(error); }
    },
  });

  const deliveryHistoryQuery = useQuery<DocumentCustomerDeliveryHistory, BackendRequestError>({
    queryKey: ["documents-customer-delivery-history", runtime.businessId, documentId],
    enabled,
    refetchInterval: enabled ? 15_000 : false,
    refetchOnWindowFocus: true,
    queryFn: async () => {
      try { return await getDocumentCustomerDeliveryHistoryApi(documentId); }
      catch (error) { throw normalizeMutationError(error); }
    },
  });

  async function invalidateOutputs(nextDocument?: Document) {
    if (nextDocument) {
      queryClient.setQueryData(["document", runtime.businessId || "no-business", nextDocument.id], nextDocument);
    }
    await Promise.all([
      queryClient.invalidateQueries({ queryKey: ["documents-output-artifacts", runtime.businessId, documentId] }),
      queryClient.invalidateQueries({ queryKey: ["documents-customer-delivery-history", runtime.businessId, documentId] }),
      queryClient.invalidateQueries({ queryKey: ["backend", runtime.businessId, "documents"] }),
      queryClient.invalidateQueries({ queryKey: ["documents"] }),
      queryClient.invalidateQueries({ queryKey: ["document"] }),
    ]);
  }

  const generateMutation = useMutation<Awaited<ReturnType<typeof generateDocumentOutputApi>>, BackendRequestError, PreviewDocumentFormat>({
    mutationFn: async (format) => {
      try { return await generateDocumentOutputApi(documentId, format, document?.updated_at); }
      catch (error) { throw normalizeMutationError(error); }
    },
    onSuccess: async (result) => { await invalidateOutputs(result.document); },
  });

  const uploadMutation = useMutation<Document, BackendRequestError, { files: File[]; publicVisible: boolean }>({
    mutationFn: async ({ files, publicVisible }) => {
      try { return await uploadDocumentAttachmentsApi(documentId, files, publicVisible); }
      catch (error) { throw normalizeMutationError(error); }
    },
    onSuccess: async (nextDocument) => { await invalidateOutputs(nextDocument); },
  });

  const updateAttachmentAccessMutation = useMutation<Document, BackendRequestError, { attachmentId: string; shareWithRecipient: boolean }>({
    mutationFn: async ({ attachmentId, shareWithRecipient }) => {
      try { return await updateDocumentAttachmentAccessApi(documentId, attachmentId, shareWithRecipient); }
      catch (error) { throw normalizeMutationError(error); }
    },
    onSuccess: async (nextDocument) => { await invalidateOutputs(nextDocument); },
  });

  const removeAttachmentMutation = useMutation<Document, BackendRequestError, string>({
    mutationFn: async (attachmentId) => {
      try { return await deleteDocumentAttachmentApi(documentId, attachmentId); }
      catch (error) { throw normalizeMutationError(error); }
    },
    onSuccess: async (nextDocument) => { await invalidateOutputs(nextDocument); },
  });

  const downloadArtifactMutation = useMutation<Blob, BackendRequestError, string>({
    mutationFn: async (artifactId) => {
      try { return await downloadDocumentArtifactBlobApi(documentId, artifactId); }
      catch (error) { throw normalizeMutationError(error); }
    },
  });

  const downloadAttachmentMutation = useMutation<Blob, BackendRequestError, string>({
    mutationFn: async (attachmentId) => {
      try { return await downloadDocumentAttachmentBlobApi(documentId, attachmentId); }
      catch (error) { throw normalizeMutationError(error); }
    },
  });

  const deliveryMutation = useMutation<DocumentCustomerDeliveryResult, BackendRequestError, DocumentCustomerDeliveryPayload>({
    mutationFn: async (payload) => {
      try { return await sendDocumentCustomerDeliveryApi(documentId, { ...payload, include_xml: false }); }
      catch (error) { throw normalizeMutationError(error); }
    },
    onSuccess: async () => { await invalidateOutputs(); },
  });

  const artifacts = artifactsQuery.data ?? [];
  const latestPdf = newestByKind(artifacts, "pdf");
  const latestDocx = newestByKind(artifacts, "docx");
  const attachments = (document?.attachments ?? []) as DocumentAttachment[];
  const history = (deliveryHistoryQuery.data?.events ?? []) as GeneralDocumentDeliveryEvent[];
  const status = String(document?.status ?? "").toLowerCase();
  const canDeliver = Boolean(latestPdf && !["cancelled", "void"].includes(status));

  return {
    enabled,
    artifacts,
    latestPdf,
    latestDocx,
    attachments,
    uploadPolicy: uploadPolicyQuery.data ?? null,
    deliveryHistory: history,
    canDeliver,
    generate: (format: PreviewDocumentFormat) => generateMutation.mutateAsync(format),
    uploadAttachments: (files: File[], publicVisible = true) => uploadMutation.mutateAsync({ files, publicVisible }),
    updateAttachmentAccess: (attachmentId: string, shareWithRecipient: boolean) => updateAttachmentAccessMutation.mutateAsync({ attachmentId, shareWithRecipient }),
    removeAttachment: (attachmentId: string) => removeAttachmentMutation.mutateAsync(attachmentId),
    downloadArtifact: (artifactId: string) => downloadArtifactMutation.mutateAsync(artifactId),
    downloadAttachment: (attachmentId: string) => downloadAttachmentMutation.mutateAsync(attachmentId),
    sendToCustomer: (payload: DocumentCustomerDeliveryPayload) => deliveryMutation.mutateAsync(payload),
    refetch: async () => {
      generateMutation.reset(); uploadMutation.reset(); updateAttachmentAccessMutation.reset(); removeAttachmentMutation.reset(); downloadArtifactMutation.reset(); downloadAttachmentMutation.reset(); deliveryMutation.reset();
      await Promise.all([artifactsQuery.refetch(), uploadPolicyQuery.refetch(), deliveryHistoryQuery.refetch()]);
    },
    generating: generateMutation.isPending,
    generatingFormat: generateMutation.variables ?? null,
    uploading: uploadMutation.isPending,
    updatingAttachmentAccess: updateAttachmentAccessMutation.isPending,
    removingAttachment: removeAttachmentMutation.isPending,
    downloading: downloadArtifactMutation.isPending || downloadAttachmentMutation.isPending,
    sending: deliveryMutation.isPending,
    error: artifactsQuery.error ?? uploadPolicyQuery.error ?? deliveryHistoryQuery.error ?? generateMutation.error ?? uploadMutation.error ?? updateAttachmentAccessMutation.error ?? removeAttachmentMutation.error ?? downloadArtifactMutation.error ?? downloadAttachmentMutation.error ?? deliveryMutation.error ?? null,
  };
}
