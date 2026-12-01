import { ArrowLeft, LoaderCircle, Save } from "lucide-react";
import { useMemo, useState, type FormEvent } from "react";

import type { BusinessAccountPayload } from "../../features/documents/types";
import ManagementFormSection from "../components/ManagementFormSection";
import PrototypeButton from "../components/PrototypeButton";
import PrototypeField from "../components/PrototypeField";
import { PrototypeBackendErrorBanner } from "../components/PrototypeServerState";
import PrototypeStatus from "../components/PrototypeStatus";
import type { BusinessSummary } from "../../app/workspaceScope";

type Props = {
  mode: "create" | "edit";
  business?: BusinessSummary;
  onBack: () => void;
  onSubmit?: (payload: BusinessAccountPayload) => void;
  submitting?: boolean;
  mutationError?: unknown;
};

type DocumentDefaults = {
  language: string;
  paymentTermsDays: string;
  vatRate: string;
  note: string;
};

function record(value: unknown): Record<string, unknown> {
  return value && typeof value === "object" && !Array.isArray(value) ? value as Record<string, unknown> : {};
}

function text(value: unknown, fallback = ""): string {
  return typeof value === "string" ? value : fallback;
}

function initialCountryCode(business?: BusinessSummary): string {
  const metadata = record(business?.metadata);
  const code = text(metadata.country_code).toLowerCase();
  if (code === "ae" || code === "sa") return code;
  return business?.country?.toLowerCase().includes("emirates") ? "ae" : "sa";
}

export default function BusinessFormPrototype({ mode, business, onBack, onSubmit, submitting = false, mutationError }: Props) {
  const editing = mode === "edit";
  const metadata = useMemo(() => record(business?.metadata), [business?.metadata]);
  const existingDocumentDefaults = useMemo(() => record(metadata.document_defaults), [metadata]);

  const [legalName, setLegalName] = useState(editing ? business?.legalName || business?.name || "" : "");
  const [displayName, setDisplayName] = useState(editing ? business?.name || "" : "");
  const [legalNameAr, setLegalNameAr] = useState(text(metadata.legal_name_ar) || text(metadata.display_name_ar));
  const [commercialRegistration, setCommercialRegistration] = useState(editing && business?.crNumber !== "—" ? business?.crNumber || "" : "");
  const [legalEntityType, setLegalEntityType] = useState(text(metadata.legal_entity_type, "company"));
  const [vatNumber, setVatNumber] = useState(editing && business?.vatNumber !== "—" ? business?.vatNumber || "" : "");
  const [country, setCountry] = useState(initialCountryCode(business));
  const [currency, setCurrency] = useState((editing ? business?.currency : "SAR")?.toLowerCase() || "sar");
  const [city, setCity] = useState(text(metadata.city));
  const [postalCode, setPostalCode] = useState(text(metadata.postal_code));
  const [buildingNumber, setBuildingNumber] = useState(text(metadata.building_number));
  const [registeredAddress, setRegisteredAddress] = useState(text(metadata.registered_address));
  const [documentDefaults, setDocumentDefaults] = useState<DocumentDefaults>({
    language: text(existingDocumentDefaults.language, "bilingual"),
    paymentTermsDays: text(existingDocumentDefaults.payment_terms_days, "30"),
    vatRate: text(existingDocumentDefaults.vat_rate, "15"),
    note: text(existingDocumentDefaults.note),
  });
  const [legalNameError, setLegalNameError] = useState<string>();

  const handleSubmit = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const normalizedLegalName = legalName.trim();
    if (!normalizedLegalName) {
      setLegalNameError("Legal name is required.");
      return;
    }
    setLegalNameError(undefined);

    const normalizedCountry = country === "ae" ? "United Arab Emirates" : "Saudi Arabia";
    const nextMetadata: Record<string, unknown> = {
      ...metadata,
      legal_name_ar: legalNameAr.trim(),
      // Keep the legacy renderer alias synchronized with the one canonical
      // Arabic name exposed by the production form.
      display_name_ar: legalNameAr.trim(),
      legal_entity_type: legalEntityType,
      country: normalizedCountry,
      country_code: country,
      city: city.trim(),
      postal_code: postalCode.trim(),
      building_number: buildingNumber.trim(),
      registered_address: registeredAddress.trim(),
      document_defaults: {
        ...existingDocumentDefaults,
        language: documentDefaults.language,
        payment_terms_days: documentDefaults.paymentTermsDays,
        vat_rate: documentDefaults.vatRate,
        note: documentDefaults.note.trim(),
      },
    };

    onSubmit?.({
      name: displayName.trim() || normalizedLegalName,
      legal_name: normalizedLegalName,
      vat_number: vatNumber.trim(),
      commercial_registration_number: commercialRegistration.trim(),
      default_currency: currency.toUpperCase(),
      timezone: business?.timezone || (country === "ae" ? "Asia/Dubai" : "Asia/Riyadh"),
      is_active: editing ? business?.isActive !== false : true,
      metadata: nextMetadata,
    });
  };

  return (
    <>
      <div className="ui-v2-management-form-header">
        <button className="ui-v2-back-link" type="button" onClick={onBack}><ArrowLeft size={14} /> Businesses</button>
        <div className="ui-v2-page-header ui-v2-management-form-title">
          <div className="ui-v2-page-header__copy"><span className="ui-v2-eyebrow">Business</span><h1 className="ui-v2-title-lg">{editing ? business?.legalName || business?.name || "Business" : "Add business"}</h1><p className="ui-v2-body">{editing ? "Legal identity, tax registration and business defaults for the selected business." : "Create a separate business with its own Documents, Payroll, Inventory and administration context."}</p></div>
          <div className="ui-v2-page-header__actions">{editing ? <PrototypeStatus tone={business?.isActive === false ? "neutral" : "success"}>{business?.isActive === false ? "Inactive business" : "Active workspace"}</PrototypeStatus> : <PrototypeStatus tone="neutral">New workspace</PrototypeStatus>}</div>
        </div>
      </div>

      {mutationError ? <PrototypeBackendErrorBanner error={mutationError} /> : null}

      <form className="ui-v2-management-form" onSubmit={handleSubmit}>
        <ManagementFormSection title="Legal identity" description="Business information used on generated documents and compliance records.">
          <div className="ui-v2-form-grid">
            <PrototypeField className="ui-v2-col-8" label="Legal name" value={legalName} onChange={(event) => setLegalName(event.target.value)} error={legalNameError} required />
            <PrototypeField className="ui-v2-col-4" label="Display name" value={displayName} onChange={(event) => setDisplayName(event.target.value)} />
            <PrototypeField className="ui-v2-col-12" label="Arabic legal name" value={legalNameAr} onChange={(event) => setLegalNameAr(event.target.value)} dir="rtl" lang="ar" help="Used consistently on bilingual VAT invoices and other Arabic document output." />
            <PrototypeField className="ui-v2-col-6" label="Commercial registration" value={commercialRegistration} onChange={(event) => setCommercialRegistration(event.target.value)} />
            <PrototypeField className="ui-v2-col-6" label="Legal entity type" kind="select" value={legalEntityType} onChange={(event) => setLegalEntityType(event.target.value)} options={[{ label: "Company", value: "company" }, { label: "Establishment", value: "establishment" }, { label: "Other", value: "other" }]} />
          </div>
        </ManagementFormSection>

        <ManagementFormSection title="Tax & locale" description="Tax registration and defaults shared by operational areas.">
          <div className="ui-v2-form-grid">
            <PrototypeField className="ui-v2-col-6" label="VAT number" value={vatNumber} onChange={(event) => setVatNumber(event.target.value)} />
            <PrototypeField className="ui-v2-col-3" label="Country" kind="select" value={country} onChange={(event) => setCountry(event.target.value)} options={[{ label: "Saudi Arabia", value: "sa" }, { label: "United Arab Emirates", value: "ae" }]} />
            <PrototypeField className="ui-v2-col-3" label="Base currency" kind="select" value={currency} onChange={(event) => setCurrency(event.target.value)} options={[{ label: "SAR — Saudi Riyal", value: "sar" }, { label: "USD — US Dollar", value: "usd" }]} />
            <PrototypeField className="ui-v2-col-4" label="City" value={city} onChange={(event) => setCity(event.target.value)} />
            <PrototypeField className="ui-v2-col-4" label="Postal code" value={postalCode} onChange={(event) => setPostalCode(event.target.value)} />
            <PrototypeField className="ui-v2-col-4" label="Building number" value={buildingNumber} onChange={(event) => setBuildingNumber(event.target.value)} />
            <PrototypeField className="ui-v2-col-12" label="Registered address" value={registeredAddress} onChange={(event) => setRegisteredAddress(event.target.value)} />
          </div>
        </ManagementFormSection>

        <ManagementFormSection title="Document defaults" description="Starting preferences for documents; individual builders can override them.">
          <div className="ui-v2-form-grid">
            <PrototypeField className="ui-v2-col-4" label="Default language" kind="select" value={documentDefaults.language} onChange={(event) => setDocumentDefaults((current) => ({ ...current, language: event.target.value }))} options={[{ label: "English & Arabic", value: "bilingual" }, { label: "English", value: "en" }, { label: "Arabic", value: "ar" }]} />
            <PrototypeField className="ui-v2-col-4" label="Default payment terms" kind="select" value={documentDefaults.paymentTermsDays} onChange={(event) => setDocumentDefaults((current) => ({ ...current, paymentTermsDays: event.target.value }))} options={[{ label: "Due on receipt", value: "0" }, { label: "Net 15", value: "15" }, { label: "Net 30", value: "30" }, { label: "Net 60", value: "60" }]} />
            <PrototypeField className="ui-v2-col-4" label="Default VAT rate" kind="select" value={documentDefaults.vatRate} onChange={(event) => setDocumentDefaults((current) => ({ ...current, vatRate: event.target.value }))} options={[{ label: "15%", value: "15" }, { label: "0%", value: "0" }]} />
            <PrototypeField className="ui-v2-col-12" label="Default document note" kind="textarea" value={documentDefaults.note} onChange={(event) => setDocumentDefaults((current) => ({ ...current, note: event.target.value }))} />
          </div>
        </ManagementFormSection>

        <div className="ui-v2-management-form-actions"><div /><div className="ui-v2-management-form-actions__primary"><PrototypeButton type="button" onClick={onBack} disabled={submitting}>Cancel</PrototypeButton><PrototypeButton variant="primary" type="submit" disabled={submitting || (editing && business?.canManage === false)}>{submitting ? <LoaderCircle size={14} className="is-spinning" /> : <Save size={14} />} {submitting ? "Saving…" : editing ? "Save business" : "Create business"}</PrototypeButton></div></div>
      </form>
    </>
  );
}
