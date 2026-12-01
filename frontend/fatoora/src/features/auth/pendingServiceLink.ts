import { CROSS_SERVICE_LOGIN_ENABLED } from "../../lib/crossServiceLogin";

/** Retired cross-login state must never interrupt native CS Fatoora sign-in. */
export function clearRetiredServiceLink(): void {
  if (CROSS_SERVICE_LOGIN_ENABLED || typeof window === "undefined") return;
  try {
    window.sessionStorage.removeItem("notes:pending-messenger-link");
    window.sessionStorage.removeItem("cs:pending-sign-in-method:v1:docs");
  } catch { /* Optional browser storage must not prevent authentication. */ }
}

export function pendingServiceLink(): string | null {
  if (!CROSS_SERVICE_LOGIN_ENABLED) {
    clearRetiredServiceLink();
    return null;
  }
  try { return window.sessionStorage.getItem("notes:pending-messenger-link"); }
  catch { return null; }
}
