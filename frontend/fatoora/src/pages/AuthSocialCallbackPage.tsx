import { useEffect, useRef, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { socialSessionTokenApi } from "../features/auth/api";
import { saveTokens } from "../features/auth/store";
import { AuthScreen } from "../components/auth/AuthScreen";
import "../styles/public/auth.css";

export default function AuthSocialCallbackPage() {
  const navigate = useNavigate();
  const [error, setError] = useState("");

  const started = useRef(false);
  useEffect(() => {
    if (started.current) return;
    started.current = true;
    async function finishSocialLogin() {
      try {
        const response = await socialSessionTokenApi();
        if (!response.access || !response.refresh) {
          throw new Error(response.detail || "Unable to complete social sign-in.");
        }
        saveTokens(response.access, response.refresh);
        navigate("/", { replace: true });
      } catch (err) {
        setError(err instanceof Error ? err.message : "Unable to complete social sign-in.");
      }
    }
    finishSocialLogin();
  }, [navigate]);

  return <AuthScreen service="docs" title={error ? "Sign-in unavailable" : "Connecting your account"} description={error || "Finishing sign-in…"}>
    {error ? <Link className="auth-submit" to="/login">Return to sign in</Link> : <p role="status">Please keep this page open.</p>}
  </AuthScreen>;
}
