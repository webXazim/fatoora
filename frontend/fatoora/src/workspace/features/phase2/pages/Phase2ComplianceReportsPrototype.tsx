import {
  AlertTriangle,
  ArrowRight,
  CalendarDays,
  ChevronRight,
  Download,
  FileArchive,
  FileCheck2,
  Filter,
  History,
  Search,
  ShieldCheck,
} from "lucide-react";
import { useEffect, useMemo, useState } from "react";

import PrototypeButton from "../../../components/PrototypeButton";
import PrototypeStatus from "../../../components/PrototypeStatus";
import Phase2DataControls from "../components/Phase2DataControls";
import { downloadPhase2TextFile } from "../phase2Evidence";
import { canPhase2ComplianceAction, phase2RequiredRole, type Phase2ProductionControlsState } from "../phase2ProductionControls";
import type { Phase2AccessContext } from "../phase2Access";
import { buildPhase2ServerQueryContract, deletePhase2SavedView, loadPhase2SavedViews, phase2PageSlice, savePhase2SavedView, stablePhase2Sort, type Phase2SavedView } from "../phase2Scale";
import type { Phase2DevicePrototypeData } from "../phase2DeviceLifecycle";
import type { Phase2IssuingStructureData } from "../phase2IssuingStructure";
import {
  buildPhase2ComplianceEvidencePackage,
  buildPhase2ComplianceRows,
  phase2ReportDateValue,
  summarizePhase2ComplianceRows,
  type Phase2ComplianceEvidenceState,
  type Phase2ComplianceReportRow,
} from "../phase2ComplianceReports";
import { formatSar } from "../selectors";
import type { Phase2AccountingPrototypeData, Phase2AccountingRole } from "../types";
import { exportPhase2ComplianceEvidenceManifestApi, exportPhase2ComplianceReportsApi, usePhase2ComplianceReportsAuthority } from "../../../../features/zatca/server";

type ReportTab = "Register" | "Exceptions" | "Evidence";
type DatePreset = "This month" | "Last 30 days" | "All activity" | "Custom";
const outcomeOptions = [
  "All outcomes",
  "Cleared",
  "Cleared with warning",
  "Reported",
  "Reported with warning",
  "Rejected",
  "Retry available",
  "Reporting overdue",
  "Reporting pending",
  "Ready for clearance",
  "Needs review",
  "Draft",
];

function isoDate(date: Date) {
  const year = date.getFullYear();
  const month = `${date.getMonth() + 1}`.padStart(2, "0");
  const day = `${date.getDate()}`.padStart(2, "0");
  return `${year}-${month}-${day}`;
}

function dateRange(preset: DatePreset, now: Date) {
  if (preset === "All activity") return { from: "2020-01-01", to: isoDate(now) };
  if (preset === "Last 30 days") {
    const from = new Date(now);
    from.setDate(from.getDate() - 29);
    return { from: isoDate(from), to: isoDate(now) };
  }
  return { from: isoDate(new Date(now.getFullYear(), now.getMonth(), 1)), to: isoDate(now) };
}

function csvCell(value: unknown) {
  return `"${String(value ?? "").replaceAll('"', '""')}"`;
}

function evidenceTone(state: Phase2ComplianceEvidenceState) {
  if (state === "Complete") return "success" as const;
  if (state === "Evidence review") return "danger" as const;
  if (state === "Recommended evidence missing") return "warning" as const;
  return "neutral" as const;
}

function evidenceLabel(row: Phase2ComplianceReportRow) {
  if (row.evidenceState === "Draft") return "Draft";
  return `${row.evidenceCount} retained`;
}

function documentTypeLabel(row: Phase2ComplianceReportRow) {
  return row.invoice.type === "VAT Invoice" ? "Tax Invoice" : row.invoice.type;
}

type Props = {
  data: Phase2AccountingPrototypeData;
  deviceData: Phase2DevicePrototypeData;
  issuingStructure: Phase2IssuingStructureData;
  role: Phase2AccountingRole;
  access: Phase2AccessContext;
  controls: Phase2ProductionControlsState;
  onOpenDocument: (invoiceId: string) => void;
  onOpenAudit: () => void;
  onOpenSubmissionOperations: () => void;
  businessId: string;
  serverAuthority?: boolean;
};

export default function Phase2ComplianceReportsPrototype({ data, deviceData, issuingStructure, role, access, controls, onOpenDocument, onOpenAudit, onOpenSubmissionOperations, businessId, serverAuthority = false }: Props) {
  const savedViewNamespace = `${businessId}:${access.userId || "anonymous"}`;
  const [tab, setTab] = useState<ReportTab>("Register");
  const [search, setSearch] = useState("");
  const [profile, setProfile] = useState("All profiles");
  const [documentType, setDocumentType] = useState("All document types");
  const [outcome, setOutcome] = useState("All outcomes");
  const [branch, setBranch] = useState("All branches");
  const [device, setDevice] = useState("All invoicing units");
  const [evidence, setEvidence] = useState("All evidence states");
  const [sortMode, setSortMode] = useState("newest");
  const [datePreset, setDatePreset] = useState<DatePreset>("This month");
  const [now, setNow] = useState(() => new Date());
  const initialRange = dateRange("This month", new Date());
  const [from, setFrom] = useState(initialRange.from);
  const [to, setTo] = useState(initialRange.to);
  const [page, setPage] = useState(1);
  const [pageSize, setPageSize] = useState(25);
  const [savedViews, setSavedViews] = useState<Phase2SavedView[]>(() => serverAuthority ? [] : loadPhase2SavedViews("compliance-reports", savedViewNamespace));
  const [activeSavedViewId, setActiveSavedViewId] = useState("");

  useEffect(() => {
    const timer = window.setInterval(() => setNow(new Date()), 60_000);
    return () => window.clearInterval(timer);
  }, []);

  useEffect(() => { if (serverAuthority) return; setSavedViews(loadPhase2SavedViews("compliance-reports", savedViewNamespace)); setActiveSavedViewId(""); }, [savedViewNamespace, serverAuthority]);

  const rows = useMemo(() => buildPhase2ComplianceRows(data, deviceData, issuingStructure, now), [data, deviceData, issuingStructure, now]);
  const localAllSummary = useMemo(() => summarizePhase2ComplianceRows(rows), [rows]);
  const localBranchOptions = useMemo(() => [...new Set(rows.map((row) => row.branchName).filter(Boolean))].sort(), [rows]);
  const localDeviceOptions = useMemo(() => [...new Set(rows.map((row) => row.deviceName).filter(Boolean))].sort(), [rows]);

  const filtered = useMemo(() => {
    const term = search.trim().toLowerCase();
    const fromTime = new Date(`${from}T00:00:00`).getTime();
    const toTime = new Date(`${to}T23:59:59`).getTime();
    const exceptionStates = new Set(["Rejected", "Retry available", "Reporting overdue", "Needs review", "Cleared with warning", "Reported with warning"]);
    return rows.filter((row) => {
      const invoice = row.invoice;
      const issueTime = phase2ReportDateValue(invoice.issueDate);
      const matchesTab = tab !== "Exceptions" || exceptionStates.has(row.operationalStatus);
      const matchesEvidenceTab = tab !== "Evidence" || invoice.documentStatus !== "Draft";
      const matchesSearch = !term || `${invoice.id} ${invoice.party} ${invoice.type} ${row.branchName} ${row.deviceName} ${row.operationalStatus} ${row.relationship}`.toLowerCase().includes(term);
      const matchesProfile = profile === "All profiles" || invoice.profile === profile;
      const matchesType = documentType === "All document types" || documentTypeLabel(row) === documentType;
      const matchesOutcome = outcome === "All outcomes" || row.operationalStatus === outcome;
      const matchesBranch = branch === "All branches" || row.branchName === branch;
      const matchesDevice = device === "All invoicing units" || row.deviceName === device;
      const matchesEvidence = evidence === "All evidence states" || row.evidenceState === evidence;
      const matchesDate = !issueTime || (issueTime >= fromTime && issueTime <= toTime);
      return matchesTab && matchesEvidenceTab && matchesSearch && matchesProfile && matchesType && matchesOutcome && matchesBranch && matchesDevice && matchesEvidence && matchesDate;
    });
  }, [branch, device, documentType, evidence, from, outcome, profile, rows, search, tab, to]);

  const localSummary = useMemo(() => summarizePhase2ComplianceRows(filtered), [filtered]);
  const sortedFiltered = useMemo(() => stablePhase2Sort(filtered, (left, right) => {
    if (sortMode === "oldest") return phase2ReportDateValue(left.invoice.issueDate) - phase2ReportDateValue(right.invoice.issueDate) || left.invoice.id.localeCompare(right.invoice.id);
    if (sortMode === "document") return left.invoice.id.localeCompare(right.invoice.id);
    if (sortMode === "largest") return Math.abs(right.signedTotal) - Math.abs(left.signedTotal) || left.invoice.id.localeCompare(right.invoice.id);
    return phase2ReportDateValue(right.invoice.issueDate) - phase2ReportDateValue(left.invoice.issueDate) || right.invoice.id.localeCompare(left.invoice.id);
  }), [filtered, sortMode]);
  const localResult = useMemo(() => phase2PageSlice(sortedFiltered, page, pageSize), [page, pageSize, sortedFiltered]);
  const complianceQuery = { tab, search, profile, documentType, outcome, branch, device, evidence, from, to, sort: sortMode, direction: (sortMode === "newest" || sortMode === "largest" ? "desc" : "asc") as "asc" | "desc", page, pageSize };
  const complianceAuthority = usePhase2ComplianceReportsAuthority({ enabled: serverAuthority, businessId, query: complianceQuery });
  const serverPage = complianceAuthority.register.data;
  const result = serverAuthority && serverPage ? { rows: serverPage.results as unknown as Phase2ComplianceReportRow[], total: serverPage.total, page: serverPage.page, pages: serverPage.pages } : localResult;
  const pagedRows = result.rows;
  const summary = serverAuthority && serverPage ? serverPage.summary : localSummary;
  const allSummary = serverAuthority && serverPage ? serverPage.workspaceSummary : localAllSummary;
  const branchOptions = serverAuthority && serverPage ? serverPage.filterOptions.branches : localBranchOptions;
  const deviceOptions = serverAuthority && serverPage ? serverPage.filterOptions.devices : localDeviceOptions;
  const canEvidenceExport = serverAuthority ? Boolean(serverPage?.capabilities.canExportEvidence) : canPhase2ComplianceAction(role, controls, "Export compliance evidence", access.zatcaPermissions);
  const evidenceExportRequirement = phase2RequiredRole(controls, "Export compliance evidence");
  const canRegisterExport = serverAuthority ? Boolean(serverPage?.capabilities.canExport) : (access.zatcaPermissions.includes("zatca.reports.export") || access.zatcaPermissions.includes("zatca.evidence.export"));
  const effectiveSavedViews = serverAuthority ? complianceAuthority.savedViews : savedViews;
  const tabCounts = serverAuthority && serverPage ? serverPage.tabCounts : { register: rows.length, exceptions: rows.filter((row) => ["Rejected", "Retry available", "Reporting overdue", "Needs review", "Cleared with warning", "Reported with warning"].includes(row.operationalStatus)).length, evidence: rows.filter((row) => row.invoice.documentStatus !== "Draft").length };
  const effectiveScopeSummary = serverAuthority && serverPage ? serverPage.scope.summary : access.zatcaScopeLabel;
  const queryContract = buildPhase2ServerQueryContract({ resource: "compliance-reports", search, filters: { tab, profile, documentType, outcome, branch, device, evidence, datePreset, from, to }, page: result.page, pageSize, sort: sortMode, direction: sortMode === "newest" || sortMode === "largest" ? "desc" : "asc", scopeSummary: effectiveScopeSummary });

  useEffect(() => { setPage(1); }, [branch, datePreset, device, documentType, evidence, from, outcome, profile, search, sortMode, tab, to]);

  function setPreset(next: DatePreset) {
    setDatePreset(next);
    if (next === "Custom") return;
    const range = dateRange(next, now);
    setFrom(range.from);
    setTo(range.to);
  }

  function clearFilters() {
    setSearch("");
    setProfile("All profiles");
    setDocumentType("All document types");
    setOutcome("All outcomes");
    setBranch("All branches");
    setDevice("All invoicing units");
    setEvidence("All evidence states");
    setPreset("This month");
    setActiveSavedViewId("");
    setPage(1);
  }

  function applySavedView(view: Phase2SavedView) {
    setTab((view.state.tab as ReportTab) || "Register");
    setSearch(String(view.state.search ?? ""));
    setProfile(String(view.state.profile ?? "All profiles"));
    setDocumentType(String(view.state.documentType ?? "All document types"));
    setOutcome(String(view.state.outcome ?? "All outcomes"));
    setBranch(String(view.state.branch ?? "All branches"));
    setDevice(String(view.state.device ?? "All invoicing units"));
    setEvidence(String(view.state.evidence ?? "All evidence states"));
    setSortMode(String(view.state.sortMode ?? "newest"));
    setDatePreset((view.state.datePreset as DatePreset) || "This month");
    setFrom(String(view.state.from ?? from));
    setTo(String(view.state.to ?? to));
    setPageSize(Number(view.state.pageSize) || 25);
    setPage(1);
    setActiveSavedViewId(view.id);
  }

  async function saveCurrentView(name: string) {
    const state = { tab, search, profile, documentType, outcome, branch, device, evidence, datePreset, from, to, sortMode, pageSize };
    if (serverAuthority) {
      const view = await complianceAuthority.createSavedView({ name, state });
      setActiveSavedViewId(view.id);
      return;
    }
    const view = savePhase2SavedView("compliance-reports", name, state, savedViewNamespace);
    setSavedViews(loadPhase2SavedViews("compliance-reports", savedViewNamespace));
    setActiveSavedViewId(view.id);
  }

  function downloadBlob(blob: Blob, filename: string) {
    const url = URL.createObjectURL(blob);
    const anchor = document.createElement("a");
    anchor.href = url;
    anchor.download = filename;
    document.body.appendChild(anchor);
    anchor.click();
    anchor.remove();
    URL.revokeObjectURL(url);
  }

  async function exportRegister() {
    if (!canRegisterExport) return;
    if (serverAuthority) {
      const exported = await exportPhase2ComplianceReportsApi({ ...complianceQuery, page: 1 });
      downloadBlob(exported.blob, exported.filename);
      return;
    }
    const header = ["Document", "Type", "Profile", "Issue date", "Party", "Branch", "EGS", "ZATCA status", "Submission lane", "Attempts", "Warnings", "Taxable SAR", "VAT SAR", "Total SAR", "Evidence state", "Evidence count", "Relationship"];
    const lines = [header, ...filtered.map((row) => [row.invoice.id, documentTypeLabel(row), row.invoice.profile, row.invoice.issueDate, row.invoice.party, row.branchName, row.deviceName, row.operationalStatus, row.invoice.submissionAction, row.attempts, row.warningCodes.join(" | "), row.signedTaxable.toFixed(2), row.signedVat.toFixed(2), row.signedTotal.toFixed(2), row.evidenceState, row.evidenceCount, row.relationship])];
    downloadPhase2TextFile("zatca-phase2-compliance-register.csv", lines.map((line) => line.map(csvCell).join(",")).join("\n"), "text/csv");
  }

  async function exportEvidencePackage() {
    if (!canEvidenceExport) return;
    if (serverAuthority) {
      const exported = await exportPhase2ComplianceEvidenceManifestApi({ ...complianceQuery, page: 1 });
      downloadBlob(exported.blob, exported.filename);
      return;
    }
    const payload = buildPhase2ComplianceEvidencePackage(data, deviceData, issuingStructure, filtered);
    downloadPhase2TextFile("zatca-phase2-compliance-evidence-manifest.json", JSON.stringify(payload, null, 2), "application/json");
  }

  return (
    <>
      <div className="ui-v2-page-header ui-v2-phase2-page-header">
        <div className="ui-v2-page-header__copy">
          <span className="ui-v2-eyebrow">ZATCA Phase 2 · Compliance</span>
          <h1 className="ui-v2-title-lg">Compliance reports</h1>
          <p className="ui-v2-body">{serverAuthority ? "Production invoices and notes across clearance, reporting, branches, invoicing units, correction chains and retained evidence." : "Operational invoice and note reporting across Clearance, Reporting, branches, invoicing units, correction chains and retained evidence."}</p>
        </div>
        <div className="ui-v2-page-header__actions">
          <PrototypeButton size="sm" variant="quiet" onClick={onOpenAudit}><History size={14} /> Audit trail</PrototypeButton>
          <PrototypeButton size="sm" disabled={!canRegisterExport || !result.total} title={!canRegisterExport ? "Requires ZATCA report export permission." : "Exports the full filtered server query."} onClick={exportRegister}><Download size={14} /> Export query</PrototypeButton>
          <PrototypeButton size="sm" variant="primary" disabled={!canEvidenceExport || !result.total} title={!canEvidenceExport ? `Requires ${evidenceExportRequirement}.` : "Build a retained evidence manifest for the full filtered query."} onClick={exportEvidencePackage}><FileArchive size={14} /> Evidence package</PrototypeButton>
        </div>
      </div>

      <div className="ui-v2-page-stack ui-v2-phase2-compliance-reports">
        {effectiveScopeSummary !== "Entire business" ? <div className="ui-v2-phase2-scope-banner"><ShieldCheck size={14} /><div><strong>Scoped compliance reporting</strong><span>{access.zatcaRoleLabel} · {effectiveScopeSummary}</span></div></div> : null}

        <section className="ui-v2-phase2-report-summary" aria-label="Compliance report summary">
          <div><span>Documents</span><strong>{summary.documents}</strong><small>{summary.accepted} accepted / completed</small></div>
          <div data-tone={summary.exceptions ? "danger" : "success"}><span>Exceptions</span><strong>{summary.exceptions}</strong><small>{summary.warnings} accepted with warning · {summary.reportingOverdue} overdue</small></div>
          <div><span>Taxable value</span><strong>{formatSar(summary.taxable)}</strong><small>{summary.issuedDocuments} issued invoices and notes in view</small></div>
          <div><span>Document VAT</span><strong>{formatSar(summary.vat)}</strong><small>Invoice-layer VAT, not a VAT return</small></div>
          <div><span>Evidence complete</span><strong>{summary.evidenceComplete}</strong><small>of {summary.retainedDocuments} retained documents in view</small></div>
        </section>

        <section className="ui-v2-section ui-v2-phase2-report-scope-note">
          <ShieldCheck size={16} />
          <div><strong>Compliance reporting only</strong><span>These totals summarize retained ZATCA invoice/note records. VAT return preparation, ledger reconciliation and financial statements remain in Accounting.</span></div>
        </section>

        <section className="ui-v2-register ui-v2-phase2-report-register">
          <div className="ui-v2-register-tabs" role="tablist" aria-label="Compliance report views">
            {(["Register", "Exceptions", "Evidence"] as ReportTab[]).map((item) => <button key={item} type="button" role="tab" aria-selected={tab === item} data-active={tab === item ? "true" : "false"} onClick={() => setTab(item)}>{item}<span>{item === "Register" ? tabCounts.register : item === "Exceptions" ? tabCounts.exceptions : tabCounts.evidence}</span></button>)}
          </div>

          <div className="ui-v2-phase2-report-toolbar">
            <div className="ui-v2-filter-bar__search ui-v2-management-search"><Search size={15} /><input className="ui-v2-input" aria-label="Search compliance reports" value={search} onChange={(event) => setSearch(event.target.value)} placeholder="Search document, party, branch, EGS or relationship" /></div>
            <div className="ui-v2-phase2-report-date">
              <label className="ui-v2-compact-select"><CalendarDays size={14} /><select aria-label="Date period" value={datePreset} onChange={(event) => setPreset(event.target.value as DatePreset)}><option>This month</option><option>Last 30 days</option><option>All activity</option><option>Custom</option></select></label>
              <label><span>From</span><input type="date" className="ui-v2-input" value={from} onChange={(event) => { setDatePreset("Custom"); setFrom(event.target.value); }} /></label>
              <label><span>To</span><input type="date" className="ui-v2-input" value={to} onChange={(event) => { setDatePreset("Custom"); setTo(event.target.value); }} /></label>
            </div>
          </div>

          <div className="ui-v2-phase2-report-filters" aria-label="Compliance report filters">
            <label className="ui-v2-compact-select"><Filter size={14} /><select aria-label="Invoice profile" value={profile} onChange={(event) => setProfile(event.target.value)}><option>All profiles</option><option>Standard</option><option>Simplified</option></select></label>
            <label className="ui-v2-compact-select"><select aria-label="Document type" value={documentType} onChange={(event) => setDocumentType(event.target.value)}><option>All document types</option><option>Tax Invoice</option><option>Credit Note</option><option>Debit Note</option><option>Prepayment Tax Invoice</option></select></label>
            <label className="ui-v2-compact-select"><select aria-label="ZATCA outcome" value={outcome} onChange={(event) => setOutcome(event.target.value)}>{outcomeOptions.map((item) => <option key={item}>{item}</option>)}</select></label>
            <label className="ui-v2-compact-select"><select aria-label="Issuing branch" value={branch} onChange={(event) => setBranch(event.target.value)}><option>All branches</option>{branchOptions.map((item) => <option key={item}>{item}</option>)}</select></label>
            <label className="ui-v2-compact-select"><select aria-label="Invoicing unit" value={device} onChange={(event) => setDevice(event.target.value)}><option>All invoicing units</option>{deviceOptions.map((item) => <option key={item}>{item}</option>)}</select></label>
            <label className="ui-v2-compact-select"><select aria-label="Evidence state" value={evidence} onChange={(event) => setEvidence(event.target.value)}><option>All evidence states</option><option>Complete</option><option>Recommended evidence missing</option><option>Evidence review</option><option>Draft</option></select></label>
            <button type="button" className="ui-v2-phase2-report-clear" onClick={clearFilters}>Reset filters</button>
          </div>
          <Phase2DataControls contract={queryContract} total={result.total} savedViews={effectiveSavedViews} activeSavedViewId={activeSavedViewId} onApplySavedView={applySavedView} onDeleteSavedView={(view) => { if (serverAuthority) { void complianceAuthority.deleteSavedView(view.id); } else { deletePhase2SavedView(view.id, savedViewNamespace); setSavedViews(loadPhase2SavedViews("compliance-reports", savedViewNamespace)); } setActiveSavedViewId(""); }} onSaveView={saveCurrentView} page={result.page} pages={result.pages} pageSize={pageSize} onPage={setPage} onPageSize={(size) => { setPageSize(size); setPage(1); }} sortValue={sortMode} sortOptions={[{ value: "newest", label: "Newest issue date" }, { value: "oldest", label: "Oldest issue date" }, { value: "document", label: "Document number" }, { value: "largest", label: "Largest value" }]} onSort={(value) => { setSortMode(value); setPage(1); }} />

          {tab === "Register" ? <RegisterTable rows={pagedRows} onOpenDocument={onOpenDocument} /> : null}
          {tab === "Exceptions" ? <ExceptionTable rows={pagedRows} onOpenDocument={onOpenDocument} onOpenSubmissionOperations={onOpenSubmissionOperations} /> : null}
          {tab === "Evidence" ? <EvidenceTable rows={pagedRows} onOpenDocument={onOpenDocument} /> : null}

          {!result.total ? <div className="ui-v2-phase2-report-empty"><FileCheck2 size={22} /><strong>No matching compliance records</strong><span>Change the report period or filters to widen the result set.</span></div> : null}
        </section>

        <section className="ui-v2-phase2-report-footer-summary">
          <div><span>Entire scoped workspace</span><strong>{allSummary.documents} documents · {allSummary.evidenceComplete} evidence-complete</strong></div>
          <div><span>Current filtered value</span><strong>{formatSar(summary.total)}</strong></div>
        </section>
      </div>
    </>
  );
}

function RegisterTable({ rows, onOpenDocument }: { rows: Phase2ComplianceReportRow[]; onOpenDocument: (id: string) => void }) {
  return <div className="ui-v2-table-scroll"><table className="ui-v2-table ui-v2-phase2-report-table"><thead><tr><th>Document</th><th>Issue / party</th><th>Branch / EGS</th><th>ZATCA outcome</th><th className="is-number">Taxable</th><th className="is-number">VAT</th><th>Evidence</th><th aria-label="Open" /></tr></thead><tbody>{rows.map((row) => <tr key={row.invoice.id}><td><span className="ui-v2-table__primary"><strong>{("displayId" in row.invoice && row.invoice.displayId) || row.invoice.id}</strong><span>{documentTypeLabel(row)} · {row.invoice.profile}</span></span></td><td><span className="ui-v2-table__primary"><strong>{row.invoice.issueDate}</strong><span>{row.invoice.party}</span></span></td><td><span className="ui-v2-table__primary"><strong>{row.branchName}</strong><span>{row.deviceName}</span></span></td><td><span className="ui-v2-phase2-report-outcome"><PrototypeStatus tone={row.tone}>{row.operationalStatus}</PrototypeStatus><small>{row.invoice.submissionAction} · {row.attempts} attempt{row.attempts === 1 ? "" : "s"}</small></span></td><td className="is-number ui-v2-tabular">{formatSar(row.signedTaxable)}</td><td className="is-number ui-v2-tabular">{formatSar(row.signedVat)}</td><td><span className="ui-v2-phase2-report-evidence-cell"><PrototypeStatus tone={evidenceTone(row.evidenceState)}>{evidenceLabel(row)}</PrototypeStatus><small>{row.relationship}</small></span></td><td><button type="button" className="ui-v2-phase2-audit-open" aria-label={`Open ${row.invoice.id}`} onClick={() => onOpenDocument(row.invoice.id)}><ArrowRight size={14} /></button></td></tr>)}</tbody></table></div>;
}

function ExceptionTable({ rows, onOpenDocument, onOpenSubmissionOperations }: { rows: Phase2ComplianceReportRow[]; onOpenDocument: (id: string) => void; onOpenSubmissionOperations: () => void }) {
  return <div className="ui-v2-phase2-report-exceptions">{rows.map((row) => <button key={row.invoice.id} type="button" onClick={() => onOpenDocument(row.invoice.id)}><span className="ui-v2-phase2-report-exception-icon"><AlertTriangle size={16} /></span><span className="ui-v2-phase2-report-exception-copy"><strong>{row.invoice.id} · {row.operationalStatus}</strong><small>{row.warningCodes.length ? row.warningCodes.join(" · ") : row.operationalStatus === "Reporting overdue" ? row.reportingWindow : `${documentTypeLabel(row)} · ${row.invoice.party}`}</small></span><span className="ui-v2-phase2-report-exception-context"><em>{row.branchName}</em><PrototypeStatus tone={row.tone}>{row.invoice.submissionAction}</PrototypeStatus></span><ChevronRight size={14} /></button>)}{rows.some((row) => row.operationalStatus === "Retry available" || row.operationalStatus === "Reporting overdue") ? <div className="ui-v2-phase2-report-exception-action"><span>Technical retry and reporting backlog are managed in Submission Operations.</span><PrototypeButton size="sm" variant="quiet" onClick={onOpenSubmissionOperations}>Open Submission Operations <ArrowRight size={13} /></PrototypeButton></div> : null}</div>;
}

function EvidenceTable({ rows, onOpenDocument }: { rows: Phase2ComplianceReportRow[]; onOpenDocument: (id: string) => void }) {
  return <div className="ui-v2-table-scroll"><table className="ui-v2-table ui-v2-phase2-report-table ui-v2-phase2-report-table--evidence"><thead><tr><th>Document</th><th>Evidence status</th><th>Business evidence</th><th>Technical evidence</th><th>Delivery evidence</th><th>Relationship</th><th>ZATCA outcome</th><th aria-label="Open" /></tr></thead><tbody>{rows.map((row) => <tr key={row.invoice.id}><td><span className="ui-v2-table__primary"><strong>{("displayId" in row.invoice && row.invoice.displayId) || row.invoice.id}</strong><span>{documentTypeLabel(row)} · {row.invoice.issueDate}</span></span></td><td><PrototypeStatus tone={evidenceTone(row.evidenceState)}>{row.evidenceState}</PrototypeStatus></td><td><span className="ui-v2-phase2-report-count"><strong>{row.businessEvidenceCount}</strong><small>{row.invoice.adjustmentEvidencePolicy ? row.invoice.adjustmentEvidencePolicy : (row.invoice.type === "Credit Note" || row.invoice.type === "Debit Note" ? "Recommended" : "Not applicable")}</small></span></td><td><span className="ui-v2-phase2-report-count"><strong>{row.technicalEvidenceCount}</strong><small>authority / XML records</small></span></td><td><span className="ui-v2-phase2-report-count"><strong>{row.deliveryEvidenceCount}</strong><small>customer-output events</small></span></td><td><span className="ui-v2-table__primary"><strong>{row.relationship}</strong><span>{row.relatedCount ? `${row.relatedCount} downstream note${row.relatedCount === 1 ? "" : "s"}` : "Retained chain"}</span></span></td><td><PrototypeStatus tone={row.tone}>{row.operationalStatus}</PrototypeStatus></td><td><button type="button" className="ui-v2-phase2-audit-open" aria-label={`Open evidence for ${row.invoice.id}`} onClick={() => onOpenDocument(row.invoice.id)}><ArrowRight size={14} /></button></td></tr>)}</tbody></table></div>;
}
