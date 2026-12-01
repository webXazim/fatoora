import { useEffect, useId, useRef, useState, type FormEvent } from 'react';
import { AuthCodeActions, AuthCodeInput } from './AuthScreen';
import { authCodeRetrySeconds, clearAuthCodeState, readAuthCodeState, writeAuthCodeState } from '../../lib/authCodeState';

export type EmailCodeChallenge = { challenge_id: string; resend_after_seconds?: number; expires_in_seconds?: number };
type Props = {
  initialEmail?: string;
  initialChallenge?: EmailCodeChallenge;
  initialError?: string;
  storageScope?: string;
  codeLabel?: string;
  submitLabel?: string;
  requestLabel?: string;
  requestCode: (email: string) => Promise<EmailCodeChallenge>;
  confirmCode: (email: string, code: string, challengeId: string) => Promise<void>;
  onCancel: () => void;
  cancelLabel?: string;
};

/** Same email-code form across services; sessions and return paths stay service-owned. */
export function EmailCodeLogin({ initialEmail = '', initialChallenge, initialError = '', storageScope = 'login', codeLabel = 'Sign-in code', submitLabel = 'Verify and sign in', requestLabel = 'Send sign-in code', requestCode, confirmCode, onCancel, cancelLabel = 'Back to password sign-in' }: Props) {
  const [restored] = useState(() => initialChallenge ? null : readAuthCodeState(storageScope, initialEmail));
  const [email, setEmail] = useState(initialEmail || restored?.email || '');
  const [challenge, setChallenge] = useState<EmailCodeChallenge | null>(initialChallenge || (restored?.challengeId ? { challenge_id: restored.challengeId } : null));
  const [code, setCode] = useState('');
  const [operation, setOperation] = useState<'send' | 'verify' | null>(null);
  const busy = operation !== null;
  const [error, setError] = useState(initialError);
  const [resendAt, setResendAt] = useState(() => initialChallenge ? Date.now() + Math.max(60, initialChallenge.resend_after_seconds || 60) * 1000 : restored?.resendAt || 0);
  const [seconds, setSeconds] = useState(() => Math.max(0, Math.ceil((resendAt - Date.now()) / 1000)));
  const [expiresAt, setExpiresAt] = useState(() => initialChallenge ? Date.now() + (initialChallenge.expires_in_seconds || 600) * 1000 : restored?.expiresAt || 0);
  const [expired, setExpired] = useState(() => Boolean(challenge) && Date.now() >= expiresAt);
  const pending = useRef(false);
  const codeInput = useRef<HTMLInputElement>(null);
  const errorId = useId();
  useEffect(() => {
    if (challenge) codeInput.current?.focus();
    const update = () => {
      setSeconds(Math.max(0, Math.ceil((resendAt - Date.now()) / 1000)));
      setExpired(Date.now() >= expiresAt);
    };
    update();
    const timer = window.setInterval(update, 1000);
    document.addEventListener('visibilitychange', update);
    return () => { window.clearInterval(timer); document.removeEventListener('visibilitychange', update); };
  }, [challenge, resendAt, expiresAt]);
  useEffect(() => {
    if (challenge || resendAt > Date.now()) writeAuthCodeState(storageScope, { email, ...(challenge ? { challengeId: challenge.challenge_id } : {}), expiresAt, resendAt });
  }, [storageScope, email, challenge, expiresAt, resendAt]);
  async function send() {
    if (pending.current || Date.now() < resendAt) return;
    pending.current = true;
    setOperation('send'); setError('');
    const address = email.trim().toLowerCase();
    try {
      const result = await requestCode(address);
      if (!result.challenge_id) throw new Error('Unable to request a sign-in code.');
      const resendSeconds = Math.max(60, result.resend_after_seconds || 60);
      setEmail(address); setChallenge(result); setCode(''); setSeconds(resendSeconds);
      setResendAt(Date.now() + resendSeconds * 1000);
      setExpiresAt(Date.now() + (result.expires_in_seconds || 600) * 1000); setExpired(false);
    } catch (cause) {
      const wait = authCodeRetrySeconds(cause);
      if (wait) { setSeconds(wait); setResendAt(Date.now() + wait * 1000); }
      setError(cause instanceof Error ? cause.message : 'Unable to request a code.');
    }
    finally { pending.current = false; setOperation(null); }
  }
  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (pending.current) return;
    if (!challenge) { await send(); return; }
    if (Date.now() >= expiresAt || code.length !== 6) return;
    pending.current = true;
    setOperation('verify'); setError('');
    try { await confirmCode(email.trim().toLowerCase(), code, challenge.challenge_id); clearAuthCodeState(storageScope); setCode(''); }
    catch (cause) { setError(cause instanceof Error ? cause.message : 'Unable to verify the code.'); }
    finally { pending.current = false; setOperation(null); }
  }
  return <form onSubmit={submit} className="cs-email-code-form" aria-busy={busy}>
    <label>Email address<input type="email" autoComplete="email" autoCapitalize="none" spellCheck={false} placeholder="you@example.com" required maxLength={254} value={email} disabled={busy} readOnly={Boolean(challenge)} onChange={event => setEmail(event.target.value)} /></label>
    {challenge && <>
      <p role="status" className="muted">If this address has an eligible account, check your inbox and spam folder for a code.</p>
      <label>{codeLabel}<AuthCodeInput inputRef={codeInput} required disabled={busy || expired} aria-invalid={Boolean(error)} aria-describedby={error ? errorId : undefined} value={code} onChange={event => setCode(event.target.value)} /></label>
      {expired && <p role="status" className="muted">This code has expired. Request a new code to continue.</p>}
    </>}
    {error && <p id={errorId} className="auth-error" role="alert">{error}</p>}
    <button type="submit" disabled={busy || (!challenge && seconds > 0) || (Boolean(challenge) && (expired || code.length !== 6))}>{operation === 'send' ? 'Sending code…' : operation === 'verify' ? 'Verifying…' : challenge ? submitLabel : seconds > 0 ? `Try again in ${seconds}s` : requestLabel}</button>
    {challenge && <AuthCodeActions>
      <button type="button" disabled={busy || seconds > 0} onClick={() => void send()}>{operation === 'send' ? 'Sending code…' : seconds > 0 ? `Resend in ${seconds}s` : 'Resend code'}</button>
      <button type="button" disabled={busy} onClick={() => { clearAuthCodeState(storageScope); setChallenge(null); setCode(''); setError(''); setSeconds(0); setResendAt(0); setExpiresAt(0); setExpired(false); }}>Change email</button>
    </AuthCodeActions>}
    <button type="button" className="text-button" disabled={busy} onClick={() => { clearAuthCodeState(storageScope); setCode(''); onCancel(); }}>{cancelLabel}</button>
  </form>;
}
