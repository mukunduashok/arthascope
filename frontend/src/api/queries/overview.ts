import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useOwnerId } from "@/lib/profile";
import { api, unwrap } from "../client";
import { keys } from "../keys";

export function useOverview() {
  const owner = useOwnerId();
  return useQuery({
    queryKey: keys.overviewOf(owner),
    queryFn: () => unwrap(api.GET("/api/overview", { params: { query: { owner_id: owner } } })),
  });
}

/** The accounts the user picked for the overview; null while it shows every everyday account. */
export const useOverviewSelection = (enabled: boolean) =>
  useQuery({
    queryKey: [...keys.overview, "selection"],
    queryFn: () => unwrap(api.GET("/api/overview/accounts")),
    enabled,
  });

/** Null forgets the choice. It changes the overview's accounts and totals, whichever profile is shown. */
export function useSetOverviewAccounts() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (accountIds: number[] | null) =>
      unwrap(api.PUT("/api/overview/accounts", { body: { account_ids: accountIds } })),
    onSuccess: () => client.invalidateQueries({ queryKey: keys.overview }),
  });
}
