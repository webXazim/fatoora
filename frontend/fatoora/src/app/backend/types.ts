export const backendDomains = [
  "documents",
  "zatca",
  "accounting",
  "payroll",
  "inventory",
  "administration",
  "billing",
] as const;

export type BackendDomain = (typeof backendDomains)[number];
export type BackendRuntimeMode = "prototype" | "server";
export type BackendScope = "account" | "business";
export type ResourceRevision = string;

export type BackendScalar = string | number | boolean | null;
export type BackendQueryValue = BackendScalar | readonly BackendScalar[];
export type BackendQueryParams = Record<string, BackendQueryValue | undefined>;

export type BackendWarning = {
  code: string;
  message: string;
  field?: string;
};

export type BackendFieldErrors = Record<string, string[]>;

export type BackendErrorBody = {
  code?: string;
  message?: string;
  detail?: string;
  current_revision?: ResourceRevision;
  field_errors?: BackendFieldErrors;
  request_id?: string;
};

export type MutationReceipt = {
  request_id: string;
  domain: BackendDomain;
  aggregate_type: string;
  aggregate_id: string;
  business_id?: string;
  revision: ResourceRevision;
  audit_event_id?: string;
  committed_at: string;
  warnings?: BackendWarning[];
};

export type MutationResponse<TResult> = {
  result: TResult;
  receipt: MutationReceipt;
};

export type BackendCommand<
  TName extends string = string,
  TAggregate extends string = string,
  TPayload = Record<string, unknown>,
> = {
  domain: BackendDomain;
  scope: BackendScope;
  businessId?: string;
  requestId: string;
  name: TName;
  aggregateType: TAggregate;
  aggregateId: string;
  expectedRevision?: ResourceRevision;
  payload: TPayload;
  reason?: string;
  clientCreatedAt: string;
};

export type BackendQuery<TName extends string = string> = {
  domain: BackendDomain;
  scope: BackendScope;
  businessId?: string;
  name: TName;
  /**
   * Transport path is owned by the domain adapter, never by a page component.
   * It is relative to /api/v1/ and must not contain a business identifier.
   */
  path: string;
  params?: BackendQueryParams;
};

export type BackendListQuery = {
  page?: number;
  page_size?: number;
  search?: string;
  sort?: string;
  filters?: Record<string, BackendScalar | undefined>;
};

export type BackendPage<T> = {
  results: T[];
  count: number;
  page: number;
  page_size: number;
  total_pages: number;
};

export type BackendRuntimeContext = {
  mode: BackendRuntimeMode;
  businessId: string | null;
};
