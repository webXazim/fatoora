import { createBackendRuntime, BackendRuntimeReactContext } from "./runtime.helpers";
import { useMemo, type PropsWithChildren } from "react";

import "./http";
import type {
  BackendCommand,
  BackendQuery,
  BackendRuntimeContext,
  BackendRuntimeMode,
  MutationResponse,
} from "./types";

export type PrototypeQueryHandler = (query: BackendQuery, signal?: AbortSignal) => Promise<unknown> | unknown;
export type PrototypeCommandHandler = <TPayload>(command: BackendCommand<string, string, TPayload>) => Promise<MutationResponse<unknown>> | MutationResponse<unknown>;

export type PrototypeBackendHandlers = {
  query?: PrototypeQueryHandler;
  command?: PrototypeCommandHandler;
};

export type BackendRuntime = BackendRuntimeContext & {
  query<TResult>(query: BackendQuery, signal?: AbortSignal): Promise<TResult>;
  command<TPayload, TResult>(command: BackendCommand<string, string, TPayload>): Promise<MutationResponse<TResult>>;
};







export function BackendRuntimeProvider({
  mode,
  businessId,
  prototypeHandlers,
  children,
}: PropsWithChildren<{
  mode: BackendRuntimeMode;
  businessId: string | null;
  prototypeHandlers?: PrototypeBackendHandlers;
}>) {
  const runtime = useMemo(
    () => createBackendRuntime({ mode, businessId, prototypeHandlers }),
    [mode, businessId, prototypeHandlers],
  );

  return <BackendRuntimeReactContext.Provider value={runtime}>{children}</BackendRuntimeReactContext.Provider>;
}
