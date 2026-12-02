import {
  Archive,
  Check,
  ChevronRight,
  CircleAlert,
  FileClock,
  KeyRound,
  Layers3,
  Plus,
  RotateCcw,
  Search,
  ShieldCheck,
  Users,
  type LucideIcon,
} from "lucide-react";
import { useEffect, useMemo, useState, type FormEvent } from "react";

import PrototypeButton from "../../../workspace/components/PrototypeButton";
import PrototypeField from "../../../workspace/components/PrototypeField";
import PrototypeFormDrawer, { PrototypeFormCancelButton, PrototypeFormFooter, PrototypeFormSubmitButton } from "../../../workspace/components/PrototypeFormDrawer";
import PrototypeStatus from "../../../workspace/components/PrototypeStatus";
import { PrototypeBackendErrorBanner } from "../../../workspace/components/PrototypeServerState";
import type { GovernanceAuditEvent } from "../server/governance";
import type { BusinessSection } from "../../../app/routes";
import {
  defaultBusinessProfile,
  type BusinessProfileSettings,
} from "../../../workspace/features/company-admin/businessProfile";
import {
  getPlatformRoleTemplate,
  getRoleTemplate,
  getRoleTemplates,
  platformRoleTemplates,
  platformScopeSummary,
} from "../../../workspace/features/company-admin/companyAdministration";
import type {
  AccessScopeCatalog,
  AccessScopeGrant,
  AccessScopeKind,
  CompanyUser,
  CompanyUserStatus,
  ManagedModuleId,
  ModuleAccessAssignment,
  PlatformAccessAssignment,
  PlatformAccessModuleId,
} from "../../../workspace/features/company-admin/types";
import BusinessBrandingLetterheads, { type LetterheadAuthority } from "./BusinessBrandingLetterheads";

type RoleModuleId = ManagedModuleId | PlatformAccessModuleId;

export type BusinessAdministrationWorkspaceProps = {
  section: BusinessSection;
  businessId: string;
  businessName: string;
  businessMeta: string;
  users: CompanyUser[];
  activeUser: CompanyUser;
  phase2ScopeCatalog?: AccessScopeCatalog;
  businessProfileAuthority: {
    snapshot?: { profile: BusinessProfileSettings; revision: number; canManage: boolean };
    loading: boolean;
    saving: boolean;
    error?: unknown;
    onSave: (profile: BusinessProfileSettings, expectedRevision: number) => Promise<{ profile: BusinessProfileSettings; revision: number; canManage: boolean }>;
    onReload: () => void;
  };
  letterheadsAuthority?: LetterheadAuthority;
  usersAuthority: {
    snapshot?: { currentUserId: string; canManage: boolean; users: CompanyUser[]; credentialPolicy: { mfaEnrollmentIsUserControlled: boolean } };
    loading: boolean;
    saving: boolean;
    error?: unknown;
    onCreate: (input: { name: string; username: string; email: string; phone?: string; jobTitle?: string; status: CompanyUserStatus; password: string; requirePasswordChange: boolean }) => Promise<CompanyUser>;
    onUpdate: (userId: string, expectedRevision: number, changes: { name?: string; username?: string; email?: string; phone?: string; jobTitle?: string; status?: CompanyUserStatus; password?: string; requirePasswordChange?: boolean }) => Promise<CompanyUser>;
    onDeleteUnused: (userId: string, expectedRevision: number) => Promise<void>;
    onReload: () => void;
  };
  assignmentsAuthority?: {
    snapshot?: {
      canManage: boolean;
      mutationPolicy: { ownerAssignmentsImplicit: boolean; membershipRevisionRequired: boolean; assignmentRevisionRequired: boolean; requestIdRequired: boolean; completeReplacementPerUser: boolean; companyScopeCannotMix: boolean; unknownScopeTargetsFailClosed: boolean };
      modules: Array<{ id: RoleModuleId; label: string; scopeOptions: Array<{ value: AccessScopeKind; label: string }>; scopeCatalog: AccessScopeCatalog }>;
    };
    loading: boolean;
    saving: boolean;
    error?: unknown;
    onReplace: (userId: string, expectedMembershipRevision: number, assignments: Array<{ module: RoleModuleId; roleId: string; expectedRevision: number; permissionMode?: "inherit" | "custom"; customPermissions?: string[]; scopes: AccessScopeGrant[] }>, removedAssignmentRevisions: Partial<Record<RoleModuleId, number>>) => Promise<CompanyUser>;
    onReload: () => void;
  };
  auditAuthority: {
    error?: unknown;
    onLoad: (params: { q: string; area: "all" | "Access" | "Configuration" | "Organization" | "Integration"; page: number; pageSize: number }) => Promise<{ results: GovernanceAuditEvent[]; page: number; pageSize: number; total: number; pageCount: number }>;
  };
  rolesAuthority?: {
    snapshot?: {
      canManage: boolean;
      policy: { revision: number; requireMfaForPrivilegedUsers: boolean };
      mutationPolicy: {
        systemRolesImmutable: boolean;
        customRoleModuleImmutable: boolean;
        sensitivePermissionWritesOwnerOnly: boolean;
        assignedRolesCannotArchive: boolean;
        assignmentScopesManagedSeparately: boolean;
      };
      modules: Array<{
        id: RoleModuleId;
        label: string;
        permissions: Array<{ id: string; code: string; label: string; description: string; sensitive: boolean }>;
        roles: Array<{ id: string; module: RoleModuleId; code: string; label: string; description: string; system: boolean; active: boolean; revision: number; permissions: string[]; sensitivePermissionCount: number; assignedUsers: number }>;
      }>;
    };
    loading: boolean;
    saving: boolean;
    error?: unknown;
    onCreate: (input: { module: RoleModuleId; label: string; description: string; permissions: string[] }) => Promise<{ id: string; module: RoleModuleId; code: string; label: string; description: string; system: boolean; active: boolean; revision: number; permissions: string[]; sensitivePermissionCount: number; assignedUsers: number }>;
    onUpdate: (roleId: string, expectedRevision: number, changes: { label: string; description: string; permissions: string[] }) => Promise<{ id: string; module: RoleModuleId; code: string; label: string; description: string; system: boolean; active: boolean; revision: number; permissions: string[]; sensitivePermissionCount: number; assignedUsers: number }>;
    onArchive: (roleId: string, expectedRevision: number) => Promise<void>;
    onUpdatePolicy: (expectedRevision: number, requireMfaForPrivilegedUsers: boolean) => Promise<{ revision: number; requireMfaForPrivilegedUsers: boolean }>;
    onReload: () => void;
  };
};

type ServerRoleEditor = {
  mode: "create" | "edit" | "view";
  roleId?: string;
  module: RoleModuleId;
  label: string;
  description: string;
  permissions: string[];
  revision: number;
  assignedUsers: number;
  system: boolean;
};

type UserEditor = {
  mode: "create" | "edit";
  userId?: string;
  name: string;
  username: string;
  email: string;
  initialPassword: string;
  confirmPassword: string;
  requirePasswordChange: boolean;
  jobTitle: string;
  phone: string;
  status: CompanyUserStatus;
  mfaEnabled: boolean;
  documentsEnabled: boolean;
  documentsRoleId: string;
  zatcaEnabled: boolean;
  zatcaRoleId: string;
  zatcaScopeMode: "company" | "branch" | "egs-unit";
  zatcaScopeIds: string[];
};

const statusTone: Record<CompanyUserStatus, "success" | "warning" | "neutral"> = { active: "success", invited: "warning", suspended: "neutral", archived: "neutral" };

function initials(name: string) {
  return name.split(/\s+/).filter(Boolean).slice(0, 2).map((part) => part[0]?.toUpperCase()).join("");
}

function platformAssignment(user: CompanyUser | undefined, module: PlatformAccessModuleId) {
  return user?.platformAccess?.find((assignment) => assignment.module === module);
}

function zatcaScopeEditor(user: CompanyUser | undefined) {
  const assignment = platformAssignment(user, "zatca");
  const scopes = assignment?.scopes ?? [];
  if (!scopes.length || scopes.some((scope) => scope.scopeKind === "company")) return { mode: "company" as const, ids: [] as string[] };
  const egs = scopes.filter((scope) => scope.scopeKind === "egs-unit" && scope.scopeTargetId).map((scope) => scope.scopeTargetId!);
  if (egs.length) return { mode: "egs-unit" as const, ids: egs };
  return { mode: "branch" as const, ids: scopes.filter((scope) => scope.scopeKind === "branch" && scope.scopeTargetId).map((scope) => scope.scopeTargetId!) };
}

function buildZatcaScopes(mode: "company" | "branch" | "egs-unit", ids: string[], catalog: AccessScopeCatalog): AccessScopeGrant[] {
  if (mode === "company") return [{ id: `scope-zatca-company-${Date.now().toString(36)}`, scopeKind: "company", scopeLabel: "Entire business", scopeTargetId: "*" }];
  const values = catalog[mode] ?? [];
  return ids.map((id, index) => {
    const value = values.find((item) => item.id === id);
    return { id: `scope-zatca-${mode}-${index}-${Date.now().toString(36)}`, scopeKind: mode, scopeLabel: value?.label ?? id, scopeTargetId: id };
  });
}

function editorForUser(user?: CompanyUser): UserEditor {
  const documents = platformAssignment(user, "documents");
  const zatca = platformAssignment(user, "zatca");
  const zatcaScope = zatcaScopeEditor(user);
  return {
    mode: user ? "edit" : "create",
    userId: user?.id,
    name: user?.name ?? "",
    username: user?.username ?? user?.email.split("@")[0] ?? "",
    email: user?.email ?? "",
    initialPassword: "",
    confirmPassword: "",
    requirePasswordChange: user ? user.credentialState !== "ready" : true,
    jobTitle: user?.jobTitle ?? "",
    phone: user?.phone ?? "",
    status: user?.status ?? "active",
    mfaEnabled: user?.mfaEnabled ?? false,
    documentsEnabled: Boolean(documents),
    documentsRoleId: documents?.roleId ?? "documents-viewer",
    zatcaEnabled: Boolean(zatca),
    zatcaRoleId: zatca?.roleId ?? "zatca-viewer",
    zatcaScopeMode: zatcaScope.mode,
    zatcaScopeIds: zatcaScope.ids,
  };
}

export default function BusinessAdministrationWorkspace({
  section,
  businessId,
  businessName,
  businessMeta,
  users,
  activeUser,
  phase2ScopeCatalog = {},
  businessProfileAuthority,
  letterheadsAuthority,
  usersAuthority,
  assignmentsAuthority,
  rolesAuthority,
  auditAuthority,
  productionAuthority = false,
}: BusinessAdministrationWorkspaceProps & { productionAuthority?: boolean }) {
  const initialProfile = businessProfileAuthority?.snapshot?.profile
    ?? defaultBusinessProfile(businessId, businessName);
  const [savedProfile, setSavedProfile] = useState<BusinessProfileSettings>(() => initialProfile);
  const [profileDraft, setProfileDraft] = useState<BusinessProfileSettings>(() => initialProfile);
  const [profileRevision, setProfileRevision] = useState(() => businessProfileAuthority?.snapshot?.revision ?? 1);
  const [profileFeedback, setProfileFeedback] = useState("");
  const [userQuery, setUserQuery] = useState("");
  const [userStatusFilter, setUserStatusFilter] = useState<"all" | CompanyUserStatus>("all");
  const [userPage, setUserPage] = useState(1);
  const [userPageSize, setUserPageSize] = useState(25);
  const [userEditor, setUserEditor] = useState<UserEditor | null>(null);
  const [userEditorBaseline, setUserEditorBaseline] = useState("");
  const [userError, setUserError] = useState("");
  const [roleModule, setRoleModule] = useState<RoleModuleId>("documents");
  const [serverRoleEditor, setServerRoleEditor] = useState<ServerRoleEditor | null>(null);
  const [serverRoleError, setServerRoleError] = useState("");
  const [auditQuery, setAuditQuery] = useState("");
  const [auditArea, setAuditArea] = useState<"all" | "Access" | "Configuration" | "Organization" | "Integration">("all");
  const [auditPage, setAuditPage] = useState(1);
  const [auditPageSize, setAuditPageSize] = useState(25);
  const [serverAudit, setServerAudit] = useState<{ results: GovernanceAuditEvent[]; page: number; pageSize: number; total: number; pageCount: number } | null>(null);
  const [serverAuditLoading, setServerAuditLoading] = useState(false);
  const [serverAuditError, setServerAuditError] = useState("");
  const assignmentAuthorityFor = (module: RoleModuleId) => assignmentsAuthority?.snapshot?.modules.find((item) => item.id === module);
  const accessEditorCanManage = !usersAuthority || assignmentsAuthority?.snapshot?.canManage === true;
  const accessEditorSaving = Boolean(assignmentsAuthority?.saving);
  const authoritativeZatcaScopeCatalog = assignmentsAuthority ? (assignmentAuthorityFor("zatca")?.scopeCatalog ?? {}) : phase2ScopeCatalog;
  const serverRoleOptions = (module: RoleModuleId) => {
    const serverModule = rolesAuthority?.snapshot?.modules.find((item) => item.id === module);
    if (serverModule) return serverModule.roles.filter((role) => role.active).map((role) => ({ label: role.label, value: role.code }));
    if (module === "payroll" || module === "inventory") return getRoleTemplates(module).map((role) => ({ label: role.label, value: role.id }));
    return platformRoleTemplates[module].map((role) => ({ label: role.label, value: role.id }));
  };
  const serverRoleLabel = (module: RoleModuleId, roleId: string) => rolesAuthority?.snapshot?.modules.find((item) => item.id === module)?.roles.find((role) => role.code === roleId)?.label
    ?? (module === "payroll" || module === "inventory" ? getRoleTemplate(module, roleId).label : getPlatformRoleTemplate(module, roleId).label);
  const allUserAssignments = (user: CompanyUser) => [...user.assignments, ...(user.platformAccess ?? [])] as Array<ModuleAccessAssignment | PlatformAccessAssignment>;

  const userAccessEditorReadOnly = Boolean(usersAuthority) && (!accessEditorCanManage || Boolean(userEditor?.userId && users.find((user) => user.id === userEditor.userId)?.isOwner));

  async function replaceAuthoritativeAssignments(user: CompanyUser, desiredAssignments: Array<ModuleAccessAssignment | PlatformAccessAssignment>) {
    if (!assignmentsAuthority) return user;
    if (!assignmentsAuthority.snapshot?.canManage) throw new Error("Only the business owner can manage shared module assignments and scopes.");
    if (user.isOwner) return user;
    const currentAssignments = allUserAssignments(user);
    const desiredModules = new Set(desiredAssignments.map((assignment) => assignment.module));
    const removedAssignmentRevisions: Partial<Record<RoleModuleId, number>> = {};
    for (const current of currentAssignments) {
      if (!desiredModules.has(current.module) && current.assignmentId) removedAssignmentRevisions[current.module] = current.revision ?? 0;
    }
    const writes = desiredAssignments.map((assignment) => {
      const current = currentAssignments.find((item) => item.module === assignment.module);
      const scopes = assignment.scopes?.length
        ? assignment.scopes
        : [{ id: `scope-${assignment.module}-company`, scopeKind: "company" as const, scopeLabel: "Entire business", scopeTargetId: "*" }];
      return {
        module: assignment.module,
        roleId: assignment.roleId,
        expectedRevision: current?.revision ?? 0,
        permissionMode: assignment.customPermissions ? "custom" as const : "inherit" as const,
        ...(assignment.customPermissions ? { customPermissions: assignment.customPermissions } : {}),
        scopes,
      };
    });
    return assignmentsAuthority.onReplace(user.id, user.revision ?? 0, writes, removedAssignmentRevisions);
  }

  useEffect(() => {
    const snapshot = businessProfileAuthority.snapshot;
    const profile = snapshot?.profile ?? defaultBusinessProfile(businessId, businessName);
    setSavedProfile(profile);
    setProfileDraft(profile);
    setProfileRevision(snapshot?.revision ?? 1);
    setProfileFeedback("");
  }, [businessId, businessName, businessProfileAuthority?.snapshot?.revision]);

  useEffect(() => {
    if (!auditAuthority || section !== "audit") return undefined;
    let cancelled = false;
    const timer = window.setTimeout(() => {
      setServerAuditLoading(true);
      setServerAuditError("");
      void auditAuthority.onLoad({ q: auditQuery, area: auditArea, page: auditPage, pageSize: auditPageSize }).then((snapshot) => {
        if (!cancelled) {
          setServerAudit(snapshot);
          setServerAuditLoading(false);
        }
      }).catch(() => {
        if (!cancelled) {
          setServerAuditError("The governance audit could not be loaded from the server.");
          setServerAuditLoading(false);
        }
      });
    }, 220);
    return () => { cancelled = true; window.clearTimeout(timer); };
  }, [auditArea, auditAuthority, auditPage, auditPageSize, auditQuery, businessId, section]);

  const profileDirty = useMemo(() => JSON.stringify(profileDraft) !== JSON.stringify(savedProfile), [profileDraft, savedProfile]);

  useEffect(() => {
    if (!profileDirty) return undefined;
    const guard = (event: BeforeUnloadEvent) => { event.preventDefault(); event.returnValue = ""; };
    window.addEventListener("beforeunload", guard);
    return () => window.removeEventListener("beforeunload", guard);
  }, [profileDirty]);

  useEffect(() => { setUserPage(1); }, [userQuery, userStatusFilter, businessId]);

  const activeUsers = users.filter((user) => user.status === "active");
  const credentialAttentionUsers = users.filter((user) => user.status !== "archived" && user.credentialState && user.credentialState !== "ready");
  const archivedUsers = users.filter((user) => user.status === "archived");
  function openUserEditor(user?: CompanyUser) {
    const next = editorForUser(user);
    setUserError("");
    setUserEditorBaseline(JSON.stringify(next));
    setUserEditor(next);
  }

  async function saveUser(event: FormEvent) {
    event.preventDefault();
    if (!userEditor) return;
    const name = userEditor.name.trim();
    const username = userEditor.username.trim().toLocaleLowerCase();
    const email = userEditor.email.trim().toLowerCase();
    const password = userEditor.initialPassword;
    const confirmPassword = userEditor.confirmPassword;
    const changingPassword = Boolean(password || confirmPassword);
    const existing = users.find((user) => user.id === userEditor.userId);
    if (!name) { setUserError("Name is required."); return; }
    if (!/^[a-z0-9][a-z0-9._-]{2,31}$/.test(username)) { setUserError("Username must be 3–32 characters and use letters, numbers, dot, underscore or hyphen."); return; }
    if (!/^\S+@\S+\.\S+$/.test(email)) { setUserError("Enter a valid email address."); return; }
    if (users.some((user) => user.username?.toLocaleLowerCase() === username && user.id !== userEditor.userId)) { setUserError("This username is already used inside the business."); return; }
    if (users.some((user) => user.email.toLowerCase() === email && user.id !== userEditor.userId)) { setUserError("A business user with this email already exists."); return; }
    if (userEditor.mode === "create" && !password) { setUserError("Set an initial password for this business user."); return; }
    if (changingPassword && password.length < 8) { setUserError("The initial or reset password must contain at least 8 characters."); return; }
    if (changingPassword && password !== confirmPassword) { setUserError("Password confirmation does not match."); return; }
    if (userEditor.userId === activeUser.id && (userEditor.status === "suspended" || userEditor.status === "archived")) { setUserError("You cannot suspend or archive the signed-in user for the current business."); return; }
    if (existing?.isOwner && userEditor.status !== "active") { setUserError("The Business Owner must remain active. Transfer ownership through a dedicated ownership workflow before changing this identity."); return; }
    if (userEditor.zatcaEnabled && userEditor.zatcaScopeMode !== "company" && !userEditor.zatcaScopeIds.length) { setUserError("Select at least one ZATCA branch or invoicing unit, or use Entire business."); return; }

    const platformAccess: PlatformAccessAssignment[] = [];
    if (userEditor.documentsEnabled) platformAccess.push({ module: "documents", roleId: userEditor.documentsRoleId, scopes: [{ id: `scope-documents-company-${Date.now().toString(36)}`, scopeKind: "company", scopeLabel: "Entire business", scopeTargetId: "*" }] });
    if (userEditor.zatcaEnabled) platformAccess.push({ module: "zatca", roleId: userEditor.zatcaRoleId, scopes: buildZatcaScopes(userEditor.zatcaScopeMode, userEditor.zatcaScopeIds, authoritativeZatcaScopeCatalog) });
    if (!usersAuthority.snapshot?.canManage) { setUserError("Only the business owner can manage business identities and credentials."); return; }
    let serverUser: CompanyUser;
    try {
      serverUser = userEditor.mode === "create"
        ? await usersAuthority.onCreate({ name, username, email, phone: userEditor.phone.trim() || undefined, jobTitle: userEditor.jobTitle.trim() || undefined, status: userEditor.status, password, requirePasswordChange: userEditor.requirePasswordChange })
        : await usersAuthority.onUpdate(userEditor.userId!, existing?.revision ?? 0, { name, username, email, phone: userEditor.phone.trim() || undefined, jobTitle: userEditor.jobTitle.trim() || undefined, status: userEditor.status, ...(changingPassword ? { password } : {}), requirePasswordChange: userEditor.requirePasswordChange });
    } catch (error) {
      const detail = (error as { response?: { data?: { detail?: string; username?: string | string[]; email?: string | string[]; password?: string | string[]; status?: string | string[] } } })?.response?.data;
      const first = detail?.detail ?? detail?.username ?? detail?.email ?? detail?.password ?? detail?.status;
      setUserError(Array.isArray(first) ? first.join(" ") : first || "The server could not save this business user. Reload the latest record and try again.");
      return;
    }

    if (assignmentsAuthority && !serverUser.isOwner) {
      try {
        await replaceAuthoritativeAssignments(serverUser, platformAccess);
      } catch (error) {
        if (userEditor.mode === "create") {
          setUserEditor((current) => current ? { ...current, mode: "edit", userId: serverUser.id, status: serverUser.status } : current);
          setUserEditorBaseline(JSON.stringify(editorForUser(serverUser)));
        }
        const detail = (error as { response?: { data?: { detail?: string; scopes?: string | string[]; roleId?: string | string[]; assignments?: string | string[] } } })?.response?.data;
        const first = detail?.detail ?? detail?.scopes ?? detail?.roleId ?? detail?.assignments;
        const reason = Array.isArray(first) ? first.join(" ") : first;
        setUserError(`The business identity was saved, but its product access was not updated.${reason ? ` ${reason}` : " Reload the latest access snapshot and retry the assignment."}`);
        return;
      }
    }

    setUserEditor(null);
    setUserEditorBaseline("");
    setUserError("");
  }

  async function updateManagedUserStatus(nextStatus: "active" | "suspended" | "archived") {
    if (!userEditor?.userId || users.find((user) => user.id === userEditor.userId)?.isOwner || userEditor.userId === activeUser.id) return;
    const target = users.find((user) => user.id === userEditor.userId);
    if (!target) return;
    try {
      const serverUser = await usersAuthority.onUpdate(target.id, target.revision ?? 0, { status: nextStatus });
      setUserEditor((current) => current ? { ...current, status: serverUser.status } : current);
      setUserError("");
    } catch {
      setUserError("The user lifecycle changed on the server. Reload the latest record before retrying.");
    }
  }

  async function deleteUnusedBusinessUser() {
    if (!userEditor?.userId || users.find((user) => user.id === userEditor.userId)?.isOwner || userEditor.userId === activeUser.id) return;
    const target = users.find((user) => user.id === userEditor.userId);
    if (target?.canDelete !== true) return;
    try {
      await usersAuthority.onDeleteUnused(target.id, target.revision ?? 0);
      setUserEditor(null);
      setUserEditorBaseline("");
      setUserError("");
    } catch {
      setUserError("This identity now has activity or access that must be retained. Archive it instead.");
    }
  }

  function renderProfile() {
    const profileErrors = {
      legalName: profileDraft.legalName.trim() ? "" : "Legal business name is required.",
      displayName: profileDraft.displayName.trim() ? "" : "Display name is required.",
      businessEmail: !profileDraft.businessEmail.trim() || /^\S+@\S+\.\S+$/.test(profileDraft.businessEmail.trim()) ? "" : "Enter a valid business email address.",
      vatNumber: !profileDraft.vatNumber.trim() || profileDraft.country !== "Saudi Arabia" || /^\d{15}$/.test(profileDraft.vatNumber.replace(/\s/g, "")) ? "" : "Saudi VAT numbers must contain 15 digits.",
    };
    const profileValid = !Object.values(profileErrors).some(Boolean);
    const profileReadOnly = Boolean(businessProfileAuthority && businessProfileAuthority.snapshot?.canManage !== true);
    const saveProfile = async () => {
      if (!profileValid) { setProfileFeedback("Correct the highlighted profile fields before saving."); return; }
      const normalized = { ...profileDraft, legalName: profileDraft.legalName.trim(), displayName: profileDraft.displayName.trim(), businessEmail: profileDraft.businessEmail.trim(), vatNumber: profileDraft.vatNumber.replace(/\s/g, "") };
      if (profileReadOnly) { setProfileFeedback("Only the business owner can update this profile."); return; }
      setProfileFeedback("Saving business profile…");
      try {
        const snapshot = await businessProfileAuthority.onSave(normalized, profileRevision);
        setSavedProfile(snapshot.profile);
        setProfileDraft(snapshot.profile);
        setProfileRevision(snapshot.revision);
        setProfileFeedback("Business profile saved.");
      } catch {
        setProfileFeedback("Business profile was not saved. Review the server message and reload the latest profile if it changed elsewhere.");
      }
    };
    const discardProfile = () => { setProfileDraft(savedProfile); setProfileFeedback("Unsaved profile changes discarded."); };
    const updateProfile = <K extends keyof BusinessProfileSettings>(key: K, value: BusinessProfileSettings[K]) => { setProfileFeedback(""); setProfileDraft((current) => ({ ...current, [key]: value })); };
    if (businessProfileAuthority?.loading && !businessProfileAuthority.snapshot) return <div className="ui-v2-company-control-content ui-v2-ba3-profile"><section className="ui-v2-surface ui-v2-ba3-profile-context"><div><div><small>Business profile</small><strong>Loading authoritative profile…</strong><p>Reading the latest business identity and regional defaults from the server.</p></div></div></section></div>;
    if (businessProfileAuthority?.error && !businessProfileAuthority.snapshot) return <div className="ui-v2-company-control-content ui-v2-ba3-profile"><PrototypeBackendErrorBanner error={businessProfileAuthority.error} onRetry={businessProfileAuthority.onReload} /></div>;
    return <>
    <div className="ui-v2-company-control-content ui-v2-ba3-profile">
      {businessProfileAuthority?.error ? <PrototypeBackendErrorBanner error={businessProfileAuthority.error} onRetry={businessProfileAuthority.onReload} onReviewLatest={businessProfileAuthority.onReload} /> : null}
      <section className="ui-v2-surface ui-v2-ba3-profile-context">
        <div><span className="ui-v2-ba3-profile-mark">{initials(profileDraft.displayName || businessName)}</span><div><small>Business profile</small><strong>{profileDraft.displayName || businessName}</strong><p>{profileDraft.legalName || "Legal business name not set"}</p></div></div>
        <div><PrototypeStatus tone="success">Active</PrototypeStatus><span>{profileDraft.country} · {profileDraft.currency}</span></div>
      </section>

      <section className="ui-v2-surface ui-v2-ba3-form-section">
        <header><div><h2>Business identity</h2><p>Legal and display information used across business records and administration.</p></div></header>
        <div className="ui-v2-form-grid ui-v2-ba3-form-grid">
          <PrototypeField className="ui-v2-col-6" label="Legal business name" required error={profileErrors.legalName || undefined} value={profileDraft.legalName} disabled={profileReadOnly} onChange={(event) => updateProfile("legalName", event.target.value)} />
        <PrototypeField className="ui-v2-col-6" label="Arabic legal name" value={profileDraft.legalNameAr ?? ""} onChange={(event) => updateProfile("legalNameAr", event.target.value)} disabled={profileReadOnly} />
        <PrototypeField className="ui-v2-col-12" label="Registered seller address" value={profileDraft.registeredAddress ?? ""} onChange={(event) => updateProfile("registeredAddress", event.target.value)} disabled={profileReadOnly} help="Required to issue Phase 1 tax invoices using this business’s seller details." />
          <PrototypeField className="ui-v2-col-6" label="Display name" required error={profileErrors.displayName || undefined} value={profileDraft.displayName} disabled={profileReadOnly} onChange={(event) => updateProfile("displayName", event.target.value)} />
          <PrototypeField className="ui-v2-col-6" label="Commercial registration" value={profileDraft.crNumber} disabled={profileReadOnly} onChange={(event) => updateProfile("crNumber", event.target.value)} placeholder="Commercial registration number" />
          <PrototypeField className="ui-v2-col-6" label="VAT / Tax number" error={profileErrors.vatNumber || undefined} value={profileDraft.vatNumber} disabled={profileReadOnly} onChange={(event) => updateProfile("vatNumber", event.target.value)} placeholder="15-digit VAT number" />
        </div>
      </section>

      <section className="ui-v2-surface ui-v2-ba3-form-section">
        <header><div><h2>Business contact</h2><p>Contact details belonging to this business, not the signed-in user's personal profile.</p></div></header>
        <div className="ui-v2-form-grid ui-v2-ba3-form-grid">
          <PrototypeField className="ui-v2-col-6" label="Business email" type="email" error={profileErrors.businessEmail || undefined} value={profileDraft.businessEmail} disabled={profileReadOnly} onChange={(event) => updateProfile("businessEmail", event.target.value)} placeholder="finance@company.com" />
          <PrototypeField className="ui-v2-col-6" label="Business phone" value={profileDraft.phone} disabled={profileReadOnly} onChange={(event) => updateProfile("phone", event.target.value)} placeholder="+966" />
          <PrototypeField className="ui-v2-col-6" label="Website" value={profileDraft.website} disabled={profileReadOnly} onChange={(event) => updateProfile("website", event.target.value)} placeholder="company.com" />
        </div>
      </section>

      <section className="ui-v2-surface ui-v2-ba3-form-section">
        <header><div><h2>Regional & financial defaults</h2><p>Defaults applied to this business. Personal language and appearance preferences remain in the user account menu.</p></div></header>
        <div className="ui-v2-form-grid ui-v2-ba3-form-grid">
          <PrototypeField className="ui-v2-col-4" label="Country" kind="select" value={profileDraft.country} disabled={profileReadOnly} onChange={(event) => updateProfile("country", event.target.value)} options={[{ label: "Saudi Arabia", value: "Saudi Arabia" }, { label: "United Arab Emirates", value: "United Arab Emirates" }]} />
          <PrototypeField className="ui-v2-col-4" label="Default currency" kind="select" value={profileDraft.currency} disabled={profileReadOnly} onChange={(event) => updateProfile("currency", event.target.value)} options={[{ label: "SAR — Saudi Riyal", value: "SAR" }, { label: "USD — US Dollar", value: "USD" }, { label: "AED — UAE Dirham", value: "AED" }]} />
          <PrototypeField className="ui-v2-col-4" label="Fiscal year starts" kind="select" value={profileDraft.fiscalYearStart} disabled={profileReadOnly} onChange={(event) => updateProfile("fiscalYearStart", event.target.value)} options={["January", "April", "July", "October"].map((value) => ({ label: value, value }))} />
          <PrototypeField className="ui-v2-col-4" label="Timezone" kind="select" value={profileDraft.timezone} disabled={profileReadOnly} onChange={(event) => updateProfile("timezone", event.target.value)} options={[{ label: "Asia/Riyadh (UTC+3)", value: "Asia/Riyadh" }, { label: "Asia/Dubai (UTC+4)", value: "Asia/Dubai" }]} />
          <PrototypeField className="ui-v2-col-4" label="Business language" kind="select" value={profileDraft.language} disabled={profileReadOnly} onChange={(event) => updateProfile("language", event.target.value)} options={[{ label: "English + Arabic", value: "English + Arabic" }, { label: "English", value: "English" }, { label: "Arabic", value: "Arabic" }]} />
          <PrototypeField className="ui-v2-col-4" label="Date format" kind="select" value={profileDraft.dateFormat} disabled={profileReadOnly} onChange={(event) => updateProfile("dateFormat", event.target.value)} options={[{ label: "DD MMM YYYY", value: "DD MMM YYYY" }, { label: "DD/MM/YYYY", value: "DD/MM/YYYY" }, { label: "YYYY-MM-DD", value: "YYYY-MM-DD" }]} />
        </div>
        <footer className="ui-v2-ba3-savebar"><span role="status" aria-live="polite">{profileFeedback || (profileDirty ? "You have unsaved business profile changes. Draft is preserved for this business." : "Business profile is up to date.")}</span><div>{profileDirty ? <PrototypeButton onClick={discardProfile}>Discard</PrototypeButton> : null}<PrototypeButton variant="primary" disabled={!profileDirty || profileReadOnly || businessProfileAuthority?.saving === true} onClick={() => { void saveProfile(); }}><Check size={14} />{businessProfileAuthority?.saving ? "Saving…" : "Save business profile"}</PrototypeButton></div></footer>
      </section>
    </div>
    </>;
  }

  function renderUsers() {
    if (usersAuthority?.loading && !usersAuthority.snapshot) return <div className="ui-v2-company-control-content ui-v2-users66-page"><section className="ui-v2-surface ui-v2-users66-ownership"><div><span><Users size={17} /></span><div><strong>Loading authoritative business users…</strong><p>Reading identities, membership lifecycle and retained module access from the server.</p></div></div></section></div>;
    if (usersAuthority?.error && !usersAuthority.snapshot) return <div className="ui-v2-company-control-content ui-v2-users66-page"><PrototypeBackendErrorBanner error={usersAuthority.error} onRetry={usersAuthority.onReload} /></div>;
    if (usersAuthority && ((assignmentsAuthority?.loading && !assignmentsAuthority.snapshot) || (rolesAuthority?.loading && !rolesAuthority.snapshot))) return <div className="ui-v2-company-control-content ui-v2-users66-page"><section className="ui-v2-surface ui-v2-users66-ownership"><div><span><ShieldCheck size={17} /></span><div><strong>Loading authoritative access controls…</strong><p>Reading the shared role library, exact permissions and published module scope catalogs.</p></div></div></section></div>;
    if (usersAuthority && ((!assignmentsAuthority?.snapshot && assignmentsAuthority?.error) || (!rolesAuthority?.snapshot && rolesAuthority?.error))) return <div className="ui-v2-company-control-content ui-v2-users66-page"><PrototypeBackendErrorBanner error={assignmentsAuthority?.error ?? rolesAuthority?.error} onRetry={() => { assignmentsAuthority?.onReload(); rolesAuthority?.onReload(); }} /></div>;
    const privileged = activeUsers.filter((user) => user.isOwner || user.platformAccess?.some(({ roleId }) => /owner|admin|manager/.test(roleId)));
    const privilegedWithoutMfa = privileged.filter((user) => !user.mfaEnabled);
    const query = userQuery.trim().toLowerCase();
    const filtered = users.filter((user) => (userStatusFilter === "all" || user.status === userStatusFilter) && (!query || [
      user.name,
      user.username ?? "",
      user.email,
      user.jobTitle ?? "",
      ...user.assignments.map((assignment) => serverRoleLabel(assignment.module, assignment.roleId)),
      ...(user.platformAccess ?? []).map((assignment) => serverRoleLabel(assignment.module, assignment.roleId)),
    ].some((value) => value.toLowerCase().includes(query))));
    const pageCount = Math.max(1, Math.ceil(filtered.length / userPageSize));
    const safePage = Math.min(userPage, pageCount);
    const visibleUsers = filtered.slice((safePage - 1) * userPageSize, safePage * userPageSize);
    const firstVisible = filtered.length ? (safePage - 1) * userPageSize + 1 : 0;
    const lastVisible = Math.min(safePage * userPageSize, filtered.length);
    return <div className="ui-v2-company-control-content ui-v2-ba3-users ui-v2-users66-page">
      {usersAuthority?.error ? <PrototypeBackendErrorBanner error={usersAuthority.error} onRetry={usersAuthority.onReload} onReviewLatest={usersAuthority.onReload} /> : null}
      <section className="ui-v2-surface ui-v2-users66-ownership">
        <div><span><Users size={17} /></span><div><strong>Owner-managed business identities</strong><p>Users created here belong to this business. They do not receive an independent subscription and cannot consume a paid seat.</p></div></div>
        <div><strong>Unlimited internal users</strong><small>Assign invoice, compliance, and review responsibilities to your team.</small></div>
      </section>
      <div className="ui-v2-ba3-compact-stats ui-v2-users66-stats"><article><strong>{activeUsers.length}</strong><span>Active users</span></article><article data-warning={credentialAttentionUsers.length > 0}><strong>{credentialAttentionUsers.length}</strong><span>Credential actions</span></article><article><strong>{privileged.length}</strong><span>Privileged users</span></article><article data-warning={privilegedWithoutMfa.length > 0}><strong>{privilegedWithoutMfa.length}</strong><span>Privileged MFA gaps</span></article></div>
      <section className="ui-v2-surface ui-v2-ba3-directory ui-v2-users66-directory">
        <header className="ui-v2-ba3-directory-toolbar"><div className="ui-v2-business-admin-search"><Search size={15} /><input aria-label="Search business users" value={userQuery} onChange={(event) => setUserQuery(event.target.value)} placeholder="Search name, username, email or role" /></div><select className="ui-v2-select ui-v2-ba3-status-filter" aria-label="Filter users by status" value={userStatusFilter} onChange={(event) => setUserStatusFilter(event.target.value as "all" | CompanyUserStatus)}><option value="all">All statuses</option><option value="active">Active</option><option value="invited">Setup pending</option><option value="suspended">Suspended</option><option value="archived">Archived</option></select><div className="ui-v2-ba3-directory-actions"><PrototypeButton size="sm" variant="primary" disabled={usersAuthority ? usersAuthority.snapshot?.canManage !== true : false} onClick={() => openUserEditor()}><Plus size={14} />Create user</PrototypeButton></div></header>
        <div className="ui-v2-company-control-table-wrap"><table className="ui-v2-company-control-table ui-v2-ba3-user-table ui-v2-users66-table"><thead><tr><th scope="col">User</th><th scope="col">Username</th><th scope="col">Status</th><th scope="col">Product access</th><th scope="col">Data scope</th><th scope="col">Credentials</th><th scope="col">Last activity</th><th scope="col" aria-label="Actions" /></tr></thead><tbody>{visibleUsers.map((user) => {
          const documents = platformAssignment(user, "documents");
          const zatca = platformAssignment(user, "zatca");
          const modules = [
            documents ? { label: `Docs · ${serverRoleLabel("documents", documents.roleId)}` } : null,
            zatca ? { label: `ZATCA · ${serverRoleLabel("zatca", zatca.roleId)}` } : null,
          ].filter((item): item is { label: string } => Boolean(item));
          const scopes = [
            zatca ? `ZATCA · ${platformScopeSummary(user, "zatca")}` : "",
          ].filter(Boolean);
          const credentialLabel = user.credentialState === "password-change-required" ? "Password change required" : user.credentialState === "reset-required" ? "Reset required" : "Ready";
          const credentialTone = user.credentialState && user.credentialState !== "ready" ? "warning" as const : "success" as const;
          const statusLabel = user.status === "invited" ? "Setup pending" : user.status.charAt(0).toUpperCase() + user.status.slice(1);
          return <tr key={user.id} data-status={user.status}><td><button type="button" className="ui-v2-ba3-user-identity" onClick={() => openUserEditor(user)}><span className="ui-v2-business-admin-avatar">{initials(user.name)}</span><span><strong>{user.name}</strong><small>{user.jobTitle ?? user.email}</small><em>{user.email}</em></span></button></td><td><span className="ui-v2-users66-username">@{user.username ?? user.email.split("@")[0]}</span>{user.isOwner === true ? <small className="ui-v2-users66-owner-label">Business owner</small> : null}</td><td><PrototypeStatus tone={statusTone[user.status]}>{statusLabel}</PrototypeStatus></td><td><div className="ui-v2-ba3-module-chips">{modules.length ? modules.map((item) => <span key={item.label}>{item.label}</span>) : <span data-muted="true">No access</span>}</div></td><td><div className="ui-v2-ba3-scope-summary">{scopes.length ? scopes.map((scope) => <small key={scope}>{scope}</small>) : <small>Business-wide platform access only</small>}</div></td><td><div className="ui-v2-users66-credential"><PrototypeStatus tone={credentialTone}>{credentialLabel}</PrototypeStatus><span className="ui-v2-business-admin-mfa" data-enabled={user.mfaEnabled}><KeyRound size={13} />{user.mfaEnabled ? "MFA enabled" : "MFA off"}</span></div></td><td><span className="ui-v2-ba3-last-active">{user.lastActive}</span></td><td><button type="button" className="ui-v2-ba3-row-action" onClick={() => openUserEditor(user)} aria-label={`Open ${user.name}`}><ChevronRight size={15} /></button></td></tr>;
        })}</tbody></table>{!filtered.length ? <div className="ui-v2-ba3-empty"><Users size={18} /><strong>No users found</strong><span>{userQuery || userStatusFilter !== "all" ? "No business users match the current search or status filter." : "Create the first operator under this business owner."}</span></div> : null}</div>
        <footer className="ui-v2-ba4-table-footer" aria-label="Business users pagination"><span aria-live="polite">Showing {firstVisible}–{lastVisible} of {filtered.length} users{archivedUsers.length ? ` · ${archivedUsers.length} archived retained for history` : ""}</span><div className="ui-v2-ba4-page-size"><label htmlFor="business-users-page-size">Rows per page</label><select id="business-users-page-size" className="ui-v2-select" value={userPageSize} onChange={(event) => { setUserPageSize(Number(event.target.value)); setUserPage(1); }}><option value={25}>25</option><option value={50}>50</option><option value={100}>100</option></select></div><div className="ui-v2-ba4-pagination-actions"><PrototypeButton size="sm" disabled={safePage <= 1} onClick={() => setUserPage(1)}>First</PrototypeButton><PrototypeButton size="sm" disabled={safePage <= 1} onClick={() => setUserPage((page) => Math.max(1, page - 1))}>Previous</PrototypeButton><span>Page {safePage} of {pageCount}</span><PrototypeButton size="sm" disabled={safePage >= pageCount} onClick={() => setUserPage((page) => Math.min(pageCount, page + 1))}>Next</PrototypeButton><PrototypeButton size="sm" disabled={safePage >= pageCount} onClick={() => setUserPage(pageCount)}>Last</PrototypeButton></div></footer>
      </section>
    </div>;
  }

  function openServerRoleEditor(role?: { id: string; module: RoleModuleId; label: string; description: string; permissions: string[]; revision: number; assignedUsers: number; system: boolean }) {
    setServerRoleError("");
    setServerRoleEditor(role ? { mode: role.system ? "view" : "edit", roleId: role.id, module: role.module, label: role.label, description: role.description, permissions: [...role.permissions], revision: role.revision, assignedUsers: role.assignedUsers, system: role.system } : { mode: "create", module: roleModule, label: "", description: "", permissions: [], revision: 0, assignedUsers: 0, system: false });
  }

  async function saveServerRole(event: FormEvent) {
    event.preventDefault();
    if (!rolesAuthority || !serverRoleEditor || serverRoleEditor.mode === "view") return;
    const label = serverRoleEditor.label.trim();
    if (!label) { setServerRoleError("Role name is required."); return; }
    if (!serverRoleEditor.permissions.length) { setServerRoleError("Select at least one permission for this role."); return; }
    try {
      if (serverRoleEditor.mode === "create") {
        await rolesAuthority.onCreate({ module: serverRoleEditor.module, label, description: serverRoleEditor.description.trim(), permissions: serverRoleEditor.permissions });
      } else if (serverRoleEditor.roleId) {
        await rolesAuthority.onUpdate(serverRoleEditor.roleId, serverRoleEditor.revision, { label, description: serverRoleEditor.description.trim(), permissions: serverRoleEditor.permissions });
      }
      setServerRoleEditor(null);
      setServerRoleError("");
    } catch (error) {
      const detail = (error as { response?: { data?: { detail?: string; permissions?: string | string[]; expectedRevision?: string | string[] } } })?.response?.data;
      const first = detail?.detail ?? detail?.permissions ?? detail?.expectedRevision;
      setServerRoleError(Array.isArray(first) ? first.join(" ") : first || "The role changed or could not be saved. Reload the authoritative role library and try again.");
    }
  }

  async function archiveServerRole() {
    if (!rolesAuthority || !serverRoleEditor?.roleId || serverRoleEditor.system || serverRoleEditor.mode === "create") return;
    if (serverRoleEditor.assignedUsers > 0) { setServerRoleError("Reassign all users before archiving this role."); return; }
    try {
      await rolesAuthority.onArchive(serverRoleEditor.roleId, serverRoleEditor.revision);
      setServerRoleEditor(null);
      setServerRoleError("");
    } catch (error) {
      const detail = (error as { response?: { data?: { detail?: string } } })?.response?.data?.detail;
      setServerRoleError(detail || "This role is still referenced by access or an approval workflow and cannot be archived yet.");
    }
  }

  function renderRoles() {
    const roleModules: Array<{ id: RoleModuleId; label: string; icon: LucideIcon }> = [
      { id: "documents", label: "ZATCA Phase 1", icon: Layers3 },
      { id: "zatca", label: "ZATCA Phase 2", icon: ShieldCheck },
    ];
    const selectedModule = roleModules.find((item) => item.id === roleModule) ?? roleModules[0];
    const SelectedModuleIcon = selectedModule.icon;

    if (rolesAuthority) {
      if (rolesAuthority.loading && !rolesAuthority.snapshot) return <div className="ui-v2-company-control-content ui-v2-ba3-roles"><section className="ui-v2-surface ui-v2-ba3-role-library"><header><div><span className="ui-v2-eyebrow">Role library</span><h2>Loading authoritative roles…</h2><p>Reading the permission catalog and reusable role templates for this business.</p></div></header></section></div>;
      if (rolesAuthority.error && !rolesAuthority.snapshot) return <div className="ui-v2-company-control-content ui-v2-ba3-roles"><PrototypeBackendErrorBanner error={rolesAuthority.error} onRetry={rolesAuthority.onReload} /></div>;
      const moduleSnapshot = rolesAuthority.snapshot?.modules.find((item) => item.id === roleModule);
      const roles = moduleSnapshot?.roles ?? [];
      const policy = rolesAuthority.snapshot?.policy;
      const canManage = rolesAuthority.snapshot?.canManage === true;
      const updateMfaPolicy = async (required: boolean) => {
        if (!policy || !canManage || rolesAuthority.saving) return;
        try {
          await rolesAuthority.onUpdatePolicy(policy.revision, required);
          setServerRoleError("");
        } catch {
          setServerRoleError("The access policy changed on the server. Reload the latest policy before retrying.");
        }
      };
      return <div className="ui-v2-company-control-content ui-v2-ba3-roles">
        {rolesAuthority.error ? <PrototypeBackendErrorBanner error={rolesAuthority.error} onRetry={rolesAuthority.onReload} onReviewLatest={rolesAuthority.onReload} /> : null}
        <section className="ui-v2-surface ui-v2-ba3-access-policy"><div><span><ShieldCheck size={17} /></span><div><h2>Privileged access policy</h2><p>Require stronger authentication for business owners, administrators and manager-level access.</p></div></div><label><input type="checkbox" checked={policy?.requireMfaForPrivilegedUsers ?? true} disabled={!canManage || rolesAuthority.saving} onChange={(event) => { void updateMfaPolicy(event.target.checked); }} /><span>{policy?.requireMfaForPrivilegedUsers ?? true ? "MFA required" : "MFA optional"}</span></label></section>
        <section className="ui-v2-surface ui-v2-ba3-role-library">
          <header><div><span className="ui-v2-eyebrow">Role library</span><h2>Roles by module</h2><p>System templates are immutable. Business-owned custom roles can use only permissions from the selected module's authoritative catalog.</p></div>{canManage ? <PrototypeButton size="sm" variant="primary" onClick={() => openServerRoleEditor()}><Plus size={14} />Custom role</PrototypeButton> : <PrototypeStatus tone="neutral">Read only</PrototypeStatus>}</header>
          <nav className="ui-v2-ba3-role-tabs" aria-label="Role modules">{roleModules.map((item) => { const Icon = item.icon; return <button key={item.id} type="button" data-active={roleModule === item.id} onClick={() => { setRoleModule(item.id); setServerRoleEditor(null); setServerRoleError(""); }}><Icon size={14} />{item.label}</button>; })}</nav>
          <div className="ui-v2-ba3-role-heading"><div><span className="ui-v2-ba3-module-icon"><SelectedModuleIcon size={16} /></span><div><strong>{moduleSnapshot?.label ?? selectedModule.label}</strong><small>{roles.length} active role template{roles.length === 1 ? "" : "s"} · {moduleSnapshot?.permissions.length ?? 0} authoritative permissions · scopes assigned separately per user</small></div></div><PrototypeStatus tone="success">Server authority</PrototypeStatus></div>
          <div className="ui-v2-ba3-role-list">{roles.map((role) => <article key={role.id}><div><strong>{role.label}</strong><p>{role.description || "No role description."}</p></div><span><b>{role.permissions.length}</b><small>permissions</small></span><span><b>{role.assignedUsers}</b><small>member{role.assignedUsers === 1 ? "" : "s"}</small></span><PrototypeStatus tone={role.system ? "neutral" : "info"}>{role.system ? "System" : "Custom"}</PrototypeStatus><PrototypeButton size="sm" onClick={() => openServerRoleEditor(role)}>{role.system ? "Review" : "Edit"}</PrototypeButton></article>)}</div>
          {!roles.length ? <div className="ui-v2-ba3-empty"><ShieldCheck size={18} /><strong>No active roles</strong><span>This module has no active role templates in the authoritative catalog.</span></div> : null}
        </section>
        <div className="ui-v2-company-control-impact"><ShieldCheck size={15} /><div><strong>Delegation boundary</strong><span>Assign roles and Phase 2 scopes from the Users page.</span></div></div>
      </div>;
    }
    return null;
  }

  function renderAudit() {
    const visible = serverAudit?.results ?? [];
    const total = serverAudit?.total ?? 0;
    const pageCount = serverAudit?.pageCount ?? 1;
    const safePage = serverAudit?.page ?? auditPage;
    const firstVisible = total ? (safePage - 1) * auditPageSize + 1 : 0;
    const lastVisible = Math.min(safePage * auditPageSize, total);
    return <div className="ui-v2-company-control-content ui-v2-ba3-audit">
      {auditAuthority?.error ? <PrototypeBackendErrorBanner error={auditAuthority.error} /> : null}
      {serverAuditError ? <div className="ui-v2-company-control-impact"><CircleAlert size={15} /><div><strong>Audit authority</strong><span>{serverAuditError}</span></div></div> : null}
      <section className="ui-v2-surface ui-v2-ba3-directory">
        <header className="ui-v2-ba3-directory-toolbar"><div className="ui-v2-business-admin-search"><Search size={15} /><input aria-label="Search audit trail" value={auditQuery} onChange={(event) => { setAuditQuery(event.target.value); setAuditPage(1); }} placeholder="Search user, action or record" /></div><select className="ui-v2-select ui-v2-ba3-status-filter" aria-label="Filter audit area" value={auditArea} onChange={(event) => { setAuditArea(event.target.value as typeof auditArea); setAuditPage(1); }}><option value="all">All areas</option><option value="Access">Access</option><option value="Configuration">Configuration</option><option value="Organization">Organization</option><option value="Integration">Integration</option></select><div className="ui-v2-ba3-audit-count" aria-live="polite"><strong>{serverAuditLoading ? "…" : total}</strong><span>audit events</span></div></header>
        <div className="ui-v2-company-control-table-wrap"><table className="ui-v2-company-control-table ui-v2-ba3-audit-table"><thead><tr><th scope="col">Date & time</th><th scope="col">User</th><th scope="col">Action</th><th scope="col">Area</th><th scope="col">Details</th></tr></thead><tbody>{visible.map((event) => { const [date, time] = event.at.split(" · "); return <tr key={event.id}><td><span className="ui-v2-ba3-audit-time"><strong>{date}</strong>{time ? <small>{time}</small> : null}</span></td><td><strong>{event.actor}</strong></td><td><strong>{event.action}</strong></td><td><PrototypeStatus tone="neutral">{event.area}</PrototypeStatus></td><td><span>{event.detail}</span></td></tr>; })}</tbody></table>{!visible.length && !serverAuditLoading ? <div className="ui-v2-ba3-empty"><FileClock size={18} /><strong>No audit events found</strong><span>No business administration events match the current filters.</span></div> : null}{serverAuditLoading && !visible.length ? <div className="ui-v2-ba3-empty"><FileClock size={18} /><strong>Loading audit events…</strong><span>Reading immutable server audit evidence for this business.</span></div> : null}</div>
        <footer className="ui-v2-ba4-table-footer" aria-label="Audit trail pagination"><span aria-live="polite">Showing {firstVisible}–{lastVisible} of {total} events</span><div className="ui-v2-ba4-page-size"><label htmlFor="audit-page-size">Rows per page</label><select id="audit-page-size" className="ui-v2-select" value={auditPageSize} onChange={(event) => { setAuditPageSize(Number(event.target.value)); setAuditPage(1); }}><option value={25}>25</option><option value={50}>50</option><option value={100}>100</option></select></div><div className="ui-v2-ba4-pagination-actions"><PrototypeButton size="sm" disabled={safePage <= 1 || serverAuditLoading} onClick={() => setAuditPage(1)}>First</PrototypeButton><PrototypeButton size="sm" disabled={safePage <= 1 || serverAuditLoading} onClick={() => setAuditPage((page) => Math.max(1, page - 1))}>Previous</PrototypeButton><span>Page {safePage} of {pageCount}</span><PrototypeButton size="sm" disabled={safePage >= pageCount || serverAuditLoading} onClick={() => setAuditPage((page) => Math.min(pageCount, page + 1))}>Next</PrototypeButton><PrototypeButton size="sm" disabled={safePage >= pageCount || serverAuditLoading} onClick={() => setAuditPage(pageCount)}>Last</PrototypeButton></div></footer>
      </section>
    </div>;
  }

  const serverRoleModuleSnapshot = serverRoleEditor ? rolesAuthority?.snapshot?.modules.find((module) => module.id === serverRoleEditor.module) : undefined;
  const serverRoleSensitiveSelected = serverRoleEditor ? (serverRoleModuleSnapshot?.permissions ?? []).filter((permission) => permission.sensitive && serverRoleEditor.permissions.includes(permission.code)).length : 0;
  const serverRoleOriginal = serverRoleEditor?.roleId ? serverRoleModuleSnapshot?.roles.find((role) => role.id === serverRoleEditor.roleId) : undefined;
  const serverRoleDirty = Boolean(serverRoleEditor && serverRoleEditor.mode !== "view" && (serverRoleEditor.mode === "create" ? serverRoleEditor.label || serverRoleEditor.description || serverRoleEditor.permissions.length : serverRoleOriginal && JSON.stringify([serverRoleEditor.label, serverRoleEditor.description, [...serverRoleEditor.permissions].sort()]) !== JSON.stringify([serverRoleOriginal.label, serverRoleOriginal.description, [...serverRoleOriginal.permissions].sort()])));
  const content = section === "profile" ? renderProfile() : section === "letterheads" ? <BusinessBrandingLetterheads businessName={businessName} authority={letterheadsAuthority} productionAuthority={productionAuthority} /> : section === "users" ? renderUsers() : section === "roles" ? renderRoles() : renderAudit();
  const sectionCopy: Record<BusinessSection, { title: string; description: string }> = {
    profile: { title: "Business Profile", description: "Maintain the legal, contact and regional defaults that belong to this business." },
    letterheads: { title: "Letterheads", description: "Upload and calibrate stationery for your documents. Use uploaded artwork on plain paper, or choose blank letterhead paper for preprinted sheets. Print at actual size (100%)." },
    users: { title: "Users", description: "Create owner-managed business identities, then control product access, roles, scope, credentials and account lifecycle." },
    roles: { title: "Roles & Permissions", description: "Manage the access roles for ZATCA Phase 1 and Phase 2." },
    audit: { title: "Audit Trail", description: "Search business administration activity across access, configuration, organization and integrations." },
  };
  const pageCopy = sectionCopy[section];

  return <div className="ui-v2-company-control-page ui-v2-business-administration-page">
    <div className="ui-v2-page-header ui-v2-company-control-header"><div className="ui-v2-page-header__copy"><span className="ui-v2-eyebrow">{businessName} · {businessMeta}</span><h1 className="ui-v2-title-lg">{pageCopy.title}</h1><p className="ui-v2-body">{pageCopy.description}</p></div></div>

    <main className="ui-v2-company-control-main ui-v2-company-control-main--shell-nav">{content}</main>

    {userEditor ? <PrototypeFormDrawer
      eyebrow="Business identity"
      title={userEditor.mode === "create" ? "Create user" : userEditor.name}
      description="Create one owner-managed identity, then grant only the products, roles and business scopes this person needs."
      onClose={() => { setUserEditor(null); setUserEditorBaseline(""); setUserError(""); }}
      onSubmit={saveUser}
      dirty={JSON.stringify(userEditor) !== userEditorBaseline}
      validationErrors={userError ? [userError] : []}
      size="wide"
      footer={<PrototypeFormFooter note={<span className="ui-v2-users66-footer-note">Business-owned identity · no paid seat</span>}>
        <PrototypeFormCancelButton>Cancel</PrototypeFormCancelButton>
        <PrototypeFormSubmitButton disabled={usersAuthority?.saving || assignmentsAuthority?.saving || (usersAuthority ? usersAuthority.snapshot?.canManage !== true || Boolean(users.find((user) => user.id === userEditor.userId)?.isOwner) : false)}>{usersAuthority?.saving ? "Saving…" : userEditor.mode === "create" ? "Create user" : "Save user"}</PrototypeFormSubmitButton>
      </PrototypeFormFooter>}
    >
            <section>
              <div className="ui-v2-business-admin-editor-title"><Users size={15} /><div><strong>Identity</strong><small>Username and email are sign-in identities and must be unique. The user remains attached to this business and does not receive a separate subscription.</small></div></div>
              <div className="ui-v2-form-grid ui-v2-users66-identity-grid">
                <PrototypeField className="ui-v2-col-6" label="Full name" required value={userEditor.name} onChange={(event) => setUserEditor({ ...userEditor, name: event.target.value })} />
                <PrototypeField className="ui-v2-col-6" label="Username" required value={userEditor.username} onChange={(event) => setUserEditor({ ...userEditor, username: event.target.value })} placeholder="e.g. ahmed.supervisor" />
                <PrototypeField className="ui-v2-col-6" label="Email" required type="email" value={userEditor.email} onChange={(event) => setUserEditor({ ...userEditor, email: event.target.value })} />
                <PrototypeField className="ui-v2-col-6" label="Job title" value={userEditor.jobTitle} onChange={(event) => setUserEditor({ ...userEditor, jobTitle: event.target.value })} placeholder="Attendance Supervisor" />
                <PrototypeField className="ui-v2-col-6" label="Phone" value={userEditor.phone} onChange={(event) => setUserEditor({ ...userEditor, phone: event.target.value })} />
                <PrototypeField className="ui-v2-col-6" label="Account status" kind="select" disabled={Boolean(users.find((user) => user.id === userEditor.userId)?.isOwner)} value={userEditor.status} onChange={(event) => setUserEditor({ ...userEditor, status: event.target.value as CompanyUserStatus })} options={[{ label: "Active", value: "active" }, { label: "Setup pending (legacy)", value: "invited" }, { label: "Suspended", value: "suspended" }, { label: "Archived", value: "archived" }]} />
              </div>
            </section>

            <section className="ui-v2-users66-security-section">
              <div className="ui-v2-business-admin-editor-title"><KeyRound size={15} /><div><strong>{userEditor.mode === "create" ? "Initial credentials" : "Credentials & security"}</strong><small>{userEditor.mode === "create" ? "Set the first password. Production backend stores only a secure password hash; this prototype never persists the entered password." : "Leave password fields empty to keep the current credential. Enter a new password only when resetting access."}</small></div></div>
              <div className="ui-v2-form-grid ui-v2-users66-credential-grid">
                <PrototypeField className="ui-v2-col-6" label={userEditor.mode === "create" ? "Initial password" : "New password (optional)"} required={userEditor.mode === "create"} type="password" value={userEditor.initialPassword} onChange={(event) => setUserEditor({ ...userEditor, initialPassword: event.target.value })} />
                <PrototypeField className="ui-v2-col-6" label="Confirm password" required={userEditor.mode === "create"} type="password" value={userEditor.confirmPassword} onChange={(event) => setUserEditor({ ...userEditor, confirmPassword: event.target.value })} />
                <label className="ui-v2-business-admin-inline-check ui-v2-col-6"><input type="checkbox" checked={userEditor.requirePasswordChange} onChange={(event) => setUserEditor({ ...userEditor, requirePasswordChange: event.target.checked })} /><span><strong>Require password change</strong><small>Recommended for owner-created and reset credentials.</small></span></label>
                <label className="ui-v2-business-admin-inline-check ui-v2-col-6"><input type="checkbox" checked={userEditor.mfaEnabled} disabled={Boolean(usersAuthority)} onChange={(event) => setUserEditor({ ...userEditor, mfaEnabled: event.target.checked })} /><span><strong>Multi-factor authentication</strong><small>{usersAuthority ? "MFA enrollment is completed by the user in account security; owners can review its state here." : "Required for privileged roles when the business security policy is enabled."}</small></span></label>
              </div>
              {userEditor.mode === "edit" ? <div className="ui-v2-users66-security-meta"><span><strong>Credential state</strong><small>{users.find((user) => user.id === userEditor.userId)?.credentialState === "password-change-required" ? "Password change required at next sign-in" : users.find((user) => user.id === userEditor.userId)?.credentialState === "reset-required" ? "Credential reset required" : "Ready"}</small></span><span><strong>Existing password</strong><small>Never viewable or recoverable by the owner</small></span></div> : null}
            </section>

            <section>
              <div className="ui-v2-business-admin-editor-title"><ShieldCheck size={15} /><div><strong>Product access</strong><small>{usersAuthority ? "Choose the role for each phase and restrict Phase 2 access to specific branches or invoicing units." : "Subscription entitlement belongs to the business. This section controls whether this user can enter each subscribed product and which role they receive."}</small></div></div>
              <div className="ui-v2-company-control-user-modules ui-v2-users66-product-grid">
                <article><label><input type="checkbox" checked={userEditor.documentsEnabled} disabled={userAccessEditorReadOnly || accessEditorSaving} onChange={(event) => setUserEditor({ ...userEditor, documentsEnabled: event.target.checked })} /><span><Layers3 size={14} /><strong>ZATCA Phase 1</strong></span></label><PrototypeField label="Role" kind="select" disabled={userAccessEditorReadOnly || accessEditorSaving || !userEditor.documentsEnabled} value={userEditor.documentsRoleId} onChange={(event) => setUserEditor({ ...userEditor, documentsRoleId: event.target.value })} options={serverRoleOptions("documents")} /><small className="ui-v2-users66-product-note">Business-wide document access according to the selected role.</small></article>
                <article className="ui-v2-ba5-platform-access-card"><label><input type="checkbox" checked={userEditor.zatcaEnabled} disabled={userAccessEditorReadOnly || accessEditorSaving} onChange={(event) => setUserEditor({ ...userEditor, zatcaEnabled: event.target.checked })} /><span><ShieldCheck size={14} /><strong>ZATCA Phase 2</strong></span></label><PrototypeField label="Role" kind="select" disabled={userAccessEditorReadOnly || accessEditorSaving || !userEditor.zatcaEnabled} value={userEditor.zatcaRoleId} onChange={(event) => setUserEditor({ ...userEditor, zatcaRoleId: event.target.value })} options={serverRoleOptions("zatca")} /><PrototypeField label="Data scope" kind="select" disabled={userAccessEditorReadOnly || accessEditorSaving || !userEditor.zatcaEnabled} value={userEditor.zatcaScopeMode} onChange={(event) => setUserEditor({ ...userEditor, zatcaScopeMode: event.target.value as UserEditor["zatcaScopeMode"], zatcaScopeIds: [] })} options={[{ label: "Entire business", value: "company" }, { label: "Selected branches", value: "branch" }, { label: "Selected invoicing units", value: "egs-unit" }]} />{userEditor.zatcaEnabled && userEditor.zatcaScopeMode !== "company" ? <div className="ui-v2-ba5-scope-picker"><span>{userEditor.zatcaScopeMode === "branch" ? "Allowed branches" : "Allowed invoicing units"}</span><div>{(authoritativeZatcaScopeCatalog[userEditor.zatcaScopeMode] ?? []).map((scope) => <label key={scope.id}><input type="checkbox" checked={userEditor.zatcaScopeIds.includes(scope.id)} disabled={userAccessEditorReadOnly || accessEditorSaving} onChange={(event) => setUserEditor({ ...userEditor, zatcaScopeIds: event.target.checked ? [...userEditor.zatcaScopeIds, scope.id] : userEditor.zatcaScopeIds.filter((id) => id !== scope.id) })} /><span>{scope.label}</span></label>)}</div></div> : null}</article>
              </div>
            </section>

            {userEditor.mode === "edit" && !users.find((user) => user.id === userEditor.userId)?.isOwner ? <section className="ui-v2-users66-lifecycle"><div className="ui-v2-business-admin-editor-title"><Archive size={15} /><div><strong>Account lifecycle</strong><small>Suspension blocks this business membership temporarily. Archive removes the identity from normal assignments while retaining historical attribution.</small></div></div><div className="ui-v2-users66-lifecycle-actions">{userEditor.status === "active" ? <PrototypeButton type="button" onClick={() => updateManagedUserStatus("suspended")}>Suspend user</PrototypeButton> : <PrototypeButton type="button" onClick={() => updateManagedUserStatus("active")}><RotateCcw size={13} />Reactivate</PrototypeButton>} {userEditor.status !== "archived" ? <PrototypeButton type="button" variant="danger" onClick={() => updateManagedUserStatus("archived")}><Archive size={13} />Archive user</PrototypeButton> : null}{(usersAuthority ? users.find((user) => user.id === userEditor.userId)?.canDelete === true : ["Not signed in yet", "Invitation pending"].includes(users.find((user) => user.id === userEditor.userId)?.lastActive ?? "")) ? <PrototypeButton type="button" variant="quiet" onClick={deleteUnusedBusinessUser}>Delete unused user</PrototypeButton> : null}</div><p>Users with operational history should be archived rather than deleted so approvals, postings and movement history keep the original actor.</p></section> : null}


    </PrototypeFormDrawer> : null}
    {serverRoleEditor && rolesAuthority ? <PrototypeFormDrawer
      eyebrow={`${serverRoleModuleSnapshot?.label ?? serverRoleEditor.module} access`}
      title={serverRoleEditor.mode === "create" ? "Create custom role" : serverRoleEditor.label}
      description={serverRoleEditor.system ? "System role templates are immutable and read-only. Review the exact permissions before assigning this role to users." : "Business-owned custom role. Permissions are restricted to the selected module's authoritative catalog."}
      onClose={() => { setServerRoleEditor(null); setServerRoleError(""); }}
      onSubmit={serverRoleEditor.mode === "view" ? undefined : saveServerRole}
      dirty={serverRoleDirty}
      submitting={rolesAuthority.saving}
      validationErrors={serverRoleError ? [serverRoleError] : []}
      size="wide"
      footer={<PrototypeFormFooter note={<span>{serverRoleEditor.system ? "Immutable system template" : `Revision ${serverRoleEditor.revision || 1} · ${serverRoleEditor.assignedUsers} assigned user${serverRoleEditor.assignedUsers === 1 ? "" : "s"}`}</span>}>
        {!serverRoleEditor.system && serverRoleEditor.mode === "edit" ? <PrototypeButton type="button" variant="danger" disabled={rolesAuthority.saving || serverRoleEditor.assignedUsers > 0} onClick={() => { void archiveServerRole(); }}><Archive size={13} />Archive role</PrototypeButton> : null}
        <PrototypeFormCancelButton>{serverRoleEditor.mode === "view" ? "Close" : "Cancel"}</PrototypeFormCancelButton>
        {serverRoleEditor.mode !== "view" ? <PrototypeFormSubmitButton disabled={!rolesAuthority.snapshot?.canManage || rolesAuthority.saving}>{rolesAuthority.saving ? "Saving…" : serverRoleEditor.mode === "create" ? "Create role" : "Save role"}</PrototypeFormSubmitButton> : null}
      </PrototypeFormFooter>}
    >
      <section>
        <div className="ui-v2-business-admin-editor-title"><ShieldCheck size={15} /><div><strong>Role identity</strong><small>The module and generated role code stay immutable after creation. Rename the role label instead of changing its identity.</small></div></div>
        <div className="ui-v2-form-grid">
          <PrototypeField className="ui-v2-col-6" label="Module" kind="select" disabled={serverRoleEditor.mode !== "create"} value={serverRoleEditor.module} onChange={(event) => setServerRoleEditor((current) => current ? { ...current, module: event.target.value as RoleModuleId, permissions: [] } : current)} options={(rolesAuthority.snapshot?.modules ?? []).map((module) => ({ label: module.label, value: module.id }))} />
          <PrototypeField className="ui-v2-col-6" label="Role name" required disabled={serverRoleEditor.mode === "view"} value={serverRoleEditor.label} onChange={(event) => setServerRoleEditor((current) => current ? { ...current, label: event.target.value } : current)} />
          <PrototypeField className="ui-v2-col-12" label="Description" disabled={serverRoleEditor.mode === "view"} value={serverRoleEditor.description} onChange={(event) => setServerRoleEditor((current) => current ? { ...current, description: event.target.value } : current)} />
        </div>
      </section>
      <section>
        <div className="ui-v2-business-admin-editor-title"><KeyRound size={15} /><div><strong>Permissions</strong><small>Select only the responsibilities this role needs. Sensitive permissions are clearly marked and may only be granted through owner-controlled role management.</small></div></div>
        {serverRoleSensitiveSelected ? <div className="ui-v2-company-control-impact"><CircleAlert size={15} /><div><strong>{serverRoleSensitiveSelected} sensitive permission{serverRoleSensitiveSelected === 1 ? "" : "s"}</strong><span>These grants can approve, post, administer, export protected evidence, or change access/security controls. Review them carefully.</span></div></div> : null}
        <div className="ui-v2-company-control-user-modules">{(serverRoleModuleSnapshot?.permissions ?? []).map((permission) => <article key={permission.code}><label><input type="checkbox" checked={serverRoleEditor.permissions.includes(permission.code)} disabled={serverRoleEditor.mode === "view" || rolesAuthority.saving} onChange={(event) => setServerRoleEditor((current) => current ? { ...current, permissions: event.target.checked ? [...current.permissions, permission.code] : current.permissions.filter((code) => code !== permission.code) } : current)} /><span><strong>{permission.label}</strong>{permission.sensitive ? <PrototypeStatus tone="warning">Sensitive</PrototypeStatus> : null}</span></label><small>{permission.description}</small><code>{permission.code}</code></article>)}</div>
      </section>
      {!serverRoleEditor.system && serverRoleEditor.mode === "edit" ? <section className="ui-v2-users66-lifecycle"><div className="ui-v2-business-admin-editor-title"><Archive size={15} /><div><strong>Role lifecycle</strong><small>Archiving removes this custom role from new assignments but keeps its audit identity. Assigned or workflow-referenced roles must be replaced first.</small></div></div>{serverRoleEditor.assignedUsers > 0 ? <p><CircleAlert size={13} />{serverRoleEditor.assignedUsers} user{serverRoleEditor.assignedUsers === 1 ? " is" : "s are"} still assigned to this role. Reassign them on the Users page before archiving.</p> : <p>This role currently has no user assignments. The server will also block archival if an approval workflow still references it.</p>}</section> : null}
    </PrototypeFormDrawer> : null}
  </div>;
}
