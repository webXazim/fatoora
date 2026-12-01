import { ArrowRight, Cable, CheckCircle2, KeyRound, LockKeyhole, Pause, Play, Plus, RefreshCcw, Search, ServerCog, ShieldCheck, Webhook } from "lucide-react";
import { useMemo, useState, type FormEvent } from "react";

import PrototypeButton from "../../../components/PrototypeButton";
import PrototypeFormDrawer, { PrototypeFormCancelButton, PrototypeFormContext, PrototypeFormFooter, PrototypeFormNotice, PrototypeFormSection, PrototypeFormSubmitButton } from "../../../components/PrototypeFormDrawer";
import { prototypeFormDirty } from "../../../components/PrototypeFormDrawer.helpers";
import PrototypeStatus from "../../../components/PrototypeStatus";
import type { Phase2AccessContext } from "../phase2Access";
import { canPhase2AccessPermission, phase2BranchAllowed, phase2EgsAllowed } from "../phase2Access";
import type { Phase2DevicePrototypeData } from "../phase2DeviceLifecycle";
import type { Phase2IssuingStructureData } from "../phase2IssuingStructure";
import { persistPhase2IntegrationState, type Phase2ExternalIntegration, type Phase2ExternalIntegrationKind, type Phase2IntegrationAuditEvent, type Phase2IntegrationState } from "../phase2Integrations";

type ProductionAuthority = {
  loading?: boolean;
  saving?: boolean;
  error?: unknown;
  refresh: () => void | Promise<unknown>;
  create: (value: Phase2ExternalIntegration) => Promise<{ clientId: string; clientSecret: string; webhookSecret?: string | null }>;
  update: (value: Phase2ExternalIntegration, existing: Phase2ExternalIntegration) => Promise<{ webhookSecret?: string | null } | void>;
  lifecycle: (integration: Phase2ExternalIntegration, action: "pause" | "resume" | "revoke") => Promise<unknown>;
  rotate: (integration: Phase2ExternalIntegration) => Promise<{ clientSecret: string; credentialFingerprint: string }>;
};

type Props = {
  state: Phase2IntegrationState;
  onChange: (next: Phase2IntegrationState) => void;
  deviceData: Phase2DevicePrototypeData;
  issuingStructure: Phase2IssuingStructureData;
  access: Phase2AccessContext;
  businessId: string;
  productionAuthority?: ProductionAuthority;
};

type Editor = { mode: "create" | "edit"; integration?: Phase2ExternalIntegration } | null;

function statusTone(status: Phase2ExternalIntegration["status"]) {
  if (status === "Active") return "success" as const;
  if (status === "Degraded") return "warning" as const;
  return "neutral" as const;
}

function deliveryTone(status: string) {
  if (status === "Delivered") return "success" as const;
  if (status === "Failed") return "danger" as const;
  return "warning" as const;
}

export default function Phase2IntegrationsPrototype({ state, onChange, deviceData, issuingStructure, access, businessId, productionAuthority }: Props) {
  const [search, setSearch] = useState("");
  const [kind, setKind] = useState("All types");
  const [selectedId, setSelectedId] = useState(state.integrations[0]?.id ?? "");
  const [editor, setEditor] = useState<Editor>(null);
  const [notice, setNotice] = useState("");
  const canView = canPhase2AccessPermission(access, "zatca.integrations.view") || canPhase2AccessPermission(access, "zatca.integrations.manage");
  const canManage = canPhase2AccessPermission(access, "zatca.integrations.manage");
  const productionMode = Boolean(productionAuthority);
  const term = search.trim().toLowerCase();
  const visible = useMemo(() => state.integrations.filter((integration) => {
    const branchVisible = integration.allowedBranchIds.length ? integration.allowedBranchIds.some((id) => phase2BranchAllowed(access, id)) : access.zatcaScopeLabel === "Entire business";
    const egsVisible = integration.allowedEgsIds.length ? integration.allowedEgsIds.some((id) => phase2EgsAllowed(access, id, deviceData.devices.find((unit) => unit.id === id)?.branchId)) : false;
    const scopeVisible = access.zatcaScopeLabel === "Entire business" || branchVisible || egsVisible;
    return scopeVisible && (kind === "All types" || integration.kind === kind) && (!term || `${integration.name} ${integration.kind} ${integration.sourceSystem} ${integration.status}`.toLowerCase().includes(term));
  }), [access, deviceData.devices, kind, state.integrations, term]);
  const selected = visible.find((item) => item.id === selectedId) ?? visible[0];
  const deliveries = state.deliveries.filter((item) => item.integrationId === selected?.id).slice(0, 8);
  const configAudit = state.auditEvents.filter((item) => item.integrationId === selected?.id).slice().reverse().slice(0, 5);
  const active = visible.filter((item) => item.status === "Active").length;
  const degraded = visible.filter((item) => item.status === "Degraded").length;
  const retrying = state.deliveries.filter((item) => visible.some((integration) => integration.id === item.integrationId) && item.status === "Retrying").length;

  function commit(next: Phase2IntegrationState, message: string, audit?: Omit<Phase2IntegrationAuditEvent, "id" | "occurredAt" | "actor">) {
    const withAudit = audit ? { ...next, auditEvents: [...next.auditEvents, { ...audit, id: `int-audit-${Date.now()}`, occurredAt: new Date().toLocaleString(), actor: access.userName }] } : next;
    onChange(withAudit);
    if (!productionMode) persistPhase2IntegrationState(withAudit, businessId);
    setNotice(message);
  }
  function toggle(integration: Phase2ExternalIntegration) {
    if (!canManage || integration.status === "Revoked") return;
    const nextStatus = integration.status === "Paused" ? "Active" : "Paused";
    if (productionAuthority) {
      void productionAuthority.lifecycle(integration, nextStatus === "Paused" ? "pause" : "resume").then(() => setNotice(`${integration.name} ${nextStatus === "Paused" ? "paused" : "resumed"}.`)).catch((error) => setNotice(error instanceof Error ? error.message : "Could not change integration status."));
      return;
    }
    commit({ ...state, integrations: state.integrations.map((item) => item.id === integration.id ? { ...item, status: nextStatus } : item) }, `${integration.name} ${nextStatus === "Paused" ? "paused" : "resumed"}.`, { integrationId: integration.id, action: nextStatus === "Paused" ? "Paused" : "Resumed", detail: `${integration.name} ${nextStatus === "Paused" ? "paused" : "resumed"}; retained credential identity and delivery evidence were preserved.` });
  }
  function requestCredentialRotation(integration: Phase2ExternalIntegration) {
    if (!canManage || integration.status === "Revoked") return;
    if (productionAuthority) {
      void productionAuthority.rotate(integration).then((result) => setNotice(`${integration.name} credential rotated. New client secret (shown once): ${result.clientSecret}`)).catch((error) => setNotice(error instanceof Error ? error.message : "Credential rotation failed."));
      return;
    }
    if (integration.rotationRequestedAt) return;
    const requestedAt = new Date().toLocaleString();
    commit({ ...state, integrations: state.integrations.map((item) => item.id === integration.id ? { ...item, rotationRequestedAt: requestedAt } : item) }, `${integration.name} credential rotation requested.`, { integrationId: integration.id, action: "Credential rotation requested", detail: "Backend-only rotation requested. The production secret must be shown once by the backend; the browser retains only the request event and resulting fingerprint." });
  }
  if (!canView) return <div className="ui-v2-page-stack"><section className="ui-v2-surface ui-v2-phase2-integration-denied"><LockKeyhole size={22} /><strong>Integration access is restricted</strong><span>Your ZATCA role does not include external integration visibility.</span></section></div>;

  return <>
    <div className="ui-v2-page-header ui-v2-phase2-page-header"><div className="ui-v2-page-header__copy"><span className="ui-v2-eyebrow">ZATCA Phase 2 · Configuration</span><h1 className="ui-v2-title-lg">External Integrations</h1><p className="ui-v2-body">Connect POS, ERP, e-commerce and custom systems to the SaaS ingress API without exposing or sharing ZATCA credentials.</p></div><div className="ui-v2-page-header__actions"><PrototypeButton size="sm" variant="quiet" onClick={() => { if (productionAuthority) void productionAuthority.refresh(); }} disabled={productionAuthority?.loading}><RefreshCcw size={13} /> Refresh health</PrototypeButton>{canManage ? <PrototypeButton size="sm" variant="primary" onClick={() => setEditor({ mode: "create" })}><Plus size={14} /> Add integration</PrototypeButton> : null}</div></div>
    <div className="ui-v2-page-stack ui-v2-phase2-integrations">
      {notice ? <div className="ui-v2-phase2-inline-notice" role="status"><CheckCircle2 size={14} /><span>{notice}</span><button type="button" onClick={() => setNotice("")}>Dismiss</button></div> : null}
      <section className="ui-v2-phase2-integration-security"><ShieldCheck size={18} /><div><strong>SaaS integration credentials are separate from ZATCA credentials</strong><span>External clients authenticate only to our application API. Production CSID, private keys, OTPs, invoice hashes and ZATCA secrets are never issued to or exposed through these connections.</span></div></section>
      <section className="ui-v2-phase2-integration-kpis"><div><span>Visible connections</span><strong>{visible.length}</strong><small>{active} active</small></div><div data-tone={degraded ? "warning" : "neutral"}><span>Degraded</span><strong>{degraded}</strong><small>requires source review</small></div><div data-tone={retrying ? "warning" : "neutral"}><span>Webhook retries</span><strong>{retrying}</strong><small>retained delivery events</small></div><div><span>Idempotency</span><strong>Required</strong><small>on all invoice create requests</small></div></section>
      {access.zatcaScopeLabel !== "Entire business" ? <section className="ui-v2-surface ui-v2-phase2-report-scope-note"><ShieldCheck size={15} /><div><strong>{access.zatcaRoleLabel} · {access.zatcaScopeLabel}</strong><span>Connections are visible only when they can submit to a branch or invoicing unit inside your current scope. The backend must re-authorize every inbound request independently.</span></div></section> : null}
      <section className="ui-v2-register ui-v2-phase2-integration-register">
        <div className="ui-v2-doc-toolbar"><div className="ui-v2-filter-bar__search ui-v2-doc-search"><Search size={15} /><input className="ui-v2-input" aria-label="Search external integrations" placeholder="Search connection or source system" value={search} onChange={(event) => setSearch(event.target.value)} /></div><label className="ui-v2-compact-select"><select value={kind} onChange={(event) => setKind(event.target.value)}><option>All types</option><option>POS</option><option>ERP</option><option>E-commerce</option><option>Custom API</option></select></label></div>
        <div className="ui-v2-phase2-integration-split"><div className="ui-v2-table-wrap"><table className="ui-v2-table ui-v2-phase2-integration-table"><thead><tr><th>Integration</th><th>Status</th><th>Scope</th><th>Last inbound</th><th aria-label="Open" /></tr></thead><tbody>{visible.map((integration) => <tr key={integration.id} data-active={selected?.id === integration.id ? "true" : "false"} data-ui-v2-row-action="true" aria-keyshortcuts="Enter Space" tabIndex={0} onClick={() => setSelectedId(integration.id)}><td><span className="ui-v2-table__primary"><strong>{integration.name}</strong><span>{integration.kind} · {integration.sourceSystem}</span></span></td><td><PrototypeStatus tone={statusTone(integration.status)}>{integration.status}</PrototypeStatus></td><td><span className="ui-v2-table__primary"><strong>{integration.allowedBranchIds.length || "Company"}</strong><span>{integration.allowedEgsIds.length ? `${integration.allowedEgsIds.length} EGS` : "branch-scoped"}</span></span></td><td>{integration.lastInboundAt ?? "No traffic"}</td><td><ArrowRight size={14} /></td></tr>)}</tbody></table>{!visible.length ? <div className="ui-v2-doc-empty"><Cable size={20} /><strong>No matching integrations</strong><span>Change the filters or add a scoped POS/ERP/API connection.</span></div> : null}</div>
          <aside className="ui-v2-phase2-integration-detail">{selected ? <><div className="ui-v2-phase2-submit-detail__head"><div><span>{selected.kind}</span><strong>{selected.name}</strong><small>{selected.sourceSystem}</small></div><PrototypeStatus tone={statusTone(selected.status)}>{selected.status}</PrototypeStatus></div><div className="ui-v2-phase2-submit-detail__meta"><span><small>Client ID</small><strong>{selected.clientIdMasked}</strong></span><span><small>Auth</small><strong>{selected.authMode}</strong></span><span><small>Fingerprint</small><strong>{selected.credentialFingerprint}</strong></span><span><small>Idempotency</small><strong>{selected.idempotencyRequired ? "Required" : "Not enforced"}</strong></span><span><small>Last success</small><strong>{selected.lastSuccessAt ?? "None"}</strong></span><span><small>Last failure</small><strong>{selected.lastFailureAt ?? "None"}</strong></span><span><small>Credential rotation</small><strong>{selected.rotationRequestedAt ? `Requested · ${selected.rotationRequestedAt}` : "Current"}</strong></span></div><div className="ui-v2-phase2-integration-scope"><small>Allowed issuing scope</small><div>{selected.allowedBranchIds.map((id) => <span key={id}>{issuingStructure.branches.find((branch) => branch.id === id)?.name ?? id}</span>)}{selected.allowedEgsIds.map((id) => <span key={id}>{deviceData.devices.find((unit) => unit.id === id)?.name ?? id}</span>)}</div></div><p className="ui-v2-phase2-submit-security"><KeyRound size={13} /> Only masked client identity and credential fingerprint are retained here. Raw SaaS client secrets are shown once by the production backend and are never stored in browser state.</p><div className="ui-v2-phase2-submit-detail__actions">{canManage ? <><PrototypeButton size="sm" variant="quiet" onClick={() => setEditor({ mode: "edit", integration: selected })}>Edit</PrototypeButton><PrototypeButton size="sm" variant="quiet" disabled={Boolean(selected.rotationRequestedAt)} title={selected.rotationRequestedAt ? "Rotation is already pending backend completion." : "Request a backend-only credential rotation."} onClick={() => requestCredentialRotation(selected)}><KeyRound size={13} /> Rotate credential</PrototypeButton><PrototypeButton size="sm" variant={selected.status === "Paused" ? "primary" : "quiet"} onClick={() => toggle(selected)}>{selected.status === "Paused" ? <Play size={13} /> : <Pause size={13} />}{selected.status === "Paused" ? "Resume" : "Pause"}</PrototypeButton></> : null}</div>{configAudit.length ? <div className="ui-v2-phase2-integration-audit"><small>Configuration audit</small>{configAudit.map((event) => <div key={event.id}><strong>{event.action}</strong><span>{event.detail}</span><em>{event.occurredAt} · {event.actor}</em></div>)}</div> : null}</> : <div className="ui-v2-phase2-submit-empty"><Cable size={20} /><strong>Select an integration</strong><span>Security, scope and delivery evidence appear here.</span></div>}</aside></div>
      </section>
      {selected ? <section className="ui-v2-surface ui-v2-phase2-integration-deliveries"><header><div><span className="ui-v2-eyebrow">Retained integration evidence</span><h2 className="ui-v2-title-sm">Recent request & webhook deliveries</h2></div><PrototypeStatus tone={deliveries.some((item) => item.status !== "Delivered") ? "warning" : "success"}>{deliveries.some((item) => item.status !== "Delivered") ? "Retry activity" : "Healthy"}</PrototypeStatus></header><div className="ui-v2-table-wrap"><table className="ui-v2-table"><thead><tr><th>Direction</th><th>Reference</th><th>Status</th><th>Attempts</th><th>Idempotency</th><th>When</th></tr></thead><tbody>{deliveries.map((delivery) => <tr key={delivery.id}><td>{delivery.direction}</td><td><span className="ui-v2-table__primary"><strong>{delivery.reference}</strong><span>{delivery.detail}</span></span></td><td><PrototypeStatus tone={deliveryTone(delivery.status)}>{delivery.status}</PrototypeStatus></td><td>{delivery.attempts}</td><td><code>{delivery.idempotencyKeyMasked}</code></td><td>{delivery.occurredAt}</td></tr>)}</tbody></table></div></section> : null}
    </div>
    {editor ? <IntegrationDrawer editor={editor} deviceData={deviceData} issuingStructure={issuingStructure} access={access} onClose={() => setEditor(null)} onSave={(value, existing) => {
      if (productionAuthority) {
        if (existing) {
          void productionAuthority.update(value, existing).then((result) => { setNotice(result?.webhookSecret ? `${value.name} saved. New webhook secret (shown once): ${result.webhookSecret}` : `${value.name} saved.`); setEditor(null); }).catch((error) => setNotice(error instanceof Error ? error.message : "Could not save integration."));
        } else {
          void productionAuthority.create(value).then((credential) => { setNotice(`${value.name} created. Client ID: ${credential.clientId} · client secret (shown once): ${credential.clientSecret}${credential.webhookSecret ? ` · webhook secret: ${credential.webhookSecret}` : ""}`); setEditor(null); }).catch((error) => setNotice(error instanceof Error ? error.message : "Could not create integration."));
        }
        return;
      }
      const next = existing ? state.integrations.map((item) => item.id === existing.id ? { ...existing, ...value } : item) : [...state.integrations, value];
      commit({ ...state, integrations: next }, `${value.name} saved.`, { integrationId: value.id, action: existing ? "Updated" : "Created", detail: `${value.kind} integration saved with branch/EGS scope, mandatory idempotency and ${value.webhookEnabled ? "webhook callbacks enabled" : "webhook callbacks disabled"}.` }); setSelectedId(value.id); setEditor(null);
    }} /> : null}
  </>;
}

type FormValue = { name: string; kind: Phase2ExternalIntegrationKind; sourceSystem: string; authMode: Phase2ExternalIntegration["authMode"]; branchId: string; egsId: string; webhookEnabled: boolean; webhookDestinationMasked: string; autoSubmit: boolean };

function IntegrationDrawer({ editor, deviceData, issuingStructure, access, onClose, onSave }: { editor: NonNullable<Editor>; deviceData: Phase2DevicePrototypeData; issuingStructure: Phase2IssuingStructureData; access: Phase2AccessContext; onClose: () => void; onSave: (value: Phase2ExternalIntegration, existing?: Phase2ExternalIntegration) => void }) {
  const existing = editor.integration;
  const availableBranches = issuingStructure.branches.filter((branch) => branch.status === "Active" && phase2BranchAllowed(access, branch.id));
  const availableUnits = deviceData.devices.filter((unit) => unit.status !== "Retired" && phase2EgsAllowed(access, unit.id, unit.branchId));
  const baseline: FormValue = { name: existing?.name ?? "", kind: existing?.kind ?? "POS", sourceSystem: existing?.sourceSystem ?? "", authMode: existing?.authMode ?? "Signed API key", branchId: existing?.allowedBranchIds[0] ?? availableBranches[0]?.id ?? "", egsId: existing?.allowedEgsIds[0] ?? "", webhookEnabled: existing?.webhookEnabled ?? true, webhookDestinationMasked: existing?.webhookDestinationMasked ?? "", autoSubmit: false };
  const [value, setValue] = useState<FormValue>(baseline);
  const [submitted, setSubmitted] = useState(false);
  const errors = [!value.name.trim() ? "Integration name is required." : "", !value.sourceSystem.trim() ? "Source system is required." : "", !value.branchId ? "An allowed issuing branch is required." : "", value.egsId && deviceData.devices.find((unit) => unit.id === value.egsId)?.branchId !== value.branchId ? "The selected invoicing unit must belong to the selected branch." : ""].filter(Boolean);
  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault(); setSubmitted(true); if (errors.length) return;
    const id = existing?.id ?? `int-${Date.now()}`;
    onSave({ id, name: value.name.trim(), kind: value.kind, status: existing?.status ?? "Draft", sourceSystem: value.sourceSystem.trim(), clientIdMasked: existing?.clientIdMasked ?? "Generated after backend activation", credentialFingerprint: existing?.credentialFingerprint ?? "Generated after backend activation", authMode: value.authMode, allowedBranchIds: [value.branchId], allowedEgsIds: value.egsId ? [value.egsId] : [], idempotencyRequired: true, webhookEnabled: value.webhookEnabled, webhookDestinationMasked: value.webhookDestinationMasked.trim() || undefined, lastInboundAt: existing?.lastInboundAt, lastSuccessAt: existing?.lastSuccessAt, lastFailureAt: existing?.lastFailureAt, createdAt: existing?.createdAt ?? new Date().toLocaleString(), createdBy: existing?.createdBy ?? access.userName, revision: existing?.revision, autoSubmit: value.autoSubmit }, existing);
  }
  return <PrototypeFormDrawer eyebrow="ZATCA Phase 2 · SaaS ingress" title={existing ? "Edit external integration" : "Add external integration"} description="Configure an application-level client and its permitted issuing scope. This never grants access to Production CSID or private-key material." size="wide" onClose={onClose} onSubmit={submit} dirty={prototypeFormDirty(baseline, value)} validationErrors={submitted ? errors : []} context={<PrototypeFormContext icon={<ServerCog size={16} />} title={value.name || "New integration"} meta={`${value.kind} · ${value.branchId ? issuingStructure.branches.find((branch) => branch.id === value.branchId)?.name ?? value.branchId : "No branch"}`} trailing={<PrototypeStatus tone={existing?.status === "Active" ? "success" : "neutral"}>{existing?.status ?? "Draft"}</PrototypeStatus>} />} footer={<PrototypeFormFooter note="Production creates and rotates client secrets server-side. The UI retains only masked identifiers/fingerprints and audit events."><PrototypeFormCancelButton>Cancel</PrototypeFormCancelButton><PrototypeFormSubmitButton>Save integration</PrototypeFormSubmitButton></PrototypeFormFooter>}>
    <PrototypeFormSection title="Connection identity" description="Identify the source application and choose the SaaS authentication method."><div className="ui-v2-form-grid"><label className="ui-v2-field ui-v2-col-7"><span className="ui-v2-field__label">Integration name *</span><input className="ui-v2-input" value={value.name} onChange={(event) => setValue({ ...value, name: event.target.value })} aria-invalid={submitted && !value.name.trim() || undefined} /></label><label className="ui-v2-field ui-v2-col-5"><span className="ui-v2-field__label">Type</span><select className="ui-v2-input" value={value.kind} onChange={(event) => setValue({ ...value, kind: event.target.value as Phase2ExternalIntegrationKind })}><option>POS</option><option>ERP</option><option>E-commerce</option><option>Custom API</option></select></label><label className="ui-v2-field ui-v2-col-7"><span className="ui-v2-field__label">Source system *</span><input className="ui-v2-input" value={value.sourceSystem} onChange={(event) => setValue({ ...value, sourceSystem: event.target.value })} /></label><label className="ui-v2-field ui-v2-col-5"><span className="ui-v2-field__label">Authentication</span><select className="ui-v2-input" value={value.authMode} onChange={(event) => setValue({ ...value, authMode: event.target.value as FormValue["authMode"] })}><option>Signed API key</option><option>OAuth 2.0 client credentials</option></select></label></div></PrototypeFormSection>
    <PrototypeFormSection title="Issuing scope" description="Inbound documents resolve only to the permitted branch/EGS and are retained for official SDK validation before an operator submits them."><div className="ui-v2-form-grid"><label className="ui-v2-field ui-v2-col-6"><span className="ui-v2-field__label">Allowed branch *</span><select className="ui-v2-input" value={value.branchId} onChange={(event) => setValue({ ...value, branchId: event.target.value, egsId: "" })}><option value="">Select branch</option>{availableBranches.map((branch) => <option key={branch.id} value={branch.id}>{branch.name}</option>)}</select></label><label className="ui-v2-field ui-v2-col-6"><span className="ui-v2-field__label">Restrict to invoicing unit</span><select className="ui-v2-input" value={value.egsId} onChange={(event) => setValue({ ...value, egsId: event.target.value })}><option value="">Any eligible EGS in branch</option>{availableUnits.filter((unit) => unit.branchId === value.branchId).map((unit) => <option key={unit.id} value={unit.id}>{unit.name}</option>)}</select></label></div><PrototypeFormNotice icon={<LockKeyhole size={15} />} title="SDK validation is required">Every create request needs a source idempotency key. Automatic submission is unavailable until a durable validation and submission workflow is installed.</PrototypeFormNotice></PrototypeFormSection>
    <PrototypeFormSection title="Status callback" description="Optionally notify the source system when issuance, clearance, reporting or correction state changes."><div className="ui-v2-form-grid"><label className="ui-v2-check-row ui-v2-col-12"><input type="checkbox" checked={value.webhookEnabled} onChange={(event) => setValue({ ...value, webhookEnabled: event.target.checked })} /><span><strong>Enable outbound webhooks</strong><small>Production signs webhook events and retries retained events with exponential backoff.</small></span></label>{value.webhookEnabled ? <label className="ui-v2-field ui-v2-col-12"><span className="ui-v2-field__label">Destination / masked reference</span><input className="ui-v2-input" value={value.webhookDestinationMasked} onChange={(event) => setValue({ ...value, webhookDestinationMasked: event.target.value })} placeholder="https://erp.example.sa/zatca/events" /></label> : null}</div><PrototypeFormNotice icon={<Webhook size={15} />} title="Webhook secrets are not displayed here">Production should store destination secrets encrypted and expose only rotation/status controls plus safe delivery logs.</PrototypeFormNotice></PrototypeFormSection>
  </PrototypeFormDrawer>;
}
