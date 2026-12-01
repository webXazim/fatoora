import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { apiClient } from "../../../api/client";
import type { CompanyUser, CompanyUserStatus } from "../../../workspace/features/company-admin/types";

export type BusinessUsersServerSnapshot = {
  business: { id: string; name: string; slug: string };
  currentUserId: string;
  canManage: boolean;
  credentialPolicy: {
    ownerCanSetPassword: boolean;
    ownerCanForcePasswordChange: boolean;
    mfaEnrollmentIsUserControlled: boolean;
    rawPasswordsReadable: boolean;
  };
  users: CompanyUser[];
};

export type BusinessUserWrite = {
  name: string;
  username: string;
  email: string;
  phone?: string;
  jobTitle?: string;
  status: CompanyUserStatus;
  password?: string;
  requirePasswordChange?: boolean;
  mfaEnabled?: boolean;
};

export async function getBusinessUsers(businessId: string): Promise<BusinessUsersServerSnapshot> {
  const response = await apiClient.get<BusinessUsersServerSnapshot>("business-admin/users/", { headers: { "X-Business-ID": businessId } });
  return response.data;
}

export async function createBusinessUser(businessId: string, input: BusinessUserWrite): Promise<CompanyUser> {
  const response = await apiClient.post<CompanyUser>("business-admin/users/", input, { headers: { "X-Business-ID": businessId } });
  return response.data;
}

export async function updateBusinessUser(businessId: string, input: { userId: string; expectedRevision: number; changes: Partial<BusinessUserWrite> }): Promise<CompanyUser> {
  const response = await apiClient.patch<CompanyUser>(`business-admin/users/${input.userId}/`, {
    ...input.changes,
    expectedRevision: input.expectedRevision,
  }, { headers: { "X-Business-ID": businessId } });
  return response.data;
}

export async function deleteUnusedBusinessUser(businessId: string, input: { userId: string; expectedRevision: number }): Promise<{ deleted: boolean; userId: string }> {
  const response = await apiClient.post<{ deleted: boolean; userId: string }>(`business-admin/users/${input.userId}/delete-unused/`, {
    expectedRevision: input.expectedRevision,
  }, { headers: { "X-Business-ID": businessId } });
  return response.data;
}

export function useBusinessUsers(businessId: string | null | undefined, enabled: boolean) {
  return useQuery({
    queryKey: ["business-users", businessId],
    queryFn: () => getBusinessUsers(businessId!),
    enabled: enabled && Boolean(businessId),
    staleTime: 15_000,
  });
}

function replaceUser(snapshot: BusinessUsersServerSnapshot | undefined, user: CompanyUser): BusinessUsersServerSnapshot | undefined {
  if (!snapshot) return snapshot;
  const exists = snapshot.users.some((row) => row.id === user.id);
  return { ...snapshot, users: exists ? snapshot.users.map((row) => row.id === user.id ? user : row) : [...snapshot.users, user] };
}

export function useCreateBusinessUser(businessId: string | null | undefined) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (input: BusinessUserWrite) => createBusinessUser(businessId!, input),
    onSuccess: (user) => {
      queryClient.setQueryData<BusinessUsersServerSnapshot>(["business-users", businessId], (current) => replaceUser(current, user));
      queryClient.invalidateQueries({ queryKey: ["billing"] });
    },
  });
}

export function useUpdateBusinessUser(businessId: string | null | undefined) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (input: { userId: string; expectedRevision: number; changes: Partial<BusinessUserWrite> }) => updateBusinessUser(businessId!, input),
    onSuccess: (user) => {
      queryClient.setQueryData<BusinessUsersServerSnapshot>(["business-users", businessId], (current) => replaceUser(current, user));
      queryClient.invalidateQueries({ queryKey: ["payroll", "access"] });
      queryClient.invalidateQueries({ queryKey: ["inventory"] });
    },
  });
}

export function useDeleteUnusedBusinessUser(businessId: string | null | undefined) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (input: { userId: string; expectedRevision: number }) => deleteUnusedBusinessUser(businessId!, input),
    onSuccess: ({ userId }) => {
      queryClient.setQueryData<BusinessUsersServerSnapshot>(["business-users", businessId], (current) => current ? { ...current, users: current.users.filter((row) => row.id !== userId) } : current);
    },
  });
}
