import Phase2OutageRecovery from "./Phase2OutageRecovery";
import { AlertTriangle, ArrowLeft, Clock3, FileClock, RefreshCw, ServerCog, ShieldCheck } from "lucide-react";

import PrototypeButton from "../../workspace/components/PrototypeButton";
import PrototypeStatus from "../../workspace/components/PrototypeStatus";
import type { Phase2AccessContext } from "../../workspace/features/phase2/phase2Access";
import type { Phase2OperationsAttemptSummary, Phase2ProductionOperationsReadModel } from "./server";

type Props = {
  model: Phase2ProductionOperationsReadModel;
  access: Phase2AccessContext;
  onBack: () => void;
  onRefresh: () => void;
  onOpenDocument: (documentId: string) => void;
  onOpenAttempt: (documentId: string, attemptId: string) => void;
  onAcknowledgeAlert?: (alertId: string) => Promise<unknown>;
  acknowledgePending?: boolean;
};

function tone(value?: string) {
  const normalized = String(value || "").toLowerCase();
  if (normalized.includes("reject") || normalized.includes("fail") || normalized === "blocked" || normalized === "danger") return "danger" as const;
  if (normalized.includes("warn") || normalized.includes("pending") || normalized.includes("retry") || normalized === "attention") return "warning" as const;
  if (normalized.includes("success") || normalized.includes("clear") || normalized.includes("report") || normalized === "healthy") return "success" as const;
  return "neutral" as const;
}

function text(value: unknown, fallback = "—") {
  if (typeof value === "string" && value.trim()) return value.trim();
  if (typeof value === "number") return String(value);
  return fallback;
}

function when(value?: string | null) {
  if (!value) return "—";
  const parsed = new Date(value);
  return Number.isNaN(parsed.getTime()) ? value : parsed.toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" });
}


function queueValue(job: { queue_state?: Record<string, unknown> }, key: string): unknown {
  return job.queue_state?.[key];
}

function queueLabel(job: { queue_state?: Record<string, unknown>; status?: string }) {
  return text(queueValue(job, "label"), text(job.status));
}

function queueDetail(job: { queue_state?: Record<string, unknown>; last_error?: string }) {
  return text(queueValue(job, "retry_locked_reason"), text(job.last_error, "No current error"));
}

function attemptResult(attempt: Phase2OperationsAttemptSummary) {
  return attempt.remote_message || attempt.remote_error_code || attempt.remote_status || (attempt.http_status_code ? `HTTP ${attempt.http_status_code}` : "Server recorded attempt");
}

export default function Phase2ProductionSubmissionOperations({ model, access, onBack, onRefresh, onOpenDocument, onOpenAttempt, onAcknowledgeAlert, acknowledgePending }: Props) {
  const operations = model.operations;
  const kpis = operations.kpis ?? {};
  const queue = operations.reporting_queue ?? [];
  const attempts = operations.latest_attempts ?? [];
  const actions = operations.action_items ?? [];
  const incidents = operations.incidents ?? [];
  const alerts = operations.alerts ?? [];
  const canViewAttemptDetails = access.zatcaPermissions.includes("zatca.submissions.view");
  const canAcknowledgeAlerts = access.zatcaPermissions.includes("zatca.alerts.acknowledge");

  return (
    <>
      <div className="ui-v2-page-header ui-v2-phase2-page-header">
        <div className="ui-v2-page-header__copy">
          <button type="button" className="ui-v2-phase2-back-link" onClick={onBack}><ArrowLeft size={14} /> E-Invoicing</button>
          <span className="ui-v2-eyebrow">ZATCA Phase 2 · Server operations center</span>
          <h1 className="ui-v2-title-lg">Submission Operations</h1>
          <p className="ui-v2-body">Production visibility for clearance, B2C reporting SLA, Rust-owned automatic retry, reviewed recovery eligibility and reconciliation blocks.</p>
        </div>
        <div className="ui-v2-page-header__actions"><PrototypeButton size="sm" variant="secondary" onClick={onRefresh}><RefreshCw size={13} /> Refresh</PrototypeButton><PrototypeStatus tone={tone(operations.status)}>{text(operations.status, "Server data")}</PrototypeStatus></div>
      </div>

      <div className="ui-v2-page-stack">
        <Phase2OutageRecovery profileId={model.profile.id} environment="production" canManage={access.zatcaPermissions.includes("zatca.evidence.manage")} />
        <section className="ui-v2-phase2-action-summary" aria-label="Submission operations summary">
          <div><span>Phase 2 records</span><strong>{kpis.records_total ?? 0}</strong><small>{kpis.b2b_records ?? 0} B2B · {kpis.b2c_records ?? 0} B2C</small></div>
          <div data-tone={(kpis.reporting_overdue ?? 0) ? "danger" : undefined}><span>Reporting overdue</span><strong>{kpis.reporting_overdue ?? 0}</strong><small>{kpis.reporting_at_risk ?? 0} at risk</small></div>
          <div data-tone={(kpis.rejected ?? 0) || (kpis.failed ?? 0) ? "warning" : undefined}><span>Rejected / failed</span><strong>{(kpis.rejected ?? 0) + (kpis.failed ?? 0)}</strong><small>Business or transport follow-up</small></div>
          <div><span>Recent attempts</span><strong>{kpis.attempts_total_window ?? attempts.length}</strong><small>{kpis.attempts_retryable_window ?? 0} retryable in window</small></div>
        </section>

        <section className="ui-v2-section">
          <div className="ui-v2-section__header"><div className="ui-v2-section__copy"><h2 className="ui-v2-title-sm"><ServerCog size={16} /> Operational state</h2><p className="ui-v2-body">{operations.summary || "No operational summary was returned."}</p></div><PrototypeStatus tone="neutral">{model.profile.display_name || model.profile.device_id || model.profile.environment || "Active profile"}</PrototypeStatus></div>
          {actions.length ? <div className="ui-v2-phase2-evidence-list">{actions.map((item) => <div key={item.key}><span className="ui-v2-phase2-evidence-list__icon">{item.severity === "danger" ? <AlertTriangle size={16} /> : <Clock3 size={16} />}</span><div><strong>{item.label || "Action required"}</strong><small>{item.message || "Review this server action."}</small>{item.due_at ? <small>Due {when(item.due_at)}</small> : null}</div>{item.document_id ? <PrototypeButton size="sm" variant="quiet" onClick={() => onOpenDocument(item.document_id!)}>Open lifecycle</PrototypeButton> : null}</div>)}</div> : <div className="ui-v2-phase2-inline-empty"><ShieldCheck size={15} /> No urgent operational action item was returned.</div>}
        </section>

        <section className="ui-v2-section">
          <div className="ui-v2-section__header"><div className="ui-v2-section__copy"><h2 className="ui-v2-title-sm"><FileClock size={16} /> B2C reporting queue</h2><p className="ui-v2-body">Authoritative reporting jobs and SLA/recovery state. Safe automatic retry stays with Rust; exhausted retryable failures can be reviewed from the document lifecycle, while ambiguous outcomes remain reconciliation-blocked.</p></div><PrototypeStatus tone="neutral">{queue.length} visible</PrototypeStatus></div>
          {queue.length ? <div className="ui-v2-table-wrap"><table className="ui-v2-table"><thead><tr><th>Document</th><th>Status</th><th>First due</th><th>Next attempt</th><th>Attempts</th><th>Last issue</th></tr></thead><tbody>{queue.map((job) => <tr key={job.id} tabIndex={job.document_id ? 0 : undefined} data-ui-v2-row-action={job.document_id ? "true" : undefined} onClick={() => job.document_id && onOpenDocument(job.document_id)} onKeyDown={(event) => { if (job.document_id && (event.key === "Enter" || event.key === " ")) { event.preventDefault(); onOpenDocument(job.document_id); } }}><td><div className="ui-v2-table__primary"><strong>{job.document_number || job.document_id || "Phase 2 document"}</strong><span>{job.id}</span></div></td><td><PrototypeStatus tone={tone(String(queueValue(job, "key") || job.status || ""))}>{queueLabel(job)}</PrototypeStatus></td><td>{when(job.first_due_at)}</td><td>{when(job.next_attempt_at)}</td><td>{job.attempt_count ?? 0}</td><td><div className="ui-v2-table__primary"><strong>{text(queueValue(job, "next_action_label"), "Monitor")}</strong><span>{queueDetail(job)}</span></div></td></tr>)}</tbody></table></div> : <div className="ui-v2-doc-empty"><ShieldCheck size={18} /><strong>No open reporting queue rows</strong><span>The server returned no reporting job in the current operations window.</span></div>}
        </section>

        <section className="ui-v2-section">
          <div className="ui-v2-section__header"><div className="ui-v2-section__copy"><h2 className="ui-v2-title-sm"><AlertTriangle size={16} /> Operational alerts & incidents</h2><p className="ui-v2-body">Derived from retained submission attempts, B2C reporting deadlines and production credential lifecycle. Acknowledgement is permission-gated and retained as immutable audit evidence.</p></div><PrototypeStatus tone={alerts.some((alert) => !alert.acknowledged) ? "warning" : "success"}>{alerts.filter((alert) => !alert.acknowledged).length} open alerts</PrototypeStatus></div>
          {alerts.length ? <div className="ui-v2-table-wrap"><table className="ui-v2-table"><thead><tr><th>Alert</th><th>Severity</th><th>Due</th><th>Status</th><th>Action</th></tr></thead><tbody>{alerts.map((alert) => <tr key={alert.id}><td><div className="ui-v2-table__primary"><strong>{alert.title || "Operational alert"}</strong><span>{alert.message || alert.id}</span></div></td><td><PrototypeStatus tone={tone(alert.severity)}>{text(alert.severity, "info")}</PrototypeStatus></td><td>{when(alert.dueAt)}</td><td>{alert.acknowledged ? <PrototypeStatus tone="success">Acknowledged</PrototypeStatus> : <PrototypeStatus tone="warning">Open</PrototypeStatus>}</td><td>{!alert.acknowledged && canAcknowledgeAlerts && onAcknowledgeAlert ? <PrototypeButton size="sm" variant="secondary" disabled={Boolean(acknowledgePending)} onClick={() => void onAcknowledgeAlert(alert.id)}>Acknowledge</PrototypeButton> : "—"}</td></tr>)}</tbody></table></div> : <div className="ui-v2-doc-empty"><ShieldCheck size={18} /><strong>No operational alerts</strong><span>The server found no open SLA or credential alert in the current scope.</span></div>}
          {incidents.length ? <div className="ui-v2-phase2-evidence-list">{incidents.map((incident) => <div key={incident.id}><span className="ui-v2-phase2-evidence-list__icon"><AlertTriangle size={16} /></span><div><strong>{incident.title || "Submission incident"}</strong><small>{incident.message || "Retained server incident"} · {when(incident.occurredAt)}</small></div>{incident.documentId ? <PrototypeButton size="sm" variant="quiet" onClick={() => onOpenDocument(incident.documentId!)}>Open document</PrototypeButton> : null}</div>)}</div> : null}
        </section>

        <section className="ui-v2-section">
          <div className="ui-v2-section__header"><div className="ui-v2-section__copy"><h2 className="ui-v2-title-sm"><FileClock size={16} /> Recent submission outcomes</h2><p className="ui-v2-body">Sanitized attempt summaries from the backend Operations Center. Raw request/response payloads are never rendered here.</p></div><PrototypeStatus tone={canViewAttemptDetails ? "neutral" : "success"}>{canViewAttemptDetails ? "Admin diagnostics available" : "Business-safe summary"}</PrototypeStatus></div>
          {attempts.length ? <div className="ui-v2-table-wrap"><table className="ui-v2-table"><thead><tr><th>Document</th><th>Operation</th><th>Status</th><th>When</th><th>Result</th><th>Retry</th></tr></thead><tbody>{attempts.map((attempt) => <tr key={attempt.id} tabIndex={canViewAttemptDetails && attempt.document_id ? 0 : undefined} data-ui-v2-row-action={canViewAttemptDetails && attempt.document_id ? "true" : undefined} onClick={() => canViewAttemptDetails && attempt.document_id && onOpenAttempt(attempt.document_id, attempt.id)} onKeyDown={(event) => { if (canViewAttemptDetails && attempt.document_id && (event.key === "Enter" || event.key === " ")) { event.preventDefault(); onOpenAttempt(attempt.document_id, attempt.id); } }}><td><div className="ui-v2-table__primary"><strong>{attempt.document_number || attempt.document_id || "Phase 2 document"}</strong><span>{canViewAttemptDetails ? attempt.id : "Technical attempt ID hidden"}</span></div></td><td>{text(attempt.action)}</td><td><PrototypeStatus tone={tone(attempt.status || attempt.remote_severity)}>{text(attempt.status)}</PrototypeStatus></td><td>{when(attempt.completed_at || attempt.created_at)}</td><td>{attemptResult(attempt)}</td><td>{attempt.is_retryable ? <PrototypeStatus tone="warning">Retryable transport result</PrototypeStatus> : <PrototypeStatus tone="neutral">No retry action</PrototypeStatus>}</td></tr>)}</tbody></table></div> : <div className="ui-v2-doc-empty"><FileClock size={18} /><strong>No recent submissions</strong><span>No submission attempt summary exists in the current server window.</span></div>}
          {!canViewAttemptDetails ? <p className="ui-v2-phase2-submit-security"><ShieldCheck size={13} /> Direct submission-attempt diagnostics are restricted by the backend UI policy. Business operators see only sanitized operational outcomes.</p> : null}
        </section>
      </div>
    </>
  );
}
