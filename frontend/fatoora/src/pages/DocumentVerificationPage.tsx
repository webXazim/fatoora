import { useEffect, useMemo, useState } from "react";
import { useNavigate, useParams } from "react-router-dom";
import axios from "axios";
import { copyTextToClipboard } from "../shared/utils/clipboard";
import { NOTES_BRAND } from "../lib/brand";

import { usePublicDocumentVerification } from "../features/documents/hooks";
import "../styles/public/verification.css";
import type {
  PublicDocumentVerificationAttachment,
  PublicDocumentVerificationRelation,
  PublicDocumentVerificationRelationDocument,
  PublicDocumentVerificationSummary,
} from "../features/documents/types";

function formatDateTime(value?: string | null): string {
  if (!value) return "—";

  const parsed = new Date(value);
  if (Number.isNaN(parsed.getTime())) {
    return value;
  }

  return new Intl.DateTimeFormat(undefined, {
    year: "numeric",
    month: "short",
    day: "numeric",
    hour: "numeric",
    minute: "2-digit",
  }).format(parsed);
}

function formatDateOnly(value?: string | null): string {
  if (!value) return "—";

  const parsed = new Date(value);
  if (Number.isNaN(parsed.getTime())) {
    return value;
  }

  return new Intl.DateTimeFormat(undefined, {
    year: "numeric",
    month: "long",
    day: "numeric",
  }).format(parsed);
}

function formatDisplayValue(value?: string | number | null): string {
  if (value === null || value === undefined) return "—";
  const text = String(value).trim();
  return text || "—";
}

function formatFileSize(sizeBytes?: number | null): string {
  if (!sizeBytes || sizeBytes <= 0) return "—";
  if (sizeBytes >= 1024 * 1024) return `${(sizeBytes / (1024 * 1024)).toFixed(1)} MB`;
  if (sizeBytes >= 1024) return `${(sizeBytes / 1024).toFixed(1)} KB`;
  return `${sizeBytes} B`;
}

function getStatusTone(status?: string | null): "ok" | "caution" | "neutral" {
  const normalized = String(status || "").trim().toLowerCase();

  if (["issued", "approved", "sent", "accepted", "paid", "fulfilled"].includes(normalized)) {
    return "ok";
  }

  if (["draft", "cancelled", "void", "rejected", "expired", "archived"].includes(normalized)) {
    return "caution";
  }

  return "neutral";
}

function getStatusDescription(summary: PublicDocumentVerificationSummary): string {
  const normalized = String(summary.status || "").trim().toLowerCase();

  if (["issued", "approved", "sent", "accepted", "paid", "fulfilled"].includes(normalized)) {
    return "The document exists in issuer records and is currently active in the stated workflow stage.";
  }

  if (["draft"].includes(normalized)) {
    return "The document exists, but it is still in draft state and may not represent a final issued record.";
  }

  if (["cancelled", "void", "rejected", "expired", "archived"].includes(normalized)) {
    return "The document exists in issuer records, but its current status indicates it should be treated with extra caution.";
  }

  return "The document exists in issuer records. Review the current status and document details below before relying on it.";
}

function extractErrorMessage(error: unknown): string {
  if (axios.isAxiosError(error)) {
    const payload = error.response?.data;

    if (typeof payload === "string" && payload.trim()) {
      return payload;
    }

    if (payload && typeof payload === "object") {
      const message = (payload as { message?: unknown }).message;
      if (typeof message === "string" && message.trim()) {
        return message;
      }

      const detail = (payload as { detail?: unknown }).detail;
      if (typeof detail === "string" && detail.trim()) {
        return detail;
      }
    }
  }

  if (error instanceof Error && error.message.trim()) {
    return error.message;
  }

  return "We could not load the verification record right now.";
}

function StatusPill({ status }: { status?: string | null }) {
  const tone = getStatusTone(status);
  const className = `verify-status verify-status--${tone}`;
  return <span className={className}>{formatDisplayValue(status)}</span>;
}

function DetailItem({ label, value, mono = false }: { label: string; value: string; mono?: boolean }) {
  return (
    <div className="verify-detail-item">
      <span className="verify-detail-item__label">{label}</span>
      <span className={mono ? "verify-detail-item__value verify-detail-item__value--mono" : "verify-detail-item__value"}>
        {value}
      </span>
    </div>
  );
}

function getRelationDirectionLabel(relation: PublicDocumentVerificationRelation): string {
  return formatDisplayValue(relation.direction_label || relation.direction);
}

function getRelationHeadline(relation: PublicDocumentVerificationRelation): string {
  if (String(relation.headline || "").trim()) {
    return String(relation.headline || "").trim();
  }

  if (String(relation.relation_label || "").trim() && String(relation.related_document?.document_type || "").trim()) {
    return `${String(relation.relation_label).trim()} ${String(relation.related_document?.document_type).trim()}`;
  }

  return formatDisplayValue(relation.relation_label || relation.relation_type || "Related document");
}

function getRelationDescription(relation: PublicDocumentVerificationRelation): string {
  if (String(relation.description || "").trim()) {
    return String(relation.description || "").trim();
  }

  if (String(relation.notes || "").trim()) {
    return String(relation.notes || "").trim();
  }

  return "This related document is linked in the issuer workflow and should be reviewed together with the current document when relevant.";
}

function RelationDocumentIdentity({
  relatedDocument,
}: {
  relatedDocument?: PublicDocumentVerificationRelationDocument | null;
}) {
  return (
    <div className="verify-relation__identity">
      <div className="verify-relation__identity-main">
        <div className="verify-relation__document-type">
          {formatDisplayValue(relatedDocument?.document_type)}
        </div>
        <div className="verify-relation__document-number">
          {formatDisplayValue(relatedDocument?.document_number)}
        </div>
      </div>
      <StatusPill status={relatedDocument?.status} />
    </div>
  );
}

function RelationCard({ relation }: { relation: PublicDocumentVerificationRelation }) {
  const relatedDocument = relation.related_document;

  return (
    <article className="verify-relation">
      <div className="verify-relation__top">
        <div className="verify-stack">
          <div className="verify-relation__meta-row">
            <span className="verify-relation__chip">{getRelationDirectionLabel(relation)}</span>
            <span className="verify-relation__chip verify-relation__chip--soft">
              {formatDisplayValue(relation.relation_label || relation.relation_type)}
            </span>
          </div>
          <h3 className="verify-relation__title">{getRelationHeadline(relation)}</h3>
          <p className="verify-relation__description">{getRelationDescription(relation)}</p>
        </div>
      </div>

      <RelationDocumentIdentity relatedDocument={relatedDocument} />

      <div className="verify-relation__grid">
        <DetailItem label="Related document type" value={formatDisplayValue(relatedDocument?.document_type)} />
        <DetailItem label="Related document number" value={formatDisplayValue(relatedDocument?.document_number)} mono />
        <DetailItem label="Related status" value={formatDisplayValue(relatedDocument?.status)} />
        <DetailItem label="Relation type" value={formatDisplayValue(relation.relation_label || relation.relation_type)} />
        <DetailItem label="Related issue date" value={formatDateOnly(relatedDocument?.issue_date)} />
        <DetailItem label="Related total" value={formatDisplayValue(relatedDocument?.total_amount_display || relatedDocument?.total_amount)} />
        <DetailItem label="Related verification code" value={formatDisplayValue(relatedDocument?.verification_code)} mono />
        <DetailItem label="Related verification link" value={formatDisplayValue(relatedDocument?.verification_url)} mono />
      </div>

      {String(relation.notes || "").trim() ? (
        <div className="verify-relation__notes">
          <span className="verify-detail-item__label">Notes</span>
          <p>{String(relation.notes || "").trim()}</p>
        </div>
      ) : null}
    </article>
  );
}

function AttachmentCard({ attachment }: { attachment: PublicDocumentVerificationAttachment }) {
  const name = attachment.display_name || attachment.original_filename || "Attachment";
  const checksum = String(attachment.checksum || "").trim();

  return (
    <article className="verify-relation-card verify-attachment-card">
      <div className="verify-relation-card__top">
        <div className="verify-attachment-card__title-row">
          <span className="verify-attachment-card__seal" aria-hidden="true">✓</span>
          <div>
          <span className="verify-relation-card__eyebrow">Supporting attachment</span>
          <h3>{name}</h3>
          </div>
        </div>
      </div>
      <div className="verify-relation-card__grid">
        <DetailItem label="Type" value={formatDisplayValue(attachment.mime_type || "Supporting file")} />
        <DetailItem label="Size" value={formatFileSize(attachment.size_bytes)} />
        <DetailItem label="Uploaded" value={formatDateTime(attachment.uploaded_at)} />
        <DetailItem label="Checksum" value={checksum ? checksum.slice(0, 24) : "—"} mono />
      </div>
      {attachment.download_url ? (
        <div className="verify-attachment-card__actions">
          <a
            className="verify-button verify-button--ghost verify-attachment-card__download"
            href={attachment.download_url}
            target="_blank"
            rel="noopener noreferrer"
          >
            Open attachment
          </a>
        </div>
      ) : null}
    </article>
  );
}

export default function DocumentVerificationPage() {
  const navigate = useNavigate();
  const params = useParams<{ code: string }>();
  const routeCode = String(params.code || "").trim();
  const verification = usePublicDocumentVerification(routeCode);

  const [lookupCode, setLookupCode] = useState(routeCode);
  const [feedback, setFeedback] = useState("");

  useEffect(() => {
    setLookupCode(routeCode);
  }, [routeCode]);

  useEffect(() => {
    if (!feedback) return undefined;
    const timeoutId = window.setTimeout(() => setFeedback(""), 2200);
    return () => window.clearTimeout(timeoutId);
  }, [feedback]);

  const summary = verification.data;
  const verificationCode = useMemo(
    () => String(summary?.verification_code || routeCode || "").trim().toUpperCase(),
    [routeCode, summary?.verification_code],
  );

  const pageTitle = summary
    ? `${formatDisplayValue(summary.document_type)} verification`
    : "Document verification";

  const statusDescription = summary ? getStatusDescription(summary) : "";
  const relations = useMemo(
    () => (Array.isArray(summary?.relations) ? summary.relations : []),
    [summary?.relations],
  );
  const attachments = useMemo(
    () => (Array.isArray(summary?.attachments) ? summary.attachments : []),
    [summary?.attachments],
  );
  const downloadableAttachmentCount = useMemo(
    () => Number(summary?.downloadable_attachment_count ?? attachments.filter((attachment) => Boolean(attachment.download_url)).length),
    [attachments, summary?.downloadable_attachment_count],
  );

  const handleLookup = () => {
    const normalized = lookupCode.trim().toUpperCase();
    if (!normalized) return;
    navigate(`/verify/${encodeURIComponent(normalized)}`);
  };

  const handleCopy = async (value: string, message: string) => {
    try {
      await copyTextToClipboard(value);
      setFeedback(message);
    } catch {
      setFeedback("Copy failed.");
    }
  };

  if (verification.isLoading) {
    return (
      <div className="verify-page">
        <div className="verify-shell">
          <section className="verify-hero verify-hero--loading">
            <div className="verify-mark" aria-hidden="true"><img src={NOTES_BRAND.logoSrc} alt="" /></div>
            <div className="verify-stack">
              <span className="verify-eyebrow">CS Fatoora verification</span>
              <h1>Loading verification record...</h1>
              <p>We are checking the issuer record for this verification code.</p>
            </div>
          </section>
        </div>
      </div>
    );
  }

  if (verification.isError || !summary) {
    const errorMessage = extractErrorMessage(verification.error);

    return (
      <div className="verify-page">
        <div className="verify-shell">
          <section className="verify-hero verify-hero--missing">
            <div className="verify-mark" aria-hidden="true"><img src={NOTES_BRAND.logoSrc} alt="" /></div>
            <div className="verify-stack">
              <span className="verify-eyebrow">CS Fatoora verification</span>
              <h1>Verification unavailable</h1>
              <p>
                {errorMessage || "We could not find a document matching this verification code in the current issuer records."}
              </p>
            </div>
          </section>

          <section className="verify-grid verify-grid--single">
            <article className="verify-card">
              <div className="verify-card__head">
                <div>
                  <span className="verify-card__eyebrow">Lookup details</span>
                  <h2>Verification attempt</h2>
                </div>
              </div>
              <div className="verify-card__body">
                <DetailItem label="Requested code" value={formatDisplayValue(verificationCode)} mono />
                <DetailItem label="Result" value="No matching issuer record found" />
                <DetailItem label="Recommendation" value="Confirm the code, try scanning again, or request a fresh copy from the issuer." />
              </div>
            </article>

            <article className="verify-card">
              <div className="verify-card__head">
                <div>
                  <span className="verify-card__eyebrow">Try another code</span>
                  <h2>Verify a different document</h2>
                </div>
              </div>
              <div className="verify-card__body">
                <div className="verify-search">
                  <input
                    className="verify-search__input"
                    value={lookupCode}
                    onChange={(event) => setLookupCode(event.target.value.toUpperCase())}
                    placeholder="Enter verification code"
                  />
                  <button type="button" className="verify-button" onClick={handleLookup}>
                    Verify code
                  </button>
                </div>
              </div>
            </article>
          </section>
        </div>
      </div>
    );
  }

  return (
    <div className="verify-page">
      <div className="verify-shell">
        <section className="verify-hero">
          <div className="verify-hero__brand">
            <div className="verify-mark" aria-hidden="true"><img src={NOTES_BRAND.logoSrc} alt="" /></div>
            <div className="verify-stack">
              <span className="verify-eyebrow">Verifiable via CS Fatoora</span>
              <h1>{pageTitle}</h1>
              <p>{statusDescription}</p>
            </div>
          </div>

          <div className="verify-hero__summary">
            <div className="verify-code-block">
              <span className="verify-code-block__label">Verification code</span>
              <code className="verify-code-block__value">{verificationCode}</code>
            </div>
            <StatusPill status={summary.status} />
          </div>
        </section>

        <section className="verify-toolbar-card">
          <div className="verify-toolbar-card__row">
            <div className="verify-search">
              <input
                className="verify-search__input"
                value={lookupCode}
                onChange={(event) => setLookupCode(event.target.value.toUpperCase())}
                placeholder="Enter verification code"
              />
              <button type="button" className="verify-button" onClick={handleLookup}>
                Verify code
              </button>
            </div>

            <div className="verify-actions">
              <button
                type="button"
                className="verify-button verify-button--ghost"
                onClick={() => void handleCopy(summary.verification_code, "Verification code copied.")}
              >
                Copy code
              </button>
            </div>
          </div>

          {feedback ? <p className="verify-feedback">{feedback}</p> : null}
        </section>

        <section className="verify-grid">
          <article className="verify-card">
            <div className="verify-card__head">
              <div>
                <span className="verify-card__eyebrow">Document identity</span>
                <h2>Core document details</h2>
              </div>
              <StatusPill status={summary.status} />
            </div>
            <div className="verify-card__body verify-card__body--grid">
              <DetailItem label="Document type" value={formatDisplayValue(summary.document_type)} />
              <DetailItem label="Document number" value={formatDisplayValue(summary.document_number)} />
              <DetailItem label="Document code" value={formatDisplayValue(summary.document_code)} mono />
              <DetailItem label="Issue date" value={formatDateOnly(summary.issue_date)} />
            </div>
          </article>

          <article className="verify-card">
            <div className="verify-card__head">
              <div>
                <span className="verify-card__eyebrow">Issuer record</span>
                <h2>Issuer and parties</h2>
              </div>
            </div>
            <div className="verify-card__body verify-card__body--grid">
              <DetailItem label="Business" value={formatDisplayValue(summary.business_name)} />
              <DetailItem label="Issuer / seller" value={formatDisplayValue(summary.issuer_name)} />
              <DetailItem label="Buyer / counterparty" value={formatDisplayValue(summary.counterparty_name)} />
              <DetailItem label="Verification status" value={formatDisplayValue(summary.status)} />
            </div>
          </article>

          <article className="verify-card">
            <div className="verify-card__head">
              <div>
                <span className="verify-card__eyebrow">Financial snapshot</span>
                <h2>Amount visibility</h2>
              </div>
            </div>
            <div className="verify-card__body verify-card__body--grid">
              <DetailItem label="Display total" value={formatDisplayValue(summary.total_amount_display)} />
              <DetailItem label="Currency" value={formatDisplayValue(summary.currency)} />
              <DetailItem label="Raw total" value={formatDisplayValue(summary.total_amount)} mono />
              <DetailItem label="Current interpretation" value="Shown as part of the issuer's latest verification snapshot." />
            </div>
          </article>

          <article className="verify-card">
            <div className="verify-card__head">
              <div>
                <span className="verify-card__eyebrow">Verification record</span>
                <h2>Traceability and timestamp</h2>
              </div>
            </div>
            <div className="verify-card__body verify-card__body--grid">
              <DetailItem label="Verification code" value={formatDisplayValue(summary.verification_code)} mono />
              <DetailItem label="Fingerprint" value={formatDisplayValue(summary.fingerprint)} mono />
              <DetailItem label="Checked at" value={formatDateTime(summary.verified_at)} />
            </div>
          </article>
        </section>

        {attachments.length ? (
          <section className="verify-card verify-card--relations">
            <div className="verify-card__head">
              <div>
                <span className="verify-card__eyebrow">Evidence on file</span>
                <h2>Supporting attachments</h2>
                <p className="verify-card__subcopy">
                  {downloadableAttachmentCount > 0
                    ? "The issuer shared recipient-visible files with this document. Use the attachment action to download the shared copy."
                    : "The issuer recorded supporting-file metadata with this document. No recipient download is enabled for these records."}
                </p>
              </div>
              <div className="verify-relations-count">{attachments.length} attached</div>
            </div>
            <div className="verify-card__body verify-card__body--relations">
              {attachments.map((attachment, index) => (
                <AttachmentCard
                  key={attachment.id || `${attachment.original_filename || "attachment"}-${index}`}
                  attachment={attachment}
                />
              ))}
            </div>
          </section>
        ) : null}

        {relations.length ? (
          <section className="verify-card verify-card--relations">
            <div className="verify-card__head">
              <div>
                <span className="verify-card__eyebrow">Related workflow</span>
                <h2>Connected documents</h2>
              </div>
              <div className="verify-relations-count">{relations.length} linked</div>
            </div>
            <div className="verify-card__body verify-card__body--relations">
              {relations.map((relation, index) => (
                <RelationCard
                  key={relation.id || `${relation.relation_type || "relation"}-${relation.related_document?.id || relation.related_document?.document_number || index}`}
                  relation={relation}
                />
              ))}
            </div>
          </section>
        ) : null}

        <section className="verify-note-card">
          <div className="verify-stack">
            <span className="verify-card__eyebrow">What this means</span>
            <h2>About this verification result</h2>
            <p>
              This page confirms that the document exists in the issuer's CS Fatoora records and shows its latest business-side status snapshot.
              It does not replace any external regulatory, banking, or tax platform validation requirements.
            </p>
          </div>
        </section>
      </div>
    </div>
  );
}
