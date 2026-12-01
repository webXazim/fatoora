import { EmailCodeLogin } from "../components/auth/EmailCodeLogin";
import { writeAuthCodeState } from "../lib/authCodeState";
import { safeAuthReturnPath } from "../lib/authReturnPath";
import { AuthCodeInput, AuthScreen, AuthPasswordInput, AuthPasswordForm, AuthAccountPrompt } from "../components/auth/AuthScreen";
import { accountLinkMessage, rememberSuccessfulSignIn, type SignInMethod } from '../lib/signInHistory';
import { type FormEvent, useEffect, useMemo, useState } from "react";
import { useNavigate, useSearchParams } from "react-router-dom";
import axios from "axios";
import { AlertCircle, CheckCircle2 } from "lucide-react";

import { completeMessengerFederationApi, getMessengerFederationStatusApi, loginApi, passwordlessConfirmApi, passwordlessStartApi, signupApi, startMessengerFederationApi, twoFactorLoginConfirmApi, type AuthTokenResponse } from "../features/auth/api";
import { saveTokens } from "../features/auth/store";
import { ServiceAccountPicker } from "../components/auth/ServiceAccountPicker";
import type { ServiceKey } from "../components/navigation/serviceBrands";
import { rememberAccount } from "../lib/rememberedAccounts";
import { CROSS_SERVICE_LOGIN_ENABLED } from "../lib/crossServiceLogin";
import { clearRetiredServiceLink, pendingServiceLink } from "../features/auth/pendingServiceLink";
import "../styles/public/auth.css";

interface AuthRedirectPageProps {
  mode?: "login" | "signup";
}

function extractError(error: unknown): string {
  if (!axios.isAxiosError(error)) return "Something went wrong. Please try again.";

  const status = error.response?.status;
  const data = error.response?.data as unknown;

  if (typeof data === "string") {
    if (status === 502) return "Sign-in is temporarily unavailable. Please try again shortly.";
    if (status === 500) return "We couldn’t complete sign-in. Please try again.";
    return "We couldn’t complete that request. Please try again.";
  }

  if (data && typeof data === "object") {
    const record = data as Record<string, unknown>;
    const detail = record.detail;
    if (typeof detail === "string") return detail;
    for (const value of Object.values(record)) {
      if (Array.isArray(value) && typeof value[0] === "string") return value[0];
      if (typeof value === "string") return value;
      if (value && typeof value === "object") {
        const nestedValues = Object.values(value as Record<string, unknown>);
        const nestedMessage = nestedValues.find((nestedValue): nestedValue is string => typeof nestedValue === "string");
        if (nestedMessage) return nestedMessage;
      }
    }
  }

  if (status === 502) return "Sign-in is temporarily unavailable. Please try again shortly.";
  if (status === 401) return "The email or password is incorrect.";
  if (status === 429) return "Too many attempts. Please wait a moment and try again.";
  return "Please check the form and try again.";
}

const AuthRedirectPage = ({ mode = "login" }: AuthRedirectPageProps) => {
  const navigate = useNavigate();
  const [searchParams] = useSearchParams();
  const [email, setEmail] = useState("");
  const [fullName, setFullName] = useState("");
  const [businessName, setBusinessName] = useState("");
  const [password, setPassword] = useState("");
  const [confirmPassword, setConfirmPassword] = useState("");


  const [error, setError] = useState("");
  const [message, setMessage] = useState("");
  const [isSubmitting, setIsSubmitting] = useState(false);
  const [messengerFederationEnabled, setMessengerFederationEnabled] = useState(false);
  const [loginStep, setLoginStep] = useState<"password" | "twoFactor" | "passwordless">("password");
  const [nativeMethod, setNativeMethod] = useState<SignInMethod>('password');
  const [otpDigits, setOtpDigits] = useState<string[]>(["", "", "", "", "", ""]);
  const otpCode = useMemo(() => otpDigits.join(""), [otpDigits]);
  const isSignup = mode === "signup";
  const linkingConnectAccount = CROSS_SERVICE_LOGIN_ENABLED && searchParams.get("link") === "messenger";

  useEffect(() => {
    clearRetiredServiceLink();
    if (!CROSS_SERVICE_LOGIN_ENABLED) return;
    let active = true;
    void getMessengerFederationStatusApi()
      .then(({ enabled }) => { if (active) setMessengerFederationEnabled(Boolean(enabled)); })
      .catch(() => { if (active) setMessengerFederationEnabled(false); });
    return () => { active = false; };
  }, []);

  const completeTokenLogin = async (response: AuthTokenResponse) => {
    if (!response.access || !response.refresh) {
      setError(response.detail || "Unable to complete sign-in.");
      return;
    }
    saveTokens(response.access, response.refresh);
    await rememberSuccessfulSignIn('docs', response.user?.email || email, nativeMethod);
    const pendingTicket = pendingServiceLink();
    if (pendingTicket) {
      const linked = await completeMessengerFederationApi(pendingTicket);
      if (!linked.access || !linked.refresh) throw new Error("Unable to create the linked CS Fatoora session.");
      saveTokens(linked.access, linked.refresh);
      if (linked.provider_account) rememberAccount(linked.provider_account);
      window.sessionStorage.removeItem("notes:pending-messenger-link");
    }
    const requestedNext = searchParams.get("next") || "/";
    const safeNext = safeAuthReturnPath(requestedNext);
    if (safeNext.startsWith("/o/") || safeNext.startsWith("/admin/")) {
      window.location.replace(safeNext);
      return;
    }
    navigate(safeNext, { replace: true });
  };

  const continueWithMessenger = async (provider: ServiceKey) => {
    setError("");
    setIsSubmitting(true);
    try {
      const requestedNext = searchParams.get("next") || "/";
      const safeNext = safeAuthReturnPath(requestedNext);
      const response = await startMessengerFederationApi(safeNext, provider);
      if (window.location.hostname === "docs.crescentsphere.com" && new URL(response.authorization_url).origin !== "https://connect.crescentsphere.com") {
        throw new Error("Invalid CS Connect sign-in origin");
      }
      window.location.assign(response.authorization_url);
    } catch {
      setError("CS Connect is unavailable right now. Please try again shortly.");
      setIsSubmitting(false);
    }
  };

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setError("");
    setMessage("");
    if (isSignup && password !== confirmPassword) {
      setError("Passwords do not match.");
      return;
    }
    setIsSubmitting(true);

    try {
      const response = isSignup
        ? await signupApi({ email, password, full_name: fullName, business_name: businessName })
        : await loginApi({ email, password });
      if (!isSignup && response.requires_email_verification) {
        writeAuthCodeState('verify-email', { email: response.email || email, expiresAt: Date.parse(response.otp_expires_at || '') || Date.now() + 600_000, resendAt: Date.now() + 60_000 });
        setMessage(response.detail || "Verify your email to continue.");
        navigate(`/verify-email?email=${encodeURIComponent(response.email || email)}&sent=1&next=${encodeURIComponent(safeAuthReturnPath(searchParams.get("next")))}${response.otp_expires_at ? `&expires_at=${encodeURIComponent(response.otp_expires_at)}` : ""}`, { replace: true });
        return;
      }
      if (!isSignup && response.requires_2fa) {
        setLoginStep("twoFactor");
        setMessage(response.detail || "Enter the two-factor code sent to your email.");
        setOtpDigits(["", "", "", "", "", ""]);
        return;
      }
      if (!response.access || !response.refresh) {
        setError(response.detail || "Unable to complete this request.");
        return;
      }
      if (isSignup) {
        saveTokens(response.access, response.refresh);
        writeAuthCodeState('verify-email', { email, expiresAt: Date.parse(response.otp_expires_at || '') || Date.now() + 600_000, resendAt: Date.now() + 60_000 });
        navigate(`/verify-email?email=${encodeURIComponent(email)}&sent=1&next=${encodeURIComponent(safeAuthReturnPath(searchParams.get("next")))}${response.otp_expires_at ? `&expires_at=${encodeURIComponent(response.otp_expires_at)}` : ""}`, { replace: true });
      } else {
        await completeTokenLogin(response);
      }
    } catch (submitError) {
      setError(extractError(submitError));
    } finally {
      setIsSubmitting(false);
    }
  }

  function startPasswordlessLogin() {
    setNativeMethod('email_code');
    setError(""); setMessage(""); setLoginStep("passwordless");
  }

  async function completeOtpLogin(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setError("");
    setMessage("");
    if (!email || otpCode.length < 6) {
      setError("Enter the 6-digit verification code.");
      return;
    }
    setIsSubmitting(true);
    try {
      const response = await twoFactorLoginConfirmApi({ email, code: otpCode });
      await completeTokenLogin(response);
    } catch (err) {
      setError(extractError(err));
    } finally {
      setIsSubmitting(false);
    }
  }

  if (isSignup) {
    return (
      <AuthScreen service="docs" title="Create your account">
          <form onSubmit={handleSubmit}>
            <label><span>Full name</span><input value={fullName} onChange={(event) => setFullName(event.target.value)} placeholder="Enter your full name" autoComplete="name" /></label>
            <label><span>Email address</span><input value={email} onChange={(event) => setEmail(event.target.value)} type="email" placeholder="you@example.com" autoComplete="email" required /></label>
            <label><span>Password</span><AuthPasswordInput aria-label="Password" value={password} onChange={(event) => setPassword(event.target.value)}  placeholder="Create a strong password" autoComplete="new-password" required minLength={12} /><small>Use 12 or more characters. A passphrase works well.</small></label>
            <label><span>Confirm password</span><AuthPasswordInput aria-label="Confirm password" value={confirmPassword} onChange={(event) => setConfirmPassword(event.target.value)}  placeholder="Confirm your password" autoComplete="new-password" required minLength={12} /></label>
            <label><span>Business / workspace name</span><input value={businessName} onChange={(event) => setBusinessName(event.target.value)} placeholder="Business or workspace name" autoComplete="organization" /></label>
            <label className="auth-pro__terms"><input type="checkbox" required /> <span>I agree to the <a href="https://crescentsphere.com/terms">Terms of Service</a> and <a href="https://crescentsphere.com/privacy">Privacy Policy</a>.</span></label>
            {error ? <p className="auth-pro__error" role="alert"><AlertCircle size={17} /> {error}</p> : null}
            <button type="submit" disabled={isSubmitting}>{isSubmitting ? "Creating account..." : "Create account"}</button>
          </form>
          <AuthAccountPrompt signup to="/login" />
      </AuthScreen>
    );
  }

  return (
    <AuthScreen service="docs" title={loginStep === "twoFactor" ? "Verify your sign-in" : loginStep === "passwordless" ? "Sign in with a code" : "Sign in"}
      description={loginStep === "twoFactor" ? "Enter your two-factor code." : loginStep === "password" && linkingConnectAccount ? accountLinkMessage('docs') : undefined}>
        {loginStep === "password" ? (
          <>
            <AuthPasswordForm service="docs" onSubmit={handleSubmit} busy={isSubmitting} onCode={startPasswordlessLogin} forgotTo="/password-reset"
              email={{ value: email, onChange: event => setEmail(event.target.value) }} password={{ value: password, onChange: event => setPassword(event.target.value) }} error={error} />
            {message && <p role="status">{message}</p>}
            {CROSS_SERVICE_LOGIN_ENABLED && messengerFederationEnabled && !searchParams.get("next")?.startsWith("/o/") && <ServiceAccountPicker current="docs" available={["connect","mail","mailer","notes","keylang"]} busy={isSubmitting} onChoose={service => void continueWithMessenger(service)} />}
            <AuthAccountPrompt to="/signup" />
          </>
        ) : loginStep === "passwordless" ? <EmailCodeLogin initialEmail={email} onCancel={() => { setNativeMethod('password'); setLoginStep("password"); }}
          requestCode={async address => { try { const result = await passwordlessStartApi({ email: address }); setEmail(address); return result; } catch (error) { const message = extractError(error); if (error instanceof Error) { error.message = message; throw error; } throw new Error(message); } }}
          confirmCode={async (address, code, challenge_id) => {
            try {
              const response = await passwordlessConfirmApi({ email: address, code, challenge_id });
              if (response.requires_2fa) { setEmail(address); setLoginStep("twoFactor"); setOtpDigits(["", "", "", "", "", ""]); setMessage(response.detail || "Enter your two-factor code."); return; }
              if (!response.access || !response.refresh) throw new Error(response.detail || "Unable to sign in.");
              await completeTokenLogin(response);
            } catch (error) { throw new Error(extractError(error)); }
          }} /> : (
          <form onSubmit={completeOtpLogin}>
            <label>Authentication code<AuthCodeInput value={otpCode} onChange={event => setOtpDigits(event.target.value.split(''))} required autoFocus disabled={isSubmitting} /></label>
            {message ? <p className="auth-pro__success" role="status"><CheckCircle2 size={17} /> {message}</p> : null}
            {error ? <p className="auth-pro__error" role="alert"><AlertCircle size={17} /> {error}</p> : null}
            <button type="submit" disabled={isSubmitting || otpCode.length !== 6}>{isSubmitting ? "Verifying…" : "Verify and continue"}</button>
            <button type="button" className="auth-pro__outline" onClick={() => { setNativeMethod('password'); setLoginStep("password"); setMessage(""); setError(""); }}>Back to password sign-in</button>
          </form>
        )}

        {loginStep === "twoFactor" ? <AuthAccountPrompt to="/signup" /> : null}
    </AuthScreen>
  );
};

export default AuthRedirectPage;
