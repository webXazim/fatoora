import { ChevronDown, Download, FilePlus2, Search } from "lucide-react";
import { useDeferredValue, useEffect, useMemo, useState } from "react";

import PrototypeButton from "../../../components/PrototypeButton";
import PrototypeStatus from "../../../components/PrototypeStatus";
import Phase2DataControls from "../components/Phase2DataControls";
import { formatSar } from "../selectors";
import { downloadPhase2TextFile } from "../phase2Evidence";
import { getPhase2OperationalStatus, getPhase2ReportingWindow, phase2NeedsAttention, phase2OperationalTone } from "../phase2EInvoicingStatus";
import type { Phase2AccessContext } from "../phase2Access";
import { buildPhase2ServerQueryContract, deletePhase2SavedView, loadPhase2SavedViews, phase2PageSlice, savePhase2SavedView, stablePhase2Sort, type Phase2SavedView } from "../phase2Scale";
import type { Phase2AccountingPrototypeData, Phase2EInvoice, Phase2PaymentStatus, Phase2PostingStatus } from "../types";
import { exportPhase2RegisterApi, usePhase2RegisterAuthority, type Phase2RegisterActivityRow, type Phase2RegisterRow } from "../../../../features/zatca/server";

type RegisterTab = "All" | "Drafts" | "Needs attention" | "Clearance" | "Reporting" | "Activity";

type Props = {
  data: Phase2AccountingPrototypeData;
  onNewDocument?: () => void;
  onOpenDocument?: (invoiceId: string) => void;
  onOpenActionCenter?: () => void;
  onOpenSubmissionOperations?: () => void;
  access?: Phase2AccessContext;
  accountingConnected?: boolean;
  onOpenAccounting?: () => void;
  businessId: string;
  serverAuthority?: boolean;
};

function paymentTone(status: Phase2PaymentStatus) {
  if (status === "Paid") return "success" as const;
  if (status === "Partial") return "warning" as const;
  if (status === "Overdue") return "danger" as const;
  return "neutral" as const;
}


function csvCell(value: unknown) {
  return `"${String(value ?? "").replaceAll('"', '""')}"`;
}

function downloadRegisterCsv(filename: string, rows: Array<Array<unknown>>) {
  downloadPhase2TextFile(filename, rows.map((row) => row.map(csvCell).join(",")).join("\n"), "text/csv");
}

function postingTone(status: Phase2PostingStatus) {
  if (status === "Posted") return "success" as const;
  if (status === "Reversed") return "warning" as const;
  return "neutral" as const;
}

export default function Phase2EInvoicingPrototype({ data, onNewDocument, onOpenDocument, onOpenActionCenter, onOpenSubmissionOperations, access, accountingConnected = false, onOpenAccounting, businessId, serverAuthority = false }: Props) {
  const savedViewNamespace = `${businessId}:${access?.userId || "anonymous"}`;
  const [tab, setTab] = useState<RegisterTab>("All");
  const [search, setSearch] = useState("");
  const [profile, setProfile] = useState("All profiles");
  const [documentType, setDocumentType] = useState("All document types");
  const [compliance, setCompliance] = useState("All ZATCA states");
  const [sortMode, setSortMode] = useState("newest");
  const [page, setPage] = useState(1);
  const [pageSize, setPageSize] = useState(25);
  const [savedViews, setSavedViews] = useState<Phase2SavedView[]>(() => serverAuthority ? [] : loadPhase2SavedViews("e-invoicing", savedViewNamespace));
  const [activeSavedViewId, setActiveSavedViewId] = useState("");
  const [now, setNow] = useState(() => new Date());
  const deferredSearch = useDeferredValue(search);
  const registerAuthority = usePhase2RegisterAuthority({
    enabled: serverAuthority,
    businessId,
    query: { tab, search: deferredSearch, profile, documentType, compliance, sort: tab === "Activity" ? "occurredAt" : sortMode, direction: tab === "Activity" || sortMode === "newest" ? "desc" : "asc", page, pageSize },
  });

  useEffect(() => {
    const timer = window.setInterval(() => setNow(new Date()), 60_000);
    return () => window.clearInterval(timer);
  }, []);

  useEffect(() => { if (serverAuthority) return; setSavedViews(loadPhase2SavedViews("e-invoicing", savedViewNamespace)); setActiveSavedViewId(""); }, [savedViewNamespace, serverAuthority]);

  const localCounts = useMemo(() => ({
    All: data.invoices.length,
    Drafts: data.invoices.filter((row) => row.documentStatus === "Draft").length,
    "Needs attention": data.invoices.filter((row) => phase2NeedsAttention(row, data.submissionEvents, now)).length,
    Clearance: data.invoices.filter((row) => row.submissionAction === "Clearance").length,
    Reporting: data.invoices.filter((row) => row.submissionAction === "Reporting").length,
    Activity: data.submissionEvents.length,
  }), [data.invoices, data.submissionEvents, now]);

  const rows = useMemo(() => {
    const term = search.trim().toLowerCase();
    return data.invoices.filter((row) => {
      const matchesTab = tab === "All"
        || (tab === "Drafts" && row.documentStatus === "Draft")
        || (tab === "Needs attention" && phase2NeedsAttention(row, data.submissionEvents, now))
        || (tab === "Clearance" && row.submissionAction === "Clearance")
        || (tab === "Reporting" && row.submissionAction === "Reporting");
      const matchesSearch = !term || `${row.displayId || row.id} ${row.id} ${row.type} ${row.party} ${row.total}`.toLowerCase().includes(term);
      const matchesProfile = profile === "All profiles" || row.profile === profile;
      const matchesDocumentType = documentType === "All document types"
        || (documentType === "Tax Invoice" && row.type === "VAT Invoice")
        || row.type === documentType;
      const operationalStatus = getPhase2OperationalStatus(row, data.submissionEvents, now);
      const matchesCompliance = compliance === "All ZATCA states" || operationalStatus === compliance;
      return matchesTab && matchesSearch && matchesProfile && matchesDocumentType && matchesCompliance;
    });
  }, [compliance, data.invoices, data.submissionEvents, documentType, now, profile, search, tab]);

  const sortedRows = useMemo(() => stablePhase2Sort(rows, (left, right) => {
    if (sortMode === "oldest") return left.issueDate.localeCompare(right.issueDate) || left.id.localeCompare(right.id);
    if (sortMode === "document") return left.id.localeCompare(right.id);
    if (sortMode === "party") return left.party.localeCompare(right.party) || left.id.localeCompare(right.id);
    return right.issueDate.localeCompare(left.issueDate) || right.id.localeCompare(left.id);
  }), [rows, sortMode]);

  const activityRows = useMemo(() => {
    const term = search.trim().toLowerCase();
    return data.submissionEvents.filter((row) => !term || `${row.invoiceId} ${row.action} ${row.status} ${row.detail}`.toLowerCase().includes(term));
  }, [data.submissionEvents, search]);

  const invoiceResult = useMemo(() => phase2PageSlice(sortedRows, page, pageSize), [page, pageSize, sortedRows]);
  const activityResult = useMemo(() => phase2PageSlice(activityRows, page, pageSize), [activityRows, page, pageSize]);
  const localPagedRows = tab === "Activity" ? [] : invoiceResult.rows;
  const localPagedActivityRows = tab === "Activity" ? activityResult.rows : [];
  const localActivePage = tab === "Activity" ? activityResult.page : invoiceResult.page;
  const localActivePages = tab === "Activity" ? activityResult.pages : invoiceResult.pages;
  const localActiveShownCount = tab === "Activity" ? localPagedActivityRows.length : localPagedRows.length;
  const serverPage = registerAuthority.register.data;
  const serverRows = (tab === "Activity" ? [] : (serverPage?.results ?? [])) as Phase2RegisterRow[];
  const serverActivityRows = (tab === "Activity" ? (serverPage?.results ?? []) : []) as Phase2RegisterActivityRow[];
  const counts = serverAuthority && serverPage ? {
    All: serverPage.counts.all,
    Drafts: serverPage.counts.drafts,
    "Needs attention": serverPage.counts.needsAttention,
    Clearance: serverPage.counts.clearance,
    Reporting: serverPage.counts.reporting,
    Activity: serverPage.counts.activity,
  } : localCounts;
  const pagedRows = serverAuthority ? serverRows : localPagedRows;
  const pagedActivityRows = serverAuthority ? serverActivityRows : localPagedActivityRows;
  const activePage = serverAuthority && serverPage ? serverPage.page : localActivePage;
  const activePages = serverAuthority && serverPage ? serverPage.pages : localActivePages;
  const activeTotal = serverAuthority && serverPage ? serverPage.total : (tab === "Activity" ? activityResult.total : invoiceResult.total);
  const activeShownCount = serverAuthority ? (tab === "Activity" ? serverActivityRows.length : serverRows.length) : localActiveShownCount;
  const scopeSummary = serverAuthority && serverPage ? serverPage.scope.summary : (access?.zatcaScopeLabel ?? "Entire business");
  const queryContract = buildPhase2ServerQueryContract({ resource: "e-invoicing", search, filters: { tab, profile, documentType, compliance }, page: activePage, pageSize, sort: tab === "Activity" ? "occurredAt" : sortMode, direction: tab === "Activity" || sortMode === "newest" ? "desc" : "asc", scopeSummary });

  useEffect(() => { setPage(1); }, [tab, search, profile, documentType, compliance, sortMode]);

  const localFinancialSummary = useMemo(() => {
    const issued = data.invoices.filter((invoice) => invoice.documentStatus === "Issued");
    const signed = (value: number, sign = 1) => value * sign;
    const issuedValue = issued.reduce((sum, invoice) => sum + signed(invoice.total, invoice.accountingSign ?? 1), 0);
    const vat = issued.reduce((sum, invoice) => sum + signed(invoice.vat, invoice.accountingSign ?? 1), 0);
    const outstanding = issued.filter((invoice) => (invoice.accountingSign ?? 1) > 0).reduce((sum, invoice) => sum + Math.max(0, invoice.balance), 0);
    const collected = issued.filter((invoice) => (invoice.accountingSign ?? 1) > 0).reduce((sum, invoice) => sum + Math.max(0, invoice.total - invoice.balance), 0);
    const overdue = issued.filter((invoice) => invoice.paymentStatus === "Overdue").reduce((sum, invoice) => sum + Math.max(0, invoice.balance), 0);
    return { issuedValue, vat, outstanding, collected, overdue };
  }, [data.invoices]);
  const financialSummary = serverAuthority && serverPage ? serverPage.summary : localFinancialSummary;

  function clearFilters() {
    setSearch("");
    setProfile("All profiles");
    setDocumentType("All document types");
    setCompliance("All ZATCA states");
    setActiveSavedViewId("");
    setPage(1);
  }

  const canExport = serverAuthority ? Boolean(serverPage?.capabilities.canExport) : (!access || access.zatcaPermissions.includes("zatca.reports.export") || access.zatcaPermissions.includes("zatca.evidence.export"));
  const canPrepare = !access || access.zatcaPermissions.includes("zatca.document.prepare");
  const effectiveSavedViews = serverAuthority ? registerAuthority.savedViews : savedViews;

  function applySavedView(view: Phase2SavedView) {
    setTab((view.state.tab as RegisterTab) || "All");
    setSearch(String(view.state.search ?? ""));
    setProfile(String(view.state.profile ?? "All profiles"));
    setDocumentType(String(view.state.documentType ?? "All document types"));
    setCompliance(String(view.state.compliance ?? "All ZATCA states"));
    setSortMode(String(view.state.sortMode ?? "newest"));
    setPageSize(Number(view.state.pageSize) || 25);
    setPage(1);
    setActiveSavedViewId(view.id);
  }

  async function saveCurrentView(name: string) {
    const state = { tab, search, profile, documentType, compliance, sortMode, pageSize };
    if (serverAuthority) {
      const view = await registerAuthority.createSavedView({ name, state });
      setActiveSavedViewId(view.id);
      return;
    }
    const view = savePhase2SavedView("e-invoicing", name, state, savedViewNamespace);
    setSavedViews(loadPhase2SavedViews("e-invoicing", savedViewNamespace));
    setActiveSavedViewId(view.id);
  }

  async function exportVisible() {
    if (!canExport) return;
    if (serverAuthority) {
      const exported = await exportPhase2RegisterApi({ tab, search: deferredSearch, profile, documentType, compliance, sort: tab === "Activity" ? "occurredAt" : sortMode, direction: tab === "Activity" || sortMode === "newest" ? "desc" : "asc", page: 1, pageSize });
      const url = URL.createObjectURL(exported.blob);
      const anchor = document.createElement("a");
      anchor.href = url;
      anchor.download = exported.filename;
      document.body.appendChild(anchor);
      anchor.click();
      anchor.remove();
      URL.revokeObjectURL(url);
      return;
    }
    if (tab === "Activity") {
      downloadRegisterCsv("zatca-phase2-activity.csv", [
        ["Document", "Action", "Status", "When", "Detail"],
        ...activityRows.map((event) => [event.invoiceId, event.action, event.status, event.occurredAt, event.detail]),
      ]);
      return;
    }
    downloadRegisterCsv("zatca-phase2-e-invoicing.csv", [
      ["Document", "Type", "Profile", "Party", "Issue date", "Due date", "Total", "ZATCA", "Accounting", "Payment"],
      ...sortedRows.map((row) => [row.displayId || row.id, row.type, row.profile, row.party, row.issueDate, row.dueDate, row.total, getPhase2OperationalStatus(row, data.submissionEvents, now), row.accountingStatus, row.paymentStatus]),
    ]);
  }

  return (
    <>
      <div className="ui-v2-page-header ui-v2-phase2-page-header">
        <div className="ui-v2-page-header__copy">
          <span className="ui-v2-eyebrow">ZATCA Phase 2 · Operations</span>
          <h1 className="ui-v2-title-lg">E-Invoicing</h1>
          <p className="ui-v2-body">Clearance, reporting and lifecycle status for Phase 2 documents.</p>
        </div>
        <div className="ui-v2-page-header__actions">
          {onNewDocument && canPrepare ? <PrototypeButton size="sm" variant="primary" onClick={onNewDocument}><FilePlus2 size={14} /> New Phase 2 document</PrototypeButton> : null}
          {onOpenSubmissionOperations ? <PrototypeButton size="sm" variant="quiet" onClick={onOpenSubmissionOperations}>Submission operations</PrototypeButton> : null}
          {counts["Needs attention"] && onOpenActionCenter ? <PrototypeButton size="sm" variant="primary" onClick={onOpenActionCenter}>Action Center <span className="ui-v2-phase2-action-count">{counts["Needs attention"]}</span></PrototypeButton> : null}
          <PrototypeButton size="sm" disabled={!canExport || activeTotal === 0} title={!canExport ? "Requires ZATCA report export permission." : "Exports the full current server query, not only this page."} onClick={exportVisible}><Download size={14} /> Export query</PrototypeButton>
        </div>
      </div>

      <div className="ui-v2-page-stack ui-v2-phase2-einvoicing">
        {scopeSummary !== "Entire business" ? <div className="ui-v2-phase2-scope-banner"><span>Scoped access</span><strong>{access?.zatcaRoleLabel ?? "ZATCA role"}</strong><small>{scopeSummary}</small></div> : null}
        <div className="ui-v2-register-tabs" role="tablist" aria-label="E-Invoicing views">
          {(["All", "Drafts", "Needs attention", "Clearance", "Reporting", "Activity"] as RegisterTab[]).map((item) => (
            <button key={item} type="button" role="tab" aria-selected={tab === item} tabIndex={tab === item ? 0 : -1} data-active={tab === item ? "true" : "false"} onClick={() => setTab(item)}>{item}<span>{counts[item]}</span></button>
          ))}
        </div>

        <section className="ui-v2-phase2-operation-strip" aria-label="Phase 2 operating summary">
          <div><span>Clearance</span><strong>{serverAuthority && serverPage ? serverPage.counts.cleared : data.invoices.filter((row) => row.complianceStatus === "Cleared").length} cleared</strong><small>{serverAuthority && serverPage ? serverPage.counts.readyForClearance : data.invoices.filter((row) => getPhase2OperationalStatus(row, data.submissionEvents, now) === "Ready for clearance").length} ready · Standard invoices & notes</small></div>
          <div><span>Reporting</span><strong>{serverAuthority && serverPage ? serverPage.counts.reported : data.invoices.filter((row) => row.complianceStatus === "Reported").length} reported</strong><small>{serverAuthority && serverPage ? serverPage.counts.reportingPending : data.invoices.filter((row) => getPhase2OperationalStatus(row, data.submissionEvents, now) === "Reporting pending").length} pending · {serverAuthority && serverPage ? serverPage.counts.reportingOverdue : data.invoices.filter((row) => getPhase2OperationalStatus(row, data.submissionEvents, now) === "Reporting overdue").length} overdue</small></div>
          <div><span>Accounting</span><strong>{accountingConnected ? `${data.invoices.filter((row) => row.accountingStatus === "Posted").length} posted` : "Standalone"}</strong><small>{accountingConnected ? `${data.invoices.filter((row) => row.documentStatus === "Issued" && row.accountingStatus === "Pending").length} issued documents awaiting handoff` : `${data.invoices.filter((row) => row.accountingStatus === "Posted").length} historical posting${data.invoices.filter((row) => row.accountingStatus === "Posted").length === 1 ? "" : "s"} retained`}</small></div>
          <button type="button" disabled={!onOpenActionCenter} onClick={onOpenActionCenter}><span>Needs attention</span><strong>{counts["Needs attention"]}</strong><small>Correction, retry, accepted warning or overdue reporting</small></button>
        </section>

        <section className="ui-v2-module-financial-summary" aria-label="Invoice financial summary">
          <div><span>Issued value</span><strong>{formatSar(financialSummary.issuedValue)}</strong><small>Net of issued credit adjustments</small></div>
          <div><span>Outstanding</span><strong>{formatSar(financialSummary.outstanding)}</strong><small>Open customer balances</small></div>
          <div><span>Collected</span><strong>{formatSar(financialSummary.collected)}</strong><small>Recorded customer payments</small></div>
          <div><span>Overdue</span><strong>{formatSar(financialSummary.overdue)}</strong><small>Past-due open balance</small></div>
          <div><span>VAT</span><strong>{formatSar(financialSummary.vat)}</strong><small>Invoice tax snapshot</small></div>
          {onOpenAccounting ? <button type="button" className="ui-v2-module-financial-summary__accounting" onClick={onOpenAccounting}><span>Company Accounting</span><strong>{accountingConnected ? "Connected" : "Standalone"}</strong><PrototypeStatus tone={accountingConnected ? "success" : "neutral"}>{accountingConnected ? "Open source controls" : "No new handoff"}</PrototypeStatus></button> : <div className="ui-v2-module-financial-summary__accounting"><span>Company Accounting</span><strong>{accountingConnected ? "Connected" : "Standalone"}</strong><small>{accountingConnected ? "Controlled source handoff" : "No new ledger effect"}</small></div>}
        </section>

        <section className="ui-v2-register ui-v2-phase2-register">
          <div className="ui-v2-doc-toolbar">
            <div className="ui-v2-filter-bar__search ui-v2-doc-search"><Search size={15} /><input aria-label={tab === "Activity" ? "Search activity" : "Search number, party or amount"} className="ui-v2-input" value={search} onChange={(event) => setSearch(event.target.value)} placeholder={tab === "Activity" ? "Search activity" : "Search number, party or amount"} /></div>
            {tab !== "Activity" ? <div className="ui-v2-doc-toolbar__filters">
              <label className="ui-v2-select-wrap"><span className="ui-v2-sr-only">Compliance lane</span><select className="ui-v2-select" value={profile} onChange={(event) => setProfile(event.target.value)}><option>All profiles</option><option>Standard</option><option>Simplified</option></select><ChevronDown size={14} /></label>
              <label className="ui-v2-select-wrap"><span className="ui-v2-sr-only">Document type</span><select className="ui-v2-select" value={documentType} onChange={(event) => setDocumentType(event.target.value)}><option>All document types</option><option>Tax Invoice</option><option>Prepayment Tax Invoice</option><option>Credit Note</option><option>Debit Note</option></select><ChevronDown size={14} /></label>
              <label className="ui-v2-select-wrap"><span className="ui-v2-sr-only">ZATCA status</span><select className="ui-v2-select" value={compliance} onChange={(event) => setCompliance(event.target.value)}><option>All ZATCA states</option><option>Ready for clearance</option><option>Cleared</option><option>Cleared with warning</option><option>Reported</option><option>Reported with warning</option><option>Rejected</option><option>Retry available</option><option>Reporting overdue</option><option>Reporting pending</option><option>Needs review</option><option>Pending</option><option>Draft</option></select><ChevronDown size={14} /></label>
            </div> : null}
          </div>
          <Phase2DataControls contract={queryContract} total={activeTotal} savedViews={effectiveSavedViews} activeSavedViewId={activeSavedViewId} onApplySavedView={applySavedView} onDeleteSavedView={async (view) => { if (serverAuthority) await registerAuthority.deleteSavedView(view.id); else { deletePhase2SavedView(view.id, savedViewNamespace); setSavedViews(loadPhase2SavedViews("e-invoicing", savedViewNamespace)); } setActiveSavedViewId(""); }} onSaveView={saveCurrentView} page={activePage} pages={activePages} pageSize={pageSize} onPage={setPage} onPageSize={(size) => { setPageSize(size); setPage(1); }} sortValue={tab === "Activity" ? undefined : sortMode} sortOptions={[{ value: "newest", label: "Newest first" }, { value: "oldest", label: "Oldest first" }, { value: "document", label: "Document number" }, { value: "party", label: "Party name" }]} onSort={(value) => { setSortMode(value); setPage(1); }} />

          {tab === "Activity" ? (
            <div className="ui-v2-surface ui-v2-table-wrap ui-v2-phase2-register-surface">
              <table className="ui-v2-table ui-v2-phase2-activity-table"><thead><tr><th>Document</th><th>Action</th><th>Status</th><th>When</th><th>Detail</th></tr></thead><tbody>{pagedActivityRows.map((event) => <tr key={event.id} className="ui-v2-phase2-row-link" role="link" tabIndex={0} aria-label={`Open lifecycle for ${event.invoiceId}`} data-ui-v2-row-action="true" aria-keyshortcuts="Enter Space" onClick={() => onOpenDocument?.(event.invoiceId)} onKeyDown={(keyEvent) => { if (keyEvent.key === "Enter" || keyEvent.key === " ") { keyEvent.preventDefault(); onOpenDocument?.(event.invoiceId); } }}><td><strong>{event.invoiceId}</strong></td><td>{event.action}</td><td><PrototypeStatus tone={event.tone}>{event.status}</PrototypeStatus></td><td>{event.occurredAt}</td><td className="ui-v2-phase2-activity-detail">{event.detail}</td></tr>)}{activeTotal === 0 ? <tr><td colSpan={5}><div className="ui-v2-inline-empty"><strong>No matching activity</strong><span>Change the search query to see other submission activity.</span>{search ? <PrototypeButton size="sm" variant="quiet" onClick={() => setSearch("")}>Clear search</PrototypeButton> : null}</div></td></tr> : null}</tbody></table>
            </div>
          ) : (
            <div className="ui-v2-surface ui-v2-table-wrap ui-v2-phase2-register-surface">
              <table className="ui-v2-table ui-v2-phase2-invoice-table">
                <thead><tr><th>Document</th><th>Party</th><th>Date</th><th className="ui-v2-text-right">Total</th><th>ZATCA</th><th>Accounting</th><th>Payment</th></tr></thead>
                <tbody>{pagedRows.map((row) => <tr key={row.id} className="ui-v2-phase2-row-link" role="link" tabIndex={0} aria-label={`Open lifecycle for ${row.displayId || row.id}`} data-ui-v2-row-action="true" aria-keyshortcuts="Enter Space" onClick={() => onOpenDocument?.(row.id)} onKeyDown={(keyEvent) => { if (keyEvent.key === "Enter" || keyEvent.key === " ") { keyEvent.preventDefault(); onOpenDocument?.(row.id); } }}><td><div className="ui-v2-table__primary"><strong>{row.displayId || row.id}</strong><span>{row.profile} · {row.type}</span></div></td><td>{row.party}</td><td><div className="ui-v2-table__primary"><strong>{row.issueDate}</strong><span>Due {row.dueDate}</span></div></td><td className="ui-v2-text-right ui-v2-tabular">{formatSar(row.total)}</td><td>{(() => { const operationalStatus = serverAuthority && "operationalStatus" in row ? row.operationalStatus : getPhase2OperationalStatus(row as Phase2EInvoice, data.submissionEvents, now); const reporting = !serverAuthority && row.submissionAction === "Reporting" ? getPhase2ReportingWindow(row as Phase2EInvoice, now) : undefined; return <><PrototypeStatus tone={phase2OperationalTone(operationalStatus)}>{operationalStatus}</PrototypeStatus><small className="ui-v2-phase2-cell-note">{reporting && operationalStatus !== "Reported" ? reporting.detail : row.submissionAction}</small></>; })()}</td><td>{row.accountingStatus === "Posted" || row.accountingStatus === "Reversed" ? <><PrototypeStatus tone={postingTone(row.accountingStatus)}>{row.accountingStatus}</PrototypeStatus><small className="ui-v2-phase2-cell-note">{row.accountingStatus === "Posted" ? "Ledger effect recorded" : "Historical posting reversed"}</small></> : accountingConnected ? <><PrototypeStatus tone="neutral">{row.accountingStatus}</PrototypeStatus><small className="ui-v2-phase2-cell-note">{row.documentStatus === "Issued" ? "Awaiting handoff" : "No ledger effect"}</small></> : <><PrototypeStatus tone="neutral">Standalone</PrototypeStatus><small className="ui-v2-phase2-cell-note">No new company-ledger handoff</small></>}</td><td><PrototypeStatus tone={paymentTone(row.paymentStatus)}>{row.paymentStatus}</PrototypeStatus>{row.balance > 0 ? <small className="ui-v2-phase2-cell-note">{formatSar(row.balance)} open</small> : null}</td></tr>)}{activeTotal === 0 ? <tr><td colSpan={7}><div className="ui-v2-inline-empty"><strong>{counts.All ? "No documents match these filters" : "No Phase 2 documents yet"}</strong><span>{counts.All ? "Clear the filters or search to return to the full register." : "Create a Standard or Simplified Tax Invoice to begin Phase 2 processing."}</span>{counts.All ? <PrototypeButton size="sm" variant="quiet" onClick={clearFilters}>Clear filters</PrototypeButton> : onNewDocument && canPrepare ? <PrototypeButton size="sm" variant="primary" onClick={onNewDocument}>Create Phase 2 document</PrototypeButton> : null}</div></td></tr> : null}</tbody>
              </table>
            </div>
          )}
          <div className="ui-v2-register-footer"><span>{activeTotal.toLocaleString()} matched · showing {activeShownCount} on page {activePage}</span><span>{serverAuthority ? "Production · Rust server-query authority" : "Prototype · local query contract"}</span></div>
        </section>
      </div>
    </>
  );
}
