import {
  AlertTriangle,
  Building2,
  Check,
  ChevronRight,
  Clock3,
  FileCheck2,
  KeyRound,
  Monitor,
  RefreshCw,
  ServerCog,
  ShieldCheck,
} from "lucide-react";
import { useEffect, useMemo, useState } from "react";

import PrototypeButton from "../../workspace/components/PrototypeButton";
import PrototypeFormDrawer, { PrototypeFormCancelButton, PrototypeFormContext, PrototypeFormFooter, PrototypeFormSection, PrototypeFormSubmitButton } from "../../workspace/components/PrototypeFormDrawer";
import PrototypeStatus from "../../workspace/components/PrototypeStatus";
import type { BusinessAccount, Document } from "../documents/types";
import type { Phase2AccessContext } from "../../workspace/features/phase2/phase2Access";
import type {
  Phase2IntegrationProfile,
  Phase2ProductionOnboardingStep,
  Phase2ProductionSetupReadModel,
} from "./server";
import type { Phase2BeginOnboardingInput, Phase2ComplianceSampleResponse, Phase2ComplianceSampleScenario, Phase2ControlJobReceiptResponse } from "./server/api";

type Props = {
  business: BusinessAccount;
  profiles: Phase2IntegrationProfile[];
  documents: Document[];
  selectedProfile: Phase2IntegrationProfile | null;
  model?: Phase2ProductionSetupReadModel;
  access: Phase2AccessContext;
  onSelectProfile: (profileId: string) => void;
  onRefresh: () => void;
  onBeginOnboarding: (input: Phase2BeginOnboardingInput) => Promise<Phase2ControlJobReceiptResponse>;
  onPrepareComplianceSample: (scenario: Phase2ComplianceSampleScenario) => Promise<Phase2ComplianceSampleResponse>;
  onRunComplianceCheck: (documentId: string) => Promise<Phase2ControlJobReceiptResponse>;
  onRequestProductionCsid: () => Promise<Phase2ControlJobReceiptResponse>;
  onOpenEInvoicing: () => void;
  onOpenDevices: (deviceId?: string) => void;
  onOpenBranches: (branchId?: string) => void;
  onOpenProductionControls: () => void;
  onOpenBusiness: () => void;
};

type ComplianceScenario = {
  invoice_profile?: string;
  invoice_kind?: string;
  complete?: boolean;
};

function titleCase(value?: string) {
  return String(value || "Not available").replaceAll("_", " ").replace(/\b\w/g, (match) => match.toUpperCase());
}

function statusTone(value?: string) {
  const normalized = String(value || "").toLowerCase();
  if (["complete", "ready", "approved", "healthy", "enabled", "ready_for_business_use"].includes(normalized)) return "success" as const;
  if (["attention", "attention_needed", "warning", "in_progress", "ready_to_complete_onboarding"].includes(normalized)) return "warning" as const;
  if (["blocked", "failed", "error", "revoked"].includes(normalized)) return "danger" as const;
  return "neutral" as const;
}

function formatDate(value?: string | null) {
  if (!value) return "Not available";
  const parsed = new Date(value);
  return Number.isNaN(parsed.getTime()) ? value : parsed.toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" });
}

function stepIcon(step?: Phase2ProductionOnboardingStep) {
  switch (step?.key) {
    case "business_identity": return <Building2 size={18} />;
    case "production_profile": return <ServerCog size={18} />;
    case "egs_device": return <Monitor size={18} />;
    case "compliance_checks": return <FileCheck2 size={18} />;
    case "compliance_onboarding":
    case "production_csid":
    case "credential_lifecycle": return <KeyRound size={18} />;
    default: return <ShieldCheck size={18} />;
  }
}

function SummaryFact({ label, value }: { label: string; value: string }) {
  return <div className="ui-v2-zatca-summary-fact"><span>{label}</span><strong>{value || "—"}</strong></div>;
}

function errorMessage(error: unknown) {
  if (!error || typeof error !== "object") return "The server rejected this onboarding action.";
  const direct = (error as { message?: string }).message;
  const response = (error as { response?: { data?: unknown } }).response?.data;
  if (response && typeof response === "object") {
    const row = response as Record<string, unknown>;
    const detail = row.detail || row.message;
    if (typeof detail === "string" && detail.trim()) return detail;
    const nested = row.error;
    if (nested && typeof nested === "object") {
      const message = (nested as Record<string, unknown>).message;
      if (typeof message === "string" && message.trim()) return message;
    }
  }
  return direct || "The server rejected this onboarding action.";
}

function profileMetadata(profile?: Phase2IntegrationProfile | null, key?: string) {
  const value = key ? profile?.metadata?.[key] : undefined;
  return typeof value === "string" ? value : "";
}

function documentScenario(document: Document) {
  const invoiceKind = document.definition_code === "credit_note" ? "credit_note" : document.definition_code === "debit_note" ? "debit_note" : document.definition_code === "vat_invoice" ? "invoice" : "";
  const invoiceProfile = String(document.invoice_profile || document.metadata?.invoice_profile || (document.phase2_lane === "b2c" ? "simplified" : "standard"));
  return { invoiceKind, invoiceProfile };
}

function complianceCandidate(document: Document, profileId: string, scenario: ComplianceScenario) {
  const identity = documentScenario(document);
  const boundProfile = String(document.metadata?.zatca_profile_id || "");
  return document.workspace_area === "phase2"
    && String(document.document_mode || "").includes("production")
    && document.zatca_snapshot_frozen === true
    && String(document.status || "").toLowerCase() === "draft"
    && document.metadata?.zatca_compliance_sample === true
    && !String(document.zatca_submission_reference || "").trim()
    && boundProfile === profileId
    && identity.invoiceProfile === String(scenario.invoice_profile || "")
    && identity.invoiceKind === String(scenario.invoice_kind || "");
}

function StepDetail({ step, model }: { step: Phase2ProductionOnboardingStep; model: Phase2ProductionSetupReadModel }) {
  const profile = model.profile;
  const readiness = model.readiness;
  const business = readiness.business;
  const common = (
    <>
      <div className="ui-v2-zatca-identity-banner">
        <span>{step.blocking && statusTone(step.status) === "danger" ? <AlertTriangle size={16} /> : <ShieldCheck size={16} />}</span>
        <div><strong>{step.label || "Readiness check"}</strong><p>{step.message || "The backend has not returned a business-readable message for this readiness step."}</p></div>
      </div>
      <div className="ui-v2-zatca-security-note"><ShieldCheck size={15} /><span>Credential secrets remain server managed. Private keys, Compliance/Production CSID secrets and raw certificate material are never rendered by this production screen.</span></div>
    </>
  );

  if (step.key === "business_identity") return <>{common}<div className="ui-v2-zatca-summary-grid"><SummaryFact label="Legal name" value={business?.legal_name || business?.name || "Not configured"} /><SummaryFact label="VAT registration" value={business?.vat_number_present ? "Configured" : "Missing"} /><SummaryFact label="Commercial registration" value={business?.commercial_registration_number_present ? "Configured" : "Missing"} /><SummaryFact label="Workspace" value={business?.name || "Current business"} /></div></>;
  if (step.key === "production_profile") return <>{common}<div className="ui-v2-zatca-summary-grid"><SummaryFact label="Profile" value={profile.display_name || profile.name || "Production profile"} /><SummaryFact label="Environment" value={titleCase(profile.environment)} /><SummaryFact label="Transport" value={titleCase(profile.transport_mode)} /><SummaryFact label="Profile state" value={profile.is_active ? "Active" : "Inactive"} /><SummaryFact label="Phase 2" value={profile.phase2_enabled === false ? "Disabled" : "Enabled"} /><SummaryFact label="Onboarding" value={titleCase(profile.onboarding_status)} /></div></>;
  if (step.key === "egs_device") return <>{common}<div className="ui-v2-zatca-summary-grid"><SummaryFact label="Solution" value={profile.solution_name || "Not configured"} /><SummaryFact label="EGS / device" value={profile.device_id || "Not configured"} /><SummaryFact label="Issuing branch" value={profile.branch_name || "Not configured"} /><SummaryFact label="Certificate serial" value={profile.certificate_serial_number || "Not available"} /></div></>;
  if (step.key === "compliance_onboarding") return <>{common}<div className="ui-v2-zatca-summary-grid"><SummaryFact label="Onboarding" value={titleCase(profile.onboarding_status)} /><SummaryFact label="Compliance CSID" value={profile.csid_reference_masked || "Not issued"} /><SummaryFact label="Compliance certificate" value={profile.certificate_reference_masked || "Not issued"} /><SummaryFact label="CSR" value={profile.csr_reference_masked || "Not available"} /></div></>;
  if (step.key === "production_csid") return <>{common}<div className="ui-v2-zatca-summary-grid"><SummaryFact label="Production CSID" value={profile.production_csid_reference_masked || "Not issued"} /><SummaryFact label="Production certificate" value={profile.production_certificate_reference_masked || "Not issued"} /><SummaryFact label="Certificate issued" value={formatDate(profile.certificate_issued_at)} /><SummaryFact label="Certificate expiry" value={formatDate(profile.certificate_expires_at)} /></div></>;
  if (step.key === "credential_lifecycle") return <>{common}<div className="ui-v2-zatca-summary-grid"><SummaryFact label="Certificate serial" value={profile.certificate_serial_number || "Not available"} /><SummaryFact label="Issued" value={formatDate(profile.certificate_issued_at)} /><SummaryFact label="Expires" value={formatDate(profile.certificate_expires_at)} /><SummaryFact label="Last profile error" value={profile.last_error || "None reported"} /></div></>;
  return <>{common}<div className="ui-v2-zatca-check-list"><div className="ui-v2-zatca-check"><span>{statusTone(step.status) === "success" ? <Check size={13} /> : <Clock3 size={13} />}</span><div><strong>{titleCase(step.status)}</strong><small>{step.blocking ? "This check can block production readiness." : "This is an advisory production-readiness check."}</small></div></div></div></>;
}

export default function Phase2ProductionSetup({ business, profiles, documents, selectedProfile, model, access, onSelectProfile, onRefresh, onBeginOnboarding, onPrepareComplianceSample, onRunComplianceCheck, onRequestProductionCsid, onOpenEInvoicing, onOpenDevices, onOpenBranches, onOpenProductionControls, onOpenBusiness }: Props) {
  const steps = model?.readiness.steps ?? [];
  const [selectedStepKey, setSelectedStepKey] = useState("");
  const [otp, setOtp] = useState("");
  const [onboardingDrawerOpen, setOnboardingDrawerOpen] = useState(false);
  const [branchName, setBranchName] = useState("");
  const [locationAddress, setLocationAddress] = useState("");
  const [businessCategory, setBusinessCategory] = useState("");
  const [memberTin, setMemberTin] = useState("");
  const vatGroup = String(business.vat_number || "").replace(/\D/g, "")[10] === "1";
  const [invoiceType, setInvoiceType] = useState<Phase2BeginOnboardingInput["invoiceType"]>("1100");
  const [productionCsidConfirmed, setProductionCsidConfirmed] = useState(false);
  const [busyAction, setBusyAction] = useState("");
  const [actionMessage, setActionMessage] = useState("");
  const [actionError, setActionError] = useState("");

  useEffect(() => {
    setSelectedStepKey("");
    setOtp("");
    setOnboardingDrawerOpen(false);
    setBranchName(selectedProfile?.branch_name || profileMetadata(selectedProfile, "branch_name"));
    setLocationAddress(profileMetadata(selectedProfile, "csr_location_address"));
    setBusinessCategory(profileMetadata(selectedProfile, "csr_industry_business_category"));
    setMemberTin(profileMetadata(selectedProfile, "csr_organization_unit_name"));
    const storedInvoiceType = profileMetadata(selectedProfile, "csr_invoice_type");
    setInvoiceType(storedInvoiceType === "1000" || storedInvoiceType === "0100" ? storedInvoiceType : "1100");
    setProductionCsidConfirmed(false);
    setActionMessage("");
    setActionError("");
  }, [selectedProfile?.id]);

  const selectedStep = steps.find((step) => step.key === selectedStepKey)
    ?? steps.find((step) => step.blocking && statusTone(step.status) !== "success")
    ?? steps.find((step) => statusTone(step.status) !== "success")
    ?? steps[0];
  const progress = model?.readiness.progress;
  const ready = model?.readiness.status === "ready_for_business_use";
  const businessReady = Boolean((business.legal_name || business.name)?.trim() && /^3\d{13}3$/.test(String(business.vat_number || "").trim()) && business.commercial_registration_number?.trim());
  const profileLabel = selectedProfile?.display_name || selectedProfile?.name || selectedProfile?.device_id || "Production profile";
  const sandboxCount = useMemo(() => profiles.filter((profile) => String(profile.environment || "").toLowerCase() !== "production").length, [profiles]);
  const canManage = access.zatcaPermissions.includes("zatca.setup.manage");
  const complianceCredentialsPresent = Boolean(selectedProfile?.csid_reference_masked && selectedProfile?.certificate_reference_masked && selectedProfile?.private_key_reference_masked);
  const productionCredentialsPresent = Boolean(selectedProfile?.production_csid_reference_masked && selectedProfile?.production_certificate_reference_masked);
  const complianceStep = steps.find((step) => step.key === "compliance_checks");
  const complianceData = (complianceStep?.data || {}) as Record<string, unknown>;
  const scenarios = Array.isArray(complianceData.scenarios) ? complianceData.scenarios as ComplianceScenario[] : [];
  const complianceComplete = complianceData.complete === true || (scenarios.length > 0 && scenarios.every((scenario) => scenario.complete));

  const candidatesByScenario = useMemo(() => {
    const map = new Map<string, Document>();
    if (!selectedProfile) return map;
    const sorted = [...documents].sort((a, b) => String(b.updated_at || "").localeCompare(String(a.updated_at || "")));
    for (const scenario of scenarios) {
      const key = `${scenario.invoice_profile}:${scenario.invoice_kind}`;
      const candidate = sorted.find((document) => complianceCandidate(document, selectedProfile.id, scenario));
      if (candidate) map.set(key, candidate);
    }
    return map;
  }, [documents, scenarios, selectedProfile]);

  const runAction = async (key: string, action: () => Promise<Phase2ControlJobReceiptResponse>) => {
    setBusyAction(key);
    setActionError("");
    setActionMessage("");
    try {
      const response = await action();
      setActionMessage(response.message || "The authoritative Rust ZATCA job was queued.");
      setSelectedStepKey("");
      onRefresh();
      return true;
    } catch (error) {
      setActionError(errorMessage(error));
      return false;
    } finally {
      setBusyAction("");
    }
  };

  const runComplianceSamplePreparation = async (key: string, scenario: ComplianceScenario) => {
    const invoice_profile = scenario.invoice_profile === "simplified" ? "simplified" : "standard";
    const invoice_kind = scenario.invoice_kind === "credit_note" ? "credit_note" : scenario.invoice_kind === "debit_note" ? "debit_note" : "invoice";
    setBusyAction(`sample:${key}`);
    setActionError("");
    setActionMessage("");
    try {
      const response = await onPrepareComplianceSample({ invoice_profile, invoice_kind });
      setActionMessage(`Prepared isolated ${titleCase(invoice_profile)} ${titleCase(invoice_kind)} compliance sample. It is frozen and ready for the compliance check.`);
      if (!response.document?.id) throw new Error("The compliance sample document was not returned by the server.");
      await onRunComplianceCheck(response.document.id);
      setActionMessage(`Prepared and queued ${titleCase(invoice_profile)} ${titleCase(invoice_kind)}. Waiting for ZATCA's result.`);
      setSelectedStepKey("");
      onRefresh();
    } catch (error) {
      setActionError(errorMessage(error));
    } finally {
      setBusyAction("");
    }
  };

  const submitOnboarding = async () => {
    const submittedOtp = otp.trim();
    setOtp("");
    const queued = await runAction("onboarding", () => onBeginOnboarding({
      otp: submittedOtp,
      branchName,
      locationAddress,
      businessCategory,
      memberTin: vatGroup ? memberTin : undefined,
      invoiceType,
    }));
    if (queued) setOnboardingDrawerOpen(false);
  };

  return (
    <>
      <div className="ui-v2-page-header ui-v2-phase2-page-header">
        <div className="ui-v2-page-header__copy">
          <span className="ui-v2-eyebrow">ZATCA Phase 2 · Production onboarding</span>
          <h1 className="ui-v2-title-lg">Setup & Readiness</h1>
          <p className="ui-v2-body">Complete each step to connect your invoicing unit to ZATCA. Progress updates as your connection and checks finish.</p>
        </div>
        <div className="ui-v2-page-header__actions">
          <PrototypeButton size="sm" variant="secondary" onClick={onRefresh}><RefreshCw size={13} /> Refresh</PrototypeButton>
          <PrototypeStatus tone={statusTone(model?.readiness.status)}>{titleCase(model?.readiness.status || (selectedProfile ? "checking" : "not started"))}</PrototypeStatus>
        </div>
      </div>

      {!selectedProfile ? (
        <div className="ui-v2-page-stack">
          <section className="ui-v2-section">
            <div className="ui-v2-section__header"><div className="ui-v2-section__copy"><h2 className="ui-v2-title-sm"><Building2 size={17} /> {businessReady ? "Add your invoice location and unit" : "Complete your business details first"}</h2><p className="ui-v2-body">{businessReady ? "Add the branch that issues invoices, then create an invoicing unit for that branch. You can connect it with a FATOORA OTP next." : "Enter your legal business name, VAT number and commercial registration before connecting to ZATCA."}</p></div><PrototypeStatus tone="warning">Not configured</PrototypeStatus></div>
            <div className="ui-v2-zatca-summary-grid"><SummaryFact label="Business" value={business.legal_name || business.name} /><SummaryFact label="VAT registration" value={business.vat_number || "Not configured"} /><SummaryFact label="Commercial registration" value={business.commercial_registration_number || "Not configured"} /><SummaryFact label="Other environment profiles" value={String(sandboxCount)} /></div>
            <div className="ui-v2-zatca-security-note"><ShieldCheck size={15} /><span>Each invoicing unit is connected separately. Your progress is retained when you return to the overview.</span></div><div className="ui-v2-form-actions">{businessReady ? <><PrototypeButton onClick={() => onOpenBranches()} disabled={!canManage}>Add issuing branch</PrototypeButton><PrototypeButton variant="secondary" onClick={() => onOpenDevices()} disabled={!canManage}>Set up invoicing unit</PrototypeButton></> : <PrototypeButton onClick={onOpenBusiness} disabled={!business.can_manage}>Complete business details</PrototypeButton>}</div>
          </section>
        </div>
      ) : model ? (
        <div className="ui-v2-zatca-setup">
          <aside className="ui-v2-zatca-steps" aria-label="Server ZATCA production readiness stages">
            <div className="ui-v2-zatca-steps__summary">
              <span>Production readiness</span>
              <strong>{progress?.completed ?? 0} of {progress?.total ?? steps.length} complete</strong>
              {profiles.filter((profile) => String(profile.environment || "").toLowerCase() === "production").length > 1 ? (
                <select className="ui-v2-select" aria-label="Production integration profile" value={selectedProfile.id} onChange={(event) => onSelectProfile(event.target.value)}>
                  {profiles.filter((profile) => String(profile.environment || "").toLowerCase() === "production").map((profile) => <option key={profile.id} value={profile.id}>{profile.display_name || profile.name || profile.device_id || profile.id}</option>)}
                </select>
              ) : <small>{profileLabel}</small>}
            </div>
            {steps.map((step, index) => {
              const complete = statusTone(step.status) === "success";
              return <button key={step.key} type="button" data-active={selectedStep?.key === step.key ? "true" : "false"} data-complete={complete ? "true" : "false"} aria-current={selectedStep?.key === step.key ? "step" : undefined} onClick={() => setSelectedStepKey(step.key)}><span>{complete ? <Check size={13} /> : index + 1}</span><div><strong>{step.label || titleCase(step.key)}</strong><small>{titleCase(step.status)}</small></div></button>;
            })}
          </aside>

          <section className="ui-v2-zatca-setup__content">
            <div className="ui-v2-phase2-control-access"><ShieldCheck size={15} /><div><strong>Server-authoritative onboarding</strong><span>{access.zatcaRoleLabel} · {access.zatcaScopeLabel}. {canManage ? "This role may run the migrated onboarding actions." : "This role is view-only for onboarding."}</span></div></div>
            {actionError ? <div className="ui-v2-zatca-identity-banner"><span><AlertTriangle size={16} /></span><div><strong>Action not completed</strong><p>{actionError}</p></div></div> : null}
            {actionMessage ? <div className="ui-v2-zatca-security-note"><Clock3 size={15} /><span>{actionMessage} Readiness will refresh from the server as the durable job progresses.</span></div> : null}

            {selectedStep ? <div className="ui-v2-zatca-setup-panel"><div className="ui-v2-zatca-setup-panel__header"><span>{stepIcon(selectedStep)}</span><div><small>{selectedStep.label || titleCase(selectedStep.key)}</small><h2>{selectedStep.label || titleCase(selectedStep.key)}</h2><p>{selectedStep.message || model.readiness.summary || "Server readiness state"}</p></div><div className="ui-v2-zatca-setup-panel__status"><PrototypeStatus tone={statusTone(selectedStep.status)}>{titleCase(selectedStep.status)}</PrototypeStatus></div></div><div className="ui-v2-zatca-setup-panel__body">
              <StepDetail step={selectedStep} model={model} />

              {selectedStep.key === "business_identity" ? <div className="ui-v2-zatca-actions-cluster"><PrototypeButton onClick={onOpenBusiness} disabled={!business.can_manage}>Complete business details</PrototypeButton></div> : null}
              {selectedStep.key === "production_profile" ? <div className="ui-v2-zatca-actions-cluster"><PrototypeButton onClick={() => onOpenDevices()} disabled={!canManage}>Review invoicing unit</PrototypeButton></div> : null}

              {selectedStep.key === "compliance_onboarding" && !complianceCredentialsPresent ? (
                <div className="ui-v2-page-stack" data-zatca-onboarding-action="rust-begin-onboarding">
                  <div className="ui-v2-zatca-security-note"><KeyRound size={15} /><span>Obtain a current OTP from the official FATOORA portal for this EGS. The server will generate the CSR and request its Compliance CSID.</span></div>
                  <div className="ui-v2-zatca-actions-cluster"><PrototypeButton variant="primary" disabled={!canManage || busyAction !== ""} onClick={() => setOnboardingDrawerOpen(true)}>Enter OTP and begin onboarding</PrototypeButton></div>
                </div>
              ) : null}

              {selectedStep.key === "compliance_checks" ? (
                <div className="ui-v2-page-stack" data-zatca-onboarding-action="rust-compliance-checks">
                  {scenarios.length ? scenarios.map((scenario) => {
                    const key = `${scenario.invoice_profile}:${scenario.invoice_kind}`;
                    const candidate = candidatesByScenario.get(key);
                    return <div className="ui-v2-zatca-check" key={key}><span>{scenario.complete ? <Check size={13} /> : <Clock3 size={13} />}</span><div><strong>{titleCase(scenario.invoice_profile)} · {titleCase(scenario.invoice_kind)}</strong><small>{scenario.complete ? "Passed and retained by the backend." : candidate ? `Ready isolated sample: ${candidate.document_number || candidate.title || candidate.id}` : "No isolated frozen compliance sample exists yet."}</small></div>{!scenario.complete && candidate ? <PrototypeButton size="sm" variant="secondary" disabled={!canManage || busyAction !== ""} onClick={() => { void runAction(`compliance:${key}`, () => onRunComplianceCheck(candidate.id)); }}>{busyAction === `compliance:${key}` ? "Queueing…" : "Run check"}</PrototypeButton> : !scenario.complete ? <PrototypeButton size="sm" variant="secondary" disabled={!canManage || !complianceCredentialsPresent || busyAction !== ""} onClick={() => { void runComplianceSamplePreparation(key, scenario); }}>{busyAction === `sample:${key}` ? "Preparing…" : "Prepare and run check"}</PrototypeButton> : null}</div>;
                  }) : <div className="ui-v2-zatca-security-note"><Clock3 size={15} /><span>The backend did not return a compliance-scenario matrix for this profile.</span></div>}
                  {!complianceComplete && scenarios.some((scenario) => !scenario.complete && !candidatesByScenario.has(`${scenario.invoice_profile}:${scenario.invoice_kind}`)) ? <div className="ui-v2-zatca-security-note"><AlertTriangle size={15} /><span>Missing scenarios are prepared only by the authoritative Rust compliance-sample service. Samples are isolated from the business E-Invoicing register, frozen to this production profile, never sent to customers, and cannot enter live clearance/reporting.</span></div> : null}
                </div>
              ) : null}

              {selectedStep.key === "production_csid" && !productionCredentialsPresent ? (
                <div className="ui-v2-page-stack" data-zatca-onboarding-action="rust-production-csid">
                  <label className="ui-v2-check-row"><input type="checkbox" checked={productionCsidConfirmed} onChange={(event) => setProductionCsidConfirmed(event.target.checked)} /><span>I confirm the required compliance scenarios are complete and this is the intended production EGS profile.</span></label>
                  <div className="ui-v2-zatca-security-note"><ShieldCheck size={15} /><span>Rust rechecks compliance coverage and the Compliance CSID before contacting ZATCA. The returned Production CSID/secret is written directly to the server secret store and only masked references return to this UI.</span></div>
                  <div className="ui-v2-zatca-actions-cluster"><PrototypeButton variant="primary" disabled={!canManage || busyAction !== "" || !productionCsidConfirmed || !complianceComplete || !complianceCredentialsPresent} onClick={() => { void runAction("production-csid", onRequestProductionCsid); }}>{busyAction === "production-csid" ? "Requesting…" : "Request Production CSID"}</PrototypeButton></div>
                </div>
              ) : null}

              {selectedStep.key === "credential_lifecycle" ? <div className="ui-v2-zatca-security-note"><ShieldCheck size={15} /><span>Production credential lifecycle is server-authoritative. Renewal uses a fresh OTP/private-key/CSR generation and the dedicated renewal contract; revocation is recorded only after FATOORA portal confirmation. Use Invoicing Units to manage the credential generation lifecycle.</span></div> : null}

              <div className="ui-v2-zatca-setup-actions"><span>{model.readiness.summary || "Readiness is evaluated by the backend."} Last checked {formatDate(model.readiness.checked_at)}.</span><div className="ui-v2-zatca-actions-cluster"><PrototypeButton size="sm" variant="secondary" onClick={onRefresh}>Refresh server readiness</PrototypeButton><PrototypeButton size="sm" variant="quiet" onClick={onOpenProductionControls}>Production controls</PrototypeButton>{selectedStep.key === "egs_device" ? <><PrototypeButton size="sm" variant="quiet" onClick={() => onOpenBranches()}>Issuing branches</PrototypeButton><PrototypeButton size="sm" variant="quiet" onClick={() => onOpenDevices(selectedProfile?.device_id || selectedProfile?.id)}>Invoicing units</PrototypeButton></> : null}<PrototypeButton variant="primary" onClick={onOpenEInvoicing}>Open E-Invoicing <ChevronRight size={14} /></PrototypeButton></div></div>
            </div></div> : null}
            {!ready && model.readiness.next_action?.label ? <div className="ui-v2-zatca-security-note"><Clock3 size={15} /><span>Backend next action: <strong>{model.readiness.next_action.label}</strong>. Profile/EGS administration and cutover are now server-backed. Credential renewal/revocation is managed from Invoicing Units through the dedicated authoritative lifecycle.</span></div> : null}
          </section>
        </div>
      ) : null}
      {onboardingDrawerOpen && selectedProfile ? <PrototypeFormDrawer
        eyebrow="ZATCA Phase 2 · FATOORA onboarding"
        title="Connect this EGS to FATOORA"
        description="This connects a production unit to ZATCA's production service. Invoice sending remains separately controlled by Production Controls."
        onClose={() => { setOnboardingDrawerOpen(false); setOtp(""); }}
        onSubmit={(event) => { event.preventDefault(); void submitOnboarding(); }}
        dirty={Boolean(otp || locationAddress || businessCategory)}
        submitting={busyAction === "onboarding"}
        validationErrors={actionError ? [actionError] : []}
        context={<PrototypeFormContext icon={<KeyRound size={16} />} title={profileLabel} meta={`${business.legal_name || business.name} · VAT ${business.vat_number || "not configured"}`} />}
        footer={<PrototypeFormFooter note="The OTP is used once by the server job and is never stored in this browser."><PrototypeFormCancelButton>Cancel</PrototypeFormCancelButton><PrototypeFormSubmitButton disabled={!canManage || !otp.trim() || !branchName.trim() || !locationAddress.trim() || !businessCategory.trim() || (vatGroup && !/^\d{10}$/.test(memberTin))}>Begin onboarding</PrototypeFormSubmitButton></PrototypeFormFooter>}
      >
        <PrototypeFormSection title="1. Confirm EGS details" description="These values are used to create the CSR for this production unit.">
          <div className="ui-v2-form-grid ui-v2-zatca-drawer-grid">
            <label><span>Issuing branch *</span><input className="ui-v2-input" value={branchName} onChange={(event) => setBranchName(event.target.value)} /></label>
            <label><span>EGS location / address *</span><input className="ui-v2-input" value={locationAddress} onChange={(event) => setLocationAddress(event.target.value)} /></label>
            <label><span>Business category *</span><input className="ui-v2-input" value={businessCategory} onChange={(event) => setBusinessCategory(event.target.value)} /></label>
            {vatGroup ? <label><span>VAT group member TIN *</span><input className="ui-v2-input" inputMode="numeric" maxLength={10} pattern="[0-9]{10}" required value={memberTin} onChange={(event) => setMemberTin(event.target.value)} /><small>Enter this member’s 10-digit TIN from its VAT group registration.</small></label> : null}
            <label><span>Invoice capability</span><select className="ui-v2-input" value={invoiceType} onChange={(event) => setInvoiceType(event.target.value as Phase2BeginOnboardingInput["invoiceType"])}><option value="1100">Standard + Simplified</option><option value="1000">Standard only</option><option value="0100">Simplified only</option></select></label>
          </div>
        </PrototypeFormSection>
        <PrototypeFormSection title="2. Enter FATOORA OTP" description="Use the production FATOORA portal, choose Onboard New Solution Unit/Device, and enter its OTP within one hour. A simulation OTP cannot connect this unit.">
          <p><a href="https://fatoora.zatca.gov.sa/" target="_blank" rel="noopener noreferrer">Open the official FATOORA portal</a></p>
          <label><span>Current OTP *</span><input className="ui-v2-input" type="password" inputMode="numeric" autoComplete="one-time-code" value={otp} onChange={(event) => setOtp(event.target.value)} /></label>
        </PrototypeFormSection>
      </PrototypeFormDrawer> : null}
    </>
  );
}
