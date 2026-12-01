import { useEffect, useMemo, useState } from "react";
import { AlertTriangle, ArrowRight, Banknote, Boxes, Building2, CalendarDays, Calculator, CreditCard, Database, Download, Eye, FileCheck2, FileText, LockKeyhole, Mail, PackageCheck, Pencil, ReceiptText, RefreshCw, ShieldCheck, Users, WalletCards } from "lucide-react";

import PrototypeStatus from "../../workspace/components/PrototypeStatus";
import { useBillingAccountOverview, useBillingHistory, useBillingPaymentBilling, useBillingPlansProducts, useBillingUsageStorage } from "./hooks";
import type { BillingAccountOverviewProduct, BillingHistoryRecord, BillingHistoryStatus, BillingPaymentBillingSnapshot, BillingPlansProductsMutationResponse, BillingPlansProductsPlan, BillingProductAccessState, BillingSubscriptionLifecycle, BillingStorageStatus, BillingUsageStorageSnapshot } from "./types";

type BillingTab = "overview" | "plans" | "usage" | "history" | "payment";

type StatusMeta = {
  label: string;
  tone: "success" | "info" | "warning" | "danger" | "neutral";
  health: string;
};

const tabs: Array<{ id: BillingTab; label: string }> = [
  { id: "overview", label: "Overview" },
  { id: "plans", label: "Plans & products" },
  { id: "usage", label: "Usage & storage" },
  { id: "history", label: "Billing history" },
  { id: "payment", label: "Payment & billing" },
];

const lifecycle: Record<BillingSubscriptionLifecycle, StatusMeta> = {
  trialing: { label: "Trial", tone: "info", health: "Trial access" },
  active: { label: "Active", tone: "success", health: "In good standing" },
  "payment-pending": { label: "Payment pending", tone: "warning", health: "Awaiting payment confirmation" },
  "past-due": { label: "Past due", tone: "danger", health: "Payment requires attention" },
  grace: { label: "Grace period", tone: "warning", health: "Temporary access retained" },
  restricted: { label: "Restricted", tone: "danger", health: "Paid operations restricted" },
  "cancel-scheduled": { label: "Cancellation scheduled", tone: "warning", health: "Active until effective date" },
  cancelled: { label: "Cancelled", tone: "neutral", health: "Subscription ended" },
  expired: { label: "Expired", tone: "neutral", health: "Subscription expired" },
  suspended: { label: "Suspended", tone: "danger", health: "Commercial access suspended" },
};

const productIcons: Record<string, typeof FileText> = {
  documents: FileText,
  zatca: ShieldCheck,
  payroll: Users,
  inventory: Boxes,
  accounting: Calculator,
};

function formatBytes(bytes: number) {
  const value = Math.max(Number(bytes) || 0, 0);
  if (value >= 1024 ** 3) {
    const gib = value / (1024 ** 3);
    return `${new Intl.NumberFormat("en-SA", { maximumFractionDigits: gib >= 10 ? 0 : 1 }).format(gib)} GB`;
  }
  if (value >= 1024 ** 2) return `${new Intl.NumberFormat("en-SA", { maximumFractionDigits: 1 }).format(value / (1024 ** 2))} MB`;
  if (value >= 1024) return `${new Intl.NumberFormat("en-SA", { maximumFractionDigits: 1 }).format(value / 1024)} KB`;
  return `${new Intl.NumberFormat("en-SA").format(value)} B`;
}

function formatDate(value?: string | null) {
  if (!value) return "—";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return "—";
  return new Intl.DateTimeFormat("en-SA", { day: "2-digit", month: "short", year: "numeric" }).format(date);
}

function readinessMeta(state?: BillingProductAccessState): { label: string; tone: StatusMeta["tone"] } {
  if (!state || state.commercialAccess !== "active") return { label: "—", tone: "neutral" };
  if (state.readiness === "ready") return { label: "Ready", tone: "success" };
  if (state.readiness === "setup_required") return { label: "Setup required", tone: "warning" };
  if (state.readiness === "onboarding") return { label: "Onboarding", tone: "warning" };
  if (state.readiness === "error") return { label: "Error", tone: "danger" };
  return { label: "Blocked", tone: "neutral" };
}

function actionLabel(state?: BillingProductAccessState) {
  if (state?.effectiveAccess === "read_only") return "Renew";
  if (!state || state.action === "manage_subscription") return "Add";
  if (state.action === "manage_assignment") return "Assign business";
  if (state.action === "complete_setup") return "Complete setup";
  if (state.action === "review_setup") return "Review setup";
  if (state.action === "request_access") return "Access required";
  if (state.action === "open") return "Open";
  return "Unavailable";
}

function ProductRow({
  product,
  state,
  onManage,
  onOpenProductSetup,
  usedBytes = 0,
  usageComplete = true,
}: {
  product: BillingAccountOverviewProduct;
  state?: BillingProductAccessState;
  onManage: () => void;
  onOpenProductSetup?: (productId: string) => void;
  usedBytes?: number;
  usageComplete?: boolean;
}) {
  const Icon = productIcons[product.code] ?? PackageCheck;
  const commerciallyActive = state?.commercialAccess === "active";
  const subscribed = commerciallyActive && state.businessAssignment === "active";
  const accessLabel = state?.effectiveAccess === "read_only" ? "Read only" : subscribed ? "Active" : commerciallyActive ? "Not assigned" : "Not subscribed";
  const accessTone: StatusMeta["tone"] = subscribed ? "success" : commerciallyActive ? "info" : "neutral";
  const readiness = readinessMeta(state);
  const label = actionLabel(state);
  const setupAction = state?.action === "complete_setup" || state?.action === "review_setup";
  const opensProduct = state?.action === "open" || setupAction;
  const disabled = state?.action === "none" || state?.action === "request_access" || (opensProduct && !onOpenProductSetup);

  const handleAction = () => {
    if (!state || state.action === "manage_subscription" || state.action === "manage_assignment") {
      onManage();
      return;
    }
    if (opensProduct) onOpenProductSetup?.(product.code);
  };

  return <div className="ui-v2-billing-overview-product-row" role="row" data-subscribed={subscribed || undefined}>
    <div className="ui-v2-billing-overview-product-row__identity" role="cell">
      <span className="ui-v2-billing-product-row__icon"><Icon size={15} /></span>
      <div><strong>{product.name}</strong><small>{product.description}</small></div>
    </div>
    <div className="ui-v2-billing-overview-product-row__status" role="cell"><PrototypeStatus tone={accessTone}>{accessLabel}</PrototypeStatus></div>
    <div className="ui-v2-billing-overview-product-row__storage" role="cell"><strong>{formatBytes(usedBytes)}</strong><small>{usageComplete ? "Shared pool usage" : "Measurement incomplete"}</small></div>
    <div className="ui-v2-billing-overview-product-row__status" role="cell"><PrototypeStatus tone={readiness.tone}>{readiness.label}</PrototypeStatus></div>
    <div className="ui-v2-billing-overview-product-row__action" role="cell"><button type="button" className={`ui-v2-button ui-v2-button--sm ${setupAction ? "ui-v2-button--secondary" : "ui-v2-button--quiet"}`} onClick={handleAction} disabled={disabled}>{label}{opensProduct ? <ArrowRight size={12} /> : null}</button></div>
  </div>;
}


function formatSar(value?: string | null) {
  if (!value) return "—";
  const number = Number(value);
  if (!Number.isFinite(number)) return value;
  return new Intl.NumberFormat("en-SA", { minimumFractionDigits: 2, maximumFractionDigits: 2 }).format(number);
}

function billingLoadErrorMessage(error: unknown) {
  const candidate = error as { message?: unknown; response?: { status?: number; data?: unknown } } | null;
  const payload = candidate?.response?.data;
  if (payload && typeof payload === "object") {
    const detail = (payload as { detail?: unknown }).detail;
    if (typeof detail === "string" && detail.trim()) return detail;
  }
  if (typeof candidate?.message === "string" && candidate.message.trim()) return candidate.message;
  return candidate?.response?.status ? `The Billing service returned HTTP ${candidate.response.status}.` : "The Billing service did not return its authoritative pricing catalog.";
}

function mutationNotice(result?: BillingPlansProductsMutationResponse | null) {
  if (!result) return null;
  if (result.status === "payment_required") {
    const amount = result.quote?.amountInclVat ?? result.recurringDeltaInclVat;
    const invoice = result.checkout?.invoiceNumber ? ` Invoice ${result.checkout.invoiceNumber} has been issued.` : "";
    return { tone: "warning" as const, title: "Payment confirmation required", copy: amount ? `Authoritative amount: ${result.quote?.currency ?? result.currency ?? "SAR"} ${formatSar(amount)} including VAT.${invoice} Access changes only after the payment is verified.` : `The paid expansion remains pending until payment is verified.${invoice}` };
  }
  if (result.status === "blocked") {
    const storageDetail = result.reasonCode === "storage_capacity_exceeded" && result.usedBytes != null && result.prospectiveEntitlementBytes != null
      ? ` Current retained usage is ${formatBytes(result.usedBytes)} and the proposed pool would be ${formatBytes(result.prospectiveEntitlementBytes)}.`
      : result.reasonCode === "storage_measurement_incomplete" ? " Some retained files could not be measured, so the reduction is fail-closed." : "";
    return { tone: "warning" as const, title: "Change blocked", copy: `The server rejected this change (${result.reasonCode ?? "billing_policy"}).${storageDetail} No entitlement changed.` };
  }
  if (result.status === "scheduled") return { tone: "info" as const, title: "Change scheduled", copy: `Current access remains active until ${formatDate(result.effectiveAt)}. Current retained storage already fits the resulting pool.` };
  if (result.status === "cancelled") return { tone: "success" as const, title: "Scheduled change cancelled", copy: "The current subscription configuration remains in place." };
  if (result.status === "applied" && result.testingMode) return { tone: "success" as const, title: "Test access activated", copy: "All products offered by the selected plan are active for your business. No payment evidence was created." };
  if (result.status === "applied") return { tone: "success" as const, title: "Change applied", copy: "The authoritative Billing assignment has been updated." };
  return { tone: "neutral" as const, title: "No change required", copy: "The server confirmed that the requested state is already current." };
}

function PlansProductsProduction() {
  const plansProducts = useBillingPlansProducts(true);
  const data = plansProducts.data;
  const [selectedPlanCode, setSelectedPlanCode] = useState<string | null>(null);
  const [localResult, setLocalResult] = useState<BillingPlansProductsMutationResponse | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);

  const currentPlanCode = data?.subscription?.planCode ?? null;
  const selectedPlan = useMemo(() => {
    if (!data) return null;
    return data.plans.find((plan) => plan.code === (selectedPlanCode ?? currentPlanCode)) ?? data.plans[0] ?? null;
  }, [data, selectedPlanCode, currentPlanCode]);
  const selectedBusinessId = data?.selectedBusinessId ?? null;
  const notice = mutationNotice(localResult ?? plansProducts.mutationData ?? null);

  const run = async (input: Parameters<typeof plansProducts.mutate>[0]) => {
    try {
      setActionError(null);
      const result = await plansProducts.mutate(input);
      setLocalResult(result);
      if (result.status === "payment_required" && result.checkout?.handoffReady && result.checkout.checkoutUrl) {
        window.location.assign(result.checkout.checkoutUrl);
      }
    } catch (error) {
      setLocalResult(null);
      setActionError(billingLoadErrorMessage(error));
    }
  };

  if (plansProducts.isLoading) return <section className="ui-v2-section ui-v2-billing-foundation-message" role="status"><WalletCards size={16} /><div><strong>Loading Plans & products…</strong><p>Reading the authoritative Django Billing catalog, prices and business assignments.</p></div></section>;
  if (plansProducts.isError || !data) return <section className="ui-v2-section ui-v2-billing-foundation-message" role="alert"><AlertTriangle size={16} /><div><strong>Plans & products could not be loaded.</strong><p>{billingLoadErrorMessage(plansProducts.error)} Production Billing stays fail-closed; prototype prices and subscription fixtures are not shown.</p><button type="button" className="ui-v2-button ui-v2-button--secondary ui-v2-button--sm" onClick={() => { void plansProducts.refetch(); }}><RefreshCw size={13} /> Retry</button></div></section>;

  const subscription = data.subscription;
  const interval = subscription?.billingInterval ?? "monthly";
  const currentPlan = data.plans.find((plan) => plan.code === currentPlanCode) ?? null;
  const canWrite = data.writesEnabled && Boolean(subscription);
  const selectedBusiness = data.businesses.find((business) => business.id === selectedBusinessId) ?? null;

  const planPriceForActiveProducts = (plan: BillingPlansProductsPlan) => data.products.reduce((sum, product) => {
    if (!product.subscriptionProduct?.effective) return sum;
    const planProduct = plan.products.find((row) => row.code === product.code);
    const amount = Number(planProduct?.prices?.[interval]?.amountInclVat ?? 0);
    return sum + (Number.isFinite(amount) ? amount : 0);
  }, 0);
  const orderLines = data.products.flatMap((product) => {
    if (!product.subscriptionProduct?.effective || !selectedPlan) return [];
    const planProduct = selectedPlan.products.find((row) => row.code === product.code);
    const price = planProduct?.prices?.[interval];
    return price ? [{ product, price }] : [];
  });
  const orderSubtotal = orderLines.reduce((sum, line) => sum + Number(line.price.amountExVat || 0), 0);
  const orderVat = orderLines.reduce((sum, line) => sum + Number(line.price.vatAmount || 0), 0);
  const orderTotal = orderLines.reduce((sum, line) => sum + Number(line.price.amountInclVat || 0), 0);

  return <div className="ui-v2-billing-tab-stack">
    <section className="ui-v2-billing-tab-intro ui-v2-billing-plans-intro">
      <div><span className="ui-v2-billing-kicker">Operating scale</span><h2>Configure subscription</h2><p>Choose the account plan, paid products and business assignments. Pricing and effective dates below come from Django Billing; no browser constants decide entitlement.</p></div>
      <PrototypeStatus tone={data.writesEnabled ? "success" : "warning"}>{data.writesEnabled ? "Production writes enabled" : "Read only"}</PrototypeStatus>
    </section>

    {!canWrite ? <section className="ui-v2-billing-change-lifecycle-guard" role="status">
      <span className="ui-v2-billing-change-lifecycle-guard__icon"><AlertTriangle size={16} /></span>
      <div><strong>Commercial changes are currently protected.</strong><p>{data.writeBlockReason === "billing_account_required" ? "A production Billing account is required before self-service subscription changes are available." : "The Billing account or subscription is not in an operational state for self-service changes."}</p></div>
    </section> : null}

    {notice ? <section className="ui-v2-billing-change-lifecycle-guard" role="status" data-state={notice.tone}>
      <span className="ui-v2-billing-change-lifecycle-guard__icon">{notice.tone === "success" ? <PackageCheck size={16} /> : <AlertTriangle size={16} />}</span>
      <div><strong>{notice.title}</strong><p>{notice.copy}</p></div>
    </section> : null}

    {actionError ? <section className="ui-v2-billing-change-lifecycle-guard" role="alert" data-state="warning"><span className="ui-v2-billing-change-lifecycle-guard__icon"><AlertTriangle size={16} /></span><div><strong>Billing change could not be applied.</strong><p>{actionError}</p></div></section> : null}

    {subscription?.effective === false ? <section className="ui-v2-billing-change-lifecycle-guard" role="status" data-state="warning">
      <span className="ui-v2-billing-change-lifecycle-guard__icon"><AlertTriangle size={16} /></span>
      <div><strong>Your subscription period has ended.</strong><p>Existing records and generated files remain available. {data.testPlanActivationEnabled ? "Activate a plan below to restore paid work during testing." : "Renew your subscription to create, edit, generate, or submit new work."}</p></div>
    </section> : null}

    {data.testPlanActivationEnabled ? <section className="ui-v2-billing-change-lifecycle-guard" role="status" data-state="warning">
      <span className="ui-v2-billing-change-lifecycle-guard__icon"><AlertTriangle size={16} /></span>
      <div><strong>Acceptance-test activation is enabled.</strong><p>Selecting any plan immediately grants all of its products to this account without payment. Disable this mode before accepting customer payments.</p></div>
    </section> : null}

    {localResult?.checkout?.invoiceNumber ? <section className="ui-v2-billing-change-lifecycle-guard" role="status" data-state="warning">
      <span className="ui-v2-billing-change-lifecycle-guard__icon"><ReceiptText size={16} /></span>
      <div><strong>{localResult.checkout.invoiceNumber}</strong><p>{localResult.checkout.bankTransferInstructions || "Use the invoice reference with your bank transfer. To pay by PayPal or card, select this pending invoice in Billing history; the site will send its exact amount to PayPal."}</p></div>
    </section> : null}

    <div className="ui-v2-billing-subscription-workspace">
      <div className="ui-v2-billing-subscription-workspace__main">
        <section className="ui-v2-billing-plan-grid" role="radiogroup" aria-label="Subscription plan">
          {data.plans.map((plan) => {
            const selected = selectedPlan?.code === plan.code;
            const current = currentPlanCode === plan.code;
            const recurring = planPriceForActiveProducts(plan);
            return <article key={plan.code} className="ui-v2-billing-plan-card" data-selected={selected || undefined} data-current={current || undefined}>
              <div className="ui-v2-billing-plan-card__head"><div><span className="ui-v2-billing-kicker">{plan.businessLimitLabel || "Account plan"}</span><h3>{plan.name}</h3></div><div className="ui-v2-billing-plan-card__badges">{plan.badge ? <span>{plan.badge}</span> : null}{current ? <span>Current</span> : null}</div></div>
              <p className="ui-v2-billing-plan-card__audience">{plan.description || `${plan.name} operating capacity.`}</p>
              <dl className="ui-v2-billing-plan-facts">
                <div><dt>Businesses</dt><dd>{plan.businessLimit == null ? "Configured by account" : plan.businessLimitLabel || plan.businessLimit}</dd></div>
                <div><dt>Storage contribution</dt><dd>{formatBytes(plan.storageContributionBytes)} / active product</dd></div>
                <div><dt>Internal users</dt><dd>{plan.unlimitedInternalUsers ? "Unlimited" : "Policy controlled"}</dd></div>
                <div><dt>Support</dt><dd>{plan.supportLevel || "Standard"}</dd></div>
                <div><dt>{interval === "yearly" ? "Yearly" : "Monthly"} recurring</dt><dd>{plan.currency} {formatSar(String(recurring))} incl. VAT</dd></div>
              </dl>
              <button type="button" role="radio" aria-checked={selected} className={`ui-v2-button ui-v2-button--sm ui-v2-billing-plan-select ${selected ? "ui-v2-button--primary" : "ui-v2-button--secondary"}`} onClick={() => {
                setSelectedPlanCode(plan.code);
                if (data.testPlanActivationEnabled && subscription && canWrite) {
                  void run({ action: "change_plan", revision: subscription.revision, planCode: plan.code });
                }
              }} disabled={(current && selected && !data.testPlanActivationEnabled) || plansProducts.isMutating || (data.testPlanActivationEnabled && !canWrite)}>{data.testPlanActivationEnabled ? `Activate ${plan.name}` : current && selected ? "Current plan" : selected ? "Selected" : `Select ${plan.name}`}</button>
            </article>;
          })}
        </section>

        {selectedPlan && subscription && selectedPlan.code !== currentPlanCode && !data.testPlanActivationEnabled ? <section className="ui-v2-billing-plan-selection-summary" aria-live="polite">
          <div><span className="ui-v2-billing-kicker">Selected capacity</span><strong>{selectedPlan.name}</strong><p>{selectedPlan.businessLimitLabel || `${selectedPlan.businessLimit ?? "—"}`} businesses · {formatBytes(selectedPlan.storageContributionBytes)} contributed per active product · {selectedPlan.unlimitedInternalUsers ? "unlimited internal users" : "user policy controlled"}.</p></div>
          <div className="ui-v2-billing-plan-selection-summary__rule"><span>Effective rule</span><strong>Server-reviewed change</strong><small>Paid expansion requires payment confirmation. A reduction is scheduled at the current period end and revalidated before it becomes effective.</small><button type="button" className="ui-v2-button ui-v2-button--primary ui-v2-button--sm" disabled={!canWrite || plansProducts.isMutating} onClick={() => void run({ action: "change_plan", revision: subscription.revision, planCode: selectedPlan.code })}>Review {selectedPlan.name} change</button></div>
        </section> : null}

        {subscription?.scheduledPlanChange ? <section className="ui-v2-billing-change-review">
          <div className="ui-v2-billing-change-review__head"><div><span className="ui-v2-billing-kicker">Scheduled plan change</span><h2>{subscription.scheduledPlanChange.targetPlanCode}</h2><p>The current plan stays authoritative until the scheduled effective date.</p></div><div className="ui-v2-billing-change-review__state"><PrototypeStatus tone="warning">Scheduled</PrototypeStatus><span>{formatDate(subscription.scheduledPlanChange.effectiveAt)}</span></div></div>
          <button type="button" className="ui-v2-button ui-v2-button--secondary ui-v2-button--sm" disabled={!canWrite || plansProducts.isMutating} onClick={() => void run({ action: "cancel_plan_change", revision: subscription.revision })}>Cancel scheduled plan change</button>
        </section> : null}

        <section className="ui-v2-billing-product-configurator" aria-labelledby="billing-products-heading">
          <div className="ui-v2-billing-product-configurator__head"><div><span className="ui-v2-billing-kicker">Product access</span><h2 id="billing-products-heading">Choose products</h2><p>Products are purchased at account level and assigned to businesses separately. Product readiness remains owned by the corresponding module.</p></div><div className="ui-v2-billing-product-configurator__count"><strong>{data.products.filter((product) => product.subscriptionProduct?.effective).length}</strong><span>{subscription?.effective === false ? "read-only products" : "active products"}</span></div></div>
          <div className="ui-v2-billing-product-configurator__columns" aria-hidden="true"><span>Product</span><span>Price</span><span>Storage added</span><span>Status</span><span>Selection</span></div>
          <div className="ui-v2-billing-product-configurator__list">
            {data.products.map((product) => {
              const subProduct = product.subscriptionProduct;
              const active = Boolean(subProduct?.effective);
              const scheduled = subProduct?.status === "scheduled-removal";
              const planProduct = (selectedPlan ?? currentPlan)?.products.find((row) => row.code === product.code);
              const price = planProduct?.prices?.[interval];
              const priceLabel = price ? `${price.currency} ${formatSar(price.amountInclVat)}` : "Unavailable";
              return <div key={product.code} className="ui-v2-billing-product-option" data-selected={active || undefined} data-removal={scheduled || undefined}>
                <div className="ui-v2-billing-product-option__identity"><span className="ui-v2-billing-product-option__icon">{(() => { const Icon = productIcons[product.code] ?? PackageCheck; return <Icon size={15} />; })()}</span><div><strong>{product.name}</strong><small>{product.description}</small></div></div>
                <div className="ui-v2-billing-product-option__price"><strong>{priceLabel}</strong><span>{price ? `${interval === "yearly" ? "/ year" : "/ month"} · incl. VAT` : "No active price"}</span></div>
                <div className="ui-v2-billing-product-option__storage"><strong>{formatBytes((selectedPlan ?? currentPlan)?.storageContributionBytes ?? 0)}</strong><span>shared pool</span></div>
                <PrototypeStatus tone={subscription?.effective === false ? "neutral" : scheduled ? "warning" : active ? "success" : "neutral"}>{subscription?.effective === false && active ? "Read only" : scheduled ? `Removal ${formatDate(subProduct?.removalEffectiveAt)}` : active ? "Current" : "Available"}</PrototypeStatus>
                <button type="button" className={`ui-v2-button ui-v2-button--sm ui-v2-billing-product-option__action ${active && !scheduled ? "ui-v2-button--quiet" : "ui-v2-button--secondary"}`} disabled={!canWrite || plansProducts.isMutating || !subscription || subscription.effective === false || !planProduct?.available} onClick={() => {
                  if (!subscription) return;
                  if (!subProduct) void run({ action: "add_product", revision: subscription.revision, productCode: product.code });
                  else if (scheduled) void run({ action: "cancel_product_removal", revision: subProduct.revision, productCode: product.code });
                  else void run({ action: "remove_product", revision: subProduct.revision, productCode: product.code });
                }}>{!subProduct ? data.testPlanActivationEnabled ? "Activate product" : "Add product" : scheduled ? "Keep product" : "Remove at renewal"}</button>
              </div>;
            })}
          </div>
        </section>

        {selectedBusiness ? <section className="ui-v2-billing-foundation-grid ui-v2-billing-plans-context" aria-label="Selected business product assignments">
          {data.products.filter((product) => product.subscriptionProduct?.effective).map((product) => {
            const subProduct = product.subscriptionProduct!;
            const assignment = product.assignments?.find((row) => row.businessId === selectedBusinessId && row.effective);
            const scheduled = subProduct.status === "scheduled-removal";
            return <article key={`assignment-${product.code}`}><span>{product.name}</span><strong>{assignment ? "Assigned" : "Not assigned"}</strong><p>{selectedBusiness.name} · Business assignment is separate from the account-level product subscription.</p><button type="button" className="ui-v2-button ui-v2-button--quiet ui-v2-button--sm" disabled={!canWrite || plansProducts.isMutating || scheduled} onClick={() => {
              if (!selectedBusinessId) return;
              if (assignment) void run({ action: "unassign_business", revision: assignment.revision, productCode: product.code, businessId: selectedBusinessId });
              else void run({ action: "assign_business", revision: subProduct.revision, productCode: product.code, businessId: selectedBusinessId });
            }}>{assignment ? "Remove business access" : "Assign business"}</button></article>;
          })}
        </section> : null}

        <section className="ui-v2-billing-storage-configurator" aria-labelledby="billing-storage-heading">
          <div className="ui-v2-billing-storage-configurator__head"><div><span className="ui-v2-billing-kicker">Shared capacity</span><h2 id="billing-storage-heading">Configure shared storage</h2><p>Included storage contribution, retained-file usage and available capacity packs are authoritative. Purchased capacity is granted only after verified provider confirmation.</p></div></div>
          {data.storageOffers.length ? <div className="ui-v2-billing-product-configurator__list">
            {data.storageOffers.map((offer) => <div key={offer.code} className="ui-v2-billing-product-option">
              <div className="ui-v2-billing-product-option__identity"><span className="ui-v2-billing-product-option__icon"><Database size={15} /></span><div><strong>{offer.name}</strong><small>One-time pooled capacity · {formatBytes(offer.capacityBytes)}</small></div></div>
              <div className="ui-v2-billing-product-option__price"><strong>{offer.currency} {formatSar(offer.amountInclVat)}</strong><span>one-time · incl. VAT</span></div>
              <div className="ui-v2-billing-product-option__storage"><strong>{formatBytes(offer.capacityBytes)}</strong><span>shared pool</span></div>
              <PrototypeStatus tone="info">Available</PrototypeStatus>
              <button type="button" className="ui-v2-button ui-v2-button--secondary ui-v2-button--sm" disabled={!canWrite || plansProducts.isMutating || !subscription} onClick={() => { if (subscription) void run({ action: "add_storage", revision: subscription.revision, offerCode: offer.code }); }}>Add storage</button>
            </div>)}
          </div> : <div className="ui-v2-billing-storage-pool-note"><span className="ui-v2-billing-icon"><Database size={16} /></span><div><strong>No storage capacity packs are currently offered.</strong><p>Included storage remains authoritative. New capacity pricing appears here only when configured in Django Billing.</p></div></div>}
          <div className="ui-v2-billing-storage-pool-note"><span className="ui-v2-billing-icon"><Database size={16} /></span><div><strong>No dummy usage or add-on pricing is shown.</strong><p>Plan reductions and product removals are storage-validated by the backend before they can be scheduled; unsafe reductions are blocked.</p></div></div>
        </section>
      </div>
      <aside className="ui-v2-billing-order-summary" aria-label="Current subscription summary" aria-live="polite">
        <div className="ui-v2-billing-order-summary__head"><div><span className="ui-v2-billing-kicker">Order summary</span><h2>{selectedPlan?.name ?? "Subscription"}</h2></div><PrototypeStatus tone={selectedPlan?.code === currentPlanCode ? "success" : "info"}>{selectedPlan?.code === currentPlanCode ? "Current" : "Selected"}</PrototypeStatus></div>
        <div className="ui-v2-billing-order-summary__meta">
          <div><span>Cadence</span><strong>{interval === "yearly" ? "Yearly" : "Monthly"}</strong></div>
          <div><span>Products</span><strong>{orderLines.length} active</strong></div>
          <div><span>Businesses</span><strong>{selectedPlan?.businessLimitLabel || selectedPlan?.businessLimit || "Account policy"}</strong></div>
          <div><span>Storage</span><strong>{formatBytes((selectedPlan?.storageContributionBytes ?? 0) * orderLines.length)}</strong></div>
        </div>
        <div className="ui-v2-billing-order-summary__products"><div className="ui-v2-billing-order-summary__section-head"><span>Products</span><small>{orderLines.length} selected</small></div>{orderLines.length ? orderLines.map(({ product, price }) => <div key={`summary-${product.code}`} className="ui-v2-billing-order-summary__product"><span>{product.name}</span><strong>{price.currency} {formatSar(price.amountInclVat)}</strong></div>) : <p className="ui-v2-billing-order-summary__empty">No active products are included yet.</p>}</div>
        <div className="ui-v2-billing-order-summary__totals"><div><span>Subtotal</span><strong>SAR {formatSar(String(orderSubtotal))}</strong></div><div><span>VAT</span><strong>SAR {formatSar(String(orderVat))}</strong></div></div>
        <div className="ui-v2-billing-order-summary__total"><span>{interval === "yearly" ? "Yearly total" : "Monthly total"}</span><strong>SAR {formatSar(String(orderTotal))}</strong><small>Including VAT</small></div>
        <button type="button" className="ui-v2-button ui-v2-button--primary ui-v2-billing-order-summary__continue" disabled={!canWrite || !selectedPlan || plansProducts.isMutating || (!data.testPlanActivationEnabled && selectedPlan.code === currentPlanCode)} onClick={() => { if (selectedPlan && subscription) void run({ action: "change_plan", revision: subscription.revision, planCode: selectedPlan.code }); }}>{plansProducts.isMutating ? "Applying…" : data.testPlanActivationEnabled ? `Activate ${selectedPlan?.name ?? "plan"}` : selectedPlan?.code === currentPlanCode ? "Current subscription" : `Review ${selectedPlan?.name ?? "plan"} change`}<ArrowRight size={14} /></button>
        <p className="ui-v2-billing-order-summary__note">{data.testPlanActivationEnabled ? "Testing mode activates the selected plan and its products immediately without payment." : "Final payable amounts and effective dates are recalculated by the Billing backend before confirmation."}</p>
      </aside>
    </div>
  </div>;
}

function storageStatusMeta(status?: BillingStorageStatus) {
  if (status === "over_capacity") return { label: "Over capacity", tone: "danger" as const };
  if (status === "at_capacity") return { label: "At capacity", tone: "danger" as const };
  if (status === "near_capacity") return { label: "Near capacity", tone: "warning" as const };
  if (status === "monitor_usage") return { label: "Monitor usage", tone: "warning" as const };
  if (status === "measurement_incomplete") return { label: "Measurement incomplete", tone: "warning" as const };
  return { label: "Within limits", tone: "success" as const };
}

function UsageStorageProduction({ data, onManageStorage }: { data: BillingUsageStorageSnapshot; onManageStorage: () => void }) {
  if (!data.available || !data.storage || !data.capacity) {
    return <section className="ui-v2-section ui-v2-billing-foundation-message" role="status"><AlertTriangle size={16} /><div><strong>Usage & storage is not available yet.</strong><p>A production Billing account and subscription are required before shared-storage capacity can be measured.</p></div></section>;
  }
  const storage = data.storage;
  const capacity = data.capacity;
  const statusMeta = storageStatusMeta(storage.status);
  const products = data.products.filter((product) => product.usedBytes > 0 || product.contributionBytes > 0);
  const totalContribution = products.reduce((sum, product) => sum + product.contributionBytes, 0);

  return <div className="ui-v2-billing-tab-stack ui-v2-billing-usage-workspace">
    <section className="ui-v2-billing-tab-intro ui-v2-billing-usage-intro">
      <div><span className="ui-v2-billing-kicker">Capacity</span><h2>Usage & storage</h2><p>Monitor business capacity and the shared storage pool. Product figures show where storage is used; they are not separate product quotas.</p></div>
      <div className="ui-v2-billing-usage-intro__actions"><PrototypeStatus tone={statusMeta.tone}>{statusMeta.label}</PrototypeStatus><button type="button" className="ui-v2-button ui-v2-button--secondary ui-v2-button--sm" onClick={onManageStorage}>Add storage</button></div>
    </section>

    <section className="ui-v2-billing-usage-capacity" aria-label="Current subscription capacity">
      <article>
        <span className="ui-v2-billing-usage-capacity__icon"><Building2 size={16} /></span>
        <div><span>Businesses</span><strong>{capacity.businessLimit == null ? `${capacity.usedBusinesses}` : `${capacity.usedBusinesses} of ${capacity.businessLimit}`}</strong><small>{capacity.availableBusinesses == null ? "Account capacity" : `${capacity.availableBusinesses} business slots available`}</small></div>
      </article>
      <article data-primary="true">
        <span className="ui-v2-billing-usage-capacity__icon"><Database size={16} /></span>
        <div><span>Shared storage</span><strong>{formatBytes(storage.usedBytes)} of {formatBytes(storage.totalBytes)}</strong><small>{formatBytes(storage.remainingBytes)} available</small></div>
      </article>
      <article>
        <span className="ui-v2-billing-usage-capacity__icon"><Users size={16} /></span>
        <div><span>Internal users</span><strong>{capacity.activeInternalUsers} active</strong><small>Unlimited · no seat fee</small></div>
      </article>
      <article>
        <span className="ui-v2-billing-usage-capacity__icon"><PackageCheck size={16} /></span>
        <div><span>Active products</span><strong>{capacity.activeProducts} products</strong><small>{`${capacity.activeProducts} × ${formatBytes(capacity.storageContributionPerProductBytes)} contribution`}</small></div>
      </article>
    </section>

    <section className="ui-v2-billing-usage-storage-hero" aria-labelledby="billing-storage-pool-title">
      <div className="ui-v2-billing-usage-storage-hero__head">
        <div><span className="ui-v2-billing-kicker">Shared storage pool</span><h3 id="billing-storage-pool-title">{formatBytes(storage.usedBytes)} used</h3><p>{formatBytes(storage.totalBytes)} is available across the current {data.subscription?.planName ?? "Billing"} subscription. All active products and businesses draw from the same pool.</p></div>
        <div className="ui-v2-billing-usage-storage-hero__amount"><strong>{storage.percentage}%</strong><span>of pool used</span></div>
      </div>
      <div className="ui-v2-billing-usage-storage-track" role="progressbar" aria-label="Shared storage used" aria-valuemin={0} aria-valuemax={100} aria-valuenow={Math.min(Math.round(storage.percentage), 100)}><span style={{ width: `${Math.min(storage.percentage, 100)}%` }} /></div>
      <div className="ui-v2-billing-usage-storage-hero__foot"><span><strong>{formatBytes(storage.remainingBytes)}</strong> available</span><span><strong>{formatBytes(storage.includedBytes)}</strong> included contribution</span><span><strong>{formatBytes(storage.addonBytes)}</strong> extra storage</span></div>
    </section>

    <div className="ui-v2-billing-usage-layout">
      <section className="ui-v2-billing-usage-register" aria-labelledby="billing-product-storage-title">
        <div className="ui-v2-billing-usage-register__title"><div><span className="ui-v2-billing-kicker">Storage breakdown</span><h3 id="billing-product-storage-title">Usage by product</h3><p>These figures explain consumption of the shared pool; no product is restricted to its individual contribution.</p></div></div>
        <div className="ui-v2-billing-usage-register__head" role="row"><span>Product</span><span>Used</span><span>Pool usage</span><span>Contribution</span></div>
        {products.map((product) => {
          const Icon = productIcons[product.code] ?? PackageCheck;
          const poolPercent = storage.totalBytes > 0 ? (product.usedBytes / storage.totalBytes) * 100 : 0;
          return <div key={product.code} className="ui-v2-billing-usage-row" role="row">
            <div className="ui-v2-billing-usage-row__product" role="cell"><span className="ui-v2-billing-icon"><Icon size={14} /></span><div><strong>{product.name}</strong><small>{product.complete ? "Authoritative measured usage" : "Measurement incomplete"}</small></div></div>
            <strong className="ui-v2-billing-usage-row__amount" role="cell">{formatBytes(product.usedBytes)}</strong>
            <div className="ui-v2-billing-usage-row__meter" role="cell"><div aria-hidden="true"><span style={{ width: `${Math.min(poolPercent, 100)}%` }} /></div><small>{Math.round(poolPercent)}% of total pool</small></div>
            <div className="ui-v2-billing-usage-row__contribution" role="cell"><strong>+{formatBytes(product.contributionBytes)}</strong><small>to shared pool</small></div>
          </div>;
        })}
      </section>

      <aside className="ui-v2-billing-usage-side">
        <section className="ui-v2-billing-usage-policy">
          <span className="ui-v2-billing-kicker">How capacity is formed</span><h3>{formatBytes(storage.totalBytes)} total</h3>
          <dl><div><dt>{capacity.activeProducts} active products</dt><dd>{formatBytes(totalContribution)}</dd></div><div><dt>Extra storage</dt><dd>{formatBytes(storage.addonBytes)}</dd></div>{storage.adjustmentBytes !== 0 ? <div><dt>Account adjustment</dt><dd>{storage.adjustmentBytes > 0 ? "+" : "−"}{formatBytes(Math.abs(storage.adjustmentBytes))}</dd></div> : null}<div data-total="true"><dt>Total pool</dt><dd>{formatBytes(storage.totalBytes)}</dd></div></dl>
          <button type="button" className="ui-v2-button ui-v2-button--secondary ui-v2-button--sm" onClick={onManageStorage}>Manage storage capacity</button>
        </section>
        <section className="ui-v2-billing-usage-policy"><span className="ui-v2-billing-kicker">Capacity policy</span><h3>What happens near the limit</h3><ul><li><strong>80%</strong><span>Usage notice</span></li><li><strong>90%</strong><span>Capacity warning</span></li><li><strong>100%</strong><span>Normal new uploads can be restricted</span></li></ul><p>Required compliance evidence may complete an in-progress statutory transaction even if that temporarily places the business over its allowance. Existing records are never silently deleted.</p></section>
      </aside>
    </div>

    {!storage.measurementComplete ? <section className="ui-v2-billing-foundation-message ui-v2-billing-usage-note" role="alert"><AlertTriangle size={16} /><div><strong>Some retained files could not be measured.</strong><p>Usage is shown as a lower bound and storage-reducing subscription changes are fail-closed until all referenced artifacts are measurable.</p></div></section> : null}
    <section className="ui-v2-billing-foundation-message ui-v2-billing-usage-note"><Database size={16} /><div><strong>Storage is pooled across the account.</strong><p>Payroll may use more storage than Inventory, or Documents more than Accounting. Only combined account usage is compared with the total entitlement. Storage add-on capacity is granted only after authoritative payment/provider confirmation.</p></div></section>
  </div>;
}


function formatMoney(value?: string | null, currency = "SAR") {
  const amount = Number(value ?? NaN);
  if (!Number.isFinite(amount)) return "—";
  return `${currency} ${new Intl.NumberFormat("en-SA", { minimumFractionDigits: 2, maximumFractionDigits: 2 }).format(amount)}`;
}

function vatPercent(value: string) {
  const number = Number(value);
  if (!Number.isFinite(number)) return "—";
  return `${new Intl.NumberFormat("en-SA", { maximumFractionDigits: 2 }).format(number * 100)}%`;
}


function billingRecordTone(status: BillingHistoryStatus): StatusMeta["tone"] {
  if (status === "Paid") return "success";
  if (status === "Pending") return "warning";
  if (status === "Failed") return "danger";
  if (status === "Credited" || status === "Refunded") return "info";
  return "neutral";
}

function BillingHistoryProduction() {
  const [statusFilter, setStatusFilter] = useState<"All" | BillingHistoryStatus>("All");
  const [queryText, setQueryText] = useState("");
  const [selectedRecord, setSelectedRecord] = useState<BillingHistoryRecord | null>(null);
  const [emailedReference, setEmailedReference] = useState<string | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);
  const history = useBillingHistory(queryText, statusFilter, true);
  const data = history.data;

  if (history.isLoading) return <section className="ui-v2-section ui-v2-billing-foundation-message" role="status"><ReceiptText size={16} /><div><strong>Loading billing records…</strong><p>Reading authoritative invoices, credits, refunds and payment references.</p></div></section>;
  if (history.isError || !data) return <section className="ui-v2-section ui-v2-billing-foundation-message" role="alert"><AlertTriangle size={16} /><div><strong>Billing history could not be loaded.</strong><p>Production Billing remains fail-closed; prototype invoice, payment and refund records are not shown.</p></div></section>;

  const download = async (record: BillingHistoryRecord) => {
    setActionError(null);
    try {
      await history.downloadRecord({ kind: record.recordKind, id: record.id, filename: record.evidenceFileName || `${record.reference}.csv` });
    } catch {
      setActionError("The billing record could not be downloaded. No local fallback was generated.");
    }
  };
  const email = async (record: BillingHistoryRecord) => {
    setActionError(null);
    try {
      await history.emailRecord({ kind: record.recordKind, id: record.id });
      setEmailedReference(record.reference);
      window.setTimeout(() => setEmailedReference(null), 2400);
    } catch {
      setActionError("The billing record email could not be sent. The retained record remains unchanged.");
    }
  };
  const exportRegister = async () => {
    setActionError(null);
    try { await history.exportRegister(); } catch { setActionError("The authoritative billing register could not be exported."); }
  };
  const payWithPayPal = async (record: BillingHistoryRecord) => {
    setActionError(null);
    try {
      const order = await history.createPayPalOrder(record.id);
      window.location.assign(order.approvalUrl);
    } catch {
      setActionError("PayPal checkout could not be started. The invoice remains unpaid and access was not changed.");
    }
  };

  return <div className="ui-v2-billing-tab-stack ui-v2-billing-admin-history">
    <section className="ui-v2-billing-tab-intro ui-v2-billing-admin-intro">
      <div><span className="ui-v2-billing-kicker">Account records</span><h2>Billing history</h2><p>Review tax invoices, credits, refunds and payment references for the account subscription.</p></div>
      <button type="button" className="ui-v2-button ui-v2-button--secondary ui-v2-button--sm" onClick={() => void exportRegister()}><Download size={13} /> Export register</button>
    </section>

    {actionError ? <section className="ui-v2-billing-foundation-message" role="alert"><AlertTriangle size={15} /><div><strong>Billing action unavailable</strong><p>{actionError}</p></div></section> : null}

    <section className="ui-v2-billing-admin-metrics" aria-label="Billing record summary">
      <article><span>Paid in shown period</span><strong>{formatMoney(data.summary.paidTotal, data.summary.currency)}</strong><small>{data.summary.paidCount} settled invoice{data.summary.paidCount === 1 ? "" : "s"}</small></article>
      <article><span>Credits & refunds</span><strong>{formatMoney(data.summary.creditsRefundsTotal, data.summary.currency)}</strong><small>Retained as separate billing evidence</small></article>
      <article><span>Next renewal</span><strong>{formatDate(data.summary.nextRenewal)}</strong><small>{data.summary.planName ? `${data.summary.planName}${data.summary.billingInterval ? ` · ${data.summary.billingInterval.replaceAll("_", " ")}` : ""}` : "No active renewal"}</small></article>
      <article><span>Billing contact</span><strong>{data.summary.billingContact || "Not configured"}</strong><small>Invoice delivery destination</small></article>
    </section>

    <section className="ui-v2-billing-admin-register">
      <div className="ui-v2-billing-admin-toolbar">
        <label className="ui-v2-billing-admin-search"><span className="ui-v2-sr-only">Search billing records</span><input className="ui-v2-input" value={queryText} onChange={(event) => setQueryText(event.target.value)} placeholder="Search invoice, period or product" /></label>
        <label className="ui-v2-billing-admin-filter"><span>Status</span><select className="ui-v2-select" value={statusFilter} onChange={(event) => setStatusFilter(event.target.value as "All" | BillingHistoryStatus)}><option>All</option><option>Paid</option><option>Pending</option><option>Credited</option><option>Refunded</option><option>Failed</option></select></label>
        <span className="ui-v2-billing-admin-result-count">{data.pagination.total} record{data.pagination.total === 1 ? "" : "s"}</span>
      </div>

      <div className="ui-v2-billing-history-wrap ui-v2-billing-admin-history-wrap">
        <table className="ui-v2-billing-history-table ui-v2-billing-admin-history-table">
          <thead><tr><th>Reference</th><th>Date / period</th><th>Subscription</th><th>Subtotal</th><th>VAT</th><th>Total</th><th>Status</th><th aria-label="Actions" /></tr></thead>
          <tbody>{data.records.map((row) => <tr key={`${row.recordKind}-${row.id}`}>
            <td><div className="ui-v2-billing-admin-reference"><strong>{row.reference}</strong><small>{row.type}</small></div></td>
            <td><div className="ui-v2-billing-admin-cell-stack"><strong>{formatDate(row.date)}</strong><small>{row.period}</small></div></td>
            <td><div className="ui-v2-billing-admin-cell-stack"><strong>{row.plan}</strong><small>{row.products}</small></div></td>
            <td className="ui-v2-billing-number">{formatMoney(row.subtotal, row.currency)}</td>
            <td className="ui-v2-billing-number">{formatMoney(row.vat, row.currency)}</td>
            <td className="ui-v2-billing-number"><strong>{formatMoney(row.total, row.currency)}</strong></td>
            <td><PrototypeStatus tone={billingRecordTone(row.status)}>{row.status}</PrototypeStatus></td>
            <td><div className="ui-v2-billing-admin-actions"><button type="button" className="ui-v2-button ui-v2-button--quiet ui-v2-button--sm" onClick={() => setSelectedRecord(row)} aria-label={`View ${row.reference}`}><Eye size={13} /> View</button><button type="button" className="ui-v2-button ui-v2-button--quiet ui-v2-button--sm" onClick={() => void download(row)} aria-label={`Download ${row.reference}`}><Download size={13} /></button></div></td>
          </tr>)}</tbody>
        </table>
        {data.records.length === 0 ? <div className="ui-v2-billing-admin-empty"><ReceiptText size={18} /><strong>No billing records match these filters.</strong><span>Clear the search or choose another status.</span></div> : null}
      </div>
    </section>

    {selectedRecord ? <section className="ui-v2-billing-record-inspector" aria-live="polite">
      <div className="ui-v2-billing-record-inspector__head">
        <div><span className="ui-v2-billing-kicker">Billing record</span><div className="ui-v2-billing-title-row"><h3>{selectedRecord.reference}</h3><PrototypeStatus tone={billingRecordTone(selectedRecord.status)}>{selectedRecord.status}</PrototypeStatus></div><p>{selectedRecord.type} · {selectedRecord.period}</p></div>
        <div className="ui-v2-billing-record-inspector__actions">{data.paypalCheckoutEnabled && selectedRecord.recordKind === "invoice" && selectedRecord.status === "Pending" ? <button type="button" className="ui-v2-button ui-v2-button--primary ui-v2-button--sm" disabled={history.isPreparingPayPal} onClick={() => void payWithPayPal(selectedRecord)}><CreditCard size={13} /> {history.isPreparingPayPal ? "Opening PayPal…" : `Pay ${formatMoney(selectedRecord.total, selectedRecord.currency)}`}</button> : null}<button type="button" className="ui-v2-button ui-v2-button--secondary ui-v2-button--sm" disabled={!data.emailCopyEnabled || history.isEmailing} onClick={() => void email(selectedRecord)}><Mail size={13} /> {emailedReference === selectedRecord.reference ? "Sent" : "Email copy"}</button><button type="button" className="ui-v2-button ui-v2-button--secondary ui-v2-button--sm" onClick={() => void download(selectedRecord)}><Download size={13} /> Download</button><button type="button" className="ui-v2-button ui-v2-button--quiet ui-v2-button--sm" onClick={() => setSelectedRecord(null)}>Close</button></div>
      </div>
      <dl className="ui-v2-billing-record-inspector__facts">
        <div><dt>Plan</dt><dd>{selectedRecord.plan}</dd></div>
        <div><dt>Products</dt><dd>{selectedRecord.products}</dd></div>
        <div><dt>Subtotal</dt><dd>{formatMoney(selectedRecord.subtotal, selectedRecord.currency)}</dd></div>
        <div><dt>VAT</dt><dd>{formatMoney(selectedRecord.vat, selectedRecord.currency)}</dd></div>
        <div data-total="true"><dt>Total</dt><dd>{formatMoney(selectedRecord.total, selectedRecord.currency)}</dd></div>
        <div><dt>Payment reference</dt><dd>{selectedRecord.paymentReference ?? "Not applicable"}</dd></div>
      </dl>
      <div className="ui-v2-billing-record-inspector__note"><FileCheck2 size={15} /><p>{data.paypalCheckoutEnabled && selectedRecord.recordKind === "invoice" && selectedRecord.status === "Pending" ? "PayPal/card checkout uses this exact server-held invoice total. Access activates only after the backend verifies a completed PayPal capture." : "Billing records are immutable account evidence. Corrections are represented by a separate credit/refund record rather than editing the original invoice."}</p></div>
    </section> : null}
  </div>;
}

function paymentAccountCopy(status: BillingSubscriptionLifecycle) {
  const messages: Partial<Record<BillingSubscriptionLifecycle, { title: string; copy: string }>> = {
    trialing: { title: "Trial subscription", copy: "Billing identity is active for the account. A paid renewal must still be confirmed by the production payment lifecycle before paid entitlement changes are applied." },
    "payment-pending": { title: "Payment confirmation is pending", copy: "Existing entitlements remain unchanged while the billing backend waits for an authoritative provider result." },
    "past-due": { title: "Payment requires attention", copy: "The latest renewal is past due. Verified provider recovery can restore the subscription; the server advances overdue state according to the configured grace policy." },
    grace: { title: "Grace period is active", copy: "Existing access is temporarily retained according to the server subscription state while billing recovery is pending." },
    restricted: { title: "Paid operations are restricted", copy: "Billing state is authoritative. Updating legal identity does not bypass subscription restrictions or reactivate paid products." },
    "cancel-scheduled": { title: "Cancellation is scheduled", copy: "The current subscription remains effective only until its server-owned cancellation date." },
    suspended: { title: "Subscription is suspended", copy: "Commercial access is suspended. Billing identity remains retained as account evidence." },
  };
  return messages[status] ?? null;
}

function PaymentBillingContent({ data, saveProfile, saving, saved, preparePaymentMethodHandoff, preparingPaymentMethodHandoff }: {
  data: BillingPaymentBillingSnapshot;
  saveProfile: (input: { revision: number; legalName: string; vatNumber: string; billingEmail: string; address: string; city: string; country: string; postalCode: string }) => Promise<unknown>;
  saving: boolean;
  saved: boolean;
  preparePaymentMethodHandoff: () => Promise<{ url: string }>;
  preparingPaymentMethodHandoff: boolean;
}) {
  const [editingProfile, setEditingProfile] = useState(false);
  const [paymentUpdateOpen, setPaymentUpdateOpen] = useState(false);
  const [draft, setDraft] = useState({ ...data.profile });
  const subscription = data.subscription;
  const statusMeta = subscription ? lifecycle[subscription.status] : { label: "No subscription", tone: "neutral" as const, health: "No generic subscription" };
  const accountCopy = subscription ? paymentAccountCopy(subscription.status) : null;
  const method = data.paymentMethod ?? null;
  const methodTitle = method
    ? `${method.brand || method.displayLabel || "Payment method"}${method.lastFour ? ` ···· ${method.lastFour}` : ""}`
    : "No payment method on file";
  const methodExpiry = method?.expiryMonth && method?.expiryYear
    ? `Expires ${String(method.expiryMonth).padStart(2, "0")}/${String(method.expiryYear).slice(-2)} · provider-managed`
    : method ? "Provider-managed reference" : "Payment provider setup has not supplied a default method";
  const canSave = data.profileWritesEnabled && !saving && Boolean(draft.legalName.trim() && draft.billingEmail.trim() && draft.address.trim() && draft.city.trim() && draft.country.trim());

  const update = (key: keyof typeof draft, value: string) => setDraft((current) => ({ ...current, [key]: value }));
  const cancel = () => { setDraft({ ...data.profile }); setEditingProfile(false); };
  const commit = async () => {
    if (!canSave) return;
    await saveProfile({
      revision: data.profile.revision,
      legalName: draft.legalName,
      vatNumber: draft.vatNumber,
      billingEmail: draft.billingEmail,
      address: draft.address,
      city: draft.city,
      country: draft.country,
      postalCode: draft.postalCode,
    });
    setEditingProfile(false);
  };

  return <div className="ui-v2-billing-tab-stack ui-v2-billing-payment-admin">
    <section className="ui-v2-billing-tab-intro ui-v2-billing-admin-intro">
      <div><span className="ui-v2-billing-kicker">Billing profile</span><h2>Payment & billing</h2><p>Manage renewal payment, legal billing identity, VAT information and invoice delivery without exposing card credentials to application users.</p></div>
      {saved ? <PrototypeStatus tone="success">Billing details saved</PrototypeStatus> : <PrototypeStatus tone={statusMeta.tone}>{subscription?.status === "active" ? "In good standing" : statusMeta.label}</PrototypeStatus>}
    </section>

    {accountCopy ? <section className="ui-v2-billing-payment-account-state" data-state={subscription?.status} role={subscription?.status === "past-due" || subscription?.status === "restricted" ? "alert" : "status"}>
      <span aria-hidden="true"><AlertTriangle size={16} /></span><div><strong>{accountCopy.title}</strong><p>{accountCopy.copy}</p></div>
    </section> : null}

    <section className="ui-v2-billing-payment-admin-summary" aria-label="Payment and renewal summary">
      <article><span className="ui-v2-billing-icon"><CreditCard size={16} /></span><div><span>Default payment method</span><strong>{methodTitle}</strong><small>{methodExpiry}</small></div><button type="button" className="ui-v2-button ui-v2-button--secondary ui-v2-button--sm" onClick={() => setPaymentUpdateOpen((value) => !value)}>Update</button></article>
      <article><span className="ui-v2-billing-icon"><CalendarDays size={16} /></span><div><span>Next renewal</span><strong>{formatDate(subscription?.currentPeriodEnd)}</strong><small>{subscription ? `${subscription.planName} · ${subscription.billingInterval.replaceAll("_", " ")}` : "No active renewal"}</small></div><div className="ui-v2-billing-payment-admin-summary__amount"><span>Expected charge</span><strong>{data.renewalEstimateAvailable ? formatMoney(data.renewalEstimate?.amountInclVat, data.renewalEstimate?.currency) : "—"}</strong></div></article>
      <article><span className="ui-v2-billing-icon"><ReceiptText size={16} /></span><div><span>Invoice delivery</span><strong>{data.invoiceDeliveryEmail || "Not configured"}</strong><small>Tax invoices and account billing notices</small></div></article>
    </section>

    {paymentUpdateOpen ? <section className="ui-v2-billing-payment-method-panel" aria-live="polite">
      <div className="ui-v2-billing-payment-method-panel__copy"><span className="ui-v2-billing-kicker">Secure payment method</span><h3>Replace payment method</h3><p>Card details are collected and tokenized only by the configured hosted payment provider. This application retains non-sensitive provider references and display metadata; raw card credentials never pass through the Billing UI.</p></div>
      <div className="ui-v2-billing-payment-method-panel__actions"><PrototypeStatus tone={data.paymentMethodUpdatesEnabled ? "success" : "warning"}>{data.paymentMethodUpdatesEnabled ? "Provider ready" : "Protected"}</PrototypeStatus><button type="button" className="ui-v2-button ui-v2-button--quiet ui-v2-button--sm" onClick={() => setPaymentUpdateOpen(false)}>Close</button><button type="button" className="ui-v2-button ui-v2-button--primary ui-v2-button--sm" disabled={!data.paymentMethodUpdatesEnabled || preparingPaymentMethodHandoff} onClick={() => void preparePaymentMethodHandoff().then((handoff) => { if (handoff.url) window.location.assign(handoff.url); })}><LockKeyhole size={13} /> {preparingPaymentMethodHandoff ? "Preparing…" : "Continue securely"}</button></div>
    </section> : null}

    <div className="ui-v2-billing-payment-admin-layout">
      <section className="ui-v2-billing-billing-identity">
        <div className="ui-v2-billing-billing-identity__head"><div><span className="ui-v2-billing-kicker">Legal billing identity</span><h3>Billing details</h3><p>Used for account invoices and tax records. This does not change the business profile or user permissions.</p></div>{!editingProfile ? <button type="button" className="ui-v2-button ui-v2-button--secondary ui-v2-button--sm" onClick={() => setEditingProfile(true)} disabled={!data.profileWritesEnabled}><Pencil size={13} /> Edit details</button> : null}</div>
        {editingProfile ? <div className="ui-v2-billing-billing-form">
          <label className="ui-v2-field"><span className="ui-v2-field__label">Legal business name</span><input className="ui-v2-input" value={draft.legalName} onChange={(event) => update("legalName", event.target.value)} /></label>
          <label className="ui-v2-field"><span className="ui-v2-field__label">VAT number</span><input className="ui-v2-input" value={draft.vatNumber} onChange={(event) => update("vatNumber", event.target.value)} inputMode="numeric" /></label>
          <label className="ui-v2-field"><span className="ui-v2-field__label">Billing email</span><input type="email" className="ui-v2-input" value={draft.billingEmail} onChange={(event) => update("billingEmail", event.target.value)} /></label>
          <label className="ui-v2-field"><span className="ui-v2-field__label">Country</span><input className="ui-v2-input" value={draft.country} onChange={(event) => update("country", event.target.value)} /></label>
          <label className="ui-v2-field ui-v2-billing-billing-form__wide"><span className="ui-v2-field__label">Billing address</span><input className="ui-v2-input" value={draft.address} onChange={(event) => update("address", event.target.value)} /></label>
          <label className="ui-v2-field"><span className="ui-v2-field__label">City</span><input className="ui-v2-input" value={draft.city} onChange={(event) => update("city", event.target.value)} /></label>
          <div className="ui-v2-billing-billing-form__actions"><button type="button" className="ui-v2-button ui-v2-button--quiet ui-v2-button--sm" onClick={cancel} disabled={saving}>Cancel</button><button type="button" className="ui-v2-button ui-v2-button--primary ui-v2-button--sm" onClick={() => void commit()} disabled={!canSave}>{saving ? "Saving…" : "Save billing details"}</button></div>
        </div> : <dl className="ui-v2-billing-billing-identity__facts">
          <div><dt>Legal name</dt><dd>{data.profile.legalName || "Not configured"}</dd></div>
          <div><dt>VAT number</dt><dd>{data.profile.vatNumber || "Not provided"}</dd></div>
          <div><dt>Billing email</dt><dd>{data.profile.billingEmail || "Not configured"}</dd></div>
          <div><dt>Country</dt><dd>{data.profile.country || "Not configured"}</dd></div>
          <div data-wide="true"><dt>Billing address</dt><dd>{data.profile.address ? `${data.profile.address}${data.profile.city ? `, ${data.profile.city}` : ""}` : "Not configured"}</dd></div>
        </dl>}
      </section>

      <aside className="ui-v2-billing-payment-policy">
        <span className="ui-v2-billing-kicker">Account billing controls</span><h3>Renewal & evidence</h3>
        <div className="ui-v2-billing-payment-policy__rows">
          <div><span>Automatic renewal</span><strong>{subscription ? subscription.automaticRenewal ? "Enabled" : subscription.cancelAtPeriodEnd ? "Cancellation scheduled" : "Disabled" : "—"}</strong></div>
          <div><span>Billing cadence</span><strong>{subscription?.billingInterval ? subscription.billingInterval.replaceAll("_", " ") : "—"}</strong></div>
          <div><span>Invoice currency</span><strong>{subscription?.currency ?? data.renewalEstimate?.currency ?? "—"}</strong></div>
          <div><span>VAT presentation</span><strong>{vatPercent(data.vatRate)}</strong></div>
        </div>
        <div className="ui-v2-billing-payment-policy__note"><Banknote size={15} /><p>Refunds, credits and payment retries create separate retained Billing records. Paid invoices are never rewritten after issuance.</p></div>
      </aside>
    </div>

    {!data.renewalEstimateAvailable && subscription ? <section className="ui-v2-billing-foundation-message" role="status"><AlertTriangle size={16} /><div><strong>Renewal estimate is unavailable.</strong><p>The backend could not resolve a complete current price set, so the browser does not invent an expected charge.</p></div></section> : null}
    <section className="ui-v2-billing-foundation-message"><ShieldCheck size={16} /><div><strong>Billing and payment truth remains server-authoritative.</strong><p>The frontend never stores raw card details or marks a provider payment successful on its own. Payment-provider tokens, invoice issuance, VAT totals, credits, refunds and renewal execution remain backend/provider responsibilities.</p></div></section>
  </div>;
}

function PaymentBillingProduction() {
  const payment = useBillingPaymentBilling(true);
  if (payment.isLoading) return <section className="ui-v2-section ui-v2-billing-foundation-message" role="status"><CreditCard size={16} /><div><strong>Loading Payment & billing…</strong><p>Reading authoritative billing identity, renewal estimate and provider-managed payment-method references.</p></div></section>;
  if (payment.isError || !payment.data) return <section className="ui-v2-section ui-v2-billing-foundation-message" role="alert"><AlertTriangle size={16} /><div><strong>Payment & billing could not be loaded.</strong><p>{billingLoadErrorMessage(payment.error)} Production Billing remains fail-closed; no prototype card, billing identity or renewal figures are shown.</p><button type="button" className="ui-v2-button ui-v2-button--secondary ui-v2-button--sm" onClick={() => { void payment.refetch(); }}><RefreshCw size={13} /> Retry</button></div></section>;
  return <PaymentBillingContent key={`billing-profile-${payment.data.profile.revision}`} data={payment.data} saveProfile={payment.saveProfile} saving={payment.isSavingProfile} saved={Boolean(payment.profileMutationData)} preparePaymentMethodHandoff={payment.preparePaymentMethodHandoff} preparingPaymentMethodHandoff={payment.isPreparingPaymentMethodHandoff} />;
}


export function BillingProductionPage({ onOpenProductSetup }: { onOpenProductSetup?: (productId: string) => void }) {
  const [trialClock, setTrialClock] = useState(() => Date.now());
  useEffect(() => {
    const timer = window.setInterval(() => setTrialClock(Date.now()), 60_000);
    return () => window.clearInterval(timer);
  }, []);
  const [activeTab, setActiveTab] = useState<BillingTab>("overview");
  const overview = useBillingAccountOverview(undefined, true);
  const usage = useBillingUsageStorage(activeTab === "overview" || activeTab === "usage");
  const data = overview.data;
  const usageData = usage.data;
  const usageByProduct = useMemo(() => new Map((usageData?.products ?? []).map((product) => [product.code, product])), [usageData?.products]);
  const subscription = data?.subscription ?? null;
  const isTrial = subscription?.status === "trialing";
  const trialExpired = isTrial && !subscription.effective && [subscription.trialEnd, subscription.currentPeriodEnd].some(deadline => deadline && Date.parse(deadline) <= trialClock);
  const trialUnavailable = isTrial && !subscription.effective && !trialExpired;
  const status = subscription ? lifecycle[trialExpired ? "expired" : trialUnavailable ? "suspended" : subscription.status] : { label: "No subscription", tone: "neutral" as const, health: "Choose a plan" };
  const productStates = useMemo(() => data?.access.productStates ?? [], [data?.access.productStates]);
  const stateByProduct = useMemo(() => new Map(productStates.map((state) => [state.product, state])), [productStates]);
  const activeProducts = useMemo(() => productStates.filter((state) => state.commercialAccess === "active" && state.businessAssignment === "active"), [productStates]);
  const readyProducts = useMemo(() => activeProducts.filter((state) => state.readiness === "ready").length, [activeProducts]);
  const setupProducts = useMemo(() => activeProducts.filter((state) => state.readiness === "setup_required" || state.readiness === "onboarding").length, [activeProducts]);

  if (overview.isLoading) return <section className="ui-v2-section ui-v2-billing-foundation-message" role="status"><WalletCards size={16} /><div><strong>Loading billing account…</strong><p>Reading authoritative subscription, product access and readiness.</p></div></section>;
  if (overview.isError || !data) return <section className="ui-v2-section ui-v2-billing-foundation-message" role="alert"><AlertTriangle size={16} /><div><strong>Billing account could not be loaded.</strong><p>{billingLoadErrorMessage(overview.error)}</p><button type="button" className="ui-v2-button ui-v2-button--secondary ui-v2-button--sm" onClick={() => { void overview.refetch(); }}><RefreshCw size={13} /> Retry</button></div></section>;

  const plan = subscription?.plan;
  const businessLimit = plan?.businessLimit ?? null;
  const capacity = subscription?.capacity;
  const storageTotal = usageData?.storage?.totalBytes ?? capacity?.storageEntitlementBytes ?? 0;
  const storageUsed = usageData?.storage?.usedBytes;
  const storageRemaining = usageData?.storage?.remainingBytes;

  return <>
    <div className="ui-v2-page-header ui-v2-billing-header">
      <div className="ui-v2-page-header__copy">
        <span className="ui-v2-eyebrow">Account · Billing</span>
        <h1 className="ui-v2-title-lg">Billing & access</h1>
        <p className="ui-v2-body">Manage subscription capacity, product access and operational readiness.</p>
      </div>
      <div className="ui-v2-page-header__actions ui-v2-billing-header__actions">
        <PrototypeStatus tone={status.tone}>{status.label}</PrototypeStatus>
      </div>
    </div>

    <div className="ui-v2-page-stack ui-v2-billing-page">
      {isTrial ? <section className="ui-v2-section ui-v2-billing-foundation-message" role="status">
        <CalendarDays size={16} />
        <div>
          <strong>{trialExpired ? "Your 14-day trial has ended." : trialUnavailable ? "Trial access is unavailable." : "Your 14-day trial is active."}</strong>
          <p>{trialExpired ? "Choose a plan to continue using your products. Your account and saved work remain available." : trialUnavailable ? "Your account needs attention. Contact support to review your billing access." : "All five products are included. Complete each product’s business setup to begin using it. Your trial does not renew automatically."} {trialExpired ? "Trial ended" : "Trial ends"} {formatDate(subscription.trialEnd)}.</p>
          <button type="button" className="ui-v2-button ui-v2-button--secondary ui-v2-button--sm" onClick={() => setActiveTab("plans")}>View plans</button>
        </div>
      </section> : null}
      <nav className="ui-v2-billing-tabs" aria-label="Billing sections">
        <div role="tablist" aria-label="Billing & access">
          {tabs.map((tab) => <button key={tab.id} type="button" role="tab" aria-selected={activeTab === tab.id} data-active={activeTab === tab.id} onClick={() => setActiveTab(tab.id)}>{tab.label}</button>)}
        </div>
      </nav>

      <div className="ui-v2-billing-panel">
        {activeTab === "plans" ? <PlansProductsProduction /> : activeTab === "usage" ? (usage.isLoading ? <section className="ui-v2-section ui-v2-billing-foundation-message" role="status"><Database size={16} /><div><strong>Measuring shared storage…</strong><p>Reading authoritative retained file metadata across the Billing account.</p></div></section> : usage.isError || !usageData ? <section className="ui-v2-section ui-v2-billing-foundation-message" role="alert"><AlertTriangle size={16} /><div><strong>Usage & storage could not be loaded.</strong><p>Production Billing remains fail-closed; no prototype storage figures are shown.</p></div></section> : <UsageStorageProduction data={usageData} onManageStorage={() => setActiveTab("plans")} />) : activeTab === "history" ? <BillingHistoryProduction /> : activeTab === "payment" ? <PaymentBillingProduction /> : <div className="ui-v2-billing-overview ui-v2-billing-overview-dashboard">
          <section className="ui-v2-billing-overview-hero" aria-labelledby="billing-current-plan-title">
            <div className="ui-v2-billing-overview-hero__identity">
              <span className="ui-v2-billing-icon"><WalletCards size={17} /></span>
              <div>
                <span className="ui-v2-billing-kicker">Current subscription</span>
                <div className="ui-v2-billing-title-row"><h2 id="billing-current-plan-title">{plan?.name ?? "No active subscription"}</h2><PrototypeStatus tone={status.tone}>{status.label}</PrototypeStatus></div>
                <p>{plan ? `${plan.businessLimitLabel || "Account"} business capacity · ${formatBytes(plan.storageContributionBytes)} shared storage contributed by each active product${plan.unlimitedInternalUsers ? " · unlimited internal users" : ""}.` : "No active production subscription is configured for this billing account."}</p>
              </div>
            </div>
            <dl className="ui-v2-billing-overview-hero__facts">
              <div><dt>Billing cadence</dt><dd>{subscription?.billingInterval ? subscription.billingInterval.replaceAll("_", " ") : "—"}</dd></div>
              <div><dt>{isTrial ? "Trial ends" : "Renews"}</dt><dd>{formatDate(isTrial ? subscription.trialEnd : subscription?.currentPeriodEnd)}</dd></div>
              <div><dt>Subscription health</dt><dd>{status.health}</dd></div>
            </dl>
            <div className="ui-v2-billing-overview-hero__actions">
              <button type="button" className="ui-v2-button ui-v2-button--primary ui-v2-button--sm" onClick={() => setActiveTab("plans")}>Manage subscription</button>
              <button type="button" className="ui-v2-button ui-v2-button--quiet ui-v2-button--sm" onClick={() => setActiveTab("usage")}>View usage</button>
            </div>
          </section>

          <section className="ui-v2-billing-metrics ui-v2-billing-overview-metrics" aria-label="Subscription capacity summary">
            <div className="ui-v2-billing-metric"><span className="ui-v2-billing-metric__icon"><Building2 size={15} /></span><div><span>Businesses</span><strong>{capacity ? `${capacity.usedBusinesses}${businessLimit === null ? "" : ` / ${businessLimit}`}` : "—"}</strong><small>{capacity?.availableBusinesses == null ? "Account capacity" : `${capacity.availableBusinesses} available`}</small></div></div>
            <button type="button" className="ui-v2-billing-metric ui-v2-billing-metric--button" onClick={() => setActiveTab("usage")}><span className="ui-v2-billing-metric__icon"><Database size={15} /></span><div><span>Shared storage</span><strong>{storageUsed == null ? `— / ${formatBytes(storageTotal)}` : `${formatBytes(storageUsed)} / ${formatBytes(storageTotal)}`}</strong><small>{storageRemaining == null ? "Measuring usage" : `${formatBytes(storageRemaining)} available`}</small></div></button>
            <div className="ui-v2-billing-metric"><span className="ui-v2-billing-metric__icon"><Users size={15} /></span><div><span>Internal users</span><strong>{data.activeInternalUsers} active</strong><small>{plan?.unlimitedInternalUsers ? "Unlimited · no seat fee" : "Authorization is separate"}</small></div></div>
            <div className="ui-v2-billing-metric"><span className="ui-v2-billing-metric__icon"><PackageCheck size={15} /></span><div><span>Products</span><strong>{activeProducts.length} active</strong><small>{`${readyProducts} ready${setupProducts ? ` · ${setupProducts} setup` : ""}`}</small></div></div>
          </section>

          <section className="ui-v2-section ui-v2-billing-overview-products">
            <div className="ui-v2-section__header ui-v2-billing-overview-products__head">
              <div className="ui-v2-section__copy"><h2 className="ui-v2-title-sm">Products</h2><p className="ui-v2-caption">Commercial subscription and selected-business assignment only determine access; pooled-storage usage and operational readiness are tracked independently.</p></div>
              <button type="button" className="ui-v2-button ui-v2-button--quiet ui-v2-button--sm" onClick={() => setActiveTab("plans")}>Manage products</button>
            </div>
            <div className="ui-v2-billing-overview-product-register" role="table" aria-label="Product subscription overview">
              <div className="ui-v2-billing-overview-product-register__head" role="row"><span role="columnheader">Product</span><span role="columnheader">Access</span><span role="columnheader">Storage used</span><span role="columnheader">Readiness</span><span role="columnheader" aria-label="Actions" /></div>
              {data.products.length ? data.products.map((product) => { const storage = usageByProduct.get(product.code); return <ProductRow key={product.code} product={product} state={stateByProduct.get(product.code)} usedBytes={storage?.usedBytes ?? 0} usageComplete={storage?.complete ?? !usageData} onManage={() => setActiveTab("plans")} onOpenProductSetup={onOpenProductSetup} />; }) : <div className="ui-v2-billing-foundation-message"><PackageCheck size={15} /><div><strong>No Billing products are available.</strong><p>Production Billing remains fail-closed until the server product catalog is available.</p></div></div>}
            </div>
          </section>

          <section className="ui-v2-billing-overview-policy">
            <div className="ui-v2-billing-overview-policy__item"><span className="ui-v2-billing-icon"><Users size={15} /></span><div><strong>Internal users are not subscription seats.</strong><p>The Owner can create the supervisors, storekeepers, payroll operators and finance users the business needs. Roles and scope remain controlled in Business Administration.</p></div></div>
            <div className="ui-v2-billing-overview-policy__item"><span className="ui-v2-billing-icon"><Database size={15} /></span><div><strong>Storage is pooled across subscribed products.</strong><p>Each active product contributes capacity, while actual usage can be distributed across Payroll, Inventory, Documents, Accounting and ZATCA as required.</p></div></div>
          </section>
        </div>}
      </div>
    </div>
  </>;
}
