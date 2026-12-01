import type { BusinessAccount } from "../../documents/types";
import type { BusinessSection } from "../../../app/routes";
import { getBusinessGovernanceAudit, getLetterheadAsset, useArchiveBusinessRole, useArchiveLetterheadProfile, useBusinessAssignmentsAuthority, useBusinessProfile, useBusinessRoles, useBusinessUsers, useCalibrateLetterheadVersion, useClearLetterheadDefault, useCreateBusinessRole, useCreateBusinessUser, useCreateLetterheadProfile, useDeleteUnusedBusinessUser, useLetterheadLibrary, useReplaceBusinessUserAssignments, useRestoreLetterheadProfile, useSetLetterheadDefault, useUpdateBusinessProfile, useUpdateBusinessRole, useUpdateBusinessRolePolicy, useUpdateBusinessUser, useUpdateLetterheadProfile, useUploadLetterheadVersion } from "../server";
import BusinessAdministrationWorkspace from "./BusinessAdministrationWorkspace";
import { Phase2ProductionError, Phase2ProductionLoading } from "../../zatca/Phase2ProductionBoundary";

type Props = {
  business: BusinessAccount;
  section: BusinessSection;
};

export default function BusinessSettings({ business, section }: Props) {
  const updateBusinessProfileMutation = useUpdateBusinessProfile();
  const createLetterheadMutation = useCreateLetterheadProfile();
  const updateLetterheadMutation = useUpdateLetterheadProfile();
  const uploadLetterheadVersionMutation = useUploadLetterheadVersion();
  const calibrateLetterheadVersionMutation = useCalibrateLetterheadVersion();
  const archiveLetterheadMutation = useArchiveLetterheadProfile();
  const restoreLetterheadMutation = useRestoreLetterheadProfile();
  const setLetterheadDefaultMutation = useSetLetterheadDefault();
  const clearLetterheadDefaultMutation = useClearLetterheadDefault();
  const businessProfileQuery = useBusinessProfile(business.id, true);
  const letterheadLibraryQuery = useLetterheadLibrary(business.id, true);
  const businessUsersQuery = useBusinessUsers(business.id, true);
  const businessRolesQuery = useBusinessRoles(business.id, true);
  const businessAssignmentsQuery = useBusinessAssignmentsAuthority(business.id, true);
  const createBusinessUserMutation = useCreateBusinessUser(business.id);
  const updateBusinessUserMutation = useUpdateBusinessUser(business.id);
  const deleteBusinessUserMutation = useDeleteUnusedBusinessUser(business.id);
  const createBusinessRoleMutation = useCreateBusinessRole(business.id);
  const updateBusinessRoleMutation = useUpdateBusinessRole(business.id);
  const archiveBusinessRoleMutation = useArchiveBusinessRole(business.id);
  const updateBusinessRolePolicyMutation = useUpdateBusinessRolePolicy(business.id);
  const replaceBusinessAssignmentsMutation = useReplaceBusinessUserAssignments(business.id);

  const userDirectory = businessUsersQuery.data;
  if (businessUsersQuery.error) return <Phase2ProductionError message="We couldn’t load business access." onRetry={() => { void businessUsersQuery.refetch(); }} />;
  const activeUser = userDirectory?.users.find((user) => user.id === userDirectory.currentUserId);
  if (!userDirectory) return <Phase2ProductionLoading />;
  if (!activeUser) return <Phase2ProductionError message="The server did not return your business membership." />;

  const activeBusiness = business;
  return <BusinessAdministrationWorkspace
    productionAuthority section={section}
    businessId={business.id} businessName={business.name} businessMeta={business.legal_name || business.name}
    users={userDirectory.users} activeUser={activeUser}
      businessProfileAuthority={{ snapshot: businessProfileQuery.data ? { profile: businessProfileQuery.data.profile, revision: businessProfileQuery.data.revision, canManage: businessProfileQuery.data.can_manage } : undefined, loading: businessProfileQuery.isLoading || businessProfileQuery.isFetching, saving: updateBusinessProfileMutation.isPending, error: updateBusinessProfileMutation.error ?? businessProfileQuery.error, onSave: async (profile, expectedRevision) => { const snapshot = await updateBusinessProfileMutation.mutateAsync({ businessId: activeBusiness.id, profile, expectedRevision }); return { profile: snapshot.profile, revision: snapshot.revision, canManage: snapshot.can_manage }; }, onReload: () => { updateBusinessProfileMutation.reset(); void businessProfileQuery.refetch(); } }}
      letterheadsAuthority={{ snapshot: letterheadLibraryQuery.data, loading: letterheadLibraryQuery.isLoading || letterheadLibraryQuery.isFetching, saving: createLetterheadMutation.isPending || updateLetterheadMutation.isPending || uploadLetterheadVersionMutation.isPending || calibrateLetterheadVersionMutation.isPending || archiveLetterheadMutation.isPending || restoreLetterheadMutation.isPending || setLetterheadDefaultMutation.isPending || clearLetterheadDefaultMutation.isPending, error: createLetterheadMutation.error ?? updateLetterheadMutation.error ?? uploadLetterheadVersionMutation.error ?? calibrateLetterheadVersionMutation.error ?? archiveLetterheadMutation.error ?? restoreLetterheadMutation.error ?? setLetterheadDefaultMutation.error ?? clearLetterheadDefaultMutation.error ?? letterheadLibraryQuery.error, onCreate: async (upload) => createLetterheadMutation.mutateAsync({ businessId: activeBusiness.id, upload }), onUpdate: async (profileId, input) => updateLetterheadMutation.mutateAsync({ businessId: activeBusiness.id, profileId, ...input }), onReplace: async (profileId, upload) => uploadLetterheadVersionMutation.mutateAsync({ businessId: activeBusiness.id, profileId, upload }), onCalibrate: async (profileId, versionId, calibration) => calibrateLetterheadVersionMutation.mutateAsync({ businessId: activeBusiness.id, profileId, versionId, calibration }), onArchive: async (profileId) => archiveLetterheadMutation.mutateAsync({ businessId: activeBusiness.id, profileId }), onRestore: async (profileId) => restoreLetterheadMutation.mutateAsync({ businessId: activeBusiness.id, profileId }), onSetBusinessDefault: async (profileId) => setLetterheadDefaultMutation.mutateAsync({ businessId: activeBusiness.id, profileId }), onClearBusinessDefault: async () => clearLetterheadDefaultMutation.mutateAsync({ businessId: activeBusiness.id }), onPreview: getLetterheadAsset, onReload: () => { createLetterheadMutation.reset(); updateLetterheadMutation.reset(); uploadLetterheadVersionMutation.reset(); calibrateLetterheadVersionMutation.reset(); archiveLetterheadMutation.reset(); restoreLetterheadMutation.reset(); setLetterheadDefaultMutation.reset(); clearLetterheadDefaultMutation.reset(); void letterheadLibraryQuery.refetch(); } }}
      usersAuthority={{ snapshot: businessUsersQuery.data ? { currentUserId: businessUsersQuery.data.currentUserId, canManage: businessUsersQuery.data.canManage, users: businessUsersQuery.data.users, credentialPolicy: businessUsersQuery.data.credentialPolicy } : undefined, loading: businessUsersQuery.isLoading || businessUsersQuery.isFetching, saving: createBusinessUserMutation.isPending || updateBusinessUserMutation.isPending || deleteBusinessUserMutation.isPending, error: createBusinessUserMutation.error ?? updateBusinessUserMutation.error ?? deleteBusinessUserMutation.error ?? businessUsersQuery.error, onCreate: async (input) => createBusinessUserMutation.mutateAsync(input), onUpdate: async (userId, expectedRevision, changes) => updateBusinessUserMutation.mutateAsync({ userId, expectedRevision, changes }), onDeleteUnused: async (userId, expectedRevision) => { await deleteBusinessUserMutation.mutateAsync({ userId, expectedRevision }); }, onReload: () => { createBusinessUserMutation.reset(); updateBusinessUserMutation.reset(); deleteBusinessUserMutation.reset(); void businessUsersQuery.refetch(); } }}
      assignmentsAuthority={{ snapshot: businessAssignmentsQuery.data, loading: businessAssignmentsQuery.isLoading || businessAssignmentsQuery.isFetching, saving: replaceBusinessAssignmentsMutation.isPending, error: replaceBusinessAssignmentsMutation.error ?? businessAssignmentsQuery.error, onReplace: async (userId, expectedMembershipRevision, assignments, removedAssignmentRevisions) => { const result = await replaceBusinessAssignmentsMutation.mutateAsync({ userId, expectedMembershipRevision, assignments, removedAssignmentRevisions }); return result.user; }, onReload: () => { replaceBusinessAssignmentsMutation.reset(); void businessAssignmentsQuery.refetch(); } }}
      rolesAuthority={{ snapshot: businessRolesQuery.data, loading: businessRolesQuery.isLoading || businessRolesQuery.isFetching, saving: createBusinessRoleMutation.isPending || updateBusinessRoleMutation.isPending || archiveBusinessRoleMutation.isPending || updateBusinessRolePolicyMutation.isPending, error: createBusinessRoleMutation.error ?? updateBusinessRoleMutation.error ?? archiveBusinessRoleMutation.error ?? updateBusinessRolePolicyMutation.error ?? businessRolesQuery.error, onCreate: async (input) => createBusinessRoleMutation.mutateAsync(input), onUpdate: async (roleId, expectedRevision, changes) => updateBusinessRoleMutation.mutateAsync({ roleId, expectedRevision, changes }), onArchive: async (roleId, expectedRevision) => { await archiveBusinessRoleMutation.mutateAsync({ roleId, expectedRevision }); }, onUpdatePolicy: async (expectedRevision, requireMfaForPrivilegedUsers) => updateBusinessRolePolicyMutation.mutateAsync({ expectedRevision, requireMfaForPrivilegedUsers }), onReload: () => { createBusinessRoleMutation.reset(); updateBusinessRoleMutation.reset(); archiveBusinessRoleMutation.reset(); updateBusinessRolePolicyMutation.reset(); void businessRolesQuery.refetch(); } }}
      auditAuthority={{ error: undefined, onLoad: (params) => getBusinessGovernanceAudit(activeBusiness.id, params) }}
  />;
}
