import { useEffect, useState } from 'react';
import type { ServiceKey } from '../components/navigation/serviceBrands';

export type SignInMethod = 'password' | 'email_code' | 'passkey' | 'service_account' | ServiceKey;
export type SignInHistory = { identifierHash: string; method: SignInMethod; methods: SignInMethod[]; at: number };
const names = { connect: 'CS Connect', docs: 'CS Fatoora', mail: 'CS Mail', mailer: 'CS Mailer', notes: 'CS Notes', keylang: 'CS KeyLang' };
const methods: readonly string[] = ['password', 'email_code', 'passkey', 'service_account', ...Object.keys(names)];
const lifetime = 90 * 24 * 60 * 60 * 1000;
const event = 'cs-sign-in-history-changed';
const key = (service: ServiceKey) => `cs:sign-in-methods:v1:${service}`;
const pendingKey = (service: ServiceKey) => `cs:pending-sign-in-method:v1:${service}`;
export const signInHistoryEvent = event;
export const serviceName = (service: ServiceKey) => names[service];
export const signInMethodName = (method: SignInMethod) => method === 'password' ? 'Password' : method === 'email_code' ? 'One-time email code' : method === 'passkey' ? 'Passkey' : method === 'service_account' ? 'Another CS service account' : names[method];
const validMethod = (value: unknown): value is SignInMethod => typeof value === 'string' && methods.includes(value);

async function identifierHash(service: ServiceKey, identifier: string) {
  const normalized = identifier.trim().toLowerCase();
  if (!normalized || normalized.length > 254 || [...normalized].some(character => character.charCodeAt(0) < 32 || character.charCodeAt(0) === 127)) return null;
  const bytes = await crypto.subtle.digest('SHA-256', new TextEncoder().encode(`${service}:${normalized}`));
  return Array.from(new Uint8Array(bytes), byte => byte.toString(16).padStart(2, '0')).join('');
}

function read(service: ServiceKey): SignInHistory[] {
  try {
    const value: unknown = JSON.parse(localStorage.getItem(key(service)) || '[]');
    return Array.isArray(value) ? value.filter((row): row is SignInHistory => Boolean(row && typeof row === 'object' && /^[a-f0-9]{64}$/.test(row.identifierHash) && validMethod(row.method) && row.method !== service && Array.isArray(row.methods) && row.methods.length <= 10 && row.methods.every(validMethod) && Number.isFinite(row.at) && row.at <= Date.now() && Date.now() - row.at < lifetime)).slice(0, 12) : [];
  } catch { return []; }
}

/** Browser history suggests methods; it never proves a session or links accounts. */
export function useSignInHistory(service: ServiceKey) {
  const [history, setHistory] = useState(() => ({ service, rows: read(service) }));
  useEffect(() => {
    const refresh = () => setHistory({ service, rows: read(service) });
    refresh();
    window.addEventListener(event, refresh);
    window.addEventListener('storage', refresh);
    window.addEventListener('focus', refresh);
    return () => {
      window.removeEventListener(event, refresh);
      window.removeEventListener('storage', refresh);
      window.removeEventListener('focus', refresh);
    };
  }, [service]);
  return history.service === service ? history.rows : [];
}

/** A browser hint only. Never use this record for authentication or linking. */
export async function rememberSuccessfulSignIn(service: ServiceKey, identifiers: string | readonly string[], method: SignInMethod) {
  try {
    if (!validMethod(method) || method === service) return;
    const hashes = [...new Set((await Promise.all((typeof identifiers === 'string' ? [identifiers] : identifiers).slice(0, 3).map(value => identifierHash(service, value)))).filter((value): value is string => Boolean(value)))];
    if (!hashes.length) return;
    const previous = read(service);
    const at = Date.now();
    const rows = hashes.map(hash => ({ identifierHash: hash, method, methods: [...new Set([...(previous.find(row => row.identifierHash === hash)?.methods || []), method])], at }));
    localStorage.setItem(key(service), JSON.stringify([...rows, ...previous.filter(row => !hashes.includes(row.identifierHash))].slice(0, 12)));
    sessionStorage.removeItem(pendingKey(service));
    window.dispatchEvent(new Event(event));
  } catch { /* Storage/crypto failure must never prevent successful sign-in. */ }
}

export async function lastSuccessfulSignIn(service: ServiceKey, identifier: string) {
  try {
    if (!identifier.trim()) return read(service)[0] ?? null;
    const hash = await identifierHash(service, identifier);
    return hash ? read(service).find(row => row.identifierHash === hash) ?? null : null;
  } catch { return null; }
}

export async function forgetSignInHint(service: ServiceKey, identifier: string) {
  try {
    const hash = await identifierHash(service, identifier);
    localStorage.setItem(key(service), JSON.stringify(read(service).filter(row => row.identifierHash !== hash)));
    window.dispatchEvent(new Event(event));
  } catch { /* Optional browser memory. */ }
}

export function forgetSignInHistory(service: ServiceKey) {
  try {
    localStorage.removeItem(key(service));
    window.dispatchEvent(new Event(event));
  } catch { /* Optional browser memory. */ }
}

export function stageServiceSignIn(service: ServiceKey, source: ServiceKey) {
  try { if (source !== service) sessionStorage.setItem(pendingKey(service), JSON.stringify({ method: source, at: Date.now() })); } catch { /* Optional hint. */ }
}

/** Call only after the destination has confirmed a real authenticated session. */
export async function rememberServiceSignIn(service: ServiceKey, identifier: string, fallback: SignInMethod = 'service_account') {
  let method = fallback;
  try {
    const raw = sessionStorage.getItem(pendingKey(service));
    sessionStorage.removeItem(pendingKey(service));
    const pending = raw ? JSON.parse(raw) : null;
    if (pending && Object.prototype.hasOwnProperty.call(names, pending.method) && pending.method !== service && Number.isFinite(pending.at) && pending.at <= Date.now() && Date.now() - pending.at < 10 * 60 * 1000) method = pending.method;
  } catch { /* Do not infer an exact source when the pending hint is unavailable. */ }
  await rememberSuccessfulSignIn(service, identifier, method);
}

export function passwordSignInMessage(_service: ServiceKey, error: string) {
  if (!/provided credentials|given credentials|no active account|invalid (?:email|credentials|password)|incorrect|unauthorized|unable to (?:log in|sign in) with (?:the provided credentials|those details)|email or password/i.test(error)) return error;
  return 'The email or password is incorrect. Please try again.';
}

export function accountLinkMessage(service: ServiceKey) {
  return `This email already has a ${names[service]} account. Sign in to that existing account with its password or another available method to confirm linking. Using the same email does not link accounts automatically.`;
}

export function serviceSignInMessage(service: ServiceKey, error: string) {
  return /already (?:uses|has)|account already.*email|sign in locally.*link/i.test(error) ? accountLinkMessage(service) : error;
}
