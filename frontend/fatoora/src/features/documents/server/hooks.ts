import { useInfiniteQuery, useQuery } from "@tanstack/react-query";
import { useMemo } from "react";

import { createBackendQuery } from "../../../app/backend/query";
import { backendQueryKey } from "../../../app/backend/query";
import { useBackendRuntime } from "../../../app/backend/runtime.helpers";
import type { BackendQueryParams } from "../../../app/backend/types";
import { normalizeBackendError, type BackendRequestError } from "../../../app/backend/errors";
import type { Document } from "../types";
import { mapRustDocumentListItem } from "./mappers";
import type {
  DocumentReadRow,
  RustDocumentListPage,
  RustDocumentOverviewSummary,
} from "./types";

const GENERAL_WORKSPACE = "general";
const DEFAULT_REGISTER_PAGE_SIZE = 50;

function hasAuthoritativeBusinessId(value: string | null): value is string {
  return Boolean(value && /^[0-9a-f]{8}-[0-9a-f]{4}-[1-5][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/i.test(value));
}

export type GeneralDocumentListFilters = {
  search?: string;
  definitionCode?: string;
  backendStatus?: string;
};

function listParams(filters: GeneralDocumentListFilters, cursor?: string | null, limit = DEFAULT_REGISTER_PAGE_SIZE): BackendQueryParams {
  return {
    workspace: GENERAL_WORKSPACE,
    search: filters.search?.trim() || undefined,
    definition_code: filters.definitionCode?.trim() || undefined,
    status: filters.backendStatus?.trim() || undefined,
    cursor: cursor || undefined,
    limit,
  };
}

export function useGeneralDocumentsRegister(filters: GeneralDocumentListFilters = {}) {
  const runtime = useBackendRuntime();
  const enabled = runtime.mode === "server" && hasAuthoritativeBusinessId(runtime.businessId);
  const baseDescriptor = createBackendQuery({
    domain: "documents",
    businessId: runtime.businessId,
    name: "documents.list",
    path: "documents/",
    params: listParams(filters, null),
  });

  const query = useInfiniteQuery<RustDocumentListPage, BackendRequestError>({
    queryKey: [...backendQueryKey(baseDescriptor), "infinite"],
    initialPageParam: null as string | null,
    enabled,
    queryFn: async ({ pageParam, signal }) => {
      try {
        const descriptor = createBackendQuery({
          domain: "documents",
          businessId: runtime.businessId,
          name: "documents.list",
          path: "documents/",
          params: listParams(filters, typeof pageParam === "string" ? pageParam : null),
        });
        return await runtime.query<RustDocumentListPage>(descriptor, signal);
      } catch (error) {
        throw normalizeBackendError(error);
      }
    },
    getNextPageParam: (page) => page.has_more && page.next_cursor ? page.next_cursor : undefined,
  });

  const rows = useMemo<DocumentReadRow[]>(
    () => query.data?.pages.flatMap((page) => page.results.map(mapRustDocumentListItem)) ?? [],
    [query.data],
  );

  return {
    ...query,
    enabled,
    rows,
    loadedCount: rows.length,
    hasMore: Boolean(query.hasNextPage),
    isInitialLoading: query.isPending && !query.data,
  };
}

export function useGeneralDocumentsSummary() {
  const runtime = useBackendRuntime();
  const enabled = runtime.mode === "server" && hasAuthoritativeBusinessId(runtime.businessId);
  const descriptor = createBackendQuery({
    domain: "documents",
    businessId: runtime.businessId,
    name: "documents.overview",
    path: "documents/overview-summary/",
    params: { workspace: GENERAL_WORKSPACE },
  });

  const query = useQuery<RustDocumentOverviewSummary, BackendRequestError>({
    queryKey: backendQueryKey(descriptor),
    enabled,
    queryFn: async ({ signal }) => {
      try {
        return await runtime.query<RustDocumentOverviewSummary>(descriptor, signal);
      } catch (error) {
        throw normalizeBackendError(error);
      }
    },
    staleTime: 30_000,
  });

  return { ...query, enabled };
}

export function useGeneralDocumentsOverview() {
  const runtime = useBackendRuntime();
  const enabled = runtime.mode === "server" && hasAuthoritativeBusinessId(runtime.businessId);
  const summaryQuery = useGeneralDocumentsSummary();
  const recentDescriptor = createBackendQuery({
    domain: "documents",
    businessId: runtime.businessId,
    name: "documents.list",
    path: "documents/",
    params: { workspace: GENERAL_WORKSPACE, limit: 5 },
  });

  const recentQuery = useQuery<RustDocumentListPage, BackendRequestError>({
    queryKey: backendQueryKey(recentDescriptor),
    enabled,
    queryFn: async ({ signal }) => {
      try {
        return await runtime.query<RustDocumentListPage>(recentDescriptor, signal);
      } catch (error) {
        throw normalizeBackendError(error);
      }
    },
    staleTime: 15_000,
  });

  const recent = useMemo(
    () => recentQuery.data?.results.map(mapRustDocumentListItem) ?? [],
    [recentQuery.data],
  );

  return {
    enabled,
    summary: summaryQuery.data ?? null,
    recent,
    summaryQuery,
    recentQuery,
    isInitialLoading: (summaryQuery.isPending || recentQuery.isPending) && !(summaryQuery.data || recentQuery.data),
    error: summaryQuery.error ?? recentQuery.error ?? null,
    refetch: async () => {
      await Promise.all([summaryQuery.refetch(), recentQuery.refetch()]);
    },
  };
}

export function useGeneralDocumentDetail(documentId?: string) {
  const runtime = useBackendRuntime();
  const enabled = runtime.mode === "server" && hasAuthoritativeBusinessId(runtime.businessId) && Boolean(documentId);
  const safeId = documentId?.trim() || "missing-document";
  const descriptor = createBackendQuery({
    domain: "documents",
    businessId: runtime.businessId,
    name: "documents.detail",
    path: `documents/${encodeURIComponent(safeId)}/`,
  });

  return useQuery<Document, BackendRequestError>({
    queryKey: backendQueryKey(descriptor),
    enabled,
    queryFn: async ({ signal }) => {
      try {
        return await runtime.query<Document>(descriptor, signal);
      } catch (error) {
        throw normalizeBackendError(error);
      }
    },
  });
}
