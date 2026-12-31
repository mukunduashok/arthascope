import { Ban, Ellipsis, Pencil, Repeat, StickyNote, Tag, Trash2 } from "lucide-react";
import { useState } from "react";
import { toast } from "sonner";
import type { Schemas } from "@/api/client";
import { useDeleteTransaction, useSetExcluded } from "@/api/queries/transactions";
import { Badge } from "@/components/ui/Badge";
import { Menu, type MenuItem } from "@/components/ui/Menu";
import { Money } from "@/components/ui/Money";
import { formFrom, nextDueAfter } from "@/features/spending/model";
import { RecurringForm } from "@/features/spending/RecurringForm";
import { formatTime } from "@/lib/dates";
import { label } from "@/lib/labels";
import { CategorySelect } from "./CategorySelect";
import { MerchantNameEditor } from "./MerchantNameEditor";
import { NoteEditor } from "./NoteEditor";
import { TagPicker } from "./TagPicker";

type Props = {
  txn: Schemas["TransactionOut"];
  groups: [Schemas["CategoryKind"], Schemas["CategoryOut"][]][];
};

/** What the row's menu opened under (or, for a rename, in place of) the row. */
type Panel = "tags" | "note" | "repeat" | "rename";

const ICON = "size-4 text-muted";

export function TransactionRow({ txn: t, groups }: Props) {
  const [panel, setPanel] = useState<Panel | null>(null);
  const remove = useDeleteTransaction();
  const setExcluded = useSetExcluded();
  const notCounted = Number(t.amount) < 0 ? "Not an expense" : "Not income";
  const title = t.merchant ?? t.description;
  const close = () => setPanel(null);

  const actions: MenuItem[] = [
    {
      label: t.tags.length ? "Edit tags" : "Add tags",
      icon: <Tag className={ICON} />,
      onSelect: () => setPanel("tags"),
    },
    {
      label: t.notes ? "Edit note" : "Add a note",
      icon: <StickyNote className={ICON} />,
      onSelect: () => setPanel("note"),
    },
    {
      label: t.excluded ? "Count it again" : `Mark as ${notCounted.toLowerCase()}`,
      icon: <Ban className={ICON} />,
      onSelect: () => setExcluded.mutate({ id: t.id, excluded: !t.excluded }),
    },
    {
      label: "Add as a regular payment",
      icon: <Repeat className={ICON} />,
      onSelect: () => setPanel("repeat"),
    },
    { label: "Rename merchant", icon: <Pencil className={ICON} />, onSelect: () => setPanel("rename") },
    {
      label: "Delete",
      icon: <Trash2 className="size-4" />,
      danger: true,
      onSelect: () => {
        if (
          window.confirm(
            `Delete "${title}"? It leaves every list and report, and a sync won't bring it back.`,
          )
        )
          remove.mutate(t.id, { onSuccess: () => toast.success("Transaction deleted") });
      },
    },
  ];

  return (
    <li className="grid grid-cols-[minmax(0,1fr)_auto] items-center gap-x-4 gap-y-2 px-4 py-3 hover:bg-surface-2/40 xl:grid-cols-[minmax(0,1fr)_11rem_15rem_7rem]">
      <div className="min-w-0">
        {panel === "rename" ? (
          <MerchantNameEditor id={t.id} current={title} onDone={close} />
        ) : (
          <div className="truncate text-sm font-medium" title={t.description}>
            {title}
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
        {t.tags.length > 0 && (
          <ul className="mt-1 flex flex-wrap gap-1" aria-label="Tags">
            {t.tags.map((tag) => (
              <li key={tag.id}>
                <Badge tone="accent">#{tag.name}</Badge>
              </li>
            ))}
          </ul>
        )}
      </div>
      <div className="hidden truncate text-xs text-muted xl:block" title={t.account}>
        {t.account}
      </div>
      <div className="order-last col-span-2 flex items-center gap-1.5 xl:order-none xl:col-span-1">
        <CategorySelect txn={t} groups={groups} />
        <Menu
          label={`Actions for ${title}`}
          items={actions}
          disabled={remove.isPending || setExcluded.isPending}
          className="inline-flex size-8 items-center justify-center rounded-lg text-muted hover:bg-surface-2 hover:text-fg"
        >
          <Ellipsis className="size-4" />
        </Menu>
      </div>
      <div className="text-right">
        <Money value={t.amount} paise className="text-sm font-medium" />
        {t.occurred_at && <div className="num text-[11px] text-muted">{formatTime(t.occurred_at)}</div>}
      </div>
      {panel === "tags" && (
        <div className="order-last col-span-2 xl:col-span-4">
          <TagPicker txn={t} onDone={close} />
        </div>
      )}
      {panel === "repeat" && (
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
            onDone={close}
          />
        </div>
      )}
      {panel === "note" ? (
        <div className="order-last col-span-2 xl:col-span-4">
          <NoteEditor id={t.id} notes={t.notes} onDone={close} />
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
