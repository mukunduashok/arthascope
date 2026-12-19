import { ArrowDownWideNarrow, Search } from "lucide-react";
import { useDeferredValue, useMemo, useState } from "react";
import type { Schemas } from "@/api/client";
import { Badge } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import { Segmented } from "@/components/ui/Segmented";
import { EmptyState } from "@/components/ui/States";
import { holdingTypeColor } from "@/lib/colors";
import { formatDate } from "@/lib/dates";
import { formatPercent, toNumber } from "@/lib/format";
import { label } from "@/lib/labels";
import { useFormat } from "@/lib/useFormat";
import { holdingKey } from "./model";

type Holding = Schemas["HoldingOut"];
type Sort = "value" | "name";

const COLLAPSED_ROWS = 20;

const nameOf = (h: Holding) => h.instrument ?? h.account;
const UNASSIGNED = "Unassigned";
const ownerOf = (h: Holding) => h.owner ?? UNASSIGNED;

/** Distinct values of `key`, largest total value first, with that total. */
function groups(holdings: Holding[], key: (h: Holding) => string): [string, number][] {
  const totals = new Map<string, number>();
  for (const h of holdings) totals.set(key(h), (totals.get(key(h)) ?? 0) + toNumber(h.value));
  return [...totals].sort((a, b) => b[1] - a[1]);
}

export function HoldingsTable({ holdings, total }: { holdings: Holding[]; total: number }) {
  const { money, compact, number } = useFormat();
  const [query, setQuery] = useState("");
  const [type, setType] = useState("all");
  const [owner, setOwner] = useState("all");
  const [sort, setSort] = useState<Sort>("value");
  const [showAll, setShowAll] = useState(false);
  const search = useDeferredValue(query.trim().toLowerCase());

  const types = useMemo(() => groups(holdings, (h) => h.type), [holdings]);
  const owners = useMemo(() => groups(holdings, ownerOf), [holdings]);
  const rows = useMemo(() => {
    const filtered = holdings.filter(
      (h) =>
        (type === "all" || h.type === type) &&
        (owner === "all" || ownerOf(h) === owner) &&
        (!search || `${nameOf(h)} ${h.account} ${h.owner ?? ""}`.toLowerCase().includes(search)),
    );
    return sort === "name"
      ? filtered.toSorted((a, b) => nameOf(a).localeCompare(nameOf(b)))
      : filtered.toSorted((a, b) => toNumber(b.value) - toNumber(a.value));
  }, [holdings, type, owner, search, sort]);
  const shown = rows.reduce((s, h) => s + toNumber(h.value), 0);

  return (
    <div>
      <div className="flex flex-wrap items-center gap-2 px-5 pb-3">
        <label className="relative min-w-48 flex-1">
          <Search className="pointer-events-none absolute top-2.5 left-2.5 size-4 text-muted" />
          <input
            className="field w-full pl-8"
            placeholder="Search holdings, accounts, owners"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            aria-label="Search holdings"
          />
        </label>
        <select className="field" value={type} onChange={(e) => setType(e.target.value)} aria-label="Type">
          <option value="all">All types</option>
          {types.map(([t, value]) => (
            <option key={t} value={t}>
              {label(t)} · {compact(value)}
            </option>
          ))}
        </select>
        <select className="field" value={owner} onChange={(e) => setOwner(e.target.value)} aria-label="Owner">
          <option value="all">All owners</option>
          {owners.map(([o, value]) => (
            <option key={o} value={o}>
              {o} · {compact(value)}
            </option>
          ))}
        </select>
        <Segmented<Sort>
          label="Sort holdings"
          value={sort}
          onChange={setSort}
          options={[
            { value: "value", label: "By value" },
            { value: "name", label: "A–Z" },
          ]}
        />
      </div>

      {rows.length === 0 ? (
        <EmptyState icon={<ArrowDownWideNarrow className="size-5" />} title="No matching holdings" />
      ) : (
        <div className="overflow-x-auto">
          <table className="w-full text-sm">
            <thead>
              <tr className="border-y border-line bg-surface-2/50 text-left text-xs text-muted">
                <th className="w-full px-5 py-2 font-medium">Holding</th>
                <th className="hidden px-3 py-2 font-medium md:table-cell">Type</th>
                <th className="hidden px-3 py-2 text-right font-medium lg:table-cell">Units</th>
                <th className="hidden px-3 py-2 text-right font-medium lg:table-cell">Price</th>
                <th className="px-3 py-2 text-right font-medium">Value</th>
                <th className="hidden px-5 py-2 text-right font-medium sm:table-cell">Weight</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-line">
              {(showAll ? rows : rows.slice(0, COLLAPSED_ROWS)).map((h) => (
                <tr key={holdingKey(h)} className="hover:bg-surface-2/50">
                  <td className="w-full max-w-0 px-5 py-2.5">
                    <div className="line-clamp-2 font-medium" title={nameOf(h)}>
                      {nameOf(h)}
                    </div>
                    <div className="truncate text-xs text-muted">
                      {h.instrument ? h.account : label(h.account_kind)}
                      {h.owner && ` · ${h.owner}`}
                      {h.maturity_date && ` · Matures ${formatDate(h.maturity_date)}`}
                    </div>
                  </td>
                  <td className="hidden px-3 py-2.5 md:table-cell">
                    <Badge>
                      <span
                        className="size-1.5 rounded-full"
                        style={{ backgroundColor: holdingTypeColor(h.type) }}
                      />
                      {label(h.type)}
                    </Badge>
                    {h.asset_class !== "cash" && (
                      <div className="mt-0.5 pl-1 text-[11px] text-muted">{label(h.asset_class)}</div>
                    )}
                  </td>
                  <td className="num hidden px-3 py-2.5 text-right text-muted lg:table-cell">
                    {h.units ? number(h.units) : "—"}
                  </td>
                  <td className="num hidden px-3 py-2.5 text-right text-muted lg:table-cell">
                    {h.price ? money(h.price, { paise: true }) : "—"}
                    {h.value_date && <div className="text-[11px]">{formatDate(h.value_date)}</div>}
                  </td>
                  <td className="num px-3 py-2.5 text-right font-medium">{money(h.value)}</td>
                  <td className="num hidden px-5 py-2.5 text-right text-muted sm:table-cell">
                    {formatPercent((toNumber(h.value) / total) * 100)}
                  </td>
                </tr>
              ))}
            </tbody>
            <tfoot>
              <tr className="border-t border-line text-xs text-muted">
                <td className="px-5 py-2.5" colSpan={6}>
                  <div className="flex items-center justify-between gap-3">
                    <span>
                      {rows.length} of {holdings.length} holdings · {money(shown)}
                    </span>
                    {rows.length > COLLAPSED_ROWS && (
                      <Button size="sm" variant="ghost" onClick={() => setShowAll(!showAll)}>
                        {showAll ? "Show fewer" : `Show all ${rows.length}`}
                      </Button>
                    )}
                  </div>
                </td>
              </tr>
            </tfoot>
          </table>
        </div>
      )}
    </div>
  );
}
