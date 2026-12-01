import {
  ArrowRight,
  Box,
  CalendarDays,
  Download,
  FileArchive,
  FileCheck2,
  FileClock,
  FileCode2,
  FileJson2,
  Filter,
  HardDrive,
  History,
  KeyRound,
  Search,
  Send,
  ShieldCheck,
} from "lucide-react";
import { useEffect, useMemo, useState } from "react";

import PrototypeButton from "../../../components/PrototypeButton";
import PrototypeStatus from "../../../components/PrototypeStatus";
import Phase2DataControls from "../components/Phase2DataControls";
import {
  buildPhase2AuditEvents,
  buildPhase2AuditPackage,
  buildPhase2DeviceAuditPackage,
  exportPhase2AuditCsv,
  getPhase2EvidenceIndex,
  parsePhase2AuditDate,
  type Phase2AuditCategory,
  type Phase2AuditEvent,
} from "../phase2Audit";
import type { Phase2DevicePrototypeData } from "../phase2DeviceLifecycle";
import { downloadPhase2TextFile } from "../phase2Evidence";
import type { Phase2AccessContext } from "../phase2Access";
import { buildPhase2ServerQueryContract, deletePhase2SavedView, loadPhase2SavedViews, phase2PageSlice, savePhase2SavedView, type Phase2SavedView } from "../phase2Scale";
import { canPhase2ComplianceAction, phase2RequiredRole, type Phase2ProductionControlsState } from "../phase2ProductionControls";
import type { Phase2AccountingPrototypeData, Phase2AccountingRole } from "../types";
import { downloadPhase2EvidencePackApi, exportPhase2AuditTrailApi, usePhase2AuditTrailAuthority } from "../../../../features/zatca/server";

type Props = {
  data: Phase2AccountingPrototypeData;
  deviceData: Phase2DevicePrototypeData;
  onOpenDocument: (invoiceId: string) => void;
  onOpenAttempt: (invoiceId: string, eventId: string) => void;
  onOpenDevice: (deviceId?: string) => void;
  role: Phase2AccountingRole;
  access?: Phase2AccessContext;
  controls: Phase2ProductionControlsState;
  businessId: string;
  serverAuthority?: boolean;
};

type WindowFilter = "All time" | "24 hours" | "7 days" | "30 days";
type StatusFilter = "All statuses" | "Success" | "Attention" | "Neutral";

const categoryOptions: Array<"All categories" | Phase2AuditCategory> = ["All categories", "Document", "Validation", "Submission", "Delivery", "Accounting", "Relationship", "Evidence", "Device", "Credential"];

function statusLabel(tone: Phase2AuditEvent["tone"]): StatusFilter {
  if (tone === "success") return "Success";
  if (tone === "warning" || tone === "danger") return "Attention";
  return "Neutral";
}

function eventIcon(category: Phase2AuditCategory) {
  if (category === "Submission") return <FileCode2 size={15} />;
  if (category === "Delivery") return <Send size={15} />;
  if (category === "Validation") return <FileCheck2 size={15} />;
  if (category === "Accounting") return <FileClock size={15} />;
  if (category === "Device") return <HardDrive size={15} />;
  if (category === "Credential") return <KeyRound size={15} />;
  if (category === "Relationship") return <Box size={15} />;
  if (category === "Evidence") return <FileArchive size={15} />;
  return <FileJson2 size={15} />;
}

function withinWindow(event: Phase2AuditEvent, window: WindowFilter, now: Date) {
  if (window === "All time") return true;
  const age = now.getTime() - parsePhase2AuditDate(event.occurredAt, now).getTime();
  const limit = window === "24 hours" ? 86_400_000 : window === "7 days" ? 7 * 86_400_000 : 30 * 86_400_000;
  return age >= 0 && age <= limit;
}

export default function Phase2AuditTrailPrototype({ data, deviceData, onOpenDocument, onOpenAttempt, onOpenDevice, role, access, controls, businessId, serverAuthority = false }: Props) {
  const savedViewNamespace = `${businessId}:${access?.userId || "anonymous"}`;
  const [search, setSearch] = useState("");
  const [category, setCategory] = useState<(typeof categoryOptions)[number]>("All categories");
  const [status, setStatus] = useState<StatusFilter>("All statuses");
  const [window, setWindow] = useState<WindowFilter>("All time");
  const [selectedId, setSelectedId] = useState("");
  const [page, setPage] = useState(1);
  const [pageSize, setPageSize] = useState(25);
  const [savedViews, setSavedViews] = useState<Phase2SavedView[]>(() => serverAuthority ? [] : loadPhase2SavedViews("audit-trail", savedViewNamespace));
  const [activeSavedViewId, setActiveSavedViewId] = useState("");
  const now = useMemo(() => new Date(), [data, deviceData]);
  const localEvents = useMemo(() => buildPhase2AuditEvents(data, deviceData), [data, deviceData]);

  const visible = useMemo(() => {
    const query = search.trim().toLowerCase();
    return localEvents.filter((event) => {
      if (category !== "All categories" && event.category !== category) return false;
      if (status !== "All statuses" && statusLabel(event.tone) !== status) return false;
      if (!withinWindow(event, window, now)) return false;
      if (!query) return true;
      return [event.actor, event.category, event.action, event.detail, event.target, event.status, event.id]
        .some((value) => value.toLowerCase().includes(query));
    });
  }, [category, localEvents, now, search, status, window]);

  const localResult = useMemo(() => phase2PageSlice(visible, page, pageSize), [page, pageSize, visible]);
  const auditQuery = { search, category, status, window, page, pageSize };
  const auditAuthority = usePhase2AuditTrailAuthority({ enabled: serverAuthority, businessId, query: auditQuery });
  const serverPage = auditAuthority.audit.data;
  const result = serverAuthority && serverPage ? { rows: serverPage.results as unknown as Phase2AuditEvent[], total: serverPage.total, page: serverPage.page, pages: serverPage.pages } : localResult;
  const pagedEvents = result.rows;
  const effectiveSavedViews = serverAuthority ? auditAuthority.savedViews : savedViews;
  const queryContract = buildPhase2ServerQueryContract({ resource: "audit-trail", search, filters: { category, status, window }, page: result.page, pageSize, sort: "occurredAt", direction: "desc", scopeSummary: serverAuthority && serverPage ? serverPage.scope.summary : (access?.zatcaScopeLabel ?? "Entire business") });

  useEffect(() => { setPage(1); }, [category, search, status, window]);
  useEffect(() => { if (serverAuthority) return; setSavedViews(loadPhase2SavedViews("audit-trail", savedViewNamespace)); setActiveSavedViewId(""); }, [savedViewNamespace, serverAuthority]);
  useEffect(() => {
    if (!pagedEvents.length) { setSelectedId(""); return; }
    if (!pagedEvents.some((event) => event.id === selectedId)) setSelectedId(pagedEvents[0].id);
  }, [pagedEvents, selectedId]);

  const selected = pagedEvents.find((event) => event.id === selectedId) ?? pagedEvents[0];
  const selectedInvoice = selected?.invoiceId ? data.invoices.find((item) => item.id === selected.invoiceId) : undefined;
  const selectedDevice = selected?.deviceId ? deviceData.devices.find((item) => item.id === selected.deviceId) : undefined;
  const selectedDeviceHistory = serverAuthority ? [] : (selectedDevice ? deviceData.auditEvents.filter((item) => item.deviceId === selectedDevice.id) : []);
  const evidence = serverAuthority ? [] : (selectedInvoice ? getPhase2EvidenceIndex(data, selectedInvoice.id) : []);
  const selectedServerRecordId = serverAuthority ? serverPage?.results.find((event) => event.id === selected?.id)?.recordId : undefined;
  const submissionCount = serverAuthority && serverPage ? serverPage.summary.submissionCount : localEvents.filter((event) => event.category === "Submission").length;
  const attentionCount = serverAuthority && serverPage ? serverPage.summary.attentionCount : localEvents.filter((event) => event.tone === "warning" || event.tone === "danger").length;
  const evidenceRecordCount = serverAuthority && serverPage ? serverPage.summary.evidenceRecordCount : data.invoices.reduce((sum, invoice) => sum + getPhase2EvidenceIndex(data, invoice.id).length, 0);
  const auditEventCount = serverAuthority && serverPage ? serverPage.summary.auditEvents : localEvents.length;
  const canExportEvidence = serverAuthority ? Boolean(serverPage?.capabilities.canExport) : canPhase2ComplianceAction(role, controls, "Export compliance evidence", access?.zatcaPermissions);
  const exportRequirement = phase2RequiredRole(controls, "Export compliance evidence");

  function applySavedView(view: Phase2SavedView) {
    setSearch(String(view.state.search ?? ""));
    setCategory((view.state.category as (typeof categoryOptions)[number]) || "All categories");
    setStatus((view.state.status as StatusFilter) || "All statuses");
    setWindow((view.state.window as WindowFilter) || "All time");
    setPageSize(Number(view.state.pageSize) || 25);
    setPage(1);
    setActiveSavedViewId(view.id);
  }

  async function saveCurrentView(name: string) {
    const state = { search, category, status, window, pageSize };
    if (serverAuthority) {
      const saved = await auditAuthority.createSavedView({ name, state });
      setActiveSavedViewId(saved.id);
      return;
    }
    const saved = savePhase2SavedView("audit-trail", name, state, savedViewNamespace);
    setSavedViews(loadPhase2SavedViews("audit-trail", savedViewNamespace));
    setActiveSavedViewId(saved.id);
  }

  const openSelected = () => {
    if (!selected) return;
    if (selected.targetKind === "attempt" && selected.invoiceId && selected.submissionEventId) { onOpenAttempt(selected.invoiceId, selected.submissionEventId); return; }
    if (selected.targetKind === "device") { onOpenDevice(selected.deviceId); return; }
    if (selected.invoiceId) onOpenDocument(selected.invoiceId);
  };

  const downloadBlob = (blob: Blob, filename: string) => {
    const url = URL.createObjectURL(blob);
    const anchor = document.createElement("a");
    anchor.href = url; anchor.download = filename; document.body.appendChild(anchor); anchor.click(); anchor.remove(); URL.revokeObjectURL(url);
  };
  const exportCsv = async () => {
    if (serverAuthority) { const exported = await exportPhase2AuditTrailApi({ ...auditQuery, page: 1 }); downloadBlob(exported.blob, exported.filename); return; }
    downloadPhase2TextFile("zatca-phase2-audit.csv", exportPhase2AuditCsv(visible), "text/csv");
  };
  const exportPackage = async () => {
    if (serverAuthority) {
      if (!selectedServerRecordId) return;
      const exported = await downloadPhase2EvidencePackApi(selectedServerRecordId);
      downloadBlob(exported.blob, exported.filename);
      return;
    }
    if (selectedInvoice) {
      const auditPackage = buildPhase2AuditPackage(data, deviceData, selectedInvoice.id);
      if (auditPackage) downloadPhase2TextFile(`${selectedInvoice.id}-audit-package.json`, JSON.stringify(auditPackage, null, 2), "application/json");
      return;
    }
    if (selectedDevice) {
      const auditPackage = buildPhase2DeviceAuditPackage(deviceData, selectedDevice.id);
      if (auditPackage) downloadPhase2TextFile(`${selectedDevice.id}-audit-package.json`, JSON.stringify(auditPackage, null, 2), "application/json");
    }
  };

  return (
    <>
      <div className="ui-v2-page-header ui-v2-phase2-page-header">
        <div className="ui-v2-page-header__copy">
          <span className="ui-v2-eyebrow">ZATCA Phase 2 · Compliance</span>
          <h1 className="ui-v2-title-lg">Audit trail</h1>
          <p className="ui-v2-body">Read-only history of Phase 2 documents, submissions, EGS units and Production CSID events.{serverAuthority ? " Includes production and test environments." : ""}</p>
        </div>
        <div className="ui-v2-page-header__actions"><PrototypeButton size="sm" disabled={!canExportEvidence} title={!canExportEvidence ? `Requires ${exportRequirement}.` : undefined} onClick={exportCsv}><Download size={14} /> Export CSV</PrototypeButton></div>
      </div>

      <div className="ui-v2-page-stack ui-v2-phase2-audit-page">
        <section className="ui-v2-phase2-audit-summary" aria-label="Audit summary">
          <div><span>Audit events</span><strong>{auditEventCount}</strong><small>Read-only history</small></div>
          <div><span>ZATCA attempts</span><strong>{submissionCount}</strong><small>Clearance + reporting</small></div>
          <div><span>Needs attention</span><strong>{attentionCount}</strong><small>Warnings + failures</small></div>
          <div><span>Evidence records</span><strong>{evidenceRecordCount}</strong><small>Technical + business evidence</small></div>
        </section>

        <section className="ui-v2-register ui-v2-phase2-audit-register">
          <div className="ui-v2-management-toolbar ui-v2-phase2-audit-toolbar">
            <div className="ui-v2-filter-bar__search ui-v2-management-search"><Search size={15} /><input aria-label="Search audit trail" className="ui-v2-input" value={search} onChange={(event) => setSearch(event.target.value)} placeholder="Search document, device, code or event" /></div>
            <div className="ui-v2-management-toolbar__actions">
              <label className="ui-v2-compact-select"><Filter size={14} /><select aria-label="Audit category" value={category} onChange={(event) => setCategory(event.target.value as typeof category)}>{categoryOptions.map((item) => <option key={item}>{item}</option>)}</select></label>
              <label className="ui-v2-compact-select"><ShieldCheck size={14} /><select aria-label="Audit status" value={status} onChange={(event) => setStatus(event.target.value as StatusFilter)}><option>All statuses</option><option>Success</option><option>Attention</option><option>Neutral</option></select></label>
              <label className="ui-v2-compact-select"><CalendarDays size={14} /><select aria-label="Audit time window" value={window} onChange={(event) => setWindow(event.target.value as WindowFilter)}><option>All time</option><option>24 hours</option><option>7 days</option><option>30 days</option></select></label>
            </div>
          </div>
          <Phase2DataControls contract={queryContract} total={result.total} savedViews={effectiveSavedViews} activeSavedViewId={activeSavedViewId} onApplySavedView={applySavedView} onDeleteSavedView={(view) => { if (serverAuthority) { void auditAuthority.deleteSavedView(view.id); } else { deletePhase2SavedView(view.id, savedViewNamespace); setSavedViews(loadPhase2SavedViews("audit-trail", savedViewNamespace)); } setActiveSavedViewId(""); }} onSaveView={saveCurrentView} page={result.page} pages={result.pages} pageSize={pageSize} onPage={setPage} onPageSize={(size) => { setPageSize(size); setPage(1); }} />

          <div className="ui-v2-phase2-audit-workspace">
            <div className="ui-v2-phase2-audit-table-wrap">
              <table className="ui-v2-table ui-v2-phase2-audit-table">
                <thead><tr><th>Time</th><th>Event</th><th>Target</th><th>Category</th><th>Status</th><th aria-label="Open" /></tr></thead>
                <tbody>
                  {pagedEvents.map((event) => <tr key={event.id} data-selected={event.id === selected?.id ? "true" : undefined} data-ui-v2-row-action="true" aria-keyshortcuts="Enter Space" tabIndex={0} onClick={() => setSelectedId(event.id)}>
                    <td><span className="ui-v2-table__primary"><strong>{event.occurredAt}</strong><span>{event.actor}</span></span></td>
                    <td><span className="ui-v2-phase2-audit-event"><i>{eventIcon(event.category)}</i><span><strong>{event.action}</strong><small>{event.detail}</small></span></span></td>
                    <td className="ui-v2-tabular">{event.target}</td>
                    <td>{event.category}</td>
                    <td><PrototypeStatus tone={event.tone}>{event.status}</PrototypeStatus></td>
                    <td><button type="button" className="ui-v2-phase2-audit-open" aria-label={`Inspect ${event.action}`} onClick={(click) => { click.stopPropagation(); setSelectedId(event.id); }}><ArrowRight size={14} /></button></td>
                  </tr>)}
                  {!result.total ? <tr><td colSpan={6}><div className="ui-v2-phase2-audit-empty"><History size={20} /><strong>No matching audit events</strong><span>Change the filters or search query.</span></div></td></tr> : null}
                </tbody>
              </table>
            </div>

            <aside className="ui-v2-phase2-audit-detail" aria-label="Audit event detail">
              {selected ? <>
                <div className="ui-v2-phase2-audit-detail__head"><span>{eventIcon(selected.category)}</span><div><small>{selected.category}</small><h2>{selected.action}</h2><p>{selected.target}</p></div><PrototypeStatus tone={selected.tone}>{selected.status}</PrototypeStatus></div>
                <dl className="ui-v2-phase2-audit-detail__meta">
                  <div><dt>Time</dt><dd>{selected.occurredAt}</dd></div>
                  <div><dt>Actor</dt><dd>{selected.actor}</dd></div>
                  <div><dt>Event ID</dt><dd className="ui-v2-tabular">{selected.id}</dd></div>
                  <div><dt>Evidence</dt><dd>{selected.evidenceCount ? `${selected.evidenceCount} retained item${selected.evidenceCount === 1 ? "" : "s"}` : "Event history"}</dd></div>
                </dl>
                <div className="ui-v2-phase2-audit-detail__message"><strong>Recorded event</strong><p>{selected.detail}</p></div>

                {selectedInvoice ? <div className="ui-v2-phase2-audit-evidence">
                  <div className="ui-v2-phase2-audit-evidence__head"><div><span>Compliance evidence</span><strong>{selectedInvoice.id}</strong></div><FileArchive size={16} /></div>
                  <div className="ui-v2-phase2-audit-evidence__list">{evidence.slice(0, 5).map((item) => <div key={item.id}><FileCheck2 size={14} /><span><strong>{item.label}</strong><small>{item.id} · {item.state}</small></span></div>)}</div>
                  {evidence.length > 5 ? <small className="ui-v2-phase2-audit-evidence__more">+{evidence.length - 5} more retained evidence item{evidence.length - 5 === 1 ? "" : "s"}</small> : null}
                  <PrototypeButton size="sm" disabled={!canExportEvidence || (serverAuthority && !selectedServerRecordId)} title={!canExportEvidence ? `Requires ${exportRequirement}.` : serverAuthority && !selectedServerRecordId ? "No document evidence pack is associated with this event." : undefined} onClick={exportPackage}><FileArchive size={13} /> Export audit package</PrototypeButton>
                </div> : null}
                {selectedDevice ? <div className="ui-v2-phase2-audit-evidence">
                  <div className="ui-v2-phase2-audit-evidence__head"><div><span>Invoicing-unit audit evidence</span><strong>{selectedDevice.name} · {selectedDevice.id}</strong></div><HardDrive size={16} /></div>
                  <div className="ui-v2-phase2-audit-evidence__list">{selectedDeviceHistory.slice(0, 5).map((item) => <div key={item.id}><ShieldCheck size={14} /><span><strong>{item.action}</strong><small>{item.occurredAt} · {item.actor}</small></span></div>)}</div>
                  {selectedDeviceHistory.length > 5 ? <small className="ui-v2-phase2-audit-evidence__more">+{selectedDeviceHistory.length - 5} more retained device event{selectedDeviceHistory.length - 5 === 1 ? "" : "s"}</small> : null}
                  <PrototypeButton size="sm" disabled={!canExportEvidence || (serverAuthority && !selectedServerRecordId)} title={!canExportEvidence ? `Requires ${exportRequirement}.` : serverAuthority && !selectedServerRecordId ? "No document evidence pack is associated with this event." : undefined} onClick={exportPackage}><FileArchive size={13} /> Export audit package</PrototypeButton>
                </div> : null}

                <div className="ui-v2-phase2-audit-detail__actions"><PrototypeButton size="sm" variant="primary" onClick={openSelected}>{selected.targetKind === "attempt" ? "View submission attempt" : selected.targetKind === "device" ? "Manage device" : "Open lifecycle"}<ArrowRight size={13} /></PrototypeButton></div>
                <p className="ui-v2-phase2-audit-readonly"><ShieldCheck size={13} /> Audit records and retained compliance evidence are read-only.</p>
              </> : <div className="ui-v2-phase2-audit-empty"><History size={20} /><strong>Select an audit event</strong><span>Event context and retained evidence will appear here.</span></div>}
            </aside>
          </div>
          <div className="ui-v2-register-footer"><span>{result.total.toLocaleString()} matched · showing {pagedEvents.length} on page {result.page}</span><span><ShieldCheck size={12} /> Phase 2 history is read-only</span></div>
        </section>
      </div>
    </>
  );
}
