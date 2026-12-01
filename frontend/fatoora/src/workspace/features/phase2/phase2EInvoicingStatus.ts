import { getPhase2SubmissionResponseSummary } from "./phase2SubmissionResponses";
import type { Phase2EInvoice, Phase2SubmissionEvent } from "./types";

export type Phase2OperationalStatus =
  | "Draft"
  | "Ready for clearance"
  | "Cleared"
  | "Cleared with warning"
  | "Reported"
  | "Reported with warning"
  | "Rejected"
  | "Retry available"
  | "Reporting overdue"
  | "Reporting pending"
  | "Needs review"
  | "Pending";

export type Phase2ReportingWindow = {
  state: "Not applicable" | "Reported" | "Overdue" | "Pending";
  dueAt?: Date;
  remainingMs?: number;
  label: string;
  detail: string;
};

export function getPhase2SubmissionEvents(invoice: Phase2EInvoice, events: Phase2SubmissionEvent[]) {
  return events.filter((event) => event.invoiceId === invoice.id && event.action === invoice.submissionAction);
}

export function getPhase2LatestSubmissionEvent(invoice: Phase2EInvoice, events: Phase2SubmissionEvent[]) {
  return getPhase2SubmissionEvents(invoice, events)[0];
}

function formatDuration(ms: number) {
  const absolute = Math.max(0, Math.abs(ms));
  const totalMinutes = Math.floor(absolute / 60_000);
  const hours = Math.floor(totalMinutes / 60);
  const minutes = totalMinutes % 60;
  if (hours >= 24) {
    const days = Math.floor(hours / 24);
    const remainderHours = hours % 24;
    return `${days}d ${remainderHours}h`;
  }
  if (hours > 0) return `${hours}h ${minutes}m`;
  return `${Math.max(minutes, 1)}m`;
}

export function getPhase2ReportingWindow(invoice: Phase2EInvoice, now = new Date()): Phase2ReportingWindow {
  if (invoice.submissionAction !== "Reporting" || invoice.documentStatus === "Draft") {
    return { state: "Not applicable", label: "Not applicable", detail: "This document does not use the simplified reporting window." };
  }
  const dueAt = invoice.reportingDueAt ? new Date(invoice.reportingDueAt) : undefined;
  if (invoice.complianceStatus === "Reported") {
    const reportedAt = invoice.reportedAt ? new Date(invoice.reportedAt) : undefined;
    const reportedLabel = reportedAt && !Number.isNaN(reportedAt.getTime())
      ? reportedAt.toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" })
      : "Reported";
    return { state: "Reported", dueAt, label: "Reported", detail: `Reported ${reportedLabel}.` };
  }
  if (!dueAt || Number.isNaN(dueAt.getTime())) {
    return { state: "Pending", label: "Reporting pending", detail: "Reporting is pending within the applicable reporting window." };
  }
  const remainingMs = dueAt.getTime() - now.getTime();
  if (remainingMs <= 0) {
    return { state: "Overdue", dueAt, remainingMs, label: "Reporting overdue", detail: `${formatDuration(remainingMs)} past the reporting deadline.` };
  }
  return { state: "Pending", dueAt, remainingMs, label: "Reporting pending", detail: `${formatDuration(remainingMs)} remaining in the reporting window.` };
}

export function getPhase2OperationalStatus(invoice: Phase2EInvoice, events: Phase2SubmissionEvent[], now = new Date()): Phase2OperationalStatus {
  if (invoice.documentStatus === "Draft") return "Draft";
  const latest = getPhase2LatestSubmissionEvent(invoice, events);
  if (latest) {
    const response = getPhase2SubmissionResponseSummary(latest);
    if (response.outcome === "Rejected") return "Rejected";
    if (response.outcome === "Transport failure" && response.retryable) return "Retry available";
    if (response.outcome === "Accepted with warnings") return latest.action === "Clearance" ? "Cleared with warning" : "Reported with warning";
  }
  if (invoice.submissionAction === "Clearance" && invoice.documentStatus === "Finalized" && !latest) return "Ready for clearance";
  if (invoice.complianceStatus === "Cleared") return "Cleared";
  if (invoice.complianceStatus === "Reported") return "Reported";
  if (invoice.complianceStatus === "Needs review") return "Needs review";
  if (invoice.submissionAction === "Reporting" && invoice.documentStatus === "Issued") {
    return getPhase2ReportingWindow(invoice, now).state === "Overdue" ? "Reporting overdue" : "Reporting pending";
  }
  return "Pending";
}

export function phase2OperationalTone(status: Phase2OperationalStatus) {
  if (status === "Cleared" || status === "Reported") return "success" as const;
  if (status === "Rejected" || status === "Reporting overdue") return "danger" as const;
  if (status === "Cleared with warning" || status === "Reported with warning" || status === "Retry available" || status === "Needs review" || status === "Reporting pending") return "warning" as const;
  return "neutral" as const;
}

export function phase2NeedsAttention(invoice: Phase2EInvoice, events: Phase2SubmissionEvent[], now = new Date()) {
  const status = getPhase2OperationalStatus(invoice, events, now);
  return status === "Rejected" || status === "Retry available" || status === "Reporting overdue" || status === "Needs review" || status === "Cleared with warning" || status === "Reported with warning";
}
