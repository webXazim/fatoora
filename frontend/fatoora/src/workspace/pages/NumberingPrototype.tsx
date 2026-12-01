import { Check, Hash, LoaderCircle, RotateCcw, Save } from "lucide-react";
import { useEffect, useMemo, useState } from "react";

import { useGeneralDocumentDefinitions, useGeneralDocumentSequences, useGeneralSequenceMutations } from "../../features/documents/server";
import { useBackendRuntime } from "../../app/backend/runtime.helpers";
import type { DocumentSequence } from "../../features/documents/types";
import PrototypeButton from "../components/PrototypeButton";
import { PrototypeBackendErrorBanner } from "../components/PrototypeServerState";
import PrototypeStatus from "../components/PrototypeStatus";

type SequenceRow = {
  type: string;
  prefix: string;
  next: string;
  reset: "Yearly" | "Monthly" | "Never";
  backend?: DocumentSequence;
};
const initialRows: SequenceRow[] = [
  { type: "VAT Invoice", prefix: "INV-", next: "00282", reset: "Yearly" },
  { type: "Quotation", prefix: "QT-", next: "00193", reset: "Yearly" },
  { type: "Proforma Invoice", prefix: "PI-", next: "00074", reset: "Yearly" },
  { type: "Purchase Order", prefix: "PO-", next: "00082", reset: "Yearly" },
  { type: "Receipt Voucher", prefix: "RV-", next: "00041", reset: "Never" },
  { type: "Payment Voucher", prefix: "PV-", next: "00029", reset: "Never" },
  { type: "Credit Note", prefix: "CN-", next: "00019", reset: "Yearly" },
  { type: "Debit Note", prefix: "DN-", next: "00011", reset: "Yearly" },
];

function paddedNext(sequence: DocumentSequence) {
  const next = Math.max(1, Number(sequence.last_number ?? 0) + 1);
  return String(next).padStart(Math.max(1, Number(sequence.padding ?? 4)), "0");
}

function preview(row: SequenceRow) {
  if (!row.backend) {
    if (row.reset === "Never") return `${row.prefix}${row.next}`;
    if (row.reset === "Monthly") return `${row.prefix}2026-08-${row.next}`;
    return `${row.prefix}2026-${row.next}`;
  }
  const sequence = row.backend;
  const separator = sequence.separator ?? "-";
  const parts = [row.prefix];
  if (row.reset === "Yearly") parts.push(String(sequence.current_year ?? new Date().getFullYear()));
  parts.push(row.next);
  if (sequence.suffix) parts.push(sequence.suffix);
  return parts.filter(Boolean).join(separator);
}

export default function NumberingPrototype() {
  const runtime = useBackendRuntime();
  const sequencesQuery = useGeneralDocumentSequences();
  const definitionsQuery = useGeneralDocumentDefinitions();
  const mutations = useGeneralSequenceMutations();
  const productionMode = runtime.mode === "server";

  const serverRows = useMemo<SequenceRow[]>(() => {
    const names = new Map((definitionsQuery.data ?? []).map((definition) => [definition.id, definition.name]));
    return (sequencesQuery.data ?? []).map((sequence) => ({
      type: sequence.definition_name || names.get(sequence.definition) || sequence.definition_code || "Document",
      prefix: sequence.prefix ?? "",
      next: paddedNext(sequence),
      reset: sequence.reset_yearly === false ? "Never" : "Yearly",
      backend: sequence,
    }));
  }, [definitionsQuery.data, sequencesQuery.data]);

  const [prototypeRows, setPrototypeRows] = useState<SequenceRow[]>(initialRows);
  const rows = productionMode ? serverRows : prototypeRows;
  const [selected, setSelected] = useState(0);
  const [draft, setDraft] = useState<SequenceRow>(initialRows[0]);
  const [saved, setSaved] = useState(false);
  const row = rows[selected];

  useEffect(() => {
    if (!rows.length) return;
    const index = Math.min(selected, rows.length - 1);
    if (index !== selected) setSelected(index);
    setDraft(rows[index]);
    setSaved(false);
  }, [productionMode, sequencesQuery.data, definitionsQuery.data, prototypeRows]); // eslint-disable-line react-hooks/exhaustive-deps

  const changed = useMemo(() => Boolean(row) && JSON.stringify({ prefix: draft.prefix, next: draft.next, reset: draft.reset }) !== JSON.stringify({ prefix: row.prefix, next: row.next, reset: row.reset }), [draft, row]);
  function choose(index: number) { setSelected(index); setDraft(rows[index]); setSaved(false); }
  function save() {
    if (!row) return;
    if (!productionMode || !row.backend) {
      setPrototypeRows((current) => current.map((item, index) => index === selected ? { ...item, prefix: draft.prefix, next: draft.next, reset: draft.reset } : item));
      setSaved(true);
      return;
    }
    const nextNumber = Math.max(1, Number(draft.next) || 1);
    mutations.update.mutate(
      { sequence: row.backend, prefix: draft.prefix, nextNumber, resetYearly: draft.reset === "Yearly" },
      { onSuccess: () => setSaved(true) },
    );
  }
  function discard() { if (row) setDraft(row); setSaved(false); }
  const hasAuthoritativeBusiness = Boolean(runtime.businessId && /^[0-9a-f]{8}-[0-9a-f]{4}-[1-5][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/i.test(runtime.businessId));
  const loading = productionMode && (!hasAuthoritativeBusiness || sequencesQuery.isPending || definitionsQuery.isPending);
  const error = sequencesQuery.error ?? definitionsQuery.error ?? mutations.update.error;

  return <>
    <div className="ui-v2-page-header"><div className="ui-v2-page-header__copy"><span className="ui-v2-eyebrow">Documents · Administration</span><h1 className="ui-v2-title-lg">Document numbering</h1><p className="ui-v2-body">Control document prefixes, counters and reset rules without changing builder behavior.</p></div><div className="ui-v2-page-header__actions"><PrototypeStatus tone={error ? "warning" : "success"}>{error ? "Sequence attention" : "Sequences healthy"}</PrototypeStatus></div></div>
    <div className="ui-v2-page-stack ui-v2-admin-page">
      {productionMode && error ? <PrototypeBackendErrorBanner error={error} onRetry={() => { void Promise.all([sequencesQuery.refetch(), definitionsQuery.refetch()]); }} /> : null}
      <div className="ui-v2-admin-split">
        <section className="ui-v2-section">
          <div className="ui-v2-section__header"><div className="ui-v2-section__copy"><h2 className="ui-v2-title-sm">Sequences</h2><p className="ui-v2-caption">The next number is reserved only when the backend creates the document.</p></div></div>
          <div className="ui-v2-table-wrap"><table className="ui-v2-table ui-v2-numbering-table"><thead><tr><th>Document type</th><th>Prefix</th><th>Next</th><th>Reset</th><th>Preview</th></tr></thead><tbody>
            {loading ? <tr><td colSpan={5}><div className="ui-v2-doc-read-state"><LoaderCircle size={16} className="is-spinning" /><span>Loading server sequences…</span></div></td></tr> : null}
            {!loading && rows.map((item, index) => <tr key={item.backend?.id ?? item.type} tabIndex={0} data-selected={selected === index ? "true" : "false"} data-ui-v2-row-action="true" aria-keyshortcuts="Enter Space" onClick={() => choose(index)} onKeyDown={(event) => { if (event.key === "Enter" || event.key === " ") { event.preventDefault(); choose(index); } }}><td><span className="ui-v2-table__primary"><strong>{item.type}</strong><span>{item.backend?.is_active === false ? "Inactive sequence" : "Active sequence"}</span></span></td><td className="ui-v2-tabular">{item.prefix || "—"}</td><td className="ui-v2-tabular">{item.next}</td><td>{item.reset}</td><td className="ui-v2-tabular">{preview(item)}</td></tr>)}
          </tbody></table>{!loading && productionMode && rows.length === 0 ? <div className="ui-v2-management-empty"><Hash size={18} /><strong>No document sequences</strong><span>Bootstrap sequences for this business before creating numbered documents.</span></div> : null}</div>
        </section>
        <aside className="ui-v2-admin-editor">
          {row ? <>
            <div className="ui-v2-admin-editor__header"><span><Hash size={16} /></span><div><small>Edit sequence</small><strong>{draft.type}</strong></div></div>
            <label className="ui-v2-field"><span className="ui-v2-field__label">Prefix</span><input className="ui-v2-input" value={draft.prefix} onChange={(event) => { setDraft({ ...draft, prefix: event.target.value }); setSaved(false); }} /></label>
            <label className="ui-v2-field"><span className="ui-v2-field__label">Next number</span><input className="ui-v2-input" inputMode="numeric" value={draft.next} onChange={(event) => { setDraft({ ...draft, next: event.target.value.replace(/\D/g, "") }); setSaved(false); }} /></label>
            <label className="ui-v2-field"><span className="ui-v2-field__label">Reset rule</span><select className="ui-v2-select" value={draft.reset} onChange={(event) => { setDraft({ ...draft, reset: event.target.value as SequenceRow["reset"] }); setSaved(false); }}><option>Yearly</option>{!productionMode ? <option>Monthly</option> : null}<option>Never</option></select>{productionMode ? <small className="ui-v2-field__help">Monthly reset is hidden until the authoritative Rust sequence engine supports it.</small> : null}</label>
            <div className="ui-v2-admin-preview"><span>Next document</span><strong>{preview(draft)}</strong></div>
            <div className="ui-v2-admin-editor__actions"><PrototypeButton variant="quiet" disabled={!changed || mutations.update.isPending} onClick={discard}><RotateCcw size={14} /> Discard</PrototypeButton><PrototypeButton variant="primary" disabled={!changed || !draft.prefix.trim() || !draft.next.trim() || mutations.update.isPending} onClick={save}>{mutations.update.isPending ? <LoaderCircle size={14} className="is-spinning" /> : <Save size={14} />} Save sequence</PrototypeButton></div>
            {saved && !mutations.update.isPending ? <PrototypeStatus tone="success">Sequence saved</PrototypeStatus> : null}
            <div className="ui-v2-admin-safe-note"><Check size={14} /><span>Editing the format does not renumber existing documents.</span></div>
          </> : <div className="ui-v2-management-empty"><Hash size={18} /><strong>No sequence selected</strong><span>Select a server sequence to edit its future numbering.</span></div>}
        </aside>
      </div>
    </div>
  </>;
}
