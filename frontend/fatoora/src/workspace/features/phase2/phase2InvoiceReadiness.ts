import type { Phase2InvoicingDevice, Phase2DevicePrototypeData } from "./phase2DeviceLifecycle";
import type { Phase2IssuingBranch, Phase2IssuingStructureData } from "./phase2IssuingStructure";
import type { Phase2InvoiceDocumentTypeCode, Phase2InvoiceProfile, Phase2InvoiceTransactionFlags, Phase2Party } from "./types";

export type Phase2InvoiceReadinessIssue = {
  id: string;
  label: string;
  detail: string;
  targetId: string;
};

export type Phase2InvoiceReadinessInput = {
  profile: Phase2InvoiceProfile;
  transactionFlags: Phase2InvoiceTransactionFlags;
  issuingStructure?: Phase2IssuingStructureData;
  branch?: Phase2IssuingBranch;
  device?: Phase2InvoicingDevice;
  buyer?: Phase2Party;
  issueDate: string;
  dueDate: string;
  supplyDate?: string;
  supplyEndDate?: string;
  documentTypeCode?: Phase2InvoiceDocumentTypeCode;
  currency: string;
  exchangeRate?: number;
  lineCount: number;
  completeLineCount: number;
  total: number;
  taxReady?: boolean;
  taxIssueDetail?: string;
  taxRequiresNamedBuyer?: boolean;
  taxRequiresNationalBuyerId?: boolean;
  prepaymentReady?: boolean;
  prepaymentIssueDetail?: string;
};

export type Phase2InvoiceReadinessResult = {
  ready: boolean;
  checksPassed: number;
  checksTotal: number;
  issues: Phase2InvoiceReadinessIssue[];
};

export const EMPTY_PHASE2_TRANSACTION_FLAGS: Phase2InvoiceTransactionFlags = {
  thirdParty: false,
  nominal: false,
  export: false,
  summary: false,
  selfBilled: false,
};

export function isValidSaudiVatNumber(value?: string) {
  const normalized = (value ?? "").replace(/\s+/g, "");
  return /^3\d{13}3$/.test(normalized);
}

export function getEligiblePhase2InvoicingUnits(data: Phase2DevicePrototypeData | undefined, branchId: string, now = new Date()) {
  if (!data || !branchId) return [];
  return data.devices.filter((device) => isPhase2InvoicingUnitReady(device, branchId, now));
}

export function isPhase2InvoicingUnitReady(device: Phase2InvoicingDevice | undefined, branchId?: string, now = new Date()) {
  if (!device) return false;
  if (branchId && device.branchId !== branchId) return false;
  if (device.status !== "Active") return false;
  if (device.verification !== "Verified" || device.complianceAccess?.status !== "Active" || !device.compliancePassed || !device.productionEnabled) return false;
  if (!device.credential || device.credential.status === "Revoked" || device.credential.status === "Pending") return false;
  if (device.credential.expiresAt) {
    const expiry = new Date(`${device.credential.expiresAt}T23:59:59`);
    if (!Number.isNaN(expiry.getTime()) && expiry.getTime() < now.getTime()) return false;
  }
  return true;
}

export function isPhase2IssuingBranchReady(branch?: Phase2IssuingBranch) {
  if (!branch || branch.status !== "Active") return false;
  return Boolean(
    branch.name.trim()
    && branch.street.trim()
    && branch.district.trim()
    && branch.city.trim()
    && /^[A-Z]{2}$/.test(branch.countryCode.trim().toUpperCase())
    && /^\d{4}$/.test(branch.buildingNumber.trim())
    && /^\d{5}$/.test(branch.postalCode.trim())
    && /^\d{4}$/.test(branch.additionalNumber.trim())
    && /^[A-Za-z0-9]+$/.test(branch.sellerId.trim())
  );
}

type BuyerReadiness = { ready: boolean; detail?: string };

function getBuyerReadiness(profile: Phase2InvoiceProfile, buyer: Phase2Party | undefined, flags: Phase2InvoiceTransactionFlags, requiresNamedBuyer = false, requiresNationalBuyerId = false): BuyerReadiness {
  if (profile === "Simplified" && !buyer && !requiresNamedBuyer && !flags.summary) return { ready: true };
  if (!buyer || !buyer.active || !buyer.legalName.trim()) {
    return { ready: false, detail: profile === "Standard" ? "Select an active buyer with a legal name from the customer master." : "The selected customer is not active or has no legal name." };
  }

  const vatNumber = buyer.vatNumber.trim();
  const alternateId = buyer.buyerId?.trim() ?? "";
  const baseAddressReady = Boolean(buyer.address.trim() && buyer.city.trim() && buyer.country.trim());

  if (flags.export) {
    if (vatNumber) return { ready: false, detail: "Export invoices must not include a buyer VAT registration number in the ZATCA payload." };
    if (profile === "Standard" && !baseAddressReady) return { ready: false, detail: "Complete the export buyer legal name and address before clearance." };
    return { ready: true };
  }

  if (requiresNationalBuyerId && !(buyer.buyerIdType === "NAT" && alternateId)) return { ready: false, detail: "This VAT treatment requires the buyer National ID (NAT) to be recorded." };
  if (profile === "Simplified") return { ready: true };

  if (vatNumber && !isValidSaudiVatNumber(vatNumber)) return { ready: false, detail: "The buyer VAT number must be a valid 15-digit Saudi VAT number beginning and ending with 3." };
  if (!vatNumber && !alternateId) return { ready: false, detail: "Add a valid buyer VAT number or an allowed alternate buyer identifier." };
  if (!baseAddressReady) return { ready: false, detail: "Complete the buyer street/address, city and country." };

  const countryCode = (buyer.countryCode ?? (buyer.country === "Saudi Arabia" ? "SA" : "")).toUpperCase();
  if (countryCode === "SA") {
    const saudiAddressReady = Boolean(
      buyer.district?.trim()
      && /^\d{4}$/.test(buyer.buildingNumber ?? "")
      && /^\d{5}$/.test(buyer.postalCode ?? "")
      && /^\d{4}$/.test(buyer.additionalNumber ?? ""),
    );
    if (!saudiAddressReady) return { ready: false, detail: "Saudi Standard-invoice buyers need district, 4-digit building number, 5-digit postal code and additional number." };
  }
  return { ready: true };
}

export function phase2BuyerIdentityReady(profile: Phase2InvoiceProfile, buyer?: Phase2Party, transactionFlags: Phase2InvoiceTransactionFlags = EMPTY_PHASE2_TRANSACTION_FLAGS) {
  return getBuyerReadiness(profile, buyer, transactionFlags).ready;
}

function localIsoDate(now: Date) {
  const parts = new Intl.DateTimeFormat("en", {timeZone:"Asia/Riyadh",year:"numeric",month:"2-digit",day:"2-digit"}).formatToParts(now);
  return ["year", "month", "day"].map(type => parts.find(part => part.type === type)?.value).join("-");
}

export function getPhase2InvoiceReadiness(input: Phase2InvoiceReadinessInput, now = new Date()): Phase2InvoiceReadinessResult {
  const issues: Phase2InvoiceReadinessIssue[] = [];
  const taxpayerReady = Boolean(
    input.issuingStructure?.taxpayer.status === "Confirmed"
    && input.issuingStructure.taxpayer.legalName.trim()
    && input.issuingStructure.taxpayer.registeredAddress.trim()
    && isValidSaudiVatNumber(input.issuingStructure.taxpayer.vatNumber),
  );
  const branchReady = isPhase2IssuingBranchReady(input.branch);
  const deviceReady = isPhase2InvoicingUnitReady(input.device, input.branch?.id, now);
  const buyerCheck = getBuyerReadiness(input.profile, input.buyer, input.transactionFlags, Boolean(input.taxRequiresNamedBuyer), Boolean(input.taxRequiresNationalBuyerId));
  const today = localIsoDate(now);
  const baseDatesReady = Boolean(input.issueDate && input.issueDate <= today && (!input.dueDate || input.dueDate >= input.issueDate));
  const summary = input.transactionFlags.summary;
  const supplyDateRequired = summary || input.profile === "Standard" && (input.documentTypeCode ?? "388") === "388";
  const supplyDateReady = (!supplyDateRequired || Boolean(input.supplyDate)) && (!input.supplyDate || input.supplyDate <= today)
    && (!summary || Boolean(input.supplyEndDate)) && (!input.supplyEndDate || Boolean(input.supplyDate && input.supplyEndDate >= input.supplyDate && input.supplyEndDate <= today));
  const dateReady = baseDatesReady && supplyDateReady;
  const currencyReady = input.currency === "SAR";
  const linesReady = input.lineCount > 0 && input.completeLineCount === input.lineCount && input.total > 0;
  const taxReady = input.taxReady !== false;
  const prepaymentReady = input.prepaymentReady !== false;
  const transactionReady = !input.transactionFlags.nominal && !(input.transactionFlags.export && input.transactionFlags.selfBilled)
    && !(input.profile === "Simplified" && (input.transactionFlags.export || input.transactionFlags.selfBilled));

  if (!taxpayerReady) issues.push({ id: "seller", label: "Seller tax identity needs attention", detail: "Confirm the legal taxpayer name, registered address and valid Saudi VAT identity before finalization.", targetId: "phase2-issuing-context" });
  if (!branchReady) issues.push({ id: "branch", label: "Issuing branch needs attention", detail: "Choose an active branch with a complete National Address (street, district, city, 4-digit building/additional numbers, 5-digit postal code, country) and valid seller identifier.", targetId: "phase2-issuing-context" });
  if (!deviceReady) issues.push({ id: "egs", label: "No production-ready invoicing unit", detail: "Choose an active EGS unit with verified onboarding, completed compliance checks and a valid Production CSID for this branch.", targetId: "phase2-issuing-context" });
  if (!buyerCheck.ready) issues.push({ id: "buyer", label: "Buyer details need attention", detail: buyerCheck.detail ?? "Complete the buyer information required for this invoice profile.", targetId: "phase2-buyer" });
  if (!dateReady) issues.push({ id: "dates", label: "Invoice dates need attention", detail: !input.issueDate ? "Set the invoice issue date." : input.issueDate > today ? "Issue date cannot be in the future in Saudi time." : input.dueDate && input.dueDate < input.issueDate ? "Due date cannot be earlier than the issue date." : summary ? "Summary invoices require a supply start/end period ending on or after its start and no later than today in Saudi time." : "Enter the actual supply date; it may precede issue date and cannot be in the future.", targetId: "phase2-invoice-details" });
  if (!currencyReady) issues.push({ id: "currency", label: "Use SAR document currency", detail: "This Phase 2 runtime currently supports SAR invoices only; adding an exchange rate does not enable another currency.", targetId: "phase2-invoice-details" });
  if (!linesReady) issues.push({ id: "lines", label: "Complete the invoice items", detail: input.total <= 0 ? "Add at least one positive-value invoice line." : "Every invoice line needs a description, positive quantity and valid amount before finalization.", targetId: "phase2-items" });
  if (!taxReady) issues.push({ id: "tax", label: "VAT treatment needs attention", detail: input.taxIssueDetail || "Complete the VAT category and ZATCA reason information for every non-standard line or document-level adjustment.", targetId: "phase2-items" });
  if (!transactionReady) issues.push({ id: "transaction", label: "Special tax scenario conflicts", detail: input.transactionFlags.nominal ? "Nominal supplies are not yet supported by this runtime. Their special allowance and payable treatment must be implemented before submission." : input.profile === "Simplified" && (input.transactionFlags.export || input.transactionFlags.selfBilled) ? "Simplified invoices cannot use Export or Self-billing transaction flags. Use the Standard lane when those scenarios apply." : "Self-billing cannot be combined with an export transaction.", targetId: "phase2-tax-scenario" });
  if (!prepaymentReady) issues.push({ id: "prepayment", label: "Prepayment application needs attention", detail: input.prepaymentIssueDetail || "Review the applied prepayment amounts.", targetId: "phase2-prepayments" });

  const checksTotal = 10;
  return { ready: issues.length === 0, checksPassed: checksTotal - issues.length, checksTotal, issues };
}
