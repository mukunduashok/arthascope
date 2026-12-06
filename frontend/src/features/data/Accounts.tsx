import { Users } from "lucide-react";
import { useMemo, useState } from "react";
import { toast } from "sonner";
import type { Schemas } from "@/api/client";
import {
  useAccounts,
  useMergeAccount,
  usePeople,
  useSetDebitCardNickname,
  useUpdateAccount,
  useUpdatePerson,
} from "@/api/queries/accounts";
import { Badge } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import { Card } from "@/components/ui/Card";
import { CardTitle } from "@/components/ui/CardTitle";
import { QueryBoundary } from "@/components/ui/QueryBoundary";
import { EmptyState } from "@/components/ui/States";
import { AccountsTable } from "./AccountsTable";
import { ALL_OWNERS, groupAccounts, UNASSIGNED } from "./accountGroups";

// "self" is whoever is marked as primary, so it isn't offered here.
const RELATIONS: Record<Exclude<Schemas["Relation"], "self">, string> = {
  spouse: "Spouse",
  child: "Child",
  parent: "Parent",
  sibling: "Sibling",
  other: "Other",
};

function People({ people }: { people: Schemas["PersonOut"][] }) {
  const update = useUpdatePerson();
  const save = (id: number, body: Schemas["PersonUpdate"], done: string) =>
    update.mutate({ id, ...body }, { onSuccess: () => toast.success(done) });

  return (
    <ul className="mb-4 divide-y divide-line rounded-xl border border-line">
      {people.map((p) => (
        <li key={p.id} className="flex flex-wrap items-center justify-between gap-2 px-3 py-2 text-sm">
          <span className="flex min-w-0 items-center gap-2">
            <span className="truncate font-medium">{p.name}</span>
            {p.is_primary && <Badge tone="accent">You</Badge>}
          </span>
          {!p.is_primary && (
            <span className="flex items-center gap-2">
              <select
                className="field h-8 text-xs"
                value={p.relation}
                aria-label={`${p.name}'s relation to you`}
                onChange={(e) =>
                  save(
                    p.id,
                    { relation: e.target.value as Schemas["PersonUpdate"]["relation"] },
                    `${p.name}: ${e.target.value}`,
                  )
                }
              >
                {Object.entries(RELATIONS).map(([relation, text]) => (
                  <option key={relation} value={relation}>
                    {text}
                  </option>
                ))}
                {p.relation === "self" && <option value="self">Self</option>}
              </select>
              <Button
                size="sm"
                variant="ghost"
                onClick={() => save(p.id, { is_primary: true }, `${p.name} is you`)}
              >
                This is me
              </Button>
            </span>
          )}
        </li>
      ))}
    </ul>
  );
}

function AccountsPanel({
  accounts,
  people,
}: {
  accounts: Schemas["LedgerAccountOut"][];
  people: Schemas["PersonOut"][];
}) {
  const update = useUpdateAccount();
  const setCardNickname = useSetDebitCardNickname();
  const merge = useMergeAccount();
  const [ownerFilter, setOwnerFilter] = useState(ALL_OWNERS);
  // Groups start folded; the user opens the ones they want.
  const [expanded, setExpanded] = useState<ReadonlySet<string>>(new Set());

  const groups = useMemo(() => groupAccounts(accounts, ownerFilter), [accounts, ownerFilter]);
  const collapsed = useMemo(
    () => new Set(groups.map((g) => g.kind).filter((kind) => !expanded.has(kind))),
    [groups, expanded],
  );

  const toggle = (kind: string) =>
    setExpanded((prev) => {
      const next = new Set(prev);
      if (!next.delete(kind)) next.add(kind);
      return next;
    });
  const allCollapsed = groups.length > 0 && collapsed.size === groups.length;
  const shownCount = groups.reduce((n, g) => n + g.rows.length, 0);

  const saveAccount = (a: Schemas["LedgerAccountOut"], body: Schemas["AccountUpdate"]) =>
    update.mutate(
      { id: a.id, ...body },
      { onSuccess: () => toast.success(`${a.nickname ?? a.name} updated`) },
    );

  const saveCardNickname = (a: Schemas["LedgerAccountOut"], suffix: string, nickname: string | null) =>
    setCardNickname.mutate(
      { id: a.id, suffix, nickname },
      { onSuccess: () => toast.success(`Debit card ••${suffix} updated`) },
    );

  const mergeInto = (a: Schemas["LedgerAccountOut"], target: Schemas["LedgerAccountOut"]) => {
    if (!window.confirm(`Move everything of ${a.name} into ${target.name} and remove ${a.name}?`)) return;
    merge.mutate(
      { id: a.id, targetId: target.id },
      { onSuccess: () => toast.success(`Merged into ${target.name}`) },
    );
  };

  return (
    <>
      <div className="px-5">{people.length ? <People people={people} /> : null}</div>
      {accounts.length === 0 ? (
        <EmptyState icon={<Users className="size-5" />} title="No accounts yet" />
      ) : (
        <>
          <div className="flex flex-wrap items-center justify-between gap-2 px-5 pb-3">
            <div className="flex items-center gap-2">
              <select
                className="field h-8 text-xs"
                value={ownerFilter}
                aria-label="Filter accounts by owner"
                onChange={(e) => setOwnerFilter(e.target.value)}
              >
                <option value={ALL_OWNERS}>All owners</option>
                {people.map((p) => (
                  <option key={p.id} value={p.id}>
                    {p.name}
                  </option>
                ))}
                <option value={UNASSIGNED}>Unassigned</option>
              </select>
              <span className="text-xs text-muted">
                {shownCount} of {accounts.length} accounts
              </span>
            </div>
            <Button
              size="sm"
              variant="ghost"
              disabled={groups.length === 0}
              onClick={() => setExpanded(allCollapsed ? new Set(groups.map((g) => g.kind)) : new Set())}
            >
              {allCollapsed ? "Expand all" : "Collapse all"}
            </Button>
          </div>
          {groups.length === 0 ? (
            <EmptyState icon={<Users className="size-5" />} title="No accounts for this owner" />
          ) : (
            <AccountsTable
              groups={groups}
              collapsed={collapsed}
              people={people}
              onToggle={toggle}
              onChangeOwner={(a, value) => saveAccount(a, { owner_id: value ? Number(value) : null })}
              onNickname={(a, nickname) => saveAccount(a, { nickname })}
              onStatementDay={(a, day) => saveAccount(a, { statement_day: day })}
              onCardNickname={saveCardNickname}
              onMerge={mergeInto}
              savingId={update.isPending ? update.variables.id : undefined}
              merging={merge.isPending}
            />
          )}
        </>
      )}
    </>
  );
}

/** Who owns each account (for the net worth split), and fixing accounts that were created twice. */
export function Accounts() {
  const accounts = useAccounts();
  const people = usePeople();

  return (
    <Card
      title={<CardTitle icon={Users}>Accounts &amp; owners</CardTitle>}
      collapseId="data-accounts"
      subtitle="Click a bank account or card name to give it a nickname. Mutual funds and demats get their owner from the statement's PAN. Set each Gmail account's owner above to fill in bank accounts at once."
      bodyClassName="px-0 pb-2"
    >
      <QueryBoundary query={accounts} skeleton="mx-5 h-40">
        {(accountList) => (
          <QueryBoundary query={people} skeleton="mx-5 h-40">
            {(personList) => <AccountsPanel accounts={accountList} people={personList} />}
          </QueryBoundary>
        )}
      </QueryBoundary>
    </Card>
  );
}
