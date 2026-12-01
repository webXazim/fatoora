import { useMemo, useState } from "react";
import { Archive, CheckCircle2, FileArchive, FileCode2, FileDown, Mail, RefreshCcw, Send, ShieldCheck } from "lucide-react";

import PrototypeButton from "../../workspace/components/PrototypeButton";
import PrototypeStatus from "../../workspace/components/PrototypeStatus";
import type { Phase2AccessContext } from "../../workspace/features/phase2/phase2Access";
import type { BusinessAccount } from "../documents/types";
import { usePhase2ProductionOutputs, type Phase2Download, type Phase2ProductionDocumentDetail } from "./server";

type Props = {
  business: BusinessAccount;
  detail: Phase2ProductionDocumentDetail;
  access: Phase2AccessContext;
};

function apiErrorMessage(error: unknown, fallback: string) {
  if (!error || typeof error !== "object") return fallback;
  const response = (error as { response?: { data?: { detail?: unknown; message?: unknown } } }).response;
  const detail = String(response?.data?.detail ?? response?.data?.message ?? "").trim();
  if (detail) return detail;
  return error instanceof Error && error.message ? error.message : fallback;
}

function saveDownload(download: Phase2Download) {
  const url = URL.createObjectURL(download.blob);
  const anchor = document.createElement("a");
  anchor.href = url;
  anchor.download = download.filename;
  anchor.rel = "noopener";
  document.body.appendChild(anchor);
  anchor.click();
  anchor.remove();
  window.setTimeout(() => URL.revokeObjectURL(url), 2_000);
}

function when(value: unknown) {
  const raw = String(value || "").trim();
  if (!raw) return "—";
  const date = new Date(raw);
  return Number.isNaN(date.getTime()) ? raw : date.toLocaleString();
}

function sizeLabel(value: unknown) {
  const bytes = Number(value || 0);
  if (!Number.isFinite(bytes) || bytes <= 0) return "—";
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / 1024 / 1024).toFixed(1)} MB`;
}

export default function Phase2ProductionOutputs({ business, detail, access }: Props) {
  const { document, record } = detail;
  const lifecycle = document.zatca_business_lifecycle || record?.business_lifecycle;
  const actionKeys = document.zatca_allowed_action_keys || lifecycle?.allowed_action_keys || [];
  const finalPdfAllowed = document.zatca_final_pdf_allowed ?? lifecycle?.final_pdf_allowed ?? false;
  const officialXmlAllowed = document.zatca_official_xml_allowed ?? lifecycle?.official_xml_allowed ?? false;
  const serverSendAllowed = document.zatca_delivery_summary?.send_allowed ?? lifecycle?.send_allowed ?? false;
  const canUseInvoiceActions = !access.zatcaReadOnly;
  const canViewEvidence = access.zatcaPermissions.includes("zatca.evidence.view");
  const canDownloadEvidence = access.zatcaPermissions.includes("zatca.evidence.export");
  const canManageDelivery = access.zatcaPermissions.includes("zatca.delivery.manage");
  const pdfActionAllowed = finalPdfAllowed && actionKeys.includes("download_pdf");
  const xmlActionAllowed = officialXmlAllowed && actionKeys.includes("download_xml");
  const sendActionAllowed = serverSendAllowed && actionKeys.includes("send_to_customer") && canManageDelivery;
  const outputReleased = Boolean(lifecycle?.customer_copy_allowed || finalPdfAllowed || officialXmlAllowed);
  const outputs = usePhase2ProductionOutputs({
    enabled: access.canUseZatca && outputReleased,
    business,
    document,
    record,
    canViewEvidence,
    canDownloadEvidence,
    canManageDelivery,
  });

  const currentPdfArtifactId = document.current_artifact?.kind === "pdf" ? document.current_artifact.id : "";
  const generatedPdfArtifactId = outputs.generatePdf.data?.artifactId || "";
  const pdfArtifactId = generatedPdfArtifactId || currentPdfArtifactId;
  const [recipientEmail, setRecipientEmail] = useState("");
  const [recipientName, setRecipientName] = useState("");
  const [message, setMessage] = useState("");
  const [includeXml, setIncludeXml] = useState(true);
  const xmlRequired = (document.invoice_profile || record?.invoice_profile) === "standard";
  const preview = outputs.previewDelivery.data;
  const history = outputs.deliveryHistory.data?.events || [];
  const evidenceFiles = outputs.evidence.data?.files || [];
  const evidenceSecurity = outputs.evidence.data?.security || {};
  const pdfLabel = String(record?.evidence_security?.customer_pdf_label || evidenceSecurity.customer_pdf_label || "Customer PDF");
  const pdfa3Allowed = Boolean(record?.evidence_security?.pdfa3_claim_allowed || evidenceSecurity.pdfa3_claim_allowed);
  const immutable = Boolean(record?.is_immutable || record?.evidence_security?.is_immutable || evidenceSecurity.is_immutable);
  const deliveryPayload = useMemo(() => ({ recipient_email: recipientEmail, recipient_name: recipientName, message, include_xml: (xmlRequired || includeXml) && xmlActionAllowed }), [xmlRequired, includeXml, message, recipientEmail, recipientName, xmlActionAllowed]);

  async function generatePdf() {
    try { await outputs.generatePdf.mutateAsync(); } catch { /* state rendered below */ }
  }
  async function downloadPdf() {
    if (!pdfArtifactId) return;
    try { saveDownload(await outputs.downloadPdf.mutateAsync(pdfArtifactId)); } catch { /* state rendered below */ }
  }
  async function downloadXml() {
    try { saveDownload(await outputs.downloadXml.mutateAsync()); } catch { /* state rendered below */ }
  }
  async function downloadEvidencePack() {
    try { saveDownload(await outputs.downloadEvidence.mutateAsync()); } catch { /* state rendered below */ }
  }
  async function previewDelivery() {
    try { await outputs.previewDelivery.mutateAsync(deliveryPayload); } catch { /* state rendered below */ }
  }
  async function sendDelivery() {
    if (!preview) return;
    try { await outputs.sendDelivery.mutateAsync(deliveryPayload); } catch { /* state rendered below */ }
  }

  return (
    <section className="ui-v2-section ui-v2-phase2-lifecycle-panel" data-zatca-production-outputs="server-authoritative">
      <div className="ui-v2-section__header">
        <div className="ui-v2-section__copy">
          <h2 className="ui-v2-title-sm"><ShieldCheck size={16} /> Accepted outputs & evidence</h2>
          <p className="ui-v2-body">Official customer artifacts are released only through backend lifecycle gates. Accepted XML, evidence hashes, immutable snapshots and submission history are never regenerated or modified by this screen.</p>
        </div>
        <PrototypeStatus tone={immutable ? "success" : "neutral"}>{immutable ? "Immutable evidence" : "Server governed"}</PrototypeStatus>
      </div>

      <div className="ui-v2-phase2-technical-evidence__grid">
        <span><small>Customer PDF</small><strong>{pdfActionAllowed ? (pdfArtifactId ? "Ready" : "Generation allowed") : "Locked"}</strong><em>{pdfActionAllowed ? pdfa3Allowed ? `${pdfLabel} · PDF/A-3 validation recorded` : pdfLabel : "Backend acceptance gate has not released the customer PDF"}</em></span>
        <span><small>Official XML</small><strong>{xmlActionAllowed ? "Ready" : "Locked"}</strong><em>{xmlActionAllowed ? "Downloaded directly from immutable ZATCA evidence" : "Official XML is not customer-releasable in this lifecycle state"}</em></span>
        <span><small>Evidence manifest</small><strong>{canViewEvidence ? outputs.evidence.isLoading ? "Loading…" : outputs.evidence.data ? `${evidenceFiles.length} retained file${evidenceFiles.length === 1 ? "" : "s"}` : "Unavailable" : "Restricted"}</strong><em>{canViewEvidence ? "Django evidence policy is enforced again server-side" : "Backend policy did not grant evidence access"}</em></span>
        <span><small>Customer delivery</small><strong>{sendActionAllowed ? "Available" : "Locked"}</strong><em>{sendActionAllowed ? document.zatca_delivery_summary?.latest_delivery_label || "Secure delivery can be previewed before sending" : "Delivery waits for customer-copy lifecycle approval"}</em></span>
      </div>

      <div className="ui-v2-phase2-lifecycle-footer" style={{ justifyContent: "flex-start", flexWrap: "wrap" }}>
        {pdfActionAllowed ? pdfArtifactId ? (
          <PrototypeButton size="sm" variant="secondary" disabled={outputs.downloadPdf.isPending} onClick={() => { void downloadPdf(); }}><FileDown size={14} /> {outputs.downloadPdf.isPending ? "Downloading…" : "Download customer PDF"}</PrototypeButton>
        ) : (
          <PrototypeButton size="sm" variant="secondary" disabled={!canUseInvoiceActions || outputs.generatePdf.isPending} onClick={() => { void generatePdf(); }}><RefreshCcw size={14} /> {outputs.generatePdf.isPending ? "Preparing PDF…" : "Prepare customer PDF"}</PrototypeButton>
        ) : null}
        {xmlActionAllowed ? <PrototypeButton size="sm" variant="secondary" disabled={outputs.downloadXml.isPending} onClick={() => { void downloadXml(); }}><FileCode2 size={14} /> {outputs.downloadXml.isPending ? "Downloading…" : "Download official XML"}</PrototypeButton> : null}
        {canDownloadEvidence && outputs.evidence.data ? <PrototypeButton size="sm" variant="secondary" disabled={outputs.downloadEvidence.isPending} onClick={() => { void downloadEvidencePack(); }}><FileArchive size={14} /> {outputs.downloadEvidence.isPending ? "Preparing evidence…" : "Download evidence pack"}</PrototypeButton> : null}
      </div>

      {outputs.generatePdf.error || outputs.downloadPdf.error || outputs.downloadXml.error || outputs.downloadEvidence.error || outputs.evidence.error ? (
        <div className="ui-v2-phase2-inline-empty"><strong>Output request was not completed</strong><span>{apiErrorMessage(outputs.generatePdf.error || outputs.downloadPdf.error || outputs.downloadXml.error || outputs.downloadEvidence.error || outputs.evidence.error, "The server rejected or could not complete this output request.")}</span></div>
      ) : null}

      {canViewEvidence && outputs.evidence.data ? (
        <div className="ui-v2-page-stack">
          <div className="ui-v2-section__header">
            <div className="ui-v2-section__copy"><h3 className="ui-v2-title-sm"><Archive size={15} /> Retained evidence manifest</h3><p className="ui-v2-body">Business-safe manifest only. The downloadable pack remains subject to the separate evidence-export permission.</p></div>
            <PrototypeStatus tone="neutral">Generated {when(outputs.evidence.data.generated_at)}</PrototypeStatus>
          </div>
          <div className="ui-v2-phase2-evidence-list">
            {evidenceFiles.slice(0, 8).map((file) => <div key={file.name}><span className="ui-v2-phase2-evidence-list__icon"><CheckCircle2 size={16} /></span><div><strong>{file.name}</strong><small>{file.content_type || "Evidence file"} · {sizeLabel(file.size_bytes)}{file.sha256 ? ` · SHA-256 ${file.sha256.slice(0, 12)}…` : ""}</small></div></div>)}
            {!evidenceFiles.length ? <div><span className="ui-v2-phase2-evidence-list__icon"><Archive size={16} /></span><div><strong>No retained evidence files were returned yet.</strong></div></div> : null}
          </div>
        </div>
      ) : null}

      {sendActionAllowed ? (
        <div className="ui-v2-page-stack" data-zatca-production-delivery="preview-before-send">
          <div className="ui-v2-section__header">
            <div className="ui-v2-section__copy"><h3 className="ui-v2-title-sm"><Mail size={15} /> Secure customer delivery</h3><p className="ui-v2-body">Preview first. Leaving the email blank instructs the Rust delivery service to use the saved buyer email. Secure customer links expire according to the server delivery policy.</p></div>
            <PrototypeStatus tone="neutral">{document.zatca_delivery_summary?.default_customer_email || "Saved buyer email"}</PrototypeStatus>
          </div>
          <div className="ui-v2-form-grid">
            <label className="ui-v2-field ui-v2-col-4"><span className="ui-v2-field__label">Recipient email</span><input className="ui-v2-input" type="email" value={recipientEmail} onChange={(event) => setRecipientEmail(event.target.value)} placeholder="Use saved buyer email" /></label>
            <label className="ui-v2-field ui-v2-col-4"><span className="ui-v2-field__label">Recipient name</span><input className="ui-v2-input" value={recipientName} onChange={(event) => setRecipientName(event.target.value)} placeholder="Optional" /></label>
            <label className="ui-v2-phase2-control-check ui-v2-col-4"><input type="checkbox" checked={(xmlRequired || includeXml) && xmlActionAllowed} disabled={xmlRequired || !xmlActionAllowed} onChange={(event) => setIncludeXml(event.target.checked)} /><span><strong>Include official XML link</strong><small>{xmlRequired ? "Required for standard invoices and notes. The PDF is a viewing copy." : xmlActionAllowed ? "Adds the official XML secure link." : "Official XML is not available for this lifecycle state."}</small></span></label>
            <label className="ui-v2-field ui-v2-col-12"><span className="ui-v2-field__label">Message</span><textarea className="ui-v2-input" rows={3} value={message} onChange={(event) => setMessage(event.target.value)} placeholder="Optional message shown in the secure customer email." /></label>
          </div>
          <div className="ui-v2-phase2-lifecycle-footer" style={{ justifyContent: "flex-start" }}>
            <PrototypeButton size="sm" variant="secondary" disabled={outputs.previewDelivery.isPending || outputs.sendDelivery.isPending} onClick={() => { void previewDelivery(); }}><Mail size={14} /> {outputs.previewDelivery.isPending ? "Building preview…" : "Preview delivery"}</PrototypeButton>
            <PrototypeButton size="sm" disabled={!preview || outputs.sendDelivery.isPending} onClick={() => { void sendDelivery(); }}><Send size={14} /> {outputs.sendDelivery.isPending ? "Queueing…" : "Send secure customer email"}</PrototypeButton>
          </div>
          {preview ? <div className="ui-v2-phase2-inline-empty"><strong>{preview.preview?.subject || preview.status_label || "Delivery preview ready"}</strong><span>{preview.message || "No email has been sent yet."} {preview.links?.expires_in_label ? `Secure links expire in ${preview.links.expires_in_label}.` : ""}</span></div> : null}
          {outputs.sendDelivery.data ? <div className="ui-v2-phase2-inline-empty"><strong>{outputs.sendDelivery.data.status_label || "Customer delivery queued"}</strong><span>{outputs.sendDelivery.data.message || "The Rust delivery worker owns final email delivery."}</span></div> : null}
          {outputs.previewDelivery.error || outputs.sendDelivery.error ? <div className="ui-v2-phase2-inline-empty"><strong>Customer delivery was not completed</strong><span>{apiErrorMessage(outputs.previewDelivery.error || outputs.sendDelivery.error, "The server blocked or could not queue customer delivery.")}</span></div> : null}
          {history.length ? <div className="ui-v2-phase2-evidence-list">{history.slice(0, 5).map((event, index) => {
            const row = event as Record<string, unknown>;
            return <div key={String(row.id || index)}><span className="ui-v2-phase2-evidence-list__icon"><Send size={15} /></span><div><strong>{String(row.status_label || row.action || "Delivery activity")}</strong><small>{when(row.created_at)}{row.recipient_email ? ` · ${String(row.recipient_email)}` : ""}</small></div></div>;
          })}</div> : null}
        </div>
      ) : null}
    </section>
  );
}
