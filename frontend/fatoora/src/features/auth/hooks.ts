import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect } from "react";
import { AUTH_BASE_URL } from "../../api/client";
import { getAccessToken } from "./store";
import { startBrowserSessionSync } from "../../lib/browserSession";
import {
  changeEmailConfirmApi,
  changeEmailStartApi,
  changePasswordApi,
  disconnectSocialProviderApi,
  getProfileApi,
  getSocialProvidersApi,
  getSecurityOverviewApi,
  passwordResetConfirmApi,
  passwordResetStartApi,
  passwordlessConfirmApi,
  passwordlessStartApi,
  revokeSessionApi,
  sendOtpApi,
  twoFactorLoginConfirmApi,
  twoFactorSettingsConfirmApi,
  twoFactorSettingsStartApi,
  updateProfileApi,
  verifyOtpApi,
  type ProfileResponse,
  type SecurityOverview,
} from "./api";

export const useProfile = (enabled = true) => {
  const profile = useQuery<ProfileResponse>({
    queryKey: ["profile"],
    queryFn: getProfileApi,
    enabled,
  });
  useEffect(() => {
    if (!enabled || !profile.data?.id) return;
    return startBrowserSessionSync(`${AUTH_BASE_URL.replace(/\/$/, '')}/auth/browser-session/sync/`, getAccessToken);
  }, [enabled, profile.data?.id]);
  return profile;
};

export const useSecurityOverview = () =>
  useQuery<SecurityOverview>({
    queryKey: ["account-security"],
    queryFn: getSecurityOverviewApi,
  });

export const useSocialProviders = () =>
  useQuery({
    queryKey: ["social-providers"],
    queryFn: getSocialProvidersApi,
  });

export const useUpdateProfile = () => {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: updateProfileApi,
    onSuccess: (data) => {
      queryClient.setQueryData(["profile"], data);
      queryClient.invalidateQueries({ queryKey: ["profile"] });
    },
  });
};

export const useSendOtp = () => useMutation({ mutationFn: sendOtpApi });
export const useVerifyOtp = () => {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: verifyOtpApi,
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ["profile"] }),
  });
};
export const usePasswordResetStart = () => useMutation({ mutationFn: passwordResetStartApi });
export const usePasswordResetConfirm = () => useMutation({ mutationFn: passwordResetConfirmApi });
export const usePasswordlessStart = () => useMutation({ mutationFn: passwordlessStartApi });
export const usePasswordlessConfirm = () => useMutation({ mutationFn: passwordlessConfirmApi });
export const useTwoFactorLoginConfirm = () => useMutation({ mutationFn: twoFactorLoginConfirmApi });
export const useTwoFactorSettingsStart = () => useMutation({ mutationFn: twoFactorSettingsStartApi });
export const useTwoFactorSettingsConfirm = () => {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: twoFactorSettingsConfirmApi,
    onSuccess: (data) => {
      if (data.user) queryClient.setQueryData(["profile"], data.user);
      queryClient.invalidateQueries({ queryKey: ["profile"] });
      queryClient.invalidateQueries({ queryKey: ["account-security"] });
    },
  });
};
export const useChangeEmailStart = () => useMutation({ mutationFn: changeEmailStartApi });
export const useChangeEmailConfirm = () => {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: changeEmailConfirmApi,
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["profile"] });
      queryClient.invalidateQueries({ queryKey: ["account-security"] });
    },
  });
};
export const useChangePassword = () => {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: changePasswordApi,
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ["account-security"] }),
  });
};

export const useRevokeSession = () => {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: revokeSessionApi,
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ["account-security"] }),
  });
};


export const useDisconnectSocialProvider = () => {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: disconnectSocialProviderApi,
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["account-security"] });
      queryClient.invalidateQueries({ queryKey: ["social-providers"] });
    },
  });
};
