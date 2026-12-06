import type { Schemas } from "@/api/client";
import type { TransactionFilters } from "@/api/keys";

/** The filter controls as the URL holds them: ids and dates as strings, "" for unset. */
export type FilterValues = { category: string; account: string; since: string; until: string; q: string };

export const isFiltered = (v: FilterValues): boolean => Object.values(v).some((x) => x.trim() !== "");

export function toApiFilters(v: FilterValues): TransactionFilters {
  return {
    uncategorised: v.category === "uncategorised" || undefined,
    category_id: v.category && v.category !== "uncategorised" ? Number(v.category) : undefined,
    account_id: v.account ? Number(v.account) : undefined,
    since: v.since || undefined,
    until: v.until || undefined,
    q: v.q.trim() || undefined,
  };
}

/** Transactions grouped by day, days and the rows within them in the order they first appear. */
export function byDay(rows: Schemas["TransactionOut"][]): [string, Schemas["TransactionOut"][]][] {
  const days = new Map<string, Schemas["TransactionOut"][]>();
  for (const t of rows) {
    const day = days.get(t.occurred_on);
    if (day) day.push(t);
    else days.set(t.occurred_on, [t]);
  }
  return [...days.entries()];
}

type Category = Schemas["CategoryOut"];

/** Categories grouped by kind, kinds in alphabetical order. */
export function groupByKind(categories: Category[]): [Category["kind"], Category[]][] {
  const groups = new Map<Category["kind"], Category[]>();
  for (const c of categories) groups.set(c.kind, [...(groups.get(c.kind) ?? []), c]);
  return [...groups.entries()].sort(([a], [b]) => a.localeCompare(b));
}
