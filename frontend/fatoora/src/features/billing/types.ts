export type BillingInterval = "monthly" | "yearly" | "five_year";
export type BillingPlanFamily = "general" | "zatca";

export interface BillingPlanPrice {
  interval: BillingInterval;
  amountSar: number;
  suffix: string;
  note: string;
}

export interface BillingPlan {
  id: string;
  family: BillingPlanFamily;
  name: string;
  badge?: string;
  description: string;
  users: string;
  workspaces: string;
  documentsLabel: string;
  price: Partial<Record<BillingInterval, BillingPlanPrice>>;
  features: string[];
  ctaLabel: string;
  highlighted?: boolean;
}

export interface BillingCmsContent {
  heroBadge: string;
  title: string;
  subtitle: string;
  intervals: Array<{
    key: BillingInterval;
    label: string;
    detail: string;
  }>;
  modeCards: Array<{
    family: BillingPlanFamily;
    title: string;
    description: string;
  }>;
  sections: Array<{
    family: BillingPlanFamily;
    title: string;
    subtitle: string;
  }>;
  plans: BillingPlan[];
  policyNotes: Array<{
    family: BillingPlanFamily;
    title: string;
    description: string;
  }>;
}

export interface ActiveBillingSelection {
  generalPlanId?: string | null;
  zatcaPlanId?: string | null;
  updatedAt?: string;
}

export type BillingProductCommercialAccess = "active" | "inactive";
export type BillingProductBusinessAssignment = "active" | "inactive";
export type BillingProductReadiness = "ready" | "setup_required" | "onboarding" | "blocked" | "error";
export type BillingProductEffectiveAccess = "full" | "setup_only" | "read_only" | "blocked" | "none";
export type BillingProductAction = "open" | "complete_setup" | "review_setup" | "manage_subscription" | "manage_assignment" | "request_access" | "none";

export interface BillingProductAccessState {
  product: string;
  commercialAccess: BillingProductCommercialAccess;
  businessAssignment: BillingProductBusinessAssignment;
  readiness: BillingProductReadiness;
  userAuthorized: boolean;
  effectiveAccess: BillingProductEffectiveAccess;
  action: BillingProductAction;
  reasonCode: string;
}

export interface BillingAccessState {
  activeGeneralPlan?: BillingPlan | null;
  activeZatcaPlan?: BillingPlan | null;
  generalPlan?: BillingPlan | null;
  zatcaPlan?: BillingPlan | null;
  hasGeneralAccess: boolean;
  hasZatcaAccess: boolean;
  hasAnyAccess: boolean;
  generalCanReactivate?: boolean;
  zatcaCanReactivate?: boolean;
  billingInterval?: BillingInterval | null;
  currentPeriodEnd?: string | null;
  cancelledAt?: string | null;
  productCodes?: string[];
  subscriptionProductCodes?: string[];
  entitlementAuthority?: "subscription_assignments";
  operatingPlan?: { id: string; name: string } | null;
  productStates?: BillingProductAccessState[];
}

export type BillingCommercialMode = "subscription_assignments";
export type BillingSubscriptionLifecycle = "trialing" | "active" | "payment-pending" | "past-due" | "grace" | "restricted" | "cancel-scheduled" | "cancelled" | "expired" | "suspended";

export interface BillingAccountOverviewProduct {
  id: string;
  productId?: string;
  code: string;
  name: string;
  description: string;
  setupStrategy: string;
  status: "active" | "scheduled-removal" | "suspended" | "inactive";
  removalEffectiveAt?: string | null;
  storageContributionBytes: number;
  revision: number;
  effective: boolean;
  assignedBusinessIds: string[];
  selectedBusinessAssigned: boolean;
}

export interface BillingAccountOverview {
  runtimeOwner: "rust";
  commercialMode: BillingCommercialMode;
  account: {
    id: string;
    status: string;
    currency: string;
    timezone: string;
  } | null;
  subscription: {
    id: string;
    status: BillingSubscriptionLifecycle;
    effective: boolean;
    billingInterval: BillingInterval;
    currentPeriodStart: string;
    currentPeriodEnd?: string | null;
    trialEnd?: string | null;
    graceUntil?: string | null;
    cancelAtPeriodEnd: boolean;
    cancellationEffectiveAt?: string | null;
    revision: number;
    plan: {
      id: string;
      name: string;
      businessLimit?: number | null;
      businessLimitLabel: string;
      storageContributionBytes: number;
      unlimitedInternalUsers: boolean;
      supportLevel: string;
      currency: string;
    };
    capacity: {
      usedBusinesses: number;
      availableBusinesses?: number | null;
      storageEntitlementBytes: number;
    };
  } | null;
  products: BillingAccountOverviewProduct[];
  businesses: Array<{ id: string; name: string; active: boolean }>;
  activeInternalUsers: number;
  selectedBusinessId?: string | null;
  access: BillingAccessState;
  productionWritesEnabled: false;
}

export interface BillingPlansProductsPrice {
  currency: string;
  amountExVat: string;
  vatRate: string;
  vatAmount: string;
  amountInclVat: string;
  effectiveFrom: string;
  effectiveUntil?: string | null;
}

export interface BillingPlansProductsPlan {
  id: string;
  code: string;
  name: string;
  badge: string;
  description: string;
  businessLimit?: number | null;
  businessLimitLabel: string;
  storageContributionBytes: number;
  unlimitedInternalUsers: boolean;
  supportLevel: string;
  currency: string;
  products: Array<{
    code: string;
    available: boolean;
    prices: Partial<Record<BillingInterval, BillingPlansProductsPrice>>;
  }>;
}

export interface BillingPlansProductsProduct {
  id: string;
  code: string;
  name: string;
  description: string;
  sellable: boolean;
  setupStrategy: string;
  subscriptionProduct?: {
    id: string;
    status: "active" | "scheduled-removal" | "suspended" | "inactive";
    revision: number;
    effective: boolean;
    removalEffectiveAt?: string | null;
    storageContributionBytes: number;
  } | null;
  assignments?: Array<{
    id: string;
    businessId: string;
    businessName: string;
    status: "active" | "scheduled-removal" | "inactive";
    revision: number;
    effective: boolean;
    removalEffectiveAt?: string | null;
  }>;
}

export interface BillingPlansProductsSnapshot {
  authority: "subscription_assignments";
  writesEnabled: boolean;
  testPlanActivationEnabled: boolean;
  writeBlockReason?: string | null;
  subscription?: {
    id: string;
    status: BillingSubscriptionLifecycle;
    effective?: boolean;
    revision: number;
    billingInterval: BillingInterval;
    currentPeriodEnd?: string | null;
    planCode: string;
    planId: string;
    capacity: {
      usedBusinesses: number;
      businessLimit?: number | null;
      availableBusinesses?: number | null;
    };
    scheduledPlanChange?: {
      targetPlanId?: string;
      targetPlanCode?: string;
      effectiveAt?: string;
      requestedAt?: string;
      requestId?: string;
      capacityValidationPending?: boolean;
    } | null;
  } | null;
  plans: BillingPlansProductsPlan[];
  products: BillingPlansProductsProduct[];
  businesses: Array<{ id: string; name: string }>;
  storageOffers: Array<{
    code: string;
    name: string;
    capacityBytes: number;
    currency: string;
    amountExVat: string;
    vatRate: string;
    vatAmount: string;
    amountInclVat: string;
  }>;
  selectedBusinessId?: string | null;
  serverTime: string;
}

export type BillingPlansProductsAction =
  | "change_plan"
  | "cancel_plan_change"
  | "add_product"
  | "add_storage"
  | "remove_product"
  | "cancel_product_removal"
  | "assign_business"
  | "unassign_business";

export interface BillingPlansProductsMutationResponse {
  status: "applied" | "scheduled" | "cancelled" | "no_change" | "blocked" | "payment_required";
  reasonCode?: string;
  effectiveAt?: string;
  subscriptionRevision?: number;
  subscriptionProductRevision?: number;
  assignmentRevision?: number;
  productCode?: string;
  offerCode?: string;
  capacityBytes?: number;
  businessId?: string;
  targetPlan?: string;
  testingMode?: boolean;
  activatedProducts?: string[];
  assignedBusinessIds?: string[];
  paymentInfrastructureReady?: boolean;
  paymentProvider?: string | null;
  mutationId?: string;
  checkout?: BillingCheckoutHandoff | null;
  capacityValidationPending?: boolean;
  idempotentReplay?: boolean;
  quote?: BillingPlansProductsPrice;
  currency?: string;
  recurringDeltaExVat?: string;
  vatRate?: string;
  vatOnDelta?: string;
  recurringDeltaInclVat?: string;
  usedBytes?: number;
  prospectiveEntitlementBytes?: number;
  overageBytes?: number;
  storageUsedBytesAtValidation?: number;
  storageEntitlementAfterBytes?: number;
}


export type BillingStorageStatus = "within_limits" | "monitor_usage" | "near_capacity" | "at_capacity" | "over_capacity" | "measurement_incomplete";

export interface BillingUsageStorageProduct {
  code: string;
  name: string;
  usedBytes: number;
  contributionBytes: number;
  complete: boolean;
  businessCount: number;
}

export interface BillingUsageStorageBusiness {
  id: string;
  name: string;
  usedBytes: number;
  complete: boolean;
}

export interface BillingUsageStorageSnapshot {
  available: boolean;
  reasonCode?: string | null;
  storage: {
    usedBytes: number;
    includedBytes: number;
    addonBytes: number;
    adjustmentBytes: number;
    totalBytes: number;
    remainingBytes: number;
    percentage: number;
    status: BillingStorageStatus;
    measurementComplete: boolean;
    measuredAt: string;
    entitlementCalculatedAt: string;
    entitlementRevision: number;
  } | null;
  capacity: {
    usedBusinesses: number;
    businessLimit?: number | null;
    availableBusinesses?: number | null;
    activeInternalUsers: number;
    activeProducts: number;
    storageContributionPerProductBytes: number;
  } | null;
  products: BillingUsageStorageProduct[];
  businesses: BillingUsageStorageBusiness[];
  selectedBusinessId?: string | null;
  subscription?: { id: string; planCode: string; planName: string } | null;
  storageAddonPurchasesEnabled: boolean;
  storageAddonBlockReason?: string | null;
  serverTime: string;
}

export interface BillingCheckoutHandoff {
  id: string;
  status: "created" | "awaiting-payment" | "payment-confirmed" | "applied" | "review-required" | "failed" | "expired" | "cancelled";
  provider?: string | null;
  amountExVat: string;
  vatAmount: string;
  total: string;
  currency: string;
  expiresAt: string;
  handoffReady: boolean;
  checkoutUrl?: string | null;
  invoiceId?: string | null;
  invoiceNumber?: string | null;
  paymentMethods?: Array<"bank-transfer" | "paypal">;
  bankTransferInstructions?: string;
  paypalCheckoutEnabled?: boolean;
  subscriptionRevision: number;
}

export interface BillingProviderRuntimeStatus {
  provider?: string | null;
  webhookEnabled: boolean;
  checkoutEnabled: boolean;
  paymentMethodUpdatesEnabled: boolean;
}

export interface BillingPaymentBillingProfile {
  configured: boolean;
  revision: number;
  legalName: string;
  vatNumber: string;
  billingEmail: string;
  address: string;
  city: string;
  country: string;
  postalCode: string;
}

export interface BillingPaymentMethodReferenceView {
  id: string;
  provider: string;
  type: "card" | "bank" | "other";
  brand: string;
  lastFour: string;
  expiryMonth?: number | null;
  expiryYear?: number | null;
  displayLabel: string;
  status: "active";
  isDefault: boolean;
  providerManaged: true;
}

export interface BillingRenewalEstimate {
  currency: string;
  amountExVat: string;
  vatRate: string;
  vatAmount: string;
  amountInclVat: string;
  productCount: number;
}

export interface BillingPaymentBillingSnapshot {
  profile: BillingPaymentBillingProfile;
  profileWritesEnabled: boolean;
  profileWriteBlockReason?: string | null;
  paymentMethod?: BillingPaymentMethodReferenceView | null;
  paymentMethodUpdatesEnabled: boolean;
  paymentMethodUpdateBlockReason?: string | null;
  providerCustomerConfigured: boolean;
  provider: BillingProviderRuntimeStatus;
  subscription?: {
    id: string;
    status: BillingSubscriptionLifecycle;
    planName: string;
    planCode: string;
    billingInterval: BillingInterval;
    currentPeriodEnd?: string | null;
    cancelAtPeriodEnd: boolean;
    automaticRenewal: boolean;
    currency: string;
  } | null;
  renewalEstimate?: BillingRenewalEstimate | null;
  renewalEstimateAvailable: boolean;
  renewalEstimateBlockReason?: string | null;
  invoiceDeliveryEmail: string;
  vatRate: string;
  selectedBusinessId?: string | null;
  serverTime: string;
}

export interface BillingPaymentMethodHandoffResponse {
  provider: string;
  handoffReady: true;
  url: string;
}

export interface BillingProfileMutationResponse {
  status: "applied";
  profile: BillingPaymentBillingProfile;
  profileRevision: number;
  idempotentReplay: boolean;
}


export type BillingHistoryStatus = "Paid" | "Pending" | "Credited" | "Refunded" | "Failed";
export type BillingHistoryRecordKind = "invoice" | "credit" | "refund";

export interface BillingHistoryRecord {
  id: string;
  recordKind: BillingHistoryRecordKind;
  reference: string;
  type: "Invoice" | "Credit note" | "Refund";
  date: string;
  period: string;
  plan: string;
  products: string;
  subtotal: string;
  vat: string;
  total: string;
  currency: string;
  status: BillingHistoryStatus;
  paymentReference?: string | null;
  evidenceAvailable: boolean;
  evidenceFileName?: string | null;
}

export interface BillingHistorySnapshot {
  records: BillingHistoryRecord[];
  summary: {
    paidTotal: string;
    paidCount: number;
    creditsRefundsTotal: string;
    currency: string;
    nextRenewal?: string | null;
    planName?: string | null;
    billingInterval?: BillingInterval | null;
    billingContact: string;
  };
  pagination: { page: number; pageSize: number; total: number; pageCount: number };
  selectedBusinessId?: string | null;
  emailCopyEnabled: boolean;
  paypalCheckoutEnabled: boolean;
  serverTime: string;
}
