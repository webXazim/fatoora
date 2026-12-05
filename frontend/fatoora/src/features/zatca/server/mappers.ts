import type { BusinessAccount, Document } from "../../documents/types";
import type { Phase2AccountingPrototypeData, Phase2ComplianceStatus, Phase2EInvoice, Phase2PaymentStatus } from "../../../workspace/features/phase2/types";
import type { Phase2DevicePrototypeData, Phase2InvoicingDevice } from "../../../workspace/features/phase2/phase2DeviceLifecycle";
import type { Phase2IssuingBranch, Phase2IssuingStructureData } from "../../../workspace/features/phase2/phase2IssuingStructure";
import type { Phase2IntegrationProfile } from "./types";

function record(value: unknown): Record<string, unknown> {
  return value && typeof value === "object" && !Array.isArray(value) ? value as Record<string, unknown> : {};
}

function text(value: unknown): string {
  return typeof value === "string" ? value.trim() : "";
}

function numberValue(value: unknown): number {
  const parsed = Number(value ?? 0);
  return Number.isFinite(parsed) ? parsed : 0;
}

function firstText(source: Record<string, unknown>, keys: string[]): string {
  for (const key of keys) {
    const value = text(source[key]);
    if (value) return value;
  }
  return "";
}

function slug(value: string): string {
  const normalized = value.toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-+|-+$/g, "");
  return normalized || "unassigned";
}

function documentType(document: Document): string {
  const code = String(document.definition_code || "").toLowerCase();
  if (code === "credit_note") return "Credit Note";
  if (code === "debit_note") return "Debit Note";
  const input = record(document.input_payload);
  const typeCode = firstText(input, ["document_type_code", "documentTypeCode"]);
  if (typeCode === "386" || code.includes("prepayment")) return "Prepayment Tax Invoice";
  return document.definition_name || "VAT Invoice";
}

function complianceStatus(document: Document): Phase2ComplianceStatus {
  const status = String(document.zatca_business_lifecycle?.business_status || document.zatca_business_status || document.zatca_status || "").toLowerCase();
  const clearance = String(document.zatca_clearance_status || "").toLowerCase();
  const reporting = String(document.zatca_reporting_status || "").toLowerCase();
  if (["cleared", "cleared_with_warning", "cleared with warning"].includes(status) || ["cleared", "cleared_with_warning"].includes(clearance)) return "Cleared";
  if (["reported", "reported_with_warning", "reported with warning"].includes(status) || ["reported", "reported_with_warning"].includes(reporting)) return "Reported";
  if (status.includes("reject") || status.includes("warning") || status.includes("attention") || clearance.includes("reject") || reporting.includes("reject")) return "Needs review";
  return "Pending";
}

function paymentStatus(document: Document, balance: number, total: number): Phase2PaymentStatus {
  if (total > 0 && balance <= 0) return "Paid";
  if (balance > 0 && balance < total) return "Partial";
  if (balance > 0 && document.due_date) {
    const due = Date.parse(document.due_date);
    if (Number.isFinite(due) && due < Date.now()) return "Overdue";
  }
  return "Unpaid";
}

function documentStatus(document: Document): Phase2EInvoice["documentStatus"] {
  const raw = String(document.status || "").toLowerCase();
  const compliance = complianceStatus(document);
  if (raw === "draft" || raw.includes("editable")) return "Draft";
  if (compliance === "Needs review") return "Needs attention";
  if (raw.includes("final")) return "Finalized";
  return "Issued";
}

function profileOf(document: Document): Phase2EInvoice["profile"] {
  if (document.invoice_profile === "simplified" || document.phase2_lane === "b2c") return "Simplified";
  return "Standard";
}


function vatCategory(value: unknown): "S" | "Z" | "E" | "O" {
  const normalized = text(value).toLowerCase().replace(/[-\s]+/g, "_");
  if (["z", "zero", "zero_rated", "zerorated"].includes(normalized)) return "Z";
  if (["e", "exempt", "exempted"].includes(normalized)) return "E";
  if (["o", "outside", "outside_scope", "out_of_scope"].includes(normalized)) return "O";
  return "S";
}

function phase2LineSnapshot(document: Document) {
  const input = record(document.input_payload);
  const normalized = record(document.normalized_payload);
  const rawItems = Array.isArray(input.items) ? input.items : Array.isArray(normalized.items) ? normalized.items : [];
  return rawItems.flatMap((value) => {
    const item = record(value);
    const description = firstText(item, ["description", "name", "item_name"]);
    if (!description && !Object.keys(item).length) return [];
    const quantity = numberValue(item.quantity);
    const unitPrice = numberValue(item.unit_price ?? item.unitPrice);
    const discount = numberValue(item.discount_value ?? item.discount ?? item.discount_amount);
    const rate = numberValue(item.vat_rate ?? item.tax_rate ?? item.rate);
    const category = vatCategory(item.vat_category ?? item.tax_category ?? item.category);
    const taxable = numberValue(item.taxable_amount ?? item.taxable ?? Math.max(0, quantity * unitPrice - discount));
    const vat = numberValue(item.tax_amount ?? item.vat ?? taxable * rate / 100);
    return [{
      description, quantity, unitPrice, discount, taxable, vat, rate, category,
      discountType: (text(item.discount_type ?? item.discountType) === "%" ? "%" : "#") as "%" | "#",
      unitCode: firstText(item,["unit_type","unitType","unit_code"]) || undefined,
      reasonCode: firstText(item, ["tax_exemption_reason_code", "reason_code"]) || undefined,
      reasonText: firstText(item, ["tax_exemption_reason", "reason_text"]) || undefined,
    }];
  });
}

function phase2DraftAdjustmentInputs(document: Document) {
  const input = record(document.input_payload);
  if (!Array.isArray(input.adjustments)) return undefined;
  const rows = input.adjustments.flatMap((value) => {
    const item = record(value);
    const type = text(item.type);
    if (!["shipping_charges", "other_charges", "discount"].includes(type)) return [];
    const amountType = text(item.amount_type ?? item.amountType) === "%" ? "%" : "#";
    return [{
      type: type as "shipping_charges" | "other_charges" | "discount",
      amountType: amountType as "%" | "#",
      amount: numberValue(item.amount),
      taxCategory: vatCategory(item.vat_category ?? item.tax_category),
      vatRate: numberValue(item.vat_rate),
      taxExemptionReasonCode: firstText(item, ["tax_exemption_reason_code"]) || "",
      taxExemptionReason: firstText(item, ["tax_exemption_reason"]) || "",
    }];
  });
  return rows.length ? rows : undefined;
}

function phase2AdjustmentSnapshot(document: Document) {
  const input = record(document.input_payload);
  if (!Array.isArray(input.adjustments)) return [];
  return input.adjustments.flatMap((value) => {
    const item = record(value);
    const amount = numberValue(item.amount);
    if (amount <= 0) return [];
    const type = text(item.type);
    const allowance = ["discount", "deduction", "retention", "round_off"].includes(type);
    const rate = numberValue(item.vat_rate);
    return [{
      label: firstText(item, ["label", "reason"]) || type.replace(/_/g, " ") || (allowance ? "Allowance" : "Charge"),
      kind: allowance ? "Allowance" as const : "Charge" as const,
      amount, vat: numberValue(item.tax_amount) || Number((amount * rate / 100).toFixed(2)),
      category: vatCategory(item.vat_category ?? item.tax_category), rate,
      reasonCode: firstText(item, ["tax_exemption_reason_code", "reason_code"]) || undefined,
      reasonText: firstText(item, ["tax_exemption_reason", "reason_text"]) || undefined,
    }];
  });
}

function phase2PrepaymentReferences(document: Document) {
  const input = record(document.input_payload);
  if (!Array.isArray(input.prepayment_references)) return [];
  return input.prepayment_references.flatMap((value) => {
    const item = record(value);
    const invoiceId = firstText(item, ["invoice_id", "invoiceId"]);
    if (!invoiceId) return [];
    return [{
      invoiceId, issueDate: firstText(item, ["issue_date", "issueDate"]), issueTime: firstText(item, ["issue_time", "issueTime"]) || undefined,
      documentTypeCode: "386" as const, amountApplied: numberValue(item.amount_applied ?? item.amountApplied),
      taxableApplied: numberValue(item.taxable_applied ?? item.taxableApplied), vatApplied: numberValue(item.vat_applied ?? item.vatApplied),
    }];
  });
}

function partyName(document: Document): string {
  if (document.buyer_party_name) return document.buyer_party_name;
  const payload = record(document.input_payload);
  const buyer = record(payload.buyer);
  return firstText(buyer, ["name", "legal_name", "display_name"]) || firstText(payload, ["buyer_name", "customer_name"]) || "—";
}

export function mapDocumentToPhase2Invoice(document: Document): Phase2EInvoice {
  const total = numberValue(document.total_amount);
  const paid = numberValue(document.paid_amount);
  const balance = document.outstanding_amount == null ? Math.max(total - paid, 0) : numberValue(document.outstanding_amount);
  const profile = profileOf(document);
  const metadata = record(document.metadata);
  const branchId = firstText(metadata, ["branch_id", "issuing_branch_id"]);
  const deviceId = firstText(metadata, ["device_id", "egs_id", "egs_unit_id"]);

  const input = record(document.input_payload);
  const transactionFlags = record(input.transaction_flags);
  const tableSettings = record(input.table_settings);
  const flags = {
    thirdParty: Boolean(transactionFlags.thirdParty ?? transactionFlags.third_party),
    nominal: Boolean(transactionFlags.nominal),
    export: Boolean(transactionFlags.export),
    summary: Boolean(transactionFlags.summary),
    selfBilled: Boolean(transactionFlags.selfBilled ?? transactionFlags.self_billed),
  };
  const paymentMeans = firstText(input, ["payment_means_code", "paymentMeansCode"]);
  const documentTypeCode = firstText(input, ["document_type_code", "documentTypeCode"]);
  const taxBreakdownRaw = Array.isArray(input.tax_breakdown) ? input.tax_breakdown : [];
  const taxBreakdown = taxBreakdownRaw.map((value) => {
    const row = record(value);
    return {
      category: vatCategory(row.category ?? row.tax_category),
      rate: numberValue(row.rate ?? row.vat_rate),
      taxable: numberValue(row.taxable),
      vat: numberValue(row.vat),
      reasonCode: firstText(row, ["reasonCode", "reason_code", "tax_exemption_reason_code"]) || undefined,
      reasonText: firstText(row, ["reasonText", "reason_text", "tax_exemption_reason"]) || undefined,
    };
  });
  const prepaymentReferences = phase2PrepaymentReferences(document);
  const prepaidAmount = Number(prepaymentReferences.reduce((sum, item) => sum + item.amountApplied, 0).toFixed(2));

  return {
    id: document.id,
    displayId: document.document_number || document.title || document.id,
    type: documentType(document),
    party: partyName(document),
    partyId: document.buyer_party || undefined,
    issueDate: document.issue_date || "",
    dueDate: document.due_date || "",
    supplyDate: firstText(input, ["supply_date"]) || undefined,
    supplyEndDate: firstText(input, ["supply_end_date"]) || undefined,
    transactionCompletedAt: firstText(input, ["transaction_completed_at"]) || undefined,
    currency: document.currency || "SAR",
    exchangeRate: numberValue(input.exchange_rate) || undefined,
    documentTypeCode: ["388", "386", "381", "383"].includes(documentTypeCode) ? documentTypeCode as Phase2EInvoice["documentTypeCode"] : undefined,
    paymentMeansCode: ["1", "10", "30", "42", "48"].includes(paymentMeans) ? paymentMeans as Phase2EInvoice["paymentMeansCode"] : undefined,
    transactionFlags: flags,
    tableSettings: {
      quantityLabel: firstText(tableSettings, ["quantity_label", "quantityLabel"]) || "Qty",
      priceLabel: firstText(tableSettings, ["price_label", "priceLabel"]) || "Rate",
    },
    lineSnapshot: phase2LineSnapshot(document),
    adjustmentSnapshot: phase2AdjustmentSnapshot(document),
    taxBreakdown,
    prepaymentReferences,
    prepaidAmount,
    payableAmount: Number(Math.max(0, total - prepaidAmount).toFixed(2)),
    draftAdjustmentInputs: phase2DraftAdjustmentInputs(document),
    taxable: numberValue(document.subtotal_amount),
    vat: numberValue(document.tax_amount),
    total,
    paid,
    balance,
    profile,
    submissionAction: profile === "Simplified" ? "Reporting" : "Clearance",
    complianceStatus: complianceStatus(document),
    paymentStatus: paymentStatus(document, balance, total),
    accountingStatus: "Pending",
    documentStatus: documentStatus(document),
    draftCreatedAt: document.created_at,
    draftUpdatedAt: document.updated_at,
    reference: firstText(input, ["reference"]) || document.zatca_submission_reference || document.document_number || undefined,
    terms: firstText(input, ["terms"]) || undefined,
    notes: firstText(input, ["notes"]) || undefined,
    relatedInvoiceId: firstText(input, ["reference_invoice_id", "source_document_id"]) || undefined,
    billingReferences: firstText(input, ["reference_invoice_number", "reference_document_number", "billing_reference_id"]) ? [{
      invoiceId: firstText(input, ["reference_invoice_number", "reference_document_number", "billing_reference_id"]),
      issueDate: "",
      documentTypeCode: "388",
    }] : undefined,
    adjustmentReasonReference: firstText(input, ["reason", "note_reason", "correction_reason"]) || undefined,
    finalizedAt: document.finalized_at || undefined,
    issuedAt: document.issued_at || undefined,
    finalizationContext: branchId || deviceId ? {
      environment: "Production",
      deviceId,
      deviceName: deviceId,
      credentialSuffix: "",
      credentialStatus: "Server managed",
      branchId,
      branchName: branchId,
    } : undefined,
  };
}

function readinessReady(profile: Phase2IntegrationProfile): boolean {
  const summary = profile.readiness_summary ?? {};
  if (typeof summary.ready === "boolean") return summary.ready;
  if (typeof summary.is_ready === "boolean") return summary.is_ready;
  const status = String(summary.status || "").toLowerCase();
  return ["ready", "passed", "active", "production_ready"].includes(status);
}

function maskedSuffix(value: string | undefined): string {
  const cleaned = String(value || "").replace(/\s+/g, "");
  if (!cleaned) return "";
  return cleaned.slice(-4);
}

export function phase2ProfileBranchName(profile: Phase2IntegrationProfile): string {
  const metadata = record(profile.metadata);
  return profile.branch_name || firstText(metadata, ["branch_name", "branch", "location_name"]) || "Primary issuing location";
}

export function phase2ProfileBranchId(profile: Phase2IntegrationProfile): string {
  const metadata = record(profile.metadata);
  return profile.issuing_branch || firstText(metadata, ["branch_id", "issuing_branch_id"]) || `branch-${slug(phase2ProfileBranchName(profile))}`;
}

function mapProfileToDevice(profile: Phase2IntegrationProfile): Phase2InvoicingDevice {
  const metadata = record(profile.metadata);
  const ready = readinessReady(profile);
  const production = profile.environment === "production";
  const productionEnabled = Boolean(production && profile.is_active && profile.phase2_enabled && ready);
  const branchName = phase2ProfileBranchName(profile);
  const deviceId = profile.device_id || profile.id;
  const credentialReference = profile.production_csid_reference_masked || profile.production_certificate_reference_masked || profile.certificate_reference_masked;
  const onboarding = String(profile.onboarding_status || "").toLowerCase();
  const verification = ready || onboarding.includes("complete") || onboarding.includes("production") ? "Verified" as const : "Required" as const;
  const status: Phase2InvoicingDevice["status"] = !profile.is_active
    ? "Production unavailable"
    : verification === "Required"
      ? "Verification required"
      : productionEnabled
        ? "Active"
        : "Production unavailable";

  return {
    id: deviceId,
    name: profile.solution_name || profile.display_name || deviceId,
    branchId: phase2ProfileBranchId(profile),
    branch: branchName,
    location: firstText(metadata, ["city", "location", "branch_city"]) || branchName,
    status,
    verification,
    productionEnabled,
    compliancePassed: ready,
    complianceAccess: {
      status: ready ? "Active" : "Not issued",
      issuedAt: profile.onboarded_at || undefined,
      lastCheckedAt: profile.updated_at,
    },
    credential: credentialReference ? {
      id: profile.id,
      suffix: maskedSuffix(credentialReference),
      status: (() => {
        const explicit = String(profile.production_credential_status || "").toLowerCase();
        if (explicit === "revoked") return "Revoked";
        if (explicit === "expired") return "Expired";
        const expires = profile.certificate_expires_at ? new Date(profile.certificate_expires_at).getTime() : Number.NaN;
        if (Number.isFinite(expires) && expires <= Date.now()) return "Expired";
        if (Number.isFinite(expires) && expires <= Date.now() + 30 * 24 * 60 * 60 * 1000) return "Renewal due";
        return productionEnabled ? "Active" : "Pending";
      })(),
      issuedAt: profile.certificate_issued_at || profile.onboarded_at || profile.updated_at || "",
      expiresAt: profile.certificate_expires_at || undefined,
    } : undefined,
    lastZatcaSuccess: undefined,
    createdAt: profile.created_at || "",
  };
}

export function mapProfilesToPhase2Branches(profiles: Phase2IntegrationProfile[], business: BusinessAccount | null): Phase2IssuingBranch[] {
  const byId = new Map<string, Phase2IssuingBranch>();
  for (const profile of profiles) {
    const metadata = record(profile.metadata);
    const id = phase2ProfileBranchId(profile);
    if (byId.has(id)) continue;
    const name = phase2ProfileBranchName(profile);
    const cr = business?.commercial_registration_number || profile.business_commercial_registration_number || "";
    const city = firstText(metadata, ["city", "branch_city"]);
    const street = firstText(metadata, ["street", "street_name"]);
    const district = firstText(metadata, ["district"]);
    const buildingNumber = firstText(metadata, ["building_number"]);
    const postalCode = firstText(metadata, ["postal_code"]);
    const additionalNumber = firstText(metadata, ["additional_number"]);
    const countryCode = firstText(metadata, ["country_code"]) || "SA";
    const address = firstText(metadata, ["address", "registered_address"]) || [street, district, city, postalCode].filter(Boolean).join(", ");
    byId.set(id, {
      id,
      code: firstText(metadata, ["branch_code", "code"]) || name,
      name,
      sellerIdType: "CRN",
      sellerId: cr,
      street,
      district,
      buildingNumber,
      postalCode,
      additionalNumber,
      city,
      countryCode,
      address: address || "Not provided",
      status: profiles.some((candidate) => phase2ProfileBranchId(candidate) === id && candidate.is_active) ? "Active" : "Inactive",
      isDefault: byId.size === 0,
      createdAt: profile.created_at,
      updatedAt: profile.updated_at,
    });
  }
  return [...byId.values()];
}

export function buildPhase2ProductionReadModel(documents: Document[], profiles: Phase2IntegrationProfile[], business: BusinessAccount | null) {
  const businessDocuments = documents.filter((document) => document.metadata?.zatca_compliance_sample !== true && document.metadata?.zatca_compliance_only !== true);
  const invoices = businessDocuments.map(mapDocumentToPhase2Invoice);
  const devices = profiles.map(mapProfileToDevice);
  const branches = mapProfilesToPhase2Branches(profiles, business);
  const metadata = record(business?.metadata);
  const taxpayerAddress = firstText(metadata, ["registered_address", "address"]);
  const accountingData = {
    invoices,
    submissionEvents: [],
    parties: [],
  } as unknown as Phase2AccountingPrototypeData;
  const deviceData: Phase2DevicePrototypeData = { devices, auditEvents: [] };
  const issuingStructure: Phase2IssuingStructureData = {
    taxpayer: {
      businessId: business?.id || "",
      legalName: business?.legal_name || business?.name || "",
      vatNumber: business?.vat_number || "",
      crNumber: business?.commercial_registration_number || "",
      country: firstText(metadata, ["country"]) || "Saudi Arabia",
      currency: business?.default_currency || "SAR",
      registeredAddress: taxpayerAddress || "Not provided",
      status: business?.vat_number ? "Confirmed" : "Needs review",
    },
    branches,
    branchAuditEvents: [],
  };
  return { accountingData, deviceData, issuingStructure };
}


export function selectPhase2OperationsProfile(profiles: Phase2IntegrationProfile[]): Phase2IntegrationProfile | null {
  return profiles.find((profile) => profile.is_active && profile.environment === "production")
    ?? profiles.find((profile) => profile.environment === "production")
    ?? null;
}


export function selectPhase2ProductionSetupProfile(profiles: Phase2IntegrationProfile[], preferredProfileId = "", environment: "production" | "simulation" | "sandbox" = "production"): Phase2IntegrationProfile | null {
  const production = profiles.filter((profile) => String(profile.environment || "").toLowerCase() === environment);
  if (!production.length) return null;
  const preferred = production.find((profile) => profile.id === preferredProfileId);
  if (preferred) return preferred;
  return production.find((profile) => profile.is_active && profile.phase2_enabled !== false)
    ?? production.find((profile) => profile.is_active)
    ?? production[0]
    ?? null;
}
