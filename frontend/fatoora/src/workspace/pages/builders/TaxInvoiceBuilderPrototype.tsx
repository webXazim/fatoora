import { saudiDateInput } from "../../../features/zatca/invoiceTime";
import { AlertTriangle, ArrowRight, BadgeCheck, Building2, Monitor, ShieldCheck, UserRound } from "lucide-react";
import { useEffect, useMemo, useState } from "react";

import { BuilderAddDetails } from "../../components/BuilderAdaptiveControls";
import { useBuilderOptionalDetails } from "../../components/BuilderAdaptiveControls.helpers";
import { AttachmentsPanel, OutputPreferences, PartySelector, ReadinessStrip } from "../../components/BuilderShared";
import { customerOptions, sellerOptions } from "../../components/BuilderShared.helpers";
import { getLocalDateInputValue } from "../../components/BuilderSmartDefaults";
import PreservedInvoiceItemTable, { type InvoiceTableSettings, type Phase2InvoiceTaxState, type PreservedInvoiceAdjustmentSeed, type PreservedInvoiceItemSeed, type PreservedInvoiceItemTotals } from "../../components/PreservedInvoiceItemTable";
import PrototypeField from "../../components/PrototypeField";
import PrototypeStatus from "../../components/PrototypeStatus";
import StructuredBuilderSection from "../../components/StructuredBuilderSection";
import StructuredDocumentBuilderShell from "../../components/StructuredDocumentBuilderShell";
import type { Phase2DevicePrototypeData } from "../../features/phase2/phase2DeviceLifecycle";
import { EMPTY_PHASE2_TRANSACTION_FLAGS, getEligiblePhase2InvoicingUnits, getPhase2InvoiceReadiness } from "../../features/phase2/phase2InvoiceReadiness";
import { getPhase2IssuingBranch, type Phase2IssuingStructureData } from "../../features/phase2/phase2IssuingStructure";
import type { Phase2EInvoice, Phase2InvoiceDocumentTypeCode, Phase2InvoiceProfile, Phase2InvoiceTransactionFlags, Phase2Party, Phase2PrepaymentReference } from "../../features/phase2/types";
import RichTextEditor from "../../../shared/components/RichTextEditor";
import { normalizeBackendError } from "../../../app/backend/errors";
import { documentBuilderErrorMessage, vatInvoiceValidationIssues } from "../../../features/documents/server/invoiceValidation";
import { buildGeneralBuilderUiState, generateAndDownloadGeneralDocument, generateAndPreviewGeneralDocument, scheduleGeneralBuilderHydration, useBuilderOutputPreferences, useGeneralDocumentDraft } from "../../../features/documents/server";

export type TaxInvoiceVariant = "vat-invoice" | "zatca-b2b" | "zatca-b2c" | "zatca-prepayment-b2b" | "zatca-prepayment-b2c";

export type Phase2TaxInvoiceSubmitPayload = {
  existingInvoiceId?: string;
  variant: Exclude<TaxInvoiceVariant, "vat-invoice">;
  profile: Phase2InvoiceProfile;
  documentTypeCode: Phase2InvoiceDocumentTypeCode;
  prepayment: boolean;
  issueDate: string;
  dueDate: string;
  supplyDate?: string;
  currency: string;
  exchangeRate?: number;
  reference: string;
  paymentMeansCode: "1" | "10" | "30" | "42" | "48";
  buyerPartyId?: string;
  branchId: string;
  unitId: string;
  transactionFlags: Phase2InvoiceTransactionFlags;
  taxable: number;
  vat: number;
  total: number;
  taxState: Phase2InvoiceTaxState;
  invoiceRows: PreservedInvoiceItemSeed[];
  tableSettings?: InvoiceTableSettings;
  adjustmentInputs: PreservedInvoiceAdjustmentSeed[];
  prepaymentReferences: Phase2PrepaymentReference[];
  terms: string;
  notes: string;
};

type Props = {
  variant: TaxInvoiceVariant;
  onBack: () => void;
  onIssued?: (id: string) => void;
  phase2PrimaryAllowed?: boolean;
  phase2PrimaryRequirement?: string;
  phase2IssuingStructure?: Phase2IssuingStructureData;
  phase2DeviceData?: Phase2DevicePrototypeData;
  phase2Parties?: Phase2Party[];
  phase2Invoices?: Phase2EInvoice[];
  existingPhase2Invoice?: Phase2EInvoice;
  onPhase2DraftSave?: (payload: Phase2TaxInvoiceSubmitPayload) => string | void;
  onPhase2Submit?: (payload: Phase2TaxInvoiceSubmitPayload) => void;
};

const configs = {
  "vat-invoice": { title: "VAT Invoice", context: "VAT · SAR", compliance: null, profile: null, customerLabel: "Customer", primaryLabel: "Issue & download PDF", documentTypeCode: null, prepayment: false },
  "zatca-b2b": { title: "Standard Tax Invoice", context: "Standard · Clearance · Phase 2", compliance: "Clearance", profile: "Standard", customerLabel: "Buyer", primaryLabel: "Finalize for clearance", documentTypeCode: "388", prepayment: false },
  "zatca-b2c": { title: "Simplified Tax Invoice", context: "Simplified · Reporting · Phase 2", compliance: "Reporting", profile: "Simplified", customerLabel: "Customer", primaryLabel: "Issue & queue reporting", documentTypeCode: "388", prepayment: false },
  "zatca-prepayment-b2b": { title: "Prepayment Tax Invoice", context: "Standard · Prepayment · Clearance · Phase 2", compliance: "Clearance", profile: "Standard", customerLabel: "Buyer", primaryLabel: "Finalize for clearance", documentTypeCode: "386", prepayment: true },
  "zatca-prepayment-b2c": { title: "Simplified Prepayment Tax Invoice", context: "Simplified · Prepayment · Reporting · Phase 2", compliance: "Reporting", profile: "Simplified", customerLabel: "Customer", primaryLabel: "Issue & queue reporting", documentTypeCode: "386", prepayment: true },
} as const;

const initialRows: PreservedInvoiceItemSeed[] = [
  { description: "", quantity: 1, unitPrice: 0, discount: 0, vatRate: 15 },
];

function phase2DateInputValue(value?: string) {
  if (!value) return "";
  const parsed = /^\d{4}-\d{2}-\d{2}$/.test(value) ? new Date(`${value}T12:00:00`) : new Date(value);
  if (Number.isNaN(parsed.getTime())) return "";
  const year = parsed.getFullYear();
  const month = String(parsed.getMonth() + 1).padStart(2, "0");
  const day = String(parsed.getDate()).padStart(2, "0");
  return `${year}-${month}-${day}`;
}

function rowsFromPhase2Invoice(invoice?: Phase2EInvoice): PreservedInvoiceItemSeed[] {
  if (!invoice?.lineSnapshot?.length) return initialRows;
  return invoice.lineSnapshot.map((line) => ({
    description: line.description, quantity: line.quantity, unitPrice: line.unitPrice, discount: line.discount,
    vatRate: line.category === "S" ? 15 : 0, taxCategory: line.category,
    taxExemptionReasonCode: line.reasonCode ?? "", taxExemptionReason: line.reasonText ?? "",
  }));
}

function focusReadinessTarget(targetId: string) {
  if (typeof document === "undefined") return;
  const target = document.getElementById(targetId);
  if (!target) return;
  target.scrollIntoView({ behavior: "smooth", block: "center" });
  const focusable = target.matches("input,select,button,textarea") ? target : target.querySelector<HTMLElement>("input,select,button,textarea,[tabindex]:not([tabindex='-1'])");
  window.setTimeout(() => focusable?.focus({ preventScroll: true }), 250);
}

export default function TaxInvoiceBuilderPrototype({
  variant,
  onBack,
  onIssued,
  phase2PrimaryAllowed = true,
  phase2PrimaryRequirement,
  phase2IssuingStructure,
  phase2DeviceData,
  phase2Parties = [],
  phase2Invoices = [],
  existingPhase2Invoice,
  onPhase2DraftSave,
  onPhase2Submit,
}: Props) {
  const config = configs[variant];
  const isPhase2 = Boolean(config.compliance && config.profile);
  const generalServerDraft = useGeneralDocumentDraft("vat_invoice");
  const outputPreferences = useBuilderOutputPreferences(generalServerDraft.document, "vat_invoice", !isPhase2 && generalServerDraft.productionMode);
  const profile = config.profile as Phase2InvoiceProfile | null;
  const existingDraft = isPhase2 && existingPhase2Invoice?.documentStatus === "Draft" ? existingPhase2Invoice : undefined;
  const [draftRecordId, setDraftRecordId] = useState(existingDraft?.id ?? "");
  const [number, setNumber] = useState("");
  const [phase1Profile, setPhase1Profile] = useState("");
  const [issueDate, setIssueDate] = useState(() => phase2DateInputValue(existingDraft?.issueDate) || saudiDateInput());
  const [supplyDate, setSupplyDate] = useState(() => phase2DateInputValue(existingDraft?.supplyDate) || getLocalDateInputValue());
  const [dueDate, setDueDate] = useState(() => phase2DateInputValue(existingDraft?.dueDate));
  const [currency, setCurrency] = useState(existingDraft?.currency ?? "SAR");
  const [exchangeRate, setExchangeRate] = useState(existingDraft?.exchangeRate ?? 0);
  const [reference, setReference] = useState(existingDraft?.reference ?? "");
  const [paymentMeansCode, setPaymentMeansCode] = useState<"1" | "10" | "30" | "42" | "48">(() => existingDraft?.paymentMeansCode ?? (config.profile === "Simplified" ? "10" : "30"));
  const [sellerPartyId, setSellerPartyId] = useState(() => generalServerDraft.productionMode ? "" : sellerOptions[0].value);
  const [customer, setCustomer] = useState(existingDraft?.partyId ?? "");
  const [transactionFlags, setTransactionFlags] = useState<Phase2InvoiceTransactionFlags>(() => ({ ...EMPTY_PHASE2_TRANSACTION_FLAGS, ...(existingDraft?.transactionFlags ?? {}) }));
  const defaultIssuingBranch = phase2IssuingStructure?.branches.find((branch) => branch.isDefault && branch.status === "Active") ?? phase2IssuingStructure?.branches.find((branch) => branch.status === "Active");
  const [issuingBranchId, setIssuingBranchId] = useState(existingDraft?.draftContext?.branchId ?? defaultIssuingBranch?.id ?? "");
  const issuingBranch = phase2IssuingStructure ? getPhase2IssuingBranch(phase2IssuingStructure, issuingBranchId) : undefined;
  const eligibleUnits = useMemo(() => getEligiblePhase2InvoicingUnits(phase2DeviceData, issuingBranch?.id ?? ""), [issuingBranch?.id, phase2DeviceData]);
  const [issuingUnitId, setIssuingUnitId] = useState(existingDraft?.draftContext?.deviceId ?? "");
  const issuingUnit = eligibleUnits.find((unit) => unit.id === issuingUnitId) ?? eligibleUnits[0];
  const [layout, setLayout] = useState("standard");
  const [feedback, setFeedback] = useState("");
  const [feedbackTone, setFeedbackTone] = useState<"success" | "warning">("success");
  const [commercialTerms, setCommercialTerms] = useState(existingDraft?.terms ?? "");
  const [notes, setNotes] = useState(existingDraft?.notes ?? "");
  const [totals, setTotals] = useState<PreservedInvoiceItemTotals>({ subtotal: 0, vat: 0, adjustments: 0, total: 0 });
  const initialInvoiceRows = useMemo(() => rowsFromPhase2Invoice(existingDraft), [existingDraft]);
  const initialAdjustmentInputs = useMemo<PreservedInvoiceAdjustmentSeed[]>(() => existingDraft?.draftAdjustmentInputs?.map((item) => ({ ...item })) ?? [], [existingDraft]);
  const [invoiceRows, setInvoiceRows] = useState<PreservedInvoiceItemSeed[]>(initialInvoiceRows);
  const [tableSettings, setTableSettings] = useState<InvoiceTableSettings>({
    quantityLabel: existingDraft?.tableSettings?.quantityLabel ?? String(initialInvoiceRows[0]?.unitType ?? initialInvoiceRows[0]?.unit_type ?? "Qty"),
    priceLabel: existingDraft?.tableSettings?.priceLabel ?? "Rate",
  });
  const [hydratedGeneralDocumentId, setHydratedGeneralDocumentId] = useState("");
  const [adjustmentInputs, setAdjustmentInputs] = useState<PreservedInvoiceAdjustmentSeed[]>(initialAdjustmentInputs);
  const [taxState, setTaxState] = useState<Phase2InvoiceTaxState>({ valid: true, issues: [], requiresNamedBuyer: false, requiresNationalBuyerId: false, lineSnapshot: [], adjustmentSnapshot: [], breakdown: [] });
  const [prepaymentAmounts, setPrepaymentAmounts] = useState<Record<string, number>>(() => Object.fromEntries((existingDraft?.prepaymentReferences ?? []).map((item) => [item.invoiceId, item.amountApplied])));
  const optional = useBuilderOptionalDetails();

  useEffect(() => {
    if (!isPhase2 || !phase2IssuingStructure) return;
    const currentIsActive = phase2IssuingStructure.branches.some((branch) => branch.id === issuingBranchId && branch.status === "Active");
    if (currentIsActive) return;
    const next = phase2IssuingStructure.branches.find((branch) => branch.isDefault && branch.status === "Active")
      ?? phase2IssuingStructure.branches.find((branch) => branch.status === "Active");
    setIssuingBranchId(next?.id ?? "");
  }, [isPhase2, issuingBranchId, phase2IssuingStructure]);

  useEffect(() => {
    if (!isPhase2) return;
    if (eligibleUnits.some((unit) => unit.id === issuingUnitId)) return;
    setIssuingUnitId(eligibleUnits[0]?.id ?? "");
  }, [eligibleUnits, isPhase2, issuingUnitId]);

  useEffect(() => {
    if (!isPhase2 || !customer) return;
    const currentExists = phase2Parties.some((party) => party.id === customer && party.active && party.roles.includes("Customer"));
    if (!currentExists) setCustomer("");
  }, [customer, isPhase2, phase2Parties]);

  const dueDateError = useMemo(
    () => dueDate && issueDate && dueDate < issueDate ? "Due date cannot be earlier than the issue date." : "",
    [dueDate, issueDate],
  );
  const buyer = phase2Parties.find((party) => party.id === customer && party.roles.includes("Customer"));
  const eligiblePrepayments = useMemo(() => {
    if (!isPhase2 || config.prepayment || !customer) return [];
    return phase2Invoices.flatMap((invoice) => {
      if (invoice.type !== "Prepayment Tax Invoice" || invoice.profile !== profile || invoice.partyId !== customer || invoice.documentStatus !== "Issued" || (invoice.submissionAction === "Clearance" && invoice.complianceStatus !== "Cleared") || (invoice.currency ?? "SAR") !== currency) return [];
      const alreadyApplied = phase2Invoices.reduce((sum, target) => sum + (target.prepaymentReferences ?? []).filter((reference) => reference.invoiceId === invoice.id).reduce((inner, reference) => inner + reference.amountApplied, 0), 0);
      const available = Math.max(0, Number((invoice.total - alreadyApplied).toFixed(2)));
      return available > 0.005 ? [{ invoice, available }] : [];
    });
  }, [config.prepayment, currency, customer, isPhase2, phase2Invoices, profile]);
  const selectedPrepaymentTotal = useMemo(() => Object.values(prepaymentAmounts).reduce((sum, amount) => sum + Math.max(0, amount || 0), 0), [prepaymentAmounts]);
  const prepaymentReady = selectedPrepaymentTotal <= totals.total + 0.005 && Object.entries(prepaymentAmounts).every(([invoiceId, amount]) => {
    if (amount <= 0) return false;
    const eligible = eligiblePrepayments.find((item) => item.invoice.id === invoiceId);
    return Boolean(eligible && amount <= eligible.available + 0.005);
  });
  const phase2CustomerOptions = useMemo(() => {
    const base = [{
      value: "",
      name: profile === "Simplified" ? "Walk-in / retail customer" : "Select buyer",
      meta: profile === "Simplified" ? "Buyer identity is optional for a normal simplified invoice" : "Choose from the customer master",
    }];
    return [
      ...base,
      ...phase2Parties
        .filter((party) => party.active && party.roles.includes("Customer"))
        .map((party) => ({
          value: party.id,
          name: party.displayName,
          meta: profile === "Simplified"
            ? `${party.city} · saved customer`
            : party.vatNumber ? `VAT ${party.vatNumber}` : party.buyerId ? `${party.buyerIdType ?? "Buyer ID"} ${party.buyerId}` : `${party.city} · export-ready identity`,
        })),
    ];
  }, [phase2Parties, profile]);
  const phase1SellerOptions = useMemo(() => {
    if (!generalServerDraft.productionMode) return sellerOptions;
    return generalServerDraft.sellerOptions;
  }, [generalServerDraft.productionMode, generalServerDraft.sellerOptions]);

  useEffect(() => {
    if (isPhase2) return;
    const document = generalServerDraft.hydrationDocument;
    if (!generalServerDraft.productionMode || !document || document.id === hydratedGeneralDocumentId) return;
    const payload = document.input_payload ?? {};
    setNumber(document.document_number ?? "");
    setIssueDate(document.issue_date ?? saudiDateInput());
    setDueDate(document.due_date ?? "");
    setCurrency(document.currency ?? "SAR");
    setSellerPartyId(document.seller_party ?? "");
    setCustomer(document.buyer_party ?? "");
    setReference(typeof payload.reference === "string" ? payload.reference : "");
    setSupplyDate(typeof payload.supply_date === "string" ? payload.supply_date : "");
    setCommercialTerms(typeof payload.terms === "string" ? payload.terms : "");
    setNotes(typeof payload.notes === "string" ? payload.notes : "");
    if (Array.isArray(payload.line_items) && payload.line_items.length) setInvoiceRows(payload.line_items as PreservedInvoiceItemSeed[]);
    const savedTableSettings = payload.table_settings && typeof payload.table_settings === "object" && !Array.isArray(payload.table_settings)
      ? payload.table_settings as Record<string, unknown>
      : {};
    const firstSavedLine = Array.isArray(payload.line_items) && payload.line_items.length && payload.line_items[0] && typeof payload.line_items[0] === "object"
      ? payload.line_items[0] as Record<string, unknown>
      : {};
    setTableSettings({
      quantityLabel: String(savedTableSettings.quantity_label ?? savedTableSettings.quantityLabel ?? firstSavedLine.unit_type ?? firstSavedLine.unitType ?? "Qty"),
      priceLabel: String(savedTableSettings.price_label ?? savedTableSettings.priceLabel ?? "Rate"),
    });
    setPhase1Profile(payload.invoice_profile === "standard" || payload.invoice_profile === "simplified" ? payload.invoice_profile : "");
    if (Array.isArray(payload.adjustments)) setAdjustmentInputs(payload.adjustments as PreservedInvoiceAdjustmentSeed[]);
    scheduleGeneralBuilderHydration(document);
    setHydratedGeneralDocumentId(document.id);
  }, [generalServerDraft.document, generalServerDraft.productionMode, hydratedGeneralDocumentId, isPhase2]);

  const completeLineCount = invoiceRows.filter((row) => Boolean(row.description.trim()) && row.quantity > 0 && row.unitPrice >= 0 && row.vatRate >= 0).length;
  const phase2Readiness = useMemo(() => profile ? getPhase2InvoiceReadiness({
    profile,
    transactionFlags,
    issuingStructure: phase2IssuingStructure,
    branch: issuingBranch,
    device: issuingUnit,
    buyer,
    issueDate,
    dueDate,
    supplyDate,
    documentTypeCode: config.documentTypeCode ?? undefined,
    currency,
    exchangeRate,
    lineCount: invoiceRows.length,
    completeLineCount,
    total: totals.total,
    taxReady: taxState.valid,
    taxIssueDetail: taxState.issues[0],
    taxRequiresNamedBuyer: taxState.requiresNamedBuyer,
    taxRequiresNationalBuyerId: taxState.requiresNationalBuyerId,
    prepaymentReady,
    prepaymentIssueDetail: selectedPrepaymentTotal > totals.total + 0.005 ? "Applied prepayments cannot exceed the invoice total." : "Each applied prepayment must remain within its unapplied available amount.",
  }) : undefined, [buyer, completeLineCount, config.documentTypeCode, currency, dueDate, exchangeRate, invoiceRows.length, issueDate, issuingBranch, issuingUnit, phase2IssuingStructure, prepaymentReady, profile, selectedPrepaymentTotal, supplyDate, taxState, totals.total, transactionFlags]);

  const customerOptional = !isPhase2 && phase1Profile === "simplified";
  const customerReady = customerOptional || Boolean(customer);
  const generalLineItemsReady = invoiceRows.length > 0 && completeLineCount === invoiceRows.length;
  const invoiceValidationIssues = vatInvoiceValidationIssues({
    issueDate, dueDate, currency, customer, items: invoiceRows, total: totals.total,
    customerOptional,
    customerAvailable: !generalServerDraft.productionMode || generalServerDraft.customerOptions.some(option => option.value === customer && Boolean(customer)),
    sellerAvailable: !sellerPartyId || phase1SellerOptions.some(option => option.value === sellerPartyId),
    taxIssues: taxState.valid ? [] : taxState.issues,
  });
  const generalContentReady = invoiceValidationIssues.length === 0;
  const contentReady = isPhase2 ? Boolean(phase2Readiness?.ready) : generalContentReady;
  const readinessChecks = isPhase2 ? phase2Readiness?.checksPassed ?? 0 : [Boolean(issueDate), customerReady, generalLineItemsReady, totals.total > 0, !dueDateError].filter(Boolean).length;
  const readinessTotal = isPhase2 ? phase2Readiness?.checksTotal ?? 10 : 5;
  const readinessLabel = profile === "Simplified" ? "Ready to issue" : "Ready for clearance";
  const activeTransactionFlags = Object.entries(transactionFlags).filter(([, enabled]) => enabled).length;

  function setTransactionFlag(key: keyof Phase2InvoiceTransactionFlags, enabled: boolean) {
    setTransactionFlags((current) => ({ ...current, [key]: enabled }));
  }

  function runAction(message: string, requireReady = false) {
    if (requireReady && !contentReady) {
      setFeedbackTone("warning");
      setFeedback(message || (isPhase2 ? "Resolve the readiness items before continuing." : "Complete the required invoice details and items before continuing."));
      if (isPhase2 && phase2Readiness?.issues[0]) focusReadinessTarget(phase2Readiness.issues[0].targetId);
      return;
    }
    setFeedbackTone("success");
    setFeedback(message);
  }

  function buildPhase2Payload(): Phase2TaxInvoiceSubmitPayload | undefined {
    if (!isPhase2 || !profile || !config.documentTypeCode) return undefined;
    return {
      existingInvoiceId: draftRecordId || existingDraft?.id || undefined,
      variant: variant as Exclude<TaxInvoiceVariant, "vat-invoice">,
      profile,
      documentTypeCode: config.documentTypeCode,
      prepayment: config.prepayment,
      issueDate,
      dueDate: dueDate || issueDate,
      supplyDate: !config.prepayment && profile === "Standard" ? supplyDate : optional.has("supply-date") ? supplyDate : undefined,
      currency,
      exchangeRate: currency === "SAR" ? undefined : exchangeRate,
      reference: reference.trim(),
      paymentMeansCode,
      buyerPartyId: customer || undefined,
      branchId: issuingBranch?.id ?? issuingBranchId,
      unitId: issuingUnit?.id ?? issuingUnitId,
      transactionFlags: { ...transactionFlags },
      taxable: Number((totals.subtotal + totals.adjustments).toFixed(2)),
      vat: Number(totals.vat.toFixed(2)),
      total: Number(totals.total.toFixed(2)),
      taxState,
      invoiceRows: invoiceRows.map((row) => ({ ...row })),
      tableSettings: { ...tableSettings },
      adjustmentInputs: adjustmentInputs.map((item) => ({ ...item })),
      prepaymentReferences: Object.entries(prepaymentAmounts).map<Phase2PrepaymentReference | null>(([invoiceId, amount]) => {
        const source = eligiblePrepayments.find((item) => item.invoice.id === invoiceId)?.invoice;
        if (!source || source.total <= 0) return null;
        const amountApplied = Number(amount.toFixed(2));
        const ratio = Math.min(1, Math.max(0, amountApplied / source.total));
        return {
          invoiceId, issueDate: source.issueDate, issueTime: source.technical?.issueTime, documentTypeCode: "386" as const, amountApplied,
          taxableApplied: Number((source.taxable * ratio).toFixed(2)), vatApplied: Number((source.vat * ratio).toFixed(2)),
        };
      }).filter((item): item is Phase2PrepaymentReference => Boolean(item)),
      terms: commercialTerms,
      notes,
    };
  }

  async function saveGeneralDraft(automatic = false) {
    if (isPhase2 || !generalServerDraft.productionMode) { runAction("Draft saved."); return; }
    try {
      const saved = await generalServerDraft.save({
        documentNumber: number,
        title: "VAT Invoice",
        issueDate,
        dueDate: dueDate || null,
        currency,
        sellerPartyId: sellerPartyId || null,
        buyerPartyId: customer || null,
        payload: {
          invoice_profile: phase1Profile || undefined,
          vat_rate: invoiceRows[0]?.vatRate ?? 15,
          line_items: invoiceRows,
          table_settings: { quantity_label: tableSettings.quantityLabel, price_label: tableSettings.priceLabel },
          adjustments: adjustmentInputs,
          reference: reference.trim(),
          supply_date: supplyDate || null,
          terms: commercialTerms,
          notes,
          totals,
          document_kind: "vat_invoice",
        },
        uiState: buildGeneralBuilderUiState(outputPreferences.legacyUiState, generalServerDraft.document),
        outputPreference: outputPreferences.toApiInput(),
      });
      setNumber((current) => current === number ? saved.document_number ?? number : current);
      setFeedbackTone("success"); setFeedback(automatic ? "" : "Draft saved to the server.");
      generalServerDraft.acceptServerDocument(saved);
      return saved;
    } catch (error) {
      setFeedbackTone("warning");
      setFeedback(documentBuilderErrorMessage(normalizeBackendError(error)) || "Draft could not be saved.");
      return null;
    }
  }

  async function previewGeneralPdf() {
    if (isPhase2) { runAction("Preview prepared."); return; }
    if (!contentReady) { runAction(invoiceValidationIssues.join("\n"), true); return; }
    const previewWindow = typeof window !== "undefined" ? window.open("about:blank", "_blank") : null;
    if (!previewWindow) { setFeedbackTone("warning"); setFeedback("The browser blocked the PDF preview window. Allow pop-ups for this site and try again."); return; }
    previewWindow.opener = null;
    previewWindow.document.title = "Preparing PDF preview";
    previewWindow.document.body.textContent = "Preparing PDF preview…";
    const saved = await saveGeneralDraft();
    if (!saved) { previewWindow?.close(); return; }
    try {
      const refreshed = await generateAndPreviewGeneralDocument(saved, "pdf", previewWindow);
      generalServerDraft.acceptServerDocument(refreshed);
      setFeedbackTone("success");
      setFeedback("Server PDF preview opened.");
    } catch (error) {
      previewWindow?.close();
      setFeedbackTone("warning");
      setFeedback(documentBuilderErrorMessage(normalizeBackendError(error)) || "PDF preview could not be generated.");
    }
  }

  async function downloadGeneralPdf() {
    if (!contentReady) { runAction(invoiceValidationIssues.join("\n"), true); return; }
    const saved = await saveGeneralDraft();
    if (!saved) return;
    try {
      const refreshed = await generateAndDownloadGeneralDocument(saved, "pdf");
      generalServerDraft.acceptServerDocument(refreshed);
      onIssued?.(refreshed.id);
      setFeedbackTone("success");
      setFeedback("Invoice issued and PDF downloaded.");
    } catch (error) {
      setFeedbackTone("warning");
      setFeedback(documentBuilderErrorMessage(normalizeBackendError(error)) || "PDF generation or download failed.");
    }
  }

  function savePhase2Draft() {
    const payload = buildPhase2Payload();
    if (!payload) { runAction("Draft saved."); return; }
    const savedId = onPhase2DraftSave?.(payload);
    if (typeof savedId === "string") setDraftRecordId(savedId);
    setFeedbackTone("success");
    setFeedback("Draft saved. Incomplete Phase 2 data can remain in draft until you are ready to finalize.");
  }

  function submitPhase2Invoice() {
    if (!isPhase2 || !profile || !config.documentTypeCode || !issuingBranch || !issuingUnit || !phase2Readiness?.ready) {
      runAction("Resolve the readiness items before continuing.", true);
      return;
    }
    if (!phase2PrimaryAllowed) {
      setFeedbackTone("warning");
      setFeedback(`Requires ${phase2PrimaryRequirement ?? "additional permission"}.`);
      return;
    }
    const payload = buildPhase2Payload();
    if (!payload) return;
    onPhase2Submit?.(payload);
    setFeedbackTone("success");
    setFeedback(profile === "Standard" ? "Finalized snapshot created for clearance." : "Invoice issued and added to the Reporting queue.");
  }

  return (
    <StructuredDocumentBuilderShell
      title={config.title}
      number={isPhase2 ? draftRecordId || "New draft" : number || "New invoice"}
      context={config.context}
      status={isPhase2 ? "Draft" : "Editable"}
      feedback={feedback}
      feedbackTone={feedbackTone}
      onFeedbackDismiss={() => setFeedback("")}
      onBack={onBack}
      actions={{
        autosaveEnabled: !isPhase2 && generalServerDraft.productionMode,
        validationIssues: isPhase2 ? undefined : invoiceValidationIssues,
        autosaveReady: !generalServerDraft.productionMode || (generalServerDraft.autosaveReady && !outputPreferences.validationMessage && !outputPreferences.locked),
        autosaveScope: generalServerDraft.autosaveScope,
        loading: generalServerDraft.productionMode && (generalServerDraft.documentLoading || generalServerDraft.definitionLoading),
        mode: isPhase2 ? "zatca" : "general",
        savedLabel: isPhase2 ? "Draft" : "All changes saved",
        readinessLabel: isPhase2 && contentReady ? readinessLabel : undefined,
        primaryLabel: config.primaryLabel,
        onSave: (options) => isPhase2 ? savePhase2Draft() : saveGeneralDraft(options?.automatic),
        onPreview: () => isPhase2 ? runAction("Preview prepared.") : previewGeneralPdf(),
        onPrimary: () => isPhase2 ? submitPhase2Invoice() : downloadGeneralPdf(),
        primaryDisabled: isPhase2 && !phase2PrimaryAllowed,
        primaryTitle: isPhase2 && !phase2PrimaryAllowed ? `Requires ${phase2PrimaryRequirement ?? "additional permission"}.` : undefined,
        preferences: <OutputPreferences
          controller={isPhase2 ? undefined : outputPreferences}
          layout={isPhase2 ? layout : undefined}
          onLayoutChange={isPhase2 ? setLayout : undefined}
          showVerificationFooter={false}
        />,
      }}
    >
      {isPhase2 ? (
        <div className="ui-v2-phase2-invoice-lane" data-profile={profile?.toLowerCase()}>
          <span className="ui-v2-phase2-invoice-lane__icon"><ShieldCheck size={17} /></span>
          <div className="ui-v2-phase2-invoice-lane__copy">
            <span>{config.prepayment ? `${profile} Prepayment Tax Invoice` : `${profile} Tax Invoice`}</span>
            <strong>{profile === "Standard" ? "Clearance before issue" : "Issue now · report within 24 hours"}</strong>
          </div>
          <div className="ui-v2-phase2-invoice-lane__meta">
            <PrototypeStatus tone="neutral">Production</PrototypeStatus>
            <small>{profile === "Standard" ? "Final document is shared only after clearance." : "The issued XML enters the reporting queue immediately."}</small>
          </div>
        </div>
      ) : null}

      <div id={isPhase2 ? "phase2-invoice-details" : undefined}>
        <StructuredBuilderSection title="Invoice details">
          <div className="ui-v2-form-grid ui-v2-builder-field-grid ui-v2-builder-field-grid--invoice-details">
            {isPhase2 ? (
              <PrototypeField className="ui-v2-col-3" label="Invoice number" value="Assigned when finalized" readOnly help="The authoritative number and counter are assigned by the issuance service." />
            ) : (
              <PrototypeField className="ui-v2-col-3" label="Invoice number" value={number} onChange={(event) => setNumber(event.target.value)} placeholder="Assigned on issue" />
            )}
            <PrototypeField className="ui-v2-col-3" label="Issue date" type="date" value={issueDate} onChange={(event) => setIssueDate(event.target.value)} help={isPhase2 ? "Issue time is captured by the issuance service at finalization." : undefined} required />
            <PrototypeField className="ui-v2-col-3" label="Due date" type="date" value={dueDate} onChange={(event) => setDueDate(event.target.value)} error={dueDateError || undefined} />
            {!isPhase2 ? <PrototypeField className="ui-v2-col-3" label="Invoice type" kind="select" value={phase1Profile} onChange={(event) => setPhase1Profile(event.target.value)} options={[{ value: "", label: "Automatic by buyer VAT" }, { value: "standard", label: "Standard tax invoice" }, { value: "simplified", label: "Simplified tax invoice" }]} /> : null}
            <PrototypeField className="ui-v2-col-3" label="Currency" kind="select" value={currency} onChange={(event) => { setCurrency(event.target.value); if (event.target.value === "SAR") setExchangeRate(0); }} options={[{ label: "SAR — Saudi Riyal", value: "SAR" }]} required />
            <PrototypeField className="ui-v2-col-6" label="Reference / PO" value={reference} onChange={(event) => setReference(event.target.value)} />
            {currency !== "SAR" && isPhase2 ? <PrototypeField className="ui-v2-col-3" label="SAR exchange rate" type="number" min="0.000001" step="0.000001" value={exchangeRate || ""} onChange={(event) => setExchangeRate(Number(event.target.value) || 0)} help={exchangeRate > 0 ? `VAT in SAR ≈ ${(totals.vat * exchangeRate).toFixed(2)}` : "Required for tax amounts represented in SAR."} required /> : null}
            {!config.prepayment && profile === "Standard" ? <PrototypeField className="ui-v2-col-3" label="Supply date" type="date" value={supplyDate} onChange={(event) => setSupplyDate(event.target.value)} required help="Required for Standard Tax Invoices." /> : optional.has("supply-date") ? <PrototypeField className="ui-v2-col-3" label="Supply date" type="date" value={supplyDate} onChange={(event) => setSupplyDate(event.target.value)} /> : null}
            {isPhase2 ? <PrototypeField className="ui-v2-col-3" label="Payment means" kind="select" value={paymentMeansCode} onChange={(event) => setPaymentMeansCode(event.target.value as typeof paymentMeansCode)} options={[{ label: "Cash", value: "10" }, { label: "Credit", value: "30" }, { label: "Bank account", value: "42" }, { label: "Bank card", value: "48" }, { label: "Other", value: "1" }]} /> : null}
          </div>
          <BuilderAddDetails
            activeKeys={optional.activeKeys}
            onToggle={optional.onToggle}
            document={generalServerDraft.document}
            productionMode={!isPhase2 && generalServerDraft.productionMode}
            items={[
              ...(!config.prepayment && profile === "Standard" ? [] : [{ key: "supply-date", label: "Supply date", group: "Commercial" }]),
              ...(isPhase2 ? [{ key: "zatca-scenario", label: "Special tax scenario", group: "Tax & compliance" }] : []),
              ...(isPhase2 && !config.prepayment ? [{ key: "prepayments", label: "Apply prepayments", group: "Payment" }] : []),
              { key: "attachments", label: "Attachments", group: "Document" },
            ]}
          />
          {eligiblePrepayments.length > 0 && !optional.has("prepayments") ? <button type="button" className="ui-v2-phase2-prepayment-hint" onClick={() => optional.onToggle("prepayments", true)}><ShieldCheck size={14} /><span><strong>{eligiblePrepayments.length} eligible prepayment invoice{eligiblePrepayments.length === 1 ? "" : "s"}</strong><small>Apply an advance payment to this final invoice while retaining the source invoice reference.</small></span><ArrowRight size={14} /></button> : null}
          {isPhase2 && !config.prepayment && optional.has("prepayments") ? <div className="ui-v2-phase2-prepayment-panel" id="phase2-prepayments">
            <div className="ui-v2-phase2-prepayment-panel__head"><div><strong>Apply prepayments</strong><small>Only issued prepayment tax invoices for this buyer, lane and currency are eligible.</small></div><PrototypeStatus tone={selectedPrepaymentTotal > 0 ? "neutral" : "neutral"}>{currency} {selectedPrepaymentTotal.toFixed(2)} applied</PrototypeStatus></div>
            {eligiblePrepayments.length ? eligiblePrepayments.map(({ invoice, available }) => { const selected = Object.prototype.hasOwnProperty.call(prepaymentAmounts, invoice.id); return <div className="ui-v2-phase2-prepayment-row" key={invoice.id}>
              <label><input type="checkbox" checked={selected} onChange={(event) => setPrepaymentAmounts((current) => { const next = { ...current }; if (event.target.checked) next[invoice.id] = Math.min(available, totals.total || available); else delete next[invoice.id]; return next; })} /><span><strong>{invoice.id}</strong><small>{invoice.issueDate} · available {currency} {available.toFixed(2)}</small></span></label>
              <input className="ui-v2-input" type="number" min="0.01" step="0.01" max={available} disabled={!selected} value={selected ? prepaymentAmounts[invoice.id] : ""} onChange={(event) => setPrepaymentAmounts((current) => ({ ...current, [invoice.id]: Number(event.target.value) || 0 }))} aria-label={`Amount applied from ${invoice.id}`} />
            </div>; }) : <p className="ui-v2-phase2-buyer-note">No eligible prepayment tax invoice is available for the selected buyer and currency.</p>}
            {selectedPrepaymentTotal > 0 ? <div className="ui-v2-phase2-prepayment-panel__summary"><span>Invoice total <strong>{currency} {totals.total.toFixed(2)}</strong></span><span>Prepaid <strong>− {currency} {selectedPrepaymentTotal.toFixed(2)}</strong></span><span>Payable <strong>{currency} {Math.max(0, totals.total - selectedPrepaymentTotal).toFixed(2)}</strong></span></div> : null}
          </div> : null}
          {isPhase2 && !optional.has("zatca-scenario") && activeTransactionFlags > 0 ? (
            <button type="button" className="ui-v2-phase2-transaction-summary" onClick={() => optional.onToggle("zatca-scenario", true)}>
              <ShieldCheck size={14} /><span><strong>Special tax scenario active</strong><small>{activeTransactionFlags} transaction flag{activeTransactionFlags === 1 ? "" : "s"} retained in this draft</small></span><ArrowRight size={14} />
            </button>
          ) : null}
          {isPhase2 && optional.has("zatca-scenario") ? (
            <div className="ui-v2-phase2-transaction-panel" id="phase2-tax-scenario">
              <div className="ui-v2-phase2-transaction-panel__head">
                <div><strong>Special tax scenario</strong><small>Leave all options off for a normal invoice. Enable only the flags that apply to this transaction.</small></div>
                <PrototypeStatus tone={activeTransactionFlags ? "warning" : "neutral"}>{activeTransactionFlags ? `${activeTransactionFlags} active` : "Normal"}</PrototypeStatus>
              </div>
              <div className="ui-v2-phase2-transaction-options">
                <label><input type="checkbox" checked={transactionFlags.thirdParty} onChange={(event) => setTransactionFlag("thirdParty", event.target.checked)} /><span><strong>Third-party issuance</strong><small>An authorized third party issues on behalf of the legal seller; the seller VAT and branch identity do not change.</small></span></label>
                <label><input type="checkbox" checked={transactionFlags.nominal} onChange={(event) => setTransactionFlag("nominal", event.target.checked)} /><span><strong>Nominal supply</strong><small>Use only where the VAT treatment requires a nominal invoice transaction.</small></span></label>
                {profile === "Standard" ? <label><input type="checkbox" checked={transactionFlags.export} disabled={transactionFlags.selfBilled} onChange={(event) => setTransactionFlag("export", event.target.checked)} /><span><strong>Export</strong><small>{transactionFlags.selfBilled ? "Unavailable while self-billing is enabled." : "Marks this invoice as an export transaction."}</small></span></label> : null}
                <label><input type="checkbox" checked={transactionFlags.summary} onChange={(event) => setTransactionFlag("summary", event.target.checked)} /><span><strong>Summary invoice</strong><small>Marks this invoice as a summary transaction where applicable.</small></span></label>
                {profile === "Standard" ? <label><input type="checkbox" checked={transactionFlags.selfBilled} disabled={transactionFlags.export} onChange={(event) => setTransactionFlag("selfBilled", event.target.checked)} /><span><strong>Self-billing</strong><small>{transactionFlags.export ? "Unavailable for export transactions." : "Use only for an agreed self-billing scenario."}</small></span></label> : null}
              </div>
              <div className="ui-v2-phase2-transaction-panel__foot"><span>These flags are snapshotted at finalization; the technical ZATCA transaction code is derived automatically.</span></div>
            </div>
          ) : null}
        </StructuredBuilderSection>
      </div>

      <div id={isPhase2 ? "phase2-buyer" : undefined}>
        <StructuredBuilderSection title={isPhase2 && phase2IssuingStructure ? "Parties & issuing context" : "Parties"} compact>
          {isPhase2 && phase2IssuingStructure ? (
            <div className="ui-v2-phase2-party-issuing-grid">
              <div className="ui-v2-phase2-buyer-panel">
                <div className="ui-v2-phase2-buyer-panel__label"><UserRound size={14} /><span>{config.customerLabel}{profile === "Standard" ? " *" : ""}</span></div>
                <PartySelector label={config.customerLabel} value={customer} onChange={setCustomer} options={phase2CustomerOptions} compact showAction={false} />
                {buyer ? (
                  <div className="ui-v2-phase2-buyer-facts">
                    <span><small>{profile === "Standard" ? "Tax identity" : "Customer record"}</small><strong>{profile === "Simplified" ? "Saved customer" : transactionFlags.export ? "Export buyer · tax ID omitted" : buyer.vatNumber ? `VAT ${buyer.vatNumber}` : `${buyer.buyerIdType ?? "Buyer ID"} ${buyer.buyerId ?? "—"}`}</strong></span>
                    <span><small>Address</small><strong>{buyer.city} · {buyer.country}</strong></span>
                  </div>
                ) : profile === "Simplified" ? <p className="ui-v2-phase2-buyer-note">Use walk-in customer for normal retail sales. A saved customer can be attached when buyer details are needed without turning the document into a Standard Tax Invoice.</p> : <p className="ui-v2-phase2-buyer-note">Standard invoices resolve buyer tax identity and address from the customer master rather than free-form invoice fields.</p>}
              </div>

              <div className="ui-v2-phase2-issuing-card" id="phase2-issuing-context">
                <div className="ui-v2-phase2-issuing-card__head"><span><Building2 size={14} /></span><div><strong>Seller & issuing context</strong><small>The legal seller is locked to this business; branch and EGS resolve the issuing path.</small></div></div>
                <div className="ui-v2-phase2-issuing-fields">
                  <label><span>Issuing branch</span><select className="ui-v2-input" value={issuingBranchId} onChange={(event) => setIssuingBranchId(event.target.value)}>{phase2IssuingStructure.branches.filter((branch) => branch.status === "Active").map((branch) => <option key={branch.id} value={branch.id}>{branch.code} · {branch.name}</option>)}</select></label>
                  <label><span>Invoicing unit</span><select className="ui-v2-input" value={issuingUnit?.id ?? ""} onChange={(event) => setIssuingUnitId(event.target.value)} disabled={!eligibleUnits.length}>{eligibleUnits.length ? eligibleUnits.map((unit) => <option key={unit.id} value={unit.id}>{unit.name} · {unit.id}</option>) : <option value="">No production-ready EGS</option>}</select></label>
                </div>
                <div className="ui-v2-phase2-issuing-card__summary">
                  <span><ShieldCheck size={13} /> Legal seller · {phase2IssuingStructure.taxpayer.legalName} · VAT {phase2IssuingStructure.taxpayer.vatNumber}</span>
                  <span><Building2 size={13} /> Issuing branch · {issuingBranch ? `${issuingBranch.code} · ${issuingBranch.name} · additional seller ID ${issuingBranch.sellerIdType} ${issuingBranch.sellerId}` : "Not selected"}</span>
                  <span><Monitor size={13} /> Invoicing unit · {issuingUnit ? `${issuingUnit.name} · ${issuingUnit.id}` : "Not selected"}{issuingUnit?.credential?.status === "Renewal due" ? " · Production CSID renewal due" : issuingUnit ? " · Production ready" : ""}</span>
                </div>
              </div>
            </div>
          ) : (
            <div className="ui-v2-builder-party-grid">
              <PartySelector type="business" label="Seller" value={sellerPartyId} onChange={setSellerPartyId} options={phase1SellerOptions} compact />
              <PartySelector label={customerOptional ? "Customer (optional)" : config.customerLabel} value={customer} onChange={setCustomer} options={generalServerDraft.productionMode ? generalServerDraft.customerOptions : customerOptions} compact />
            </div>
          )}
        </StructuredBuilderSection>
      </div>

      <div id={isPhase2 ? "phase2-items" : undefined}>
        <StructuredBuilderSection title="Items" className="ui-v2-builder-section--items">
          <PreservedInvoiceItemTable key={isPhase2 ? existingDraft?.id ?? "phase2-new" : hydratedGeneralDocumentId || "general-vat-new"} initialRows={isPhase2 ? initialInvoiceRows : invoiceRows} initialAdjustments={isPhase2 ? initialAdjustmentInputs : adjustmentInputs} initialTableSettings={tableSettings} currency={currency} onTotalsChange={setTotals} onRowsChange={setInvoiceRows} onTableSettingsChange={setTableSettings} onAdjustmentsChange={setAdjustmentInputs} phase2TaxMode={isPhase2} onPhase2TaxStateChange={isPhase2 ? setTaxState : undefined} />
        </StructuredBuilderSection>
      </div>

      <StructuredBuilderSection title="Terms & notes">
        <div className="ui-v2-builder-support-grid ui-v2-builder-support-grid--rich-text">
          <div className="ui-v2-builder-rich-text">
            <div className="ui-v2-builder-rich-text__heading"><h3>Terms & conditions</h3></div>
            <RichTextEditor
              className="ui-v2-document-rich-editor"
              label="Terms & conditions"
              value={commercialTerms}
              onChange={setCommercialTerms}
              minRows={7}
              showHeader={false}
              compactLimits
              placeholder="Add terms and conditions."
            />
          </div>
          <div className="ui-v2-builder-rich-text">
            <div className="ui-v2-builder-rich-text__heading"><h3>Additional notes</h3></div>
            <RichTextEditor
              className="ui-v2-document-rich-editor"
              label="Additional notes"
              value={notes}
              onChange={setNotes}
              minRows={7}
              showHeader={false}
              compactLimits
              placeholder="Add an optional note."
            />
          </div>
        </div>
      </StructuredBuilderSection>

      {optional.has("attachments") ? (
        <StructuredBuilderSection title="Attachments" collapsible defaultOpen={false} compact>
          <AttachmentsPanel compact document={generalServerDraft.document} productionMode={!isPhase2 && generalServerDraft.productionMode} />
        </StructuredBuilderSection>
      ) : null}

      {isPhase2 && phase2Readiness ? (
        <section className="ui-v2-phase2-builder-readiness" data-ready={phase2Readiness.ready ? "true" : "false"} aria-live="polite">
          <div className="ui-v2-phase2-builder-readiness__head">
            <span className="ui-v2-phase2-builder-readiness__icon">{phase2Readiness.ready ? <BadgeCheck size={17} /> : <AlertTriangle size={17} />}</span>
            <div><span>Phase 2 readiness</span><strong>{phase2Readiness.ready ? readinessLabel : `${phase2Readiness.issues.length} item${phase2Readiness.issues.length === 1 ? "" : "s"} need attention`}</strong></div>
            <PrototypeStatus tone={phase2Readiness.ready ? "success" : "warning"}>{phase2Readiness.checksPassed} / {phase2Readiness.checksTotal}</PrototypeStatus>
          </div>
          {phase2Readiness.ready ? (
            <div className="ui-v2-phase2-builder-readiness__ready">
              <ShieldCheck size={15} />
              <span>{profile === "Standard" ? `Buyer, seller and ${issuingUnit?.name ?? "EGS"} context are ready for clearance.` : `${issuingUnit?.name ?? "EGS"} is ready to issue this simplified invoice and place it in the reporting queue.`}</span>
            </div>
          ) : (
            <div className="ui-v2-phase2-builder-readiness__issues">
              {phase2Readiness.issues.map((issue) => (
                <button type="button" key={issue.id} onClick={() => focusReadinessTarget(issue.targetId)}>
                  <span><strong>{issue.label}</strong><small>{issue.detail}</small></span><ArrowRight size={14} />
                </button>
              ))}
            </div>
          )}
        </section>
      ) : config.compliance ? (
        <ReadinessStrip
          title={contentReady ? `Ready for ${config.compliance.toLowerCase()}` : "Requires attention"}
          detail={contentReady ? !phase2PrimaryAllowed ? `Document data is complete. ${phase2PrimaryRequirement ?? "Additional permission"} is required to continue.` : `Required invoice data is complete for ${config.compliance.toLowerCase()}.` : "Complete the required invoice details and items."}
          metric={`${readinessChecks} / ${readinessTotal} checks`}
          tone={contentReady ? "success" : "warning"}
          compact
        />
      ) : null}
    </StructuredDocumentBuilderShell>
  );
}
