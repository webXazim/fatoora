import { useSearchParams } from "react-router-dom";
import axios from "axios";
import { passwordResetConfirmApi, passwordResetStartApi, passwordResetVerifyApi } from "../features/auth/api";
import { AuthScreen } from "../components/auth/AuthScreen";
import { PasswordRecoveryForm } from "../components/auth/PasswordRecoveryForm";
import { safeAuthReturnPath } from "../lib/authReturnPath";
import "../styles/public/auth.css";

function extractError(error: unknown): string {
  if (!axios.isAxiosError(error)) return "Unable to complete password reset.";
  const data = error.response?.data as Record<string, unknown> | undefined;
  if (typeof data?.detail === "string") return data.detail;
  for (const value of Object.values(data ?? {})) {
    if (Array.isArray(value) && typeof value[0] === "string") return value[0];
  }
  return "Unable to complete password reset.";
}

async function withResetError<T>(operation: () => Promise<T>): Promise<T> {
  try { return await operation(); }
  catch (cause) { throw new Error(extractError(cause)); }
}

export default function PasswordResetPage() {
  const [params] = useSearchParams();
  const loginTo = params.get('next') ? `/login?next=${encodeURIComponent(safeAuthReturnPath(params.get('next')))}` : '/login';
  return <AuthScreen service="docs"><PasswordRecoveryForm loginTo={loginTo}
    requestCode={email => withResetError(() => passwordResetStartApi({ email }))}
    verifyCode={(email, code, challenge_id) => withResetError(() => passwordResetVerifyApi({ email, code, challenge_id }))}
    updatePassword={(email, reset_token, password) => withResetError(() => passwordResetConfirmApi({ email, reset_token, password }))}
  /></AuthScreen>;
}
