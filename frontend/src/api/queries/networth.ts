import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { useOwnerId } from "@/lib/profile";
import { api, unwrap } from "../client";
import { keys } from "../keys";

export function useNetWorth() {
  const owner = useOwnerId();
  return useQuery({
    queryKey: keys.networthOf(owner),
    queryFn: () => unwrap(api.GET("/api/networth", { params: { query: { owner_id: owner } } })),
  });
}

export function useNetWorthHistory(since?: string) {
  const owner = useOwnerId();
  return useQuery({
    queryKey: keys.history(since, owner),
    queryFn: () =>
      unwrap(api.GET("/api/networth/history", { params: { query: { since, owner_id: owner } } })),
    placeholderData: keepPreviousData,
  });
}
