import { useEffect, useRef, useState } from 'react';
import '../../styles/auth-system.css';
export type DeviceSession = { id: string; device: string; ip?: string | null; last_seen: string; current: boolean };
export type DeviceSessionApi = { list: () => Promise<DeviceSession[]>; revoke: (id: string) => Promise<unknown>; revokeOthers: () => Promise<unknown> };
export function DeviceSessions({ api, loginPath = '/login' }: { api: DeviceSessionApi; loginPath?: string }) {
  const [sessions, setSessions] = useState<DeviceSession[]>([]), [error, setError] = useState(''), [busy, setBusy] = useState(false);
  const apiRef = useRef(api);
  useEffect(() => { apiRef.current = api; }, [api]);
  useEffect(() => { let active = true; const refresh=()=>{ void apiRef.current.list().then(value => { if (active) setSessions(value); }).catch(() => { if (active) setError('Unable to load signed-in devices.'); }); }; refresh(); window.addEventListener('cs-account-security-changed',refresh); return () => { active = false; window.removeEventListener('cs-account-security-changed',refresh); }; }, []);
  async function revoke(id?: string) {
    if (busy) return; setBusy(true); setError('');
    try {
      if (id) await apiRef.current.revoke(id); else await apiRef.current.revokeOthers();
      if (id && sessions.find(value => value.id === id)?.current) { window.location.assign(loginPath); return; }
      setSessions(await apiRef.current.list());
    } catch { setError('Unable to sign out this device. Please try again.'); }
    finally { setBusy(false); }
  }
  return <section className="cs-device-sessions" aria-label="Signed-in devices">
    <h3>Signed-in devices</h3><p>Manage sessions for this service account.</p>
    {error ? <p role="alert">{error}</p> : null}
    {sessions.length ? sessions.map(value => <div key={value.id} style={{ padding: '12px 0', borderBottom: '1px solid #cbd5e1', display: 'flex', flexWrap: 'wrap', gap: 12, alignItems: 'center' }}>
      <div style={{ flex: 1, minWidth: 180, overflowWrap: 'anywhere' }}><strong>{value.device || 'Browser session'}{value.current ? ' · This device' : ''}</strong><p>{value.ip || 'Location unavailable'} · Last active {new Date(value.last_seen).toLocaleString()}</p></div>
      <button type="button" disabled={busy} onClick={() => void revoke(value.id)}>Sign out{value.current ? ' this device' : ' device'}</button>
    </div>) : <p>No active devices to show.</p>}
    <button type="button" disabled={busy || !sessions.some(value => !value.current)} onClick={() => void revoke()}>Sign out other devices</button>
  </section>;
}
