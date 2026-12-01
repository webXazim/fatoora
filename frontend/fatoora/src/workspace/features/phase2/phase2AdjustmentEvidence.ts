type Phase2AdjustmentVariant = "credit-note" | "debit-note";
import type {
  Phase2AdjustmentEvidenceCategory,
  Phase2AdjustmentEvidencePolicyLevel,
  Phase2AdjustmentEvidenceRecord,
} from "./types";

export type Phase2AdjustmentReasonOption = {
  value: string;
  label: string;
  appliesTo: "both" | "credit" | "debit";
  policy: Phase2AdjustmentEvidencePolicyLevel;
  policyDetail: string;
  suggestedEvidence: Phase2AdjustmentEvidenceCategory[];
};

export const phase2AdjustmentReasonOptions: Phase2AdjustmentReasonOption[] = [
  { value: "supply-cancelled", label: "Supply cancelled / terminated", appliesTo: "credit", policy: "Required internally", policyDetail: "Retain the cancellation, termination or equivalent commercial evidence used to support the reduction.", suggestedEvidence: ["Cancellation / termination document", "Customer correspondence", "Internal approval"] },
  { value: "goods-returned", label: "Goods returned", appliesTo: "credit", policy: "Required internally", policyDetail: "Retain return / receiving evidence that connects the returned goods to the original supply.", suggestedEvidence: ["Return receipt", "Delivery / return document", "Customer acknowledgement"] },
  { value: "services-refunded", label: "Services refunded / reversed", appliesTo: "credit", policy: "Recommended", policyDetail: "Retain customer acknowledgement, refund evidence or an approval explaining the service reversal.", suggestedEvidence: ["Customer acknowledgement", "Customer correspondence", "Internal approval"] },
  { value: "price-reduction", label: "Price reduction", appliesTo: "credit", policy: "Recommended", policyDetail: "Retain the approval, contract change or correspondence supporting the reduced price.", suggestedEvidence: ["Price-change approval", "Contract / addendum", "Customer correspondence"] },
  { value: "post-sale-discount", label: "Additional discount after sale", appliesTo: "credit", policy: "Recommended", policyDetail: "Retain discount approval or correspondence that identifies the commercial basis of the adjustment.", suggestedEvidence: ["Discount approval", "Customer correspondence", "Internal approval"] },
  { value: "price-increase", label: "Price increase / underbilling", appliesTo: "debit", policy: "Recommended", policyDetail: "Retain the approval, contract basis or correspondence supporting the additional charge.", suggestedEvidence: ["Price-change approval", "Contract / addendum", "Internal approval"] },
  { value: "quantity-correction", label: "Quantity correction", appliesTo: "both", policy: "Recommended", policyDetail: "Retain delivery, return or measurement evidence when it materially supports the corrected quantity.", suggestedEvidence: ["Delivery / return document", "Customer acknowledgement", "Other"] },
  { value: "material-change", label: "Material change to supply", appliesTo: "both", policy: "Recommended", policyDetail: "Retain the contract, approval or correspondence that explains the changed supply terms.", suggestedEvidence: ["Contract / addendum", "Internal approval", "Customer correspondence"] },
  { value: "vat-correction", label: "Tax / VAT correction", appliesTo: "both", policy: "Required internally", policyDetail: "Retain the tax review or approval that explains why the VAT treatment is being corrected.", suggestedEvidence: ["Internal approval", "Tax review", "Other"] },
  { value: "commercial-adjustment", label: "Commercial adjustment", appliesTo: "both", policy: "Recommended", policyDetail: "Retain a reference, approval or correspondence that provides an auditable business basis for the adjustment.", suggestedEvidence: ["Internal approval", "Customer correspondence", "Contract / addendum"] },
  { value: "other", label: "Other permitted adjustment", appliesTo: "both", policy: "Recommended", policyDetail: "Use a specific explanation and retain supporting evidence when available. Do not use this as a generic reason without detail.", suggestedEvidence: ["Other", "Internal approval", "Customer correspondence"] },
];

export const phase2AdjustmentEvidenceCategories: Phase2AdjustmentEvidenceCategory[] = [
  "Return receipt",
  "Customer acknowledgement",
  "Cancellation / termination document",
  "Price-change approval",
  "Discount approval",
  "Contract / addendum",
  "Delivery / return document",
  "Internal approval",
  "Customer correspondence",
  "Tax review",
  "Other",
];

export function getPhase2AdjustmentReasonOptions(variant: Phase2AdjustmentVariant) {
  const lane = variant === "credit-note" ? "credit" : "debit";
  return phase2AdjustmentReasonOptions.filter((option) => option.appliesTo === "both" || option.appliesTo === lane);
}

export function normalizePhase2AdjustmentReasonCode(value: string | undefined, variant: Phase2AdjustmentVariant) {
  if (!value) return "";
  if (phase2AdjustmentReasonOptions.some((option) => option.value === value)) return value;
  const normalized = value.trim().toLowerCase().replace(/[\s_]+/g, "-");
  const aliases: Record<string, string> = {
    commercial: "commercial-adjustment",
    "commercial-adjustment": "commercial-adjustment",
    return: "goods-returned",
    "return-of-goods": "goods-returned",
    "goods-returned": "goods-returned",
    price: variant === "credit-note" ? "price-reduction" : "price-increase",
    "price-correction": variant === "credit-note" ? "price-reduction" : "price-increase",
    "vat-correction": "vat-correction",
    other: "other",
  };
  return aliases[normalized] ?? "other";
}

export function getPhase2AdjustmentEvidencePolicy(reasonCode?: string) {
  return phase2AdjustmentReasonOptions.find((option) => option.value === reasonCode) ?? {
    value: "",
    label: "Adjustment reason",
    appliesTo: "both" as const,
    policy: "Recommended" as const,
    policyDetail: "Retain documentation supporting this adjustment for business, tax and audit purposes.",
    suggestedEvidence: [] as Phase2AdjustmentEvidenceCategory[],
  };
}

export function phase2EvidencePolicyMet(reasonCode: string | undefined, evidence: Phase2AdjustmentEvidenceRecord[]) {
  const policy = getPhase2AdjustmentEvidencePolicy(reasonCode);
  return policy.policy !== "Required internally" || evidence.length > 0;
}

export function freezePhase2AdjustmentEvidence(
  evidence: Phase2AdjustmentEvidenceRecord[],
  nowIso: string,
  reasonCode: string,
  sourceInvoiceIds: string[],
) {
  return evidence.map((record) => ({
    ...record,
    state: "Retained" as const,
    retentionScope: "Issuance snapshot" as const,
    retainedAt: record.retainedAt ?? nowIso,
    reasonCodeSnapshot: reasonCode,
    sourceInvoiceIds: [...sourceInvoiceIds],
  }));
}

export function formatPhase2EvidenceBytes(bytes: number) {
  if (!Number.isFinite(bytes) || bytes <= 0) return "0 KB";
  if (bytes < 1024 * 1024) return `${Math.max(1, Math.round(bytes / 1024))} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

export function phase2EvidenceRecordId(prefix = "EVD") {
  return `${prefix}-${Date.now().toString(36).toUpperCase()}-${Math.random().toString(36).slice(2, 6).toUpperCase()}`;
}
