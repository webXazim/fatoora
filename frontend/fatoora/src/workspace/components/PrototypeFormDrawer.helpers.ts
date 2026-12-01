import type { PrototypeFormSubmissionIssue } from "./PrototypeFormDrawer";

export function prototypeFormSubmissionIssue(error: unknown, fallback: string): PrototypeFormSubmissionIssue {
  const candidate = error as { name?: string; status?: number; message?: string; response?: { status?: number } } | null;
  const status = candidate?.status ?? candidate?.response?.status;
  const message = candidate?.message || fallback;
  if (status === 409 || status === 412 || candidate?.name?.toLowerCase().includes("conflict")) {
    return { kind: "conflict", title: "Record changed elsewhere", message };
  }
  if (status === 400 || status === 422) return { kind: "validation", title: "Cannot save changes", message };
  if ((status != null && status >= 500) || candidate?.name === "AxiosError") return { kind: "server", title: "Service unavailable", message };
  if (candidate instanceof Error || candidate?.message) return { kind: "validation", title: "Cannot save changes", message };
  return { kind: "server", title: "Could not save changes", message: fallback };
}

export function prototypeFormDirty<T>(initial: T, current: T) {
  return JSON.stringify(initial) !== JSON.stringify(current);
}
