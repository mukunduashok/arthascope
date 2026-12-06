import type { Schemas } from "@/api/client";

type Account = Schemas["LedgerAccountOut"];

export const ALL_OWNERS = "all";
export const UNASSIGNED = "unassigned";

export type AccountGroup = { kind: Schemas["AccountKind"]; all: Account[]; rows: Account[] };

/**
 * Accounts grouped by kind (in order of first appearance), each with the rows that pass the owner filter
 * (`ownerFilter` is ALL_OWNERS, UNASSIGNED or a person's id). `all` keeps every account of the kind, since
 * a card can be merged into a bank account of another owner. Kinds with no matching row are left out.
 */
export function groupAccounts(accounts: Account[], ownerFilter: string): AccountGroup[] {
  const byKind = new Map<Schemas["AccountKind"], Account[]>();
  for (const a of accounts) byKind.set(a.kind, [...(byKind.get(a.kind) ?? []), a]);
  const wanted = (a: Account) =>
    ownerFilter === ALL_OWNERS ||
    (ownerFilter === UNASSIGNED ? a.owner_id === null : a.owner_id === Number(ownerFilter));
  return [...byKind]
    .map(([kind, all]) => ({ kind, all, rows: all.filter(wanted) }))
    .filter((g) => g.rows.length > 0);
}
