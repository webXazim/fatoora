import type { DocumentReadRow, DocumentReadStatus, RustDocumentListItem } from "./types";

const riyadhDateFormatter = new Intl.DateTimeFormat("en-GB", {
  day: "numeric",
  month: "short",
  year: "numeric",
  timeZone: "Asia/Riyadh",
});

const moneyFormatterCache = new Map<string, Intl.NumberFormat>();

function titleCaseStatus(value: string): string {
  return value
    .replace(/[_-]+/g, " ")
    .replace(/\b\w/g, (char) => char.toUpperCase());
}

export function mapDocumentReadStatus(status: string, metadata?: Record<string, unknown>): DocumentReadStatus {
  const normalized = status.trim().toLowerCase();
  const attentionFlag = String(metadata?.needs_attention ?? "").trim().toLowerCase();
  if (["true", "1", "yes", "on"].includes(attentionFlag)) return "Needs review";
  if (["rejected", "needs_attention", "needs_review", "failed", "error"].includes(normalized)) return "Needs review";
  if (["draft", "pending_approval", "approved"].includes(normalized)) return "Editable";
  if (["issued", "sent", "accepted", "partially_fulfilled", "fulfilled", "partially_paid", "paid", "applied"].includes(normalized)) return "Issued";
  if (normalized === "archived") return "Archived";
  if (normalized === "cancelled" || normalized === "canceled") return "Cancelled";
  if (normalized === "void" || normalized === "voided") return "Void";
  return "Other";
}

function displayDate(value?: string | null): string {
  if (!value) return "—";
  const normalized = /^\d{4}-\d{2}-\d{2}$/.test(value) ? `${value}T00:00:00Z` : value;
  const date = new Date(normalized);
  return Number.isNaN(date.getTime()) ? value : riyadhDateFormatter.format(date);
}

function displayMoney(value: string, currency: string): string {
  const amount = Number(value);
  if (!Number.isFinite(amount)) return value || "—";
  const code = currency?.trim().toUpperCase() || "SAR";
  let formatter = moneyFormatterCache.get(code);
  if (!formatter) {
    try {
      formatter = new Intl.NumberFormat("en-SA", {
        style: "currency",
        currency: code,
        currencyDisplay: "code",
        minimumFractionDigits: 2,
        maximumFractionDigits: 2,
      });
    } catch {
      formatter = new Intl.NumberFormat("en-SA", {
        minimumFractionDigits: 2,
        maximumFractionDigits: 2,
      });
    }
    moneyFormatterCache.set(code, formatter);
  }
  const formatted = formatter.format(amount).replace(/\u00a0/g, " ").trim();
  return formatted.startsWith(code) ? formatted : `${code} ${formatted}`;
}

export function mapRustDocumentListItem(item: RustDocumentListItem): DocumentReadRow {
  const number = item.document_number?.trim() || item.id;
  const party = item.buyer_party_name?.trim() || item.seller_party_name?.trim() || "—";
  const type = item.definition_name?.trim() || titleCaseStatus(item.definition_code || "Document");
  return {
    backendId: item.id,
    number,
    type,
    definitionCode: item.definition_code,
    party,
    date: displayDate(item.issue_date || item.created_at),
    total: displayMoney(item.total_amount, item.currency),
    status: mapDocumentReadStatus(item.status, item.metadata),
    rawStatus: item.status,
    documentMode: item.document_mode,
    updatedAt: item.updated_at,
  };
}
