import { AlertTriangle, ArrowLeft, Building2, CheckCircle2, Clock3, KeyRound, Laptop2, LockKeyhole, Plus, RefreshCw, ServerCog, ShieldCheck, Trash2 } from "lucide-react";
import { useEffect, useMemo, useState } from "react";

import PrototypeButton from "../../workspace/components/PrototypeButton";
import PrototypeFormDrawer, { PrototypeFormCancelButton, PrototypeFormContext, PrototypeFormFooter, PrototypeFormSection, PrototypeFormSubmitButton } from "../../workspace/components/PrototypeFormDrawer";
import { prototypeFormDirty } from "../../workspace/components/PrototypeFormDrawer.helpers";
import PrototypeStatus from "../../workspace/components/PrototypeStatus";
import type { Phase2AccessContext } from "../../workspace/features/phase2/phase2Access";
import { phase2ProfileBranchName, type Phase2EGSSequence, type Phase2IntegrationProfile, type Phase2IntegrationProfileWriteInput, type Phase2IssuingBranchRecord } from "./server";

type Props = {
  profiles: Phase2IntegrationProfile[];
  branches: Phase2IssuingBranchRecord[];
  sequences: Phase2EGSSequence[];
  selectedUnitId?: string;
  access: Phase2AccessContext;
  mutationPending?: boolean;
  mutationError?: unknown;
  onBack: () => void;
  onSelectUnit: (unitId: string) => void;
  onOpenSetup: () => void;
  onOpenBranches: (branchId?: string) => void;
  onRefresh: () => void;
  onCreateProfile: (input: Phase2IntegrationProfileWriteInput) => Promise<Phase2IntegrationProfile>;
  onUpdateProfile: (profileId: string, patch: Partial<Phase2IntegrationProfileWriteInput>) => Promise<Phase2IntegrationProfile>;
  onDeleteProfile: (profileId: string) => Promise<unknown>;
  onRenewCredential: (profileId: string, input: { otp: string }) => Promise<unknown>;
  onRevokeCredential: (profileId: string, input: { reason: string; portalReference: string; confirmation: string }) => Promise<unknown>;
};

function titleCase(value?: string) {
  return String(value || "").replace(/[_-]+/g, " ").replace(/\b\w/g, (letter) => letter.toUpperCase()) || "—";
}

function when(value?: string | null) {
  if (!value) return "—";
  const parsed = new Date(value);
  return Number.isNaN(parsed.getTime()) ? value : parsed.toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" });
}

function readiness(profile: Phase2IntegrationProfile) {
  const summary = profile.readiness_summary ?? {};
  const ready = summary.ready === true || summary.is_ready === true || ["ready", "passed", "active", "production_ready"].includes(String(summary.status || "").toLowerCase());
  if (ready && profile.is_active !== false && profile.phase2_enabled !== false) return { label: "Ready", tone: "success" as const };
  if (profile.is_active === false || profile.phase2_enabled === false) return { label: "Unavailable", tone: "neutral" as const };
  return { label: "Needs readiness", tone: "warning" as const };
}

function sequenceFor(profile: Phase2IntegrationProfile, sequences: Phase2EGSSequence[]) {
  return sequences.find((sequence) => sequence.profile === profile.id);
}

function identityLocked(profile: Phase2IntegrationProfile, sequence?: Phase2EGSSequence) {
  return Boolean(
    sequence
    || !["", "not_started"].includes(String(profile.onboarding_status || "").toLowerCase())
    || profile.csid_reference_masked
    || profile.production_csid_reference_masked
    || profile.certificate_reference_masked
    || profile.private_key_reference_masked,
  );
}

function apiError(error: unknown) {
  if (!error || typeof error !== "object") return "";
  const data = (error as { response?: { data?: unknown } }).response?.data;
  if (data && typeof data === "object") {
    for (const value of Object.values(data as Record<string, unknown>)) {
      if (typeof value === "string") return value;
      if (Array.isArray(value) && value.length) return String(value[0]);
    }
  }
  return typeof (error as { message?: unknown }).message === "string" ? String((error as { message?: unknown }).message) : "The server rejected the invoicing-unit change.";
}

function UnitFact({ label, value }: { label: string; value: string }) {
  return <div><span>{label}</span><strong>{value || "—"}</strong></div>;
}

const emptyForm: Phase2IntegrationProfileWriteInput = {
  solution_name: "CS Fatoora ZATCA EGS",
  device_id: "",
  issuing_branch: null,
  branch_name: "",
  environment: "production",
  transport_mode: "live",
  phase2_enabled: true,
  is_active: true,
};

export default function Phase2ProductionIssuingUnits({ profiles, branches, sequences, selectedUnitId, access, mutationPending, mutationError, onBack, onSelectUnit, onOpenSetup, onOpenBranches, onRefresh, onCreateProfile, onUpdateProfile, onDeleteProfile, onRenewCredential, onRevokeCredential }: Props) {
  const ordered = useMemo(() => [...profiles].filter((profile) => String(profile.environment || "").toLowerCase() === "production").sort((a, b) => {
    if (Boolean(a.is_active) !== Boolean(b.is_active)) return a.is_active ? -1 : 1;
    return String(a.device_id || a.display_name || a.id).localeCompare(String(b.device_id || b.display_name || b.id));
  }), [profiles]);
  const selected = ordered.find((profile) => profile.id === selectedUnitId || profile.device_id === selectedUnitId) ?? ordered[0];
  const sequence = selected ? sequenceFor(selected, sequences) : undefined;
  const activeCount = ordered.filter((profile) => profile.is_active !== false && profile.phase2_enabled !== false).length;
  const sequenceCount = ordered.filter((profile) => sequenceFor(profile, sequences)).length;
  const canManage = access.zatcaPermissions.includes("zatca.units.manage") || access.zatcaPermissions.includes("zatca.integrations.manage");
  const selectedLocked = selected ? identityLocked(selected, sequence) : false;
  const [mode, setMode] = useState<"view" | "create" | "edit">("view");
  const [form, setForm] = useState<Phase2IntegrationProfileWriteInput>(emptyForm);
  const [initialForm, setInitialForm] = useState<Phase2IntegrationProfileWriteInput>(emptyForm);
  const [saveError, setSaveError] = useState("");
  const [deleteConfirmation, setDeleteConfirmation] = useState("");
  const [notice, setNotice] = useState("");
  const [credentialAction, setCredentialAction] = useState<"none" | "renew" | "revoke">("none");
  const [renewalOtp, setRenewalOtp] = useState("");
  const [revocationReason, setRevocationReason] = useState("");
  const [portalReference, setPortalReference] = useState("");
  const [revocationConfirmation, setRevocationConfirmation] = useState("");

  useEffect(() => {
    if (!selected || mode !== "edit") return;
    const next: Phase2IntegrationProfileWriteInput = {
      solution_name: selected.solution_name || "",
      device_id: selected.device_id || "",
      issuing_branch: selected.issuing_branch || null,
      branch_name: branches.find((branch) => branch.id === selected.issuing_branch)?.name || phase2ProfileBranchName(selected),
      environment: "production",
      transport_mode: String(selected.transport_mode || "disabled") === "live" ? "live" : "disabled",
      phase2_enabled: selected.phase2_enabled !== false,
      is_active: selected.is_active !== false,
      replaces_profile: selected.replaces_profile || null,
    };
    setForm(next);
    setInitialForm(next);
  }, [branches, mode, selected]);

  function startCreate() {
    setNotice("");
    const defaultBranch = branches.find((branch) => branch.status === "active" && branch.isDefault) ?? branches.find((branch) => branch.status === "active");
    const next = { ...emptyForm, issuing_branch: defaultBranch?.id || null, branch_name: defaultBranch?.name || "", is_active: true };
    setForm(next);
    setInitialForm(next);
    setSaveError("");
    setDeleteConfirmation("");
    setMode("create");
  }

  function startReplacement() {
    if (!selected) return;
    setNotice("");
    const branch = branches.find((candidate) => candidate.id === selected.issuing_branch);
    const next = { ...emptyForm, solution_name: selected.solution_name || emptyForm.solution_name, issuing_branch: selected.issuing_branch || null, branch_name: branch?.name || phase2ProfileBranchName(selected), device_id: "", is_active: true, replaces_profile: selected.id };
    setForm(next);
    setInitialForm(next);
    setSaveError("");
    setDeleteConfirmation("");
    setMode("create");
  }

  async function renewCredential() {
    if (!selected || !renewalOtp.trim()) return;
    setNotice("");
    await onRenewCredential(selected.id, { otp: renewalOtp.trim() });
    setRenewalOtp("");
    setCredentialAction("none");
    setNotice("Production CSID renewal was queued. The current credential remains authoritative until the new generation is durably stored.");
  }

  async function revokeCredential() {
    if (!selected || !revocationReason.trim() || !portalReference.trim() || revocationConfirmation.trim() !== "REVOKE PRODUCTION CSID") return;
    setNotice("");
    await onRevokeCredential(selected.id, { reason: revocationReason.trim(), portalReference: portalReference.trim(), confirmation: revocationConfirmation.trim() });
    setRevocationReason(""); setPortalReference(""); setRevocationConfirmation(""); setCredentialAction("none");
    setNotice("FATOORA revocation evidence was recorded. This EGS is now blocked from live transport; use a replacement EGS for future invoices.");
  }

  async function save() {
    setNotice("");
    if (!form.solution_name.trim() || !form.device_id.trim() || !form.issuing_branch) return;
    setSaveError("");
    try {
    if (mode === "create") {
      const selectedBranch = branches.find((branch) => branch.id === form.issuing_branch);
      const created = await onCreateProfile({ ...form, solution_name: form.solution_name.trim(), device_id: form.device_id.trim(), branch_name: selectedBranch?.name || form.branch_name.trim(), environment: "production" });
      onSelectUnit(created.device_id || created.id);
      setMode("view");
      setNotice("Production EGS profile created. Complete onboarding before live cutover.");
      return;
    }
    if (mode === "edit" && selected) {
      const patch: Partial<Phase2IntegrationProfileWriteInput> = {
        transport_mode: form.transport_mode,
        phase2_enabled: form.phase2_enabled,
        is_active: form.is_active,
      };
      if (!selectedLocked) {
        patch.solution_name = form.solution_name.trim();
        patch.device_id = form.device_id.trim();
        const selectedBranch = branches.find((branch) => branch.id === form.issuing_branch);
        patch.issuing_branch = form.issuing_branch;
        patch.branch_name = selectedBranch?.name || form.branch_name.trim();
      }
      const updated = await onUpdateProfile(selected.id, patch);
      onSelectUnit(updated.device_id || updated.id);
      setMode("view");
      setNotice("The server saved the invoicing-unit configuration.");
    }
    } catch (error) { setSaveError(apiError(error)); }
  }

  async function removeUnused() {
    if (!selected || selectedLocked) return;
    setNotice("");
    try {
      await onDeleteProfile(selected.id);
      setMode("view");
      setNotice("Unused production profile deleted.");
    } catch (error) { setSaveError(apiError(error)); }
  }

  return (
    <>
      <div className="ui-v2-page-header ui-v2-phase2-page-header">
        <div className="ui-v2-page-header__copy">
          <button type="button" className="ui-v2-phase2-back-link" onClick={onBack}><ArrowLeft size={14} /> Setup & Readiness</button>
          <span className="ui-v2-eyebrow">ZATCA Phase 2 · Server EGS registry</span>
          <h1 className="ui-v2-title-lg">Invoicing Units</h1>
          <p className="ui-v2-body">Production integration profiles are the authoritative EGS identities. Legal sequence state stays in <code>ZatcaEGSSequence</code>; the UI never creates or edits ICV/hash-chain rows.</p>
        </div>
        <div className="ui-v2-page-header__actions"><PrototypeButton size="sm" variant="secondary" onClick={onRefresh}><RefreshCw size={13} /> Refresh</PrototypeButton>{canManage ? <PrototypeButton size="sm" onClick={startCreate}><Plus size={13} /> Add EGS unit</PrototypeButton> : null}<PrototypeStatus tone={canManage ? "success" : "neutral"}>{canManage ? "Server managed" : "Read only"}</PrototypeStatus></div>
      </div>

      <div className="ui-v2-page-stack">
        <section className="ui-v2-phase2-action-summary" aria-label="Invoicing-unit summary">
          <div><span>Production profiles</span><strong>{ordered.length}</strong><small>Authoritative server profiles</small></div>
          <div><span>Available profiles</span><strong>{activeCount}</strong><small>Active and Phase 2 enabled</small></div>
          <div><span>EGS sequences</span><strong>{sequenceCount}</strong><small>Database-backed legal chain</small></div>
          <div><span>Management</span><strong>{canManage ? "Enabled" : "Read only"}</strong><small>Backend permission checked</small></div>
        </section>

        <section className="ui-v2-section">
          <div className="ui-v2-section__header"><div className="ui-v2-section__copy"><h2 className="ui-v2-title-sm"><Laptop2 size={16} /> Registered invoicing units</h2><p className="ui-v2-body">Identity fields lock after onboarding or Phase 2 history begins. Operational retirement is separately guarded by cutover, reporting and EGS-reservation checks.</p></div><PrototypeButton size="sm" variant="quiet" onClick={onOpenSetup}>Open setup</PrototypeButton></div>
          {ordered.length ? <div className="ui-v2-table-wrap"><table className="ui-v2-table"><thead><tr><th>EGS / device</th><th>Branch</th><th>Status</th><th>Readiness</th><th>ICV</th><th>Last sequence activity</th></tr></thead><tbody>{ordered.map((profile) => {
            const profileSequence = sequenceFor(profile, sequences);
            const state = readiness(profile);
            const unitId = profile.device_id || profile.id;
            return <tr key={profile.id} tabIndex={0} data-ui-v2-row-action="true" onClick={() => onSelectUnit(unitId)} onKeyDown={(event) => { if (event.key === "Enter" || event.key === " ") { event.preventDefault(); onSelectUnit(unitId); } }}><td><div className="ui-v2-table__primary"><strong>{profile.device_id || "Device ID not configured"}</strong><span>{profile.solution_name || profile.display_name || profile.id}</span></div></td><td>{phase2ProfileBranchName(profile)}</td><td><PrototypeStatus tone={profile.is_active !== false ? "success" : "neutral"}>{profile.is_active !== false ? "Active" : "Inactive"}</PrototypeStatus></td><td><PrototypeStatus tone={state.tone}>{state.label}</PrototypeStatus></td><td>{profileSequence?.latest_invoice_counter_value ?? 0}</td><td>{when(profileSequence?.latest_generated_at)}</td></tr>;
          })}</tbody></table></div> : <div className="ui-v2-doc-empty"><Laptop2 size={18} /><strong>No production invoicing units</strong><span>Create the first production profile/EGS identity here, then complete onboarding in Setup & Readiness.</span>{canManage ? <PrototypeButton size="sm" onClick={startCreate}>Add EGS unit</PrototypeButton> : null}</div>}
        </section>

        {selected ? <section className="ui-v2-section">
          <div className="ui-v2-section__header"><div className="ui-v2-section__copy"><h2 className="ui-v2-title-sm"><ServerCog size={16} /> {selected.device_id || selected.solution_name || "Selected EGS"}</h2><p className="ui-v2-body">Profile, credential health and sequence state are displayed without exposing raw secret material.</p></div><div className="ui-v2-section__actions">{canManage ? <PrototypeButton size="sm" variant="secondary" onClick={() => { setSaveError(""); setDeleteConfirmation(""); setMode("edit"); }}>Manage unit</PrototypeButton> : null}<PrototypeStatus tone={readiness(selected).tone}>{readiness(selected).label}</PrototypeStatus></div></div>
          <div className="ui-v2-zatca-summary-grid">
            <UnitFact label="Solution" value={selected.solution_name || selected.display_name || "Not configured"} />
            <UnitFact label="EGS / device ID" value={selected.device_id || "Not configured"} />
            <UnitFact label="Issuing branch" value={branches.find((branch) => branch.id === selected.issuing_branch)?.name || phase2ProfileBranchName(selected)} />
            <UnitFact label="Environment" value={titleCase(selected.environment)} />
            <UnitFact label="Transport" value={titleCase(selected.transport_mode)} />
            <UnitFact label="Onboarding" value={titleCase(selected.onboarding_status)} />
            <UnitFact label="Current ICV" value={String(sequence?.latest_invoice_counter_value ?? 0)} />
            <UnitFact label="Sequence status" value={sequence ? (sequence.is_active === false ? "Inactive" : "Active") : "Not created yet"} />
            <UnitFact label="Last generated" value={when(sequence?.latest_generated_at)} />
            <UnitFact label="Certificate serial" value={selected.certificate_serial_number || "Not available"} />
            <UnitFact label="Certificate expires" value={when(selected.certificate_expires_at)} />
            <UnitFact label="Credential state" value={titleCase(selected.production_credential_status || (selected.production_csid_reference_masked ? "active" : "not_issued"))} />
            <UnitFact label="Credential generation" value={String(selected.credential_generation ?? (selected.production_csid_reference_masked ? 1 : 0))} />
            <UnitFact label="Production credential" value={selected.production_csid_reference_masked || selected.production_certificate_reference_masked || "Not issued"} />
          </div>
          <div className="ui-v2-phase2-evidence-list">
            <div><span className="ui-v2-phase2-evidence-list__icon"><ShieldCheck size={16} /></span><div><strong>Credential material remains server managed</strong><small>Only masked references and lifecycle metadata are shown. Private keys, OTPs and secrets are not read into this page.</small></div></div>
            <div><span className="ui-v2-phase2-evidence-list__icon">{sequence ? <CheckCircle2 size={16} /> : <Clock3 size={16} />}</span><div><strong>{sequence ? "Database-backed invoice chain exists" : "Invoice chain not created yet"}</strong><small>{sequence ? `The backend retained the latest ICV at ${sequence.latest_invoice_counter_value ?? 0}.` : "The backend creates the EGS sequence when legal chain activity begins; the UI cannot synthesize or reset it."}</small></div></div>
            <div><span className="ui-v2-phase2-evidence-list__icon"><Building2 size={16} /></span><div><strong>{phase2ProfileBranchName(selected)}</strong><small>Branch context is owned by this EGS integration profile; historical seller snapshots remain immutable.</small></div><PrototypeButton size="sm" variant="quiet" onClick={() => onOpenBranches()}>Open branches</PrototypeButton></div>
            <div><span className="ui-v2-phase2-evidence-list__icon"><KeyRound size={16} /></span><div><strong>Production credential lifecycle is server-authoritative</strong><small>Renewal creates a fresh private key/CSR and a new immutable credential generation. Revocation is recorded only after FATOORA portal confirmation; raw OTPs, secrets and private keys never enter profile PATCH.</small></div>{canManage ? <div className="ui-v2-section__actions">{selected.production_csid_reference_masked && selected.production_credential_status !== "revoked" ? <><PrototypeButton size="sm" variant="secondary" onClick={() => setCredentialAction("renew")}>Renew CSID</PrototypeButton><PrototypeButton size="sm" variant="quiet" onClick={() => setCredentialAction("revoke")}>Record revocation</PrototypeButton></> : null}<PrototypeButton size="sm" variant="quiet" onClick={startReplacement}>Prepare replacement</PrototypeButton></div> : null}</div>
          </div>
          {credentialAction === "renew" ? <div className="ui-v2-zatca-security-note"><KeyRound size={15} /><div><strong>Renew Production CSID</strong><p>Generate a fresh OTP in FATOORA for this EGS. The Rust worker generates a new private key/CSR and sends the official Production CSID renewal request; the current credential is not overwritten until the response is durably checkpointed.</p><label><span>FATOORA OTP</span><input className="ui-v2-input" autoComplete="one-time-code" value={renewalOtp} onChange={(event) => setRenewalOtp(event.target.value)} /></label><div className="ui-v2-form-actions"><PrototypeButton variant="quiet" onClick={() => setCredentialAction("none")}>Cancel</PrototypeButton><PrototypeButton disabled={Boolean(mutationPending) || !renewalOtp.trim()} onClick={() => void renewCredential()}>Queue renewal</PrototypeButton></div></div></div> : null}
          {credentialAction === "revoke" ? <div className="ui-v2-zatca-security-note"><AlertTriangle size={15} /><div><strong>Record FATOORA revocation</strong><p>First revoke the Production CSID for this EGS in the FATOORA portal. Then record the portal reference here. This immediately disables live transport and preserves immutable revocation evidence.</p><div className="ui-v2-form-grid"><label><span>Reason</span><input className="ui-v2-input" value={revocationReason} onChange={(event) => setRevocationReason(event.target.value)} /></label><label><span>FATOORA portal reference</span><input className="ui-v2-input" value={portalReference} onChange={(event) => setPortalReference(event.target.value)} /></label><label><span>Type REVOKE PRODUCTION CSID</span><input className="ui-v2-input" value={revocationConfirmation} onChange={(event) => setRevocationConfirmation(event.target.value)} /></label></div><div className="ui-v2-form-actions"><PrototypeButton variant="quiet" onClick={() => setCredentialAction("none")}>Cancel</PrototypeButton><PrototypeButton variant="secondary" disabled={Boolean(mutationPending) || !revocationReason.trim() || !portalReference.trim() || revocationConfirmation.trim() !== "REVOKE PRODUCTION CSID"} onClick={() => void revokeCredential()}>Record revocation and block EGS</PrototypeButton></div></div></div> : null}
          {notice ? <div className="ui-v2-zatca-security-note"><CheckCircle2 size={15} /><span>{notice}</span></div> : null}
        </section> : null}
        {mutationError && mode === "view" ? <div className="ui-v2-zatca-security-note"><AlertTriangle size={15} /><span>{apiError(mutationError)}</span></div> : null}
      </div>
      {mode !== "view" && canManage ? <PrototypeFormDrawer
        eyebrow="ZATCA Phase 2 · Invoicing units"
        title={mode === "create" ? "Add production EGS" : "Edit production EGS"}
        description="Create one EGS identity per issuing solution or device. Continue onboarding in Setup & Readiness."
        onClose={() => setMode("view")}
        onSubmit={(event) => { event.preventDefault(); void save(); }}
        dirty={prototypeFormDirty(initialForm, form)}
        submitting={Boolean(mutationPending)}
        validationErrors={saveError ? [saveError] : mutationError ? [apiError(mutationError)] : []}
        context={<PrototypeFormContext icon={<Laptop2 size={16} />} title={mode === "create" ? "New EGS unit" : selected?.device_id || "EGS unit"} meta={mode === "create" ? "Production environment · onboarding required" : titleCase(selected?.onboarding_status)} />}
        footer={<PrototypeFormFooter note="Credentials and invoice sequence values remain managed by the server."><PrototypeFormCancelButton>Cancel</PrototypeFormCancelButton><PrototypeFormSubmitButton disabled={!form.solution_name.trim() || !form.device_id.trim() || !form.issuing_branch}>{mode === "create" ? "Create production EGS" : "Save unit"}</PrototypeFormSubmitButton></PrototypeFormFooter>}
      >
        <PrototypeFormSection title="EGS identity" description="This identity locks after onboarding or invoice history begins.">
          <div className="ui-v2-form-grid ui-v2-zatca-drawer-grid">
            <label><span>Solution name *</span><input className="ui-v2-input" value={form.solution_name} aria-invalid={!form.solution_name.trim() || undefined} disabled={mode === "edit" && selectedLocked} onChange={(event) => setForm((current) => ({ ...current, solution_name: event.target.value }))} /></label>
            <label><span>EGS / device ID *</span><input className="ui-v2-input" value={form.device_id} aria-invalid={!form.device_id.trim() || undefined} disabled={mode === "edit" && selectedLocked} onChange={(event) => setForm((current) => ({ ...current, device_id: event.target.value }))} /></label>
            <label><span>Issuing branch *</span><select className="ui-v2-input" value={form.issuing_branch || ""} aria-invalid={!form.issuing_branch || undefined} disabled={mode === "edit" && selectedLocked} onChange={(event) => { const branch = branches.find((candidate) => candidate.id === event.target.value); setForm((current) => ({ ...current, issuing_branch: branch?.id || null, branch_name: branch?.name || "" })); }}><option value="">Select authoritative branch</option>{branches.filter((branch) => branch.status === "active" || branch.id === form.issuing_branch).map((branch) => <option key={branch.id} value={branch.id}>{branch.name} · {branch.code}</option>)}</select></label>
          </div>
          {!branches.some((branch) => branch.status === "active") ? <div className="ui-v2-zatca-security-note"><Building2 size={15} /><span>Create an active issuing branch first. <button type="button" onClick={() => onOpenBranches()}>Open branches</button></span></div> : null}
          {mode === "edit" && selectedLocked ? <div className="ui-v2-zatca-security-note"><LockKeyhole size={15} /><span>EGS identity is locked by onboarding or retained history. Prepare a replacement unit for a new identity.</span></div> : null}
        </PrototypeFormSection>
        <PrototypeFormSection title="Operational state" description="Production access still requires a completed setup and approved cutover.">
          <div className="ui-v2-form-grid ui-v2-zatca-drawer-grid">
            <label><span>Environment</span><input className="ui-v2-input" value="Production" disabled /></label>
            <label><span>Transport</span><select className="ui-v2-input" value={form.transport_mode} onChange={(event) => setForm((current) => ({ ...current, transport_mode: event.target.value === "live" ? "live" : "disabled" }))}><option value="live">Live Rust runtime</option><option value="disabled">Disabled</option></select></label>
            <label><span>Phase 2</span><select className="ui-v2-input" value={form.phase2_enabled ? "enabled" : "disabled"} onChange={(event) => setForm((current) => ({ ...current, phase2_enabled: event.target.value === "enabled" }))}><option value="enabled">Enabled</option><option value="disabled">Disabled</option></select></label>
            <label><span>Profile status</span><select className="ui-v2-input" value={form.is_active ? "active" : "inactive"} onChange={(event) => setForm((current) => ({ ...current, is_active: event.target.value === "active" }))}><option value="active">Active for onboarding</option><option value="inactive">Inactive</option></select></label>
          </div>
        </PrototypeFormSection>
        {mode === "edit" && !selectedLocked && selected ? <PrototypeFormSection title="Delete unused unit" description="Only an EGS without onboarding, credentials, sequence or invoice history can be removed.">
          <label><span>Type {selected.device_id || selected.id} to confirm</span><input className="ui-v2-input" value={deleteConfirmation} onChange={(event) => setDeleteConfirmation(event.target.value)} /></label>
          <PrototypeButton type="button" variant="danger" disabled={Boolean(mutationPending) || prototypeFormDirty(initialForm, form) || deleteConfirmation !== (selected.device_id || selected.id)} onClick={() => void removeUnused()}><Trash2 size={13} /> Delete unused unit</PrototypeButton>
        </PrototypeFormSection> : null}
      </PrototypeFormDrawer> : null}
    </>
  );
}
