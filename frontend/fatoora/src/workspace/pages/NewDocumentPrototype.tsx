import { ArrowLeft, ArrowRight, FileInput, FileText, LoaderCircle, Search, ShieldCheck } from "lucide-react";
import { useMemo, useState } from "react";

import { useGeneralDocumentDefinitions } from "../../features/documents/server";
import { useBackendRuntime } from "../../app/backend/runtime.helpers";
import PrototypeButton from "../components/PrototypeButton";
import { PrototypeBackendErrorBanner } from "../components/PrototypeServerState";
import { prototypeDocumentTypes, type PrototypeDocumentEnvironment, type PrototypeDocumentType } from "../fixtures/documents";

type Props = {
  environment: PrototypeDocumentEnvironment;
  onBack: () => void;
  onSelectDocument?: (documentTypeId: string) => void;
};

const categories = ["Sales", "Adjustments"] as const;
const PHASE1_DEFINITION_BY_UI_ID: Record<string, string> = {
  "vat-invoice": "vat_invoice",
  "credit-note": "credit_note",
  "debit-note": "debit_note",
};

export default function NewDocumentPrototype({ environment, onBack, onSelectDocument }: Props) {
  const runtime = useBackendRuntime();
  const [search, setSearch] = useState("");
  const definitions = useGeneralDocumentDefinitions();
  const term = search.trim().toLowerCase();
  const isZatca = environment === "zatca";
  const productionMode = runtime.mode === "server";

  const availableTypes = useMemo<PrototypeDocumentType[]>(() => {
    const fixtures = prototypeDocumentTypes.filter((item) => item.environments.includes(environment) && (isZatca || Object.hasOwn(PHASE1_DEFINITION_BY_UI_ID, item.id)));
    if (isZatca || !productionMode) return fixtures;
    if (!definitions.data) return [];
    const byCode = new Map(definitions.data.map((definition) => [definition.code, definition]));
    return fixtures.flatMap((item) => {
      const code = PHASE1_DEFINITION_BY_UI_ID[item.id];
      const definition = code ? byCode.get(code) : undefined;
      if (!definition || definition.is_enabled === false) return [];
      return [{
        ...item,
        label: definition.name || item.label,
        description: definition.description?.trim() || item.description,
      }];
    });
  }, [definitions.data, environment, isZatca, productionMode]);

  const groups = useMemo(() => categories.map((category) => ({
    category,
    items: availableTypes.filter((item) => item.category === category && (!term || `${item.label} ${item.description}`.toLowerCase().includes(term))),
  })).filter((group) => group.items.length > 0), [availableTypes, term]);

  const hasAuthoritativeBusiness = Boolean(runtime.businessId && /^[0-9a-f]{8}-[0-9a-f]{4}-[1-5][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/i.test(runtime.businessId));
  const loadingDefinitions = productionMode && !isZatca && (!hasAuthoritativeBusiness || definitions.isPending);

  return (
    <>
      <div className="ui-v2-page-header ui-v2-doc-page-header ui-v2-new-doc-header">
        <div className="ui-v2-page-header__copy">
          <button type="button" className="ui-v2-back-link" onClick={onBack}><ArrowLeft size={14} /> {isZatca ? "Phase 2 invoices" : "Documents"}</button>
          <span className="ui-v2-eyebrow">{isZatca ? "ZATCA Phase 2" : "ZATCA Phase 1"}</span>
          <h1 className="ui-v2-title-lg">{isZatca ? "New Phase 2 document" : "New Phase 1 document"}</h1>
          <p className="ui-v2-body">{isZatca ? "Choose the correct ZATCA lane. Standard invoices are cleared before issue; Simplified invoices are issued from an onboarded EGS and enter reporting. Credit and debit notes start from an issued invoice." : "Choose a document type."}</p>
        </div>
      </div>

      <div className="ui-v2-page-stack ui-v2-new-document-page">
        {productionMode && !isZatca && definitions.error ? <PrototypeBackendErrorBanner error={definitions.error} onRetry={() => { void definitions.refetch(); }} /> : null}
        <div className="ui-v2-document-picker-search"><Search size={17} /><input aria-label={isZatca ? "Search Phase 2 document types" : "Search document types"} value={search} onChange={(event) => setSearch(event.target.value)} placeholder={isZatca ? "Search Phase 2 document types" : "Search document types"} autoFocus /><kbd>⌘ K</kbd></div>

        <div className="ui-v2-document-groups" aria-busy={loadingDefinitions || undefined}>
          {loadingDefinitions ? <div className="ui-v2-empty ui-v2-document-picker-empty"><LoaderCircle size={20} className="is-spinning" /><strong>Loading document types</strong><p>Reading enabled definitions from the authoritative Documents backend.</p></div> : null}
          {!loadingDefinitions && groups.map((group) => (
            <section className="ui-v2-document-group" key={group.category}>
              <h2>{group.category}</h2>
              <div className="ui-v2-document-list">
                {group.items.map((item) => (
                  <button type="button" className="ui-v2-document-option" key={item.id} onClick={() => onSelectDocument?.(item.id)}>
                    <span className="ui-v2-document-option__icon">{isZatca || ["zatca-b2b", "zatca-b2c", "zatca-prepayment-b2b", "zatca-prepayment-b2c"].includes(item.id) ? <ShieldCheck size={17} /> : item.id === "universal" ? <FileInput size={17} /> : <FileText size={17} />}</span>
                    <span className="ui-v2-document-option__copy"><strong>{item.label}</strong><small>{item.description}</small></span>
                    {item.badge ? <span className="ui-v2-document-option__badge">{item.badge}</span> : null}
                    <ArrowRight className="ui-v2-document-option__arrow" size={15} />
                  </button>
                ))}
              </div>
            </section>
          ))}
          {!loadingDefinitions && groups.length === 0 && !definitions.error ? <div className="ui-v2-empty ui-v2-document-picker-empty"><Search size={20} /><strong>No document types found</strong><p>{productionMode && !isZatca ? "No enabled Phase 1 document type matches this search." : "Try another document name or clear the search."}</p><PrototypeButton size="sm" onClick={() => setSearch("")}>Clear search</PrototypeButton></div> : null}
        </div>
      </div>
    </>
  );
}
