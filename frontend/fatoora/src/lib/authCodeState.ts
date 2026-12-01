/** UX metadata only. Never persist a code, password, token or authentication decision. */
export type AuthCodeState = { email: string; expiresAt: number; resendAt: number; challengeId?: string };
const prefix = 'cs-auth-code:v1:';
const retention = 24 * 60 * 60 * 1000;
export function readAuthCodeState(scope: string, email?: string): AuthCodeState | null {
  try {
    const raw = sessionStorage.getItem(prefix + scope);
    if (!raw) return null;
    const value = JSON.parse(raw) as AuthCodeState;
    const now = Date.now();
    if (typeof value.email !== 'string' || value.email.length > 254 || !value.email.includes('@') ||
        !Number.isFinite(value.expiresAt) || !Number.isFinite(value.resendAt) ||
        Math.max(value.expiresAt, value.resendAt) < now - retention ||
        value.expiresAt > now + retention || value.resendAt > now + retention ||
        (value.challengeId !== undefined && (typeof value.challengeId !== 'string' || value.challengeId.length > 128))) return null;
    if (email && value.email !== email.trim().toLowerCase()) return null;
    return { email: value.email, expiresAt: value.expiresAt, resendAt: value.resendAt, ...(value.challengeId ? { challengeId: value.challengeId } : {}) };
  } catch { return null; } // Storage may be blocked; server limits still apply.
}
export function writeAuthCodeState(scope: string, value: AuthCodeState) {
  try {
    sessionStorage.setItem(prefix + scope, JSON.stringify({ email: value.email.trim().toLowerCase(), expiresAt: value.expiresAt, resendAt: value.resendAt, ...(value.challengeId ? { challengeId: value.challengeId } : {}) }));
  } catch { /* Continue with in-memory state when storage is unavailable. */ }
}
export function clearAuthCodeState(scope: string) {
  try { sessionStorage.removeItem(prefix + scope); } catch { /* Storage unavailable. */ }
}

/** Respect structured server throttles without parsing translated message text. */
export function authCodeRetrySeconds(cause: unknown): number {
  if (!cause || typeof cause !== 'object') return 0;
  const error = cause as { status?: number; statusCode?: number; response?: { status?: number; data?: { wait_seconds?: number }; headers?: Record<string, unknown> }; body?: { wait_seconds?: number } };
  if ((error.response?.status ?? error.status ?? error.statusCode) !== 429) return 0;
  const value = Number(error.response?.data?.wait_seconds ?? error.body?.wait_seconds ?? error.response?.headers?.['retry-after'] ?? 60);
  return Number.isFinite(value) ? Math.min(86_400, Math.max(1, Math.ceil(value))) : 60;
}
