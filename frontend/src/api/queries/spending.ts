import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { useOwnerId } from "@/lib/profile";
import { api, unwrap } from "../client";
import { keys } from "../keys";

export function useSpendingSummary(month: string) {
  const owner = useOwnerId();
  return useQuery({
    queryKey: keys.summary(month, owner),
    queryFn: () =>
      unwrap(api.GET("/api/spending/summary", { params: { query: { month, owner_id: owner } } })),
    placeholderData: keepPreviousData,
  });
}

export function useSpendingTrend(months = 12) {
  const owner = useOwnerId();
  return useQuery({
    queryKey: keys.trend(months, owner),
    queryFn: () => unwrap(api.GET("/api/spending/trend", { params: { query: { months, owner_id: owner } } })),
  });
}

/** Last completed month against the average of the three before it. */
export function useSpendingInsight() {
  const owner = useOwnerId();
  return useQuery({
    queryKey: keys.insight(owner),
    queryFn: () => unwrap(api.GET("/api/spending/insight", { params: { query: { owner_id: owner } } })),
  });
}
