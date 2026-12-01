import { useState, type FormEvent } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { isAxiosError } from "axios";
import { apiClient } from "../../api/client";
import PrototypeButton from "../../workspace/components/PrototypeButton";

type Stage = "started" | "notified" | "restored" | "resolution_notified" | "reconciled";
type OutageEvent = { id: string; incident_id: string; created_at: string; evidence: { stage: Stage; reason: string; reference: string; occurred_at?: string } };
const nextStage: Partial<Record<Stage, Stage>> = { started: "notified", notified: "restored", restored: "resolution_notified", resolution_notified: "reconciled" };
const labels: Record<Stage, string> = { started: "Failure recorded", notified: "Portal notification recorded", restored: "Service restored", resolution_notified: "Portal resolution recorded", reconciled: "Reconciliation recorded" };

export default function Phase2OutageRecovery(props: { profileId: string; environment: string; canManage: boolean }) {
  return <OutageForm key={`${props.environment}:${props.profileId}`} {...props} />;
}

function OutageForm({ profileId, environment, canManage }: { profileId: string; environment: string; canManage: boolean }) {
  const [open, setOpen] = useState(false);
  const [selected, setSelected] = useState("");
  const [reason, setReason] = useState("");
  const [reference, setReference] = useState("");
  const [occurred, setOccurred] = useState("");
  const [newIncidentId, setNewIncidentId] = useState(() => crypto.randomUUID());
  const client = useQueryClient();
  const key = ["zatca", "outage-events", environment, profileId];
  const history = useQuery({ queryKey: key, enabled: open && Boolean(profileId), queryFn: async () => {
    const response = await apiClient.get("zatca/outage-events/", { params: { profile_id: profileId } });
    return response.data as { environment: string; can_manage: boolean; events: OutageEvent[] };
  } });
  const latest = new Map<string, OutageEvent>();
  for (const event of history.data?.events ?? []) if (!latest.has(event.incident_id)) latest.set(event.incident_id, event);
  const current = latest.get(selected);
  const stage = current ? nextStage[current.evidence.stage] : "started";
  const write = useMutation({ mutationFn: async () => {
    if (!stage || history.data?.environment !== environment) throw new Error("Refresh this issuing unit before recording evidence.");
    return apiClient.post("zatca/outage-events/", { profile_id: profileId, incident_id: current?.incident_id ?? newIncidentId, stage,
      expected_event_id: current?.id ?? null, occurred_at: stage === "started" ? new Date(occurred).toISOString() : null, reference, reason,
    }, { headers: { "Idempotency-Key": `outage-${current?.incident_id ?? newIncidentId}-${stage}-${current?.id ?? "new"}` } });
  }, onSuccess: async () => { setReason(""); setReference(""); setSelected(current?.incident_id ?? newIncidentId); setNewIncidentId(crypto.randomUUID()); await client.invalidateQueries({ queryKey: key }); } });
  function submit(event: FormEvent) { event.preventDefault(); if (!write.isPending) write.mutate(); }
  const error = write.error ?? history.error;
  const errorMessage = isAxiosError(error) && typeof error.response?.data?.detail === "string"
    ? error.response.data.detail : error instanceof Error ? error.message : "Outage evidence could not be loaded or saved.";
  return <details className="ui-v2-section" onToggle={event => setOpen(event.currentTarget.open)}>
    <summary className="ui-v2-title-sm">Outage and recovery</summary>
    {open ? <div className="ui-v2-page-stack">
      <p className="ui-v2-body">{environment === "production" ? "If a failure prevents invoice generation or storage, notify ZATCA through its portal, then notify it again when service is restored. Record the references here and reconcile every downtime transaction." : "Rehearse incident handling for this test unit. Use TEST- references; do not submit real failure notifications for a simulation or sandbox fixture."}</p>
      {environment === "production" ? <a href="https://zatca.gov.sa/en/E-Invoicing/FailureNotifications/Pages/VerifyTaxpayer.aspx" target="_blank" rel="noopener noreferrer">Open ZATCA failure notifications</a> : null}
      <p className="ui-v2-caption">Saving evidence here does not notify ZATCA or change an invoice. Keep all downtime transactions in your transaction ledger; record the reconciliation reference after the backlog is resolved.</p>
      {error ? <div role="alert">{errorMessage}<PrototypeButton variant="quiet" onClick={() => { write.reset(); void history.refetch(); }}>Refresh history</PrototypeButton></div> : null}
      <label className="ui-v2-field">Incident<select value={selected} onChange={event => { setSelected(event.target.value); setReason(""); setReference(""); write.reset(); }} disabled={write.isPending}><option value="">Record a new failure</option>{[...latest.values()].map(event => <option value={event.incident_id} key={event.incident_id}>{new Date(event.created_at).toLocaleString()} · {labels[event.evidence.stage]}</option>)}</select></label>
      {current ? <p className="ui-v2-body">{labels[current.evidence.stage]} · {current.evidence.reason} {current.evidence.reference}</p> : null}
      {canManage && history.data?.can_manage && stage ? <form onSubmit={submit} className="ui-v2-page-stack">
        <h3 className="ui-v2-title-sm">{labels[stage]}</h3>
        {stage === "started" ? <label className="ui-v2-field">Failure began (your local time)<input type="datetime-local" required value={occurred} onChange={e => setOccurred(e.target.value)} /></label> : null}
        {["notified", "resolution_notified", "reconciled"].includes(stage) ? <label className="ui-v2-field">{stage === "reconciled" ? "Transaction-ledger reconciliation reference" : environment === "production" ? "ZATCA portal reference" : "Rehearsal reference (TEST-)"}<input required minLength={3} maxLength={200} value={reference} onChange={e => setReference(e.target.value)} /></label> : null}
        <label className="ui-v2-field">What happened or what was verified?<textarea required minLength={10} maxLength={2000} value={reason} onChange={e => setReason(e.target.value)} /></label>
        <PrototypeButton type="submit" disabled={write.isPending || !history.data || history.isFetching}>{write.isPending ? "Recording…" : "Record evidence"}</PrototypeButton>
      </form> : null}
      {selected ? <ol>{(history.data?.events ?? []).filter(e => e.incident_id === selected).toReversed().map(e => <li key={e.id}>{labels[e.evidence.stage]} · {new Date(e.created_at).toLocaleString()} · {e.evidence.reference || e.evidence.reason}</li>)}</ol> : null}
    </div> : null}
  </details>;
}
