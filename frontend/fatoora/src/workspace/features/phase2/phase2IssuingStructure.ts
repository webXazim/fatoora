import { prototypeBusinesses } from "../../fixtures/businessManagement";

export type Phase2TaxpayerIdentity = {
  businessId: string;
  legalName: string;
  vatNumber: string;
  vatGroupNumber?: string;
  memberTin?: string;
  crNumber: string;
  country: string;
  currency: string;
  registeredAddress: string;
  status: "Confirmed" | "Needs review";
};

export type Phase2IssuingBranch = {
  id: string;
  code: string;
  name: string;
  sellerIdType: "CRN" | "MOM" | "MLS" | "700" | "SAG" | "OTH";
  sellerId: string;
  street: string;
  district: string;
  buildingNumber: string;
  postalCode: string;
  additionalNumber: string;
  city: string;
  countryCode: string;
  address: string;
  status: "Active" | "Inactive";
  isDefault?: boolean;
  createdAt?: string;
  updatedAt?: string;
  inactiveAt?: string;
  inactiveReason?: string;
};

export type Phase2BranchAuditEvent = {
  id: string;
  branchId: string;
  action: string;
  status: "success" | "warning" | "danger" | "neutral";
  occurredAt: string;
  actor: string;
  detail: string;
};

export type Phase2IssuingStructureData = {
  taxpayer: Phase2TaxpayerIdentity;
  branches: Phase2IssuingBranch[];
  branchAuditEvents: Phase2BranchAuditEvent[];
};

function profileFor(businessId: string) {
  return prototypeBusinesses.find((item) => item.id === businessId) ?? prototypeBusinesses[0]!;
}

function branchAuditId(prefix: string) {
  return `${prefix}-${Date.now()}`;
}

function event(branchId: string, action: string, detail: string, actor = "Administrator", status: Phase2BranchAuditEvent["status"] = "neutral"): Phase2BranchAuditEvent {
  return { id: branchAuditId("branch-audit"), branchId, action, detail, actor, status, occurredAt: "Just now" };
}

export function createPhase2IssuingStructureData(businessId = "a2tdev"): Phase2IssuingStructureData {
  const business = profileFor(businessId);
  const northstar = business.id === "northstar";
  const branches: Phase2IssuingBranch[] = northstar
    ? [
        { id: "branch-ns-ruh", code: "RUH-HQ", name: "Riyadh Head Office", sellerIdType: "CRN", sellerId: business.crNumber, street: "King Fahd Road", district: "Al Olaya", buildingNumber: "2841", postalCode: "12214", additionalNumber: "7312", city: "Riyadh", countryCode: "SA", address: "King Fahd Road, Al Olaya, Riyadh 12214", status: "Active", isDefault: true, createdAt: "18 Sep 2025", updatedAt: "18 Sep 2025" },
        { id: "branch-ns-jed", code: "JED-01", name: "Jeddah Operations", sellerIdType: "CRN", sellerId: "4030482117", street: "Prince Sultan Road", district: "Al Zahra", buildingNumber: "4268", postalCode: "23425", additionalNumber: "5814", city: "Jeddah", countryCode: "SA", address: "Prince Sultan Road, Al Zahra, Jeddah 23425", status: "Active", createdAt: "03 Feb 2026", updatedAt: "03 Feb 2026" },
      ]
    : [
        { id: "branch-a2-ruh", code: "RUH-HQ", name: "Riyadh Head Office", sellerIdType: "CRN", sellerId: business.crNumber, street: "King Abdullah Road", district: "Al Wurud", buildingNumber: "3860", postalCode: "12253", additionalNumber: "6021", city: "Riyadh", countryCode: "SA", address: "King Abdullah Road, Al Wurud, Riyadh 12253", status: "Active", isDefault: true, createdAt: "18 Sep 2025", updatedAt: "18 Sep 2025" },
        { id: "branch-a2-jed", code: "JED-01", name: "Jeddah Branch", sellerIdType: "CRN", sellerId: "4030519276", street: "Madinah Road", district: "Al Rawdah", buildingNumber: "4126", postalCode: "23434", additionalNumber: "7315", city: "Jeddah", countryCode: "SA", address: "Madinah Road, Al Rawdah, Jeddah 23434", status: "Active", createdAt: "12 Jan 2026", updatedAt: "12 Jan 2026" },
      ];
  return {
    taxpayer: {
      businessId: business.id,
      legalName: business.legalName,
      vatNumber: business.vatNumber,
      crNumber: business.crNumber,
      country: business.country,
      currency: business.currency,
      registeredAddress: northstar ? "King Fahd Road, Al Olaya, Riyadh 12214" : "King Abdullah Road, Al Wurud, Riyadh 12253",
      status: "Confirmed",
    },
    branches,
    branchAuditEvents: branches.map((branch, index) => ({
      id: `branch-seed-${business.id}-${index + 1}`,
      branchId: branch.id,
      action: index === 0 ? "Issuing branch confirmed" : "Issuing branch added",
      status: "success",
      occurredAt: branch.createdAt ?? "18 Sep 2025",
      actor: "Administrator",
      detail: `${branch.code} · ${branch.name} was retained as an issuing location for ${business.legalName}.`,
    })),
  };
}

function nextBranchId(data: Phase2IssuingStructureData) {
  const suffix = String(Date.now()).slice(-6);
  return `branch-${data.taxpayer.businessId}-${suffix}`;
}

export function addPhase2IssuingBranch(data: Phase2IssuingStructureData, input: Omit<Phase2IssuingBranch, "id" | "status">, actor = "Administrator") {
  const branch: Phase2IssuingBranch = { ...input, id: nextBranchId(data), status: "Active", createdAt: "Just now", updatedAt: "Just now" };
  return {
    ...data,
    branches: [...data.branches, branch],
    branchAuditEvents: [event(branch.id, "Issuing branch added", `${branch.code} · ${branch.name} was added with additional seller ID ${branch.sellerIdType} ${branch.sellerId}.`, actor, "success"), ...data.branchAuditEvents],
  };
}

export function updatePhase2IssuingBranch(data: Phase2IssuingStructureData, branchId: string, patch: Partial<Omit<Phase2IssuingBranch, "id">>, actor = "Administrator") {
  const current = data.branches.find((branch) => branch.id === branchId);
  if (!current) return data;
  const next = { ...current, ...patch, updatedAt: "Just now" };
  const identityChanged = current.code !== next.code || current.name !== next.name || current.sellerIdType !== next.sellerIdType || current.sellerId !== next.sellerId || current.address !== next.address;
  return {
    ...data,
    branches: data.branches.map((branch) => branch.id === branchId ? next : branch),
    branchAuditEvents: identityChanged
      ? [event(branchId, "Issuing branch updated", "Registered branch identity/address was updated for future issuance. Historical invoice seller snapshots remain unchanged.", actor, "neutral"), ...data.branchAuditEvents]
      : data.branchAuditEvents,
  };
}

export function setPhase2DefaultIssuingBranch(data: Phase2IssuingStructureData, branchId: string, actor = "Administrator") {
  const branch = data.branches.find((item) => item.id === branchId);
  if (!branch || branch.status !== "Active" || branch.isDefault) return data;
  return {
    ...data,
    branches: data.branches.map((item) => ({ ...item, isDefault: item.id === branchId, updatedAt: item.id === branchId ? "Just now" : item.updatedAt })),
    branchAuditEvents: [event(branchId, "Default issuing branch changed", `${branch.code} · ${branch.name} is now the default branch for new Phase 2 drafts.`, actor, "success"), ...data.branchAuditEvents],
  };
}

export function setPhase2IssuingBranchStatus(data: Phase2IssuingStructureData, branchId: string, status: Phase2IssuingBranch["status"], reason = "", actor = "Administrator") {
  const branch = data.branches.find((item) => item.id === branchId);
  if (!branch || branch.status === status) return data;
  const nextBranches = data.branches.map((item) => item.id === branchId ? {
    ...item,
    status,
    isDefault: status === "Inactive" ? false : item.isDefault,
    inactiveAt: status === "Inactive" ? "Just now" : undefined,
    inactiveReason: status === "Inactive" ? reason.trim() : undefined,
    updatedAt: "Just now",
  } : item);
  const needsDefault = status === "Inactive" && branch.isDefault;
  const fallback = needsDefault ? nextBranches.find((item) => item.id !== branchId && item.status === "Active") : undefined;
  const withDefault = fallback ? nextBranches.map((item) => item.id === fallback.id ? { ...item, isDefault: true } : item) : nextBranches;
  return {
    ...data,
    branches: withDefault,
    branchAuditEvents: [event(branchId, status === "Inactive" ? "Issuing branch inactivated" : "Issuing branch reactivated", status === "Inactive" ? `The branch was removed from future issuance selection. Reason: ${reason.trim() || "No reason supplied"}. Historical invoices remain linked to the retained branch snapshot.` : "The branch is available for future EGS assignment and invoice issuance again.", actor, status === "Inactive" ? "warning" : "success"), ...data.branchAuditEvents],
  };
}

export function getPhase2IssuingBranch(data: Phase2IssuingStructureData, branchId?: string) {
  return data.branches.find((branch) => branch.id === branchId) ?? data.branches.find((branch) => branch.isDefault) ?? data.branches[0];
}
