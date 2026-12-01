import { getPhase2EvidenceIndex } from "./phase2Audit";
import { getPhase2OperationalStatus, getPhase2ReportingWindow, phase2OperationalTone, type Phase2OperationalStatus } from "./phase2EInvoicingStatus";
import { getPhase2IssuingBranch, type Phase2IssuingStructureData } from "./phase2IssuingStructure";
import type { Phase2DevicePrototypeData } from "./phase2DeviceLifecycle";
import { parsePrototypeDate } from "./selectors";
import type { Phase2AccountingPrototypeData, Phase2EInvoice, Phase2SubmissionEvent } from "./types";

export type Phase2ComplianceEvidenceState = "Complete" | "Recommended evidence missing" | "Evidence review" | "Draft";

export type Phase2ComplianceReportRow = {
  invoice: Phase2EInvoice;
  operationalStatus: Phase2OperationalStatus;
  tone: "success" | "warning" | "danger" | "neutral";
  branchId: string;
  branchName: string;
  deviceId: string;
  deviceName: string;
  attempts: number;
  warningCodes: string[];
  reportingWindow: string;
  reportingState: "Not applicable" | "Reported" | "Overdue" | "Pending";
  signedTaxable: number;
  signedVat: number;
  signedTotal: number;
  businessEvidenceCount: number;
  technicalEvidenceCount: number;
  deliveryEvidenceCount: number;
  evidenceCount: number;
  evidenceState: Phase2ComplianceEvidenceState;
  relationship: string;
  relatedCount: number;
};

export type Phase2ComplianceSummary = {
  documents: number;
  retainedDocuments: number;
  issuedDocuments: number;
  accepted: number;
  exceptions: number;
  warnings: number;
  reportingOverdue: number;
  evidenceComplete: number;
  taxable: number;
  vat: number;
  total: number;
};

function latestSubmissionContext(invoice: Phase2EInvoice, events: Phase2SubmissionEvent[]) {
  return events.find((event) => event.invoiceId === invoice.id && event.submissionContext)?.submissionContext;
}

function evidenceState(invoice: Phase2EInvoice, businessEvidenceCount: number, technicalEvidenceCount: number): Phase2ComplianceEvidenceState {
  if (invoice.documentStatus === "Draft") return "Draft";
  if (invoice.adjustmentEvidencePolicy === "Required internally" && businessEvidenceCount === 0) return "Evidence review";
  if (invoice.adjustmentEvidencePolicy === "Recommended" && businessEvidenceCount === 0) return "Recommended evidence missing";
  return technicalEvidenceCount >= 2 ? "Complete" : "Evidence review";
}

function relationshipLabel(invoice: Phase2EInvoice, allInvoices: Phase2EInvoice[]) {
  if (invoice.relatedInvoiceId) return `Adjusts ${invoice.relatedInvoiceId}`;
  const children = allInvoices.filter((item) => item.relatedInvoiceId === invoice.id);
  if (!children.length) return "Primary document";
  return `${children.length} linked note${children.length === 1 ? "" : "s"}`;
}

export function buildPhase2ComplianceRows(
  data: Phase2AccountingPrototypeData,
  deviceData: Phase2DevicePrototypeData,
  issuingStructure: Phase2IssuingStructureData,
  now = new Date(),
): Phase2ComplianceReportRow[] {
  return data.invoices.map((invoice) => {
    const context = invoice.finalizationContext ?? latestSubmissionContext(invoice, data.submissionEvents);
    const draftBranch = invoice.draftContext?.branchId;
    const branch = getPhase2IssuingBranch(issuingStructure, context?.branchId ?? draftBranch);
    const device = deviceData.devices.find((item) => item.id === (context?.deviceId ?? invoice.draftContext?.deviceId));
    const submissionEvents = data.submissionEvents.filter((event) => event.invoiceId === invoice.id && (event.action === "Clearance" || event.action === "Reporting"));
    const warningCodes = submissionEvents.flatMap((event) => event.warningCodes ?? []);
    const evidence = getPhase2EvidenceIndex(data, invoice.id);
    const businessEvidenceCount = evidence.filter((item) => item.kind === "business-evidence").length;
    const deliveryEvidenceCount = evidence.filter((item) => item.kind === "customer-delivery").length;
    const technicalEvidenceCount = evidence.filter((item) => item.kind !== "business-evidence" && item.kind !== "customer-delivery").length;
    const reportingWindow = getPhase2ReportingWindow(invoice, now);
    const sign = invoice.accountingSign ?? 1;
    const operationalStatus = getPhase2OperationalStatus(invoice, data.submissionEvents, now);
    return {
      invoice,
      operationalStatus,
      tone: phase2OperationalTone(operationalStatus),
      branchId: context?.branchId ?? branch?.id ?? "",
      branchName: context?.branchName ?? branch?.name ?? "Not resolved",
      deviceId: context?.deviceId ?? device?.id ?? "",
      deviceName: context?.deviceName ?? device?.name ?? "Not resolved",
      attempts: submissionEvents.length,
      warningCodes,
      reportingWindow: reportingWindow.detail,
      reportingState: reportingWindow.state,
      signedTaxable: invoice.taxable * sign,
      signedVat: invoice.vat * sign,
      signedTotal: invoice.total * sign,
      businessEvidenceCount,
      technicalEvidenceCount,
      deliveryEvidenceCount,
      evidenceCount: evidence.length,
      evidenceState: evidenceState(invoice, businessEvidenceCount, technicalEvidenceCount),
      relationship: relationshipLabel(invoice, data.invoices),
      relatedCount: data.invoices.filter((item) => item.relatedInvoiceId === invoice.id).length,
    };
  });
}

export function summarizePhase2ComplianceRows(rows: Phase2ComplianceReportRow[]): Phase2ComplianceSummary {
  const acceptedStatuses: Phase2OperationalStatus[] = ["Cleared", "Cleared with warning", "Reported", "Reported with warning"];
  const exceptionStatuses: Phase2OperationalStatus[] = ["Rejected", "Retry available", "Reporting overdue", "Needs review"];
  const retainedRows = rows.filter((row) => row.invoice.documentStatus !== "Draft");
  const issuedRows = rows.filter((row) => row.invoice.documentStatus === "Issued");
  return {
    documents: rows.length,
    retainedDocuments: retainedRows.length,
    issuedDocuments: issuedRows.length,
    accepted: rows.filter((row) => acceptedStatuses.includes(row.operationalStatus)).length,
    exceptions: rows.filter((row) => exceptionStatuses.includes(row.operationalStatus)).length,
    warnings: rows.filter((row) => row.operationalStatus === "Cleared with warning" || row.operationalStatus === "Reported with warning").length,
    reportingOverdue: rows.filter((row) => row.operationalStatus === "Reporting overdue").length,
    evidenceComplete: retainedRows.filter((row) => row.evidenceState === "Complete").length,
    taxable: issuedRows.reduce((sum, row) => sum + row.signedTaxable, 0),
    vat: issuedRows.reduce((sum, row) => sum + row.signedVat, 0),
    total: issuedRows.reduce((sum, row) => sum + row.signedTotal, 0),
  };
}

export function phase2ReportDateValue(value: string) {
  return parsePrototypeDate(value)?.getTime() ?? 0;
}

export function buildPhase2ComplianceEvidencePackage(
  data: Phase2AccountingPrototypeData,
  deviceData: Phase2DevicePrototypeData,
  issuingStructure: Phase2IssuingStructureData,
  rows: Phase2ComplianceReportRow[],
) {
  const summary = summarizePhase2ComplianceRows(rows);
  return {
    packageVersion: "1.0",
    packageType: "ZATCA Phase 2 compliance report evidence manifest",
    generatedAt: new Date().toISOString(),
    taxpayer: issuingStructure.taxpayer,
    summary,
    documents: rows.map((row) => ({
      documentId: row.invoice.id,
      type: row.invoice.type,
      profile: row.invoice.profile,
      issueDate: row.invoice.issueDate,
      party: row.invoice.party,
      branch: { id: row.branchId, name: row.branchName },
      egs: { id: row.deviceId, name: row.deviceName },
      operationalStatus: row.operationalStatus,
      submissionAction: row.invoice.submissionAction,
      attempts: row.attempts,
      warningCodes: row.warningCodes,
      relationship: row.relationship,
      values: { taxable: row.signedTaxable, vat: row.signedVat, total: row.signedTotal, currency: row.invoice.currency ?? "SAR" },
      evidenceState: row.evidenceState,
      evidence: getPhase2EvidenceIndex(data, row.invoice.id),
      customerDelivery: {
        current: row.invoice.customerDelivery ?? { status: "Available" },
        retainedHistory: row.invoice.customerDeliveryHistory ?? [],
      },
    })),
    invoicingUnits: deviceData.devices.map((device) => ({ id: device.id, name: device.name, branchId: device.branchId, status: device.status, productionEnabled: device.productionEnabled, credentialStatus: device.credential?.status ?? "Not issued" })),
    note: "Frontend prototype manifest only. Production services must assemble authoritative retained evidence files and enforce server-side export authorization.",
  };
}
