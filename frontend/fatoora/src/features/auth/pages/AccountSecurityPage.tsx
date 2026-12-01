import { useState } from 'react';
import { Link } from 'react-router-dom';
import { AuthenticatorSettings } from '../../../components/auth/AuthenticatorSettings';
import { DeviceSessions, type DeviceSessionApi } from '../../../components/auth/DeviceSessions';
import { authenticatorApi } from '../../../lib/authenticatorApi';
import { authClient } from '../../../api/client';
import { changePasswordApi, getSecurityOverviewApi, revokeSessionApi } from '../api';

const devices: DeviceSessionApi = {
  list: async () => (await getSecurityOverviewApi()).sessions.filter(value => value.active !== false).map(value => ({ id:value.id, device:value.device, ip:value.ip_address, last_seen:value.last_active, current:value.current })),
  revoke: id => revokeSessionApi({session_id:id}),
  revokeOthers: () => authClient.post('auth/mfa/revoke-others/',{}),
};
export default function AccountSecurityPage() {
  const [password,setPassword]=useState(''),[next,setNext]=useState(''),[confirm,setConfirm]=useState(''),[message,setMessage]=useState(''),[busy,setBusy]=useState(false);
  return <main style={{maxWidth:900,margin:'32px auto',padding:24}}>
    <Link to="/profile">Back to account</Link><h1>Account security</h1>
    <AuthenticatorSettings api={authenticatorApi} />
    <section><h3>Password</h3><form onSubmit={async event => {
      event.preventDefault();if(busy)return;setBusy(true);setMessage('');
      try {if(next!==confirm)throw new Error('Passwords do not match.');await changePasswordApi({current_password:password,new_password:next});setPassword('');setNext('');setConfirm('');setMessage('Password changed. Other devices were signed out.');}
      catch(reason){setMessage(reason instanceof Error?reason.message:'Unable to change password.');}finally{setBusy(false);}
    }}>
      <label>Current password<input type="password" autoComplete="current-password" maxLength={1024} value={password} onChange={event=>setPassword(event.target.value)} required /></label>
      <label>New password<input type="password" autoComplete="new-password" minLength={12} maxLength={1024} value={next} onChange={event=>setNext(event.target.value)} required /></label>
      <label>Confirm password<input type="password" autoComplete="new-password" minLength={12} maxLength={1024} value={confirm} onChange={event=>setConfirm(event.target.value)} required /></label>
      <button type="submit" disabled={busy}>Change password</button><p role="status">{message}</p>
    </form></section>
    <DeviceSessions api={devices} />
  </main>;
}
