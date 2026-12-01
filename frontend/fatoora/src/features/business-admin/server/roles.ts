import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { apiClient } from "../../../api/client";

export type BusinessRoleModuleId = "documents" | "zatca" | "inventory" | "payroll" | "accounting";

export type BusinessRolePermission = {
  id: string;
  code: string;
  label: string;
  description: string;
  sensitive: boolean;
};

export type BusinessRoleRecord = {
  id: string;
  module: BusinessRoleModuleId;
  code: string;
  label: string;
  description: string;
  system: boolean;
  active: boolean;
  revision: number;
  permissions: string[];
  sensitivePermissionCount: number;
  assignedUsers: number;
};

export type BusinessRoleModule = {
  id: BusinessRoleModuleId;
  label: string;
  permissions: BusinessRolePermission[];
  roles: BusinessRoleRecord[];
};

export type BusinessRolesServerSnapshot = {
  business: { id: string; name: string; slug: string };
  canManage: boolean;
  policy: { revision: number; requireMfaForPrivilegedUsers: boolean };
  mutationPolicy: {
    systemRolesImmutable: boolean;
    customRoleModuleImmutable: boolean;
    sensitivePermissionWritesOwnerOnly: boolean;
    assignedRolesCannotArchive: boolean;
    assignmentScopesManagedSeparately: boolean;
  };
  modules: BusinessRoleModule[];
};

export type BusinessRoleWrite = {
  module: BusinessRoleModuleId;
  label: string;
  description: string;
  permissions: string[];
};

export async function getBusinessRoles(businessId: string): Promise<BusinessRolesServerSnapshot> {
  const response = await apiClient.get<BusinessRolesServerSnapshot>("business-admin/roles/", { headers: { "X-Business-ID": businessId } });
  return response.data;
}

export async function updateBusinessRolePolicy(businessId: string, input: { expectedRevision: number; requireMfaForPrivilegedUsers: boolean }): Promise<{ revision: number; requireMfaForPrivilegedUsers: boolean }> {
  const response = await apiClient.patch<{ revision: number; requireMfaForPrivilegedUsers: boolean }>("business-admin/roles/policy/", input, { headers: { "X-Business-ID": businessId } });
  return response.data;
}

export async function createBusinessRole(businessId: string, input: BusinessRoleWrite): Promise<BusinessRoleRecord> {
  const response = await apiClient.post<BusinessRoleRecord>("business-admin/roles/", input, { headers: { "X-Business-ID": businessId } });
  return response.data;
}

export async function updateBusinessRole(businessId: string, input: { roleId: string; expectedRevision: number; changes: Omit<BusinessRoleWrite, "module"> }): Promise<BusinessRoleRecord> {
  const response = await apiClient.patch<BusinessRoleRecord>(`business-admin/roles/${input.roleId}/`, {
    ...input.changes,
    expectedRevision: input.expectedRevision,
  }, { headers: { "X-Business-ID": businessId } });
  return response.data;
}

export async function archiveBusinessRole(businessId: string, input: { roleId: string; expectedRevision: number }): Promise<{ archived: boolean; roleId: string; code: string; revision: number }> {
  const response = await apiClient.post<{ archived: boolean; roleId: string; code: string; revision: number }>(`business-admin/roles/${input.roleId}/archive/`, {
    expectedRevision: input.expectedRevision,
  }, { headers: { "X-Business-ID": businessId } });
  return response.data;
}

export function useBusinessRoles(businessId: string | null | undefined, enabled: boolean) {
  return useQuery({
    queryKey: ["business-roles", businessId],
    queryFn: () => getBusinessRoles(businessId!),
    enabled: enabled && Boolean(businessId),
    staleTime: 30_000,
  });
}

function replaceRole(snapshot: BusinessRolesServerSnapshot | undefined, role: BusinessRoleRecord): BusinessRolesServerSnapshot | undefined {
  if (!snapshot) return snapshot;
  return {
    ...snapshot,
    modules: snapshot.modules.map((module) => module.id !== role.module ? module : {
      ...module,
      roles: module.roles.some((row) => row.id === role.id)
        ? module.roles.map((row) => row.id === role.id ? role : row)
        : [...module.roles, role],
    }),
  };
}

export function useUpdateBusinessRolePolicy(businessId: string | null | undefined) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (input: { expectedRevision: number; requireMfaForPrivilegedUsers: boolean }) => updateBusinessRolePolicy(businessId!, input),
    onSuccess: (policy) => {
      queryClient.setQueryData<BusinessRolesServerSnapshot>(["business-roles", businessId], (current) => current ? { ...current, policy } : current);
    },
  });
}

export function useCreateBusinessRole(businessId: string | null | undefined) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (input: BusinessRoleWrite) => createBusinessRole(businessId!, input),
    onSuccess: (role) => {
      queryClient.setQueryData<BusinessRolesServerSnapshot>(["business-roles", businessId], (current) => replaceRole(current, role));
    },
  });
}

export function useUpdateBusinessRole(businessId: string | null | undefined) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (input: { roleId: string; expectedRevision: number; changes: Omit<BusinessRoleWrite, "module"> }) => updateBusinessRole(businessId!, input),
    onSuccess: (role) => {
      queryClient.setQueryData<BusinessRolesServerSnapshot>(["business-roles", businessId], (current) => replaceRole(current, role));
    },
  });
}

export function useArchiveBusinessRole(businessId: string | null | undefined) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (input: { roleId: string; expectedRevision: number }) => archiveBusinessRole(businessId!, input),
    onSuccess: ({ roleId }) => {
      queryClient.setQueryData<BusinessRolesServerSnapshot>(["business-roles", businessId], (current) => current ? {
        ...current,
        modules: current.modules.map((module) => ({ ...module, roles: module.roles.filter((role) => role.id !== roleId) })),
      } : current);
    },
  });
}
