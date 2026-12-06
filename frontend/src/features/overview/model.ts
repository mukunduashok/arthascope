import type { Schemas } from "@/api/client";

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
