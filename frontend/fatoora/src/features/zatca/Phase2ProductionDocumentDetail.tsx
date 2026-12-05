import { useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { ArrowLeft, BadgeCheck, CircleAlert, FileCheck2, FilePenLine, LockKeyhole, RefreshCw, Send, ServerCog, ShieldCheck } from "lucide-react";

import PrototypeButton from "../../workspace/components/PrototypeButton";
import PrototypeStatus from "../../workspace/components/PrototypeStatus";
import type { Phase2AccessContext } from "../../workspace/features/phase2/phase2Access";
import type { BusinessAccount } from "../documents/types";
import Phase2ProductionOutputs from "./Phase2ProductionOutputs";
import { saudiDateInput } from "./invoiceTime";
import { validatePhase2DocumentApi, usePhase2ProductionCorrections, usePhase2ProductionSubmission, usePhase2ReportingRecovery, type Phase2CorrectionKind, type Phase2IntegrationProfile, type Phase2ProductionDocumentDetail } from "./server";

type Props = {
  business: BusinessAccount;
  detail: Phase2ProductionDocumentDetail;
  profile?: Phase2IntegrationProfile;
  access: Phase2AccessContext;
  onBack: () => void;
  onEditDraft?: () => void;
  onOpenCorrectionDraft?: (documentId: string, definitionCode: string) => void;
};

function text(value: unknown, fallback = "—") {
  const normalized = String(value ?? "").trim();
  return normalized || fallback;
}

function money(value: unknown, currency: string) {
  const amount = Number(value ?? 0);
  return new Intl.NumberFormat(undefined, { style: "currency", currency: currency || "SAR", maximumFractionDigits: 2 }).format(Number.isFinite(amount) ? amount : 0);
}

function toneForStatus(value: unknown): "success" | "warning" | "danger" | "neutral" {
  const status = String(value ?? "").toLowerCase();
  if (status.includes("clear") || status.includes("report") || status.includes("accept") || status.includes("pass") || status.includes("ready")) return "success";
  if (status.includes("reject") || status.includes("fail") || status.includes("error")) return "danger";
  if (status.includes("warning") || status.includes("attention") || status.includes("pending") || status.includes("review")) return "warning";
  return "neutral";
}

function lifecycleLabel(detail: Phase2ProductionDocumentDetail) {
  return detail.document.zatca_business_lifecycle?.business_status
    || detail.record?.business_lifecycle?.business_status
    || detail.document.zatca_business_status
    || detail.record?.compliance_status
    || detail.document.zatca_status
    || "Draft";
}

function allowedActions(detail: Phase2ProductionDocumentDetail) {
  const document = detail.document;
  const lifecycle = document.zatca_business_lifecycle || detail.record?.business_lifecycle;
  const direct = document.zatca_allowed_actions || lifecycle?.allowed_actions || [];
  if (direct.length) return direct.map((item) => item.label || item.key).filter(Boolean);
  return (document.zatca_allowed_action_keys || lifecycle?.allowed_action_keys || []).filter(Boolean);
}

function validationIssues(detail: Phase2ProductionDocumentDetail): string[] {
  const source = detail.document.zatca_validation_errors ?? detail.record?.validation_errors;
  if (Array.isArray(source)) return source.map((item) => typeof item === "string" ? item : JSON.stringify(item)).filter(Boolean);
  if (!source || typeof source !== "object") return [];
  return Object.entries(source).flatMap(([key, value]) => {
    if (Array.isArray(value)) return value.map((item) => `${key}: ${String(item)}`);
    if (value && typeof value === "object") return [`${key}: ${JSON.stringify(value)}`];
    return [`${key}: ${String(value)}`];
  });
}

function readinessBlockers(detail: Phase2ProductionDocumentDetail): string[] {
  const summary = detail.record?.readiness_summary;
  const blockers = summary?.blocking_reasons;
  if (!Array.isArray(blockers)) return [];
  return blockers.map((item) => typeof item === "string" ? item : JSON.stringify(item)).filter(Boolean);
}

function apiErrorMessage(error: unknown, fallback: string) {
  if (!error || typeof error !== "object") return fallback;
  const response = (error as { response?: { data?: { detail?: unknown; message?: unknown } } }).response;
  const detail = String(response?.data?.detail ?? response?.data?.message ?? "").trim();
  if (detail) return detail;
  return error instanceof Error && error.message ? error.message : fallback;
}

function reviewCheckMessage(check: { label?: string; message?: string }) {
  const label = String(check.label || "Production readiness check").trim();
  const message = String(check.message || "").trim();
  return message ? `${label}: ${message}` : label;
}

export default function Phase2ProductionDocumentDetail({ business, detail, profile, access, onBack, onEditDraft, onOpenCorrectionDraft }: Props) {
  const { document, record } = detail;
  const lifecycle = lifecycleLabel(detail);
  const actions = allowedActions(detail);
  const validation = validationIssues(detail);
  const blockers = readinessBlockers(detail);
  const lane = document.phase2_lane === "b2c" || document.invoice_profile === "simplified" ? "B2C · Reporting" : "B2B · Clearance";
  const environment = document.zatca_environment || record?.profile_environment || profile?.environment || "—";
  const simulation = environment === "simulation" || environment === "sandbox";
  const testName = environment === "sandbox" ? "Integration Sandbox" : "FATOORA simulation";
  const invoiceProfile = document.invoice_profile || record?.invoice_profile || "—";
  const immutable = record?.is_immutable === true || document.zatca_action_policy?.can_change_business_payload === false;
  const technicalAllowed = access.zatcaPermissions.includes("zatca.technical.view");
  const isB2c = lane.startsWith("B2C");
  const isNote = document.definition_code === "credit_note" || document.definition_code === "debit_note";
  const noteKindLabel = document.definition_code === "credit_note" ? "Credit Note" : document.definition_code === "debit_note" ? "Debit Note" : "Note";
  const actionKeys = document.zatca_allowed_action_keys || document.zatca_business_lifecycle?.allowed_action_keys || record?.business_lifecycle?.allowed_action_keys || [];
  const adjustmentPermission = access.zatcaPermissions.includes("zatca.adjustment.create");
  const canCreateCreditNote = adjustmentPermission && actionKeys.includes("create_credit_note");
  const canCreateDebitNote = adjustmentPermission && actionKeys.includes("create_debit_note");
  const canCreateCorrectedInvoice = adjustmentPermission && actionKeys.includes("create_corrected_invoice");
  const corrections = usePhase2ProductionCorrections({ enabled: canCreateCreditNote || canCreateDebitNote || canCreateCorrectedInvoice, business, sourceDocumentId: document.id });
  const [correctionKind, setCorrectionKind] = useState<Phase2CorrectionKind | "">("");
  const [correctionReason, setCorrectionReason] = useState("");
  const [correctionNotes, setCorrectionNotes] = useState("");
  const [correctionDate, setCorrectionDate] = useState(saudiDateInput);
  const submissionLifecycleAllowed = simulation ? String(document.status || "").toLowerCase() === "draft" : isNote
    ? actionKeys.includes("submit_note_to_zatca")
    : isB2c ? actionKeys.includes("issue_invoice") : actionKeys.includes("submit_for_clearance");
  const submissionPermissionAllowed = access.zatcaPermissions.includes(isB2c ? "zatca.simplified.issue" : "zatca.standard.issue");
  const submissionButtonLabel = isNote
    ? isB2c ? `Issue & Report ${noteKindLabel} XML to ZATCA` : `Submit ${noteKindLabel} XML to ZATCA`
    : isB2c ? "Issue & Report XML to ZATCA" : "Submit XML to ZATCA";
  const validationPassed = String(record?.sdk_validation_status || "").toLowerCase() === "passed";
  const queryClient = useQueryClient();
  const validationJob = useMutation({
    mutationFn: () => validatePhase2DocumentApi(document.id, profile!.id),
    onSuccess: async () => { await queryClient.invalidateQueries({ queryKey: ["zatca", business.id, "phase2-production-document-detail", document.id] }); },
  });
  const canValidate = Boolean(profile?.id && String(document.status || "").toLowerCase() === "draft" && record?.is_immutable !== true && !["pending", "processing"].includes(String(record?.sdk_validation_status || "").toLowerCase()));
  const submission = usePhase2ProductionSubmission({
    enabled: Boolean(profile?.id) && submissionLifecycleAllowed && submissionPermissionAllowed && validationPassed,
    business,
    documentId: document.id,
    profileId: profile?.id,
    environment: simulation ? environment : "production",
  });
  const [confirmation, setConfirmation] = useState("");
  const review = submission.review.data;
  const blockedChecks = (review?.checks || []).filter((check) => check.blocking && String(check.status || "").toLowerCase() === "blocked");
  const confirmationMatches = !review?.confirmation_required || confirmation.trim() === String(review.required_confirmation || "").trim();
  const submissionQueued = Boolean(submission.submit.data?.data?.orchestration_run_id);
  const orchestration = submission.orchestration;
  const submissionBusy = submission.submit.isPending || (submissionQueued && !["succeeded", "transport_failed", "manual_review", "failed"].includes(String(orchestration?.state || "").toLowerCase()));
  const canTransmit = submission.enabled && (simulation || (review?.ready === true && review?.can_submit !== false && confirmationMatches)) && !submissionBusy && !submissionQueued;
  const hasReportingLifecycle = isB2c && immutable && Boolean(
    document.zatca_submission_reference
    || record?.last_submission_reference
    || ["phase2_submitted", "phase2_failed", "phase2_accepted", "phase2_rejected"].includes(String(record?.compliance_status || "").toLowerCase())
  );
  const reportingRecovery = usePhase2ReportingRecovery({ enabled: hasReportingLifecycle, business, documentId: document.id });
  const recovery = reportingRecovery.data?.data;
  const canReviewedRetry = access.zatcaPermissions.includes("zatca.submission.retry") && recovery?.can_manual_retry === true && !reportingRecovery.retry.isPending;
  const recoveryTone = recovery?.state === "reported" ? "success" : recovery?.reconciliation_required || recovery?.correction_required ? "danger" : (recovery?.state === "manual_retry_available" || recovery?.state === "retained_success_recovery") || recovery?.automatic_retry_managed ? "warning" : "neutral";
  const draftEditable = !immutable
    && !document.metadata?.zatca_snapshot_id
    && String(document.status || "").toLowerCase() === "draft"
    && ["vat_invoice", "credit_note", "debit_note"].includes(document.definition_code)
    && access.zatcaPermissions.includes("zatca.document.prepare")
    && typeof onEditDraft === "function";
  const correctionLabel = correctionKind === "credit_note" ? "Credit note" : correctionKind === "debit_note" ? "Debit note" : correctionKind === "corrected_invoice" ? "Corrected invoice" : "Correction";
  const correctionCanCreate = Boolean(correctionKind && correctionReason.trim() && !corrections.create.isPending);

  async function createCorrectionDraft() {
    if (!correctionKind || !correctionReason.trim()) return;
    try {
      const created = await corrections.create.mutateAsync({
        kind: correctionKind,
        reason: correctionReason,
        notes: correctionNotes,
        note_date: correctionKind === "corrected_invoice" ? null : correctionDate || null,
      });
      setCorrectionKind("");
      setCorrectionReason("");
      setCorrectionNotes("");
      onOpenCorrectionDraft?.(created.id, created.definition_code);
    } catch {
      // Mutation state renders the sanitized API error below.
    }
  }

  return (
    <>
      <div className="ui-v2-page-header ui-v2-phase2-page-header">
        <div className="ui-v2-page-header__copy">
          <button type="button" className="ui-v2-phase2-back-link" onClick={onBack}><ArrowLeft size={14} /> E-Invoicing</button>
          <span className="ui-v2-eyebrow">ZATCA Phase 2 · Server-authoritative lifecycle</span>
          <div className="ui-v2-phase2-lifecycle-title">
            <h1 className="ui-v2-title-lg">{document.document_number || document.title || document.id}</h1>
            <PrototypeStatus tone={toneForStatus(lifecycle)}>{lifecycle}</PrototypeStatus>
          </div>
          <p className="ui-v2-body">{document.buyer_party_name || "Customer not recorded"} · {document.definition_name || "VAT Invoice"} · {document.issue_date || "No issue date"}</p>
        </div>
        <div className="ui-v2-page-header__actions">
          <PrototypeStatus tone={submissionBusy ? "warning" : "neutral"}><ShieldCheck size={13} /> {submissionBusy ? "Submission in progress" : simulation ? "Test lifecycle" : "Controlled production lifecycle"}</PrototypeStatus>
        </div>
      </div>

      <div className="ui-v2-page-stack ui-v2-phase2-lifecycle">
        <section className="ui-v2-phase2-lifecycle-summary" aria-label="Phase 2 document summary">
          <div><span>Document total</span><strong>{money(document.total_amount, document.currency || "SAR")}</strong><small>{money(document.tax_amount, document.currency || "SAR")} VAT</small></div>
          <div><span>Compliance lane</span><strong>{lane}</strong><small>{text(invoiceProfile)} profile</small></div>
          <div><span>Environment</span><strong>{text(environment)}</strong><small>{profile?.display_name || document.document_mode_display || document.document_mode || "Server profile"}</small></div>
          <div><span>Record state</span><strong>{immutable ? "Immutable" : document.status || "Controlled draft"}</strong><small>{record?.locked_at ? `Locked ${new Date(record.locked_at).toLocaleString()}` : "Server controlled"}</small></div>
        </section>

        <section className="ui-v2-section ui-v2-phase2-lifecycle-panel">
          <div className="ui-v2-section__header">
            <div className="ui-v2-section__copy"><h2 className="ui-v2-title-sm"><ServerCog size={16} /> ZATCA lifecycle state</h2><p className="ui-v2-body">These values are read directly from the current Rust/Django Phase 2 records. No prototype state is used.</p></div>
            <PrototypeStatus tone={toneForStatus(lifecycle)}>{lifecycle}</PrototypeStatus>
          </div>
          <div className="ui-v2-phase2-technical-evidence__grid">
            <span><small>Validation</small><strong>{text(record?.sdk_validation_status || (document.zatca_last_validated_at ? "Validated" : "Not validated"))}</strong><em>{record?.sdk_validated_at || document.zatca_last_validated_at || "No validation timestamp"}</em></span>
            <span><small>Clearance</small><strong>{text(document.zatca_clearance_status, "Not applicable / pending")}</strong><em>B2B standard documents</em></span>
            <span><small>Reporting</small><strong>{text(document.zatca_reporting_status, "Not applicable / pending")}</strong><em>B2C simplified documents</em></span>
            <span><small>Last submission</small><strong>{text(document.zatca_submission_reference || record?.last_submission_reference, "No submission reference")}</strong><em>{document.zatca_last_submission_at || "No submission timestamp"}</em></span>
          </div>
        </section>

        <section className="ui-v2-section ui-v2-phase2-lifecycle-panel" data-zatca-production-submission="server-authoritative">
          <div className="ui-v2-section__header">
            <div className="ui-v2-section__copy"><h2 className="ui-v2-title-sm"><Send size={16} /> {simulation ? testName : "Production ZATCA"} transmission</h2><p className="ui-v2-body">Submission is available only after local SDK validation of this exact frozen snapshot{simulation ? "." : " and a fresh server pre-submit review."} The Rust orchestration independently revalidates, signs with the bound EGS chain, and selects clearance or reporting from the invoice profile.</p></div>
            <PrototypeStatus tone={orchestration?.state === "succeeded" ? "success" : submissionBusy ? "warning" : review?.ready ? "success" : "neutral"}>{orchestration?.state ? text(orchestration.state) : review?.ready ? "Ready" : "Protected"}</PrototypeStatus>
          </div>
          <div className="ui-v2-phase2-technical-evidence__grid">
            <span><small>Transmission</small><strong>{isB2c ? "B2C reporting" : "B2B clearance"}</strong><em>Derived from the frozen server invoice profile</em></span>
            <span><small>Local SDK validation</small><strong>{validationPassed ? "Passed" : text(record?.sdk_validation_status, "Required")}</strong><em>{validationPassed ? "Current Phase 2 record is SDK-valid" : "Validate XML & signing before transmission"}</em></span>
            <span><small>{simulation ? "Test submission gate" : "Pre-submit review"}</small><strong>{simulation ? validationPassed ? "SDK passed" : "SDK pending" : submission.review.isLoading ? "Checking" : review?.ready ? "Passed" : review ? "Blocked" : "Not available"}</strong><em>{simulation ? "Rust verifies the exact frozen snapshot again before queueing" : review?.summary || (submission.enabled ? "Server review is loading." : "Submission prerequisites are not complete.")}</em></span>
            <span><small>Orchestration</small><strong>{text(orchestration?.state, submissionQueued ? "Queued" : "Not started")}</strong><em>{orchestration?.transport_status ? `Transport: ${orchestration.transport_status}` : orchestration?.invoice_counter_value ? `ICV ${orchestration.invoice_counter_value}` : "No legal chain reservation has been started from this page"}</em></span>
          </div>
          {!simulation && submission.review.error ? <div className="ui-v2-phase2-inline-empty"><CircleAlert size={16} /><strong>Production review unavailable</strong><span>{apiErrorMessage(submission.review.error, "The production pre-submit review could not be loaded.")}</span></div> : null}
          {blockedChecks.length ? <div className="ui-v2-phase2-evidence-list">{blockedChecks.map((check, index) => <div key={`${check.key || index}`}><span className="ui-v2-phase2-evidence-list__icon"><CircleAlert size={16} /></span><div><strong>{reviewCheckMessage(check)}</strong></div></div>)}</div> : null}
          {review?.confirmation_required ? <label className="ui-v2-field"><span className="ui-v2-field__label">Production confirmation</span><input className="ui-v2-input" value={confirmation} onChange={(event) => setConfirmation(event.target.value)} placeholder={review.required_confirmation || "Required confirmation phrase"} autoComplete="off" /><small>Type the exact server-required phrase. It is sent only with this submission request.</small></label> : null}
          {submission.submit.error ? <div className="ui-v2-phase2-inline-empty"><CircleAlert size={16} /><strong>Submission was not queued</strong><span>{apiErrorMessage(submission.submit.error, "The ZATCA submission request was rejected before queueing.")}</span></div> : null}
          {validationJob.error ? <div className="ui-v2-phase2-inline-empty"><CircleAlert size={16} /><strong>SDK validation was not queued</strong><span>{apiErrorMessage(validationJob.error, "The frozen document could not enter SDK validation.")}</span></div> : null}
          {orchestration && ["transport_failed", "manual_review", "failed"].includes(String(orchestration.state || "").toLowerCase()) ? <div className="ui-v2-phase2-inline-empty"><CircleAlert size={16} /><strong>{text(orchestration.state, "Submission needs attention")}</strong><span>{text(orchestration.last_error_message || orchestration.last_error_code, "Open Submission Operations for the retained server outcome. Retry remains protected for a later upgrade.")}</span></div> : null}
          <div className="ui-v2-phase2-lifecycle-footer">
            {!validationPassed ? <PrototypeButton size="sm" variant="secondary" disabled={!canValidate || validationJob.isPending} onClick={() => { void validationJob.mutateAsync().catch(() => undefined); }}><FileCheck2 size={14} /> {validationJob.isPending ? "Queueing SDK check…" : "Validate XML & signing"}</PrototypeButton> : null}
            {!simulation ? <PrototypeButton size="sm" variant="quiet" disabled={!submission.enabled || submission.review.isFetching || submissionBusy} onClick={() => { void submission.review.refetch(); }}>Refresh production review</PrototypeButton> : null}
            <PrototypeButton size="sm" disabled={!canTransmit} title={!validationPassed ? "Validate XML & signing first." : !submissionLifecycleAllowed ? "The current server lifecycle does not allow submission." : !submissionPermissionAllowed ? "Your server policy does not allow this invoice action." : !simulation && review && !review.ready ? "Production pre-submit review is blocked." : !confirmationMatches ? "Enter the exact production confirmation phrase." : submissionQueued ? "This submission has already been queued from this page." : undefined} onClick={() => { void submission.submit.mutateAsync(simulation ? "" : confirmation).catch(() => undefined); }}><Send size={14} /> {submissionBusy ? "Submitting…" : submissionButtonLabel}</PrototypeButton>
          </div>
          <p className="ui-v2-phase2-submit-security"><ShieldCheck size={13} /> Rust derives B2B clearance or B2C reporting from the snapshot-bound invoice profile and rechecks SDK evidence for this exact snapshot, profile binding, idempotency, and legal EGS chain state.{simulation ? ` This test uses the ${testName} API path and its test credential.` : " Production permission and cutover approval are also required."}</p>
        </section>

        {hasReportingLifecycle ? (
          <section className="ui-v2-section ui-v2-phase2-lifecycle-panel" data-zatca-reporting-recovery="rust-authoritative">
            <div className="ui-v2-section__header">
              <div className="ui-v2-section__copy"><h2 className="ui-v2-title-sm"><RefreshCw size={16} /> B2C reporting recovery</h2><p className="ui-v2-body">Rust owns retries for the already-issued immutable XML. Automatic retry is preferred; a reviewed manual retry is exposed only after automatic attempts are exhausted on a failure explicitly classified safe to retry. Ambiguous outcomes are never retransmitted.</p></div>
              <PrototypeStatus tone={recoveryTone}>{recovery?.state ? recovery.state.replaceAll("_", " ") : reportingRecovery.isLoading ? "Checking recovery" : "Server recovery state"}</PrototypeStatus>
            </div>
            {recovery ? (
              <>
                <div className="ui-v2-phase2-technical-evidence__grid">
                  <span><small>Recovery state</small><strong>{text(recovery.state).replaceAll("_", " ")}</strong><em>{recovery.message || "Authoritative Rust transport state"}</em></span>
                  <span><small>Transport job</small><strong>{text(recovery.engine_state)}</strong><em>{recovery.engine_attempt_count ?? 0} / {recovery.engine_max_attempts ?? 0} automatic attempts</em></span>
                  <span><small>Next retry</small><strong>{recovery.next_attempt_at ? new Date(recovery.next_attempt_at).toLocaleString() : "Not scheduled"}</strong><em>{recovery.automatic_retry_managed ? "Durable engine job owns the retry" : "No automatic retransmission pending"}</em></span>
                  <span><small>Reviewed retries</small><strong>{recovery.manual_retry_count ?? 0} / {recovery.manual_retry_limit ?? 0}</strong><em>Only after safe automatic exhaustion</em></span>
                </div>
                {recovery.reconciliation_required ? <div className="ui-v2-phase2-inline-empty"><CircleAlert size={16} /><strong>Reconciliation required — retransmission blocked</strong><span>The prior request may have reached ZATCA even though no durable response was recorded. Verify the remote outcome using retained evidence/authorized diagnostics before any further action. This UI will not guess or repost.</span></div> : null}
                {recovery.correction_required ? <div className="ui-v2-phase2-inline-empty"><CircleAlert size={16} /><strong>Correction required</strong><span>ZATCA rejected this reporting payload. Use the correction lifecycle to create a new linked document; retrying the same XML is blocked.</span></div> : null}
                {recovery.automatic_retry_managed ? <div className="ui-v2-phase2-inline-empty"><RefreshCw size={16} /><strong>Automatic retry is active</strong><span>The existing Rust engine job will retry using the same signed XML and legal identity. No duplicate manual action is available while that job is pending or running.</span></div> : null}
                {recovery.retained_success_recovery ? <div className="ui-v2-phase2-inline-empty"><ShieldCheck size={16} /><strong>Stored ZATCA success can be recovered</strong><span>A successful remote exchange is already retained. Rust will finalize that stored response before any network send, so this recovery path does not retransmit the invoice.</span></div> : null}
                {(recovery.state === "manual_retry_available" || recovery.state === "retained_success_recovery") ? <div className="ui-v2-phase2-lifecycle-footer"><span><LockKeyhole size={13} /> Same immutable XML · same ICV/hash · {recovery.retained_success_recovery ? "stored success recovery" : "one reviewed transport attempt"}.</span><PrototypeButton size="sm" disabled={!canReviewedRetry} onClick={() => { void reportingRecovery.retry.mutateAsync().catch(() => undefined); }}><RefreshCw size={14} /> {reportingRecovery.retry.isPending ? "Queueing…" : recovery.retained_success_recovery ? "Recover retained success" : "Retry reporting once"}</PrototypeButton></div> : null}
                {reportingRecovery.retry.error ? <div className="ui-v2-phase2-inline-empty"><CircleAlert size={16} /><strong>Reporting retry was not queued</strong><span>{apiErrorMessage(reportingRecovery.retry.error, "The Rust recovery state rejected this retry request.")}</span></div> : null}
              </>
            ) : reportingRecovery.error ? <div className="ui-v2-phase2-inline-empty"><CircleAlert size={16} /><strong>Recovery state unavailable</strong><span>{apiErrorMessage(reportingRecovery.error, "The server could not load reporting recovery state.")}</span></div> : <div className="ui-v2-phase2-inline-empty"><RefreshCw size={16} /> Checking the authoritative reporting transport state…</div>}
          </section>
        ) : null}

        {(canCreateCreditNote || canCreateDebitNote || canCreateCorrectedInvoice) ? (
          <section className="ui-v2-section ui-v2-phase2-lifecycle-panel" data-zatca-production-corrections="authoritative">
            <div className="ui-v2-section__header">
              <div className="ui-v2-section__copy"><h2 className="ui-v2-title-sm"><FilePenLine size={16} /> Correction lifecycle</h2><p className="ui-v2-body">The retained source document is immutable. These actions ask Rust to create a new linked Phase 2 draft with the original invoice, ZATCA record, profile and ICV references preserved server-side.</p></div>
              <PrototypeStatus tone="neutral">New document only</PrototypeStatus>
            </div>
            <div className="ui-v2-phase2-lifecycle-footer" style={{ justifyContent: "flex-start", flexWrap: "wrap" }}>
              {canCreateCreditNote ? <PrototypeButton size="sm" variant={correctionKind === "credit_note" ? "primary" : "secondary"} onClick={() => setCorrectionKind("credit_note")}>Create credit note</PrototypeButton> : null}
              {canCreateDebitNote ? <PrototypeButton size="sm" variant={correctionKind === "debit_note" ? "primary" : "secondary"} onClick={() => setCorrectionKind("debit_note")}>Create debit note</PrototypeButton> : null}
              {canCreateCorrectedInvoice ? <PrototypeButton size="sm" variant={correctionKind === "corrected_invoice" ? "primary" : "secondary"} onClick={() => setCorrectionKind("corrected_invoice")}>Create corrected invoice</PrototypeButton> : null}
            </div>
            {correctionKind ? (
              <div className="ui-v2-page-stack">
                {correctionKind === "corrected_invoice" && isB2c ? <p className="ui-v2-body">For a rejected simplified invoice, this creates a technical replacement for reporting. It keeps the original transaction date and reporting deadline. Review whether the customer needs an updated copy; avoid treating this as another sale.</p> : null}
                <div className="ui-v2-phase2-technical-evidence__grid">
                  <span><small>Source document</small><strong>{document.document_number || document.id}</strong><em>Retained and never edited by this action</em></span>
                  <span><small>New document</small><strong>{correctionLabel}</strong><em>Receives a fresh UUID/hash/ICV only through its own Phase 2 submission</em></span>
                </div>
                <div className="ui-v2-form-grid">
                  <label className="ui-v2-field ui-v2-col-6"><span className="ui-v2-field__label">Business reason *</span><input className="ui-v2-input" value={correctionReason} onChange={(event) => setCorrectionReason(event.target.value)} placeholder={correctionKind === "corrected_invoice" ? "What was corrected after ZATCA rejection?" : "Why is this invoice being adjusted?"} /></label>
                  {correctionKind !== "corrected_invoice" ? <label className="ui-v2-field ui-v2-col-3"><span className="ui-v2-field__label">Note date</span><input className="ui-v2-input" type="date" value={correctionDate} onChange={(event) => setCorrectionDate(event.target.value)} /></label> : null}
                  <label className="ui-v2-field ui-v2-col-12"><span className="ui-v2-field__label">Internal notes</span><textarea className="ui-v2-input" rows={3} value={correctionNotes} onChange={(event) => setCorrectionNotes(event.target.value)} placeholder="Optional context retained with the new draft." /></label>
                </div>
                {corrections.create.error ? <div className="ui-v2-phase2-inline-empty"><CircleAlert size={16} /><strong>{correctionLabel} was not created</strong><span>{apiErrorMessage(corrections.create.error, "The server rejected this correction action.")}</span></div> : null}
                <div className="ui-v2-phase2-lifecycle-footer">
                  <span><LockKeyhole size={13} /> Source evidence remains immutable and auditable.</span>
                  <div style={{ display: "flex", gap: 8 }}>
                    <PrototypeButton size="sm" variant="quiet" disabled={corrections.create.isPending} onClick={() => setCorrectionKind("")}>Cancel</PrototypeButton>
                    <PrototypeButton size="sm" disabled={!correctionCanCreate} onClick={() => { void createCorrectionDraft(); }}>{corrections.create.isPending ? "Creating…" : `Create ${correctionLabel.toLowerCase()} draft`}</PrototypeButton>
                  </div>
                </div>
              </div>
            ) : null}
          </section>
        ) : null}

        <section className="ui-v2-section ui-v2-phase2-lifecycle-panel">
          <div className="ui-v2-section__header">
            <div className="ui-v2-section__copy"><h2 className="ui-v2-title-sm"><FileCheck2 size={16} /> Server-permitted next actions</h2><p className="ui-v2-body">The backend lifecycle already determines which actions are legal. Upgrade 11 adds the Rust-governed B2C recovery gate above: automatic retry, reviewed retry after safe exhaustion, or reconciliation block. accepted PDF/XML output, evidence access, and preview-before-send customer delivery remain server-gated; setup and cutover mutations remain protected.</p></div>
            <PrototypeStatus tone="neutral">Server governed</PrototypeStatus>
          </div>
          {actions.length ? (
            <div className="ui-v2-phase2-evidence-list">
              {actions.map((action) => {
                const submissionAction = action === "Submit for clearance" || action === "Issue invoice" || action === "Submit note to ZATCA";
                const correctionAction = ["Create credit note", "Create debit note", "Create corrected invoice"].includes(action);
                const outputAction = ["Download PDF", "Download XML", "Send to customer"].includes(action);
                return <div key={action}><span className="ui-v2-phase2-evidence-list__icon"><BadgeCheck size={16} /></span><div><strong>{action}</strong><small>{submissionAction ? "Activated through the controlled production transmission gate above." : correctionAction ? "Activated through the immutable-source correction gate above." : outputAction ? "Activated through the accepted-output and customer-delivery gate below." : action === "Retry reporting" ? "Activated only through the Rust-governed reporting recovery gate above; ambiguous outcomes remain blocked." : "Allowed by the server lifecycle but still protected until its dedicated migration stage."}</small></div></div>;
              })}
            </div>
          ) : <div className="ui-v2-phase2-inline-empty">No lifecycle mutation is currently allowed by the server.</div>}
        </section>

        <Phase2ProductionOutputs business={business} detail={detail} access={access} />

        {validation.length || blockers.length ? (
          <section className="ui-v2-section ui-v2-phase2-lifecycle-panel">
            <div className="ui-v2-section__header">
              <div className="ui-v2-section__copy"><h2 className="ui-v2-title-sm"><CircleAlert size={16} /> Items requiring attention</h2><p className="ui-v2-body">Business-readable validation and readiness blockers returned by the server.</p></div>
              <PrototypeStatus tone="warning">{validation.length + blockers.length} item{validation.length + blockers.length === 1 ? "" : "s"}</PrototypeStatus>
            </div>
            <div className="ui-v2-phase2-evidence-list">
              {[...validation, ...blockers].map((item, index) => <div key={`${index}-${item}`}><span className="ui-v2-phase2-evidence-list__icon"><CircleAlert size={16} /></span><div><strong>{item}</strong></div></div>)}
            </div>
          </section>
        ) : null}

        {technicalAllowed ? (
          <section className="ui-v2-phase2-technical-evidence" aria-label="Authorized technical diagnostics">
            <div className="ui-v2-phase2-technical-evidence__head">
              <div><span><ShieldCheck size={15} /></span><div><strong>Authorized technical diagnostics</strong><small>Visible because the backend granted technical diagnostic access. Secret material and raw credentials are never rendered.</small></div></div>
              <PrototypeStatus tone="neutral">{access.zatcaRoleLabel}</PrototypeStatus>
            </div>
            <div className="ui-v2-phase2-technical-evidence__grid">
              <span><small>Document UUID</small><strong className="ui-v2-phase2-code-value">{document.id}</strong><em>Business-scoped document identity</em></span>
              <span><small>ZATCA record</small><strong className="ui-v2-phase2-code-value">{record?.id || "Not created"}</strong><em>Read-only Django control record</em></span>
              <span><small>Invoice counter</small><strong>{record?.invoice_counter_value ?? "—"}</strong><em>EGS sequence evidence</em></span>
              <span><small>SDK message</small><strong>{text(record?.sdk_validation_message || record?.last_compliance_message)}</strong><em>Sanitized server message</em></span>
            </div>
          </section>
        ) : null}

        <div className="ui-v2-phase2-lifecycle-footer">
          <PrototypeButton size="sm" variant="secondary" onClick={onBack}><ArrowLeft size={14} /> Back to E-Invoicing</PrototypeButton>
          {draftEditable ? <PrototypeButton size="sm" onClick={onEditDraft}><FilePenLine size={14} /> Edit server draft</PrototypeButton> : null}
        </div>
      </div>
    </>
  );
}
