import { Ban, Pencil, Repeat, StickyNote, Trash2 } from "lucide-react";
import { useState } from "react";
import { toast } from "sonner";
import type { Schemas } from "@/api/client";
import { useDeleteTransaction, useSetExcluded } from "@/api/queries/transactions";
import { Money } from "@/components/ui/Money";
import { formFrom, nextDueAfter } from "@/features/spending/model";
import { RecurringForm } from "@/features/spending/RecurringForm";
import { cn } from "@/lib/cn";
import { label } from "@/lib/labels";
import { CategorySelect } from "./CategorySelect";
import { MerchantNameEditor } from "./MerchantNameEditor";
import { NoteEditor } from "./NoteEditor";

type Props = {
  txn: Schemas["TransactionOut"];
  groups: [Schemas["CategoryKind"], Schemas["CategoryOut"][]][];
};

export function TransactionRow({ txn: t, groups }: Props) {
  const [editing, setEditing] = useState(false);
  const [renaming, setRenaming] = useState(false);
  const [repeating, setRepeating] = useState(false);
  const remove = useDeleteTransaction();
  const setExcluded = useSetExcluded();
  const notCounted = Number(t.amount) < 0 ? "Not an expense" : "Not income";
  const title = t.merchant ?? t.description;
  return (
    <li className="grid grid-cols-[minmax(0,1fr)_auto] items-center gap-x-4 gap-y-2 px-4 py-3 hover:bg-surface-2/40 xl:grid-cols-[minmax(0,1fr)_11rem_19rem_7rem]">
      <div className="min-w-0">
        {renaming ? (
          <MerchantNameEditor id={t.id} current={title} onDone={() => setRenaming(false)} />
        ) : (
          <div className="flex items-center gap-1">
            <div className="truncate text-sm font-medium" title={t.description}>
              {title}
            </div>
            <button
              type="button"
              onClick={() => setRenaming(true)}
              className="inline-flex size-6 shrink-0 cursor-pointer items-center justify-center rounded-md text-muted hover:bg-surface-2 hover:text-fg"
              aria-label={`Rename ${title}`}
              title="Rename this merchant"
            >
              <Pencil className="size-3" />
            </button>
          </div>
        )}
        <div className="truncate text-xs text-muted">
          {t.merchant ? t.description : null}
          <span className="xl:hidden">
            {t.merchant ? " · " : ""}
            {t.account}
          </span>
          {t.payment_method && <span className="uppercase"> · {label(t.payment_method)}</span>}
          {t.excluded && <span className="font-medium text-accent"> · {notCounted}</span>}
        </div>
      </div>
      <div className="hidden truncate text-xs text-muted xl:block" title={t.account}>
        {t.account}
      </div>
      <div className="order-last col-span-2 flex items-center gap-1.5 xl:order-none xl:col-span-1">
        <CategorySelect txn={t} groups={groups} />
        <button
          type="button"
          onClick={() => setExcluded.mutate({ id: t.id, excluded: !t.excluded })}
          disabled={setExcluded.isPending}
          className={cn(
            "inline-flex size-8 shrink-0 cursor-pointer items-center justify-center rounded-lg hover:bg-surface-2 disabled:cursor-not-allowed disabled:opacity-50",
            t.excluded ? "text-accent" : "text-muted",
          )}
          aria-label={t.excluded ? `Count ${title} again` : `Mark ${title} as ${notCounted.toLowerCase()}`}
          aria-pressed={t.excluded}
          title={
            t.excluded ? `${notCounted}: click to count it again` : `Mark as ${notCounted.toLowerCase()}`
          }
        >
          <Ban className="size-4" />
        </button>
        <button
          type="button"
          onClick={() => {
            setRepeating((open) => !open);
            setEditing(false);
          }}
          className="inline-flex size-8 shrink-0 cursor-pointer items-center justify-center rounded-lg text-muted hover:bg-surface-2"
          aria-label={`Add ${title} as a regular payment`}
          aria-expanded={repeating}
          title="Add as a regular payment"
        >
          <Repeat className="size-4" />
        </button>
        <button
          type="button"
          onClick={() => {
            setEditing((open) => !open);
            setRepeating(false);
          }}
          className={cn(
            "inline-flex size-8 shrink-0 cursor-pointer items-center justify-center rounded-lg hover:bg-surface-2",
            t.notes ? "text-accent" : "text-muted",
          )}
          aria-label={t.notes ? `Edit note on ${t.description}` : `Add a note to ${t.description}`}
          aria-expanded={editing}
          title={t.notes ? "Edit note" : "Add a note"}
        >
          <StickyNote className="size-4" />
        </button>
        <button
          type="button"
          onClick={() => {
            if (
              window.confirm(
                `Delete "${title}"? It leaves every list and report, and a sync won't bring it back.`,
              )
            )
              remove.mutate(t.id, { onSuccess: () => toast.success("Transaction deleted") });
          }}
          disabled={remove.isPending}
          className="inline-flex size-8 shrink-0 cursor-pointer items-center justify-center rounded-lg text-muted hover:bg-neg/10 hover:text-neg disabled:cursor-not-allowed disabled:opacity-50"
          aria-label={`Delete ${title}`}
          title="Delete this transaction"
        >
          <Trash2 className="size-4" />
        </button>
      </div>
      <Money value={t.amount} paise className="text-right text-sm font-medium" />
      {repeating && (
        <div className="order-last col-span-2 xl:col-span-4">
          <RecurringForm
            initial={formFrom({
              name: title,
              amount: t.amount,
              frequency: "monthly",
              due_on: nextDueAfter(t.occurred_on, "monthly"),
              category_id: groups.flatMap(([, cs]) => cs).find((c) => c.name === t.category)?.id,
            })}
            paidOn={t.occurred_on}
            onDone={() => setRepeating(false)}
          />
        </div>
      )}
      {editing ? (
        <div className="order-last col-span-2 xl:col-span-4">
          <NoteEditor id={t.id} notes={t.notes} onDone={() => setEditing(false)} />
        </div>
      ) : (
        t.notes && (
          <p className="order-last col-span-2 text-xs whitespace-pre-line text-muted italic xl:col-span-4">
            {t.notes}
          </p>
        )
      )}
    </li>
  );
}
