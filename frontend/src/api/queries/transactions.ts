import {
  keepPreviousData,
  useInfiniteQuery,
  useMutation,
  useQuery,
  useQueryClient,
} from "@tanstack/react-query";
import { useOwnerId } from "@/lib/profile";
import { api, type Schemas, unwrap } from "../client";
import { invalidate, keys, type TransactionFilters } from "../keys";
import { applyCategory, restoreCategories } from "./categoryCache";
import { tagDependents } from "./tags";

const PAGE_SIZE = 50;

/** The selected profile's transactions; `limit` sets the page size (and so a "latest N" list). */
export function useTransactions(filters: TransactionFilters, { limit = PAGE_SIZE, enabled = true } = {}) {
  const owner = useOwnerId();
  const scoped = { ...filters, owner_id: owner };
  return useInfiniteQuery({
    queryKey: keys.transactionList({ ...scoped, limit }),
    initialPageParam: 0,
    enabled,
    queryFn: ({ pageParam }) =>
      unwrap(api.GET("/api/transactions", { params: { query: { ...scoped, limit, offset: pageParam } } })),
    getNextPageParam: (last, pages) => (last.length === limit ? pages.length * limit : undefined),
  });
}

/** Totals over everything the filters match, not just the pages loaded. */
export function useTransactionSummary(filters: TransactionFilters) {
  const owner = useOwnerId();
  const scoped = { ...filters, owner_id: owner };
  return useQuery({
    queryKey: keys.transactionSummary(scoped),
    queryFn: () => unwrap(api.GET("/api/transactions/summary", { params: { query: scoped } })),
    placeholderData: keepPreviousData,
  });
}

/** The file of everything the filters match (not only the pages loaded), for the selected profile. */
export function useExportTransactions() {
  const owner = useOwnerId();
  return useMutation({
    mutationFn: async ({ filters, format }: { filters: TransactionFilters; format: Schemas["Format"] }) => {
      const request = api.GET("/api/transactions/export", {
        params: { query: { ...filters, owner_id: owner, format } },
        parseAs: "blob",
      });
      const file = await unwrap(request);
      return { file, disposition: (await request).response.headers.get("Content-Disposition") };
    },
  });
}

export function useCategories() {
  const owner = useOwnerId();
  return useQuery({
    queryKey: keys.categoriesOf(owner),
    queryFn: () => unwrap(api.GET("/api/categories", { params: { query: { owner_id: owner } } })),
    staleTime: 5 * 60_000,
  });
}

type SetCategory = {
  id: number;
  categoryId: number | null;
  categoryName: string | null;
  scope: Schemas["CategoryScope"];
};

/** Category changes affect lists, counts and every spending report. */
const categoryDependents = [
  keys.transactions,
  keys.transactionSummaries,
  keys.spending,
  keys.categories,
  keys.overview,
];

/** Optimistic: the row shows the new category at once and rolls back if the save fails. */
export function useSetCategory() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: ({ id, categoryId, scope }: SetCategory) =>
      unwrap(
        api.PUT("/api/transactions/{txn_id}/category", {
          params: { path: { txn_id: id } },
          body: { category_id: categoryId, scope },
        }),
      ),
    onMutate: async ({ id, categoryName }) => ({ before: await applyCategory(client, id, categoryName) }),
    onError: (_error, _vars, context) => {
      if (context) restoreCategories(client, context.before);
    },
    // Not awaited, so callers hear back as soon as the save is done.
    onSettled: () => {
      void invalidate(client, categoryDependents);
    },
  });
}

/** Reports, totals and the overview all change when a transaction stops counting. */
export function useSetExcluded() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: ({ id, excluded }: { id: number; excluded: boolean }) =>
      unwrap(
        api.PUT("/api/transactions/{txn_id}/excluded", {
          params: { path: { txn_id: id } },
          body: { excluded },
        }),
      ),
    onSuccess: () => invalidate(client, categoryDependents),
  });
}

/** A note can be searched for, so lists and totals reload after it's saved. */
export function useSetNotes() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: ({ id, notes }: { id: number; notes: string | null }) =>
      unwrap(
        api.PUT("/api/transactions/{txn_id}/notes", { params: { path: { txn_id: id } }, body: { notes } }),
      ),
    onSuccess: () => invalidate(client, [keys.transactions, keys.transactionSummaries]),
  });
}

/** Tags can be filtered and searched for, and each tag counts its transactions. */
export function useSetTags() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: ({ id, tagIds }: { id: number; tagIds: number[] }) =>
      unwrap(
        api.PUT("/api/transactions/{txn_id}/tags", {
          params: { path: { txn_id: id } },
          body: { tag_ids: tagIds },
        }),
      ),
    onSuccess: () => invalidate(client, tagDependents),
  });
}

/** The name is the merchant's, so it also changes the other transactions of that merchant, and search. */
export function useRenameMerchant() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: ({ id, name }: { id: number; name: string }) =>
      unwrap(
        api.PUT("/api/transactions/{txn_id}/merchant", { params: { path: { txn_id: id } }, body: { name } }),
      ),
    onSuccess: () => invalidate(client, [keys.transactions, keys.transactionSummaries]),
  });
}

/** A deleted transaction leaves every list, count and report, and a card's spend. */
export function useDeleteTransaction() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (id: number) =>
      unwrap(api.DELETE("/api/transactions/{txn_id}", { params: { path: { txn_id: id } } })),
    onSuccess: () => invalidate(client, [...categoryDependents, keys.cards, keys.tags]),
  });
}

export function useRefreshCategories() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: () => unwrap(api.POST("/api/categories/refresh")),
    onSuccess: () => invalidate(client, categoryDependents),
  });
}
