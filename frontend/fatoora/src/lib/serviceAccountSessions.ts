import { useEffect, useState } from "react";
import { SERVICE_BRANDS, type ServiceKey } from "../components/navigation/serviceBrands";

import { CROSS_SERVICE_LOGIN_ENABLED } from "./crossServiceLogin";

const endpoints: Record<ServiceKey, string> = {
  connect: "https://connect.crescentsphere.com/api/v1/accounts/federation/session-account/?presence=1",
  docs: "https://docs.crescentsphere.com/api/v1/auth/federation/session-account/?presence=1",
  mail: "https://mail.crescentsphere.com/api/auth/federation/session-account",
  mailer: "https://mailer.crescentsphere.com/api/v1/auth/federation/session-account",
  notes: "https://notes.crescentsphere.com/api/v1/auth/federation/session-account",
  keylang: "https://keylang.crescentsphere.com/api/v1/auth/federation/session-account",
};

/** Read only a boolean from fixed sister-service origins; never cache account data. */
export async function discoverServiceAccountSessions(services: readonly ServiceKey[], signal: AbortSignal): Promise<ServiceKey[]> {
  if (!CROSS_SERVICE_LOGIN_ENABLED) return [];
  const results = await Promise.all(services.map(async service => {
    const controller = new AbortController();
    const abort = () => controller.abort();
    signal.addEventListener("abort", abort, { once: true });
    if (signal.aborted) abort();
    const timeout = setTimeout(abort, 4000);
    try {
      const response = await fetch(endpoints[service], {
        credentials: "include", cache: "no-store", redirect: "error", signal: controller.signal,
      });
      if (!response.ok) return null;
      const payload: unknown = await response.json();
      return payload && typeof payload === "object" && (payload as { signed_in?: unknown }).signed_in === true ? service : null;
    } catch { return null; }
    finally { clearTimeout(timeout); signal.removeEventListener("abort", abort); }
  }));
  return results.filter((service): service is ServiceKey => service !== null);
}

export function useServiceAccountSessions(current: ServiceKey, available: readonly ServiceKey[]) {
  const key = SERVICE_BRANDS.filter(service => service.key !== current && available.includes(service.key)).map(service => service.key).join(",");
  const [result, setResult] = useState<{ key: string; accounts: ServiceKey[] }>({ key: "", accounts: [] });
  useEffect(() => {
    if (!key) return;
    let active = true;
    let controller: AbortController | undefined;
    const refresh = () => {
      controller?.abort();
      const request = new AbortController();
      controller = request;
      void discoverServiceAccountSessions(key.split(",") as ServiceKey[], request.signal).then(accounts => {
        if (active && !request.signal.aborted) setResult({ key, accounts });
      });
    };
    const visible = () => { if (document.visibilityState === "visible") refresh(); };
    refresh();
    window.addEventListener("focus", visible);
    document.addEventListener("visibilitychange", visible);
    const timer = window.setInterval(visible, 30000);
    return () => {
      active = false;
      controller?.abort();
      clearInterval(timer);
      window.removeEventListener("focus", visible);
      document.removeEventListener("visibilitychange", visible);
    };
  }, [key]);
  return result.key === key ? result.accounts : [];
}
