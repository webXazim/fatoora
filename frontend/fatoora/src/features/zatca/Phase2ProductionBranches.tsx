import { AlertTriangle, ArrowLeft, Building2, CheckCircle2, Laptop2, LockKeyhole, MapPin, Plus, RefreshCw, ShieldCheck } from "lucide-react";
import { useEffect, useMemo, useState } from "react";

import PrototypeButton from "../../workspace/components/PrototypeButton";
import PrototypeFormDrawer, { PrototypeFormCancelButton, PrototypeFormContext, PrototypeFormFooter, PrototypeFormSection, PrototypeFormSubmitButton } from "../../workspace/components/PrototypeFormDrawer";
import { prototypeFormDirty } from "../../workspace/components/PrototypeFormDrawer.helpers";
import PrototypeStatus from "../../workspace/components/PrototypeStatus";
import type { Phase2AccessContext } from "../../workspace/features/phase2/phase2Access";
import type { BusinessAccount } from "../documents/types";
import type { Phase2EGSSequence, Phase2IntegrationProfile, Phase2IssuingBranchRecord, Phase2IssuingBranchWriteInput } from "./server";

type LifecycleAction = "activate" | "deactivate" | "retire" | "set_default";

type Props = {
  business: BusinessAccount;
  profiles: Phase2IntegrationProfile[];
  sequences: Phase2EGSSequence[];
  branches: Phase2IssuingBranchRecord[];
  selectedBranchId?: string;
  access: Phase2AccessContext;
  mutationPending?: boolean;
  mutationError?: unknown;
  onBack: () => void;
  onSelectBranch: (branchId: string) => void;
  onOpenSetup: () => void;
  onOpenUnit: (unitId?: string) => void;
  onRefresh: () => void;
  onCreateBranch: (input: Phase2IssuingBranchWriteInput) => Promise<Phase2IssuingBranchRecord>;
  onUpdateBranch: (branchId: string, input: Phase2IssuingBranchWriteInput & { revision: number }) => Promise<Phase2IssuingBranchRecord>;
  onLifecycle: (branchId: string, action: LifecycleAction, revision: number) => Promise<Phase2IssuingBranchRecord>;
};

const emptyForm: Phase2IssuingBranchWriteInput = { code: "", name: "", countryCode: "SA", sellerIdType: "CRN", sellerId: "", isDefault: false };

function titleCase(value?: string) {
  return String(value || "").replace(/[_-]+/g, " ").replace(/\b\w/g, (letter) => letter.toUpperCase()) || "—";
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
  return typeof (error as { message?: unknown }).message === "string" ? String((error as { message?: unknown }).message) : "The server rejected the branch change.";
}

function BranchFact({ label, value }: { label: string; value: string }) {
  return <div><span>{label}</span><strong>{value || "—"}</strong></div>;
}

export default function Phase2ProductionBranches({ business, profiles, sequences, branches, selectedBranchId, access, mutationPending, mutationError, onBack, onSelectBranch, onOpenSetup, onOpenUnit, onRefresh, onCreateBranch, onUpdateBranch, onLifecycle }: Props) {
  const productionProfiles = useMemo(() => profiles.filter((profile) => String(profile.environment || "").toLowerCase() === "production"), [profiles]);
  const ordered = useMemo(() => [...branches].sort((a, b) => Number(Boolean(b.isDefault)) - Number(Boolean(a.isDefault)) || a.name.localeCompare(b.name)), [branches]);
  const selected = ordered.find((branch) => branch.id === selectedBranchId) ?? ordered[0];
  const branchProfiles = selected ? productionProfiles.filter((profile) => profile.issuing_branch === selected.id) : [];
  const activeBranches = ordered.filter((branch) => branch.status === "active").length;
  const canManage = access.zatcaPermissions.includes("zatca.units.manage");
  const [mode, setMode] = useState<"view" | "create" | "edit">("view");
  const [form, setForm] = useState<Phase2IssuingBranchWriteInput>(emptyForm);
  const [initialForm, setInitialForm] = useState<Phase2IssuingBranchWriteInput>(emptyForm);
  const [saveError, setSaveError] = useState("");
  const [notice, setNotice] = useState("");

  useEffect(() => {
    if (mode !== "edit" || !selected) return;
    const next = { code: selected.code, name: selected.name, addressLine1: selected.addressLine1 || "", addressLine2: selected.addressLine2 || "", buildingNumber: selected.buildingNumber || "", district: selected.district || "", city: selected.city || "", postalCode: selected.postalCode || "", countryCode: selected.countryCode || "SA", sellerIdType: selected.sellerIdType || "CRN", sellerId: selected.sellerId || "", isDefault: Boolean(selected.isDefault), revision: selected.revision };
    setForm(next);
    setInitialForm(next);
  }, [mode, selected]);

  function startCreate() {
    setForm({ ...emptyForm });
    setInitialForm({ ...emptyForm });
    setSaveError("");
    setNotice("");
    setMode("create");
  }

  function startEdit() {
    setSaveError("");
    setMode("edit");
  }

  async function save() {
    if (!form.code.trim() || !form.name.trim()) return;
    setNotice("");
    try {
    if (mode === "create") {
      const created = await onCreateBranch({ ...form, code: form.code.trim(), name: form.name.trim() });
      onSelectBranch(created.id);
      setMode("view");
      setNotice("Authoritative issuing branch created.");
      return;
    }
    } catch (error) { setSaveError(apiError(error)); }
    if (mode === "edit" && selected) {
      const updated = await onUpdateBranch(selected.id, { ...form, code: form.code.trim(), name: form.name.trim(), revision: selected.revision });
      onSelectBranch(updated.id);
      setMode("view");
      setNotice("Authoritative branch configuration saved.");
    }
  }

  async function transition(action: LifecycleAction) {
    if (!selected) return;
    setNotice("");
    const updated = await onLifecycle(selected.id, action, selected.revision);
    onSelectBranch(updated.id);
    setNotice(action === "set_default" ? "Default issuing branch updated." : `Branch ${action.replace("_", " ")} completed.`);
  }

  const identityLocked = Boolean(selected?.identityLocked);
  const activeProfiles = selected?.activeProfiles ?? branchProfiles.filter((profile) => profile.is_active !== false).length;

  return (
    <>
      <div className="ui-v2-page-header ui-v2-phase2-page-header">
        <div className="ui-v2-page-header__copy">
          <button type="button" className="ui-v2-phase2-back-link" onClick={onBack}><ArrowLeft size={14} /> Setup & Readiness</button>
          <span className="ui-v2-eyebrow">ZATCA Phase 2 · PostgreSQL branch registry</span>
          <h1 className="ui-v2-title-lg">Issuing Branches</h1>
          <p className="ui-v2-body">Register the locations that issue invoices, then assign an EGS unit to each branch. Existing invoice seller details stay preserved.</p>
        </div>
        <div className="ui-v2-page-header__actions"><PrototypeButton size="sm" variant="secondary" onClick={onRefresh}><RefreshCw size={13} /> Refresh</PrototypeButton>{canManage ? <PrototypeButton size="sm" onClick={startCreate}><Plus size={13} /> Add branch</PrototypeButton> : null}<PrototypeStatus tone={canManage ? "success" : "neutral"}>{canManage ? "Server managed" : "Read only"}</PrototypeStatus></div>
      </div>

      <div className="ui-v2-page-stack">
        <section className="ui-v2-phase2-action-summary" aria-label="Issuing-branch summary">
          <div><span>Registered branches</span><strong>{ordered.length}</strong><small>Stable PostgreSQL identities</small></div>
          <div><span>Active branches</span><strong>{activeBranches}</strong><small>Available for new EGS assignment</small></div>
          <div><span>Production EGS units</span><strong>{productionProfiles.length}</strong><small>Multiple units per environment allowed</small></div>
          <div><span>Default branch</span><strong>{ordered.find((branch) => branch.isDefault)?.code || "—"}</strong><small>One active default per business</small></div>
        </section>

        <section className="ui-v2-section">
          <div className="ui-v2-section__header"><div className="ui-v2-section__copy"><h2 className="ui-v2-title-sm"><Building2 size={16} /> Authoritative issuing locations</h2><p className="ui-v2-body">Deactivation or retirement is blocked while active EGS profiles still depend on a branch. Identity edits lock once onboarding, credentials, sequence or Phase 2 history exists.</p></div><PrototypeButton size="sm" variant="quiet" onClick={onOpenSetup}>Open setup</PrototypeButton></div>
          {ordered.length ? <div className="ui-v2-table-wrap"><table className="ui-v2-table"><thead><tr><th>Branch</th><th>Status</th><th>Location</th><th>EGS profiles</th><th>Default</th><th>Revision</th></tr></thead><tbody>{ordered.map((branch) => <tr key={branch.id} tabIndex={0} data-ui-v2-row-action="true" onClick={() => onSelectBranch(branch.id)} onKeyDown={(event) => { if (event.key === "Enter" || event.key === " ") { event.preventDefault(); onSelectBranch(branch.id); } }}><td><div className="ui-v2-table__primary"><strong>{branch.name}</strong><span>{branch.code}</span></div></td><td><PrototypeStatus tone={branch.status === "active" ? "success" : branch.status === "retired" ? "neutral" : "warning"}>{titleCase(branch.status)}</PrototypeStatus></td><td>{[branch.district, branch.city].filter(Boolean).join(", ") || "Not configured"}</td><td>{branch.linkedProfiles ?? productionProfiles.filter((profile) => profile.issuing_branch === branch.id).length}</td><td>{branch.isDefault ? <PrototypeStatus tone="success">Default</PrototypeStatus> : "—"}</td><td>{branch.revision}</td></tr>)}</tbody></table></div> : <div className="ui-v2-doc-empty"><Building2 size={18} /><strong>No issuing branches</strong><span>Create the first authoritative branch before creating a production EGS profile.</span>{canManage ? <PrototypeButton size="sm" onClick={startCreate}>Add issuing branch</PrototypeButton> : null}</div>}
        </section>

        {selected ? <section className="ui-v2-section">
          <div className="ui-v2-section__header"><div className="ui-v2-section__copy"><h2 className="ui-v2-title-sm"><MapPin size={16} /> {selected.name}</h2><p className="ui-v2-body">Stable ID: {selected.id}</p></div><div className="ui-v2-section__actions">{canManage && !identityLocked ? <PrototypeButton size="sm" variant="secondary" onClick={startEdit}>Edit branch</PrototypeButton> : null}<PrototypeStatus tone={selected.status === "active" ? "success" : "neutral"}>{titleCase(selected.status)}</PrototypeStatus></div></div>
          <div className="ui-v2-zatca-summary-grid">
            <BranchFact label="Branch code" value={selected.code} /><BranchFact label="Legal seller" value={business.legal_name || business.name || "Current business"} /><BranchFact label="VAT number" value={business.vat_number || "Not configured"} /><BranchFact label="Address" value={[selected.addressLine1, selected.district, selected.city, selected.postalCode].filter(Boolean).join(", ") || "Not configured"} /><BranchFact label="Linked profiles" value={String(selected.linkedProfiles ?? branchProfiles.length)} /><BranchFact label="Active profiles" value={String(activeProfiles)} />
          </div>
          <div className="ui-v2-phase2-evidence-list">{branchProfiles.map((profile) => { const sequence = sequences.find((row) => row.profile === profile.id); return <div key={profile.id}><span className="ui-v2-phase2-evidence-list__icon"><Laptop2 size={16} /></span><div><strong>{profile.device_id || profile.solution_name || "EGS profile"}</strong><small>{titleCase(profile.onboarding_status)} · ICV {sequence?.latest_invoice_counter_value ?? 0}</small></div><PrototypeButton size="sm" variant="quiet" onClick={() => onOpenUnit(profile.device_id || profile.id)}>Open unit</PrototypeButton></div>; })}{!branchProfiles.length ? <div><span className="ui-v2-phase2-evidence-list__icon"><Laptop2 size={16} /></span><div><strong>No linked EGS profile</strong><small>This branch is available for a new invoicing unit.</small></div></div> : null}</div>
          {canManage ? <div className="ui-v2-form-actions">{!selected.isDefault && selected.status === "active" ? <PrototypeButton variant="secondary" disabled={Boolean(mutationPending)} onClick={() => void transition("set_default")}>Set default</PrototypeButton> : null}{selected.status === "inactive" ? <PrototypeButton variant="secondary" disabled={Boolean(mutationPending)} onClick={() => void transition("activate")}>Activate</PrototypeButton> : null}{selected.status === "active" ? <PrototypeButton variant="secondary" disabled={Boolean(mutationPending) || activeProfiles > 0} onClick={() => void transition("deactivate")}>Deactivate</PrototypeButton> : null}{selected.status !== "retired" ? <PrototypeButton variant="quiet" disabled={Boolean(mutationPending) || activeProfiles > 0} onClick={() => void transition("retire")}>Retire</PrototypeButton> : null}</div> : null}
        </section> : null}

        {notice ? <div className="ui-v2-zatca-security-note"><CheckCircle2 size={15} /><span>{notice}</span></div> : null}
        {mutationError ? <div className="ui-v2-zatca-security-note"><AlertTriangle size={15} /><span>{apiError(mutationError)}</span></div> : null}
        <div className="ui-v2-zatca-security-note"><ShieldCheck size={15} /><span>U106 branch state is server authority. The browser does not derive, persist or mutate branch identity outside these guarded APIs.</span></div>
      </div>
      {mode !== "view" && canManage ? <PrototypeFormDrawer
        eyebrow="ZATCA Phase 2 · Issuing branches"
        title={mode === "create" ? "Add issuing branch" : "Edit issuing branch"}
        description="Register the location used by this EGS. Identity changes lock once onboarding or invoice history exists."
        onClose={() => setMode("view")}
        onSubmit={(event) => { event.preventDefault(); void save(); }}
        dirty={prototypeFormDirty(initialForm, form)}
        submitting={Boolean(mutationPending)}
        validationErrors={saveError ? [saveError] : []}
        context={<PrototypeFormContext icon={<MapPin size={16} />} title={mode === "create" ? "New issuing location" : selected?.name || "Issuing location"} meta={mode === "edit" ? `Revision ${selected?.revision ?? 0}` : "Create this branch before assigning an EGS unit"} />}
        footer={<PrototypeFormFooter note="Changes are saved to the authoritative branch registry."><PrototypeFormCancelButton>Cancel</PrototypeFormCancelButton><PrototypeFormSubmitButton disabled={!form.code.trim() || !form.name.trim() || (mode === "edit" && identityLocked)}>{mode === "create" ? "Create branch" : "Save branch"}</PrototypeFormSubmitButton></PrototypeFormFooter>}
      >
        <PrototypeFormSection title="Branch identity" description="Use a short, stable code and a name staff will recognize.">
          <div className="ui-v2-form-grid ui-v2-zatca-drawer-grid">
            <label><span>Branch code *</span><input className="ui-v2-input" value={form.code} aria-invalid={!form.code.trim() || undefined} disabled={mode === "edit" && identityLocked} onChange={(event) => setForm((current) => ({ ...current, code: event.target.value }))} /></label>
            <label><span>Branch name *</span><input className="ui-v2-input" value={form.name} aria-invalid={!form.name.trim() || undefined} disabled={mode === "edit" && identityLocked} onChange={(event) => setForm((current) => ({ ...current, name: event.target.value }))} /></label>
          </div>
        </PrototypeFormSection>
        <PrototypeFormSection title="Issuing address" description="Confirm these details against the registered business location.">
          <div className="ui-v2-form-grid ui-v2-zatca-drawer-grid">
            <label><span>Building number</span><input className="ui-v2-input" value={form.buildingNumber || ""} disabled={mode === "edit" && identityLocked} onChange={(event) => setForm((current) => ({ ...current, buildingNumber: event.target.value }))} /></label>
            <label><span>Address line 1</span><input className="ui-v2-input" value={form.addressLine1 || ""} disabled={mode === "edit" && identityLocked} onChange={(event) => setForm((current) => ({ ...current, addressLine1: event.target.value }))} /></label>
            <label><span>Address line 2</span><input className="ui-v2-input" value={form.addressLine2 || ""} disabled={mode === "edit" && identityLocked} onChange={(event) => setForm((current) => ({ ...current, addressLine2: event.target.value }))} /></label>
            <label><span>District</span><input className="ui-v2-input" value={form.district || ""} disabled={mode === "edit" && identityLocked} onChange={(event) => setForm((current) => ({ ...current, district: event.target.value }))} /></label>
            <label><span>City</span><input className="ui-v2-input" value={form.city || ""} disabled={mode === "edit" && identityLocked} onChange={(event) => setForm((current) => ({ ...current, city: event.target.value }))} /></label>
            <label><span>Postal code</span><input className="ui-v2-input" value={form.postalCode || ""} disabled={mode === "edit" && identityLocked} onChange={(event) => setForm((current) => ({ ...current, postalCode: event.target.value }))} /></label>
            <label><span>Country</span><input className="ui-v2-input" value={form.countryCode || "SA"} disabled={mode === "edit" && identityLocked} onChange={(event) => setForm((current) => ({ ...current, countryCode: event.target.value }))} /></label>
          </div>
          {mode === "edit" && identityLocked ? <div className="ui-v2-zatca-security-note"><LockKeyhole size={15} /><span>Legal identity is locked by retained history. Create a replacement branch for a new identity.</span></div> : null}
        </PrototypeFormSection>
      </PrototypeFormDrawer> : null}
    </>
  );
}
