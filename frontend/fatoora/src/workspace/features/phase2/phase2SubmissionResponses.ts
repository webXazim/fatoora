import type { Phase2SubmissionAction, Phase2SubmissionEvent, Phase2SubmissionResponseOutcome } from "./types";

export type Phase2SubmissionResponseSummary = {
  outcome: Phase2SubmissionResponseOutcome;
  label: string;
  tone: "success" | "warning" | "danger" | "neutral";
  reachedZatca: boolean;
  accepted: boolean;
  blocking: boolean;
  retryable: boolean;
  requiresDocumentCorrection: boolean;
  headline: string;
  explanation: string;
  nextStep: string;
};

function inferredOutcome(event: Phase2SubmissionEvent): Phase2SubmissionResponseOutcome {
  if (event.responseOutcome) return event.responseOutcome;
  if (event.issueKind === "Technical retry") return "Transport failure";
  if (event.issueKind === "Business correction") return "Rejected";
  const status = event.status.toLowerCase();
  if (status.includes("warning") && (status.includes("accepted") || status.includes("cleared") || status.includes("reported"))) return "Accepted with warnings";
  if (event.tone === "success") return "Accepted";
  if (event.tone === "danger") return "Rejected";
  return "Pending";
}

export function getPhase2SubmissionResponseSummary(event: Phase2SubmissionEvent): Phase2SubmissionResponseSummary {
  const outcome = inferredOutcome(event);
  if (outcome === "Accepted") {
    return {
      outcome,
      label: "Accepted",
      tone: "success",
      reachedZatca: true,
      accepted: true,
      blocking: false,
      retryable: false,
      requiresDocumentCorrection: false,
      headline: `${event.action} accepted by ZATCA`,
      explanation: event.detail,
      nextStep: event.action === "Clearance" ? "The cleared document can be issued/shared from its immutable record." : "No further reporting action is required for this payload.",
    };
  }
  if (outcome === "Accepted with warnings") {
    return {
      outcome,
      label: "Accepted with warning",
      tone: "warning",
      reachedZatca: true,
      accepted: true,
      blocking: false,
      retryable: false,
      requiresDocumentCorrection: false,
      headline: `${event.action} accepted with a warning`,
      explanation: event.detail,
      nextStep: "The document remains accepted. Review the warning and correct master/setup data for future documents where applicable.",
    };
  }
  if (outcome === "Rejected") {
    return {
      outcome,
      label: "Rejected",
      tone: "danger",
      reachedZatca: true,
      accepted: false,
      blocking: true,
      retryable: false,
      requiresDocumentCorrection: true,
      headline: `${event.action} rejected by ZATCA`,
      explanation: event.detail,
      nextStep: event.action === "Clearance"
        ? "Correct the business document, validate again and create a new finalized clearance snapshot."
        : "The issued simplified document remains immutable. Review the rejection and use the compliant correction path; do not silently alter the issued record.",
    };
  }
  if (outcome === "Transport failure") {
    return {
      outcome,
      label: "Transport interrupted",
      tone: "warning",
      reachedZatca: false,
      accepted: false,
      blocking: false,
      retryable: Boolean(event.retryable),
      requiresDocumentCorrection: false,
      headline: `${event.action} did not receive a ZATCA business response`,
      explanation: event.detail,
      nextStep: "Retry the same retained payload and delivery identity. Do not edit or regenerate the protected snapshot for a technical retry.",
    };
  }
  return {
    outcome,
    label: "Processing",
    tone: "neutral",
    reachedZatca: false,
    accepted: false,
    blocking: false,
    retryable: false,
    requiresDocumentCorrection: false,
    headline: `${event.action} is processing`,
    explanation: event.detail,
    nextStep: "Wait for the current attempt to finish before starting another submission.",
  };
}

export function phase2AcceptedWithWarning(event?: Phase2SubmissionEvent) {
  return Boolean(event && getPhase2SubmissionResponseSummary(event).outcome === "Accepted with warnings");
}

export function phase2SubmissionResultLabel(action: Phase2SubmissionAction, outcome: Phase2SubmissionResponseOutcome) {
  if (outcome === "Accepted") return action === "Clearance" ? "Cleared" : "Reported";
  if (outcome === "Accepted with warnings") return action === "Clearance" ? "Cleared with warning" : "Reported with warning";
  if (outcome === "Rejected") return "Rejected";
  if (outcome === "Transport failure") return "Retry available";
  return "Processing";
}

export function phase2RetryBackoffMinutes(attempt: number) {
  const schedule = [2, 5, 15, 30, 60];
  return schedule[Math.min(Math.max(attempt - 1, 0), schedule.length - 1)];
}

export function phase2SafeResponseCode(event: Phase2SubmissionEvent) {
  if (event.httpStatus) return `HTTP ${event.httpStatus}`;
  return event.code ?? "—";
}
