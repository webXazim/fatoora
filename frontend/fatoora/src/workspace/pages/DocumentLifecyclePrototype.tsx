import { Archive, ArrowLeft, FilePenLine, Link2, LoaderCircle, RefreshCcw, Send, Trash2 } from "lucide-react";
import { useMemo, useState } from "react";

import { useGeneralDocumentLifecycle } from "../../features/documents/server";
import PrototypeButton from "../components/PrototypeButton";
import DocumentOutputsPanel from "../components/DocumentOutputsPanel";
import PrototypeConfirmDialog from "../components/PrototypeConfirmDialog";
import { PrototypeBackendErrorBanner } from "../components/PrototypeServerState";
import PrototypeStatus from "../components/PrototypeStatus";

function money(value: string | number | null | undefined, currency = "SAR") {
  const amount = Number(value ?? 0);
  if (!Number.isFinite(amount)) return "—";
  return `${currency} ${amount.toLocaleString("en-SA", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
}

function statusTone(status: string) {
  const normalized = status.toLowerCase();
  if (["issued", "sent", "accepted", "paid", "fulfilled", "applied"].includes(normalized)) return "success" as const;
  if (["rejected", "failed", "cancelled", "expired"].includes(normalized)) return "warning" as const;
  return "neutral" as const;
}

function transitionVariant(tone: string): "primary" | "secondary" | "quiet" | "danger" {
  return tone === "primary" || tone === "quiet" || tone === "danger" ? tone : "secondary";
}

type Props = {
  documentId: string;
  readOnly?: boolean;
  onBack: () => void;
  onEdit: (definitionCode: string, documentId: string) => void;
  onOpenDocument: (documentId: string) => void;
  onOpenRelatedDraft: (definitionCode: string, documentId: string) => void;
};

export default function DocumentLifecyclePrototype({ documentId, readOnly = false, onBack, onEdit, onOpenDocument, onOpenRelatedDraft }: Props) {
  const lifecycle = useGeneralDocumentLifecycle(documentId);
  const [deleteOpen, setDeleteOpen] = useState(false);
  const [archiveOpen, setArchiveOpen] = useState(false);
  const [issueOpen, setIssueOpen] = useState(false);
  const [transitionTarget, setTransitionTarget] = useState<{ targetStatus: string; label: string; description: string } | null>(null);
  const [feedback, setFeedback] = useState("");
  const document = lifecycle.document;
  const relationRows = lifecycle.relations;
  const availableActions = useMemo(() => readOnly ? [] : lifecycle.actions.filter((action) => action.available), [lifecycle.actions, readOnly]);

  if (lifecycle.detailQuery.isPending && !document) {
    return <div className="ui-v2-page-stack"><div className="ui-v2-surface ui-v2-doc-read-state"><LoaderCircle size={17} className="is-spinning" /><span>Loading document lifecycle…</span></div></div>;
  }

  if (!document) {
    return <div className="ui-v2-page-stack">{lifecycle.error ? <PrototypeBackendErrorBanner error={lifecycle.error} onRetry={() => { void lifecycle.refetch(); }} onReviewLatest={lifecycle.error.kind === "conflict" ? () => { void lifecycle.refetch(); } : undefined} /> : null}<div className="ui-v2-surface ui-v2-doc-empty"><strong>Document unavailable</strong><span>This record could not be loaded in the active business.</span><PrototypeButton size="sm" variant="quiet" onClick={onBack}>Back to documents</PrototypeButton></div></div>;
  }

  const status = document.status_display || document.status;
  const label = document.definition_name || document.definition_code.replaceAll("_", " ");

  async function createRelated(targetCode: string) {
    setFeedback("");
    try {
      const created = await lifecycle.createRelated(targetCode);
      setFeedback(`${created.definition_name || "Related document"} draft created and linked.`);
      onOpenRelatedDraft(created.definition_code, created.id);
    } catch { /* banner uses normalized mutation error */ }
  }

  return (
    <>
      <div className="ui-v2-page-header ui-v2-doc-page-header">
        <div className="ui-v2-page-header__copy">
          <button type="button" className="ui-v2-button ui-v2-button--quiet ui-v2-button--sm" onClick={onBack}><ArrowLeft size={14} /> Documents</button>
          <span className="ui-v2-eyebrow">General & Phase 1 · lifecycle</span>
          <h1 className="ui-v2-title-lg">{label}</h1>
          <p className="ui-v2-body">{document.document_number || "Number assigned by the document lifecycle"}</p>
        </div>
        <PrototypeStatus tone={statusTone(document.status)}>{status}</PrototypeStatus>
      </div>

      <div className="ui-v2-page-stack ui-v2-doc-lifecycle-page">
        {lifecycle.error ? <PrototypeBackendErrorBanner error={lifecycle.error} onRetry={() => { void lifecycle.refetch(); }} onReviewLatest={lifecycle.error.kind === "conflict" ? () => { void lifecycle.refetch(); } : undefined} /> : null}
        {feedback ? <div className="ui-v2-surface ui-v2-builder-notice"><strong>{feedback}</strong></div> : null}

        <section className="ui-v2-surface ui-v2-form-stack">
          <div className="ui-v2-section-heading"><div><span className="ui-v2-eyebrow">Authoritative record</span><h2>Document state</h2></div><PrototypeButton size="sm" variant="quiet" onClick={() => { void lifecycle.refetch(); }}><RefreshCcw size={14} /> Refresh</PrototypeButton></div>
          <div className="ui-v2-doc-lifecycle-summary">
            <div><span>Document number</span><strong>{document.document_number || "Assigned on finalization / generation"}</strong></div>
            {status.trim().toLowerCase() !== "editable" ? <div><span>Status</span><strong>{status}</strong></div> : null}
            <div><span>Party</span><strong>{document.buyer_party_name || document.seller_party_name || "—"}</strong></div>
            <div><span>Issue date</span><strong>{document.issue_date || "—"}</strong></div>
            <div><span>Total</span><strong>{money(document.total_amount, document.currency)}</strong></div>
            <div><span>Last revision</span><strong>{new Date(document.updated_at).toLocaleString("en-GB")}</strong></div>
          </div>
        </section>

        <section className="ui-v2-surface ui-v2-form-stack">
          <div className="ui-v2-section-heading"><div><span className="ui-v2-eyebrow">Lifecycle actions</span><h2>Document actions</h2></div></div>
          <p className="ui-v2-body">{readOnly ? "This record is available to view and download. Renew your subscription to make changes." : lifecycle.generationOnly ? "Update this document and regenerate its PDF whenever needed." : lifecycle.editable ? "Finalize only when this commercial document should become immutable. The server assigns any missing number and records the finalization." : "Core business content is immutable in this state. Use related documents for subsequent business changes."}</p>
          <div className="ui-v2-doc-lifecycle-actions">
            {!readOnly && lifecycle.canEdit ? <PrototypeButton size="sm" variant="secondary" onClick={() => onEdit(document.definition_code, document.id)}><FilePenLine size={14} /> Edit draft</PrototypeButton> : null}
            {!readOnly && lifecycle.canIssue ? <PrototypeButton size="sm" variant="primary" disabled={lifecycle.issuing} onClick={() => setIssueOpen(true)}><Send size={14} /> Finalize document</PrototypeButton> : null}
            {!readOnly && lifecycle.allowedTransitions.map((transition) => (
              <PrototypeButton
                key={transition.action_key}
                size="sm"
                variant={transitionVariant(transition.tone)}
                disabled={lifecycle.transitioning}
                onClick={() => setTransitionTarget({ targetStatus: transition.target_status, label: transition.label, description: transition.description })}
              >
                <Send size={14} /> {transition.label}
              </PrototypeButton>
            ))}
            {!readOnly && lifecycle.canDelete ? <PrototypeButton size="sm" variant="danger" disabled={lifecycle.deleting} onClick={() => setDeleteOpen(true)}><Trash2 size={14} /> Delete draft</PrototypeButton> : null}
            {!readOnly && lifecycle.canArchive ? <PrototypeButton size="sm" variant="quiet" disabled={lifecycle.archiving} onClick={() => setArchiveOpen(true)}><Archive size={14} /> Archive</PrototypeButton> : null}
          </div>
          {!lifecycle.editable && lifecycle.allowedTransitions.length ? <p className="ui-v2-muted">Available lifecycle changes are calculated by the authoritative server for this exact document type and current status.</p> : null}
        </section>

        <DocumentOutputsPanel document={document} editable={!readOnly && lifecycle.editable} readOnly={readOnly} />

        <section className="ui-v2-surface ui-v2-form-stack">
          <div className="ui-v2-section-heading"><div><span className="ui-v2-eyebrow">Business chain</span><h2>Related documents</h2></div></div>
          {availableActions.length ? <div className="ui-v2-doc-lifecycle-actions">{availableActions.map((action) => <PrototypeButton key={action.action_key} size="sm" variant={action.button_tone === "warning" ? "secondary" : "quiet"} disabled={lifecycle.creatingRelated} onClick={() => { void createRelated(action.target_document_code); }}><Link2 size={14} /> {action.label}</PrototypeButton>)}</div> : <p className="ui-v2-muted">No related-document action is available for the current lifecycle state.</p>}
          {relationRows.length ? <div className="ui-v2-table-wrap"><table className="ui-v2-table"><thead><tr><th>Relation</th><th>From</th><th>To</th><th></th></tr></thead><tbody>{relationRows.map((relation) => { const otherId = relation.from_document === document.id ? relation.to_document : relation.from_document; const otherNumber = relation.from_document === document.id ? relation.to_document_number : relation.from_document_number; return <tr key={relation.id}><td>{relation.relation_type.replaceAll("_", " ")}</td><td>{relation.from_document_number || "—"}</td><td>{relation.to_document_number || "—"}</td><td className="ui-v2-text-right"><PrototypeButton size="sm" variant="quiet" onClick={() => onOpenDocument(otherId)}>Open {otherNumber || "document"}</PrototypeButton></td></tr>; })}</tbody></table></div> : <p className="ui-v2-muted">No linked documents yet.</p>}
        </section>
      </div>

      <PrototypeConfirmDialog open={issueOpen} title="Finalize this document?" description="Finalization locks the core business content. Later changes must use a related document rather than editing this record in place." confirmLabel="Finalize document" cancelLabel="Keep editing" onCancel={() => setIssueOpen(false)} onConfirm={() => { setIssueOpen(false); void lifecycle.issue().then(() => { setFeedback("Document finalized by the authoritative Rust lifecycle."); }); }} />
      <PrototypeConfirmDialog
        open={Boolean(transitionTarget)}
        title={transitionTarget ? `${transitionTarget.label}?` : "Update lifecycle?"}
        description={transitionTarget?.description || "The server will record this lifecycle transition and retain it in status history."}
        confirmLabel={transitionTarget?.label || "Update lifecycle"}
        cancelLabel="Keep current status"
        onCancel={() => setTransitionTarget(null)}
        onConfirm={() => {
          const target = transitionTarget;
          setTransitionTarget(null);
          if (!target) return;
          void lifecycle.transition(target.targetStatus).then((updated) => { setFeedback(`Lifecycle updated to ${updated.status_display || updated.status}.`); });
        }}
      />
      <PrototypeConfirmDialog open={deleteOpen} title="Delete this draft?" description="This cannot be undone. Finalized or linked documents cannot be deleted." confirmLabel="Delete draft" cancelLabel="Keep draft" onCancel={() => setDeleteOpen(false)} onConfirm={() => { setDeleteOpen(false); void lifecycle.deleteDraft().then(() => onBack()); }} />
      <PrototypeConfirmDialog open={archiveOpen} title="Archive this finalized document?" description="Archiving retains the record and its audit/business relationships while removing it from the active document lifecycle." confirmLabel="Archive document" cancelLabel="Keep active" onCancel={() => setArchiveOpen(false)} onConfirm={() => { setArchiveOpen(false); void lifecycle.archive().then(() => { setFeedback("Document archived."); }); }} />
    </>
  );
}
