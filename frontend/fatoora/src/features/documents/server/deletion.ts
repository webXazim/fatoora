import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { getCurrentBusinessId } from "../../../api/client";
import { normalizeBackendError } from "../../../app/backend/errors";
import { useBackendRuntime } from "../../../app/backend/runtime.helpers";
import { deleteDocumentApi } from "../api";
import { invalidateDocumentReadModels } from "./cache";
import { generalDocumentDraftPointerKey } from "./drafts";
import { canChangeGeneralDocument } from "./rowActions";
import type { DocumentReadRow } from "./types";

type DeleteTarget = { row: DocumentReadRow; businessId: string };

export function useGeneralDocumentDeletion() {
  const runtime = useBackendRuntime();
  const queryClient = useQueryClient();
  const [target, setTarget] = useState<DeleteTarget | null>(null);
  const [feedback, setFeedback] = useState("");
  const [feedbackBusinessId, setFeedbackBusinessId] = useState<string | null>(null);
  const [feedbackTone, setFeedbackTone] = useState<"success" | "warning">("success");
  const mutation = useMutation({
    mutationFn: async ({ row, businessId }: DeleteTarget) => {
      if (runtime.mode !== "server" || getCurrentBusinessId() !== businessId || !canChangeGeneralDocument(row)) {
        throw new Error("The business or document state changed. Refresh the document list and try again.");
      }
      if (!row.updatedAt) throw new Error("Refresh the document list before deleting this document.");
      await deleteDocumentApi(row.backendId, row.updatedAt, businessId);
    },
    onSuccess: async (_, { row, businessId }) => {
      const pointerKey = generalDocumentDraftPointerKey(businessId, row.definitionCode);
      if (window.sessionStorage.getItem(pointerKey) === row.backendId) window.sessionStorage.removeItem(pointerKey);
      queryClient.removeQueries({ queryKey: ["document", businessId, row.backendId] });
      queryClient.removeQueries({ queryKey: ["backend", businessId, "documents", "documents.detail"] });
      await Promise.all([
        invalidateDocumentReadModels(queryClient, businessId),
        queryClient.invalidateQueries({ queryKey: ["documents", businessId] }),
      ]);
    },
  });

  async function confirmDelete() {
    if (!target || mutation.isPending || target.businessId !== runtime.businessId) return;
    const confirmed = target;
    setFeedback("");
    setFeedbackBusinessId(confirmed.businessId);
    try {
      await mutation.mutateAsync(confirmed);
      setTarget(null);
      setFeedbackTone("success");
      setFeedback(`${confirmed.row.type} ${confirmed.row.number} deleted.`);
    } catch (error) {
      setTarget(null);
      setFeedbackTone("warning");
      setFeedback(normalizeBackendError(error).message || "The document could not be deleted.");
      await invalidateDocumentReadModels(queryClient, confirmed.businessId);
    }
  }

  return {
    selected: target && target.businessId === runtime.businessId ? target.row : null,
    requestDelete: (row: DocumentReadRow) => {
      if (runtime.mode === "server" && runtime.businessId && canChangeGeneralDocument(row) && !mutation.isPending) {
        setTarget({ row, businessId: runtime.businessId });
      }
    },
    cancelDelete: () => { if (!mutation.isPending) setTarget(null); },
    confirmDelete,
    busy: mutation.isPending,
    feedback: feedbackBusinessId === runtime.businessId ? feedback : "",
    feedbackTone,
    dismissFeedback: () => setFeedback(""),
  };
}
