import { getPhase2OperationalStatus } from "./phase2EInvoicingStatus";
import type { Phase2DevicePrototypeData } from "./phase2DeviceLifecycle";
import type { Phase2AccountingPrototypeData, Phase2EInvoice, Phase2SubmissionEvent } from "./types";

export type Phase2AuditCategory = "Document" | "Validation" | "Submission" | "Delivery" | "Accounting" | "Relationship" | "Evidence" | "Device" | "Credential";
export type Phase2AuditTone = "success" | "warning" | "danger" | "neutral";
export type Phase2AuditTargetKind = "invoice" | "attempt" | "device";

export type Phase2AuditEvent = {
  id: string;
  occurredAt: string;
  actor: string;
  category: Phase2AuditCategory;
  action: string;
  detail: string;
  target: string;
  status: string;
  tone: Phase2AuditTone;
  targetKind: Phase2AuditTargetKind;
  invoiceId?: string;
  submissionEventId?: string;
  deviceId?: string;
  evidenceCount: number;
};

export type Phase2EvidenceIndexItem = {
  id: string;
  label: string;
  filename: string;
  kind: "document-snapshot" | "xml" | "cleared-xml" | "validation" | "zatca-response" | "transport-log" | "qr" | "relationship" | "business-evidence" | "customer-delivery";
  state: "Retained";
};

function stableId(seed: string) {
  let hash = 2166136261;
  for (let index = 0; index < seed.length; index += 1) {
    hash ^= seed.charCodeAt(index);
    hash = Math.imul(hash, 16777619);
  }
  return `EV-${(hash >>> 0).toString(16).toUpperCase().padStart(8, "0")}`;
}

function evidenceIndex(invoice: Phase2EInvoice, events: Phase2SubmissionEvent[]) {
  if (invoice.documentStatus === "Draft") return [] as Phase2EvidenceIndexItem[];
  const attempts = events.filter((event) => event.invoiceId === invoice.id && (event.action === "Clearance" || event.action === "Reporting"));
  const validation = events.some((event) => event.invoiceId === invoice.id && event.action === "Validation");
  const items: Phase2EvidenceIndexItem[] = [
    { id: stableId(`${invoice.id}:snapshot`), label: "Document source snapshot", filename: `${invoice.id}-source.json`, kind: "document-snapshot", state: "Retained" },
    { id: stableId(`${invoice.id}:xml`), label: invoice.submissionAction === "Reporting" ? "Issued XML" : "Finalized XML", filename: `${invoice.id}.xml`, kind: "xml", state: "Retained" },
  ];
  if (validation) items.push({ id: stableId(`${invoice.id}:validation`), label: "Validation report", filename: `${invoice.id}-validation.txt`, kind: "validation", state: "Retained" });
  if (invoice.submissionAction === "Reporting") items.push({ id: stableId(`${invoice.id}:qr`), label: "QR payload", filename: `${invoice.id}-qr.txt`, kind: "qr", state: "Retained" });
  if (invoice.submissionAction === "Clearance" && invoice.complianceStatus === "Cleared") items.push({ id: stableId(`${invoice.id}:cleared`), label: "Cleared XML", filename: `${invoice.id}-cleared.xml`, kind: "cleared-xml", state: "Retained" });
  for (const attempt of attempts) {
    const reachedZatca = attempt.issueKind !== "Technical retry" || attempt.status === "Cleared" || attempt.status === "Reported";
    items.push({
      id: stableId(`${invoice.id}:${attempt.id}:${reachedZatca ? "response" : "transport"}`),
      label: reachedZatca ? `ZATCA ${attempt.action.toLowerCase()} response · attempt ${attempt.attempt ?? 1}` : `Transport log · attempt ${attempt.attempt ?? 1}`,
      filename: reachedZatca ? `${invoice.id}-${attempt.id}-response.json` : `${invoice.id}-${attempt.id}-transport.txt`,
      kind: reachedZatca ? "zatca-response" : "transport-log",
      state: "Retained",
    });
  }
  if (invoice.relatedInvoiceId) items.push({ id: stableId(`${invoice.id}:relationship:${invoice.relatedInvoiceId}`), label: "Related-document relationship", filename: `${invoice.id}-relationship.json`, kind: "relationship", state: "Retained" });
  for (const record of invoice.adjustmentEvidence ?? []) {
    items.push({ id: record.id, label: `Business evidence · ${record.title}`, filename: record.filename, kind: "business-evidence", state: "Retained" });
  }
  for (const delivery of invoice.customerDeliveryHistory ?? []) {
    items.push({
      id: stableId(`${invoice.id}:delivery:${delivery.id}`),
      label: `Customer delivery · ${delivery.channel} · ${delivery.status}`,
      filename: `${invoice.id}-${delivery.id}-delivery.json`,
      kind: "customer-delivery",
      state: "Retained",
    });
  }
  return items;
}

function eventEvidenceCount(invoice: Phase2EInvoice | undefined, events: Phase2SubmissionEvent[]) {
  return invoice ? evidenceIndex(invoice, events).length : 0;
}

function invoiceTone(invoice: Phase2EInvoice, events: Phase2SubmissionEvent[]): Phase2AuditTone {
  const status = getPhase2OperationalStatus(invoice, events);
  if (status === "Cleared" || status === "Reported") return "success";
  if (status === "Rejected" || status === "Reporting overdue") return "danger";
  if (status === "Retry available" || status === "Needs review" || status === "Reporting pending") return "warning";
  return "neutral";
}

export function buildPhase2AuditEvents(data: Phase2AccountingPrototypeData, deviceData: Phase2DevicePrototypeData): Phase2AuditEvent[] {
  const events: Phase2AuditEvent[] = [];

  for (const invoice of data.invoices) {
    const status = getPhase2OperationalStatus(invoice, data.submissionEvents);
    events.push({
      id: `audit-document-${invoice.id}`,
      occurredAt: invoice.issuedAt ? new Date(invoice.issuedAt).toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" }) : invoice.issueDate,
      actor: invoice.documentStatus === "Draft" ? "User" : "System",
      category: "Document",
      action: invoice.documentStatus === "Draft" ? "Document draft created" : invoice.type === "Credit Note" || invoice.type === "Debit Note" ? `${invoice.type} issued` : `${invoice.profile} invoice issued`,
      detail: `${invoice.type} · ${invoice.profile} · ${invoice.submissionAction}. Current operational state: ${status}.`,
      target: invoice.id,
      status,
      tone: invoiceTone(invoice, data.submissionEvents),
      targetKind: "invoice",
      invoiceId: invoice.id,
      evidenceCount: eventEvidenceCount(invoice, data.submissionEvents),
    });

    if (invoice.relatedInvoiceId) {
      events.push({
        id: `audit-relationship-${invoice.id}`,
        occurredAt: invoice.issueDate,
        actor: "System",
        category: "Relationship",
        action: `${invoice.type} linked to source invoice`,
        detail: `${invoice.id} is permanently related to ${invoice.relatedInvoiceId}.`,
        target: invoice.id,
        status: "Linked",
        tone: "neutral",
        targetKind: "invoice",
        invoiceId: invoice.id,
        evidenceCount: eventEvidenceCount(invoice, data.submissionEvents),
      });
    }

    for (const record of invoice.adjustmentEvidence ?? []) {
      events.push({
        id: `audit-evidence-${invoice.id}-${record.id}`,
        occurredAt: record.retainedAt ?? record.uploadedAt,
        actor: record.uploadedBy,
        category: "Evidence",
        action: record.retentionScope === "Issuance snapshot" ? "Business evidence frozen with note" : "Post-issuance audit evidence retained",
        detail: `${record.category} · ${record.title}${record.referenceNumber ? ` · Ref ${record.referenceNumber}` : ""}. Scope: ${record.retentionScope}.`,
        target: invoice.id,
        status: record.retentionScope,
        tone: "neutral",
        targetKind: "invoice",
        invoiceId: invoice.id,
        evidenceCount: eventEvidenceCount(invoice, data.submissionEvents),
      });
    }
  }

  for (const event of data.submissionEvents) {
    const invoice = data.invoices.find((item) => item.id === event.invoiceId);
    const isAttempt = event.action === "Clearance" || event.action === "Reporting";
    const category: Phase2AuditCategory = isAttempt
      ? "Submission"
      : event.action === "Validation"
        ? "Validation"
        : event.action === "Delivery"
          ? "Delivery"
          : "Accounting";
    events.push({
      id: `audit-${event.id}`,
      occurredAt: event.occurredAt,
      actor: "System",
      category,
      action: isAttempt ? `${event.action} · ${event.status}` : `${event.action} · ${event.status}`,
      detail: event.detail,
      target: event.invoiceId,
      status: event.status,
      tone: event.tone,
      targetKind: isAttempt ? "attempt" : "invoice",
      invoiceId: event.invoiceId,
      submissionEventId: isAttempt ? event.id : undefined,
      evidenceCount: eventEvidenceCount(invoice, data.submissionEvents),
    });
  }

  for (const event of deviceData.auditEvents) {
    const device = deviceData.devices.find((item) => item.id === event.deviceId);
    const credentialEvent = /credential/i.test(event.action);
    events.push({
      id: `audit-${event.id}`,
      occurredAt: event.occurredAt,
      actor: event.actor,
      category: credentialEvent ? "Credential" : "Device",
      action: event.action,
      detail: event.detail,
      target: device ? `${device.name} · ${device.id}` : event.deviceId,
      status: device?.status ?? "Recorded",
      tone: event.status,
      targetKind: "device",
      deviceId: event.deviceId,
      evidenceCount: deviceData.auditEvents.filter((item) => item.deviceId === event.deviceId).length,
    });
  }

  return events.sort((left, right) => parsePhase2AuditDate(right.occurredAt).getTime() - parsePhase2AuditDate(left.occurredAt).getTime());
}

export function getPhase2EvidenceIndex(data: Phase2AccountingPrototypeData, invoiceId: string) {
  const invoice = data.invoices.find((item) => item.id === invoiceId);
  return invoice ? evidenceIndex(invoice, data.submissionEvents) : [];
}

export function buildPhase2AuditPackage(data: Phase2AccountingPrototypeData, deviceData: Phase2DevicePrototypeData, invoiceId: string) {
  const invoice = data.invoices.find((item) => item.id === invoiceId);
  if (!invoice) return undefined;
  const relatedDocuments = data.invoices.filter((item) => item.relatedInvoiceId === invoice.id || item.id === invoice.relatedInvoiceId);
  const submissionEvents = data.submissionEvents.filter((item) => item.invoiceId === invoice.id);
  const activeDevice = deviceData.devices.find((item) => item.status === "Active" && item.productionEnabled) ?? deviceData.devices[0];
  const evidence = evidenceIndex(invoice, data.submissionEvents);
  return {
    packageVersion: "1.1",
    packageId: stableId(`${invoice.id}:${submissionEvents.map((event) => event.id).join(":")}:${evidence.map((item) => item.id).join(":")}`),
    generatedAt: new Date().toISOString(),
    document: { ...invoice, operationalStatus: getPhase2OperationalStatus(invoice, data.submissionEvents) },
    submissionEvents,
    relatedDocuments,
    submissionContexts: submissionEvents
      .filter((event) => event.action === "Clearance" || event.action === "Reporting")
      .map((event) => ({
        eventId: event.id,
        attempt: event.attempt ?? 1,
        operation: event.action,
        context: event.submissionContext ?? (activeDevice ? {
          environment: "Production" as const,
          deviceId: activeDevice.id,
          deviceName: activeDevice.name,
          credentialSuffix: activeDevice.credential?.suffix ?? "—",
          credentialStatus: activeDevice.credential?.status ?? "Unavailable",
        } : undefined),
      })),
    evidence,
    customerDeliveryHistory: invoice.customerDeliveryHistory ?? [],
    retention: {
      state: "Read-only",
      note: "Authoritative audit records and original compliance evidence must remain immutable after issuance.",
    },
  };
}

export function buildPhase2DeviceAuditPackage(deviceData: Phase2DevicePrototypeData, deviceId: string) {
  const device = deviceData.devices.find((item) => item.id === deviceId);
  if (!device) return undefined;
  const auditEvents = deviceData.auditEvents.filter((event) => event.deviceId === deviceId);
  return {
    packageVersion: "1.0",
    packageId: stableId(`${deviceId}:${auditEvents.map((event) => event.id).join(":")}:${device.credential?.id ?? "no-credential"}`),
    generatedAt: new Date().toISOString(),
    device: {
      ...device,
      credential: device.credential ? {
        id: device.credential.id,
        suffix: device.credential.suffix,
        status: device.credential.status,
        issuedAt: device.credential.issuedAt,
        expiresAt: device.credential.expiresAt,
        previousCredentialId: device.credential.previousCredentialId,
      } : undefined,
    },
    auditEvents,
    retention: {
      state: "Read-only",
      note: "Private keys, OTPs and secret credential material are intentionally excluded from the audit package.",
    },
  };
}

export function exportPhase2AuditCsv(events: Phase2AuditEvent[]) {
  const escape = (value: unknown) => `"${String(value ?? "").replaceAll('"', '""')}"`;
  const header = ["Time", "Actor", "Category", "Event", "Target", "Status", "Evidence count"];
  const rows = events.map((event) => [event.occurredAt, event.actor, event.category, event.action, event.target, event.status, event.evidenceCount]);
  return [header, ...rows].map((row) => row.map(escape).join(",")).join("\n");
}

export function parsePhase2AuditDate(value: string, now = new Date()) {
  const clean = value.trim();
  if (/^just now$/i.test(clean)) return now;
  if (!/^(today|yesterday)\b/i.test(clean) && !clean.includes("·")) {
    const direct = new Date(clean);
    if (!Number.isNaN(direct.getTime())) return direct;
  }
  const [datePart, timePart] = clean.split("·").map((item) => item.trim());
  const time = timePart && /^\d{1,2}:\d{2}$/.test(timePart) ? timePart : "12:00";
  const withTime = (date: Date) => {
    const [hour, minute] = time.split(":").map(Number);
    date.setHours(hour, minute, 0, 0);
    return date;
  };
  if (/^today$/i.test(datePart)) return withTime(new Date(now));
  if (/^yesterday$/i.test(datePart)) {
    const date = new Date(now);
    date.setDate(date.getDate() - 1);
    return withTime(date);
  }
  const parsed = new Date(`${datePart} ${now.getFullYear()} ${time}`);
  if (!Number.isNaN(parsed.getTime()) && !/\d{4}/.test(datePart)) return parsed;
  const full = new Date(`${datePart} ${time}`);
  return Number.isNaN(full.getTime()) ? new Date(0) : full;
}
