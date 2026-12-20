import { Link } from "react-router";
import { useRecurring } from "@/api/queries/recurring";
import { Amount, Money } from "@/components/ui/Money";
import { QueryBoundary } from "@/components/ui/QueryBoundary";
import { DoneButton } from "@/features/spending/DoneButton";
import { dueClass, dueIn, frequencyLabel } from "@/features/spending/model";
import { formatDate } from "@/lib/dates";
import { toNumber } from "@/lib/format";

const DAYS = 30;

/** Regular payments and income due in the next 30 days or overdue; totals count a weekly one each time it is due. */
export function DueSoon() {
  const recurring = useRecurring();
  return (
    <QueryBoundary query={recurring} skeleton="h-24">
      {(data) => {
        const soon = data.entries.filter((e) => e.days_until <= DAYS);
        if (soon.length === 0) {
          return (
            <p className="text-sm text-muted">
              Nothing due in the next {DAYS} days.{" "}
              <Link to="/spending" className="text-accent hover:underline">
                {data.entries.length === 0 ? "Add regular payments" : "See all regular payments"}
              </Link>
            </p>
          );
        }
        return (
          <div className="rounded-2xl border border-line bg-surface px-4 py-2">
            <ul className="divide-y divide-line">
              {soon.map((e) => (
                <li key={e.id} className="flex items-center justify-between gap-3 py-2">
                  <div className="min-w-0">
                    <div className="truncate text-sm font-medium">{e.name}</div>
                    <div className="truncate text-xs text-muted">
                      {[frequencyLabel(e.frequency), e.category, formatDate(e.due_on)]
                        .filter(Boolean)
                        .join(" · ")}
                    </div>
                  </div>
                  <div className="flex shrink-0 items-center gap-1">
                    <div className="mr-1 text-right">
                      <Money value={e.amount} className="text-sm font-medium" />
                      <div className={dueClass(e.days_until)}>{dueIn(e.days_until)}</div>
                    </div>
                    <DoneButton entry={e} />
                  </div>
                </li>
              ))}
            </ul>
            <div className="flex flex-wrap items-center justify-between gap-2 border-t border-line py-2 text-xs text-muted">
              <span>
                To pay: <Amount value={data.due_soon_out} className="font-medium text-fg" />
                {toNumber(data.due_soon_in) > 0 && (
                  <>
                    {" "}
                    · to receive: <Amount value={data.due_soon_in} className="font-medium text-pos" />
                  </>
                )}
              </span>
              <Link to="/spending" className="text-accent hover:underline">
                All regular payments
              </Link>
            </div>
          </div>
        );
      }}
    </QueryBoundary>
  );
}
