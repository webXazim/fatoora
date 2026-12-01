import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { apiClient } from "../../../api/client";
import { createRequestId } from "../../../shared/utils/idempotency";
import type { BusinessAccount, Document } from "../../documents/types";
import type { Phase2DocumentRecord } from "./types";

const UUID_RE = /^[0-9a-f]{8}-[0-9a-f]{4}-[1-5][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/i;

export type Phase2EvidenceManifestFile = {
  name: string;
  content_type?: string;
  size_bytes?: number;
  sha256?: string;
};

export type Phase2EvidenceManifest = {
  generated_at?: string;
  record?: Record<string, unknown>;
  frozen_snapshot?: Record<string, unknown> | null;
  attempts?: Array<Record<string, unknown>>;
  files?: Phase2EvidenceManifestFile[];
  security?: Record<string, unknown>;
  artifact_integrity?: Record<string, unknown>;
  pdf_policy?: Record<string, unknown>;
  archive_rules?: Record<string, unknown>;
};

export type Phase2DeliveryPayload = {
  recipient_email?: string;
  recipient_name?: string;
  message?: string;
  include_xml?: boolean;
  dry_run?: boolean;
};

export type Phase2DeliveryReceipt = {
  delivery_id?: string;
  status?: string;
  status_label?: string;
  recipient?: { email?: string; name?: string };
  links?: { pdf_url?: string; xml_url?: string | null; page_url?: string | null; expires_in_seconds?: number; expires_in_label?: string };
  email_sent?: boolean;
  message?: string;
  sent_at?: string | null;
  preview?: { subject?: string; text_body?: string; customer_page_url?: string; document_label?: string; seller_name?: string; expires_in_label?: string } | null;
  engine_job_id?: string | null;
};

export type Phase2DeliveryHistory = {
  document_id?: string;
  events?: Array<Record<string, unknown>>;
};

export type Phase2Download = { blob: Blob; filename: string };
export type Phase2PdfOutput = { document: Document; artifactId: string };

type RuntimeGenerationStatus = {
  job_id?: string;
  job_state?: string;
  run_status?: string;
  artifact_id?: string | null;
  error_code?: string;
  error_message?: string;
};

function unwrap<T>(payload: unknown): T {
  if (payload && typeof payload === "object" && "data" in payload) {
    const data = (payload as { data?: unknown }).data;
    if (data !== undefined) return data as T;
  }
  return payload as T;
}

function responseFilename(value: unknown, fallback: string): string {
  const header = String(value || "");
  const utf = header.match(/filename\*=UTF-8''([^;]+)/i)?.[1];
  if (utf) {
    try { return decodeURIComponent(utf.replace(/^"|"$/g, "")); } catch { /* use plain filename */ }
  }
  const plain = header.match(/filename="?([^";]+)"?/i)?.[1];
  return String(plain || fallback).trim() || fallback;
}

async function getDocumentDirect(documentId: string): Promise<Document> {
  const response = await apiClient.get(`documents/${encodeURIComponent(documentId)}/`);
  return unwrap<Document>(response.data);
}

export async function generatePhase2CustomerPdfApi(documentId: string): Promise<Phase2PdfOutput> {
  const response = await apiClient.post(
    `documents/${encodeURIComponent(documentId)}/phase2-generate-pdf/`,
    { requested_format: "pdf" },
    { headers: { "Idempotency-Key": createRequestId("phase2-customer-pdf") } },
  );
  const payload = response.data && typeof response.data === "object" ? response.data as Record<string, unknown> : {};
  const runtime = payload.runtime_generation && typeof payload.runtime_generation === "object" ? payload.runtime_generation as Record<string, unknown> : {};
  const jobId = String(runtime.job_id || "");
  if (!UUID_RE.test(jobId)) throw new Error("The Phase 2 PDF service did not return a durable generation job.");

  const deadline = Date.now() + 120_000;
  let status: RuntimeGenerationStatus | null = null;
  while (Date.now() < deadline) {
    const statusResponse = await apiClient.get(`generation/jobs/${encodeURIComponent(jobId)}/`, { params: { wait_ms: 5000 } });
    status = unwrap<RuntimeGenerationStatus>(statusResponse.data);
    const jobState = String(status?.job_state || "").toLowerCase();
    const runState = String(status?.run_status || "").toLowerCase();
    if (jobState === "succeeded" || runState === "succeeded") break;
    if (["failed", "cancelled"].includes(jobState) || ["failed", "cancelled"].includes(runState)) {
      throw new Error(status?.error_message || status?.error_code || "Phase 2 customer PDF generation failed.");
    }
  }
  const artifactId = String(status?.artifact_id || "");
  if (!UUID_RE.test(artifactId)) throw new Error(status?.error_message || "Phase 2 customer PDF generation timed out before an artifact was produced.");
  return { document: await getDocumentDirect(documentId), artifactId };
}

export async function downloadPhase2PdfApi(documentId: string, artifactId: string): Promise<Phase2Download> {
  const response = await apiClient.get(`documents/${encodeURIComponent(documentId)}/download/`, {
    params: { artifact_id: artifactId },
    responseType: "blob",
  });
  return {
    blob: response.data as Blob,
    filename: responseFilename(response.headers["content-disposition"], `phase2-${documentId}.pdf`),
  };
}

export async function downloadPhase2OfficialXmlApi(documentId: string): Promise<Phase2Download> {
  const response = await apiClient.get(`documents/${encodeURIComponent(documentId)}/zatca-xml/`, { responseType: "blob" });
  return {
    blob: response.data as Blob,
    filename: responseFilename(response.headers["content-disposition"], `zatca-${documentId}.xml`),
  };
}

export async function getPhase2EvidenceManifestApi(recordId: string): Promise<Phase2EvidenceManifest> {
  const response = await apiClient.get(`zatca/document-records/${encodeURIComponent(recordId)}/evidence-manifest/`);
  return response.data as Phase2EvidenceManifest;
}

async function downloadPhase2EvidencePackApi(recordId: string): Promise<Phase2Download> {
  const response = await apiClient.get(`zatca/document-records/${encodeURIComponent(recordId)}/download-evidence-pack/`, { responseType: "blob" });
  return {
    blob: response.data as Blob,
    filename: responseFilename(response.headers["content-disposition"], `zatca-evidence-${recordId}.zip`),
  };
}

export async function getPhase2DeliveryHistoryApi(documentId: string): Promise<Phase2DeliveryHistory> {
  const response = await apiClient.get(`documents/${encodeURIComponent(documentId)}/delivery-history/`);
  return unwrap<Phase2DeliveryHistory>(response.data);
}

export async function sendPhase2DeliveryApi(documentId: string, payload: Phase2DeliveryPayload): Promise<Phase2DeliveryReceipt> {
  const response = await apiClient.post(
    `documents/${encodeURIComponent(documentId)}/send-to-customer/`,
    {
      recipient_email: String(payload.recipient_email || "").trim(),
      recipient_name: String(payload.recipient_name || "").trim(),
      message: String(payload.message || "").trim(),
      include_xml: payload.include_xml !== false,
      dry_run: payload.dry_run === true,
    },
    { headers: { "Idempotency-Key": createRequestId(payload.dry_run ? "phase2-delivery-preview" : "phase2-customer-delivery") } },
  );
  return unwrap<Phase2DeliveryReceipt>(response.data);
}

export function usePhase2ProductionOutputs(input: {
  enabled: boolean;
  business: BusinessAccount | null;
  document: Document;
  record: Phase2DocumentRecord | null;
  canViewEvidence: boolean;
  canDownloadEvidence: boolean;
  canManageDelivery: boolean;
}) {
  const queryClient = useQueryClient();
  const businessId = input.business?.id || "";
  const documentId = input.document.id || "";
  const recordId = input.record?.id || "";
  const enabled = input.enabled && UUID_RE.test(businessId) && UUID_RE.test(documentId);

  const evidence = useQuery({
    queryKey: ["zatca", businessId, "phase2-production-evidence-manifest", recordId || "none"],
    queryFn: () => getPhase2EvidenceManifestApi(recordId),
    enabled: enabled && input.canViewEvidence && UUID_RE.test(recordId),
    staleTime: 15_000,
    refetchOnWindowFocus: true,
  });

  const deliveryHistory = useQuery({
    queryKey: ["zatca", businessId, "phase2-production-delivery-history", documentId],
    queryFn: () => getPhase2DeliveryHistoryApi(documentId),
    enabled: enabled && input.canManageDelivery,
    staleTime: 10_000,
    refetchOnWindowFocus: true,
  });

  const generatePdf = useMutation({
    mutationFn: () => generatePhase2CustomerPdfApi(documentId),
    onSuccess: async (result) => {
      queryClient.setQueryData(["zatca", businessId, "phase2-production-document-detail", documentId], (current: unknown) => {
        if (!current || typeof current !== "object") return current;
        return { ...(current as Record<string, unknown>), document: result.document };
      });
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: ["zatca", businessId, "phase2-production-document-detail", documentId] }),
        queryClient.invalidateQueries({ queryKey: ["zatca", businessId, "phase2-production-documents"] }),
      ]);
    },
  });

  const downloadPdf = useMutation({ mutationFn: (artifactId: string) => downloadPhase2PdfApi(documentId, artifactId) });
  const downloadXml = useMutation({ mutationFn: () => downloadPhase2OfficialXmlApi(documentId) });
  const downloadEvidence = useMutation({
    mutationFn: () => {
      if (!input.canDownloadEvidence || !UUID_RE.test(recordId)) throw new Error("The backend policy does not allow this user to download the Phase 2 evidence pack.");
      return downloadPhase2EvidencePackApi(recordId);
    },
  });
  const previewDelivery = useMutation({ mutationFn: (payload: Omit<Phase2DeliveryPayload, "dry_run">) => sendPhase2DeliveryApi(documentId, { ...payload, dry_run: true }) });
  const sendDelivery = useMutation({
    mutationFn: (payload: Omit<Phase2DeliveryPayload, "dry_run">) => sendPhase2DeliveryApi(documentId, { ...payload, dry_run: false }),
    onSuccess: async () => {
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: ["zatca", businessId, "phase2-production-delivery-history", documentId] }),
        queryClient.invalidateQueries({ queryKey: ["zatca", businessId, "phase2-production-document-detail", documentId] }),
      ]);
    },
  });

  return { enabled, evidence, deliveryHistory, generatePdf, downloadPdf, downloadXml, downloadEvidence, previewDelivery, sendDelivery };
}
