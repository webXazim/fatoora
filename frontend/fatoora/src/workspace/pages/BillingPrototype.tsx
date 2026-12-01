import { useEffect, useMemo, useState } from "react";
import {
  Boxes,
  Building2,
  CalendarDays,
  Calculator,
  CreditCard,
  Database,
  FileText,
  PackageCheck,
  ShieldCheck,
  Users,
  WalletCards,
  ArrowRight,
  ArrowLeft,
  CheckCircle2,
  LockKeyhole,
  ReceiptText,
  AlertTriangle,
  Clock3,
  TrendingUp,
  Download,
  Eye,
  Pencil,
  Mail,
  FileCheck2,
  Banknote,
  X,
} from "lucide-react";
import PrototypeStatus from "../components/PrototypeStatus";
import usePrototypeDialog from "../hooks/usePrototypeDialog";
import { useBackendRuntime } from "../../app/backend/runtime.helpers";
import { BillingProductionPage } from "../../features/billing/BillingProductionPage";

type BillingTab = "overview" | "plans" | "usage" | "history" | "payment";
type ProductState = "active" | "setup" | "inactive";
type PlanId = "essentials" | "business" | "scale";
type BillingCadence = "monthly" | "annual";
type SubscriptionLifecycleState = "active" | "payment-pending" | "past-due" | "grace" | "restricted" | "cancel-scheduled" | "expired";

type SubscriptionLifecycleMeta = {
  label: string;
  health: string;
  tone: "success" | "info" | "warning" | "danger" | "neutral";
  title: string;
  copy: string;
  action: string;
};

const subscriptionLifecycleMeta: Record<SubscriptionLifecycleState, SubscriptionLifecycleMeta> = {
  active: { label: "Active", health: "In good standing", tone: "success", title: "Subscription is active", copy: "Paid products, capacity and renewal are in good standing.", action: "Manage subscription" },
  "payment-pending": { label: "Payment pending", health: "Awaiting payment confirmation", tone: "warning", title: "Payment confirmation is pending", copy: "Your existing entitlements remain unchanged while the billing backend waits for the provider result.", action: "Review payment" },
  "past-due": { label: "Past due", health: "Payment requires attention", tone: "danger", title: "Payment requires attention", copy: "The latest renewal could not be completed. Update the payment method or retry before the account reaches a restricted state.", action: "Resolve payment" },
  grace: { label: "Grace period", health: "Temporary access retained", tone: "warning", title: "Subscription is in a grace period", copy: "Paid products remain available temporarily while billing is resolved. The backend controls the exact grace deadline.", action: "Resolve billing" },
  restricted: { label: "Restricted", health: "New paid operations restricted", tone: "danger", title: "Subscription access is restricted", copy: "Historical records remain retained, but new paid operations are restricted until the subscription is restored.", action: "Restore subscription" },
  "cancel-scheduled": { label: "Cancellation scheduled", health: "Active until renewal", tone: "warning", title: "Cancellation is scheduled", copy: "Current access continues until the effective renewal date. Historical business records are not deleted when paid access ends.", action: "Review cancellation" },
  expired: { label: "Expired", health: "Paid operations unavailable", tone: "neutral", title: "Subscription has expired", copy: "Historical records remain retained according to product policy. Restore the subscription to resume new paid operations.", action: "Reactivate subscription" },
};

type StorageAddon = {
  gb: number;
  monthlyPrice: number;
  label: string;
};

type Product = {
  id: string;
  name: string;
  description: string;
  storageUsed: string;
  state: ProductState;
  icon: typeof FileText;
  monthlyPrice: Record<PlanId, number>;
};

type PlanDefinition = {
  id: PlanId;
  name: string;
  audience: string;
  businesses: string;
  businessLimit: number;
  storagePerProduct: string;
  storagePerProductGb: number;
  support: string;
  operatingCapacity: string;
  current?: boolean;
  recommended?: boolean;
};

const plans: PlanDefinition[] = [
  {
    id: "essentials",
    name: "Essentials",
    audience: "For a single business with straightforward operating needs.",
    businesses: "1 business",
    businessLimit: 1,
    storagePerProduct: "1 GB",
    storagePerProductGb: 1,
    support: "Standard",
    operatingCapacity: "Standard",
  },
  {
    id: "business",
    name: "Business",
    audience: "For growing companies operating several businesses or entities.",
    businesses: "Up to 5 businesses",
    businessLimit: 5,
    storagePerProduct: "5 GB",
    storagePerProductGb: 5,
    support: "Priority",
    operatingCapacity: "Higher",
    current: true,
    recommended: true,
  },
  {
    id: "scale",
    name: "Scale",
    audience: "For larger groups that need greater operating and service capacity.",
    businesses: "20+ businesses",
    businessLimit: 20,
    storagePerProduct: "20 GB",
    storagePerProductGb: 20,
    support: "Priority / SLA",
    operatingCapacity: "Highest",
  },
];


const storageAddons: StorageAddon[] = [
  { gb: 0, monthlyPrice: 0, label: "Included storage only" },
  { gb: 10, monthlyPrice: 15, label: "+10 GB" },
  { gb: 50, monthlyPrice: 49, label: "+50 GB" },
  { gb: 100, monthlyPrice: 79, label: "+100 GB" },
  { gb: 500, monthlyPrice: 249, label: "+500 GB" },
];


const VAT_RATE = 0.15;
const ANNUAL_BILLABLE_MONTHS = 10;

function bundleDiscountRate(productCount: number) {
  if (productCount >= 5) return 0.10;
  if (productCount === 4) return 0.08;
  if (productCount === 3) return 0.05;
  return 0;
}

function formatSar(value: number) {
  return new Intl.NumberFormat("en-SA", { minimumFractionDigits: 2, maximumFractionDigits: 2 }).format(value);
}

function storageUsedGb(product: Product) {
  const value = Number.parseFloat(product.storageUsed);
  return Number.isFinite(value) ? value : 0;
}

const billingTabs: Array<{ id: BillingTab; label: string }> = [
  { id: "overview", label: "Overview" },
  { id: "plans", label: "Plans & products" },
  { id: "usage", label: "Usage & storage" },
  { id: "history", label: "Billing history" },
  { id: "payment", label: "Payment & billing" },
];

const products: Product[] = [
  { id: "documents", name: "Documents", description: "Business documents, general invoicing and PDF workflows.", storageUsed: "2.4 GB", state: "active", icon: FileText, monthlyPrice: { essentials: 39, business: 69, scale: 129 } },
  { id: "zatca", name: "ZATCA Phase 2", description: "Production e-invoicing, clearance, reporting and compliance evidence.", storageUsed: "0.5 GB", state: "setup", icon: ShieldCheck, monthlyPrice: { essentials: 89, business: 159, scale: 289 } },
  { id: "payroll", name: "Payroll", description: "Workforce, attendance, payroll processing and payroll documents.", storageUsed: "7.8 GB", state: "active", icon: Users, monthlyPrice: { essentials: 129, business: 229, scale: 419 } },
  { id: "inventory", name: "Inventory", description: "Stores, materials, suppliers, projects, movements and valuation.", storageUsed: "2.1 GB", state: "active", icon: Boxes, monthlyPrice: { essentials: 129, business: 229, scale: 419 } },
  { id: "accounting", name: "Accounting", description: "Company-wide books, banking, VAT, assets, reporting and close.", storageUsed: "—", state: "inactive", icon: Calculator, monthlyPrice: { essentials: 179, business: 319, scale: 579 } },
];

const PRODUCT_CANCELLATION_POLICY: Record<string, { restriction: string; retention: string }> = {
  documents: {
    restriction: "New paid document operations stop when the cancellation becomes effective.",
    retention: "Existing documents and generated files remain available according to the account retention policy.",
  },
  zatca: {
    restriction: "New production clearance/reporting submissions stop when the cancellation becomes effective.",
    retention: "Historical XML, ZATCA responses, clearance/reporting evidence and audit records remain retained.",
  },
  payroll: {
    restriction: "New payroll processing and paid payroll operations stop when the cancellation becomes effective.",
    retention: "Finalized payroll runs, attendance history and payroll documents remain retained for audit and reporting.",
  },
  inventory: {
    restriction: "New controlled inventory movements stop when the cancellation becomes effective.",
    retention: "Historical stock, movement and valuation records remain retained and available according to policy.",
  },
  accounting: {
    restriction: "New accounting postings stop when the cancellation becomes effective.",
    retention: "Posted journals, ledgers, reports and audit history remain retained in the appropriate read-only state.",
  },
};

function cancellationPolicy(productId: string) {
  return PRODUCT_CANCELLATION_POLICY[productId] ?? {
    restriction: "New paid operations stop when the cancellation becomes effective.",
    retention: "Existing business records remain retained according to the product retention policy.",
  };
}

type BillingRecordStatus = "Paid" | "Pending" | "Credited" | "Refunded" | "Failed";

type BillingRecord = {
  invoice: string;
  type: "Invoice" | "Credit note" | "Refund";
  date: string;
  period: string;
  plan: string;
  products: string;
  subtotal: number;
  vat: number;
  total: number;
  status: BillingRecordStatus;
  paymentReference?: string;
};

const historyRows: BillingRecord[] = [
  { invoice: "BILL-2026-008", type: "Invoice", date: "14 Aug 2026", period: "14 Aug – 13 Sep 2026", plan: "Business", products: "4 products", subtotal: 873.91, vat: 131.09, total: 1005.00, status: "Paid", paymentReference: "PAY-2026-0814-4821" },
  { invoice: "BILL-2026-007", type: "Invoice", date: "14 Jul 2026", period: "14 Jul – 13 Aug 2026", plan: "Business", products: "4 products", subtotal: 873.91, vat: 131.09, total: 1005.00, status: "Paid", paymentReference: "PAY-2026-0714-4821" },
  { invoice: "CR-BILL-2026-002", type: "Credit note", date: "26 Jun 2026", period: "Adjustment · Jun 2026", plan: "Business", products: "Storage adjustment", subtotal: -130.00, vat: -19.50, total: -149.50, status: "Credited" },
  { invoice: "RF-BILL-2026-001", type: "Refund", date: "19 Jun 2026", period: "Refund · Jun 2026", plan: "Business", products: "Product change", subtotal: -86.09, vat: -12.91, total: -99.00, status: "Refunded", paymentReference: "REF-2026-0619-1001" },
  { invoice: "BILL-2026-006", type: "Invoice", date: "14 Jun 2026", period: "14 Jun – 13 Jul 2026", plan: "Business", products: "4 products", subtotal: 873.91, vat: 131.09, total: 1005.00, status: "Paid", paymentReference: "PAY-2026-0614-4821" },
];

export default function BillingPrototype(props: { onOpenProductSetup?: (productId: string) => void; activeUserCount?: number; subscriptionState?: SubscriptionLifecycleState }) {
  const runtime = useBackendRuntime();
  if (runtime.mode === "server") return <BillingProductionPage onOpenProductSetup={props.onOpenProductSetup} />;
  return <BillingPrototypeFixture {...props} />;
}

function BillingPrototypeFixture({ onOpenProductSetup, activeUserCount = 0, subscriptionState = "active" }: { onOpenProductSetup?: (productId: string) => void; activeUserCount?: number; subscriptionState?: SubscriptionLifecycleState }) {
  const [activeTab, setActiveTab] = useState<BillingTab>("overview");
  const [selectedPlanId, setSelectedPlanId] = useState<PlanId>("business");
  const [selectedProductIds, setSelectedProductIds] = useState<string[]>(() => products.filter((product) => product.state !== "inactive").map((product) => product.id));
  const [selectedExtraStorageGb, setSelectedExtraStorageGb] = useState(0);
  const [billingCadence, setBillingCadence] = useState<BillingCadence>("monthly");
  const [checkoutOpen, setCheckoutOpen] = useState(false);
  const lifecycleMeta = subscriptionLifecycleMeta[subscriptionState];
  const activeProducts = useMemo(() => products.filter((product) => product.state !== "inactive"), []);
  const selectedPlan = useMemo(() => plans.find((plan) => plan.id === selectedPlanId) ?? plans[1], [selectedPlanId]);
  const toggleProduct = (productId: string) => setSelectedProductIds((current) => current.includes(productId) ? current.filter((id) => id !== productId) : [...current, productId]);

  return <>
    <div className="ui-v2-page-header ui-v2-billing-header">
      <div className="ui-v2-page-header__copy">
        <span className="ui-v2-eyebrow">Account · Billing</span>
        <h1 className="ui-v2-title-lg">Billing & access</h1>
        <p className="ui-v2-body">Manage subscription, products, business capacity, shared storage and billing.</p>
      </div>
      <div className="ui-v2-page-header__actions ui-v2-billing-header__actions">
        <PrototypeStatus tone={lifecycleMeta.tone}>{lifecycleMeta.label}</PrototypeStatus>
        <button type="button" className="ui-v2-button ui-v2-button--secondary ui-v2-button--sm" onClick={() => setActiveTab(subscriptionState === "payment-pending" || subscriptionState === "past-due" || subscriptionState === "grace" ? "payment" : "plans")}>{lifecycleMeta.action}</button>
      </div>
    </div>

    <div className="ui-v2-page-stack ui-v2-billing-page">
      <nav className="ui-v2-billing-tabs" aria-label="Billing sections">
        <div role="tablist" aria-label="Billing & access">
          {billingTabs.map((tab) => <button
            key={tab.id}
            type="button"
            role="tab"
            id={`billing-tab-${tab.id}`}
            aria-selected={activeTab === tab.id}
            aria-controls={`billing-panel-${tab.id}`}
            data-active={activeTab === tab.id}
            tabIndex={activeTab === tab.id ? 0 : -1}
            onClick={() => { setCheckoutOpen(false); setActiveTab(tab.id); }}
            onKeyDown={(event) => {
              const currentIndex = billingTabs.findIndex((item) => item.id === tab.id);
              const targetIndex = event.key === "Home" ? 0 : event.key === "End" ? billingTabs.length - 1 : event.key === "ArrowRight" ? (currentIndex + 1) % billingTabs.length : event.key === "ArrowLeft" ? (currentIndex - 1 + billingTabs.length) % billingTabs.length : -1;
              if (targetIndex < 0) return;
              event.preventDefault();
              const target = billingTabs[targetIndex];
              setCheckoutOpen(false);
              setActiveTab(target.id);
              window.requestAnimationFrame(() => document.getElementById(`billing-tab-${target.id}`)?.focus());
            }}
          >{tab.label}</button>)}
        </div>
      </nav>

      <div id={`billing-panel-${activeTab}`} role="tabpanel" aria-labelledby={`billing-tab-${activeTab}`} className="ui-v2-billing-panel" tabIndex={0}>
        {activeTab === "overview" ? <BillingOverview activeProducts={activeProducts} activeUserCount={activeUserCount} subscriptionState={subscriptionState} onManage={() => setActiveTab("plans")} onResolve={() => setActiveTab(subscriptionState === "payment-pending" || subscriptionState === "past-due" || subscriptionState === "grace" ? "payment" : "plans")} onUsage={() => setActiveTab("usage")} onOpenProductSetup={onOpenProductSetup} /> : null}
        {activeTab === "plans" ? <PlansFoundation activeProducts={activeProducts} selectedPlan={selectedPlan} selectedProductIds={selectedProductIds} selectedExtraStorageGb={selectedExtraStorageGb} billingCadence={billingCadence} subscriptionState={subscriptionState} onSelectPlan={setSelectedPlanId} onToggleProduct={toggleProduct} onSelectExtraStorage={setSelectedExtraStorageGb} onSelectBillingCadence={setBillingCadence} onResolveBilling={() => setActiveTab("payment")} onContinue={() => { setCheckoutOpen(true); setActiveTab("payment"); }} /> : null}
        {activeTab === "usage" ? <UsageFoundation activeProducts={activeProducts} activeUserCount={activeUserCount} onManageStorage={() => setActiveTab("plans")} /> : null}
        {activeTab === "history" ? <BillingHistoryFoundation /> : null}
        {activeTab === "payment" ? checkoutOpen ? <CheckoutReview selectedPlan={selectedPlan} selectedProductIds={selectedProductIds} selectedExtraStorageGb={selectedExtraStorageGb} billingCadence={billingCadence} onBack={() => { setCheckoutOpen(false); setActiveTab("plans"); }} onReturnToBilling={() => { setCheckoutOpen(false); setActiveTab("overview"); }} onOpenProductSetup={onOpenProductSetup} /> : <PaymentFoundation subscriptionState={subscriptionState} /> : null}
      </div>
    </div>
  </>;
}

function BillingOverview({ activeProducts, activeUserCount, subscriptionState, onManage, onResolve, onUsage, onOpenProductSetup }: { activeProducts: Product[]; activeUserCount: number; subscriptionState: SubscriptionLifecycleState; onManage: () => void; onResolve: () => void; onUsage: () => void; onOpenProductSetup?: (productId: string) => void }) {
  const readyProducts = activeProducts.filter((product) => product.state === "active").length;
  const setupProducts = activeProducts.filter((product) => product.state === "setup").length;
  const lifecycleMeta = subscriptionLifecycleMeta[subscriptionState];

  return <div className="ui-v2-billing-overview ui-v2-billing-overview-dashboard">
    {subscriptionState !== "active" ? <SubscriptionLifecycleBanner state={subscriptionState} onResolve={onResolve} /> : null}
    <section className="ui-v2-billing-overview-hero" aria-labelledby="billing-current-plan-title">
      <div className="ui-v2-billing-overview-hero__identity">
        <span className="ui-v2-billing-icon"><WalletCards size={17} /></span>
        <div>
          <span className="ui-v2-billing-kicker">Current subscription</span>
          <div className="ui-v2-billing-title-row"><h2 id="billing-current-plan-title">Business</h2><PrototypeStatus tone={lifecycleMeta.tone}>{lifecycleMeta.label}</PrototypeStatus></div>
          <p>Up to 5 businesses · 5 GB shared storage contributed by each active product · unlimited internal users.</p>
        </div>
      </div>

      <dl className="ui-v2-billing-overview-hero__facts">
        <div><dt>Billing cadence</dt><dd>Monthly</dd></div>
        <div><dt>Renews</dt><dd>14 Sep 2026</dd></div>
        <div><dt>Subscription health</dt><dd><span className="ui-v2-billing-health-dot" data-state={subscriptionState} aria-hidden="true" /> {lifecycleMeta.health}</dd></div>
      </dl>

      <div className="ui-v2-billing-overview-hero__actions">
        <button type="button" className="ui-v2-button ui-v2-button--primary ui-v2-button--sm" onClick={onManage}>Manage subscription</button>
        <button type="button" className="ui-v2-button ui-v2-button--quiet ui-v2-button--sm" onClick={onUsage}>View usage</button>
      </div>
    </section>

    <section className="ui-v2-billing-metrics ui-v2-billing-overview-metrics" aria-label="Subscription capacity summary">
      <BillingMetric icon={Building2} label="Businesses" value="3 / 5" detail="2 available" />
      <BillingMetric icon={Database} label="Shared storage" value="12.8 / 20 GB" detail="64% used" onClick={onUsage} />
      <BillingMetric icon={Users} label="Internal users" value={`${activeUserCount} active`} detail="Unlimited · no seat fee" />
      <BillingMetric icon={PackageCheck} label="Products" value={`${activeProducts.length} active`} detail={`${readyProducts} ready${setupProducts ? ` · ${setupProducts} setup` : ""}`} />
    </section>

    <section className="ui-v2-section ui-v2-billing-overview-products">
      <div className="ui-v2-section__header ui-v2-billing-overview-products__head">
        <div className="ui-v2-section__copy">
          <h2 className="ui-v2-title-sm">Products</h2>
          <p className="ui-v2-caption">Subscription access, pooled-storage usage and operational readiness are tracked independently.</p>
        </div>
        <button type="button" className="ui-v2-button ui-v2-button--quiet ui-v2-button--sm" onClick={onManage}>Manage products</button>
      </div>

      <div className="ui-v2-billing-overview-product-register" role="table" aria-label="Product subscription overview">
        <div className="ui-v2-billing-overview-product-register__head" role="row">
          <span role="columnheader">Product</span>
          <span role="columnheader">Access</span>
          <span role="columnheader">Storage used</span>
          <span role="columnheader">Readiness</span>
          <span role="columnheader" aria-label="Actions" />
        </div>
        {products.map((product) => <OverviewProductRow key={product.id} product={product} subscriptionState={subscriptionState} onManage={onManage} onOpenProductSetup={onOpenProductSetup} />)}
      </div>
    </section>

    <section className="ui-v2-billing-overview-policy">
      <div className="ui-v2-billing-overview-policy__item">
        <span className="ui-v2-billing-icon"><Users size={15} /></span>
        <div><strong>Internal users are not subscription seats.</strong><p>The Owner can create the supervisors, storekeepers, payroll operators and finance users the business needs. Roles and scope remain controlled in Business Administration.</p></div>
      </div>
      <div className="ui-v2-billing-overview-policy__item">
        <span className="ui-v2-billing-icon"><Database size={15} /></span>
        <div><strong>Storage is pooled across subscribed products.</strong><p>Each active product contributes capacity, while actual usage can be distributed across Payroll, Inventory, Documents, Accounting and ZATCA as required.</p></div>
      </div>
    </section>
  </div>;
}

function SubscriptionLifecycleBanner({ state, onResolve }: { state: Exclude<SubscriptionLifecycleState, "active">; onResolve: () => void }) {
  const meta = subscriptionLifecycleMeta[state];
  const Icon = state === "payment-pending" ? Clock3 : state === "past-due" || state === "restricted" ? AlertTriangle : state === "grace" || state === "cancel-scheduled" ? CalendarDays : ShieldCheck;
  return <section className="ui-v2-billing-lifecycle-banner" data-state={state} role={state === "past-due" || state === "restricted" ? "alert" : "status"}>
    <span className="ui-v2-billing-lifecycle-banner__icon" aria-hidden="true"><Icon size={17} /></span>
    <div><span className="ui-v2-billing-kicker">Subscription status</span><strong>{meta.title}</strong><p>{meta.copy}</p></div>
    <button type="button" className="ui-v2-button ui-v2-button--secondary ui-v2-button--sm" onClick={onResolve}>{meta.action}</button>
  </section>;
}

function BillingMetric({ icon: Icon, label, value, detail, onClick }: { icon: typeof Building2; label: string; value: string; detail: string; onClick?: () => void }) {
  const content = <><span className="ui-v2-billing-metric__icon"><Icon size={15} /></span><div><span>{label}</span><strong>{value}</strong><small>{detail}</small></div></>;
  if (onClick) return <button type="button" className="ui-v2-billing-metric ui-v2-billing-metric--button" onClick={onClick}>{content}</button>;
  return <div className="ui-v2-billing-metric">{content}</div>;
}

function OverviewProductRow({ product, subscriptionState, onManage, onOpenProductSetup }: { product: Product; subscriptionState: SubscriptionLifecycleState; onManage: () => void; onOpenProductSetup?: (productId: string) => void }) {
  const Icon = product.icon;
  const subscribed = product.state !== "inactive";
  const setupRequired = product.state === "setup";
  const paidOperationsRestricted = subscriptionState === "restricted" || subscriptionState === "expired";
  const accessTone = paidOperationsRestricted && subscribed ? "warning" : subscribed ? "success" : "neutral";
  const readinessTone = paidOperationsRestricted && subscribed ? "neutral" : setupRequired ? "warning" : subscribed ? "success" : "neutral";
  const accessLabel = paidOperationsRestricted && subscribed ? (subscriptionState === "expired" ? "Expired" : "Restricted") : subscribed ? "Active" : "Not subscribed";
  const readinessLabel = paidOperationsRestricted && subscribed ? "Historical records retained" : setupRequired ? "Setup required" : subscribed ? "Ready" : "—";
  const actionLabel = paidOperationsRestricted && subscribed ? "Resolve billing" : !subscribed ? "Add" : setupRequired ? "Complete setup" : "Open";
  const handleAction = () => {
    if (!subscribed || paidOperationsRestricted) {
      onManage();
      return;
    }
    onOpenProductSetup?.(product.id);
  };

  return <div className="ui-v2-billing-overview-product-row" role="row" data-subscribed={subscribed || undefined}>
    <div className="ui-v2-billing-overview-product-row__identity" role="cell">
      <span className="ui-v2-billing-product-row__icon"><Icon size={15} /></span>
      <div><strong>{product.name}</strong><small>{product.description}</small></div>
    </div>
    <div className="ui-v2-billing-overview-product-row__status" role="cell"><PrototypeStatus tone={accessTone}>{accessLabel}</PrototypeStatus></div>
    <div className="ui-v2-billing-overview-product-row__storage" role="cell"><strong>{subscribed ? product.storageUsed : "—"}</strong><small>{subscribed ? "Shared pool usage" : "No usage"}</small></div>
    <div className="ui-v2-billing-overview-product-row__status" role="cell"><PrototypeStatus tone={readinessTone}>{readinessLabel}</PrototypeStatus></div>
    <div className="ui-v2-billing-overview-product-row__action" role="cell"><button type="button" className={`ui-v2-button ui-v2-button--sm ${setupRequired ? "ui-v2-button--secondary" : "ui-v2-button--quiet"}`} onClick={handleAction} disabled={subscribed && !paidOperationsRestricted && !onOpenProductSetup}>{actionLabel}{subscribed ? <ArrowRight size={12} /> : null}</button></div>
  </div>;
}

function PlansFoundation({ activeProducts, selectedPlan, selectedProductIds, selectedExtraStorageGb, billingCadence, subscriptionState, onSelectPlan, onToggleProduct, onSelectExtraStorage, onSelectBillingCadence, onResolveBilling, onContinue }: { activeProducts: Product[]; selectedPlan: PlanDefinition; selectedProductIds: string[]; selectedExtraStorageGb: number; billingCadence: BillingCadence; subscriptionState: SubscriptionLifecycleState; onSelectPlan: (plan: PlanId) => void; onToggleProduct: (productId: string) => void; onSelectExtraStorage: (gb: number) => void; onSelectBillingCadence: (cadence: BillingCadence) => void; onResolveBilling: () => void; onContinue: () => void }) {
  const selectedProducts = products.filter((product) => selectedProductIds.includes(product.id));
  const [cancellationProductId, setCancellationProductId] = useState<string | null>(null);
  const cancellationDialogRef = usePrototypeDialog<HTMLElement>(Boolean(cancellationProductId), () => setCancellationProductId(null));
  const productSubtotal = selectedProducts.reduce((sum, product) => sum + product.monthlyPrice[selectedPlan.id], 0);
  const includedStorage = selectedProducts.length * selectedPlan.storagePerProductGb;
  const selectedStorageAddon = storageAddons.find((addon) => addon.gb === selectedExtraStorageGb) ?? storageAddons[0];
  const totalStorage = includedStorage + selectedStorageAddon.gb;
  const bundleRate = bundleDiscountRate(selectedProducts.length);
  const bundleSavingsMonthly = productSubtotal * bundleRate;
  const discountedProductsMonthly = productSubtotal - bundleSavingsMonthly;
  const recurringMonthlyBeforeVat = discountedProductsMonthly + selectedStorageAddon.monthlyPrice;
  const catalogMonths = billingCadence === "annual" ? 12 : 1;
  const periodProductSubtotal = productSubtotal * catalogMonths;
  const periodBundleSavings = bundleSavingsMonthly * catalogMonths;
  const periodStorage = selectedStorageAddon.monthlyPrice * catalogMonths;
  const annualCadenceSavings = billingCadence === "annual" ? recurringMonthlyBeforeVat * (12 - ANNUAL_BILLABLE_MONTHS) : 0;
  const periodSubtotalBeforeCadenceSaving = recurringMonthlyBeforeVat * catalogMonths;
  const periodSubtotal = periodSubtotalBeforeCadenceSaving - annualCadenceSavings;
  const periodVat = periodSubtotal * VAT_RATE;
  const periodTotal = periodSubtotal + periodVat;
  const cadencePriceSuffix = billingCadence === "annual" ? "/ year" : "/ month";
  const cadenceMultiplier = billingCadence === "annual" ? ANNUAL_BILLABLE_MONTHS : 1;
  const summaryProductsSubtotal = productSubtotal * cadenceMultiplier;
  const summaryBundleSavings = bundleSavingsMonthly * cadenceMultiplier;
  const summaryStorage = selectedStorageAddon.monthlyPrice * cadenceMultiplier;

  const currentPlan = plans.find((plan) => plan.current) ?? plans[1];
  const currentProductIds = activeProducts.map((product) => product.id);
  const currentProductIdSet = new Set(currentProductIds);
  const selectedProductIdSet = new Set(selectedProductIds);
  const addedProducts = products.filter((product) => selectedProductIdSet.has(product.id) && !currentProductIdSet.has(product.id));
  const removedProducts = products.filter((product) => currentProductIdSet.has(product.id) && !selectedProductIdSet.has(product.id));
  const currentProductSubtotal = activeProducts.reduce((sum, product) => sum + product.monthlyPrice[currentPlan.id], 0);
  const currentBundleRate = bundleDiscountRate(activeProducts.length);
  const currentRecurringBeforeVat = currentProductSubtotal * (1 - currentBundleRate);
  const currentRecurringWithVat = currentRecurringBeforeVat * (1 + VAT_RATE);
  const proposedRecurringEquivalentWithVat = periodTotal / (billingCadence === "annual" ? 12 : 1);
  const recurringDelta = proposedRecurringEquivalentWithVat - currentRecurringWithVat;
  const currentStorageGb = activeProducts.length * currentPlan.storagePerProductGb;
  const currentBusinessCount = 3;
  const currentUsedStorageGb = activeProducts.reduce((sum, product) => sum + storageUsedGb(product), 0);
  const currentPlanIndex = plans.findIndex((plan) => plan.id === currentPlan.id);
  const selectedPlanIndex = plans.findIndex((plan) => plan.id === selectedPlan.id);
  const planExpanded = selectedPlanIndex > currentPlanIndex;
  const planReduced = selectedPlanIndex < currentPlanIndex;
  const storageExpanded = selectedExtraStorageGb > 0 || totalStorage > currentStorageGb;
  const storageReduced = totalStorage < currentStorageGb;
  const cadenceChanged = billingCadence !== "monthly";
  const paymentConfirmationPending = subscriptionState === "payment-pending";
  const billingRecoveryRequired = subscriptionState === "past-due" || subscriptionState === "grace" || subscriptionState === "restricted";
  const reactivationRequired = subscriptionState === "expired";
  const hasExpansion = planExpanded || addedProducts.length > 0 || storageExpanded;
  const hasReduction = planReduced || removedProducts.length > 0 || storageReduced;
  const hasAnyChange = selectedPlan.id !== currentPlan.id || addedProducts.length > 0 || removedProducts.length > 0 || selectedExtraStorageGb !== 0 || cadenceChanged;
  const hasReviewableChange = hasAnyChange || reactivationRequired;
  const capacityIssues = [
    selectedPlan.businessLimit < currentBusinessCount ? `${currentBusinessCount} active businesses exceed the ${selectedPlan.name} allowance of ${selectedPlan.businessLimit}.` : null,
    totalStorage + 0.0001 < currentUsedStorageGb ? `${currentUsedStorageGb.toFixed(1)} GB is currently used, but the proposed subscription provides ${totalStorage} GB.` : null,
  ].filter((issue): issue is string => Boolean(issue));
  const changeKind = paymentConfirmationPending ? "Payment pending" : billingRecoveryRequired ? "Billing attention" : capacityIssues.length ? "Requires action" : reactivationRequired && !hasAnyChange ? "Reactivation" : hasExpansion && hasReduction ? "Mixed change" : hasExpansion ? "Upgrade" : hasReduction ? "Downgrade" : cadenceChanged ? "Billing change" : "No changes";
  const changeTone = paymentConfirmationPending || billingRecoveryRequired || capacityIssues.length ? "warning" : reactivationRequired ? "info" : hasExpansion && !hasReduction ? "success" : hasReduction ? "warning" : hasAnyChange ? "info" : "neutral";
  const effectiveLabel = paymentConfirmationPending ? "After current payment resolves" : billingRecoveryRequired ? "Resolve billing first" : capacityIssues.length ? "Resolve before checkout" : reactivationRequired && !hasAnyChange ? "After payment confirmation" : hasExpansion && hasReduction ? "Split timing" : hasExpansion ? "After payment confirmation" : hasReduction || cadenceChanged ? "14 Sep 2026" : "Current subscription";
  const prorationEstimate = hasExpansion && !hasReduction && !cadenceChanged ? Math.max(recurringDelta, 0) * (21 / 30) : null;
  const cancellationProduct = cancellationProductId ? products.find((product) => product.id === cancellationProductId) ?? null : null;
  const cancellationStorageAfterGb = cancellationProduct && selectedProductIdSet.has(cancellationProduct.id)
    ? Math.max(0, selectedProducts.length - 1) * selectedPlan.storagePerProductGb + selectedStorageAddon.gb
    : totalStorage;
  const cancellationStorageDeltaGb = cancellationProduct ? selectedPlan.storagePerProductGb : 0;
  const cancellationOverageGb = Math.max(0, currentUsedStorageGb - cancellationStorageAfterGb);
  const cancellationPolicyCopy = cancellationProduct ? cancellationPolicy(cancellationProduct.id) : null;

  const handleProductSelection = (product: Product) => {
    const isCurrentProduct = currentProductIdSet.has(product.id);
    const isSelected = selectedProductIdSet.has(product.id);
    if (isCurrentProduct && isSelected) {
      setCancellationProductId(product.id);
      return;
    }
    onToggleProduct(product.id);
  };

  const confirmCancellationProposal = () => {
    if (!cancellationProduct) return;
    onToggleProduct(cancellationProduct.id);
    setCancellationProductId(null);
  };

  const moveToStorageOptions = () => {
    setCancellationProductId(null);
    window.requestAnimationFrame(() => document.getElementById("billing-storage-heading")?.scrollIntoView({ behavior: "smooth", block: "start" }));
  };

  return <div className="ui-v2-billing-tab-stack">
    <section className="ui-v2-billing-tab-intro ui-v2-billing-plans-intro">
      <div><span className="ui-v2-billing-kicker">Operating scale</span><h2>Configure subscription</h2><p>Choose the account capacity, products, pooled storage and billing cadence. The summary stays visible while you configure the proposed subscription.</p></div>
      <PrototypeStatus tone={selectedPlan.current ? "success" : "info"}>{selectedPlan.current ? "Current · Business" : `Selected · ${selectedPlan.name}`}</PrototypeStatus>
    </section>

    {paymentConfirmationPending || billingRecoveryRequired || reactivationRequired ? <section className="ui-v2-billing-change-lifecycle-guard" data-state={subscriptionState} role={billingRecoveryRequired ? "alert" : "status"}>
      <span className="ui-v2-billing-change-lifecycle-guard__icon" aria-hidden="true">{paymentConfirmationPending ? <Clock3 size={16} /> : billingRecoveryRequired ? <AlertTriangle size={16} /> : <ShieldCheck size={16} />}</span>
      <div><strong>{subscriptionLifecycleMeta[subscriptionState].title}</strong><p>{paymentConfirmationPending ? "Wait for the current provider result before creating another subscription transaction." : billingRecoveryRequired ? "Resolve the account billing state before starting a new upgrade, downgrade or product change." : "You can restore the current subscription as-is or adjust the configuration before continuing."}</p></div>
      {paymentConfirmationPending || billingRecoveryRequired ? <button type="button" className="ui-v2-button ui-v2-button--secondary ui-v2-button--sm" onClick={onResolveBilling}>{subscriptionLifecycleMeta[subscriptionState].action}</button> : null}
    </section> : null}

    <div className="ui-v2-billing-subscription-workspace">
      <div className="ui-v2-billing-subscription-workspace__main">
        <section className="ui-v2-billing-plan-grid" role="radiogroup" aria-label="Subscription plan">
          {plans.map((plan) => {
            const selected = selectedPlan.id === plan.id;
            const isCurrentSelection = selected && plan.current;
            return <article key={plan.id} className="ui-v2-billing-plan-card" data-selected={selected} data-current={plan.current || undefined}>
              <div className="ui-v2-billing-plan-card__head">
                <div>
                  <span className="ui-v2-billing-kicker">{plan.id === "essentials" ? "Single business" : plan.id === "business" ? "Growing operations" : "Larger groups"}</span>
                  <h3>{plan.name}</h3>
                </div>
                <div className="ui-v2-billing-plan-card__badges">
                  {plan.recommended ? <span>Recommended</span> : null}
                  {plan.current ? <span>Current</span> : null}
                </div>
              </div>
              <p className="ui-v2-billing-plan-card__audience">{plan.audience}</p>
              <dl className="ui-v2-billing-plan-facts">
                <div><dt>Businesses</dt><dd>{plan.businesses}</dd></div>
                <div><dt>Storage contribution</dt><dd>{plan.storagePerProduct} / active product</dd></div>
                <div><dt>Internal users</dt><dd>Unlimited</dd></div>
                <div><dt>Operating capacity</dt><dd>{plan.operatingCapacity}</dd></div>
                <div><dt>Support</dt><dd>{plan.support}</dd></div>
              </dl>
              <button
                type="button"
                role="radio"
                aria-checked={selected}
                className={`ui-v2-button ui-v2-button--sm ui-v2-billing-plan-select ${selected ? "ui-v2-button--primary" : "ui-v2-button--secondary"}`}
                onClick={() => onSelectPlan(plan.id)}
                disabled={isCurrentSelection}
              >{isCurrentSelection ? "Current plan" : selected ? "Selected" : plan.current ? "Keep Business" : `Select ${plan.name}`}</button>
            </article>;
          })}
        </section>

        <section className="ui-v2-billing-plan-selection-summary" aria-live="polite">
          <div>
            <span className="ui-v2-billing-kicker">Selected capacity</span>
            <strong>{selectedPlan.name}</strong>
            <p>{selectedPlan.businesses} · {selectedPlan.storagePerProduct} shared storage contributed by each active product · unlimited internal users.</p>
          </div>
          <div className="ui-v2-billing-plan-selection-summary__rule">
            <span>Commercial model</span>
            <strong>No per-user seat fee</strong>
            <small>You pay for the products you select at this operating scale. Product prices remain backend/CMS-owned in production.</small>
          </div>
        </section>

        <section className="ui-v2-billing-product-configurator" aria-labelledby="billing-products-heading">
          <div className="ui-v2-billing-product-configurator__head">
            <div>
              <span className="ui-v2-billing-kicker">Product access</span>
              <h2 id="billing-products-heading">Choose products</h2>
              <p>Select the business systems this subscription should include. Core product capability stays complete at every plan; the selected plan changes operating scale and price.</p>
            </div>
            <div className="ui-v2-billing-product-configurator__count"><strong>{selectedProducts.length}</strong><span>of 5 selected</span></div>
          </div>

          <div className="ui-v2-billing-product-configurator__columns" aria-hidden="true">
            <span>Product</span><span>Price</span><span>Storage added</span><span>Status</span><span>Selection</span>
          </div>
          <div className="ui-v2-billing-product-configurator__list">
            {products.map((product) => {
              const Icon = product.icon;
              const selected = selectedProductIds.includes(product.id);
              const current = product.state !== "inactive";
              const statusTone = selected && current ? "success" : selected ? "info" : current ? "warning" : "neutral";
              const statusLabel = selected && current ? "Current" : selected ? "Added" : current ? "Proposed removal" : "Available";
              const actionLabel = current && selected ? "Remove" : current && !selected ? "Keep product" : selected ? "Remove" : "Add product";
              const actionClass = current && selected ? "ui-v2-button--quiet" : selected ? "ui-v2-button--quiet" : "ui-v2-button--secondary";
              const storageLabel = current && !selected ? `−${selectedPlan.storagePerProduct}` : `+${selectedPlan.storagePerProduct}`;
              const storageDetail = current && !selected ? "at renewal" : "shared pool";
              return <div key={product.id} className="ui-v2-billing-product-option" data-selected={selected || undefined} data-removal={current && !selected || undefined}>
                <div className="ui-v2-billing-product-option__identity">
                  <span className="ui-v2-billing-product-option__icon"><Icon size={15} /></span>
                  <div><strong>{product.name}</strong><small>{product.description}</small></div>
                </div>
                <div className="ui-v2-billing-product-option__price"><strong>SAR {formatSar(product.monthlyPrice[selectedPlan.id] * cadenceMultiplier)}</strong><span>{cadencePriceSuffix}{billingCadence === "annual" ? " · 10 months billed" : ""}</span></div>
                <div className="ui-v2-billing-product-option__storage"><strong>{storageLabel}</strong><span>{storageDetail}</span></div>
                <PrototypeStatus tone={statusTone}>{statusLabel}</PrototypeStatus>
                <button type="button" aria-pressed={selected} className={`ui-v2-button ui-v2-button--sm ui-v2-billing-product-option__action ${actionClass}`} onClick={() => handleProductSelection(product)}>{actionLabel}</button>
              </div>;
            })}
          </div>

          <div className="ui-v2-billing-product-configurator__summary" aria-live="polite">
            <div><span>Selected products</span><strong>{selectedProducts.length}</strong></div>
            <div><span>Included shared storage</span><strong>{includedStorage} GB</strong><small>{selectedProducts.length} × {selectedPlan.storagePerProduct}</small></div>
            <div><span>Product subtotal</span><strong>SAR {formatSar(productSubtotal * cadenceMultiplier)} {cadencePriceSuffix}</strong><small>Before bundle savings, VAT and storage add-ons</small></div>
          </div>
        </section>

        <section className="ui-v2-billing-storage-configurator" aria-labelledby="billing-storage-heading">
          <div className="ui-v2-billing-storage-configurator__head">
            <div>
              <span className="ui-v2-billing-kicker">Shared capacity</span>
              <h2 id="billing-storage-heading">Configure shared storage</h2>
              <p>Every selected product contributes storage according to the plan. All contributed and extra storage is combined into one pool and can be used by any enabled product.</p>
            </div>
            <div className="ui-v2-billing-storage-configurator__total" aria-live="polite"><span>Total shared storage</span><strong>{totalStorage} GB</strong></div>
          </div>

          <div className="ui-v2-billing-storage-calculation" aria-label="Shared storage calculation">
            <div><span>Selected products</span><strong>{selectedProducts.length}</strong><small>{selectedProducts.length} × {selectedPlan.storagePerProduct}</small></div>
            <div><span>Included storage</span><strong>{includedStorage} GB</strong><small>Contributed by active products</small></div>
            <div><span>Extra storage</span><strong>{selectedStorageAddon.gb ? `+${selectedStorageAddon.gb} GB` : "None"}</strong><small>{selectedStorageAddon.gb ? `SAR ${formatSar(selectedStorageAddon.monthlyPrice * cadenceMultiplier)} ${cadencePriceSuffix}` : "Optional"}</small></div>
            <div data-total="true"><span>Total pool</span><strong>{totalStorage} GB</strong><small>Available across selected products</small></div>
          </div>

          <div className="ui-v2-billing-storage-pool-note">
            <span className="ui-v2-billing-icon"><Database size={16} /></span>
            <div><strong>Product usage is a breakdown, not a separate quota.</strong><p>For example, Payroll may use more than its own contribution while Inventory uses less, as long as total subscription usage stays within the shared pool.</p></div>
          </div>

          <div className="ui-v2-billing-storage-addon-block">
            <div className="ui-v2-billing-storage-addon-block__copy"><span className="ui-v2-billing-kicker">Optional capacity</span><h3>Add extra storage</h3><p>Add storage without changing plans. Capacity selected here is added directly to the same shared pool.</p></div>
            <div className="ui-v2-billing-storage-addon-options" role="radiogroup" aria-label="Extra shared storage">
              {storageAddons.map((addon) => {
                const selected = addon.gb === selectedStorageAddon.gb;
                return <button key={addon.gb} type="button" role="radio" aria-checked={selected} data-selected={selected || undefined} onClick={() => onSelectExtraStorage(addon.gb)}>
                  <span>{addon.label}</span>
                  <strong>{addon.gb === 0 ? "No add-on" : `${addon.gb} GB`}</strong>
                  <small>{addon.gb === 0 ? `SAR 0 ${cadencePriceSuffix}` : `SAR ${formatSar(addon.monthlyPrice * cadenceMultiplier)} ${cadencePriceSuffix}`}</small>
                </button>;
              })}
            </div>
          </div>
        </section>

        <section className="ui-v2-billing-pricing-engine" aria-labelledby="billing-pricing-heading">
          <div className="ui-v2-billing-pricing-engine__head">
            <div>
              <span className="ui-v2-billing-kicker">Recurring pricing</span>
              <h2 id="billing-pricing-heading">Price details</h2>
              <p>Use this breakdown to audit how the recurring total is formed. The compact subscription summary remains visible beside the configurator.</p>
            </div>
            <div className="ui-v2-billing-cadence" role="radiogroup" aria-label="Billing period">
              <button type="button" role="radio" aria-checked={billingCadence === "monthly"} data-selected={billingCadence === "monthly" || undefined} onClick={() => onSelectBillingCadence("monthly")}>
                <span>Monthly</span><small>Pay each month</small>
              </button>
              <button type="button" role="radio" aria-checked={billingCadence === "annual"} data-selected={billingCadence === "annual" || undefined} onClick={() => onSelectBillingCadence("annual")}>
                <span>Annual</span><small>12 months for the price of 10</small>
              </button>
            </div>
          </div>

          <div className="ui-v2-billing-bundle-strip" data-active={bundleRate > 0 || undefined}>
            <div>
              <span>Suite savings</span>
              <strong>{bundleRate ? `${Math.round(bundleRate * 100)}% bundle discount applied` : "No bundle discount yet"}</strong>
              <small>{selectedProducts.length < 3 ? "Select 3 products to unlock 5% suite savings." : selectedProducts.length === 3 ? "Add a fourth product to increase suite savings to 8%." : selectedProducts.length === 4 ? "Add all five products to increase suite savings to 10%." : "All five products receive the maximum 10% suite discount."}</small>
            </div>
            <PrototypeStatus tone={bundleRate ? "success" : "neutral"}>{selectedProducts.length} products</PrototypeStatus>
          </div>

          <div className="ui-v2-billing-pricing-layout ui-v2-billing-pricing-layout--details-only">
            <div className="ui-v2-billing-pricing-lines" aria-label="Subscription price calculation">
              <div><span>Products</span><strong>SAR {formatSar(periodProductSubtotal)}</strong><small>{selectedProducts.length} selected · {selectedPlan.name}{billingCadence === "annual" ? " · 12-month catalog value" : ""}</small></div>
              <div data-discount={bundleRate > 0 || undefined}><span>Suite discount{bundleRate ? ` · ${Math.round(bundleRate * 100)}%` : ""}</span><strong>{bundleRate ? `− SAR ${formatSar(periodBundleSavings)}` : "SAR 0.00"}</strong><small>Applied to selected product prices</small></div>
              <div><span>Extra storage</span><strong>{selectedStorageAddon.gb ? `SAR ${formatSar(periodStorage)}` : "SAR 0.00"}</strong><small>{selectedStorageAddon.gb ? `+${selectedStorageAddon.gb} GB shared capacity${billingCadence === "annual" ? " · 12-month catalog value" : ""}` : "No storage add-on"}</small></div>
              {billingCadence === "annual" ? <div data-saving="true"><span>Annual billing benefit</span><strong>− SAR {formatSar(annualCadenceSavings)}</strong><small>Compared with paying the same recurring configuration for 12 monthly periods</small></div> : null}
              <div data-subtotal="true"><span>Subtotal before VAT</span><strong>SAR {formatSar(periodSubtotal)}</strong><small>{billingCadence === "annual" ? "10 recurring months billed for 12 months of access" : "Recurring monthly subtotal"}</small></div>
              <div><span>VAT · 15%</span><strong>SAR {formatSar(periodVat)}</strong><small>Calculated after recurring discounts</small></div>
            </div>
          </div>

          <div className="ui-v2-billing-pricing-contract">
            <ShieldCheck size={15} />
            <p><strong>Production billing remains server-authoritative.</strong> Catalog prices, discount eligibility, VAT, proration and final payable totals must be recalculated by the billing backend before review or payment.</p>
          </div>
        </section>

        <section className="ui-v2-billing-change-review" aria-labelledby="billing-change-review-title">
          <div className="ui-v2-billing-change-review__head">
            <div><span className="ui-v2-billing-kicker">Subscription change</span><h2 id="billing-change-review-title">Review change impact</h2><p>Compare the active subscription with the proposal before checkout. Expansion and reduction rules remain separate so a downgrade cannot silently remove capacity.</p></div>
            <div className="ui-v2-billing-change-review__state"><PrototypeStatus tone={changeTone}>{changeKind}</PrototypeStatus><span>{effectiveLabel}</span></div>
          </div>

          <div className="ui-v2-billing-change-compare" role="table" aria-label="Current and proposed subscription comparison">
            <div className="ui-v2-billing-change-compare__head" role="row"><span role="columnheader">Capacity</span><span role="columnheader">Current</span><span role="columnheader">Proposed</span></div>
            <div role="row"><span role="cell">Plan</span><strong role="cell">{currentPlan.name}</strong><strong role="cell" data-changed={selectedPlan.id !== currentPlan.id || undefined}>{selectedPlan.name}</strong></div>
            <div role="row"><span role="cell">Products</span><strong role="cell">{activeProducts.length}</strong><strong role="cell" data-changed={selectedProducts.length !== activeProducts.length || undefined}>{selectedProducts.length}</strong></div>
            <div role="row"><span role="cell">Shared storage</span><strong role="cell">{currentStorageGb} GB</strong><strong role="cell" data-changed={totalStorage !== currentStorageGb || undefined}>{totalStorage} GB</strong></div>
            <div role="row"><span role="cell">Businesses</span><strong role="cell">{currentBusinessCount} active / {currentPlan.businessLimit}</strong><strong role="cell" data-changed={selectedPlan.id !== currentPlan.id || undefined}>{currentBusinessCount} active / {selectedPlan.businessLimit}{selectedPlan.id === "scale" ? "+" : ""}</strong></div>
            <div role="row"><span role="cell">Billing cadence</span><strong role="cell">Monthly</strong><strong role="cell" data-changed={cadenceChanged || undefined}>{billingCadence === "annual" ? "Annual" : "Monthly"}</strong></div>
            <div role="row"><span role="cell">Recurring equivalent · incl. VAT</span><strong role="cell">SAR {formatSar(currentRecurringWithVat)} / mo</strong><strong role="cell" data-changed={Math.abs(recurringDelta) > 0.005 || undefined}>SAR {formatSar(proposedRecurringEquivalentWithVat)} / mo</strong></div>
          </div>

          <div className="ui-v2-billing-change-timing">
            <article data-active={hasExpansion || undefined}>
              <span className="ui-v2-billing-change-timing__icon"><TrendingUp size={15} /></span>
              <div><span>Expansion</span><strong>{hasExpansion ? "Eligible additions activate after confirmed payment" : "No immediate expansion selected"}</strong><p>{[planExpanded ? `${currentPlan.name} → ${selectedPlan.name}` : null, addedProducts.length ? `Add ${addedProducts.map((product) => product.name).join(", ")}` : null, selectedExtraStorageGb > 0 ? `Add ${selectedExtraStorageGb} GB storage` : null].filter(Boolean).join(" · ") || "Plan, products and paid storage remain at current capacity."}</p>{prorationEstimate !== null ? <small>Illustrative proration preview · about SAR {formatSar(prorationEstimate)} including VAT for 21 days remaining. Final proration is backend-authoritative.</small> : null}</div>
            </article>
            <article data-active={hasReduction || cadenceChanged || undefined}>
              <span className="ui-v2-billing-change-timing__icon"><Clock3 size={15} /></span>
              <div><span>Scheduled change</span><strong>{hasReduction || cadenceChanged ? "Reductions take effect at renewal" : "No scheduled reduction"}</strong><p>{[planReduced ? `${currentPlan.name} → ${selectedPlan.name}` : null, removedProducts.length ? `Remove ${removedProducts.map((product) => product.name).join(", ")}` : null, storageReduced ? `Reduce storage entitlement to ${totalStorage} GB` : null, cadenceChanged ? `Billing cadence → ${billingCadence === "annual" ? "Annual" : "Monthly"}` : null].filter(Boolean).join(" · ") || "Nothing is queued for the next renewal."}</p>{hasReduction || cadenceChanged ? <small>Target effective date · 14 Sep 2026. Existing access remains unchanged until the authoritative subscription change is applied.</small> : null}</div>
            </article>
          </div>

          {removedProducts.length ? <div className="ui-v2-billing-cancellation-impact" aria-label="Scheduled product removals">
            <div className="ui-v2-billing-cancellation-impact__head">
              <div><span className="ui-v2-billing-kicker">Product cancellation</span><strong>{removedProducts.length} product{removedProducts.length > 1 ? "s" : ""} proposed for removal</strong><p>Product access remains active until the renewal date. Cancellation changes entitlement; it does not delete historical business records.</p></div>
              <PrototypeStatus tone="warning">Effective 14 Sep 2026</PrototypeStatus>
            </div>
            <div className="ui-v2-billing-cancellation-impact__list">
              {removedProducts.map((product) => {
                const policy = cancellationPolicy(product.id);
                return <article key={product.id}>
                  <div><strong>{product.name}</strong><span>−{selectedPlan.storagePerProduct} shared storage at renewal</span></div>
                  <p>{policy.restriction}</p>
                  <small>{policy.retention}</small>
                  <button type="button" className="ui-v2-button ui-v2-button--quiet ui-v2-button--sm" onClick={() => onToggleProduct(product.id)}>Keep product</button>
                </article>;
              })}
            </div>
          </div> : null}

          <div className="ui-v2-billing-change-eligibility" data-blocked={capacityIssues.length > 0 || undefined}>
            <div className="ui-v2-billing-change-eligibility__head">
              <div><span className="ui-v2-billing-kicker">Eligibility checks</span><strong>{capacityIssues.length ? `${capacityIssues.length} action${capacityIssues.length > 1 ? "s" : ""} required` : "Ready for review"}</strong></div>
              {capacityIssues.length ? <AlertTriangle size={17} /> : <CheckCircle2 size={17} />}
            </div>
            <div className="ui-v2-billing-change-eligibility__checks">
              <div data-pass={selectedPlan.businessLimit >= currentBusinessCount || undefined}><span>Business capacity</span><strong>{currentBusinessCount} active · target allows {selectedPlan.businesses}</strong></div>
              <div data-pass={totalStorage >= currentUsedStorageGb || undefined}><span>Storage capacity</span><strong>{currentUsedStorageGb.toFixed(1)} GB used · target provides {totalStorage} GB</strong></div>
              <div data-pass="true"><span>Internal users</span><strong>Unlimited · no seat reduction required</strong></div>
            </div>
            {capacityIssues.length ? <ul>{capacityIssues.map((issue) => <li key={issue}>{issue}</li>)}</ul> : <p>No capacity conflict blocks this proposal. Product-removal retention and final effective dates are validated again by the billing backend at review.</p>}
          </div>
        </section>

        <section className="ui-v2-billing-foundation-grid ui-v2-billing-plans-context">
          <article><span>Current subscription</span><strong>Business</strong><p>The existing subscription stays unchanged until a reviewed subscription change is confirmed.</p></article>
          <article><span>Active products now</span><strong>{activeProducts.length} of 5</strong><p>{activeProducts.map((product) => product.name).join(" · ")}</p></article>
          <article><span>Proposed configuration</span><strong>{selectedProducts.length} products · {totalStorage} GB</strong><p>{includedStorage} GB included from products{selectedStorageAddon.gb ? ` + ${selectedStorageAddon.gb} GB extra storage` : ""}. Selections remain a proposal until review and payment confirm the change.</p></article>
        </section>
      </div>

      <aside className="ui-v2-billing-order-summary" aria-label="Proposed subscription summary" aria-live="polite">
        <div className="ui-v2-billing-order-summary__head">
          <div><span className="ui-v2-billing-kicker">Subscription summary</span><h2>{selectedPlan.name}</h2></div>
          <PrototypeStatus tone={changeTone}>{changeKind}</PrototypeStatus>
        </div>

        <div className="ui-v2-billing-order-summary__meta">
          <div><span>Billing</span><strong>{billingCadence === "annual" ? "Annual" : "Monthly"}</strong></div>
          <div><span>Businesses</span><strong>{selectedPlan.businesses.replace("Up to ", "")}</strong></div>
          <div><span>Storage</span><strong>{totalStorage} GB</strong></div>
          <div><span>Users</span><strong>Unlimited</strong></div>
          <div className="ui-v2-billing-order-summary__effective"><span>Effective</span><strong>{effectiveLabel}</strong></div>
        </div>

        <div className="ui-v2-billing-order-summary__products">
          <div className="ui-v2-billing-order-summary__section-head"><span>Products</span><small>{selectedProducts.length} selected</small></div>
          {selectedProducts.length ? selectedProducts.map((product) => <div key={product.id} className="ui-v2-billing-order-summary__product">
            <span>{product.name}</span>
            <strong>SAR {formatSar(product.monthlyPrice[selectedPlan.id] * cadenceMultiplier)}</strong>
          </div>) : <p className="ui-v2-billing-order-summary__empty">Select at least one product to continue.</p>}
        </div>

        <div className="ui-v2-billing-order-summary__totals">
          <div><span>Products</span><strong>SAR {formatSar(summaryProductsSubtotal)}</strong></div>
          {bundleRate > 0 ? <div data-saving="true"><span>Suite savings · {Math.round(bundleRate * 100)}%</span><strong>− SAR {formatSar(summaryBundleSavings)}</strong></div> : null}
          {selectedStorageAddon.gb ? <div><span>Extra storage · {selectedStorageAddon.gb} GB</span><strong>SAR {formatSar(summaryStorage)}</strong></div> : null}
          <div><span>Subtotal</span><strong>SAR {formatSar(periodSubtotal)}</strong></div>
          <div><span>VAT · 15%</span><strong>SAR {formatSar(periodVat)}</strong></div>
        </div>

        <div className="ui-v2-billing-order-summary__total">
          <span>{billingCadence === "annual" ? "Annual total" : "Monthly total"}</span>
          <strong>SAR {formatSar(periodTotal)}</strong>
          <small>{billingCadence === "annual" ? `12 months access · equivalent to SAR ${formatSar(periodTotal / 12)} per month including VAT` : "Recurring monthly total including VAT"}</small>
        </div>

        <button type="button" className="ui-v2-button ui-v2-button--primary ui-v2-billing-order-summary__continue" disabled={!selectedProducts.length || capacityIssues.length > 0 || !hasReviewableChange || paymentConfirmationPending || billingRecoveryRequired} onClick={onContinue}>{paymentConfirmationPending ? "Payment confirmation pending" : billingRecoveryRequired ? "Resolve billing first" : capacityIssues.length ? "Resolve eligibility issues" : reactivationRequired && !hasAnyChange ? "Review reactivation" : !hasAnyChange ? "No changes to review" : "Review subscription change"} {hasReviewableChange && !capacityIssues.length && !paymentConfirmationPending && !billingRecoveryRequired ? <ArrowRight size={14} /> : null}</button>
        <p className="ui-v2-billing-order-summary__note">{paymentConfirmationPending ? "A second subscription payment cannot start while the current payment is awaiting authoritative confirmation." : billingRecoveryRequired ? "Resolve the current billing state before creating a new commercial change." : capacityIssues.length ? "The proposal exceeds current business or storage usage. Adjust the target plan/capacity before checkout." : reactivationRequired && !hasAnyChange ? "Reactivation restores paid operations after authoritative payment confirmation without recreating retained business data." : hasExpansion && hasReduction ? "This proposal contains both expansion and reduction. The billing backend separates immediate paid activation from renewal-scheduled reductions." : "Nothing changes until the subscription is reviewed and confirmed. Final payable amounts and effective dates are recalculated by the billing backend."}</p>
      </aside>
    </div>

    {cancellationProduct && cancellationPolicyCopy ? <div className="ui-v2-billing-cancellation-dialog-backdrop" role="presentation" onMouseDown={(event) => {
      if (event.target === event.currentTarget) setCancellationProductId(null);
    }}>
      <section ref={cancellationDialogRef} className="ui-v2-billing-cancellation-dialog" role="dialog" aria-modal="true" aria-labelledby="billing-cancellation-title" aria-describedby="billing-cancellation-description" tabIndex={-1}>
        <div className="ui-v2-billing-cancellation-dialog__head">
          <div>
            <span className="ui-v2-billing-kicker">Schedule product removal</span>
            <h2 id="billing-cancellation-title">Remove {cancellationProduct.name} at renewal?</h2>
            <p id="billing-cancellation-description">The product stays active through 14 Sep 2026. This proposal does not immediately disable access or delete business records.</p>
          </div>
          <div className="ui-v2-billing-cancellation-dialog__head-actions"><PrototypeStatus tone="warning">Scheduled change</PrototypeStatus><button type="button" className="ui-v2-billing-cancellation-dialog__close" aria-label="Close product cancellation review" onClick={() => setCancellationProductId(null)}><X size={16} /></button></div>
        </div>

        <div className="ui-v2-billing-cancellation-dialog__facts" role="table" aria-label="Product removal impact">
          <div role="row"><span role="cell">Effective date</span><strong role="cell">14 Sep 2026</strong></div>
          <div role="row"><span role="cell">Storage contribution removed</span><strong role="cell">−{cancellationStorageDeltaGb} GB</strong></div>
          <div role="row"><span role="cell">Shared storage after removal</span><strong role="cell">{cancellationStorageAfterGb} GB</strong></div>
          <div role="row"><span role="cell">Current storage used</span><strong role="cell">{currentUsedStorageGb.toFixed(1)} GB</strong></div>
        </div>

        <div className="ui-v2-billing-cancellation-dialog__policy">
          <div><span>When cancellation becomes effective</span><p>{cancellationPolicyCopy.restriction}</p></div>
          <div><span>Historical records</span><p>{cancellationPolicyCopy.retention}</p></div>
        </div>

        {cancellationOverageGb > 0 ? <div className="ui-v2-billing-cancellation-dialog__warning">
          <AlertTriangle size={16} />
          <div><strong>Storage action required before renewal</strong><p>This removal would leave the business {cancellationOverageGb.toFixed(1)} GB over its proposed shared-storage allowance. The removal can be added to the proposal, but final review remains blocked until storage is reduced or additional capacity is selected.</p></div>
        </div> : <div className="ui-v2-billing-cancellation-dialog__safe">
          <CheckCircle2 size={16} />
          <div><strong>Storage remains within allowance</strong><p>{currentUsedStorageGb.toFixed(1)} GB is currently used and {cancellationStorageAfterGb} GB would remain after the product contribution is removed.</p></div>
        </div>}

        <div className="ui-v2-billing-cancellation-dialog__retention">
          <ShieldCheck size={15} />
          <p><strong>No automatic data deletion.</strong> Product cancellation changes paid access and operational actions only. Retained records continue to follow product, audit and compliance retention rules.</p>
        </div>

        <div className="ui-v2-billing-cancellation-dialog__actions">
          <button type="button" className="ui-v2-button ui-v2-button--quiet ui-v2-button--sm" data-dialog-initial-focus="true" onClick={() => setCancellationProductId(null)}>Keep product</button>
          {cancellationOverageGb > 0 ? <button type="button" className="ui-v2-button ui-v2-button--secondary ui-v2-button--sm" onClick={moveToStorageOptions}>Adjust storage</button> : null}
          <button type="button" className="ui-v2-button ui-v2-button--primary ui-v2-button--sm" onClick={confirmCancellationProposal}>Add removal to proposal</button>
        </div>
      </section>
    </div> : null}
  </div>;
}


type CheckoutBillingProfile = {
  legalName: string;
  vatNumber: string;
  billingEmail: string;
  address: string;
  city: string;
  country: string;
};

type PaymentLifecycleState = "ready" | "processing" | "pending" | "failed" | "confirmed";

function CheckoutReview({ selectedPlan, selectedProductIds, selectedExtraStorageGb, billingCadence, onBack, onReturnToBilling, onOpenProductSetup }: { selectedPlan: PlanDefinition; selectedProductIds: string[]; selectedExtraStorageGb: number; billingCadence: BillingCadence; onBack: () => void; onReturnToBilling: () => void; onOpenProductSetup?: (productId: string) => void }) {
  const [stage, setStage] = useState<"review" | "payment" | "activation">("review");
  const [paymentState, setPaymentState] = useState<PaymentLifecycleState>("ready");
  const [billingProfile, setBillingProfile] = useState<CheckoutBillingProfile>({
    legalName: "A2TDEV",
    vatNumber: "310123456700003",
    billingEmail: "billing@a2tdev.com",
    address: "Riyadh business address",
    city: "Riyadh",
    country: "Saudi Arabia",
  });
  const [submitted, setSubmitted] = useState(false);

  const selectedProducts = products.filter((product) => selectedProductIds.includes(product.id));
  const selectedStorageAddon = storageAddons.find((addon) => addon.gb === selectedExtraStorageGb) ?? storageAddons[0];
  const includedStorage = selectedProducts.length * selectedPlan.storagePerProductGb;
  const totalStorage = includedStorage + selectedStorageAddon.gb;
  const productSubtotalMonthly = selectedProducts.reduce((sum, product) => sum + product.monthlyPrice[selectedPlan.id], 0);
  const bundleRate = bundleDiscountRate(selectedProducts.length);
  const bundleSavingsMonthly = productSubtotalMonthly * bundleRate;
  const recurringMonthlyBeforeVat = productSubtotalMonthly - bundleSavingsMonthly + selectedStorageAddon.monthlyPrice;
  const periodMonths = billingCadence === "annual" ? ANNUAL_BILLABLE_MONTHS : 1;
  const subtotal = recurringMonthlyBeforeVat * periodMonths;
  const vat = subtotal * VAT_RATE;
  const total = subtotal + vat;
  const renewalTotal = total;
  const requiredComplete = billingProfile.legalName.trim() && billingProfile.billingEmail.trim() && billingProfile.address.trim() && billingProfile.city.trim();

  useEffect(() => {
    if (paymentState !== "processing") return undefined;
    const timer = window.setTimeout(() => setPaymentState("pending"), 900);
    return () => window.clearTimeout(timer);
  }, [paymentState]);

  const updateProfile = (field: keyof CheckoutBillingProfile, value: string) => setBillingProfile((current) => ({ ...current, [field]: value }));
  const continueToPayment = () => {
    setSubmitted(true);
    if (!requiredComplete || !selectedProducts.length) return;
    setPaymentState("ready");
    setStage("payment");
  };

  const backToReview = () => {
    if (paymentState === "processing") return;
    setPaymentState("ready");
    setStage("review");
  };

  if (stage === "activation") {
    return <ProductActivationHandoff
      selectedPlan={selectedPlan}
      selectedProducts={selectedProducts}
      totalStorage={totalStorage}
      billingCadence={billingCadence}
      onOpenProductSetup={onOpenProductSetup}
      onReturnToBilling={onReturnToBilling}
    />;
  }

  if (stage === "payment") {
    const paymentMeta: Record<PaymentLifecycleState, { kicker: string; title: string; copy: string; tone: "neutral" | "info" | "warning" | "danger" | "success"; label: string }> = {
      ready: {
        kicker: "Secure payment",
        title: "Ready for payment",
        copy: "Your reviewed configuration is locked for this payment attempt. The billing backend must create the provider transaction and confirm the final payable amount.",
        tone: "info",
        label: "Ready",
      },
      processing: {
        kicker: "Secure payment",
        title: "Starting payment",
        copy: "The payment request is being created. Duplicate submission is disabled while this attempt is in progress.",
        tone: "info",
        label: "Processing",
      },
      pending: {
        kicker: "Payment confirmation",
        title: "Waiting for confirmation",
        copy: "The payment attempt has been submitted. Subscription entitlements stay unchanged until the billing backend receives an authoritative provider result.",
        tone: "warning",
        label: "Pending",
      },
      failed: {
        kicker: "Payment recovery",
        title: "Payment not completed",
        copy: "No successful payment has been confirmed for this attempt. The proposed subscription remains unapplied and can be retried safely.",
        tone: "danger",
        label: "Not completed",
      },
      confirmed: {
        kicker: "Payment confirmation",
        title: "Payment confirmed",
        copy: "The billing backend has confirmed the payment. The subscription change is now eligible for server-side entitlement activation; product access is not inferred from the browser state.",
        tone: "success",
        label: "Confirmed",
      },
    };
    const meta = paymentMeta[paymentState];

    return <div className="ui-v2-billing-payment-lifecycle">
      <section className="ui-v2-billing-payment-lifecycle__head" data-state={paymentState}>
        <span className="ui-v2-billing-payment-lifecycle__icon" aria-hidden="true">
          {paymentState === "confirmed" ? <CheckCircle2 size={18} /> : paymentState === "failed" ? <CreditCard size={18} /> : paymentState === "pending" ? <CalendarDays size={18} /> : <LockKeyhole size={18} />}
        </span>
        <div><span className="ui-v2-billing-kicker">{meta.kicker}</span><h2>{meta.title}</h2><p>{meta.copy}</p></div>
        <PrototypeStatus tone={meta.tone}>{meta.label}</PrototypeStatus>
      </section>

      <ol className="ui-v2-billing-payment-steps" aria-label="Payment progress">
        <li data-complete="true"><span>1</span><div><strong>Review</strong><small>Subscription and billing identity confirmed</small></div></li>
        <li data-active={paymentState !== "confirmed" || undefined} data-complete={paymentState === "confirmed" || undefined}><span>2</span><div><strong>Payment</strong><small>{paymentState === "ready" ? "Ready to submit" : paymentState === "processing" ? "Creating provider transaction" : paymentState === "failed" ? "Attempt not completed" : "Provider transaction submitted"}</small></div></li>
        <li data-active={paymentState === "pending" || undefined} data-complete={paymentState === "confirmed" || undefined}><span>3</span><div><strong>Confirmation</strong><small>{paymentState === "confirmed" ? "Authoritative confirmation received" : "Backend confirmation required"}</small></div></li>
      </ol>

      <div className="ui-v2-billing-payment-lifecycle__grid">
        <section className="ui-v2-billing-payment-card">
          <div className="ui-v2-billing-payment-card__head"><div><span className="ui-v2-billing-kicker">Payment method</span><h3>Card ending 4821</h3></div><CreditCard size={16} /></div>
          <dl className="ui-v2-billing-payment-method-facts">
            <div><dt>Billing entity</dt><dd>{billingProfile.legalName}</dd></div>
            <div><dt>Billing email</dt><dd>{billingProfile.billingEmail}</dd></div>
            <div><dt>Amount</dt><dd>SAR {formatSar(total)}</dd></div>
            <div><dt>Cadence</dt><dd>{billingCadence === "annual" ? "Annual" : "Monthly"}</dd></div>
          </dl>
        </section>

        <section className="ui-v2-billing-payment-card ui-v2-billing-payment-card--amount">
          <div className="ui-v2-billing-payment-card__head"><div><span className="ui-v2-billing-kicker">Payable now</span><h3>Current payment attempt</h3></div><ReceiptText size={16} /></div>
          <div className="ui-v2-billing-payment-amount"><strong>SAR {formatSar(total)}</strong><span>Including 15% VAT</span><small>{selectedPlan.name} · {selectedProducts.length} products · {totalStorage} GB shared storage</small></div>
        </section>
      </div>

      {paymentState === "ready" ? <section className="ui-v2-billing-payment-action-panel">
        <div className="ui-v2-billing-payment-action-panel__copy"><ShieldCheck size={16} /><div><strong>Submit one controlled payment attempt</strong><p>The production action creates a server-side payment session. Card details remain with the configured payment provider and are not stored by this frontend.</p></div></div>
        <div className="ui-v2-billing-payment-action-panel__actions">
          <button type="button" className="ui-v2-button ui-v2-button--secondary ui-v2-button--sm" onClick={backToReview}><ArrowLeft size={14} /> Back to review</button>
          <button type="button" className="ui-v2-button ui-v2-button--primary ui-v2-billing-payment-primary" onClick={() => setPaymentState("processing")}>Pay SAR {formatSar(total)} <ArrowRight size={14} /></button>
        </div>
      </section> : null}

      {paymentState === "processing" ? <section className="ui-v2-billing-payment-state-card" data-state="processing" aria-live="polite" aria-busy="true">
        <span className="ui-v2-billing-payment-spinner" aria-hidden="true" />
        <div><strong>Creating secure payment session</strong><p>Please keep this page open. Payment submission is locked until this request returns a provider session or a recoverable error.</p></div>
        <button type="button" className="ui-v2-button ui-v2-button--primary" disabled>Processing…</button>
      </section> : null}

      {paymentState === "pending" ? <section className="ui-v2-billing-payment-state-card" data-state="pending" aria-live="polite">
        <span className="ui-v2-billing-payment-state-card__mark"><CalendarDays size={17} /></span>
        <div><strong>Provider confirmation is pending</strong><p>No product, plan, storage, or user entitlement changes are applied while the transaction is pending. A production refresh checks the billing backend—not the browser—for the provider result.</p><small>Payment reference · PAY-2026-0824-1042</small></div>
        <div className="ui-v2-billing-payment-state-card__actions">
          <button type="button" className="ui-v2-button ui-v2-button--secondary ui-v2-button--sm" onClick={() => setPaymentState("failed")}>Cancel attempt</button>
          <button type="button" className="ui-v2-button ui-v2-button--primary ui-v2-button--sm" onClick={() => setPaymentState("confirmed")}>Check payment status</button>
        </div>
      </section> : null}

      {paymentState === "failed" ? <section className="ui-v2-billing-payment-state-card" data-state="failed" role="alert">
        <span className="ui-v2-billing-payment-state-card__mark"><CreditCard size={17} /></span>
        <div><strong>No successful charge was confirmed</strong><p>The subscription configuration remains unchanged. Retry creates a fresh payment attempt; it does not reuse or duplicate the incomplete transaction.</p><small>Recovery states can also represent provider decline, expired session, cancellation, or a network failure returned by the billing backend.</small></div>
        <div className="ui-v2-billing-payment-state-card__actions">
          <button type="button" className="ui-v2-button ui-v2-button--secondary ui-v2-button--sm" onClick={backToReview}>Back to review</button>
          <button type="button" className="ui-v2-button ui-v2-button--primary ui-v2-button--sm" onClick={() => setPaymentState("ready")}>Retry payment</button>
        </div>
      </section> : null}

      {paymentState === "confirmed" ? <section className="ui-v2-billing-payment-confirmed" aria-live="polite">
        <span className="ui-v2-billing-payment-confirmed__mark"><CheckCircle2 size={21} /></span>
        <div><span className="ui-v2-billing-kicker">Authoritative result</span><h3>Payment confirmed</h3><p>SAR {formatSar(total)} has been confirmed for this subscription change. Continue to the activation handoff to see which products are ready and which require setup.</p></div>
        <dl><div><dt>Payment reference</dt><dd>PAY-2026-0824-1042</dd></div><div><dt>Subscription</dt><dd>{selectedPlan.name}</dd></div><div><dt>Products</dt><dd>{selectedProducts.length}</dd></div><div><dt>Shared storage</dt><dd>{totalStorage} GB</dd></div></dl>
        <div className="ui-v2-billing-payment-confirmed__actions"><button type="button" className="ui-v2-button ui-v2-button--primary" onClick={() => setStage("activation")}>Continue to product setup <ArrowRight size={14} /></button></div>
      </section> : null}

      <section className="ui-v2-billing-checkout-payment-guard">
        <ShieldCheck size={16} />
        <div><strong>Server authority remains mandatory.</strong><p>Production entitlement changes must be driven by verified billing records or provider webhooks. Browser navigation, refreshes, retries, or UI state alone never activate paid products.</p></div>
      </section>
    </div>;
  }

  return <div className="ui-v2-billing-checkout">
    <section className="ui-v2-billing-checkout-intro">
      <button type="button" className="ui-v2-button ui-v2-button--quiet ui-v2-button--sm" onClick={onBack}><ArrowLeft size={14} /> Back to plans</button>
      <div><span className="ui-v2-billing-kicker">Checkout review</span><h2>Review subscription</h2><p>Confirm the proposed subscription and legal billing details before entering the payment step.</p></div>
      <PrototypeStatus tone="info">Not yet applied</PrototypeStatus>
    </section>

    <div className="ui-v2-billing-checkout-layout">
      <div className="ui-v2-billing-checkout-main">
        <section className="ui-v2-billing-checkout-card">
          <div className="ui-v2-billing-checkout-card__head"><div><span className="ui-v2-billing-kicker">Subscription</span><h3>Proposed configuration</h3></div><WalletCards size={16} /></div>
          <div className="ui-v2-billing-checkout-subscription-grid">
            <div><span>Plan</span><strong>{selectedPlan.name}</strong><small>{selectedPlan.businesses}</small></div>
            <div><span>Billing</span><strong>{billingCadence === "annual" ? "Annual" : "Monthly"}</strong><small>{billingCadence === "annual" ? "12 months access · 10 months billed" : "Renews monthly"}</small></div>
            <div><span>Shared storage</span><strong>{totalStorage} GB</strong><small>{includedStorage} GB included{selectedStorageAddon.gb ? ` + ${selectedStorageAddon.gb} GB add-on` : ""}</small></div>
            <div><span>Internal users</span><strong>Unlimited</strong><small>No paid seat limit</small></div>
          </div>
          <div className="ui-v2-billing-checkout-products">
            <div className="ui-v2-billing-checkout-products__head"><span>Products</span><small>{selectedProducts.length} selected</small></div>
            {selectedProducts.map((product) => <div key={product.id}><span>{product.name}</span><strong>SAR {formatSar(product.monthlyPrice[selectedPlan.id] * periodMonths)}</strong></div>)}
          </div>
        </section>

        <section className="ui-v2-billing-checkout-card">
          <div className="ui-v2-billing-checkout-card__head"><div><span className="ui-v2-billing-kicker">Billing details</span><h3>Legal billing identity</h3><p>These details appear on billing records and are separate from user permissions.</p></div><Building2 size={16} /></div>
          <div className="ui-v2-billing-checkout-form">
            <label className="ui-v2-field"><span className="ui-v2-field__label">Legal business name</span><input className="ui-v2-input" value={billingProfile.legalName} onChange={(event) => updateProfile("legalName", event.target.value)} aria-invalid={submitted && !billingProfile.legalName.trim()} />{submitted && !billingProfile.legalName.trim() ? <small className="ui-v2-billing-checkout-field-error">Legal business name is required.</small> : null}</label>
            <label className="ui-v2-field"><span className="ui-v2-field__label">VAT number</span><input className="ui-v2-input" value={billingProfile.vatNumber} onChange={(event) => updateProfile("vatNumber", event.target.value)} inputMode="numeric" /></label>
            <label className="ui-v2-field"><span className="ui-v2-field__label">Billing email</span><input type="email" className="ui-v2-input" value={billingProfile.billingEmail} onChange={(event) => updateProfile("billingEmail", event.target.value)} aria-invalid={submitted && !billingProfile.billingEmail.trim()} />{submitted && !billingProfile.billingEmail.trim() ? <small className="ui-v2-billing-checkout-field-error">Billing email is required.</small> : null}</label>
            <label className="ui-v2-field"><span className="ui-v2-field__label">Country</span><input className="ui-v2-input" value={billingProfile.country} onChange={(event) => updateProfile("country", event.target.value)} /></label>
            <label className="ui-v2-field ui-v2-billing-checkout-form__wide"><span className="ui-v2-field__label">Billing address</span><input className="ui-v2-input" value={billingProfile.address} onChange={(event) => updateProfile("address", event.target.value)} aria-invalid={submitted && !billingProfile.address.trim()} />{submitted && !billingProfile.address.trim() ? <small className="ui-v2-billing-checkout-field-error">Billing address is required.</small> : null}</label>
            <label className="ui-v2-field"><span className="ui-v2-field__label">City</span><input className="ui-v2-input" value={billingProfile.city} onChange={(event) => updateProfile("city", event.target.value)} aria-invalid={submitted && !billingProfile.city.trim()} />{submitted && !billingProfile.city.trim() ? <small className="ui-v2-billing-checkout-field-error">City is required.</small> : null}</label>
          </div>
        </section>
      </div>

      <aside className="ui-v2-billing-checkout-summary" aria-label="Checkout totals">
        <div className="ui-v2-billing-checkout-summary__head"><div><span className="ui-v2-billing-kicker">Amount summary</span><h3>Due today</h3></div><PrototypeStatus tone="neutral">Review</PrototypeStatus></div>
        <div className="ui-v2-billing-checkout-summary__lines">
          <div><span>Products</span><strong>SAR {formatSar(productSubtotalMonthly * periodMonths)}</strong></div>
          {bundleRate ? <div data-saving="true"><span>Suite savings · {Math.round(bundleRate * 100)}%</span><strong>− SAR {formatSar(bundleSavingsMonthly * periodMonths)}</strong></div> : null}
          {selectedStorageAddon.gb ? <div><span>Extra storage · {selectedStorageAddon.gb} GB</span><strong>SAR {formatSar(selectedStorageAddon.monthlyPrice * periodMonths)}</strong></div> : null}
          <div data-subtotal="true"><span>Subtotal</span><strong>SAR {formatSar(subtotal)}</strong></div>
          <div><span>VAT · 15%</span><strong>SAR {formatSar(vat)}</strong></div>
        </div>
        <div className="ui-v2-billing-checkout-summary__total"><span>Due today</span><strong>SAR {formatSar(total)}</strong><small>Final payable amount is recalculated by the billing backend before payment.</small></div>
        <div className="ui-v2-billing-checkout-summary__renewal"><span>Next renewal</span><strong>SAR {formatSar(renewalTotal)}</strong><small>{billingCadence === "annual" ? "After 12 months" : "Next billing month"} · subject to future catalog/subscription changes</small></div>
        <button type="button" className="ui-v2-button ui-v2-button--primary ui-v2-billing-checkout-summary__continue" onClick={continueToPayment}>Proceed to payment <ArrowRight size={14} /></button>
        <p className="ui-v2-billing-checkout-summary__note"><CheckCircle2 size={13} /> No subscription access changes are applied from this review screen.</p>
      </aside>
    </div>
  </div>;
}

type ProductReadiness = {
  label: string;
  tone: "success" | "warning" | "info";
  description: string;
  action: string;
};

function productReadiness(productId: string): ProductReadiness {
  if (productId === "documents") return { label: "Ready", tone: "success", description: "General document workflows can be used immediately.", action: "Open Documents" };
  if (productId === "zatca") return { label: "Onboarding required", tone: "warning", description: "Complete production readiness, issuing-unit and device setup before live e-invoicing.", action: "Begin onboarding" };
  if (productId === "payroll") return { label: "Setup required", tone: "info", description: "Review workforce, organization, payroll policy and payment configuration before the first live run.", action: "Configure Payroll" };
  if (productId === "inventory") return { label: "Setup required", tone: "info", description: "Confirm inventory configuration, locations and financial settings before live stock operations.", action: "Configure Inventory" };
  return { label: "Setup required", tone: "info", description: "Complete accounting setup, opening balances and controls before live company posting.", action: "Configure Accounting" };
}

function ProductActivationHandoff({ selectedPlan, selectedProducts, totalStorage, billingCadence, onOpenProductSetup, onReturnToBilling }: { selectedPlan: PlanDefinition; selectedProducts: Product[]; totalStorage: number; billingCadence: BillingCadence; onOpenProductSetup?: (productId: string) => void; onReturnToBilling: () => void }) {
  const setupCount = selectedProducts.filter((product) => productReadiness(product.id).label !== "Ready").length;

  return <div className="ui-v2-billing-activation">
    <section className="ui-v2-billing-activation__head">
      <span className="ui-v2-billing-activation__mark"><CheckCircle2 size={20} /></span>
      <div><span className="ui-v2-billing-kicker">Subscription activation</span><h2>Subscription active</h2><p>Paid product entitlements are active. Complete the operational setup below before using products that require configuration.</p></div>
      <PrototypeStatus tone="success">Active</PrototypeStatus>
    </section>

    <section className="ui-v2-billing-activation-summary" aria-label="Activated subscription summary">
      <div><span>Plan</span><strong>{selectedPlan.name}</strong><small>{selectedPlan.businesses}</small></div>
      <div><span>Products</span><strong>{selectedProducts.length} active</strong><small>{setupCount ? `${setupCount} need setup` : "All ready"}</small></div>
      <div><span>Shared storage</span><strong>{totalStorage} GB</strong><small>One pooled business allowance</small></div>
      <div><span>Billing</span><strong>{billingCadence === "annual" ? "Annual" : "Monthly"}</strong><small>{billingCadence === "annual" ? "12 months access" : "Renews monthly"}</small></div>
    </section>

    <section className="ui-v2-billing-activation-products">
      <div className="ui-v2-billing-activation-products__head">
        <div><span className="ui-v2-billing-kicker">Product readiness</span><h3>Complete product setup</h3><p>Subscription access and operational readiness are separate. Product access is active; setup status controls what must be completed before live operation.</p></div>
        <PrototypeStatus tone={setupCount ? "warning" : "success"}>{setupCount ? `${setupCount} setup tasks` : "Ready"}</PrototypeStatus>
      </div>
      <div className="ui-v2-billing-activation-register" role="table" aria-label="Activated products and readiness">
        <div className="ui-v2-billing-activation-register__head" role="row">
          <span role="columnheader">Product</span><span role="columnheader">Access</span><span role="columnheader">Readiness</span><span role="columnheader">Next step</span>
        </div>
        {selectedProducts.map((product) => {
          const readiness = productReadiness(product.id);
          const Icon = product.icon;
          return <div key={product.id} className="ui-v2-billing-activation-row" role="row">
            <div className="ui-v2-billing-activation-row__product" role="cell"><span className="ui-v2-billing-icon"><Icon size={15} /></span><div><strong>{product.name}</strong><small>{readiness.description}</small></div></div>
            <div className="ui-v2-billing-activation-row__status" role="cell"><PrototypeStatus tone="success">Active</PrototypeStatus><small>Entitled</small></div>
            <div className="ui-v2-billing-activation-row__status" role="cell"><PrototypeStatus tone={readiness.tone}>{readiness.label}</PrototypeStatus><small>{readiness.label === "Ready" ? "Operational" : "Action required"}</small></div>
            <div className="ui-v2-billing-activation-row__action" role="cell"><button type="button" className="ui-v2-button ui-v2-button--secondary ui-v2-button--sm" onClick={() => onOpenProductSetup?.(product.id)} disabled={!onOpenProductSetup}>{readiness.action} <ArrowRight size={13} /></button></div>
          </div>;
        })}
      </div>
    </section>

    <section className="ui-v2-billing-activation-note">
      <ShieldCheck size={16} />
      <div><strong>User permissions remain separate from subscription access.</strong><p>Activating a product makes it available to the business. Owners still control which company users can access that product and what role or scope each user receives.</p></div>
      <button type="button" className="ui-v2-button ui-v2-button--secondary ui-v2-button--sm" onClick={onReturnToBilling}>Billing overview</button>
    </section>
  </div>;
}

function UsageFoundation({ activeProducts, activeUserCount, onManageStorage }: { activeProducts: Product[]; activeUserCount: number; onManageStorage: () => void }) {
  const currentPlan = plans.find((plan) => plan.current) ?? plans[1];
  const activeBusinessCount = 3;
  const includedStorageGb = activeProducts.length * currentPlan.storagePerProductGb;
  const usedStorageGb = activeProducts.reduce((sum, product) => sum + storageUsedGb(product), 0);
  const availableStorageGb = Math.max(includedStorageGb - usedStorageGb, 0);
  const storagePercent = includedStorageGb > 0 ? Math.round((usedStorageGb / includedStorageGb) * 100) : 0;
  const storageState = storagePercent >= 100 ? { label: "At capacity", tone: "danger" as const } : storagePercent >= 90 ? { label: "Near capacity", tone: "warning" as const } : storagePercent >= 80 ? { label: "Monitor usage", tone: "warning" as const } : { label: "Within limits", tone: "success" as const };

  return <div className="ui-v2-billing-tab-stack ui-v2-billing-usage-workspace">
    <section className="ui-v2-billing-tab-intro ui-v2-billing-usage-intro">
      <div><span className="ui-v2-billing-kicker">Capacity</span><h2>Usage & storage</h2><p>Monitor business capacity and the shared storage pool. Product figures show where storage is used; they are not separate product quotas.</p></div>
      <div className="ui-v2-billing-usage-intro__actions"><PrototypeStatus tone={storageState.tone}>{storageState.label}</PrototypeStatus><button type="button" className="ui-v2-button ui-v2-button--secondary ui-v2-button--sm" onClick={onManageStorage}>Add storage</button></div>
    </section>

    <section className="ui-v2-billing-usage-capacity" aria-label="Current subscription capacity">
      <article>
        <span className="ui-v2-billing-usage-capacity__icon"><Building2 size={16} /></span>
        <div><span>Businesses</span><strong>{activeBusinessCount} of 5</strong><small>2 business slots available</small></div>
      </article>
      <article data-primary="true">
        <span className="ui-v2-billing-usage-capacity__icon"><Database size={16} /></span>
        <div><span>Shared storage</span><strong>{usedStorageGb.toFixed(1)} GB of {includedStorageGb} GB</strong><small>{availableStorageGb.toFixed(1)} GB available</small></div>
      </article>
      <article>
        <span className="ui-v2-billing-usage-capacity__icon"><Users size={16} /></span>
        <div><span>Internal users</span><strong>{activeUserCount} active</strong><small>Unlimited · no seat fee</small></div>
      </article>
      <article>
        <span className="ui-v2-billing-usage-capacity__icon"><PackageCheck size={16} /></span>
        <div><span>Active products</span><strong>{activeProducts.length} products</strong><small>{activeProducts.length} × {currentPlan.storagePerProductGb} GB contribution</small></div>
      </article>
    </section>

    <section className="ui-v2-billing-usage-storage-hero" aria-labelledby="billing-storage-pool-title">
      <div className="ui-v2-billing-usage-storage-hero__head">
        <div>
          <span className="ui-v2-billing-kicker">Shared storage pool</span>
          <h3 id="billing-storage-pool-title">{usedStorageGb.toFixed(1)} GB used</h3>
          <p>{includedStorageGb} GB is included with the current {currentPlan.name} subscription. All active products draw from the same pool.</p>
        </div>
        <div className="ui-v2-billing-usage-storage-hero__amount"><strong>{storagePercent}%</strong><span>of pool used</span></div>
      </div>
      <div className="ui-v2-billing-usage-storage-track" role="progressbar" aria-label="Shared storage used" aria-valuemin={0} aria-valuemax={100} aria-valuenow={storagePercent}><span style={{ width: `${Math.min(storagePercent, 100)}%` }} /></div>
      <div className="ui-v2-billing-usage-storage-hero__foot">
        <span><strong>{availableStorageGb.toFixed(1)} GB</strong> available</span>
        <span><strong>{activeProducts.length} × {currentPlan.storagePerProductGb} GB</strong> included contribution</span>
        <span><strong>0 GB</strong> extra storage</span>
      </div>
    </section>

    <div className="ui-v2-billing-usage-layout">
      <section className="ui-v2-billing-usage-register" aria-labelledby="billing-product-storage-title">
        <div className="ui-v2-billing-usage-register__title">
          <div><span className="ui-v2-billing-kicker">Storage breakdown</span><h3 id="billing-product-storage-title">Usage by product</h3><p>These figures explain consumption of the shared pool; no product is restricted to its individual contribution.</p></div>
        </div>
        <div className="ui-v2-billing-usage-register__head" role="row"><span>Product</span><span>Used</span><span>Pool usage</span><span>Contribution</span></div>
        {activeProducts.map((product) => {
          const Icon = product.icon;
          const usedGb = storageUsedGb(product);
          const poolPercent = includedStorageGb > 0 ? (usedGb / includedStorageGb) * 100 : 0;
          return <div key={product.id} className="ui-v2-billing-usage-row" role="row">
            <div className="ui-v2-billing-usage-row__product" role="cell"><span className="ui-v2-billing-icon"><Icon size={14} /></span><div><strong>{product.name}</strong><small>{product.state === "setup" ? "Subscribed · setup required" : "Subscribed · active"}</small></div></div>
            <strong className="ui-v2-billing-usage-row__amount" role="cell">{product.storageUsed}</strong>
            <div className="ui-v2-billing-usage-row__meter" role="cell"><div aria-hidden="true"><span style={{ width: `${Math.min(poolPercent, 100)}%` }} /></div><small>{Math.round(poolPercent)}% of total pool</small></div>
            <div className="ui-v2-billing-usage-row__contribution" role="cell"><strong>+{currentPlan.storagePerProductGb} GB</strong><small>to shared pool</small></div>
          </div>;
        })}
      </section>

      <aside className="ui-v2-billing-usage-side">
        <section className="ui-v2-billing-usage-policy">
          <span className="ui-v2-billing-kicker">How capacity is formed</span>
          <h3>{includedStorageGb} GB included</h3>
          <dl>
            <div><dt>{activeProducts.length} active products</dt><dd>{activeProducts.length} × {currentPlan.storagePerProductGb} GB</dd></div>
            <div><dt>Extra storage</dt><dd>0 GB</dd></div>
            <div data-total="true"><dt>Total pool</dt><dd>{includedStorageGb} GB</dd></div>
          </dl>
          <button type="button" className="ui-v2-button ui-v2-button--secondary ui-v2-button--sm" onClick={onManageStorage}>Manage storage capacity</button>
        </section>

        <section className="ui-v2-billing-usage-policy">
          <span className="ui-v2-billing-kicker">Capacity policy</span>
          <h3>What happens near the limit</h3>
          <ul>
            <li><strong>80%</strong><span>Usage notice</span></li>
            <li><strong>90%</strong><span>Capacity warning</span></li>
            <li><strong>100%</strong><span>Normal new uploads can be restricted</span></li>
          </ul>
          <p>Required compliance evidence may complete an in-progress statutory transaction even if that temporarily places the business over its allowance. Existing records are never silently deleted.</p>
        </section>
      </aside>
    </div>

    <section className="ui-v2-billing-foundation-message ui-v2-billing-usage-note"><Database size={16} /><div><strong>Storage is pooled across the business.</strong><p>Payroll may use more storage than Inventory, or Documents more than Accounting. Only the combined business usage is compared with the total storage entitlement.</p></div></section>
  </div>;
}

function billingRecordTone(status: BillingRecordStatus): "success" | "warning" | "danger" | "info" | "neutral" {
  if (status === "Paid") return "success";
  if (status === "Pending") return "warning";
  if (status === "Failed") return "danger";
  if (status === "Credited" || status === "Refunded") return "info";
  return "neutral";
}

function downloadBillingRecord(record: BillingRecord) {
  const body = [
    "Billing record",
    `Reference,${record.invoice}`,
    `Type,${record.type}`,
    `Date,${record.date}`,
    `Period,${record.period}`,
    `Plan,${record.plan}`,
    `Products,${record.products}`,
    `Subtotal,SAR ${formatSar(record.subtotal)}`,
    `VAT,SAR ${formatSar(record.vat)}`,
    `Total,SAR ${formatSar(record.total)}`,
    `Status,${record.status}`,
    `Payment reference,${record.paymentReference ?? "—"}`,
  ].join("\n");
  const url = URL.createObjectURL(new Blob([body], { type: "text/csv;charset=utf-8" }));
  const link = document.createElement("a");
  link.href = url;
  link.download = `${record.invoice}.csv`;
  link.click();
  URL.revokeObjectURL(url);
}

function BillingHistoryFoundation() {
  const [statusFilter, setStatusFilter] = useState<"All" | BillingRecordStatus>("All");
  const [query, setQuery] = useState("");
  const [selectedRecord, setSelectedRecord] = useState<BillingRecord | null>(null);
  const [emailedReference, setEmailedReference] = useState<string | null>(null);

  const visibleRows = historyRows.filter((row) => {
    const statusMatch = statusFilter === "All" || row.status === statusFilter;
    const normalizedQuery = query.trim().toLowerCase();
    const queryMatch = !normalizedQuery || [row.invoice, row.type, row.period, row.plan, row.products, row.status].join(" ").toLowerCase().includes(normalizedQuery);
    return statusMatch && queryMatch;
  });
  const paidTotal = historyRows.filter((row) => row.status === "Paid").reduce((sum, row) => sum + row.total, 0);
  const creditsTotal = Math.abs(historyRows.filter((row) => row.status === "Credited" || row.status === "Refunded").reduce((sum, row) => sum + row.total, 0));

  const exportLedger = () => {
    const header = "Reference,Type,Date,Period,Plan,Products,Subtotal,VAT,Total,Status\n";
    const rows = visibleRows.map((row) => [row.invoice, row.type, row.date, row.period, row.plan, row.products, row.subtotal.toFixed(2), row.vat.toFixed(2), row.total.toFixed(2), row.status].map((value) => `"${String(value).replaceAll('"', '""')}"`).join(",")).join("\n");
    const url = URL.createObjectURL(new Blob([header + rows], { type: "text/csv;charset=utf-8" }));
    const link = document.createElement("a");
    link.href = url;
    link.download = "billing-history.csv";
    link.click();
    URL.revokeObjectURL(url);
  };

  return <div className="ui-v2-billing-tab-stack ui-v2-billing-admin-history">
    <section className="ui-v2-billing-tab-intro ui-v2-billing-admin-intro">
      <div><span className="ui-v2-billing-kicker">Account records</span><h2>Billing history</h2><p>Review tax invoices, credits, refunds and payment references for the account subscription.</p></div>
      <button type="button" className="ui-v2-button ui-v2-button--secondary ui-v2-button--sm" onClick={exportLedger}><Download size={13} /> Export register</button>
    </section>

    <section className="ui-v2-billing-admin-metrics" aria-label="Billing record summary">
      <article><span>Paid in shown period</span><strong>SAR {formatSar(paidTotal)}</strong><small>{historyRows.filter((row) => row.status === "Paid").length} settled invoices</small></article>
      <article><span>Credits & refunds</span><strong>SAR {formatSar(creditsTotal)}</strong><small>Retained as separate billing evidence</small></article>
      <article><span>Next renewal</span><strong>14 Sep 2026</strong><small>Business · monthly billing</small></article>
      <article><span>Billing contact</span><strong>billing@a2tdev.com</strong><small>Invoice delivery destination</small></article>
    </section>

    <section className="ui-v2-billing-admin-register">
      <div className="ui-v2-billing-admin-toolbar">
        <label className="ui-v2-billing-admin-search"><span className="ui-v2-sr-only">Search billing records</span><input className="ui-v2-input" value={query} onChange={(event) => setQuery(event.target.value)} placeholder="Search invoice, period or product" /></label>
        <label className="ui-v2-billing-admin-filter"><span>Status</span><select className="ui-v2-select" value={statusFilter} onChange={(event) => setStatusFilter(event.target.value as "All" | BillingRecordStatus)}><option>All</option><option>Paid</option><option>Pending</option><option>Credited</option><option>Refunded</option><option>Failed</option></select></label>
        <span className="ui-v2-billing-admin-result-count">{visibleRows.length} record{visibleRows.length === 1 ? "" : "s"}</span>
      </div>

      <div className="ui-v2-billing-history-wrap ui-v2-billing-admin-history-wrap">
        <table className="ui-v2-billing-history-table ui-v2-billing-admin-history-table">
          <thead><tr><th>Reference</th><th>Date / period</th><th>Subscription</th><th>Subtotal</th><th>VAT</th><th>Total</th><th>Status</th><th aria-label="Actions" /></tr></thead>
          <tbody>{visibleRows.map((row) => <tr key={row.invoice}>
            <td><div className="ui-v2-billing-admin-reference"><strong>{row.invoice}</strong><small>{row.type}</small></div></td>
            <td><div className="ui-v2-billing-admin-cell-stack"><strong>{row.date}</strong><small>{row.period}</small></div></td>
            <td><div className="ui-v2-billing-admin-cell-stack"><strong>{row.plan}</strong><small>{row.products}</small></div></td>
            <td className="ui-v2-billing-number">SAR {formatSar(row.subtotal)}</td>
            <td className="ui-v2-billing-number">SAR {formatSar(row.vat)}</td>
            <td className="ui-v2-billing-number"><strong>SAR {formatSar(row.total)}</strong></td>
            <td><PrototypeStatus tone={billingRecordTone(row.status)}>{row.status}</PrototypeStatus></td>
            <td><div className="ui-v2-billing-admin-actions"><button type="button" className="ui-v2-button ui-v2-button--quiet ui-v2-button--sm" onClick={() => setSelectedRecord(row)} aria-label={`View ${row.invoice}`}><Eye size={13} /> View</button><button type="button" className="ui-v2-button ui-v2-button--quiet ui-v2-button--sm" onClick={() => downloadBillingRecord(row)} aria-label={`Download ${row.invoice}`}><Download size={13} /></button></div></td>
          </tr>)}</tbody>
        </table>
        {visibleRows.length === 0 ? <div className="ui-v2-billing-admin-empty"><ReceiptText size={18} /><strong>No billing records match these filters.</strong><span>Clear the search or choose another status.</span></div> : null}
      </div>
    </section>

    {selectedRecord ? <section className="ui-v2-billing-record-inspector" aria-live="polite">
      <div className="ui-v2-billing-record-inspector__head">
        <div><span className="ui-v2-billing-kicker">Billing record</span><div className="ui-v2-billing-title-row"><h3>{selectedRecord.invoice}</h3><PrototypeStatus tone={billingRecordTone(selectedRecord.status)}>{selectedRecord.status}</PrototypeStatus></div><p>{selectedRecord.type} · {selectedRecord.period}</p></div>
        <div className="ui-v2-billing-record-inspector__actions"><button type="button" className="ui-v2-button ui-v2-button--secondary ui-v2-button--sm" onClick={() => { setEmailedReference(selectedRecord.invoice); window.setTimeout(() => setEmailedReference(null), 2400); }}><Mail size={13} /> {emailedReference === selectedRecord.invoice ? "Sent" : "Email copy"}</button><button type="button" className="ui-v2-button ui-v2-button--secondary ui-v2-button--sm" onClick={() => downloadBillingRecord(selectedRecord)}><Download size={13} /> Download</button><button type="button" className="ui-v2-button ui-v2-button--quiet ui-v2-button--sm" onClick={() => setSelectedRecord(null)}>Close</button></div>
      </div>
      <dl className="ui-v2-billing-record-inspector__facts">
        <div><dt>Plan</dt><dd>{selectedRecord.plan}</dd></div>
        <div><dt>Products</dt><dd>{selectedRecord.products}</dd></div>
        <div><dt>Subtotal</dt><dd>SAR {formatSar(selectedRecord.subtotal)}</dd></div>
        <div><dt>VAT</dt><dd>SAR {formatSar(selectedRecord.vat)}</dd></div>
        <div data-total="true"><dt>Total</dt><dd>SAR {formatSar(selectedRecord.total)}</dd></div>
        <div><dt>Payment reference</dt><dd>{selectedRecord.paymentReference ?? "Not applicable"}</dd></div>
      </dl>
      <div className="ui-v2-billing-record-inspector__note"><FileCheck2 size={15} /><p>Billing records are immutable account evidence. Corrections are represented by a separate credit/refund record rather than editing the original invoice.</p></div>
    </section> : null}
  </div>;
}

type BillingAdminProfile = {
  legalName: string;
  vatNumber: string;
  billingEmail: string;
  address: string;
  city: string;
  country: string;
};

function PaymentFoundation({ subscriptionState }: { subscriptionState: SubscriptionLifecycleState }) {
  const [profile, setProfile] = useState<BillingAdminProfile>({ legalName: "A2TDEV", vatNumber: "310123456700003", billingEmail: "billing@a2tdev.com", address: "Riyadh business address", city: "Riyadh", country: "Saudi Arabia" });
  const [draft, setDraft] = useState(profile);
  const [editingProfile, setEditingProfile] = useState(false);
  const [profileSaved, setProfileSaved] = useState(false);
  const [paymentUpdateOpen, setPaymentUpdateOpen] = useState(false);
  const [providerHandoffPending, setProviderHandoffPending] = useState(false);
  const lifecycleMeta = subscriptionLifecycleMeta[subscriptionState];

  const updateDraft = (key: keyof BillingAdminProfile, value: string) => setDraft((current) => ({ ...current, [key]: value }));
  const saveProfile = () => {
    setProfile(draft);
    setEditingProfile(false);
    setProfileSaved(true);
    window.setTimeout(() => setProfileSaved(false), 2400);
  };
  const cancelProfile = () => { setDraft(profile); setEditingProfile(false); };

  return <div className="ui-v2-billing-tab-stack ui-v2-billing-payment-admin">
    <section className="ui-v2-billing-tab-intro ui-v2-billing-admin-intro">
      <div><span className="ui-v2-billing-kicker">Billing profile</span><h2>Payment & billing</h2><p>Manage renewal payment, legal billing identity, VAT information and invoice delivery without exposing card credentials to application users.</p></div>
      {profileSaved ? <PrototypeStatus tone="success">Billing details saved</PrototypeStatus> : <PrototypeStatus tone={lifecycleMeta.tone}>{subscriptionState === "active" ? "In good standing" : lifecycleMeta.label}</PrototypeStatus>}
    </section>

    {subscriptionState !== "active" ? <section className="ui-v2-billing-payment-account-state" data-state={subscriptionState} role={subscriptionState === "past-due" || subscriptionState === "restricted" ? "alert" : "status"}>
      <span aria-hidden="true">{subscriptionState === "payment-pending" ? <Clock3 size={16} /> : subscriptionState === "past-due" || subscriptionState === "restricted" ? <AlertTriangle size={16} /> : <ShieldCheck size={16} />}</span>
      <div><strong>{lifecycleMeta.title}</strong><p>{lifecycleMeta.copy}</p></div>
    </section> : null}

    <section className="ui-v2-billing-payment-admin-summary" aria-label="Payment and renewal summary">
      <article><span className="ui-v2-billing-icon"><CreditCard size={16} /></span><div><span>Default payment method</span><strong>Visa ···· 4821</strong><small>Expires 08/29 · provider-managed</small></div><button type="button" className="ui-v2-button ui-v2-button--secondary ui-v2-button--sm" onClick={() => { setPaymentUpdateOpen((value) => !value); setProviderHandoffPending(false); }}>Update</button></article>
      <article><span className="ui-v2-billing-icon"><CalendarDays size={16} /></span><div><span>Next renewal</span><strong>14 Sep 2026</strong><small>Business · monthly</small></div><div className="ui-v2-billing-payment-admin-summary__amount"><span>Expected charge</span><strong>SAR 1,005.00</strong></div></article>
      <article><span className="ui-v2-billing-icon"><ReceiptText size={16} /></span><div><span>Invoice delivery</span><strong>{profile.billingEmail}</strong><small>Tax invoices and account billing notices</small></div></article>
    </section>

    {paymentUpdateOpen ? <section className="ui-v2-billing-payment-method-panel" aria-live="polite">
      <div className="ui-v2-billing-payment-method-panel__copy"><span className="ui-v2-billing-kicker">Secure payment method</span><h3>{providerHandoffPending ? "Awaiting provider confirmation" : "Replace payment method"}</h3><p>{providerHandoffPending ? "The existing card remains the default until the billing provider confirms the replacement method. You can safely leave this page while confirmation is pending." : "Card details are collected and tokenized by the configured payment provider. This application stores only non-sensitive method metadata such as brand, last four digits and expiry."}</p></div>
      <div className="ui-v2-billing-payment-method-panel__actions">{providerHandoffPending ? <><PrototypeStatus tone="warning">Pending</PrototypeStatus><button type="button" className="ui-v2-button ui-v2-button--quiet ui-v2-button--sm" onClick={() => { setProviderHandoffPending(false); setPaymentUpdateOpen(false); }}>Close</button></> : <><button type="button" className="ui-v2-button ui-v2-button--quiet ui-v2-button--sm" onClick={() => setPaymentUpdateOpen(false)}>Cancel</button><button type="button" className="ui-v2-button ui-v2-button--primary ui-v2-button--sm" onClick={() => setProviderHandoffPending(true)}><LockKeyhole size={13} /> Continue securely</button></>}</div>
    </section> : null}

    <div className="ui-v2-billing-payment-admin-layout">
      <section className="ui-v2-billing-billing-identity">
        <div className="ui-v2-billing-billing-identity__head"><div><span className="ui-v2-billing-kicker">Legal billing identity</span><h3>Billing details</h3><p>Used for account invoices and tax records. This does not change the business profile or user permissions.</p></div>{!editingProfile ? <button type="button" className="ui-v2-button ui-v2-button--secondary ui-v2-button--sm" onClick={() => setEditingProfile(true)}><Pencil size={13} /> Edit details</button> : null}</div>
        {editingProfile ? <div className="ui-v2-billing-billing-form">
          <label className="ui-v2-field"><span className="ui-v2-field__label">Legal business name</span><input className="ui-v2-input" value={draft.legalName} onChange={(event) => updateDraft("legalName", event.target.value)} /></label>
          <label className="ui-v2-field"><span className="ui-v2-field__label">VAT number</span><input className="ui-v2-input" value={draft.vatNumber} onChange={(event) => updateDraft("vatNumber", event.target.value)} inputMode="numeric" /></label>
          <label className="ui-v2-field"><span className="ui-v2-field__label">Billing email</span><input type="email" className="ui-v2-input" value={draft.billingEmail} onChange={(event) => updateDraft("billingEmail", event.target.value)} /></label>
          <label className="ui-v2-field"><span className="ui-v2-field__label">Country</span><input className="ui-v2-input" value={draft.country} onChange={(event) => updateDraft("country", event.target.value)} /></label>
          <label className="ui-v2-field ui-v2-billing-billing-form__wide"><span className="ui-v2-field__label">Billing address</span><input className="ui-v2-input" value={draft.address} onChange={(event) => updateDraft("address", event.target.value)} /></label>
          <label className="ui-v2-field"><span className="ui-v2-field__label">City</span><input className="ui-v2-input" value={draft.city} onChange={(event) => updateDraft("city", event.target.value)} /></label>
          <div className="ui-v2-billing-billing-form__actions"><button type="button" className="ui-v2-button ui-v2-button--quiet ui-v2-button--sm" onClick={cancelProfile}>Cancel</button><button type="button" className="ui-v2-button ui-v2-button--primary ui-v2-button--sm" onClick={saveProfile} disabled={!draft.legalName.trim() || !draft.billingEmail.trim() || !draft.address.trim()}>Save billing details</button></div>
        </div> : <dl className="ui-v2-billing-billing-identity__facts">
          <div><dt>Legal name</dt><dd>{profile.legalName}</dd></div>
          <div><dt>VAT number</dt><dd>{profile.vatNumber || "Not provided"}</dd></div>
          <div><dt>Billing email</dt><dd>{profile.billingEmail}</dd></div>
          <div><dt>Country</dt><dd>{profile.country}</dd></div>
          <div data-wide="true"><dt>Billing address</dt><dd>{profile.address}, {profile.city}</dd></div>
        </dl>}
      </section>

      <aside className="ui-v2-billing-payment-policy">
        <span className="ui-v2-billing-kicker">Account billing controls</span>
        <h3>Renewal & evidence</h3>
        <div className="ui-v2-billing-payment-policy__rows">
          <div><span>Automatic renewal</span><strong>Enabled</strong></div>
          <div><span>Billing cadence</span><strong>Monthly</strong></div>
          <div><span>Invoice currency</span><strong>SAR</strong></div>
          <div><span>VAT presentation</span><strong>15%</strong></div>
        </div>
        <div className="ui-v2-billing-payment-policy__note"><Banknote size={15} /><p>Refunds, credits and payment retries create separate billing records. Paid invoices are not edited after issuance.</p></div>
      </aside>
    </div>

    <section className="ui-v2-billing-foundation-message"><ShieldCheck size={16} /><div><strong>Billing and payment truth remains server-authoritative.</strong><p>The frontend never stores raw card details, marks a provider payment as successful on its own, or edits issued tax invoices. Payment-provider tokens, invoice issuance, VAT totals, credits, refunds and renewal execution belong to the billing backend.</p></div></section>
  </div>;
}
