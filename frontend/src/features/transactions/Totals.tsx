import type { UseQueryResult } from "@tanstack/react-query";
import type { Schemas } from "@/api/client";
import { Amount, Money } from "@/components/ui/Money";
import { Skeleton } from "@/components/ui/Skeleton";
import { useFormat } from "@/lib/useFormat";

type Props = { summary: UseQueryResult<Schemas["TransactionSummary"]>; filtered: boolean };

/**
 * Money in, out and net of everything the filters match. With no filter that is all history, so it says
 * so; transfers, investments and transactions you marked as not counted are inside the totals (they aren't
 * spending or income) and are called out separately, so the figures can be read without double counting.
 */
export function Totals({ summary, filtered }: Props) {
  const { money } = useFormat();
  if (summary.isError) return null;
  const s = summary.data;
  return (
    <div className="border-b border-line px-4 py-3">
      {!s ? (
        <Skeleton className="h-10" />
      ) : (
        <>
          <dl className="flex flex-wrap items-baseline gap-x-8 gap-y-2 text-sm">
            <div>
              <dt className="text-xs text-muted">{filtered ? "Matching" : "All time"}</dt>
              <dd className="num font-semibold">{s.transactions.toLocaleString("en-IN")} transactions</dd>
            </div>
            <div>
              <dt className="text-xs text-muted">Money in</dt>
              <dd>
                <Money value={s.money_in} className="font-semibold" />
              </dd>
            </div>
            <div>
              <dt className="text-xs text-muted">Money out</dt>
              <dd>
                <Amount value={s.money_out} className="font-semibold" />
              </dd>
            </div>
            <div>
              <dt className="text-xs text-muted">Net</dt>
              <dd>
                <Money value={s.net} className="font-semibold" />
              </dd>
            </div>
          </dl>
          {Number(s.moved) > 0 && (
            <p className="mt-1.5 text-xs text-muted">
              Includes {money(s.moved)} of transfers, investments and transactions marked as not an expense or
              not income.
              {!filtered && " Pick a date range or category to see spending only."}
            </p>
          )}
        </>
      )}
    </div>
  );
}
