import { Pencil, Plus, Repeat, Trash2 } from "lucide-react";
import { useState } from "react";
import { toast } from "sonner";
import type { Schemas } from "@/api/client";
import { useDeleteRecurring, useRecurring } from "@/api/queries/recurring";
import { Button } from "@/components/ui/Button";
import { Card } from "@/components/ui/Card";
import { Amount, Money } from "@/components/ui/Money";
import { QueryBoundary } from "@/components/ui/QueryBoundary";
import { EmptyState } from "@/components/ui/States";
import { daysAgo, formatDate } from "@/lib/dates";
import { toNumber } from "@/lib/format";
import { useCardOpen } from "@/lib/openCards";
import { DoneButton } from "./DoneButton";
import { dueClass, dueIn, type EntryForm, formFrom, frequencyLabel } from "./model";
import { RecurringForm } from "./RecurringForm";

type Entry = Schemas["RecurringOut"];

/** A payments total, with income beside it when there is any. */
function Total({ label, out, income }: { label: string; out: string; income: string }) {
  return (
    <div>
      <dt className="text-xs text-muted">{label}</dt>
      <dd className="text-sm">
        <Amount value={out} className="font-medium" /> out
        {toNumber(income) > 0 && (
          <span className="text-xs text-muted">
            {" "}
            · <Amount value={income} className="font-medium text-pos" /> in
          </span>
        )}
      </dd>
    </div>
  );
}

function Row({ entry: e }: { entry: Entry }) {
  const [editing, setEditing] = useState(false);
  const remove = useDeleteRecurring();
  if (editing) {
    return (
      <li className="py-2.5">
        <RecurringForm id={e.id} initial={formFrom(e)} onDone={() => setEditing(false)} />
      </li>
    );
  }
  return (
    <li className="flex items-center justify-between gap-3 py-2.5">
      <div className="min-w-0">
        <div className="truncate text-sm font-medium">{e.name}</div>
        <div className="truncate text-xs text-muted">
          {[frequencyLabel(e.frequency), e.category, `due ${formatDate(e.due_on)}`]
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
        <Button
          size="icon"
          variant="ghost"
          aria-label={`Change ${e.name}`}
          title="Change"
          onClick={() => setEditing(true)}
        >
          <Pencil className="size-4" />
        </Button>
        <Button
          size="icon"
          variant="danger"
          aria-label={`Remove ${e.name}`}
          title="Remove, e.g. when it has ended"
          loading={remove.isPending}
          onClick={() => {
            if (window.confirm(`Remove "${e.name}" from regular payments?`))
              remove.mutate(e.id, { onSuccess: () => toast.success("Removed from regular payments") });
          }}
        >
          {!remove.isPending && <Trash2 className="size-4" />}
        </Button>
      </div>
    </li>
  );
}

const CARD_ID = "spending-recurring";

/** Payments and income you expect again, entered by hand or from a transaction. The same for every profile. */
export function RecurringPayments() {
  const recurring = useRecurring();
  const [adding, setAdding] = useState(false);
  const [open, toggleOpen] = useCardOpen(CARD_ID);
  const blank: EntryForm = {
    name: "",
    direction: "payment",
    amount: "",
    frequency: "monthly",
    due_on: daysAgo(0),
    category_id: "",
  };
  return (
    <Card
      title="Regular payments"
      collapseId={CARD_ID}
      subtitle="Payments and income you expect again. Mark one done when paid; until then a passed due date shows as overdue."
      action={
        !adding && (
          <Button
            size="sm"
            icon={<Plus className="size-4" />}
            onClick={() => {
              setAdding(true);
              if (!open) toggleOpen(); // the form is in the body, hidden while the card is folded
            }}
          >
            Add
          </Button>
        )
      }
    >
      {adding && (
        <div className="mb-3">
          <RecurringForm initial={blank} onDone={() => setAdding(false)} />
        </div>
      )}
      <QueryBoundary query={recurring} skeleton="h-40">
        {(data) =>
          data.entries.length === 0 ? (
            adding ? null : (
              <EmptyState icon={<Repeat className="size-5" />} title="No regular payments yet">
                Add one here, or from a transaction with its repeat button.
              </EmptyState>
            )
          ) : (
            <>
              <dl className="grid gap-3 sm:grid-cols-3">
                <Total
                  label="Still due this month"
                  out={data.pending_month_out}
                  income={data.pending_month_in}
                />
                <Total
                  label={`Still due in ${new Date().getFullYear()}`}
                  out={data.pending_year_out}
                  income={data.pending_year_in}
                />
                <Total label="Average a month" out={data.monthly_out} income={data.monthly_in} />
              </dl>
              <p className="mt-1 text-xs text-muted">
                "Still due" counts every due date not marked done, overdue ones included. The average spreads
                each entry over a month (a yearly ₹12,000 is ₹1,000 a month).
              </p>
              <ul className="mt-1 divide-y divide-line">
                {data.entries.map((e) => (
                  <Row key={e.id} entry={e} />
                ))}
              </ul>
            </>
          )
        }
      </QueryBoundary>
    </Card>
  );
}
