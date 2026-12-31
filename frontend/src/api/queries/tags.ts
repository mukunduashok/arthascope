import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useOwnerId } from "@/lib/profile";
import { api, unwrap } from "../client";
import { invalidate, keys } from "../keys";

/** A tag's name shows on its transactions, and its transactions are what the tag filter and search find. */
export const tagDependents = [keys.tags, keys.transactions, keys.transactionSummaries];

/** Tags by name with their transaction counts: the selected profile's, or everyone's (the Data page). */
export function useTags({ everyone = false } = {}) {
  const profile = useOwnerId();
  const owner = everyone ? undefined : profile;
  return useQuery({
    queryKey: keys.tagsOf(owner),
    queryFn: () => unwrap(api.GET("/api/tags", { params: { query: { owner_id: owner } } })),
  });
}

export function useCreateTag() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (name: string) => unwrap(api.POST("/api/tags", { body: { name } })),
    onSuccess: () => invalidate(client, [keys.tags]),
  });
}

export function useRenameTag() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: ({ id, name }: { id: number; name: string }) =>
      unwrap(api.PATCH("/api/tags/{tag_id}", { params: { path: { tag_id: id } }, body: { name } })),
    onSuccess: () => invalidate(client, tagDependents),
  });
}

export function useDeleteTag() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (id: number) =>
      unwrap(api.DELETE("/api/tags/{tag_id}", { params: { path: { tag_id: id } } })),
    onSuccess: () => invalidate(client, tagDependents),
  });
}
