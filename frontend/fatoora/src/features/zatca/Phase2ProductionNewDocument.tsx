import { ArrowLeft, ArrowRight, LockKeyhole, ShieldCheck } from "lucide-react";

import PrototypeStatus from "../../workspace/components/PrototypeStatus";

type SupportedBuilder = "zatca-b2b" | "zatca-b2c" | "zatca-prepayment-b2b" | "zatca-prepayment-b2c";

type Props = {
  onBack: () => void;
  onSelect: (builder: SupportedBuilder) => void;
};

const lanes: Array<{ id: SupportedBuilder; title: string; description: string; badge: string }> = [
  { id: "zatca-b2b", title: "Standard Tax Invoice", description: "Business-to-business invoice. The later issuance step requires ZATCA clearance before the customer copy is released.", badge: "B2B · Clearance" },
  { id: "zatca-b2c", title: "Simplified Tax Invoice", description: "Retail / B2C invoice. The later issuance step uses the controlled simplified reporting lifecycle.", badge: "B2C · Reporting" },
  { id: "zatca-prepayment-b2b", title: "Prepayment Tax Invoice", description: "Standard advance-payment tax invoice. Server validation freezes ZATCA type code 386 before clearance.", badge: "B2B · 386" },
  { id: "zatca-prepayment-b2c", title: "Simplified Prepayment Tax Invoice", description: "Retail advance-payment tax invoice with the controlled type-code 386 reporting lifecycle.", badge: "B2C · 386" },
];

export default function Phase2ProductionNewDocument({ onBack, onSelect }: Props) {
  return (
    <>
      <div className="ui-v2-page-header ui-v2-doc-page-header ui-v2-new-doc-header">
        <div className="ui-v2-page-header__copy">
          <button type="button" className="ui-v2-back-link" onClick={onBack}><ArrowLeft size={14} /> Phase 2 invoices</button>
          <span className="ui-v2-eyebrow">ZATCA Phase 2 · Production draft workspace</span>
          <h1 className="ui-v2-title-lg">New Phase 2 invoice</h1>
          <p className="ui-v2-body">Choose the authoritative invoice lane. Draft preparation and local XML/signing validation are server-backed. Production clearance/reporting becomes available only after the frozen snapshot passes validation and the server pre-submit review.</p>
        </div>
        <PrototypeStatus tone="neutral">Controlled lifecycle</PrototypeStatus>
      </div>

      <div className="ui-v2-page-stack ui-v2-new-document-page">
        <section className="ui-v2-document-group">
          <h2>Tax invoices</h2>
          <div className="ui-v2-document-list">
            {lanes.map((item) => (
              <button type="button" className="ui-v2-document-option" key={item.id} onClick={() => onSelect(item.id)}>
                <span className="ui-v2-document-option__icon"><ShieldCheck size={17} /></span>
                <span className="ui-v2-document-option__copy"><strong>{item.title}</strong><small>{item.description}</small></span>
                <span className="ui-v2-document-option__badge">{item.badge}</span>
                <ArrowRight className="ui-v2-document-option__arrow" size={15} />
              </button>
            ))}
          </div>
        </section>

        <section className="ui-v2-section">
          <div className="ui-v2-section__header">
            <div className="ui-v2-section__copy"><h2 className="ui-v2-title-sm"><LockKeyhole size={16} /> Source-controlled corrections</h2><p className="ui-v2-body">Prepayment invoices are now server-authoritative. Credit and debit notes remain source-first and must continue to start from the authoritative issued invoice lifecycle rather than from a generic blank draft.</p></div>
            <PrototypeStatus tone="neutral">Source-first</PrototypeStatus>
          </div>
        </section>
      </div>
    </>
  );
}
