import { QueryClient } from "@tanstack/react-query";
import { AxiosError } from "axios";
import { BackendRequestError } from "./backend/errors";

function shouldRetryQuery(failureCount: number, error: unknown): boolean {
  if (failureCount >= 2) return false;

  if (error instanceof BackendRequestError) {
    return error.kind === "network" || error.kind === "server" || error.kind === "rate-limit" || error.kind === "unknown";
  }

  if (error instanceof AxiosError) {
    const status = error.response?.status;
    if (status && status >= 400 && status < 500) return false;
  }

  return true;
}

export const queryClient = new QueryClient({
  defaultOptions: {
    queries: {
      retry: shouldRetryQuery,
      refetchOnWindowFocus: false,
      refetchOnReconnect: true,
      networkMode: "online",
      retryDelay: (attemptIndex) => Math.min(750 * 2 ** attemptIndex, 4000),
      staleTime: 1000 * 60 * 5,
      gcTime: 1000 * 60 * 30,
    },
    mutations: {
      retry: 0,
      networkMode: "online",
    },
  },
});
