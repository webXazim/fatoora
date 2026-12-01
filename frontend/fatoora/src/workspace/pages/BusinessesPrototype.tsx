import { ArrowLeft, Building2, LoaderCircle, Plus } from "lucide-react";

import PrototypeButton from "../components/PrototypeButton";
import { PrototypeBackendErrorBanner } from "../components/PrototypeServerState";
import PrototypeStatus from "../components/PrototypeStatus";
import type { BusinessSummary } from "../../app/workspaceScope";

type Props = {
  activeBusinessId: string;
  businesses: readonly BusinessSummary[];
  onBack: () => void;
  onNewBusiness: () => void;
  onEditBusiness: () => void;
  onSwitchBusiness: (businessId: string) => void;
  onSetBusinessActive?: (businessId: string, active: boolean) => void;
  mutatingBusinessId?: string;
  mutationError?: unknown;
};

export default function BusinessesPrototype({ activeBusinessId, businesses, onBack, onNewBusiness, onEditBusiness, onSwitchBusiness, onSetBusinessActive, mutatingBusinessId, mutationError }: Props) {
  return (
    <>
      <div className="ui-v2-management-form-header">
        <button className="ui-v2-back-link" type="button" onClick={onBack}><ArrowLeft size={14} /> Invoices</button>
        <div className="ui-v2-page-header ui-v2-management-form-title">
          <div className="ui-v2-page-header__copy"><span className="ui-v2-eyebrow">Account · Businesses</span><h1 className="ui-v2-title-lg">Businesses</h1><p className="ui-v2-body">Businesses available to this account. Each business keeps its own operations, administration and access context.</p></div>
          <div className="ui-v2-page-header__actions"><PrototypeButton variant="primary" onClick={onNewBusiness}><Plus size={15} /> Add business</PrototypeButton></div>
        </div>
      </div>

      <div className="ui-v2-page-stack ui-v2-management-page">
        {mutationError ? <PrototypeBackendErrorBanner error={mutationError} /> : null}
        <section className="ui-v2-business-list" aria-label="Businesses">
          {businesses.map((business) => {
            const isCurrent = business.id === activeBusinessId && business.isActive !== false;
            const isActive = business.isActive !== false;
            const mutating = mutatingBusinessId === business.id;
            return <article className="ui-v2-business-row" key={business.id}>
              <div className="ui-v2-business-row__mark"><Building2 size={17} /></div>
              <div className="ui-v2-business-row__identity"><strong>{business.name}</strong><span>{business.legalName || business.name}</span></div>
              <div className="ui-v2-business-row__datum"><span>VAT number</span><strong>{business.vatNumber || "—"}</strong></div>
              <div className="ui-v2-business-row__datum"><span>CR</span><strong>{business.crNumber || "—"}</strong></div>
              <div className="ui-v2-business-row__datum"><span>Base</span><strong>{business.country} · {business.currency}</strong></div>
              <div className="ui-v2-business-row__status">{!isActive ? <PrototypeStatus tone="neutral">Inactive</PrototypeStatus> : isCurrent ? <PrototypeStatus tone="success">Active workspace</PrototypeStatus> : <PrototypeStatus tone="neutral">Ready</PrototypeStatus>}</div>
              <div className="ui-v2-business-row__actions">
                {mutating ? <PrototypeButton size="sm" disabled><LoaderCircle size={14} className="is-spinning" /> Saving</PrototypeButton> : !isActive && business.canManage !== false && onSetBusinessActive ? <PrototypeButton size="sm" onClick={() => onSetBusinessActive(business.id, true)}>Activate</PrototypeButton> : isCurrent ? <>{business.canManage !== false ? <PrototypeButton size="sm" onClick={onEditBusiness}>Edit</PrototypeButton> : null}{business.canManage !== false && onSetBusinessActive ? <PrototypeButton size="sm" onClick={() => onSetBusinessActive(business.id, false)}>Deactivate</PrototypeButton> : null}</> : <><PrototypeButton size="sm" onClick={() => onSwitchBusiness(business.id)}>Switch</PrototypeButton>{business.canManage !== false && onSetBusinessActive ? <PrototypeButton size="sm" onClick={() => onSetBusinessActive(business.id, false)}>Deactivate</PrototypeButton> : null}</>}
              </div>
            </article>;
          })}
          {businesses.length === 0 ? <div className="ui-v2-management-note"><Building2 size={16} /><div><strong>No businesses yet.</strong><span>Create the first business workspace for this account.</span></div></div> : null}
        </section>
        <div className="ui-v2-management-note"><Building2 size={16} /><div><strong>Business status and workspace selection are separate.</strong><span>Deactivating a business makes its operational workspace unavailable. Switching only changes the current legal entity and data context; it never deactivates another business.</span></div></div>
      </div>
    </>
  );
}
