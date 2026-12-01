import "./BuilderShared.helpers";
import { AlertTriangle, CheckCircle2, Download, FileText, Paperclip, ShieldCheck, Upload, X } from "lucide-react";
import { useEffect, useEffectEvent, useId, useRef, useState, type ReactNode } from "react";
import { createPortal } from "react-dom";

import { downloadGeneralBuilderBlob, useGeneralDocumentOutputs, type BuilderOutputPreferencesController } from "../../features/documents/server";
import BuilderPaperMenu, { type PaperOption } from "./BuilderPaperMenu";
import { useBackendRuntime } from "../../app/backend/runtime.helpers";
import { useLocation } from "react-router-dom";
import type { Document, DocumentAttachment } from "../../features/documents/types";


export type PartyOption = { value: string; name: string; meta: string };







export function BuilderFeedback({ children, tone = "success", title, onDismiss }: { children: ReactNode; tone?: "success" | "warning"; title?: string; onDismiss: () => void }) {
  const dismissSuccess = useEffectEvent(onDismiss);
  useEffect(() => {
    if (!children || tone !== "success") return;
    const timeout = window.setTimeout(() => dismissSuccess(), 5000);
    return () => window.clearTimeout(timeout);
  }, [children, tone]);

  if (!children) return null;
  const Icon = tone === "warning" ? AlertTriangle : CheckCircle2;
  // Outside the builder's size container so the toast follows the viewport while scrolling.
  return createPortal(
    <div className="ui-v2-root ui-v2-builder-toast-region" aria-label="Document notifications">
      <div className="ui-v2-builder-feedback" data-tone={tone}>
        <span className="ui-v2-builder-feedback__icon" aria-hidden="true"><Icon size={19} /></span>
        <div className="ui-v2-builder-feedback__copy" role={tone === "warning" ? "alert" : "status"} aria-atomic="true">
          <strong>{title ?? (tone === "warning" ? "Action needs attention" : "Done")}</strong>
          <span>{children}</span>
        </div>
        <button type="button" className="ui-v2-builder-feedback__dismiss" aria-label="Dismiss notification" onClick={onDismiss}><X size={16} /></button>
      </div>
    </div>, window.document.body,
  );
}

export function PartySelector({
  label,
  value,
  onChange,
  options,
  compact = false,
  disabled = false,
}: {
  type?: "business" | "person";
  label: string;
  value: string;
  onChange: (value: string) => void;
  options: PartyOption[];
  compact?: boolean;
  disabled?: boolean;
  showAction?: boolean;
}) {
  const selected = options.find((option) => option.value === value) ?? { value, name: "Unavailable party", meta: "Choose an active party to replace this selection" };
  const availableOptions = options.some((option) => option.value === value) ? options : [selected, ...options];
  return (
    <div className="ui-v2-builder-party" data-compact={compact ? "true" : "false"} data-locked={disabled ? "true" : "false"}>
      <div className="ui-v2-builder-party__head"><strong>{label}</strong></div>
      <select value={value} onChange={(event) => onChange(event.target.value)} aria-label={label} disabled={disabled}>
        {availableOptions.map((option) => <option key={option.value} value={option.value}>{option.name}</option>)}
      </select>
      <div className="ui-v2-builder-party__summary"><strong>{selected.name}</strong><span>{selected.meta}</span></div>
    </div>
  );
}

export function OutputPreferences({
  layout,
  footer,
  onLayoutChange,
  onFooterChange,
  controller,
  showVerificationFooter = true,
}: {
  layout?: string;
  footer?: string;
  onLayoutChange?: (value: string) => void;
  onFooterChange?: (value: string) => void;
  controller?: BuilderOutputPreferencesController;
  showVerificationFooter?: boolean;
}) {
  const paperId = useId();
  const runtime = useBackendRuntime();
  const location = useLocation();
  const resolvedLayout = controller?.layout ?? layout ?? "standard";
  const resolvedFooter = controller?.footer ?? footer ?? "full";
  const locked = controller?.locked ?? false;
  const changeLayout = controller?.setLayout ?? onLayoutChange ?? (() => undefined);
  const changeFooter = controller?.setFooter ?? onFooterChange ?? (() => undefined);
  const paperOptions: PaperOption[] = [
    { value: controller ? "__standard__" : "standard", label: "Standard", description: "White paper with seller details" },
    ...(controller ? [
      { value: "__blank__", label: "Blank letterhead paper", description: "Reserve a 45 mm header for preprinted sheets" },
      ...(controller.defaultProfile ? [{ value: "__auto__", label: `Default — ${controller.defaultProfile.name}`, description: "Use the document or business letterhead" }] : controller.profileChoice === "__auto__" ? [{ value: "__auto__", label: "Default letterhead unavailable", description: "Choose another paper option", disabled: true }] : []),
      ...(controller.profileChoice === "" ? [{ value: "", label: "Choose a letterhead", description: "Select a ready letterhead below", disabled: true }] : []),
      ...controller.readyProfiles.map((profile) => ({ value: profile.id, label: profile.name, description: "Include stationery artwork in the PDF" })),
      ...(controller.selection === "explicit" && controller.profileId && !controller.readyProfiles.some((profile) => profile.id === controller.profileId) ? [{ value: controller.profileId, label: "Saved letterhead", description: "Previously selected for this document" }] : []),
    ] : [{ value: "letterhead", label: "Letterhead", description: "Use business stationery" }]),
  ];
  const manageUrl = runtime.businessId ? `${location.pathname.startsWith("/ui-prototype") ? "/ui-prototype" : ""}/businesses/${encodeURIComponent(runtime.businessId)}/administration/letterheads` : undefined;

  return (
    <div className="ui-v2-builder-output-row" aria-label="PDF output preferences" data-layout={resolvedLayout}>
      <div className="ui-v2-builder-output-group ui-v2-builder-output-group--paper">
        <label htmlFor={paperId}>Paper</label>
        <BuilderPaperMenu id={paperId} value={controller?.profileChoice ?? resolvedLayout} options={paperOptions} disabled={locked}
          onChange={(value) => controller ? controller.setProfileChoice(value) : changeLayout(value)} manageUrl={manageUrl} />
        {controller?.validationMessage ? <small className="ui-v2-builder-output-hint" data-tone="warning" role="status">{controller.validationMessage}</small> : null}
      </div>
      {showVerificationFooter ? <div className="ui-v2-builder-output-group">
        <span>Verification footer</span>
        <div className="ui-v2-builder-segmented" role="radiogroup" aria-label="Verification footer">
          {[["full", "Full"], ["minimal", "Minimal"]].map(([value, label]) => (
            <button key={value} type="button" data-builder-value-change="true" disabled={locked} data-active={resolvedFooter === value ? "true" : "false"} onClick={() => changeFooter(value)}>{label}</button>
          ))}
        </div>
      </div> : null}
      {locked ? <p className="ui-v2-builder-output-lock-note"><ShieldCheck size={13} /> Output settings are frozen for this finalized document.</p> : null}
    </div>
  );
}

export function AttachmentsPanel({
  initialName,
  compact = false,
  document,
  productionMode = false,
}: {
  initialName?: string;
  compact?: boolean;
  document?: Document | null;
  productionMode?: boolean;
}) {
  const [localAttachments, setLocalAttachments] = useState(() => initialName ? [{ id: "local-1", name: initialName, size: "248 KB" }] : []);
  const [feedback, setFeedback] = useState("");
  const [shareWithRecipient, setShareWithRecipient] = useState(false);
  const fileInputRef = useRef<HTMLInputElement>(null);
  const outputs = useGeneralDocumentOutputs(document ?? undefined);

  async function handleFiles(files: FileList | null) {
    if (!files?.length) return;
    if (!productionMode) {
      const incoming = Array.from(files).map((file, index) => ({ id: `local-${Date.now() + index}`, name: file.name, size: formatBytes(file.size) }));
      setLocalAttachments((current) => [...current, ...incoming]);
      return;
    }
    if (!document) {
      setFeedback("Save the draft before attaching supporting files.");
      return;
    }
    try {
      await outputs.uploadAttachments(Array.from(files), shareWithRecipient);
      setFeedback(`${files.length} attachment${files.length === 1 ? "" : "s"} uploaded to the server.`);
    } catch {
      setFeedback("The attachment upload could not be completed.");
    } finally {
      if (fileInputRef.current) fileInputRef.current.value = "";
    }
  }

  async function toggleServerAttachmentSharing(attachment: DocumentAttachment) {
    const currentlyShared = Boolean(attachment.recipient_download_enabled);
    try {
      await outputs.updateAttachmentAccess(attachment.id, !currentlyShared);
      setFeedback(!currentlyShared ? "Attachment shared with the recipient. Regenerate the PDF to include the updated attachment link." : "Attachment changed to internal-only. Regenerate the PDF to refresh the footer.");
    } catch {
      setFeedback("The attachment sharing setting could not be updated.");
    }
  }

  async function removeServerAttachment(attachmentId: string) {
    try {
      await outputs.removeAttachment(attachmentId);
      setFeedback("Attachment removed from the draft.");
    } catch {
      setFeedback("The attachment could not be removed.");
    }
  }

  async function downloadServerAttachment(attachment: DocumentAttachment) {
    try {
      const blob = await outputs.downloadAttachment(attachment.id);
      downloadGeneralBuilderBlob(blob, attachment.original_filename || attachment.display_name || attachment.label || "attachment");
    } catch {
      setFeedback("The attachment could not be downloaded.");
    }
  }

  const accept = outputs.uploadPolicy?.accept || undefined;
  const serverAttachments = outputs.attachments;

  return (
    <>
      <input aria-label="Choose file" ref={fileInputRef} type="file" multiple accept={productionMode ? accept : undefined} className="ui-v2-sr-only" onChange={(event) => { void handleFiles(event.target.files); }} />
      <div className="ui-v2-builder-attachments" data-compact={compact ? "true" : "false"} data-server-backed={productionMode ? "true" : "false"}>
        <div className="ui-v2-builder-attachment-upload">
          <button type="button" className="ui-v2-builder-dropzone" disabled={productionMode && outputs.uploading} onClick={() => document || !productionMode ? fileInputRef.current?.click() : setFeedback("Save the draft before attaching supporting files.")}>
            <span><Upload size={17} /></span>
            <strong>{outputs.uploading ? "Uploading…" : "Attach supporting files"}</strong>
            <small>{productionMode && outputs.uploadPolicy ? `${outputs.uploadPolicy.max_file_size_mb} MB max · ${outputs.uploadPolicy.allowed_extensions.join(", ").toUpperCase()}` : "PDF, image or office document"}</small>
          </button>
          {productionMode ? (
            <button
              type="button"
              className="ui-v2-builder-attachment-sharing"
              data-active={shareWithRecipient ? "true" : "false"}
              aria-pressed={shareWithRecipient}
              onClick={() => setShareWithRecipient((current) => !current)}
            >
              <span className="ui-v2-builder-attachment-sharing__indicator" aria-hidden="true" />
              <span>
                <strong>{shareWithRecipient ? "Share with recipient" : "Internal attachment"}</strong>
                <small>{shareWithRecipient ? "Available through the document verification link." : "Stored with the document but hidden from public verification."}</small>
              </span>
            </button>
          ) : null}
          {feedback ? <div className="ui-v2-builder-attachment-feedback">{feedback}</div> : null}
        </div>
        <div className="ui-v2-builder-attachment-list">
          {productionMode ? serverAttachments.map((attachment) => (
            <div className="ui-v2-builder-attachment" key={attachment.id}>
              <span className="ui-v2-builder-attachment__icon"><Paperclip size={14} /></span>
              <span className="ui-v2-builder-attachment__copy"><strong>{attachment.original_filename || attachment.display_name || attachment.label || "Attachment"}</strong><small>{formatBytes(Number(attachment.size_bytes || 0))}{attachment.recipient_download_enabled ? " · Shared with recipient" : " · Internal only"}</small></span>
              <button type="button" className="ui-v2-builder-attachment__share" data-active={attachment.recipient_download_enabled ? "true" : "false"} disabled={outputs.updatingAttachmentAccess} onClick={() => { void toggleServerAttachmentSharing(attachment); }} aria-label={`${attachment.recipient_download_enabled ? "Make internal" : "Share with recipient"} ${attachment.original_filename || "attachment"}`}>{attachment.recipient_download_enabled ? "Shared" : "Internal"}</button>
              <button type="button" onClick={() => { void downloadServerAttachment(attachment); }} aria-label={`Download ${attachment.original_filename || "attachment"}`}><Download size={14} /></button>
              <button type="button" disabled={outputs.removingAttachment} onClick={() => { void removeServerAttachment(attachment.id); }} aria-label={`Remove ${attachment.original_filename || "attachment"}`}><X size={14} /></button>
            </div>
          )) : localAttachments.map((attachment) => (
            <div className="ui-v2-builder-attachment" key={attachment.id}>
              <span className="ui-v2-builder-attachment__icon"><Paperclip size={14} /></span>
              <span className="ui-v2-builder-attachment__copy"><strong>{attachment.name}</strong><small>{attachment.size}</small></span>
              <button type="button" onClick={() => setLocalAttachments((current) => current.filter((item) => item.id !== attachment.id))} aria-label={`Remove ${attachment.name}`}><X size={14} /></button>
            </div>
          ))}
          {(productionMode ? serverAttachments.length : localAttachments.length) === 0 ? <div className="ui-v2-builder-attachment-empty"><FileText size={16} /> {productionMode && !document ? "Save the draft to enable attachments" : "No attachments yet"}</div> : null}
        </div>
      </div>
    </>
  );
}

export function ReadinessStrip({
  title = "Document complete",
  detail,
  metric = "4 / 4 required checks",
  tone = "success",
  compact = false,
}: {
  title?: string;
  detail: string;
  metric?: string;
  tone?: "success" | "warning";
  compact?: boolean;
}) {
  return (
    <div className="ui-v2-builder-readiness-strip" data-tone={tone} data-compact={compact ? "true" : "false"} role="status" aria-live="polite">
      <span className="ui-v2-builder-readiness-strip__icon"><ShieldCheck size={16} /></span>
      <span className="ui-v2-builder-readiness-strip__copy"><strong>{title}</strong><small>{detail}</small></span>
      <span className="ui-v2-builder-readiness-strip__metric">{metric}</span>
    </div>
  );
}

function formatBytes(bytes: number) {
  if (bytes >= 1024 * 1024) return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
  if (bytes >= 1024) return `${Math.ceil(bytes / 1024)} KB`;
  return `${bytes} B`;
}
