import { localDateTimeInput, saudiDateInput } from "./invoiceTime";
import { AlertTriangle, ArrowRight, BadgeCheck, Building2, Monitor, ShieldCheck, UserRound } from "lucide-react";
import { useEffect, useMemo, useState } from "react";

import { BuilderAddDetails } from "../../workspace/components/BuilderAdaptiveControls";
import { useBuilderOptionalDetails } from "../../workspace/components/BuilderAdaptiveControls.helpers";
import { AttachmentsPanel, OutputPreferences, PartySelector, ReadinessStrip } from "../../workspace/components/BuilderShared";
import PreservedInvoiceItemTable, { type InvoiceTableSettings, type Phase2InvoiceTaxState, type PreservedInvoiceAdjustmentSeed, type PreservedInvoiceItemSeed, type PreservedInvoiceItemTotals } from "../../workspace/components/PreservedInvoiceItemTable";
import PrototypeField from "../../workspace/components/PrototypeField";
import PrototypeStatus from "../../workspace/components/PrototypeStatus";
import StructuredBuilderSection from "../../workspace/components/StructuredBuilderSection";
import StructuredDocumentBuilderShell from "../../workspace/components/StructuredDocumentBuilderShell";
import type { Phase2DevicePrototypeData } from "../../workspace/features/phase2/phase2DeviceLifecycle";
import { EMPTY_PHASE2_TRANSACTION_FLAGS, getEligiblePhase2InvoicingUnits, getPhase2InvoiceReadiness } from "../../workspace/features/phase2/phase2InvoiceReadiness";
import { getPhase2IssuingBranch, type Phase2IssuingStructureData } from "../../workspace/features/phase2/phase2IssuingStructure";
import type { Phase2EInvoice, Phase2InvoiceDocumentTypeCode, Phase2InvoiceProfile, Phase2InvoiceTransactionFlags, Phase2Party, Phase2PrepaymentReference } from "../../workspace/features/phase2/types";
import RichTextEditor from "../../shared/components/RichTextEditor";
import type { BuilderOutputPreferencesController } from "../documents/server";
import type { DocumentOutputPreferenceInput } from "../documents/types";

export type Phase2ProductionTaxInvoiceVariant = "zatca-b2b" | "zatca-b2c" | "zatca-prepayment-b2b" | "zatca-prepayment-b2c" | "zatca-b2b-credit" | "zatca-b2c-credit" | "zatca-b2b-debit" | "zatca-b2c-debit";

export type Phase2TaxInvoiceSubmitPayload = {
  existingInvoiceId?: string;
  variant: Phase2ProductionTaxInvoiceVariant;
  profile: Phase2InvoiceProfile;
  documentTypeCode: Phase2InvoiceDocumentTypeCode;
  prepayment: boolean;
  issueDate: string;
  dueDate: string;
  supplyDate?: string;
  supplyEndDate?: string;
  transactionCompletedAt?: string;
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
  correctionReason?: string;
  sourceDocumentId?: string;
  sourceDocumentNumber?: string;
  outputPreference: DocumentOutputPreferenceInput;
};

type Props = {
  variant: Phase2ProductionTaxInvoiceVariant;
  autosaveScope?: string;
  onBack: () => void;
  phase2PrimaryAllowed?: boolean;
  phase2PrimaryRequirement?: string;
  phase2IssuingStructure?: Phase2IssuingStructureData;
  phase2DeviceData?: Phase2DevicePrototypeData;
  phase2Parties?: Phase2Party[];
  phase2SellersByUnit?: Record<string, Phase2Party>;
  phase2Invoices?: Phase2EInvoice[];
  existingPhase2Invoice?: Phase2EInvoice;
  onPhase2DraftSave?: (payload: Phase2TaxInvoiceSubmitPayload) => string | void | Promise<string | void>;
  onPhase2Submit?: (payload: Phase2TaxInvoiceSubmitPayload) => void | Promise<void>;
  phase2PrimaryLabel?: string;
  outputPreferences: BuilderOutputPreferencesController;
};

const configs = {
  "zatca-b2b": { title: "Standard Tax Invoice", context: "Standard · Clearance · Phase 2", compliance: "Clearance", profile: "Standard", customerLabel: "Buyer", primaryLabel: "Finalize for clearance", documentTypeCode: "388", prepayment: false, correction: false },
  "zatca-b2c": { title: "Simplified Tax Invoice", context: "Simplified · Reporting · Phase 2", compliance: "Reporting", profile: "Simplified", customerLabel: "Customer", primaryLabel: "Issue & queue reporting", documentTypeCode: "388", prepayment: false, correction: false },
  "zatca-prepayment-b2b": { title: "Prepayment Tax Invoice", context: "Standard · Prepayment · Clearance · Phase 2", compliance: "Clearance", profile: "Standard", customerLabel: "Buyer", primaryLabel: "Validate prepayment invoice", documentTypeCode: "386", prepayment: true, correction: false },
  "zatca-prepayment-b2c": { title: "Simplified Prepayment Tax Invoice", context: "Simplified · Prepayment · Reporting · Phase 2", compliance: "Reporting", profile: "Simplified", customerLabel: "Customer", primaryLabel: "Validate prepayment invoice", documentTypeCode: "386", prepayment: true, correction: false },
  "zatca-b2b-credit": { title: "Standard Credit Note", context: "Standard · Credit note · Clearance · Phase 2", compliance: "Clearance", profile: "Standard", customerLabel: "Buyer", primaryLabel: "Validate credit note", documentTypeCode: "381", prepayment: false, correction: true },
  "zatca-b2c-credit": { title: "Simplified Credit Note", context: "Simplified · Credit note · Reporting · Phase 2", compliance: "Reporting", profile: "Simplified", customerLabel: "Customer", primaryLabel: "Validate credit note", documentTypeCode: "381", prepayment: false, correction: true },
  "zatca-b2b-debit": { title: "Standard Debit Note", context: "Standard · Debit note · Clearance · Phase 2", compliance: "Clearance", profile: "Standard", customerLabel: "Buyer", primaryLabel: "Validate debit note", documentTypeCode: "383", prepayment: false, correction: true },
  "zatca-b2c-debit": { title: "Simplified Debit Note", context: "Simplified · Debit note · Reporting · Phase 2", compliance: "Reporting", profile: "Simplified", customerLabel: "Customer", primaryLabel: "Validate debit note", documentTypeCode: "383", prepayment: false, correction: true },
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
    discountType: line.discountType, unitType: line.unitCode,
    vatRate: line.rate, taxCategory: line.category,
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

export default function Phase2ProductionTaxInvoiceEditor({
  variant,
  autosaveScope,
  onBack,
  phase2PrimaryAllowed = true,
  phase2PrimaryRequirement,
  phase2IssuingStructure,
  phase2DeviceData,
  phase2Parties = [],
  phase2SellersByUnit = {},
  phase2Invoices = [],
  existingPhase2Invoice,
  onPhase2DraftSave,
  onPhase2Submit,
  phase2PrimaryLabel,
  outputPreferences,
}: Props) {
  const config = configs[variant];
  const isPhase2 = true;
  const profile = config.profile as Phase2InvoiceProfile | null;
  const existingDraft = isPhase2 && existingPhase2Invoice?.documentStatus === "Draft" ? existingPhase2Invoice : undefined;
  const [tableKey] = useState(existingDraft?.id ?? "phase2-new");
  const [draftRecordId, setDraftRecordId] = useState(existingDraft?.id ?? "");
  const [number, setNumber] = useState("");
  const [issueDate, setIssueDate] = useState(() => phase2DateInputValue(existingDraft?.issueDate) || saudiDateInput());
  const [supplyDate, setSupplyDate] = useState(() => phase2DateInputValue(existingDraft?.supplyDate) || saudiDateInput());
  const [supplyEndDate, setSupplyEndDate] = useState(() => phase2DateInputValue(existingDraft?.supplyEndDate));
  const [todaySaudi, setTodaySaudi] = useState(() => saudiDateInput());
  useEffect(() => { const timer = window.setInterval(() => setTodaySaudi(saudiDateInput()), 60_000); return () => window.clearInterval(timer); }, []);
  const [transactionCompletedAt, setTransactionCompletedAt] = useState(() => localDateTimeInput(existingDraft?.transactionCompletedAt));
  const [dueDate, setDueDate] = useState(() => phase2DateInputValue(existingDraft?.dueDate));
  const [currency, setCurrency] = useState(existingDraft?.currency ?? "SAR");
  const [exchangeRate, setExchangeRate] = useState(existingDraft?.exchangeRate ?? 0);
  const [reference, setReference] = useState(existingDraft?.reference ?? "");
  const [paymentMeansCode, setPaymentMeansCode] = useState<"1" | "10" | "30" | "42" | "48">(() => existingDraft?.paymentMeansCode ?? (config.profile === "Simplified" ? "10" : "30"));
  const [customer, setCustomer] = useState(existingDraft?.partyId ?? "");
  const [transactionFlags, setTransactionFlags] = useState<Phase2InvoiceTransactionFlags>(() => ({ ...EMPTY_PHASE2_TRANSACTION_FLAGS, ...(existingDraft?.transactionFlags ?? {}) }));
  const defaultIssuingBranch = phase2IssuingStructure?.branches.find((branch) => branch.isDefault && branch.status === "Active") ?? phase2IssuingStructure?.branches.find((branch) => branch.status === "Active");
  const [issuingBranchId, setIssuingBranchId] = useState(existingDraft?.draftContext?.branchId ?? defaultIssuingBranch?.id ?? "");
  const issuingBranch = phase2IssuingStructure ? getPhase2IssuingBranch(phase2IssuingStructure, issuingBranchId) : undefined;
  const eligibleUnits = useMemo(() => getEligiblePhase2InvoicingUnits(phase2DeviceData, issuingBranch?.id ?? ""), [issuingBranch?.id, phase2DeviceData]);
  const [issuingUnitId, setIssuingUnitId] = useState(existingDraft?.draftContext?.deviceId ?? "");
  const issuingUnit = eligibleUnits.find((unit) => unit.id === issuingUnitId) ?? eligibleUnits[0];
  const phase2Seller = issuingUnit ? phase2SellersByUnit[issuingUnit.id] : undefined;
  const [feedback, setFeedback] = useState("");
  const [feedbackTone, setFeedbackTone] = useState<"success" | "warning">("success");
  const [commercialTerms, setCommercialTerms] = useState(existingDraft?.terms ?? "");
  const [notes, setNotes] = useState(existingDraft?.notes ?? "");
  const [correctionReason, setCorrectionReason] = useState(existingDraft?.adjustmentReasonReference ?? "");
  const sourceDocumentId = existingDraft?.relatedInvoiceId ?? existingDraft?.billingReferences?.[0]?.invoiceId ?? "";
  const sourceDocumentNumber = existingDraft?.billingReferences?.[0]?.invoiceId ?? "";
  const isCorrection = config.correction;
  const [totals, setTotals] = useState<PreservedInvoiceItemTotals>({ subtotal: 0, vat: 0, adjustments: 0, total: 0 });
  const initialInvoiceRows = useMemo(() => rowsFromPhase2Invoice(existingDraft), [existingDraft]);
  const initialAdjustmentInputs = useMemo<PreservedInvoiceAdjustmentSeed[]>(() => existingDraft?.draftAdjustmentInputs?.map((item) => ({ ...item })) ?? [], [existingDraft]);
  const [invoiceRows, setInvoiceRows] = useState<PreservedInvoiceItemSeed[]>(initialInvoiceRows);
  const [tableSettings, setTableSettings] = useState<InvoiceTableSettings>({
    quantityLabel: existingDraft?.tableSettings?.quantityLabel ?? String(initialInvoiceRows[0]?.unitType ?? initialInvoiceRows[0]?.unit_type ?? "Qty"),
    priceLabel: existingDraft?.tableSettings?.priceLabel ?? "Rate",
  });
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
    supplyEndDate,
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
  }) : undefined, [buyer, completeLineCount, config.documentTypeCode, currency, dueDate, exchangeRate, invoiceRows.length, issueDate, issuingBranch, issuingUnit, phase2IssuingStructure, prepaymentReady, profile, selectedPrepaymentTotal, supplyDate, supplyEndDate, taxState, totals.total, transactionFlags]);

  const customerReady = Boolean(customer);
  const generalContentReady = Boolean(number.trim() && issueDate && customerReady && totals.total > 0 && !dueDateError);
  const contentReady = isPhase2 ? Boolean(phase2Readiness?.ready) : generalContentReady;
  const readinessChecks = isPhase2 ? phase2Readiness?.checksPassed ?? 0 : [Boolean(number.trim()), Boolean(issueDate), customerReady, totals.total > 0, !dueDateError].filter(Boolean).length;
  const readinessTotal = isPhase2 ? phase2Readiness?.checksTotal ?? 10 : 5;
  const readinessLabel = profile === "Simplified" ? "Ready to issue" : "Ready for clearance";
  const activeTransactionFlags = Object.entries(transactionFlags).filter(([, enabled]) => enabled).length;

  function setTransactionFlag(key: keyof Phase2InvoiceTransactionFlags, enabled: boolean) {
    setTransactionFlags((current) => ({ ...current, [key]: enabled }));
  }

  function runAction(message: string, requireReady = false) {
    if (requireReady && !contentReady) {
      setFeedbackTone("warning");
      setFeedback(isPhase2 ? "Resolve the readiness items before continuing." : "Complete the required invoice details and items before continuing.");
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
      variant,
      profile,
      documentTypeCode: config.documentTypeCode,
      prepayment: config.prepayment,
      issueDate,
      dueDate: dueDate || issueDate,
      transactionCompletedAt: transactionCompletedAt ? new Date(transactionCompletedAt).toISOString() : undefined,
      supplyDate: transactionFlags.summary || !config.prepayment && profile === "Standard" ? supplyDate : optional.has("supply-date") ? supplyDate : undefined,
      supplyEndDate: transactionFlags.summary ? supplyEndDate : undefined,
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
      correctionReason: isCorrection ? correctionReason.trim() : undefined,
      sourceDocumentId: isCorrection ? sourceDocumentId : undefined,
      sourceDocumentNumber: isCorrection ? sourceDocumentNumber : undefined,
      outputPreference: outputPreferences.toApiInput(),
    };
  }

  async function savePhase2Draft(automatic = false) {
    try {
      const payload = buildPhase2Payload();
      if (!payload || !onPhase2DraftSave) return null;
      const savedId = await onPhase2DraftSave?.(payload);
      if (typeof savedId === "string") setDraftRecordId(savedId);
      setFeedbackTone("success");
      setFeedback(automatic ? "" : "Draft saved to the Phase 2 server workspace. Validation and ZATCA submission remain separate controlled steps.");
      return savedId ?? null;
    } catch (error) {
      setFeedbackTone("warning");
      setFeedback(error instanceof Error ? error.message : "The Phase 2 draft could not be saved.");
      return null;
    }
  }

  async function submitPhase2Invoice() {
    if (!isPhase2 || !profile || !config.documentTypeCode || !issuingBranch || !issuingUnit || !phase2Readiness?.ready) {
      runAction("Resolve the readiness items before continuing.", true);
      return;
    }
    if (!phase2PrimaryAllowed) {
      setFeedbackTone("warning");
      setFeedback(`Requires ${phase2PrimaryRequirement ?? "additional permission"}.`);
      return;
    }
    if (isCorrection && (!sourceDocumentId || !correctionReason.trim())) {
      setFeedbackTone("warning");
      setFeedback(!sourceDocumentId ? "The server correction draft is missing its immutable source invoice reference." : "Enter the business reason for this credit/debit note before validation.");
      return;
    }
    try {
      const payload = buildPhase2Payload();
      if (!payload) return;
      await onPhase2Submit?.(payload);
    } catch (error) {
      setFeedbackTone("warning");
      setFeedback(error instanceof Error ? error.message : "The controlled Phase 2 action could not be queued.");
    }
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
        autosaveEnabled: Boolean(onPhase2DraftSave),
        autosaveReady: !outputPreferences.validationMessage && !outputPreferences.locked,
        autosaveScope: autosaveScope ?? variant,
        mode: isPhase2 ? "zatca" : "general",
        savedLabel: isPhase2 ? "Draft" : "Editable",
        readinessLabel: isPhase2 && contentReady ? readinessLabel : undefined,
        primaryLabel: phase2PrimaryLabel ?? config.primaryLabel,
        onSave: (options) => savePhase2Draft(options?.automatic),
        onPreview: () => runAction("PDF preview remains locked until accepted ZATCA evidence is available.", true),
        onPrimary: () => void submitPhase2Invoice(),
        primaryDisabled: isPhase2 && !phase2PrimaryAllowed,
        primaryTitle: isPhase2 && !phase2PrimaryAllowed ? `Requires ${phase2PrimaryRequirement ?? "additional permission"}.` : undefined,
      }}
    >
      {isPhase2 ? (
        <div className="ui-v2-phase2-invoice-lane" data-profile={profile?.toLowerCase()}>
          <span className="ui-v2-phase2-invoice-lane__icon"><ShieldCheck size={17} /></span>
          <div className="ui-v2-phase2-invoice-lane__copy">
            <span>{config.title}</span>
            <strong>{isCorrection ? (profile === "Standard" ? "Linked correction · clearance required" : "Linked correction · reporting required") : profile === "Standard" ? "Clearance before issue" : "Issue now · report within 24 hours"}</strong>
          </div>
          <div className="ui-v2-phase2-invoice-lane__meta">
            <PrototypeStatus tone="neutral">Production</PrototypeStatus>
            <small>{isCorrection ? "The original invoice remains immutable; this new note receives its own UUID/hash/ICV when submitted." : profile === "Standard" ? "Final document is shared only after clearance." : "The issued XML enters the reporting queue immediately."}</small>
          </div>
        </div>
      ) : null}

      <div id={isPhase2 ? "phase2-invoice-details" : undefined}>
        <StructuredBuilderSection title="Invoice details">
          <div className="ui-v2-form-grid ui-v2-builder-field-grid ui-v2-builder-field-grid--invoice-details">
            {isPhase2 ? (
              <PrototypeField className="ui-v2-col-3" label="Invoice number" value="Assigned when finalized" readOnly help="The authoritative number and counter are assigned by the issuance service." />
            ) : (
              <PrototypeField className="ui-v2-col-3" label="Invoice number" value={number} onChange={(event) => setNumber(event.target.value)} placeholder="Auto-generated" required />
            )}
            <PrototypeField className="ui-v2-col-3" label="Issue date" type="date" max={todaySaudi} value={issueDate} onChange={(event) => setIssueDate(event.target.value)} help={isPhase2 ? "Issue date uses Saudi time. The service records the issue time automatically. Use supply date for an earlier transaction." : undefined} required />
            <PrototypeField className="ui-v2-col-3" label="Due date" type="date" value={dueDate} onChange={(event) => setDueDate(event.target.value)} error={dueDateError || undefined} />
            <PrototypeField className="ui-v2-col-3" label="Currency" kind="select" value={currency} onChange={(event) => { setCurrency(event.target.value); if (event.target.value === "SAR") setExchangeRate(0); }} options={isPhase2 ? [{ label: "SAR — Saudi Riyal", value: "SAR" }] : [{ label: "SAR — Saudi Riyal", value: "SAR" }, { label: "USD — US Dollar", value: "USD" }]} required />
            <PrototypeField className="ui-v2-col-6" label="Reference / PO" value={reference} onChange={(event) => setReference(event.target.value)} />
            {isCorrection ? <PrototypeField className="ui-v2-col-6" label="Original invoice reference" value={sourceDocumentNumber || sourceDocumentId || "Server reference unavailable"} readOnly help="Locked from the authoritative source invoice; it cannot be replaced in this correction draft." /> : null}
            {isCorrection ? <PrototypeField className="ui-v2-col-6" label="Correction reason" value={correctionReason} onChange={(event) => setCorrectionReason(event.target.value)} placeholder="Why this invoice is being adjusted" required help="Required for the ZATCA credit/debit note billing reference." /> : null}
            {currency !== "SAR" && isPhase2 ? <PrototypeField className="ui-v2-col-3" label="SAR exchange rate" type="number" min="0.000001" step="0.000001" value={exchangeRate || ""} onChange={(event) => setExchangeRate(Number(event.target.value) || 0)} help={exchangeRate > 0 ? `VAT in SAR ≈ ${(totals.vat * exchangeRate).toFixed(2)}` : "Foreign-currency Phase 2 issuance is unavailable. Select SAR."} required /> : null}
            {profile === "Simplified" ? <PrototypeField className="ui-v2-col-6" label="Transaction completed at (optional)" type="datetime-local" value={transactionCompletedAt} onChange={e => setTransactionCompletedAt(e.target.value)} help="For a delayed or downtime transaction, enter its actual completion time in your device's timezone. The 24-hour reporting deadline keeps that original time." /> : null}
            {transactionFlags.summary || !config.prepayment && profile === "Standard" || optional.has("supply-date") ? <PrototypeField className="ui-v2-col-3" label={transactionFlags.summary ? "Supply start date" : "Supply date"} type="date" max={todaySaudi} value={supplyDate} onChange={(event) => setSupplyDate(event.target.value)} required={transactionFlags.summary || profile === "Standard"} help="Actual supply date; it may precede the invoice issue date." /> : null}
            {transactionFlags.summary ? <PrototypeField className="ui-v2-col-3" label="Supply end date" type="date" min={supplyDate} max={todaySaudi} value={supplyEndDate} onChange={event=>setSupplyEndDate(event.target.value)} required /> : null}
            {isPhase2 ? <PrototypeField className="ui-v2-col-3" label="Payment means" kind="select" value={paymentMeansCode} onChange={(event) => setPaymentMeansCode(event.target.value as typeof paymentMeansCode)} options={[{ label: "Cash", value: "10" }, { label: "Credit", value: "30" }, { label: "Bank account", value: "42" }, { label: "Bank card", value: "48" }, { label: "Other", value: "1" }]} /> : null}
          </div>
          <BuilderAddDetails
            activeKeys={optional.activeKeys}
            onToggle={optional.onToggle}
            items={[
              ...(!config.prepayment && profile === "Standard" ? [] : [{ key: "supply-date", label: "Supply date", group: "Commercial" }]),
              ...(isPhase2 ? [{ key: "zatca-scenario", label: "Special tax scenario", group: "Tax & compliance" }] : []),
              ...(isPhase2 && !config.prepayment && !isCorrection ? [{ key: "prepayments", label: "Apply prepayments", group: "Payment" }] : []),
              { key: "attachments", label: "Attachments", group: "Document" },
              { key: "output", label: "Output preferences", group: "Advanced" },
            ]}
          />
          {optional.has("output") ? <div className="ui-v2-builder-optional-fields"><OutputPreferences controller={outputPreferences} /></div> : null}
          {!isCorrection && eligiblePrepayments.length > 0 && !optional.has("prepayments") ? <button type="button" className="ui-v2-phase2-prepayment-hint" onClick={() => optional.onToggle("prepayments", true)}><ShieldCheck size={14} /><span><strong>{eligiblePrepayments.length} eligible prepayment invoice{eligiblePrepayments.length === 1 ? "" : "s"}</strong><small>Apply an advance payment to this final invoice while retaining the source invoice reference.</small></span><ArrowRight size={14} /></button> : null}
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
                <label><input type="checkbox" checked={transactionFlags.nominal} disabled={!transactionFlags.nominal} onChange={(event) => setTransactionFlag("nominal", event.target.checked)} /><span><strong>Nominal supply</strong><small>Submission support for nominal supplies is not available yet.</small></span></label>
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
              <PartySelector type="business" label="Seller" value={phase2Seller?.id ?? ""} onChange={() => undefined} options={[{ value: phase2Seller?.id ?? "", name: phase2Seller?.displayName ?? "Seller unavailable", meta: phase2Seller?.vatNumber ? `VAT ${phase2Seller.vatNumber}` : "Authoritative seller master" }]} compact />
              <PartySelector label={config.customerLabel} value={customer} onChange={setCustomer} options={phase2CustomerOptions} compact />
            </div>
          )}
        </StructuredBuilderSection>
      </div>

      <div id={isPhase2 ? "phase2-items" : undefined}>
        <StructuredBuilderSection title="Items" className="ui-v2-builder-section--items">
          <PreservedInvoiceItemTable key={tableKey} initialRows={isPhase2 ? initialInvoiceRows : invoiceRows} initialAdjustments={isPhase2 ? initialAdjustmentInputs : adjustmentInputs} initialTableSettings={tableSettings} restoreColumnWidths={false} currency={currency} onTotalsChange={setTotals} onRowsChange={setInvoiceRows} onTableSettingsChange={setTableSettings} onAdjustmentsChange={setAdjustmentInputs} phase2TaxMode={isPhase2} onPhase2TaxStateChange={isPhase2 ? setTaxState : undefined} />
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
          <AttachmentsPanel compact />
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
