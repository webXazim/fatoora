export type Phase2ExternalIntegrationKind = "POS" | "ERP" | "E-commerce" | "Custom API";
export type Phase2ExternalIntegrationStatus = "Active" | "Degraded" | "Paused" | "Draft" | "Revoked";
export type Phase2WebhookDeliveryStatus = "Delivered" | "Retrying" | "Failed";

export type Phase2ExternalIntegration = {
  id: string;
  name: string;
  kind: Phase2ExternalIntegrationKind;
  status: Phase2ExternalIntegrationStatus;
  sourceSystem: string;
  clientIdMasked: string;
  credentialFingerprint: string;
  authMode: "OAuth 2.0 client credentials" | "Signed API key";
  allowedBranchIds: string[];
  allowedEgsIds: string[];
  idempotencyRequired: boolean;
  webhookEnabled: boolean;
  webhookDestinationMasked?: string;
  lastInboundAt?: string;
  lastSuccessAt?: string;
  lastFailureAt?: string;
  createdAt: string;
  createdBy: string;
  rotationRequestedAt?: string;
  revision?: number;
  autoSubmit?: boolean;
};

export type Phase2IntegrationDelivery = {
  id: string;
  integrationId: string;
  direction: "Inbound invoice" | "Outbound webhook";
  reference: string;
  status: Phase2WebhookDeliveryStatus;
  occurredAt: string;
  httpStatus?: number;
  attempts: number;
  idempotencyKeyMasked: string;
  detail: string;
};


export type Phase2IntegrationAuditEvent = {
  id: string;
  integrationId: string;
  action: "Created" | "Updated" | "Paused" | "Resumed" | "Credential rotation requested" | "Revoked";
  detail: string;
  occurredAt: string;
  actor: string;
};

export type Phase2IntegrationState = {
  integrations: Phase2ExternalIntegration[];
  deliveries: Phase2IntegrationDelivery[];
  auditEvents: Phase2IntegrationAuditEvent[];
};

const STORAGE_KEY = "a2docs.prototype.zatca.externalIntegrations.v1";
function storageKey(businessId = "a2tdev") { return `${STORAGE_KEY}.${businessId || "a2tdev"}`; }

export function createPhase2IntegrationState(): Phase2IntegrationState {
  return {
    integrations: [
      {
        id: "int-pos-riyadh",
        name: "Riyadh Retail POS",
        kind: "POS",
        status: "Active",
        sourceSystem: "Retail POS production",
        clientIdMasked: "cli_••••••7K3M",
        credentialFingerprint: "SHA256:7a:8f:••:91",
        authMode: "Signed API key",
        allowedBranchIds: ["branch-a2-ruh"],
        allowedEgsIds: ["EGS-RUH-01"],
        idempotencyRequired: true,
        webhookEnabled: true,
        webhookDestinationMasked: "https://pos.example.sa/hooks/zatca/••••",
        lastInboundAt: "25 Aug 2026 · 14:31",
        lastSuccessAt: "25 Aug 2026 · 14:31",
        createdAt: "04 Jul 2026 · 10:20",
        createdBy: "Abdul Azeem",
      },
      {
        id: "int-erp-finance",
        name: "Finance ERP Bridge",
        kind: "ERP",
        status: "Degraded",
        sourceSystem: "ERP invoice connector",
        clientIdMasked: "cli_••••••2F8Q",
        credentialFingerprint: "SHA256:aa:42:••:0d",
        authMode: "OAuth 2.0 client credentials",
        allowedBranchIds: ["branch-a2-ruh"],
        allowedEgsIds: [],
        idempotencyRequired: true,
        webhookEnabled: true,
        webhookDestinationMasked: "https://erp.example.sa/events/••••",
        lastInboundAt: "25 Aug 2026 · 13:48",
        lastSuccessAt: "25 Aug 2026 · 13:42",
        lastFailureAt: "25 Aug 2026 · 13:48",
        createdAt: "11 Jul 2026 · 09:10",
        createdBy: "Abdul Azeem",
      },
      {
        id: "int-shop",
        name: "Online Store",
        kind: "E-commerce",
        status: "Paused",
        sourceSystem: "Commerce checkout",
        clientIdMasked: "cli_••••••9L2D",
        credentialFingerprint: "SHA256:40:bc:••:72",
        authMode: "Signed API key",
        allowedBranchIds: ["branch-a2-ruh"],
        allowedEgsIds: [],
        idempotencyRequired: true,
        webhookEnabled: false,
        lastInboundAt: "22 Aug 2026 · 19:03",
        lastSuccessAt: "22 Aug 2026 · 19:03",
        createdAt: "02 Aug 2026 · 15:50",
        createdBy: "Abdul Azeem",
      },
    ],
    deliveries: [
      { id: "dlv-1001", integrationId: "int-pos-riyadh", direction: "Inbound invoice", reference: "POS-845127", status: "Delivered", occurredAt: "25 Aug 2026 · 14:31", httpStatus: 202, attempts: 1, idempotencyKeyMasked: "idem_••••19ac", detail: "Accepted once and queued for Simplified issuance processing." },
      { id: "dlv-1002", integrationId: "int-pos-riyadh", direction: "Outbound webhook", reference: "INV-B2C-2026-00412", status: "Delivered", occurredAt: "25 Aug 2026 · 14:31", httpStatus: 200, attempts: 1, idempotencyKeyMasked: "evt_••••04f1", detail: "Issued-document status callback delivered to source system." },
      { id: "dlv-1003", integrationId: "int-erp-finance", direction: "Outbound webhook", reference: "INV-B2B-2026-00184", status: "Retrying", occurredAt: "25 Aug 2026 · 13:48", httpStatus: 503, attempts: 3, idempotencyKeyMasked: "evt_••••c901", detail: "Destination unavailable. Retained event is scheduled for safe retry." },
      { id: "dlv-1004", integrationId: "int-erp-finance", direction: "Inbound invoice", reference: "ERP-SI-009241", status: "Delivered", occurredAt: "25 Aug 2026 · 13:42", httpStatus: 202, attempts: 1, idempotencyKeyMasked: "idem_••••f721", detail: "Accepted with branch scope validation and source reference retained." },
      { id: "dlv-1005", integrationId: "int-shop", direction: "Inbound invoice", reference: "WEB-55184", status: "Delivered", occurredAt: "22 Aug 2026 · 19:03", httpStatus: 202, attempts: 1, idempotencyKeyMasked: "idem_••••ab80", detail: "Accepted before the integration was paused." },
    ],
    auditEvents: [
      { id: "int-audit-1001", integrationId: "int-pos-riyadh", action: "Created", detail: "POS client created with Riyadh branch and EGS scope.", occurredAt: "04 Jul 2026 · 10:20", actor: "Abdul Azeem" },
      { id: "int-audit-1002", integrationId: "int-erp-finance", action: "Updated", detail: "ERP webhook callback and branch scope reviewed.", occurredAt: "20 Aug 2026 · 09:12", actor: "Abdul Azeem" },
      { id: "int-audit-1003", integrationId: "int-shop", action: "Paused", detail: "Commerce ingress paused; retained client identity and delivery history were preserved.", occurredAt: "22 Aug 2026 · 19:10", actor: "Abdul Azeem" },
    ],
  };
}

export function loadPhase2IntegrationState(businessId = "a2tdev"): Phase2IntegrationState {
  const fallback = createPhase2IntegrationState();
  if (typeof window === "undefined") return fallback;
  try {
    const parsed = JSON.parse(window.localStorage.getItem(storageKey(businessId)) || "null") as Phase2IntegrationState | null;
    if (!parsed || !Array.isArray(parsed.integrations) || !Array.isArray(parsed.deliveries)) return fallback;
    const parsedAudit = (parsed as Partial<Phase2IntegrationState>).auditEvents;
    return { ...parsed, auditEvents: Array.isArray(parsedAudit) ? parsedAudit : fallback.auditEvents };
  } catch {
    return fallback;
  }
}

export function persistPhase2IntegrationState(state: Phase2IntegrationState, businessId = "a2tdev") {
  if (typeof window === "undefined") return;
  window.localStorage.setItem(storageKey(businessId), JSON.stringify(state));
}
