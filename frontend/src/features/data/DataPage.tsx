import { useQueryClient } from "@tanstack/react-query";
import { useEffect, useRef } from "react";
import { useSearchParams } from "react-router";
import { toast } from "sonner";
import { invalidate, keys } from "@/api/keys";
import { useGmailStatus } from "@/api/queries/gmail";
import { PageHeader } from "@/components/layout/PageHeader";
import { QueryBoundary } from "@/components/ui/QueryBoundary";
import { usePollingWindow } from "@/lib/usePollingWindow";
import { Accounts } from "./Accounts";
import { DriveBackup } from "./DriveBackup";
import { FailedEmails } from "./FailedEmails";
import { GmailAccounts } from "./GmailAccounts";
import { Imports } from "./Imports";
import { Passwords } from "./Passwords";
import { Security } from "./Security";
import { SourcesTable } from "./SourcesTable";
import { Tags } from "./Tags";

// After starting a sync, ask the server about it this long even if it hasn't reported running yet.
const START_GRACE_MS = 10_000;

// What a sync can change.
const SYNC_DEPENDENTS = [
  keys.transactions,
  keys.transactionSummaries,
  keys.overview,
  keys.spending,
  keys.networth,
  keys.accounts,
  keys.cards,
  keys.categories,
  keys.failedEmails,
];

export default function DataPage() {
  const [params, setParams] = useSearchParams();
  // Syncs run in the background on the server, which reports when one is running.
  const { active: justStarted, start: startPolling } = usePollingWindow(START_GRACE_MS);
  const status = useGmailStatus(justStarted);
  const syncing = status.data?.syncing ?? false;

  // Show what the sync brought in once it is over.
  const client = useQueryClient();
  const busy = syncing || justStarted;
  const wasBusy = useRef(false);
  useEffect(() => {
    if (wasBusy.current && !busy) void invalidate(client, SYNC_DEPENDENTS);
    wasBusy.current = busy;
  }, [busy, client]);

  // Back from Google's consent screen (see the API's OAuth callback).
  const connected = params.get("connected");
  useEffect(() => {
    if (!connected) return;
    toast.success(`${connected} connected · first sync running`);
    setParams({}, { replace: true });
    startPolling();
  }, [connected, setParams, startPolling]);

  // Back from Google's consent screen for the Drive backup.
  const drive = params.get("drive");
  useEffect(() => {
    if (!drive) return;
    toast.success(`Drive backups will go to ${drive} · the first one is on its way`);
    setParams({}, { replace: true });
    void client.invalidateQueries({ queryKey: keys.backup });
  }, [drive, setParams, client]);

  return (
    <>
      <PageHeader title="Data" subtitle="Where your numbers come from" />
      <QueryBoundary query={status} skeleton="h-96">
        {({ accounts, sources }) => (
          <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
            <GmailAccounts accounts={accounts} onSyncStarted={startPolling} syncing={syncing} />
            <Passwords
              // Sources that already use passwords first: they're the ones you'd add another one for.
              sources={sources
                .toSorted((a, b) => Number(b.has_password) - Number(a.has_password))
                .map((s) => s.name)}
            />
            <div className="lg:col-span-2">
              <SourcesTable sources={sources} />
            </div>
            <div className="empty:hidden lg:col-span-2">
              <FailedEmails onRetryStarted={startPolling} syncing={syncing} />
            </div>
            <div className="lg:col-span-2">
              <Accounts />
            </div>
            <div className="lg:col-span-2">
              <Tags />
            </div>
            <div className="lg:col-span-2">
              <Imports sources={sources} />
            </div>
            <div className="lg:col-span-2">
              <DriveBackup />
            </div>
            <div className="lg:col-span-2">
              <Security />
            </div>
          </div>
        )}
      </QueryBoundary>
    </>
  );
}
