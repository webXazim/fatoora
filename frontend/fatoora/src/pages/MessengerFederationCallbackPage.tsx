import { useEffect, useRef, useState } from "react";
import { useNavigate, useSearchParams } from "react-router-dom";
import axios from "axios";

import { completeMessengerFederationApi } from "../features/auth/api";
import { saveTokens } from "../features/auth/store";
import { AuthScreen } from "../components/auth/AuthScreen";
import { rememberAccount } from "../lib/rememberedAccounts";
import "../styles/public/auth.css";
import { rememberServiceSignIn } from '../lib/signInHistory';
import { CROSS_SERVICE_LOGIN_ENABLED } from "../lib/crossServiceLogin";
import { clearRetiredServiceLink } from "../features/auth/pendingServiceLink";

export default function MessengerFederationCallbackPage() {
  const [params] = useSearchParams();
  const navigate = useNavigate();
  const [error, setError] = useState("");
  const started = useRef(false);

  useEffect(() => {
    if (started.current) return;
    started.current = true;
    if (!CROSS_SERVICE_LOGIN_ENABLED) {
      clearRetiredServiceLink();
      window.history.replaceState({}, "", window.location.pathname);
      return;
    }
    const ticket = params.get("ticket") || "";
    const requestedNext = params.get("next") || "/";
    const next = requestedNext.startsWith("/") && !requestedNext.startsWith("//") && !requestedNext.includes("\\") ? requestedNext : "/";
    if (!ticket) {
      setError(params.has("error") ? "Sign-in was cancelled. You can start again from the service you want to use." : "This CS Connect sign-in link is incomplete or expired.");
      return;
    }
    window.history.replaceState({}, "", window.location.pathname);
    void completeMessengerFederationApi(ticket)
      .then(async (result) => {
        if (!result.access || !result.refresh) throw new Error("Missing local CS Fatoora session.");
        saveTokens(result.access, result.refresh);
        if (result.provider_account) rememberAccount(result.provider_account);
        await rememberServiceSignIn('docs', result.user?.email || result.provider_account?.email || '');
        const pendingTicket = window.sessionStorage.getItem("notes:pending-messenger-link");
        if (pendingTicket && pendingTicket !== ticket) {
          const linked = await completeMessengerFederationApi(pendingTicket);
          if (!linked.access || !linked.refresh) throw new Error("Missing linked CS Fatoora session.");
          saveTokens(linked.access, linked.refresh);
          if (linked.provider_account) rememberAccount(linked.provider_account);
        }
        window.sessionStorage.removeItem("notes:pending-messenger-link");
        if (next.startsWith("/o/")) {
          window.location.replace(next);
          return;
        }
        navigate(next, { replace: true });
      })
      .catch((reason) => {
        if (axios.isAxiosError(reason) && reason.response?.status === 409 && reason.response.data?.code === "local_account_link_required") {
          window.sessionStorage.setItem("notes:pending-messenger-link", ticket);
          navigate(`/login?link=messenger&next=${encodeURIComponent(next)}`, { replace: true });
          return;
        }
        setError("CS Connect sign-in could not be completed. Please start again.");
      });
  }, [navigate, params]);

  const unavailable = !CROSS_SERVICE_LOGIN_ENABLED || Boolean(error);
  return <AuthScreen service="docs" title={unavailable ? "Sign-in unavailable" : "Connecting your account"} description={!CROSS_SERVICE_LOGIN_ENABLED ? "Use your CS Fatoora password or a one-time email code to sign in." : error || "Finishing sign-in…"}>
    {unavailable ? <button className="auth-submit" type="button" onClick={() => navigate("/login", { replace: true })}>Return to sign in</button> : <p role="status">Please keep this page open.</p>}
  </AuthScreen>;
}
