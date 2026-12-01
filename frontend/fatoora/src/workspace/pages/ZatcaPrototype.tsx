import {
  AlertTriangle,
  ArrowRight,
  BadgeCheck,
  Building2,
  Check,
  ChevronRight,
  Clock3,
  FileCheck2,
  FileText,
  KeyRound,
  MapPin,
  Monitor,
  Plus,
  ServerCog,
  ShieldCheck,
} from "lucide-react";
import { useEffect, useState, type ReactNode } from "react";

import PrototypeButton from "../components/PrototypeButton";
import PrototypeStatus from "../components/PrototypeStatus";
import { phase2EInvoices, phase2SubmissionEvents } from "../features/phase2/fixtures";
import { getPhase2OperationalStatus, phase2NeedsAttention, phase2OperationalTone } from "../features/phase2/phase2EInvoicingStatus";
import { activatePhase2ProductionCredential, addPhase2Device, completePhase2DeviceCompliance, createPhase2DevicePrototypeData, formatPhase2DeviceDate, getActivePhase2Device, getCredentialHealth, verifyPhase2Device, type Phase2DevicePrototypeData } from "../features/phase2/phase2DeviceLifecycle";
import { canPhase2ComplianceAction, phase2RequiredRole, type Phase2ProductionControlsState } from "../features/phase2/phase2ProductionControls";
import type { Phase2AccessContext } from "../features/phase2/phase2Access";
import { getPhase2IssuingBranch, type Phase2IssuingStructureData } from "../features/phase2/phase2IssuingStructure";
import type { Phase2AccountingRole, Phase2EInvoice, Phase2SubmissionEvent } from "../features/phase2/types";

type ZatcaView = "overview" | "setup";

type ZatcaSubmissionRow = {
  id: string;
  profile: string;
  type: string;
  action: string;
  status: string;
  tone: Phase2SubmissionEvent["tone"];
  time: string;
};

type Props = {
  initialView?: ZatcaView;
  onViewChange?: (view: ZatcaView) => void;
  onOpenEInvoicing?: () => void;
  onOpenSetup?: () => void;
  onOpenDocument?: (invoiceId: string) => void;
  onOpenActionCenter?: () => void;
  onOpenSubmissionOperations?: () => void;
  onOpenProductionControls?: () => void;
  role: Phase2AccountingRole;
  access: Phase2AccessContext;
  controls: Phase2ProductionControlsState;
  showTabs?: boolean;
  invoices?: Phase2EInvoice[];
  submissionEvents?: Phase2SubmissionEvent[];
  deviceData?: Phase2DevicePrototypeData;
  onDeviceDataChange?: (data: Phase2DevicePrototypeData) => void;
  onOpenDevices?: (deviceId?: string) => void;
  onOpenBranches?: (branchId?: string) => void;
  issuingStructure: Phase2IssuingStructureData;
  setupEnabled?: boolean;
};

const setupSteps = [
  { id: 1, label: "Legal seller", detail: "Taxpayer identity" },
  { id: 2, label: "Issuing branches", detail: "Registered locations" },
  { id: 3, label: "Invoicing units", detail: "EGS mapping" },
  { id: 4, label: "FATOORA OTP", detail: "Compliance CSID" },
  { id: 5, label: "Compliance checks", detail: "Required scenarios" },
  { id: 6, label: "Production CSID", detail: "Live access" },
  { id: 7, label: "Ready", detail: "Operational" },
];

export default function ZatcaPrototype({ initialView = "overview", onViewChange, onOpenEInvoicing, onOpenSetup, onOpenDocument, onOpenActionCenter, onOpenSubmissionOperations, onOpenProductionControls, onOpenDevices, onOpenBranches, role, access, controls, showTabs = true, invoices = phase2EInvoices, submissionEvents = phase2SubmissionEvents, deviceData: controlledDeviceData, onDeviceDataChange, issuingStructure, setupEnabled = true }: Props) {
  const [view, setView] = useState<ZatcaView>(initialView);
  const [localDeviceData, setLocalDeviceData] = useState<Phase2DevicePrototypeData>(() => createPhase2DevicePrototypeData());
  const deviceData = controlledDeviceData ?? localDeviceData;
  const changeDeviceData = onDeviceDataChange ?? setLocalDeviceData;
  const activeDevice = getActivePhase2Device(deviceData);
  const credentialHealth = getCredentialHealth(activeDevice);

  useEffect(() => {
    setView(initialView);
  }, [initialView]);

  function changeView(next: ZatcaView) {
    if (next === "setup" && !setupEnabled) return;
    setView(next);
    onViewChange?.(next);
  }

  return (
    <>
      <div className="ui-v2-page-header">
        <div className="ui-v2-page-header__copy">
          <span className="ui-v2-eyebrow">ZATCA Phase 2 · Saudi Arabia</span>
          <h1 className="ui-v2-title-lg">{view === "overview" ? "Phase 2 overview" : "Setup & readiness"}</h1>
          <p className="ui-v2-body">{view === "overview" ? "Production health, clearance, reporting, credentials and compliance exceptions." : "Connect and maintain this business for Phase 2 invoicing."}</p>
        </div>
        <div className="ui-v2-page-header__actions">
          <PrototypeStatus tone={activeDevice?.productionEnabled ? (credentialHealth.tone === "warning" ? "warning" : "success") : "neutral"}>{activeDevice?.productionEnabled ? (credentialHealth.tone === "warning" ? "Production attention" : "Production ready") : "Production not ready"}</PrototypeStatus>
          {view === "setup" && onOpenProductionControls ? <PrototypeButton size="sm" variant="quiet" onClick={onOpenProductionControls}>Production controls</PrototypeButton> : null}
        </div>
      </div>

      <div className="ui-v2-page-stack ui-v2-zatca-page">
        {access.zatcaScopeLabel !== "Entire business" ? <div className="ui-v2-phase2-scope-banner"><ShieldCheck size={14} /><div><strong>Scoped ZATCA access</strong><span>{access.zatcaRoleLabel} · {access.zatcaScopeLabel}</span></div></div> : null}
        {showTabs ? (
          <div className="ui-v2-tabs" role="tablist" aria-label="ZATCA workspace">
            {(setupEnabled ? ["overview", "setup"] as ZatcaView[] : ["overview"] as ZatcaView[]).map((item) => (
              <button key={item} className="ui-v2-tab" type="button" role="tab" aria-selected={view === item} tabIndex={view === item ? 0 : -1} onClick={() => changeView(item)}>
                {item === "overview" ? "Overview" : "Setup & readiness"}
              </button>
            ))}
          </div>
        ) : null}

        {view === "overview" ? <Overview invoices={invoices} submissionEvents={submissionEvents} deviceData={deviceData} issuingStructure={issuingStructure} onOpenSetup={onOpenSetup ?? (setupEnabled ? () => changeView("setup") : undefined)} onOpenBranches={onOpenBranches} onOpenEInvoicing={onOpenEInvoicing} onOpenDocument={onOpenDocument} onOpenActionCenter={onOpenActionCenter} onOpenSubmissionOperations={onOpenSubmissionOperations} onOpenDevices={onOpenDevices} /> : null}
        {view === "setup" && setupEnabled ? <Setup deviceData={deviceData} onDeviceDataChange={changeDeviceData} issuingStructure={issuingStructure} onOpenEInvoicing={onOpenEInvoicing} onOpenDevices={onOpenDevices} onOpenBranches={onOpenBranches} role={role} access={access} controls={controls} /> : null}
      </div>
    </>
  );
}

function Overview({ invoices, submissionEvents, deviceData, issuingStructure, onOpenSetup, onOpenBranches, onOpenEInvoicing, onOpenDocument, onOpenActionCenter, onOpenSubmissionOperations, onOpenDevices }: { invoices: Phase2EInvoice[]; submissionEvents: Phase2SubmissionEvent[]; deviceData: Phase2DevicePrototypeData; issuingStructure: Phase2IssuingStructureData; onOpenSetup?: () => void; onOpenBranches?: (branchId?: string) => void; onOpenEInvoicing?: () => void; onOpenDocument?: (invoiceId: string) => void; onOpenActionCenter?: () => void; onOpenSubmissionOperations?: () => void; onOpenDevices?: (deviceId?: string) => void }) {
  const [now, setNow] = useState(() => new Date());
  useEffect(() => {
    const timer = window.setInterval(() => setNow(new Date()), 60_000);
    return () => window.clearInterval(timer);
  }, []);
  const submissions = submissionEvents
    .filter((event) => ["Clearance", "Reporting", "Validation"].includes(event.action))
    .map((event) => {
      const invoice = invoices.find((item) => item.id === event.invoiceId);
      return { id: event.invoiceId, profile: invoice ? `${invoice.profile} · ${invoice.type}` : "Phase 2 document", type: invoice?.type ?? "VAT Invoice", action: event.action, status: event.status, tone: event.tone, time: event.occurredAt };
    });
  const attentionDocuments = invoices.filter((row) => phase2NeedsAttention(row, submissionEvents, now));
  const drafts = invoices.filter((row) => row.documentStatus === "Draft").length;
  const standardRows = invoices.filter((row) => row.submissionAction === "Clearance");
  const simplifiedRows = invoices.filter((row) => row.submissionAction === "Reporting");
  const standardCleared = standardRows.filter((row) => row.complianceStatus === "Cleared").length;
  const simplifiedReported = simplifiedRows.filter((row) => row.complianceStatus === "Reported").length;
  const simplifiedOverdue = simplifiedRows.filter((row) => getPhase2OperationalStatus(row, submissionEvents, now) === "Reporting overdue").length;
  const lastSuccess = submissions.find((row) => row.tone === "success" && (row.action === "Clearance" || row.action === "Reporting"))?.time ?? "No recent activity";
  const activeDevice = getActivePhase2Device(deviceData);
  const activeBranch = getPhase2IssuingBranch(issuingStructure, activeDevice?.branchId);
  const credentialHealth = getCredentialHealth(activeDevice, now);
  const credentialNeedsAttention = credentialHealth.tone !== "success";
  const attentionCount = attentionDocuments.length + (credentialNeedsAttention ? 1 : 0);

  return (
    <>
      <section className="ui-v2-zatca-health">
        <div className="ui-v2-zatca-health__main">
          <span className="ui-v2-zatca-health__icon"><ShieldCheck size={21} /></span>
          <div>
            <span>E-Invoicing production</span>
            <strong>{activeDevice?.productionEnabled ? "Ready for Phase 2 invoicing" : "Production setup not ready"}</strong>
            <small>{activeDevice?.name ?? "No active EGS unit"} · {credentialHealth.label} · Last ZATCA success {activeDevice?.lastZatcaSuccess ?? lastSuccess}</small>
          </div>
          <button type="button" className="ui-v2-zatca-health__manage" disabled={!onOpenSetup} onClick={() => onOpenSetup?.()}>Setup & readiness <ChevronRight size={14} /></button>
        </div>
        <div className="ui-v2-zatca-health__facts">
          <button type="button" className="ui-v2-zatca-health__fact-button" onClick={() => onOpenBranches?.(activeBranch?.id)}><span>Issuing branch</span><strong>{activeBranch?.name ?? "—"}</strong></button>
          <button type="button" className="ui-v2-zatca-health__fact-button" onClick={() => onOpenDevices?.(activeDevice?.id)}><span>Credential</span><strong>{credentialHealth.label}</strong></button>
          <div><span>Drafts</span><strong>{drafts}</strong></div>
          <div><span>Needs attention</span><strong>{attentionCount}</strong></div>
        </div>
      </section>

      <section className="ui-v2-section">
        <div className="ui-v2-section__header">
          <div className="ui-v2-section__copy"><h2 className="ui-v2-title-sm">Invoice operations</h2></div>
          {onOpenSubmissionOperations ? <div className="ui-v2-section__actions"><PrototypeButton variant="quiet" size="sm" onClick={onOpenSubmissionOperations}>Submission operations <ArrowRight size={14} /></PrototypeButton></div> : null}
        </div>
        <div className="ui-v2-zatca-lanes">
          <button type="button" className="ui-v2-zatca-lane" onClick={onOpenEInvoicing}>
            <div className="ui-v2-zatca-lane__heading"><span><FileCheck2 size={16} /></span><div><strong>Standard invoices</strong><small>Clearance before issue</small></div><ChevronRight size={15} /></div>
            <div className="ui-v2-zatca-lane__metrics"><div><span>Cleared</span><strong>{standardCleared}</strong></div><div><span>In workflow</span><strong>{Math.max(standardRows.length - standardCleared, 0)}</strong></div></div>
          </button>
          <button type="button" className="ui-v2-zatca-lane" onClick={onOpenEInvoicing}>
            <div className="ui-v2-zatca-lane__heading"><span><FileText size={16} /></span><div><strong>Simplified invoices</strong><small>Reporting after issue</small></div><ChevronRight size={15} /></div>
            <div className="ui-v2-zatca-lane__metrics"><div><span>Reported</span><strong>{simplifiedReported}</strong></div><div><span>{simplifiedOverdue ? "Overdue" : "Pending"}</span><strong>{simplifiedOverdue || Math.max(simplifiedRows.length - simplifiedReported, 0)}</strong></div></div>
          </button>
        </div>
      </section>

      <section className="ui-v2-section">
        <div className="ui-v2-section__header">
          <div className="ui-v2-section__copy"><h2 className="ui-v2-title-sm">Needs attention</h2></div>
          <div className="ui-v2-section__actions">{attentionCount && onOpenActionCenter ? <PrototypeButton variant="quiet" size="sm" onClick={onOpenActionCenter}>E-Invoicing Action Center <ArrowRight size={14} /></PrototypeButton> : null}{attentionCount ? <PrototypeStatus tone="warning">{attentionCount} open</PrototypeStatus> : <PrototypeStatus tone="success">Clear</PrototypeStatus>}</div>
        </div>
        {attentionCount ? (
          <div className="ui-v2-zatca-attention-list">
            {credentialNeedsAttention ? <button type="button" className="ui-v2-zatca-attention" onClick={() => onOpenDevices?.(activeDevice?.id)}><span className="ui-v2-zatca-attention__icon"><KeyRound size={16} /></span><span className="ui-v2-zatca-attention__copy"><strong>Production CSID</strong><small>{credentialHealth.detail}. Review the active invoicing unit before the credential becomes unavailable.</small></span><span className="ui-v2-zatca-attention__meta"><PrototypeStatus tone={credentialHealth.tone}>{credentialHealth.label}</PrototypeStatus><ChevronRight size={14} /></span></button> : null}
            {attentionDocuments.slice(0, 3).map((row) => {
              const event = submissionEvents.find((item) => item.invoiceId === row.id && (item.tone === "warning" || item.tone === "danger"));
              const operationalStatus = getPhase2OperationalStatus(row, submissionEvents, now);
              return <button type="button" key={row.id} className="ui-v2-zatca-attention" onClick={() => onOpenDocument?.(row.id)}>
                <span className="ui-v2-zatca-attention__icon"><AlertTriangle size={16} /></span>
                <span className="ui-v2-zatca-attention__copy"><strong>{row.id}</strong><small>{event?.detail ?? (operationalStatus === "Reporting overdue" ? "The 24-hour reporting deadline has passed. Report the issued payload as soon as possible." : `${row.submissionAction} requires review before continuing.`)}</small></span>
                <span className="ui-v2-zatca-attention__meta"><PrototypeStatus tone={phase2OperationalTone(operationalStatus)}>{operationalStatus}</PrototypeStatus><ChevronRight size={14} /></span>
              </button>;
            })}
          </div>
        ) : <div className="ui-v2-zatca-attention-empty"><Check size={16} /><span>No Phase 2 items require action.</span></div>}
      </section>

      <section className="ui-v2-section">
        <div className="ui-v2-section__header">
          <div className="ui-v2-section__copy"><h2 className="ui-v2-title-sm">Recent ZATCA activity</h2></div>
          <PrototypeButton variant="quiet" size="sm" onClick={onOpenEInvoicing}>Open E-Invoicing <ArrowRight size={14} /></PrototypeButton>
        </div>
        <SubmissionTable rows={submissions.slice(0, 5)} onOpenDocument={onOpenDocument} />
      </section>
    </>
  );
}

function Setup({ deviceData, onDeviceDataChange, issuingStructure, onOpenEInvoicing, onOpenDevices, onOpenBranches, role, access, controls }: { deviceData: Phase2DevicePrototypeData; onDeviceDataChange: (data: Phase2DevicePrototypeData) => void; issuingStructure: Phase2IssuingStructureData; onOpenEInvoicing?: () => void; onOpenDevices?: (deviceId?: string) => void; onOpenBranches?: (branchId?: string) => void; role: Phase2AccountingRole; access: Phase2AccessContext; controls: Phase2ProductionControlsState }) {
  const [step, setStep] = useState(1);
  const activeDevice = getActivePhase2Device(deviceData);
  const canManageDevices = canPhase2ComplianceAction(role, controls, "Manage invoicing units", access.zatcaPermissions);
  const deviceRequirement = phase2RequiredRole(controls, "Manage invoicing units");
  const activeBranches = issuingStructure.branches.filter((branch) => branch.status === "Active");
  const currentUnits = deviceData.devices.filter((device) => device.status !== "Retired");
  const productionUnits = currentUnits.filter((device) => device.productionEnabled && device.credential?.status !== "Revoked");
  const onboardingUnits = currentUnits.filter((device) => !device.productionEnabled || device.credential?.status === "Revoked");
  const onboardingDevice = onboardingUnits.find((device) => device.verification === "Required")
    ?? onboardingUnits.find((device) => !device.compliancePassed)
    ?? onboardingUnits[0]
    ?? activeDevice;
  const taxpayerComplete = issuingStructure.taxpayer.status === "Confirmed";
  const branchesComplete = activeBranches.length > 0;
  const unitsComplete = currentUnits.length > 0;
  const verificationAvailable = currentUnits.some((device) => device.verification === "Verified");
  const complianceAvailable = currentUnits.some((device) => device.verification === "Verified" && device.compliancePassed);
  const productionComplete = productionUnits.length > 0;
  const ready = Boolean(taxpayerComplete && branchesComplete && productionComplete);
  const completeByStep: Record<number, boolean> = {
    1: taxpayerComplete,
    2: branchesComplete,
    3: unitsComplete,
    4: verificationAvailable,
    5: complianceAvailable,
    6: productionComplete,
    7: ready,
  };
  const completedCount = Object.values(completeByStep).filter(Boolean).length;
  const setupSummary = ready
    ? onboardingUnits.length
      ? `Production ready · ${onboardingUnits.length} onboarding`
      : "Production ready"
    : `${completedCount} of 7 complete`;

  return (
    <div className="ui-v2-zatca-setup">
      <aside className="ui-v2-zatca-steps" aria-label="ZATCA onboarding stages">
        <div className="ui-v2-zatca-steps__summary">
          <span>Phase 2 setup</span>
          <strong>{setupSummary}</strong>
        </div>
        {setupSteps.map((item) => (
          <button key={item.id} type="button" data-active={step === item.id ? "true" : "false"} data-complete={completeByStep[item.id] ? "true" : "false"} aria-current={step === item.id ? "step" : undefined} onClick={() => setStep(item.id)}>
            <span>{completeByStep[item.id] ? <Check size={13} /> : item.id}</span>
            <div><strong>{item.label}</strong><small>{item.detail}</small></div>
          </button>
        ))}
      </aside>

      <section className="ui-v2-zatca-setup__content">
        {!canManageDevices && step >= 2 && step <= 6 ? <div className="ui-v2-phase2-control-access"><ShieldCheck size={15} /><div><strong>Setup is view only for this authorization</strong><span>{access.zatcaRoleLabel} · {access.zatcaScopeLabel}. {deviceRequirement} authority plus the explicit setup permission is required to change branches, EGS mapping, onboarding or production access.</span></div></div> : null}
        {step === 1 ? <SetupTaxpayer issuingStructure={issuingStructure} onNext={() => setStep(2)} /> : null}
        {step === 2 ? <SetupBranches issuingStructure={issuingStructure} deviceData={deviceData} onOpenBranches={onOpenBranches} onNext={() => setStep(3)} canManage={canManageDevices} requirement={deviceRequirement} /> : null}
        {step === 3 ? <SetupDevice deviceData={deviceData} onDeviceDataChange={onDeviceDataChange} issuingStructure={issuingStructure} onOpenDevices={onOpenDevices} onNext={() => setStep(4)} canManage={canManageDevices} requirement={deviceRequirement} /> : null}
        {step === 4 ? <SetupVerification deviceData={deviceData} onDeviceDataChange={onDeviceDataChange} onOpenDevices={onOpenDevices} onNext={() => setStep(5)} canManage={canManageDevices} requirement={deviceRequirement} /> : null}
        {step === 5 ? <SetupCompliance deviceData={deviceData} onDeviceDataChange={onDeviceDataChange} onNext={() => setStep(6)} canManage={canManageDevices} requirement={deviceRequirement} /> : null}
        {step === 6 ? <SetupProduction device={onboardingDevice} issuingStructure={issuingStructure} deviceData={deviceData} onDeviceDataChange={onDeviceDataChange} onOpenDevices={onOpenDevices} onNext={() => setStep(7)} canManage={canManageDevices} requirement={deviceRequirement} businessProductionReady={productionComplete} /> : null}
        {step === 7 ? <SetupReady device={activeDevice} issuingStructure={issuingStructure} onboardingCount={onboardingUnits.length} onOpenDevices={onOpenDevices} onOpenEInvoicing={onOpenEInvoicing} /> : null}
      </section>
    </div>
  );
}

function SetupTaxpayer({ issuingStructure, onNext }: { issuingStructure: Phase2IssuingStructureData; onNext: () => void }) {
  const taxpayer = issuingStructure.taxpayer;
  return (
    <SetupPanel icon={<Building2 size={18} />} eyebrow="Step 1 of 7" title="Legal seller / taxpayer" description="The VAT-registered legal supplier represented as the seller on Phase 2 invoices for this business." status={<PrototypeStatus tone={taxpayer.status === "Confirmed" ? "success" : "warning"}>{taxpayer.status}</PrototypeStatus>}>
      <div className="ui-v2-zatca-identity-banner">
        <span><ShieldCheck size={16} /></span>
        <div><strong>Legal seller = the selected business taxpayer</strong><p>{taxpayer.legalName} is the supplier/seller. The issuing branch contributes its registered address and additional seller ID; the EGS generates/signs/submits the document; the signed-in user is only the authorized operator.</p></div>
      </div>
      <div className="ui-v2-zatca-summary-grid">
        <SummaryFact label="Registered legal name" value={taxpayer.legalName} />
        <SummaryFact label="VAT registration" value={taxpayer.vatNumber} />
        <SummaryFact label="Commercial registration" value={taxpayer.crNumber} />
        <SummaryFact label="Country / currency" value={`${taxpayer.country} · ${taxpayer.currency}`} />
        <SummaryFact label="VAT group" value={taxpayer.vatGroupNumber || "Not configured"} />
        <SummaryFact label="Registered address" value={taxpayer.registeredAddress} />
      </div>
      <div className="ui-v2-zatca-check-list">
        <ReadinessCheck title="Tax identity confirmed" detail="Registered name and VAT identity are authoritative for Phase 2 seller resolution." />
        <ReadinessCheck title="Seller identity is protected" detail="Changing the legal taxpayer after production onboarding requires a governed configuration flow." />
      </div>
      <SetupActions note="The legal seller comes from the active business profile. Branch location and additional seller IDs are managed next; an EGS or user never becomes the seller."><PrototypeButton variant="primary" onClick={onNext}>Continue to branches <ArrowRight size={14} /></PrototypeButton></SetupActions>
    </SetupPanel>
  );
}

function SetupBranches({ issuingStructure, deviceData, onOpenBranches, onNext, canManage, requirement }: { issuingStructure: Phase2IssuingStructureData; deviceData: Phase2DevicePrototypeData; onOpenBranches?: (branchId?: string) => void; onNext: () => void; canManage: boolean; requirement: string }) {
  const activeCount = issuingStructure.branches.filter((branch) => branch.status === "Active").length;
  const productionReadyCount = issuingStructure.branches.filter((branch) => branch.status === "Active" && deviceData.devices.some((device) => device.branchId === branch.id && device.status === "Active" && device.productionEnabled && device.credential?.status !== "Revoked")).length;
  return <SetupPanel icon={<MapPin size={18} />} eyebrow="Step 2 of 7" title="Issuing branches" description="Confirm the registered locations that may issue invoices on behalf of this legal seller." status={<PrototypeStatus tone={activeCount ? "success" : "warning"}>{activeCount} active</PrototypeStatus>}>
    <div className="ui-v2-zatca-identity-banner">
      <span><Building2 size={16} /></span>
      <div><strong>Branch lifecycle is maintained outside the onboarding checklist</strong><p>Setup shows readiness only. Add/edit/default/inactivate actions, EGS ownership and historical branch evidence are managed in the Issuing Branches workspace.</p></div>
    </div>
    <div className="ui-v2-zatca-branch-list">
      {issuingStructure.branches.map((branch) => {
        const units = deviceData.devices.filter((device) => device.branchId === branch.id && device.status !== "Retired");
        const production = units.filter((device) => device.productionEnabled && device.credential?.status !== "Revoked").length;
        return <button type="button" className="ui-v2-zatca-branch-card ui-v2-zatca-branch-card--button" key={branch.id} onClick={() => onOpenBranches?.(branch.id)}>
          <div className="ui-v2-zatca-branch-card__head"><span><Building2 size={16} /></span><div><strong>{branch.name}</strong><small>{branch.code} · {branch.city}</small></div><div className="ui-v2-zatca-branch-card__statuses">{branch.isDefault ? <PrototypeStatus tone="neutral">Default</PrototypeStatus> : null}<PrototypeStatus tone={branch.status === "Active" ? (production ? "success" : "warning") : "neutral"}>{branch.status === "Active" ? (production ? "Production ready" : "No production EGS") : "Inactive"}</PrototypeStatus></div></div>
          <div className="ui-v2-zatca-branch-card__meta"><span><small>Additional seller ID</small><strong>{branch.sellerIdType} · {branch.sellerId}</strong></span><span><small>EGS units</small><strong>{units.length}</strong></span><span><small>Address</small><strong>{branch.address}</strong></span></div>
        </button>;
      })}
    </div>
    <div className="ui-v2-phase2-setup-branch-actions"><PrototypeButton size="sm" variant="secondary" disabled={!onOpenBranches} onClick={() => onOpenBranches?.()}><Building2 size={13} /> Manage issuing branches</PrototypeButton>{!canManage ? <span>View only · changes require {requirement}.</span> : <span>{productionReadyCount} branch{productionReadyCount === 1 ? "" : "es"} currently have a production-ready EGS path.</span>}</div>
    <SetupActions note="The legal seller VAT identity stays common. Each branch contributes its registered location and permitted additional seller ID, while EGS units provide the technical issuing path."><PrototypeButton variant="primary" disabled={!activeCount} onClick={onNext}>Continue to invoicing units <ArrowRight size={14} /></PrototypeButton></SetupActions>
  </SetupPanel>;
}

function SetupDevice({ deviceData, onDeviceDataChange, issuingStructure, onOpenDevices, onNext, canManage, requirement }: { deviceData: Phase2DevicePrototypeData; onDeviceDataChange: (data: Phase2DevicePrototypeData) => void; issuingStructure: Phase2IssuingStructureData; onOpenDevices?: (deviceId?: string) => void; onNext: () => void; canManage: boolean; requirement: string }) {
  const activeBranches = issuingStructure.branches.filter((branch) => branch.status === "Active");
  const defaultBranch = activeBranches.find((branch) => branch.isDefault) ?? activeBranches[0];
  const [adding, setAdding] = useState(false);
  const [deviceName, setDeviceName] = useState("");
  const [branchId, setBranchId] = useState(defaultBranch?.id ?? "");
  const [location, setLocation] = useState(defaultBranch?.city ?? "Riyadh");
  const activeCount = deviceData.devices.filter((device) => device.productionEnabled).length;

  function addDevice() {
    if (!canManage || !deviceName.trim()) return;
    const branch = getPhase2IssuingBranch(issuingStructure, branchId);
    if (!branch) return;
    const result = addPhase2Device(deviceData, { name: deviceName, branchId: branch.id, branch: branch.name, location: location.trim() || branch.city });
    onDeviceDataChange(result.data);
    setDeviceName("");
    setAdding(false);
  }

  return (
    <SetupPanel icon={<Monitor size={18} />} eyebrow="Step 3 of 7" title="Invoicing units" description="Map each EGS unit, device or ERP integration to exactly one issuing branch." status={<PrototypeStatus tone={activeCount ? "success" : "warning"}>{activeCount} production</PrototypeStatus>}>
      <div className="ui-v2-zatca-device-list">
        {deviceData.devices.filter((device) => device.status !== "Retired").map((device) => {
          const branch = getPhase2IssuingBranch(issuingStructure, device.branchId);
          return <div key={device.id} className="ui-v2-zatca-device-card">
            <div className="ui-v2-zatca-device-card__head"><span><Monitor size={16} /></span><div><strong>{device.name}</strong><small>{branch?.name ?? device.branch} · {device.id}</small></div><PrototypeStatus tone={device.status === "Active" ? "success" : device.status === "Verification required" ? "warning" : "neutral"}>{device.status}</PrototypeStatus></div>
            <div className="ui-v2-zatca-device-card__facts"><SummaryFact label="Issuing branch" value={branch?.code ?? "—"} compact /><SummaryFact label="Location" value={device.location} compact /><SummaryFact label="Verification" value={device.verification} compact /><SummaryFact label="Production" value={device.productionEnabled ? "Enabled" : "Unavailable"} compact /></div>
            {onOpenDevices ? <div className="ui-v2-zatca-device-card__actions"><PrototypeButton size="sm" variant="quiet" onClick={() => onOpenDevices(device.id)}>Manage unit</PrototypeButton></div> : null}
          </div>;
        })}
      </div>

      {adding ? <div className="ui-v2-zatca-inline-form"><div className="ui-v2-form-grid"><label className="ui-v2-field ui-v2-col-6"><span className="ui-v2-field__label">Unit name</span><input className="ui-v2-input" value={deviceName} onChange={(event) => setDeviceName(event.target.value)} placeholder="e.g. Jeddah ERP" autoFocus /></label><label className="ui-v2-field ui-v2-col-6"><span className="ui-v2-field__label">Issuing branch</span><select className="ui-v2-input" value={branchId} onChange={(event) => { const next = event.target.value; setBranchId(next); const branch = getPhase2IssuingBranch(issuingStructure, next); if (branch) setLocation(branch.city); }}>{activeBranches.map((branch) => <option key={branch.id} value={branch.id}>{branch.code} · {branch.name}</option>)}</select></label><label className="ui-v2-field ui-v2-col-6"><span className="ui-v2-field__label">Unit location</span><input className="ui-v2-input" value={location} onChange={(event) => setLocation(event.target.value)} /></label></div><div className="ui-v2-zatca-inline-form__actions"><PrototypeButton size="sm" variant="quiet" onClick={() => setAdding(false)}>Cancel</PrototypeButton><PrototypeButton size="sm" variant="primary" disabled={!canManage || !deviceName.trim() || !branchId} title={!canManage ? `Requires ${requirement}.` : undefined} onClick={addDevice}>Create unit</PrototypeButton></div></div> : <button type="button" className="ui-v2-zatca-add-action" disabled={!canManage || !activeBranches.length} title={!canManage ? `Requires ${requirement}.` : !activeBranches.length ? "Add an active issuing branch first." : undefined} onClick={() => setAdding(true)}><Plus size={14} /> Add invoicing unit</button>}

      <SetupActions note="Each EGS unit belongs to one branch and retains its own onboarding, credential and audit lifecycle."><PrototypeButton variant="primary" onClick={onNext}>Continue to verification <ArrowRight size={14} /></PrototypeButton></SetupActions>
    </SetupPanel>
  );
}

function SetupVerification({ deviceData, onDeviceDataChange, onOpenDevices, onNext, canManage, requirement }: { deviceData: Phase2DevicePrototypeData; onDeviceDataChange: (data: Phase2DevicePrototypeData) => void; onOpenDevices?: (deviceId?: string) => void; onNext: () => void; canManage: boolean; requirement: string }) {
  const [showOtp, setShowOtp] = useState(false);
  const [otp, setOtp] = useState("");
  const currentUnits = deviceData.devices.filter((device) => device.status !== "Retired");
  const pending = currentUnits.find((device) => device.verification === "Required");
  const verifiedCount = currentUnits.filter((device) => device.verification === "Verified").length;

  function verify() {
    if (!canManage || !pending || otp.length !== 6) return;
    onDeviceDataChange(verifyPhase2Device(deviceData, pending.id));
    setShowOtp(false);
    setOtp("");
  }

  return (
    <SetupPanel icon={<KeyRound size={18} />} eyebrow="Step 4 of 7" title="FATOORA OTP & Compliance CSID" description="Onboard each EGS unit with the OTP generated in FATOORA. Successful verification obtains compliance access for that unit." status={<PrototypeStatus tone={pending ? "warning" : "success"}>{pending ? `${verifiedCount} verified · ${currentUnits.length - verifiedCount} pending` : "All verified"}</PrototypeStatus>}>
      <div className="ui-v2-zatca-process-list">
        {currentUnits.map((unit) => <ProcessItem key={unit.id} done={unit.verification === "Verified"} title={unit.name} detail={unit.verification === "Verified" ? `Compliance CSID active · ${unit.id}` : `FATOORA OTP required · ${unit.id}`} />)}
      </div>
      {showOtp && pending ? <div className="ui-v2-zatca-otp-card"><div className="ui-v2-zatca-otp-card__head"><div><strong>Onboard {pending.name}</strong><small>Generate an OTP in FATOORA for this EGS unit, then enter the 6-digit code. The OTP is not stored after use.</small></div></div><label className="ui-v2-field"><span className="ui-v2-field__label">FATOORA onboarding OTP</span><input className="ui-v2-input ui-v2-zatca-otp-input" inputMode="numeric" autoComplete="one-time-code" maxLength={6} value={otp} onChange={(event) => setOtp(event.target.value.replace(/\D/g, "").slice(0, 6))} placeholder="000000" autoFocus /></label><div className="ui-v2-zatca-inline-form__actions"><PrototypeButton size="sm" variant="quiet" onClick={() => setShowOtp(false)}>Cancel</PrototypeButton><PrototypeButton size="sm" variant="primary" disabled={!canManage || otp.length !== 6} title={!canManage ? `Requires ${requirement}.` : undefined} onClick={verify}>Verify & obtain Compliance CSID</PrototypeButton></div></div> : pending ? <button type="button" className="ui-v2-zatca-add-action" disabled={!canManage} title={!canManage ? `Requires ${requirement}.` : undefined} onClick={() => setShowOtp(true)}><KeyRound size={14} /> Enter OTP for {pending.name}</button> : <div className="ui-v2-zatca-inline-success"><BadgeCheck size={16} /><span>All current invoicing units have completed FATOORA OTP verification.</span></div>}
      <SetupActions note={pending ? "Production can remain available through already-active EGS units while another unit is being onboarded." : "Compliance CSID access is scoped to each EGS unit; OTP values and secret credential material are never displayed later."}><div className="ui-v2-zatca-actions-cluster">{onOpenDevices ? <PrototypeButton size="sm" onClick={() => onOpenDevices(pending?.id ?? currentUnits[0]?.id)}>Manage units</PrototypeButton> : null}<PrototypeButton variant="primary" disabled={verifiedCount === 0} onClick={onNext}>Continue to compliance <ArrowRight size={14} /></PrototypeButton></div></SetupActions>
    </SetupPanel>
  );
}

function SetupCompliance({ deviceData, onDeviceDataChange, onNext, canManage, requirement }: { deviceData: Phase2DevicePrototypeData; onDeviceDataChange: (data: Phase2DevicePrototypeData) => void; onNext: () => void; canManage: boolean; requirement: string }) {
  const [checked, setChecked] = useState("Last checked 22 Aug 2026");
  const currentUnits = deviceData.devices.filter((device) => device.status !== "Retired");
  const waitingForOtp = currentUnits.find((device) => device.verification === "Required");
  const pending = currentUnits.find((device) => device.verification === "Verified" && !device.compliancePassed);
  const anyCompliancePassed = currentUnits.some((device) => device.compliancePassed);
  const checks = [["Standard tax invoice", "Clearance"], ["Standard credit note", "Clearance"], ["Standard debit note", "Clearance"], ["Simplified tax invoice", "Reporting"], ["Simplified credit note", "Reporting"], ["Simplified debit note", "Reporting"]];
  const checkStatus = waitingForOtp && !pending ? "Waiting for OTP" : pending ? "Pending" : "Passed";
  const checkTone = waitingForOtp || pending ? "warning" as const : "success" as const;
  function runChecks() {
    if (!canManage || !pending) return;
    onDeviceDataChange(completePhase2DeviceCompliance(deviceData, pending.id));
    setChecked("Passed just now");
  }
  return <SetupPanel icon={<FileCheck2 size={18} />} eyebrow="Step 5 of 7" title="Compliance checks" description="Use the unit's Compliance CSID to complete the applicable standard and simplified invoice/note scenarios before requesting production access." status={<PrototypeStatus tone={checkTone}>{waitingForOtp && !pending ? `${waitingForOtp.name} waiting for OTP` : pending ? `${pending.name} pending` : "Required checks passed"}</PrototypeStatus>}><div className="ui-v2-zatca-test-list">{checks.map(([label, detail]) => <ComplianceTest key={label} label={label} detail={detail} status={checkStatus} tone={checkTone} />)}</div><SetupActions note={pending ? `${pending.name} has compliance access but cannot receive a Production CSID until its required scenarios pass.` : waitingForOtp ? `${waitingForOtp.name} must complete FATOORA OTP onboarding before its compliance checks can start. Existing production units remain unaffected.` : `Applicable compliance scenarios passed · ${checked}`}><div className="ui-v2-zatca-actions-cluster">{pending ? <PrototypeButton size="sm" variant="primary" disabled={!canManage} title={!canManage ? `Requires ${requirement}.` : undefined} onClick={runChecks}>{`Run checks for ${pending.name}`}</PrototypeButton> : waitingForOtp ? <PrototypeButton size="sm" disabled>Complete OTP first</PrototypeButton> : <PrototypeButton size="sm" variant="secondary" disabled={!canManage} title={!canManage ? `Requires ${requirement}.` : undefined} onClick={() => setChecked("Checked just now")}>Refresh checks</PrototypeButton>}<PrototypeButton variant="primary" disabled={!anyCompliancePassed} onClick={onNext}>Continue to Production CSID <ArrowRight size={14} /></PrototypeButton></div></SetupActions></SetupPanel>;
}

function SetupProduction({ device, issuingStructure, deviceData, onDeviceDataChange, onOpenDevices, onNext, canManage, requirement, businessProductionReady }: { device?: ReturnType<typeof getActivePhase2Device>; issuingStructure: Phase2IssuingStructureData; deviceData: Phase2DevicePrototypeData; onDeviceDataChange: (data: Phase2DevicePrototypeData) => void; onOpenDevices?: (deviceId?: string) => void; onNext: () => void; canManage: boolean; requirement: string; businessProductionReady: boolean }) {
  const health = getCredentialHealth(device);
  const branch = getPhase2IssuingBranch(issuingStructure, device?.branchId);
  const verified = device?.verification === "Verified";
  const eligible = Boolean(device && verified && device.compliancePassed && device.complianceAccess?.status === "Active");
  const needsProductionCsid = Boolean(device && eligible && (!device.productionEnabled || !device.credential || device.credential.status === "Revoked"));
  const productionStageLabel = !device ? "No EGS unit" : !verified ? "OTP required" : !device.compliancePassed ? "Compliance required" : needsProductionCsid ? "Ready to issue" : health.label;
  const productionStageTone = !device || !verified || !device.compliancePassed || needsProductionCsid ? "warning" as const : health.tone;
  function activate() {
    if (!canManage || !device || !eligible) return;
    onDeviceDataChange(activatePhase2ProductionCredential(deviceData, device.id));
  }
  return <SetupPanel icon={<ServerCog size={18} />} eyebrow="Step 6 of 7" title="Production CSID" description="Issue live ZATCA production access only after the selected EGS unit completes OTP onboarding and compliance checks." status={<PrototypeStatus tone={productionStageTone}>{productionStageLabel}</PrototypeStatus>}>
    <div className="ui-v2-zatca-summary-grid ui-v2-zatca-summary-grid--three"><SummaryFact label="Environment" value="Production" /><SummaryFact label="Issuing branch" value={branch?.name ?? "—"} /><SummaryFact label="Invoicing unit" value={device?.name ?? "—"} /><SummaryFact label="Compliance CSID" value={device?.complianceAccess?.status ?? "Not issued"} /><SummaryFact label="Production CSID" value={device?.credential && device.productionEnabled ? "Issued" : device?.credential?.status === "Revoked" ? "Revoked" : "Not issued"} /><SummaryFact label="Expiry" value={formatPhase2DeviceDate(device?.credential?.expiresAt)} /></div>
    <div className="ui-v2-zatca-security-note"><ShieldCheck size={15} /><span>Private keys, secrets, OTPs and full credential material remain outside the visible business workspace.</span></div>
    {needsProductionCsid ? <div className="ui-v2-zatca-identity-banner"><span><ServerCog size={16} /></span><div><strong>{device?.name} is ready for production access</strong><p>Its Compliance CSID and required checks are complete. Request the Production CSID to activate this EGS unit for live submission.</p></div></div> : !eligible && device && !device.productionEnabled ? <div className="ui-v2-zatca-identity-banner"><span><ShieldCheck size={16} /></span><div><strong>{device.name} is not ready for Production CSID yet</strong><p>{!verified ? "Complete FATOORA OTP onboarding first." : "Complete the required compliance checks first."} Existing active production units are not interrupted.</p></div></div> : null}
    <SetupActions note={needsProductionCsid ? "Production CSID is bound to this EGS unit and its mapped issuing branch." : businessProductionReady ? health.tone === "warning" ? `${health.detail}. Production remains available, but renewal should be completed before expiry.` : "At least one complete taxpayer → branch → EGS production path is active." : "Complete OTP onboarding and compliance checks before requesting production access."}><div className="ui-v2-zatca-actions-cluster">{needsProductionCsid ? <PrototypeButton size="sm" variant="primary" disabled={!canManage} title={!canManage ? `Requires ${requirement}.` : undefined} onClick={activate}>Request Production CSID</PrototypeButton> : !eligible && device && !device.productionEnabled && onOpenDevices ? <PrototypeButton size="sm" onClick={() => onOpenDevices(device.id)}>Complete unit onboarding</PrototypeButton> : onOpenDevices ? <PrototypeButton size="sm" onClick={() => onOpenDevices(device?.id)}>Manage production access</PrototypeButton> : null}<PrototypeButton variant="primary" disabled={!businessProductionReady && !device?.productionEnabled} onClick={onNext}>Review readiness <ArrowRight size={14} /></PrototypeButton></div></SetupActions>
  </SetupPanel>;
}

function SetupReady({ device, issuingStructure, onboardingCount, onOpenDevices, onOpenEInvoicing }: { device?: ReturnType<typeof getActivePhase2Device>; issuingStructure: Phase2IssuingStructureData; onboardingCount: number; onOpenDevices?: (deviceId?: string) => void; onOpenEInvoicing?: () => void }) {
  const health = getCredentialHealth(device);
  const branch = getPhase2IssuingBranch(issuingStructure, device?.branchId);
  const ready = Boolean(device?.productionEnabled && device.verification === "Verified" && device.compliancePassed && health.tone !== "danger" && branch?.status === "Active");
  return <SetupPanel icon={<ShieldCheck size={18} />} eyebrow="Step 7 of 7" title="Ready" description="Business readiness requires at least one complete taxpayer, issuing-branch and EGS production path; additional units may be onboarded independently." status={<PrototypeStatus tone={ready ? (health.tone === "warning" ? "warning" : "success") : "danger"}>{ready ? health.tone === "warning" ? "Production ready · renewal due" : "Production ready" : "Action required"}</PrototypeStatus>}>
    <div className={ready ? "ui-v2-zatca-ready" : "ui-v2-zatca-ready ui-v2-zatca-ready--warning"}><span>{ready ? <Check size={19} /> : <AlertTriangle size={19} />}</span><div><strong>{ready ? "Ready for ZATCA Phase 2" : "Production access needs attention"}</strong><p>{ready ? `${issuingStructure.taxpayer.legalName} · ${branch?.name ?? "Issuing branch"} · ${device?.name ?? "EGS unit"}${onboardingCount ? ` · ${onboardingCount} additional unit${onboardingCount === 1 ? "" : "s"} onboarding` : ""}` : "Resolve taxpayer, branch or EGS production readiness before compliance operations continue."}</p></div></div>
    <div className="ui-v2-zatca-ready-grid"><SummaryFact label="Taxpayer" value={issuingStructure.taxpayer.legalName} /><SummaryFact label="VAT registration" value={issuingStructure.taxpayer.vatNumber} /><SummaryFact label="Issuing branch" value={branch?.name ?? "—"} /><SummaryFact label="Production EGS" value={device?.name ?? "—"} /><SummaryFact label="Standard invoices" value={ready ? "Clearance ready" : "Blocked"} /><SummaryFact label="Simplified invoices" value={ready ? "Reporting ready" : "Blocked"} /></div>
    <SetupActions note={health.tone === "warning" ? `${health.detail}. Production remains available, but renewal is due.` : ready ? onboardingCount ? "The business is production ready; onboarding another EGS unit does not interrupt active production units." : "Legal seller, issuing branch and EGS path resolve automatically when creating Phase 2 invoices." : "Resolve setup before issuing Phase 2 documents."}><div className="ui-v2-zatca-actions-cluster">{onOpenDevices ? <PrototypeButton size="sm" onClick={() => onOpenDevices(device?.id)}>Manage invoicing units</PrototypeButton> : null}<PrototypeButton variant="primary" disabled={!onOpenEInvoicing || !ready} onClick={onOpenEInvoicing}>Open E-Invoicing <ArrowRight size={14} /></PrototypeButton></div></SetupActions>
  </SetupPanel>;
}

function SummaryFact({ label, value, compact = false }: { label: string; value: string; compact?: boolean }) {
  return <div className={compact ? "ui-v2-zatca-summary-fact ui-v2-zatca-summary-fact--compact" : "ui-v2-zatca-summary-fact"}><span>{label}</span><strong>{value}</strong></div>;
}

function ReadinessCheck({ title, detail }: { title: string; detail: string }) {
  return <div className="ui-v2-zatca-check"><span><Check size={13} /></span><div><strong>{title}</strong><small>{detail}</small></div></div>;
}

function SetupActions({ note, children }: { note: string; children: ReactNode }) {
  return <div className="ui-v2-zatca-setup-actions"><span>{note}</span>{children}</div>;
}

function ProcessItem({ done = false, title, detail }: { done?: boolean; title: string; detail: string }) {
  return <div className="ui-v2-zatca-process-item" data-done={done ? "true" : "false"}><span>{done ? <Check size={13} /> : <Clock3 size={13} />}</span><div><strong>{title}</strong><small>{detail}</small></div></div>;
}

function ComplianceTest({ label, detail, status, tone = "success" }: { label: string; detail: string; status: string; tone?: "success" | "warning" }) {
  return <div className="ui-v2-zatca-test"><span className="ui-v2-zatca-test__icon"><Check size={14} /></span><div><strong>{label}</strong><small>{detail}</small></div><PrototypeStatus tone={tone}>{status}</PrototypeStatus></div>;
}

function SubmissionTable({ rows, onOpenDocument }: { rows: ZatcaSubmissionRow[]; onOpenDocument?: (invoiceId: string) => void }) {
  return <div className="ui-v2-table-wrap"><table className="ui-v2-table ui-v2-zatca-table"><thead><tr><th>Document</th><th>Profile</th><th>Action</th><th>Status</th><th>Time</th><th className="ui-v2-cell-actions"><span className="ui-v2-sr-only">Action</span></th></tr></thead><tbody>{rows.map((row) => <tr key={`${row.id}-${row.action}`}><td><span className="ui-v2-table__primary"><strong>{row.id}</strong><span>{row.type}</span></span></td><td>{row.profile}</td><td>{row.action}</td><td><PrototypeStatus tone={row.tone}>{row.status}</PrototypeStatus></td><td>{row.time}</td><td><button type="button" className="ui-v2-row-action" aria-label={`Open ${row.id}`} onClick={() => onOpenDocument?.(row.id)}><ChevronRight size={15} /></button></td></tr>)}</tbody></table></div>;
}


function SetupPanel({ icon, eyebrow, title, description, status, children }: { icon: ReactNode; eyebrow: string; title: string; description: string; status?: ReactNode; children: ReactNode }) {
  return <div className="ui-v2-zatca-setup-panel"><div className="ui-v2-zatca-setup-panel__header"><span>{icon}</span><div><small>{eyebrow}</small><h2>{title}</h2><p>{description}</p></div>{status ? <div className="ui-v2-zatca-setup-panel__status">{status}</div> : null}</div><div className="ui-v2-zatca-setup-panel__body">{children}</div></div>;
}
