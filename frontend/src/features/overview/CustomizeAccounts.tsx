import { useState } from "react";
import { toast } from "sonner";
import type { Schemas } from "@/api/client";
import { useAccounts } from "@/api/queries/accounts";
import { useOverviewSelection, useSetOverviewAccounts } from "@/api/queries/overview";
import { Button } from "@/components/ui/Button";
import { Card } from "@/components/ui/Card";
import { QueryBoundary } from "@/components/ui/QueryBoundary";
import { accountLabel } from "@/lib/account";
import { groupAccounts, OVERVIEW_KINDS } from "./model";

type Props = { onClose: () => void };

function Picker({
  accounts,
  saved,
  onClose,
}: {
  accounts: Schemas["LedgerAccountOut"][];
  saved: number[] | null;
  onClose: () => void;
}) {
  const save = useSetOverviewAccounts();
  // Until the user has chosen, every account is shown, so every account starts ticked.
  const [checked, setChecked] = useState<ReadonlySet<number>>(new Set(saved ?? accounts.map((a) => a.id)));

  const toggle = (id: number) =>
    setChecked((prev) => {
      const next = new Set(prev);
      if (!next.delete(id)) next.add(id);
      return next;
    });

  const submit = (ids: number[] | null, done: string) =>
    save.mutate(ids, {
      onSuccess: () => {
        toast.success(done);
        onClose();
      },
    });

  return (
    <>
      <div className="space-y-4">
        {groupAccounts(accounts).map((group) => (
          <fieldset key={group.title}>
            <legend className="mb-1.5 text-xs font-medium tracking-wide text-muted uppercase">
              {group.title}
            </legend>
            <ul className="grid grid-cols-1 gap-x-6 gap-y-1 sm:grid-cols-2">
              {group.accounts.map((a) => (
                <li key={a.id}>
                  <label className="flex cursor-pointer items-center gap-2.5 rounded-lg px-2 py-1.5 text-sm hover:bg-surface-2/60">
                    <input
                      type="checkbox"
                      className="size-4 shrink-0 accent-[var(--accent)]"
                      checked={checked.has(a.id)}
                      onChange={() => toggle(a.id)}
                    />
                    <span className="min-w-0">
                      <span className="block truncate">{accountLabel(a)}</span>
                      {a.owner && <span className="block truncate text-xs text-muted">{a.owner}</span>}
                    </span>
                  </label>
                </li>
              ))}
            </ul>
          </fieldset>
        ))}
      </div>
      <div className="mt-4 flex flex-wrap items-center gap-2 border-t border-line pt-4">
        <Button
          variant="primary"
          size="sm"
          loading={save.isPending}
          onClick={() => submit([...checked], "Overview updated")}
        >
          Save
        </Button>
        <Button size="sm" variant="ghost" onClick={onClose}>
          Cancel
        </Button>
        {saved !== null && (
          <Button
            size="sm"
            variant="ghost"
            className="ml-auto"
            disabled={save.isPending}
            onClick={() => submit(null, "Showing every account again")}
          >
            Reset to all accounts
          </Button>
        )}
      </div>
    </>
  );
}

/** Pick the bank accounts, cards and wallets the overview shows and adds up (for every profile). */
export function CustomizeAccounts({ onClose }: Props) {
  const accounts = useAccounts();
  const selection = useOverviewSelection(true);
  return (
    <Card
      title="Choose accounts for the overview"
      subtitle="Only ticked accounts are shown and counted in the totals below. Accounts that appear later aren't added automatically. Net worth always counts everything."
    >
      <QueryBoundary query={accounts} skeleton="h-40">
        {(list) => (
          <QueryBoundary query={selection} skeleton="h-40">
            {({ account_ids }) => (
              <Picker
                accounts={list.filter((a) => OVERVIEW_KINDS.has(a.kind))}
                saved={account_ids}
                onClose={onClose}
              />
            )}
          </QueryBoundary>
        )}
      </QueryBoundary>
    </Card>
  );
}
