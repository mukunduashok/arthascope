import type { Schemas } from "@/api/client";
import { toNumber } from "@/lib/format";

type Account = Schemas["OverviewAccountOut"];

export const GROUPS: { title: string; kinds: Account["kind"][] }[] = [
  { title: "Bank accounts", kinds: ["savings", "current"] },
  { title: "Credit cards", kinds: ["credit_card"] },
  { title: "Wallets & cash", kinds: ["wallet", "cash"] },
];

/** The kinds the overview can show. */
export const OVERVIEW_KINDS = new Set(GROUPS.flatMap((g) => g.kinds));

/** Accounts split into the overview's sections, in order; sections without accounts are left out. */
export function groupAccounts<A extends { kind: Account["kind"] }>(
  accounts: A[],
): { title: string; accounts: A[] }[] {
  return GROUPS.map(({ title, kinds }) => ({
    title,
    accounts: accounts.filter((a) => kinds.includes(a.kind)),
  })).filter((g) => g.accounts.length > 0);
}

type Insight = Schemas["SpendingInsight"];
type CategoryChange = Insight["categories"][number];

export type InsightMoves = {
  /** Percent change of the month's total against the baseline; null without a usable baseline. */
  changePct: number | null;
  /** With a baseline, the biggest rises and drops; without one, the biggest categories as `rises`. */
  rises: CategoryChange[];
  drops: CategoryChange[];
};

const MOVES = 3;

export function insightMoves(insight: Insight): InsightMoves {
  const change = (c: CategoryChange) => toNumber(c.amount) - toNumber(c.baseline);
  if (insight.baseline === null) {
    return { changePct: null, rises: insight.categories.slice(0, MOVES), drops: [] };
  }
  const baseline = toNumber(insight.baseline);
  return {
    changePct: baseline > 0 ? ((toNumber(insight.spending) - baseline) * 100) / baseline : null,
    rises: insight.categories.filter((c) => change(c) > 0).slice(0, MOVES),
    drops: insight.categories
      .filter((c) => change(c) < 0)
      .reverse()
      .slice(0, MOVES),
  };
}
