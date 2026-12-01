import {
  FileCheck2,
  FilePlus2,
  FileText,
  LockKeyhole,
  Paperclip,
  ShieldCheck,
  Trash2,
  Upload,
} from "lucide-react";
import { useMemo, useRef, useState } from "react";

import PrototypeButton from "../../../components/PrototypeButton";
import PrototypeField from "../../../components/PrototypeField";
import PrototypeStatus from "../../../components/PrototypeStatus";
import {
  formatPhase2EvidenceBytes,
  getPhase2AdjustmentEvidencePolicy,
  phase2AdjustmentEvidenceCategories,
  phase2EvidenceRecordId,
} from "../phase2AdjustmentEvidence";
import type { Phase2AdjustmentEvidenceCategory, Phase2AdjustmentEvidenceRecord } from "../types";

type Props = {
  reasonCode: string;
  sourceInvoiceIds: string[];
  records: Phase2AdjustmentEvidenceRecord[];
  onChange: (records: Phase2AdjustmentEvidenceRecord[]) => void;
  actor?: string;
  readOnly?: boolean;
};

const ACCEPTED = ".pdf,.png,.jpg,.jpeg,.doc,.docx,.xls,.xlsx";
const MAX_BYTES = 10 * 1024 * 1024;

function localDate() {
  const now = new Date();
  const yyyy = now.getFullYear();
  const mm = String(now.getMonth() + 1).padStart(2, "0");
  const dd = String(now.getDate()).padStart(2, "0");
  return `${yyyy}-${mm}-${dd}`;
}

function defaultCategory(reasonCode: string): Phase2AdjustmentEvidenceCategory {
  return getPhase2AdjustmentEvidencePolicy(reasonCode).suggestedEvidence[0] ?? "Other";
}

export default function Phase2AdjustmentEvidencePanel({ reasonCode, sourceInvoiceIds, records, onChange, actor = "Current user", readOnly = false }: Props) {
  const policy = getPhase2AdjustmentEvidencePolicy(reasonCode);
  const fileRef = useRef<HTMLInputElement | null>(null);
  const [adding, setAdding] = useState(false);
  const [category, setCategory] = useState<Phase2AdjustmentEvidenceCategory>(() => defaultCategory(reasonCode));
  const [title, setTitle] = useState("");
  const [referenceNumber, setReferenceNumber] = useState("");
  const [evidenceDate, setEvidenceDate] = useState(localDate);
  const [description, setDescription] = useState("");
  const [file, setFile] = useState<File | null>(null);
  const [error, setError] = useState("");
  const required = policy.policy === "Required internally";
  const policyMet = !required || records.length > 0;
  const retainedCount = records.filter((record) => record.state === "Retained").length;
  const draftCount = records.length - retainedCount;
  const suggested = useMemo(() => new Set(policy.suggestedEvidence), [policy.suggestedEvidence]);

  function resetComposer() {
    setCategory(defaultCategory(reasonCode));
    setTitle("");
    setReferenceNumber("");
    setEvidenceDate(localDate());
    setDescription("");
    setFile(null);
    setError("");
    if (fileRef.current) fileRef.current.value = "";
  }

  function chooseFile(next: File | undefined) {
    setError("");
    if (!next) {
      setFile(null);
      return;
    }
    const extension = next.name.split(".").pop()?.toLowerCase() ?? "";
    if (!["pdf", "png", "jpg", "jpeg", "doc", "docx", "xls", "xlsx"].includes(extension)) {
      setError("Use PDF, image, Word or Excel evidence files.");
      setFile(null);
      return;
    }
    if (next.size > MAX_BYTES) {
      setError("Evidence files must be 10 MB or smaller in this prototype.");
      setFile(null);
      return;
    }
    setFile(next);
    if (!title.trim()) setTitle(next.name.replace(/\.[^.]+$/, ""));
  }

  function addRecord() {
    if (!file) {
      setError("Choose the supporting evidence file.");
      fileRef.current?.focus();
      return;
    }
    if (!title.trim()) {
      setError("Add a clear evidence title.");
      return;
    }
    const nowIso = new Date().toISOString();
    onChange([...records, {
      id: phase2EvidenceRecordId(),
      category,
      title: title.trim(),
      referenceNumber: referenceNumber.trim() || undefined,
      evidenceDate: evidenceDate || undefined,
      description: description.trim() || undefined,
      filename: file.name,
      sizeBytes: file.size,
      mimeType: file.type || "application/octet-stream",
      uploadedAt: nowIso,
      uploadedBy: actor,
      state: "Draft",
      retentionScope: "Issuance snapshot",
      sourceInvoiceIds: [...sourceInvoiceIds],
      reasonCodeSnapshot: reasonCode || undefined,
    }]);
    resetComposer();
    setAdding(false);
  }

  function removeRecord(recordId: string) {
    if (readOnly) return;
    onChange(records.filter((record) => record.id !== recordId));
  }

  return (
    <div className="ui-v2-phase2-adjustment-evidence" data-policy-met={policyMet ? "true" : "false"}>
      <header className="ui-v2-phase2-adjustment-evidence__head">
        <div className="ui-v2-phase2-adjustment-evidence__title">
          <span><ShieldCheck size={16} /></span>
          <div>
            <strong>Supporting evidence</strong>
            <small>Retain documentation supporting this adjustment for business, tax and audit purposes.</small>
          </div>
        </div>
        <div className="ui-v2-phase2-adjustment-evidence__policy">
          <PrototypeStatus tone={required ? (policyMet ? "success" : "warning") : "info"}>{policy.policy}</PrototypeStatus>
          <small>{records.length ? `${records.length} record${records.length === 1 ? "" : "s"}` : "No evidence added"}</small>
        </div>
      </header>

      <div className="ui-v2-phase2-adjustment-evidence__notice">
        <span><LockKeyhole size={15} /></span>
        <div><strong>Business compliance evidence — not a ZATCA XML attachment</strong><p>{policy.policyDetail} Files retained at finalization become part of the immutable note evidence snapshot.</p></div>
      </div>

      {policy.suggestedEvidence.length ? (
        <div className="ui-v2-phase2-adjustment-evidence__suggestions" aria-label="Suggested evidence">
          <span>Suggested</span>
          {policy.suggestedEvidence.map((item) => <em key={item}>{item}</em>)}
        </div>
      ) : null}

      {records.length ? (
        <div className="ui-v2-phase2-adjustment-evidence__list">
          {records.map((record) => (
            <div key={record.id} className="ui-v2-phase2-adjustment-evidence__record">
              <span className="ui-v2-phase2-adjustment-evidence__file-icon">{record.state === "Retained" ? <FileCheck2 size={16} /> : <FileText size={16} />}</span>
              <div className="ui-v2-phase2-adjustment-evidence__record-copy">
                <strong>{record.title}</strong>
                <small>{record.category} · {record.filename} · {formatPhase2EvidenceBytes(record.sizeBytes)}</small>
                <span>{[record.referenceNumber, record.evidenceDate].filter(Boolean).join(" · ") || "No external reference"}{record.description ? ` · ${record.description}` : ""}</span>
              </div>
              <div className="ui-v2-phase2-adjustment-evidence__record-state">
                <PrototypeStatus tone={record.state === "Retained" ? "success" : "neutral"}>{record.state}</PrototypeStatus>
                <small>{record.state === "Retained" ? record.retentionScope : "Will lock at finalization"}</small>
              </div>
              {!readOnly && record.state === "Draft" ? <PrototypeButton iconOnly size="sm" variant="quiet" aria-label={`Remove ${record.title}`} onClick={() => removeRecord(record.id)}><Trash2 size={14} /></PrototypeButton> : <span className="ui-v2-phase2-adjustment-evidence__locked"><LockKeyhole size={13} /></span>}
            </div>
          ))}
        </div>
      ) : (
        <div className="ui-v2-phase2-adjustment-evidence__empty">
          <span><Paperclip size={17} /></span>
          <div><strong>{required ? "Evidence required by company policy" : "No supporting evidence retained yet"}</strong><small>{required ? "Add at least one supporting record before finalization." : "Evidence is recommended when it materially supports the reason for this adjustment."}</small></div>
        </div>
      )}

      {!readOnly ? (
        <div className="ui-v2-phase2-adjustment-evidence__actions">
          {!adding ? <PrototypeButton size="sm" onClick={() => { setCategory(defaultCategory(reasonCode)); setAdding(true); }}><FilePlus2 size={14} /> Add evidence</PrototypeButton> : null}
          {records.length ? <span>{draftCount ? `${draftCount} draft record${draftCount === 1 ? "" : "s"} will be frozen with this note.` : `${retainedCount} retained record${retainedCount === 1 ? "" : "s"}.`}</span> : null}
        </div>
      ) : null}

      {adding && !readOnly ? (
        <div className="ui-v2-phase2-adjustment-evidence__composer">
          <div className="ui-v2-phase2-adjustment-evidence__composer-head"><div><strong>Add supporting evidence</strong><small>Describe the business evidence, then choose the retained file.</small></div><PrototypeButton size="sm" variant="quiet" onClick={() => { resetComposer(); setAdding(false); }}>Cancel</PrototypeButton></div>
          <div className="ui-v2-form-grid ui-v2-builder-field-grid">
            <PrototypeField className="ui-v2-col-6" label="Evidence type" kind="select" value={category} onChange={(event) => setCategory(event.target.value as Phase2AdjustmentEvidenceCategory)} options={phase2AdjustmentEvidenceCategories.map((item) => ({ value: item, label: suggested.has(item) ? `${item} · suggested` : item }))} required />
            <PrototypeField className="ui-v2-col-6" label="Evidence title" value={title} onChange={(event) => setTitle(event.target.value)} placeholder="e.g. Return receipt — Riyadh warehouse" required />
            <PrototypeField className="ui-v2-col-6" label="Reference number" value={referenceNumber} onChange={(event) => setReferenceNumber(event.target.value)} placeholder="Optional reference" />
            <PrototypeField className="ui-v2-col-6" label="Evidence date" type="date" value={evidenceDate} onChange={(event) => setEvidenceDate(event.target.value)} />
            <PrototypeField className="ui-v2-col-12" label="Description" kind="textarea" rows={2} value={description} onChange={(event) => setDescription(event.target.value)} placeholder="Optional audit context linking this evidence to the adjustment." />
          </div>
          <label className="ui-v2-phase2-adjustment-evidence__upload" data-has-file={file ? "true" : "false"}>
            <input ref={fileRef} type="file" accept={ACCEPTED} onChange={(event) => chooseFile(event.target.files?.[0])} />
            <span><Upload size={16} /></span>
            <div>{file ? <><strong>{file.name}</strong><small>{formatPhase2EvidenceBytes(file.size)} · ready to add</small></> : <><strong>Choose evidence file</strong><small>PDF, image, Word or Excel · up to 10 MB</small></>}</div>
          </label>
          {error ? <div className="ui-v2-phase2-adjustment-evidence__error" role="alert">{error}</div> : null}
          <div className="ui-v2-phase2-adjustment-evidence__composer-actions"><PrototypeButton size="sm" variant="primary" onClick={addRecord}><Paperclip size={14} /> Add to note</PrototypeButton></div>
        </div>
      ) : null}
    </div>
  );
}
