import { AxiosHeaders } from "axios";

import { apiClient, getCurrentBusinessId } from "../../api/client";
import { normalizeBackendError } from "./errors";
import type {
  BackendCommand,
  BackendQuery,
  BackendQueryParams,
  MutationResponse,
} from "./types";

function assertBusinessScope(expectedBusinessId?: string): void {
  if (!expectedBusinessId) return;
  const currentBusinessId = getCurrentBusinessId();
  if (currentBusinessId && currentBusinessId !== expectedBusinessId) {
    throw new Error(
      `Business scope changed before request dispatch (expected ${expectedBusinessId}, active ${currentBusinessId}).`,
    );
  }
}

function queryParams(params?: BackendQueryParams): Record<string, string | number | boolean | readonly (string | number | boolean | null)[]> {
  const normalized: Record<string, string | number | boolean | readonly (string | number | boolean | null)[]> = {};
  for (const [key, value] of Object.entries(params ?? {})) {
    if (value === undefined || value === null || value === "") continue;
    if (Array.isArray(value)) {
      normalized[key] = value;
      continue;
    }
    normalized[key] = value as string | number | boolean;
  }
  return normalized;
}

function businessHeaders(businessId?: string): AxiosHeaders {
  const headers = new AxiosHeaders();
  if (businessId) headers.set("X-Business-ID", businessId);
  return headers;
}

export async function executeBackendQueryApi<TResult>(query: BackendQuery, signal?: AbortSignal): Promise<TResult> {
  try {
    if (query.scope === "business") assertBusinessScope(query.businessId);
    const response = await apiClient.get<TResult>(query.path, {
      params: queryParams(query.params),
      signal,
      headers: businessHeaders(query.scope === "business" ? query.businessId : undefined),
    });
    return response.data;
  } catch (error) {
    throw normalizeBackendError(error);
  }
}

/**
 * Authoritative command endpoint contract. Each domain owns one controlled
 * command gateway at /api/v1/<domain>/commands/. The backend authorizes by
 * command name and aggregate, performs the transaction, writes audit history,
 * and returns the new aggregate revision in a mutation receipt.
 */
export async function executeBackendCommandApi<TPayload, TResult>(
  command: BackendCommand<string, string, TPayload>,
): Promise<MutationResponse<TResult>> {
  try {
    if (command.scope === "business") assertBusinessScope(command.businessId);
    const headers = businessHeaders(command.scope === "business" ? command.businessId : undefined);
    // One stable client token identifies the user-confirmed command end-to-end.
    // X-Request-ID is the correlation/retry identity used by the new command
    // contract; Idempotency-Key keeps the gateway compatible with the existing
    // authoritative Rust Documents mutations, which already enforce idempotency.
    headers.set("X-Request-ID", command.requestId);
    headers.set("Idempotency-Key", command.requestId);
    if (command.expectedRevision) headers.set("If-Match", command.expectedRevision);

    const response = await apiClient.post<MutationResponse<TResult>>(
      `${command.domain}/commands/`,
      {
        name: command.name,
        aggregate_type: command.aggregateType,
        aggregate_id: command.aggregateId,
        expected_revision: command.expectedRevision ?? null,
        payload: command.payload,
        reason: command.reason ?? "",
        client_created_at: command.clientCreatedAt,
      },
      { headers },
    );
    return response.data;
  } catch (error) {
    throw normalizeBackendError(error);
  }
}
