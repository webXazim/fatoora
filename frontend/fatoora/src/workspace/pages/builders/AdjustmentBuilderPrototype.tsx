import { saudiDateInput } from "../../../features/zatca/invoiceTime";
import { Link2, LockKeyhole } from "lucide-react";
import { useEffect, useMemo, useState } from "react";

import { BuilderAddDetails } from "../../components/BuilderAdaptiveControls";
import { useBuilderOptionalDetails } from "../../components/BuilderAdaptiveControls.helpers";
import { BuilderRichTextPair } from "../../components/BuilderProgressiveDisclosure";
import { AttachmentsPanel, OutputPreferences, PartySelector, ReadinessStrip } from "../../components/BuilderShared";
import { customerOptions, sellerOptions } from "../../components/BuilderShared.helpers";
import { getLocalDateInputValue } from "../../components/BuilderSmartDefaults";
import PreservedInvoiceItemTable, { type InvoiceTableSettings, type Phase2InvoiceTaxState, type PreservedInvoiceAdjustmentSeed, type PreservedInvoiceItemSeed, type PreservedInvoiceItemTotals } from "../../components/PreservedInvoiceItemTable";
import PrototypeField from "../../components/PrototypeField";
import PrototypeStatus from "../../components/PrototypeStatus";
import StructuredBuilderSection from "../../components/StructuredBuilderSection";
import StructuredDocumentBuilderShell from "../../components/StructuredDocumentBuilderShell";
import Phase2AdjustmentEvidencePanel from "../../features/phase2/components/Phase2AdjustmentEvidencePanel";
import { getPhase2AdjustmentEvidencePolicy, getPhase2AdjustmentReasonOptions, normalizePhase2AdjustmentReasonCode, phase2EvidencePolicyMet } from "../../features/phase2/phase2AdjustmentEvidence";
import type { Phase2AdjustmentEvidencePolicyLevel, Phase2AdjustmentEvidenceRecord, Phase2EInvoice } from "../../features/phase2/types";
import type { PrototypeDocumentEnvironment } from "../../fixtures/documents";
import { buildGeneralBuilderUiState, generateAndDownloadGeneralDocument, generateAndPreviewGeneralDocument, openGeneralDocumentPreviewWindow, scheduleGeneralBuilderHydration, useBuilderOutputPreferences, useGeneralDocumentDraft } from "../../../features/documents/server";

export type AdjustmentVariant = "credit-note" | "debit-note";

export type Phase2AdjustmentSubmitPayload = {
  existingNoteId?: string;
  variant: AdjustmentVariant;
  sourceInvoiceId: string;
  sourceInvoiceIds: string[];
  issueDate: string;
  taxable: number;
  vat: number;
  total: number;
  reasonCode: string;
  reasonReference: string;
  taxState: Phase2InvoiceTaxState;
  adjustmentInputs: PreservedInvoiceAdjustmentSeed[];
  tableSettings?: InvoiceTableSettings;
  evidencePolicy: Phase2AdjustmentEvidencePolicyLevel;
  adjustmentEvidence: Phase2AdjustmentEvidenceRecord[];
};

type Props = {
  variant: AdjustmentVariant;
  environment: PrototypeDocumentEnvironment;
  onBack: () => void;
  onIssued?: (id: string) => void;
  phase2SourceInvoice?: Phase2EInvoice;
  existingPhase2Note?: Phase2EInvoice;
  phase2Invoices?: Phase2EInvoice[];
  onPhase2DraftSave?: (payload: Phase2AdjustmentSubmitPayload) => string | void;
  onPhase2Submit?: (payload: Phase2AdjustmentSubmitPayload) => void;
  phase2PrimaryAllowed?: boolean;
  phase2PrimaryRequirement?: string;
};

const configs = {
  "credit-note": {
    title: "Credit Note",
    newLabel: "New credit note",
  },
  "debit-note": {
    title: "Debit Note",
    newLabel: "New debit note",
  },
} as const;

const initialRows: PreservedInvoiceItemSeed[] = [
  { description: "", quantity: 1, unitPrice: 0, discount: 0, vatRate: 15 },
];

function formatSourceAmount(value: number) {
  return `SAR ${value.toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
}

function phase2DateInput(value?: string) {
  if (!value) return getLocalDateInputValue();
  if (/^\d{4}-\d{2}-\d{2}$/.test(value)) return value;
  const parsed = new Date(value);
  if (Number.isNaN(parsed.getTime())) return getLocalDateInputValue();
  const year = parsed.getFullYear();
  const month = String(parsed.getMonth() + 1).padStart(2, "0");
  const day = String(parsed.getDate()).padStart(2, "0");
  return `${year}-${month}-${day}`;
}

export default function AdjustmentBuilderPrototype({
  variant,
  environment,
  onBack,
  onIssued,
  phase2SourceInvoice,
  existingPhase2Note,
  phase2Invoices = [],
  onPhase2DraftSave,
  onPhase2Submit,
  phase2PrimaryAllowed = true,
  phase2PrimaryRequirement,
}: Props) {
  const config = configs[variant];
  const generalServerDraft = useGeneralDocumentDraft(variant.replace("-", "_"));
  const isZatca = environment === "zatca";
  const outputPreferences = useBuilderOutputPreferences(generalServerDraft.document, variant.replace("-", "_"), !isZatca && generalServerDraft.productionMode);
  const source = isZatca ? phase2SourceInvoice : undefined;
  const [number, setNumber] = useState("");
  const [issueDate, setIssueDate] = useState(() => phase2DateInput(existingPhase2Note?.issueDate) || saudiDateInput());
  const [originalInvoice, setOriginalInvoice] = useState(() => source?.id ?? existingPhase2Note?.relatedInvoiceId ?? "");
  const [currency, setCurrency] = useState(existingPhase2Note?.currency ?? source?.currency ?? "SAR");
  const [reasonCode, setReasonCode] = useState(() => normalizePhase2AdjustmentReasonCode(existingPhase2Note?.adjustmentReasonCode, variant));
  const [reasonReference, setReasonReference] = useState(existingPhase2Note?.adjustmentReasonReference ?? "");
  const [sellerPartyId, setSellerPartyId] = useState("");
  const [customer, setCustomer] = useState(() => source ? "source-customer" : "");
  const [additionalSourceIds, setAdditionalSourceIds] = useState<string[]>(() => (existingPhase2Note?.billingReferences ?? []).map((item) => item.invoiceId).filter((id) => id !== source?.id));
  const [layout, setLayout] = useState("standard");
  const [feedback, setFeedback] = useState("");
  const [feedbackTone, setFeedbackTone] = useState<"success" | "warning">("success");
  const [totals, setTotals] = useState<PreservedInvoiceItemTotals>({ subtotal: 0, vat: 0, adjustments: 0, total: 0 });
  const [taxState, setTaxState] = useState<Phase2InvoiceTaxState>({ valid: true, issues: [], requiresNamedBuyer: false, requiresNationalBuyerId: false, lineSnapshot: [], adjustmentSnapshot: [], breakdown: [] });
  const [generalRows, setGeneralRows] = useState<PreservedInvoiceItemSeed[]>(initialRows);
  const [tableSettings, setTableSettings] = useState<InvoiceTableSettings>(() => existingPhase2Note?.tableSettings ?? { quantityLabel: "Qty", priceLabel: "Rate" });
  const [generalTerms, setGeneralTerms] = useState("");
  const [generalNotes, setGeneralNotes] = useState("");
  const [hydratedGeneralDocumentId, setHydratedGeneralDocumentId] = useState("");
  const [adjustmentInputs, setAdjustmentInputs] = useState<PreservedInvoiceAdjustmentSeed[]>(() => (existingPhase2Note?.draftAdjustmentInputs ?? []).map((item) => ({ ...item })));
  const [adjustmentEvidence, setAdjustmentEvidence] = useState<Phase2AdjustmentEvidenceRecord[]>(() => (existingPhase2Note?.adjustmentEvidence ?? []).map((record) => ({ ...record, sourceInvoiceIds: record.sourceInvoiceIds ? [...record.sourceInvoiceIds] : undefined })));
  const optional = useBuilderOptionalDetails();
  useEffect(() => {
    if (isZatca) return;
    const document = generalServerDraft.hydrationDocument;
    if (!generalServerDraft.productionMode || !document || document.id === hydratedGeneralDocumentId) return;
    const payload = document.input_payload ?? {};
    setNumber(document.document_number ?? ""); setIssueDate(document.issue_date ?? saudiDateInput()); setCurrency(document.currency ?? "SAR"); setCustomer(document.buyer_party ?? ""); setSellerPartyId(document.seller_party ?? "");
    setOriginalInvoice(typeof payload.original_invoice === "string" ? payload.original_invoice : typeof payload.reference_invoice_number === "string" ? payload.reference_invoice_number : "");
    setReasonCode(typeof payload.reason_code === "string" ? payload.reason_code : ""); setReasonReference(typeof payload.reason_reference === "string" ? payload.reason_reference : "");
    setGeneralTerms(typeof payload.terms === "string" ? payload.terms : ""); setGeneralNotes(typeof payload.notes === "string" ? payload.notes : "");
    if (Array.isArray(payload.adjustments)) setAdjustmentInputs(payload.adjustments as PreservedInvoiceAdjustmentSeed[]);
    if (Array.isArray(payload.line_items) && payload.line_items.length) setGeneralRows(payload.line_items as PreservedInvoiceItemSeed[]);
    const savedTableSettings = payload.table_settings && typeof payload.table_settings === "object" ? payload.table_settings as Record<string, unknown> : undefined;
    const firstSavedRow = Array.isArray(payload.line_items) ? payload.line_items[0] as Record<string, unknown> | undefined : undefined;
    setTableSettings({
      quantityLabel: typeof savedTableSettings?.quantity_label === "string" ? savedTableSettings.quantity_label : typeof firstSavedRow?.unit_type === "string" ? firstSavedRow.unit_type : "Qty",
      priceLabel: typeof savedTableSettings?.price_label === "string" ? savedTableSettings.price_label : "Rate",
    });
    scheduleGeneralBuilderHydration(document);
    setHydratedGeneralDocumentId(document.id);
  }, [generalServerDraft.document, generalServerDraft.productionMode, hydratedGeneralDocumentId, isZatca]);

  const draftRows = useMemo<PreservedInvoiceItemSeed[]>(() => {
    if (!existingPhase2Note?.lineSnapshot?.length) return initialRows;
    return existingPhase2Note.lineSnapshot.map((line) => ({
      description: line.description, quantity: line.quantity, unitPrice: line.unitPrice, discount: line.discount, vatRate: line.rate,
      taxCategory: line.category, taxExemptionReasonCode: line.reasonCode, taxExemptionReason: line.reasonText,
    }));
  }, [existingPhase2Note]);

  const additionalSourceCandidates = useMemo(() => {
    if (!isZatca || !source) return [];
    return phase2Invoices.filter((item) => item.id !== source.id
      && ["VAT Invoice", "Prepayment Tax Invoice"].includes(item.type)
      && item.documentStatus === "Issued"
      && item.profile === source.profile
      && item.submissionAction === source.submissionAction
      && (item.currency ?? "SAR") === (source.currency ?? "SAR")
      && (item.partyId ? item.partyId === source.partyId : item.party === source.party)
      && (item.submissionAction === "Reporting" || item.complianceStatus === "Cleared"));
  }, [isZatca, phase2Invoices, source]);
  const selectedSources = useMemo(() => [source, ...additionalSourceCandidates.filter((item) => additionalSourceIds.includes(item.id))].filter((item): item is Phase2EInvoice => Boolean(item)), [additionalSourceCandidates, additionalSourceIds, source]);

  const sourceEligible = Boolean(
    source
    && ["VAT Invoice", "Prepayment Tax Invoice"].includes(source.type)
    && source.documentStatus === "Issued"
    && (source.submissionAction === "Reporting" || source.complianceStatus === "Cleared"),
  );
  const remainingCredit = useMemo(() => selectedSources.reduce((sum, selected) => {
    const credited = phase2Invoices
      .filter((item) => item.type === "Credit Note" && ["Finalized", "Issued"].includes(item.documentStatus)
        && (item.relatedInvoiceId === selected.id || item.billingReferences?.some((reference) => reference.invoiceId === selected.id)))
      .reduce((creditSum, item) => creditSum + item.total, 0);
    return sum + Math.max(0, selected.total - credited);
  }, 0), [phase2Invoices, selectedSources]);
  const amountWithinSource = variant !== "credit-note" || !source || totals.total <= remainingCredit + 0.005;
  const originalReady = isZatca ? sourceEligible : Boolean(originalInvoice.trim());
  const customerReady = isZatca ? sourceEligible : Boolean(customer);
  const reasonDetailReady = !isZatca || Boolean(reasonReference.trim());
  const taxReady = !isZatca || taxState.valid;
  const evidencePolicy = getPhase2AdjustmentEvidencePolicy(reasonCode);
  const evidenceReady = !isZatca || phase2EvidencePolicyMet(reasonCode, adjustmentEvidence);
  const sourceIssueDate = phase2DateInput(source?.issueDate);
  const today = getLocalDateInputValue();
  const issueDateReady = Boolean(issueDate) && (!isZatca || (issueDate >= sourceIssueDate && issueDate <= today));
  const contentReady = Boolean(issueDateReady && originalReady && reasonCode && reasonDetailReady && customerReady && totals.total > 0 && amountWithinSource && taxReady && evidenceReady);
  const readinessChecks = [issueDateReady, originalReady, Boolean(reasonCode), reasonDetailReady, customerReady, totals.total > 0, amountWithinSource, taxReady, evidenceReady].filter(Boolean).length;
  const readinessTotal = 9;
  const laneAction = source?.submissionAction ?? "Clearance";
  const primaryLabel = !isZatca ? "Issue & download PDF" : source?.submissionAction === "Reporting" ? "Issue & queue reporting" : source?.submissionAction === "Clearance" ? "Finalize for clearance" : "Review";
  const readinessLabel = source?.submissionAction === "Reporting" ? "Ready to issue" : "Ready for clearance";
  const sourceCustomerOptions = source
    ? [{ value: "source-customer", name: source.party, meta: `Inherited from ${source.id}` }]
    : generalServerDraft.productionMode ? generalServerDraft.customerOptions : customerOptions;

  function runAction(message: string, requireReady = false) {
    if (requireReady && !contentReady) {
      setFeedbackTone("warning");
      if (isZatca && !sourceEligible) setFeedback("Create Phase 2 credit or debit notes from an eligible issued invoice.");
      else if (!amountWithinSource) setFeedback(`Credit amount cannot exceed the remaining ${formatSourceAmount(remainingCredit)} available on the original invoice.`);
      else if (!evidenceReady) setFeedback("Add the supporting evidence required by your company policy before finalizing this note.");
      else setFeedback("Complete the required note details and adjustment items before continuing.");
      return false;
    }
    setFeedbackTone("success");
    setFeedback(message);
    return true;
  }

  function buildPhase2Payload(): Phase2AdjustmentSubmitPayload | undefined {
    if (!source) return undefined;
    return {
      existingNoteId: existingPhase2Note?.id, variant, sourceInvoiceId: source.id, sourceInvoiceIds: selectedSources.map((item) => item.id), issueDate,
      taxable: Number((totals.subtotal + totals.adjustments).toFixed(2)), vat: totals.vat, total: totals.total,
      reasonCode, reasonReference: reasonReference.trim(), taxState, adjustmentInputs: adjustmentInputs.map((item) => ({ ...item })), tableSettings: { ...tableSettings },
      evidencePolicy: evidencePolicy.policy, adjustmentEvidence: adjustmentEvidence.map((record) => ({ ...record, sourceInvoiceIds: record.sourceInvoiceIds ? [...record.sourceInvoiceIds] : undefined })),
    };
  }

  async function saveDraft(automatic = false) {
    if (!isZatca) {
      if (!generalServerDraft.productionMode) { runAction("Draft saved."); return; }
      try {
        const saved = await generalServerDraft.save({
          documentNumber: number, title: config.title, issueDate, currency, buyerPartyId: customer || null, sellerPartyId: sellerPartyId || null,
          payload: { line_items: generalRows, adjustments: adjustmentInputs, table_settings: { quantity_label: tableSettings.quantityLabel, price_label: tableSettings.priceLabel }, original_invoice: originalInvoice.trim(), reason_code: reasonCode, reason_reference: reasonReference.trim(), terms: generalTerms, notes: generalNotes, totals, document_kind: variant.replace("-", "_") },
          uiState: buildGeneralBuilderUiState(outputPreferences.legacyUiState, generalServerDraft.document),
          outputPreference: outputPreferences.toApiInput(),
        });
        setNumber((current) => current === number ? saved.document_number ?? number : current); setFeedbackTone("success"); setFeedback(automatic ? "" : "Draft saved to the server.");
        generalServerDraft.acceptServerDocument(saved);
        return saved;
      } catch (error) { setFeedbackTone("warning"); setFeedback(error instanceof Error ? error.message : "Draft could not be saved."); return null; }
    }
    const payload = buildPhase2Payload();
    if (!payload) { setFeedbackTone("warning"); setFeedback("Open an eligible source invoice before saving this Phase 2 note draft."); return; }
    const savedId = onPhase2DraftSave?.(payload);
    setFeedbackTone("success");
    setFeedback(savedId ? `Draft ${savedId} saved.` : "Draft saved.");
    return null;
  }

  async function previewGeneralPdf() {
    let previewWindow: Window | null = null;
    try {
      previewWindow = openGeneralDocumentPreviewWindow();
      const saved = await saveDraft();
      if (!saved) { previewWindow.close(); return; }
      const refreshed = await generateAndPreviewGeneralDocument(saved, "pdf", previewWindow);
      generalServerDraft.acceptServerDocument(refreshed);
      setFeedbackTone("success");
      setFeedback("Server PDF preview opened.");
    } catch (error) {
      previewWindow?.close();
      setFeedbackTone("warning");
      setFeedback(error instanceof Error ? error.message : "PDF preview could not be generated.");
    }
  }

  async function downloadGeneralPdf() {
    const saved = await saveDraft();
    if (!saved) return;
    try {
      const refreshed = await generateAndDownloadGeneralDocument(saved, "pdf");
      generalServerDraft.acceptServerDocument(refreshed);
      onIssued?.(refreshed.id);
      setFeedbackTone("success");
      setFeedback(`${config.title} PDF downloaded.`);
    } catch (error) {
      setFeedbackTone("warning");
      setFeedback(error instanceof Error ? error.message : "PDF generation or download failed.");
    }
  }

  function handlePrimary() {
    if (!isZatca) {
      return downloadGeneralPdf();
    }
    if (!runAction(`${config.title} ready for ${laneAction.toLowerCase()}.`, true) || !source) return;
    const payload = buildPhase2Payload();
    if (payload) onPhase2Submit?.(payload);
  }

  return (
    <StructuredDocumentBuilderShell
      title={config.title}
      number={isZatca ? existingPhase2Note?.id ?? config.newLabel : number || config.newLabel}
      context={isZatca ? source ? `${source.profile} · ${source.submissionAction} · Phase 2` : "Phase 2 · Source invoice required" : `Tax adjustment · ${currency}`}
      status={isZatca ? "Draft" : "Editable"}
      feedback={feedback}
      feedbackTone={feedbackTone}
      onFeedbackDismiss={() => setFeedback("")}
      onBack={onBack}
      actions={{
        autosaveEnabled: !isZatca && generalServerDraft.productionMode,
        autosaveReady: !generalServerDraft.productionMode || (generalServerDraft.autosaveReady && !outputPreferences.validationMessage && !outputPreferences.locked),
        autosaveScope: generalServerDraft.autosaveScope,
        loading: generalServerDraft.productionMode && (generalServerDraft.documentLoading || generalServerDraft.definitionLoading),
        mode: isZatca ? "zatca" : "general",
        savedLabel: isZatca ? "Draft" : "All changes saved",
        readinessLabel: isZatca && contentReady ? readinessLabel : undefined,
        primaryLabel,
        onSave: (options) => saveDraft(options?.automatic),
        onPreview: () => isZatca ? runAction("Preview prepared.") : previewGeneralPdf(),
        onPrimary: handlePrimary,
        primaryDisabled: isZatca && !phase2PrimaryAllowed,
        primaryTitle: isZatca && !phase2PrimaryAllowed ? `Requires ${phase2PrimaryRequirement ?? "additional permission"}.` : undefined,
      }}
    >
      {isZatca ? (
        <div className="ui-v2-phase2-adjustment-source" data-ready={sourceEligible ? "true" : "false"}>
          <span className="ui-v2-phase2-adjustment-source__icon">{sourceEligible ? <Link2 size={16} /> : <LockKeyhole size={16} />}</span>
          <div className="ui-v2-phase2-adjustment-source__copy">
            <span>Original invoice</span>
            <strong>{source?.id ?? "Open an issued invoice first"}</strong>
            <small>{source ? `${source.party} · ${source.issueDate} · ${formatSourceAmount(source.total)}` : "Phase 2 credit and debit notes cannot be created as unrelated standalone documents."}</small>
          </div>
          {source ? <div className="ui-v2-phase2-adjustment-source__meta">
            <span><small>Inherited lane</small><strong>{source.profile} · {source.submissionAction}</strong></span>
            {variant === "credit-note" ? <span><small>Available to credit</small><strong>{formatSourceAmount(remainingCredit)}</strong></span> : <span><small>Relationship</small><strong>Locked to source</strong></span>}
            <PrototypeStatus tone="success">Linked</PrototypeStatus>
          </div> : <PrototypeStatus tone="warning">Source required</PrototypeStatus>}
        </div>
      ) : null}

      {isZatca && source && additionalSourceCandidates.length ? (
        <details className="ui-v2-phase2-adjustment-more-sources">
          <summary>Additional original invoices <span>{additionalSourceIds.length ? `${additionalSourceIds.length} selected` : "Optional"}</span></summary>
          <div>
            <p>Use this only when one credit/debit note genuinely adjusts more than one original invoice. Candidates are restricted to the same buyer, currency and Standard/Simplified lane.</p>
            {additionalSourceCandidates.map((candidate) => <label key={candidate.id}>
              <input type="checkbox" checked={additionalSourceIds.includes(candidate.id)} onChange={(event) => setAdditionalSourceIds((current) => event.target.checked ? [...current, candidate.id] : current.filter((id) => id !== candidate.id))} />
              <span><strong>{candidate.id}</strong><small>{candidate.issueDate} · {candidate.type} · {formatSourceAmount(candidate.total)}</small></span>
            </label>)}
          </div>
        </details>
      ) : null}

      <StructuredBuilderSection title="Note details">
        <div className="ui-v2-form-grid ui-v2-builder-field-grid">
          {isZatca ? <PrototypeField className="ui-v2-col-3" label="Note number" value="Assigned when finalized" readOnly help="The issuance service assigns the authoritative note number and EGS counter." /> : <PrototypeField className="ui-v2-col-3" label="Note number" value={number} onChange={(event) => setNumber(event.target.value)} placeholder="Assigned on issue" />}
          <PrototypeField className="ui-v2-col-3" label="Issue date" type="date" value={issueDate} onChange={(event) => setIssueDate(event.target.value)} required />
          <PrototypeField className="ui-v2-col-3" label="Original invoice" value={isZatca ? source?.id ?? "" : originalInvoice} onChange={(event) => setOriginalInvoice(event.target.value)} readOnly={isZatca} required />
          <PrototypeField className="ui-v2-col-3" label="Currency" kind="select" value={currency} onChange={(event) => setCurrency(event.target.value)} options={[{ label: "SAR — Saudi Riyal", value: "SAR" }, { label: "USD — US Dollar", value: "USD" }]} disabled={isZatca} required />
          <PrototypeField
            className="ui-v2-col-6"
            label="Adjustment reason"
            kind="select"
            value={reasonCode}
            onChange={(event) => setReasonCode(event.target.value)}
            options={[{ label: "Select reason", value: "" }, ...getPhase2AdjustmentReasonOptions(variant).map((option) => ({ label: option.label, value: option.value }))]}
            required
          />
          <PrototypeField className="ui-v2-col-6" label="Reason details / reference" value={reasonReference} onChange={(event) => setReasonReference(event.target.value)} required={isZatca} help={isZatca ? "Required Phase 2 correction explanation retained with the note snapshot." : undefined} />
        </div>

        <BuilderAddDetails
          activeKeys={optional.activeKeys}
          onToggle={optional.onToggle}
          document={generalServerDraft.document}
          productionMode={!isZatca && generalServerDraft.productionMode}
          items={[
            ...(!isZatca ? [{ key: "attachments", label: "Attachments", group: "Document" }] : []),
            { key: "output", label: "Output preferences", group: "Advanced" },
          ]}
        />

        {optional.has("output") ? (
          <div className="ui-v2-builder-optional-fields">
            {isZatca
              ? <OutputPreferences layout={layout} onLayoutChange={setLayout} showVerificationFooter={false} />
              : <OutputPreferences controller={outputPreferences} showVerificationFooter={false} />}
          </div>
        ) : null}
      </StructuredBuilderSection>

      {isZatca ? (
        <StructuredBuilderSection title="Compliance evidence">
          <Phase2AdjustmentEvidencePanel
            reasonCode={reasonCode}
            sourceInvoiceIds={selectedSources.map((item) => item.id)}
            records={adjustmentEvidence}
            onChange={setAdjustmentEvidence}
          />
        </StructuredBuilderSection>
      ) : null}

      <StructuredBuilderSection title="Parties" compact>
        <div className="ui-v2-builder-party-grid">
          <PartySelector type="business" label="Seller" value={!isZatca && generalServerDraft.productionMode ? sellerPartyId : sellerOptions[0].value} onChange={setSellerPartyId} options={!isZatca && generalServerDraft.productionMode ? generalServerDraft.sellerOptions : sellerOptions} compact disabled={isZatca} />
          <PartySelector label="Customer" value={customer} onChange={setCustomer} options={sourceCustomerOptions} compact disabled={isZatca} />
        </div>
      </StructuredBuilderSection>

      <StructuredBuilderSection title="Adjustment items" className="ui-v2-builder-section--items">
        <PreservedInvoiceItemTable key={isZatca ? existingPhase2Note?.id ?? "phase2-adjustment" : hydratedGeneralDocumentId || `general-${variant}`} initialRows={isZatca ? draftRows : generalRows} initialAdjustments={isZatca ? existingPhase2Note?.draftAdjustmentInputs : adjustmentInputs} initialTableSettings={tableSettings} currency={currency} onTotalsChange={setTotals} onRowsChange={isZatca ? undefined : setGeneralRows} onTableSettingsChange={setTableSettings} onAdjustmentsChange={setAdjustmentInputs} phase2TaxMode={isZatca} onPhase2TaxStateChange={isZatca ? setTaxState : undefined} />
      </StructuredBuilderSection>

      <StructuredBuilderSection title="Explanation & notes">
        <BuilderRichTextPair
          termsTitle="Adjustment explanation"
          termsInitial=""
          termsValue={isZatca ? undefined : generalTerms}
          onTermsChange={isZatca ? undefined : setGeneralTerms}
          termsPlaceholder="Add the adjustment explanation."
          notesTitle="Additional notes"
          notesInitial=""
          notesValue={isZatca ? undefined : generalNotes}
          onNotesChange={isZatca ? undefined : setGeneralNotes}
          notesPlaceholder="Add an optional note."
        />
      </StructuredBuilderSection>

      {!isZatca && optional.has("attachments") ? (
        <StructuredBuilderSection title="Attachments" collapsible defaultOpen={false} compact>
          <AttachmentsPanel compact document={generalServerDraft.document} productionMode={!isZatca && generalServerDraft.productionMode} />
        </StructuredBuilderSection>
      ) : null}

      {isZatca ? (
        <ReadinessStrip
          title={contentReady ? readinessLabel : "Requires attention"}
          detail={contentReady
            ? `${config.title} references ${selectedSources.length} original invoice${selectedSources.length === 1 ? "" : "s"} and will follow the inherited ${laneAction.toLowerCase()} lifecycle.`
            : !sourceEligible
              ? "Open an eligible issued invoice and create the note from its lifecycle."
              : !issueDateReady
                ? `Note issue date must be on or after ${sourceIssueDate} and cannot be in the future.`
              : !amountWithinSource
                ? `Credit amount exceeds the remaining ${formatSourceAmount(remainingCredit)} available on the original invoice.`
                : !reasonDetailReady
                  ? "Add a specific correction explanation/reference for the Phase 2 note."
                  : !evidenceReady
                    ? `Supporting evidence is ${evidencePolicy.policy.toLowerCase()} for this adjustment under company policy. Add at least one retained record before finalization.`
                    : !taxReady
                      ? taxState.issues[0] ?? "Complete the VAT treatment for the adjustment."
                      : "Complete the required note details and adjustment items."}
          metric={`${readinessChecks} / ${readinessTotal} checks`}
          tone={contentReady ? "success" : "warning"}
          compact
        />
      ) : null}
    </StructuredDocumentBuilderShell>
  );
}
