import { type FormEvent, useEffect, useId, useRef, useState } from "react";
import { Link, useNavigate, useSearchParams } from "react-router-dom";
import axios from "axios";
import { useQueryClient } from "@tanstack/react-query";
import { getAccessToken } from "../features/auth/store";
import { safeAuthReturnPath } from "../lib/authReturnPath";
import { authCodeRetrySeconds, clearAuthCodeState, readAuthCodeState, writeAuthCodeState } from "../lib/authCodeState";

import { sendOtpApi, verifyOtpApi } from "../features/auth/api";
import { AuthCodeActions, AuthCodeInput, AuthScreen } from "../components/auth/AuthScreen";
import "../styles/public/auth.css";

function extractError(error: unknown): string {
  if (!axios.isAxiosError(error)) return "Unable to verify this code.";
  const detail = (error.response?.data as { detail?: string } | undefined)?.detail;
  return detail || "Unable to verify this code.";
}

export default function EmailVerificationPage() {
  const [params, setParams] = useSearchParams();
  const navigate = useNavigate();
  const loginTo = params.get('next') ? `/login?next=${encodeURIComponent(safeAuthReturnPath(params.get('next')))}` : '/login';
  const queryClient = useQueryClient();
  const [email, setEmail] = useState((params.get("email") || "").trim().toLowerCase());
  const [emailInput, setEmailInput] = useState("");
  const purpose = "email_verification";
  const [restored] = useState(() => params.get('email') ? readAuthCodeState('verify-email', params.get('email')!) : null);
  const initialExpiresAt = restored?.expiresAt || (params.get('sent') === '1' ? Date.parse(params.get('expires_at') || '') : 0);
  const codeAlreadySent = Boolean(Number.isFinite(initialExpiresAt) && initialExpiresAt > 0);
  const [codeSent, setCodeSent] = useState(codeAlreadySent);
  const [code, setCode] = useState("");
  const errorId = useId();
  const actionPending = useRef(false);
  const codeInput = useRef<HTMLInputElement>(null);
  const [message, setMessage] = useState("");
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(false);
  const [resendAt, setResendAt] = useState(restored?.resendAt || 0);
  const [cooldown, setCooldown] = useState(() => Math.max(0, Math.ceil((resendAt - Date.now()) / 1000)));
  const [resending, setResending] = useState(false);
  useEffect(() => { if (codeSent && !resending) codeInput.current?.focus(); }, [codeSent, resending]);
  useEffect(() => {
    const update = () => setCooldown(Math.max(0, Math.ceil((resendAt - Date.now()) / 1000)));
    update();
    const timer = window.setInterval(update, 1000);
    document.addEventListener('visibilitychange', update);
    return () => { window.clearInterval(timer); document.removeEventListener('visibilitychange', update); };
  }, [resendAt]);
  const [expiresAt, setExpiresAt] = useState(Number.isFinite(initialExpiresAt) && initialExpiresAt > 0 ? new Date(initialExpiresAt).toISOString() : '');
  const [remainingSeconds, setRemainingSeconds] = useState<number | null>(null);

  useEffect(() => {
    // Opening/reloading a page never sends mail. Only remember display deadlines.
    if (email && (codeSent || resendAt > Date.now())) writeAuthCodeState('verify-email', { email, expiresAt: Date.parse(expiresAt) || 0, resendAt });
  }, [email, codeSent, expiresAt, resendAt]);

  useEffect(() => {
    if (!expiresAt) {
      setRemainingSeconds(null);
      return;
    }
    const updateRemaining = () => {
      const remaining = Math.max(0, Math.ceil((new Date(expiresAt).getTime() - Date.now()) / 1000));
      setRemainingSeconds(Number.isFinite(remaining) ? remaining : null);
    };
    updateRemaining();
    const timer = window.setInterval(updateRemaining, 1000);
    document.addEventListener('visibilitychange', updateRemaining);
    return () => { window.clearInterval(timer); document.removeEventListener('visibilitychange', updateRemaining); };
  }, [expiresAt]);

  const expiryLabel = remainingSeconds === null
    ? null
    : `${String(Math.floor(remainingSeconds / 60)).padStart(2, "0")}:${String(remainingSeconds % 60).padStart(2, "0")}`;

  const handleSubmit = async (event: FormEvent) => {
    event.preventDefault();
    if (actionPending.current || loading || resending || remainingSeconds === 0 || expiresAt && Date.parse(expiresAt) <= Date.now()) return;
    setError(""); setMessage("");
    if (!email || code.length < 6) {
      setError("Enter the 6-digit verification code.");
      return;
    }
    actionPending.current = true; setLoading(true);
    try {
      await verifyOtpApi({ email, purpose, code });
      clearAuthCodeState('verify-email'); setCode('');
      setMessage("Email verified successfully.");
      // Discard the unverified profile and any previously denied workspace reads.
      queryClient.clear();
      const next = safeAuthReturnPath(params.get("next"));
      if (!getAccessToken()) {
        navigate(`/login?next=${encodeURIComponent(next)}`, { replace: true });
      } else if (next.startsWith("/o/") || next.startsWith("/admin/")) {
        window.location.replace(next);
      } else {
        navigate(next, { replace: true });
      }
    } catch (err) {
      setError(extractError(err));
    } finally {
      actionPending.current = false; setLoading(false);
    }
  };

  const resend = async () => {
    if (!email || actionPending.current || loading || resending || Date.now() < resendAt) return;
    actionPending.current = true;
    setResending(true);
    setError("");
    setMessage("");
    try {
      const result = await sendOtpApi({ email, purpose });
      setMessage("A new code was sent.");
      setCodeSent(true);
      setCode("");
      setResendAt(Date.parse(result.resend_available_at || '') || Date.now() + 60_000);
      setExpiresAt(result.expires_at || new Date(Date.now() + 600_000).toISOString());
    } catch (err) {
      const wait = authCodeRetrySeconds(err);
      if (wait) setResendAt(Date.now() + wait * 1000);
      setError(extractError(err));
    } finally { actionPending.current = false; setResending(false); }
  };

  if (!email) return <AuthScreen service="docs" title="Verify your email">
    <form onSubmit={event => { event.preventDefault(); setEmail(emailInput.trim().toLowerCase()); }}>
      <label>Email address<input type="email" autoComplete="email" placeholder="you@example.com" maxLength={254} value={emailInput} onChange={event => setEmailInput(event.target.value)} required /></label>
      <button type="submit">Continue</button>
    </form>
    <div className="cs-auth-account-prompt"><Link to={loginTo}>Back to sign in</Link></div>
  </AuthScreen>;

  return (
    <AuthScreen service="docs" title="Verify your email" description={<>{codeSent ? "Enter the 6-digit code sent to" : resending ? "Sending a code to" : "Request a verification code for"} <strong>{email}</strong>.</>}>
        <form className="cs-auth-code-form" onSubmit={handleSubmit} aria-busy={loading || resending}>
          <label>Verification code<AuthCodeInput inputRef={codeInput} value={code} onChange={event => setCode(event.target.value)} required autoFocus disabled={loading || resending || remainingSeconds === 0} aria-invalid={Boolean(error)} aria-describedby={error ? errorId : undefined} /></label>
          {codeSent && <p className="cs-auth-note" role={remainingSeconds === 0 ? 'status' : undefined}>{remainingSeconds === 0 ? "This code has expired. Request a new code to continue." : expiryLabel ? `Code expires in ${expiryLabel}. Check your inbox and spam folder.` : "Check your inbox and spam folder for the code."}</p>}
          {message ? <p role="status">{message}</p> : null}
          {error ? <p id={errorId} className="auth-pro__error" role="alert">{error}</p> : null}
          <button type="submit" disabled={loading || resending || remainingSeconds === 0 || code.length < 6}>{loading ? "Verifying…" : "Verify email"}</button>
          <AuthCodeActions>
          <button type="button" onClick={resend} disabled={!email || resending || loading || cooldown > 0}>{resending ? "Sending code…" : cooldown > 0 ? `Resend in ${cooldown}s` : codeSent ? "Resend code" : "Send verification code"}</button>
          <button type="button" disabled={loading || resending} onClick={() => {
            const nextParams = new URLSearchParams(params);
            nextParams.delete("email"); nextParams.delete("sent"); nextParams.delete("expires_at");
            setParams(nextParams, { replace: true });
            setEmailInput(email); setEmail(""); setCodeSent(false); setError(""); setMessage("");
            setCode(""); setExpiresAt(""); setResendAt(0); clearAuthCodeState('verify-email');
          }}>Change email</button>
          </AuthCodeActions>
        </form>
    </AuthScreen>
  );
}
