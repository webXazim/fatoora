import { ChevronDown, LoaderCircle, Search } from "lucide-react";
import { useEffect, useMemo, useState } from "react";

import { useBusinessProfile } from "../../features/business-admin/server/profile";
import { useGeneralDocumentsRegister, useGeneralDocumentsSummary } from "../../features/documents/server";
import { useGeneralDocumentDeletion } from "../../features/documents/server/deletion";
import type { DocumentReadRow } from "../../features/documents/server/types";
import DocumentRowActions, { DocumentDeleteFeedback } from "../components/DocumentRowActions";
import PrototypeButton from "../components/PrototypeButton";
import { PrototypeBackendErrorBanner } from "../components/PrototypeServerState";
import PrototypeStatus from "../components/PrototypeStatus";
import { prototypeDocuments, type PrototypeDocumentEnvironment } from "../fixtures/documents";

type StatusFilter = "All" | "Draft" | "Issued" | "Attention";
type Props = { environment?: PrototypeDocumentEnvironment; businessName: string; businessId?: string; onManageSeller?: () => void; onOpenDocument?: (documentId: string, definitionCode: string) => void; onViewDocument?: (documentId: string) => void };

const generalTypeOptions = [
  { value: "", label: "All types" },
  { value: "vat_invoice", label: "VAT Invoice" },
  { value: "credit_note", label: "Credit Note" },
  { value: "debit_note", label: "Debit Note" },
] as const;

function statusTone(status: string) {
  if (status === "Issued") return "success" as const;
  if (status === "Needs review") return "warning" as const;
  return "neutral" as const;
}

function backendStatusFor(filter: StatusFilter): string | undefined {
  if (filter === "Issued") return "issued";
  if (filter === "Attention") return "attention";
  if (filter === "Draft") return "draft";
  return undefined;
}

export default function DocumentsRegisterPrototype({ environment = "general", businessName, businessId, onManageSeller, onOpenDocument, onViewDocument }: Props) {
  const deletion = useGeneralDocumentDeletion();
  const [search, setSearch] = useState("");
  const [serverSearch, setServerSearch] = useState("");
  const [status, setStatus] = useState<StatusFilter>("All");
  const [type, setType] = useState("");
  const isZatca = environment === "zatca";
  const profile = useBusinessProfile(businessId, Boolean(onManageSeller) && !isZatca);
  const seller = profile.data?.profile;
  const sellerNeedsSetup = Boolean(seller && (!seller.legalName.trim() || !/^3\d{13}3$/.test(seller.vatNumber.trim()) || !seller.registeredAddress?.trim()));

  useEffect(() => {
    const timer = window.setTimeout(() => setServerSearch(search.trim()), 250);
    return () => window.clearTimeout(timer);
  }, [search]);

  const server = useGeneralDocumentsRegister({
    search: serverSearch,
    definitionCode: type || undefined,
    backendStatus: backendStatusFor(status),
  });
  const summaryQuery = useGeneralDocumentsSummary();
  const usingServer = !isZatca && server.enabled;

  const environmentDocuments = useMemo(() => prototypeDocuments.filter((doc) => doc.environment === environment), [environment]);
  const prototypeTypeOptions = useMemo(() => ["All types", ...Array.from(new Set(environmentDocuments.map((doc) => doc.type)))], [environmentDocuments]);
  const filteredPrototype = useMemo(() => environmentDocuments.filter((doc) => {
    const term = search.trim().toLowerCase();
    const matchesSearch = !term || [doc.id, doc.type, doc.party, doc.total].some((value) => value.toLowerCase().includes(term));
    const selectedTypeLabel = type || "All types";
    const matchesType = selectedTypeLabel === "All types" || doc.type === selectedTypeLabel;
    const matchesStatus = status === "All" || (status === "Attention" ? ["Needs review", "ZATCA failed"].includes(doc.status) : doc.status === status);
    return matchesSearch && matchesType && matchesStatus;
  }), [environmentDocuments, search, status, type]);

  const serverRows = usingServer ? server.rows : [];
  const rows = usingServer
    ? serverRows.map((doc) => ({ ...doc, id: doc.backendId, zatca: undefined as string | undefined }))
    : filteredPrototype.map((doc) => ({ id: doc.id, backendId: doc.id, number: doc.id, type: doc.type, definitionCode: "", party: doc.party, date: doc.date, total: doc.total, status: doc.status, rawStatus: doc.status === "Editable" ? "draft" : doc.status.toLowerCase(), updatedAt: "", zatca: doc.zatca }));
  const showStatus = isZatca || rows.some((doc) => doc.status !== "Editable");
  const showActions = usingServer && Boolean(onOpenDocument || onViewDocument);
  const columnCount = 4 + Number(showStatus) + Number(isZatca) + Number(showActions);

  const fallbackCounts: Record<StatusFilter, number> = {
    All: environmentDocuments.length,
    Draft: environmentDocuments.filter((doc) => doc.status === "Draft").length,
    Issued: environmentDocuments.filter((doc) => doc.status === "Issued").length,
    Attention: environmentDocuments.filter((doc) => ["Needs review", "ZATCA failed"].includes(doc.status)).length,
  };
  const counts: Record<StatusFilter, number> = usingServer
    ? {
        All: summaryQuery.data?.document_count ?? server.loadedCount,
        Draft: summaryQuery.data?.editable_count ?? 0,
        Issued: summaryQuery.data?.issued_count ?? 0,
        Attention: summaryQuery.data?.needs_attention ?? 0,
      }
    : fallbackCounts;
  const statusTabs: StatusFilter[] = isZatca ? ["All", "Draft", "Issued", "Attention"] : ["All", "Attention"];
  const serverTypeOptions = generalTypeOptions;
  const initialLoading = usingServer && server.isInitialLoading;
  const queryError = usingServer ? server.error : null;
  const hasActiveFilters = Boolean(search.trim() || type || status !== "All");
  const unfilteredTotal = summaryQuery.data?.document_count ?? server.loadedCount;

  return (
    <>
      <div className="ui-v2-page-header ui-v2-doc-page-header">
        <div className="ui-v2-page-header__copy"><span className="ui-v2-eyebrow">{isZatca ? "ZATCA Phase 2" : "ZATCA Phase 1"}</span><h1 className="ui-v2-title-lg">{isZatca ? "Phase 2 invoices" : "Invoices & notes"}</h1><p className="ui-v2-body">{isZatca ? "Manage standard and simplified e-invoices, tax notes, clearance and reporting state." : "Issue tax invoices and adjustment notes, or open a draft to finish it."}</p></div>
      </div>
      {sellerNeedsSetup && onManageSeller ? <section className="ui-v2-zatca-security-note">
        <div><strong>Complete your seller profile</strong><p>Enter the legal name, Saudi VAT number and registered address used on Phase 1 invoices.</p></div>
        <PrototypeButton size="sm" variant="secondary" onClick={onManageSeller}>Open business profile</PrototypeButton>
      </section> : null}

      <div className="ui-v2-page-stack ui-v2-doc-register-page">
        {queryError ? <PrototypeBackendErrorBanner error={queryError} onRetry={() => { void server.refetch(); }} /> : null}

        <div className="ui-v2-register-tabs" role="tablist" aria-label="Document status">
          {statusTabs.map((item) => (
            <button type="button" key={item} data-active={status === item ? "true" : "false"} onClick={() => setStatus(item)}>{item}<span>{counts[item]}</span></button>
          ))}
        </div>

        <section className="ui-v2-register">
          <div className="ui-v2-doc-toolbar">
            <div className="ui-v2-filter-bar__search ui-v2-doc-search"><Search size={15} /><input aria-label="Search by number, party or amount" className="ui-v2-input" value={search} onChange={(event) => setSearch(event.target.value)} placeholder="Search by number, party or amount" /></div>
            <div className="ui-v2-doc-toolbar__filters">
              <label className="ui-v2-select-wrap ui-v2-doc-type-filter"><span className="ui-v2-sr-only">Document type</span><select className="ui-v2-select" value={usingServer ? type : type || "All types"} onChange={(event) => setType(event.target.value === "All types" ? "" : event.target.value)}>{usingServer ? serverTypeOptions.map((option) => <option key={option.value || "all"} value={option.value}>{option.label}</option>) : prototypeTypeOptions.map((option) => <option key={option} value={option}>{option}</option>)}</select><ChevronDown size={14} /></label>
            </div>
          </div>

          <div className="ui-v2-surface ui-v2-table-wrap ui-v2-doc-register-surface" aria-busy={initialLoading || server.isFetchingNextPage || undefined}>
            <table className="ui-v2-table ui-v2-doc-register-table">
              <thead><tr><th>Document</th><th>Party</th><th>Date</th><th className="ui-v2-text-right">Total</th>{showStatus ? <th>Status</th> : null}{isZatca ? <th>ZATCA</th> : null}{showActions ? <th className="ui-v2-text-right">Actions</th> : null}</tr></thead>
              <tbody>
                {initialLoading ? <tr><td colSpan={columnCount}><div className="ui-v2-doc-read-state"><LoaderCircle size={16} className="is-spinning" /><span>Loading documents…</span></div></td></tr> : null}
                {!initialLoading && rows.map((doc) => (
                  <tr key={doc.id}>
                    <td><div className="ui-v2-doc-cell"><strong>{doc.type}</strong><span>{doc.number}</span></div></td>
                    <td><span className="ui-v2-party-cell">{doc.party}</span></td><td>{doc.date}</td><td className="ui-v2-text-right ui-v2-tabular">{doc.total}</td>
                    {showStatus ? <td><PrototypeStatus tone={statusTone(doc.status)}>{doc.status}</PrototypeStatus></td> : null}
                    {isZatca ? <td>{doc.zatca ? <span className={`ui-v2-inline-state ui-v2-inline-state--${doc.zatca.toLowerCase()}`}>{doc.zatca}</span> : <span className="ui-v2-muted">—</span>}</td> : null}
                    {showActions ? <td className="ui-v2-text-right"><DocumentRowActions row={doc as DocumentReadRow} onEdit={onOpenDocument} onView={onViewDocument} onDelete={deletion.requestDelete} disabled={deletion.busy} /></td> : null}
                  </tr>
                ))}
              </tbody>
            </table>
            {!initialLoading && !queryError && rows.length === 0 ? <div className="ui-v2-doc-empty"><Search size={18} /><strong>No matching documents</strong><span>Adjust your search or filters.</span></div> : null}
          </div>
          <div className="ui-v2-register-footer">
            <span>{usingServer ? hasActiveFilters ? `Showing ${server.loadedCount} matching document${server.loadedCount === 1 ? "" : "s"}${server.hasMore ? " · more available" : ""}` : `Showing ${server.loadedCount} of ${unfilteredTotal} documents` : `Showing ${rows.length} of ${environmentDocuments.length} documents`}</span>
            {usingServer && server.hasMore ? <PrototypeButton size="sm" variant="quiet" disabled={server.isFetchingNextPage} onClick={() => { void server.fetchNextPage(); }}>{server.isFetchingNextPage ? <><LoaderCircle size={13} className="is-spinning" /> Loading…</> : "Load more"}</PrototypeButton> : null}
            <span>{isZatca ? `Phase 2 · ${businessName}` : `General & Phase 1 · ${businessName}`}</span>
          </div>
        </section>
      </div>
      <DocumentDeleteFeedback deletion={deletion} />
    </>
  );
}
