import {
  ArrowDownRight,
  ArrowUpRight,
  ChevronLeft,
  ChevronRight,
  Percent,
  Receipt,
  Scale,
} from "lucide-react";
import { Link, useSearchParams } from "react-router";
import type { Schemas } from "@/api/client";
import { useSpendingSummary, useSpendingTrend } from "@/api/queries/spending";
import { useCategories } from "@/api/queries/transactions";
import { PageHeader } from "@/components/layout/PageHeader";
import { type BarItem, BarList } from "@/components/ui/BarList";
import { Button } from "@/components/ui/Button";
import { Card } from "@/components/ui/Card";
import { QueryBoundary } from "@/components/ui/QueryBoundary";
import { Stat } from "@/components/ui/Stat";
import { EmptyState } from "@/components/ui/States";
import { paletteColor } from "@/lib/colors";
import { currentMonth, formatMonth, monthRange, shiftMonth } from "@/lib/dates";
import { toNumber } from "@/lib/format";
import { label } from "@/lib/labels";
import { useFormat } from "@/lib/useFormat";
import { RecurringPayments } from "./RecurringPayments";
import { TrendChart, TrendLegend } from "./TrendChart";

// Transfers are split so each line means one thing; a move seen from both accounts counts once. Each line
// opens the transactions of its category kind.
const LEFT_OUT: { key: keyof Schemas["LeftOut"]; kind: Schemas["CategoryKind"]; hint: string }[] = [
  { key: "own_transfers", kind: "transfer", hint: "Moves between your household's accounts" },
  { key: "card_payments", kind: "transfer", hint: "Card spends already count when you make them" },
  { key: "sent_to_others", kind: "transfer", hint: "Transfers to people (categorised as Transfer)" },
  { key: "received_from_others", kind: "transfer", hint: "Transfers from people" },
  { key: "invested_net", kind: "investment", hint: "SIPs, bonds, NPS… minus what came back" },
];

export default function SpendingPage() {
  const { money } = useFormat();
  const [params, setParams] = useSearchParams();
  const thisMonth = currentMonth();
  const month = params.get("month") ?? thisMonth;
  const setMonth = (m: string) => setParams(m === thisMonth ? {} : { month: m }, { replace: true });

  const summary = useSpendingSummary(month);
  const trend = useSpendingTrend(12);
  const categories = useCategories();

  const { since, until } = monthRange(month);
  const linkFor = (category: number | "uncategorised") =>
    `/transactions?category=${category}&since=${since}&until=${until}`;
  const bars = (rows: Schemas["CategoryTotal"][]): BarItem[] =>
    rows.map((r, i) => ({
      key: String(r.category_id),
      label: r.category ?? "Uncategorised",
      value: toNumber(r.amount),
      color: r.category_id === null ? "#94a3b8" : paletteColor(i),
      hint: `${r.count} txn${r.count === 1 ? "" : "s"}`,
      href: linkFor(r.category_id ?? "uncategorised"),
    }));

  return (
    <>
      <PageHeader
        title="Spending"
        subtitle="Transfers between your accounts and investments are left out"
        actions={
          <div className="flex items-center gap-1 rounded-xl border border-line bg-surface p-1">
            <Button
              variant="ghost"
              size="icon"
              aria-label="Previous month"
              onClick={() => setMonth(shiftMonth(month, -1))}
            >
              <ChevronLeft className="size-4" />
            </Button>
            <span className="min-w-36 text-center text-sm font-medium">{formatMonth(month)}</span>
            <Button
              variant="ghost"
              size="icon"
              aria-label="Next month"
              disabled={month >= thisMonth}
              onClick={() => setMonth(shiftMonth(month, 1))}
            >
              <ChevronRight className="size-4" />
            </Button>
          </div>
        }
      />

      <QueryBoundary query={summary} skeleton="h-96">
        {(s) => {
          const net = toNumber(s.net);
          const rate = s.savings_rate_pct == null ? undefined : toNumber(s.savings_rate_pct);
          return (
            <div className="grid grid-cols-1 gap-4 lg:grid-cols-3">
              <div className="grid grid-cols-2 gap-4 lg:col-span-3 lg:grid-cols-4">
                <Stat label="Income" icon={<ArrowDownRight />} value={money(s.income)} />
                <Stat label="Spending" icon={<ArrowUpRight />} value={money(s.spending)} />
                <Stat
                  label="Net"
                  icon={<Scale />}
                  tone={net >= 0 ? "pos" : "neg"}
                  value={money(net, { signed: true })}
                />
                <Stat
                  label="Savings rate"
                  icon={<Percent />}
                  tone={rate === undefined ? "default" : rate >= 0 ? "pos" : "neg"}
                  value={rate === undefined ? "—" : `${rate}%`}
                  hint={rate === undefined ? "No income this month" : undefined}
                />
              </div>

              <Card
                className="lg:col-span-3"
                collapseId="spending-trend"
                title="Last 12 months"
                subtitle="Click a month to open it"
                action={<TrendLegend />}
              >
                <QueryBoundary query={trend} skeleton="h-60">
                  {(months) => <TrendChart months={months} selected={month} onSelect={setMonth} />}
                </QueryBoundary>
              </Card>

              <Card
                className="lg:col-span-2"
                collapseId="spending-categories"
                title="Where it went"
                subtitle="Click a category to see its transactions"
              >
                {s.spending_by_category.length === 0 ? (
                  <EmptyState icon={<Receipt className="size-5" />} title="No spending this month" />
                ) : (
                  <BarList items={bars(s.spending_by_category)} total={toNumber(s.spending)} />
                )}
              </Card>

              <div className="space-y-4">
                <Card title="Income" collapseId="spending-income">
                  {s.income_by_category.length === 0 ? (
                    <p className="text-sm text-muted">No income recorded.</p>
                  ) : (
                    <BarList items={bars(s.income_by_category)} total={toNumber(s.income)} />
                  )}
                </Card>
                <Card
                  title="Not counted"
                  subtitle="Real money, but neither income nor spending"
                  collapseId="spending-not-counted"
                >
                  <QueryBoundary query={categories} skeleton="h-32">
                    {(all) => (
                      <dl className="space-y-2.5 text-sm">
                        {LEFT_OUT.map(({ key, hint, kind }) => {
                          const categoryId = all.find((c) => c.kind === kind)?.id;
                          const name =
                            categoryId === undefined ? (
                              label(key)
                            ) : (
                              <Link to={linkFor(categoryId)} className="hover:text-fg hover:underline">
                                {label(key)}
                              </Link>
                            );
                          return (
                            <div key={key} className="flex justify-between gap-3">
                              <dt className="text-muted" title={hint}>
                                {name}
                              </dt>
                              <dd className="num font-medium">{money(s.left_out[key])}</dd>
                            </div>
                          );
                        })}
                      </dl>
                    )}
                  </QueryBoundary>
                </Card>
              </div>
            </div>
          );
        }}
      </QueryBoundary>
      <div className="mt-4">
        <RecurringPayments />
      </div>
    </>
  );
}
