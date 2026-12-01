export type Phase2ScaledResource = "e-invoicing" | "compliance-reports" | "submission-queue" | "submission-incidents" | "submission-alerts" | "action-center" | "audit-trail";

export type Phase2SavedView = {
  id: string;
  resource: Phase2ScaledResource;
  name: string;
  state: Record<string, string | number | boolean>;
  createdAt: string;
  updatedAt: string;
};

export type Phase2ServerQueryContract = {
  resource: Phase2ScaledResource;
  search: string;
  filters: Record<string, string | number | boolean>;
  page: number;
  pageSize: number;
  sort: string;
  direction: "asc" | "desc";
  scopeMode: "company" | "restricted";
  scopeSummary: string;
};

// Prototype-only preference storage. Production routes must use the U104 PostgreSQL saved-view API.
const STORAGE_KEY = "a2docs.prototype.zatca.savedViews.v1";
function storageKey(namespace = "default") { return `${STORAGE_KEY}.${namespace || "default"}`; }

function loadAll(namespace = "default"): Phase2SavedView[] {
  if (typeof window === "undefined") return [];
  try {
    const parsed = JSON.parse(window.localStorage.getItem(storageKey(namespace)) || "[]") as Phase2SavedView[];
    return Array.isArray(parsed) ? parsed.filter((item) => item?.id && item?.resource && item?.name) : [];
  } catch {
    return [];
  }
}

function persistAll(views: Phase2SavedView[], namespace = "default") {
  if (typeof window === "undefined") return;
  window.localStorage.setItem(storageKey(namespace), JSON.stringify(views));
}

export function loadPhase2SavedViews(resource: Phase2ScaledResource, namespace = "default") {
  return loadAll(namespace).filter((view) => view.resource === resource).sort((a, b) => a.name.localeCompare(b.name));
}

export function savePhase2SavedView(resource: Phase2ScaledResource, name: string, state: Phase2SavedView["state"], namespace = "default") {
  const clean = name.trim().replace(/\s+/g, " ").slice(0, 80);
  if (!clean) throw new Error("Saved view name is required.");
  const all = loadAll(namespace);
  const duplicate = all.find((view) => view.resource === resource && view.name.toLocaleLowerCase() === clean.toLocaleLowerCase());
  if (duplicate) throw new Error("A saved view with that name already exists in this workspace.");
  const now = new Date().toISOString();
  const next: Phase2SavedView = {
    id: `zatca-view-${Date.now()}-${Math.random().toString(36).slice(2, 7)}`,
    resource,
    name: clean,
    state,
    createdAt: now,
    updatedAt: now,
  };
  persistAll([...all, next], namespace);
  return next;
}

export function deletePhase2SavedView(id: string, namespace = "default") {
  persistAll(loadAll(namespace).filter((view) => view.id !== id), namespace);
}

export function phase2PageSlice<T>(rows: T[], page: number, pageSize: number) {
  const total = rows.length;
  const pages = Math.max(1, Math.ceil(total / pageSize));
  const safePage = Math.min(Math.max(page, 1), pages);
  const start = (safePage - 1) * pageSize;
  return { rows: rows.slice(start, start + pageSize), total, pages, page: safePage, pageSize };
}

export function buildPhase2ServerQueryContract(input: Omit<Phase2ServerQueryContract, "scopeMode">): Phase2ServerQueryContract {
  return {
    ...input,
    scopeMode: input.scopeSummary === "Entire business" ? "company" : "restricted",
  };
}

export function phase2ServerQueryDescription(contract: Phase2ServerQueryContract) {
  const scope = contract.scopeMode === "company" ? "company scope" : contract.scopeSummary;
  return `${contract.pageSize} rows/page · ${contract.sort} ${contract.direction} · ${scope}`;
}

export function stablePhase2Sort<T>(rows: T[], compare: (left: T, right: T) => number) {
  return rows.map((row, index) => ({ row, index })).sort((left, right) => compare(left.row, right.row) || left.index - right.index).map((item) => item.row);
}
