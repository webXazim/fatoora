import { Ellipsis, LoaderCircle, Plus, Search, Users } from "lucide-react";
import { useMemo, useState } from "react";

import { useGeneralParties } from "../../features/documents/server";
import PrototypeButton from "../components/PrototypeButton";
import { PrototypeBackendErrorBanner } from "../components/PrototypeServerState";
import PrototypeStatus from "../components/PrototypeStatus";
import type { Phase2Party, Phase2PartyRole } from "../features/phase2/types";

type Props = {
  readOnly?: boolean;
  onNewParty: () => void;
  onOpenParty: (partyId: string) => void;
};
type PartyFilter = "All" | "Customer" | "Supplier";
type StatusFilter = "Active" | "Archived" | "All";

type PartyRow = {
  party: Phase2Party;
  documents: number;
};

function roleMatches(roles: Phase2PartyRole[], filter: PartyFilter) {
  if (filter === "All") return true;
  return roles.includes(filter);
}

export default function Parties({ readOnly, onNewParty, onOpenParty }: Props) {
  const [search, setSearch] = useState("");
  const [filter, setFilter] = useState<PartyFilter>("All");
  const [statusFilter, setStatusFilter] = useState<StatusFilter>("Active");
  const server = useGeneralParties();

  const rows = useMemo<PartyRow[]>(() => server.parties.map((serverParty, index) => ({
    party: server.phase2Parties[index],
    documents: Number(serverParty.document_count ?? 0),
  })), [server.parties, server.phase2Parties]);

  const filtered = useMemo(() => rows.filter(({ party }) => {
    const term = search.trim().toLowerCase();
    const matchesTerm = !term || `${party.displayName} ${party.legalName} ${party.commercialName ?? ""} ${party.vatNumber} ${party.registrationNumber ?? party.buyerId ?? ""} ${party.contactName ?? ""} ${party.email} ${party.phone} ${party.city}`.toLowerCase().includes(term);
    const matchesType = roleMatches(party.roles, filter);
    const matchesStatus = statusFilter === "All" || (statusFilter === "Active" ? party.active : !party.active);
    return matchesTerm && matchesType && matchesStatus;
  }), [filter, rows, search, statusFilter]);

  const parties = rows.map(({ party }) => party);
  const counts: Record<PartyFilter, number> = {
    All: parties.length,
    Customer: parties.filter((party) => party.roles.includes("Customer")).length,
    Supplier: parties.filter((party) => party.roles.includes("Supplier")).length,
  };
  const activeCount = parties.filter((party) => party.active).length;
  const archivedCount = parties.length - activeCount;
  const loading = !server.enabled || server.isPending;

  return (
    <>
      <div className="ui-v2-page-header">
        <div className="ui-v2-page-header__copy">
          <span className="ui-v2-eyebrow">Business directory</span>
          <h1 className="ui-v2-title-lg">Parties</h1>
          <p className="ui-v2-body">Manage the customers and suppliers used across ZATCA Phase 1 and Phase 2.</p>
        </div>
        {!readOnly && <div className="ui-v2-page-header__actions"><PrototypeButton variant="primary" onClick={onNewParty}><Plus size={15} /> New party</PrototypeButton></div>}
      </div>

      <div className="ui-v2-page-stack ui-v2-management-page">
        {server.error ? <PrototypeBackendErrorBanner error={server.error} onRetry={() => { void server.refetch(); }} /> : null}
        <section className="ui-v2-phase2-party-master-banner">
          <span><Users size={16} /></span>
          <div><strong>Shared Party master</strong><p>Every party has one clear type—Customer or Supplier—and one identity shared across document environments.</p></div>
        </section>

        <div className="ui-v2-register-tabs" role="tablist" aria-label="Party type">
          {(["All", "Customer", "Supplier"] as PartyFilter[]).map((item) => (
            <button key={item} type="button" data-active={filter === item ? "true" : "false"} onClick={() => setFilter(item)}>{item === "Customer" ? "Customers" : item === "Supplier" ? "Suppliers" : item}<span>{counts[item]}</span></button>
          ))}
        </div>

        <section className="ui-v2-register" aria-busy={loading || undefined}>
          <div className="ui-v2-management-toolbar">
            <div className="ui-v2-filter-bar__search ui-v2-management-search"><Search size={15} /><input aria-label="Search name, VAT number, registration, contact or city" className="ui-v2-input" value={search} onChange={(event) => setSearch(event.target.value)} placeholder="Search name, VAT, CR, contact or city" /></div>
            <div className="ui-v2-phase2-party-status-filter" role="group" aria-label="Party status">
              {(["Active", "Archived", "All"] as StatusFilter[]).map((status) => <button key={status} type="button" data-active={statusFilter === status ? "true" : "false"} onClick={() => setStatusFilter(status)}>{status}{status === "Active" ? <span>{activeCount}</span> : status === "Archived" ? <span>{archivedCount}</span> : null}</button>)}
            </div>
          </div>

          <div className="ui-v2-table-wrap ui-v2-management-table-wrap">
            <table className="ui-v2-table ui-v2-management-table">
              <thead><tr><th>Party</th><th>Type</th><th>VAT / registration</th><th>Contact</th><th>Location</th><th className="ui-v2-text-right">Documents</th><th>Status</th><th className="ui-v2-cell-actions"><span className="ui-v2-sr-only">Actions</span></th></tr></thead>
              <tbody>
                {loading ? <tr><td colSpan={8}><div className="ui-v2-doc-read-state"><LoaderCircle size={16} className="is-spinning" /><span>Loading Party master…</span></div></td></tr> : null}
                {!loading && filtered.map(({ party, documents }) => (
                  <tr key={party.id} onDoubleClick={readOnly ? undefined : () => onOpenParty(party.id)}>
                    <td><button type="button" disabled={readOnly} className="ui-v2-table-link" onClick={() => onOpenParty(party.id)}><span className="ui-v2-party-avatar"><Users size={14} /></span><span className="ui-v2-table__primary"><strong>{party.displayName}</strong><span>{party.commercialName || party.legalName}</span></span></button></td>
                    <td><div className="ui-v2-phase2-party-role-chips"><span>{party.roles[0]}</span></div></td>
                    <td><div className="ui-v2-table__primary"><strong>{party.vatNumber ? `VAT ${party.vatNumber}` : "No VAT"}</strong><span>{party.registrationNumber ? `Registration ${party.registrationNumber}` : party.buyerId ? `${party.buyerIdType ?? "ID"} ${party.buyerId}` : "No registration ID"}</span></div></td>
                    <td><div className="ui-v2-table__primary"><strong>{party.email || party.phone || "No contact"}</strong><span>{party.contactName || "—"}</span></div></td>
                    <td>{[party.city, party.country].filter(Boolean).join(", ")}</td>
                    <td className="ui-v2-table__numeric">{documents}</td>
                    <td><div className="ui-v2-phase2-party-status-stack"><PrototypeStatus tone={party.active ? "success" : "neutral"}>{party.active ? "Active" : "Archived"}</PrototypeStatus>{party.identityStatus === "Needs review" ? <PrototypeStatus tone="warning">Identity review</PrototypeStatus> : null}</div></td>
                    <td><button type="button" disabled={readOnly} className="ui-v2-row-action" aria-label={`Open ${party.displayName}`} onClick={() => onOpenParty(party.id)}><Ellipsis size={16} /></button></td>
                  </tr>
                ))}
              </tbody>
            </table>
            {!loading && filtered.length === 0 ? <div className="ui-v2-management-empty"><Search size={18} /><strong>No matching parties</strong><span>Adjust the search, role or status filter.</span></div> : null}
          </div>
          <div className="ui-v2-register-footer"><span>Showing {filtered.length} of {parties.length} parties</span></div>
        </section>
      </div>
    </>
  );
}
