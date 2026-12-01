import { useInfiniteQuery } from "@tanstack/react-query";
import { useMemo } from "react";

import { BackendRequestError, normalizeBackendError } from "../../../app/backend/errors";
import { backendQueryKey, createBackendQuery } from "../../../app/backend/query";
import { useBackendRuntime } from "../../../app/backend/runtime.helpers";

const UUID_RE = /^[0-9a-f]{8}-[0-9a-f]{4}-[1-5][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/i;

export type GeneralDocumentReportFilters = {
  dateFrom?: string;
  dateTo?: string;
  definitionCode?: string;
  search?: string;
};

export type GeneralDocumentReportSummary = {
  documents: number;
  vat_documents: number;
  currency_count: number;
  currency?: string | null;
  document_value?: string | null;
  vat_shown?: string | null;
};

export type GeneralDocumentReportRow = {
  id: string;
  document_number: string;
  definition_code: string;
  definition_name: string;
  party_name?: string | null;
  date: string;
  currency: string;
  taxable_amount: string;
  tax_amount: string;
  total_amount: string;
  status: string;
};

export type GeneralDocumentReportPage = {
  summary: GeneralDocumentReportSummary;
  results: GeneralDocumentReportRow[];
  offset: number;
  page_size: number;
  has_more: boolean;
  runtime_owner?: string;
  accounting_effect?: "none" | string;
};

export type GeneralDocumentAuditEvent = {
  id: string;
  action: string;
  target_type: string;
  target_id: string;
  target: string;
  payload?: Record<string, unknown>;
  request_id?: string;
  actor: string;
  created_at: string;
  source: "Documents" | "Generation" | "Attachments" | "Delivery" | string;
};

export type GeneralDocumentAuditPage = {
  events: GeneralDocumentAuditEvent[];
  offset: number;
  page_size: number;
  has_more: boolean;
  runtime_owner?: string;
  read_only?: boolean;
};

function productionEnabled(mode: string, businessId: string | null): boolean {
  return mode === "server" && Boolean(businessId && UUID_RE.test(businessId));
}

export function useGeneralDocumentReport(filters: GeneralDocumentReportFilters) {
  const runtime = useBackendRuntime();
  const enabled = productionEnabled(runtime.mode, runtime.businessId);
  const base = enabled ? createBackendQuery({
    domain: "documents",
    businessId: runtime.businessId,
    name: "documents.report-register",
    path: "documents/report-register/",
    params: {
      date_from: filters.dateFrom || undefined,
      date_to: filters.dateTo || undefined,
      definition_code: filters.definitionCode || undefined,
      search: filters.search?.trim() || undefined,
      limit: 50,
      offset: 0,
    },
  }) : null;
  const query = useInfiniteQuery<GeneralDocumentReportPage, BackendRequestError>({
    queryKey: base ? [...backendQueryKey(base), "infinite"] : ["backend", "pending-business", "documents", "documents.report-register", filters],
    initialPageParam: 0,
    enabled,
    queryFn: async ({ pageParam, signal }) => {
      if (!base) throw new BackendRequestError({ message: "An authoritative business is required before loading Documents reports.", kind: "validation", code: "business_context_required" });
      try {
        return await runtime.query<GeneralDocumentReportPage>(createBackendQuery({
          ...base,
          params: { ...base.params, offset: Number(pageParam) || 0 },
        }), signal);
      } catch (error) {
        throw normalizeBackendError(error);
      }
    },
    getNextPageParam: (page) => page.has_more ? page.offset + page.page_size : undefined,
  });
  const rows = useMemo(() => query.data?.pages.flatMap((page) => page.results) ?? [], [query.data]);
  return {
    ...query,
    productionMode: runtime.mode === "server",
    enabled,
    rows,
    summary: query.data?.pages[0]?.summary ?? null,
    hasMore: Boolean(query.hasNextPage),
  };
}

export function useGeneralDocumentAudit(search: string, source: string) {
  const runtime = useBackendRuntime();
  const enabled = productionEnabled(runtime.mode, runtime.businessId);
  const base = enabled ? createBackendQuery({
    domain: "documents",
    businessId: runtime.businessId,
    name: "documents.audit-events",
    path: "documents/audit-events/",
    params: {
      search: search.trim() || undefined,
      source: source === "All" ? undefined : source,
      limit: 50,
      offset: 0,
    },
  }) : null;
  const query = useInfiniteQuery<GeneralDocumentAuditPage, BackendRequestError>({
    queryKey: base ? [...backendQueryKey(base), "infinite"] : ["backend", "pending-business", "documents", "documents.audit-events", search, source],
    initialPageParam: 0,
    enabled,
    queryFn: async ({ pageParam, signal }) => {
      if (!base) throw new BackendRequestError({ message: "An authoritative business is required before loading the Documents audit trail.", kind: "validation", code: "business_context_required" });
      try {
        return await runtime.query<GeneralDocumentAuditPage>(createBackendQuery({
          ...base,
          params: { ...base.params, offset: Number(pageParam) || 0 },
        }), signal);
      } catch (error) {
        throw normalizeBackendError(error);
      }
    },
    getNextPageParam: (page) => page.has_more ? page.offset + page.page_size : undefined,
  });
  const events = useMemo(() => query.data?.pages.flatMap((page) => page.events) ?? [], [query.data]);
  return {
    ...query,
    productionMode: runtime.mode === "server",
    enabled,
    events,
    hasMore: Boolean(query.hasNextPage),
  };
}
