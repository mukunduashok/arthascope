import { ExternalLink, MailWarning, RotateCw, X } from "lucide-react";
import { toast } from "sonner";
import { useDismissEmail, useFailedEmails, useRetryFailed } from "@/api/queries/gmail";
import { Button } from "@/components/ui/Button";
import { Card } from "@/components/ui/Card";
import { CardTitle } from "@/components/ui/CardTitle";
import { ErrorState } from "@/components/ui/States";
import { formatDate } from "@/lib/dates";
import { label } from "@/lib/labels";

const TITLE = "Emails that couldn't be read";

/** Emails a parser couldn't read. Their content is never stored, so each links to Gmail. */
export function FailedEmails({ onRetryStarted, syncing }: { onRetryStarted: () => void; syncing: boolean }) {
  const failed = useFailedEmails(syncing);
  const retry = useRetryFailed();
  const dismiss = useDismissEmail();

  if (failed.isError) {
    return (
      <Card
        title={
          <CardTitle icon={MailWarning} iconClassName="text-neg">
            {TITLE}
          </CardTitle>
        }
      >
        <ErrorState error={failed.error} onRetry={() => failed.refetch()} />
      </Card>
    );
  }
  if (!failed.data?.length) return null;

  return (
    <Card
      collapseId="data-failed-emails"
      title={
        <CardTitle icon={MailWarning} iconClassName="text-neg">
          {TITLE} ({failed.data.length})
        </CardTitle>
      }
      subtitle="Open one in Gmail to check it. Dismiss it if it isn't a transaction; if it is, its layout needs a parser update, after which it's re-read automatically."
      action={
        <Button
          size="sm"
          icon={<RotateCw className="size-3.5" />}
          loading={retry.isPending}
          onClick={() =>
            retry.mutate(undefined, {
              onSuccess: () => {
                toast.success("Re-reading failed emails");
                onRetryStarted();
              },
            })
          }
        >
          Retry all
        </Button>
      }
      bodyClassName="px-0 pb-2"
    >
      <ul className="divide-y divide-line border-t border-line">
        {failed.data.map((e) => {
          const busy =
            dismiss.isPending &&
            dismiss.variables.accountId === e.account_id &&
            dismiss.variables.gmailId === e.gmail_id;
          return (
            <li
              key={`${e.account_id}:${e.gmail_id}`}
              className="flex items-start justify-between gap-3 px-5 py-2.5"
            >
              <div className="min-w-0 text-sm">
                <div className="flex flex-wrap items-center gap-x-2">
                  <span className="font-medium">{label(e.source)}</span>
                  <span className="text-xs text-muted">
                    {formatDate(e.received_at)} · {e.account_email}
                  </span>
                </div>
                <div className="text-xs text-muted">{e.reason}</div>
              </div>
              <div className="flex shrink-0 gap-1">
                <a
                  href={e.gmail_url}
                  target="_blank"
                  rel="noreferrer"
                  className="inline-flex h-8 items-center gap-1.5 rounded-lg px-2.5 text-xs font-medium text-accent hover:bg-accent-soft"
                >
                  <ExternalLink className="size-3.5" />
                  Gmail
                </a>
                <Button
                  size="sm"
                  variant="ghost"
                  icon={<X className="size-3.5" />}
                  loading={busy}
                  aria-label="Dismiss: not a transaction"
                  title="Not a transaction: dismiss"
                  onClick={() => dismiss.mutate({ accountId: e.account_id, gmailId: e.gmail_id })}
                >
                  Dismiss
                </Button>
              </div>
            </li>
          );
        })}
      </ul>
    </Card>
  );
}
