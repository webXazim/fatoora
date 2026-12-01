import { authClient } from '../api/client';
const get = async <T,>(method: string) => (await authClient.get<T>('auth/mfa/'+method+'/')).data;
const post = async <T,>(method: string, body: unknown) => (await authClient.post<T>('auth/mfa/'+method+'/',body)).data;
import type { AuthenticatorApi, AuthenticatorStatus, AuthenticatorSetup } from '../components/auth/AuthenticatorSettings';
export const authenticatorApi: AuthenticatorApi = {
  status: () => get<AuthenticatorStatus>('status'),
  setup: password => post<AuthenticatorSetup>('setup',{current_password:password}),
  enable: (password,code) => post<{recovery_codes:string[]}>('enable',{current_password:password,code}),
  disable: (password,code) => post('disable',{current_password:password,code}),
  recovery: (password,code) => post<{recovery_codes:string[]}>('recovery',{current_password:password,code}),
};
