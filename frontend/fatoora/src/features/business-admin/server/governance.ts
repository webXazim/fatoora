import { apiClient } from "../../../api/client";

export type GovernanceAuditEvent = {
  id: string;
  at: string;
  actor: string;
  action: string;
  detail: string;
  area: "Access" | "Configuration" | "Organization" | "Integration";
};

export type BusinessAuditServerSnapshot = {
  results: GovernanceAuditEvent[];
  page: number;
  pageSize: number;
  total: number;
  pageCount: number;
};

function formatServerDate(value: string): string {
  const date = new Date(value);
  if (Number.isNaN(date.valueOf())) return value;
  const parts = new Intl.DateTimeFormat("en-GB", {
    day: "2-digit",
    month: "short",
    year: "numeric",
    hour: "2-digit",
    minute: "2-digit",
    hourCycle: "h23",
  }).formatToParts(date);
  const byType = Object.fromEntries(parts.map((part) => [part.type, part.value]));
  return `${byType.day} ${byType.month} ${byType.year} · ${byType.hour}:${byType.minute}`;
}

type ServerAuditRow = {
  id: string;
  occurredAt: string;
  actor: string;
  action: string;
  area: GovernanceAuditEvent["area"] | "Inventory" | "System";
  detail: string;
};

type ServerAuditResponse = {
  results: ServerAuditRow[];
  page: number;
  pageSize: number;
  total: number;
  pageCount: number;
};

export async function getBusinessGovernanceAudit(
  businessId: string,
  params: { q?: string; area?: "all" | GovernanceAuditEvent["area"]; page: number; pageSize: number },
): Promise<BusinessAuditServerSnapshot> {
  const response = await apiClient.get<ServerAuditResponse>("business-admin/audit/", {
    headers: { "X-Business-ID": businessId },
    params: {
      q: params.q || undefined,
      area: params.area && params.area !== "all" ? params.area : undefined,
      page: params.page,
      pageSize: params.pageSize,
      governanceOnly: true,
    },
  });
  const results: GovernanceAuditEvent[] = response.data.results
    .filter((row): row is ServerAuditRow & { area: GovernanceAuditEvent["area"] } => ["Access", "Configuration", "Organization", "Integration"].includes(row.area))
    .map((row) => ({
      id: row.id,
      at: formatServerDate(row.occurredAt),
      actor: row.actor,
      action: row.action,
      detail: row.detail,
      area: row.area,
    }));
  return { ...response.data, results };
}
