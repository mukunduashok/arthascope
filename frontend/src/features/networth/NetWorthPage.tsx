import { Landmark, PiggyBank, TrendingDown, TrendingUp, Users } from "lucide-react";
import { useState } from "react";
import { Link } from "react-router";
import type { Schemas } from "@/api/client";
import { usePeople } from "@/api/queries/accounts";
import { useNetWorth, useNetWorthHistory } from "@/api/queries/networth";
import { PageHeader } from "@/components/layout/PageHeader";
import { BarList } from "@/components/ui/BarList";
import { Card } from "@/components/ui/Card";
import { CardTitle } from "@/components/ui/CardTitle";
import { QueryBoundary } from "@/components/ui/QueryBoundary";
import { Segmented } from "@/components/ui/Segmented";
import { cn } from "@/lib/cn";
import { assetClassColor, holdingTypeColor, paletteColor } from "@/lib/colors";
import { daysAgo, formatDate } from "@/lib/dates";
import { formatPercent, toNumber } from "@/lib/format";
import { label } from "@/lib/labels";
import { useProfile } from "@/lib/profile";
import { useFormat } from "@/lib/useFormat";
import { AllocationDonut } from "./AllocationDonut";
import { HistoryChart } from "./HistoryChart";
import { HoldingsTable } from "./HoldingsTable";
import { fromEnumKeys, fromOwners, historyChange, holdingKey, toBars } from "./model";

type Range = "1M" | "6M" | "1Y" | "ALL";
const RANGE_DAYS: Record<Range, number | undefined> = { "1M": 30, "6M": 182, "1Y": 365, ALL: undefined };

export default function NetWorthPage() {
  const { money, compact } = useFormat();
  const [range, setRange] = useState<Range>("6M");
  const days = RANGE_DAYS[range];
  const networth = useNetWorth();
  const history = useNetWorthHistory(days === undefined ? undefined : daysAgo(days));
  const profile = useProfile();
  const people = usePeople();
  // Everything on this page follows the profile picker; say whose it is.
  const whose = profile === "all" ? "All profiles" : (people.data?.find((p) => p.id === profile)?.name ?? "");

  return (
    <>
      <PageHeader
        title="Net worth"
        subtitle={
          networth.data
            ? [whose, `Valued on ${formatDate(networth.data.as_of)}`].filter(Boolean).join(" · ")
            : " "
        }
      />

      <QueryBoundary query={networth} skeleton="h-96">
        {(data) => {
          const total = toNumber(data.total);
          const change = historyChange(data.total, history.data ?? []);
          const unassigned = data.by_owner.some((o) => o.owner_id === null);
          return (
            <div className="grid grid-cols-1 gap-4 md:grid-cols-2 xl:grid-cols-3">
              <Card className="md:col-span-2" bodyClassName="pt-5">
                <div className="flex flex-wrap items-start justify-between gap-4">
                  <div>
                    <div className="text-xs font-medium text-muted">Total assets</div>
                    <div className="num mt-1 text-4xl font-semibold tracking-tight">{money(total)}</div>
                    {change && (
                      <div
                        className={cn(
                          "num mt-2 inline-flex items-center gap-1 text-sm font-medium",
                          toNumber(change.amount) >= 0 ? "text-pos" : "text-neg",
                        )}
                      >
                        {toNumber(change.amount) >= 0 ? (
                          <TrendingUp className="size-4" />
                        ) : (
                          <TrendingDown className="size-4" />
                        )}
                        {compact(change.amount)} ({formatPercent(change.percent)})
                        <span className="font-normal text-muted">
                          over {range === "ALL" ? "all time" : range}
                        </span>
                      </div>
                    )}
                  </div>
                  <Segmented<Range>
                    label="History range"
                    value={range}
                    onChange={setRange}
                    options={(Object.keys(RANGE_DAYS) as Range[]).map((r) => ({
                      value: r,
                      label: r === "ALL" ? "All" : r,
                    }))}
                  />
                </div>
                <div className="mt-4">
                  <QueryBoundary query={history} skeleton="h-64">
                    {(points) => <HistoryChart points={points} />}
                  </QueryBoundary>
                </div>
              </Card>

              <Card
                className="md:col-span-2 xl:col-span-1"
                title="Allocation"
                subtitle="By asset class"
                collapseId="networth-allocation"
              >
                <AllocationDonut
                  slices={toBars(fromEnumKeys<Schemas["AssetClass"]>(data.by_asset_class), assetClassColor)}
                  total={total}
                />
              </Card>

              <Card
                title={<CardTitle icon={Landmark}>By type</CardTitle>}
                collapseId="networth-by-type"
                subtitle="Bank accounts, mutual funds, stocks, bonds, NPS…"
              >
                <BarList
                  items={toBars(fromEnumKeys<Schemas["HoldingType"]>(data.by_type), holdingTypeColor)}
                  total={total}
                />
              </Card>

              {profile === "all" && (
                <Card
                  title={<CardTitle icon={Users}>By owner</CardTitle>}
                  collapseId="networth-by-owner"
                  subtitle={
                    unassigned ? (
                      <>
                        Unassigned: accounts with no owner yet.{" "}
                        <Link to="/data" className="text-accent hover:underline">
                          Set owners
                        </Link>
                      </>
                    ) : (
                      "Whose money it is"
                    )
                  }
                >
                  <BarList
                    items={toBars(fromOwners(data.by_owner), (_key, i) => paletteColor(i))}
                    total={total}
                  />
                </Card>
              )}

              <Card
                className="md:col-span-2 xl:col-span-1"
                title={<CardTitle icon={PiggyBank}>Largest holdings</CardTitle>}
                collapseId="networth-largest"
              >
                <ul className="space-y-3">
                  {data.holdings.slice(0, 5).map((h) => (
                    <li key={holdingKey(h)} className="flex items-center justify-between gap-3 text-sm">
                      <span className="min-w-0">
                        <span className="block truncate" title={h.instrument ?? h.account}>
                          {h.instrument ?? h.account}
                        </span>
                        <span className="block truncate text-xs text-muted">
                          {label(h.type)}
                          {h.owner && ` · ${h.owner}`}
                        </span>
                      </span>
                      <span className="num shrink-0 font-medium">{compact(h.value)}</span>
                    </li>
                  ))}
                </ul>
              </Card>

              <Card
                className="md:col-span-2 xl:col-span-3"
                title="Holdings"
                subtitle="Every position, valued at its latest price"
                collapseId="networth-holdings"
                bodyClassName="px-0 pb-0"
              >
                <HoldingsTable holdings={data.holdings} total={total} />
              </Card>
            </div>
          );
        }}
      </QueryBoundary>
    </>
  );
}
