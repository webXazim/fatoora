export type BusinessSection = "profile" | "letterheads" | "users" | "roles" | "audit";

export type FatooraRoute = {
  documentEnvironment: "general" | "zatca";
  activeNav: string;
  businessAdministrationSection?: BusinessSection;
  activeBusinessId?: string;
  builderTypeId?: string;
  phase2DraftEnvironment?: "production" | "simulation" | "sandbox";
  phase2BuilderExistingInvoiceId?: string;
  phase2BuilderProfileId?: string;
  partyFormMode?: "create" | "edit";
  businessFormMode?: "create" | "edit";
  selectedPartyId?: string;
  selectedGeneralDocumentId?: string;
  selectedPhase2InvoiceId?: string;
  selectedPhase2SubmissionEventId?: string;
  selectedPhase2DeviceId?: string;
  selectedPhase2BranchId?: string;
};

const DEFAULT_ROUTE: FatooraRoute = {
  documentEnvironment: "general",
  activeNav: "overview",
};

const generalDocumentAliases: Record<string, string> = {
  register: "documents",
  parties: "parties",
  reports: "reports",
  numbering: "numbering",
  workflows: "workflows",
  audit: "audit",
  new: "new-document",
};

const generalDocumentPaths: Record<string, string> = {
  overview: "",
  documents: "register",
  parties: "parties",
  reports: "reports",
  numbering: "numbering",
  workflows: "workflows",
  audit: "audit",
  "new-document": "new",
};

const zatcaAliases: Record<string, string> = {
  "e-invoicing": "e-invoicing",
  "action-center": "action-center",
  "submission-operations": "submission-operations",
  setup: "setup",
  simulation: "zatca-simulation",
  "invoicing-units": "device-management",
  branches: "branch-management",
  "production-controls": "production-controls",
  integrations: "zatca-integrations",
  "compliance-reports": "compliance-reports",
  audit: "audit",
  new: "new-document",
};

const zatcaPaths: Record<string, string> = {
  overview: "",
  "e-invoicing": "e-invoicing",
  "action-center": "action-center",
  "submission-operations": "submission-operations",
  setup: "setup",
  "zatca-simulation": "simulation",
  "device-management": "invoicing-units",
  "branch-management": "branches",
  "production-controls": "production-controls",
  "zatca-integrations": "integrations",
  "compliance-reports": "compliance-reports",
  audit: "audit",
  "new-document": "new",
};

function decode(segment: string | undefined) {
  if (!segment) return "";
  try {
    return decodeURIComponent(segment);
  } catch {
    return segment;
  }
}

function encode(value: string | undefined) {
  return encodeURIComponent(value || "");
}

function normalizeBase(basePath = "") {
  if (!basePath || basePath === "/") return "";
  const prefixed = basePath.startsWith("/") ? basePath : `/${basePath}`;
  return prefixed.endsWith("/") ? prefixed.slice(0, -1) : prefixed;
}

function stripBase(pathname: string, basePath = "") {
  const base = normalizeBase(basePath);
  if (!base) return pathname || "/";
  if (pathname === base) return "/";
  if (pathname.startsWith(`${base}/`)) return pathname.slice(base.length) || "/";
  return pathname || "/";
}

function withBase(pathname: string, basePath = "") {
  const base = normalizeBase(basePath);
  return base ? `${base}${pathname === "/" ? "" : pathname}` : pathname;
}

function segmentsOf(pathname: string, basePath = "") {
  return stripBase(pathname, basePath).split("/").filter(Boolean).map(decode);
}

export function parseFatooraRoute(pathname: string, basePath = ""): FatooraRoute {
  const segments = segmentsOf(pathname, basePath);
  const [root, second, third, fourth, fifth, sixth] = segments;

  if (!root) return { ...DEFAULT_ROUTE };

  if (root === "phase-1" || root === "documents") {
    if (!second) return { ...DEFAULT_ROUTE };
    if (second === "register" && third) return { ...DEFAULT_ROUTE, activeNav: "document-detail", selectedGeneralDocumentId: third };
    if (second === "builder") {
      return { ...DEFAULT_ROUTE, activeNav: "builder", builderTypeId: third || "vat-invoice" };
    }
    if (second === "parties" && third === "new") {
      return { ...DEFAULT_ROUTE, activeNav: "party-form", partyFormMode: "create" };
    }
    if (second === "parties" && third && fourth === "edit") {
      return { ...DEFAULT_ROUTE, activeNav: "party-form", partyFormMode: "edit", selectedPartyId: third };
    }
    return { ...DEFAULT_ROUTE, activeNav: generalDocumentAliases[second] ?? "documents" };
  }

  if (root === "zatca") {
    const base: FatooraRoute = { ...DEFAULT_ROUTE, documentEnvironment: "zatca" };
    if (!second) return base;
    if (second === "e-invoicing" && third) {
      if (fourth === "edit") {
        return { ...base, activeNav: "builder", builderTypeId: "zatca-b2b", phase2BuilderExistingInvoiceId: third, selectedPhase2InvoiceId: third };
      }
      return { ...base, activeNav: "e-invoicing-detail", selectedPhase2InvoiceId: third };
    }
    if (second === "submissions" && third && fourth === "attempts") {
      return { ...base, activeNav: "submission-attempt", selectedPhase2InvoiceId: third, selectedPhase2SubmissionEventId: fifth && fifth !== "latest" ? fifth : "" };
    }
    if (second === "invoicing-units") {
      return { ...base, activeNav: "device-management", selectedPhase2DeviceId: third || undefined };
    }
    if (second === "branches") {
      return { ...base, activeNav: "branch-management", selectedPhase2BranchId: third || undefined };
    }
    if (second === "builder") {
      return { ...base, activeNav: "builder", builderTypeId: third || "zatca-b2b", phase2BuilderExistingInvoiceId: fourth || undefined };
    }
    if ((second === "simulation" || second === "sandbox") && third === "builder") {
      if (fifth === "unit" && sixth) return { ...base, activeNav: "builder", phase2DraftEnvironment: second, builderTypeId: fourth || "zatca-b2b", phase2BuilderProfileId: sixth };
      return { ...base, activeNav: "builder", phase2DraftEnvironment: second, builderTypeId: fourth || "zatca-b2b", phase2BuilderExistingInvoiceId: fifth || undefined };
    }
    if ((second === "simulation" || second === "sandbox") && third === "e-invoicing" && fourth) {
      return { ...base, activeNav: "e-invoicing-detail", phase2DraftEnvironment: second, selectedPhase2InvoiceId: fourth };
    }
    if ((second === "simulation" || second === "sandbox") && third === "submissions" && fourth && fifth === "attempts") {
      return { ...base, activeNav: "submission-attempt", phase2DraftEnvironment: second, selectedPhase2InvoiceId: fourth, selectedPhase2SubmissionEventId: sixth && sixth !== "latest" ? sixth : "" };
    }
    if (second === "sandbox" || second === "simulation") return { ...base, activeNav: "zatca-simulation", phase2DraftEnvironment: second };
    return { ...base, activeNav: zatcaAliases[second] ?? "overview" };
  }

  if (root === "businesses") {
    if (!second) return { ...DEFAULT_ROUTE, activeNav: "businesses" };
    if (second === "new") return { ...DEFAULT_ROUTE, activeNav: "business-form", businessFormMode: "create" };
    if (third === "edit") return { ...DEFAULT_ROUTE, activeNav: "business-form", businessFormMode: "edit", activeBusinessId: second };
    if (third === "administration") {
      const sections: readonly string[] = ["profile", "letterheads", "users", "roles", "audit"];
      const section = sections.includes(fourth) ? fourth as BusinessSection : "profile";
      return { ...DEFAULT_ROUTE, activeNav: "company-admin", activeBusinessId: second, businessAdministrationSection: section };
    }
    return { ...DEFAULT_ROUTE, activeNav: "businesses", activeBusinessId: second };
  }

  if (root === "billing") return { ...DEFAULT_ROUTE, activeNav: "billing" };

  return { ...DEFAULT_ROUTE };
}

export function buildFatooraPath(state: FatooraRoute, basePath = "") {
  let path = "/phase-1";

  if (state.activeNav === "businesses") path = "/businesses";
  else if (state.activeNav === "business-form") {
    path = state.businessFormMode === "edit" && state.activeBusinessId
      ? `/businesses/${encode(state.activeBusinessId)}/edit`
      : "/businesses/new";
  } else if (state.activeNav === "company-admin") {
    path = `/businesses/${encode(state.activeBusinessId || "")}/administration/${state.businessAdministrationSection || "profile"}`;
  } else if (state.activeNav === "billing") path = "/billing";
  else if (state.documentEnvironment === "zatca") {
    const testPath = state.phase2DraftEnvironment === "sandbox" || state.phase2DraftEnvironment === "simulation" ? `/${state.phase2DraftEnvironment}` : "";
    if (state.activeNav === "e-invoicing-detail") path = `/zatca${testPath}/e-invoicing/${encode(state.selectedPhase2InvoiceId)}`;
    else if (state.activeNav === "submission-attempt") path = `/zatca${testPath}/submissions/${encode(state.selectedPhase2InvoiceId)}/attempts/${encode(state.selectedPhase2SubmissionEventId || "latest")}`;
    else if (state.activeNav === "device-management") path = `/zatca/invoicing-units${state.selectedPhase2DeviceId ? `/${encode(state.selectedPhase2DeviceId)}` : ""}`;
    else if (state.activeNav === "branch-management") path = `/zatca/branches${state.selectedPhase2BranchId ? `/${encode(state.selectedPhase2BranchId)}` : ""}`;
    else if (state.activeNav === "builder") {
      path = `${`/zatca${testPath}/builder`}/${encode(state.builderTypeId || "zatca-b2b")}${state.phase2BuilderExistingInvoiceId ? `/${encode(state.phase2BuilderExistingInvoiceId)}` : testPath && state.phase2BuilderProfileId ? `/unit/${encode(state.phase2BuilderProfileId)}` : ""}`;
    } else {
      const navPath = state.activeNav === "zatca-simulation" && testPath ? testPath.slice(1) : (zatcaPaths[state.activeNav] ?? state.activeNav);
      path = navPath ? `/zatca/${navPath}` : "/zatca";
    }
  } else {
    if (state.activeNav === "document-detail") path = state.selectedGeneralDocumentId ? `/phase-1/register/${encode(state.selectedGeneralDocumentId)}` : "/phase-1/register";
    else if (state.activeNav === "builder") path = `/phase-1/builder/${encode(state.builderTypeId || "vat-invoice")}`;
    else if (state.activeNav === "party-form") {
      path = state.partyFormMode === "edit" && state.selectedPartyId
        ? `/phase-1/parties/${encode(state.selectedPartyId)}/edit`
        : "/phase-1/parties/new";
    } else {
      const navPath = generalDocumentPaths[state.activeNav] ?? state.activeNav;
      path = navPath ? `/phase-1/${navPath}` : "/phase-1";
    }
  }
  return withBase(path, basePath);
}
