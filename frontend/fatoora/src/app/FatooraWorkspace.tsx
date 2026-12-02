import { lazy, useEffect, useMemo, useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { NavLink, useLocation, useNavigate } from "react-router-dom";
import { BUSINESS_CHANGE_EVENT, getCurrentBusinessId, setCurrentBusinessId } from "../api/client";
import { installFatoora, useFatooraInstallAvailable } from "../lib/pwa";
import { logoutApi } from "../features/auth/api";
import { clearTokens } from "../features/auth/store";
import { redirectToLocalLogout } from "../features/auth/localAuthNavigation";
import { useBillingAccess } from "../features/billing/hooks";
import { useBusinessAccounts, useCreateBusinessAccount, useUpdateBusinessAccount } from "../features/documents/hooks";
import { forgetGeneralDocumentDraftPointer, generalBuilderToDefinitionCode, generalDefinitionToBuilderId, rememberGeneralDocumentDraftPointer } from "../features/documents/server";
import { BackendRuntimeProvider } from "./backend/runtime";
import { BUSINESS_SCOPED_QUERY_ROOTS, resolveFatooraAccess, toBusinessSummary } from "./workspaceScope";
import { buildFatooraPath, parseFatooraRoute, type BusinessSection, type FatooraRoute } from "./routes";
import { Phase2ProductionError, Phase2ProductionLoading, Phase2ProductionPending } from "../features/zatca/Phase2ProductionBoundary";
import BusinessForm from "../workspace/pages/BusinessFormPrototype";
import Businesses from "../workspace/pages/BusinessesPrototype";
import InvoiceRegister from "../workspace/pages/DocumentsRegisterPrototype";
import InvoiceLifecycle from "../workspace/pages/DocumentLifecyclePrototype";
import NewInvoice from "../workspace/pages/NewDocumentPrototype";
import Parties from "../workspace/pages/Parties";
import PartyForm from "../workspace/pages/PartyForm";
import Numbering from "../workspace/pages/NumberingPrototype";
import TaxInvoiceBuilder from "../workspace/pages/builders/TaxInvoiceBuilderPrototype";
import AdjustmentBuilder from "../workspace/pages/builders/AdjustmentBuilderPrototype";
import "../styles/v2/index.css";
import "../styles/fatoora-workspace.css";

const BusinessSettings = lazy(() => import("../features/business-admin/components/BusinessSettings"));
const Phase2Workspace = lazy(() => import("../features/zatca/Phase2Workspace"));
const Billing = lazy(() => import("../workspace/pages/BillingPrototype"));

const phase2Links = [
  ["/zatca", "Overview"],
  ["/zatca/e-invoicing", "Invoices"],
  ["/zatca/action-center", "Action center"],
  ["/zatca/submission-operations", "Submissions"],
  ["/zatca/setup", "Setup"],
  ["/zatca/invoicing-units", "Invoicing units"],
  ["/zatca/branches", "Branches"],
  ["/zatca/simulation", "Simulation"],
  ["/zatca/production-controls", "Production controls"],
  ["/zatca/integrations", "Integrations"],
  ["/zatca/compliance-reports", "Compliance"],
  ["/zatca/audit", "Audit"],
] as const;

const phase1Links = [
  ["/phase-1/register", "Invoices"],
  ["/phase-1/numbering", "Numbering"],
  ["/phase-1/parties", "Customers and suppliers"],
] as const;

const businessSettingsLinks: ReadonlyArray<readonly [BusinessSection, string]> = [
  ["profile", "Business profile"],
  ["letterheads", "Letterheads"],
  ["users", "Users"],
  ["roles", "Roles and permissions"],
  ["audit", "Audit trail"],
];

const invoiceCodes = new Set(["vat_invoice", "credit_note", "debit_note"]);

export default function FatooraWorkspace() {
  const installAvailable = useFatooraInstallAvailable();
  const location = useLocation();
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const route = parseFatooraRoute(location.pathname);
  const { activeNav, documentEnvironment } = route;
  const phase2 = documentEnvironment === "zatca";
  const accounts = useBusinessAccounts();
  const createBusiness = useCreateBusinessAccount();
  const updateBusiness = useUpdateBusinessAccount();
  const [selection, setSelection] = useState(getCurrentBusinessId);
  const portfolio = useMemo(() => accounts.data ?? [], [accounts.data]);
  const activeBusinesses = useMemo(() => portfolio.filter((entry) => entry.is_active !== false), [portfolio]);
  const business = activeBusinesses.find((entry) => entry.id === selection) ?? null;
  const editedBusiness = portfolio.find((entry) => entry.id === route.activeBusinessId);
  const billing = useBillingAccess(business?.id, Boolean(business));
  const access = resolveFatooraAccess(phase2 ? "zatca" : "documents", billing.productStates);
  const readOnly = access === "read_only";

  useEffect(() => {
    function syncBusiness() {
      setSelection(getCurrentBusinessId());
    }
    window.addEventListener(BUSINESS_CHANGE_EVENT, syncBusiness);
    window.addEventListener("storage", syncBusiness);
    return () => {
      window.removeEventListener(BUSINESS_CHANGE_EVENT, syncBusiness);
      window.removeEventListener("storage", syncBusiness);
    };
  }, []);

  useEffect(() => {
    if (accounts.isSuccess && getCurrentBusinessId() === selection && !business && activeBusinesses.length === 1) {
      setCurrentBusinessId(activeBusinesses[0].id);
    }
    if (accounts.isSuccess && !business && selection && activeBusinesses.length !== 1) {
      setCurrentBusinessId(null);
    }
  }, [accounts.isSuccess, activeBusinesses, business, selection]);

  useEffect(() => {
    if (/^\/documents(?:\/|$)/.test(location.pathname)) {
      navigate(location.pathname.replace(/^\/documents/, "/phase-1") + location.search + location.hash, { replace: true });
    }
  }, [location.hash, location.pathname, location.search, navigate]);

  function selectBusiness(id: string) {
    if (id !== getCurrentBusinessId()) {
      setCurrentBusinessId(id);
      void queryClient.invalidateQueries({ predicate: ({ queryKey }) => BUSINESS_SCOPED_QUERY_ROOTS.has(String(queryKey[0])) });
    }
  }

  function open(patch: Partial<FatooraRoute>) {
    navigate(buildFatooraPath({ ...route, ...patch }));
  }

  function openInvoice(id: string) {
    navigate(encodeInvoicePath(id));
  }

  function editInvoice(definitionCode: string, id: string) {
    if (!business || readOnly || !invoiceCodes.has(definitionCode)) {
      openInvoice(id);
      return;
    }
    rememberGeneralDocumentDraftPointer(business.id, definitionCode, id);
    navigate("/phase-1/builder/" + generalDefinitionToBuilderId(definitionCode));
  }

  async function signOut() {
    try {
      await logoutApi().catch(() => undefined);
    } finally {
      clearTokens();
      setCurrentBusinessId(null);
      queryClient.clear();
      redirectToLocalLogout();
    }
  }

  function renderPage() {
    if (accounts.isPending) return <Phase2ProductionLoading />;
    if (accounts.isError) return <Phase2ProductionError message="We couldn’t load your businesses." onRetry={() => { void accounts.refetch(); }} />;
    if (activeNav === "billing") return <Billing onOpenProductSetup={(id) => navigate(id === "zatca" ? "/zatca/setup" : "/phase-1")} />;
    if (activeNav === "company-admin" && editedBusiness?.can_manage) {
      if (editedBusiness.id !== business?.id) return <Phase2ProductionError message="Select this business to open its settings." retryLabel="Select business" onRetry={() => selectBusiness(editedBusiness.id)} />;
      return <BusinessSettings business={editedBusiness} section={route.businessAdministrationSection ?? "profile"} />;
    }
    if (activeNav === "business-form") {
      const editing = route.businessFormMode === "edit";
      if (editing && !editedBusiness?.can_manage) return <Phase2ProductionPending title="Business settings require management access" />;
      return <BusinessForm key={editing ? editedBusiness?.id : "new"} business={editing && editedBusiness ? toBusinessSummary(editedBusiness) : undefined}
        mode={editing ? "edit" : "create"} onBack={() => navigate("/businesses")} submitting={createBusiness.isPending || updateBusiness.isPending}
        mutationError={createBusiness.error ?? updateBusiness.error} onSubmit={(payload) => {
          if (editing && editedBusiness) updateBusiness.mutate({ id: editedBusiness.id, payload }, { onSuccess: () => navigate("/businesses") });
          else createBusiness.mutate(payload, { onSuccess: (created) => { selectBusiness(created.id); navigate("/businesses"); } });
        }} />;
    }
    if (!business || activeNav === "businesses") {
      return <Businesses activeBusinessId={business?.id ?? ""} businesses={portfolio.map(toBusinessSummary)}
        onBack={() => navigate("/phase-1")} onNewBusiness={() => navigate("/businesses/new")}
        onEditBusiness={() => navigate("/businesses/" + encodeURIComponent(business?.id ?? "") + "/edit")} onSwitchBusiness={(id) => { selectBusiness(id); navigate("/phase-1"); }}
        onSetBusinessActive={(id, active) => updateBusiness.mutate({ id, payload: { is_active: active } })}
        mutatingBusinessId={updateBusiness.isPending ? updateBusiness.variables?.id : undefined} mutationError={updateBusiness.error} />;
    }
    if (billing.isLoading) return <Phase2ProductionLoading />;
    if (billing.error) return <Phase2ProductionError message="We couldn’t check access for this business." />;
    if (access === "none") {
      return <Phase2ProductionError message="This business does not have access to this invoicing phase." retryLabel="Manage access" onRetry={() => navigate("/billing")} />;
    }
    if (phase2) {
      return <Phase2Workspace key={business.id} business={business} route={route} readOnly={readOnly}
        open={(patch) => open({ selectedPhase2DeviceId: undefined, selectedPhase2BranchId: undefined, ...patch })}
        onOpenBusiness={() => navigate("/businesses/" + encodeURIComponent(business?.id ?? "") + "/edit")} />;
    }

    const backToInvoices = () => navigate("/phase-1/register");
    if (activeNav === "numbering" && !readOnly) return <Numbering />;
    if (activeNav === "parties") return <Parties readOnly={readOnly}
      onNewParty={() => navigate("/phase-1/parties/new")}
      onOpenParty={(id) => navigate("/phase-1/parties/" + encodeURIComponent(id) + "/edit")} />;
    if (activeNav === "party-form" && !readOnly) return <PartyForm
      mode={route.partyFormMode ?? "create"} partyId={route.selectedPartyId}
      onBack={() => navigate("/phase-1/parties")}
      onServerSaved={() => navigate("/phase-1/parties")} />;
    if (activeNav === "document-detail" && route.selectedGeneralDocumentId) {
      return <InvoiceLifecycle key={route.selectedGeneralDocumentId} documentId={route.selectedGeneralDocumentId} readOnly={readOnly}
        onBack={backToInvoices} onEdit={editInvoice} onOpenDocument={openInvoice} onOpenRelatedDraft={editInvoice} />;
    }
    if (activeNav === "new-document" && !readOnly) {
      return <NewInvoice environment="general" onBack={backToInvoices} onSelectDocument={(id) => {
        const code = generalBuilderToDefinitionCode(id);
        if (!invoiceCodes.has(code)) return;
        forgetGeneralDocumentDraftPointer(business.id, code);
        navigate("/phase-1/builder/" + id);
      }} />;
    }
    if (activeNav === "builder" && !readOnly) {
      if (route.builderTypeId === "credit-note" || route.builderTypeId === "debit-note") {
        return <AdjustmentBuilder key={route.builderTypeId} variant={route.builderTypeId} environment="general" onBack={backToInvoices} onIssued={openInvoice} />;
      }
      if (route.builderTypeId === "vat-invoice") return <TaxInvoiceBuilder variant="vat-invoice" onBack={backToInvoices} onIssued={openInvoice} />;
    }
    return <InvoiceRegister businessName={business.name} businessId={business.id} onManageSeller={business.can_manage ? () => navigate("/businesses/" + encodeURIComponent(business.id) + "/administration/profile") : undefined} onOpenDocument={(id, code) => editInvoice(code, id)} onViewDocument={openInvoice} />;
  }

  return <BackendRuntimeProvider mode="server" businessId={business?.id ?? null}>
    <div className="ui-v2-root fatoora-workspace">
      <header className="fatoora-header">
        <NavLink to="/phase-1" className="fatoora-brand">CS Fatoora</NavLink>
        <nav aria-label="Workspace">
          <NavLink to="/phase-1">Phase 1</NavLink>
          <NavLink to="/zatca">Phase 2</NavLink>
          <NavLink to="/businesses">Businesses</NavLink>
          <NavLink to="/billing">Billing</NavLink>
          <NavLink to="/account/security">Account security</NavLink>
        </nav>
        {installAvailable && <button type="button" onClick={() => { void installFatoora(); }}>Install CS Fatoora</button>}
        <button type="button" onClick={() => { void signOut(); }}>Sign out</button>
      </header>
      <div className="fatoora-layout">
        <aside className="fatoora-sidebar">
          {activeBusinesses.length > 0 && <label>Business
            <select value={business?.id ?? ""} onChange={(event) => { selectBusiness(event.target.value); navigate(phase2 ? "/zatca" : "/phase-1"); }}>
              {!business && <option value="">Select a business</option>}
              {activeBusinesses.map((entry) => <option key={entry.id} value={entry.id}>{entry.name}</option>)}
            </select>
          </label>}
          {business?.can_manage && activeNav === "company-admin" && <nav aria-label="Business settings">
            {businessSettingsLinks.map(([section, label]) => <NavLink key={section} to={"/businesses/" + business.id + "/administration/" + section}>{label}</NavLink>)}
          </nav>}
          {business?.can_manage && activeNav !== "company-admin" && <p>
            <NavLink to={"/businesses/" + business.id + "/administration/profile"}>Business settings</NavLink>
          </p>}
          <nav aria-label={phase2 ? "Phase 2" : "Phase 1"}>
            {(phase2 ? phase2Links : phase1Links).map(([href, label]) => <NavLink key={href} to={href} end={href === "/zatca"}>{label}</NavLink>)}
            {!phase2 && access === "active" && <NavLink to="/phase-1/new">New invoice or note</NavLink>}
          </nav>
        </aside>
        <main className="fatoora-content" key={business?.id ?? "portfolio"}>{renderPage()}</main>
      </div>
    </div>
  </BackendRuntimeProvider>;
}

function encodeInvoicePath(id: string) {
  return "/phase-1/register/" + encodeURIComponent(id);
}
