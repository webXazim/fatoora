import { AlertTriangle, ArrowLeft, BellRing, ChevronRight, RefreshCw, ServerCog, ShieldCheck } from "lucide-react";
import { useMemo, useState } from "react";

import PrototypeButton from "../../workspace/components/PrototypeButton";
import PrototypeStatus from "../../workspace/components/PrototypeStatus";
import type { Phase2NotificationItem, Phase2ProductionOperationsReadModel } from "./server";

type Props = {
  model: Phase2ProductionOperationsReadModel;
  onBack: () => void;
  onRefresh: () => void;
  onOpenDocument: (documentId: string) => void;
  onOpenOperations: () => void;
};

function tone(value?: string) {
  if (value === "danger" || value === "blocked") return "danger" as const;
  if (value === "warning" || value === "attention") return "warning" as const;
  if (value === "success" || value === "healthy") return "success" as const;
  return "neutral" as const;
}

function label(value?: string) {
  return String(value || "General").replaceAll("_", " ").replace(/\b\w/g, (match) => match.toUpperCase());
}

function when(value?: string | null) {
  if (!value) return "Server evaluated";
  const parsed = new Date(value);
  return Number.isNaN(parsed.getTime()) ? value : parsed.toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" });
}

export default function Phase2ProductionActionCenter({ model, onBack, onRefresh, onOpenDocument, onOpenOperations }: Props) {
  const [search, setSearch] = useState("");
  const [category, setCategory] = useState("all");
  const items = model.notifications.items ?? [];
  const categories = useMemo(() => [...new Set(items.map((item) => item.category || "general"))], [items]);
  const term = search.trim().toLowerCase();
  const visible = items.filter((item) => {
    if (category !== "all" && (item.category || "general") !== category) return false;
    if (!term) return true;
    return `${item.title || ""} ${item.message || ""} ${item.document_id || ""} ${item.category || ""}`.toLowerCase().includes(term);
  });
  const counts = model.notifications.counts ?? {};

  function openItem(item: Phase2NotificationItem) {
    if (item.document_id) onOpenDocument(item.document_id);
    else onOpenOperations();
  }

  return (
    <>
      <div className="ui-v2-page-header ui-v2-phase2-page-header">
        <div className="ui-v2-page-header__copy">
          <button type="button" className="ui-v2-phase2-back-link" onClick={onBack}><ArrowLeft size={14} /> E-Invoicing</button>
          <span className="ui-v2-eyebrow">ZATCA Phase 2 · Server notification center</span>
          <h1 className="ui-v2-title-lg">Action Center</h1>
          <p className="ui-v2-body">Business-readable clearance, reporting, readiness and delivery items computed by the backend from current Phase 2 evidence.</p>
        </div>
        <div className="ui-v2-page-header__actions">
          <PrototypeButton size="sm" variant="secondary" onClick={onRefresh}><RefreshCw size={13} /> Refresh</PrototypeButton>
          <PrototypeStatus tone={tone(model.notifications.status)}><ShieldCheck size={13} /> {label(model.notifications.status || "server data")}</PrototypeStatus>
        </div>
      </div>

      <div className="ui-v2-page-stack ui-v2-phase2-action-center">
        <section className="ui-v2-phase2-action-summary" aria-label="Production Action Center summary">
          <div><span>Open items</span><strong>{counts.total ?? items.length}</strong><small>Backend-computed notifications</small></div>
          <div data-tone={(counts.critical ?? 0) ? "danger" : undefined}><span>Critical</span><strong>{counts.critical ?? 0}</strong><small>Immediate business follow-up</small></div>
          <div data-tone={(counts.warning ?? 0) ? "warning" : undefined}><span>Warnings</span><strong>{counts.warning ?? 0}</strong><small>Review today</small></div>
          <div><span>Customer delivery</span><strong>{counts.delivery_failed ?? 0}</strong><small>Failed delivery evidence</small></div>
        </section>

        <section className="ui-v2-section ui-v2-phase2-action-workspace">
          <div className="ui-v2-section__header">
            <div className="ui-v2-section__copy"><h2 className="ui-v2-title-sm"><BellRing size={16} /> Current actions</h2><p className="ui-v2-body">{model.notifications.summary || "No notification summary was returned."}</p></div>
            <PrototypeStatus tone="neutral">{model.profile.display_name || model.profile.device_id || model.profile.environment || "Active profile"}</PrototypeStatus>
          </div>

          <div className="ui-v2-phase2-action-toolbar">
            <div className="ui-v2-filter-bar__search ui-v2-doc-search"><input className="ui-v2-input" aria-label="Search Action Center" value={search} onChange={(event) => setSearch(event.target.value)} placeholder="Search document, issue or category" /></div>
            <div className="ui-v2-phase2-action-filters" role="group" aria-label="Action categories">
              <button type="button" aria-pressed={category === "all"} data-active={category === "all" ? "true" : "false"} onClick={() => setCategory("all")}>All<span>{items.length}</span></button>
              {categories.map((item) => <button key={item} type="button" aria-pressed={category === item} data-active={category === item ? "true" : "false"} onClick={() => setCategory(item)}>{label(item)}<span>{items.filter((row) => (row.category || "general") === item).length}</span></button>)}
            </div>
          </div>

          {visible.length ? <div className="ui-v2-phase2-action-list" aria-label="Server Phase 2 actions">
            {visible.map((item) => <button key={item.key} type="button" data-severity={item.severity || "info"} onClick={() => openItem(item)}>
              <span className="ui-v2-phase2-action-list__icon">{item.severity === "danger" ? <AlertTriangle size={16} /> : <ServerCog size={16} />}</span>
              <span className="ui-v2-phase2-action-list__copy"><span>{label(item.category)}{item.count && item.count > 1 ? ` · ${item.count} items` : ""}</span><strong>{item.title || "Phase 2 action"}</strong><small>{item.message || "Review the current server lifecycle state."}</small></span>
              <span className="ui-v2-phase2-action-list__meta"><PrototypeStatus tone={tone(item.severity)}>{label(item.severity || "info")}</PrototypeStatus><small>{when(item.due_at || item.created_at)}</small></span>
              <ChevronRight size={14} />
            </button>)}
          </div> : <div className="ui-v2-doc-empty"><ShieldCheck size={18} /><strong>No matching actions</strong><span>The backend did not return an open notification for this view.</span></div>}

          <div className="ui-v2-phase2-lifecycle-footer">
            <PrototypeButton size="sm" variant="quiet" onClick={onOpenOperations}>Open Submission Operations</PrototypeButton>
          </div>
        </section>
      </div>
    </>
  );
}
