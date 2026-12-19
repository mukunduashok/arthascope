import { entriesOf, type Schemas } from "@/api/client";
import type { BarItem } from "@/components/ui/BarList";
import { subtractDecimals } from "@/lib/decimal";
import { toNumber } from "@/lib/format";
import { label } from "@/lib/labels";

/** One entry of a breakdown (by type, by owner…) before it is sized and coloured. */
type Slice<K extends string = string> = { key: K; label: string; value: string };

/** A holding's React key: one row per instrument in an account (cash has no instrument). */
export const holdingKey = (h: Schemas["HoldingOut"]) => `${h.account_id}-${h.instrument_id ?? "cash"}`;

/** A breakdown keyed by an API enum, labelled from the enum value. */
export function fromEnumKeys<K extends string>(values: Record<string, string>): Slice<K>[] {
  return entriesOf<K, string>(values).map(([key, value]) => ({ key, label: label(key), value }));
}

/** Money per owner; accounts nobody owns yet come with a null owner. */
export function fromOwners(owners: Schemas["OwnerTotalOut"][]): Slice[] {
  return owners.map((o) => ({ key: String(o.owner_id), label: o.owner ?? "Unassigned", value: o.value }));
}

/** How much the net worth moved since the first point of the history, in money and in percent. */
export function historyChange(
  total: string,
  points: { total: string }[],
): { amount: string; percent: number } | undefined {
  const first = points[0];
  if (!first || points.length < 2) return undefined;
  const amount = subtractDecimals(total, first.total);
  const base = toNumber(first.total);
  return { amount, percent: base ? (toNumber(amount) / base) * 100 : 0 };
}

/** Largest first; empty and negative entries are dropped. The colour comes from the key or the rank. */
export function toBars<K extends string>(
  slices: Slice<K>[],
  color: (key: K, index: number) => string,
): (BarItem & { key: K })[] {
  return slices
    .map((s) => ({ ...s, value: toNumber(s.value) }))
    .filter((s) => s.value > 0)
    .sort((a, b) => b.value - a.value)
    .map((s, i) => ({ ...s, color: color(s.key, i) }));
}
