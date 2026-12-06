import { useQuery } from "@tanstack/react-query";
import { useOwnerId } from "@/lib/profile";
import { api, unwrap } from "../client";
import { keys } from "../keys";

/** The selected profile's credit cards with their current billing cycle. */
export function useCards() {
  const owner = useOwnerId();
  return useQuery({
    queryKey: [...keys.cards, "list", owner ?? "all"],
    queryFn: () => unwrap(api.GET("/api/cards", { params: { query: { owner_id: owner } } })),
  });
}

export function useCardCycles(accountId: number, count: number, enabled: boolean) {
  return useQuery({
    queryKey: [...keys.cards, "cycles", accountId, count],
    queryFn: () =>
      unwrap(
        api.GET("/api/cards/{account_id}/cycles", {
          params: { path: { account_id: accountId }, query: { count } },
        }),
      ),
    enabled,
  });
}
