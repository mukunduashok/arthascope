import { KeyRound, Trash2 } from "lucide-react";
import { type FormEvent, useState } from "react";
import { toast } from "sonner";
import { useDeletePassword, usePasswords, useSavePassword } from "@/api/queries/gmail";
import { Button } from "@/components/ui/Button";
import { Card } from "@/components/ui/Card";
import { QueryBoundary } from "@/components/ui/QueryBoundary";
import { label } from "@/lib/format";

/** PDF passwords are write-only: the API only ever returns their labels. */
export function Passwords({ sources }: { sources: string[] }) {
  const passwords = usePasswords();
  const save = useSavePassword();
  const remove = useDeletePassword();
  const [source, setSource] = useState("");
  const [owner, setOwner] = useState("Me");
  const [password, setPassword] = useState("");
  const chosen = source || sources[0] || "";

  const submit = (e: FormEvent) => {
    e.preventDefault();
    save.mutate(
      { source: chosen, label: owner.trim(), password },
      {
        onSuccess: () => {
          setPassword("");
          toast.success("Password saved · re-reading emails that needed it");
        },
      },
    );
  };

  return (
    <Card
      collapseId="data-passwords"
      title="PDF passwords"
      subtitle="For password-protected statements (CAS, NPS). One per person."
    >
      <QueryBoundary query={passwords} skeleton="h-16">
        {(saved) =>
          saved.length ? (
            <ul className="mb-4 divide-y divide-line rounded-xl border border-line">
              {saved.map((p) => (
                <li key={p.id} className="flex items-center justify-between gap-3 px-3 py-2 text-sm">
                  <span className="flex items-center gap-2">
                    <KeyRound className="size-3.5 text-muted" />
                    {label(p.source)}
                    <span className="text-muted">· {p.label}</span>
                  </span>
                  <Button
                    variant="ghost"
                    size="icon"
                    aria-label={`Delete ${p.label}'s ${label(p.source)} password`}
                    loading={remove.isPending && remove.variables === p.id}
                    onClick={() =>
                      window.confirm(`Delete ${p.label}'s ${label(p.source)} password?`) &&
                      remove.mutate(p.id)
                    }
                  >
                    <Trash2 className="size-4" />
                  </Button>
                </li>
              ))}
            </ul>
          ) : (
            <p className="mb-4 text-sm text-muted">No passwords saved yet.</p>
          )
        }
      </QueryBoundary>

      {/* minmax(0, …): inputs have a wide intrinsic size that would otherwise push Save out of the card. */}
      <form
        onSubmit={submit}
        className="grid grid-cols-2 gap-2 sm:grid-cols-[minmax(0,1fr)_minmax(0,1fr)_minmax(0,1.4fr)_auto]"
      >
        <select
          className="field min-w-0"
          value={chosen}
          onChange={(e) => setSource(e.target.value)}
          aria-label="Source"
        >
          {sources.map((s) => (
            <option key={s} value={s}>
              {label(s)}
            </option>
          ))}
        </select>
        <input
          className="field min-w-0"
          value={owner}
          onChange={(e) => setOwner(e.target.value)}
          placeholder="Whose (e.g. Me)"
          aria-label="Whose password"
          maxLength={64}
          required
        />
        <input
          className="field min-w-0"
          type="password"
          autoComplete="new-password"
          value={password}
          onChange={(e) => setPassword(e.target.value)}
          placeholder="Password"
          aria-label="Password"
          maxLength={200}
          required
        />
        <Button type="submit" variant="primary" loading={save.isPending} disabled={!chosen}>
          Save
        </Button>
      </form>
    </Card>
  );
}
