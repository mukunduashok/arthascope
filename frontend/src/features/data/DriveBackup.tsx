import { CloudUpload, Link2Off, TriangleAlert } from "lucide-react";
import { toast } from "sonner";
import { useBackupStatus, useDisconnectBackup, useRunBackup } from "@/api/queries/backup";
import { Badge } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import { Card } from "@/components/ui/Card";
import { CardTitle } from "@/components/ui/CardTitle";
import { QueryBoundary } from "@/components/ui/QueryBoundary";
import { formatRelative } from "@/lib/format";

/** Daily encrypted backup of the database to a hidden app folder in the owner's Google Drive. */
export function DriveBackup() {
  const status = useBackupStatus();
  const run = useRunBackup();
  const disconnect = useDisconnectBackup();

  return (
    <Card
      collapseId="data-backup"
      title={
        <CardTitle
          icon={status.data?.warning ? TriangleAlert : CloudUpload}
          iconClassName={status.data?.warning ? "text-warn" : "text-muted"}
        >
          Backup to Google Drive
        </CardTitle>
      }
      subtitle="A full database backup, encrypted with your ARTHASCOPE_ENCRYPTION_KEY, once a day. Kept in a hidden folder only this app can see: the last 7 days, 4 weeks and 6 months."
    >
      <QueryBoundary query={status} skeleton="h-24">
        {(s) =>
          !s.connected ? (
            <div className="space-y-3 text-sm">
              <p className="text-muted">
                Not connected. Choose the Google account that should hold the backups (your first Gmail
                account is suggested). If Google refuses, add this redirect URI to the OAuth client in Google
                Cloud and enable the Drive API:
              </p>
              <code className="block break-all rounded-lg bg-surface-2 px-2 py-1 text-xs">
                {s.redirect_uri}
              </code>
              <a
                href="/api/backup/connect"
                className="inline-flex h-8 items-center gap-1.5 rounded-lg bg-accent px-3 text-xs font-medium text-white hover:opacity-90 dark:text-[#0b0c10]"
              >
                <CloudUpload className="size-3.5" />
                Connect Google Drive
              </a>
            </div>
          ) : (
            <div className="space-y-3 text-sm">
              <div className="flex flex-wrap items-center gap-2">
                <span>{s.email}</span>
                {s.last_success_at ? (
                  <Badge tone="pos">Last backup {formatRelative(s.last_success_at)}</Badge>
                ) : (
                  <Badge tone="neutral">First backup pending</Badge>
                )}
                {s.requested && <Badge tone="accent">Backing up…</Badge>}
              </div>
              {s.warning && (
                <p className="flex items-start gap-2 rounded-lg bg-warn/10 p-2 text-xs text-warn">
                  <TriangleAlert className="mt-0.5 size-3.5 shrink-0" />
                  {s.warning}
                </p>
              )}
              <p className="text-xs text-muted">
                {s.kept} backup{s.kept === 1 ? "" : "s"} in Drive
                {s.newest ? ` · newest ${s.newest}` : ""}. To restore on a new install, open the dashboard
                there: the first screen offers “Restore from Google Drive”.
              </p>
              <div className="flex flex-wrap gap-2">
                <Button
                  size="sm"
                  icon={<CloudUpload className="size-3.5" />}
                  loading={run.isPending}
                  disabled={s.requested}
                  onClick={() =>
                    run.mutate(undefined, { onSuccess: () => toast.success("Backup requested") })
                  }
                >
                  Back up now
                </Button>
                <a
                  href="/api/backup/connect"
                  className="inline-flex h-8 items-center rounded-lg border border-line px-3 text-xs hover:bg-surface-2"
                >
                  Use another account
                </a>
                <Button
                  size="sm"
                  variant="ghost"
                  icon={<Link2Off className="size-3.5" />}
                  loading={disconnect.isPending}
                  onClick={() =>
                    window.confirm("Stop backing up? Backups already in Drive stay there.") &&
                    disconnect.mutate()
                  }
                >
                  Disconnect
                </Button>
              </div>
            </div>
          )
        }
      </QueryBoundary>
    </Card>
  );
}
