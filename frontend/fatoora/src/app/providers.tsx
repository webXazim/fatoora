import { QueryClientProvider } from "@tanstack/react-query";
import type { ReactNode } from "react";
import ErrorBoundary from "../shared/components/ErrorBoundary";
import { ToastProvider } from "../shared/components/Toast";
import NetworkStatusBanner from "../shared/components/NetworkStatusBanner";
import { queryClient } from "./queryClient";

interface Props {
  children: ReactNode;
}

export function AppProviders({ children }: Props) {
  return (
    <ErrorBoundary>
      <QueryClientProvider client={queryClient}>
        <ToastProvider>
          <NetworkStatusBanner />
          {children}
        </ToastProvider>
      </QueryClientProvider>
    </ErrorBoundary>
  );
}
