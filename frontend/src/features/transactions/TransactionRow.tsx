import { Pencil, StickyNote } from "lucide-react";
import { useState } from "react";
import type { Schemas } from "@/api/client";
import { Money } from "@/components/ui/Money";
import { cn } from "@/lib/cn";
import { label } from "@/lib/format";
import { CategorySelect } from "./CategorySelect";
import { MerchantNameEditor } from "./MerchantNameEditor";
import { NoteEditor } from "./NoteEditor";

type Props = {
  txn: Schemas["TransactionOut"];
  groups: [Schemas["CategoryKind"], Schemas["CategoryOut"][]][];
  applyToMerchant: boolean;
};

export function TransactionRow({ txn: t, groups, applyToMerchant }: Props) {
  const [editing, setEditing] = useState(false);
  const [renaming, setRenaming] = useState(false);
  const title = t.merchant ?? t.description;
  return (
    <li className="grid grid-cols-[minmax(0,1fr)_auto] items-center gap-x-4 gap-y-2 px-4 py-3 hover:bg-surface-2/40 xl:grid-cols-[minmax(0,1fr)_12rem_11rem_7rem]">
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
        </div>
      </div>
      <div className="hidden truncate text-xs text-muted xl:block" title={t.account}>
        {t.account}
      </div>
      <div className="order-last col-span-2 flex items-center gap-1.5 xl:order-none xl:col-span-1">
        <CategorySelect txn={t} groups={groups} applyToMerchant={applyToMerchant} />
        <button
          type="button"
          onClick={() => setEditing((open) => !open)}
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
      </div>
      <Money value={t.amount} paise className="text-right text-sm font-medium" />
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
