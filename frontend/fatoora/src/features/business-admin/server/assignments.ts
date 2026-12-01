import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { apiClient } from "../../../api/client";
import type {
  AccessScopeCatalog,
  AccessScopeGrant,
  AccessScopeKind,
  CompanyUser,
  ModuleAccessAssignment,
  PlatformAccessAssignment,
} from "../../../workspace/features/company-admin/types";
import type { BusinessRoleModuleId } from "./roles";

export type BusinessAssignmentModuleAuthority = {
  id: BusinessRoleModuleId;
  label: string;
  scopeOptions: Array<{ value: AccessScopeKind; label: string }>;
  scopeCatalog: AccessScopeCatalog;
};

export type BusinessAssignmentsServerSnapshot = {
  business: { id: string; name: string; slug: string };
  canManage: boolean;
  mutationPolicy: {
    ownerAssignmentsImplicit: boolean;
    membershipRevisionRequired: boolean;
    assignmentRevisionRequired: boolean;
    requestIdRequired: boolean;
    completeReplacementPerUser: boolean;
    companyScopeCannotMix: boolean;
    unknownScopeTargetsFailClosed: boolean;
  };
  modules: BusinessAssignmentModuleAuthority[];
};

export type AnyCompanyAssignment = ModuleAccessAssignment | PlatformAccessAssignment;

export type BusinessAssignmentWrite = {
  module: BusinessRoleModuleId;
  roleId: string;
  expectedRevision: number;
  permissionMode?: "inherit" | "custom";
  customPermissions?: string[];
  scopes: AccessScopeGrant[];
};

export type ReplaceBusinessAssignmentsInput = {
  userId: string;
  expectedMembershipRevision: number;
  assignments: BusinessAssignmentWrite[];
  removedAssignmentRevisions: Partial<Record<BusinessRoleModuleId, number>>;
};

export type ReplaceBusinessAssignmentsResult = {
  user: CompanyUser;
  changedModules: BusinessRoleModuleId[];
  removedModules: BusinessRoleModuleId[];
};

export async function getBusinessAssignmentsAuthority(businessId: string): Promise<BusinessAssignmentsServerSnapshot> {
  const response = await apiClient.get<BusinessAssignmentsServerSnapshot>("business-admin/assignments/", {
    headers: { "X-Business-ID": businessId },
  });
  return response.data;
}

function scopeWire(scope: AccessScopeGrant) {
  return {
    scopeKind: scope.scopeKind,
    scopeTargetId: scope.scopeTargetId ?? (scope.scopeKind === "company" ? "*" : ""),
    scopeLabel: scope.scopeLabel,
  };
}

export async function replaceBusinessUserAssignments(
  businessId: string,
  input: ReplaceBusinessAssignmentsInput,
): Promise<ReplaceBusinessAssignmentsResult> {
  const response = await apiClient.put<ReplaceBusinessAssignmentsResult>(`business-admin/users/${input.userId}/assignments/`, {
    expectedMembershipRevision: input.expectedMembershipRevision,
    assignments: input.assignments.map((assignment) => ({
      module: assignment.module,
      roleId: assignment.roleId,
      expectedRevision: assignment.expectedRevision,
      permissionMode: assignment.permissionMode ?? (assignment.customPermissions ? "custom" : "inherit"),
      ...(assignment.customPermissions ? { customPermissions: assignment.customPermissions } : {}),
      scopes: assignment.scopes.map(scopeWire),
    })),
    removedAssignmentRevisions: input.removedAssignmentRevisions,
  }, { headers: { "X-Business-ID": businessId } });
  return response.data;
}

export function useBusinessAssignmentsAuthority(businessId: string | null | undefined, enabled: boolean) {
  return useQuery({
    queryKey: ["business-assignments", businessId],
    queryFn: () => getBusinessAssignmentsAuthority(businessId!),
    enabled: enabled && Boolean(businessId),
    staleTime: 15_000,
  });
}

export function useReplaceBusinessUserAssignments(businessId: string | null | undefined) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (input: ReplaceBusinessAssignmentsInput) => replaceBusinessUserAssignments(businessId!, input),
    onSuccess: ({ user }) => {
      queryClient.setQueryData<{ users: CompanyUser[] }>(["business-users", businessId], (current) => current ? {
        ...current,
        users: current.users.map((row) => row.id === user.id ? user : row),
      } : current);
      queryClient.invalidateQueries({ queryKey: ["business-roles", businessId] });
      queryClient.invalidateQueries({ queryKey: ["payroll", "access"] });
      queryClient.invalidateQueries({ queryKey: ["inventory"] });
      queryClient.invalidateQueries({ queryKey: ["module-access"] });
    },
  });
}
