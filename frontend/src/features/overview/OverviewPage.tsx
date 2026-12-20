import { ArrowDownRight, ArrowUpRight, Inbox, Landmark, PiggyBank, Wallet } from "lucide-react";
import { useMemo, useState } from "react";
import { Link } from "react-router";
import type { Schemas } from "@/api/client";
import { useOverview } from "@/api/queries/overview";
import { useTransactions } from "@/api/queries/transactions";
import { PageHeader } from "@/components/layout/PageHeader";
import { Button } from "@/components/ui/Button";
import { Card } from "@/components/ui/Card";
import { Collapsible } from "@/components/ui/Collapsible";
import { Money } from "@/components/ui/Money";
import { QueryBoundary } from "@/components/ui/QueryBoundary";
import { Skeleton } from "@/components/ui/Skeleton";
import { Stat } from "@/components/ui/Stat";
import { EmptyState, ErrorState } from "@/components/ui/States";
import { formatDate } from "@/lib/dates";
import { formatPercent, toNumber } from "@/lib/format";
import { label } from "@/lib/labels";
import { useProfile } from "@/lib/profile";
import { useFormat } from "@/lib/useFormat";
import { CustomizeAccounts } from "./CustomizeAccounts";
import { DueSoon } from "./DueSoon";
import { LastMonthInsight } from "./LastMonthInsight";
import { groupAccounts } from "./model";

const LATEST = 10;

function AccountCard({ account, showOwner }: { account: Schemas["OverviewAccountOut"]; showOwner: boolean }) {
  const { money } = useFormat();
  const card = account.kind === "credit_card";
  const owner = showOwner ? (account.owner ?? "No owner yet") : null;
  return (
    <div className="rounded-xl border border-line bg-surface p-4">
      <div className="truncate text-sm font-medium" title={account.name}>
        {account.name}
      </div>
      <div className="truncate text-xs text-muted">
        {[account.institution, owner].filter(Boolean).join(" · ") || label(account.kind)}
      </div>
      <div className="num mt-3 text-xl font-semibold tracking-tight">
        {card ? money(account.month_spending) : account.balance === null ? "—" : money(account.balance)}
      </div>
      <div className="mt-0.5 text-xs text-muted">
        {card
          ? "Spent this month"
          : account.balance_as_of
            ? `Balance as of ${formatDate(account.balance_as_of)}`
            : "No balance yet"}
      </div>
      {!card && (
        <div className="num mt-2 flex gap-3 text-xs text-muted">
          <span>In {money(account.month_income)}</span>
          <span>Out {money(account.month_spending)}</span>
        </div>
      )}
    </div>
  );
}

function Summary({ customizing, onCloseCustomize }: { customizing: boolean; onCloseCustomize: () => void }) {
  const { money } = useFormat();
  const profile = useProfile();
  const overview = useOverview();

  return (
    <QueryBoundary query={overview} skeleton="h-72">
      {(data) => {
        const groups = groupAccounts(data.accounts);
        const unowned = profile === "all" && data.accounts.some((a) => a.owner_id === null);
        const net = toNumber(data.month_income) - toNumber(data.month_spending);
        return (
          <div className="space-y-6">
            {customizing && <CustomizeAccounts onClose={onCloseCustomize} />}
            <div className="grid grid-cols-2 gap-3 xl:grid-cols-4">
              <Stat
                label="Cash balance"
                icon={<Wallet />}
                value={money(data.total_balance)}
                hint="Bank accounts, wallets and cash"
              />
              <Stat label="Income this month" icon={<ArrowDownRight />} value={money(data.month_income)} />
              <Stat label="Spending this month" icon={<ArrowUpRight />} value={money(data.month_spending)} />
              <Stat
                label="Saved this month"
                icon={<PiggyBank />}
                tone={net < 0 ? "neg" : "pos"}
                value={money(net, { signed: true })}
                hint={
                  data.savings_rate_pct != null
                    ? `${formatPercent(toNumber(data.savings_rate_pct))} of income`
                    : undefined
                }
              />
            </div>

            {groups.length === 0 ? (
              <Card>
                <EmptyState icon={<Landmark className="size-5" />} title="No accounts yet">
                  Bank, card and wallet accounts appear here once their alerts or statements are synced.
                </EmptyState>
              </Card>
            ) : (
              groups.map((group) => (
                <div key={group.title}>
                  <h3 className="mb-2 text-xs font-medium tracking-wide text-muted uppercase">
                    {group.title}
                  </h3>
                  <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 xl:grid-cols-3">
                    {group.accounts.map((a) => (
                      <AccountCard key={a.id} account={a} showOwner={profile === "all"} />
                    ))}
                  </div>
                </div>
              ))
            )}

            {data.customised && !customizing && (
              <p className="text-xs text-muted">
                Showing the accounts you chose
                {data.hidden_accounts > 0 && `; ${data.hidden_accounts} hidden`}. Totals cover these only.
              </p>
            )}

            {unowned && (
              <p className="text-xs text-muted">
                Some accounts have no owner, so they only show under All profiles.{" "}
                <Link to="/data" className="text-accent hover:underline">
                  Set owners
                </Link>
              </p>
            )}
          </div>
        );
      }}
    </QueryBoundary>
  );
}

function LatestTransactions() {
  const txns = useTransactions({}, { limit: LATEST });
  const rows = useMemo(() => txns.data?.pages[0] ?? [], [txns.data]);

  return (
    <Card bodyClassName="p-0">
      {txns.isError ? (
        <ErrorState error={txns.error} onRetry={() => txns.refetch()} />
      ) : txns.isPending ? (
        <div className="space-y-2 p-4">
          {Array.from({ length: 5 }, (_, i) => (
            // biome-ignore lint/suspicious/noArrayIndexKey: static placeholders
            <Skeleton key={i} className="h-10" />
          ))}
        </div>
      ) : rows.length === 0 ? (
        <EmptyState icon={<Inbox className="size-5" />} title="No transactions yet">
          They appear here as alerts and statements are synced.
        </EmptyState>
      ) : (
        <>
          <ul className="divide-y divide-line">
            {rows.map((t) => (
              <li key={t.id} className="flex items-center justify-between gap-4 px-4 py-3">
                <div className="min-w-0">
                  <div className="truncate text-sm font-medium" title={t.description}>
                    {t.merchant ?? t.description}
                  </div>
                  <div className="truncate text-xs text-muted">
                    {formatDate(t.occurred_on)} · {t.account}
                    {t.category && ` · ${t.category}`}
                  </div>
                </div>
                <Money value={t.amount} paise className="text-sm font-medium" />
              </li>
            ))}
          </ul>
          <div className="border-t border-line px-4 py-3 text-xs">
            <Link to="/transactions" className="text-accent hover:underline">
              See all transactions
            </Link>
          </div>
        </>
      )}
    </Card>
  );
}

export default function OverviewPage() {
  const profile = useProfile();
  const [customizing, setCustomizing] = useState(false);
  return (
    <>
      <PageHeader
        title="Overview"
        subtitle={`Bank accounts, credit cards and wallets · ${profile === "all" ? "all profiles" : "selected profile"}`}
      />
      <div className="space-y-6">
        <Collapsible
          title="Summary"
          defaultOpen
          actions={
            <Button size="sm" aria-pressed={customizing} onClick={() => setCustomizing(!customizing)}>
              Customize
            </Button>
          }
        >
          {() => <Summary customizing={customizing} onCloseCustomize={() => setCustomizing(false)} />}
        </Collapsible>
        <Collapsible
          title="Due in the next 30 days"
          subtitle="Your regular payments and income, overdue ones first"
          defaultOpen
        >
          {() => <DueSoon />}
        </Collapsible>
        <Collapsible
          title="Last month"
          subtitle="Against the three months before; counts like Spending"
          defaultOpen
        >
          {() => <LastMonthInsight />}
        </Collapsible>
        <Collapsible title="Transactions" subtitle={`Latest ${LATEST}`}>
          {() => <LatestTransactions />}
        </Collapsible>
      </div>
    </>
  );
}
