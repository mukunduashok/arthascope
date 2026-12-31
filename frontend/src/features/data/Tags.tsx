import { Plus, Trash2 } from "lucide-react";
import { type FormEvent, useState } from "react";
import { Link } from "react-router";
import { toast } from "sonner";
import { useCreateTag, useDeleteTag, useRenameTag, useTags } from "@/api/queries/tags";
import { Button } from "@/components/ui/Button";
import { Card } from "@/components/ui/Card";
import { InlineText } from "@/components/ui/InlineText";
import { QueryBoundary } from "@/components/ui/QueryBoundary";
import { cleanTagName } from "@/features/transactions/model";

const NAME_LENGTH = 50; // the server's limit

const countOf = (n: number) => `${n.toLocaleString("en-IN")} ${n === 1 ? "transaction" : "transactions"}`;

/** Every tag with how many transactions carry it: add, rename (click the name) and delete. */
export function Tags() {
  const tags = useTags({ everyone: true });
  const create = useCreateTag();
  const rename = useRenameTag();
  const remove = useDeleteTag();
  const [name, setName] = useState("");
  const cleaned = cleanTagName(name);

  const add = (e: FormEvent) => {
    e.preventDefault();
    if (!cleaned) return;
    create.mutate(cleaned, {
      onSuccess: (tag) => {
        setName("");
        toast.success(`#${tag.name} added`);
      },
    });
  };

  return (
    <Card
      collapseId="data-tags"
      title="Tags"
      subtitle="Your own labels beside the category, e.g. #online or #trip-munnar. Put them on a transaction from its ⋯ menu."
    >
      <QueryBoundary query={tags} skeleton="h-16">
        {(all) =>
          all.length ? (
            <ul className="mb-4 divide-y divide-line rounded-xl border border-line">
              {all.map((tag) => (
                <li key={tag.id} className="flex items-center justify-between gap-3 px-3 py-2 text-sm">
                  <span className="flex min-w-0 items-center">
                    <span className="text-muted">#</span>
                    <InlineText
                      value={tag.name}
                      placeholder="Tag name"
                      maxLength={NAME_LENGTH}
                      label={`Rename #${tag.name}`}
                      disabled={rename.isPending}
                      onSave={(next) => {
                        const renamed = cleanTagName(next ?? "");
                        // A blank name is not a rename; deleting has its own button.
                        if (renamed && renamed !== tag.name)
                          rename.mutate(
                            { id: tag.id, name: renamed },
                            { onSuccess: (saved) => toast.success(`Renamed to #${saved.name}`) },
                          );
                      }}
                    />
                  </span>
                  <span className="flex shrink-0 items-center gap-2">
                    <Link
                      to={`/transactions?tag=${tag.id}&period=all`}
                      className="text-xs text-muted hover:text-accent hover:underline"
                    >
                      {countOf(tag.transactions)}
                    </Link>
                    <Button
                      variant="ghost"
                      size="icon"
                      aria-label={`Delete #${tag.name}`}
                      loading={remove.isPending && remove.variables === tag.id}
                      onClick={() =>
                        window.confirm(
                          `Delete #${tag.name}? It comes off ${countOf(tag.transactions)}; the transactions stay.`,
                        ) && remove.mutate(tag.id, { onSuccess: () => toast.success(`#${tag.name} deleted`) })
                      }
                    >
                      <Trash2 className="size-4" />
                    </Button>
                  </span>
                </li>
              ))}
            </ul>
          ) : (
            <p className="mb-4 text-sm text-muted">No tags yet.</p>
          )
        }
      </QueryBoundary>

      <form onSubmit={add} className="flex items-center gap-2">
        <input
          className="field min-w-0 flex-1 sm:max-w-72"
          value={name}
          onChange={(e) => setName(e.target.value)}
          placeholder="New tag, e.g. trip-munnar"
          aria-label="New tag"
          maxLength={NAME_LENGTH}
        />
        <Button
          type="submit"
          variant="primary"
          icon={<Plus className="size-4" />}
          loading={create.isPending}
          disabled={!cleaned}
        >
          Add
        </Button>
      </form>
    </Card>
  );
}
