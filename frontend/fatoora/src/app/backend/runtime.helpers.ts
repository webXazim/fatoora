import { createContext, useContext } from "react";
import { executeBackendCommandApi, executeBackendQueryApi } from "./http";
import type { BackendCommand, BackendQuery, BackendRuntimeMode, MutationResponse } from "./types";
import type { PrototypeBackendHandlers, BackendRuntime } from "./runtime";

export function missingPrototypeHandler(kind: "query" | "command", name: string): never {
  throw new Error(
    `Prototype ${kind} handler is not registered for ${name}. Keep fixture behavior behind a domain adapter instead of falling through to production HTTP.`,
  );
}

export function createBackendRuntime(input: {
  mode: BackendRuntimeMode;
  businessId: string | null;
  prototypeHandlers?: PrototypeBackendHandlers;
}): BackendRuntime {
  return {
    mode: input.mode,
    businessId: input.businessId,
    async query<TResult>(query: BackendQuery, signal?: AbortSignal): Promise<TResult> {
      if (input.mode === "server") return executeBackendQueryApi<TResult>(query, signal);
      const handler = input.prototypeHandlers?.query;
      if (!handler) return missingPrototypeHandler("query", `${query.domain}:${query.name}`);
      return await handler(query, signal) as TResult;
    },
    async command<TPayload, TResult>(command: BackendCommand<string, string, TPayload>): Promise<MutationResponse<TResult>> {
      if (input.mode === "server") return executeBackendCommandApi<TPayload, TResult>(command);
      const handler = input.prototypeHandlers?.command;
      if (!handler) return missingPrototypeHandler("command", `${command.domain}:${command.name}`);
      return await handler(command) as MutationResponse<TResult>;
    },
  };
}

export const BackendRuntimeReactContext = createContext<BackendRuntime | null>(null);

export function useBackendRuntime(): BackendRuntime {
  const runtime = useContext(BackendRuntimeReactContext);
  if (!runtime) throw new Error("useBackendRuntime must be used inside BackendRuntimeProvider.");
  return runtime;
}
