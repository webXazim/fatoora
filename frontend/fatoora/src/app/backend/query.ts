import type {
  BackendDomain,
  BackendQuery,
  BackendQueryParams,
  BackendQueryValue,
  BackendScope,
} from "./types";

export type CreateBackendQueryInput<TName extends string> = {
  domain: BackendDomain;
  scope?: BackendScope;
  businessId?: string | null;
  name: TName;
  path: string;
  params?: BackendQueryParams;
};

function normalizeBusinessId(businessId?: string | null): string | undefined {
  const normalized = businessId?.trim();
  return normalized || undefined;
}

export function createBackendQuery<TName extends string>(input: CreateBackendQueryInput<TName>): BackendQuery<TName> {
  const scope = input.scope ?? "business";
  const businessId = normalizeBusinessId(input.businessId);

  if (scope === "business" && !businessId) {
    throw new Error(`Business-scoped query ${input.domain}:${input.name} requires a business ID.`);
  }

  return {
    domain: input.domain,
    scope,
    businessId,
    name: input.name,
    path: input.path,
    params: input.params,
  };
}

function normalizeQueryValue(value: BackendQueryValue): BackendQueryValue {
  if (!Array.isArray(value)) return value;
  return [...value].sort((left, right) => String(left).localeCompare(String(right)));
}

function stableParams(params?: BackendQueryParams): ReadonlyArray<readonly [string, BackendQueryValue]> {
  if (!params) return [];
  return Object.entries(params)
    .filter((entry): entry is [string, BackendQueryValue] => entry[1] !== undefined)
    .sort(([left], [right]) => left.localeCompare(right))
    .map(([key, value]) => [key, normalizeQueryValue(value)] as const);
}

/**
 * Business scope is a first-class part of every server-state cache key. This
 * prevents data from business A being reused after a switch to business B.
 */
export function backendQueryKey(query: BackendQuery): readonly unknown[] {
  return [
    "backend",
    query.scope === "business" ? query.businessId ?? "missing-business" : "account",
    query.domain,
    query.name,
    stableParams(query.params),
  ] as const;
}
