import { AlertTriangle, Archive, ArrowLeft, Building2, Check, RotateCcw, Save, ShieldCheck, UserRound } from "lucide-react";
import { useMemo, useState } from "react";

import PrototypeButton from "../components/PrototypeButton";
import PrototypeStatus from "../components/PrototypeStatus";
import { getPhase2Party, getPhase2PartyIdentityConflicts, type Phase2PartyDraft } from "../features/phase2/phase2Parties";
import type { Phase2Party, Phase2PartyRole } from "../features/phase2/types";

type Props = {
  parties: Phase2Party[];
  partyId?: string;
  initialRole: Phase2PartyRole;
  workspaceLabel?: string;
  backLabel?: string;
  onBack: () => void;
  onSave: (draft: Phase2PartyDraft) => void;
  onArchive?: (partyId: string) => void;
};

export default function PartyMasterForm({ parties, partyId, initialRole, workspaceLabel = "Accounting · Party master", backLabel = "Party master", onBack, onSave, onArchive }: Props) {
  const existing = useMemo(() => partyId ? getPhase2Party(parties, partyId) : undefined, [parties, partyId]);
  const editing = Boolean(existing);
  const [legalName, setLegalName] = useState(existing?.legalName ?? "");
  const [legalNameAr, setLegalNameAr] = useState(existing?.legalNameAr ?? "");
  const [displayName, setDisplayName] = useState(existing?.displayName ?? "");
  const [commercialName, setCommercialName] = useState(existing?.commercialName ?? "");
  const [roles, setRoles] = useState<Phase2PartyRole[]>([
    existing?.roles.includes("Customer") ? "Customer" : existing?.roles[0] ?? initialRole,
  ]);
  const [vatNumber, setVatNumber] = useState(existing?.vatNumber ?? "");
  const [registrationNumber, setRegistrationNumber] = useState(existing?.registrationNumber ?? existing?.buyerId ?? "");
  const [buyerIdType, setBuyerIdType] = useState(existing?.buyerIdType ?? "CRN");
  const [contactName, setContactName] = useState(existing?.contactName ?? "");
  const [email, setEmail] = useState(existing?.email ?? "");
  const [phone, setPhone] = useState(existing?.phone ?? "");
  const [paymentTermsDays, setPaymentTermsDays] = useState(String(existing?.paymentTermsDays ?? 30));
  const [customerReference, setCustomerReference] = useState(existing?.customerReference ?? "");
  const [supplierReference, setSupplierReference] = useState(existing?.supplierReference ?? "");
  const [address, setAddress] = useState(existing?.address ?? "");
  const [city, setCity] = useState(existing?.city ?? "");
  const [district, setDistrict] = useState(existing?.district ?? "");
  const [buildingNumber, setBuildingNumber] = useState(existing?.buildingNumber ?? "");
  const [postalCode, setPostalCode] = useState(existing?.postalCode ?? "");
  const [additionalNumber, setAdditionalNumber] = useState(existing?.additionalNumber ?? "");
  const [country, setCountry] = useState(existing?.country ?? "Saudi Arabia");
  const [countryCode, setCountryCode] = useState(existing?.countryCode ?? "SA");
  const [notes, setNotes] = useState(existing?.notes ?? "");
  const [error, setError] = useState("");

  const draft = useMemo<Phase2PartyDraft>(() => ({
    ...(existing ? { id: existing.id } : {}),
    legalName,
    legalNameAr,
    displayName: displayName || legalName,
    commercialName,
    roles,
    vatNumber,
    registrationNumber,
    identityStatus: existing?.identityStatus ?? "Verified",
    buyerIdType: buyerIdType as Phase2PartyDraft["buyerIdType"],
    buyerId: registrationNumber,
    contactName,
    email,
    phone,
    address,
    city,
    district,
    buildingNumber,
    postalCode,
    additionalNumber,
    country,
    countryCode,
    paymentTermsDays: Math.max(0, Number(paymentTermsDays) || 0),
    customerReference: roles[0] === "Customer" ? customerReference : "",
    supplierReference: roles[0] === "Supplier" ? supplierReference : "",
    active: existing?.active ?? true,
    notes,
  }), [existing, legalName, legalNameAr, displayName, commercialName, roles, vatNumber, registrationNumber, buyerIdType, contactName, email, phone, address, city, district, buildingNumber, postalCode, additionalNumber, country, countryCode, paymentTermsDays, customerReference, supplierReference, notes]);

  const conflicts = useMemo(() => getPhase2PartyIdentityConflicts(parties, draft, existing?.id), [parties, draft, existing?.id]);
  const blockingConflict = conflicts[0];

  function selectRole(value: Phase2PartyRole) {
    setRoles([value]);
  }

  function submit() {
    setError("");
    try {
      onSave(draft);
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "The party could not be saved.");
    }
  }

  function archive() {
    if (!existing || !onArchive) return;
    setError("");
    try {
      onArchive(existing.id);
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "The party could not be archived.");
    }
  }

  function reactivate() {
    setError("");
    try {
      onSave({ ...draft, active: true });
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "The party could not be reactivated.");
    }
  }

  return (
    <>
      <div className="ui-v2-page-header ui-v2-phase2-page-header">
        <div className="ui-v2-page-header__copy">
          <button type="button" className="ui-v2-phase2-back-link" onClick={onBack}><ArrowLeft size={14} /> {backLabel}</button>
          <span className="ui-v2-eyebrow">{workspaceLabel}</span>
          <h1 className="ui-v2-title-lg">{editing ? existing?.displayName : "New party"}</h1>
          <p className="ui-v2-body">Each party is classified as either a customer or a supplier. Legal identifiers are protected against duplicates across the whole business.</p>
        </div>
        {editing ? <div className="ui-v2-page-header__actions"><PrototypeStatus tone={existing?.active ? "success" : "neutral"}>{existing?.active ? "Active" : "Archived"}</PrototypeStatus></div> : null}
      </div>

      <div className="ui-v2-page-stack ui-v2-phase2-party-master-form">
        <section className="ui-v2-phase2-party-master-callout">
          <span><ShieldCheck size={17} /></span>
          <div><strong>Historical documents keep their own legal snapshot</strong><p>Changing the Party master updates future use only. Previously finalized/issued invoices and posted supplier bills keep the identity captured at their document boundary.</p></div>
        </section>

        <section className="ui-v2-section">
          <div className="ui-v2-section__header"><div className="ui-v2-section__copy"><h2 className="ui-v2-title-sm">Party type</h2><p className="ui-v2-caption">Choose one operational classification for this party.</p></div></div>
          <div className="ui-v2-phase2-party-role-picker" role="radiogroup" aria-label="Party role">
            {([
              { value: "Customer", label: "Customer", detail: "Sales, receivables and customer statements", icon: <UserRound size={16} /> },
              { value: "Supplier", label: "Supplier", detail: "Purchases, payables and supplier statements", icon: <Building2 size={16} /> },
            ] as const).map((option) => {
              const active = roles[0] === option.value;
              return <button key={option.value} type="button" role="radio" aria-checked={active} data-active={active ? "true" : "false"} onClick={() => selectRole(option.value)}><span>{option.icon}</span><span><strong>{option.label}</strong><small>{option.detail}</small></span>{active ? <Check size={15} /> : null}</button>;
            })}
          </div>
        </section>

        <section className="ui-v2-section">
          <div className="ui-v2-section__header"><div className="ui-v2-section__copy"><h2 className="ui-v2-title-sm">Legal identity</h2><p className="ui-v2-caption">Authoritative tax and registration identity used when a document snapshot is created.</p></div></div>
          <div className="ui-v2-form-grid">
            <label className="ui-v2-field ui-v2-col-6"><span className="ui-v2-field__label">Legal name <span className="ui-v2-field__required">*</span></span><input className="ui-v2-input" value={legalName} onChange={(event) => setLegalName(event.target.value)} placeholder="Registered legal name" /></label>
            <label className="ui-v2-field ui-v2-col-6"><span className="ui-v2-field__label">Display name</span><input className="ui-v2-input" value={displayName} onChange={(event) => setDisplayName(event.target.value)} placeholder="Defaults to legal name" /></label>
            <label className="ui-v2-field ui-v2-col-12"><span className="ui-v2-field__label">Arabic legal name</span><input className="ui-v2-input" dir="rtl" lang="ar" value={legalNameAr} onChange={(event) => setLegalNameAr(event.target.value)} placeholder="الاسم القانوني المسجل" /><small className="ui-v2-field__help">Used on bilingual Saudi invoices and Arabic document output.</small></label>
            <label className="ui-v2-field ui-v2-col-6"><span className="ui-v2-field__label">Commercial name</span><input className="ui-v2-input" value={commercialName} onChange={(event) => setCommercialName(event.target.value)} placeholder="Optional trading name" /></label>
            <label className="ui-v2-field ui-v2-col-6"><span className="ui-v2-field__label">VAT number</span><input className="ui-v2-input" inputMode="numeric" value={vatNumber} onChange={(event) => setVatNumber(event.target.value)} placeholder="15-digit Saudi VAT number" /><small className="ui-v2-field__help">VAT numbers are unique across this Party master.</small></label>
            <label className="ui-v2-field ui-v2-col-3"><span className="ui-v2-field__label">Identifier type</span><select className="ui-v2-select" value={buyerIdType} onChange={(event) => setBuyerIdType(event.target.value as typeof buyerIdType)}>{["CRN", "TIN", "MOM", "MLS", "SAG", "NAT", "GCC", "IQA", "PAS", "OTH"].map((item) => <option key={item}>{item}</option>)}</select></label>
            <label className="ui-v2-field ui-v2-col-9"><span className="ui-v2-field__label">Registration / buyer ID</span><input className="ui-v2-input" value={registrationNumber} onChange={(event) => setRegistrationNumber(event.target.value)} placeholder="Commercial registration or other legal identifier" /></label>
          </div>
          {blockingConflict ? <div className="ui-v2-phase2-party-conflict" data-tone="danger"><AlertTriangle size={16} /><div><strong>Duplicate legal identifier</strong><p>{blockingConflict.field} {blockingConflict.value} already belongs to {blockingConflict.partyName}. Open the existing party and correct the identity there.</p></div></div> : null}
        </section>

        <section className="ui-v2-section">
          <div className="ui-v2-section__header"><div className="ui-v2-section__copy"><h2 className="ui-v2-title-sm">Commercial contact & defaults</h2><p className="ui-v2-caption">Operational contact information can change without rewriting historical tax documents.</p></div></div>
          <div className="ui-v2-form-grid">
            <label className="ui-v2-field ui-v2-col-4"><span className="ui-v2-field__label">Contact name</span><input className="ui-v2-input" value={contactName} onChange={(event) => setContactName(event.target.value)} /></label>
            <label className="ui-v2-field ui-v2-col-4"><span className="ui-v2-field__label">Email</span><input className="ui-v2-input" type="email" value={email} onChange={(event) => setEmail(event.target.value)} /></label>
            <label className="ui-v2-field ui-v2-col-4"><span className="ui-v2-field__label">Phone</span><input className="ui-v2-input" value={phone} onChange={(event) => setPhone(event.target.value)} /></label>
            <label className="ui-v2-field ui-v2-col-6"><span className="ui-v2-field__label">Payment terms</span><div className="ui-v2-phase2-party-days"><input className="ui-v2-input" inputMode="numeric" value={paymentTermsDays} onChange={(event) => setPaymentTermsDays(event.target.value)} /><span>days</span></div></label>
            {roles[0] === "Customer"
              ? <label className="ui-v2-field ui-v2-col-6"><span className="ui-v2-field__label">Customer account reference</span><input className="ui-v2-input" value={customerReference} onChange={(event) => setCustomerReference(event.target.value)} placeholder="Optional" /></label>
              : <label className="ui-v2-field ui-v2-col-6"><span className="ui-v2-field__label">Supplier account reference</span><input className="ui-v2-input" value={supplierReference} onChange={(event) => setSupplierReference(event.target.value)} placeholder="Optional" /></label>}
          </div>
        </section>

        <section className="ui-v2-section">
          <div className="ui-v2-section__header"><div className="ui-v2-section__copy"><h2 className="ui-v2-title-sm">Registered address</h2><p className="ui-v2-caption">Keep structured Saudi address fields available for Phase 2 buyer/seller document requirements.</p></div></div>
          <div className="ui-v2-form-grid">
            <label className="ui-v2-field ui-v2-col-8"><span className="ui-v2-field__label">Street / address</span><input className="ui-v2-input" value={address} onChange={(event) => setAddress(event.target.value)} /></label>
            <label className="ui-v2-field ui-v2-col-4"><span className="ui-v2-field__label">District</span><input className="ui-v2-input" value={district} onChange={(event) => setDistrict(event.target.value)} /></label>
            <label className="ui-v2-field ui-v2-col-4"><span className="ui-v2-field__label">City</span><input className="ui-v2-input" value={city} onChange={(event) => setCity(event.target.value)} /></label>
            <label className="ui-v2-field ui-v2-col-2"><span className="ui-v2-field__label">Building no.</span><input className="ui-v2-input" value={buildingNumber} onChange={(event) => setBuildingNumber(event.target.value)} /></label>
            <label className="ui-v2-field ui-v2-col-2"><span className="ui-v2-field__label">Postal code</span><input className="ui-v2-input" value={postalCode} onChange={(event) => setPostalCode(event.target.value)} /></label>
            <label className="ui-v2-field ui-v2-col-2"><span className="ui-v2-field__label">Additional no.</span><input className="ui-v2-input" value={additionalNumber} onChange={(event) => setAdditionalNumber(event.target.value)} /></label>
            <label className="ui-v2-field ui-v2-col-2"><span className="ui-v2-field__label">Country code</span><input className="ui-v2-input" value={countryCode} onChange={(event) => setCountryCode(event.target.value.toUpperCase())} maxLength={2} /></label>
            <label className="ui-v2-field ui-v2-col-4"><span className="ui-v2-field__label">Country</span><input className="ui-v2-input" value={country} onChange={(event) => setCountry(event.target.value)} /></label>
            <label className="ui-v2-field ui-v2-col-12"><span className="ui-v2-field__label">Internal notes</span><textarea className="ui-v2-textarea" value={notes} onChange={(event) => setNotes(event.target.value)} placeholder="Internal master-data note" /></label>
          </div>
        </section>

        {error ? <div className="ui-v2-phase2-payment-error" role="alert">{error}</div> : null}
        <div className="ui-v2-phase2-party-master-actions">
          <div>{editing && existing?.active && onArchive ? <PrototypeButton variant="quiet" onClick={archive}><Archive size={14} /> Archive party</PrototypeButton> : editing && existing && !existing.active ? <PrototypeButton variant="quiet" onClick={reactivate}><RotateCcw size={14} /> Reactivate party</PrototypeButton> : null}</div>
          <div><PrototypeButton onClick={onBack}>Cancel</PrototypeButton><PrototypeButton variant="primary" onClick={submit} disabled={roles.length !== 1 || Boolean(blockingConflict)}><Save size={14} /> {editing ? "Save changes" : "Create party"}</PrototypeButton></div>
        </div>
      </div>
    </>
  );
}
