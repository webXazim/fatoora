import { apiClient } from "../../api/client";
import type { BillingAccessState, BillingAccountOverview, BillingCmsContent, BillingPlansProductsAction, BillingPlansProductsMutationResponse, BillingPlansProductsSnapshot, BillingPaymentBillingSnapshot, BillingProfileMutationResponse, BillingCheckoutHandoff, BillingPaymentMethodHandoffResponse, BillingUsageStorageSnapshot, BillingHistoryRecordKind, BillingHistorySnapshot } from "./types";

export async function getBillingCmsContentApi(): Promise<BillingCmsContent> {
  const response = await apiClient.get("billing/content/");
  return response.data;
}


export async function getBillingAccountOverviewApi(): Promise<BillingAccountOverview> {
  const response = await apiClient.get("billing/account-overview/");
  return response.data;
}

export async function getBillingAccessApi(): Promise<BillingAccessState> {
  const response = await apiClient.get("billing/access/");
  return response.data;
}

export async function getBillingPlansProductsApi(): Promise<BillingPlansProductsSnapshot> {
  const response = await apiClient.get("billing/plans-products/");
  return response.data;
}


export async function getBillingUsageStorageApi(): Promise<BillingUsageStorageSnapshot> {
  const response = await apiClient.get("billing/usage-storage/");
  return response.data;
}

export async function mutateBillingPlansProductsApi(payload: {
  action: BillingPlansProductsAction;
  revision: number;
  planCode?: string;
  productCode?: string;
  offerCode?: string;
  businessId?: string;
  idempotencyKey: string;
}): Promise<BillingPlansProductsMutationResponse> {
  const response = await apiClient.post("billing/plans-products/actions/", {
    action: payload.action,
    revision: payload.revision,
    planCode: payload.planCode,
    productCode: payload.productCode,
    offerCode: payload.offerCode,
    businessId: payload.businessId,
  }, {
    headers: { "Idempotency-Key": payload.idempotencyKey },
  });
  return response.data;
}


export async function getBillingPaymentBillingApi(): Promise<BillingPaymentBillingSnapshot> {
  const response = await apiClient.get("billing/payment-billing/");
  return response.data;
}

export async function prepareBillingCheckoutApi(mutationId: string): Promise<BillingCheckoutHandoff> {
  const response = await apiClient.post("billing/payment-billing/checkout/", { mutationId });
  return response.data;
}

export async function prepareBillingPaymentMethodHandoffApi(): Promise<BillingPaymentMethodHandoffResponse> {
  const response = await apiClient.post("billing/payment-billing/payment-method/handoff/", {});
  return response.data;
}

export async function updateBillingProfileApi(payload: {
  revision: number;
  legalName: string;
  vatNumber: string;
  billingEmail: string;
  address: string;
  city: string;
  country: string;
  postalCode: string;
  idempotencyKey: string;
}): Promise<BillingProfileMutationResponse> {
  const response = await apiClient.post("billing/payment-billing/profile/", {
    revision: payload.revision,
    legalName: payload.legalName,
    vatNumber: payload.vatNumber,
    billingEmail: payload.billingEmail,
    address: payload.address,
    city: payload.city,
    country: payload.country,
    postalCode: payload.postalCode,
  }, { headers: { "Idempotency-Key": payload.idempotencyKey } });
  return response.data;
}


export async function getBillingHistoryApi(params: { query?: string; status?: string; page?: number; pageSize?: number } = {}): Promise<BillingHistorySnapshot> {
  const pageSize = Math.min(Math.max(params.pageSize ?? 100, 1), 100);
  const requestPage = async (page: number) => {
    const response = await apiClient.get("billing/history/", { params: { q: params.query || undefined, status: params.status && params.status !== "All" ? params.status : undefined, page, pageSize } });
    return response.data as BillingHistorySnapshot;
  };
  if (params.page != null) return requestPage(params.page);
  const first = await requestPage(1);
  if (first.pagination.pageCount <= 1) return first;
  const rest = await Promise.all(Array.from({ length: first.pagination.pageCount - 1 }, (_, index) => requestPage(index + 2)));
  const records = [first, ...rest].flatMap((snapshot) => snapshot.records);
  return { ...first, records, pagination: { ...first.pagination, page: 1, pageSize: records.length } };
}

function browserDownload(blob: Blob, filename: string) {
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = filename;
  link.click();
  URL.revokeObjectURL(url);
}

export async function exportBillingHistoryApi(params: { query?: string; status?: string } = {}): Promise<void> {
  const response = await apiClient.get("billing/history/export/", { params: { q: params.query || undefined, status: params.status && params.status !== "All" ? params.status : undefined }, responseType: "blob" });
  browserDownload(response.data, "billing-history.csv");
}

export async function downloadBillingHistoryRecordApi(input: { kind: BillingHistoryRecordKind; id: string; filename: string }): Promise<void> {
  const response = await apiClient.get(`billing/history/${input.kind}/${input.id}/download/`, { responseType: "blob" });
  browserDownload(response.data, input.filename || "billing-record.csv");
}

export async function emailBillingHistoryRecordApi(input: { kind: BillingHistoryRecordKind; id: string }): Promise<{ status: "sent"; reference: string; recipient: string }> {
  const response = await apiClient.post(`billing/history/${input.kind}/${input.id}/email/`, {});
  return response.data;
}

export async function createPayPalInvoiceOrderApi(invoiceId: string): Promise<{ invoiceId: string; invoiceNumber: string; amount: string; currency: string; approvalUrl: string }> {
  const response = await apiClient.post(`billing/history/invoice/${invoiceId}/paypal/order/`, {});
  return response.data;
}
