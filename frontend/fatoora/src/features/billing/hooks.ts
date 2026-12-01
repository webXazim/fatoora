import { useCallback, useMemo } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  getBillingAccessApi,
  getBillingAccountOverviewApi,
  getBillingCmsContentApi,
  getBillingPlansProductsApi,
  getBillingPaymentBillingApi,
  prepareBillingCheckoutApi,
  prepareBillingPaymentMethodHandoffApi,
  getBillingHistoryApi,
  exportBillingHistoryApi,
  downloadBillingHistoryRecordApi,
  emailBillingHistoryRecordApi,
  createPayPalInvoiceOrderApi,
  getBillingUsageStorageApi,
  mutateBillingPlansProductsApi,
  updateBillingProfileApi,
} from "./api";
import type { BillingAccessState, BillingHistoryRecordKind, BillingPlansProductsAction } from "./types";
import { getCurrentBusinessId } from "../../api/client";

const emptyAccess: BillingAccessState = {
  activeGeneralPlan: null,
  activeZatcaPlan: null,
  generalPlan: null,
  zatcaPlan: null,
  hasGeneralAccess: false,
  hasZatcaAccess: false,
  hasAnyAccess: false,
  generalCanReactivate: false,
  zatcaCanReactivate: false,
  billingInterval: null,
  currentPeriodEnd: null,
  cancelledAt: null,
  productCodes: [],
  subscriptionProductCodes: [],
  entitlementAuthority: "subscription_assignments",
  operatingPlan: null,
  productStates: [],
};

export const BILLING_CONTENT_QUERY_KEY = ["billing", "cms-content"] as const;
export const BILLING_ACCESS_QUERY_KEY = ["billing", "access"] as const;
export const BILLING_ACCOUNT_OVERVIEW_QUERY_KEY = ["billing", "account-overview"] as const;
export const BILLING_PLANS_PRODUCTS_QUERY_KEY = ["billing", "plans-products"] as const;
export const BILLING_USAGE_STORAGE_QUERY_KEY = ["billing", "usage-storage"] as const;
export const BILLING_PAYMENT_BILLING_QUERY_KEY = ["billing", "payment-billing"] as const;
export const BILLING_HISTORY_QUERY_KEY = ["billing", "history"] as const;

function billingAccessQueryKey(businessId?: string | null) {
  return [...BILLING_ACCESS_QUERY_KEY, businessId || "no-business"] as const;
}

export function useBillingContent() {
  return useQuery({
    queryKey: BILLING_CONTENT_QUERY_KEY,
    queryFn: getBillingCmsContentApi,
    staleTime: 60 * 1000,
  });
}

export function useBillingAccountOverview(businessId?: string | null, enabled = true) {
  const resolvedBusinessId = businessId ?? getCurrentBusinessId();
  return useQuery({
    queryKey: [...BILLING_ACCOUNT_OVERVIEW_QUERY_KEY, resolvedBusinessId || "no-business"],
    queryFn: getBillingAccountOverviewApi,
    staleTime: 30 * 1000,
    enabled,
  });
}

export function useBillingAccess(businessId?: string | null, enabled = true) {
  const resolvedBusinessId = businessId ?? getCurrentBusinessId();
  const scopedQueryKey = billingAccessQueryKey(resolvedBusinessId);
  const accessQuery = useQuery({
    queryKey: scopedQueryKey,
    queryFn: getBillingAccessApi,
    staleTime: 30 * 1000,
    enabled,
  });
  const access = useMemo(() => accessQuery.data ?? emptyAccess, [accessQuery.data]);
  return {
    ...access,
    isLoading: accessQuery.isLoading,
    isFetching: accessQuery.isFetching,
    isUpdating: false,
    error: accessQuery.error,
  };
}


export function useBillingPlansProducts(enabled = true) {
  const queryClient = useQueryClient();
  const businessId = getCurrentBusinessId();
  const queryKey = [...BILLING_PLANS_PRODUCTS_QUERY_KEY, businessId || "no-business"] as const;
  const query = useQuery({
    queryKey,
    queryFn: getBillingPlansProductsApi,
    staleTime: 15 * 1000,
    enabled,
  });

  const mutation = useMutation({
    mutationFn: mutateBillingPlansProductsApi,
    onSuccess: async () => {
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: BILLING_PLANS_PRODUCTS_QUERY_KEY }),
        queryClient.invalidateQueries({ queryKey: BILLING_ACCOUNT_OVERVIEW_QUERY_KEY }),
        queryClient.invalidateQueries({ queryKey: BILLING_ACCESS_QUERY_KEY }),
        queryClient.invalidateQueries({ queryKey: ["payroll-shell-access"] }),
        queryClient.invalidateQueries({ queryKey: ["inventory-shell-access"] }),
      ]);
    },
  });

  const mutate = useCallback(async (input: { action: BillingPlansProductsAction; revision: number; planCode?: string; productCode?: string; offerCode?: string; businessId?: string }) => {
    const idempotencyKey = typeof crypto !== "undefined" && "randomUUID" in crypto
      ? crypto.randomUUID()
      : `${Date.now()}-${Math.random().toString(36).slice(2)}`;
    const result = await mutation.mutateAsync({ ...input, idempotencyKey });
    if (result.status === "payment_required" && result.paymentInfrastructureReady && result.mutationId) {
      const checkout = await prepareBillingCheckoutApi(result.mutationId);
      return { ...result, checkout };
    }
    return result;
  }, [mutation]);

  return {
    ...query,
    mutate,
    isMutating: mutation.isPending,
    mutationError: mutation.error,
    mutationData: mutation.data,
  };
}


export function useBillingUsageStorage(enabled = true) {
  const businessId = getCurrentBusinessId();
  return useQuery({
    queryKey: [...BILLING_USAGE_STORAGE_QUERY_KEY, businessId || "no-business"],
    queryFn: getBillingUsageStorageApi,
    staleTime: 30 * 1000,
    enabled,
  });
}


export function useBillingPaymentBilling(enabled = true) {
  const queryClient = useQueryClient();
  const businessId = getCurrentBusinessId();
  const queryKey = [...BILLING_PAYMENT_BILLING_QUERY_KEY, businessId || "no-business"] as const;
  const query = useQuery({
    queryKey,
    queryFn: getBillingPaymentBillingApi,
    staleTime: 30 * 1000,
    enabled,
  });

  const mutation = useMutation({
    mutationFn: updateBillingProfileApi,
    onSuccess: async () => {
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: BILLING_PAYMENT_BILLING_QUERY_KEY }),
        queryClient.invalidateQueries({ queryKey: BILLING_ACCOUNT_OVERVIEW_QUERY_KEY }),
      ]);
    },
  });

  const paymentMethodHandoff = useMutation({ mutationFn: prepareBillingPaymentMethodHandoffApi });

  const saveProfile = useCallback((input: { revision: number; legalName: string; vatNumber: string; billingEmail: string; address: string; city: string; country: string; postalCode: string }) => {
    const idempotencyKey = typeof crypto !== "undefined" && "randomUUID" in crypto
      ? crypto.randomUUID()
      : `${Date.now()}-${Math.random().toString(36).slice(2)}`;
    return mutation.mutateAsync({ ...input, idempotencyKey });
  }, [mutation]);

  return {
    ...query,
    saveProfile,
    isSavingProfile: mutation.isPending,
    profileMutationData: mutation.data,
    profileMutationError: mutation.error,
    preparePaymentMethodHandoff: () => paymentMethodHandoff.mutateAsync(),
    isPreparingPaymentMethodHandoff: paymentMethodHandoff.isPending,
    paymentMethodHandoffError: paymentMethodHandoff.error,
  };
}


export function useBillingHistory(queryText = "", statusFilter = "All", enabled = true) {
  const businessId = getCurrentBusinessId();
  const query = useQuery({
    queryKey: [...BILLING_HISTORY_QUERY_KEY, businessId || "no-business", queryText, statusFilter],
    queryFn: () => getBillingHistoryApi({ query: queryText, status: statusFilter, pageSize: 100 }),
    staleTime: 30 * 1000,
    enabled,
  });
  const emailMutation = useMutation({ mutationFn: emailBillingHistoryRecordApi });
  const paypalMutation = useMutation({ mutationFn: createPayPalInvoiceOrderApi });
  return {
    ...query,
    exportRegister: () => exportBillingHistoryApi({ query: queryText, status: statusFilter }),
    downloadRecord: (input: { kind: BillingHistoryRecordKind; id: string; filename: string }) => downloadBillingHistoryRecordApi(input),
    emailRecord: (input: { kind: BillingHistoryRecordKind; id: string }) => emailMutation.mutateAsync(input),
    isEmailing: emailMutation.isPending,
    createPayPalOrder: (invoiceId: string) => paypalMutation.mutateAsync(invoiceId),
    isPreparingPayPal: paypalMutation.isPending,
  };
}
