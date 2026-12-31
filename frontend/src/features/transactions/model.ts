import type { Schemas } from "@/api/client";
import type { TransactionFilters } from "@/api/keys";
import { currentMonth, daysAgo, formatDate, monthRange, shiftMonth } from "@/lib/dates";

/** The date ranges the Period control offers; `custom` shows the two date boxes. */
export const PERIODS = {
  "30d": "Last 30 days",
  month: "This month",
  "last-month": "Last month",
  year: "This year",
  all: "All time",
  custom: "Custom dates",
} as const;

export type Period = keyof typeof PERIODS;

/** What the page shows until you choose otherwise. */
export const DEFAULT_PERIOD: Period = "30d";

/** The filter controls as the URL holds them: ids and dates as strings, "" for unset. */
export type FilterValues = {
  category: string;
  account: string;
  /** A tag id, or "untagged". */
  tag: string;
  period: string;
  since: string;
  until: string;
  q: string;
};

export const FILTER_KEYS = ["category", "account", "tag", "period", "since", "until", "q"] as const;

type Dates = Pick<FilterValues, "period" | "since" | "until">;

/** Dates in the URL make it custom (the links from Spending and Cards carry dates and no period). */
export function periodOf(v: Dates): Period {
  if (v.since || v.until) return "custom";
  return Object.hasOwn(PERIODS, v.period) ? (v.period as Period) : DEFAULT_PERIOD;
}

/** The days a period covers, both inclusive and in India time; "" where it has no bound. */
export function periodDates(v: Dates, now = new Date()): { since: string; until: string } {
  const month = currentMonth(now);
  switch (periodOf(v)) {
    case "30d":
      return { since: daysAgo(29, now), until: daysAgo(0, now) }; // today and the 29 days before it
    case "month":
      return monthRange(month);
    case "last-month":
      return monthRange(shiftMonth(month, -1));
    case "year":
      return { since: `${month.slice(0, 4)}-01-01`, until: `${month.slice(0, 4)}-12-31` };
    case "all":
      return { since: "", until: "" };
    case "custom":
      return { since: v.since, until: v.until };
  }
}

/** The URL changes for a period picked in the control. Custom starts from the dates being shown. */
export function withPeriod(v: Dates, period: Period, now = new Date()): Partial<FilterValues> {
  if (period === "custom") return { period, ...periodDates(v, now) };
  return { period: period === DEFAULT_PERIOD ? "" : period, since: "", until: "" };
}

/** What the totals are of: the period's name, or the dates when you chose them yourself. */
export function periodLabel(v: Dates): string {
  const period = periodOf(v);
  if (period !== "custom") return PERIODS[period];
  if (v.since && v.until) return `${formatDate(v.since)} to ${formatDate(v.until)}`;
  if (v.since) return `From ${formatDate(v.since)}`;
  return v.until ? `Until ${formatDate(v.until)}` : PERIODS.all;
}

/** How many of the folded controls (all but search) are set to something other than the default. */
export function activeFilters(v: FilterValues): number {
  return [v.category, v.account, v.tag].filter(Boolean).length + Number(periodOf(v) !== DEFAULT_PERIOD);
}

/** Whether anything differs from what the page opens with (so "Clear" has something to do). */
export const isFiltered = (v: FilterValues): boolean => activeFilters(v) > 0 || v.q.trim() !== "";

/** Nothing narrows the list: all of history, every category, account and tag. */
export const isEverything = (v: FilterValues): boolean =>
  periodOf(v) === "all" && !v.category && !v.account && !v.tag && v.q.trim() === "";

export function toApiFilters(v: FilterValues, now = new Date()): TransactionFilters {
  const { since, until } = periodDates(v, now);
  return {
    uncategorised: v.category === "uncategorised" || undefined,
    category_id: v.category && v.category !== "uncategorised" ? Number(v.category) : undefined,
    account_id: v.account ? Number(v.account) : undefined,
    untagged: v.tag === "untagged" || undefined,
    tag_id: v.tag && v.tag !== "untagged" ? Number(v.tag) : undefined,
    since: since || undefined,
    until: until || undefined,
    q: v.q.trim() || undefined,
  };
}

/** A tag's name as the server stores it: "  #Trip Munnar " → "Trip-Munnar". */
export const cleanTagName = (raw: string): string =>
  raw.trim().replace(/^#+/, "").split(/\s+/).filter(Boolean).join("-");

/** The tag with this name, whatever the case: names differing only in case are one tag. */
export const tagNamed = <T extends { name: string }>(tags: T[], name: string): T | undefined =>
  tags.find((t) => t.name.toLowerCase() === name.toLowerCase());

/** The file name in a `Content-Disposition: attachment; filename="…"` header. */
export const fileNameIn = (disposition: string | null): string | undefined =>
  disposition?.match(/filename="([^"]+)"/)?.[1];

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
