import { ChevronLeft, ChevronRight, Database, Save, Trash2 } from "lucide-react";
import { useState, type FormEvent } from "react";

import PrototypeButton from "../../../components/PrototypeButton";
import PrototypeFormDrawer, { PrototypeFormCancelButton, PrototypeFormContext, PrototypeFormFooter, PrototypeFormSection, PrototypeFormSubmitButton } from "../../../components/PrototypeFormDrawer";
import type { Phase2SavedView, Phase2ServerQueryContract } from "../phase2Scale";
import { phase2ServerQueryDescription } from "../phase2Scale";

type Props = {
  contract: Phase2ServerQueryContract;
  total: number;
  savedViews: Phase2SavedView[];
  activeSavedViewId?: string;
  onApplySavedView: (view: Phase2SavedView) => void;
  onDeleteSavedView: (view: Phase2SavedView) => void | Promise<void>;
  onSaveView: (name: string) => void | Promise<void>;
  page: number;
  pages: number;
  pageSize: number;
  onPage: (page: number) => void;
  onPageSize: (size: number) => void;
  sortValue?: string;
  sortOptions?: Array<{ value: string; label: string }>;
  onSort?: (value: string) => void;
};

export default function Phase2DataControls({ contract, total, savedViews, activeSavedViewId = "", onApplySavedView, onDeleteSavedView, onSaveView, page, pages, pageSize, onPage, onPageSize, sortValue, sortOptions = [], onSort }: Props) {
  const [saving, setSaving] = useState(false);
  const active = savedViews.find((view) => view.id === activeSavedViewId);
  return <>
    <div className="ui-v2-phase2-data-controls" aria-label="Large data controls">
      <div className="ui-v2-phase2-data-source"><Database size={14} /><span><strong>Server-paged contract</strong><small>{total.toLocaleString()} matched · {phase2ServerQueryDescription(contract)}</small></span></div>
      <div className="ui-v2-phase2-data-actions">
        <label className="ui-v2-compact-select"><select aria-label="Open saved ZATCA view" value={activeSavedViewId} onChange={(event) => { const view = savedViews.find((item) => item.id === event.target.value); if (view) onApplySavedView(view); }}><option value="">Saved views…</option>{savedViews.map((view) => <option key={view.id} value={view.id}>{view.name}</option>)}</select></label>
        {active ? <PrototypeButton size="sm" variant="quiet" iconOnly aria-label={`Delete saved view ${active.name}`} onClick={() => { void onDeleteSavedView(active); }}><Trash2 size={13} /></PrototypeButton> : null}
        <PrototypeButton size="sm" variant="quiet" onClick={() => setSaving(true)}><Save size={13} /> Save view</PrototypeButton>
        {sortValue && sortOptions.length && onSort ? <label className="ui-v2-compact-select ui-v2-phase2-sort"><span className="ui-v2-sr-only">Sort results</span><select aria-label="Sort ZATCA results" value={sortValue} onChange={(event) => onSort(event.target.value)}>{sortOptions.map((option) => <option key={option.value} value={option.value}>{option.label}</option>)}</select></label> : null}
        <label className="ui-v2-compact-select ui-v2-phase2-page-size"><span className="ui-v2-sr-only">Rows per page</span><select value={pageSize} onChange={(event) => onPageSize(Number(event.target.value))}><option value={25}>25 / page</option><option value={50}>50 / page</option><option value={100}>100 / page</option></select></label>
        <div className="ui-v2-phase2-pagination-mini"><PrototypeButton size="sm" variant="quiet" iconOnly aria-label="Previous page" disabled={page <= 1} onClick={() => onPage(page - 1)}><ChevronLeft size={14} /></PrototypeButton><span>Page <strong>{page}</strong> of {pages}</span><PrototypeButton size="sm" variant="quiet" iconOnly aria-label="Next page" disabled={page >= pages} onClick={() => onPage(page + 1)}><ChevronRight size={14} /></PrototypeButton></div>
      </div>
    </div>
    {saving ? <SaveViewDrawer onClose={() => setSaving(false)} onSave={async (name) => { await onSaveView(name); setSaving(false); }} /> : null}
  </>;
}

function SaveViewDrawer({ onClose, onSave }: { onClose: () => void; onSave: (name: string) => void | Promise<void> }) {
  const [name, setName] = useState("");
  const [error, setError] = useState("");
  async function submit(event: FormEvent<HTMLFormElement>) { event.preventDefault(); if (!name.trim()) return; setError(""); try { await onSave(name.trim()); } catch (cause) { setError(cause instanceof Error ? cause.message : "Unable to save this view."); } }
  return <PrototypeFormDrawer eyebrow="ZATCA Phase 2 · Personal view" title="Save current view" description="Save the active search and filters. Production data remains live and is queried again whenever the view is opened." size="compact" onClose={onClose} onSubmit={submit} dirty={Boolean(name)} validationErrors={error ? [error] : []} initialFocusSelector="[data-saved-view-name]" context={<PrototypeFormContext icon={<Save size={15} />} title="Reusable workspace view" meta="Filters only · no document data copied" />} footer={<PrototypeFormFooter note="Saved views are personal UI preferences. Server-side authorization and branch/EGS scope are always re-applied when opened."><PrototypeFormCancelButton>Cancel</PrototypeFormCancelButton><PrototypeFormSubmitButton disabled={!name.trim()}>Save view</PrototypeFormSubmitButton></PrototypeFormFooter>}>
    <PrototypeFormSection title="View name" description="Use a short operational label such as Reporting overdue or Riyadh clearance warnings."><label className="ui-v2-field"><span className="ui-v2-field__label">Name *</span><input data-saved-view-name className="ui-v2-input" maxLength={80} value={name} onChange={(event) => setName(event.target.value)} placeholder="Reporting overdue" /></label></PrototypeFormSection>
  </PrototypeFormDrawer>;
}
