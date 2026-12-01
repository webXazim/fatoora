import { useEffect, useId, useState, type FormEventHandler, type InputHTMLAttributes, type ReactNode, type Ref } from 'react';
import { Link, useLocation, type LinkProps } from 'react-router-dom';
import { ServiceBrandSwitcher } from '../navigation/ServiceBrandSwitcher';
import type { ServiceKey } from '../navigation/serviceBrands';
import { forgetSignInHistory, lastSuccessfulSignIn, passwordSignInMessage, signInHistoryEvent, useSignInHistory, type SignInHistory } from '../../lib/signInHistory';

/** Shared by all six independently deployed apps. Sync with scripts/sync-auth-design.mjs. */
export function AuthScreen({ service, title, description, children, footer, mainRef, mainId = 'auth-main' }: {
  service: ServiceKey; title?: string; description?: ReactNode; children: ReactNode;
  footer?: ReactNode; mainRef?: Ref<HTMLElement>; mainId?: string;
}) {
  const location = useLocation();
  const history = useSignInHistory(service);
  const next = new URLSearchParams(location.search).get('next');
  const passkeyTo = `/auth/sign-in?method=passkey${next ? `&next=${encodeURIComponent(next)}` : ''}`;
  return <main ref={mainRef} id={mainId} tabIndex={-1} className={`cs-auth cs-auth--${service} cs-auth-screen`}>
    <a className="cs-auth-skip" href="#auth-form-content">Skip to account form</a>
    <section className="cs-auth-panel">
      <div className="cs-auth-card">
        <div className="cs-auth-brand"><ServiceBrandSwitcher activeService={service} /></div>
        <div id="auth-form-content" className="cs-auth-content" tabIndex={-1}>
          {title && <AuthHeading title={title} description={description} />}
          {children}
          {footer && <div className="cs-auth-account-prompt">{footer}</div>}
        </div>
        {(history.length > 0 || service === 'notes') && <div className="cs-auth-account-actions">
          {service === 'notes' && <><Link to={passkeyTo}>Use a passkey</Link><Link to="/auth/recovery">Restore encrypted vault</Link></>}
          {history.length > 0 && <button className="cs-auth-forget-history" type="button" onClick={() => forgetSignInHistory(service)}>Forget sign-in history</button>}
        </div>}
        <p className="cs-auth-policy">By continuing, you agree to the <a href={service === 'mail' ? '/legal/terms' : service === 'connect' || service === 'docs' ? 'https://crescentsphere.com/terms' : '/terms'}>Terms of Service</a> and <a href={service === 'mail' ? '/legal/privacy' : service === 'connect' || service === 'docs' ? 'https://crescentsphere.com/privacy' : '/privacy'}>Privacy Policy</a>.</p>
      </div>
    </section>
  </main>;
}

export function AuthHeading({ title, description }: { title: string; description?: ReactNode }) {
  return <header className="cs-auth-heading"><h1 id="auth-title" tabIndex={-1}>{title}</h1>{description && <p>{description}</p>}</header>;
}

/** One code field supports typing, full-code paste, mobile keyboards and autofill. */
export function AuthCodeInput({ inputRef, onChange, className = '', ...props }: InputHTMLAttributes<HTMLInputElement> & { inputRef?: Ref<HTMLInputElement> }) {
  return <input {...props} ref={inputRef} className={`cs-auth-code ${className}`} type="text" inputMode="numeric" autoComplete="one-time-code" autoCapitalize="none" spellCheck={false} pattern="[0-9]{6}" minLength={6} maxLength={6} placeholder="000000" onChange={event => {
    event.currentTarget.value = event.currentTarget.value.replace(/\D/g, '').slice(0, 6);
    onChange?.(event);
  }} />;
}

export function AuthCodeActions({ children }: { children: ReactNode }) {
  return <div className="cs-auth-code-actions">{children}</div>;
}

export function AuthPasswordInput({ id, ...props }: Omit<InputHTMLAttributes<HTMLInputElement>, 'type'>) {
  const generatedId = useId();
  const [visible, setVisible] = useState(false);
  const inputId = id ?? generatedId;
  return <span className="cs-auth-password">
    <input {...props} aria-label={props['aria-label'] ?? 'Password'} id={inputId} type={visible ? 'text' : 'password'} />
    <button type="button" disabled={props.disabled} aria-controls={inputId} aria-label={visible ? 'Hide password' : 'Show password'} aria-pressed={visible} onClick={() => setVisible(value => !value)}>{visible ? 'Hide' : 'Show'}</button>
  </span>;
}

export function AuthLoginOptions({ onCode, forgotTo, busy }: { onCode: () => void; forgotTo: string; busy?: boolean }) {
  return <div className="cs-auth-login-options">
    <button type="button" disabled={busy} onClick={onCode}>Use a one-time code</button>
    <Link to={forgotTo}>Forgot password?</Link>
  </div>;
}

export function AuthAccountPrompt({ signup = false, to, state }: { signup?: boolean; to: string; state?: LinkProps['state'] }) {
  return <p className="cs-auth-account-prompt">{signup ? 'Already have an account?' : 'New here?'} <Link to={to} state={state}>{signup ? 'Sign in' : 'Create an account'}</Link></p>;
}

/** Identical native sign-in form; each app supplies only its API callback and input state. */
export function AuthPasswordForm({ service, onSubmit, onCode, forgotTo, busy = false, email, password, error }: {
  service: ServiceKey;
  onSubmit: FormEventHandler<HTMLFormElement>; onCode: () => void; forgotTo: string; busy?: boolean;
  email?: InputHTMLAttributes<HTMLInputElement>; password?: Omit<InputHTMLAttributes<HTMLInputElement>, 'type'>; error?: ReactNode;
}) {
  const [typedIdentifier, setTypedIdentifier] = useState(String(email?.defaultValue || ''));
  const identifier = String(email?.value ?? typedIdentifier);
  const [history, setHistory] = useState<{ identifier: string; value: SignInHistory | null } | null>(null);
  useEffect(() => {
    let active = true;
    const refresh = () => { void lastSuccessfulSignIn(service, identifier).then(value => { if (active) setHistory({ identifier, value }); }); };
    refresh();
    window.addEventListener(signInHistoryEvent, refresh);
    window.addEventListener('storage', refresh);
    return () => { active = false; window.removeEventListener(signInHistoryEvent, refresh); window.removeEventListener('storage', refresh); };
  }, [service, identifier]);
  const previous = history?.identifier === identifier ? history.value : null;
  return <form onSubmit={onSubmit} aria-busy={busy}>
    <label>Email address<input name="email" type="email" autoComplete="email" required maxLength={254} placeholder="you@example.com" {...email} onChange={event => { setTypedIdentifier(event.target.value); email?.onChange?.(event); }} disabled={busy} /></label>
    <label><span className="cs-auth-field-label">Password{previous?.methods.includes('password') && <span className="cs-auth-method-tag" aria-label={previous.method === 'password' ? 'Password: last used on this browser' : 'Password: used before on this browser'}>{previous.method === 'password' ? 'Last used' : 'Used before'}</span>}</span><AuthPasswordInput name="password" autoComplete="current-password" required maxLength={256} placeholder="Enter your password" {...password} disabled={busy} /></label>
    <AuthLoginOptions onCode={onCode} forgotTo={forgotTo} busy={busy} />
    {error && <div role="alert">{typeof error === 'string' ? passwordSignInMessage(service, error) : error}</div>}
    <button type="submit" disabled={busy}>{busy ? 'Signing in…' : 'Sign in'}</button>
  </form>;
}
