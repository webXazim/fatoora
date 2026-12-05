import { useMemo, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { apiClient } from "../../api/client";
import type { BusinessAccount } from "../documents/types";
import { useProfile } from "../auth/hooks";
import type { FatooraRoute } from "../../app/routes";
import { phase2BranchAllowed, phase2EgsAllowed } from "../../workspace/features/phase2/phase2Access";
import { createPhase2ProductionControlsState } from "../../workspace/features/phase2/phase2ProductionControls";
import Phase2EInvoicingPrototype from "../../workspace/features/phase2/pages/Phase2EInvoicingPrototype";
import Phase2ComplianceReportsPrototype from "../../workspace/features/phase2/pages/Phase2ComplianceReportsPrototype";
import Phase2AuditTrailPrototype from "../../workspace/features/phase2/pages/Phase2AuditTrailPrototype";
import Phase2IntegrationsPrototype from "../../workspace/features/phase2/pages/Phase2IntegrationsPrototype";
import ZatcaPrototype from "../../workspace/pages/ZatcaPrototype";
import { Phase2ProductionError, Phase2ProductionLoading, Phase2ProductionPending } from "./Phase2ProductionBoundary";
import Phase2ProductionDocumentDetail from "./Phase2ProductionDocumentDetail";
import Phase2ProductionActionCenter from "./Phase2ProductionActionCenter";
import Phase2ProductionSubmissionOperations from "./Phase2ProductionSubmissionOperations";
import Phase2ProductionSubmissionAttempt from "./Phase2ProductionSubmissionAttempt";
import Phase2ProductionSetup from "./Phase2ProductionSetup";
import Phase2OnboardingEntry from "./Phase2OnboardingEntry";
import { phase2OnboardingProgress } from "./onboardingProgress";
import Phase2Simulation from "./Phase2Simulation";
import Phase2ProductionIssuingUnits from "./Phase2ProductionIssuingUnits";
import Phase2ProductionBranches from "./Phase2ProductionBranches";
import Phase2ProductionControls from "./Phase2ProductionControls";
import Phase2ProductionNewDocument from "./Phase2ProductionNewDocument";
import Phase2ProductionTaxInvoiceBuilder from "./Phase2ProductionTaxInvoiceBuilder";
import { mapServerPhase2Access, usePhase2ExternalIntegrationsAuthority, usePhase2IssuingBranchesAuthority, usePhase2ProductionAdministration, usePhase2ProductionDocumentDetail, usePhase2ProductionIssuingStructure, usePhase2ProductionOperations, usePhase2ProductionReadModel, usePhase2ProductionSetup, usePhase2ProductionSubmissionAttempt } from "./server";


const technicalPermissions = new Set([
  "zatca.submissions.view", "zatca.technical.view", "zatca.sdk.view",
  "zatca.transport.view", "zatca.readiness.advanced",
]);

type ModuleAccess = {
  role_id: string;
  permissions: string[];
  scopes: Array<{ scope_kind: "company" | "branch" | "egs-unit"; scope_target_id: string; scope_label: string }>;
};

type Props = {
  business: BusinessAccount;
  route: FatooraRoute;
  readOnly: boolean;
  open: (patch: Partial<FatooraRoute>) => void;
  onOpenBusiness: () => void;
};

export default function Phase2Workspace({ business: activeBusinessAccount, route, readOnly, open, onOpenBusiness: openPhase2BusinessProfile }: Props) {
  const profileQuery = useProfile();
  const activeBusinessId = activeBusinessAccount.id;
  const { activeNav, builderTypeId = "zatca-b2b", phase2DraftEnvironment = "production",
    phase2BuilderExistingInvoiceId = "", phase2BuilderProfileId = "", selectedPhase2InvoiceId = "",
    selectedPhase2SubmissionEventId = "", selectedPhase2DeviceId = "", selectedPhase2BranchId = "" } = route;
  const [selectedPhase2SetupProfileId, setSelectedPhase2SetupProfileId] = useState("");
  const moduleAccess = useQuery({
    queryKey: ["module-access", activeBusinessId, "zatca"],
    queryFn: async ({ signal }) => (await apiClient.get<ModuleAccess>("business-admin/current-access/", {
      params: { module: "zatca" },
      headers: { "X-Business-ID": activeBusinessId },
      signal,
    })).data,
  });
  const zatcaWorkspaceAccess = useMemo(() => {
    const access = mapServerPhase2Access(profileQuery.data);
    const grants = moduleAccess.data;
    const scopes = (grants?.scopes ?? []).map((scope) => ({
      id: scope.scope_kind + ":" + scope.scope_target_id,
      scopeKind: scope.scope_kind,
      scopeTargetId: scope.scope_target_id,
      scopeLabel: scope.scope_label,
    }));
    const authorizedPermissions = new Set(grants?.permissions ?? []);
    if (grants && access.zatcaRoleId === "technical_admin") {
      for (const permission of access.zatcaPermissions) {
        if (technicalPermissions.has(permission)) authorizedPermissions.add(permission);
      }
    }
    const permissions = [...authorizedPermissions].filter((permission) => {
      if (!readOnly) return true;
      return permission.endsWith(".view") || permission.endsWith(".export");
    });
    return {
      ...access,
      zatcaRoleId: grants?.role_id,
      zatcaReadOnly: readOnly || !permissions.includes("zatca.document.prepare"),
      zatcaPermissions: permissions,
      zatcaScopes: scopes,
      zatcaScopeLabel: scopes.map((scope) => scope.scopeLabel).join(", "),
      canUseZatca: access.canUseZatca && permissions.includes("zatca.view"),
    };
  }, [moduleAccess.data, profileQuery.data, readOnly]);
  const zatcaWorkspaceRole = zatcaWorkspaceAccess.zatcaRole;
  const phase2ProductionControls = createPhase2ProductionControlsState();
  const productionZatcaReadAllowed = zatcaWorkspaceAccess.canUseZatca;
  const phase2ProductionRead = usePhase2ProductionReadModel({
    enabled: productionZatcaReadAllowed,
    business: activeBusinessAccount,
  });
  const phase2ProductionDetail = usePhase2ProductionDocumentDetail({
    enabled: productionZatcaReadAllowed && (activeNav === "e-invoicing-detail" || (activeNav === "builder" && Boolean(phase2BuilderExistingInvoiceId))),
    business: activeBusinessAccount,
    documentId: activeNav === "builder" && phase2BuilderExistingInvoiceId ? phase2BuilderExistingInvoiceId : selectedPhase2InvoiceId,
  });
  const phase2ProductionOperations = usePhase2ProductionOperations({
    enabled: productionZatcaReadAllowed && (activeNav === "action-center" || activeNav === "submission-operations"),
    business: activeBusinessAccount,
    profiles: phase2ProductionRead.profiles,
  });
  const phase2ProductionAttempt = usePhase2ProductionSubmissionAttempt({
    enabled: productionZatcaReadAllowed && activeNav === "submission-attempt" && profileQuery.data?.zatca_phase2_ui_policy?.can_view_submission_attempts === true,
    business: activeBusinessAccount,
    documentId: selectedPhase2InvoiceId,
    attemptId: selectedPhase2SubmissionEventId,
  });
  const phase2ProductionSetup = usePhase2ProductionSetup({
    enabled: productionZatcaReadAllowed && (["overview", "e-invoicing", "new-document", "setup", "zatca-integrations"].includes(activeNav)),
    business: activeBusinessAccount,
    profiles: phase2ProductionRead.profiles,
    selectedProfileId: selectedPhase2SetupProfileId,
  });
  const phase2ProductionIssuing = usePhase2ProductionIssuingStructure({
    enabled: productionZatcaReadAllowed && (activeNav === "device-management" || activeNav === "branch-management"),
    business: activeBusinessAccount,
    profiles: phase2ProductionRead.profiles,
  });
  const phase2ProductionAdministration = usePhase2ProductionAdministration({
    enabled: productionZatcaReadAllowed && ["production-controls", "device-management", "branch-management"].includes(activeNav),
    business: activeBusinessAccount,
    profiles: phase2ProductionRead.profiles,
    selectedProfileId: selectedPhase2SetupProfileId,
  });
  const phase2IssuingBranchesAuthority = usePhase2IssuingBranchesAuthority({
    enabled: productionZatcaReadAllowed && (["overview", "e-invoicing", "new-document", "setup", "zatca-integrations", "device-management", "branch-management", "company-administration", "zatca-simulation"].includes(activeNav)),
    business: activeBusinessAccount,
  });
  const phase2ExternalIntegrationsAuthority = usePhase2ExternalIntegrationsAuthority({
    enabled: productionZatcaReadAllowed && activeNav === "zatca-integrations" && phase2ProductionRead.profiles.some((profile) => profile.environment === "production" && Boolean(profile.production_csid_reference_masked)),
    businessId: activeBusinessId,
  });

  const testEnvironment = phase2DraftEnvironment === "sandbox" ? "sandbox" : "simulation";
  const phase2ScopedRead = phase2DraftEnvironment !== "production" && ["builder", "e-invoicing-detail", "submission-attempt"].includes(activeNav)
    ? phase2ProductionRead.testModel(testEnvironment) : phase2ProductionRead;
  const companyScope = zatcaWorkspaceAccess.zatcaScopes.some((scope) => scope.scopeKind === "company");
  const visibleDevices = phase2ScopedRead.deviceData.devices.filter((device) => phase2EgsAllowed(zatcaWorkspaceAccess, device.id, device.branchId));
  const visibleBranches = new Set(visibleDevices.map((device) => device.branchId));
  const scopedPhase2DeviceData = { ...phase2ScopedRead.deviceData, devices: visibleDevices,
    auditEvents: phase2ScopedRead.deviceData.auditEvents.filter((event) => visibleDevices.some((device) => device.id === event.deviceId)) };
  const scopedPhase2IssuingStructure = { ...phase2ScopedRead.issuingStructure,
    branches: phase2ScopedRead.issuingStructure.branches.filter((branch) => phase2BranchAllowed(zatcaWorkspaceAccess, branch.id) || visibleBranches.has(branch.id)) };
  const invoices = phase2ScopedRead.accountingData.invoices.filter((invoice) => companyScope || phase2EgsAllowed(
    zatcaWorkspaceAccess, invoice.finalizationContext?.deviceId, invoice.finalizationContext?.branchId ?? invoice.dimensions?.branchId));
  const invoiceIds = new Set(invoices.map((invoice) => invoice.id));
  const scopedPhase2AccountingData = { ...phase2ScopedRead.accountingData, invoices,
    submissionEvents: phase2ScopedRead.accountingData.submissionEvents.filter((event) => invoiceIds.has(event.invoiceId)) };
  const phase2ListNav = phase2DraftEnvironment !== "production" ? "zatca-simulation" : "e-invoicing";
  const setActiveNav = (nav: string) => open({ activeNav: nav });
  const setSelectedPhase2DeviceId = (id: string) => open({ activeNav: "device-management", selectedPhase2DeviceId: id });
  const setSelectedPhase2BranchId = (id: string) => open({ activeNav: "branch-management", selectedPhase2BranchId: id });
  const openPhase2Devices = (id?: string) => setSelectedPhase2DeviceId(id || "");
  const openPhase2Branches = (id?: string) => setSelectedPhase2BranchId(id || "");
  const openPhase2ActionCenter = () => setActiveNav("action-center");
  const openPhase2SubmissionOperations = () => setActiveNav("submission-operations");
  const openPhase2ProductionControls = () => setActiveNav("production-controls");
  const backPhase2Lifecycle = () => setActiveNav(phase2ListNav);

  function openPhase2Lifecycle(id: string) {
    const document = phase2ProductionRead.documents.find((entry) => entry.id === id);
    const environment = document?.zatca_environment;
    open({ activeNav: "e-invoicing-detail", selectedPhase2InvoiceId: id, phase2DraftEnvironment: environment === "sandbox" || environment === "simulation" ? environment : environment === "production" ? environment : phase2DraftEnvironment });
  }

  function openPhase2SubmissionAttempt(invoiceId: string, eventId?: string) {
    open({ activeNav: "submission-attempt", selectedPhase2InvoiceId: invoiceId, selectedPhase2SubmissionEventId: eventId, phase2DraftEnvironment });
  }

  function openBuilder(type: string, source = "new-document", invoiceId = "", profileId = "") {
    open({ activeNav: "builder", builderTypeId: type, phase2BuilderExistingInvoiceId: invoiceId,
      phase2BuilderProfileId: profileId, phase2DraftEnvironment: source === "zatca-simulation" ? testEnvironment : phase2DraftEnvironment });
  }
  function renderPhase2Onboarding() {
    return <Phase2OnboardingEntry business={activeBusinessAccount} selectedProfile={phase2ProductionSetup.profile} branches={phase2IssuingBranchesAuthority.branches} setup={phase2ProductionSetup.data} loading={phase2ProductionSetup.isLoading || phase2IssuingBranchesAuthority.isLoading} setupError={phase2ProductionSetup.error || phase2IssuingBranchesAuthority.error ? "We could not check your setup progress." : undefined} canManage={zatcaWorkspaceAccess.zatcaPermissions.includes("zatca.setup.manage")} onOpenBusiness={openPhase2BusinessProfile} onOpenSetup={() => setActiveNav("setup")} onOpenUnits={() => openPhase2Devices()} onOpenBranches={() => openPhase2Branches()} onOpenSimulation={() => setActiveNav("zatca-simulation")} onRefresh={() => { void Promise.all([phase2ProductionRead.refetch(), phase2IssuingBranchesAuthority.refresh(), ...(phase2ProductionSetup.enabled ? [phase2ProductionSetup.refetch()] : [])]); }} />;
  }

  if (moduleAccess.isLoading || profileQuery.isLoading || phase2ProductionRead.isLoading) return <Phase2ProductionLoading />;
  if (moduleAccess.isError) return <Phase2ProductionError message="We couldn’t load your Phase 2 permissions." onRetry={() => { void moduleAccess.refetch(); }} />;
  if (!zatcaWorkspaceAccess.canUseZatca) return <Phase2ProductionPending title="ZATCA Phase 2 access is unavailable" />;
  if (phase2ProductionRead.error) return <Phase2ProductionError message="We couldn’t load your e-invoicing workspace." onRetry={() => { void phase2ProductionRead.refetch(); }} />;
  if (activeNav === "zatca-simulation") {
    const visibleProfiles = phase2ProductionRead.profiles.filter((profile) => phase2EgsAllowed(zatcaWorkspaceAccess, profile.device_id || profile.id, profile.issuing_branch || undefined));
    const visibleProfileIds = new Set(visibleProfiles.map((profile) => profile.id));
    return <Phase2Simulation key={activeBusinessId} environment={testEnvironment} onChangeEnvironment={(environment) => open({ activeNav: "zatca-simulation", phase2DraftEnvironment: environment })} canPrepare={zatcaWorkspaceAccess.zatcaPermissions.includes("zatca.document.prepare")} onOpenProduction={() => open({ activeNav: "e-invoicing", phase2DraftEnvironment: "production" })} business={activeBusinessAccount} profiles={visibleProfiles} branches={phase2IssuingBranchesAuthority.branches.filter((branch) => phase2BranchAllowed(zatcaWorkspaceAccess, branch.id) || visibleProfiles.some((profile) => profile.issuing_branch === branch.id))} documents={phase2ProductionRead.documents.filter((document) => visibleProfileIds.has(String(document.metadata?.zatca_profile_id || document.metadata?.integration_profile_id || "")))} canManage={zatcaWorkspaceAccess.zatcaPermissions.includes("zatca.setup.manage")} onRefresh={() => { void Promise.all([phase2ProductionRead.refetch(), phase2IssuingBranchesAuthority.refresh()]); }} onOpenBusiness={openPhase2BusinessProfile} onOpenBranches={() => openPhase2Branches()} onOpenInvoice={(profile, unitId) => openBuilder(profile === "standard" ? "zatca-b2b" : "zatca-b2c", "zatca-simulation", "", unitId)} onOpenDocument={openPhase2Lifecycle} />;
  }
  const needsFirstSetup = activeBusinessAccount && !phase2OnboardingProgress({ business: activeBusinessAccount, profile: phase2ProductionSetup.profile, setup: phase2ProductionSetup.data, branches: phase2IssuingBranchesAuthority.branches }).ready && !phase2ProductionRead.documents.some((document) => document.document_mode === "zatca_phase2_production" && document.zatca_submission_reference && !document.metadata?.zatca_compliance_sample);
  if (needsFirstSetup && ["overview", "e-invoicing", "new-document"].includes(activeNav)) return renderPhase2Onboarding();
  if (activeNav === "e-invoicing") return <Phase2EInvoicingPrototype data={scopedPhase2AccountingData} onNewDocument={zatcaWorkspaceAccess.zatcaPermissions.includes("zatca.document.prepare") ? () => setActiveNav("new-document") : undefined} onOpenDocument={openPhase2Lifecycle} onOpenActionCenter={openPhase2ActionCenter} onOpenSubmissionOperations={openPhase2SubmissionOperations} access={zatcaWorkspaceAccess} businessId={activeBusinessId} serverAuthority />;
  if (activeNav === "e-invoicing-detail") {
    if (!phase2ProductionDetail.enabled) return <Phase2ProductionError message="The requested Phase 2 document identifier is invalid for the production workspace." onRetry={backPhase2Lifecycle} />;
    if (phase2ProductionDetail.isLoading) return <Phase2ProductionLoading />;
    if (phase2ProductionDetail.error) return <Phase2ProductionError message={phase2ProductionDetail.error instanceof Error ? phase2ProductionDetail.error.message : undefined} onRetry={() => { void phase2ProductionDetail.refetch(); }} />;
    if (!phase2ProductionDetail.data) return <Phase2ProductionError message="The server did not return the requested Phase 2 document." onRetry={backPhase2Lifecycle} />;
    const detailProfileId = phase2ProductionDetail.data.record?.integration_profile
      || String(phase2ProductionDetail.data.document.metadata?.zatca_profile_id || phase2ProductionDetail.data.document.metadata?.integration_profile_id || "");
    const detailProfile = phase2ProductionRead.profiles.find((item) => item.id === detailProfileId);
    return <Phase2ProductionDocumentDetail key={phase2ProductionDetail.data.document.id} business={activeBusinessAccount} detail={phase2ProductionDetail.data} profile={detailProfile} access={zatcaWorkspaceAccess} onBack={backPhase2Lifecycle} onEditDraft={() => {
      const document = phase2ProductionDetail.data!.document;
      const lane = document.phase2_lane === "b2c" || document.invoice_profile === "simplified" ? "b2c" : "b2b";
      const builder = document.definition_code === "credit_note" ? "credit-note" : document.definition_code === "debit_note" ? "debit-note" : lane === "b2c" ? "zatca-b2c" : "zatca-b2b";
        openBuilder(builder, "e-invoicing-detail", document.id);
    }} onOpenCorrectionDraft={(documentId, definitionCode) => {
      const builder = definitionCode === "credit_note" ? "credit-note" : definitionCode === "debit_note" ? "debit-note" : "zatca-b2b";
        openBuilder(builder, "e-invoicing-detail", documentId);
      void phase2ProductionRead.refetch();
    }} />;
  }
  if (activeNav === "action-center" || activeNav === "submission-operations") {
    if (!phase2ProductionOperations.profile) return <Phase2ProductionPending title="A ZATCA integration profile is required for production operations" />;
    if (phase2ProductionOperations.isLoading) return <Phase2ProductionLoading />;
    if (phase2ProductionOperations.error) return <Phase2ProductionError message={phase2ProductionOperations.error instanceof Error ? phase2ProductionOperations.error.message : undefined} onRetry={() => { void phase2ProductionOperations.refetch(); }} />;
    if (!phase2ProductionOperations.data) return <Phase2ProductionError message="The backend did not return the current Phase 2 operations state." onRetry={() => { void phase2ProductionOperations.refetch(); }} />;
    if (activeNav === "action-center") return <Phase2ProductionActionCenter model={phase2ProductionOperations.data} onBack={() => setActiveNav("e-invoicing")} onRefresh={() => { void phase2ProductionOperations.refetch(); }} onOpenDocument={openPhase2Lifecycle} onOpenOperations={openPhase2SubmissionOperations} />;
    return <Phase2ProductionSubmissionOperations model={phase2ProductionOperations.data} access={zatcaWorkspaceAccess} onBack={() => setActiveNav("e-invoicing")} onRefresh={() => { void phase2ProductionOperations.refetch(); }} onOpenDocument={openPhase2Lifecycle} onOpenAttempt={openPhase2SubmissionAttempt} onAcknowledgeAlert={(alertId) => phase2ProductionOperations.acknowledgeAlert.mutateAsync({ alertId })} acknowledgePending={phase2ProductionOperations.acknowledgeAlert.isPending} />;
  }
  if (activeNav === "submission-attempt") {
    if (!zatcaWorkspaceAccess.zatcaPermissions.includes("zatca.submissions.view")) return <Phase2ProductionPending title="Submission-attempt diagnostics are restricted to authorized technical users" />;
    if (!phase2ProductionAttempt.enabled) return <Phase2ProductionError message="The requested document or attempt identifier is invalid for the production workspace." onRetry={() => setActiveNav("submission-operations")} />;
    if (phase2ProductionAttempt.isLoading) return <Phase2ProductionLoading />;
    if (phase2ProductionAttempt.error) return <Phase2ProductionError message={phase2ProductionAttempt.error instanceof Error ? phase2ProductionAttempt.error.message : undefined} onRetry={() => { void phase2ProductionAttempt.refetch(); }} />;
    if (!phase2ProductionAttempt.data) return <Phase2ProductionError message="No retained submission attempt was found for this document." onRetry={() => setActiveNav("submission-operations")} />;
    return <Phase2ProductionSubmissionAttempt attempt={phase2ProductionAttempt.data} documentId={selectedPhase2InvoiceId} onBack={() => setActiveNav("submission-operations")} onOpenDocument={openPhase2Lifecycle} />;
  }
  if (activeNav === "new-document") {
    if (!zatcaWorkspaceAccess.zatcaPermissions.includes("zatca.document.prepare")) return <Phase2ProductionPending title="Phase 2 draft preparation is not permitted for this user" />;
    return <Phase2ProductionNewDocument onBack={() => setActiveNav("e-invoicing")} onSelect={(documentTypeId) => openBuilder(documentTypeId, "new-document")} />;
  }
  if (activeNav === "builder") {
    if (!zatcaWorkspaceAccess.zatcaPermissions.includes("zatca.document.prepare")) return <Phase2ProductionPending title="Phase 2 draft preparation is not permitted for this user" />;
    if (!activeBusinessAccount) return <Phase2ProductionError message="The current production business could not be resolved." />;
    if (!["zatca-b2b", "zatca-b2c", "zatca-prepayment-b2b", "zatca-prepayment-b2c", "credit-note", "debit-note"].includes(builderTypeId)) return <Phase2ProductionPending title="This Phase 2 document builder remains protected" />;
    const existingDocument = phase2BuilderExistingInvoiceId ? phase2ProductionDetail.data?.document : undefined;
    if (phase2BuilderExistingInvoiceId && phase2ProductionDetail.isLoading) return <Phase2ProductionLoading />;
    if (phase2BuilderExistingInvoiceId && phase2ProductionDetail.error) return <Phase2ProductionError message={phase2ProductionDetail.error instanceof Error ? phase2ProductionDetail.error.message : undefined} onRetry={() => { void phase2ProductionDetail.refetch(); }} />;
    if (phase2BuilderExistingInvoiceId && !existingDocument) return <Phase2ProductionError message="The server did not return the requested Phase 2 draft." onRetry={() => setActiveNav("e-invoicing")} />;
    if (existingDocument && (String(existingDocument.status || "").toLowerCase() !== "draft" || !["vat_invoice", "credit_note", "debit_note"].includes(existingDocument.definition_code))) return <Phase2ProductionPending title="Only mutable Phase 2 invoice or correction drafts can be opened in this builder" />;
    const authoritativeLane = existingDocument
      ? existingDocument.phase2_lane === "b2c" || existingDocument.invoice_profile === "simplified" ? "b2c" : "b2b"
      : ["zatca-b2c", "zatca-prepayment-b2c"].includes(builderTypeId) ? "b2c" : "b2b";
    return <Phase2ProductionTaxInvoiceBuilder key={`${activeBusinessId}:${phase2DraftEnvironment}:${phase2BuilderExistingInvoiceId || phase2BuilderProfileId}`} business={activeBusinessAccount} lane={authoritativeLane} profiles={phase2ProductionRead.profiles} issuingStructure={scopedPhase2IssuingStructure} deviceData={scopedPhase2DeviceData} invoices={scopedPhase2AccountingData.invoices} environment={phase2DraftEnvironment} requestedProfileId={phase2BuilderProfileId} existingDocument={existingDocument} requestedPrepayment={builderTypeId === "zatca-prepayment-b2b" || builderTypeId === "zatca-prepayment-b2c"} onBack={backPhase2Lifecycle} onSaved={() => { void phase2ProductionRead.refetch(); }} onValidationQueued={(documentId) => { open({ activeNav: "e-invoicing-detail", selectedPhase2InvoiceId: documentId, phase2DraftEnvironment }); void phase2ProductionRead.refetch(); }} />;
  }
  if (activeNav === "setup") {
    if (!activeBusinessAccount) return <Phase2ProductionError message="The current production business could not be resolved." />;
    if (phase2ProductionSetup.profile && phase2ProductionSetup.isLoading) return <Phase2ProductionLoading />;
    if (phase2ProductionSetup.error) return <Phase2ProductionError message={phase2ProductionSetup.error instanceof Error ? phase2ProductionSetup.error.message : undefined} onRetry={() => { void phase2ProductionSetup.refetch(); }} />;
    return <Phase2ProductionSetup key={`${activeBusinessId}:${phase2ProductionSetup.profile?.id || "new"}`} business={activeBusinessAccount} profiles={phase2ProductionRead.profiles} documents={phase2ProductionRead.documents} selectedProfile={phase2ProductionSetup.profile} model={phase2ProductionSetup.data} access={zatcaWorkspaceAccess} onSelectProfile={setSelectedPhase2SetupProfileId} onRefresh={() => { if (phase2ProductionSetup.enabled) void phase2ProductionSetup.refetch(); else void phase2ProductionRead.refetch(); }} onBeginOnboarding={(input) => phase2ProductionSetup.beginOnboarding.mutateAsync(input)} onPrepareComplianceSample={(scenario) => phase2ProductionSetup.prepareComplianceSample.mutateAsync(scenario)} onRunComplianceCheck={(documentId) => phase2ProductionSetup.complianceCheck.mutateAsync(documentId)} onRequestProductionCsid={() => phase2ProductionSetup.requestProductionCsid.mutateAsync()} onOpenEInvoicing={() => setActiveNav("e-invoicing")} onOpenDevices={openPhase2Devices} onOpenBranches={openPhase2Branches} onOpenProductionControls={openPhase2ProductionControls} onOpenBusiness={openPhase2BusinessProfile} />;
  }
  if (activeNav === "production-controls") {
    if (!activeBusinessAccount) return <Phase2ProductionError message="The current production business could not be resolved." />;
    if (phase2ProductionAdministration.cutover.isLoading && phase2ProductionAdministration.profile) return <Phase2ProductionLoading />;
    if (phase2ProductionAdministration.cutover.error) return <Phase2ProductionError message={phase2ProductionAdministration.cutover.error instanceof Error ? phase2ProductionAdministration.cutover.error.message : undefined} onRetry={() => { void phase2ProductionAdministration.cutover.refetch(); }} />;
    const administrationError = phase2ProductionAdministration.approveCutover.error ?? phase2ProductionAdministration.revokeCutover.error;
    return <Phase2ProductionControls profiles={phase2ProductionRead.profiles} selectedProfile={phase2ProductionAdministration.profile} cutover={phase2ProductionAdministration.cutover.data} access={zatcaWorkspaceAccess} isLoading={phase2ProductionAdministration.cutover.isFetching} mutationPending={phase2ProductionAdministration.approveCutover.isPending || phase2ProductionAdministration.revokeCutover.isPending} mutationError={administrationError} onBack={() => setActiveNav("setup")} onSelectProfile={setSelectedPhase2SetupProfileId} onRefresh={() => { void Promise.all([phase2ProductionRead.refetch(), phase2ProductionAdministration.refetch()]); }} onApproveCutover={(input) => phase2ProductionAdministration.approveCutover.mutateAsync(input)} onRevokeCutover={(reason) => phase2ProductionAdministration.revokeCutover.mutateAsync(reason)} onOpenSetup={() => setActiveNav("setup")} onOpenUnits={() => openPhase2Devices()} onOpenBranches={() => openPhase2Branches()} />;
  }
  if (activeNav === "device-management" || activeNav === "branch-management") {
    if (!activeBusinessAccount) return <Phase2ProductionError message="The current production business could not be resolved." />;
    if (phase2ProductionIssuing.isLoading) return <Phase2ProductionLoading />;
    if (phase2ProductionIssuing.error) return <Phase2ProductionError message={phase2ProductionIssuing.error instanceof Error ? phase2ProductionIssuing.error.message : undefined} onRetry={() => { void phase2ProductionIssuing.refetch(); }} />;
    const profileMutationPending = phase2ProductionAdministration.createProfile.isPending || phase2ProductionAdministration.updateProfile.isPending || phase2ProductionAdministration.deleteProfile.isPending || phase2ProductionAdministration.renewCredential.isPending || phase2ProductionAdministration.revokeCredential.isPending;
    const profileMutationError = phase2ProductionAdministration.createProfile.error ?? phase2ProductionAdministration.updateProfile.error ?? phase2ProductionAdministration.deleteProfile.error ?? phase2ProductionAdministration.renewCredential.error ?? phase2ProductionAdministration.revokeCredential.error;
    if (activeNav === "device-management") return <Phase2ProductionIssuingUnits profiles={phase2ProductionRead.profiles} branches={phase2IssuingBranchesAuthority.branches} sequences={phase2ProductionIssuing.sequences} selectedUnitId={selectedPhase2DeviceId} access={zatcaWorkspaceAccess} mutationPending={profileMutationPending} mutationError={profileMutationError} onBack={() => setActiveNav("setup")} onSelectUnit={setSelectedPhase2DeviceId} onOpenSetup={() => setActiveNav("setup")} onOpenBranches={openPhase2Branches} onRefresh={() => { void Promise.all([phase2ProductionRead.refetch(), phase2ProductionIssuing.refetch()]); }} onCreateProfile={async (input) => { const created = await phase2ProductionAdministration.createProfile.mutateAsync(input); setSelectedPhase2SetupProfileId(created.id); return created; }} onUpdateProfile={(profileId, patch) => phase2ProductionAdministration.updateProfile.mutateAsync({ profileId, patch })} onDeleteProfile={(profileId) => phase2ProductionAdministration.deleteProfile.mutateAsync(profileId)} onRenewCredential={(profileId, input) => phase2ProductionAdministration.renewCredential.mutateAsync({ profileId, input })} onRevokeCredential={(profileId, input) => phase2ProductionAdministration.revokeCredential.mutateAsync({ profileId, input })} />;
    return <Phase2ProductionBranches business={activeBusinessAccount} profiles={phase2ProductionRead.profiles} sequences={phase2ProductionIssuing.sequences} branches={phase2IssuingBranchesAuthority.branches} selectedBranchId={selectedPhase2BranchId} access={zatcaWorkspaceAccess} mutationPending={profileMutationPending || phase2IssuingBranchesAuthority.createBranch.isPending || phase2IssuingBranchesAuthority.updateBranch.isPending || phase2IssuingBranchesAuthority.transitionBranch.isPending} mutationError={profileMutationError ?? phase2IssuingBranchesAuthority.createBranch.error ?? phase2IssuingBranchesAuthority.updateBranch.error ?? phase2IssuingBranchesAuthority.transitionBranch.error} onBack={() => setActiveNav("setup")} onSelectBranch={setSelectedPhase2BranchId} onOpenSetup={() => setActiveNav("setup")} onOpenUnit={openPhase2Devices} onRefresh={() => { void Promise.all([phase2ProductionRead.refetch(), phase2ProductionIssuing.refetch(), phase2IssuingBranchesAuthority.refresh()]); }} onCreateBranch={(input) => phase2IssuingBranchesAuthority.createBranch.mutateAsync(input)} onUpdateBranch={(branchId, input) => phase2IssuingBranchesAuthority.updateBranch.mutateAsync({ branchId, payload: input })} onLifecycle={(branchId, action, revision) => phase2IssuingBranchesAuthority.transitionBranch.mutateAsync({ branchId, action, revision })} />;
  }
  if (activeNav === "compliance-reports") return <Phase2ComplianceReportsPrototype data={scopedPhase2AccountingData} deviceData={scopedPhase2DeviceData} issuingStructure={scopedPhase2IssuingStructure} role={zatcaWorkspaceRole} access={zatcaWorkspaceAccess} controls={phase2ProductionControls} onOpenDocument={openPhase2Lifecycle} onOpenAudit={() => setActiveNav("audit")} onOpenSubmissionOperations={openPhase2SubmissionOperations} businessId={activeBusinessId} serverAuthority />;
  if (activeNav === "audit") return <Phase2AuditTrailPrototype data={scopedPhase2AccountingData} deviceData={scopedPhase2DeviceData} onOpenDocument={openPhase2Lifecycle} onOpenAttempt={openPhase2SubmissionAttempt} onOpenDevice={openPhase2Devices} role={zatcaWorkspaceRole} access={zatcaWorkspaceAccess} controls={phase2ProductionControls} businessId={activeBusinessId} serverAuthority />;
  if (activeNav === "zatca-integrations") {
    if (!phase2ProductionRead.profiles.some((profile) => profile.environment === "production" && Boolean(profile.production_csid_reference_masked))) {
      return renderPhase2Onboarding();
    }
    if (phase2ExternalIntegrationsAuthority.state.isLoading) return <Phase2ProductionLoading />;
    if (phase2ExternalIntegrationsAuthority.state.error) return <Phase2ProductionError message="External integrations are temporarily unavailable. Your FATOORA onboarding records remain intact. Retry after the service and database migration checks complete." onRetry={() => { void phase2ExternalIntegrationsAuthority.refetch(); }} />;
    const serverState = phase2ExternalIntegrationsAuthority.state.data ?? { integrations: [], deliveries: [], auditEvents: [], canManage: false, engine: "rust-zatca-external-integrations-upgrade107" };
    return <Phase2IntegrationsPrototype state={serverState} onChange={() => undefined} deviceData={scopedPhase2DeviceData} issuingStructure={scopedPhase2IssuingStructure} access={zatcaWorkspaceAccess} businessId={activeBusinessId} productionAuthority={{
      loading: phase2ExternalIntegrationsAuthority.state.isFetching, saving: phase2ExternalIntegrationsAuthority.isSaving, error: phase2ExternalIntegrationsAuthority.state.error, refresh: () => phase2ExternalIntegrationsAuthority.refetch(),
      create: async (value) => { const result = await phase2ExternalIntegrationsAuthority.create.mutateAsync({ businessId: activeBusinessId, name: value.name, kind: value.kind, sourceSystem: value.sourceSystem, authMode: value.authMode, allowedBranchId: value.allowedBranchIds[0] || "", allowedEgsId: value.allowedEgsIds[0] || null, webhookEnabled: value.webhookEnabled, webhookDestination: value.webhookDestinationMasked, autoSubmit: Boolean(value.autoSubmit) }); return result.issuedCredential; },
      update: async (value, existing) => { const result = await phase2ExternalIntegrationsAuthority.update.mutateAsync({ integrationId: existing.id, payload: { businessId: activeBusinessId, name: value.name, kind: value.kind, sourceSystem: value.sourceSystem, authMode: value.authMode, allowedBranchId: value.allowedBranchIds[0] || "", allowedEgsId: value.allowedEgsIds[0] || null, webhookEnabled: value.webhookEnabled, webhookDestination: value.webhookDestinationMasked !== existing.webhookDestinationMasked ? value.webhookDestinationMasked : undefined, autoSubmit: Boolean(value.autoSubmit), revision: existing.revision } }); return { webhookSecret: result.issuedWebhookSecret }; },
      lifecycle: (integration, action) => phase2ExternalIntegrationsAuthority.lifecycle.mutateAsync({ integrationId: integration.id, action, revision: integration.revision || 0 }),
      rotate: async (integration) => phase2ExternalIntegrationsAuthority.rotate.mutateAsync({ integrationId: integration.id, revision: integration.revision || 0 }),
    }} />;
  }
  if (activeNav === "overview" || !activeNav) return <ZatcaPrototype initialView="overview" showTabs={false} setupEnabled={false} invoices={scopedPhase2AccountingData.invoices} submissionEvents={scopedPhase2AccountingData.submissionEvents} deviceData={scopedPhase2DeviceData} issuingStructure={scopedPhase2IssuingStructure} onOpenSetup={() => setActiveNav("setup")} onOpenDevices={openPhase2Devices} onOpenBranches={openPhase2Branches} onOpenEInvoicing={() => setActiveNav("e-invoicing")} onOpenActionCenter={openPhase2ActionCenter} onOpenSubmissionOperations={openPhase2SubmissionOperations} onOpenProductionControls={openPhase2ProductionControls} role={zatcaWorkspaceRole} access={zatcaWorkspaceAccess} controls={phase2ProductionControls} />;
  return <Phase2ProductionPending />;
}
