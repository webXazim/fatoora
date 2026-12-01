import { AUTH_BASE_URL, authClient } from "../../api/client";
import { getAccessToken, getRefreshToken, saveTokens } from "./store";
import { CROSS_SERVICE_LOGIN_ENABLED } from "../../lib/crossServiceLogin";

export type ZatcaPhase2UiPolicy = {
  role: string;
  label: string;
  can_view_business_lifecycle: boolean;
  can_use_invoice_actions: boolean;
  can_manage_onboarding: boolean;
  can_manage_cutover: boolean;
  can_view_evidence_summary: boolean;
  can_download_evidence_pack: boolean;
  can_view_technical_details: boolean;
  can_view_sdk_tools: boolean;
  can_view_raw_transport: boolean;
  can_view_advanced_readiness: boolean;
  can_view_submission_attempts: boolean;
  customer_ui_mode: string;
};

export type ProfileResponse = {
  id: string;
  username: string;
  email: string;
  full_name?: string;
  display_name?: string;
  first_name?: string;
  last_name?: string;
  derived_first_name?: string;
  derived_last_name?: string;
  phone_number?: string;
  job_title?: string;
  preferred_language?: string;
  preferred_timezone?: string;
  email_notifications?: boolean;
  product_updates?: boolean;
  compact_ui?: boolean;
  default_landing_page?: string;
  document_creation_landing_page?: string;
  last_password_change_at?: string | null;
  two_factor_enabled?: boolean;
  is_email_verified?: boolean;
  date_joined?: string | null;
  created_at?: string | null;
  last_login?: string | null;
  is_active?: boolean;
  is_staff?: boolean;
  is_superuser?: boolean;
  zatca_phase2_ui_policy?: ZatcaPhase2UiPolicy;
  zatca_phase2_role?: string;
  can_view_zatca_technical_details?: boolean;
};

export type AuthTokenResponse = {
  access?: string;
  refresh?: string;
  requires_2fa?: boolean;
  requires_email_verification?: boolean;
  email?: string;
  detail?: string;
  session_id?: string;
  user?: ProfileResponse;
  otp_expires_at?: string;
  debug_code?: string;
  provider_account?: { provider: string; email: string; name: string };
};

export type SecurityOverview = {
  account_status: string;
  email_verified: boolean;
  two_factor_enabled: boolean;
  last_password_change_at?: string | null;
  sessions: Array<{
    id: string;
    device: string;
    browser: string;
    ip_address?: string | null;
    location?: string | null;
    last_active: string;
    started_at?: string;
    current: boolean;
    active?: boolean;
    revoked_at?: string | null;
    ended_at?: string | null;
  }>;
  connected_methods: Array<{ id: string; provider?: string; label: string; detail: string; status: string; disconnectable?: boolean }>;
  events: Array<{ id: string; type: string; title: string; detail?: string; created_at: string; ip_address?: string | null; user_agent?: string }>;
  security_policy?: AccountSecurityPolicy;
};


export type SocialProvider = {
  id: string;
  provider: string;
  label: string;
  button_label: string;
  description?: string;
  enabled: boolean;
  configured: boolean;
  allow_login: boolean;
  allow_signup: boolean;
  auth_url: string;
  connected?: boolean;
  account_email?: string;
};

export type AccountSecurityPolicy = {
  allow_signup: boolean;
  allow_passwordless_login: boolean;
  require_email_verification_for_login: boolean;
  otp_expiry_minutes: number;
  otp_resend_seconds: number;
  otp_max_attempts: number;
  login_lockout_minutes: number;
};

export const getProfileApi = async (): Promise<ProfileResponse> => {
  const res = await authClient.get("users/me/");
  return {
    id: String(res.data.id),
    username: res.data.username,
    email: res.data.email,
    full_name: res.data.display_name ?? res.data.full_name,
    display_name: res.data.display_name ?? res.data.full_name,
    first_name: res.data.first_name ?? res.data.derived_first_name,
    last_name: res.data.last_name ?? res.data.derived_last_name,
    derived_first_name: res.data.derived_first_name,
    derived_last_name: res.data.derived_last_name,
    phone_number: res.data.phone_number ?? "",
    job_title: res.data.job_title ?? "",
    preferred_language: res.data.preferred_language ?? "en",
    preferred_timezone: res.data.preferred_timezone ?? "Asia/Riyadh",
    email_notifications: res.data.email_notifications ?? true,
    product_updates: res.data.product_updates ?? true,
    compact_ui: res.data.compact_ui ?? false,
    default_landing_page: res.data.default_landing_page ?? "dashboard",
    document_creation_landing_page: res.data.document_creation_landing_page ?? "general_documents",
    last_password_change_at: res.data.last_password_change_at ?? null,
    two_factor_enabled: res.data.two_factor_enabled ?? false,
    is_email_verified: res.data.email_verified ?? res.data.is_email_verified,
    date_joined: res.data.created_at ?? res.data.date_joined,
    created_at: res.data.created_at ?? res.data.date_joined,
    last_login: res.data.last_login ?? null,
    is_active: res.data.is_active ?? true,
    is_staff: Boolean(res.data.is_staff),
    is_superuser: Boolean(res.data.is_superuser),
    zatca_phase2_ui_policy: res.data.zatca_phase2_ui_policy,
    zatca_phase2_role: res.data.zatca_phase2_role,
    can_view_zatca_technical_details: Boolean(res.data.can_view_zatca_technical_details),
  };
};

export const loginApi = async (payload: { email: string; password: string }): Promise<AuthTokenResponse> => {
  const res = await authClient.post("auth/token/", payload);
  return res.data;
};

export const signupApi = async (payload: { email: string; password: string; full_name?: string; business_name?: string }): Promise<AuthTokenResponse> => {
  const res = await authClient.post("auth/signup/", payload);
  return res.data;
};

export const sendOtpApi = async (payload: { email?: string; purpose: string }) => {
  const res = await authClient.post("auth/otp/send/", payload);
  return res.data as { detail: string; expires_at?: string; resend_available_at?: string; debug_code?: string };
};

export const verifyOtpApi = async (payload: { email: string; purpose: string; code: string }) => {
  const res = await authClient.post("auth/otp/verify/", payload);
  return res.data as { detail: string; verified: boolean; user?: ProfileResponse };
};

export const passwordResetStartApi = async (payload: { email: string }) => {
  const res = await authClient.post("auth/password-reset/start/", payload);
  return res.data as { detail: string; challenge_id: string; resend_after_seconds: number; expires_in_seconds: number };
};

export const passwordResetVerifyApi = async (payload: { email: string; code: string; challenge_id: string }) => {
  const res = await authClient.post("auth/password-reset/verify/", payload);
  return res.data as { reset_token: string };
};

export const passwordResetConfirmApi = async (payload: { email: string; code?: string; reset_token?: string; password: string }) => {
  const res = await authClient.post("auth/password-reset/confirm/", payload);
  return res.data as { detail: string };
};

export const passwordlessStartApi = async (payload: { email: string }) => {
  const res = await authClient.post("auth/passwordless/start/", payload);
  return res.data as { challenge_id: string; detail: string; expires_at?: string; debug_code?: string; resend_after_seconds?: number; expires_in_seconds?: number };
};

export const passwordlessConfirmApi = async (payload: { email: string; code: string; challenge_id: string }): Promise<AuthTokenResponse> => {
  const res = await authClient.post("auth/passwordless/confirm/", payload);
  return res.data;
};

export const twoFactorLoginConfirmApi = async (payload: { email: string; code: string }): Promise<AuthTokenResponse> => {
  const res = await authClient.post("auth/2fa/login/confirm/", payload);
  return res.data;
};

export const twoFactorSettingsStartApi = async (payload: { enabled: boolean }) => {
  const res = await authClient.post("auth/2fa/settings/start/", payload);
  return res.data as { detail: string; expires_at?: string; target_enabled?: boolean; debug_code?: string };
};

export const twoFactorSettingsConfirmApi = async (payload: { enabled: boolean; code: string }) => {
  const res = await authClient.post("auth/2fa/settings/confirm/", payload);
  return res.data as { detail: string; two_factor_enabled: boolean; user?: ProfileResponse };
};

export const updateProfileApi = async (payload: Partial<ProfileResponse>) => {
  const res = await authClient.patch("users/me/", payload);
  return res.data as ProfileResponse;
};

export const getSecurityOverviewApi = async (): Promise<SecurityOverview> => {
  const res = await authClient.get("auth/security/");
  return res.data;
};

export const changeEmailStartApi = async (payload: { new_email: string; confirm_new_email?: string; password?: string }) => {
  const res = await authClient.post("auth/change-email/start/", payload);
  return res.data as { detail: string; expires_at?: string; debug_code?: string; resend_after_seconds?: number; expires_in_seconds?: number };
};

export const changeEmailConfirmApi = async (payload: { new_email: string; code: string }) => {
  const res = await authClient.post("auth/change-email/confirm/", payload);
  return res.data as { detail: string; user?: ProfileResponse };
};

export const changePasswordApi = async (payload: { current_password: string; new_password: string }) => {
  const res = await authClient.post("auth/change-password/", payload);
  const result = res.data as { detail: string; access: string; refresh: string };
  saveTokens(result.access, result.refresh);
  return result;
};

export const logoutApi = async (payload: { refresh?: string | null } = {}) => {
  const base = AUTH_BASE_URL.replace(/\/+$/, "");
  const access = getAccessToken();
  // Capture credentials before local cleanup; keep logout alive across redirect.
  // The cookie request is independent of bearer-token validity and refresh.
  await Promise.allSettled([
    fetch(`${base}/auth/browser-session/logout/`, { method: "POST", credentials: "include", cache: "no-store", keepalive: true }),
    ...(access ? [fetch(`${base}/auth/logout/`, {
      method: "POST", credentials: "include", cache: "no-store", keepalive: true,
      headers: { "Content-Type": "application/json", Authorization: `Bearer ${access}` },
      body: JSON.stringify({ refresh: payload.refresh || getRefreshToken() || "" }),
    })] : []),
  ]);
};


export const revokeSessionApi = async (payload: { session_id: string }) => {
  const res = await authClient.post("auth/sessions/revoke/", payload);
  return res.data as { detail: string };
};


export const getSecurityPolicyApi = async (): Promise<AccountSecurityPolicy> => {
  const res = await authClient.get("auth/security-policy/");
  return res.data;
};


export const getSocialProvidersApi = async (): Promise<{ providers: SocialProvider[] }> => {
  const res = await authClient.get("auth/social/providers/");
  return res.data;
};

export const socialSessionTokenApi = async (): Promise<AuthTokenResponse> => {
  const res = await authClient.get("auth/social/session-token/", { withCredentials: true });
  return res.data;
};

export const disconnectSocialProviderApi = async (payload: { provider: string }) => {
  const res = await authClient.post("auth/social/disconnect/", payload);
  return res.data as { detail: string };
};

export const startMessengerFederationApi = async (next = "/", identity_provider = "connect") => {
  if (!CROSS_SERVICE_LOGIN_ENABLED) throw new Error("Cross-service sign-in is currently unavailable.");
  const res = await authClient.post("auth/federation/start/", { next, identity_provider }, { withCredentials: true });
  return res.data as { authorization_url: string };
};

export const getMessengerFederationStatusApi = async () => {
  if (!CROSS_SERVICE_LOGIN_ENABLED) return { enabled: false, session_account_url: "" };
  const res = await authClient.get("auth/federation/status/");
  return res.data as { enabled: boolean; session_account_url?: string };
};

export const getFederationSessionAccountApi = async (url: string) => {
  if (!CROSS_SERVICE_LOGIN_ENABLED) return { signed_in: false };
  const parsed = new URL(url, window.location.origin);
  if (parsed.protocol !== "https:") throw new Error("Invalid account provider URL.");
  const response = await fetch(parsed.toString(), { credentials: "include", redirect: "error", headers: { Accept: "application/json" } });
  if (!response.ok) throw new Error("Account provider unavailable.");
  return await response.json() as { signed_in: boolean; account?: { provider: string; email: string; name: string } };
};

export const completeMessengerFederationApi = async (ticket: string): Promise<AuthTokenResponse> => {
  if (!CROSS_SERVICE_LOGIN_ENABLED) throw new Error("Cross-service sign-in is currently unavailable.");
  const res = await authClient.post("auth/federation/complete/", { ticket });
  return res.data;
};
