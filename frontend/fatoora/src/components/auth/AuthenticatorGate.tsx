import { useEffect, useId, useRef, useState } from 'react';
import { MFA_REQUIRED_EVENT, type PendingMfa } from '../../lib/authMfa';
import '../../styles/auth-system.css';

export function AuthenticatorGate() {
  const [pending, setPending] = useState<PendingMfa | null>(null);
  const [code, setCode] = useState(''), [recovery, setRecovery] = useState(false);
  const [error, setError] = useState(''), [busy, setBusy] = useState(false);
  const [expired, setExpired] = useState(false);
  const dialog = useRef<HTMLDialogElement>(null), current = useRef<PendingMfa | null>(null);
  const title = useId(), message = useId();
  useEffect(() => {
    const receive = (event: Event) => {
      current.current?.reject(new Error('Sign-in was replaced by another attempt.'));
      const next = (event as CustomEvent<PendingMfa>).detail;
      current.current = next; setPending(next); setCode(''); setRecovery(false); setError(''); setBusy(false); setExpired(false);
    };
    window.addEventListener(MFA_REQUIRED_EVENT, receive);
    return () => { window.removeEventListener(MFA_REQUIRED_EVENT, receive); current.current?.reject(new Error('Sign-in cancelled.')); current.current = null; };
  }, []);
  useEffect(() => {
    if (!pending) return;
    dialog.current?.showModal();
    const timeout = window.setTimeout(() => setExpired(true), Math.max(1, Math.min(300, pending.challenge.expires_in_seconds || 300)) * 1000);
    return () => window.clearTimeout(timeout);
  }, [pending]);
  function cancel() {
    current.current?.reject(new Error('Sign-in cancelled.'));
    current.current = null; setPending(null);
  }
  if (!pending) return null;
  return <dialog ref={dialog} className="cs-mfa-dialog" aria-labelledby={title} onCancel={event => { event.preventDefault(); cancel(); }} style={{ boxSizing: 'border-box', color: 'var(--cs-text)', background: 'var(--cs-surface)', border: '1px solid var(--cs-control-border)', borderRadius: 12, padding: 28, width: 'min(420px, calc(100vw - 32px))', maxHeight: 'calc(100dvh - 32px)', overflow: 'auto' }}>
    <h2 id={title}>Verify your sign-in</h2>
    <p>{recovery ? 'Enter one of your single-use recovery codes.' : 'Enter the six-digit code from your authenticator app.'}</p>
    <form className="auth-form" onSubmit={async event => {
      event.preventDefault(); if (busy || expired || current.current !== pending) return;
      setBusy(true); setError('');
      try {
        const result = await pending.verify(code.trim());
        if (current.current !== pending) return;
        pending.resolve(result); current.current = null; setPending(null);
      } catch (reason) {
        if (current.current !== pending) return;
        const value = reason as { response?: { data?: { detail?: string; message?: string } }; body?: { detail?: string; message?: string }; message?: string };
        setError(value.response?.data?.detail || value.response?.data?.message || value.body?.detail || value.body?.message || value.message || 'Unable to verify this code.');
      } finally { if (current.current === pending) setBusy(false); }
    }}>
      <label className="auth-field"><span>{recovery ? 'Recovery code' : 'Authentication code'}</span><input autoFocus value={code} onChange={event => setCode(event.target.value)} type="text" inputMode={recovery ? 'text' : 'numeric'} autoComplete={recovery ? 'off' : 'one-time-code'} pattern={recovery ? undefined : '[0-9]{6}'} minLength={recovery ? 8 : 6} maxLength={recovery ? 128 : 6} disabled={busy || expired} required aria-invalid={Boolean(error)} aria-describedby={message} /></label>
      <p id={message} role={error || expired ? 'alert' : undefined}>{expired ? 'This sign-in expired. Cancel and sign in again.' : error || 'Each authenticator code works once. Wait for a new code if you just used it.'}</p>
      <button type="submit" className="auth-submit" disabled={busy || expired || !code.trim()}>{busy ? 'Verifying…' : 'Verify and sign in'}</button>
      <button type="button" onClick={() => { setRecovery(value => !value); setCode(''); setError(''); }} disabled={busy}>{recovery ? 'Use an authenticator code' : 'Use a recovery code'}</button>
      <button type="button" onClick={cancel} disabled={busy}>Cancel sign-in</button>
    </form>
  </dialog>;
}
