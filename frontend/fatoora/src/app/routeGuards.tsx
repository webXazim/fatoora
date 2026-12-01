import { Navigate, Outlet, useLocation } from "react-router-dom";
import type { ReactNode } from "react";
import { useEffect, useMemo, useState } from "react";
import { getAccessToken } from "../features/auth/store";
import {
  BUSINESS_CHANGE_EVENT,
  getCurrentBusinessId,
  setCurrentBusinessId,
} from "../api/client";
import { useBusinessAccounts } from "../features/documents/hooks";
import { useProfile } from "../features/auth/hooks";
import LoadingFallback from "../shared/components/LoadingFallback";

interface Props {
  children?: ReactNode;
}

export function Protected({ children }: Props) {
  const token = getAccessToken();
  const location = useLocation();
  const profile = useProfile(Boolean(token));

  if (!token) {
    return <Navigate to={`/login?next=${encodeURIComponent(location.pathname + location.search + location.hash)}`} replace />;
  }

  if (profile.isPending) return <LoadingFallback />;
  if (profile.isError || !profile.data) return <div className="ops-state-page"><div className="ops-state-card ops-state-card--error" role="alert"><strong>Unable to open your account</strong><span>Please try again to load your account and workspace.</span><button type="button" onClick={() => { void profile.refetch(); }}>Try again</button></div></div>;
  if (profile.data.is_email_verified === false) {
    const next = location.pathname + location.search + location.hash;
    return <Navigate to={`/verify-email?email=${encodeURIComponent(profile.data.email)}&next=${encodeURIComponent(next)}`} replace />;
  }

  if (children) {
    return <>{children}</>;
  }

  return <Outlet />;
}

export function WorkspaceRequired({ children }: Props) {
  const location = useLocation();
  const businessesQuery = useBusinessAccounts();
  const [currentBusinessId, setCurrentBusinessIdState] = useState(
    () => getCurrentBusinessId(),
  );

  useEffect(() => {
    const onBusinessChange = (event: Event) => {
      const detail = (event as CustomEvent<{ businessId?: string | null }>).detail;
      setCurrentBusinessIdState(detail?.businessId ?? getCurrentBusinessId());
    };

    window.addEventListener(BUSINESS_CHANGE_EVENT, onBusinessChange);
    window.addEventListener("storage", onBusinessChange);
    return () => {
      window.removeEventListener(BUSINESS_CHANGE_EVENT, onBusinessChange);
      window.removeEventListener("storage", onBusinessChange);
    };
  }, []);

  const activeBusinesses = useMemo(
    () => (businessesQuery.data ?? []).filter(
      (business) => business.is_active !== false,
    ),
    [businessesQuery.data],
  );

  useEffect(() => {
    if (!businessesQuery.isSuccess) return;

    const selectedBusiness = activeBusinesses.find(
      (business) => business.id === currentBusinessId,
    );

    if (!selectedBusiness && activeBusinesses.length === 1) {
      const onlyBusiness = activeBusinesses[0];
      setCurrentBusinessId(onlyBusiness.id);
      setCurrentBusinessIdState(onlyBusiness.id);
    } else if (currentBusinessId && !selectedBusiness) {
      setCurrentBusinessId(null);
      setCurrentBusinessIdState(null);
    }
  }, [activeBusinesses, businessesQuery.isSuccess, currentBusinessId]);

  if (businessesQuery.isLoading) {
    return (
      <div className="ops-state-page">
        <div className="ops-state-card">
          <span className="ops-state-mark">CS</span>
          <strong>Loading workspace</strong>
          <span>Preparing your Fatoora workspace.</span>
        </div>
      </div>
    );
  }

  if (businessesQuery.isError) {
    return (
      <div className="ops-state-page">
        <div className="ops-state-card ops-state-card--error">
          <span className="ops-state-mark">!</span>
          <strong>Workspace unavailable</strong>
          <span>Refresh the page or sign in again.</span>
        </div>
      </div>
    );
  }

  if (activeBusinesses.length === 0) {
    return <Navigate to="/businesses" replace state={{ from: location }} />;
  }

  const selectedBusiness = activeBusinesses.find(
    (business) => business.id === currentBusinessId,
  );

  if (!selectedBusiness && activeBusinesses.length === 1) {
    return (
      <div className="ops-state-page">
        <div className="ops-state-card">
          <span className="ops-state-mark">CS</span>
          <strong>Opening workspace</strong>
          <span>Applying your active business context.</span>
        </div>
      </div>
    );
  }

  if (!selectedBusiness) {
    return <Navigate to="/businesses" replace state={{ from: location }} />;
  }

  if (children) {
    return <>{children}</>;
  }

  return <Outlet />;
}
