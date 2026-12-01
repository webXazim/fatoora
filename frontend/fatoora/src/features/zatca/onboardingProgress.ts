import type { BusinessAccount } from "../documents/types";
import type { Phase2IntegrationProfile, Phase2IssuingBranchRecord, Phase2ProductionSetupReadModel } from "./server/types";

export type Phase2SetupStage = "business" | "unit" | "connect" | "checks" | "enable";

export function phase2OnboardingProgress({ business, profile, setup, branches }: {
  business: BusinessAccount;
  profile: Phase2IntegrationProfile | null;
  setup?: Phase2ProductionSetupReadModel;
  branches: Phase2IssuingBranchRecord[];
}) {
  // Never reuse another unit's readiness or test-environment credentials.
  const selected = profile?.environment === "production" && (!profile.business || profile.business === business.id) ? profile : null;
  const readiness = selected && setup?.profile.id === selected.id ? setup.readiness : undefined;
  const complete = (key: string) => readiness?.steps?.find((step) => step.key === key)?.status === "complete";
  const identity = readiness?.steps?.find((step) => step.key === "business_identity");
  const businessComplete = identity ? complete("business_identity") : Boolean(
    (business.legal_name || business.name)?.trim() && /^3\d{13}3$/.test(String(business.vat_number || "").trim())
    && business.commercial_registration_number?.trim(),
  );
  const activeBranches = branches.filter((branch) => branch.status === "active");
  const unitComplete = businessComplete && Boolean(selected?.is_active && selected.phase2_enabled
    && selected.solution_name?.trim() && selected.device_id?.trim()
    && activeBranches.some((branch) => branch.id === selected.issuing_branch));
  const connected = unitComplete && complete("compliance_onboarding");
  const checksComplete = connected && complete("compliance_checks") && complete("production_csid");
  const ready = checksComplete && readiness?.status === "ready_for_business_use";
  const stages: { key: Phase2SetupStage; title: string; complete: boolean }[] = [
    { key: "business", title: "Business details", complete: businessComplete },
    { key: "unit", title: "Invoice location & unit", complete: unitComplete },
    { key: "connect", title: "Connect with OTP", complete: connected },
    { key: "checks", title: "ZATCA checks", complete: checksComplete },
    { key: "enable", title: "Start invoicing", complete: ready },
  ];
  const next = stages.find((stage) => !stage.complete) ?? stages[stages.length - 1];
  return { stages, next, ready, completed: stages.filter((stage) => stage.complete).length, hasActiveBranch: activeBranches.length > 0 };
}
