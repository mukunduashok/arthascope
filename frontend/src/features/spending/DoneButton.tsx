import { Check } from "lucide-react";
import { toast } from "sonner";
import type { Schemas } from "@/api/client";
import { useMarkDone } from "@/api/queries/recurring";
import { Button } from "@/components/ui/Button";
import { formatDate } from "@/lib/dates";

/** Marks the entry's next due date paid (or received); the toast can undo it. */
export function DoneButton({ entry: e }: { entry: Schemas["RecurringOut"] }) {
  const done = useMarkDone();
  return (
    <Button
      size="icon"
      variant="ghost"
      aria-label={`Mark ${e.name} done for ${formatDate(e.due_on)}`}
      title="Mark done: paid or received"
      loading={done.isPending}
      onClick={() =>
        done.mutate(
          { id: e.id },
          {
            onSuccess: (next) =>
              toast.success(`${e.name} done · next due ${formatDate(next.due_on)}`, {
                action: {
                  label: "Undo",
                  onClick: () =>
                    done.mutate({ id: e.id, undo: true }, { onSuccess: () => toast.success("Undone") }),
                },
              }),
          },
        )
      }
    >
      {!done.isPending && <Check className="size-4" />}
    </Button>
  );
}
