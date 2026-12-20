import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, type Schemas, unwrap } from "../client";
import { keys } from "../keys";

/** Regular payments and income you entered, with next due dates and totals. The same for every profile. */
export function useRecurring() {
  return useQuery({
    queryKey: keys.recurring,
    queryFn: () => unwrap(api.GET("/api/recurring")),
  });
}

/** Adds an entry, or changes the one with `id`. */
export function useSaveRecurring() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: ({ id, body }: { id?: number; body: Schemas["RecurringIn"] }) =>
      unwrap(
        id === undefined
          ? api.POST("/api/recurring", { body })
          : api.PUT("/api/recurring/{item_id}", { params: { path: { item_id: id } }, body }),
      ),
    onSuccess: () => client.invalidateQueries({ queryKey: keys.recurring }),
  });
}

export function useDeleteRecurring() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (id: number) =>
      unwrap(api.DELETE("/api/recurring/{item_id}", { params: { path: { item_id: id } } })),
    onSuccess: () => client.invalidateQueries({ queryKey: keys.recurring }),
  });
}

/** Marks the next unpaid due date paid, or with `undo` takes the last "done" back. */
export function useMarkDone() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: ({ id, undo = false }: { id: number; undo?: boolean }) => {
      const params = { params: { path: { item_id: id } } };
      return unwrap(
        undo
          ? api.DELETE("/api/recurring/{item_id}/done", params)
          : api.POST("/api/recurring/{item_id}/done", params),
      );
    },
    onSuccess: () => client.invalidateQueries({ queryKey: keys.recurring }),
  });
}
