import { ArrowLeft, FileClock, LockKeyhole, ServerCog, ShieldCheck } from "lucide-react";

import PrototypeButton from "../../workspace/components/PrototypeButton";
import PrototypeStatus from "../../workspace/components/PrototypeStatus";
import type { Phase2SubmissionAttempt } from "./server";

type Props = {
  attempt: Phase2SubmissionAttempt;
  documentId: string;
  onBack: () => void;
  onOpenDocument: (documentId: string) => void;
};

function tone(value?: string) {
  const normalized = String(value || "").toLowerCase();
  if (normalized.includes("reject") || normalized.includes("fail") || normalized.includes("error")) return "danger" as const;
  if (normalized.includes("warn") || normalized.includes("retry") || normalized.includes("pending")) return "warning" as const;
  if (normalized.includes("success") || normalized.includes("accepted") || normalized.includes("clear") || normalized.includes("reported")) return "success" as const;
  return "neutral" as const;
}

function value(input: unknown, fallback = "—") {
  if (typeof input === "string" && input.trim()) return input.trim();
  if (typeof input === "number") return String(input);
  return fallback;
}

function when(input?: string | null) {
  if (!input) return "—";
  const parsed = new Date(input);
  return Number.isNaN(parsed.getTime()) ? input : parsed.toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" });
}

export default function Phase2ProductionSubmissionAttempt({ attempt, documentId, onBack, onOpenDocument }: Props) {
  return (
    <>
      <div className="ui-v2-page-header ui-v2-phase2-page-header">
        <div className="ui-v2-page-header__copy"><button type="button" className="ui-v2-phase2-back-link" onClick={onBack}><ArrowLeft size={14} /> Submission Operations</button><span className="ui-v2-eyebrow">ZATCA Phase 2 · Authorized diagnostics</span><h1 className="ui-v2-title-lg">Submission Attempt</h1><p className="ui-v2-body">Read-only technical metadata for one retained server submission attempt.</p></div>
        <div className="ui-v2-page-header__actions"><PrototypeStatus tone={tone(attempt.status)}><ShieldCheck size={13} /> {value(attempt.status, "Recorded")}</PrototypeStatus></div>
      </div>
      <div className="ui-v2-page-stack">
        <section className="ui-v2-section"><div className="ui-v2-section__header"><div className="ui-v2-section__copy"><h2 className="ui-v2-title-sm"><FileClock size={16} /> Attempt result</h2><p className="ui-v2-body">Raw request/response payload bodies, credentials and secret references are deliberately excluded from this UI.</p></div><PrototypeStatus tone="neutral">Technical admin</PrototypeStatus></div><div className="ui-v2-phase2-technical-evidence__grid"><span><small>Operation</small><strong>{value(attempt.action)}</strong><em>{value(attempt.queue_name, "Direct transport")}</em></span><span><small>Remote status</small><strong>{value(attempt.remote_status, value(attempt.status))}</strong><em>{value(attempt.remote_severity, "No severity")}</em></span><span><small>HTTP status</small><strong>{attempt.http_status_code ?? "—"}</strong><em>{value(attempt.remote_error_code, "No remote error code")}</em></span><span><small>External reference</small><strong>{value(attempt.external_reference)}</strong><em>Safe server reference</em></span></div></section>
        <section className="ui-v2-section"><div className="ui-v2-section__header"><div className="ui-v2-section__copy"><h2 className="ui-v2-title-sm"><ServerCog size={16} /> Timing and retry state</h2><p className="ui-v2-body">Retryability is diagnostic here. Upgrade 11 exposes recovery only from the business lifecycle, where Rust distinguishes automatic retry, reviewed retry after safe exhaustion, and reconciliation-required ambiguous outcomes.</p></div></div><div className="ui-v2-phase2-technical-evidence__grid"><span><small>Submitted</small><strong>{when(attempt.submitted_at || attempt.created_at)}</strong><em>Server timestamp</em></span><span><small>Completed</small><strong>{when(attempt.completed_at)}</strong><em>Server timestamp</em></span><span><small>Retryable</small><strong>{attempt.is_retryable ? "Yes" : "No"}</strong><em>{attempt.next_retry_at ? `Next ${when(attempt.next_retry_at)}` : "No scheduled retry"}</em></span><span><small>Retry count</small><strong>{attempt.retry_count ?? 0}</strong><em>Retained attempt metadata</em></span></div></section>
        {(attempt.remote_message || attempt.error_message) ? <section className="ui-v2-section"><div className="ui-v2-section__header"><div className="ui-v2-section__copy"><h2 className="ui-v2-title-sm"><LockKeyhole size={16} /> Sanitized server message</h2><p className="ui-v2-body">{attempt.remote_message || attempt.error_message}</p></div><PrototypeStatus tone={tone(attempt.remote_severity || attempt.status)}>{value(attempt.remote_severity, "Result")}</PrototypeStatus></div></section> : null}
        <div className="ui-v2-phase2-lifecycle-footer"><PrototypeButton size="sm" variant="secondary" onClick={onBack}><ArrowLeft size={14} /> Back</PrototypeButton><PrototypeButton size="sm" variant="quiet" onClick={() => onOpenDocument(documentId)}>Open document lifecycle</PrototypeButton></div>
      </div>
    </>
  );
}
