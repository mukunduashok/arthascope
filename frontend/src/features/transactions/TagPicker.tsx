import { Plus } from "lucide-react";
import { type FormEvent, useState } from "react";
import { toast } from "sonner";
import type { Schemas } from "@/api/client";
import { useCreateTag, useTags } from "@/api/queries/tags";
import { useSetTags } from "@/api/queries/transactions";
import { Button } from "@/components/ui/Button";
import { cn } from "@/lib/cn";
import { cleanTagName, tagNamed } from "./model";

// The server's limits.
const MAX_TAGS = 10;
const NAME_LENGTH = 50;

type Props = { txn: Schemas["TransactionOut"]; onDone: () => void };

/** Picks the tags a transaction carries. A name typed here picks the tag it names, or makes a new one. */
export function TagPicker({ txn, onDone }: Props) {
  const tags = useTags({ everyone: true });
  const create = useCreateTag();
  const save = useSetTags();
  const [chosen, setChosen] = useState(() => txn.tags.map((t) => t.id));
  const [name, setName] = useState("");
  const options: Schemas["TagRef"][] = tags.data ?? txn.tags;
  const full = chosen.length >= MAX_TAGS;
  const cleaned = cleanTagName(name);

  const pick = (id: number) => {
    setChosen((ids) => (ids.includes(id) ? ids : [...ids, id]));
    setName("");
  };

  const add = (e: FormEvent) => {
    e.preventDefault();
    if (!cleaned || full) return;
    const existing = tagNamed(options, cleaned);
    if (existing) pick(existing.id);
    else create.mutate(cleaned, { onSuccess: (tag) => pick(tag.id) });
  };

  const submit = () =>
    save.mutate(
      { id: txn.id, tagIds: chosen },
      {
        onSuccess: () => {
          toast.success(chosen.length ? "Tags saved" : "Tags removed");
          onDone();
        },
      },
    );

  return (
    <div className="flex flex-col gap-2">
      {options.length === 0 ? (
        <p className="text-xs text-muted">No tags yet. Type a name below to make the first one.</p>
      ) : (
        <fieldset className="flex flex-wrap gap-1.5">
          <legend className="sr-only">Tags on {txn.description}</legend>
          {options.map((tag) => {
            const on = chosen.includes(tag.id);
            return (
              <button
                key={tag.id}
                type="button"
                aria-pressed={on}
                disabled={!on && full}
                onClick={() => setChosen(on ? chosen.filter((id) => id !== tag.id) : [...chosen, tag.id])}
                className={cn(
                  "cursor-pointer rounded-md border px-2 py-1 text-xs font-medium disabled:cursor-not-allowed disabled:opacity-50",
                  on
                    ? "border-accent bg-accent-soft text-accent"
                    : "border-line text-muted hover:bg-surface-2 hover:text-fg",
                )}
              >
                #{tag.name}
              </button>
            );
          })}
        </fieldset>
      )}
      <form className="flex items-center gap-2" onSubmit={add}>
        <input
          className="field h-8 min-w-0 flex-1 sm:max-w-60"
          value={name}
          maxLength={NAME_LENGTH}
          placeholder="New tag, e.g. trip-munnar"
          aria-label="New tag"
          onChange={(e) => setName(e.target.value)}
          onKeyDown={(e) => e.key === "Escape" && onDone()}
        />
        <Button
          type="submit"
          size="sm"
          icon={<Plus className="size-3.5" />}
          loading={create.isPending}
          disabled={!cleaned || full}
        >
          Add
        </Button>
      </form>
      <div className="flex items-center gap-2">
        <Button size="sm" variant="primary" loading={save.isPending} onClick={submit}>
          Save tags
        </Button>
        <Button size="sm" variant="ghost" onClick={onDone}>
          Cancel
        </Button>
        <span className="ml-auto text-xs text-muted">
          {chosen.length} of {MAX_TAGS}
        </span>
      </div>
    </div>
  );
}
