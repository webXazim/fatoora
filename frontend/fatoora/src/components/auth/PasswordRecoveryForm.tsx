import { useEffect, useRef, useState, type FormEvent, type ReactNode } from 'react';
import { Link } from 'react-router-dom';
import { AuthCodeActions, AuthCodeInput, AuthHeading, AuthPasswordInput } from './AuthScreen';
import type { EmailCodeChallenge } from './EmailCodeLogin';

type Props = {
  requestCode: (email: string) => Promise<EmailCodeChallenge>;
  verifyCode: (email: string, code: string, challengeId: string) => Promise<{ reset_token: string }>;
  updatePassword: (email: string, resetToken: string, password: string) => Promise<unknown>;
  loginTo: string;
  completeNote?: ReactNode;
};

/** Verification and password entry are separate forms; the reset grant stays in memory. */
export function PasswordRecoveryForm({ requestCode, verifyCode, updatePassword, loginTo, completeNote }: Props) {
  const [step, setStep] = useState<'email' | 'code' | 'password' | 'complete'>('email');
  const [email, setEmail] = useState('');
  const [challenge, setChallenge] = useState<EmailCodeChallenge | null>(null);
  const [code, setCode] = useState('');
  const [grant, setGrant] = useState('');
  const [password, setPassword] = useState('');
  const [confirmation, setConfirmation] = useState('');
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');
  const [busy, setBusy] = useState(false);
  const [resendAt, setResendAt] = useState(0);
  const [expiresAt, setExpiresAt] = useState(0);
  const [now, setNow] = useState(() => Date.now());
  const pending = useRef(false);
  const content = useRef<HTMLDivElement>(null);
  useEffect(() => {
    content.current?.querySelector<HTMLElement>('h1')?.focus();
  }, [step]);
  useEffect(() => {
    const refresh = () => setNow(Date.now());
    const timer = window.setInterval(refresh, 1000);
    document.addEventListener('visibilitychange', refresh);
    return () => { window.clearInterval(timer); document.removeEventListener('visibilitychange', refresh); };
  }, []);
  const cooldown = Math.max(0, Math.ceil((resendAt - now) / 1000));
  const expired = step === 'code' && now >= expiresAt;
  function restart() {
    setStep('email'); setChallenge(null); setCode(''); setGrant(''); setPassword(''); setConfirmation(''); setError(''); setNotice('');
  }
  async function send() {
    if (pending.current || Date.now() < resendAt) return;
    pending.current = true; setBusy(true); setError(''); setNotice('');
    try {
      const address = email.trim().toLowerCase();
      const result = await requestCode(address);
      if (!result.challenge_id) throw new Error('Unable to request a reset code.');
      setEmail(address); setChallenge(result); setCode(''); setGrant('');
      setResendAt(Date.now() + (result.resend_after_seconds ?? 60) * 1000);
      setExpiresAt(Date.now() + (result.expires_in_seconds ?? 600) * 1000);
      setNow(Date.now()); setStep('code');
      setNotice('If this address has an eligible account, check your inbox and spam folder for a reset code.');
    } catch (cause) { setError(cause instanceof Error && cause.message ? cause.message : 'Unable to send a reset code.'); }
    finally { pending.current = false; setBusy(false); }
  }
  async function submit(event: FormEvent) {
    event.preventDefault();
    if (pending.current) return;
    if (step === 'email') { await send(); return; }
    if (step === 'code' && (!challenge || code.length !== 6 || Date.now() >= expiresAt)) return;
    if (step === 'password' && password !== confirmation) { setError('Passwords do not match.'); return; }
    pending.current = true; setBusy(true); setError('');
    try {
      if (step === 'code') {
        const result = await verifyCode(email, code, challenge!.challenge_id);
        if (!result.reset_token) throw new Error('Unable to verify this reset code.');
        setGrant(result.reset_token); setCode(''); setNotice(''); setStep('password');
      } else if (step === 'password') {
        await updatePassword(email, grant, password);
        setGrant(''); setPassword(''); setConfirmation(''); setStep('complete');
      }
    } catch (cause) { setError(cause instanceof Error && cause.message ? cause.message : 'Unable to complete password reset.'); }
    finally { pending.current = false; setBusy(false); }
  }
  return <div ref={content} className="cs-auth-recovery">
    <AuthHeading title={step === 'email' ? 'Reset your password' : step === 'code' ? 'Verify reset code' : step === 'password' ? 'Choose a new password' : 'Password updated'}
      description={step === 'code' ? <>Enter the six-digit code sent to <strong>{email}</strong>.</> : undefined} />
    {step === 'complete' ? <p role="status">Your password has been updated. You can now sign in.{completeNote}</p> : <form key={step} onSubmit={submit} aria-busy={busy}>
      {step === 'email' && <label>Email address<input type="email" autoComplete="email" maxLength={254} required disabled={busy} placeholder="you@example.com" value={email} onChange={event => setEmail(event.target.value)} /></label>}
      {step === 'code' && <>
        {notice && <p role="status">{notice}</p>}
        <label>Reset code<AuthCodeInput autoFocus required disabled={busy || expired} value={code} onChange={event => setCode(event.target.value)} /></label>
        {expired && <p role="status">This code has expired. Request a new code to continue.</p>}
      </>}
      {step === 'password' && <>
        <label>New password<AuthPasswordInput aria-label="New password" autoComplete="new-password" minLength={12} maxLength={256} required disabled={busy} autoFocus placeholder="At least 12 characters" value={password} onChange={event => setPassword(event.target.value)} /></label>
        <label>Confirm password<AuthPasswordInput aria-label="Confirm password" autoComplete="new-password" minLength={12} maxLength={256} required disabled={busy} placeholder="Repeat your password" value={confirmation} onChange={event => setConfirmation(event.target.value)} /></label>
      </>}
      {error && <p role="alert">{error}</p>}
      <button type="submit" disabled={busy || (step === 'email' && cooldown > 0) || (step === 'code' && (expired || code.length !== 6))}>{busy ? step === 'code' ? 'Verifying…' : step === 'password' ? 'Updating password…' : 'Sending code…' : step === 'code' ? 'Verify and continue' : step === 'password' ? 'Update password' : cooldown > 0 ? `Resend in ${cooldown}s` : 'Send reset code'}</button>
      {step === 'code' && <AuthCodeActions>
        <button type="button" disabled={busy || cooldown > 0} onClick={() => void send()}>{cooldown > 0 ? `Resend in ${cooldown}s` : 'Resend code'}</button>
        <button type="button" disabled={busy} onClick={restart}>Change email</button>
      </AuthCodeActions>}
      {step === 'password' && <button type="button" className="text-button" disabled={busy} onClick={restart}>Start again</button>}
    </form>}
    <div className="cs-auth-account-prompt"><Link to={loginTo}>Back to sign in</Link></div>
  </div>;
}
