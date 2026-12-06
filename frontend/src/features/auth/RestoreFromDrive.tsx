import { CloudDownload } from "lucide-react";
import { useState } from "react";
import { usePrepareRestore, useRestoreBackups, useRestoreStatus } from "@/api/queries/backup";
import { Button } from "@/components/ui/Button";

const MB = 1024 * 1024;

/** The key Google's sign-in left in the address (`/?restore=<key>`), if the owner just came back from it. */
const restoreKey = () => new URLSearchParams(window.location.search).get("restore");

/**
 * On a fresh install only: offers the backups found in the owner's Google Drive. The dashboard downloads and
 * checks the chosen one; applying it is a host command, because the API has no right to replace the database.
 */
export function RestoreFromDrive() {
  const status = useRestoreStatus();
  const key = restoreKey();
  const backups = useRestoreBackups(key);
  const prepare = usePrepareRestore();
  const [chosen, setChosen] = useState("");

  if (!status.data?.available || !status.data.google_configured) return null;

  if (prepare.data) {
    return (
      <div className="space-y-2 rounded-xl border border-line p-3 text-left text-xs">
        <p className="font-medium">Backup downloaded and checked.</p>
        <p className="text-muted">Now run this on the machine that runs ArthaScope, then reload this page:</p>
        <code className="block rounded-lg bg-surface-2 px-2 py-1">{prepare.data.command}</code>
        <p className="text-muted">Your old PIN will work again afterwards.</p>
      </div>
    );
  }

  if (key === null) {
    return (
      <div className="space-y-1 border-t border-line pt-4 text-xs text-muted">
        <p>Moving from another install?</p>
        <a
          href="/api/backup/restore/connect"
          className="inline-flex h-8 items-center gap-1.5 rounded-lg border border-line px-3 text-xs text-fg hover:bg-surface-2"
        >
          <CloudDownload className="size-3.5" />
          Restore from Google Drive
        </a>
        <p>You will sign in to Google; or skip this and set a PIN to start empty.</p>
      </div>
    );
  }

  if (backups.isPending) return <p className="text-xs text-muted">Looking for backups…</p>;
  if (backups.isError) {
    return (
      <p className="text-xs text-neg">
        {backups.error.message}{" "}
        <a href="/api/backup/restore/connect" className="underline">
          Try again
        </a>
      </p>
    );
  }
  if (backups.data.length === 0) {
    return <p className="text-xs text-muted">No ArthaScope backups were found in that Google account.</p>;
  }
  return (
    <div className="space-y-2 rounded-xl border border-line p-3 text-left text-xs">
      <p className="font-medium">Choose a backup to restore</p>
      <select
        className="field w-full"
        value={chosen}
        onChange={(e) => setChosen(e.target.value)}
        aria-label="Backup to restore"
      >
        <option value="">Select…</option>
        {backups.data.map((b) => (
          <option key={b.id} value={b.id}>
            {new Date(b.created).toLocaleString()} · {(b.size / MB).toFixed(1)} MB
          </option>
        ))}
      </select>
      <Button
        className="w-full"
        variant="primary"
        disabled={!chosen}
        loading={prepare.isPending}
        onClick={() => prepare.mutate({ session: key, backup_id: chosen })}
      >
        Download and check
      </Button>
      {prepare.isError && <p className="text-neg">{prepare.error.message}</p>}
    </div>
  );
}
