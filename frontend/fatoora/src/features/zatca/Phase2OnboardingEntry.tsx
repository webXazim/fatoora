import { ArrowRight, Building2, CircleAlert, ExternalLink, KeyRound, Monitor, RefreshCw, ShieldCheck } from "lucide-react";

import PrototypeButton from "../../workspace/components/PrototypeButton";
import type { BusinessAccount } from "../documents/types";
import { phase2OnboardingProgress } from "./onboardingProgress";
import Phase2OnboardingSteps from "./Phase2OnboardingSteps";
import type { Phase2IntegrationProfile, Phase2IssuingBranchRecord, Phase2ProductionSetupReadModel } from "./server";

type Props = {
  business: BusinessAccount;
  selectedProfile: Phase2IntegrationProfile | null;
  branches: Phase2IssuingBranchRecord[];
  setup?: Phase2ProductionSetupReadModel;
  setupError?: string;
  loading?: boolean;
  canManage: boolean;
  onOpenBusiness: () => void;
  onOpenSetup: () => void;
  onOpenUnits: () => void;
  onOpenBranches: () => void;
  onOpenSimulation: () => void;
  onRefresh: () => void;
};

export default function Phase2OnboardingEntry({ business, selectedProfile, branches, setup, setupError, loading, canManage, onOpenBusiness, onOpenSetup, onOpenUnits, onOpenBranches, onOpenSimulation, onRefresh }: Props) {
  const progress = phase2OnboardingProgress({ business, profile: selectedProfile, setup, branches });
  const content = {
    business: { icon: Building2, title: "Confirm your business details", detail: "Use the legal seller details registered with ZATCA.", items: ["Legal business name", "VAT registration number", "Commercial registration number"], label: "Complete business details", action: onOpenBusiness, allowed: business.can_manage === true },
    unit: { icon: Monitor, title: progress.hasActiveBranch ? "Add your invoicing unit" : "Add your invoice location", detail: "Choose the branch that issues invoices, then register this CS Fatoora invoicing unit for it.", items: ["Issuing branch and its address", "A name for this invoicing unit", "A unique unit identifier"], label: progress.hasActiveBranch ? "Set up invoicing unit" : "Add issuing branch", action: progress.hasActiveBranch ? onOpenUnits : onOpenBranches, allowed: canManage },
    connect: { icon: KeyRound, title: "Connect to ZATCA with an OTP", detail: "Get a new onboarding code from FATOORA, then enter it in CS Fatoora to connect this unit.", items: ["Sign in to the official FATOORA portal", "Choose Onboard New Solution Unit/Device", "Return here and enter the current OTP"], label: "Enter ZATCA OTP", action: onOpenSetup, allowed: canManage },
    checks: { icon: ShieldCheck, title: "Complete the required ZATCA checks", detail: "CS Fatoora prepares the sample documents. Run their checks, then request this unit’s production credential when all results pass.", items: ["Prepare the required invoice and note samples", "Run checks and review ZATCA’s results", "Request the production credential"], label: "Continue ZATCA checks", action: onOpenSetup, allowed: canManage },
    enable: { icon: ShieldCheck, title: "Review and enable invoicing", detail: "Review the final connection and readiness checks before sending real invoices.", items: ["Confirm the production credential is active", "Complete the test and readiness requirements", "Approve production use in Production Controls"], label: "Review final setup", action: onOpenSetup, allowed: canManage },
  }[progress.next.key];
  const Icon = content.icon;
  const title = progress.ready ? "Production invoicing is ready" : content.title;
  const nextIndex = progress.stages.findIndex((stage) => stage.key === progress.next.key);
  const waiting = loading || Boolean(setupError);

  return <div className="ui-v2-page-stack ui-v2-zatca-onboarding">
    <div className="ui-v2-page-header">
      <div className="ui-v2-page-header__copy">
        <span className="ui-v2-eyebrow">ZATCA Phase 2 · Getting started</span>
        <h1 className="ui-v2-title-lg">Set up e-invoicing</h1>
        <p className="ui-v2-body">Connect {business.legal_name || business.name} to ZATCA. We’ll guide you through each step.</p>
      </div>
      <PrototypeButton size="sm" variant="quiet" onClick={onRefresh} disabled={loading}><RefreshCw size={14} /> Refresh progress</PrototypeButton>
    </div>
    <Phase2OnboardingSteps stages={progress.stages} />
    <section className="ui-v2-zatca-onboarding__next" aria-busy={loading}>
      <div className="ui-v2-zatca-onboarding__icon"><Icon size={24} /></div>
      <div className="ui-v2-zatca-onboarding__copy">
        <span className="ui-v2-eyebrow">{progress.ready ? "Setup complete" : `Step ${nextIndex + 1} of ${progress.stages.length}`}</span>
        <h2 className="ui-v2-title-md">{title}</h2>
        <p className="ui-v2-body">{progress.ready ? "Review this invoicing unit’s connection and readiness." : content.detail}</p>
        {!progress.ready ? <ul>{content.items.map((item) => <li key={item}>{item}</li>)}</ul> : null}
        {progress.next.key === "connect" ? <a className="ui-v2-zatca-onboarding__portal" href="https://fatoora.zatca.gov.sa/" target="_blank" rel="noopener noreferrer">Open FATOORA <ExternalLink size={14} /></a> : null}
        {setupError ? <div className="ui-v2-zatca-security-note" role="alert"><CircleAlert size={15} /><span>{setupError} Refresh progress to try again.</span></div> : null}
        <div className="ui-v2-zatca-actions-cluster"><PrototypeButton variant="primary" onClick={content.action} disabled={waiting || !content.allowed}>{loading ? "Checking progress…" : content.label}<ArrowRight size={15} /></PrototypeButton></div>
        {!content.allowed ? <p className="ui-v2-body">Ask your business administrator to complete this step. Your account can view the progress.</p> : null}
      </div>
    </section>
    <div className="ui-v2-zatca-onboarding__footer">
      <span>{progress.completed} of {progress.stages.length} steps complete · Progress is saved automatically.</span>
      <button type="button" onClick={onOpenSimulation}>Open simulation <ArrowRight size={13} /></button>
    </div>
  </div>;
}
