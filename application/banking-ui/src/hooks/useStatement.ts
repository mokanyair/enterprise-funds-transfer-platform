import { useQuery } from "@tanstack/react-query";
import { accountsApi } from "../api/accounts";

/** Disabled until an account and a valid range are chosen. Statements of the past do not change, so no refetching. */
export function useStatement(request: { accountId: string; from: string; to: string } | null) {
  return useQuery({
    queryKey: ["account", request?.accountId, "statement", request?.from, request?.to],
    queryFn: () => accountsApi.statement(request!.accountId, request!.from, request!.to),
    enabled: request !== null,
    refetchOnWindowFocus: false,
  });
}
