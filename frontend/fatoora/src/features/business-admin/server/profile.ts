import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { apiClient } from "../../../api/client";
import type { BusinessProfileSettings } from "../../../workspace/features/company-admin/businessProfile";

export type BusinessProfileServerSnapshot = {
  business_id: string;
  revision: number;
  can_manage: boolean;
  profile: BusinessProfileSettings;
  updated_at?: string;
};

type BusinessProfileWrite = {
  expected_revision: number;
  legal_name: string;
  legal_name_ar?: string;
  registered_address?: string;
  display_name: string;
  commercial_registration_number: string;
  vat_number: string;
  business_email: string;
  phone: string;
  website: string;
  country: string;
  default_currency: string;
  timezone: string;
  language: string;
  date_format: string;
  fiscal_year_start: string;
};

function payload(profile: BusinessProfileSettings, expectedRevision: number): BusinessProfileWrite {
  return {
    expected_revision: expectedRevision,
    legal_name: profile.legalName,
    legal_name_ar: profile.legalNameAr,
    registered_address: profile.registeredAddress,
    display_name: profile.displayName,
    commercial_registration_number: profile.crNumber,
    vat_number: profile.vatNumber,
    business_email: profile.businessEmail,
    phone: profile.phone,
    website: profile.website,
    country: profile.country,
    default_currency: profile.currency,
    timezone: profile.timezone,
    language: profile.language,
    date_format: profile.dateFormat,
    fiscal_year_start: profile.fiscalYearStart,
  };
}

export async function getBusinessProfile(businessId: string): Promise<BusinessProfileServerSnapshot> {
  const response = await apiClient.get<BusinessProfileServerSnapshot>(`business-accounts/${businessId}/profile/`);
  return response.data;
}

export async function updateBusinessProfile(input: {
  businessId: string;
  profile: BusinessProfileSettings;
  expectedRevision: number;
}): Promise<BusinessProfileServerSnapshot> {
  const response = await apiClient.patch<BusinessProfileServerSnapshot>(
    `business-accounts/${input.businessId}/profile/`,
    payload(input.profile, input.expectedRevision),
  );
  return response.data;
}

export function useBusinessProfile(businessId: string | null | undefined, enabled: boolean) {
  return useQuery({
    queryKey: ["business-profile", businessId],
    queryFn: () => getBusinessProfile(businessId as string),
    enabled: enabled && Boolean(businessId),
    staleTime: 15_000,
  });
}

export function useUpdateBusinessProfile() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: updateBusinessProfile,
    onSuccess: (snapshot, variables) => {
      queryClient.setQueryData(["business-profile", variables.businessId], snapshot);
      queryClient.invalidateQueries({ queryKey: ["business-accounts"] });
      queryClient.invalidateQueries({ queryKey: ["business-account", variables.businessId] });
    },
  });
}
