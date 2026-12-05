import Phase2OutageRecovery from "./Phase2OutageRecovery";
import { useEffect, useRef, useState } from "react";
import { Check, CircleAlert, ExternalLink, RefreshCw, ShieldCheck } from "lucide-react";

import PrototypeButton from "../../workspace/components/PrototypeButton";
import PrototypeField from "../../workspace/components/PrototypeField";
import PrototypeStatus from "../../workspace/components/PrototypeStatus";
import type { BusinessAccount, Document } from "../documents/types";
import { createPhase2TestProfileApi, usePhase2ProductionSetup, type Phase2IntegrationProfile, type Phase2IssuingBranchRecord } from "./server";
import { simulationProgress } from "./simulationProgress";
import Phase2OnboardingSteps from "./Phase2OnboardingSteps";
import ErrorBoundary from "../../shared/components/ErrorBoundary";

type Scenario = { invoice_profile: "standard" | "simplified"; invoice_kind: "invoice" | "credit_note" | "debit_note"; complete: boolean; state?: string; message?: string; document_id?: string };

type Props = {
  business: BusinessAccount;
  profiles: Phase2IntegrationProfile[];
  environment: "simulation" | "sandbox";
  onChangeEnvironment: (environment: "simulation" | "sandbox") => void;
  branches: Phase2IssuingBranchRecord[];
  documents: Document[];
  canManage: boolean;
  canPrepare: boolean;
  onRefresh: () => void;
  onOpenBranches: () => void;
  onOpenBusiness: () => void;
  onOpenInvoice: (profile: "standard" | "simplified", unitId: string) => void;
  onOpenDocument: (documentId: string) => void;
  onOpenProduction: () => void;
};

function errorText(error: unknown) {
  if (Number((error as { response?: { status?: number } })?.response?.status) >= 500) return "We couldn’t complete this request. Please try again.";
  const payload = (error as { response?: { data?: Record<string, unknown> } })?.response?.data;
  const detail = payload?.field_errors ?? payload?.detail ?? payload?.message ?? payload;
  function describe(value: unknown, field = ""): string {
    if (typeof value === "string") return field ? `${field.replaceAll("_", " ")}: ${value}` : value;
    if (Array.isArray(value)) return value.map((entry) => describe(entry, field)).filter(Boolean).join(" · ");
    if (value && typeof value === "object") return Object.entries(value).map(([key, entry]) => describe(entry, field ? `${field} ${key}` : key)).filter(Boolean).join(" · ");
    return "";
  }
  const message = describe(detail);
  if (message.trim()) return message;
  return "We couldn’t complete this request. Please try again.";
}

export default function Phase2Simulation(props: Props) {
  return <ErrorBoundary key={`${props.business.id}:${props.environment}`} layout="section"><SimulationWorkspace {...props} /></ErrorBoundary>;
}

function SimulationWorkspace(props: Props) {
  const storageKey = `zatca:${props.environment}:unit:${props.business.id}`;
  const [selected, setSelected] = useState(() => { try { return sessionStorage.getItem(storageKey) || ""; } catch { return ""; } });
  const profiles = props.profiles.filter(profile => profile.environment === props.environment && profile.business === props.business.id);
  const selectedId = profiles.find(profile => profile.id === selected)?.id ?? profiles.find(profile => profile.is_active)?.id ?? profiles[0]?.id ?? "";
  function select(id: string) {
    setSelected(id);
    try { sessionStorage.setItem(storageKey, id); } catch { /* Selection is optional when browser storage is unavailable. */ }
  }
  return <SimulationFlow key={selectedId || "new"} {...props} profiles={profiles} selectedId={selectedId} onSelect={select} />;
}

function SimulationFlow({ business, profiles, environment, onChangeEnvironment, branches, documents, canManage, canPrepare, onRefresh, onOpenBranches, onOpenBusiness, onOpenInvoice, onOpenDocument, onOpenProduction, selectedId, onSelect }: Props & { selectedId: string; onSelect: (id: string) => void }) {
  const [solution, setSolution] = useState("CS Fatoora Test Unit");
  const [device, setDevice] = useState("");
  const [branchId, setBranchId] = useState("");
  const [addingUnit, setAddingUnit] = useState(false);
  const [otp, setOtp] = useState("");
  const [location, setLocation] = useState("");
  const [category, setCategory] = useState("");
  const [memberTin, setMemberTin] = useState("");
  const vatGroup = String(business.vat_number || "").replace(/\D/g, "")[10] === "1";
  const [invoiceType, setInvoiceType] = useState<"1100" | "1000" | "0100">("1100");
  const [busy, setBusy] = useState("");
  const [notice, setNotice] = useState("");
  const [error, setError] = useState("");
  const simulationProfiles = profiles;
  const sandbox = environment === "sandbox";
  const testName = sandbox ? "Integration Sandbox" : "FATOORA simulation";
  const identityReady = /^3\d{13}3$/.test(String(business.vat_number || "").replace(/\D/g, "")) && Boolean((business.legal_name || business.name)?.trim() && business.commercial_registration_number?.trim());
  const setup = usePhase2ProductionSetup({ enabled: true, business, profiles, selectedProfileId: selectedId, environment });
  const profile = setup.data?.profile ?? setup.profile;
  const checks = setup.data?.readiness?.steps?.find((step) => step.key === "compliance_checks");
  const coverage = checks?.data || {};
  const scenarios = Array.isArray(coverage.scenarios) ? coverage.scenarios as Scenario[] : [];
  const progress = simulationProgress(business.id, profile, setup.data, documents, environment);
  const checksPassed = progress.checksPassed;
  const testCsid = progress.credentialReady;
  const capability = String(coverage.invoice_type || "1100");
  const testDocuments = documents.filter((document) => document.zatca_environment === environment && document.metadata?.zatca_compliance_sample !== true && document.metadata?.zatca_compliance_only !== true
    && String(document.metadata?.zatca_profile_id || document.metadata?.integration_profile_id || "") === profile?.id);
  const activeBranches = branches.filter((branch) => branch.status === "active");
  const connected = Boolean(profile?.csid_reference_masked && setup.data?.readiness.steps?.some(step => step.key === "compliance_onboarding" && step.status === "complete"));
  const operation = useRef(false);
  const mounted = useRef(false);
  useEffect(() => { mounted.current = true; return () => { mounted.current = false; }; }, []);
  const stages = [
    { key: "unit", title: "Test unit", complete: Boolean(identityReady && profile?.is_active && activeBranches.some(branch => branch.id === profile.issuing_branch)) },
    { key: "connect", title: "Connect with OTP", complete: connected },
    { key: "checks", title: "ZATCA checks", complete: checksPassed },
    { key: "invoices", title: "Test invoices", complete: testCsid && progress.invoiceTests.every(test => test.complete) },
    { key: "review", title: "Review results", complete: progress.complete },
  ];

  async function run(label: string, action: () => Promise<unknown>) {
    if (operation.current) return;
    operation.current = true;
    setBusy(label); setError(""); setNotice("");
    try {
      await action();
      if (!mounted.current) return;
      setNotice(`${label} submitted. Checking progress…`);
      if (setup.enabled) await setup.refetch();
      onRefresh();
    } catch (cause) { if (mounted.current) setError(errorText(cause)); }
    finally { operation.current = false; if (mounted.current) setBusy(""); }
  }

  async function createUnit() {
    const branch = activeBranches.find((item) => item.id === branchId);
    if (!branch) return;
    await run("Test unit", async () => {
      const created = await createPhase2TestProfileApi({ solution_name: solution.trim(), device_id: device.trim(), issuing_branch: branch.id, branch_name: branch.name, environment, transport_mode: "live", phase2_enabled: true, is_active: true });
      if (!mounted.current) return;
      onRefresh();
      onSelect(created.id);
      setDevice("");
      setAddingUnit(false);
    });
  }

  function candidate(scenario: Scenario) {
    return documents.find((document) => document.metadata?.zatca_compliance_sample === true
      && String(document.metadata?.zatca_profile_id || "") === profile?.id
      && document.zatca_environment === environment
      && String(document.status || "").toLowerCase() === "draft"
      && (document.invoice_profile || document.metadata?.invoice_profile || (document.phase2_lane === "b2c" ? "simplified" : "standard")) === scenario.invoice_profile
      && document.definition_code === (scenario.invoice_kind === "invoice" ? "vat_invoice" : scenario.invoice_kind)
      && document.zatca_snapshot_frozen === true);
  }

  async function checkScenario(scenario: Scenario) {
    if (scenario.complete || ["pending", "processing"].includes(scenario.state || "")) return;
    const sample = candidate(scenario) ?? (await setup.prepareComplianceSample.mutateAsync({ invoice_profile: scenario.invoice_profile, invoice_kind: scenario.invoice_kind })).document;
    if (!mounted.current) return;
    await setup.complianceCheck.mutateAsync(sample.id);
  }

  async function checkRequiredScenarios() {
    await run("Required checks", async () => {
      for (const scenario of scenarios) {
        if (!mounted.current) return;
        // A failed sample needs review; never silently resubmit it in a batch.
        if (["failed", "rejected"].includes(scenario.state || "")) continue;
        await checkScenario(scenario);
      }
    });
  }

  return <div className="ui-v2-page-stack ui-v2-zatca-simulation">
    <div className="ui-v2-page-header ui-v2-phase2-page-header"><div className="ui-v2-page-header__copy"><span className="ui-v2-eyebrow">ZATCA Phase 2 · Connected testing</span><h1 className="ui-v2-title-lg">Sandbox and simulation testing</h1><p className="ui-v2-body">Test OTP onboarding, clearance and reporting with {testName}.</p></div><PrototypeStatus tone="warning">Test environment</PrototypeStatus></div>
    <PrototypeField kind="select" label="ZATCA test environment" value={environment} disabled={!!busy} options={[{ value: "sandbox", label: "Integration Sandbox" }, { value: "simulation", label: "FATOORA Simulation" }]} onChange={(event) => onChangeEnvironment(event.target.value === "sandbox" ? "sandbox" : "simulation")} />
    <p className="ui-v2-body">Use test data and an OTP for the selected environment. Test units, credentials and invoices stay separate from production.</p>
    <Phase2OnboardingSteps stages={stages} label="Test onboarding progress" />
    {setup.isLoading ? <p className="ui-v2-body" role="status">Loading test unit…</p> : null}
    {setup.error ? <div className="ui-v2-zatca-security-note" role="alert"><CircleAlert size={15} /><span>We couldn’t load this test unit’s progress. Please try again.</span><PrototypeButton size="sm" variant="quiet" onClick={() => { void setup.refetch(); }}>Retry</PrototypeButton></div> : null}
    {profile?.last_error ? <div className="ui-v2-zatca-security-note" role="alert"><CircleAlert size={15} /><span>This test unit needs attention. Review its setup before continuing.</span></div> : null}
    {!identityReady ? <div className="ui-v2-zatca-security-note"><CircleAlert size={15} /><span>Add your legal business name, Saudi VAT number and commercial registration to continue.</span><PrototypeButton size="sm" variant="quiet" onClick={onOpenBusiness}>Business details</PrototypeButton></div> : null}
    {error ? <div className="ui-v2-zatca-security-note" role="alert"><CircleAlert size={15} /><span>{error}</span></div> : null}
    {notice ? <div className="ui-v2-zatca-security-note" role="status"><ShieldCheck size={15} /><span>{notice}</span></div> : null}
    <section className="ui-v2-section"><div className="ui-v2-section__header"><div className="ui-v2-section__copy"><h2 className="ui-v2-title-sm">1. Test unit</h2></div>{simulationProfiles.length ? <PrototypeButton size="sm" variant="quiet" disabled={!canManage || !!busy} aria-expanded={addingUnit} onClick={() => setAddingUnit((current) => !current)}>{addingUnit ? "Cancel" : "Add test unit"}</PrototypeButton> : null}</div>
      {simulationProfiles.length ? <PrototypeField kind="select" label="Test unit" value={profile?.id || ""} disabled={!!busy} onChange={(event) => onSelect(event.target.value)} options={simulationProfiles.map((item) => ({ value: item.id, label: item.device_id || item.solution_name || item.id }))} /> : null}
      {!simulationProfiles.length || addingUnit ? <>
        <div className="ui-v2-form-grid ui-v2-zatca-simulation__fields">
          <PrototypeField label="Unit name" required value={solution} disabled={!canManage || !!busy} onChange={(event) => setSolution(event.target.value)} />
          <PrototypeField label="Device ID" required value={device} disabled={!canManage || !!busy} placeholder="e.g. TEST-01" onChange={(event) => setDevice(event.target.value)} />
          <PrototypeField kind="select" label="Issuing branch" required value={branchId} disabled={!canManage || !!busy} onChange={(event) => setBranchId(event.target.value)} options={[{ value: "", label: "Select a branch" }, ...activeBranches.map((branch) => ({ value: branch.id, label: branch.name }))]} />
        </div>
        <div className="ui-v2-zatca-actions-cluster"><PrototypeButton variant="primary" disabled={!canManage || !identityReady || !!busy || !solution.trim() || !device.trim() || !branchId} onClick={() => { void createUnit(); }}>{busy === "Test unit" ? "Creating…" : "Create test unit"}</PrototypeButton><PrototypeButton variant="quiet" onClick={onOpenBranches}>{activeBranches.length ? "Manage branches" : "Add branch"}</PrototypeButton></div>
      </> : null}
    </section>
    {profile ? <>
      <section className="ui-v2-section"><div className="ui-v2-section__header"><div className="ui-v2-section__copy"><h2 className="ui-v2-title-sm">Connect with OTP</h2>{!profile.csid_reference_masked ? <p className="ui-v2-body">{sandbox ? "Use the OTP issued for the Integration Sandbox in the ZATCA Developer Portal." : "In the FATOORA Simulation Portal, choose Onboard New Solution Unit/Device and use the OTP for that device."}</p> : null}</div><PrototypeStatus tone={connected ? "success" : "warning"}>{connected ? "Connected" : profile.csid_reference_masked || profile.onboarding_status === "in_progress" ? "Checking connection" : "OTP required"}</PrototypeStatus></div>
        {!profile.csid_reference_masked ? <>
          <a className="ui-v2-zatca-simulation__portal" href={sandbox ? "https://sandbox.zatca.gov.sa/" : "https://fatoora.zatca.gov.sa/"} target="_blank" rel="noopener noreferrer">{sandbox ? "Open ZATCA Developer Portal" : "Open FATOORA Simulation Portal"} <ExternalLink size={13} /></a>
          <div className="ui-v2-form-grid ui-v2-zatca-simulation__fields">
            <PrototypeField label={sandbox ? "Sandbox OTP" : "Simulation OTP"} required type="password" inputMode="numeric" autoComplete="one-time-code" maxLength={6} value={otp} disabled={!canManage || !!busy} onChange={(event) => setOtp(event.target.value.replace(/[^0-9]/g, "").slice(0, 6))} />
            <PrototypeField label="Unit location" required value={location} disabled={!canManage || !!busy} onChange={(event) => setLocation(event.target.value)} placeholder="Riyadh, Saudi Arabia" />
            <PrototypeField label="Business activity" required value={category} disabled={!canManage || !!busy} onChange={(event) => setCategory(event.target.value)} />
            {vatGroup ? <PrototypeField label="VAT group member TIN" inputMode="numeric" maxLength={10} pattern="[0-9]{10}" required value={memberTin} disabled={!canManage || !!busy} onChange={(event) => setMemberTin(event.target.value)} placeholder="10-digit TIN" /> : null}
            <PrototypeField kind="select" label="Invoice types" value={invoiceType} disabled={!canManage || !!busy} onChange={(event) => setInvoiceType(event.target.value as typeof invoiceType)} options={[{ value: "1100", label: "Standard and simplified" }, { value: "1000", label: "Standard only" }, { value: "0100", label: "Simplified only" }]} />
          </div>
          <PrototypeButton variant="primary" disabled={!canManage || !identityReady || !!busy || !/^\d{6}$/.test(otp) || !location.trim() || !category.trim() || (vatGroup && !/^\d{10}$/.test(memberTin))} onClick={() => { const current = otp.trim(); setOtp(""); void run("Connection request", () => setup.beginOnboarding.mutateAsync({ otp: current, branchName: profile.branch_name || activeBranches.find((branch) => branch.id === profile.issuing_branch)?.name || "Test branch", locationAddress: location, businessCategory: category, memberTin: vatGroup ? memberTin : undefined, invoiceType })); }}>Connect test unit</PrototypeButton>
        </> : null}
      </section>
      <section className="ui-v2-section"><div className="ui-v2-section__header"><div className="ui-v2-section__copy"><h2 className="ui-v2-title-sm">Run ZATCA checks</h2></div><PrototypeStatus tone={checksPassed ? "success" : "warning"}>{coverage.required || scenarios.length ? `${Number(coverage.completed || 0)} / ${Number(coverage.required || scenarios.length)} passed` : "Not started"}</PrototypeStatus></div>
        {!connected ? <p className="ui-v2-body">Connect your test unit first.</p> : null}
        {!checksPassed ? <PrototypeButton variant="primary" disabled={!canManage || !connected || !!busy || setup.isFetching || !scenarios.some(scenario => !scenario.complete && !["pending", "processing", "failed", "rejected"].includes(scenario.state || ""))} onClick={() => { void checkRequiredScenarios(); }}>Run required checks</PrototypeButton> : null}
        <div className="ui-v2-zatca-check-list">{scenarios.map((scenario) => {
          const key = `${scenario.invoice_profile}:${scenario.invoice_kind}`;
          const pending = ["pending", "processing"].includes(scenario.state || "");
          const failed = ["failed", "rejected"].includes(scenario.state || "");
          return <div className="ui-v2-zatca-check" key={key}><span>{scenario.complete ? <Check size={13} /> : "•"}</span><div><strong>{scenario.invoice_profile === "standard" ? "Standard" : "Simplified"} {scenario.invoice_kind.replaceAll("_", " ")}</strong><small>{scenario.complete ? "ZATCA accepted" : pending ? "Queued · checking with ZATCA" : failed ? scenario.message || "Check failed. Review the sample before retrying." : "Ready to prepare and check"}</small></div>{!scenario.complete ? <PrototypeButton size="sm" disabled={!canManage || !!busy || !connected || pending} onClick={() => { if (failed && scenario.document_id) onOpenDocument(scenario.document_id); else void run(`Check ${key}`, () => checkScenario(scenario)); }}>{failed ? "Review sample" : pending ? "Checking…" : "Run check"}</PrototypeButton> : null}</div>;
        })}</div>
      </section>
      <section className="ui-v2-section"><div className="ui-v2-section__header"><div className="ui-v2-section__copy"><h2 className="ui-v2-title-sm">Test invoices</h2></div><PrototypeStatus tone={testCsid ? "success" : "warning"}>{testCsid ? "Ready" : "Not ready"}</PrototypeStatus></div>
        {!testCsid && profile.production_csid_reference_masked ? <p className="ui-v2-body">This test credential needs attention. Add and onboard a new test unit to continue testing.</p> : !testCsid ? <PrototypeButton variant="primary" disabled={!canManage || !!busy || !checksPassed || setup.isFetching} onClick={() => { void run("Test credential request", () => setup.requestProductionCsid.mutateAsync()); }}>Get test credential</PrototypeButton> : <div className="ui-v2-zatca-actions-cluster">{capability[0] === "1" ? <PrototypeButton variant="primary" disabled={!canPrepare} onClick={() => onOpenInvoice("standard", profile.id)}>Test standard invoice</PrototypeButton> : null}{capability[1] === "1" ? <PrototypeButton variant="secondary" disabled={!canPrepare} onClick={() => onOpenInvoice("simplified", profile.id)}>Test simplified invoice</PrototypeButton> : null}</div>}
        <p className="ui-v2-body">Open a test invoice to validate, submit, inspect ZATCA’s response, and download available outputs. Create linked credit or debit notes from its document actions.</p>
      </section>
    </> : null}
    {profile && !sandbox ? <Phase2OutageRecovery profileId={profile.id} environment="simulation" canManage={canManage} /> : null}
    <section className="ui-v2-section"><div className="ui-v2-section__header"><div className="ui-v2-section__copy"><h2 className="ui-v2-title-sm">Recent test invoices</h2></div><PrototypeButton size="sm" variant="quiet" onClick={() => { if (setup.enabled) void setup.refetch(); onRefresh(); }}><RefreshCw size={13} /> Refresh</PrototypeButton></div><div className="ui-v2-zatca-check-list">{testDocuments.length ? testDocuments.map((document) => <div className="ui-v2-zatca-check" key={document.id}><span><ShieldCheck size={13} /></span><div><strong>{document.document_number || document.title || document.id}</strong><small>{document.invoice_profile || "Invoice"} · {document.zatca_status || document.status || "Draft"}</small></div><PrototypeButton size="sm" variant="quiet" onClick={() => onOpenDocument(document.id)}>Open</PrototypeButton></div>) : <div className="ui-v2-zatca-security-note">No test invoices yet.</div>}</div></section>
    <section className="ui-v2-section"><div className="ui-v2-section__header"><div className="ui-v2-section__copy"><h2 className="ui-v2-title-sm">Test results</h2></div><PrototypeStatus tone={progress.complete ? "success" : "warning"}>{progress.complete ? "Invoice tests passed" : "Tests incomplete"}</PrototypeStatus></div>
      <div className="ui-v2-zatca-check-list">
        {[{ label: "Required invoice and note compliance checks", complete: checksPassed }, ...progress.invoiceTests.map((test) => ({ label: test.invoiceProfile === "standard" ? test.reportedInsteadOfCleared ? "Standard invoice reported · clearance disabled" : "Standard test invoice cleared" : "Simplified test invoice reported", complete: test.complete }))].map((test) => <div className="ui-v2-zatca-check" key={test.label}><span>{test.complete ? <Check size={13} /> : "•"}</span><div><strong>{test.label}</strong><small>{test.complete ? "Passed" : "Pending"}</small></div></div>)}
      </div>
      <p className="ui-v2-body">Production needs a separate unit and OTP, its own compliance checks, and approval in Production Controls. Switching environments opens that workspace; it does not activate invoicing.</p>
      <PrototypeButton variant="secondary" onClick={onOpenProduction}>Review production setup</PrototypeButton>
    </section>
  </div>;
}
