import type { InfiniteData, QueryClient, QueryKey } from "@tanstack/react-query";
import type { Schemas } from "../client";
import { keys } from "../keys";

export type TransactionPages = InfiniteData<Schemas["TransactionOut"][], number>;

/** The cached pages with one transaction showing its new category (set by the user). */
export function withCategory(
  data: TransactionPages | undefined,
  id: number,
  categoryName: string | null,
): TransactionPages | undefined {
  return (
    data && {
      ...data,
      pages: data.pages.map((page) =>
        page.map((t) => (t.id === id ? { ...t, category: categoryName, category_source: "user" } : t)),
      ),
    }
  );
}

type CategorySnapshot = [QueryKey, TransactionPages | undefined][];

/** Shows the new category in every cached transaction list and returns what to restore on failure. */
export async function applyCategory(
  client: QueryClient,
  id: number,
  categoryName: string | null,
): Promise<CategorySnapshot> {
  await client.cancelQueries({ queryKey: keys.transactions });
  const before = client.getQueriesData<TransactionPages>({ queryKey: keys.transactions });
  client.setQueriesData<TransactionPages>({ queryKey: keys.transactions }, (data) =>
    withCategory(data, id, categoryName),
  );
  return before;
}

export function restoreCategories(client: QueryClient, before: CategorySnapshot): void {
  for (const [queryKey, data] of before) client.setQueryData(queryKey, data);
}
