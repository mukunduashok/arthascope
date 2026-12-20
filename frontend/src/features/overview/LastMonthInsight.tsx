import { Link } from "react-router";
import type { Schemas } from "@/api/client";
import { useSpendingInsight } from "@/api/queries/spending";
import { Card } from "@/components/ui/Card";
import { QueryBoundary } from "@/components/ui/QueryBoundary";
import { formatMonth, monthRange, shiftMonth } from "@/lib/dates";
import { formatPercent, toNumber } from "@/lib/format";
import { useFormat } from "@/lib/useFormat";
import { insightMoves } from "./model";

type CategoryChange = Schemas["CategoryChange"];

function Moves({
  title,
  rows,
  month,
  compared,
}: {
  title: string;
  rows: CategoryChange[];
  month: string;
  compared: boolean;
}) {
  const { money } = useFormat();
  const { since, until } = monthRange(month);
  if (rows.length === 0) return null;
  return (
    <div>
      <h4 className="mb-1.5 text-xs font-medium tracking-wide text-muted uppercase">{title}</h4>
      <ul className="space-y-2 text-sm">
        {rows.map((c) => {
          const diff = toNumber(c.amount) - toNumber(c.baseline);
          return (
            <li key={String(c.category_id)} className="min-w-0">
              <Link
                to={`/transactions?category=${c.category_id ?? "uncategorised"}&since=${since}&until=${until}`}
                className="block truncate hover:underline"
              >
                {c.category ?? "Uncategorised"}
              </Link>
              <div className="num text-xs text-muted">
                {money(c.amount)}
                {compared && (
                  <>
                    {" "}
                    vs {money(c.baseline)} a month ·{" "}
                    <span className={diff > 0 ? "text-neg" : "text-pos"}>
                      {money(diff, { signed: true })}
                    </span>
                  </>
                )}
              </div>
            </li>
          );
        })}
      </ul>
    </div>
  );
}

/** Last completed month against the monthly average of the three before it, counted like Spending. */
export function LastMonthInsight() {
  const { money } = useFormat();
  const insight = useSpendingInsight();
  return (
    <QueryBoundary query={insight} skeleton="h-40">
      {(data) => {
        const { changePct, rises, drops } = insightMoves(data);
        const lastBaselineMonth = shiftMonth(data.month, -1);
        const period = `${formatMonth(data.baseline_start)} – ${formatMonth(lastBaselineMonth)}`;
        const compared = data.baseline !== null;
        let comparison: string;
        if (data.baseline === null) {
          comparison = `A comparison starts once there are transactions from before ${formatMonth(data.baseline_start)}.`;
        } else if (changePct === null) {
          comparison = `Nothing was spent in ${period}.`;
        } else {
          const direction = changePct > 0 ? "more than" : "less than";
          comparison =
            Math.abs(changePct) < 0.5
              ? `About the same as your monthly average of ${money(data.baseline)} (${period}).`
              : `${formatPercent(Math.abs(changePct), 0)} ${direction} your monthly average of ${money(data.baseline)} (${period}).`;
        }
        return (
          <Card
            title={`You spent ${money(data.spending)} in ${formatMonth(data.month)}`}
            subtitle={comparison}
            action={
              <Link to={`/spending?month=${data.month}`} className="text-xs text-accent hover:underline">
                Open in Spending
              </Link>
            }
          >
            {rises.length === 0 && drops.length === 0 ? (
              <p className="text-sm text-muted">No spending to compare.</p>
            ) : (
              <div className="grid gap-4 sm:grid-cols-2">
                <Moves
                  title={compared ? "Up the most" : "Biggest categories"}
                  rows={rises}
                  month={data.month}
                  compared={compared}
                />
                <Moves title="Down the most" rows={drops} month={data.month} compared={compared} />
              </div>
            )}
          </Card>
        );
      }}
    </QueryBoundary>
  );
}
