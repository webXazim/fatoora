import { normalizeBackendError, type BackendErrorKind, type BackendRequestError } from "./errors";
import type { BackendFieldErrors } from "./types";

export type BackendStateTone = "neutral" | "info" | "warning" | "danger" | "success";

export type BackendErrorPresentation = {
  kind: BackendErrorKind;
  tone: BackendStateTone;
  title: string;
  description: string;
  actionLabel?: string;
  canRetry: boolean;
  shouldReviewLatest: boolean;
};

const FALLBACK_MESSAGES: Record<BackendErrorKind, Omit<BackendErrorPresentation, "kind" | "description">> = {
  authentication: {
    tone: "neutral",
    title: "Your session needs to be refreshed",
    actionLabel: "Sign in again",
    canRetry: false,
    shouldReviewLatest: false,
  },
  permission: {
    tone: "neutral",
    title: "You do not have access to this action",
    actionLabel: "Back to allowed records",
    canRetry: false,
    shouldReviewLatest: false,
  },
  "not-found": {
    tone: "neutral",
    title: "This record is no longer available",
    actionLabel: "Back to list",
    canRetry: false,
    shouldReviewLatest: false,
  },
  conflict: {
    tone: "warning",
    title: "This record changed while you were working",
    actionLabel: "Review latest revision",
    canRetry: false,
    shouldReviewLatest: true,
  },
  validation: {
    tone: "warning",
    title: "Some values need your attention",
    canRetry: false,
    shouldReviewLatest: false,
  },
  "rate-limit": {
    tone: "warning",
    title: "This service is temporarily busy",
    actionLabel: "Try again",
    canRetry: true,
    shouldReviewLatest: false,
  },
  server: {
    tone: "danger",
    title: "The request could not be completed",
    actionLabel: "Retry",
    canRetry: true,
    shouldReviewLatest: false,
  },
  network: {
    tone: "neutral",
    title: "The server could not be reached",
    actionLabel: "Retry",
    canRetry: true,
    shouldReviewLatest: false,
  },
  unknown: {
    tone: "danger",
    title: "The request could not be completed",
    actionLabel: "Retry",
    canRetry: true,
    shouldReviewLatest: false,
  },
};

export function presentBackendError(error: unknown): BackendErrorPresentation {
  const normalized = normalizeBackendError(error);
  if (normalized.code === "inventory_configuration_unpublished") {
    return {
      kind: normalized.kind,
      tone: "info",
      title: "Inventory setup required",
      description: normalized.message,
      actionLabel: "Open Inventory configuration",
      canRetry: false,
      shouldReviewLatest: false,
    };
  }
  const fallback = FALLBACK_MESSAGES[normalized.kind];
  return {
    kind: normalized.kind,
    tone: fallback.tone,
    title: fallback.title,
    description: normalized.message,
    actionLabel: fallback.actionLabel,
    canRetry: fallback.canRetry,
    shouldReviewLatest: fallback.shouldReviewLatest,
  };
}

export function backendFieldError(fieldErrors: BackendFieldErrors | undefined, field: string): string | undefined {
  const messages = fieldErrors?.[field];
  return messages?.find((message) => message.trim().length > 0);
}

export function flattenBackendFieldErrors(fieldErrors: BackendFieldErrors | undefined): string[] {
  if (!fieldErrors) return [];
  return Object.entries(fieldErrors).flatMap(([field, messages]) =>
    messages
      .map((message) => message.trim())
      .filter(Boolean)
      .map((message) => `${field}: ${message}`),
  );
}

export function backendErrorRequestReference(error: BackendRequestError | null | undefined): string | undefined {
  return error?.requestId ? `Request ${error.requestId}` : undefined;
}
