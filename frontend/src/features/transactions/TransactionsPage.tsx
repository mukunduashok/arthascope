import { Inbox } from "lucide-react";
import { useMemo } from "react";
import { useSearchParams } from "react-router";
import { useAccounts } from "@/api/queries/accounts";
import { useCategories, useTransactionSummary, useTransactions } from "@/api/queries/transactions";
import { PageHeader } from "@/components/layout/PageHeader";
import { Button } from "@/components/ui/Button";
import { Card } from "@/components/ui/Card";
import { Money } from "@/components/ui/Money";
import { Skeleton } from "@/components/ui/Skeleton";
import { EmptyState, ErrorState } from "@/components/ui/States";
import { formatDate, sumDecimals } from "@/lib/format";
import { useOwnerId } from "@/lib/profile";
import { Filters } from "./Filters";
import { byDay, type FilterValues, groupByKind, isFiltered, toApiFilters } from "./model";
import { Totals } from "./Totals";
import { TransactionRow } from "./TransactionRow";

const FILTER_KEYS = ["category", "account", "since", "until", "q"] as const;

export default function TransactionsPage() {
  const [params, setParams] = useSearchParams();
  const values = Object.fromEntries(FILTER_KEYS.map((k) => [k, params.get(k) ?? ""])) as FilterValues;
  const applyToMerchant = params.get("merchant") !== "off";

  const update = (next: Partial<FilterValues> & { merchant?: string }) => {
    const merged = new URLSearchParams(params);
    for (const [k, v] of Object.entries(next)) {
      if (v) merged.set(k, v);
      else merged.delete(k);
    }
    setParams(merged, { replace: true });
  };

  const categories = useCategories();
  const accounts = useAccounts();
  const owner = useOwnerId();
  const profileAccounts = useMemo(
    () => (accounts.data ?? []).filter((a) => owner === undefined || a.owner_id === owner),
    [accounts.data, owner],
  );
  const apiFilters = toApiFilters(values);
  const txns = useTransactions(apiFilters);
  const summary = useTransactionSummary(apiFilters);
  const groups = useMemo(() => groupByKind(categories.data ?? []), [categories.data]);
  const rows = useMemo(() => txns.data?.pages.flat() ?? [], [txns.data]);

  return (
    <>
      <PageHeader
        title="Transactions"
        subtitle="Change a category or add a note and it's saved straight away"
        actions={
          <label className="flex cursor-pointer items-center gap-2 text-sm text-muted select-none">
            <input
              type="checkbox"
              className="size-4 accent-[var(--accent)]"
              checked={applyToMerchant}
              onChange={(e) => update({ merchant: e.target.checked ? "" : "off" })}
            />
            Apply to the merchant's other transactions
          </label>
        }
      />

      <Card bodyClassName="p-0">
        <div className="border-b border-line p-4">
          <Filters
            values={values}
            onChange={update}
            onClear={() => setParams(applyToMerchant ? {} : { merchant: "off" }, { replace: true })}
            categories={categories.data ?? []}
            accounts={profileAccounts}
          />
        </div>

        <Totals summary={summary} filtered={isFiltered(values)} />

        {txns.isError ? (
          <ErrorState error={txns.error} onRetry={() => txns.refetch()} />
        ) : txns.isPending ? (
          <div className="space-y-2 p-4">
            {Array.from({ length: 8 }, (_, i) => (
              // biome-ignore lint/suspicious/noArrayIndexKey: static placeholders
              <Skeleton key={i} className="h-12" />
            ))}
          </div>
        ) : rows.length === 0 ? (
          <EmptyState icon={<Inbox className="size-5" />} title="No transactions match">
            Try a wider date range, other words, or clear the filters.
          </EmptyState>
        ) : (
          <>
            {byDay(rows).map(([day, txs]) => {
              const net = sumDecimals(txs.map((t) => t.amount));
              return (
                <section key={day}>
                  <h3 className="sticky top-[53px] z-10 flex justify-between border-b border-line bg-surface-2/90 px-4 py-1.5 text-xs font-medium text-muted backdrop-blur md:top-0">
                    {formatDate(day)}
                    <Money value={net} className="text-xs" />
                  </h3>
                  <ul className="divide-y divide-line">
                    {txs.map((t) => (
                      <TransactionRow key={t.id} txn={t} groups={groups} applyToMerchant={applyToMerchant} />
                    ))}
                  </ul>
                </section>
              );
            })}
            <div className="flex items-center justify-between border-t border-line px-4 py-3 text-xs text-muted">
              <span>
                {rows.length}
                {summary.data ? ` of ${summary.data.transactions}` : ""} shown
              </span>
              {txns.hasNextPage && (
                <Button size="sm" loading={txns.isFetchingNextPage} onClick={() => txns.fetchNextPage()}>
                  Load more
                </Button>
              )}
            </div>
          </>
        )}
      </Card>
    </>
  );
}
