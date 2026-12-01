import type { BillingProductAccessState } from "../features/billing/types";
import type { BusinessAccount } from "../features/documents/types";

export type BusinessSummary = {
  id: string;
  name: string;
  meta: string;
  country: string;
  currency: string;
  status: string;
  legalName?: string;
  vatNumber?: string;
  crNumber?: string;
  isActive?: boolean;
  canManage?: boolean;
  timezone?: string;
  metadata?: Record<string, unknown>;
};

type UnknownRecord = Record<string, unknown>;

function asRecord(value: unknown): UnknownRecord | undefined {
  return value && typeof value === "object" && !Array.isArray(value) ? value as UnknownRecord : undefined;
}

export function toBusinessSummary(business: BusinessAccount): BusinessSummary {
  const metadata = asRecord(business.metadata);
  const country = typeof metadata?.country === "string" && metadata.country.trim() ? metadata.country.trim() : "Saudi Arabia";
  const currency = business.default_currency || "SAR";
  return {
    id: business.id,
    name: business.name,
    meta: `${country} · ${currency}`,
    country,
    currency,
    status: business.is_active === false ? "Inactive" : "Active",
    legalName: business.legal_name || business.name,
    vatNumber: business.vat_number || "—",
    crNumber: business.commercial_registration_number || "—",
    isActive: business.is_active !== false,
    canManage: business.can_manage === true,
    timezone: business.timezone || "Asia/Riyadh",
    metadata: business.metadata ?? {},
  };
}

export function resolveFatooraAccess(
  product: "documents" | "zatca",
  productStates: readonly BillingProductAccessState[] | undefined,
): "none" | "read_only" | "active" {
  const state = productStates?.find((entry) => entry.product === product);
  if (!state?.userAuthorized || state.businessAssignment !== "active") return "none";
  if (state.effectiveAccess === "read_only") return "read_only";
  return state.commercialAccess === "active" ? "active" : "none";
}

export const BUSINESS_SCOPED_QUERY_ROOTS = new Set([
  "backend",
  "documents",
  "document",
  "document-definitions",
  "document-definition",
  "document-related-actions",
  "document-related-prefill",
  "document-upload-policy",
  "document-action-access",
  "business-parties",
  "business-party",
  "document-sequences",
  "finance-summary",
  "business-finance-summary",
  "finance-entries",
  "zatca",
  "billing",
  "module-access",
]);
