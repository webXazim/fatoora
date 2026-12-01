import { lazy, Suspense, type ReactNode } from "react";
import { Navigate, createBrowserRouter, type RouteObject } from "react-router-dom";

import { Protected } from "./routeGuards";
import { RouteErrorBoundary } from "../shared/components/ErrorBoundary";
import LoadingFallback from "../shared/components/LoadingFallback";

const AuthRedirectPage = lazy(() => import("../pages/AuthRedirectPage"));
const AuthSocialCallbackPage = lazy(() => import("../pages/AuthSocialCallbackPage"));
const MessengerFederationCallbackPage = lazy(() => import("../pages/MessengerFederationCallbackPage"));
const EmailVerificationPage = lazy(() => import("../pages/EmailVerificationPage"));
const PasswordResetPage = lazy(() => import("../pages/PasswordResetPage"));
const DocumentVerificationPage = lazy(() => import("../pages/DocumentVerificationPage"));
const FatooraWorkspace = lazy(() => import("./FatooraWorkspace"));
const AccountSecurityPage = lazy(() => import("../features/auth/pages/AccountSecurityPage"));

function lazyPage(children: ReactNode) {
  return (
    <RouteErrorBoundary>
      <Suspense fallback={<LoadingFallback />}>{children}</Suspense>
    </RouteErrorBoundary>
  );
}

function workspaceChildren(): RouteObject[] {
  return [
    { index: true },
    { path: "phase-1/*" },
    { path: "documents/*" },
    { path: "zatca/*" },
    { path: "businesses/*" },
    { path: "billing/*" },

  ];
}

const routes: RouteObject[] = [
  // Auth page keys keep validation and pending form results with their own page.
  { path: "/account/security", element: <Protected>{lazyPage(<AccountSecurityPage />)}</Protected> },
  {
    path: "/login",
    element: lazyPage(<AuthRedirectPage key="login" mode="login" />),
  },
  {
    path: "/signup",
    element: lazyPage(<AuthRedirectPage key="signup" mode="signup" />),
  },
  {
    path: "/verify-email",
    element: lazyPage(<EmailVerificationPage />),
  },
  {
    path: "/password-reset",
    element: lazyPage(<PasswordResetPage />),
  },
  {
    path: "/auth/social/callback",
    element: lazyPage(<AuthSocialCallbackPage />),
  },
  {
    path: "/auth/messenger/callback",
    element: lazyPage(<MessengerFederationCallbackPage />),
  },
  {
    path: "/verify/:code",
    element: lazyPage(<DocumentVerificationPage />),
  },
  {
    path: "/",
    element: (
      <Protected>
        {lazyPage(<FatooraWorkspace />)}
      </Protected>
    ),
    children: workspaceChildren(),
  },
  {
    path: "*",
    element: <Navigate to="/phase-1" replace />,
  },
];

export const router = createBrowserRouter(routes);
