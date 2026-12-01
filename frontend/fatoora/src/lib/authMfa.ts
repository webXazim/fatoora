export type MfaChallenge = { requires_mfa: true; challenge_token: string; expires_in_seconds?: number };
type Pending = { challenge: MfaChallenge; verify: (code: string) => Promise<unknown>; resolve: (result: unknown) => void; reject: (error: Error) => void };
export const MFA_REQUIRED_EVENT = 'cs-authenticator-required';
export type PendingMfa = Pending;

/** Finish the independent factor before the calling auth client receives tokens. */
export function completeMfa<T>(response: T, verify: (payload: { challenge_token: string; code: string }) => Promise<unknown>): Promise<T> {
  const wrapper = response as { data?: unknown } | null;
  const value = (wrapper?.data && typeof wrapper.data === 'object' ? wrapper.data : response) as (Partial<MfaChallenge> & { two_factor_required?: boolean; expires_in?: number }) | null;
  if (!(value?.requires_mfa || value?.two_factor_required) || typeof value.challenge_token !== 'string') return Promise.resolve(response);
  const challenge: MfaChallenge = { requires_mfa: true, challenge_token: value.challenge_token, expires_in_seconds: value.expires_in_seconds || value.expires_in || 300 };
  return new Promise<T>((resolve, reject) => {
    window.dispatchEvent(new CustomEvent<Pending>(MFA_REQUIRED_EVENT, { detail: {
      challenge,
      verify: code => verify({ challenge_token: challenge.challenge_token, code }),
      resolve: result => {
        // Preserve only the provider's display label; all credentials and user
        // authority must come from the verified second-factor response.
        const provider = (value as { provider_account?: unknown }).provider_account;
        if (provider && result && typeof result === 'object') {
          const verified = result as { data?: unknown };
          resolve((wrapper?.data && verified.data && typeof verified.data === 'object'
            ? { ...verified, data: { ...verified.data, provider_account: provider } }
            : { ...verified, provider_account: provider }) as T);
        } else resolve(result as T);
      }, reject,
    } }));
  });
}
