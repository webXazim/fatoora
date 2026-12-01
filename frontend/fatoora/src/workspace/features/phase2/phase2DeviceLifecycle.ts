export type Phase2DeviceStatus = "Active" | "Verification required" | "Production unavailable" | "Retired";
export type Phase2CredentialStatus = "Active" | "Renewal due" | "Revoked" | "Expired" | "Pending";
export type Phase2ComplianceAccessStatus = "Not issued" | "Active" | "Revoked";

export type Phase2Credential = {
  id: string;
  suffix: string;
  status: Phase2CredentialStatus;
  issuedAt: string;
  expiresAt?: string;
  previousCredentialId?: string;
};

export type Phase2ComplianceAccess = {
  status: Phase2ComplianceAccessStatus;
  issuedAt?: string;
  lastCheckedAt?: string;
};

export type Phase2InvoicingDevice = {
  id: string;
  name: string;
  branchId: string;
  branch: string;
  location: string;
  status: Phase2DeviceStatus;
  verification: "Verified" | "Required";
  productionEnabled: boolean;
  compliancePassed: boolean;
  complianceAccess?: Phase2ComplianceAccess;
  credential?: Phase2Credential;
  lastZatcaSuccess?: string;
  sequence?: {
    lastInvoiceCounterValue: number;
    lastInvoiceHashSuffix: string;
  };
  createdAt: string;
};

export type Phase2DeviceAuditEvent = {
  id: string;
  deviceId: string;
  action: string;
  status: "success" | "warning" | "danger" | "neutral";
  occurredAt: string;
  actor: string;
  detail: string;
};

export type Phase2DevicePrototypeData = {
  devices: Phase2InvoicingDevice[];
  auditEvents: Phase2DeviceAuditEvent[];
};

export type Phase2DeviceLifecycleStage = {
  key: "otp" | "compliance-csid" | "compliance-checks" | "production-csid" | "active" | "retired";
  label: string;
  detail: string;
  tone: "success" | "warning" | "danger" | "neutral";
};

const TODAY = "2026-08-22";

export function createPhase2DevicePrototypeData(businessId = "a2tdev"): Phase2DevicePrototypeData {
  const northstar = businessId === "northstar";
  const mainId = northstar ? "EGS-NS-RUH-01" : "EGS-RUH-01";
  const onboardingId = northstar ? "EGS-NS-RUH-02" : "EGS-RUH-02";
  const legacyId = northstar ? "EGS-NS-RUH-LEGACY" : "EGS-RUH-LEGACY";
  const branchId = northstar ? "branch-ns-ruh" : "branch-a2-ruh";

  return {
    devices: [
      {
        id: mainId,
        name: northstar ? "Northstar ERP" : "Main ERP",
        branchId,
        branch: "Riyadh Head Office",
        location: "Riyadh",
        status: "Active",
        verification: "Verified",
        productionEnabled: true,
        compliancePassed: true,
        complianceAccess: {
          status: "Active",
          issuedAt: "2025-09-18",
          lastCheckedAt: "2025-09-18",
        },
        credential: {
          id: "PCSID-RUH-2025-01",
          suffix: "8C31",
          status: "Renewal due",
          issuedAt: "2025-09-18",
          expiresAt: "2026-09-18",
        },
        lastZatcaSuccess: "22 Aug 2026 · 15:41",
        sequence: { lastInvoiceCounterValue: 184, lastInvoiceHashSuffix: "8E49D13A" },
        createdAt: "2025-09-18",
      },
      {
        id: onboardingId,
        name: "Riyadh POS 02",
        branchId,
        branch: "Riyadh Head Office",
        location: "Riyadh",
        status: "Verification required",
        verification: "Required",
        productionEnabled: false,
        compliancePassed: false,
        complianceAccess: { status: "Not issued" },
        sequence: { lastInvoiceCounterValue: 0, lastInvoiceHashSuffix: "00000000" },
        createdAt: "22 Aug 2026",
      },
      {
        id: legacyId,
        name: "Legacy ERP",
        branchId,
        branch: "Riyadh Head Office",
        location: "Riyadh",
        status: "Retired",
        verification: "Verified",
        productionEnabled: false,
        compliancePassed: true,
        complianceAccess: {
          status: "Revoked",
          issuedAt: "2024-09-12",
          lastCheckedAt: "2024-09-12",
        },
        credential: {
          id: "PCSID-RUH-2024-01",
          suffix: "1A04",
          status: "Revoked",
          issuedAt: "2024-09-12",
          expiresAt: "2025-09-12",
        },
        lastZatcaSuccess: "17 Sep 2025 · 18:05",
        sequence: { lastInvoiceCounterValue: 73, lastInvoiceHashSuffix: "31AD70C8" },
        createdAt: "2024-09-12",
      },
    ],
    auditEvents: [
      { id: "dev-audit-1", deviceId: mainId, action: "Production CSID activated", status: "success", occurredAt: "18 Sep 2025 · 09:42", actor: "Administrator", detail: "Production access activated after the required compliance checks completed." },
      { id: "dev-audit-2", deviceId: mainId, action: "Compliance checks passed", status: "success", occurredAt: "18 Sep 2025 · 09:36", actor: "System", detail: "Applicable standard and simplified document compliance scenarios passed for this EGS unit." },
      { id: "dev-audit-3", deviceId: mainId, action: "Compliance CSID issued", status: "success", occurredAt: "18 Sep 2025 · 09:21", actor: "System", detail: "FATOORA onboarding OTP was accepted and compliance access was issued for this EGS unit." },
      { id: "dev-audit-4", deviceId: legacyId, action: "Invoicing unit retired", status: "neutral", occurredAt: "18 Sep 2025 · 08:58", actor: "Administrator", detail: "Legacy invoicing unit retired after replacement cutover." },
      { id: "dev-audit-5", deviceId: legacyId, action: "Production CSID revoked", status: "warning", occurredAt: "18 Sep 2025 · 08:52", actor: "Administrator", detail: "Production access was revoked before the legacy EGS unit was retired." },
    ],
  };
}

export function getActivePhase2Device(data: Phase2DevicePrototypeData) {
  return data.devices.find((device) => device.status === "Active" && device.productionEnabled && device.credential?.status !== "Revoked")
    ?? data.devices.find((device) => device.status !== "Retired")
    ?? data.devices[0];
}

export function getPhase2DeviceLifecycleStage(device?: Phase2InvoicingDevice): Phase2DeviceLifecycleStage {
  if (!device) return { key: "otp", label: "Not configured", detail: "Create an invoicing unit to begin onboarding.", tone: "neutral" };
  if (device.status === "Retired") return { key: "retired", label: "Retired", detail: "This unit is retained for historical audit only.", tone: "neutral" };
  if (device.verification !== "Verified") return { key: "otp", label: "FATOORA OTP", detail: "Enter the onboarding OTP to obtain Compliance CSID access.", tone: "warning" };
  if (device.complianceAccess?.status !== "Active") return { key: "compliance-csid", label: "Compliance CSID", detail: "Compliance access is not active for this unit.", tone: "warning" };
  if (!device.compliancePassed) return { key: "compliance-checks", label: "Compliance checks", detail: "Complete the applicable invoice and note compliance scenarios.", tone: "warning" };
  if (!device.productionEnabled || !device.credential || device.credential.status === "Revoked") return { key: "production-csid", label: "Production CSID", detail: device.credential?.status === "Revoked" ? "Production access was revoked and must be renewed before submission." : "Compliance is complete. Request production access for this unit.", tone: device.credential?.status === "Revoked" ? "danger" : "warning" };
  return { key: "active", label: "Production active", detail: "This EGS unit can submit applicable Phase 2 documents to ZATCA.", tone: device.credential.status === "Renewal due" ? "warning" : "success" };
}

export function formatPhase2DeviceDate(value?: string) {
  if (!value || value === "—") return "—";
  const parsed = new Date(`${value}T12:00:00`);
  if (Number.isNaN(parsed.getTime())) return value;
  return parsed.toLocaleDateString("en-GB", { day: "numeric", month: "short", year: "numeric" });
}

export function credentialDaysRemaining(device: Phase2InvoicingDevice, now = new Date()) {
  if (!device.credential?.expiresAt) return undefined;
  const parsed = new Date(`${device.credential.expiresAt}T23:59:59`);
  if (Number.isNaN(parsed.getTime())) return undefined;
  return Math.ceil((parsed.getTime() - now.getTime()) / 86_400_000);
}

export function getCredentialHealth(device?: Phase2InvoicingDevice, now = new Date()) {
  if (device?.credential?.status === "Revoked") return { label: "Revoked", tone: "danger" as const, detail: "Production CSID has been revoked." };
  if (!device?.credential || !device.productionEnabled) return { label: "Not issued", tone: "neutral" as const, detail: "Production CSID has not been issued for this unit." };
  const days = credentialDaysRemaining(device, now);
  if (device.credential.status === "Renewal due" || (typeof days === "number" && days <= 30)) {
    return { label: "Renewal due", tone: "warning" as const, detail: typeof days === "number" ? `${Math.max(days, 0)} days remaining` : "Renewal is recommended." };
  }
  return { label: "Active", tone: "success" as const, detail: typeof days === "number" ? `${days} days remaining` : "Production CSID active" };
}

function auditId(prefix: string) {
  return `${prefix}-${Date.now()}`;
}

export function addPhase2Device(data: Phase2DevicePrototypeData, input: { name: string; branchId: string; branch: string; location: string }) {
  const sequence = data.devices.length + 1;
  const device: Phase2InvoicingDevice = {
    id: `EGS-${input.location.slice(0, 3).toUpperCase()}-${String(sequence).padStart(2, "0")}`,
    name: input.name.trim(),
    branchId: input.branchId,
    branch: input.branch,
    location: input.location.trim(),
    status: "Verification required",
    verification: "Required",
    productionEnabled: false,
    compliancePassed: false,
    complianceAccess: { status: "Not issued" },
    sequence: { lastInvoiceCounterValue: 0, lastInvoiceHashSuffix: "00000000" },
    createdAt: "Just now",
  };
  return {
    data: {
      devices: [device, ...data.devices],
      auditEvents: [{ id: auditId("dev-create"), deviceId: device.id, action: "Invoicing unit created", status: "neutral" as const, occurredAt: "Just now", actor: "Administrator", detail: "EGS unit created and awaiting its FATOORA onboarding OTP." }, ...data.auditEvents],
    },
    device,
  };
}

export function verifyPhase2Device(data: Phase2DevicePrototypeData, deviceId: string) {
  return {
    ...data,
    devices: data.devices.map((device) => device.id === deviceId ? {
      ...device,
      verification: "Verified" as const,
      status: "Production unavailable" as const,
      compliancePassed: false,
      complianceAccess: { status: "Active" as const, issuedAt: TODAY },
    } : device),
    auditEvents: [{ id: auditId("compliance-csid"), deviceId, action: "Compliance CSID issued", status: "success" as const, occurredAt: "Just now", actor: "System", detail: "FATOORA OTP verification completed and compliance access was issued for this EGS unit." }, ...data.auditEvents],
  };
}

export function completePhase2DeviceCompliance(data: Phase2DevicePrototypeData, deviceId: string) {
  return {
    ...data,
    devices: data.devices.map((device) => device.id === deviceId ? {
      ...device,
      compliancePassed: true,
      complianceAccess: {
        status: "Active" as const,
        issuedAt: device.complianceAccess?.issuedAt ?? TODAY,
        lastCheckedAt: TODAY,
      },
    } : device),
    auditEvents: [{ id: auditId("dev-compliance"), deviceId, action: "Compliance checks passed", status: "success" as const, occurredAt: "Just now", actor: "System", detail: "All applicable standard and simplified invoice/note compliance scenarios passed for this EGS unit." }, ...data.auditEvents],
  };
}

export function activatePhase2ProductionCredential(data: Phase2DevicePrototypeData, deviceId: string) {
  const suffix = String((Date.now() % 9000) + 1000);
  return {
    ...data,
    devices: data.devices.map((device) => {
      if (device.id !== deviceId || device.status === "Retired" || device.verification !== "Verified" || !device.compliancePassed) return device;
      return {
        ...device,
        status: "Active" as const,
        productionEnabled: true,
        credential: {
          id: `PCSID-${device.id}-${Date.now()}`,
          suffix,
          status: "Active" as const,
          issuedAt: TODAY,
          expiresAt: "2027-08-22",
          previousCredentialId: device.credential?.id,
        },
      };
    }),
    auditEvents: [{ id: auditId("production-csid"), deviceId, action: "Production CSID activated", status: "success" as const, occurredAt: "Just now", actor: "System", detail: "Production access was issued after successful compliance onboarding and checks." }, ...data.auditEvents],
  };
}

export function renewPhase2Credential(data: Phase2DevicePrototypeData, deviceId: string) {
  const suffix = String((Date.now() % 9000) + 1000);
  const previous = data.devices.find((device) => device.id === deviceId)?.credential?.id;
  return {
    ...data,
    devices: data.devices.map((device) => {
      if (device.id !== deviceId || device.status === "Retired") return device;
      return {
        ...device,
        verification: "Verified" as const,
        compliancePassed: true,
        complianceAccess: {
          status: "Active" as const,
          issuedAt: device.complianceAccess?.issuedAt ?? TODAY,
          lastCheckedAt: TODAY,
        },
        status: "Active" as const,
        productionEnabled: true,
        credential: {
          id: `PCSID-${device.id}-${Date.now()}`,
          suffix,
          status: "Active" as const,
          issuedAt: TODAY,
          expiresAt: "2027-08-22",
          previousCredentialId: previous,
        },
      };
    }),
    auditEvents: [
      { id: auditId("cred-renew"), deviceId, action: "New Production CSID activated", status: "success" as const, occurredAt: "Just now", actor: "System", detail: "Renewal completed after OTP verification and the required compliance checks. The previous Production CSID was replaced." },
      { id: auditId("cred-renew-checks"), deviceId, action: "Renewal compliance checks passed", status: "success" as const, occurredAt: "Just now", actor: "System", detail: "Required renewal compliance checks completed before the new Production CSID became active." },
      ...data.auditEvents,
    ],
  };
}

export function revokePhase2Credential(data: Phase2DevicePrototypeData, deviceId: string, reason = "", actor = "Administrator") {
  return {
    ...data,
    devices: data.devices.map((device) => device.id === deviceId ? {
      ...device,
      status: "Production unavailable" as const,
      productionEnabled: false,
      credential: device.credential ? { ...device.credential, status: "Revoked" as const } : device.credential,
    } : device),
    auditEvents: [{ id: auditId("cred-revoke"), deviceId, action: "Production CSID revoked", status: "warning" as const, occurredAt: "Just now", actor, detail: reason.trim() ? `Production access revoked. Reason: ${reason.trim()}` : "Production access revoked. This EGS unit cannot submit until a new Production CSID is issued." }, ...data.auditEvents],
  };
}

export function retirePhase2Device(data: Phase2DevicePrototypeData, deviceId: string, reason = "", actor = "Administrator") {
  return {
    ...data,
    devices: data.devices.map((device) => device.id === deviceId ? { ...device, status: "Retired" as const, productionEnabled: false } : device),
    auditEvents: [{ id: auditId("dev-retire"), deviceId, action: "Invoicing unit retired", status: "neutral" as const, occurredAt: "Just now", actor, detail: reason.trim() ? `The EGS unit was retired and remains available for invoice, credential and audit history. Reason: ${reason.trim()}` : "The EGS unit was retired and remains available for invoice, credential and audit history." }, ...data.auditEvents],
  };
}

export function reassignPhase2DeviceBranch(data: Phase2DevicePrototypeData, deviceId: string, input: { branchId: string; branch: string; location: string }, actor = "Administrator") {
  const current = data.devices.find((device) => device.id === deviceId);
  if (!current || current.status === "Retired" || current.productionEnabled || current.credential?.status === "Active" || current.credential?.status === "Renewal due") return data;
  if (current.branchId === input.branchId) return data;
  return {
    ...data,
    devices: data.devices.map((device) => device.id === deviceId ? { ...device, branchId: input.branchId, branch: input.branch, location: input.location } : device),
    auditEvents: [{ id: auditId("dev-branch"), deviceId, action: "Issuing branch reassigned", status: "neutral" as const, occurredAt: "Just now", actor, detail: `The not-yet-production EGS unit was reassigned from ${current.branch} to ${input.branch}. Production-enabled units require replacement instead of silent reassignment.` }, ...data.auditEvents],
  };
}


export type Phase2SequenceReservation = {
  documentUuid: string;
  invoiceCounterValue: number;
  previousInvoiceHashSuffix: string;
  invoiceHashSuffix: string;
};

function stableSequenceSuffix(seed: string) {
  let hash = 2166136261;
  for (let index = 0; index < seed.length; index += 1) {
    hash ^= seed.charCodeAt(index);
    hash = Math.imul(hash, 16777619);
  }
  return Math.abs(hash >>> 0).toString(16).toUpperCase().padStart(8, "0").slice(-8);
}

function prototypeUuid(seed: string) {
  const parts = [0, 1, 2, 3].map((index) => stableSequenceSuffix(`${seed}:${index}`));
  return `${parts[0]}-${parts[1].slice(0, 4)}-4${parts[1].slice(5, 8)}-8${parts[2].slice(1, 4)}-${parts[2].slice(4)}${parts[3]}`.slice(0, 36).toLowerCase();
}

/**
 * Prototype-only representation of the production issuance lock. The backend must
 * reserve ICV/PIH atomically on the EGS unit and calculate the real cryptographic
 * hashes from the canonical XML. The UI stores suffixes only for safe diagnostics.
 */
export function reservePhase2DeviceSequence(data: Phase2DevicePrototypeData, deviceId: string, seed: string) {
  const device = data.devices.find((item) => item.id === deviceId);
  if (!device) throw new Error("The issuing EGS unit was not found.");
  const previousInvoiceHashSuffix = device.sequence?.lastInvoiceHashSuffix ?? "00000000";
  const invoiceCounterValue = (device.sequence?.lastInvoiceCounterValue ?? 0) + 1;
  const invoiceHashSuffix = stableSequenceSuffix(`${deviceId}:${invoiceCounterValue}:${previousInvoiceHashSuffix}:${seed}`);
  const reservation: Phase2SequenceReservation = {
    documentUuid: prototypeUuid(`${deviceId}:${invoiceCounterValue}:${seed}`),
    invoiceCounterValue,
    previousInvoiceHashSuffix,
    invoiceHashSuffix,
  };
  return {
    reservation,
    data: {
      ...data,
      devices: data.devices.map((item) => item.id === deviceId ? { ...item, sequence: { lastInvoiceCounterValue: invoiceCounterValue, lastInvoiceHashSuffix: invoiceHashSuffix } } : item),
    },
  };
}
