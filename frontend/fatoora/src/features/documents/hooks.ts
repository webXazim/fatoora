import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { getCurrentBusinessId } from "../../api/client";
import {
  bootstrapDocumentSequencesApi,
  createAndGenerateDocumentApi,
  createBusinessAccountApi,
  createBusinessPartyApi,
  createCreditNoteFromInvoiceApi,
  createCorrectedInvoiceApi,
  createRelatedDocumentDraftApi,
  createZatcaPhase2CopyApi,
  createDebitNoteFromInvoiceApi,
  createPaymentVoucherFromDocumentApi,
  createReceiptVoucherFromDocumentApi,
  deleteDocumentAttachmentApi,
  archiveDocumentApi,
  createDocumentApi,
  createDocumentSequenceApi,
  deleteBusinessAccountApi,
  deleteBusinessPartyApi,
  deleteDocumentApi,
  downloadDocumentBlobApi,
  fetchDocumentBlobByUrlApi,
  generateDocumentApi,
  generatePhase2PdfAfterSubmissionApi,
  getBusinessFinanceSummaryApi,
  getFinanceEntriesApi,
  getFinanceSummaryApi,
  getBusinessAccountApi,
  getBusinessAccountsApi,
  getBusinessPartiesApi,
  getBusinessPartyApi,
  getDocumentApi,
  getDocumentActionAccessApi,
  getDocumentDefinitionApi,
  getDocumentDefinitionsApi,
  getDocumentRelatedActionsApi,
  getDocumentRelationMatrixApi,
  getDocumentRelationshipGuideApi,
  getDocumentUploadPolicyApi,
  getDocumentWorkflowGuideApi,
  getDocumentSequencesApi,
  getDocumentsApi,
  getDocumentUiSchemaApi,
  getPhase2CustomerDeliveryHistoryApi,
  getPublicDocumentVerificationApi,
  getRelatedDocumentPrefillApi,
  issueDocumentApi,
  previewDocumentBlobApi,
  previewNextDocumentSequenceNumberApi,
  reverseInvoiceApi,
  retryPhase2ReportingApi,
  sendPhase2CustomerDeliveryApi,
  updateBusinessAccountApi,
  updateBusinessPartyApi,
  updateDocumentApi,
  updateDocumentSequenceApi,
  uploadDocumentAttachmentsApi,
} from "./api";
import type {
  BusinessAccountPayload,
  BusinessPartyListParams,
  BusinessPartyPayload,
  CreateAndGeneratePayload,
  CreateDocumentCorrectionPayload,
  CreateDocumentPayload,
  CreateZatcaPhase2CopyPayload,
  DocumentDefinitionListParams,
  DocumentListParams,
  DocumentSequencePayload,
  DocumentUiSchemaParams,
  FinanceEntryListParams,
  GenerateDocumentPayload,
  IssueDocumentPayload,
  Phase2CustomerDeliveryPayload,
  PreviewDocumentFormat,
  UpdateDocumentPayload,
} from "./types";

import { invalidateDocumentReadModels } from "./server/cache";

function invalidateDocumentCollections(
  queryClient: ReturnType<typeof useQueryClient>,
) {
  queryClient.invalidateQueries({ queryKey: ["documents"] });
  void invalidateDocumentReadModels(queryClient, getBusinessScopedKey());
}

function invalidateBusinessPartyCollections(
  queryClient: ReturnType<typeof useQueryClient>,
) {
  queryClient.invalidateQueries({ queryKey: ["business-parties"] });
}

function invalidateBusinessAccountCollections(
  queryClient: ReturnType<typeof useQueryClient>,
) {
  queryClient.invalidateQueries({ queryKey: ["business-accounts"] });
}

function invalidateDocumentSequenceCollections(
  queryClient: ReturnType<typeof useQueryClient>,
) {
  queryClient.invalidateQueries({ queryKey: ["document-sequences"] });
}

function invalidateFinanceCollections(
  queryClient: ReturnType<typeof useQueryClient>,
) {
  queryClient.invalidateQueries({ queryKey: ["finance-summary"] });
  queryClient.invalidateQueries({ queryKey: ["business-finance-summary"] });
  queryClient.invalidateQueries({ queryKey: ["finance-entries"] });
}

function getBusinessScopedKey(): string {
  return getCurrentBusinessId() || "no-business";
}

export const useDocumentDefinitions = (params?: DocumentDefinitionListParams) =>
  useQuery({
    queryKey: ["document-definitions", getBusinessScopedKey(), params ?? {}],
    queryFn: () => getDocumentDefinitionsApi(params),
    staleTime: 60 * 1000,
  });

export const useDocumentDefinition = (code?: string) =>
  useQuery({
    queryKey: ["document-definition", code],
    queryFn: () => getDocumentDefinitionApi(code as string),
    enabled: Boolean(code),
  });

export const useDocumentRelationMatrix = () =>
  useQuery({
    queryKey: ["document-relation-matrix"],
    queryFn: getDocumentRelationMatrixApi,
  });

export const useDocumentWorkflowGuide = (code?: string) =>
  useQuery({
    queryKey: ["document-workflow-guide", code],
    queryFn: () => getDocumentWorkflowGuideApi(code as string),
    enabled: Boolean(code),
  });

export const useDocumentRelationshipGuide = (id?: string) =>
  useQuery({
    queryKey: ["document-relationship-guide", getBusinessScopedKey(), id],
    queryFn: () => getDocumentRelationshipGuideApi(id as string),
    enabled: Boolean(id),
  });

export const useDocumentUiSchema = (
  code?: string,
  params?: DocumentUiSchemaParams,
) =>
  useQuery({
    queryKey: ["document-ui-schema", code, params ?? {}],
    queryFn: () => getDocumentUiSchemaApi(code as string, params),
    enabled: Boolean(code),
  });

export const useDocuments = (params?: DocumentListParams) =>
  useQuery({
    queryKey: ["documents", getBusinessScopedKey(), params ?? {}],
    queryFn: () => getDocumentsApi(params),
  });

export const useDocument = (id?: string) =>
  useQuery({
    queryKey: ["document", getBusinessScopedKey(), id],
    queryFn: () => getDocumentApi(id as string),
    enabled: Boolean(id),
  });

export const useDocumentUploadPolicy = () =>
  useQuery({
    queryKey: ["document-upload-policy", getBusinessScopedKey()],
    queryFn: getDocumentUploadPolicyApi,
    staleTime: 5 * 60 * 1000,
  });

export const useDocumentActionAccess = (
  documentCode?: string,
  workspace?: "general" | "phase2",
) =>
  useQuery({
    queryKey: ["document-action-access", getBusinessScopedKey(), documentCode || "", workspace || "general"],
    queryFn: () => getDocumentActionAccessApi(documentCode, undefined, workspace),
    enabled: Boolean(documentCode),
    staleTime: 60 * 1000,
    retry: false,
  });
export const useDocumentRelatedActions = (id?: string) =>
  useQuery({
    queryKey: ["document-related-actions", getBusinessScopedKey(), id],
    queryFn: () => getDocumentRelatedActionsApi(id as string),
    enabled: Boolean(id),
  });

export const useRelatedDocumentPrefill = (
  id?: string,
  targetDocumentCode?: string,
  enabled = false,
) =>
  useQuery({
    queryKey: [
      "document-related-prefill",
      getBusinessScopedKey(),
      id,
      targetDocumentCode,
    ],
    queryFn: () =>
      getRelatedDocumentPrefillApi(id as string, targetDocumentCode as string),
    enabled: Boolean(enabled && id && targetDocumentCode),
    retry: false,
  });


export const useBusinessParties = (params?: BusinessPartyListParams) =>
  useQuery({
    queryKey: ["business-parties", getBusinessScopedKey(), params ?? {}],
    queryFn: () => getBusinessPartiesApi(params),
  });

export const useBusinessParty = (id?: string) =>
  useQuery({
    queryKey: ["business-party", getBusinessScopedKey(), id],
    queryFn: () => getBusinessPartyApi(id as string),
    enabled: Boolean(id),
  });

export const useBusinessAccounts = (enabled = true) =>
  useQuery({
    queryKey: ["business-accounts"],
    queryFn: getBusinessAccountsApi,
    enabled,
  });

export const useBusinessAccount = (id?: string) =>
  useQuery({
    queryKey: ["business-account", id],
    queryFn: () => getBusinessAccountApi(id as string),
    enabled: Boolean(id),
  });

export const useDocumentSequences = () =>
  useQuery({
    queryKey: ["document-sequences", getBusinessScopedKey()],
    queryFn: getDocumentSequencesApi,
  });

export const useFinanceSummary = (
  params?: Pick<FinanceEntryListParams, "workspace" | "phase2Lane">,
) =>
  useQuery({
    queryKey: ["finance-summary", getBusinessScopedKey(), params ?? {}],
    queryFn: () => getFinanceSummaryApi(params),
  });

export const useBusinessFinanceSummary = (enabled = true) =>
  useQuery({
    queryKey: ["business-finance-summary", getBusinessScopedKey()],
    queryFn: getBusinessFinanceSummaryApi,
    enabled,
  });

export const useFinanceEntries = (params?: FinanceEntryListParams) =>
  useQuery({
    queryKey: ["finance-entries", getBusinessScopedKey(), params ?? {}],
    queryFn: () => getFinanceEntriesApi(params),
  });


export const useCreateBusinessParty = () => {
  const queryClient = useQueryClient();

  return useMutation({
    mutationFn: (payload: BusinessPartyPayload) =>
      createBusinessPartyApi(payload),
    onSuccess: (party) => {
      invalidateBusinessPartyCollections(queryClient);
      queryClient.setQueryData(["business-party", getBusinessScopedKey(), party.id], party);
    },
  });
};

export const useUpdateBusinessParty = () => {
  const queryClient = useQueryClient();

  return useMutation({
    mutationFn: ({
      id,
      payload,
    }: {
      id: string;
      payload: Partial<BusinessPartyPayload>;
    }) => updateBusinessPartyApi(id, payload),
    onSuccess: (party, variables) => {
      invalidateBusinessPartyCollections(queryClient);
      queryClient.setQueryData(["business-party", getBusinessScopedKey(), variables.id], party);
    },
  });
};

export const useDeleteBusinessParty = () => {
  const queryClient = useQueryClient();

  return useMutation({
    mutationFn: (id: string) => deleteBusinessPartyApi(id),
    onSuccess: (_, id) => {
      invalidateBusinessPartyCollections(queryClient);
      queryClient.removeQueries({ queryKey: ["business-party", getBusinessScopedKey(), id] });
    },
  });
};

export const useCreateBusinessAccount = () => {
  const queryClient = useQueryClient();

  return useMutation({
    mutationFn: (payload: BusinessAccountPayload) =>
      createBusinessAccountApi(payload),
    onSuccess: (business) => {
      invalidateBusinessAccountCollections(queryClient);
      queryClient.setQueryData(["business-account", business.id], business);
    },
  });
};

export const useUpdateBusinessAccount = () => {
  const queryClient = useQueryClient();

  return useMutation({
    mutationFn: ({
      id,
      payload,
    }: {
      id: string;
      payload: Partial<BusinessAccountPayload>;
    }) => updateBusinessAccountApi(id, payload),
    onSuccess: (business, variables) => {
      invalidateBusinessAccountCollections(queryClient);
      queryClient.setQueryData(["business-account", variables.id], business);
    },
  });
};

export const useDeleteBusinessAccount = () => {
  const queryClient = useQueryClient();

  return useMutation({
    mutationFn: (id: string) => deleteBusinessAccountApi(id),
    onSuccess: (_, id) => {
      invalidateBusinessAccountCollections(queryClient);
      queryClient.removeQueries({ queryKey: ["business-account", id] });
    },
  });
};

export const useCreateDocumentSequence = () => {
  const queryClient = useQueryClient();

  return useMutation({
    mutationFn: (payload: DocumentSequencePayload) => createDocumentSequenceApi(payload),
    onSuccess: () => {
      invalidateDocumentSequenceCollections(queryClient);
    },
  });
};

export const useUpdateDocumentSequence = () => {
  const queryClient = useQueryClient();

  return useMutation({
    mutationFn: ({
      id,
      payload,
    }: {
      id: string;
      payload: Partial<DocumentSequencePayload>;
    }) => updateDocumentSequenceApi(id, payload),
    onSuccess: () => {
      invalidateDocumentSequenceCollections(queryClient);
    },
  });
};

export const useBootstrapDocumentSequences = () => {
  const queryClient = useQueryClient();

  return useMutation({
    mutationFn: (definitionCodes?: string[]) => bootstrapDocumentSequencesApi(definitionCodes),
    onSuccess: () => {
      invalidateDocumentSequenceCollections(queryClient);
    },
  });
};

export const usePreviewNextDocumentSequenceNumber = () =>
  useMutation({
    mutationFn: (id: string) => previewNextDocumentSequenceNumberApi(id),
  });

export const useCreateDocument = () => {
  const queryClient = useQueryClient();

  return useMutation({
    mutationFn: (payload: CreateDocumentPayload) => createDocumentApi(payload),
    onSuccess: (document) => {
      invalidateDocumentCollections(queryClient);
      invalidateFinanceCollections(queryClient);
      queryClient.setQueryData(["document", getBusinessScopedKey(), document.id], document);
    },
  });
};

export const useUpdateDocument = () => {
  const queryClient = useQueryClient();

  return useMutation({
    mutationFn: ({
      id,
      payload,
      expectedRevision,
    }: {
      id: string;
      payload: UpdateDocumentPayload;
      expectedRevision?: string;
    }) => updateDocumentApi(id, payload, expectedRevision),
    onSuccess: (document) => {
      invalidateDocumentCollections(queryClient);
      invalidateFinanceCollections(queryClient);
      queryClient.setQueryData(["document", getBusinessScopedKey(), document.id], document);
    },
  });
};

export const useUploadDocumentAttachments = () => {
  const queryClient = useQueryClient();

  return useMutation({
    mutationFn: ({
      id,
      files,
    }: {
      id: string;
      files: File[];
    }) => uploadDocumentAttachmentsApi(id, files),
    onSuccess: (document) => {
      invalidateDocumentCollections(queryClient);
      queryClient.setQueryData(["document", getBusinessScopedKey(), document.id], document);
    },
  });
};

export const useDeleteDocumentAttachment = () => {
  const queryClient = useQueryClient();

  return useMutation({
    mutationFn: ({
      id,
      attachmentId,
    }: {
      id: string;
      attachmentId: string;
    }) => deleteDocumentAttachmentApi(id, attachmentId),
    onSuccess: (document) => {
      invalidateDocumentCollections(queryClient);
      queryClient.setQueryData(["document", getBusinessScopedKey(), document.id], document);
    },
  });
};

export const useDeleteDocument = () => {
  const queryClient = useQueryClient();

  return useMutation({
    mutationFn: (id: string) => deleteDocumentApi(id),
    onSuccess: (_, id) => {
      invalidateDocumentCollections(queryClient);
      invalidateFinanceCollections(queryClient);
      queryClient.removeQueries({ queryKey: ["document", getBusinessScopedKey(), id] });
    },
  });
};

export const useArchiveDocument = () => {
  const queryClient = useQueryClient();

  return useMutation({
    mutationFn: (id: string) => archiveDocumentApi(id),
    onSuccess: (document) => {
      invalidateDocumentCollections(queryClient);
      invalidateFinanceCollections(queryClient);
      queryClient.setQueryData(["document", getBusinessScopedKey(), document.id], document);
    },
  });
};

export const useGenerateDocument = () => {
  const queryClient = useQueryClient();

  return useMutation({
    mutationFn: ({
      id,
      payload,
    }: {
      id: string;
      payload?: GenerateDocumentPayload;
    }) => generateDocumentApi(id, payload),
    onSuccess: (document) => {
      invalidateDocumentCollections(queryClient);
      invalidateFinanceCollections(queryClient);
      queryClient.setQueryData(["document", getBusinessScopedKey(), document.id], document);
    },
  });
};

export const useIssueDocument = () => {
  const queryClient = useQueryClient();

  return useMutation({
    mutationFn: ({
      id,
      payload,
    }: {
      id: string;
      payload?: IssueDocumentPayload;
    }) => issueDocumentApi(id, payload),
    onSuccess: (document) => {
      invalidateDocumentCollections(queryClient);
      invalidateFinanceCollections(queryClient);
      queryClient.setQueryData(["document", getBusinessScopedKey(), document.id], document);
    },
  });
};

export const useGeneratePhase2PdfAfterSubmission = () => {
  const queryClient = useQueryClient();

  return useMutation({
    mutationFn: (id: string) => generatePhase2PdfAfterSubmissionApi(id),
    onSuccess: (document) => {
      invalidateDocumentCollections(queryClient);
      invalidateFinanceCollections(queryClient);
      queryClient.setQueryData(["document", getBusinessScopedKey(), document.id], document);
    },
  });
};

export const usePreviewDocumentBlob = () =>
  useMutation({
    mutationFn: ({
      id,
      format,
      variant,
      download,
    }: {
      id: string;
      format?: PreviewDocumentFormat;
      variant?: string;
      download?: boolean;
    }) => previewDocumentBlobApi(id, format ?? "pdf", variant, { download }),
  });

export const useDownloadDocumentBlob = () =>
  useMutation({
    mutationFn: ({
      id,
      format,
      variant,
    }: {
      id: string;
      format?: PreviewDocumentFormat;
      variant?: string;
    }) => downloadDocumentBlobApi(id, format ?? "pdf", variant),
  });

export const useFetchDocumentBlobByUrl = () =>
  useMutation({
    mutationFn: (url: string) => fetchDocumentBlobByUrlApi(url),
  });


export const useCreateZatcaPhase2Copy = () => {
  const queryClient = useQueryClient();

  return useMutation({
    mutationFn: ({
      id,
      payload,
    }: {
      id: string;
      payload: CreateZatcaPhase2CopyPayload;
    }) => createZatcaPhase2CopyApi(id, payload),
    onSuccess: (document, variables) => {
      invalidateDocumentCollections(queryClient);
      invalidateFinanceCollections(queryClient);
      queryClient.invalidateQueries({ queryKey: ["zatca"] });
      queryClient.invalidateQueries({
        queryKey: ["document-related-actions", getBusinessScopedKey(), variables.id],
      });
      queryClient.setQueryData(["document", getBusinessScopedKey(), document.id], document);
    },
  });
};

export const useCreateCreditNoteFromInvoice = () => {
  const queryClient = useQueryClient();

  return useMutation({
    mutationFn: ({
      id,
      payload,
    }: {
      id: string;
      payload?: CreateDocumentCorrectionPayload;
    }) => createCreditNoteFromInvoiceApi(id, payload),
    onSuccess: (document) => {
      invalidateDocumentCollections(queryClient);
      invalidateFinanceCollections(queryClient);
      queryClient.setQueryData(["document", getBusinessScopedKey(), document.id], document);
    },
  });
};

export const useCreateDebitNoteFromInvoice = () => {
  const queryClient = useQueryClient();

  return useMutation({
    mutationFn: ({
      id,
      payload,
    }: {
      id: string;
      payload?: CreateDocumentCorrectionPayload;
    }) => createDebitNoteFromInvoiceApi(id, payload),
    onSuccess: (document) => {
      invalidateDocumentCollections(queryClient);
      invalidateFinanceCollections(queryClient);
      queryClient.setQueryData(["document", getBusinessScopedKey(), document.id], document);
    },
  });
};

export const useCreateCorrectedInvoice = () => {
  const queryClient = useQueryClient();

  return useMutation({
    mutationFn: ({
      id,
      payload,
    }: {
      id: string;
      payload?: CreateDocumentCorrectionPayload;
    }) => createCorrectedInvoiceApi(id, payload),
    onSuccess: (document) => {
      invalidateDocumentCollections(queryClient);
      invalidateFinanceCollections(queryClient);
      queryClient.invalidateQueries({ queryKey: ["zatca"] });
      queryClient.setQueryData(["document", getBusinessScopedKey(), document.id], document);
    },
  });
};

export const useRetryPhase2Reporting = () => {
  const queryClient = useQueryClient();

  return useMutation({
    mutationFn: (id: string) => retryPhase2ReportingApi(id),
    onSuccess: (result, id) => {
      invalidateDocumentCollections(queryClient);
      queryClient.invalidateQueries({ queryKey: ["zatca"] });
      const document = result?.document;
      if (document?.id) {
        queryClient.setQueryData(["document", getBusinessScopedKey(), document.id], document);
      } else {
        queryClient.invalidateQueries({ queryKey: ["document", getBusinessScopedKey(), id] });
      }
    },
  });
};


export const useSendPhase2CustomerDelivery = () => {
  const queryClient = useQueryClient();

  return useMutation({
    mutationFn: ({
      id,
      payload,
    }: {
      id: string;
      payload: Phase2CustomerDeliveryPayload;
    }) => sendPhase2CustomerDeliveryApi(id, payload),
    onSuccess: (_, variables) => {
      invalidateDocumentCollections(queryClient);
      queryClient.invalidateQueries({ queryKey: ["document", getBusinessScopedKey(), variables.id] });
      queryClient.invalidateQueries({ queryKey: ["phase2-customer-delivery-history", getBusinessScopedKey(), variables.id] });
      queryClient.invalidateQueries({ queryKey: ["zatca"] });
    },
  });
};

export const usePhase2CustomerDeliveryHistory = (id?: string) =>
  useQuery({
    queryKey: ["phase2-customer-delivery-history", getBusinessScopedKey(), id],
    queryFn: () => getPhase2CustomerDeliveryHistoryApi(id as string),
    enabled: Boolean(id),
  });

export const useReverseInvoice = () => {
  const queryClient = useQueryClient();

  return useMutation({
    mutationFn: ({
      id,
      payload,
    }: {
      id: string;
      payload?: CreateDocumentCorrectionPayload;
    }) => reverseInvoiceApi(id, payload),
    onSuccess: (document) => {
      invalidateDocumentCollections(queryClient);
      invalidateFinanceCollections(queryClient);
      queryClient.setQueryData(["document", getBusinessScopedKey(), document.id], document);
    },
  });
};


export const useCreateReceiptVoucherFromDocument = () => {
  const queryClient = useQueryClient();

  return useMutation({
    mutationFn: ({ id }: { id: string }) =>
      createReceiptVoucherFromDocumentApi(id),
    onSuccess: (document) => {
      invalidateDocumentCollections(queryClient);
      invalidateFinanceCollections(queryClient);
      queryClient.setQueryData(["document", getBusinessScopedKey(), document.id], document);
    },
  });
};

export const useCreatePaymentVoucherFromDocument = () => {
  const queryClient = useQueryClient();

  return useMutation({
    mutationFn: ({ id }: { id: string }) =>
      createPaymentVoucherFromDocumentApi(id),
    onSuccess: (document) => {
      invalidateDocumentCollections(queryClient);
      invalidateFinanceCollections(queryClient);
      queryClient.setQueryData(["document", getBusinessScopedKey(), document.id], document);
    },
  });
};

export const useCreateRelatedDocumentDraft = () => {
  const queryClient = useQueryClient();

  return useMutation({
    mutationFn: ({
      id,
      payload,
    }: {
      id: string;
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
      };
    }) => createRelatedDocumentDraftApi(id, payload),
    onSuccess: (document, variables) => {
      invalidateDocumentCollections(queryClient);
      invalidateFinanceCollections(queryClient);
      queryClient.invalidateQueries({
        queryKey: ["document-related-actions", getBusinessScopedKey(), variables.id],
      });
      queryClient.setQueryData(["document", getBusinessScopedKey(), document.id], document);
    },
  });
};

export const useCreateAndGenerateDocument = () => {
  const queryClient = useQueryClient();

  return useMutation({
    mutationFn: (payload: CreateAndGeneratePayload) =>
      createAndGenerateDocumentApi(payload),
    onSuccess: (document) => {
      invalidateDocumentCollections(queryClient);
      invalidateFinanceCollections(queryClient);
      queryClient.setQueryData(["document", getBusinessScopedKey(), document.id], document);
    },
  });
};


export const usePublicDocumentVerification = (code?: string) =>
  useQuery({
    queryKey: ["public-document-verification", code],
    queryFn: () => getPublicDocumentVerificationApi(code as string),
    enabled: Boolean(code && code.trim()),
    retry: false,
  });
