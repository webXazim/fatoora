import { useEffect } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import type { BusinessAccount } from "../../documents/types";
import { acknowledgePhase2OperationalAlertApi, approvePhase2ProductionCutoverApi, beginPhase2ProductionOnboardingApi, createPhase2IssuingBranchApi, createPhase2ProductionProfileApi, deletePhase2ProductionProfileApi, getPhase2DocumentsApi, getPhase2EGSSequencesApi, getPhase2IntegrationProfilesApi, getPhase2IssuingBranchesApi, getPhase2OrchestrationStatusApi, getPhase2ProductionCutoverApi, getPhase2ProductionDocumentDetailApi, getPhase2ProductionOperationsApi, getPhase2ProductionSetupApi, getPhase2ProductionSubmitReviewApi, getPhase2SubmissionAttemptApi, getPhase2ReportingRecoveryApi, requestPhase2ProductionCsidApi, renewPhase2ProductionCredentialApi, revokePhase2ProductionCredentialApi, retryPhase2ReportingReviewedApi, revokePhase2ProductionCutoverApi, runPhase2OnboardingComplianceCheckApi, submitPhase2ProductionDocumentApi, preparePhase2ComplianceSampleApi, transitionPhase2IssuingBranchApi, updatePhase2IssuingBranchApi, updatePhase2ProductionProfileApi, type Phase2BeginOnboardingInput, type Phase2ComplianceSampleScenario, type Phase2RenewCredentialInput, type Phase2RevokeCredentialInput } from "./api";
import type { Phase2IntegrationProfileWriteInput, Phase2IssuingBranchWriteInput } from "./types";
import { buildPhase2ProductionReadModel, selectPhase2OperationsProfile, selectPhase2ProductionSetupProfile } from "./mappers";

const UUID_RE = /^[0-9a-f]{8}-[0-9a-f]{4}-[1-5][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/i;

export function usePhase2ProductionReadModel(input: {
  enabled: boolean;
  business: BusinessAccount | null;
}) {
  const businessId = input.business?.id || "";
  const enabled = input.enabled && UUID_RE.test(businessId);

  const documents = useQuery({
    queryKey: ["zatca", businessId, "phase2-production-documents"],
    queryFn: getPhase2DocumentsApi,
    enabled,
    staleTime: 15_000,
    refetchOnWindowFocus: true,
  });

  const profiles = useQuery({
    queryKey: ["zatca", businessId, "phase2-production-profiles"],
    queryFn: getPhase2IntegrationProfilesApi,
    enabled,
    staleTime: 30_000,
    refetchOnWindowFocus: true,
  });

  const documentRows = documents.data ?? [];
  const profileRows = profiles.data ?? [];
  // Keep raw records available to the separate simulation workspace. Production
  // dashboards and issuing contexts must never aggregate test documents or EGSs.
  const mapped = buildPhase2ProductionReadModel(
    documentRows.filter((document) => document.zatca_environment === "production" && document.document_mode === "zatca_phase2_production"),
    profileRows.filter((profile) => profile.environment === "production"), input.business,
  );
  const testModel = (environment: "sandbox" | "simulation") => buildPhase2ProductionReadModel(
    documentRows.filter((document) => document.zatca_environment === environment),
    profileRows.filter((profile) => profile.environment === environment), input.business,
  );

  return {
    enabled,
    documents: documentRows,
    profiles: profileRows,
    ...mapped,
    testModel,
    isLoading: enabled && (documents.isLoading || profiles.isLoading),
    isFetching: documents.isFetching || profiles.isFetching,
    error: documents.error ?? profiles.error ?? null,
    refetch: async () => Promise.all([documents.refetch(), profiles.refetch()]),
  };
}


export function usePhase2ProductionDocumentDetail(input: {
  enabled: boolean;
  business: BusinessAccount | null;
  documentId: string;
}) {
  const businessId = input.business?.id || "";
  const documentId = input.documentId || "";
  const enabled = input.enabled && UUID_RE.test(businessId) && UUID_RE.test(documentId);
  const query = useQuery({
    queryKey: ["zatca", businessId, "phase2-production-document-detail", documentId],
    queryFn: () => getPhase2ProductionDocumentDetailApi(documentId),
    enabled,
    staleTime: 2_000,
    refetchOnWindowFocus: true,
    refetchInterval: (current) => {
      const status = String(current.state.data?.record?.sdk_validation_status || "").toLowerCase();
      const complianceStatus = String(current.state.data?.record?.compliance_status || "").toLowerCase();
      const businessStatus = String(current.state.data?.document?.zatca_business_lifecycle?.business_status_key || current.state.data?.record?.business_lifecycle?.business_status_key || "").toLowerCase();
      if (status === "pending" || status === "processing") return 1_500;
      if (["phase2_pending", "phase2_submitted"].includes(complianceStatus) || businessStatus === "submitting") return 1_500;
      return false;
    },
  });
  return {
    ...query,
    enabled,
  };
}


export function usePhase2ProductionSubmission(input: {
  enabled: boolean;
  business: BusinessAccount | null;
  documentId: string;
  profileId?: string;
  environment?: "production" | "simulation" | "sandbox";
}) {
  const businessId = input.business?.id || "";
  const documentId = input.documentId || "";
  const profileId = input.profileId || "";
  const enabled = input.enabled && UUID_RE.test(businessId) && UUID_RE.test(documentId) && UUID_RE.test(profileId);
  const queryClient = useQueryClient();

  const review = useQuery({
    queryKey: ["zatca", businessId, "phase2-production-submit-review", documentId, profileId],
    queryFn: () => getPhase2ProductionSubmitReviewApi(documentId, profileId),
    enabled: enabled && input.environment !== "simulation" && input.environment !== "sandbox",
    staleTime: 3_000,
    refetchOnWindowFocus: true,
  });

  const submit = useMutation({
    mutationFn: (productionConfirmation: string) => submitPhase2ProductionDocumentApi(documentId, profileId, productionConfirmation),
  });
  const runId = submit.data?.data?.orchestration_run_id || "";
  const run = useQuery({
    queryKey: ["zatca", businessId, "phase2-production-orchestration", runId || "none"],
    queryFn: () => getPhase2OrchestrationStatusApi(runId),
    enabled: enabled && UUID_RE.test(runId),
    staleTime: 0,
    refetchOnWindowFocus: true,
    refetchInterval: (current) => {
      const state = String(current.state.data?.data?.state || "").toLowerCase();
      return ["succeeded", "transport_failed", "manual_review", "failed"].includes(state) ? false : 1_500;
    },
  });

  const terminalState = String(run.data?.data?.state || "").toLowerCase();
  useEffect(() => {
    if (!["succeeded", "transport_failed", "manual_review", "failed"].includes(terminalState)) return;
    void Promise.all([
      queryClient.invalidateQueries({ queryKey: ["zatca", businessId, "phase2-production-document-detail", documentId] }),
      queryClient.invalidateQueries({ queryKey: ["zatca", businessId, "phase2-production-documents"] }),
      queryClient.invalidateQueries({ queryKey: ["zatca", businessId, "phase2-production-operations"] }),
      queryClient.invalidateQueries({ queryKey: ["zatca", businessId, "phase2-production-submit-review", documentId, profileId] }),
    ]);
  }, [businessId, documentId, profileId, queryClient, terminalState]);

  return {
    enabled,
    review,
    submit,
    run,
    runId,
    orchestration: run.data?.data ?? null,
    refresh: async () => Promise.all([review.refetch(), runId ? run.refetch() : Promise.resolve(null)]),
  };
}

export function usePhase2ProductionOperations(input: {
  enabled: boolean;
  business: BusinessAccount | null;
  profiles: import("./types").Phase2IntegrationProfile[];
}) {
  const businessId = input.business?.id || "";
  const profile = selectPhase2OperationsProfile(input.profiles);
  const enabled = input.enabled && UUID_RE.test(businessId) && Boolean(profile?.id);
  const client = useQueryClient();
  const query = useQuery({
    queryKey: ["zatca", businessId, "phase2-production-operations", profile?.id || "none"],
    queryFn: () => getPhase2ProductionOperationsApi(profile!),
    enabled,
    staleTime: 10_000,
    refetchOnWindowFocus: true,
  });
  const acknowledgeAlert = useMutation({
    mutationFn: ({ alertId, note }: { alertId: string; note?: string }) => acknowledgePhase2OperationalAlertApi(alertId, note),
    onSuccess: async () => { await client.invalidateQueries({ queryKey: ["zatca", businessId, "phase2-production-operations"] }); },
  });
  return { ...query, enabled, profile, acknowledgeAlert };
}

export function usePhase2IssuingBranchesAuthority(input: { enabled: boolean; business: BusinessAccount | null }) {
  const businessId = input.business?.id || "";
  const enabled = input.enabled && UUID_RE.test(businessId);
  const client = useQueryClient();
  const queryKey = ["zatca", businessId, "issuing-branches-upgrade106"] as const;
  const query = useQuery({ queryKey, queryFn: () => getPhase2IssuingBranchesApi(false), enabled, staleTime: 15_000, refetchOnWindowFocus: true });
  const invalidate = async () => {
    await Promise.all([
      client.invalidateQueries({ queryKey }),
      client.invalidateQueries({ queryKey: ["zatca", businessId, "phase2-production-profiles"] }),
      client.invalidateQueries({ queryKey: ["zatca", businessId, "phase2-production-operations"] }),
      client.invalidateQueries({ queryKey: ["zatca", businessId, "phase2-register-upgrade104"] }),
      client.invalidateQueries({ queryKey: ["zatca", businessId, "compliance-reports-upgrade105"] }),
      client.invalidateQueries({ queryKey: ["zatca", businessId, "audit-trail-upgrade105"] }),
    ]);
  };
  const createBranch = useMutation({ mutationFn: (payload: Phase2IssuingBranchWriteInput) => createPhase2IssuingBranchApi(payload), onSuccess: invalidate });
  const updateBranch = useMutation({ mutationFn: ({ branchId, payload }: { branchId: string; payload: Phase2IssuingBranchWriteInput & { revision: number } }) => updatePhase2IssuingBranchApi(branchId, payload), onSuccess: invalidate });
  const transitionBranch = useMutation({ mutationFn: ({ branchId, action, revision }: { branchId: string; action: "activate" | "deactivate" | "retire" | "set_default"; revision: number }) => transitionPhase2IssuingBranchApi(branchId, action, revision), onSuccess: invalidate });
  return { ...query, enabled, branches: query.data ?? [], createBranch, updateBranch, transitionBranch, refresh: query.refetch };
}

export function usePhase2ProductionSubmissionAttempt(input: {
  enabled: boolean;
  business: BusinessAccount | null;
  documentId: string;
  attemptId?: string;
}) {
  const businessId = input.business?.id || "";
  const documentId = input.documentId || "";
  const attemptId = input.attemptId || "";
  const enabled = input.enabled && UUID_RE.test(businessId) && UUID_RE.test(documentId) && (!attemptId || UUID_RE.test(attemptId));
  const query = useQuery({
    queryKey: ["zatca", businessId, "phase2-production-submission-attempt", documentId, attemptId || "latest"],
    queryFn: () => getPhase2SubmissionAttemptApi({ documentId, attemptId }),
    enabled,
    staleTime: 10_000,
    refetchOnWindowFocus: true,
  });
  return { ...query, enabled };
}


export function usePhase2ProductionSetup(input: {
  enabled: boolean;
  business: BusinessAccount | null;
  profiles: import("./types").Phase2IntegrationProfile[];
  selectedProfileId?: string;
  environment?: "production" | "simulation" | "sandbox";
}) {
  const businessId = input.business?.id || "";
  const profile = selectPhase2ProductionSetupProfile(input.profiles.filter(profile => profile.business === businessId), input.selectedProfileId, input.environment);
  const enabled = input.enabled && UUID_RE.test(businessId) && Boolean(profile?.id);
  const queryClient = useQueryClient();
  const queryKey = ["zatca", businessId, "phase2-production-setup", profile?.id || "none"] as const;

  const query = useQuery({
    queryKey,
    queryFn: () => getPhase2ProductionSetupApi(profile!),
    enabled,
    staleTime: 3_000,
    refetchOnWindowFocus: true,
    refetchInterval: (current) => {
      const onboarding = String(current.state.data?.profile?.onboarding_status || "").toLowerCase();
      const readiness = String(current.state.data?.readiness?.status || "").toLowerCase();
      if ((input.environment === "simulation" || input.environment === "sandbox") && !current.state.data?.profile?.production_csid_reference_masked) return 5_000;
      return onboarding === "in_progress" || readiness === "ready_to_complete_onboarding" ? 2_000 : false;
    },
  });

  const invalidateSetup = async () => {
    await Promise.all([
      queryClient.invalidateQueries({ queryKey }),
      queryClient.invalidateQueries({ queryKey: ["zatca", businessId, "phase2-production-profiles"] }),
      queryClient.invalidateQueries({ queryKey: ["zatca", businessId, "phase2-production-operations"] }),
    ]);
  };

  const beginOnboarding = useMutation({
    mutationFn: (payload: Phase2BeginOnboardingInput) => beginPhase2ProductionOnboardingApi(profile!.id, payload),
    onSuccess: invalidateSetup,
  });
  const prepareComplianceSample = useMutation({
    mutationFn: (scenario: Phase2ComplianceSampleScenario) => preparePhase2ComplianceSampleApi(profile!.id, scenario),
    onSuccess: async () => {
      await Promise.all([invalidateSetup(), queryClient.invalidateQueries({ queryKey: ["zatca", businessId, "phase2-production-documents"] })]);
    },
  });
  const complianceCheck = useMutation({
    mutationFn: (documentId: string) => runPhase2OnboardingComplianceCheckApi(documentId, profile!.id),
    onSuccess: invalidateSetup,
  });
  const requestProductionCsid = useMutation({
    mutationFn: () => requestPhase2ProductionCsidApi(profile!.id),
    onSuccess: invalidateSetup,
  });

  return {
    ...query,
    enabled,
    profile: query.data?.profile ?? profile,
    productionProfiles: input.profiles.filter((row) => String(row.environment || "").toLowerCase() === "production"),
    beginOnboarding,
    prepareComplianceSample,
    complianceCheck,
    requestProductionCsid,
  };
}


export function usePhase2ProductionIssuingStructure(input: {
  enabled: boolean;
  business: BusinessAccount | null;
  profiles: import("./types").Phase2IntegrationProfile[];
}) {
  const businessId = input.business?.id || "";
  const enabled = input.enabled && UUID_RE.test(businessId);
  const query = useQuery({
    queryKey: ["zatca", businessId, "phase2-production-egs-sequences"],
    queryFn: getPhase2EGSSequencesApi,
    enabled,
    staleTime: 15_000,
    refetchOnWindowFocus: true,
  });
  return {
    ...query,
    enabled,
    profiles: input.profiles,
    sequences: query.data ?? [],
  };
}

export function usePhase2ReportingRecovery(input: {
  enabled: boolean;
  business: BusinessAccount | null;
  documentId: string;
}) {
  const businessId = input.business?.id || "";
  const documentId = input.documentId || "";
  const enabled = input.enabled && UUID_RE.test(businessId) && UUID_RE.test(documentId);
  const client = useQueryClient();
  const query = useQuery({
    queryKey: ["zatca", businessId, "phase2-reporting-recovery", documentId],
    queryFn: () => getPhase2ReportingRecoveryApi(documentId),
    enabled,
    staleTime: 5_000,
    refetchOnWindowFocus: true,
  });
  const retry = useMutation({
    mutationFn: () => retryPhase2ReportingReviewedApi(documentId),
    onSuccess: async () => {
      await Promise.all([
        client.invalidateQueries({ queryKey: ["zatca", businessId, "phase2-reporting-recovery", documentId] }),
        client.invalidateQueries({ queryKey: ["zatca", businessId, "phase2-production-operations"] }),
        client.invalidateQueries({ queryKey: ["zatca", businessId, "phase2-production-document-detail", documentId] }),
      ]);
    },
  });
  return { ...query, enabled, retry };
}


export function usePhase2ProductionAdministration(input: {
  enabled: boolean;
  business: BusinessAccount | null;
  profiles: import("./types").Phase2IntegrationProfile[];
  selectedProfileId?: string;
}) {
  const businessId = input.business?.id || "";
  const productionProfiles = input.profiles.filter((row) => String(row.environment || "").toLowerCase() === "production");
  const profile = productionProfiles.find((row) => row.id === input.selectedProfileId)
    ?? productionProfiles.find((row) => row.is_active !== false)
    ?? productionProfiles[0];
  const enabled = input.enabled && UUID_RE.test(businessId);
  const client = useQueryClient();
  const cutoverEnabled = enabled && Boolean(profile?.id);

  const cutover = useQuery({
    queryKey: ["zatca", businessId, "phase2-production-cutover", profile?.id || "none"],
    queryFn: () => getPhase2ProductionCutoverApi(profile!.id),
    enabled: cutoverEnabled,
    staleTime: 3_000,
    refetchOnWindowFocus: true,
  });

  const invalidateAdministration = async () => {
    await Promise.all([
      client.invalidateQueries({ queryKey: ["zatca", businessId, "phase2-production-profiles"] }),
      client.invalidateQueries({ queryKey: ["zatca", businessId, "phase2-production-egs-sequences"] }),
      client.invalidateQueries({ queryKey: ["zatca", businessId, "phase2-production-setup"] }),
      client.invalidateQueries({ queryKey: ["zatca", businessId, "phase2-production-operations"] }),
      client.invalidateQueries({ queryKey: ["zatca", businessId, "phase2-production-cutover"] }),
    ]);
  };

  const createProfile = useMutation({
    mutationFn: (payload: Phase2IntegrationProfileWriteInput) => createPhase2ProductionProfileApi(payload),
    onSuccess: invalidateAdministration,
  });
  const updateProfile = useMutation({
    mutationFn: ({ profileId, patch }: { profileId: string; patch: Partial<Phase2IntegrationProfileWriteInput> }) => updatePhase2ProductionProfileApi(profileId, patch),
    onSuccess: invalidateAdministration,
  });
  const deleteProfile = useMutation({
    mutationFn: (profileId: string) => deletePhase2ProductionProfileApi(profileId),
    onSuccess: invalidateAdministration,
  });
  const approveCutover = useMutation({
    mutationFn: ({ confirmation, notes }: { confirmation: string; notes?: string }) => approvePhase2ProductionCutoverApi(profile!.id, confirmation, notes || ""),
    onSuccess: invalidateAdministration,
  });
  const revokeCutover = useMutation({
    mutationFn: (reason: string) => revokePhase2ProductionCutoverApi(profile!.id, reason),
    onSuccess: invalidateAdministration,
  });
  const renewCredential = useMutation({
    mutationFn: ({ profileId, input }: { profileId: string; input: Phase2RenewCredentialInput }) => renewPhase2ProductionCredentialApi(profileId, input),
    onSuccess: invalidateAdministration,
  });
  const revokeCredential = useMutation({
    mutationFn: ({ profileId, input }: { profileId: string; input: Phase2RevokeCredentialInput }) => revokePhase2ProductionCredentialApi(profileId, input),
    onSuccess: invalidateAdministration,
  });

  return {
    enabled,
    profile,
    productionProfiles,
    cutover,
    createProfile,
    updateProfile,
    deleteProfile,
    approveCutover,
    revokeCutover,
    renewCredential,
    revokeCredential,
    refetch: async () => Promise.all([cutoverEnabled ? cutover.refetch() : Promise.resolve(null)]),
  };
}

export function usePhase2RegisterAuthority(input: {
  enabled: boolean;
  businessId: string;
  query: import("./api").Phase2RegisterQuery;
}) {
  const enabled = input.enabled && UUID_RE.test(input.businessId);
  const queryClient = useQueryClient();
  const register = useQuery({
    queryKey: ["zatca", input.businessId, "phase2-register-upgrade104", input.query],
    queryFn: () => import("./api").then(({ getPhase2RegisterApi }) => getPhase2RegisterApi(input.query)),
    enabled,
    staleTime: 5_000,
    placeholderData: (previous) => previous,
    refetchOnWindowFocus: true,
  });
  const savedViews = useQuery({
    queryKey: ["zatca", input.businessId, "saved-views", "e-invoicing"],
    queryFn: () => import("./api").then(({ getPhase2SavedViewsApi }) => getPhase2SavedViewsApi("e-invoicing")),
    enabled,
    staleTime: 15_000,
  });
  const createView = useMutation({
    mutationFn: (payload: { name: string; state: import("./api").Phase2ServerSavedView["state"] }) => import("./api").then(({ createPhase2SavedViewApi }) => createPhase2SavedViewApi("e-invoicing", payload.name, payload.state)),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ["zatca", input.businessId, "saved-views", "e-invoicing"] }),
  });
  const removeView = useMutation({
    mutationFn: (viewId: string) => import("./api").then(({ deletePhase2SavedViewApi }) => deletePhase2SavedViewApi(viewId)),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ["zatca", input.businessId, "saved-views", "e-invoicing"] }),
  });
  return {
    enabled,
    register,
    savedViews: savedViews.data ?? [],
    createSavedView: createView.mutateAsync,
    deleteSavedView: removeView.mutateAsync,
    isSavingView: createView.isPending || removeView.isPending,
  };
}

export function usePhase2ComplianceReportsAuthority(input: {
  enabled: boolean;
  businessId: string;
  query: import("./api").Phase2ComplianceQuery;
}) {
  const enabled = input.enabled && UUID_RE.test(input.businessId);
  const queryClient = useQueryClient();
  const register = useQuery({
    queryKey: ["zatca", input.businessId, "compliance-reports-upgrade105", input.query],
    queryFn: () => import("./api").then(({ getPhase2ComplianceReportsApi }) => getPhase2ComplianceReportsApi(input.query)),
    enabled,
    staleTime: 5_000,
    placeholderData: (previous) => previous,
    refetchOnWindowFocus: true,
  });
  const savedViews = useQuery({
    queryKey: ["zatca", input.businessId, "saved-views", "compliance-reports"],
    queryFn: () => import("./api").then(({ getPhase2SavedViewsApi }) => getPhase2SavedViewsApi("compliance-reports")),
    enabled,
    staleTime: 15_000,
  });
  const createView = useMutation({
    mutationFn: (payload: { name: string; state: import("./api").Phase2ServerSavedView["state"] }) => import("./api").then(({ createPhase2SavedViewApi }) => createPhase2SavedViewApi("compliance-reports", payload.name, payload.state)),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ["zatca", input.businessId, "saved-views", "compliance-reports"] }),
  });
  const removeView = useMutation({
    mutationFn: (viewId: string) => import("./api").then(({ deletePhase2SavedViewApi }) => deletePhase2SavedViewApi(viewId)),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ["zatca", input.businessId, "saved-views", "compliance-reports"] }),
  });
  return { enabled, register, savedViews: savedViews.data ?? [], createSavedView: createView.mutateAsync, deleteSavedView: removeView.mutateAsync, isSavingView: createView.isPending || removeView.isPending };
}

export function usePhase2AuditTrailAuthority(input: {
  enabled: boolean;
  businessId: string;
  query: import("./api").Phase2AuditQuery;
}) {
  const enabled = input.enabled && UUID_RE.test(input.businessId);
  const queryClient = useQueryClient();
  const audit = useQuery({
    queryKey: ["zatca", input.businessId, "audit-trail-upgrade105", input.query],
    queryFn: () => import("./api").then(({ getPhase2AuditTrailApi }) => getPhase2AuditTrailApi(input.query)),
    enabled,
    staleTime: 5_000,
    placeholderData: (previous) => previous,
    refetchOnWindowFocus: true,
  });
  const savedViews = useQuery({
    queryKey: ["zatca", input.businessId, "saved-views", "audit-trail"],
    queryFn: () => import("./api").then(({ getPhase2SavedViewsApi }) => getPhase2SavedViewsApi("audit-trail")),
    enabled,
    staleTime: 15_000,
  });
  const createView = useMutation({
    mutationFn: (payload: { name: string; state: import("./api").Phase2ServerSavedView["state"] }) => import("./api").then(({ createPhase2SavedViewApi }) => createPhase2SavedViewApi("audit-trail", payload.name, payload.state)),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ["zatca", input.businessId, "saved-views", "audit-trail"] }),
  });
  const removeView = useMutation({
    mutationFn: (viewId: string) => import("./api").then(({ deletePhase2SavedViewApi }) => deletePhase2SavedViewApi(viewId)),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ["zatca", input.businessId, "saved-views", "audit-trail"] }),
  });
  return { enabled, audit, savedViews: savedViews.data ?? [], createSavedView: createView.mutateAsync, deleteSavedView: removeView.mutateAsync, isSavingView: createView.isPending || removeView.isPending };
}

export function usePhase2ExternalIntegrationsAuthority(input: { enabled: boolean; businessId: string }) {
  const enabled = input.enabled && UUID_RE.test(input.businessId);
  const queryClient = useQueryClient();
  const queryKey = ["zatca", input.businessId, "external-integrations-upgrade107"] as const;
  const state = useQuery({
    queryKey,
    queryFn: () => import("./api").then(({ getPhase2ExternalIntegrationsApi }) => getPhase2ExternalIntegrationsApi()),
    enabled,
    staleTime: 5_000,
    refetchOnWindowFocus: true,
  });
  const refresh = async () => { await queryClient.invalidateQueries({ queryKey }); };
  const create = useMutation({ mutationFn: (payload: import("./api").Phase2ExternalIntegrationWriteInput) => import("./api").then(({ createPhase2ExternalIntegrationApi }) => createPhase2ExternalIntegrationApi(payload)), onSuccess: refresh });
  const update = useMutation({ mutationFn: ({ integrationId, payload }: { integrationId: string; payload: import("./api").Phase2ExternalIntegrationWriteInput }) => import("./api").then(({ updatePhase2ExternalIntegrationApi }) => updatePhase2ExternalIntegrationApi(integrationId, payload)), onSuccess: refresh });
  const lifecycle = useMutation({ mutationFn: ({ integrationId, action, revision }: { integrationId: string; action: "pause" | "resume" | "revoke"; revision: number }) => import("./api").then(({ transitionPhase2ExternalIntegrationApi }) => transitionPhase2ExternalIntegrationApi(integrationId, { businessId: input.businessId, action, revision })), onSuccess: refresh });
  const rotate = useMutation({ mutationFn: ({ integrationId, revision }: { integrationId: string; revision: number }) => import("./api").then(({ rotatePhase2ExternalIntegrationCredentialApi }) => rotatePhase2ExternalIntegrationCredentialApi(integrationId, { businessId: input.businessId, revision })), onSuccess: refresh });
  return { enabled, state, create, update, lifecycle, rotate, isSaving: create.isPending || update.isPending || lifecycle.isPending || rotate.isPending, refetch: state.refetch };
}

export function usePhase2PlatformOperationsAuthority(input: { enabled: boolean; loadOverview: boolean }) {
  const access = useQuery({
    queryKey: ["platform", "operations", "access", "upgrade108"],
    queryFn: () => import("./api").then(({ getPhase2PlatformOperationsAccessApi }) => getPhase2PlatformOperationsAccessApi()),
    enabled: input.enabled,
    staleTime: 60_000,
    refetchOnWindowFocus: true,
  });
  const allowed = access.data?.allowed === true;
  const queryClient = useQueryClient();
  const overviewKey = ["platform", "operations", "overview", "upgrade108"] as const;
  const overview = useQuery({
    queryKey: overviewKey,
    queryFn: () => import("./api").then(({ getPhase2PlatformOperationsApi }) => getPhase2PlatformOperationsApi()),
    enabled: input.enabled && input.loadOverview && allowed,
    staleTime: 5_000,
    refetchOnWindowFocus: true,
  });
  const supportAction = useMutation({
    mutationFn: (payload: { businessId: string; action: import("./api").Phase2PlatformSupportActionServer["action"]; target: string; reason: string; ticketReference?: string }) => import("./api").then(({ createPhase2PlatformSupportActionApi }) => createPhase2PlatformSupportActionApi(payload)),
    onSuccess: async () => { await queryClient.invalidateQueries({ queryKey: overviewKey }); },
  });
  const load = (query: { q?: string; state?: string; page?: number; pageSize?: number } = {}) => import("./api").then(({ getPhase2PlatformOperationsApi }) => getPhase2PlatformOperationsApi(query));
  return { access, allowed, overview, supportAction, load, refetch: overview.refetch };
}
