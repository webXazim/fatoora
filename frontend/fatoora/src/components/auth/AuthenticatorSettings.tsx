import { useEffect, useRef, useState } from 'react';
import QRCode from 'qrcode';
import '../../styles/auth-system.css';

export type AuthenticatorStatus = { enabled: boolean; recovery_codes_remaining: number; has_password?: boolean };
export type AuthenticatorSetup = { secret: string; otpauth_uri: string };
export type AuthenticatorApi = {
  status: () => Promise<AuthenticatorStatus>;
  setup: (password: string) => Promise<AuthenticatorSetup>;
  enable: (password: string, code: string) => Promise<{ recovery_codes: string[] }>;
  disable: (password: string, code: string) => Promise<unknown>;
  recovery: (password: string, code: string) => Promise<{ recovery_codes: string[] }>;
};

/** Shared settings UI; secrets/QR and recovery codes never leave this browser. */
export function AuthenticatorSettings({ api }: { api: AuthenticatorApi }) {
  const [status, setStatus] = useState<AuthenticatorStatus | null>(null);
  const [setup, setSetup] = useState<AuthenticatorSetup | null>(null), [qr, setQr] = useState('');
  const [password, setPassword] = useState(''), [code, setCode] = useState('');
  const [recoveryCodes, setRecoveryCodes] = useState<string[]>([]);
  const [error, setError] = useState(''), [notice, setNotice] = useState(''), [busy, setBusy] = useState(false);
  const apiRef = useRef(api);
  useEffect(() => { apiRef.current = api; }, [api]);
  useEffect(() => { let active = true; void apiRef.current.status().then(value => { if (active) setStatus(value); }).catch(() => { if (active) setError('Unable to load authenticator settings.'); }); return () => { active = false; }; }, []);
  useEffect(() => { let active = true; if (!setup) return; void QRCode.toDataURL(setup.otpauth_uri, { width: 220, margin: 2 }).then(value => { if (active) setQr(value); }).catch(() => {}); return () => { active = false; }; }, [setup]);
  async function run(action: () => Promise<void>) {
    if (busy) return; setBusy(true); setError(''); setNotice('');
    try { await action(); setStatus(await apiRef.current.status()); window.dispatchEvent(new Event('cs-account-security-changed')); }
    catch (reason) {
      const value = reason as { response?: { data?: { detail?: string; message?: string } }; body?: { message?: string }; message?: string };
      setError(value.response?.data?.detail || value.response?.data?.message || value.body?.message || value.message || 'Unable to change authenticator settings.');
    } finally { setBusy(false); }
  }
  function clearSecrets() { setPassword(''); setCode(''); setSetup(null); setQr(''); }
  return <section className="cs-authenticator-settings" aria-label="Authenticator security" style={{ maxWidth: 560 }}>
    <h3>Authenticator and recovery</h3>
    <p>{status?.enabled ? `Enabled · ${status.recovery_codes_remaining} recovery codes remaining` : 'Add an authenticator app to protect password, email-code and CS sign-in.'}</p>
    <p>Use your password for this service. If you sign in only with a CS account, set a local password through account recovery first.</p>
    {status?.has_password === false ? <p>Set a password through account recovery before managing your authenticator.</p> : null}
    {error ? <p role="alert">{error}</p> : null}{notice ? <p role="status">{notice}</p> : null}
    {recoveryCodes.length ? <div>
      <p>Save these recovery codes somewhere safe. Each works once. They will not be shown again.</p>
      <pre style={{ whiteSpace: 'pre-wrap', overflowWrap: 'anywhere', padding: 16, background: 'var(--cs-surface-subtle)' }}>{recoveryCodes.join('\n')}</pre>
      <button type="button" onClick={() => {
        const url = URL.createObjectURL(new Blob([recoveryCodes.join('\n') + '\n'], { type: 'text/plain' }));
        const link = document.createElement('a'); link.href = url; link.download = 'cs-recovery-codes.txt'; link.click(); URL.revokeObjectURL(url);
      }}>Download recovery codes</button>
      <button type="button" onClick={() => setRecoveryCodes([])}>I saved my codes</button>
    </div> : null}
    <form onSubmit={event => { event.preventDefault(); void run(async () => {
      if (setup) { const result = await apiRef.current.enable(password, code); setRecoveryCodes(result.recovery_codes); clearSecrets(); setNotice('Authenticator enabled. Other devices were signed out.'); }
      else if (!status?.enabled) { setSetup(await apiRef.current.setup(password)); setCode(''); }
    }); }}>
      <label>Current password<input type="password" autoComplete="current-password" value={password} onChange={event => setPassword(event.target.value)} maxLength={1024} required disabled={busy} /></label>
      {setup ? <div>
        <p>Scan this QR code with your authenticator app, or enter the setup key manually.</p>
        {qr ? <img src={qr} width={220} height={220} alt="Authenticator setup QR code" /> : null}
        <p><code style={{ overflowWrap: 'anywhere' }}>{setup.secret}</code></p>
      </div> : null}
      {setup || status?.enabled ? <label>Authenticator or recovery code<input type="text" value={code} onChange={event => setCode(event.target.value)} maxLength={128} autoComplete="one-time-code" required disabled={busy} /></label> : null}
      {!status?.enabled ? <button type="submit" disabled={busy || !password || (Boolean(setup) && !code) || status?.has_password === false}>{setup ? 'Enable authenticator' : 'Set up authenticator'}</button> : <div>
        <button type="button" disabled={busy || !password || !code} onClick={() => void run(async () => { const result = await apiRef.current.recovery(password, code); setRecoveryCodes(result.recovery_codes); clearSecrets(); setNotice('Recovery codes replaced. Previous codes no longer work.'); })}>Replace recovery codes</button>
        <button type="button" disabled={busy || !password || !code} onClick={() => void run(async () => { await apiRef.current.disable(password, code); clearSecrets(); setRecoveryCodes([]); setNotice('Authenticator disabled. Other devices were signed out.'); })}>Disable authenticator</button>
      </div>}
      {setup ? <button type="button" disabled={busy} onClick={clearSecrets}>Cancel setup</button> : null}
    </form>
  </section>;
}
