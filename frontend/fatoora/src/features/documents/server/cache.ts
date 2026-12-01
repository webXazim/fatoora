import type { QueryClient } from "@tanstack/react-query";

/** Refresh the register, overview and other authoritative reads for this business. */
export function invalidateDocumentReadModels(queryClient: QueryClient, businessId: string) {
  return queryClient.invalidateQueries({
    predicate: ({ queryKey }) => queryKey[0] === "backend"
      && queryKey[1] === businessId && queryKey[2] === "documents",
  });
}
