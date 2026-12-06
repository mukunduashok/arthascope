import { KeyRound, Pencil, Plus, X } from "lucide-react";
import { type FormEvent, useState } from "react";
import { toast } from "sonner";
import { entriesOf, type Schemas } from "@/api/client";
import { useUpdateSource } from "@/api/queries/gmail";
import { Badge, type Tone } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import { Card } from "@/components/ui/Card";
import { Switch } from "@/components/ui/Switch";
import { label } from "@/lib/format";

const STATUS_TONE: Record<Schemas["EmailStatus"], Tone> = {
  parsed: "pos",
  failed: "neg",
  needs_password: "warn",
  pending: "accent",
  ignored: "neutral",
  unverified: "warn",
};
const STATUS_ORDER = Object.keys(STATUS_TONE);

/** Change who a source's emails come from, e.g. when a bank starts sending from a new address. */
function SourceEditor({ source, onDone }: { source: Schemas["SourceOut"]; onDone: () => void }) {
  const update = useUpdateSource();
  const [senders, setSenders] = useState(source.senders);
  const [draft, setDraft] = useState("");
  const [query, setQuery] = useState(source.extra_query);

  const add = (e?: FormEvent) => {
    e?.preventDefault();
    const value = draft.trim().toLowerCase();
    if (value && !senders.includes(value)) setSenders([...senders, value]);
    setDraft("");
  };
  const changed =
    query.trim() !== source.extra_query ||
    senders.join("\n") !== source.senders.join("\n") ||
    draft.trim() !== "";

  const save = (e: FormEvent) => {
    e.preventDefault();
    const pending = draft.trim().toLowerCase();
    const next = pending && !senders.includes(pending) ? [...senders, pending] : senders;
    update.mutate(
      { name: source.name, senders: next, extra_query: query.trim() },
      {
        onSuccess: () => {
          toast.success(`${label(source.name)} updated. Re-scan older emails above to pick up past ones.`);
          onDone();
        },
      },
    );
  };

  return (
    <form onSubmit={save} className="space-y-3 rounded-xl border border-line bg-surface-2/40 p-3">
      <div>
        <div className="mb-1.5 text-xs font-medium text-muted">Senders</div>
        <div className="flex flex-wrap gap-1.5">
          {senders.length === 0 && <span className="text-xs text-muted">No senders yet</span>}
          {senders.map((s) => (
            <span
              key={s}
              className="inline-flex items-center gap-1 rounded-md bg-surface px-2 py-0.5 text-xs ring-1 ring-line"
            >
              {s}
              <button
                type="button"
                aria-label={`Remove ${s}`}
                className="cursor-pointer text-muted hover:text-neg"
                onClick={() => setSenders(senders.filter((x) => x !== s))}
              >
                <X className="size-3" />
              </button>
            </span>
          ))}
        </div>
        <div className="mt-2 flex gap-2">
          <input
            className="field min-w-0 flex-1"
            placeholder="alerts@bank.com or *@bank.com"
            value={draft}
            aria-label={`Add a sender to ${label(source.name)}`}
            onChange={(e) => setDraft(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Enter") add(e);
            }}
          />
          <Button size="md" icon={<Plus className="size-4" />} disabled={!draft.trim()} onClick={() => add()}>
            Add
          </Button>
        </div>
      </div>
      <label className="block">
        <span className="mb-1.5 block text-xs font-medium text-muted">
          Extra Gmail search (optional, e.g. <code>has:attachment</code>)
        </span>
        <input
          className="field w-full"
          value={query}
          onChange={(e) => setQuery(e.target.value)}
          aria-label={`Gmail search for ${label(source.name)}`}
        />
      </label>
      <div className="flex items-center justify-between gap-2">
        <p className="text-xs text-muted">Applies from the next sync; use re-scan to read older emails.</p>
        <div className="flex gap-2">
          <Button size="sm" variant="ghost" onClick={onDone}>
            Cancel
          </Button>
          <Button size="sm" type="submit" variant="primary" loading={update.isPending} disabled={!changed}>
            Save
          </Button>
        </div>
      </div>
    </form>
  );
}

export function SourcesTable({ sources }: { sources: Schemas["SourceOut"][] }) {
  const update = useUpdateSource();
  const [editing, setEditing] = useState<string>();
  const toggle = (s: Schemas["SourceOut"], enabled: boolean) =>
    update.mutate(
      { name: s.name, enabled },
      { onSuccess: () => toast.success(`${label(s.name)} ${enabled ? "enabled" : "disabled"}`) },
    );

  return (
    <Card
      collapseId="data-sources"
      title="Email sources"
      subtitle="What each sender's emails turned into"
      bodyClassName="px-0 pb-2"
    >
      <div className="overflow-x-auto">
        <table className="w-full text-sm">
          <thead>
            <tr className="border-y border-line bg-surface-2/50 text-left text-xs text-muted">
              <th className="px-5 py-2 font-medium">Source</th>
              <th className="px-3 py-2 font-medium">Emails</th>
              <th className="px-5 py-2 text-right font-medium">Enabled</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-line">
            {sources.map((s) => [
              <tr key={s.name}>
                <td className="px-5 py-3">
                  <div className="flex items-center gap-2 font-medium">
                    {label(s.name)}
                    {s.has_password && (
                      <span title="Has a PDF password" className="text-muted">
                        <KeyRound className="size-3.5" />
                      </span>
                    )}
                    <button
                      type="button"
                      aria-label={`Edit ${label(s.name)} senders`}
                      title="Edit senders"
                      className="cursor-pointer text-muted hover:text-fg"
                      onClick={() => setEditing(editing === s.name ? undefined : s.name)}
                    >
                      <Pencil className="size-3.5" />
                    </button>
                  </div>
                  <div className="max-w-64 truncate text-xs text-muted" title={s.senders.join(", ")}>
                    {s.senders.join(", ") || "No senders"}
                  </div>
                </td>
                <td className="px-3 py-3">
                  <div className="flex flex-wrap gap-1">
                    {Object.keys(s.counts).length === 0 && (
                      <span className="text-xs text-muted">None yet</span>
                    )}
                    {entriesOf<Schemas["EmailStatus"], number>(s.counts)
                      .sort(([a], [b]) => STATUS_ORDER.indexOf(a) - STATUS_ORDER.indexOf(b))
                      .map(([status, n]) => (
                        <Badge key={status} tone={STATUS_TONE[status]}>
                          <span className="num">{n.toLocaleString("en-IN")}</span>{" "}
                          {label(status).toLowerCase()}
                        </Badge>
                      ))}
                  </div>
                </td>
                <td className="px-5 py-3 text-right">
                  <Switch
                    checked={s.enabled}
                    label={`Enable ${label(s.name)}`}
                    disabled={update.isPending && update.variables.name === s.name}
                    onChange={(v) => toggle(s, v)}
                  />
                </td>
              </tr>,
              editing === s.name && (
                <tr key={`${s.name}-edit`}>
                  <td colSpan={3} className="px-5 pb-4">
                    <SourceEditor source={s} onDone={() => setEditing(undefined)} />
                  </td>
                </tr>
              ),
            ])}
          </tbody>
        </table>
      </div>
    </Card>
  );
}
