import axios, {
  AxiosError,
  AxiosHeaders,
  type AxiosInstance,
  type InternalAxiosRequestConfig,
} from "axios";
import {
  clearTokens,
  getAccessToken,
  getRefreshToken,
  saveTokens,
} from "../features/auth/store";
import { redirectToLocalAuth } from "../features/auth/localAuthNavigation";
import { createRequestId } from "../shared/utils/idempotency";
import { completeMfa } from "../lib/authMfa";

interface RefreshResponse {
  access: string;
  refresh?: string;
}

type RetryableRequestConfig = InternalAxiosRequestConfig & {
  _retry?: boolean;
};

const API_BASE_URL =
  (import.meta.env.VITE_API_BASE_URL as string | undefined)?.trim() ||
  "/api/v1/";
export const AUTH_BASE_URL =
  (import.meta.env.VITE_AUTH_BASE_URL as string | undefined)?.trim() ||
  "/api/v1/";

const REQUEST_TIMEOUT_MS = Number(import.meta.env.VITE_API_TIMEOUT_MS ?? 30000);

const BUSINESS_STORAGE_KEYS = ["current_business_id", "business_id"] as const;
const IDEMPOTENT_METHODS = new Set(["post", "put", "patch", "delete"]);
const AUTH_REFRESH_PATHS = new Set(["/auth/refresh/", "/auth/token/refresh/"]);
export const BUSINESS_CHANGE_EVENT = "docgen:business-changed";

function isBrowser(): boolean {
  return typeof window !== "undefined";
}

function normalizeBaseUrl(url: string): string {
  return url.endsWith("/") ? url : `${url}/`;
}

function joinUrl(base: string, path: string): string {
  const normalizedBase = normalizeBaseUrl(base);
  const normalizedPath = path.startsWith("/") ? path.slice(1) : path;
  return `${normalizedBase}${normalizedPath}`;
}

function getStoredBusinessId(): string | null {
  if (!isBrowser()) return null;

  for (const key of BUSINESS_STORAGE_KEYS) {
    const value = window.localStorage.getItem(key);
    if (value && value.trim()) {
      return value.trim();
    }
  }

  return null;
}

export function getCurrentBusinessId(): string | null {
  return getStoredBusinessId();
}

/**
 * Call this when the user selects a business workspace.
 */
export function setCurrentBusinessId(businessId: string | null): void {
  if (!isBrowser()) return;

  if (!businessId || !businessId.trim()) {
    for (const key of BUSINESS_STORAGE_KEYS) {
      window.localStorage.removeItem(key);
    }
    window.dispatchEvent(new CustomEvent(BUSINESS_CHANGE_EVENT, { detail: { businessId: null } }));
    return;
  }

  const normalized = businessId.trim();
  window.localStorage.setItem("current_business_id", normalized);
  window.localStorage.setItem("business_id", normalized);
  window.dispatchEvent(new CustomEvent(BUSINESS_CHANGE_EVENT, { detail: { businessId: normalized } }));
}

function redirectToLogin(): void {
  if (!isBrowser()) return;
  redirectToLocalAuth("login");
}

function getPathname(url?: string, baseURL?: string): string {
  if (!url) return "";

  try {
    const parsed = new URL(url, baseURL || window.location.origin);
    return parsed.pathname.endsWith("/") ? parsed.pathname : `${parsed.pathname}/`;
  } catch {
    const path = url.split("?")[0]?.split("#")[0] || "";
    const normalized = path.startsWith("/") ? path : `/${path}`;
    return normalized.endsWith("/") ? normalized : `${normalized}/`;
  }
}

function shouldSkipAuth(configOrUrl?: InternalAxiosRequestConfig | string): boolean {
  const url = typeof configOrUrl === "string" ? configOrUrl : configOrUrl?.url;
  const baseURL = typeof configOrUrl === "string" ? undefined : configOrUrl?.baseURL;
  const pathname = getPathname(url, baseURL).toLowerCase();

  return AUTH_REFRESH_PATHS.has(pathname);
}

function shouldSkipBusinessScope(config: InternalAxiosRequestConfig): boolean {
  const pathname = getPathname(config.url, config.baseURL).toLowerCase();
  const method = (config.method || "get").toLowerCase();
  // The business portfolio is the source used to validate/repair the active
  // business itself, so its collection read must never depend on a stale
  // X-Business-ID value. Individual business operations remain scoped.
  return method === "get" && pathname.endsWith("/business-accounts/");
}

function ensureHeaders(
  headers?: InternalAxiosRequestConfig["headers"],
): AxiosHeaders {
  if (headers instanceof AxiosHeaders) {
    return headers;
  }
  return new AxiosHeaders(headers);
}

const REFRESH_URL = joinUrl(AUTH_BASE_URL, "/auth/token/refresh/");

export const apiClient = axios.create({
  baseURL: normalizeBaseUrl(API_BASE_URL),
  timeout: REQUEST_TIMEOUT_MS,
  headers: {
    Accept: "application/json",
  },
});

export const authClient = axios.create({
  baseURL: normalizeBaseUrl(AUTH_BASE_URL),
  timeout: REQUEST_TIMEOUT_MS,
  headers: {
    Accept: "application/json",
  },
});

function attachRequestInterceptor(client: AxiosInstance): void {
  client.interceptors.request.use((config: InternalAxiosRequestConfig) => {
    const headers = ensureHeaders(config.headers);
    const token = getAccessToken();
    const businessId = getStoredBusinessId();

    config.headers = headers;

    if (
      config.data &&
      !(config.data instanceof FormData) &&
      !headers.has("Content-Type")
    ) {
      headers.set("Content-Type", "application/json");
    }

    if (!shouldSkipAuth(config) && token) {
      headers.set("Authorization", `Bearer ${token}`);
    }

    if (
      client === apiClient &&
      !shouldSkipAuth(config) &&
      businessId &&
      !shouldSkipBusinessScope(config) &&
      !headers.has("X-Business-ID")
    ) {
      headers.set("X-Business-ID", businessId);
    }

    const method = (config.method || "get").toLowerCase();
    if (
      client === apiClient &&
      !shouldSkipAuth(config) &&
      IDEMPOTENT_METHODS.has(method) &&
      !headers.has("X-Request-ID")
    ) {
      headers.set("X-Request-ID", createRequestId(method));
    }

    return config;
  });
}

let isRefreshing = false;
let pendingQueue: Array<{
  resolve: (token: string) => void;
  reject: (error: unknown) => void;
}> = [];

function processQueue(error: unknown, token: string | null): void {
  for (const item of pendingQueue) {
    if (error || !token) {
      item.reject(error ?? new Error("Token refresh failed."));
    } else {
      item.resolve(token);
    }
  }
  pendingQueue = [];
}

function attachResponseInterceptor(client: AxiosInstance): void {
  client.interceptors.response.use(
    async (response) => {
      response.data = await completeMfa(response.data, async payload => (await authClient.post("auth/mfa/login/", payload)).data);
      return response;
    },
    async (error: AxiosError) => {
      const originalRequest = error.config as RetryableRequestConfig | undefined;
      const responseStatus = error.response?.status;

      if (!originalRequest || responseStatus !== 401) {
        return Promise.reject(error);
      }

      // A rejected password submission belongs to the sign-in form. It is not
      // evidence that an existing application session expired.
      if (getPathname(originalRequest.url, originalRequest.baseURL).endsWith("/auth/token/")) {
        return Promise.reject(error);
      }

      if (originalRequest._retry || shouldSkipAuth(originalRequest)) {
        clearTokens();
        redirectToLogin();
        return Promise.reject(error);
      }

      const refresh = getRefreshToken();

      if (!refresh) {
        clearTokens();
        redirectToLogin();
        return Promise.reject(error);
      }

      if (isRefreshing) {
        return new Promise((resolve, reject) => {
          pendingQueue.push({
            resolve: (token: string) => {
              const headers = ensureHeaders(originalRequest.headers);
              headers.set("Authorization", `Bearer ${token}`);
              originalRequest.headers = headers;
              resolve(client(originalRequest));
            },
            reject,
          });
        });
      }

      originalRequest._retry = true;
      isRefreshing = true;

      try {
        const response = await axios.post<RefreshResponse>(
          REFRESH_URL,
          { refresh },
          {
            timeout: REQUEST_TIMEOUT_MS,
            withCredentials: true,
            headers: {
              Accept: "application/json",
              "Content-Type": "application/json",
            },
          },
        );

        const newAccess = response.data.access;
        const newRefresh = response.data.refresh ?? refresh;

        saveTokens(newAccess, newRefresh);
        processQueue(null, newAccess);

        const headers = ensureHeaders(originalRequest.headers);
        headers.set("Authorization", `Bearer ${newAccess}`);
        originalRequest.headers = headers;

        return client(originalRequest);
      } catch (refreshError) {
        processQueue(refreshError, null);
        clearTokens();
        redirectToLogin();
        return Promise.reject(refreshError);
      } finally {
        isRefreshing = false;
      }
    },
  );
}

attachRequestInterceptor(apiClient);
attachRequestInterceptor(authClient);
attachResponseInterceptor(apiClient);
attachResponseInterceptor(authClient);

export default apiClient;
