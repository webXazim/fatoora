import { useMutation, useQueryClient } from "@tanstack/react-query";

import type { BusinessAccount } from "../../documents/types";
import { createPhase2CorrectionDraftApi, type Phase2CorrectionDraftRequest, type Phase2CorrectionKind } from "./api";

const UUID_RE = /^[0-9a-f]{8}-[0-9a-f]{4}-[1-5][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/i;

export function usePhase2ProductionCorrections(input: {
  enabled: boolean;
  business: BusinessAccount | null;
  sourceDocumentId: string;
}) {
  const queryClient = useQueryClient();
  const businessId = input.business?.id || "";
  const sourceDocumentId = input.sourceDocumentId || "";
  const enabled = input.enabled && UUID_RE.test(businessId) && UUID_RE.test(sourceDocumentId);

  const create = useMutation({
    mutationFn: async (request: Phase2CorrectionDraftRequest & { kind: Phase2CorrectionKind }) => {
      if (!enabled) throw new Error("The controlled Phase 2 correction lifecycle is unavailable.");
      if (!request.reason.trim()) throw new Error("Enter the business reason for this correction before creating the new draft.");
      return createPhase2CorrectionDraftApi(sourceDocumentId, request.kind, request);
    },
    onSuccess: async (document) => {
      queryClient.setQueryData(["zatca", businessId, "phase2-production-document-detail", document.id], { document, record: null });
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: ["zatca", businessId, "phase2-production-documents"] }),
        queryClient.invalidateQueries({ queryKey: ["zatca", businessId, "phase2-production-document-detail", sourceDocumentId] }),
        queryClient.invalidateQueries({ queryKey: ["zatca", businessId, "phase2-production-operations"] }),
      ]);
    },
  });

  return { enabled, create };
}
