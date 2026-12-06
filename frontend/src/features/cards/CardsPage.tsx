import { CreditCard } from "lucide-react";
import { useState } from "react";
import { Link } from "react-router";
import { toast } from "sonner";
import type { Schemas } from "@/api/client";
import { useUpdateAccount } from "@/api/queries/accounts";
import { useCardCycles, useCards } from "@/api/queries/cards";
import { PageHeader } from "@/components/layout/PageHeader";
import { Badge } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import { Card } from "@/components/ui/Card";
import { Amount } from "@/components/ui/Money";
import { QueryBoundary } from "@/components/ui/QueryBoundary";
import { EmptyState } from "@/components/ui/States";
import { daysAgo, formatDate } from "@/lib/format";
import { cycleLink, daysLeft } from "./model";

const DAYS = Array.from({ length: 31 }, (_, i) => i + 1);
const PAST_CYCLES = 12;

type CardItem = Schemas["CardOut"];
type Cycle = Schemas["CycleOut"];

function StatementDay({ card }: { card: CardItem }) {
  const update = useUpdateAccount();
  return (
    <label className="flex items-center gap-2 text-xs text-muted">
      Statement day
      <select
        className="field h-8 text-xs"
        value={card.statement_day ?? ""}
        disabled={update.isPending}
        aria-label={`Statement day of ${card.name}`}
        onChange={(e) =>
          update.mutate(
            { id: card.id, statement_day: e.target.value ? Number(e.target.value) : null },
            { onSuccess: () => toast.success(`${card.name}: cycle updated`) },
          )
        }
      >
        <option value="">Not set</option>
        {DAYS.map((d) => (
          <option key={d} value={d}>
            {d}
          </option>
        ))}
      </select>
    </label>
  );
}

function range(cycle: Cycle): string {
  return `${formatDate(cycle.start)} – ${formatDate(cycle.end)}`;
}

function PastCycles({ card }: { card: CardItem }) {
  const [open, setOpen] = useState(false);
  const cycles = useCardCycles(card.id, PAST_CYCLES + 1, open);
  return (
    <div className="mt-4 border-t border-line pt-3">
      <Button size="sm" variant="ghost" aria-expanded={open} onClick={() => setOpen(!open)}>
        {open ? "Hide past cycles" : "Past cycles"}
      </Button>
      {open && (
        <QueryBoundary query={cycles} skeleton="mt-2 h-40">
          {(all) => (
            <div className="mt-2 overflow-x-auto">
              <table className="w-full text-sm">
                <thead className="text-left text-xs text-muted">
                  <tr>
                    <th className="py-1.5 pr-3 font-medium">Cycle</th>
                    <th className="px-3 py-1.5 text-right font-medium">Spent</th>
                    <th className="px-3 py-1.5 text-right font-medium">Credits</th>
                    <th className="px-3 py-1.5 text-right font-medium">Outstanding</th>
                    <th className="py-1.5 pl-3 text-right font-medium">Transactions</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-line">
                  {all.slice(1).map((c) => (
                    <tr key={c.start}>
                      <td className="py-2 pr-3 whitespace-nowrap">{range(c)}</td>
                      <td className="num px-3 py-2 text-right">
                        <Amount value={c.spent} paise />
                      </td>
                      <td className="num px-3 py-2 text-right">
                        <Amount value={c.credits} paise />
                      </td>
                      <td className="num px-3 py-2 text-right font-medium">
                        <Amount value={c.outstanding} paise />
                      </td>
                      <td className="py-2 pl-3 text-right whitespace-nowrap">
                        {c.transactions > 0 ? (
                          <Link className="text-accent hover:underline" to={cycleLink(card.id, c)}>
                            {c.transactions} · view
                          </Link>
                        ) : (
                          <span className="text-muted">0</span>
                        )}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </QueryBoundary>
      )}
    </div>
  );
}

function CardPanel({ card }: { card: CardItem }) {
  const { cycle } = card;
  const left = cycle ? daysLeft(cycle.end, daysAgo(0)) : 0;
  return (
    <Card
      title={card.name}
      subtitle={cycle ? `Current cycle · ${range(cycle)}` : "Set the statement day to see its billing cycles"}
      action={<StatementDay card={card} />}
      bodyClassName={cycle ? undefined : "hidden"}
    >
      {cycle ? (
        <>
          <div className="flex flex-wrap items-end justify-between gap-4">
            <div>
              <div className="text-xs text-muted">Outstanding this cycle</div>
              <Amount value={cycle.outstanding} paise className="text-2xl font-semibold tracking-tight" />
            </div>
            <dl className="num flex gap-6 text-sm">
              <div>
                <dt className="text-xs text-muted">Spent</dt>
                <dd>
                  <Amount value={cycle.spent} paise />
                </dd>
              </div>
              <div>
                <dt className="text-xs text-muted">Credits</dt>
                <dd>
                  <Amount value={cycle.credits} paise />
                </dd>
              </div>
            </dl>
            <div className="flex flex-col items-end gap-1.5">
              <Badge tone={left <= 3 ? "warn" : "neutral"}>
                {left === 0 ? "Statement today" : `${left} day${left === 1 ? "" : "s"} to statement`}
              </Badge>
              {cycle.transactions > 0 && (
                <Link className="text-xs text-accent hover:underline" to={cycleLink(card.id, cycle)}>
                  {cycle.transactions} transactions · view
                </Link>
              )}
            </div>
          </div>
          <PastCycles card={card} />
        </>
      ) : null}
    </Card>
  );
}

/** Credit cards by billing cycle: what the current cycle has added to the bill, and the cycles before. */
export default function CardsPage() {
  const cards = useCards();
  return (
    <>
      <PageHeader
        title="Credit cards"
        subtitle="Outstanding by billing cycle. Bank alerts carry purchases and refunds, so this is what each cycle added to the bill, not the card's balance."
      />
      <QueryBoundary query={cards} skeleton="h-48">
        {(list) =>
          list.length === 0 ? (
            <EmptyState icon={<CreditCard className="size-5" />} title="No credit cards yet">
              Cards appear once a bank alert for one has been read.
            </EmptyState>
          ) : (
            <div className="space-y-4">
              {list.map((c) => (
                <CardPanel key={c.id} card={c} />
              ))}
            </div>
          )
        }
      </QueryBoundary>
    </>
  );
}
