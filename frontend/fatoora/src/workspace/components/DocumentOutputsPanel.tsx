import { Download, FileOutput, FileText, Mail, Paperclip, Send, Trash2, Upload } from "lucide-react";
import { useEffect, useMemo, useRef, useState } from "react";

import { documentDownloadFilename } from "../../features/documents/filenames";
import { useGeneralDocumentOutputs } from "../../features/documents/server";
import type { Document, DocumentArtifact, DocumentAttachment, PreviewDocumentFormat } from "../../features/documents/types";
import PrototypeButton from "./PrototypeButton";
import PrototypeField from "./PrototypeField";
import { PrototypeBackendErrorBanner } from "./PrototypeServerState";
import PrototypeStatus from "./PrototypeStatus";

function byteLabel(value?: number | null) {
  const bytes = Number(value ?? 0);
  if (!Number.isFinite(bytes) || bytes <= 0) return "—";
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

function downloadBlob(blob: Blob, filename: string) {
  const url = URL.createObjectURL(blob);
  const anchor = window.document.createElement("a");
  anchor.href = url;
  anchor.download = filename;
  anchor.rel = "noopener";
  window.document.body.appendChild(anchor);
  anchor.click();
  anchor.remove();
  window.setTimeout(() => URL.revokeObjectURL(url), 1000);
}

function payloadText(document: Document, keys: string[]) {
  for (const key of keys) {
    const value = document.input_payload?.[key];
    if (typeof value === "string" && value.trim()) return value.trim();
  }
  return "";
}

function artifactDate(artifact: DocumentArtifact | null) {
  if (!artifact?.created_at) return "Not generated yet";
  const parsed = new Date(artifact.created_at);
  return Number.isNaN(parsed.getTime()) ? "Generated" : parsed.toLocaleString("en-GB");
}

function attachmentName(attachment: DocumentAttachment) {
  return attachment.original_filename || attachment.display_name || attachment.label || "Attachment";
}

type Props = {
  document: Document;
  editable: boolean;
  readOnly?: boolean;
};

export default function DocumentOutputsPanel({ document, editable, readOnly = false }: Props) {
  const outputs = useGeneralDocumentOutputs(document);
  const fileInputRef = useRef<HTMLInputElement>(null);
  const [feedback, setFeedback] = useState("");
  const [recipientEmail, setRecipientEmail] = useState(() => payloadText(document, ["customer_email", "buyer_email", "email"]));
  const [recipientName, setRecipientName] = useState(() => document.buyer_party_name || payloadText(document, ["customer_name", "buyer_name", "client_name", "name"]));
  const [message, setMessage] = useState("");
  const [shareUploadsWithRecipient, setShareUploadsWithRecipient] = useState(false);

  useEffect(() => {
    setRecipientEmail((current) => current || payloadText(document, ["customer_email", "buyer_email", "email"]));
    setRecipientName((current) => current || document.buyer_party_name || payloadText(document, ["customer_name", "buyer_name", "client_name", "name"]));
  }, [document.id, document.buyer_party_name, document.input_payload]);

  const remainingAttachmentSlots = Math.max((outputs.uploadPolicy?.max_files_per_upload ?? 3) - outputs.attachments.length, 0);
  const accept = outputs.uploadPolicy?.accept || outputs.uploadPolicy?.allowed_extensions?.map((extension) => `.${extension}`).join(",") || undefined;
  const latestHistory = useMemo(() => outputs.deliveryHistory.slice(0, 8), [outputs.deliveryHistory]);

  async function generate(format: PreviewDocumentFormat) {
    setFeedback("");
    try {
      const result = await outputs.generate(format);
      setFeedback(`${format.toUpperCase()} generated and stored by the Rust renderer.`);
      return result;
    } catch { return null; }
  }

  async function downloadArtifact(artifact: DocumentArtifact, format: PreviewDocumentFormat) {
    setFeedback("");
    try {
      const blob = await outputs.downloadArtifact(String(artifact.id));
      downloadBlob(blob, documentDownloadFilename(document, format, artifact));
      setFeedback(`${format.toUpperCase()} downloaded.`);
    } catch { /* normalized error is rendered below */ }
  }

  async function downloadAttachment(attachment: DocumentAttachment) {
    setFeedback("");
    try {
      const blob = await outputs.downloadAttachment(attachment.id);
      downloadBlob(blob, attachmentName(attachment));
    } catch { /* normalized error is rendered below */ }
  }

  async function selectFiles(files: FileList | null) {
    if (!files?.length) return;
    setFeedback("");
    const selected = Array.from(files).slice(0, remainingAttachmentSlots);
    if (!selected.length) {
      setFeedback("This document has reached its attachment limit.");
      return;
    }
    try {
      await outputs.uploadAttachments(selected, shareUploadsWithRecipient);
      setFeedback(`${selected.length} attachment${selected.length === 1 ? "" : "s"} uploaded ${shareUploadsWithRecipient ? "and shared with the recipient" : "as internal-only"}.`);
    } catch { /* normalized error is rendered below */ }
    finally { if (fileInputRef.current) fileInputRef.current.value = ""; }
  }

  async function toggleAttachmentSharing(attachment: DocumentAttachment) {
    const currentlyShared = Boolean(attachment.recipient_download_enabled);
    setFeedback("");
    try {
      await outputs.updateAttachmentAccess(attachment.id, !currentlyShared);
      setFeedback(!currentlyShared ? "Attachment shared with the recipient. The current PDF was invalidated so the next generated copy includes the attachment footer." : "Attachment changed to internal-only. The current PDF was invalidated so the next generated copy removes the attachment footer reference.");
    } catch { /* normalized error is rendered below */ }
  }

  async function sendDocument() {
    setFeedback("");
    try {
      const result = await outputs.sendToCustomer({
        recipient_email: recipientEmail.trim(),
        recipient_name: recipientName.trim(),
        message: message.trim(),
        include_xml: false,
      });
      setFeedback(result.status_label || result.message || "Document queued for secure customer delivery.");
    } catch { /* normalized error is rendered below */ }
  }

  return (
    <section className="ui-v2-surface ui-v2-form-stack ui-v2-doc-outputs">
      <div className="ui-v2-section-heading">
        <div><span className="ui-v2-eyebrow">Files & delivery</span><h2>Document outputs</h2></div>
        <PrototypeStatus tone={outputs.latestPdf ? "success" : "neutral"}>{outputs.latestPdf ? "PDF ready" : "Not generated"}</PrototypeStatus>
      </div>
      <p className="ui-v2-body">PDF/DOCX files are generated by the existing Rust renderer and stored as versioned server artifacts. Customer delivery uses a signed link to a generated PDF.</p>

      {outputs.error ? <PrototypeBackendErrorBanner error={outputs.error} onRetry={() => { void outputs.refetch(); }} /> : null}
      {feedback ? <div className="ui-v2-builder-notice"><strong>{feedback}</strong></div> : null}

      <div className="ui-v2-doc-output-grid">
        {((outputs.latestDocx ? ["pdf", "docx"] : ["pdf"]) as PreviewDocumentFormat[]).map((format) => {
          const artifact = format === "pdf" ? outputs.latestPdf : outputs.latestDocx;
          const busy = outputs.generating && outputs.generatingFormat === format;
          return (
            <article key={format} className="ui-v2-doc-output-card">
              <div className="ui-v2-doc-output-card__icon">{format === "pdf" ? <FileText size={18} /> : <FileOutput size={18} />}</div>
              <div className="ui-v2-doc-output-card__copy">
                <strong>{format.toUpperCase()}</strong>
                <span>{artifact ? `Version ${artifact.version || 1} · ${byteLabel(artifact.size_bytes)}` : "No server artifact yet"}</span>
                <small>{artifactDate(artifact)}</small>
              </div>
              <div className="ui-v2-doc-output-card__actions">
                {format === "pdf" && !artifact ? <PrototypeButton size="sm" variant="secondary" disabled={readOnly || outputs.generating || ["cancelled", "void"].includes(String(document.status).toLowerCase())} onClick={() => { void generate(format); }}>{busy ? "Generating…" : editable ? "Issue & create PDF" : "Create PDF"}</PrototypeButton> : null}
                {artifact ? <PrototypeButton size="sm" variant="quiet" disabled={outputs.downloading} onClick={() => { void downloadArtifact(artifact, format); }}><Download size={14} /> Download</PrototypeButton> : null}
              </div>
            </article>
          );
        })}
      </div>

      <div className="ui-v2-doc-output-subsection">
        <div className="ui-v2-section-heading">
          <div><span className="ui-v2-eyebrow">Evidence & supporting files</span><h3>Attachments</h3></div>
          {editable ? <PrototypeButton size="sm" variant="quiet" disabled={outputs.uploading || remainingAttachmentSlots <= 0} onClick={() => fileInputRef.current?.click()}><Upload size={14} /> {outputs.uploading ? "Uploading…" : "Add files"}</PrototypeButton> : null}
        </div>
        <input ref={fileInputRef} type="file" multiple accept={accept} hidden onChange={(event) => { void selectFiles(event.target.files); }} />
        {editable ? (
          <button type="button" className="ui-v2-builder-attachment-sharing" data-active={shareUploadsWithRecipient ? "true" : "false"} aria-pressed={shareUploadsWithRecipient} onClick={() => setShareUploadsWithRecipient((current) => !current)}>
            <span className="ui-v2-builder-attachment-sharing__indicator" aria-hidden="true" />
            <span><strong>{shareUploadsWithRecipient ? "Share new files with recipient" : "Keep new files internal"}</strong><small>{shareUploadsWithRecipient ? "Recipients can open these files from the CS Fatoora verification page." : "Files remain available only to your business users."}</small></span>
          </button>
        ) : null}
        {editable && outputs.uploadPolicy ? <p className="ui-v2-muted">Up to {outputs.uploadPolicy.max_files_per_upload} files, {outputs.uploadPolicy.max_file_size_mb} MB each. {remainingAttachmentSlots} slot{remainingAttachmentSlots === 1 ? "" : "s"} remaining.</p> : null}
        {outputs.attachments.length ? (
          <div className="ui-v2-doc-file-list">
            {outputs.attachments.map((attachment) => (
              <div key={attachment.id} className="ui-v2-doc-file-row">
                <Paperclip size={15} />
                <div><strong>{attachmentName(attachment)}</strong><span>{byteLabel(attachment.size_bytes)}{attachment.mime_type ? ` · ${attachment.mime_type}` : ""}{attachment.recipient_download_enabled ? " · Shared with recipient" : " · Internal only"}</span></div>
                <div className="ui-v2-doc-file-row__actions">
                  {editable ? <PrototypeButton size="sm" variant="quiet" disabled={outputs.updatingAttachmentAccess} onClick={() => { void toggleAttachmentSharing(attachment); }}>{attachment.recipient_download_enabled ? "Make internal" : "Share"}</PrototypeButton> : null}
                  <PrototypeButton size="sm" variant="quiet" disabled={outputs.downloading} onClick={() => { void downloadAttachment(attachment); }}><Download size={13} /> Download</PrototypeButton>
                  {editable ? <PrototypeButton size="sm" variant="quiet" disabled={outputs.removingAttachment} onClick={() => { void outputs.removeAttachment(attachment.id).then(() => setFeedback("Attachment removed. Regenerate the PDF if the removed file was shared with the recipient.")); }}><Trash2 size={13} /> Remove</PrototypeButton> : null}
                </div>
              </div>
            ))}
          </div>
        ) : <p className="ui-v2-muted">No supporting files attached.</p>}
      </div>

      <div className="ui-v2-doc-output-subsection">
        <div className="ui-v2-section-heading"><div><span className="ui-v2-eyebrow">Secure customer copy</span><h3>Email & share</h3></div><Mail size={17} /></div>
        <div className="ui-v2-form-grid">
          <PrototypeField className="ui-v2-col-6" label="Recipient email" type="email" value={recipientEmail} onChange={(event) => setRecipientEmail(event.target.value)} help="Leave blank to use the email saved on the selected party." />
          <PrototypeField className="ui-v2-col-6" label="Recipient name" value={recipientName} onChange={(event) => setRecipientName(event.target.value)} />
          <PrototypeField className="ui-v2-col-12" kind="textarea" rows={3} label="Message" value={message} onChange={(event) => setMessage(event.target.value)} placeholder="Optional message for the customer" />
        </div>
        <div className="ui-v2-doc-lifecycle-actions">
          <PrototypeButton size="sm" variant="primary" disabled={readOnly || !outputs.canDeliver || outputs.sending} onClick={() => { void sendDocument(); }}><Send size={14} /> {outputs.sending ? "Queueing…" : "Send secure PDF"}</PrototypeButton>
          {!outputs.latestPdf ? <span className="ui-v2-muted">Generate a PDF before customer delivery.</span> : null}
        </div>
        {latestHistory.length ? (
          <div className="ui-v2-table-wrap">
            <table className="ui-v2-table"><thead><tr><th>Status</th><th>Recipient</th><th>Date</th></tr></thead><tbody>{latestHistory.map((event, index) => <tr key={event.id || `${event.delivery_id || "delivery"}-${index}`}><td>{event.status_label || event.status || "Delivery event"}</td><td>{event.recipient_email || "—"}</td><td>{event.created_at ? new Date(event.created_at).toLocaleString("en-GB") : "—"}</td></tr>)}</tbody></table>
          </div>
        ) : <p className="ui-v2-muted">No customer delivery activity yet.</p>}
      </div>
    </section>
  );
}
