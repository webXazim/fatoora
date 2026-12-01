import { AlertTriangle, ArrowLeft, Building2, CheckCircle2, Laptop2, LockKeyhole, RefreshCw, ServerCog, ShieldCheck, XCircle } from "lucide-react";
import { useEffect, useMemo, useState } from "react";

import PrototypeButton from "../../workspace/components/PrototypeButton";
import PrototypeFormDrawer, { PrototypeFormCancelButton, PrototypeFormContext, PrototypeFormFooter, PrototypeFormSection, PrototypeFormSubmitButton } from "../../workspace/components/PrototypeFormDrawer";
import PrototypeStatus from "../../workspace/components/PrototypeStatus";
import type { Phase2AccessContext } from "../../workspace/features/phase2/phase2Access";
import type { Phase2IntegrationProfile, Phase2ProductionCutoverReadiness } from "./server";

type Props = {
  profiles: Phase2IntegrationProfile[];
  selectedProfile?: Phase2IntegrationProfile;
  cutover?: Phase2ProductionCutoverReadiness;
  access: Phase2AccessContext;
  isLoading?: boolean;
  mutationPending?: boolean;
  mutationError?: unknown;
  onBack: () => void;
  onSelectProfile: (profileId: string) => void;
  onRefresh: () => void;
  onApproveCutover: (input: { confirmation: string; notes?: string }) => Promise<unknown>;
  onRevokeCutover: (reason: string) => Promise<unknown>;
  onOpenSetup: () => void;
  onOpenUnits: () => void;
  onOpenBranches: () => void;
};

function titleCase(value?: string) {
  return String(value || "").replace(/[_-]+/g, " ").replace(/\b\w/g, (letter) => letter.toUpperCase()) || "—";
}

function errorText(error: unknown) {
  if (!error || typeof error !== "object") return "";
  const response = (error as { response?: { data?: unknown } }).response?.data;
  if (typeof response === "string") return response;
  if (response && typeof response === "object") {
    const row = response as Record<string, unknown>;
    for (const key of ["detail", "zatca", "confirmation", "reason", "non_field_errors"]) {
      const value = row[key];
      if (typeof value === "string") return value;
      if (Array.isArray(value) && value.length) return String(value[0]);
    }
  }
  if ("message" in error && typeof (error as { message?: unknown }).message === "string") return String((error as { message?: unknown }).message);
  return "The server rejected the production-control change.";
}

function toneForCheck(status?: string) {
  const value = String(status || "").toLowerCase();
  if (["passed", "ready", "approved", "success"].includes(value)) return "success" as const;
  if (["blocked", "failed", "error"].includes(value)) return "danger" as const;
  if (["warning", "attention"].includes(value)) return "warning" as const;
  return "neutral" as const;
}

export default function Phase2ProductionControls({ profiles, selectedProfile, cutover, access, isLoading, mutationPending, mutationError, onBack, onSelectProfile, onRefresh, onApproveCutover, onRevokeCutover, onOpenSetup, onOpenUnits, onOpenBranches }: Props) {
  const productionProfiles = useMemo(() => profiles.filter((row) => String(row.environment || "").toLowerCase() === "production"), [profiles]);
  const [confirmation, setConfirmation] = useState("");
  const [notes, setNotes] = useState("");
  const [revocationReason, setRevocationReason] = useState("");
  const [notice, setNotice] = useState("");
  const [controlAction, setControlAction] = useState<"approve" | "revoke" | null>(null);
  const [actionError, setActionError] = useState("");
  const canManageCutover = access.zatcaPermissions.includes("zatca.policy.manage");
  const requiredConfirmation = cutover?.required_confirmation || "";
  const checks = cutover?.checks ?? [];

  useEffect(() => {
    setConfirmation("");
    setNotes("");
    setRevocationReason("");
    setNotice("");
    setControlAction(null);
    setActionError("");
  }, [selectedProfile?.id]);

  async function approve() {
    setNotice("");
    setActionError("");
    try {
      await onApproveCutover({ confirmation, notes });
      setConfirmation("");
      setNotes("");
      setControlAction(null);
      setNotice("Production approval saved.");
    } catch (error) { setActionError(errorText(error)); }
  }

  async function revoke() {
    setNotice("");
    if (!revocationReason.trim()) return;
    setActionError("");
    try {
      await onRevokeCutover(revocationReason.trim());
      setRevocationReason("");
      setControlAction(null);
      setNotice("Production approval revoked.");
    } catch (error) { setActionError(errorText(error)); }
  }

  return (
    <div className="ui-v2-page-stack ui-v2-zatca-controls">
      <div className="ui-v2-page-header ui-v2-phase2-page-header">
        <div className="ui-v2-page-header__copy">
          <button type="button" className="ui-v2-phase2-back-link" onClick={onBack}><ArrowLeft size={14} /> Back</button>
          <span className="ui-v2-eyebrow">ZATCA Phase 2</span>
          <h1 className="ui-v2-title-lg">Production Controls</h1>
        </div>
        <div className="ui-v2-page-header__actions">
          <PrototypeButton size="sm" variant="secondary" onClick={onRefresh} disabled={Boolean(isLoading || mutationPending)}><RefreshCw size={13} /> Refresh</PrototypeButton>
          <PrototypeStatus tone={cutover?.production_submission_allowed ? "success" : cutover?.ready ? "warning" : "neutral"}>{cutover?.production_submission_allowed ? "Live approved" : cutover?.ready ? "Ready for approval" : selectedProfile ? "Not ready" : "Setup required"}</PrototypeStatus>
        </div>
      </div>

      <div className="ui-v2-page-stack">
        <section className="ui-v2-section">
          {productionProfiles.length ? <><div className="ui-v2-section__header"><div className="ui-v2-section__copy"><h2 className="ui-v2-title-sm"><ServerCog size={16} /> Invoicing unit</h2></div></div><div className="ui-v2-form-grid ui-v2-zatca-controls__fields">
            <label><span>Production unit</span><select className="ui-v2-select" value={selectedProfile?.id || productionProfiles[0]?.id || ""} onChange={(event) => onSelectProfile(event.target.value)}>{productionProfiles.map((profile) => <option key={profile.id} value={profile.id}>{profile.device_id || profile.solution_name || profile.display_name || profile.id}</option>)}</select></label>
            <label><span>Connection</span><input className="ui-v2-input" value={titleCase(selectedProfile?.transport_mode)} disabled /></label>
            <label><span>ZATCA onboarding</span><input className="ui-v2-input" value={titleCase(selectedProfile?.onboarding_status)} disabled /></label>
          </div></> : <div className="ui-v2-doc-empty"><ServerCog size={18} /><strong>Set up your invoicing unit</strong><span>Complete setup before enabling production invoices.</span><PrototypeButton size="sm" variant="primary" onClick={onOpenSetup}>Start setup</PrototypeButton></div>}
        </section>

        {selectedProfile ? <section className="ui-v2-phase2-action-summary" aria-label="Production runtime state">
          <div><span>E-invoicing</span><strong>{cutover?.runtime?.phase2_enabled ? "Enabled" : "Disabled"}</strong><small>{titleCase(cutover?.runtime?.runtime_mode)}</small></div>
          <div><span>Live connection</span><strong>{cutover?.runtime?.allow_live_transport ? "Enabled" : "Blocked"}</strong></div>
          <div><span>SDK validation</span><strong>{cutover?.runtime?.require_sdk_validation ? "Required" : "Not required"}</strong></div>
          <div><span>Production approval</span><strong>{cutover?.approved ? "Approved" : cutover?.ready ? "Ready" : "Blocked"}</strong><small>{cutover?.blocking_failures ?? 0} unresolved checks</small></div>
        </section> : null}

        {selectedProfile ? <section className="ui-v2-section">
          <div className="ui-v2-section__header"><div className="ui-v2-section__copy"><h2 className="ui-v2-title-sm"><ShieldCheck size={16} /> Readiness checks</h2></div><PrototypeStatus tone={cutover?.approved ? "success" : cutover?.ready ? "warning" : "neutral"}>{titleCase(cutover?.status)}</PrototypeStatus></div>
          <div className="ui-v2-phase2-evidence-list">
            {checks.map((check) => <div key={check.key}><span className="ui-v2-phase2-evidence-list__icon">{toneForCheck(check.status) === "success" ? <CheckCircle2 size={16} /> : toneForCheck(check.status) === "danger" ? <XCircle size={16} /> : <AlertTriangle size={16} />}</span><div><strong>{check.label || check.key}</strong>{toneForCheck(check.status) !== "success" && check.message ? <small>{check.message}</small> : null}</div><PrototypeStatus tone={toneForCheck(check.status)}>{titleCase(check.status)}</PrototypeStatus></div>)}
            {!checks.length ? <div><span className="ui-v2-phase2-evidence-list__icon"><ShieldCheck size={16} /></span><div><strong>Readiness not loaded</strong><small>Refresh the page after selecting a production profile.</small></div></div> : null}
          </div>
        </section> : null}

        {selectedProfile ? <section className="ui-v2-section">
          <div className="ui-v2-section__header"><div className="ui-v2-section__copy"><h2 className="ui-v2-title-sm"><LockKeyhole size={16} /> Production approval</h2></div>{!canManageCutover ? <PrototypeStatus tone="neutral">Read only</PrototypeStatus> : null}</div>
          <div className="ui-v2-form-actions">{!cutover?.approved ? <PrototypeButton disabled={!canManageCutover || !cutover?.ready || !requiredConfirmation || Boolean(mutationPending)} onClick={() => { setActionError(""); setControlAction("approve"); }}><ShieldCheck size={14} /> Review and approve</PrototypeButton> : <PrototypeButton variant="secondary" disabled={!canManageCutover || Boolean(mutationPending)} onClick={() => { setActionError(""); setControlAction("revoke"); }}><LockKeyhole size={14} /> Revoke approval</PrototypeButton>}</div>
          {!canManageCutover ? <p className="ui-v2-body">Ask your administrator to approve production use.</p> : !cutover?.approved && !cutover?.ready ? <p className="ui-v2-body">Resolve the readiness checks before approval.</p> : null}
          {notice ? <div className="ui-v2-zatca-security-note"><CheckCircle2 size={15} /><span>{notice}</span></div> : null}
          {mutationError ? <div className="ui-v2-zatca-security-note"><AlertTriangle size={15} /><span>{errorText(mutationError)}</span></div> : null}
        </section> : null}

        {selectedProfile ? <div className="ui-v2-section__actions"><PrototypeButton size="sm" variant="quiet" onClick={onOpenSetup}>Setup & readiness</PrototypeButton><PrototypeButton size="sm" variant="quiet" onClick={onOpenUnits}><Laptop2 size={13} /> Invoicing units</PrototypeButton><PrototypeButton size="sm" variant="quiet" onClick={onOpenBranches}><Building2 size={13} /> Issuing branches</PrototypeButton></div> : null}
      </div>
      {controlAction && selectedProfile ? <PrototypeFormDrawer
        eyebrow="ZATCA Phase 2 · Production controls"
        title={controlAction === "approve" ? "Approve production use" : "Revoke production approval"}
        description={controlAction === "approve" ? "Allow this unit to submit real invoices when all checks pass." : "Block future live submissions from this unit."}
        onClose={() => setControlAction(null)}
        onSubmit={(event) => { event.preventDefault(); void (controlAction === "approve" ? approve() : revoke()); }}
        dirty={Boolean(confirmation || notes || revocationReason)}
        submitting={Boolean(mutationPending)}
        validationErrors={actionError ? [actionError] : []}
        context={<PrototypeFormContext icon={<ShieldCheck size={16} />} title={selectedProfile.device_id || selectedProfile.solution_name || "Production unit"} />}
        footer={<PrototypeFormFooter note="Recorded in the audit trail."><PrototypeFormCancelButton>Cancel</PrototypeFormCancelButton><PrototypeFormSubmitButton disabled={controlAction === "approve" ? !cutover?.ready || !requiredConfirmation || confirmation.trim() !== requiredConfirmation : !revocationReason.trim()} variant={controlAction === "revoke" ? "danger" : "primary"}>{controlAction === "approve" ? "Approve production use" : "Revoke approval"}</PrototypeFormSubmitButton></PrototypeFormFooter>}
      >
        {controlAction === "approve" ? <PrototypeFormSection title="Confirm approval" description="Type the phrase below to confirm.">
          <div className="ui-v2-form-grid ui-v2-zatca-drawer-grid"><label><span>Required confirmation *</span><input className="ui-v2-input" value={confirmation} onChange={(event) => setConfirmation(event.target.value)} placeholder={requiredConfirmation || "Server confirmation phrase"} /></label><label><span>Approval notes</span><input className="ui-v2-input" value={notes} onChange={(event) => setNotes(event.target.value)} placeholder="Optional change reference" /></label></div>
        </PrototypeFormSection> : <PrototypeFormSection title="Reason for revocation">
          <label><span>Reason *</span><textarea className="ui-v2-textarea" rows={3} value={revocationReason} onChange={(event) => setRevocationReason(event.target.value)} /></label>
        </PrototypeFormSection>}
      </PrototypeFormDrawer> : null}
    </div>
  );
}
