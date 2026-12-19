import { Mail, Plus, RefreshCw, Trash2, TriangleAlert } from "lucide-react";
import { useState } from "react";
import { toast } from "sonner";
import type { Schemas } from "@/api/client";
import { usePeople, useSetMailboxOwner } from "@/api/queries/accounts";
import { useDisconnect, useSync } from "@/api/queries/gmail";
import { Badge } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import { Card } from "@/components/ui/Card";
import { EmptyState } from "@/components/ui/States";
import { formatDate, formatRelative } from "@/lib/dates";
import { label } from "@/lib/labels";

const BACKFILL = [
  { days: 90, label: "3 months" },
  { days: 365, label: "1 year" },
  { days: 730, label: "2 years" },
];

function lastSync(account: Schemas["AccountOut"]): string | undefined {
  return account.sync
    .map((s) => s.last_synced_at)
    .filter((t): t is string => Boolean(t))
    .sort()
    .at(-1);
}

type Props = { accounts: Schemas["AccountOut"][]; onSyncStarted: () => void; syncing: boolean };

export function GmailAccounts({ accounts, onSyncStarted, syncing }: Props) {
  const sync = useSync();
  const disconnect = useDisconnect();
  const people = usePeople();
  const setOwner = useSetMailboxOwner();
  const [backfill, setBackfill] = useState(BACKFILL[2]?.days ?? 730);

  const start = (days?: number) =>
    sync.mutate(days, {
      onSuccess: () => {
        toast.success(days ? `Backfill of ${days} days started` : "Sync started");
        onSyncStarted();
      },
    });

  const changeOwner = (a: Schemas["AccountOut"], value: string) =>
    setOwner.mutate(
      { id: a.id, ownerId: value ? Number(value) : null },
      {
        onSuccess: (r) =>
          toast.success(
            `${a.email}: owner saved${r.accounts_assigned ? ` · ${r.accounts_assigned} account(s) assigned` : ""}`,
          ),
      },
    );

  const remove = (a: Schemas["AccountOut"]) => {
    if (!window.confirm(`Disconnect ${a.email}? Data already read from its emails is kept.`)) return;
    disconnect.mutate(a.id, { onSuccess: () => toast.success(`${a.email} disconnected`) });
  };

  return (
    <Card
      title="Gmail accounts"
      collapseId="data-gmail"
      subtitle="Read-only; emails are parsed and dropped, never stored. Syncs every 30 minutes, reading new mail since the last sync (a new account starts with the last 7 days; use Backfill for older mail)."
      action={
        <a
          href="/api/gmail/connect"
          className="inline-flex h-8 items-center gap-1.5 rounded-lg bg-accent px-3 text-xs font-medium text-white hover:opacity-90 dark:text-[#0b0c10]"
        >
          <Plus className="size-3.5" />
          Connect
        </a>
      }
    >
      {accounts.length === 0 ? (
        <EmptyState icon={<Mail className="size-5" />} title="No Gmail account connected">
          Connect one to start reading bank alerts and statements.
        </EmptyState>
      ) : (
        <ul className="divide-y divide-line">
          {accounts.map((a) => {
            const last = lastSync(a);
            const errors = a.sync.filter((s) => s.last_error);
            return (
              <li key={a.id} className="flex flex-wrap items-start justify-between gap-3 py-3 first:pt-0">
                <div className="min-w-0">
                  <div className="flex items-center gap-2">
                    <span className="truncate text-sm font-medium">{a.email}</span>
                    <Badge tone={a.status === "active" ? "pos" : "warn"}>{label(a.status)}</Badge>
                  </div>
                  <div className="mt-0.5 text-xs text-muted">
                    Connected {formatDate(a.connected_at)} ·{" "}
                    {last ? `last sync ${formatRelative(last)}` : "not synced yet"}
                  </div>
                  <label className="mt-1.5 flex items-center gap-2 text-xs text-muted">
                    Mailbox of
                    <select
                      className="field h-7 pl-2 text-xs"
                      value={a.owner_id ?? ""}
                      disabled={!people.data || (setOwner.isPending && setOwner.variables.id === a.id)}
                      onChange={(e) => changeOwner(a, e.target.value)}
                    >
                      <option value="">Not set</option>
                      {people.data?.map((p) => (
                        <option key={p.id} value={p.id}>
                          {p.name}
                        </option>
                      ))}
                    </select>
                  </label>
                  {errors.map((s) => (
                    <div key={s.source} className="mt-1 flex items-start gap-1.5 text-xs text-neg">
                      <TriangleAlert className="mt-px size-3.5 shrink-0" />
                      <span>
                        {label(s.source)}: {s.last_error}
                      </span>
                    </div>
                  ))}
                </div>
                <div className="flex gap-1">
                  {a.status !== "active" && (
                    <a
                      href="/api/gmail/connect"
                      className="inline-flex h-8 items-center rounded-lg px-3 text-xs font-medium text-accent hover:bg-accent-soft"
                    >
                      Reconnect
                    </a>
                  )}
                  <Button
                    variant="danger"
                    size="sm"
                    icon={<Trash2 className="size-3.5" />}
                    loading={disconnect.isPending && disconnect.variables === a.id}
                    onClick={() => remove(a)}
                  >
                    Disconnect
                  </Button>
                </div>
              </li>
            );
          })}
        </ul>
      )}

      <div className="mt-4 flex flex-wrap items-center gap-2 border-t border-line pt-4">
        <Button
          variant="primary"
          size="sm"
          icon={<RefreshCw className={syncing ? "size-3.5 animate-spin" : "size-3.5"} />}
          loading={sync.isPending && sync.variables === undefined}
          disabled={!accounts.length}
          onClick={() => start()}
        >
          {syncing ? "Syncing…" : "Sync now"}
        </Button>
        <span className="ml-auto text-xs text-muted">Backfill</span>
        <select
          className="field h-8 text-xs"
          value={backfill}
          onChange={(e) => setBackfill(Number(e.target.value))}
          aria-label="Backfill period"
        >
          {BACKFILL.map((b) => (
            <option key={b.days} value={b.days}>
              {b.label}
            </option>
          ))}
        </select>
        <Button
          size="sm"
          loading={sync.isPending && sync.variables !== undefined}
          disabled={!accounts.length}
          onClick={() => start(backfill)}
        >
          Backfill
        </Button>
      </div>
    </Card>
  );
}
