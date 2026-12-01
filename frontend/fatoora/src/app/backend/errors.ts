import { AxiosError } from "axios";

import type { BackendErrorBody, BackendFieldErrors, ResourceRevision } from "./types";

export type BackendErrorKind =
  | "authentication"
  | "permission"
  | "not-found"
  | "conflict"
  | "validation"
  | "rate-limit"
  | "server"
  | "network"
  | "unknown";

export class BackendRequestError extends Error {
  readonly kind: BackendErrorKind;
  readonly status?: number;
  readonly code: string;
  readonly requestId?: string;
  readonly fieldErrors?: BackendFieldErrors;
  readonly currentRevision?: ResourceRevision;

  constructor(input: {
    message: string;
    kind: BackendErrorKind;
    status?: number;
    code?: string;
    requestId?: string;
    fieldErrors?: BackendFieldErrors;
    currentRevision?: ResourceRevision;
  }) {
    super(input.message);
    this.name = "BackendRequestError";
    this.kind = input.kind;
    this.status = input.status;
    this.code = input.code ?? input.kind;
    this.requestId = input.requestId;
    this.fieldErrors = input.fieldErrors;
    this.currentRevision = input.currentRevision;
  }
}

export class BackendConflictError extends BackendRequestError {
  constructor(input: { message: string; status: number; code?: string; requestId?: string; currentRevision?: ResourceRevision }) {
    super({ ...input, kind: "conflict" });
    this.name = "BackendConflictError";
  }
}

function errorKindForStatus(status?: number): BackendErrorKind {
  if (status === 401) return "authentication";
  if (status === 403) return "permission";
  if (status === 404) return "not-found";
  if (status === 409 || status === 412) return "conflict";
  if (status === 422 || status === 400) return "validation";
  if (status === 429) return "rate-limit";
  if (status && status >= 500) return "server";
  return "unknown";
}

function errorMessage(body: BackendErrorBody, kind: BackendErrorKind): string {
  if (body.message) return body.message;
  if (body.detail) return body.detail;
  if (kind === "conflict") return "This record changed after you opened it. Refresh before retrying.";
  if (kind === "permission") return "You do not have permission to perform this action.";
  if (kind === "validation") return "Some values need your attention before this action can continue.";
  if (kind === "network") return "The server could not be reached. Check the connection and try again.";
  return "The request could not be completed.";
}

function errorBody(data: unknown): { body: BackendErrorBody; plainText?: string } {
  if (typeof data === "string") {
    const plainText = data.trim();
    return { body: {}, ...(plainText ? { plainText } : {}) };
  }

  if (data && typeof data === "object" && !Array.isArray(data)) {
    return { body: data as BackendErrorBody };
  }

  return { body: {} };
}

export function normalizeBackendError(error: unknown): BackendRequestError {
  if (error instanceof BackendRequestError) return error;

  if (error instanceof AxiosError) {
    const { body, plainText } = errorBody(error.response?.data);
    const status = error.response?.status;
    const kind = error.response ? errorKindForStatus(status) : "network";
    const input = {
      message: plainText ?? errorMessage(body, kind),
      status,
      code: body.code ?? kind,
      requestId: body.request_id ?? error.response?.headers?.["x-request-id"],
      fieldErrors: body.field_errors,
      currentRevision: body.current_revision,
    };

    if (kind === "conflict" && status) {
      return new BackendConflictError(input as typeof input & { status: number });
    }

    return new BackendRequestError({ ...input, kind });
  }

  if (error instanceof Error) {
    return new BackendRequestError({ message: error.message, kind: "unknown" });
  }

  return new BackendRequestError({ message: "The request could not be completed.", kind: "unknown" });
}

export function contextualizeBackendError(error: unknown, operation: string): BackendRequestError {
  const normalized = normalizeBackendError(error);
  return new BackendRequestError({
    message: `${operation}: ${normalized.message}`,
    kind: normalized.kind,
    status: normalized.status,
    code: normalized.code,
    requestId: normalized.requestId,
    fieldErrors: normalized.fieldErrors,
    currentRevision: normalized.currentRevision,
  });
}
