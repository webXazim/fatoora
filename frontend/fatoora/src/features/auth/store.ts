const ACCESS_TOKEN_KEY = "access_token";
const REFRESH_TOKEN_KEY = "refresh_token";

function getStorage(): Storage | null {
  if (typeof window === "undefined") return null;
  return window.localStorage;
}

export const saveTokens = (access: string, refresh: string): void => {
  const storage = getStorage();
  if (!storage) return;
  storage.setItem(ACCESS_TOKEN_KEY, access);
  storage.setItem(REFRESH_TOKEN_KEY, refresh);
};

export const getAccessToken = (): string | null => {
  return getStorage()?.getItem(ACCESS_TOKEN_KEY) ?? null;
};

export const getRefreshToken = (): string | null => {
  return getStorage()?.getItem(REFRESH_TOKEN_KEY) ?? null;
};

export const clearTokens = (): void => {
  const storage = getStorage();
  if (!storage) return;
  storage.removeItem(ACCESS_TOKEN_KEY);
  storage.removeItem(REFRESH_TOKEN_KEY);
};
